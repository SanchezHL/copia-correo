"""Liberar espacio: borrar del servidor correo que ya está en la copia.

Es la única parte de la app que borra algo del servidor. Reglas:
- solo se borra lo que el usuario vio contado al confirmar, y que sigue pasando el filtro;
- justo antes, cada archivo de la copia se lee, se compara con su huella y se fuerza
  al disco; si el servidor dice otro tamaño o fecha, se vuelve a bajar y se compara;
- solo «UID EXPUNGE» de esos correos. Sin UIDPLUS no se borra; nunca EXPUNGE ni CLOSE;
- antes de borrar se anota en liberados.jsonl, para poder devolverlos;
- nunca se borran carpetas, y ningún fallo se reintenta a ciegas."""
import archivo_nas as nas
import hashlib
import imaplib
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import copia_correo as cc

LOTE = 200
NO_SE_PUEDE = ("\\all",)  # «Todos» de Gmail y parecidos
AJENAS = re.compile(r"(?i)(virtual|shared|public|other users|shared folders)($|[./])")


class NoSePuede(Exception):
    """El servidor no permite borrar con seguridad. El mensaje es para el usuario."""


def _leer_json(ruta, si_no):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return si_no


def liberados(carpeta):
    """clave -> lote en que se pidió borrarla."""
    salida = {}
    try:
        lineas = (carpeta / "liberados.jsonl").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return salida
    for linea in lineas.splitlines():
        try:
            anotado = json.loads(linea)
            salida[anotado["clave"]] = str(anotado["lote"])
        except (ValueError, KeyError, TypeError):
            continue
    return salida


def inventario(origen):
    """Lo que hay en el servidor según la última copia, sin conectarse.

    Cada correo es [instante o None, bytes, leído, destacado, clave]."""
    salida = []
    for meta in sorted(nas.metas(origen)):
        datos = _leer_json(meta, None)
        if (not datos or datos.get("uso") in NO_SE_PUEDE
                or AJENAS.match(str(datos.get("nombre_imap", "")))):
            continue
        indice = cc.leer_indice(meta.parent)
        marcas = _leer_json(meta.parent / "marcas.json", {})
        correos = []
        for clave in _leer_json(meta.parent / "presentes.json", []):
            ficha = indice.get(clave)
            if not ficha:
                continue
            flags = str(marcas.get(clave, ficha["flags"])).lower().split()
            momento = cc.instante(str(ficha["fecha"]))
            correos.append([momento if isinstance(momento, float) else None, ficha["bytes"],
                            "\\seen" in flags, "\\flagged" in flags, clave])
        nombre = cc.utf7_imap(str(datos.get("nombre_imap", meta.parent.name)))
        nombre = "Entrada" if nombre.upper() == "INBOX" else re.sub(r"(?i)^INBOX[./]", "", nombre)
        borradores = (datos.get("uso") == "\\drafts"
                      or bool(re.search(r"(?i)draft|borrador|esborrany|brouillon|entw(u|ü)rf|bozze|rascunho", nombre)))
        salida.append({"partes": nas.segmentos(datos), "dir": meta.parent.relative_to(origen).as_posix(), "nombre": nombre, "borradores": borradores,
                       "correos": correos})
    salida.sort(key=lambda c: (c["nombre"] != "Entrada", c["nombre"].casefold()))
    return salida


def filtro(datos):
    """Comprueba lo que llega de la ventana. «Todos» hay que pedirlo expresamente:
    que falte la fecha nunca significa borrar todo."""
    todos = datos.get("todos") is True
    antes = datos.get("antes")
    if not todos and (not isinstance(antes, (int, float)) or isinstance(antes, bool)):
        raise ValueError("falta la fecha")
    return {"todos": todos, "antes": None if todos else float(antes),
            "carpetas": {str(c) for c in datos.get("carpetas") or ()},
            "solo_leidos": datos.get("solo_leidos") is True,
            "conservar_destacados": datos.get("conservar_destacados") is not False,
            "minimo": max(0, int(datos.get("minimo") or 0))}


def pasa(f, momento, leido, destacado, octetos):
    if octetos < f["minimo"]:
        return False
    if f["solo_leidos"] and not leido:
        return False
    if f["conservar_destacados"] and destacado:
        return False
    # sin fecha legible no se sabe si es antiguo: solo cae con «todos»
    return f["todos"] or (momento is not None and momento < f["antes"])


def elegidos(origen, f):
    """{directorio: {claves}}: la lista cerrada de lo que se puede llegar a borrar."""
    salida = {}
    for carpeta in inventario(origen):
        if carpeta["dir"] in f["carpetas"]:
            claves = {c[4] for c in carpeta["correos"] if pasa(f, c[0], c[2], c[3], c[1])}
            if claves:
                salida[carpeta["dir"]] = claves
    return salida


