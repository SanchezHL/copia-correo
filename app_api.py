"""Lo que la ventana puede pedir. Sin nada de ventanas, para poder probarlo."""
import archivo_nas as nas
import contextlib
import hashlib
import imaplib
import json
import os
import re
import shutil
import socket
import ssl
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from datetime import date, datetime, timedelta
from pathlib import Path

import almacen
import buscar
import buzones as bz
import copia_correo as cc
import dav
import extras
import extras_api
import historial
import importar
import liberar as lb
import registro
import tareas
from registro import VERSION, log

AYUDA = "hola@thebits.net"
ENLACES = (f"mailto:{AYUDA}", "https://support.google.com/accounts/answer/185833?hl=es")
MARGEN_DISCO = 200_000_000
ULTIMA = "https://api.github.com/repos/Adriachampion/copia-correo/releases/latest"
DESCARGAS = "https://github.com/Adriachampion/copia-correo/releases/latest"
NUMERO = re.compile(r"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})")
HORA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def pedir_ultima():
    """La etiqueta de la última versión publicada. No manda nada del usuario."""
    peticion = urllib.request.Request(ULTIMA, headers={"User-Agent": "CopiaCorreo"})
    with urllib.request.urlopen(peticion, timeout=8) as respuesta:
        return json.load(respuesta)["tag_name"]


class Aviso(Exception):
    """Un fallo que se le puede contar al usuario tal cual."""


class ClaveRechazada(Aviso):
    pass


SIN_INTERNET = "No podemos conectar con ningún servidor. Comprueba que tienes internet."


def motivo(error, servidor):
    """Qué ha fallado, dicho para que se sepa qué corregir."""
    if isinstance(error, ssl.SSLCertVerificationError):
        return (f"La conexión con {servidor} no es segura: su certificado no vale. "
                "No se ha enviado la contraseña.")
    if isinstance(error, ssl.SSLError):
        return (f"{servidor} responde, pero sin conexión cifrada. "
                "Revisa el puerto IMAP (lo normal es 993).")
    if isinstance(error, (socket.gaierror, UnicodeError)):
        return (f"Servidor no encontrado: {servidor}. "
                "Revisa que está bien escrito y que tienes internet.")
    if isinstance(error, (TimeoutError, ConnectionRefusedError)):
        return (f"{servidor} no responde. Revisa el nombre del servidor y el puerto IMAP "
                "(lo normal es 993).")
    if isinstance(error, cc.CORTES):  # antes que IMAP4.error: abort hereda de él
        return f"No se puede conectar con {servidor}. Comprueba que tienes internet."
    if cc.LIMITE.search(str(error)):
        return (f"{servidor} no admite más conexiones ahora mismo. Cierra otros programas "
                "de correo y prueba en unos minutos.")
    return f"El usuario o la contraseña no son correctos para {servidor}."


def clave_mala(error):
    return (isinstance(error, imaplib.IMAP4.error) and not isinstance(error, cc.CORTES)
            and not cc.LIMITE.search(str(error)))


def carpeta_legible(nombre):
    return re.sub(r"^INBOX[./]", "", re.sub(r"(?i)^INBOX$", "Entrada", nombre))


def clave_guardada(buzon, memoria):
    return memoria.get(buzon["id"]) or almacen.leer(buzon["servidor"], buzon["usuario"])


def mismo_sitio(sitio, buzon):
    """El servidor es del dominio del correo o del de su servidor de correo."""
    propios = {buzon["correo"].rpartition("@")[2], ".".join(buzon["servidor"].split(".")[-2:])}
    return any(sitio.lower() == d.lower() or sitio.lower().endswith("." + d.lower()) for d in propios)


def ruta_larga(ruta):
    """Windows corta a los 260 caracteres salvo con este prefijo."""
    texto = os.path.abspath(ruta)
    if os.name == "nt" and (len(texto) >= 150 or texto.startswith(chr(92)*2)):
        return extras_api.larga(texto)
    return Path(ruta)


def abrir_sesion(buzon, clave, conexion):
    try:
        return cc.Buzon(buzon["servidor"], buzon["puerto"], buzon["usuario"], clave, conexion)
    except UnicodeEncodeError:
        raise Aviso("La contraseña tiene letras que el servidor no admite (ñ, acentos).") from None
    except (imaplib.IMAP4.error, *cc.CORTES) as error:
        log.info("no se puede entrar en %s", buzon["servidor"], exc_info=True)
        tipo = ClaveRechazada if clave_mala(error) else Aviso
        raise tipo(motivo(error, buzon["servidor"])) from None


OCUPADO = "Se está copiando ahora mismo. Espera a que termine."


def libre(ident):
    try:
        with bz.bloqueo(ident):
            return True
    except bz.Ocupado:
        return False


def guardados(buzon):
    """Cuántos correos tenía la última copia buena; uno que falle después no lo borra."""
    ultima = buzon.get("ultima") or {}
    return buzon.get("correos_correctos", ultima.get("correos") if ultima.get("estado") == "bien" else None)


