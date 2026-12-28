"""Liberar espacio: borrar del servidor correo que ya está en la copia.

Es la única parte de la app que borra algo del servidor. Reglas:
- solo se borra lo que el usuario vio contado al confirmar, y que sigue pasando el filtro;
- justo antes, cada archivo de la copia se lee, se compara con su huella y se fuerza
  al disco, y cada correo se vuelve a bajar entero: tiene que ser idéntico;
- solo «UID EXPUNGE» de esos correos. Sin UIDPLUS no se borra; nunca EXPUNGE ni CLOSE;
- antes de borrar se anota en liberados.jsonl, para poder devolverlos;
- nunca se borran carpetas, y ningún fallo se reintenta a ciegas."""
import hashlib
import imaplib
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import buscar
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


def direccion(de):
    """La dirección de un «De:», en minúsculas; vacía si no se sabe. La última
    entre ángulos: el nombre visible puede llevar otra para despistar."""
    de = de[-1000:]  # uno enorme y retorcido dejaría el programa colgado
    angulos = re.findall(r"<([^<>\s]+@[^<>\s]+)>", de)
    sueltas = angulos or re.findall(r"[^\s<>,;:()\[\]\"']+@[^\s<>,;:()\[\]\"']+", de)
    return sueltas[-1].casefold() if sueltas else ""


def remitentes(carpeta, indice, claves):
    """{clave: dirección} según la copia; las copias antiguas se leen una vez."""
    mirar = [(c, indice[c], False) for c in claves if c in indice]
    with ThreadPoolExecutor(16) as hilos:
        cabeceras = buscar._de_la_carpeta(carpeta, mirar, hilos)
    return {c: direccion(str(d.get("de", ""))) if d else ""
            for (c, _, _), d in zip(mirar, cabeceras)}


