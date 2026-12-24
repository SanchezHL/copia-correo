"""Catálogo privado por equipo. El NAS solo se lee durante actualizar()."""
import email.policy
import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import archivo_nas as nas
import buscar
import copia_correo as cc

ESQUEMA = """
CREATE TABLE IF NOT EXISTS carpetas(dir TEXT PRIMARY KEY, partes TEXT, firma TEXT);
CREATE TABLE IF NOT EXISTS mensajes(dir TEXT, clave TEXT, sha TEXT, fecha REAL,
 bytes INTEGER, destacado INTEGER, borrado INTEGER, adjuntos INTEGER,
 UNIQUE(dir,clave));
CREATE INDEX IF NOT EXISTS recientes ON mensajes(fecha DESC);
CREATE VIRTUAL TABLE IF NOT EXISTS texto USING fts5(de,para,asunto,cuerpo,archivo,
 tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER IF NOT EXISTS quitar AFTER DELETE ON mensajes BEGIN
 DELETE FROM texto WHERE rowid=old.rowid;
END;
"""


def cache(base):
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / "CopiaCorreo" / "Indices"
    local.mkdir(mode=0o700, parents=True, exist_ok=True)
    return local / (hashlib.sha256(os.fsencode(os.path.normcase(os.path.abspath(base)))).hexdigest() + ".sqlite")


def contenido(raw):
    m = email.message_from_bytes(raw, policy=email.policy.default)
    p = m.get_body(preferencelist=("plain", "html"))
    cuerpo = ""
    if p:
        try:
            cuerpo = p.get_content()
        except (UnicodeError, LookupError):
            cuerpo = (p.get_payload(decode=True) or b"").decode("utf8", "replace")
        if p.get_content_subtype() == "html":
            cuerpo = buscar._texto_de_html(cuerpo)
    adjuntos = [x.get_filename() or "sin nombre" for x in m.iter_attachments()]
    return (buscar._campo(m,"From"), " ".join(buscar._campo(m,c) for c in ("To","Cc","Bcc")),
            buscar._campo(m,"Subject"), cuerpo, " ".join(adjuntos))


def firma(carpeta):
    estado = []
    for nombre in ("carpeta.json","indice.jsonl","presentes.json","marcas.json","liberados.jsonl"):
        try:
            st = (carpeta / nombre).stat()
            estado.append([st.st_size, st.st_mtime_ns])
        except FileNotFoundError:
            if nombre in ("carpeta.json","indice.jsonl","presentes.json"):
                raise
            estado.append(None)
    return json.dumps(estado)


