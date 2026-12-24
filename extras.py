"""Lo que acompaña a la copia: segunda copia, ensayo de recuperación, avisos de
cambios raros, previsión de disco, límite de velocidad y adjuntos grandes.
Nada de esto puede hacer fallar una copia."""
import archivo_nas as nas
import email
import email.policy
import hashlib
import json
import os
import random
import re
import shutil
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import buscar
import copia_correo as cc


# --- segunda copia -----------------------------------------------------------
def dentro(ruta, de):
    a, b = (os.path.normcase(os.path.abspath(x)) + os.sep for x in (ruta, de))
    return a.startswith(b)


def sitio_de(destino, nombre, ident):
    """La carpeta de este buzón en la segunda copia. Dos cuentas con la misma
    dirección no comparten ninguna."""
    for posible in (nombre, f"{nombre} ({ident[:6]})"):
        sitio = Path(destino) / posible
        try:
            de_quien = (sitio / ".buzon").read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            de_quien = ""
        if de_quien in ("", ident):
            break
    sitio.mkdir(parents=True, exist_ok=True)
    (sitio / ".buzon").write_text(ident, encoding="utf-8")
    return sitio


def _sano(archivo, ficha):
    """El .eml es el que dice el índice."""
    if not ficha:
        return False
    crudo = archivo.read_bytes()
    return len(crudo) == ficha["bytes"] and (
        "sha256" not in ficha or hashlib.sha256(crudo).hexdigest() == ficha["sha256"])


def _fundir(origen, destino):
    """Los índices de la segunda copia solo crecen: si la primera se rehace, lo
    que allí ya no sale sigue apuntado. Lo que venció por plazo, también."""
    nuevas = []
    if origen.name == "indice.jsonl":
        aqui, alli = cc.leer_indice(origen.parent), cc.leer_indice(destino.parent)
        nuevas = [json.dumps(f) for k, f in aqui.items() if alli.get(k) != f]
        for linea in origen.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                ficha = json.loads(linea)
                k = ficha["clave"]
                # apartado por el programa (no vencido): su correo sigue con otra clave
                if ficha.get("baja") and not ficha.get("caducado") and k in alli and k not in aqui:
                    nuevas.append(linea)
                    del alli[k]
            except (ValueError, KeyError, TypeError):
                continue
    else:
        ya = set(destino.read_text(encoding="utf-8", errors="replace").splitlines())
        nuevas = [l for l in origen.read_text(encoding="utf-8", errors="replace").splitlines()
                  if l and l not in ya]
    if nuevas:
        with destino.open("a", encoding="utf-8") as salida:
            salida.write("\n" + "\n".join(nuevas) + "\n")
    return bool(nuevas)


def espejo(origen, destino, parar=None):
    """Pone al día en destino lo que hay en origen. Nunca borra nada allí.
    Devuelve cuántos archivos ha copiado."""
    origen, destino = Path(origen), Path(destino)
    if dentro(destino, origen) or dentro(origen, destino):
        raise ValueError("la segunda copia no puede estar dentro de la primera")
    copiados = 0
    for raiz, _, nombres in os.walk(origen):
        carpeta = destino / Path(raiz).relative_to(origen)
        carpeta.mkdir(parents=True, exist_ok=True)
        indice = cc.leer_indice(Path(raiz)) if "carpeta.json" in nombres else {}
        for nombre in nombres:
            if nombre.endswith((".tmp", ".lock")):
                continue
            if parar and parar():
                raise cc.Cancelado()
            de, a = Path(raiz) / nombre, carpeta / nombre
            antes = de.stat()
            try:
                ya = a.stat()
                # las memorias USB en FAT guardan la hora con 2 segundos de precisión
                if ya.st_size == antes.st_size and abs(ya.st_mtime - antes.st_mtime) < 3:
                    continue
                if nombre.endswith(".jsonl"):
                    copiados += _fundir(de, a)
                    continue
                # un original estropeado no pisa la copia que hay
                if nombre.endswith(".eml") and ya.st_size and not _sano(de, indice.get(de.stem)):
                    continue
            except FileNotFoundError:
                pass
            medias = carpeta / f"{os.getpid()}-{threading.get_ident()}.tmp"
            try:
                shutil.copy2(de, medias)
                medias.replace(a)
            finally:
                medias.unlink(missing_ok=True)
            copiados += 1
    return copiados


