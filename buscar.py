"""Buscar dentro de una copia. Las cabeceras las anota la copia en el índice; las
de copias antiguas se leen del .eml una vez y quedan en cabeceras.json (se puede
borrar). Nunca enseña el HTML de un correo, solo su texto."""
import base64
import email
import email.policy
import html
import json
import os
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import copia_correo as cc

GUARDAR_CABECERAS = True  # el programa de consulta no escribe en la copia
MAX_HTML = 500_000  # de ahí solo se enseñan 20.000 letras
_NOMBRE = re.compile(r"(/?)([a-zA-Z!?][a-zA-Z0-9]{0,20})")
_CABECERAS = {}  # (carpeta, clave) -> (sha256, datos); solo mientras la app está abierta


def _plano(texto):
    if texto.isascii():  # casi todo: no hay acentos que quitar
        return texto.lower()
    sin = unicodedata.normalize("NFKD", texto.casefold())
    # se miran los caracteres distintos, no uno a uno todo el texto
    return sin.translate({ord(c): None for c in set(sin) if unicodedata.combining(c)})


_OCULTO = ("style", "script", "head", "title")
_SALTO = ("p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6")


def _texto_de_html(codigo):
    """El texto de un correo HTML, recorriéndolo una sola vez. Ni expresiones
    regulares ni HTMLParser: con ambos, un correo preparado colgaba la app."""
    codigo = codigo[:MAX_HTML]
    primero, *comentados = codigo.split("<!--")
    codigo = primero + "".join(c.partition("-->")[2] for c in comentados)
    primero, *trozos = codigo.split("<")
    salida, oculto = [primero], 0
    for trozo in trozos:
        etiqueta, cierra, resto = trozo.partition(">")
        nombre = _NOMBRE.match(etiqueta)
        if not cierra or not nombre:  # un «<» que es texto
            if not oculto:
                salida.append("<" + trozo)
            continue
        final, nombre = nombre.group(1), nombre.group(2).lower()
        if nombre == "body":
            oculto = 0
        elif nombre in _OCULTO:
            oculto = max(0, oculto - 1) if final else oculto + 1
        elif nombre == "br" or (final and nombre in _SALTO):
            salida.append("\n")
        if not oculto:
            salida.append(resto)
    return html.unescape("".join(salida))


def _campo(mensaje, nombre):
    try:
        return " ".join(str(mensaje.get(nombre, "")).split())
    except Exception:  # hay cabeceras tan rotas que el analizador falla
        return ""


def _cabecera(ruta):
    with ruta.open("rb") as archivo:
        return cc.cabeceras(archivo.read(128 * 1024))


def _o_nada(ruta):
    try:
        return _cabecera(ruta)
    except OSError:
        return None


def _con_texto(datos):
    # una copia traída de fuera puede venir con la ficha a medias
    datos = {c: str(datos.get(c) or "") for c in ("de", "para", "copia", "asunto")}
    return {**datos, "_texto": _plano(" ".join(datos.values()))}


def _de_la_carpeta(carpeta, mirar, hilos):
    """Cabeceras de cada (clave, ficha, borrado): del índice, de la memoria o del .eml."""
    if all(isinstance(f.get("cab"), dict) for _, f, _ in mirar):
        return [_con_texto(f["cab"]) for _, f, _ in mirar]
    ruta = carpeta / "cabeceras.json"
    try:
        guardadas = json.loads(ruta.read_text(encoding="utf-8"))
        assert isinstance(guardadas, dict)
    except (OSError, ValueError, AssertionError):
        guardadas = {}
    listas, faltan = {}, []
    for clave, ficha, _ in mirar:
        huella = str(ficha.get("sha256"))
        visto = _CABECERAS.get((str(carpeta), clave))
        if visto and visto[0] == huella:
            listas[clave] = visto[1]
        elif isinstance(ficha.get("cab"), dict):
            listas[clave] = _con_texto(ficha["cab"])
        elif isinstance(guardadas.get(clave), dict) and guardadas[clave].get("sha256") == huella:
            listas[clave] = _con_texto(guardadas[clave]["cab"])
        else:
            faltan.append((clave, huella))
            continue
        _CABECERAS[(str(carpeta), clave)] = (huella, listas[clave])
    leidas = hilos.map(_o_nada, [carpeta / f"{clave}.eml" for clave, _ in faltan])
    nuevas = False
    for (clave, huella), datos in zip(faltan, leidas):
        if datos is None:
            continue
        guardadas[clave] = {"sha256": huella, "cab": datos}
        listas[clave] = _con_texto(datos)
        _CABECERAS[(str(carpeta), clave)] = (huella, listas[clave])
        nuevas = True
    if nuevas and GUARDAR_CABECERAS:
        try:
            cc.escribir_json(ruta, guardadas)
        except (OSError, cc.ErrorDisco):
            pass  # disco de solo lectura o lleno: se busca igual
    return [listas.get(clave) for clave, _, _ in mirar]