def inventario(origen):
    """Lo que hay en el servidor según la última copia, sin conectarse.

    Cada correo es [instante o None, bytes, leído, destacado, clave, remitente]."""
    salida = []
    for meta in sorted(origen.glob("*/carpeta.json")):
        datos = _leer_json(meta, None)
        if (not datos or datos.get("uso") in NO_SE_PUEDE
                or AJENAS.match(str(datos.get("nombre_imap", "")))):
            continue
        indice = cc.leer_indice(meta.parent)
        marcas = _leer_json(meta.parent / "marcas.json", {})
        correos = []
        presentes = _leer_json(meta.parent / "presentes.json", [])
        de = remitentes(meta.parent, indice, presentes)
        for clave in presentes:
            ficha = indice.get(clave)
            if not ficha:
                continue
            flags = str(marcas.get(clave, ficha["flags"])).lower().split()
            momento = cc.instante(str(ficha["fecha"]))
            correos.append([momento if isinstance(momento, float) else None, ficha["bytes"],
                            "\\seen" in flags, "\\flagged" in flags, clave, de.get(clave, "")])
        nombre = cc.utf7_imap(str(datos.get("nombre_imap", meta.parent.name)))
        nombre = "Entrada" if nombre.upper() == "INBOX" else re.sub(r"(?i)^INBOX[./]", "", nombre)
        borradores = (datos.get("uso") == "\\drafts"
                      or bool(re.search(r"(?i)draft|borrador|esborrany|brouillon|entw(u|ü)rf|bozze|rascunho", nombre)))
        salida.append({"dir": meta.parent.name, "nombre": nombre, "borradores": borradores,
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
    remitente = datos.get("remitente") or ""
    # un filtro que no se entiende no puede ampliar el borrado: «solo espacios» no es «cualquiera»
    if not isinstance(remitente, str) or (remitente and not remitente.strip()):
        raise ValueError("remitente no válido")
    return {"todos": todos, "antes": None if todos else float(antes),
            "carpetas": {str(c) for c in datos.get("carpetas") or ()},
            "solo_leidos": datos.get("solo_leidos") is True,
            "conservar_destacados": datos.get("conservar_destacados") is not False,
            "minimo": max(0, int(datos.get("minimo") or 0)),
            "remitente": remitente.strip().casefold()}


def pasa(f, momento, leido, destacado, octetos, remitente=""):
    if f["remitente"] and remitente != f["remitente"]:
        return False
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
            claves = {c[4] for c in carpeta["correos"] if pasa(f, c[0], c[2], c[3], c[1], c[5])}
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


def _seguros(buzon, carpeta, claves, f, validez, presentes, vistas, parar=None):
    """(uid, clave, ficha) de lo que se puede borrar, y cuántos se dejan por dudas."""
    indice = cc.leer_indice(carpeta)
    with (carpeta / "indice.jsonl").open("rb+") as archivo:
        os.fsync(archivo.fileno())
    uids = [u for u in presentes if f"{validez}-{u}" in claves]
    fichas = buzon.fichas(uids) if uids else {}
    # el remitente sale de la copia; más abajo se comprueba que es el mismo correo
    de = remitentes(carpeta, indice, [f"{validez}-{u}" for u in uids]) if f["remitente"] else {}
    candidatos = []
    for uid in uids:
        clave = f"{validez}-{uid}"
        ahora, ficha = fichas.get(uid), indice.get(clave)
        if not ahora or not ficha:
            continue
        if vistas is not None and vistas.get((carpeta.name, clave)) != ficha.get("sha256"):
            continue  # no es el correo que el usuario vio contado
        flags = ahora["flags"].lower().split()  # las marcas de este momento, no las de la copia
        momento = cc.instante(ahora["fecha"])
        momento = momento if isinstance(momento, float) else None
        if pasa(f, momento, "\\seen" in flags, "\\flagged" in flags, ficha["bytes"],
                de.get(clave, "")):
            candidatos.append((uid, clave, ficha, ahora))
    with ThreadPoolExecutor(16) as hilos:
        sanos = list(hilos.map(lambda c: _asegurar(carpeta, c[2]), candidatos))
    seguros, dudosos = [], 0
    marcas = _leer_json(carpeta / "marcas.json", {})
    marcas.update({clave: ahora["flags"] for _, clave, _, ahora in candidatos})
    cc.escribir_json(carpeta / "marcas.json", marcas)  # las de ahora, para devolverlos igual
    # y antes de borrar se baja cada uno entero: tiene que ser, byte a byte, el de la copia.
    # Una copia más corta de lo que declara el servidor puede estar cortada.
    dignos = [c for c, sano in zip(candidatos, sanos)
              if sano and (c[3]["tamano"] or 0) <= c[2]["bytes"]]
    iguales = set()
    for grupo in cc.lotes([c[0] for c in dignos], fichas):
        if parar and parar():
            return [], 0
        cuerpos = buzon.lote(grupo)
        clave_de = {u: f"{validez}-{u}" for u in grupo}
        iguales |= {u for u in grupo if u in cuerpos
                    and hashlib.sha256(cuerpos[u]).hexdigest() == indice[clave_de[u]].get("sha256")}
    for uid, clave, ficha, _ in candidatos:
        sano = uid in iguales
        # quién lo manda se vuelve a mirar en el propio correo, no en lo anotado
        if sano and f["remitente"]:
            mio = buscar._o_nada(carpeta / f"{clave}.eml") or {}
            sano = direccion(str(mio.get("de", ""))) == f["remitente"]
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


def _estados(carpeta):
    """clave -> lo último que se anotó de ella."""
    salida = {}
    try:
        texto = (carpeta / "liberados.jsonl").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return salida
    for linea in texto.splitlines():
        try:
            anotado = json.loads(linea)
            salida[anotado["clave"]] = {"lote": str(anotado["lote"]), "estado": anotado["estado"]}
        except (ValueError, KeyError, TypeError):
            continue
    return salida


def _a_medias(carpeta, validez):
    """UID que se pidió borrar y no consta que se borraran."""
    return [int(c.split("-")[1]) for c, a in _estados(carpeta).items()
            if a["estado"] == "pendiente" and c.split("-")[0] == str(validez)]


def _repasar(buzon, carpeta, imap, validez, presentes):
    """Si un corte dejó correos marcados para borrar, se desmarcan."""
    uids = sorted(set(_a_medias(carpeta, validez)) & set(presentes))
    if not uids:
        return
    marcados = [u for u, d in buzon.fichas(uids).items() if "\\deleted" in d["flags"].lower()]
    if marcados:
        _reabrir_para_escribir(buzon, imap, validez)
        _desmarcar(buzon, marcados)


def reparar(buzon, origen):
    """Antes de copiar: quita la marca de borrado que dejó un «Liberar espacio» cortado.

    Solo mira lo que la app anotó como pendiente; si no hay nada, no pregunta nada al
    servidor. Nunca borra. Devuelve cuántos correos se han desmarcado."""
    hechos = 0
    for anotados in sorted(origen.glob("*/liberados.jsonl")):
        carpeta = anotados.parent
        estados = _estados(carpeta)
        if not any(a["estado"] == "pendiente" for a in estados.values()):
            continue
        datos = _leer_json(carpeta / "carpeta.json", {})
        imap = datos.get("nombre_imap") if isinstance(datos, dict) else None
        if not imap:
            continue
        validez, presentes = buzon.examinar(imap)
        uids = _a_medias(carpeta, validez) if validez else []
        if not uids:
            continue  # la carpeta se renumeró: esos números ya no dicen qué correo es
        siguen = sorted(set(uids) & set(presentes))
        marcados = [u for u, d in buzon.fichas(siguen).items()
                    if "\\deleted" in d["flags"].lower()] if siguen else []
        if marcados:
            _reabrir_para_escribir(buzon, imap, validez)
            hecho = _desmarcar(buzon, marcados)
            buzon.carpeta = None  # quedó abierta para escribir: la copia solo lee
            if not hecho:
                continue  # sigue pendiente: se volverá a intentar
            hechos += len(marcados)
        # ya se sabe cómo quedó cada uno: no se vuelve a preguntar
        for uid in uids:
            clave = f"{validez}-{uid}"
            _anotar(carpeta, [clave], estados[clave]["lote"],
                    "sigue" if uid in set(siguen) else "borrado")
    return hechos


def _tope(buzon):
    """Hasta qué cambio conoce el servidor esta carpeta (CONDSTORE), o None."""
    _, datos = buzon.m.response("HIGHESTMODSEQ")
    texto = (datos[-1] or b"").strip() if datos else b""
    return int(texto) if texto.isdigit() else None


def _marcar(buzon, tramo, tope):
    """Marca para borrar lo que nadie haya tocado desde que se comprobó. Devuelve
    (marcados, tocados): a los tocados el servidor no les pone la marca."""
    conjunto = ",".join(str(t[0]) for t in tramo)
    condicion = () if tope is None else (f"(UNCHANGEDSINCE {tope})",)
    buzon.m.response("MODIFIED")  # que no quede el de una orden anterior
    estado, _ = buzon.m.uid("STORE", conjunto, *condicion, "+FLAGS.SILENT", r"(\Deleted)")
    # el rechazo llega como código de respuesta, no entre los datos de la orden
    _, avisados = buzon.m.response("MODIFIED")
    tocados = set()
    for trozo in b",".join(d for d in avisados or [] if d).split(b","):
        desde, _, hasta = trozo.partition(b":")
        if desde.isdigit():
            tocados.update(range(int(desde), int(hasta if hasta.isdigit() else desde) + 1))
    if estado != "OK" and not tocados:
        raise RuntimeError("el servidor no deja marcar los correos")
    return ([t for t in tramo if t[0] not in tocados], [t for t in tramo if t[0] in tocados])


def _anotar_borrados(carpeta, tramo, siguen, lote, balance):
    fuera = [t for t in tramo if t[0] not in siguen]
    idos = {c for _, c, _ in fuera}
    balance["borrados"] += len(fuera)
    balance["bytes"] += sum(t[2]["bytes"] for t in fuera)
    _anotar(carpeta, [c for _, c, _ in fuera], lote, "borrado")
    cc.escribir_json(carpeta / "presentes.json", [
        c for c in _leer_json(carpeta / "presentes.json", []) if c not in idos])


def liberar(buzon, origen, claves, f, progreso=None, parar=None, vistas=None):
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
            buzon.m.response("HIGHESTMODSEQ")
            validez, presentes = buzon.examinar(imap)
            tope = _tope(buzon)  # antes de mirar: lo que cambie después se rechaza
            seguros, dudosos = _seguros(buzon, carpeta, claves[directorio], f, validez,
                                        presentes, vistas, parar)
            if parar and parar():
                balance["parado"] = True
                break
            balance["dudosos"] += dudosos
            if not seguros:
                continue
            # ahora sí, para escribir; y que siga siendo la misma carpeta
            buzon.carpeta = None
            estado, _ = buzon.m.select(cc.comillas(datos["nombre_imap"]))
            if estado != "OK" or buzon._validez() != validez:
                raise RuntimeError("la carpeta ha cambiado en el servidor")
            for i in range(0, len(seguros), LOTE):
                if parar and parar():
                    balance["parado"] = True
                    break
                tramo = seguros[i:i + LOTE]
                _anotar(carpeta, [c for _, c, _ in tramo], lote, "pendiente")
                pedido = tramo  # desde aquí, hasta comprobarlo, no se sabe cómo ha quedado
                tramo, tocados = _marcar(buzon, tramo, tope)
                if tocados:
                    balance["dudosos"] += len(tocados)
                    _anotar(carpeta, [c for _, c, _ in tocados], lote, "sigue")
                pedido = tramo
                if not tramo:
                    continue
                uids = [u for u, _, _ in tramo]
                conjunto = ",".join(map(str, uids))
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