def capacidades(buzon):
    try:
        _, datos = buzon.m.capability()
    except (imaplib.IMAP4.error, *cc.CORTES):
        return set()
    return set(b" ".join(d for d in datos if d).upper().split())


def cuota(buzon):
    """(ocupado, límite) en bytes, o None si el servidor no lo dice."""
    if b"QUOTA" not in capacidades(buzon):
        return None
    try:
        estado, datos = buzon.m.getquotaroot("INBOX")
    except (imaplib.IMAP4.error, *cc.CORTES):
        return None
    texto = b" ".join(d for parte in datos for d in (parte or []) if isinstance(d, bytes))
    m = re.search(rb"STORAGE (\d+) (\d+)", texto)
    if estado != "OK" or not m or not int(m[2]):
        return None
    return int(m[1]) * 1024, int(m[2]) * 1024


def comprobar_servidor(buzon):
    caps = capacidades(buzon)
    if b"X-GM-EXT-1" in caps:
        raise NoSePuede("En Gmail no se puede liberar espacio desde aquí: sus etiquetas "
                        "comparten los mismos correos. Hazlo desde Gmail.")
    if b"UIDPLUS" not in caps:
        raise NoSePuede("Este servidor no permite borrar correos concretos con seguridad, "
                        "así que no se borra nada.")


def _asegurar(carpeta, ficha):
    """El archivo está entero, es el que se copió y ha llegado al disco."""
    ruta = carpeta / f"{ficha['clave']}.eml"
    try:
        with ruta.open("rb+") as archivo:  # rb+: Windows solo vuelca si se puede escribir
            cuerpo = archivo.read()
            os.fsync(archivo.fileno())
    except OSError:
        return False
    return (len(cuerpo) == ficha["bytes"]
            and hashlib.sha256(cuerpo).hexdigest() == ficha.get("sha256"))


def _anotar(carpeta, claves, lote, estado):
    with (carpeta / "liberados.jsonl").open("a", encoding="utf-8") as salida:
        salida.write("\n" + "".join(
            json.dumps({"clave": c, "lote": lote, "estado": estado}) + "\n" for c in claves))
        salida.flush()
        os.fsync(salida.fileno())


def _quedan(buzon, uids):
    """Cuáles de esos siguen en la carpeta abierta."""
    estado, datos = buzon.m.uid("SEARCH", "ALL")
    if estado != "OK":
        raise RuntimeError("no se puede comprobar el borrado")
    ahora = {int(u) for u in b" ".join(d for d in datos if d).split()}
    return ahora & set(uids)


def _seguros(buzon, carpeta, claves, f, validez, presentes, vistas, directorio=None):
    """(uid, clave, ficha) de lo que se puede borrar, y cuántos se dejan por dudas."""
    indice = cc.leer_indice(carpeta)
    with (carpeta / "indice.jsonl").open("rb+") as archivo:
        os.fsync(archivo.fileno())
    uids = [u for u in presentes if f"{validez}-{u}" in claves]
    fichas = buzon.fichas(uids) if uids else {}
    candidatos = []
    for uid in uids:
        clave = f"{validez}-{uid}"
        ahora, ficha = fichas.get(uid), indice.get(clave)
        if not ahora or not ficha:
            continue
        if vistas is not None and vistas.get((directorio, clave)) != ficha.get("sha256"):
            continue  # no es el correo que el usuario vio contado
        flags = ahora["flags"].lower().split()  # las marcas de este momento, no las de la copia
        momento = cc.instante(ahora["fecha"])
        momento = momento if isinstance(momento, float) else None
        if pasa(f, momento, "\\seen" in flags, "\\flagged" in flags, ficha["bytes"]):
            candidatos.append((uid, clave, ficha, ahora))
    with ThreadPoolExecutor(16) as hilos:
        sanos = list(hilos.map(lambda c: _asegurar(carpeta, c[2]), candidatos))
    seguros, dudosos = [], 0
    marcas = _leer_json(carpeta / "marcas.json", {})
    marcas.update({clave: ahora["flags"] for _, clave, _, ahora in candidatos})
    cc.escribir_json(carpeta / "marcas.json", marcas)  # las de ahora, para devolverlos igual
    for (uid, clave, ficha, ahora), sano in zip(candidatos, sanos):
        if sano:
            cuerpo = buzon.mensaje(uid)
            sano = (cuerpo is not None and ahora["tamano"] == len(cuerpo)
                    and hashlib.sha256(cuerpo).hexdigest() == ficha["sha256"])
        if sano:
            seguros.append((uid, clave, ficha))
        else:
            dudosos += 1
    return seguros, dudosos


