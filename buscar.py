"""Buscar dentro de una copia. Las cabeceras las anota la copia en el índice; las
de copias antiguas se leen del .eml una vez y quedan en cabeceras.json (se puede
borrar). Nunca enseña el HTML de un correo, solo su texto."""
import archivo_nas as nas
import email
import email.policy
import html
import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import copia_correo as cc

MAX_HTML = 500_000  # de ahí solo se enseñan 20.000 letras
_NOMBRE = re.compile(r"(/?)([a-zA-Z!?][a-zA-Z0-9]{0,20})")
_CABECERAS = {}  # (carpeta, clave) -> (sha256, datos); solo mientras la app está abierta


def _plano(texto):
    sin = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in sin if not unicodedata.combining(c))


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
    return {**datos, "_texto": _plano(" ".join(str(v) for v in datos.values()))}


def _de_la_carpeta(carpeta, mirar, hilos):
    """Cabeceras de cada (clave, ficha, borrado): del índice, de la memoria o del .eml."""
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
    if nuevas:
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


def buscar(origen, texto="", carpeta="", borrados=False, limite=100):
    """Los correos cuyo remitente, destinatario o asunto tienen todas las palabras."""
    with ThreadPoolExecutor(16) as hilos:  # abrir es lo lento: el antivirus mira cada archivo
        return _buscar(origen, texto, carpeta, borrados, limite, hilos)


def _buscar(origen, texto, carpeta, borrados, limite, hilos):
    palabras = _plano(texto).split()
    hallados, carpetas = [], []
    for meta in sorted(nas.metas(origen)):
        directorio, nombre = meta.parent.relative_to(origen).as_posix(), nombre_de_carpeta(meta)
        indice = cc.leer_indice(meta.parent)
        carpetas.append({"id": directorio, "nombre": nombre, "n": len(indice)})
        if carpeta and carpeta != directorio:
            continue
        try:
            presentes = set(json.loads((meta.parent / "presentes.json").read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            presentes = None
        siguen = {f.get("sha256") for k, f in indice.items() if k in (presentes or ())} - {None}
        mirar = [(clave, ficha, presentes is not None and clave not in presentes)
                 for clave, ficha in indice.items()
                 if presentes is None or clave in presentes or ficha.get("sha256") not in siguen]
        if borrados:
            mirar = [m for m in mirar if m[2]]
        cabeceras = _de_la_carpeta(meta.parent, mirar, hilos)
        for (clave, ficha, borrado), datos in zip(mirar, cabeceras):
            if datos and (meta.parent / f"{clave}.eml").is_file() and all(p in datos["_texto"] for p in palabras):
                hallados.append((_cuando(ficha), directorio, nombre, clave, borrado, datos))
    hallados.sort(key=lambda h: h[0], reverse=True)
    return {"total": len(hallados), "carpetas": carpetas, "correos": [
        {"dir": directorio, "carpeta": nombre, "clave": clave, "borrado": borrado,
         "fecha": datetime.fromtimestamp(momento).isoformat(timespec="minutes") if momento > 0 else "",
         "de": datos["de"], "asunto": datos["asunto"]}
        for momento, directorio, nombre, clave, borrado, datos in hallados[:limite]]}


def archivo(origen, carpeta, clave):
    """El .eml de ese correo, solo si la copia lo tiene anotado; si no, None."""
    if carpeta not in {m.parent.relative_to(origen).as_posix() for m in nas.metas(origen)}:
        return None
    if clave not in cc.leer_indice(origen / carpeta):
        return None
    ruta = origen / carpeta / f"{clave}.eml"
    return ruta if ruta.is_file() else None


def leer(origen, carpeta, clave):
    ruta = archivo(origen, carpeta, clave)
    if not ruta:
        return None
    return interpretar(ruta.read_bytes())


def interpretar(crudo):
    texto, adjuntos, formato = "", [], ""
    try:
        m = email.message_from_bytes(crudo, policy=email.policy.default)
        cuerpo = m.get_body(preferencelist=("plain", "html"))
        if cuerpo is not None:
            texto = cuerpo.get_content()
            if cuerpo.get_content_subtype() == "html":
                texto = _texto_de_html(texto)
        parte_html = m.get_body(preferencelist=("html",))
        if parte_html is not None:
            formato = html_seguro(parte_html.get_content())
        adjuntos = [p.get_filename() or "sin nombre" for p in m.iter_attachments()]
    except Exception:
        texto = "No se puede mostrar este correo. Ábrelo con «Abrir archivo»."
    m = cc.cabecera_segura(crudo)
    return {"de": _campo(m, "From"), "para": _campo(m, "To"), "asunto": _campo(m, "Subject"),
            "fecha": _campo(m, "Date"), "adjuntos": adjuntos, "html": formato,
            "texto": re.sub(r"\n(?:[^\S\n]*\n){2,}", "\n\n", texto[:MAX_HTML]).strip()[:20000]}


def html_seguro(codigo):
    """Reconstruye solo formato estático, sin atributos, enlaces ni recursos."""
    from html.parser import HTMLParser

    class Formato(HTMLParser):
        permitidas = set("p div span b strong em i u br hr h1 h2 h3 h4 blockquote ul ol li pre code table thead tbody tr th td".split())

        def handle_starttag(self, tag, attrs):
            if tag in self.permitidas:
                salida.append(f"<{tag}>")

        def handle_endtag(self, tag):
            if tag in self.permitidas:
                salida.append(f"</{tag}>")

        def handle_data(self, data):
            salida.append(html.escape(data))

    salida = []
    parser = Formato()
    parser.feed(codigo[:MAX_HTML])
    parser.close()
    return "".join(salida)
