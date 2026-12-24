"""Correo guardado en archivos (PST, OST, MBOX, EML) convertido al formato de las copias.

Así se ve, se busca y se restaura igual que una copia hecha por el programa. El
archivo original solo se lee. Todo lo que viene dentro es de fiar lo justo: los
nombres no se usan como rutas y un correo estropeado no detiene a los demás.
"""
import archivo_nas as nas
import base64
import email
import email.policy
import hashlib
import json
import mimetypes
import re
import shutil
import uuid
from datetime import datetime, timezone
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, parsedate_to_datetime
from pathlib import Path

import copia_correo as cc
from registro import log

TOPE_CORREO = 200_000_000  # un correo mayor que esto es un archivo estropeado
MESES = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
ESPECIALES = {  # nombre en Outlook o Thunderbird -> (nombre IMAP, uso)
    "inbox": ("INBOX", None), "bandeja de entrada": ("INBOX", None),
    "sent items": ("Sent", "\\sent"), "elementos enviados": ("Sent", "\\sent"), "sent": ("Sent", "\\sent"),
    "drafts": ("Drafts", "\\drafts"), "borradores": ("Drafts", "\\drafts"),
    "deleted items": ("Trash", "\\trash"), "elementos eliminados": ("Trash", "\\trash"),
    "trash": ("Trash", "\\trash"),
    "junk email": ("Junk", "\\junk"), "correo no deseado": ("Junk", "\\junk"), "junk": ("Junk", "\\junk"),
}


class NoValido(Exception):
    """El archivo no se puede leer. El texto se puede enseñar tal cual."""


def utf7(nombre):
    """Texto a UTF-7 modificado, como nombran las carpetas los servidores IMAP."""
    salida, raros = [], ""
    for c in nombre + "\0":
        if " " <= c <= "~" or c == "\0":
            if raros:
                b64 = base64.b64encode(raros.encode("utf-16-be", "replace")).decode().rstrip("=")
                salida.append("&" + b64.replace("/", ",") + "-")
                raros = ""
            if c != "\0":
                salida.append("&-" if c == "&" else c)
        elif c >= " ":
            raros += c
    return "".join(salida)


def fecha_imap(cuando):
    if not cuando:
        return ""
    if cuando.tzinfo is None:
        cuando = cuando.replace(tzinfo=timezone.utc)
    return f"{cuando.day:02d}-{MESES[cuando.month - 1]}-{cuando.year} {cuando:%H:%M:%S %z}"


def fecha_de(cuerpo):
    try:
        valor = email.message_from_bytes(cuerpo[:65536], policy=email.policy.compat32)["Date"]
        return parsedate_to_datetime(str(valor))
    except (TypeError, ValueError, IndexError, OverflowError):
        return None


# --- MBOX y EML ---------------------------------------------------------------
SEPARADOR = re.compile(rb"From .*\d\d:\d\d.*\d{4}")  # «From quien fecha», no una frase
ESCAPADO = re.compile(rb">+From ")


def de_mbox(ruta):
    with ruta.open("rb") as f:
        if f.read(5) != b"From ":
            raise NoValido(f"{ruta.name} no es un archivo MBOX.")

    def entregar(lineas, tamano):
        if lineas and not lineas[-1].strip():
            lineas.pop()  # la línea en blanco que separa del siguiente
        cuerpo = b"" if tamano > TOPE_CORREO else b"".join(lineas)
        return [ruta.stem], lambda: (cuerpo, None)

    with ruta.open("rb") as f:
        lineas, tamano, en_blanco, primera = [], 0, True, True
        for linea in f:
            if en_blanco and linea.startswith(b"From ") and SEPARADOR.match(linea):
                if not primera:
                    yield entregar(lineas, tamano)
                lineas, tamano, primera = [], 0, False
                en_blanco = False
                continue
            en_blanco = not linea.strip()
            if ESCAPADO.match(linea):
                linea = linea[1:]
            tamano += len(linea)
            if tamano <= TOPE_CORREO:
                lineas.append(linea.rstrip(b"\r\n") + b"\r\n")
        if not primera:
            yield entregar(lineas, tamano)