def nombre_de_carpeta(meta):
    try:
        nombre = cc.utf7_imap(json.loads(meta.read_text(encoding="utf-8"))["nombre_imap"])
    except (OSError, ValueError, KeyError, TypeError):
        nombre = meta.parent.name
    return "Entrada" if nombre.upper() == "INBOX" else re.sub(r"(?i)^INBOX[./]", "", nombre)


def _cuando(ficha):
    momento = cc.instante(str(ficha.get("fecha", "")))
    return momento if isinstance(momento, float) else 0.0


def _texto_de(crudo):
    """(texto, adjuntos) de un correo; el HTML, solo como texto."""
    m = email.message_from_bytes(crudo, policy=email.policy.default)
    cuerpo = m.get_body(preferencelist=("plain", "html"))
    texto = ""
    if cuerpo is not None:
        texto = cuerpo.get_content()
        if cuerpo.get_content_subtype() == "html":
            texto = _texto_de_html(texto)
    return texto, [p.get_filename() or "sin nombre" for p in m.iter_attachments()]


def _esta_dentro(ruta, huella, cabecera, palabras):
    """Las que no salen en remitente o asunto, ¿están en el texto?"""
    dentro = _TEXTOS.get((str(ruta), huella))
    if dentro is None:
        try:
            texto, adjuntos = _texto_de(ruta.read_bytes())
        except Exception:  # un correo roto no para la búsqueda
            return False
        dentro = _plano(" ".join([texto[:MAX_HTML], *adjuntos]))
        if _LETRAS[0] < MAX_LETRAS:  # con un tope, para no comerse la memoria
            _TEXTOS[(str(ruta), huella)] = dentro
            _LETRAS[0] += len(dentro)
    todo = cabecera + " " + dentro
    return all(p in todo for p in palabras)


_ADJUNTOS = {}  # (ruta, sha256) -> si lleva adjuntos


def _lleva_adjuntos(ruta, huella):
    visto = _ADJUNTOS.get((str(ruta), huella))
    if visto is None:
        try:
            crudo = ruta.read_bytes()
            # sin varias partes ni «attachment» no hace falta desmontarlo
            visto = bool((b"ultipart" in crudo or b"ttachment" in crudo) and _texto_de(crudo)[1])
        except Exception:  # un correo roto no para la búsqueda
            return False
        _ADJUNTOS[(str(ruta), huella)] = visto
    return visto


_A_LA_BASURA = re.compile(r"(?i)(^|[./])(trash|papelera|deleted( items| messages)?|elementos eliminados|junk|spam)$")


_LEIDAS = {}   # carpeta -> (firma, lo leído): no se relee lo que no ha cambiado
_TEXTOS = {}   # (carpeta, clave, sha256) -> texto llano, para buscar dentro
_LETRAS = [0]  # lo que ocupa _TEXTOS
MAX_LETRAS = 150_000_000


def _firma(carpeta):
    """Cambia si se ha copiado, borrado o movido algo en esa carpeta."""
    salida = []
    for ruta in (carpeta, carpeta / "indice.jsonl", carpeta / "presentes.json", carpeta / "carpeta.json"):
        try:
            estado = ruta.stat()
            salida.append((estado.st_mtime_ns, estado.st_size))
        except OSError:
            salida.append(None)
    return tuple(salida)