# --- sitio que ocupa y mudanza ------------------------------------------------
def pesa(carpeta):
    """Bytes que ocupa una carpeta con todo lo de dentro."""
    total = 0
    for raiz, _, nombres in os.walk(carpeta):
        for nombre in nombres:
            try:
                total += os.stat(os.path.join(raiz, nombre)).st_size
            except OSError:
                pass
    return total


def _huella(ruta):
    suma = hashlib.sha256()
    with open(ruta, "rb") as archivo:
        for trozo in iter(lambda: archivo.read(1 << 20), b""):
            suma.update(trozo)
    return suma.digest()


def mudar(origen, destino, cambiar, parar=None, avance=None):
    """Lleva la carpeta de un buzón a otro sitio. En el mismo disco se renombra;
    entre discos se copia, se compara archivo a archivo y solo entonces se quita la
    original. cambiar(): apunta el sitio nuevo; se llama antes de borrar nada.
    Devuelve False si la original no se ha podido quitar del todo."""
    origen, destino = Path(origen), Path(destino)
    if destino.exists() and any(destino.iterdir()):
        raise ValueError("Allí ya hay una carpeta con ese nombre.")
    destino.parent.mkdir(parents=True, exist_ok=True)
    if destino.exists():
        destino.rmdir()
    try:
        os.rename(origen, destino)
    except OSError:
        pass  # otro disco
    else:
        try:
            cambiar()
        except BaseException:
            os.rename(destino, origen)
            raise
        return True
    archivos = [Path(r) / n for r, _, nombres in os.walk(origen) for n in nombres]
    if shutil.disk_usage(destino.parent).free < sum(a.stat().st_size for a in archivos) * 1.02:
        raise ValueError("No hay sitio suficiente allí.")
    # se copia con otro nombre y solo al final toma el bueno: si se corta, se reintenta
    provisional = destino.with_name(destino.name + ".moviendo")
    shutil.rmtree(provisional, ignore_errors=True)
    try:
        provisional.mkdir()
        for n, de in enumerate(archivos, 1):
            if parar and parar():
                raise cc.Cancelado()
            a = provisional / de.relative_to(origen)
            a.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(de, a)
            with open(a, "r+b") as escrito:
                os.fsync(escrito.fileno())  # que esté en el disco antes de quitar la otra
            if _huella(de) != _huella(a):
                raise ValueError("Lo copiado no coincide: el disco de destino falla.")
            if avance:
                avance(n, len(archivos))
        os.replace(provisional, destino)
        cambiar()
    except BaseException:
        shutil.rmtree(provisional, ignore_errors=True)
        shutil.rmtree(destino, ignore_errors=True)  # la original está intacta
        raise
    entera = True
    for de in archivos:
        try:
            de.unlink()
        except OSError:
            entera = False
    for raiz, _, _ in os.walk(origen, topdown=False):
        try:
            os.rmdir(raiz)
        except OSError:
            entera = False
    return entera


# --- ensayo de recuperación --------------------------------------------------
def ensayo(carpeta, cuantos=25, azar=random):
    """Abre correos al azar de la copia y confirma que están enteros y se leen."""
    todos = [(meta.parent, ficha) for meta in nas.metas(Path(carpeta))
             for ficha in cc.leer_indice(meta.parent).values()]
    elegidos = azar.sample(todos, min(cuantos, len(todos)))
    fallos = []
    for directorio, ficha in elegidos:
        try:
            crudo = (directorio / f"{ficha['clave']}.eml").read_bytes()
            if len(crudo) != ficha["bytes"] or (
                    "sha256" in ficha and hashlib.sha256(crudo).hexdigest() != ficha["sha256"]):
                raise ValueError("no coincide con lo que se copió")
            cc.cabeceras(crudo)
        except (OSError, ValueError, KeyError):
            fallos.append(ficha["clave"])
    return {"revisados": len(elegidos), "fallos": len(fallos),
            "fecha": datetime.now().isoformat(timespec="seconds")}


def toca_ensayo(buzon, ahora=None):
    ultimo = (buzon.get("ensayo") or {}).get("fecha")
    if (buzon.get("ensayo") or {}).get("fallos"):  # quizá la copia ya lo ha reparado
        return True
    return not ultimo or (ahora or datetime.now()) - datetime.fromisoformat(ultimo) > timedelta(days=30)


