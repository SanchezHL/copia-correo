"""Thebits Mail Backup: ventana, copia programada (--copia ID) y revisión (--revisar)."""
import ctypes
import os
import subprocess
import sys
import threading
import webbrowser
from urllib.parse import urlsplit
import winreg
from pathlib import Path

import almacen
import app_api
import bandeja
import buzones as bz
import registro
import tareas

TITULO = "Thebits Mail Backup"


def recurso(ruta):
    """Dentro del .exe, PyInstaller descomprime los archivos en _MEIPASS."""
    return str(Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / ruta)


def avisar(texto):
    # 0x30 icono de atención, 0x40000 siempre visible
    ctypes.windll.user32.MessageBoxW(None, texto, TITULO, 0x30 | 0x40000)


def avisar_aparte(texto):
    """El aviso espera un clic: en otro proceso, para no dejar la tarea abierta."""
    orden = [sys.executable] + ([] if getattr(sys, "frozen", False) else [__file__])
    subprocess.Popen(orden + ["--aviso", texto], close_fds=True,
                     env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})


def hay_webview2():
    cliente = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for raiz, ruta in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\" + cliente),
                       (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + cliente),
                       (winreg.HKEY_CURRENT_USER, "Software\\" + cliente)):
        try:
            with winreg.OpenKey(raiz, ruta) as clave:
                if winreg.QueryValueEx(clave, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False


def copia_programada(ident, avisar=avisar_aparte, hacer=app_api.hacer_copia,
                     limpiar=app_api.limpiar):
    buzon = bz.buscar(ident)
    if not buzon or buzon.get("archivado"):
        return 0
    try:
        clave = app_api.clave_guardada(buzon, {})
        if not clave:
            resultado = {"estado": "fallo", "correos": 0,
                         "problemas": ["No hay contraseña guardada."]}
            bz.actualizar(ident, ultima={**resultado, "fecha": bz.datetime.now().isoformat()})
        else:
            resultado = hacer(ident, clave)
    except app_api.Aviso as aviso:
        registro.log.info("copia programada sin hacer: %s", aviso)
        return 0  # ya hay otra copia de este buzón en marcha
    except Exception as error:  # sin ventana no hay nadie que vea un volcado
        registro.log.exception("copia programada")
        resultado = {"estado": "fallo", "problemas": [str(error)]}
    if resultado["estado"] == "bien":
        problema = limpiar(ident, app_api.clave_guardada(buzon, {}))
        if problema:
            avisar(f"La copia de {buzon['correo']} está bien.\n\n{problema}")
        return 0
    detalle = " ".join(resultado["problemas"][:3])
    avisar(f"La copia de {buzon['correo']} no se ha podido completar.\n\n{detalle}\n\n"
           "Abre «Thebits Mail Backup» para terminarla.")
    return 1


def revisar(avisar=avisar_aparte):
    atrasados = [b["correo"] for b in bz.cargar() if bz.atrasado(b)]
    if atrasados:
        avisar("Hace demasiado que no se copia:\n\n" + "\n".join(atrasados)
               + "\n\nAbre «Thebits Mail Backup» y pulsa «Copiar ahora».")
    return 0


def desinstalar(credenciales):
    """Lo llama el desinstalador. Las copias de correo no se tocan nunca."""
    try:
        lista = bz.cargar()
    except OSError:
        lista = []
    tareas.borrar_todas([b["id"] for b in lista])
    try:
        tareas.poner_arranque(False)
    except OSError:
        pass
    if credenciales:
        for b in lista:
            almacen.borrar(b["servidor"], b["usuario"])
    return 0


def ya_abierta(traer=True):
    """Una sola ventana: si ya hay otra, se trae al frente."""
    nucleo = ctypes.WinDLL("kernel32", use_last_error=True)
    nucleo.CreateMutexW(None, False, "CopiaCorreo-ventana")  # dura lo que el proceso
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return False
    if not traer or bandeja.pedir_mostrar():  # puede estar escondida junto al reloj
        return True
    otra = ctypes.windll.user32.FindWindowW(None, "Copia de correo")  # una versión anterior al cambio de nombre
    if otra:
        ctypes.windll.user32.ShowWindow(otra, 9)  # restaurar si está minimizada
        ctypes.windll.user32.SetForegroundWindow(otra)
    return True


def solo_la_interfaz(ventana):
    """La ventana no sale de sus propias pantallas, pase lo que pase dentro."""
    propia = urlsplit(ventana.real_url)[:2]

    def al_navegar(_, args):
        if urlsplit(str(args.Uri))[:2] != propia:
            args.Cancel = True

    ventana.native.webview.NavigationStarting += al_navegar


def ventana(minimizada=False):
    if ya_abierta(traer=not minimizada):
        return 0
    import webview

    if not hay_webview2():
        si = ctypes.windll.user32.MessageBoxW(
            None, "Falta un componente gratuito de Windows (WebView2).\n\n"
            "¿Abrimos la página de Microsoft para instalarlo? Después vuelve a abrir el programa.",
            TITULO, 0x4 | 0x20 | 0x40000)
        if si == 6:
            webbrowser.open("https://developer.microsoft.com/microsoft-edge/webview2/")
        return 1
    api = app_api.Api()
    threading.Thread(target=api._reprogramar, daemon=True).start()
    escondida = minimizada and bz.preferencias()["bandeja"]  # al encender, solo el icono
    api._ventana = webview.create_window(
        TITULO, recurso("ui/index.html"),
        width=1180, height=780, min_size=(420, 560), background_color="#F8F8F8",
        minimized=minimizada and not escondida, hidden=escondida)
    api._ventana.expose(*app_api.publicos(api))
    icono = None

    def preparar():
        nonlocal icono
        solo_la_interfaz(api._ventana)
        try:
            icono = bandeja.Icono(api._ventana, api)
            bandeja.escuchar(icono.abrir)
        except Exception:
            registro.log.exception("no se ha podido poner el icono")
            if escondida:
                api._ventana.show()

    api._ventana.events.before_show += preparar

    def al_cerrar():
        if icono and icono.activo():
            api._ventana.hide()  # sigue junto al reloj; «Salir» está en el icono
            return False
        if not api.estado_trabajo().get("activo"):
            return True
        if api.estado_trabajo()["tipo"] in ("liberar", "mover", "importar"):
            if icono:
                icono.saliendo = False
            # cortarlos a medias deja correos marcados o una copia a medio mover
            haciendo = {"mover": "moviendo una copia", "importar": "importando correo"}.get(
                api.estado_trabajo()["tipo"], "liberando espacio")
            if api._ventana.create_confirmation_dialog(
                    TITULO, f"Se está {haciendo}. ¿Pararlo? Podrás cerrar en unos segundos."):
                api.vaciar_cola()
                api.cancelar()
            return False
        que = {"copia": "una copia", "restauracion": "una recuperación",
               "restaurar_varias": "una recuperación", "comprobacion": "una comprobación",
               "todos": "una copia", "archivo": "una copia final",
               "segunda": "una segunda copia", "comparar": "una comparación"}.get(api.estado_trabajo()["tipo"], "un trabajo")
        if api._ventana.create_confirmation_dialog(
                TITULO, f"Hay {que} en marcha. ¿Cerrar y dejarla a medias?"):
            api.vaciar_cola()
            api.cancelar()
            return True
        if icono:
            icono.saliendo = False
        return False

    api._ventana.events.closing += al_cerrar
    webview.start(gui="edgechromium")
    return 0


def main(argv):
    if argv[:1] == ["--desinstalar"]:
        return desinstalar("--credenciales" in argv)
    registro.activar(argv[0] if argv else "ventana")
    if argv[:1] == ["--copia"] and len(argv) == 2:
        return copia_programada(argv[1])
    if argv[:1] == ["--aviso"] and len(argv) == 2:
        avisar(argv[1])
        return 0
    if argv == ["--revisar"]:
        return revisar()
    return ventana(minimizada=argv == ["--minimizado"])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