def de_eml(ruta):
    """Un .eml, o una carpeta con los suyos (las subcarpetas se conservan)."""
    if ruta.is_file():
        yield ["Importados"], lambda: (ruta.read_bytes(), None)
        return
    for archivo in sorted(ruta.rglob("*")):
        tipo = archivo.suffix.lower()
        if tipo == ".eml" and archivo.is_file():
            partes = list(archivo.parent.relative_to(ruta).parts) or [ruta.name]
            yield partes, lambda a=archivo: (a.read_bytes(), None)


# --- PST y OST ------------------------------------------------------------------
def _propiedad(objeto, *tipos):
    """El valor MAPI de la primera propiedad que esté; None si ninguna."""
    hallados = {}
    try:
        for conjunto in objeto.record_sets:
            for entrada in conjunto.entries:
                if entrada.entry_type in tipos and entrada.entry_type not in hallados:
                    hallados[entrada.entry_type] = entrada.data_as_string
    except (OSError, RuntimeError, ValueError, AttributeError):
        pass
    return next((hallados[t] for t in tipos if hallados.get(t)), None)  # por orden de preferencia


def _leer(objeto, nombre):
    try:
        return getattr(objeto, nombre)
    except (OSError, RuntimeError, ValueError, AttributeError):
        return None


def _texto(valor):
    if isinstance(valor, bytes):
        for codigo in ("utf-8", "cp1252"):
            try:
                return valor.decode(codigo).rstrip("\0")
            except UnicodeDecodeError:
                pass
        return valor.decode("utf-8", "replace")
    return (valor or "").rstrip("\0")


def _limpio(valor):
    return " ".join(_texto(valor).split())[:2000]


def mensaje_de_pst(m, faltan=None):
    """Reconstruye un .eml: Outlook no guarda el original, guarda sus piezas."""
    nuevo = EmailMessage(policy=email.policy.SMTP)
    original = email.message_from_string(_texto(_leer(m, "transport_headers")),
                                         policy=email.policy.compat32)
    for campo in ("From", "To", "Cc", "Date", "Subject", "Message-ID", "Reply-To", "In-Reply-To",
                  "References"):
        if original[campo]:
            try:
                nuevo[campo] = " ".join(str(original[campo]).split())
            except (ValueError, IndexError, TypeError, AttributeError, KeyError):
                pass  # cabecera rota: se rellena abajo con lo que sepa Outlook
    cuando = _leer(m, "delivery_time") or _leer(m, "client_submit_time") or _leer(m, "creation_time")
    for campo, valor in (("Subject", _leer(m, "subject")), ("From", _leer(m, "sender_name")),
                         ("To", _propiedad(m, 0x0E04)), ("Cc", _propiedad(m, 0x0E03))):
        if nuevo[campo] or not _limpio(valor):
            continue
        limpio = _limpio(valor)
        if campo == "Subject" and limpio[:1] == "\x01":
            limpio = limpio[2:]  # marca interna de Outlook delante del asunto
        try:
            if campo == "From":
                nuevo[campo] = formataddr((limpio, _limpio(_propiedad(m, 0x0C1F))))
            elif campo in ("To", "Cc"):  # Outlook separa los nombres con «;»
                nuevo[campo] = tuple(Address(display_name=n.strip().strip("'"))
                                     for n in limpio.split(";") if n.strip())
            else:
                nuevo[campo] = limpio
        except (ValueError, IndexError, TypeError, AttributeError):
            pass
    if not nuevo["Date"] and cuando:
        nuevo["Date"] = format_datetime(cuando if cuando.tzinfo else cuando.replace(tzinfo=timezone.utc))
    plano, html = _texto(_leer(m, "plain_text_body")), _texto(_leer(m, "html_body"))
    rtf = b"" if plano or html else _leer(m, "rtf_body") or b""
    nuevo.set_content(plano or ("" if html else "(el texto está en el adjunto mensaje.rtf)" if rtf else "(sin texto)"))
    if html:
        if plano:
            nuevo.add_alternative(html, subtype="html")
        else:
            nuevo.set_content(html, subtype="html")
    if rtf:
        nuevo.add_attachment(bytes(rtf), maintype="application", subtype="rtf", filename="mensaje.rtf")
    total = 0
    for n in range(_leer(m, "number_of_attachments") or 0):
        try:
            adjunto = m.get_attachment(n)
            tamano = adjunto.size
            total += tamano
            if total > TOPE_CORREO:
                raise NoValido("adjuntos demasiado grandes")
            datos = adjunto.read_buffer(tamano) if tamano else b""
        except (OSError, RuntimeError, ValueError, AttributeError):
            if faltan is not None:
                faltan.append(n)
            continue  # un adjunto incrustado o roto no tira el correo entero
        nombre = _limpio(_propiedad(adjunto, 0x3707, 0x3704, 0x3001)) or f"adjunto-{n + 1}"
        principal, _, secundario = (mimetypes.guess_type(nombre)[0]
                                    or "application/octet-stream").partition("/")
        if principal in ("message", "multipart"):
            principal, secundario = "application", "octet-stream"
        imagen = _limpio(_propiedad(adjunto, 0x3712)).strip("<>")  # las que van dentro del texto
        nuevo.add_attachment(datos, maintype=principal, subtype=secundario, filename=nombre[-180:],
                             **({"cid": f"<{imagen}>"} if imagen else {}))
    return nuevo.as_bytes(), cuando