def virtual(buzon, nombre):
    """Vistas sobre otras carpetas y carpetas de otras personas: ahí no se borra."""
    return (nombre in buzon.virtuales or buzon.usos.get(nombre) in NO_SE_PUEDE
            or bool(AJENAS.match(nombre)))


def _reabrir_para_escribir(buzon, nombre, validez):
    buzon.roto = True
    buzon.carpeta = None
    buzon._reabrir()
    if buzon.m.select(cc.comillas(nombre))[0] != "OK" or buzon._validez() != validez:
        raise RuntimeError("la carpeta ha cambiado en el servidor")


def _desmarcar(buzon, uids):
    estado, _ = buzon.m.uid("STORE", ",".join(map(str, uids)), "-FLAGS.SILENT", r"(\Deleted)")
    return estado == "OK"


def _a_medias(carpeta, validez):
    """UID que se pidió borrar y no consta que se borraran."""
    estados = {}
    try:
        texto = (carpeta / "liberados.jsonl").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    for linea in texto.splitlines():
        try:
            anotado = json.loads(linea)
            estados[anotado["clave"]] = anotado["estado"]
        except (ValueError, KeyError, TypeError):
            continue
    return [int(c.split("-")[1]) for c, e in estados.items()
            if e == "pendiente" and c.split("-")[0] == str(validez)]


def _repasar(buzon, carpeta, imap, validez, presentes):
    """Si un corte dejó correos marcados para borrar, se desmarcan."""
    uids = sorted(set(_a_medias(carpeta, validez)) & set(presentes))
    if not uids:
        return
    marcados = [u for u, d in buzon.fichas(uids).items() if "\\deleted" in d["flags"].lower()]
    if marcados:
        _reabrir_para_escribir(buzon, imap, validez)
        _desmarcar(buzon, marcados)


def _anotar_borrados(carpeta, tramo, siguen, lote, balance):
    fuera = [t for t in tramo if t[0] not in siguen]
    idos = {c for _, c, _ in fuera}
    balance["borrados"] += len(fuera)
    balance["bytes"] += sum(t[2]["bytes"] for t in fuera)
    _anotar(carpeta, [c for _, c, _ in fuera], lote, "borrado")
    cc.escribir_json(carpeta / "presentes.json", [
        c for c in _leer_json(carpeta / "presentes.json", []) if c not in idos])


def _revision(m, uid, filtro, marcado=False):
    estado, datos = m.uid("FETCH", str(uid), "(UID FLAGS MODSEQ)")
    if estado != "OK":
        raise RuntimeError("No se pudieron comprobar las marcas")
    for linea in datos:
        if not linea or not isinstance(linea, bytes):
            continue
        if not re.search(rb"\bUID " + str(uid).encode() + rb"\b", linea):
            continue
        flags = re.search(rb"FLAGS \(([^)]*)\)", linea)
        revision = re.search(rb"MODSEQ \((\d+)\)", linea)
        if not flags or not revision:
            continue
        marcas = flags[1].lower().split()
        if ((b"\\deleted" in marcas) != marcado or b"\\draft" in marcas
                or (filtro["conservar_destacados"] and b"\\flagged" in marcas)
                or (filtro["solo_leidos"] and b"\\seen" not in marcas)):
            return None
        return revision[1].decode("ascii")
    raise RuntimeError("Sin MODSEQ verificable. Se conserva el correo")


def liberar(buzon, origen, claves, f, progreso=None, parar=None, vistas=None):
    if not (origen / "resumen.json").is_file():
        raise NoSePuede("Falta el resumen de la copia")
    with nas.escritor(origen):
        if not claves.keys() <= {m.parent.relative_to(origen).as_posix() for m in nas.metas(origen)}:
            raise ValueError("Carpeta de limpieza desconocida")
        if cc.verificar(origen, completa=True, parar=parar)[2]:
            raise NoSePuede("Repara la copia antes de liberar espacio")
        return _liberar(buzon, origen, claves, f, progreso, parar, vistas)


