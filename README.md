> **Piloto de archivo NAS.** Lee [ARCHIVO.md](ARCHIVO.md) para probar esta rama. Las instrucciones de descarga siguientes corresponden al proyecto original.

# Thebits Mail Backup

Guarda en tu ordenador una copia de tu correo (IMAP), compruébala y recupéralo cuando haga falta. Para Windows.

Hecha por [Thebits](https://thebits.net) para los clientes de su hosting. **Libre para cualquiera.**

![Pantalla de inicio](docs/capturas/inicio.png)

## Instalar o actualizar

Abre **PowerShell** y pega:

```powershell
irm https://raw.githubusercontent.com/Adriachampion/copia-correo/main/instalar.ps1 | iex
```

Descarga la última versión, comprueba su SHA-256 e instala solo para tu usuario, sin administrador. Antes de actualizar, cierra la aplicación.

¿Prefieres hacerlo a mano? Descarga el `Setup.exe` desde [Releases](https://github.com/Adriachampion/copia-correo/releases/latest). Como no está firmado, Windows puede avisar: «Más información» → «Ejecutar de todas formas».

**Sin instalar:** descarga el ZIP portable de Releases, descomprímelo y abre `CopiaCorreo.exe`. Ajustes y copias se quedan en esa carpeta; las contraseñas y las copias programadas, en cada ordenador.

## Qué hace

| | |
|---|---|
| ![Añadir un buzón](docs/capturas/alta.png) | **Copia** todas las carpetas a archivos `.eml`, que abren Outlook o Thunderbird. Una vez o cada día, semana o mes. |
| ![Buscar en la copia](docs/capturas/buscar.png) | **Busca** en la copia por persona, dirección o asunto, también lo que ya borraste. |
| ![Confirmar antes de recuperar](docs/capturas/restaurar.png) | **Recupera** todo, una carpeta o un solo correo. No borra ni duplica. |

- **Importa** correo de archivos PST y OST de Outlook, MBOX o EML, para verlo, buscarlo y recuperarlo como una copia.
- **Comprueba** cada archivo guardado y avisa si falta algo.
- **Contactos y calendarios** (CardDAV y CalDAV), si tu servidor los ofrece: se copian y se recuperan sin duplicar ni enviar invitaciones.
- **Liberar espacio**: borra del servidor lo antiguo, solo después de comprobar que está en la copia.
- **Limpieza automática** (desactivada de fábrica): deja en el servidor solo los últimos 6 meses, 1 año o 2 años tras cada copia programada correcta.
- **Varias cuentas a la vez**: se añaden desde una lista, se copian todas y se recuperan en bloque, también en un hosting nuevo.
- **Historial** de cada buzón: qué carpetas están copiadas y qué se ha recuperado o borrado.
- **Secciones y etiquetas** para ordenar muchos buzones, con informe en PDF.
- **Segunda copia** en disco USB o NAS, revisión de la copia y avisos de cambios raros.
- **Archivo** de buzones de personas que se van, **cambio de hosting** paso a paso y lista de adjuntos grandes.
- **Icono junto al reloj**, horario y límite de velocidad.
- **Espacio**: cuánto ocupan las copias en cada disco, mover o borrar una copia y aviso de tamaño. Ninguna copia se borra sola.
- **Versiones nuevas**: al abrir avisa si hay una publicada; no descarga ni instala nada solo, y se puede apagar en Ajustes.

## Tu correo y tus contraseñas

- Copiar no modifica nada en el servidor. Solo se borra con «Liberar espacio» o si activas la limpieza automática.
- No hay nube ni cuentas: los archivos se quedan en la carpeta que elijas.
- Las contraseñas, si pides recordarlas, se guardan en el Administrador de credenciales de Windows.
- Se conecta solo a tu servidor de correo, siempre cifrado. Para encontrarlo prueba los nombres habituales de tu dominio (`mail.`, `imap.` y el de Dinahosting); el de Thebits solo si tu dominio apunta a él. Para contactos y calendarios, solo a ese servidor (en Dinahosting, también a su webmail) o a la dirección que escribas.
- **Los `.eml` no van cifrados**: quien use tu equipo puede leerlos.

## Qué funciona y qué no

- **No se copian** filtros, reglas, firmas ni respuestas automáticas.
- Contactos, calendarios, liberar espacio y portable son nuevos: probados con servidores simulados.
- Cualquier correo IMAP. Probada sobre todo con servidores simulados: antes de confiar en ella, haz una recuperación de prueba con un buzón tuyo.
- Gmail: necesita una «contraseña de aplicación».
- Microsoft (Outlook, Hotmail, Microsoft 365): todavía no.
- Requisitos: Windows 10 u 11 con WebView2.

## Desinstalar

Ajustes de Windows → Aplicaciones → Thebits Mail Backup. Tus copias no se borran.

## Ayuda

hola@thebits.net. El soporte es para clientes de Thebits; el programa se ofrece tal cual, sin garantía.

## Para desarrolladores

Python 3.12. El motor (`copia_correo.py`) funciona solo, desde la línea de comandos: `python copia_correo.py --help`.

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install pywebview==6.2.1 pyinstaller==6.22.3 libpff-python==20261030
```

```powershell
.venv\Scripts\python -m unittest
```

```powershell
.venv\Scripts\python construir.py
```

`construir.py` deja el instalador en `dist\entrega\` y necesita NSIS 3 descomprimido en `herramientas\nsis\`. La versión está en `registro.py`.

Licencia: [MIT](LICENSE). La lectura de PST usa libpff (LGPL): ver [licencias/TERCEROS.txt](licencias/TERCEROS.txt).