def _es_correo(mensaje):
    """Contactos, citas y tareas también son «mensajes» para Outlook."""
    clase = _limpio(_propiedad(mensaje, 0x001A)).upper()
    return not clase or clase.startswith(("IPM.NOTE", "REPORT", "IPM.SCHEDULE"))


def _ilegible():
    raise ValueError("Outlook no deja leer este elemento")


def de_pst(ruta, faltan=None):
    try:
        import pypff
    except ImportError:
        raise NoValido("Esta instalación no puede leer archivos de Outlook.") from None
    archivo = pypff.file()
    try:
        archivo.open(str(ruta))
    except (OSError, RuntimeError, ValueError):
        raise NoValido(f"No se puede leer {ruta.name}. ¿Está abierto en Outlook? "
                       "Ciérralo y vuelve a probar.") from None

    def recorrer(carpeta, camino, nivel):
        try:
            cuantos = carpeta.number_of_sub_messages
        except (OSError, RuntimeError, ValueError):
            cuantos = 0
            yield camino or ["Outlook"], _ilegible  # se cuenta como fallo y se sigue
        for i in range(cuantos):
            try:
                mensaje = carpeta.get_sub_message(i)
            except (OSError, RuntimeError, ValueError):
                yield camino or ["Outlook"], _ilegible
                continue
            if _es_correo(mensaje):
                yield camino or ["Outlook"], lambda m=mensaje: mensaje_de_pst(m, faltan)
        if nivel >= 20:
            return
        try:
            hijas = carpeta.number_of_sub_folders
        except (OSError, RuntimeError, ValueError):
            hijas = 0
            log.warning("subcarpetas de Outlook ilegibles")
        for i in range(hijas):
            try:
                sub = carpeta.get_sub_folder(i)
                nombre = _limpio(sub.name) or f"Carpeta {i + 1}"
            except (OSError, RuntimeError, ValueError):
                log.warning("carpeta de Outlook ilegible")
                continue
            # las raíces de Outlook no son carpetas de correo: no se arrastran al nombre
            salta = nivel == 0 or nombre.lower() in ("top of outlook data file", "top of personal folders",
                                                     "principio del archivo de datos de outlook")
            yield from recorrer(sub, camino if salta else camino + [nombre], nivel + 1)

    try:
        yield from recorrer(archivo.get_root_folder(), [], 0)
    finally:
        archivo.close()


def fuente(ruta, faltan=None):
    if ruta.is_dir():
        return de_eml(ruta)
    if not ruta.is_file():
        raise NoValido("No encontramos ese archivo.")
    tipo = ruta.suffix.lower()
    if tipo in (".pst", ".ost"):
        return de_pst(ruta, faltan)
    if tipo == ".eml":
        return de_eml(ruta)
    return de_mbox(ruta)


# --- a formato de copia ---------------------------------------------------------
def _nombre(camino):
    partes = [p.replace("/", "-").strip() or "Carpeta" for p in camino]
    especial = ESPECIALES.get(partes[0].lower())
    if not especial:
        return "/".join(utf7(p) for p in partes), None
    imap, uso = especial
    return "/".join([imap, *(utf7(p) for p in partes[1:])]), uso if len(partes) == 1 else None