# --- cambios raros -----------------------------------------------------------
def cambio_raro(antes, ahora, solo_grandes=False):
    """Un texto si el buzón ha cambiado de golpe; None si es normal."""
    if antes is None or antes < 10:
        return None
    perdidos = antes - ahora
    normal = not solo_grandes and antes >= 100
    if perdidos > antes * 0.5 or normal and perdidos >= max(50, antes * 0.2):
        return (f"Han desaparecido {antes - ahora} correos del servidor de golpe "
                f"(de {antes} a {ahora}). Siguen en tu copia.")
    if normal and ahora - antes >= max(1000, antes * 0.5):
        return f"Han entrado {ahora - antes} correos de golpe (de {antes} a {ahora})."
    return None


# --- previsión de disco ------------------------------------------------------
def llenado(historiales, libre, ahora=None):
    """La fecha en que se llenaría el disco al ritmo de las últimas semanas, o None."""
    ahora = ahora or datetime.now()
    ritmo = 0.0  # bytes al día
    for sucesos in historiales:
        puntos = sorted((datetime.fromisoformat(s["fecha"]), s["bytes"]) for s in sucesos
                        if s.get("tipo") == "copia" and s.get("estado") == "bien" and s.get("bytes")
                        and ahora - datetime.fromisoformat(s["fecha"]) < timedelta(days=90))
        if len(puntos) < 2 or puntos[-1][0] - puntos[0][0] < timedelta(days=14):
            continue
        ritmo += max(0, puntos[-1][1] - puntos[0][1]) / (puntos[-1][0] - puntos[0][0]).total_seconds() * 86400
    if not ritmo or libre is None:
        return None
    dias = libre / ritmo
    return (ahora + timedelta(days=dias)).date().isoformat() if dias < 730 else None


# --- límite de velocidad -----------------------------------------------------
def en_franja(desde, hasta, ahora=None):
    """Sin horas, siempre. La franja puede cruzar la medianoche."""
    if not desde or not hasta or desde == hasta:
        return True
    hora = (ahora or datetime.now()).strftime("%H:%M")
    return desde <= hora < hasta if desde < hasta else hora >= desde or hora < hasta


class Freno:
    """Reparte entre todas las conexiones un máximo de KB por segundo."""

    def __init__(self, kbs, desde="", hasta=""):
        self.kbs, self.desde, self.hasta = kbs, desde, hasta
        self.libre = 0.0
        self.cerrojo = threading.Lock()

    def pasa(self, octetos, parar=None):
        if not self.kbs or not en_franja(self.desde, self.hasta):
            return
        with self.cerrojo:
            self.libre = max(time.monotonic(), self.libre) + octetos / (self.kbs * 1000)
            hasta = self.libre
        while (queda := hasta - time.monotonic()) > 0:
            if parar and parar():
                raise cc.Cancelado()
            time.sleep(min(queda, 0.2))


# --- adjuntos grandes --------------------------------------------------------
def grandes(carpeta, cuantos=50, minimo=1_000_000):
    """Los correos que más ocupan de la copia."""
    candidatos = []
    for meta in nas.metas(Path(carpeta)):
        nombre = buscar.nombre_de_carpeta(meta)
        candidatos += [(f["bytes"], meta.parent, nombre, f) for f in cc.leer_indice(meta.parent).values()
                       if f["bytes"] >= minimo]
    candidatos.sort(key=lambda c: c[0], reverse=True)
    salida, vistos = [], set()
    for octetos, directorio, nombre, ficha in candidatos:
        if len(salida) == cuantos:
            break
        huella = ficha.get("sha256") or (directorio, ficha["clave"])
        if huella in vistos:  # el mismo correo en dos carpetas
            continue
        vistos.add(huella)
        try:
            mensaje = email.message_from_bytes(
                (directorio / f"{ficha['clave']}.eml").read_bytes(), policy=email.policy.default)
        except Exception:  # el analizador falla con algunos; se enseña sin adjuntos
            mensaje = None
        cab = ficha.get("cab") or {}
        try:
            adjuntos = [p.get_filename() or "sin nombre" for p in mensaje.iter_attachments()]
        except Exception:
            adjuntos = []
        salida.append({"dir": directorio.relative_to(carpeta).as_posix(), "carpeta": nombre, "clave": ficha["clave"],
                       "bytes": octetos, "de": cab.get("de", ""), "asunto": cab.get("asunto", ""),
                       "adjuntos": adjuntos})
    return salida


RESERVADOS = re.compile(r"^(CON|PRN|AUX|NUL|COM\d|LPT\d)$", re.I)