def actualizar(base, archivo=None, progreso=lambda n: None):
    n = 0
    with closing(sqlite3.connect(archivo or cache(base), timeout=2)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(ESQUEMA)
        with db:
            db.execute("BEGIN IMMEDIATE")
            previas = dict(db.execute("SELECT dir,firma FROM carpetas"))
            vistas = set()
            for meta in nas.metas(base):
                carpeta = meta.parent
                d = carpeta.relative_to(base).as_posix()
                vistas.add(d)
                sello = firma(carpeta)
                if previas.get(d) == sello:
                    continue
                partes = nas.segmentos(json.loads(meta.read_text("utf8")))
                presentes = set(json.loads((carpeta / "presentes.json").read_text("utf8")))
                try:
                    marcas = json.loads((carpeta / "marcas.json").read_text("utf8"))
                except FileNotFoundError:
                    marcas = {}
                viejas = dict(db.execute("SELECT clave,sha FROM mensajes WHERE dir=?", (d,)))
                fichas = cc.leer_indice(carpeta)
                if not presentes.issubset(fichas):
                    raise ValueError("Índice incompleto")
                for k, f in fichas.items():
                    flags = marcas.get(k, f["flags"]).lower().split()
                    estado = (buscar._cuando(f), f["bytes"], int(r"\flagged" in flags), int(k not in presentes))
                    if viejas.pop(k, None) == f["sha256"]:
                        db.execute("UPDATE mensajes SET fecha=?,bytes=?,destacado=?,borrado=? WHERE dir=? AND clave=?",
                                   (*estado,d,k))
                        continue
                    raw = (carpeta / (k+".eml")).read_bytes()
                    if hashlib.sha256(raw).hexdigest() != f["sha256"]:
                        raise ValueError("EML alterado: " + k)
                    campos = contenido(raw)
                    db.execute("DELETE FROM mensajes WHERE dir=? AND clave=?", (d,k))
                    uid = db.execute("INSERT INTO mensajes VALUES(?,?,?,?,?,?,?,?)",
                                     (d,k,f["sha256"],*estado,int(bool(campos[-1])))).lastrowid
                    db.execute("INSERT INTO texto(rowid,de,para,asunto,cuerpo,archivo) VALUES(?,?,?,?,?,?)",(uid,*campos))
                    n += 1
                    if n % 50 == 0:
                        progreso(n)
                db.executemany("DELETE FROM mensajes WHERE dir=? AND clave=?", ((d,k) for k in viejas))
                if firma(carpeta) != sello:
                    raise ValueError("Copia en curso. Actualiza de nuevo al terminar")
                db.execute("INSERT OR REPLACE INTO carpetas VALUES(?,?,?)",(d,json.dumps(partes),sello))
            if not vistas:
                raise ValueError("Sin carpetas. Comprueba el acceso al NAS")
            for d in previas.keys() - vistas:
                db.execute("DELETE FROM mensajes WHERE dir=?", (d,))
                db.execute("DELETE FROM carpetas WHERE dir=?", (d,))
    return n


def consultar(base, filtros, archivo=None):
    ruta = archivo or cache(base)
    if not ruta.is_file():
        raise ValueError("Actualiza el índice antes de buscar")
    where, params, palabras = [], [], []
    for campo in ("texto","de","para","asunto","cuerpo","archivo"):
        for t in re.findall(r"[^\W_]+", str(filtros.get(campo,""))[:256]):
            palabras.append(("" if campo=="texto" else campo+":") + '"'+t+'"*')
    if palabras:
        where.append("texto MATCH ?")
        params.append(" AND ".join(palabras))
    for k, col in (("borrados","borrado"),("destacado","destacado"),("adjuntos","adjuntos")):
        if filtros.get(k):
            where.append(col+"=1")
    for k, expr in (("desde","fecha>=?"),("hasta","fecha<?"),("minimo","bytes>=?"),("maximo","bytes<=?")):
        if filtros.get(k) is not None and filtros[k] != "":
            where.append(expr)
            params.append(float(filtros[k]))
    with closing(sqlite3.connect(ruta)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        carpetas = [dict(id=d,partes=json.loads(p),n=n) for d,p,n in db.execute(
            "SELECT c.dir,partes,count(m.clave) FROM carpetas c LEFT JOIN mensajes m USING(dir) GROUP BY c.dir")]
        prefijo = filtros.get("partes")
        if prefijo:
            ids = [c["id"] for c in carpetas if c["partes"][:len(prefijo)] == prefijo]
            where.append("dir IN (" + ",".join("?" for _ in ids) + ")")
            params.extend(ids)
        sql = " FROM mensajes m" + (" JOIN texto ON texto.rowid=m.rowid" if palabras else "")
        if where:
            sql += " WHERE " + " AND ".join(where)
        total = db.execute("SELECT count(*)"+sql,params).fetchone()[0]
        pagina = max(0,int(filtros.get("pagina",0)))
        filas = db.execute("SELECT m.rowid AS id, m.*"+sql+" ORDER BY fecha DESC,m.rowid DESC LIMIT 60 OFFSET ?",
                           (*params,pagina*60))
        salida = []
        for fila in filas:
            dato = dict(fila)
            dato.update(db.execute("SELECT de,asunto FROM texto WHERE rowid=?", (fila["id"],)).fetchone())
            dato["fecha"] = datetime.fromtimestamp(fila["fecha"]).isoformat() if fila["fecha"] else ""
            salida.append(dato)
        return dict(total=total,carpetas=carpetas,correos=salida)


def mensaje(base, directorio, clave):
    """Abrir solo el EML seleccionado. La ruta debe constar en el catálogo local."""
    ruta = cache(base)
    if not ruta.is_file() or not cc.CLAVE.fullmatch(clave):
        raise ValueError("Actualiza el índice local")
    with closing(sqlite3.connect(ruta)) as db:
        registro = db.execute("SELECT sha FROM mensajes WHERE dir=? AND clave=?",
                              (directorio, clave)).fetchone()
    if not registro:
        raise ValueError("Mensaje ausente del índice")
    lugar = base / directorio / (clave+".eml")
    if not lugar.resolve().is_relative_to(base.resolve()):
        raise ValueError("Ruta fuera del archivo")
    raw = lugar.read_bytes()
    if hashlib.sha256(raw).hexdigest() != registro[0]:
        raise ValueError("El correo ha cambiado. Verifica la copia")
    return buscar.interpretar(raw)