def _liberar(buzon, origen, claves, f, progreso, parar, vistas):
    """claves: lo que devolvió elegidos(). vistas: {(dir, clave): sha256} de lo que
    el usuario vio contado. Devuelve el balance."""
    comprobar_servidor(buzon)
    buzon.carpetas()
    lote = datetime.now().strftime("%Y%m%d%H%M%S%f")
    balance = {"lote": lote, "borrados": 0, "bytes": 0, "dudosos": 0, "problemas": [],
               "parado": False, "incierto": False}
    avance = {"hechos": 0, "total": sum(map(len, claves.values())), "carpeta": "", "bytes": 0}
    for directorio in sorted(claves):
        if parar and parar():
            balance["parado"] = True
            break
        carpeta = origen / directorio
        nombre = directorio
        pedido = imap = None
        validez = 0
        try:
            datos = json.loads((carpeta / "carpeta.json").read_text(encoding="utf-8"))
            nombre = cc.utf7_imap(datos["nombre_imap"])
            avance["carpeta"] = nombre
            imap = datos["nombre_imap"]
            if virtual(buzon, imap):
                continue
            validez, presentes = buzon.examinar(imap)  # solo lectura
            if not validez:
                raise RuntimeError("el servidor no identifica sus correos: no se borra nada")
            _repasar(buzon, carpeta, imap, validez, presentes)
            validez, presentes = buzon.examinar(imap)
            seguros, dudosos = _seguros(buzon, carpeta, claves[directorio], f, validez,
                                        presentes, vistas, directorio)
            balance["dudosos"] += dudosos
            if not seguros:
                continue
            # ahora sí, para escribir; y que siga siendo la misma carpeta
            buzon.carpeta = None
            estado, _ = buzon.m.select(cc.comillas(datos["nombre_imap"]))
            if estado != "OK" or buzon._validez() != validez:
                raise RuntimeError("la carpeta ha cambiado en el servidor")
            if b"CONDSTORE" not in capacidades(buzon):
                raise RuntimeError("Servidor sin CONDSTORE. Limpieza suspendida")
            for i in range(len(seguros)):
                if parar and parar():
                    balance["parado"] = True
                    break
                tramo = seguros[i:i + 1]
                revision = _revision(buzon.m, tramo[0][0], f)
                if revision is None:
                    balance["dudosos"] += 1
                    continue
                uids = [u for u, _, _ in tramo]
                conjunto = ",".join(map(str, uids))
                _anotar(carpeta, [c for _, c, _ in tramo], lote, "pendiente")
                pedido = tramo  # desde aquí, hasta comprobarlo, no se sabe cómo ha quedado
                buzon.m.response("MODIFIED")
                estado, _ = buzon.m.uid("STORE", conjunto, f"(UNCHANGEDSINCE {revision})",
                                        "+FLAGS.SILENT", r"(\Deleted)")
                if any(buzon.m.response("MODIFIED")[1] or []):
                    pedido = None
                    _anotar(carpeta, [tramo[0][1]], lote, "cancelado")
                    balance["dudosos"] += 1
                    continue
                if estado != "OK":
                    raise RuntimeError("el servidor no deja marcar los correos")
                if _revision(buzon.m, tramo[0][0], f, marcado=True) is None:
                    raise RuntimeError("Cambiaron las marcas durante la limpieza")
                if not _asegurar(carpeta, tramo[0][2]):
                    raise RuntimeError("Sin acceso a la copia verificada")
                estado, _ = buzon.m.uid("EXPUNGE", conjunto)
                if estado != "OK":
                    raise RuntimeError("el servidor no deja borrar los correos")
                siguen = _quedan(buzon, uids)
                if siguen:
                    raise RuntimeError("el servidor no ha borrado todo")
                _anotar_borrados(carpeta, tramo, siguen, lote, balance)
                pedido = None
                avance["hechos"] += len(tramo)
                avance["bytes"] = balance["bytes"]
                if progreso:
                    progreso(dict(avance))
        except imaplib.IMAP4.readonly:  # antes: para imaplib es un corte, y no lo es
            balance["problemas"].append(f"{nombre}: es de solo lectura, no se toca")
        except (RuntimeError, ValueError, KeyError, OSError, cc.ErrorDisco,
                imaplib.IMAP4.error, EOFError) as error:
            balance["problemas"].append(f"{nombre}: {error}")
            if pedido:
                try:  # contar lo que de verdad ha quedado y no dejar nada marcado
                    _reabrir_para_escribir(buzon, imap, validez)
                    siguen = _quedan(buzon, [t[0] for t in pedido])
                    _anotar_borrados(carpeta, pedido, siguen, lote, balance)
                    if siguen and not _desmarcar(buzon, sorted(siguen)):
                        raise RuntimeError("siguen marcados")
                except (RuntimeError, OSError, cc.ErrorDisco, imaplib.IMAP4.error, EOFError):
                    balance["incierto"] = True
                    balance["problemas"].append(
                        f"{nombre}: puede que se hayan borrado correos o quedado marcados. "
                        "Todos están en tu copia.")
            if isinstance(error, (*cc.CORTES, cc.ErrorDisco)):
                break  # sin conexión o sin disco no se sigue
    return balance
