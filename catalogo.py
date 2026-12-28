"""El índice que el programa de administración deja junto a cada copia para el de consulta.

Leer miles de .eml por una VPN tarda horas. El administrador publica en la carpeta de
la copia un solo archivo comprimido con remitentes, asuntos, cuerpo y nombres de adjuntos;
el programa de consulta lo descarga una vez, busca con SQLite FTS5 (trigram) en su equipo
y después actualiza de forma incremental las carpetas modificadas. Solo abre el .eml que
se quiere leer.
"""
import ctypes
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

import buscar
import buzones as bz
import copia_correo as cc

# --- configuración y esquema ------------------------------------------------

# cada versión con su nombre: quien esté descargando la anterior no impide publicar
NOMBRE = re.compile(r"catalogo-[0-9a-f]{12}\.db\.gz")
FICHA = "catalogo.json"
FORMATO = 2
CADA = 200            # correos leídos entre guardados: un corte no obliga a empezar de cero
CADUCA = 20           # segundos entre miradas a la ficha

ESQUEMA = """
CREATE TABLE IF NOT EXISTS textos(
    id TEXT PRIMARY KEY,
    de TEXT,
    para TEXT,
    copia TEXT,
    asunto TEXT,
    texto TEXT,
    adjuntos INTEGER,
    adjuntos_nombres TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS correos(
    dir TEXT,
    clave TEXT,
    id TEXT,
    sha TEXT,
    momento REAL,
    borrado INTEGER,
    marcas TEXT,
    PRIMARY KEY(dir, clave)
);
CREATE TABLE IF NOT EXISTS carpetas(
    dir TEXT PRIMARY KEY,
    firma TEXT DEFAULT ''
);
CREATE VIRTUAL TABLE IF NOT EXISTS textos_fts USING fts5(
    id UNINDEXED,
    cabeceras,
    todo,
    adjuntos_nombres,
    tokenize='trigram'
);
"""


# --- rutas y utilidades -----------------------------------------------------

def de_red(ruta):
    """¿Está en una carpeta compartida? Vale también para las unidades con letra."""
    texto = str(ruta)
    if texto.startswith("\\\\?\\"):
        texto = texto[4:]
        if texto.startswith("UNC\\"):
            return True
    if texto.startswith("\\\\"):
        return True
    unidad = os.path.splitdrive(os.path.abspath(texto))[0]
    return bool(unidad) and ctypes.windll.kernel32.GetDriveTypeW(unidad + "\\") == 4


def _local(origen, que):
    ruta = os.path.abspath(origen)
    if ruta.startswith("\\\\?\\"):
        ruta = ("\\\\" + ruta[8:]) if ruta.startswith("\\\\?\\UNC\\") else ruta[4:]
    huella = hashlib.sha256(os.path.normcase(ruta).encode("utf-8")).hexdigest()[:24]
    carpeta = bz.carpeta_datos() / "catalogos"
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta / f"{huella}{que}"


def leer_ficha(origen):
    try:
        ficha = json.loads((Path(origen) / FICHA).read_text(encoding="utf-8"))
        return ficha if isinstance(ficha, dict) else None
    except (OSError, ValueError):
        return None


def _sha(ruta):
    huella = hashlib.sha256()
    with open(ruta, "rb") as archivo:
        while trozo := archivo.read(1 << 20):
            huella.update(trozo)
    return huella.hexdigest()


def _firma_carpeta(carpeta):
    """Firma de metadatos de una carpeta de copia para actualización incremental."""
    salida = []
    for ruta in (carpeta, carpeta / "indice.jsonl", carpeta / "presentes.json",
                 carpeta / "carpeta.json", carpeta / "marcas.json"):
        try:
            st = ruta.stat()
            salida.append((st.st_mtime_ns, st.st_size))
        except OSError:
            salida.append(None)
    return json.dumps(salida)


def _seguro(nombre):
    """Lo que venga del índice no puede salirse de la carpeta de la copia."""
    return bool(nombre) and not any(c in nombre for c in "\\/:") and nombre not in (".", "..")