def solo_en_la_copia(carpeta):
    """Cuántos liberados siguen sin estar en el servidor. Se comparan por contenido:
    al devolverlos vuelven con otro número."""
    fuera, en_servidor = [], set()
    for meta in nas.metas(carpeta):
        try:
            presentes = set(json.loads((meta.parent / "presentes.json").read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            presentes = set()
        indice = cc.leer_indice(meta.parent)
        en_servidor.update(indice[c].get("sha256") for c in presentes if c in indice)
        fuera += [indice[c].get("sha256") for c in lb.liberados(meta.parent)
                  if c in indice and c not in presentes]
    return sum(1 for huella in fuera if huella not in en_servidor)


def cliente_dav(correo, usuario, clave, servidor, escritas, pedir):
    permitidos = set()
    for escrita in ("", *(escritas or {}).values()):
        permitidos |= dav.permitidos_para(correo, servidor, escrita)
    return dav.Cliente(usuario, clave, permitidos, pedir)


def copiar_agenda(buzon, clave, carpeta, pedir, parar=None):
    """Contactos y calendarios. Que fallen no estropea la copia del correo."""
    if not pedir or buzon.get("tipo") in ("google", "microsoft"):  # usan otro tipo de acceso
        return {"problemas": []}
    try:
        escritas = buzon.get("agenda") or {}
        cliente = cliente_dav(buzon["correo"], buzon["usuario"],
                              clave or clave_guardada(buzon, {}), buzon["servidor"], escritas, pedir)
        return dav.copiar(cliente, carpeta, buzon["correo"], buzon["servidor"], escritas, parar)
    except Exception:  # noqa: BLE001 - nunca tumba la copia del correo
        log.exception("agenda")
        return {"problemas": ["No se han podido copiar los contactos y calendarios."]}


def hacer_copia(ident, clave, conexion=cc.conectar, progreso=None, parar=None, pedir=None):
    """Copia y verifica un buzón, y anota el resultado. Devuelve el resultado."""
    buzon = bz.buscar(ident)
    if buzon.get("archivado"):
        raise Aviso("Está archivado. Pulsa «Volver a activar» para copiarlo.")
    carpeta = ruta_larga(bz.carpeta_de(buzon))
    resultado = {"estado": "fallo", "correos": 0, "bytes": 0, "problemas": [], "faltan": 0}
    try:
        with bz.bloqueo(ident):
            # si el proceso muere a medias, Inicio no debe seguir diciendo "correcta"
            bz.actualizar(ident, correos_correctos=guardados(buzon),
                          ultima={**resultado, "estado": "interrumpida",
                                         "fecha": datetime.now().isoformat(timespec="seconds")})
            sesion = abrir_sesion(buzon, clave, conexion)
            ajustes = bz.preferencias()
            if ajustes["limite"]:
                sesion.freno = extras.Freno(ajustes["limite"], ajustes["franja_desde"],
                                            ajustes["franja_hasta"])
            if buzon["recordar"] and not almacen.leer(buzon["servidor"], buzon["usuario"]):
                almacen.guardar(buzon["servidor"], buzon["usuario"], clave)
            cuota = lb.cuota(sesion)
            if cuota:
                bz.actualizar(ident, cuota=list(cuota))
            try:
                try:
                    carpeta.mkdir(parents=True, exist_ok=True)
                except OSError:
                    raise cc.ErrorDisco("No se puede escribir en la carpeta de destino. "
                                        "¿Está conectado el disco?") from None
                if shutil.disk_usage(carpeta).free < MARGEN_DISCO:
                    raise Aviso("No queda sitio en el disco de destino.")
                sesion.excluir = buzon.get("excluir", [])
                resumen = cc.copiar_buzon(sesion, carpeta, aviso=lambda t: None,
                                          progreso=progreso, parar=parar)
            finally:
                sesion.cerrar()
            if progreso:
                progreso({"comprobando": True})
            if any(carpeta.rglob("liberados.jsonl")):
                bz.actualizar(ident, liberados=solo_en_la_copia(carpeta))
            _, octetos, problemas = cc.verificar(carpeta, parar=parar)
            # solo sale a la red de verdad cuando el correo también va por la conexión de verdad
            agenda = copiar_agenda(buzon, clave, carpeta,
                                   pedir or (dav.pedir if conexion is cc.conectar else None), parar)
            filas = resumen["carpetas"]
            resultado.update(
                correos=sum(f["copiados"] for f in filas), bytes=octetos,
                faltan=sum(f["en_servidor"] - f["copiados"] for f in filas),
                perdidos=resumen["perdidos"],
                problemas=[f"{carpeta_legible(f['carpeta'])}: no se pudo copiar entera"
                           + (" (el antivirus ha bloqueado algún correo)" if f.get("bloqueados") else "")
                           for f in filas
                           if "error" in f or f["copiados"] < f["en_servidor"]] or problemas[:20],
                estado="bien" if resumen["completo"] and not problemas else "problemas")
            resultado.update(contactos=agenda.get("contactos"), calendarios=agenda.get("calendarios"))
            if agenda["problemas"]:
                resultado.update(estado="problemas",
                                 problemas=resultado["problemas"] + agenda["problemas"])
            extras_api.tras_copia(buzon, carpeta, resumen, resultado["estado"] == "bien",
                                  progreso, parar)
            for f in filas:
                if "error" in f or f["fallos"]:
                    log.warning("carpeta %s: %s fallos, %s", f["carpeta"], f["fallos"], f.get("error"))
    except bz.Ocupado as error:
        raise Aviso(str(error)) from None
    except cc.Cancelado:
        resultado.update(estado="cancelada", problemas=["Has parado la copia."])
    except ClaveRechazada as error:
        resultado.update(problemas=[str(error)], clave_mal=True)
    except Aviso as error:
        resultado["problemas"] = [str(error)]
    except cc.ErrorDisco:
        log.exception("disco")
        resultado["problemas"] = ["No se puede escribir en la carpeta de la copia. "
                                  "Comprueba que el disco está conectado y tiene sitio."]
    except (OSError, RuntimeError, imaplib.IMAP4.error, EOFError):
        log.exception("copia")
        resultado["problemas"] = ["El servidor ha fallado a mitad. Vuelve a intentarlo."]
    ahora = datetime.now().isoformat(timespec="seconds")
    cambios = {"ultima": {**resultado, "fecha": ahora}}
    if resultado["estado"] == "bien":
        cambios["ultima_correcta"] = ahora
        cambios["correos_correctos"] = resultado["correos"]
        cambios["bytes_correctos"] = resultado["bytes"]
        cambios["contactos"], cambios["citas"] = resultado.get("contactos"), resultado.get("calendarios")
    bz.actualizar(ident, **cambios)
    historial.anotar(ident, "copia", estado=resultado["estado"], correos=resultado["correos"],
                     bytes=resultado["bytes"], contactos=resultado.get("contactos"),
                     citas=resultado.get("calendarios"), problema=(resultado["problemas"] or [""])[0])
    return resultado


MESES_LIMPIEZA = (6, 12, 24)
LINEA = re.compile(r"^\s*([^\s;,:]+@[^\s;,:]+)(?:[\s;,:]+(.*?))?\s*$")


def leer_lista(texto):
    """Una cuenta por línea: «correo contraseña». Devuelve ({correo: clave}, líneas que no valen)."""
    cuentas, malas = {}, []
    for numero, linea in enumerate(str(texto).splitlines(), 1):
        if not linea.strip() or linea.lstrip().startswith("#"):
            continue
        partes = LINEA.match(linea)
        if partes and bz.CORREO.match(partes[1].lower()):
            cuentas[partes[1].lower()] = partes[2] or ""
        else:
            malas.append(numero)  # el número, nunca el texto: puede llevar la contraseña
    return cuentas, malas


def a_limpiar(carpeta, meses, proteger=True):
    """Lo que borraría ahora la limpieza automática: (claves, filtro, foto, cuántos, bytes, total).
    Excluye borradores y respeta la protección del buzón."""
    inventario = lb.inventario(carpeta)
    filtro = lb.filtro({"conservar_destacados": proteger, "antes": time.time() - meses * 30.44 * 86400,
                        "carpetas": [c["dir"] for c in inventario if not c["borradores"]]})
    claves = lb.elegidos(carpeta, filtro)
    for directorio, elegidas in claves.items():  # un borrador fuera de su carpeta tampoco
        indice = cc.leer_indice(carpeta / directorio)
        try:
            marcas = json.loads((carpeta / directorio / "marcas.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            marcas = {}
        claves[directorio] = {c for c in elegidas
                              if "\\draft" not in str(marcas.get(c, indice[c]["flags"])).lower()}
    claves = {d: cs for d, cs in claves.items() if cs}
    pesos = [m[1] for c in inventario for m in c["correos"] if m[4] in claves.get(c["dir"], ())]
    return (claves, filtro, Api._foto(carpeta, inventario), len(pesos), sum(pesos),
            sum(len(c["correos"]) for c in inventario))


def limpiar(ident, clave, conexion=cc.conectar):
    """Tras una copia programada correcta, quita del servidor lo que pasa del plazo.
    Devuelve el problema que haya que avisar, o "". Ante cualquier duda no borra."""
    buzon = bz.buscar(ident)
    meses = (buzon or {}).get("limpieza")
    if not meses or meses not in MESES_LIMPIEZA or buzon["tipo"] == "google":
        return ""
    if not buzon.get("limpieza_confirmada") or buzon.get("excluir"):
        return "Revisa las carpetas y confirma la limpieza en Ajustes."
    if buzon.get("alerta"):
        return ("La limpieza automática no ha borrado nada porque hay un aviso sin revisar: "
                + buzon["alerta"]["texto"])
    borrados, octetos, problema = 0, 0, ""
    try:
        carpeta = ruta_larga(bz.carpeta_de(buzon))
        with bz.bloqueo(ident):
            claves, filtro, vistas, cuantos, _, total = a_limpiar(carpeta, meses, buzon.get("proteger", True))
            if not cuantos:
                return ""
            previsto = buzon.get("limpieza_previsto")
            tope = previsto + max(20, previsto // 10) if previsto is not None else max(500, total // 5)
            if cuantos > tope:
                problema = (f"La limpieza automática no ha borrado nada: iba a quitar {cuantos} "
                            "correos, muchos más de lo normal. Revísalo en «Liberar espacio».")
            else:
                sesion = abrir_sesion(buzon, clave, conexion)
                try:
                    balance = lb.liberar(sesion, carpeta, claves, filtro, vistas=vistas)
                    Api._anotar_liberados(ident, carpeta, lb.cuota(sesion))
                finally:
                    sesion.cerrar()
                borrados, octetos = balance["borrados"], balance["bytes"]
                if balance["problemas"] or balance["dudosos"]:
                    problema = ("La limpieza automática no ha podido terminar: "
                                + (balance["problemas"] or ["hay correos sin confirmar."])[0])
                elif previsto is not None:
                    bz.actualizar(ident, limpieza_previsto=None)
    except (bz.Ocupado, Aviso, lb.NoSePuede) as error:
        problema = f"La limpieza automática no se ha hecho: {error}"
    except (OSError, ValueError, RuntimeError, imaplib.IMAP4.error, EOFError, cc.Cancelado):
        log.exception("limpieza")
        problema = "La limpieza automática ha fallado. Se volverá a intentar."
    historial.anotar(ident, "liberar", automatica=True, borrados=borrados, bytes=octetos,
                     estado="problemas" if problema else "bien", problema=problema)
    return problema


def proveedor(servidor):
    """La etiqueta que dice de quién es el servidor."""
    s = servidor.lower()
    if s == bz.SERVIDOR_THEBITS:
        return "Thebits"
    if s.endswith(".correoseguro.dinaserver.com"):
        return "Dinahosting"
    if s == "imap.gmail.com":
        return "Google"
    if s.endswith(("outlook.com", "office365.com")):
        return "Microsoft"
    return ".".join(s.split(".")[-2:])


SEMANAS = 8


def lunes(hoy=None):
    """El lunes de cada una de las últimas semanas, la actual al final."""
    hoy = hoy or date.today()
    ultimo = hoy - timedelta(days=hoy.weekday())
    return [ultimo - timedelta(weeks=n) for n in range(SEMANAS - 1, -1, -1)]


def por_semanas(sucesos, hoy=None):
    """Cómo fue cada semana: basta una copia correcta para darla por buena."""
    salida = [{"estado": "nada"} for _ in range(SEMANAS)]
    inicios = lunes(hoy)
    for s in reversed(sucesos):  # de la más antigua a la más reciente
        if s["tipo"] != "copia":
            continue
        try:
            dia = date.fromisoformat(str(s.get("fecha", ""))[:10])
        except ValueError:
            continue
        n = (dia - inicios[0]).days // 7
        if 0 <= n < SEMANAS and salida[n]["estado"] != "ok":
            salida[n] = ({"estado": "ok", "correos": s.get("correos", 0)} if s.get("estado") == "bien"
                         else {"estado": "no", "problema": s.get("problema", "")})
    return salida


def libre_en_disco(carpeta):
    """Bytes libres donde van las copias, exista ya la carpeta o no; None si no se sabe."""
    ruta = Path(carpeta)
    for candidata in (ruta, *ruta.parents):
        try:
            return shutil.disk_usage(candidata).free
        except OSError:
            continue
    return None


def publicos(api):
    """Lo único que la pantalla puede llamar. Se entrega función a función: al dar
    el objeto entero, pywebview deja llegar a sus datos privados (las claves)."""
    return [getattr(api, n) for n in dir(api) if not n.startswith("_") and callable(getattr(api, n))]


class Api(extras_api.Extras):
    """Los métodos públicos se llaman desde JavaScript (window.pywebview.api)."""

    def __init__(self, conexion=cc.conectar, mx=bz.consultar_mx, programar=tareas.programar,
                 existe=tareas.existe, ip=bz.direccion, pedir=None, arranque=tareas.poner_arranque):
        self._pedir = pedir or (dav.pedir if conexion is cc.conectar else None)
        self._conexion, self._mx, self._programar = conexion, mx, programar
        self._existe, self._ip = existe, ip
        self._arranque = arranque
        self._claves = {}  # contraseñas no guardadas, solo mientras la app esté abierta
        self._trabajo = {"activo": False}
        self._cola, self._hechos, self._n = [], {}, 0  # lo que espera turno y lo terminado
        self._vistos = {}  # lo que se enseñó en «Liberar espacio»
        self._parar = threading.Event()
        self._cerrojo = threading.Lock()
        self._ventana = None

    def _reprogramar(self):
        """Al abrir: si reinstalar borró las tareas, las copias automáticas vuelven."""
        if bz.preferencias()["arranque"] and not bz.portable():
            try:
                self._arranque(True)
            except OSError:
                log.warning("no se ha podido volver a poner el arranque", exc_info=True)
        for b in bz.cargar():
            if b.get("repetir") in bz.PERIODOS:
                try:
                    # la portable puede haber cambiado de letra: la tarea apuntaría al sitio viejo
                    if bz.portable() or not self._existe(b["id"]):
                        self._programar(b["id"], b["repetir"], b["hora"])
                except (OSError, RuntimeError):
                    log.warning("no se ha podido volver a programar", exc_info=True)

    # --- consultas -----------------------------------------------------------
    def inicio(self):
        lista, actividad = [], []
        todos = bz.cargar()
        seccion = extras_api.secciones_de(todos)
        for b in todos:
            try:
                falta = (bool(b.get("ultima_correcta"))
                         and not (bz.carpeta_de(b) / "resumen.json").is_file())
            except OSError:  # sin permiso o disco que no responde
                falta = True
            sucesos = historial.leer(b["id"])
            actividad += [{**s, "id": b["id"], "correo": b["correo"]} for s in sucesos[:20]]
            buena = b.get("ultima") if (b.get("ultima") or {}).get("estado") == "bien" else {}
            lista.append({**b, "atrasado": bz.atrasado(b),
                          "seccion": seccion[b["id"]],
                          "etiquetas": extras_api.etiquetas_de(b),
                          "carpeta": str(bz.carpeta_de(b)),
                          "tiene_clave": bool(clave_guardada(b, self._claves)),
                          "guardados": guardados(b), "copiando": not libre(b["id"]),
                          "liberados": b.get("liberados", 0),
                          "falta": falta, "proveedor": proveedor(b["servidor"]),
                          "bytes": b.get("bytes_correctos", buena.get("bytes", 0)),
                          "contactos": b.get("contactos", buena.get("contactos")),
                          "citas": b.get("citas", buena.get("calendarios")),
                          "semanas": por_semanas(sucesos)})
        preferencias = bz.preferencias()
        ocupadas = {b["seccion"] for b in lista}
        preferencias["secciones"] = [s for s in preferencias["secciones"]
                                     if s in ocupadas or s not in preferencias["secciones_solas"]]
        destino = (bz.en_su_unidad(preferencias["destino"]) if preferencias["destino"]
                   else bz.destino_por_defecto())
        actividad.sort(key=lambda s: str(s.get("fecha", "")), reverse=True)
        return {"buzones": lista, "destino": destino, "ayuda": AYUDA, "version": VERSION,
                "preferencias": preferencias, "portable": bool(bz.portable()),
                "libre": libre_en_disco(destino), "actividad": actividad[:100],
                "lleno_el": extras.llenado((historial.leer(b["id"]) for b in lista
                                            if not b.get("archivado")), libre_en_disco(destino)),
                "importados": self._importados(),
                "semanas": [d.isoformat() for d in lunes()]}

    _ultima = staticmethod(pedir_ultima)

    def hay_version(self):
        """Solo avisa: descargar e instalar lo decide quien usa el programa."""
        if not bz.preferencias()["avisar_version"]:
            return {}
        try:
            nueva = NUMERO.fullmatch(str(self._ultima()))
        except Exception as error:  # sin red, GitHub caído o respuesta rara: no molesta
            log.info("no se ha podido mirar si hay versión nueva: %s", type(error).__name__)
            return {}
        partes = tuple(map(int, nueva.groups())) if nueva else ()
        if partes <= tuple(map(int, VERSION.split("."))):
            return {}
        return {"version": ".".join(map(str, partes))}

    def abrir_descargas(self):
        webbrowser.open(DESCARGAS)
        return {}

    def preferir(self, cambios):
        """Ajustes del programa. Solo entran los valores que se conocen."""
        validos = {}
        if cambios.get("menu") in ("iconos", "completo"):
            validos["menu"] = cambios["menu"]
        if cambios.get("tema") in ("sistema", "claro", "oscuro", "azul"):
            validos["tema"] = cambios["tema"]
        if "destino" in cambios and Path(str(cambios["destino"])).is_absolute():
            validos["destino"] = str(cambios["destino"])
        if isinstance(cambios.get("ocultos"), list):
            validos["ocultos"] = [str(x) for x in cambios["ocultos"]][-500:]
        if type(cambios.get("limite")) is int and 0 <= cambios["limite"] <= 1_000_000:
            validos["limite"] = cambios["limite"]
        if type(cambios.get("aviso_gb")) is int and 0 <= cambios["aviso_gb"] <= 100_000:
            validos["aviso_gb"] = cambios["aviso_gb"]
        for k in ("franja_desde", "franja_hasta"):
            if k in cambios and (cambios[k] == "" or HORA.match(str(cambios[k]))):
                validos[k] = str(cambios[k])
        if isinstance(cambios.get("avisar_version"), bool):
            validos["avisar_version"] = cambios["avisar_version"]
        if isinstance(cambios.get("bandeja"), bool):
            validos["bandeja"] = cambios["bandeja"]
        if isinstance(cambios.get("plegadas"), list):
            validos["plegadas"] = [str(x)[:40] for x in cambios["plegadas"]][:60]
        if isinstance(cambios.get("migracion"), dict):
            m = cambios["migracion"]
            validos["migracion"] = {"servidor": str(m.get("servidor", ""))[:200],
                                    "paso": m.get("paso") if m.get("paso") in range(6) else 0,
                                    "ids": [str(x) for x in m.get("ids") or []][:200]}
        if isinstance(cambios.get("arranque"), bool):
            if cambios["arranque"] and bz.portable():
                return {"error": "La versión portable no puede abrirse sola al encender."}
            try:
                self._arranque(cambios["arranque"])
            except OSError:
                return {"error": "Windows no ha dejado cambiar el arranque."}
            validos["arranque"] = cambios["arranque"]
        bz.preferir(**validos)
        return {}

    def probar(self, ident):
        """Entra y sale: comprueba servidor y contraseña sin copiar nada."""
        buzon = bz.buscar(ident)
        if not buzon:
            return {"error": "Ese buzón ya no está."}
        clave = clave_guardada(buzon, self._claves)
        if not clave:
            return {"error": "No hay contraseña guardada: escríbela en «Contraseña nueva», en el buzón, y pulsa «Guardar»."}
        try:
            abrir_sesion(buzon, clave, self._conexion).cerrar()
        except (Aviso, OSError, RuntimeError, imaplib.IMAP4.error, EOFError) as error:
            return {"error": str(error)}
        return {}

    def en_la_nube(self, ruta):
        return bz.en_la_nube(str(ruta))

    def abrir_registro(self):
        if not registro.ruta().is_file():
            return {"error": "Todavía no hay nada anotado."}
        os.startfile(registro.ruta().parent)
        return {}

    def detectar(self, correo):
        return bz.tipo_de(str(correo), self._mx)

    def estado_trabajo(self, n=None):
        """El trabajo en marcha; con «n», ese aunque ya haya empezado el siguiente."""
        with self._cerrojo:
            if n and self._trabajo.get("n") != n and n in self._hechos:
                return dict(self._hechos[n])
            return dict(self._trabajo)

    # --- alta y ajustes ------------------------------------------------------
    def alta(self, datos):
        try:
            return self._alta(datos)
        except Aviso as error:
            return {"error": str(error), "avanzado": True}
        except (OSError, RuntimeError, cc.ErrorDisco) as error:
            return {"error": str(error)}

    def _alta(self, datos):
        correo = str(datos.get("correo", "")).strip().lower()
        if not bz.CORREO.match(correo):
            return {"error": "Escribe una dirección de correo completa.",
                    "campo": "correo"}
        iguales = [b for b in bz.cargar() if b["correo"] == correo]
        escrito = str(datos.get("servidor", "")).strip()
        if iguales and not escrito:
            return {"error": "Ese buzón ya está en la lista. Si es la misma dirección en otro "
                             "servidor, escribe el servidor.",
                    "avanzado": True, "campo": "servidor"}
        if any(bz.misma_cuenta(b, correo, escrito) for b in iguales):
            return {"error": "Ese buzón ya está en la lista.", "campo": "correo"}
        tipo = bz.tipo_de(correo, self._mx)
        servidor = str(datos.get("servidor", "")).strip()
        if tipo == "microsoft" and not servidor:
            return {"error": "Las cuentas de Microsoft (Outlook, Hotmail, Microsoft 365) "
                             "todavía no se pueden copiar.", "campo": "correo"}
        clave = str(datos.get("clave", ""))
        if tipo == "google":
            clave = clave.replace(" ", "")  # Google la enseña en grupos de cuatro
        if not clave:
            return {"error": "Escribe la contraseña.", "campo": "clave"}
        if servidor and not bz.SERVIDOR.match(servidor):
            return {"error": "El servidor es solo el nombre, como mail.tuempresa.com.",
                    "avanzado": True, "campo": "servidor"}
        puerto = str(datos.get("puerto") or bz.PUERTO)
        if not puerto.isdigit() or not 0 < int(puerto) < 65536:
            return {"error": "El puerto IMAP es un número. Lo normal es 993.",
                    "avanzado": True, "campo": "puerto"}
        repetir = datos.get("repetir") if datos.get("repetir") in bz.PERIODOS else "no"
        hora = str(datos.get("hora") or "09:00")
        if not HORA.match(hora):
            return {"error": "La hora no es válida.", "avanzado": True, "campo": "hora"}
        recordar = bool(datos.get("recordar"))
        if repetir != "no" and not recordar:
            return {"error": "Para repetir la copia sola hay que recordar la contraseña.",
                    "avanzado": True, "campo": "recordar"}
        destino = str(datos.get("destino") or bz.destino_por_defecto())
        if not Path(destino).is_absolute():
            return {"error": "Elige una carpeta para guardar la copia.", "campo": "destino"}
        usuario = str(datos.get("usuario", "")).strip() or correo

        fallos = {}  # servidor -> excepción
        for candidato in bz.candidatos(correo, tipo, servidor, self._ip):
            try:
                sesion = cc.Buzon(candidato, int(puerto), usuario, clave, self._conexion)
            except (imaplib.IMAP4.error, *cc.CORTES, UnicodeError) as error:
                log.info("alta: no se puede entrar en %s", candidato, exc_info=True)
                fallos[candidato] = error
                continue
            sesion.cerrar()
            break
        else:
            return self._fallo_de_alta(fallos, tipo, servidor)

        # otra alta de la misma cuenta pudo terminar mientras esta entraba
        if any(b["correo"] == correo and (not escrito or bz.misma_cuenta(b, correo, candidato))
               for b in bz.cargar()):
            return {"error": "Ese buzón ya está en la lista.", "campo": "correo"}
        buzon = {"id": bz.nuevo_id(), "correo": correo, "usuario": usuario, "tipo": tipo,
                 "servidor": candidato, "puerto": int(puerto), "destino": destino,
                 "repetir": repetir, "hora": hora, "recordar": recordar,
                 "creado": datetime.now().isoformat(timespec="seconds"), "ultima": None}
        if recordar:
            almacen.guardar(candidato, usuario, clave)
        else:
            self._claves[buzon["id"]] = clave
        if not bz.anadir(buzon):
            return {"error": "Ese buzón ya está en la lista.", "campo": "correo"}
        bz.preferir(destino=destino)  # la próxima alta propone la última carpeta usada
        if repetir != "no":
            try:
                self._programar(buzon["id"], repetir, hora)
            except (OSError, RuntimeError) as error:
                bz.actualizar(buzon["id"], repetir="no")
                return {"id": buzon["id"], "aviso": str(error)}
        return {"id": buzon["id"]}

    def _fallo_de_alta(self, fallos, tipo, escrito):
        rechazan = [s for s, e in fallos.items() if clave_mala(e)]
        avanzado = tipo != "google"
        if rechazan and tipo == "google":
            return {"error": "Google no acepta el usuario o la contraseña. Usa la contraseña "
                             "de aplicación.", "campo": "clave"}
        if rechazan:
            return {"error": motivo(fallos[rechazan[-1]], rechazan[-1]), "campo": "clave"}
        if escrito:
            return {"error": motivo(fallos[escrito], escrito), "campo": "servidor",
                    "avanzado": True}
        # lo más útil: un certificado, un límite o un puerto dicen más que "no existe"
        for servidor, error in fallos.items():
            if not isinstance(error, (OSError, EOFError, UnicodeError)) or isinstance(error, ssl.SSLError):
                return {"error": motivo(error, servidor), "avanzado": avanzado}
        if isinstance(fallos.get(bz.SERVIDOR_THEBITS, fallos.get("imap.gmail.com")), OSError):
            # ni el nuestro, que siempre está: el problema es la conexión
            return {"error": SIN_INTERNET, "avanzado": avanzado}
        return {"error": "Servidor no encontrado para tu correo. Escríbelo aquí abajo.",
                "campo": "servidor", "avanzado": avanzado}

    def ajustes(self, ident, datos):
        buzon = bz.buscar(ident)
        if not buzon:
            return {"error": "Ese buzón ya no está."}
        repetir = datos.get("repetir") if datos.get("repetir") in bz.PERIODOS else "no"
        hora = str(datos.get("hora") or "09:00")
        if not HORA.match(hora):
            return {"error": "La hora no es válida."}
        clave = str(datos.get("clave", ""))
        if buzon["tipo"] == "google":
            clave = clave.replace(" ", "")
        recordar = bool(datos.get("recordar"))
        limpieza = datos.get("limpieza", buzon.get("limpieza") or 0)
        limpieza = limpieza if limpieza in MESES_LIMPIEZA else 0
        previsto = buzon.get("limpieza_previsto")
        if limpieza and (repetir == "no" or not recordar):
            if "limpieza" in datos:
                return {"error": "Para limpiar el servidor solo hace falta repetir la copia y "
                                 "recordar la contraseña."}
            limpieza = 0
        proteger = datos.get("proteger", buzon.get("proteger", True)) is not False
        if limpieza and (not buzon.get("limpieza_confirmada") or limpieza != buzon.get("limpieza") or proteger != buzon.get("proteger", True)):
            try:
                _, carpeta = self._para_liberar(ident)
            except Aviso as error:
                return {"error": str(error)}
            _, _, _, previsto, octetos, _ = a_limpiar(carpeta, limpieza, proteger)
            if datos.get("confirmado") is not True:
                return {"confirmar": {"correos": previsto, "bytes": octetos}}
        agenda = dict(buzon.get("agenda") or {})
        anterior = dict(agenda)
        for tipo in dav.TIPOS:
            if tipo in datos:
                agenda[tipo] = str(datos[tipo] or "").strip()
                if agenda[tipo] and not agenda[tipo].startswith("https://"):
                    return {"error": "Las direcciones de contactos y calendario empiezan por https://"}
                if agenda[tipo] and agenda[tipo] != anterior.get(tipo) and datos.get("sitio_confirmado") is not True:
                    sitio = urlsplit(agenda[tipo]).hostname or ""
                    if not mismo_sitio(sitio, buzon):
                        return {"confirmar_sitio": sitio}
        try:
            if clave:
                abrir_sesion(buzon, clave, self._conexion).cerrar()
            else:
                clave = clave_guardada(buzon, self._claves)
            if repetir != "no" and not (recordar and clave):
                return {"error": "Para repetir la copia sola hay que recordar la contraseña."}
            self._programar(ident, repetir, hora)
            if recordar and clave:
                almacen.guardar(buzon["servidor"], buzon["usuario"], clave)
                self._claves.pop(ident, None)  # la nueva manda
            else:
                self._olvidar_clave(buzon)
                if clave:
                    self._claves[ident] = clave
        except (Aviso, OSError, RuntimeError) as error:
            return {"error": str(error)}
        excluir = datos.get("excluir", buzon.get("excluir", []))
        if not isinstance(excluir, list) or not all(isinstance(s, str) for s in excluir):
            return {"error": "Selección de carpetas inválida."}
        if excluir and limpieza:
            return {"error": "Para limpiar automáticamente, incluye todas las carpetas."}
        cambios = {"limpieza_confirmada": bool(limpieza), "excluir": excluir, "repetir": repetir, "hora": hora, "recordar": recordar, "agenda": agenda,
                   "proteger": proteger, "limpieza": limpieza, "limpieza_previsto": previsto if limpieza else None}
        if repetir != buzon["repetir"]:
            cambios["programado_desde"] = datetime.now().isoformat(timespec="seconds")
        bz.actualizar(ident, **cambios)
        return {}

    def _olvidar_clave(self, buzon):
        """Solo si ningún otro buzón usa la misma."""
        if not any(b["id"] != buzon["id"] and b["servidor"] == buzon["servidor"]
                   and b["usuario"] == buzon["usuario"] for b in bz.cargar()):
            almacen.borrar(buzon["servidor"], buzon["usuario"])

    def quitar(self, ident):
        """Quita el buzón, su contraseña y su tarea. Los archivos se quedan."""
        buzon = bz.buscar(ident)
        if not buzon:
            return {}
        if self._trabajo.get("activo") and self._trabajo.get("id") == ident:
            return {"error": "Espera a que termine la copia."}
        try:  # una copia programada en marcha volvería a guardar la contraseña
            with bz.bloqueo(ident):
                self._programar(ident, "no", "")
                self._olvidar_clave(buzon)
                self._claves.pop(ident, None)
                bz.eliminar(ident)
                historial.olvidar(ident)
        except bz.Ocupado:
            return {"error": OCUPADO}
        return {}

    def varios(self, ids, que):
        """Sobre varios buzones: «quitar» del programa (las copias se quedan), «borrar»
        sus copias (el buzón se queda) o «todo». Si borrar falla, ese no se quita."""
        if que not in ("quitar", "borrar", "todo"):
            return {"hechos": 0, "error": "No sabemos qué hacer con esos buzones."}
        hechos, fallos = 0, []
        for ident in ids:
            buzon = bz.buscar(str(ident))
            if not buzon:
                continue
            r = {}
            if que != "quitar":
                carpeta = ruta_larga(bz.carpeta_de(buzon))
                if (carpeta / "resumen.json").is_file() or extras_api.lo_copiado(carpeta):
                    r = self.borrar_copia(buzon["id"])
                elif buzon.get("ultima_correcta") or buzon.get("liberados"):
                    r = {"error": "no vemos su copia, así que no se ha borrado. "
                                  "¿Está conectado el disco?"}
            if que != "borrar" and not r.get("error"):
                r = self.quitar(buzon["id"])
            if r.get("error"):
                fallos.append(f"{buzon['correo']}: {r['error']}")
            else:
                hechos += 1
        return {"hechos": hechos, **({"error": " ".join(fallos)} if fallos else {})}

    # --- correo guardado en archivos -----------------------------------------
    def _importados(self):
        salida = []
        for i in bz.preferencias()["importados"]:
            try:
                carpeta = Path(bz.en_su_unidad(i["carpeta"]))
                salida.append({"id": str(i["id"]), "correo": str(i["nombre"]), "carpeta": str(carpeta),
                               "fecha": str(i["fecha"]), "correos": int(i["correos"]),
                               "esta": (carpeta / "resumen.json").is_file()})
            except (KeyError, TypeError, ValueError, OSError):
                continue
        return salida

    def importar_correo(self, de_carpeta=False):
        """El archivo se elige aquí, en el diálogo de Windows: la pantalla no puede
        pedir que se lea una ruta cualquiera."""
        if not self._ventana:
            return {"nada": True}
        import webview
        if de_carpeta is True:
            elegido = self._ventana.create_file_dialog(webview.FileDialog.FOLDER)
        else:
            elegido = self._ventana.create_file_dialog(
                webview.FileDialog.OPEN, file_types=("Correo (*.pst;*.ost;*.mbox;*.eml)", "Todos (*.*)"))
        return self._importar(elegido[0]) if elegido else {"nada": True}

    def _importar(self, ruta):
        ruta = Path(ruta)
        base = Path(bz.preferencias()["destino"] or bz.destino_por_defecto()) / "Importados"
        destino = extras.sin_pisar(base / extras.nombre_seguro(ruta.name))
        nombre = destino.name

        def funcion(progreso, parar):
            try:
                r = importar.importar(ruta, destino, progreso, parar)
            except importar.NoValido as error:
                return {"estado": "problemas", "correos": 0, "problemas": [str(error)]}
            except (OSError, cc.ErrorDisco):
                log.exception("importar")
                return {"estado": "problemas", "correos": 0,
                        "problemas": ["No se ha podido leer o guardar. Mira que quede sitio en el disco."]}
            if not r["correos"]:
                return {"estado": "cancelada", "correos": 0, "problemas": []}
            ident = json.loads((destino / "resumen.json").read_text(encoding="utf-8"))["importado"]["id"]
            nuevo = {"id": ident, "nombre": nombre, "carpeta": str(destino), "correos": r["correos"],
                     "fecha": date.today().isoformat()}
            bz.cambiar_preferencia("importados", lambda lista: lista + [nuevo])
            problemas = ([f"{r['fallos']} correos estaban dañados o no se han podido leer."]
                         if r["fallos"] else [])
            if r["adjuntos"]:
                problemas.append(f"{r['adjuntos']} adjuntos no se han podido sacar (suelen ser correos "
                                 "reenviados dentro de otro). Ábrelos en Outlook.")
            return {"estado": "cancelada" if r["cancelado"] else "bien", "correos": r["correos"],
                    "problemas": problemas, "importado": ident}

        return self._lanzar({"tipo": "importar", "correo": nombre}, funcion)

    def quitar_importado(self, ident, borrar=False):
        """Lo saca de la lista y, si se pide, borra lo convertido. El original no se toca."""
        hallado = next((i for i in self._importados() if i["id"] == ident), None)
        if not hallado:
            return {}
        carpeta = Path(hallado["carpeta"])
        if borrar is True and hallado["esta"]:
            try:
                marca = json.loads((carpeta / "resumen.json").read_text(encoding="utf-8"))["importado"]["id"]
                if marca != ident:
                    return {"error": "Esa carpeta ya no es la que se importó: no se ha borrado nada."}
                extras_api.borrar_lo_copiado(carpeta)
            except (OSError, ValueError, KeyError, TypeError):
                log.exception("borrar importado")
                return {"error": "No se ha podido borrar. Cierra lo que esté usando la carpeta."}
        bz.cambiar_preferencia("importados", lambda lista: [i for i in lista if i.get("id") != ident])
        return {}

    # --- copiar y restaurar --------------------------------------------------
    def _lanzar(self, datos, funcion, en_cola=False):
        """Un trabajo cada vez. Los que admiten cola esperan su turno."""
        with self._cerrojo:
            if not self._trabajo.get("activo"):
                self._n += 1
                self._empezar(self._n, datos, funcion)
                return {}
            if not en_cola:
                return {"error": "Hay un trabajo en marcha. Espera a que termine."}
            igual = lambda d: all(d.get(k) == datos.get(k) for k in ("tipo", "id", "ids"))
            if not any(igual(e[1]) for e in self._cola):
                self._n += 1
                self._cola.append((self._n, datos, funcion))
            return {"encolado": True}

    def _empezar(self, n, datos, funcion):  # con el cerrojo cogido
        self._parar.clear()
        self._trabajo = {"activo": True, "n": n, "hechos": 0, "total": 0, "carpeta": "", **datos}

        def trabajo():
            try:
                resultado = funcion(lambda paso: self._trabajo.update(paso), self._parar.is_set)
            except Aviso as error:
                resultado = {"estado": "fallo", "correos": 0, "problemas": [str(error)]}
            except Exception:  # que la ventana no se quede esperando
                log.exception("trabajo")
                resultado = {"estado": "fallo", "problemas": [
                    "Algo ha fallado. Vuelve a intentarlo; si se repite, escríbenos a " + AYUDA + "."]}
            with self._cerrojo:
                self._trabajo.update(activo=False, resultado=resultado)
                self._hechos[n] = dict(self._trabajo)
                for viejo in list(self._hechos)[:-20]:
                    del self._hechos[viejo]
                if self._cola:
                    self._empezar(*self._cola.pop(0))

        threading.Thread(target=trabajo, daemon=True).start()

    def cola(self):
        """Lo que se está haciendo, lo que espera y lo terminado sin ver."""
        with self._cerrojo:
            return {"actual": dict(self._trabajo) if self._trabajo.get("activo") else None,
                    "esperan": [{"n": n, "tipo": d["tipo"], "correo": d.get("correo", ""),
                                 "cuantos": len(d.get("ids") or ())} for n, d, _ in self._cola],
                    "hechos": [{"n": n, "tipo": t["tipo"], "id": t.get("id", ""),
                                "correo": t.get("correo", ""),
                                "estado": t["resultado"].get("estado", "bien")}
                               for n, t in self._hechos.items()]}

    def quitar_cola(self, n):
        with self._cerrojo:
            self._cola = [e for e in self._cola if e[0] != n]
        return {}

    def vaciar_cola(self):
        with self._cerrojo:
            self._cola = []
        return {}

    def olvidar_hechos(self, n=None):
        """Quita de la lista lo terminado que ya se ha visto."""
        with self._cerrojo:
            if n is None:
                self._hechos = {}
            else:
                self._hechos.pop(n, None)
        return {}

    def copiar(self, ident, clave=""):
        buzon = bz.buscar(ident)
        if not buzon:
            return {"error": "Ese buzón ya no está."}
        if buzon.get("archivado"):
            return {"error": "Está archivado. Pulsa «Volver a activar» para copiarlo."}
        clave = str(clave) or clave_guardada(buzon, self._claves)
        if not clave:
            return {"falta_clave": True}
        if not libre(ident):
            return {"error": OCUPADO}
        if not buzon["recordar"]:
            self._claves[ident] = clave
        def funcion(progreso, parar):
            if not bz.buscar(ident):  # quitado mientras esperaba turno
                return {"estado": "cancelada", "correos": 0, "problemas": []}
            resultado = hacer_copia(ident, clave, self._conexion, progreso, parar, self._pedir)
            if resultado.get("clave_mal"):
                self._claves.pop(ident, None)  # que la vuelva a preguntar
            return resultado

        return self._lanzar({"tipo": "copia", "id": ident, "correo": buzon["correo"]}, funcion, en_cola=True)

    def _clave_de(self, buzon):
        return clave_guardada(buzon, self._claves)

    def _copia_final(self, ident, clave, progreso, parar):
        return hacer_copia(ident, clave, self._conexion, progreso, parar, self._pedir)

    def _sesion_en(self, buzon, servidor, clave):
        return abrir_sesion({**buzon, "servidor": servidor, "puerto": 993}, clave, self._conexion)

    def copiar_todos(self, solo=None):
        """Un buzón detrás de otro; los que no tienen contraseña se dicen al final."""
        con, sin = [], []
        for buzon in bz.cargar():
            if buzon.get("archivado") or solo and buzon["id"] not in solo:
                continue
            clave = clave_guardada(buzon, self._claves)
            (con if clave else sin).append((buzon, clave))
        if not con:
            if not sin and solo:
                return {"error": "Los marcados están archivados o ya no están."}
            return {"error": "Ningún buzón tiene la contraseña guardada."}

        def funcion(progreso, parar):
            return self._copiar_lista(con, [b["correo"] for b, _ in sin], progreso, parar)

        ids = sorted(b["id"] for b, _ in con)
        return self._lanzar({"tipo": "todos", "correo": "", "ids": ids}, funcion, en_cola=True)

    def _copiar_lista(self, con, sin, progreso, parar, fallidos=()):
        hechos = []
        for n, (buzon, clave) in enumerate(con, 1):
            if parar():
                break
            progreso({"correo": f"{buzon['correo']} ({n} de {len(con)})", "hechos": 0,
                      "total": 0, "carpeta": "", "comprobando": False})
            try:
                r = hacer_copia(buzon["id"], clave, self._conexion, progreso, parar, self._pedir)
            except Aviso as error:
                r = {"estado": "fallo", "correos": 0, "problemas": [str(error)]}
            except Exception:
                log.exception("copiar todos")
                r = {"estado": "fallo", "correos": 0, "problemas": ["Algo ha fallado con este buzón."]}
            hechos.append({"id": buzon["id"], "correo": buzon["correo"], "estado": r["estado"],
                           "correos": r["correos"], "problema": (r["problemas"] or [""])[0]})
        hechos += fallidos
        bien = (len(hechos) == len(con) + len(fallidos) and not sin
                and all(h["estado"] == "bien" for h in hechos))
        return {"estado": "cancelada" if parar() else "bien" if bien else "problemas",
                "buzones": hechos, "sin_clave": list(sin)}

    def alta_varias(self, datos):
        """Añade las cuentas de una lista y las copia una detrás de otra."""
        cuentas, malas = leer_lista(datos.get("lista", ""))
        if malas:
            return {"error": "No entiendo estas líneas: " + ", ".join(map(str, malas[:10]))
                             + ". Cada una es «correo contraseña»."}
        if not cuentas or not all(cuentas.values()):
            return {"error": "Escribe una cuenta por línea: correo, un espacio y su contraseña."}
        comunes = {"repetir": datos.get("repetir"), "hora": datos.get("hora"),
                   "destino": datos.get("destino", ""), "recordar": True}

        def funcion(progreso, parar):
            con, fallidos = [], []
            for n, (correo, clave) in enumerate(cuentas.items(), 1):
                if parar():
                    break
                progreso({"correo": f"{correo} ({n} de {len(cuentas)})", "hechos": 0, "total": 0})
                iguales = [b for b in bz.cargar() if b["correo"] == correo]
                ya = iguales[0] if iguales else None
                try:
                    if len(iguales) > 1:
                        r = {"error": "Hay dos cuentas con esa dirección: cambia la contraseña "
                                      "desde sus ajustes."}
                    elif ya:
                        cambios = {**comunes, "clave": clave}
                        if cambios["repetir"] not in bz.PERIODOS or cambios["repetir"] == "no":
                            # sin repetición elegida, cada una sigue como estaba
                            cambios.update(repetir=ya["repetir"], hora=ya["hora"])
                        r = self.ajustes(ya["id"], cambios)
                        r = r if "error" in r else {"id": ya["id"]}
                    else:
                        r = self._alta({**comunes, "correo": correo, "clave": clave})
                except Exception:
                    log.exception("alta de varias")
                    r = {"error": "No se ha podido añadir."}
                buzon = bz.buscar(r["id"]) if "id" in r else None
                if buzon:
                    con.append((buzon, clave))
                else:
                    fallidos.append({"correo": correo, "estado": "fallo", "correos": 0,
                                     "problema": r.get("error", "No se ha podido añadir.")})
            return self._copiar_lista(con, [], progreso, parar, fallidos)

        return self._lanzar({"tipo": "todos", "correo": ""}, funcion)

    def restaurar_varias(self, datos):
        """Cada copia de una carpeta, a su buzón (también en un servidor nuevo)."""
        raiz, ids = str(datos.get("carpeta", "")), datos.get("ids") or []
        try:  # con ids, cada copia está donde diga su buzón
            posibles = ([bz.carpeta_de(b) for b in bz.cargar() if b["id"] in ids] if ids
                        else sorted(Path(raiz).iterdir()) if raiz else [])
            copias = [p for p in posibles
                      if p.is_dir() and any(nas.metas(ruta_larga(p)))]
        except OSError:
            copias = []
        if not copias:
            return {"error": "En esa carpeta no hay copias. Elige la que contiene una carpeta "
                             "por dirección."}
        cuentas, malas = leer_lista(datos.get("lista", ""))
        if malas:
            return {"error": "No entiendo estas líneas: " + ", ".join(map(str, malas[:10])) + "."}
        if cuentas:
            sobran = set(cuentas) - {bz.correo_de_carpeta(p).lower() for p in copias}
            if sobran:
                return {"error": "No hay copia de: " + ", ".join(sorted(sobran)[:5])}
            copias = [p for p in copias if bz.correo_de_carpeta(p).lower() in cuentas]
        trabajos, fallidos = [], []
        for copia in copias:
            correo = bz.correo_de_carpeta(copia).lower()
            preparado = self.restaurar({"carpeta": str(copia), "correo": correo,
                                        "clave": cuentas.get(correo, ""),
                                        "servidor": datos.get("servidor", ""),
                                        "que": datos.get("que")}, preparar=True)
            if callable(preparado):
                trabajos.append((correo, preparado))
            else:
                fallidos.append({"correo": correo, "estado": "fallo", "correos": 0,
                                 "problema": preparado["error"]})
        if not trabajos:
            return {"error": fallidos[0]["correo"] + ": " + fallidos[0]["problema"]}

        def funcion(progreso, parar):
            hechos = []
            for n, (correo, trabajo) in enumerate(trabajos, 1):
                if parar():
                    break
                progreso({"correo": f"{correo} ({n} de {len(trabajos)})", "hechos": 0, "total": 0,
                          "carpeta": ""})
                try:
                    r = trabajo(progreso, parar)
                except Exception:
                    log.exception("restaurar varias")
                    r = {"estado": "fallo", "problemas": ["Algo ha fallado con este buzón."]}
                hechos.append({"correo": correo, "estado": r["estado"],
                               "correos": r.get("subidos", 0),
                               "problema": (r["problemas"] or [""])[0]})
            bien = (len(hechos) == len(trabajos) and not fallidos
                    and all(h["estado"] == "bien" for h in hechos))
            return {"estado": "cancelada" if parar() else "bien" if bien else "problemas",
                    "buzones": hechos + fallidos, "sin_clave": []}

        return self._lanzar({"tipo": "restaurar_varias", "correo": ""}, funcion)

    def cancelar(self):
        self._parar.set()
        return {}

    def comprobar(self, ident):
        """Vuelve a leer todos los archivos de la copia, sin conectarse."""
        buzon = bz.buscar(ident)
        if not buzon:
            return {"error": "Ese buzón ya no está."}
        carpeta = ruta_larga(bz.carpeta_de(buzon))
        if not (carpeta / "resumen.json").is_file():
            return {"error": "La carpeta no está. ¿Está conectado el disco?"}
        if not libre(ident):
            return {"error": OCUPADO}

        def funcion(progreso, parar):
            progreso({"comprobando": True})
            try:
                with bz.bloqueo(ident):
                    total, octetos, problemas = cc.verificar(carpeta, completa=True, parar=parar)
                    if problemas:
                        self._anotar_dano(ident, carpeta, total, problemas[:20])
            except cc.Cancelado:
                return {"estado": "cancelada", "correos": 0, "problemas": []}
            historial.anotar(ident, "comprobacion", estado="problemas" if problemas else "bien",
                             correos=total, problema=(problemas or [""])[0])
            return {"estado": "problemas" if problemas else "bien", "correos": total,
                    "bytes": octetos, "problemas": problemas[:20]}

        return self._lanzar({"tipo": "comprobacion", "id": ident, "correo": buzon["correo"]},
                            funcion, en_cola=True)

    def _anotar_dano(self, ident, carpeta, total, problemas):
        """Inicio deja de decir que está todo, y la próxima copia relee y repara."""
        try:
            ruta = carpeta / "resumen.json"
            resumen = json.loads(ruta.read_text(encoding="utf-8"))
            cc.escribir_json(ruta, {**resumen, "completo": False})
        except (OSError, ValueError, TypeError, cc.ErrorDisco):
            log.warning("no se puede anotar en la copia", exc_info=True)
        bz.actualizar(ident, ultima={
            "estado": "problemas", "correos": total, "problemas": problemas,
            "fecha": datetime.now().isoformat(timespec="seconds")})

    def mirar_copia(self, carpeta):
        """Cuántos correos hay en una carpeta de copia."""
        ruta = ruta_larga(str(carpeta))
        metas = sorted(nas.metas(ruta)) if str(carpeta) else []
        if not metas and str(carpeta):
            # han elegido la carpeta que contiene las copias
            try:
                dentro = [p for p in sorted(Path(str(carpeta)).iterdir())
                          if p.is_dir() and any(nas.metas(ruta_larga(p)))]
            except OSError:
                dentro = []
            if len(dentro) == 1:
                return self.mirar_copia(str(dentro[0]))
            if dentro:
                return {"error": "Ahí dentro hay varias copias. Elige la carpeta con tu dirección: "
                                 + ", ".join(p.name for p in dentro[:5]) + "."}
        if not metas:
            return {"error": "En esa carpeta no hay ninguna copia."}
        ultima = cc.carpetas_de_la_ultima(ruta, metas)
        hay_ultima = any((m.parent / "presentes.json").exists() for m in metas)
        return {"carpeta": str(carpeta), "correo": bz.correo_de_carpeta(ruta), "hay_ultima": hay_ultima,
                "ultima": sum(len(cc.fichas_a_restaurar(m.parent, True))
                              for m in metas if m.parent.relative_to(ruta).as_posix() in ultima),
                "todo": sum(len(cc.fichas_a_restaurar(m.parent, False)) for m in metas)}

    def _cuenta_de(self, correo, servidor, origen):
        """La cuenta guardada a la que se restaura; None si no hay o no se sabe cuál."""
        iguales = [b for b in bz.cargar() if b["correo"] == correo]
        for b in iguales:
            if servidor and bz.misma_cuenta(b, correo, servidor):
                return b
        if len(iguales) == 1:
            return iguales[0]
        if not servidor:  # la copia que se restaura dice de quién es
            origen = os.path.normcase(str(ruta_larga(str(origen))))
            return next((b for b in iguales
                         if os.path.normcase(str(ruta_larga(bz.carpeta_de(b)))) == origen), None)
        return None

    def restaurar(self, datos, preparar=False):
        origen = Path(str(datos.get("carpeta", "")))
        correo = str(datos.get("correo", "")).strip().lower()
        if not bz.CORREO.match(correo):
            return {"error": "Escribe el correo de destino completo."}
        if "error" in self.mirar_copia(origen):
            return {"error": "En esa carpeta no hay ninguna copia."}
        escrito = str(datos.get("servidor", "")).strip()
        guardado = self._cuenta_de(correo, escrito, origen)
        if not guardado and not escrito and sum(b["correo"] == correo for b in bz.cargar()) > 1:
            return {"error": "Hay dos cuentas con esa dirección: escribe el servidor de destino."}
        tipo = guardado["tipo"] if guardado else bz.tipo_de(correo, self._mx)
        clave = str(datos.get("clave", ""))
        if tipo == "google":
            clave = clave.replace(" ", "")
        servidor = str(datos.get("servidor", "")).strip()
        # la contraseña guardada solo viaja a su propio servidor
        if guardado and servidor in ("", guardado["servidor"]):
            clave = clave or clave_guardada(guardado, self._claves)
        if not clave:
            return {"error": "Escribe la contraseña del buzón de destino.", "campo": "clave"}
        if servidor and not bz.SERVIDOR.match(servidor):
            return {"error": "El servidor es solo el nombre, como mail.tuempresa.com."}
        puerto = guardado["puerto"] if guardado else bz.PUERTO
        usuario = guardado["usuario"] if guardado else correo
        if guardado and not servidor:
            servidores = [guardado["servidor"]]
        else:
            servidores = bz.candidatos(correo, tipo, servidor, self._ip)
        solo_ultima = datos.get("que") != "todo"
        solo = None
        if datos.get("solo") == []:
            return {"error": "Marca alguna carpeta."}
        if datos.get("solo"):
            solo = {}
            for elegido in datos["solo"]:
                carpeta, clave_correo = str(elegido.get("dir", "")), elegido.get("clave")
                if clave_correo is None:
                    solo[carpeta] = None
                elif solo.get(carpeta, set()) is not None:
                    solo.setdefault(carpeta, set()).add(str(clave_correo))

        entre = [datos.get(k) if isinstance(datos.get(k), (int, float)) else None
                 for k in ("desde", "hasta")]

        def funcion(progreso, parar):
            sesion, ultimo = None, "No se puede conectar con el buzón de destino."
            rechazada = False
            for candidato in servidores:
                try:
                    sesion = abrir_sesion({"servidor": candidato, "puerto": puerto,
                                           "usuario": usuario}, clave, self._conexion)
                    break
                except UnicodeError:
                    continue
                except Aviso as error:
                    # la contraseña rechazada dice más que "no se puede conectar"
                    if isinstance(error, ClaveRechazada) or not rechazada:
                        ultimo = str(error)
                        rechazada = rechazada or isinstance(error, ClaveRechazada)
            if not sesion:
                return {"estado": "fallo", "problemas": [ultimo]}
            avisos = []
            if guardado and guardado.get("limpieza"):
                # lo restaurado es antiguo: la limpieza se lo volvería a llevar
                bz.actualizar(guardado["id"], limpieza=0, limpieza_previsto=None)
                avisos.append("La limpieza automática queda desactivada para que no vuelva a "
                              "borrar lo recuperado. Puedes activarla en el buzón, en «Copia automática».")
            destino = "destino-" + hashlib.sha1(correo.encode()).hexdigest()[:12]
            try:
                with bz.bloqueo(destino), (bz.bloqueo(guardado["id"]) if guardado
                                          else contextlib.nullcontext()):
                    subidos, omitidos, fallos = cc.restaurar_buzon(
                        sesion, ruta_larga(origen), aviso=avisos.append, solo_ultima=solo_ultima,
                        progreso=progreso, parar=parar, solo=solo, entre=entre)
            except bz.Ocupado:
                return {"estado": "fallo", "problemas": ["Ya se está recuperando correo en ese buzón."]}
            except cc.Cancelado:
                return {"estado": "cancelada", "problemas": ["Has parado la recuperación."]}
            finally:
                sesion.cerrar()
            agenda = {"problemas": []}
            # contactos y calendarios van enteros: no tienen carpetas ni fechas de correo que filtrar
            if self._pedir and solo is None and entre == [None, None] and tipo != "google":
                try:
                    propias = guardado and candidato == guardado["servidor"]
                    escritas = (guardado.get("agenda") or {}) if propias else {}
                    agenda = dav.restaurar(
                        cliente_dav(correo, usuario, clave, candidato, escritas, self._pedir),
                        ruta_larga(origen), correo, candidato, escritas, parar)
                except Exception:  # noqa: BLE001 - el correo ya está restaurado
                    log.exception("restaurar agenda")
                    agenda = {"problemas": ["No se han podido recuperar contactos y calendarios."]}
            if (subidos and guardado and guardado.get("liberados")
                    and ruta_larga(origen) == ruta_larga(bz.carpeta_de(guardado))):
                vueltos = min(subidos, guardado["liberados"])
                bz.actualizar(guardado["id"], liberados=guardado["liberados"] - vueltos,
                              correos_correctos=(guardados(guardado) or 0) + vueltos)
            deorigen = next((b for b in bz.cargar()
                             if ruta_larga(bz.carpeta_de(b)) == ruta_larga(origen)), guardado)
            if deorigen:
                historial.anotar(deorigen["id"], "restauracion", destino=correo, subidos=subidos,
                                 omitidos=omitidos, fallos=fallos,
                                 contactos=agenda.get("contactos"), citas=agenda.get("calendarios"),
                                 estado="problemas" if fallos or agenda["problemas"] else "bien")
            return {"estado": "problemas" if fallos or agenda["problemas"] else "bien",
                    "subidos": subidos, "omitidos": omitidos, "fallos": fallos,
                    "contactos": agenda.get("contactos"), "calendarios": agenda.get("calendarios"),
                    "problemas": [carpeta_legible(a.strip()) for a in avisos
                                  if not a.endswith("hecho")] + agenda["problemas"]}

        if preparar:
            return funcion
        return self._lanzar({"tipo": "restauracion", "correo": correo}, funcion)

    # --- liberar espacio -----------------------------------------------------
    def _para_liberar(self, ident):
        """(buzón, carpeta) si se puede borrar; si no, Aviso."""
        buzon = bz.buscar(ident)
        if not buzon:
            raise Aviso("Ese buzón ya no está.")
        if buzon["tipo"] == "google":
            raise Aviso("En Gmail no se puede liberar espacio desde aquí: sus etiquetas "
                        "comparten los mismos correos. Hazlo desde Gmail.")
        carpeta = ruta_larga(bz.carpeta_de(buzon))
        try:
            resumen = json.loads((carpeta / "resumen.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            resumen = {}
        if not resumen.get("completo"):
            raise Aviso("Primero haz una copia correcta: solo se borra lo que está copiado.")
        return buzon, carpeta

    def liberar_plan(self, ident):
        try:
            buzon, carpeta = self._para_liberar(ident)
        except Aviso as error:
            return {"error": str(error)}
        inventario = lb.inventario(carpeta)
        self._vistos[ident] = self._foto(carpeta, inventario)
        return {"correo": buzon["correo"], "destino": str(bz.carpeta_de(buzon)),
                "cuota": buzon.get("cuota"), "carpetas": inventario}

    @staticmethod
    def _foto(carpeta, inventario):
        foto = {}
        for c in inventario:
            indice = cc.leer_indice(carpeta / c["dir"])
            foto.update({(c["dir"], m[4]): indice[m[4]].get("sha256") for m in c["correos"]})
        return foto

    def liberar_muestra(self, ident, datos):
        """Los cien correos más grandes de los que se van a borrar."""
        try:
            buzon, carpeta = self._para_liberar(ident)
            claves = lb.elegidos(carpeta, lb.filtro({**datos, "conservar_destacados": buzon.get("proteger", True)}))
        except (Aviso, ValueError) as error:
            return {"error": str(error)}
        todos = []
        for directorio, elegidas in claves.items():
            indice = cc.leer_indice(carpeta / directorio)
            todos += [(indice[c]["bytes"], directorio, c, indice[c]) for c in elegidas]
        todos.sort(key=lambda t: t[0], reverse=True)
        salida = []
        for peso, directorio, clave, ficha in todos[:100]:
            datos_de = ficha.get("cab")
            if not isinstance(datos_de, dict):
                try:
                    datos_de = buscar._cabecera(carpeta / directorio / f"{clave}.eml")
                except OSError:
                    datos_de = {}
            momento = cc.instante(str(ficha["fecha"]))
            salida.append({"dir": directorio, "clave": clave, "bytes": peso,
                           "fecha": momento if isinstance(momento, float) else None,
                           "de": datos_de.get("de", ""), "asunto": datos_de.get("asunto", "")})
        return {"total": len(todos), "correos": salida}

    def liberar(self, ident, datos, clave=""):
        try:
            buzon, carpeta = self._para_liberar(ident)
            filtro = lb.filtro({**datos, "conservar_destacados": buzon.get("proteger", True)})
        except (Aviso, ValueError) as error:
            return {"error": str(error)}
        # la lista se cierra ahora: nunca se borra un correo que no se haya visto contado
        vistos = self._vistos.get(ident)
        if vistos is None:
            return {"error": "Vuelve a abrir «Liberar espacio»."}
        claves = {d: {c for c in cs if (d, c) in vistos}
                  for d, cs in lb.elegidos(carpeta, filtro).items()}
        claves = {d: cs for d, cs in claves.items() if cs}
        if not claves:
            return {"error": "No hay ningún correo que borrar con esas opciones."}
        clave = str(clave) or clave_guardada(buzon, self._claves)
        if not clave:
            return {"falta_clave": True}
        if not libre(ident):
            return {"error": OCUPADO}

        def funcion(progreso, parar):
            progreso({"fase": "copia"})
            previa = hacer_copia(ident, clave, self._conexion, progreso, parar, self._pedir)
            nada = {"borrados": 0, "bytes": 0, "dudosos": 0}
            if previa["estado"] != "bien":
                if previa.get("clave_mal"):
                    self._claves.pop(ident, None)
                return {**nada, "estado": "cancelada" if previa["estado"] == "cancelada" else "fallo",
                        "problemas": ["No se ha borrado nada: la copia de antes no ha salido bien."]
                                     + previa["problemas"]}
            progreso({"fase": "borrado", "comprobando": False, "hechos": 0, "total": 0,
                      "bytes": 0, "carpeta": ""})
            try:
                with bz.bloqueo(ident):
                    sesion = abrir_sesion(buzon, clave, self._conexion)
                    try:
                        balance = lb.liberar(sesion, carpeta, claves, filtro, progreso, parar,
                                             vistas=vistos)
                        self._anotar_liberados(ident, carpeta, None)
                        cuota = lb.cuota(sesion)
                        if cuota:
                            bz.actualizar(ident, cuota=list(cuota))
                    finally:
                        sesion.cerrar()
            except (bz.Ocupado, Aviso, lb.NoSePuede) as error:
                return {**nada, "estado": "fallo", "problemas": [str(error)]}
            except cc.Cancelado:
                return {**nada, "estado": "cancelada", "problemas": []}
            estado = ("cancelada" if balance["parado"] else
                      "problemas" if balance["problemas"] or balance["dudosos"] else "bien")
            historial.anotar(ident, "liberar", estado=estado, borrados=balance["borrados"],
                             bytes=balance["bytes"], problema=(balance["problemas"] or [""])[0])
            return {**balance, "estado": estado, "cuota": list(cuota) if cuota else None,
                    "antes": buzon.get("cuota")}

        return self._lanzar({"tipo": "liberar", "id": ident, "correo": buzon["correo"]}, funcion)

    @staticmethod
    def _anotar_liberados(ident, carpeta, cuota):
        fuera = solo_en_la_copia(carpeta)
        quedan = sum(len(c["correos"]) for c in lb.inventario(carpeta))
        cambios = {"liberados": fuera, "correos_correctos": quedan, "en_servidor": None}
        ultima = (bz.buscar(ident) or {}).get("ultima")
        if ultima:
            cambios["ultima"] = {**ultima, "correos": quedan}
        if cuota:
            cambios["cuota"] = list(cuota)
        bz.actualizar(ident, **cambios)

    def devolver(self, ident, clave=""):
        """Sube otra vez lo que se borró la última vez."""
        buzon = bz.buscar(ident)
        if not buzon:
            return {"error": "Ese buzón ya no está."}
        carpeta = ruta_larga(bz.carpeta_de(buzon))
        anotados = {m.parent.relative_to(carpeta).as_posix(): lb.liberados(m.parent) for m in nas.metas(carpeta)}
        ultimo = max((l for d in anotados.values() for l in d.values()), default=None)
        solo = [{"dir": d, "clave": c} for d, lotes in anotados.items()
                for c, l in lotes.items() if l == ultimo]
        if not solo:
            return {"error": "No hay nada que devolver."}
        return self.restaurar({"carpeta": str(bz.carpeta_de(buzon)), "correo": buzon["correo"],
                               "que": "todo", "solo": solo, "clave": clave})

    def restaurar_plan(self, carpeta):
        """Carpetas de una copia y la fecha de cada correo, para elegir qué devolver."""
        ruta = ruta_larga(str(carpeta))
        metas = sorted(nas.metas(ruta)) if str(carpeta) else []
        if not metas:
            return {"error": "En esa carpeta no hay ninguna copia."}
        ultimas = cc.carpetas_de_la_ultima(ruta, metas)
        salida = []
        for meta in metas:
            en_ultima = ({f["clave"] for f in cc.fichas_a_restaurar(meta.parent, True)}
                         if meta.parent.relative_to(ruta).as_posix() in ultimas else set())
            correos = []
            for ficha in cc.fichas_a_restaurar(meta.parent, False):
                momento = cc.instante(str(ficha["fecha"]))
                correos.append([momento if isinstance(momento, float) else None,
                                ficha["clave"] in en_ultima])
            salida.append({"dir": meta.parent.relative_to(ruta).as_posix(), "partes": nas.segmentos(json.loads(meta.read_text("utf8"))), "nombre": buscar.nombre_de_carpeta(meta),
                           "correos": correos})
        salida.sort(key=lambda c: (c["nombre"] != "Entrada", c["nombre"].casefold()))
        return {"carpetas": salida}

    def historial(self, ident):
        """Qué hay copiado de cada carpeta y qué se ha hecho con el buzón."""
        buzon = bz.buscar(ident)
        if not buzon:
            return {"error": "Ese buzón ya no está."}
        try:
            filas = json.loads((ruta_larga(bz.carpeta_de(buzon)) / "resumen.json")
                               .read_text(encoding="utf-8"))["carpetas"]
        except (OSError, ValueError, KeyError, TypeError):
            filas = []
        try:  # el archivo está en la carpeta de la copia: puede venir tocado
            carpetas = [{"partes": f.get("partes"), "nombre": carpeta_legible(str(f["carpeta"])), "copiados": int(f["copiados"]),
                         "en_servidor": int(f["en_servidor"]),
                         "bien": "error" not in f and f["copiados"] == f["en_servidor"]} for f in filas]
        except (KeyError, TypeError, ValueError):
            carpetas = []
        carpetas.sort(key=lambda c: (c["bien"], c["nombre"] != "Entrada", c["nombre"].casefold()))
        return {"correo": buzon["correo"], "carpetas": carpetas, "sucesos": historial.leer(ident)}

    # --- dentro de la copia --------------------------------------------------
    def carpetas_copia(self, ident):
        buzon = bz.buscar(ident)
        if not buzon:
            return []
        base = ruta_larga(bz.carpeta_de(buzon))
        filas = []
        try:
            for meta in nas.metas(base):
                datos = json.loads(meta.read_text("utf8"))
                filas.append(dict(partes=nas.segmentos(datos), nombre=datos["nombre_imap"]))
        except (OSError, ValueError, KeyError):
            return []
        return filas

    def actualizar_indice(self, carpeta):
        import indice_local
        try:
            self._avance_indice = 0
            n = indice_local.actualizar(ruta_larga(carpeta),
                progreso=lambda n: setattr(self, "_avance_indice", n))
            return {"nuevos": n}
        except Exception as error:
            log.exception("indexar")
            return {"error": f"No se actualizó el índice. {error}"}

    def progreso_indice(self):
        return getattr(self, "_avance_indice", 0)

    def ver_indexado(self, datos):
        import indice_local
        try:
            return indice_local.mensaje(ruta_larga(datos["carpeta"]), datos["dir"], datos["clave"])
        except Exception as error:
            return {"error": f"No se puede abrir el mensaje. {error}"}

    def consultar_indice(self, carpeta, filtros):
        import indice_local
        try:
            return indice_local.consultar(ruta_larga(carpeta), filtros)
        except Exception as error:
            return {"error": str(error)}

    def buscar(self, datos):
        origen = ruta_larga(str(datos.get("carpeta", "")))
        if not str(datos.get("carpeta", "")) or not any(nas.metas(origen)):
            return {"error": "La carpeta no está. ¿Está conectado el disco?"}
        return buscar.buscar(origen, str(datos.get("texto", "")), str(datos.get("dir", "")),
                             bool(datos.get("borrados")))

    def ver(self, datos):
        try:
            correo = buscar.leer(ruta_larga(str(datos.get("carpeta", ""))),
                                 str(datos.get("dir", "")), str(datos.get("clave", "")))
        except OSError:
            correo = None
        return correo or {"error": "Ese correo ya no está en la copia."}

    def accion_archivo(self, datos, accion):
        import email.policy
        import tempfile
        ruta = buscar.archivo(ruta_larga(datos["carpeta"]), datos["dir"], datos["clave"])
        if not ruta:
            return {"error": "No hay acceso al mensaje original."}
        try:
            if accion == "responder":
                msg = email.message_from_bytes(ruta.read_bytes(), policy=email.policy.default)
                correo = (msg.get("Reply-To") or msg["From"]).addresses[0].addr_spec
                asunto = urllib.parse.urlencode({"subject": "Re: " + str(msg["Subject"] or "")},
                                                quote_via=urllib.parse.quote)
                os.startfile("mailto:" + urllib.parse.quote(correo, safe="@") + "?" + asunto)
                return {}
            if accion == "abrir":
                destino = tempfile.mkdtemp(prefix="correo-")
            else:
                destino = self.elegir_carpeta()
                if not destino:
                    return {}
            if accion == "adjuntos":
                n, fallos = extras.sacar_adjuntos([ruta], destino)
                return {"error": "No se pudieron guardar todos los adjuntos."} if fallos else {"n": n}
            copia = extras.sin_pisar(Path(destino) / ruta.name)
            with copia.open("xb") as salida, ruta.open("rb") as entrada:
                shutil.copyfileobj(entrada, salida)
            extras.marcar_de_internet(copia)
            if accion == "abrir":
                os.startfile(copia)
            return {"n": 1}
        except Exception as error:
            return {"error": str(error)}


    def abrir_correo(self, datos):
        return self.accion_archivo(datos, "abrir")

    # --- Windows -------------------------------------------------------------
    def elegir_carpeta(self, actual=""):
        if not self._ventana:
            return ""
        import webview
        elegida = self._ventana.create_file_dialog(webview.FileDialog.FOLDER, directory=str(actual))
        return elegida[0] if elegida else ""

    def abrir_carpeta(self, ident):
        buzon = bz.buscar(ident)
        carpeta = buzon and bz.carpeta_de(buzon)
        if not carpeta or not carpeta.is_dir():
            return {"error": "La carpeta no está. ¿Está conectado el disco?"}
        os.startfile(carpeta)
        return {}

    def enviar_opinion(self, texto):
        """Abre el programa de correo con el mensaje escrito. No se envía nada solo."""
        texto = str(texto).strip()[:1500]
        if not texto:
            return {"error": "Escribe algo antes de enviarlo."}
        webbrowser.open(f"mailto:{AYUDA}?subject="
                        + urllib.parse.quote(f"Opinión sobre Thebits Mail Backup {VERSION}")
                        + "&body=" + urllib.parse.quote(texto))
        return {}

    def abrir_enlace(self, url):
        if url in ENLACES:
            webbrowser.open(url)
        return {}