def _carpeta(destino, imap, uso, directorio):
    sitio = destino / directorio
    sitio.mkdir(parents=True, exist_ok=True)
    cc.escribir_json(sitio / "carpeta.json", {"nombre_imap": imap, "delimitador": "/", "uso": uso})
    return {"sitio": sitio, "claves": [], "marcas": {}, "fallos": 0, "bytes": 0,
            "nombre": cc.utf7_imap(imap), "directorio": directorio}


def importar(ruta, destino, progreso=None, parar=None):
    """Lee «ruta» y la deja como copia en «destino», que no debe existir."""
    ruta, destino = Path(ruta), Path(destino)
    faltan = []
    if ruta.is_file():
        sitio = next(p for p in destino.parents if p.exists())
        if shutil.disk_usage(sitio).free < ruta.stat().st_size * 1.1:
            raise NoValido("No hay sitio suficiente en el disco para importarlo.")
    correos = iter(fuente(ruta, faltan))
    primero = next(correos, None)  # si el archivo no vale, no se crea nada
    if primero is None:
        raise NoValido("No hay ningún correo dentro.")
    destino.mkdir(parents=True)
    carpetas, hechos, cancelado = {}, 0, False

    def todos():
        yield primero
        yield from correos

    try:
        for numero, (camino, leer) in enumerate(todos(), 1):
            if parar and parar():
                cancelado = True
                break
            imap, uso = _nombre(camino)
            directorio = nas.directorio(imap, "/")
            c = carpetas.get(directorio.lower())  # Windows no distingue mayúsculas
            if not c:
                c = carpetas[directorio.lower()] = _carpeta(destino, imap, uso, directorio)
            try:
                cuerpo, cuando = leer()
                if not cuerpo or len(cuerpo) > TOPE_CORREO:
                    raise ValueError("vacío o demasiado grande")
                clave = f"1-{numero}"
                mtime = cc.guardar_correo(c["sitio"] / f"{clave}.eml", cuerpo)
                if mtime is None:
                    raise ValueError("no se ha podido guardar")
                ficha = {"clave": clave, "bytes": len(cuerpo), "sha256": hashlib.sha256(cuerpo).hexdigest(),
                         "mtime": mtime, "flags": "\\Seen", "fecha": fecha_imap(cuando or fecha_de(cuerpo)),
                         "cab": cc.cabeceras(cuerpo)}
                try:
                    with (c["sitio"] / "indice.jsonl").open("a", encoding="utf-8") as indice:
                        indice.write(json.dumps(ficha) + "\n")
                except OSError as error:
                    raise cc.ErrorDisco(str(error)) from None
            except cc.ErrorDisco:
                raise
            except Exception:  # un correo ilegible no puede tirar los demás
                log.warning("un correo no se ha podido importar", exc_info=True)
                c["fallos"] += 1
                continue
            c["claves"].append(clave)
            c["marcas"][clave] = "\\Seen"
            c["bytes"] += len(cuerpo)
            hechos += 1
            if progreso:
                progreso({"hechos": hechos, "total": 0, "carpeta": c["nombre"]})
        filas = []
        for c in carpetas.values():
            cc.escribir_json(c["sitio"] / "presentes.json", c["claves"])
            cc.escribir_json(c["sitio"] / "marcas.json", c["marcas"])
            n = len(c["claves"])
            filas.append({"carpeta": c["nombre"], "directorio": c["directorio"], "en_servidor": n + c["fallos"],
                          "copiados": n, "nuevos": n, "bytes": c["bytes"], "fallos": c["fallos"],
                          "tamano_distinto": 0})
        cc.escribir_json(destino / "resumen.json", {
            "fecha": datetime.now().isoformat(timespec="seconds"), "completo": not cancelado,
            "carpetas": filas, "perdidos": 0, "importado": {"id": uuid.uuid4().hex[:12], "archivo": ruta.name}})
    except BaseException:  # «destino» lo ha creado esta importación: fuera entero
        shutil.rmtree(destino, ignore_errors=True)
        raise
    fallos = sum(c["fallos"] for c in carpetas.values())
    if not hechos:
        shutil.rmtree(destino, ignore_errors=True)
        if not cancelado:
            raise NoValido("No se ha podido leer ningún correo de dentro.")
    return {"correos": hechos, "fallos": fallos, "cancelado": cancelado, "adjuntos": len(faltan)}