def nombre_seguro(nombre):
    """El nombre de un adjunto lo escribe quien manda el correo: sin rutas ni trampas."""
    limpio = re.sub(r'[<>:"/\\|?*\x00-\x1f]|[‎‏‪-‮⁦-⁩]', "_", str(nombre or ""))
    limpio = limpio.strip(" .") or "adjunto"
    base, punto, ext = limpio.rpartition(".")
    if not punto:
        base, ext = limpio, ""
    base = base[:80] or "adjunto"
    if RESERVADOS.match(base.split(".")[0].strip()):
        base = "_" + base
    return base + (punto and "." + ext[:12])


def sin_pisar(ruta):
    n, libre = 2, ruta
    while libre.exists():
        libre = ruta.with_name(f"{ruta.stem} ({n}){ruta.suffix}")
        n += 1
    return libre


def sacar_adjuntos(correos, destino):
    """correos: rutas .eml. Devuelve (archivos guardados, correos que no se pudieron leer)."""
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    hechos, fallos = 0, 0
    for ruta in correos:
        try:
            mensaje = email.message_from_bytes(ruta.read_bytes(), policy=email.policy.default)
            for parte in mensaje.iter_attachments():
                if parte.get_content_maintype() == "message":
                    datos = parte.get_content().as_bytes()
                    nombre = parte.get_filename() or "correo.eml"
                else:
                    datos = parte.get_payload(decode=True)
                    nombre = parte.get_filename()
                if datos is None:
                    continue
                archivo = sin_pisar(destino / nombre_seguro(nombre))
                archivo.write_bytes(datos)
                marcar_de_internet(archivo)
                hechos += 1
        except Exception:
            fallos += 1
    return hechos, fallos


def marcar_de_internet(ruta):
    """Como hacen Outlook y el navegador: Windows avisa antes de abrirlo."""
    try:
        with open(f"{ruta}:Zone.Identifier", "w", encoding="ascii") as marca:
            marca.write("[ZoneTransfer]\r\nZoneId=3\r\n")
    except OSError:
        pass  # los discos FAT no lo admiten


# --- cuánto conservar de lo que ya no está en el servidor --------------------
PLAZOS = (0, 3, 6, 12, 24)  # meses; 0 es para siempre
def _dar_de_baja(directorio, claves):
    """Primero el índice: un corte deja un archivo de más, no una falta."""
    with (directorio / "indice.jsonl").open("a", encoding="utf-8") as salida:
        salida.write("\n" + "".join(json.dumps({"clave": k, "baja": True, "caducado": True}) + "\n"
                                    for k in claves))
        salida.flush()
        os.fsync(salida.fileno())
    for k in claves:
        (directorio / f"{k}.eml").unlink(missing_ok=True)


def rotar(carpeta, meses, ahora=None, quitar=False, segunda=None):
    """Apunta desde cuándo falta cada correo en el servidor y cuenta los que pasan
    del plazo. La copia de este ordenador nunca se borra sola: solo con quitar=True,
    que se pide a mano. segunda: la carpeta de este buzón en la segunda copia, si
    además hay que quitarlos de allí. Lo liberado con el programa no vence nunca.
    Devuelve (correos, bytes) vencidos."""
    ahora = ahora or datetime.now()
    hoy = ahora.date().isoformat()
    limite = (ahora - timedelta(days=meses * 30.44)).date().isoformat() if meses else None
    cuantos = octetos = 0
    for meta in nas.metas(Path(carpeta)):
        directorio = meta.parent
        try:
            presentes = set(json.loads((directorio / "presentes.json").read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            continue  # sin saber qué hay en el servidor, no se toca nada
        try:
            antes = dict(json.loads((directorio / "idos.json").read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            antes = {}
        indice = cc.leer_indice(directorio)
        liberados = set(cc.anotados_como_liberados(directorio))
        idos = {k: str(antes.get(k) or hoy)
                for k in indice if k not in presentes and k not in liberados}
        vencidos = [k for k, desde in idos.items() if limite and desde <= limite]
        cuantos += len(vencidos)
        octetos += sum(indice[k]["bytes"] for k in vencidos)
        if quitar and vencidos:
            if segunda and (Path(segunda) / directorio.relative_to(carpeta).as_posix() / "indice.jsonl").is_file():
                _dar_de_baja(Path(segunda) / directorio.relative_to(carpeta).as_posix(), vencidos)
            _dar_de_baja(directorio, vencidos)
            for k in vencidos:
                del idos[k]
        if idos != antes:
            cc.escribir_json(directorio / "idos.json", idos)
    return cuantos, octetos