def _marcas_carpeta(carpeta):
    try:
        datos = json.loads((carpeta / "marcas.json").read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


# --- extracción e indexación FTS5 -------------------------------------------

def _del_correo(ruta):
    """(de, para, copia, asunto, texto, adjuntos, adjuntos_nombres) de un .eml, o None."""
    try:
        crudo = ruta.read_bytes()
    except OSError:
        return None
    try:
        cabeceras = cc.cabeceras(crudo[:128 * 1024])
    except Exception:  # un correo roto no para el índice
        cabeceras = {}
    try:
        texto, adjuntos = buscar._texto_de(crudo)
    except Exception:
        texto, adjuntos = "", []
    nombres = " ".join(str(a) for a in adjuntos)
    return (*(str(cabeceras.get(c) or "") for c in ("de", "para", "copia", "asunto")),
            buscar._plano(" ".join([texto[:buscar.MAX_HTML], *adjuntos])),
            int(bool(adjuntos)),
            nombres)


def _fila_fts(ident, de, para, copia, asunto, texto, adj_nombres):
    cab = buscar._plano(" ".join((de, para, copia, asunto)))
    adj = buscar._plano(adj_nombres)
    todo = f"{cab} {texto}" if texto else cab
    return ident, cab, todo, adj


def _insertar_texto(db, ident, leido):
    de, para, copia, asunto, texto, tiene_adj, adj_nombres = leido
    db.execute("INSERT OR REPLACE INTO textos VALUES (?,?,?,?,?,?,?,?)",
               (ident, de, para, copia, asunto, texto, tiene_adj, adj_nombres))
    db.execute("DELETE FROM textos_fts WHERE id = ?", (ident,))
    db.execute("INSERT INTO textos_fts VALUES (?,?,?,?)",
               _fila_fts(ident, de, para, copia, asunto, texto, adj_nombres))


def _migrar_si_falta(db):
    """Garantiza que una base antigua tenga adjuntos_nombres, firma y textos_fts."""
    cols_textos = {r[1] for r in db.execute("PRAGMA table_info(textos)")}
    if cols_textos and "adjuntos_nombres" not in cols_textos:
        db.execute("ALTER TABLE textos ADD COLUMN adjuntos_nombres TEXT DEFAULT ''")
    cols_carpetas = {r[1] for r in db.execute("PRAGMA table_info(carpetas)")}
    if cols_carpetas and "firma" not in cols_carpetas:
        db.execute("ALTER TABLE carpetas ADD COLUMN firma TEXT DEFAULT ''")
    db.executescript(ESQUEMA)
    total_textos = db.execute("SELECT COUNT(*) FROM textos").fetchone()[0]
    total_fts = db.execute("SELECT COUNT(*) FROM textos_fts").fetchone()[0]
    if total_textos and total_fts != total_textos:
        db.execute("DELETE FROM textos_fts")
        filas = db.execute(
            "SELECT id, de, para, copia, asunto, texto, adjuntos_nombres FROM textos"
        ).fetchall()
        db.executemany("INSERT INTO textos_fts VALUES (?,?,?,?)",
                       [_fila_fts(*f) for f in filas])


def _escapar_trigram(texto):
    return '"' + texto.replace('"', '""') + '"'


def _consulta_fts(palabras, columna):
    """Devuelve (sql_where, params) combinando FTS5 trigram (>=3 letras) y LIKE (<3)."""
    tri = [p for p in palabras if len(p) >= 3]
    cortas = [p for p in palabras if len(p) < 3]
    condiciones, params = [], []
    if tri:
        expresion = " AND ".join(f"{columna}: {_escapar_trigram(p)}" for p in tri)
        condiciones.append("textos_fts MATCH ?")
        params.append(expresion)
    for c in cortas:
        condiciones.append(f"{columna} LIKE ?")
        params.append(f"%{c}%")
    return " AND ".join(condiciones), params


def _sincronizar_db(db, origen, parar=None):
    """Sincroniza una base SQLite con la copia en disco leyendo solo lo nuevo o cambiado."""
    _migrar_si_falta(db)
    nuevos = 0
    hechos = {f[0] for f in db.execute("SELECT id FROM textos")}
    firmas_antes = dict(db.execute("SELECT dir, firma FROM carpetas").fetchall())
    filas, carpetas_nuevas = [], []
    for meta, _, mirar, estan in buscar._de_los_archivos(origen):
        directorio = meta.parent.name
        firma = _firma_carpeta(meta.parent)
        carpetas_nuevas.append((directorio, firma))
        marcas = _marcas_carpeta(meta.parent)
        for clave, ficha, borrado in mirar:
            if f"{clave}.eml" not in estan:
                continue
            sha = str(ficha.get("sha256") or "")
            ident = sha or f"{directorio}/{clave}"
            if ident not in hechos:
                if parar and parar():
                    db.commit()
                    raise cc.Cancelado()
                leido = _del_correo(meta.parent / f"{clave}.eml")
                if leido is None:
                    continue
                _insertar_texto(db, ident, leido)
                hechos.add(ident)
                nuevos += 1
                if nuevos % CADA == 0:
                    db.commit()
            filas.append((directorio, clave, ident, sha, ficha["_cuando"], int(borrado),
                          str(marcas.get(clave, ficha.get("flags", "")))))
    db.execute("DELETE FROM correos")
    db.execute("DELETE FROM carpetas")
    db.executemany("INSERT INTO correos VALUES (?,?,?,?,?,?,?)", filas)
    db.executemany("INSERT INTO carpetas VALUES (?,?)", carpetas_nuevas)
    db.execute("DELETE FROM textos WHERE id NOT IN (SELECT id FROM correos)")
    db.execute("DELETE FROM textos_fts WHERE id NOT IN (SELECT id FROM textos)")
    return filas, [d for d, _ in carpetas_nuevas], {d: f for d, f in carpetas_nuevas} != firmas_antes


# --- publicación, apertura y limpieza ---------------------------------------

def publicados(origen):
    """Los índices (y restos) que hay en esa carpeta."""
    return [r for r in Path(origen).glob("catalogo-*.db.gz*")
            if NOMBRE.fullmatch(r.name.removesuffix(".tmp"))]


def olvidar(origen):
    """Quita de este equipo lo que se guardó del índice de esa copia."""
    for que in (".pub", ".db", ".sha", ".gz.tmp", ".db.tmp"):
        try:
            _local(origen, que).unlink(missing_ok=True)
        except OSError:
            pass  # en uso: ya se quitará
    _ABIERTOS.pop(os.path.normcase(str(origen)), None)


def solo_las_de(origenes):
    """Borra lo guardado de cualquier copia que no esté en esa lista."""
    buenas = {_local(o, "").name for o in origenes}
    for resto in (bz.carpeta_datos() / "catalogos").glob("*"):
        if resto.name.split(".")[0] not in buenas:
            try:
                resto.unlink()
            except OSError:
                pass


def publicar(origen, datos, parar=None):
    """Deja en la copia el índice y su ficha («datos»: cómo está la copia). Solo se leen
    los correos que no estuvieran ya, y si no ha cambiado nada no se vuelve a subir."""
    origen = Path(origen)
    base = _local(origen, ".pub")
    try:
        with closing(sqlite3.connect(base)) as db:
            _migrar_si_falta(db)
    except sqlite3.DatabaseError:  # estropeado: se rehace
        base.unlink(missing_ok=True)
    with closing(sqlite3.connect(base)) as db, db:
        filas, carpetas, _ = _sincronizar_db(db, origen, parar=parar)
    huella = hashlib.sha256(json.dumps([FORMATO, carpetas, sorted(filas)]).encode("utf-8")).hexdigest()
    anterior = leer_ficha(origen) or {}
    nombre = str(anterior.get("archivo") or "")
    ficha = {**datos, "formato": FORMATO, "huella": huella, "indexados": len(filas),
             "sha256": anterior.get("sha256", ""), "archivo": nombre}
    if anterior.get("huella") != huella or not (NOMBRE.fullmatch(nombre) and (origen / nombre).is_file()):
        with closing(sqlite3.connect(base)) as db:
            db.execute("VACUUM")  # lo borrado no debe viajar dentro del archivo
        nuevo = origen / f"catalogo-{huella[:12]}.db.gz.tmp"
        with open(base, "rb") as entrada, open(nuevo, "wb") as salida, \
                gzip.GzipFile(fileobj=salida, mode="wb", mtime=0, compresslevel=6) as z:
            shutil.copyfileobj(entrada, z, 1 << 20)
        ficha["sha256"], ficha["archivo"] = _sha(nuevo), nuevo.stem
        os.replace(nuevo, origen / ficha["archivo"])
    cc.escribir_json(origen / FICHA, ficha)
    for viejo in publicados(origen):
        if viejo.name != ficha["archivo"]:
            try:
                viejo.unlink()
            except OSError:
                pass  # alguien lo está descargando: la próxima vez
    return ficha


_ABIERTOS = {}  # origen -> (cuándo se miró, Catalogo o None)
_CANDADO = threading.Lock()  # la ventana pregunta desde varios hilos a la vez


def _ya_no_esta(origen):
    """Sin índice porque lo han quitado, no porque la red esté caída."""
    try:
        return FICHA not in os.listdir(origen)
    except FileNotFoundError:
        try:
            return Path(origen).name not in os.listdir(Path(origen).parent)
        except OSError:
            return False
    except OSError:
        return False


def _descargar(origen, ficha, local, anotado):
    """Descarga y valida catalogo-<hash>.db.gz a local. Devuelve el nuevo sha o ''."""
    comprimido, nuevo = _local(origen, ".gz.tmp"), _local(origen, ".db.tmp")
    try:
        shutil.copyfile(Path(origen) / ficha["archivo"], comprimido)
        if _sha(comprimido) == ficha.get("sha256"):  # a medio publicar: se deja para luego
            with gzip.open(comprimido, "rb") as entrada, open(nuevo, "wb") as salida:
                shutil.copyfileobj(entrada, salida, 1 << 20)
            os.replace(nuevo, local)
            anotado.write_text(ficha["sha256"], encoding="ascii")
            return ficha["sha256"]
    except (OSError, EOFError, gzip.BadGzipFile):
        pass  # sin red o a medias: vale el que hubiera
    finally:
        for resto in (comprimido, nuevo):
            try:
                resto.unlink(missing_ok=True)
            except OSError:
                pass
    return ""


def _es_compatible(ruta):
    try:
        with closing(sqlite3.connect(ruta)) as db:
            cols = {r[1] for r in db.execute("PRAGMA table_info(textos)")}
            tablas = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return "adjuntos_nombres" in cols and "textos_fts" in tablas
    except sqlite3.DatabaseError:
        return False


def abrir(origen, forzar_descarga=False):
    with _CANDADO:
        return _abrir(origen, forzar_descarga=forzar_descarga)


def _abrir(origen, forzar_descarga=False):
    """El índice publicado de esa copia, ya en este equipo. None si no hay ninguno.

    - Primera vez (sin copia local): descarga un solo archivo comprimido del NAS.
    - Actualizaciones posteriores: si ya hay copia local compatible, actualiza solo
      los cambios incrementales sin volver a bajar el índice entero.
    """
    clave = os.path.normcase(str(origen))
    visto = _ABIERTOS.get(clave)
    if not forzar_descarga and visto and time.monotonic() - visto[0] < CADUCA:
        return visto[1]
    local, anotado = _local(origen, ".db"), _local(origen, ".sha")
    try:
        tengo = anotado.read_text(encoding="ascii") if local.is_file() else ""
    except OSError:
        tengo = ""
    ficha = leer_ficha(origen)
    if not ficha and tengo and _ya_no_esta(origen):
        olvidar(origen)
        tengo = ""
    if ficha and ficha.get("formato") == FORMATO and ficha.get("sha256") != tengo:
        if (not forzar_descarga and tengo and local.is_file() and _es_compatible(local)):
            try:
                Catalogo(local).actualizar_incremental(origen)
                anotado.write_text(ficha["sha256"], encoding="ascii")
                tengo = ficha["sha256"]
            except (OSError, sqlite3.DatabaseError):
                tengo = _descargar(origen, ficha, local, anotado) or tengo
        elif NOMBRE.fullmatch(str(ficha.get("archivo"))):
            tengo = _descargar(origen, ficha, local, anotado) or tengo
    catalogo = Catalogo(local) if tengo and local.is_file() else None
    _ABIERTOS[clave] = (time.monotonic(), catalogo)
    return catalogo


# --- acceso al catálogo local -----------------------------------------------

class Catalogo:
    """Responde lo que «buscar» preguntaría a los archivos de la copia."""

    def __init__(self, ruta):
        self.ruta = ruta

    def _consulta(self, sql, datos=()):
        with closing(sqlite3.connect(self.ruta)) as db:
            return db.execute(sql, datos).fetchall()

    def carpetas(self, origen):
        # el mismo orden que al leer los archivos: Windows no distingue mayúsculas
        por_carpeta = {d: [] for d in sorted((d for d, in self._consulta("SELECT dir FROM carpetas")),
                                             key=str.lower) if _seguro(d)}
        for d, clave, sha, momento, borrado, marcas, de, para, copia, asunto in self._consulta(
                "SELECT c.dir, c.clave, c.sha, c.momento, c.borrado, c.marcas, t.de, t.para, t.copia,"
                " t.asunto FROM correos c JOIN textos t ON t.id = c.id"):
            if d in por_carpeta and _seguro(clave):
                ficha = {"sha256": sha or None, "_cuando": momento, "flags": marcas,
                         "cab": {"de": de, "para": para, "copia": copia, "asunto": asunto}}
                por_carpeta[d].append((clave, ficha, bool(borrado)))
        return [(origen / d / "carpeta.json", {k: f for k, f, _ in mirar}, mirar,
                 {f"{k}.eml" for k, _, _ in mirar}) for d, mirar in por_carpeta.items()]

    def textos(self, idents):
        if not idents:
            return {}
        marcas = ",".join("?" * len(idents))
        return dict(self._consulta(f"SELECT id, texto FROM textos WHERE id IN ({marcas})", idents))

    def adjuntos_de(self, ident):
        filas = self._consulta("SELECT adjuntos_nombres FROM textos WHERE id = ?", (ident,))
        return filas[0][0] if filas and filas[0][0] else ""

    def buscar_ids(self, palabras, dentro=False):
        """IDs cuyos campos coinciden con todas las palabras usando SQLite FTS5 trigram."""
        if not palabras:
            return None
        columna = "todo" if dentro else "cabeceras"
        where, params = _consulta_fts(palabras, columna)
        return {r[0] for r in self._consulta(f"SELECT id FROM textos_fts WHERE {where}", params)}

    def buscar_adjuntos(self, texto):
        """IDs cuyos nombres de adjunto contienen todas las palabras."""
        palabras = buscar._plano(texto or "").split()
        if not palabras:
            return set()
        where, params = _consulta_fts(palabras, "adjuntos_nombres")
        return {r[0] for r in self._consulta(f"SELECT id FROM textos_fts WHERE {where}", params)}

    def con_adjuntos(self):
        return {i for i, in self._consulta("SELECT id FROM textos WHERE adjuntos = 1")}

    def tiene(self, carpeta, clave):
        return _seguro(carpeta) and _seguro(clave) and bool(self._consulta(
            "SELECT 1 FROM correos WHERE dir = ? AND clave = ?", (carpeta, clave)))

    def actualizar_incremental(self, origen, parar=None):
        """Actualiza solo las carpetas y correos que hayan cambiado respecto al índice local."""
        with closing(sqlite3.connect(self.ruta)) as db, db:
            filas, _, cambio = _sincronizar_db(db, Path(origen), parar=parar)
        return {"indexados": len(filas), "cambio": cambio}