def _leer_una(meta):
    firma = _firma(meta.parent)
    guardado = _LEIDAS.get(str(meta.parent))
    if guardado and guardado[0] == firma:
        return guardado[1]
    indice = cc.leer_indice(meta.parent)
    try:
        presentes = set(json.loads((meta.parent / "presentes.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        presentes = None
    siguen = {f.get("sha256") for k, f in indice.items() if k in (presentes or ())} - {None}
    try:
        datos = json.loads(meta.read_text(encoding="utf-8"))
        basura = (datos.get("uso") in ("\\trash", "\\junk")
                  or bool(_A_LA_BASURA.search(cc.utf7_imap(str(datos.get("nombre_imap", ""))))))
    except (OSError, ValueError, AttributeError):
        basura = False
    try:  # de una vez: preguntar archivo por archivo es muy lento en un NAS
        estan = set(os.listdir(meta.parent))
    except OSError:
        estan = set()
    for ficha in indice.values():
        ficha["_cuando"] = _cuando(ficha)
    leida = (indice, presentes, siguen, basura, estan)
    _LEIDAS[str(meta.parent)] = (firma, leida)
    return leida


CATALOGO = lambda origen: None  # el programa de consulta pone el índice publicado


def _leer_carpetas(origen):
    catalogo = CATALOGO(origen)
    return catalogo.carpetas(origen) if catalogo else _de_los_archivos(origen)


def _de_los_archivos(origen):
    """[(meta, índice, [(clave, ficha, borrado)], archivos)] de lo que se enseña.

    «Borrado» es lo que en la última copia ya no estaba en el buzón. Lo movido a otra
    carpeta no lo está: sale solo donde está ahora. La papelera y el spam no cuentan."""
    leidas = [(meta, _leer_una(meta)) for meta in sorted(origen.glob("*/carpeta.json"))]
    siguen_en_el_buzon = set()
    for _, (_, _, siguen, basura, _) in leidas:
        if not basura:
            siguen_en_el_buzon |= siguen
    salida = []
    for meta, (indice, presentes, siguen, _, estan) in leidas:
        fuera = siguen | siguen_en_el_buzon
        salida.append((meta, indice,
                       [(k, f, presentes is not None and k not in presentes) for k, f in indice.items()
                        if presentes is None or k in presentes or f.get("sha256") not in fuera],
                       estan))
    return salida


def buscar(origen, texto="", carpeta="", borrados=False, limite=100, dentro=False,
           vigente=lambda: True, adjuntos=False, anio=0):
    """Los correos cuyo remitente, destinatario o asunto (y, con «dentro», también el
    texto) tienen todas las palabras. «vigente» deja abandonar una búsqueda vieja."""
    with ThreadPoolExecutor(16) as hilos:  # abrir es lo lento: el antivirus mira cada archivo
        return _buscar(origen, texto, carpeta, borrados, limite, dentro, vigente, hilos, adjuntos, anio)


def _buscar(origen, texto, carpeta, borrados, limite, dentro, vigente, hilos, adjuntos, anio):
    palabras = _plano(texto).split()
    catalogo = CATALOGO(origen)
    coinciden = (catalogo.buscar_ids(palabras, dentro=dentro)
                 if (catalogo and palabras and hasattr(catalogo, "buscar_ids")) else None)
    hallados, carpetas, borrados_vistos, anios = [], [], set(), set()
    for meta, indice, mirar, estan in _leer_carpetas(origen):
        directorio, nombre = meta.parent.name, nombre_de_carpeta(meta)
        carpetas.append({"id": directorio, "nombre": nombre, "n": len(mirar)})
        if carpeta and carpeta != directorio:
            continue
        if not carpeta:  # borrado de su carpeta y luego de la papelera: una sola vez
            unicos = []
            for clave, ficha, borrado in mirar:
                huella = ficha.get("sha256")
                if borrado and huella:
                    if huella in borrados_vistos:
                        continue
                    borrados_vistos.add(huella)
                unicos.append((clave, ficha, borrado))
            mirar = unicos
        if borrados:
            mirar = [m for m in mirar if m[2]]
        de_cada = {k: time.localtime(f["_cuando"]).tm_year if f["_cuando"] > 0 else 0 for k, f, _ in mirar}
        anios |= set(de_cada.values()) - {0}
        if anio:
            mirar = [m for m in mirar if de_cada[m[0]] == anio]
        if not vigente():
            break
        cabeceras = _de_la_carpeta(meta.parent, mirar, hilos)
        faltan = []
        for (clave, ficha, borrado), datos in zip(mirar, cabeceras):
            if not datos or f"{clave}.eml" not in estan:
                continue
            hallado = (ficha["_cuando"], directorio, nombre, clave, borrado, datos, ficha.get("sha256"))
            if coinciden is not None:
                if _ident(hallado) in coinciden:
                    hallados.append(hallado)
            elif all(p in datos["_texto"] for p in palabras):
                hallados.append(hallado)
            elif dentro:
                faltan.append(hallado)
        for i in range(0, len(faltan), 64):
            if not vigente():
                break
            tramo = faltan[i:i + 64]
            if catalogo:
                textos = catalogo.textos([_ident(h) for h in tramo])
                hallados += [h for h in tramo if all(p in h[5]["_texto"] + " " + textos.get(_ident(h), "")
                                                     for p in palabras)]
                continue
            hay = hilos.map(lambda h: _esta_dentro(meta.parent / f"{h[3]}.eml", h[6], h[5]["_texto"], palabras),
                            tramo)
            hallados += [h for h, si in zip(tramo, hay) if si]
    hallados.sort(key=lambda h: h[0], reverse=True)
    if adjuntos:
        con = catalogo.con_adjuntos() if catalogo else None
        llevan = ([_ident(h) in con for h in hallados] if catalogo else
                  hilos.map(lambda h: _lleva_adjuntos(origen / h[1] / f"{h[3]}.eml", h[6]), hallados))
        hallados = [h for h, si in zip(hallados, llevan) if si]
    return {"total": len(hallados), "anios": sorted(anios, reverse=True), "carpetas": carpetas, "correos": [
        {"dir": directorio, "carpeta": nombre, "clave": clave, "borrado": borrado,
         "fecha": datetime.fromtimestamp(momento).isoformat(timespec="minutes") if momento > 0 else "",
         "de": datos["de"], "asunto": datos["asunto"]}
        for momento, directorio, nombre, clave, borrado, datos, _ in hallados[:limite]]}


def _ident(hallado):
    """Con qué nombre guarda el índice publicado el texto de ese correo."""
    return hallado[6] or f"{hallado[1]}/{hallado[3]}"


def archivo(origen, carpeta, clave):
    """El .eml de ese correo, solo si la copia lo tiene anotado; si no, None."""
    catalogo = CATALOGO(origen)
    if not (catalogo and catalogo.tiene(carpeta, clave)):  # lo recién copiado aún no está en él
        if carpeta not in {m.parent.name for m in origen.glob("*/carpeta.json")}:
            return None
        if clave not in cc.leer_indice(origen / carpeta):
            return None
    ruta = origen / carpeta / f"{clave}.eml"
    return ruta if ruta.is_file() else None


MAX_VISTA = 2_000_000   # letras de HTML que se enseñan
MAX_IMAGENES = 8_000_000  # entre las incrustadas y las miniaturas de los adjuntos
_FIRMAS = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpeg"), (b"GIF8", "gif"))


def _como_imagen(datos):
    """«data:» de una imagen, mirando su contenido y no lo que dice ser. Nunca SVG."""
    tipo = next((t for firma, t in _FIRMAS if datos.startswith(firma)), "")
    if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
        tipo = "webp"
    return f"data:image/{tipo};base64,{base64.b64encode(datos).decode('ascii')}" if tipo else ""


def _contenido(parte):
    """(nombre, bytes) de un adjunto; un correo adjunto sale como .eml."""
    if parte.get_content_type() == "message/rfc822":
        return parte.get_filename() or "correo.eml", parte.get_content().as_bytes()
    if parte.get_content_maintype() == "message":  # los avisos de los rebotes
        return parte.get_filename() or "aviso.txt", parte.as_bytes()
    return parte.get_filename() or "sin nombre", parte.get_payload(decode=True) or b""


def adjunto(origen, carpeta, clave, n):
    """(nombre, bytes) del adjunto n de ese correo, o None."""
    ruta = archivo(origen, carpeta, clave)
    if not ruta or not isinstance(n, int) or n < 0:
        return None
    try:
        m = email.message_from_bytes(ruta.read_bytes(), policy=email.policy.default)
        for i, parte in enumerate(m.iter_attachments()):
            if i == n:
                return _contenido(parte)
    except Exception:
        pass
    return None


def _vista(m):
    """(html, {cid: imagen}, adjuntos). El HTML va sin limpiar: lo limpia la pantalla,
    con el analizador del navegador, y lo encierra en un marco sin permisos."""
    cuerpo = m.get_body(preferencelist=("html",))
    codigo = cuerpo.get_content()[:MAX_VISTA] if cuerpo is not None else ""
    queda, imagenes, adjuntos = MAX_IMAGENES, {}, []
    if "cid:" in codigo:
        for parte in m.walk():
            cid = str(parte.get("Content-ID", "")).strip(" <>")
            if cid and parte.get_content_maintype() == "image":
                datos = parte.get_payload(decode=True) or b""
                if len(datos) <= queda and (dibujo := _como_imagen(datos)):
                    imagenes[cid], queda = dibujo, queda - len(datos)
    for parte in m.iter_attachments():
        nombre, datos = _contenido(parte)
        dibujo = _como_imagen(datos) if len(datos) <= queda else ""
        queda -= len(datos) if dibujo else 0
        adjuntos.append({"nombre": nombre, "bytes": len(datos), "imagen": dibujo})
    return codigo, imagenes, adjuntos


def leer(origen, carpeta, clave):
    ruta = archivo(origen, carpeta, clave)
    if not ruta:
        return None
    crudo = ruta.read_bytes()
    texto, adjuntos, codigo, imagenes = "", [], "", {}
    try:
        texto = _texto_de(crudo)[0]
        codigo, imagenes, adjuntos = _vista(email.message_from_bytes(crudo, policy=email.policy.default))
    except Exception:
        texto = texto or "No se puede mostrar este correo. Ábrelo con «Abrir en mi programa de correo»."
    m = cc.cabecera_segura(crudo)
    return {"de": _campo(m, "From"), "para": _campo(m, "To"), "asunto": _campo(m, "Subject"),
            "fecha": _campo(m, "Date"), "adjuntos": adjuntos, "html": codigo, "imagenes": imagenes,
            "texto": re.sub(r"\n(?:[^\S\n]*\n){2,}", "\n\n", texto[:MAX_HTML]).strip()[:20000]}


# --- exportar a MBOX (un archivo por carpeta, para Thunderbird y otros) --------

_DESDE = re.compile(rb"^(>*From )", re.M)


def _para_mbox(crudo, marcas, momento):
    """Un correo dentro de un mbox («mboxrd»): sus líneas «From » llevan «>» delante."""
    cuerpo = _DESDE.sub(rb">\1", crudo.replace(b"\r\n", b"\n"))
    marcas = marcas.lower().split()
    estado = (1 if "\\seen" in marcas else 0) | (4 if "\\flagged" in marcas else 0)
    return (f"From - {time.asctime(time.gmtime(momento))}\nX-Mozilla-Status: {estado:04x}\n".encode()
            + cuerpo + (b"\n" if cuerpo.endswith(b"\n") else b"\n\n"))


def _libre(destino, nombre):
    """Nunca se pisa un archivo que ya estuviera."""
    nombre = re.sub(r'[<>:"/\\|?*\x00-\x1f]', ".", nombre).strip(" .")[:80] or "carpeta"
    ruta, n = destino / f"{nombre}.mbox", 1
    while ruta.exists():
        n += 1
        ruta = destino / f"{nombre} ({n}).mbox"
    return ruta


def exportar_mbox(origen, destino, carpeta="", progreso=lambda hechos, total: None):
    """Da (archivos, correos, fallos). Sale lo mismo que se ve al buscar."""
    tareas = []
    for meta, _, mirar, _ in _leer_carpetas(origen):
        if carpeta and meta.parent.name != carpeta:
            continue
        try:
            marcas = dict(json.loads((meta.parent / "marcas.json").read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            marcas = {}
        correos = [(k, str(marcas.get(k, f.get("flags", ""))), f["_cuando"]) for k, f, _ in mirar]
        if correos:
            correos.sort(key=lambda c: c[2])
            tareas.append((meta.parent, nombre_de_carpeta(meta), correos))
    total, hechos, fallos, archivos = sum(len(t[2]) for t in tareas), 0, 0, 0
    for directorio, nombre, correos in tareas:
        final = _libre(destino, nombre)
        a_medias = final.with_name(final.name + ".a-medias")
        try:
            with a_medias.open("wb") as salida:
                for clave, flags, momento in correos:
                    try:
                        crudo = (directorio / f"{clave}.eml").read_bytes()
                    except OSError:
                        fallos += 1
                    else:
                        salida.write(_para_mbox(crudo, flags, momento))
                    hechos += 1
                    progreso(hechos, total)
            a_medias.replace(final)
        finally:
            a_medias.unlink(missing_ok=True)
        archivos += 1
    return archivos, total - fallos, fallos
