# AGENTS.md — Thebits Mail Backup (`copia-correo`)

Guía para agentes IA que trabajen en este repositorio. Lee este archivo antes de hacer cambios.

## Visión general

Aplicación de escritorio Windows (Python 3.12 + PyWebView/WebView2) con **dos ejecutables** generados desde el mismo repositorio (versión actual: `1.14.1` en `registro.py`):

- **Thebits Mail Backup (`app.py`)** — programa de administración: alta de buzones IMAP, copias programadas, verificación, liberación condicional de espacio, restauración, exportación y publicación del catálogo para red.
- **Thebits Mail Viewer (`viewer.py`)** — programa de consulta de solo lectura: **nunca** importa `app_api`, `liberar`, `extras_api`, `importar` ni `tareas` (verificado en `tests/test_viewer.py`).

## Reglas fundamentales

1. **Solo biblioteca estándar en el motor Python** (salvo `pywebview` para la UI). No añadas dependencias externas sin aprobación explícita.
2. **Idioma:** código, nombres de módulos/funciones, mensajes de usuario, docstrings y commits en **español**.
3. **Seguridad de correo y privacidad:**
   - La copia IMAP usa `EXAMINE` y `BODY.PEEK` (nunca modifica el servidor).
   - `liberar.py` es el único módulo que borra del servidor: exige `UIDPLUS`, verificación byte a byte (`SHA-256`), `fsync` en disco, `UID EXPUNGE` (nunca `EXPUNGE` ni `CLOSE`) y protección `CONDSTORE`/`HIGHESTMODSEQ`/`UNCHANGEDSINCE` cuando el servidor la anuncia.
   - `registro.py` enmascara direcciones de correo (`SinCorreos`) y **nunca** registra contraseñas ni cuerpos.
   - `buscar.py` y `ui/` nunca ejecutan scripts ni cargan recursos externos al mostrar correos HTML.
4. **Concurrencia y red/NAS:**
   - Los archivos SQLite (`catalogo.py`) **nunca se abren directamente por SMB/red**: se descargan y consultan en local (`bz.carpeta_datos() / "catalogos"`).
   - Las rutas de red que no responden pueden bloquear ~40 s en Windows: usa `disco.py` para comprobar acceso sin congelar la UI.
   - En carpetas de copia de solo lectura (Viewer), `buscar.GUARDAR_CABECERAS = False`.
5. **Compatibilidad con upstream (`Adriachampion/copia-correo`):**
   - Mantén los módulos Python principales en la raíz del proyecto para evitar conflictos masivos en futuros merges.
   - Haz cambios pequeños y quirúrgicos; evita duplicar parsers o lógica ya existente.

## Estructura del repositorio

```text
copia-correo/
├── app.py, app_api.py         # App principal (Admin) y su API sin UI
├── viewer.py, lectura.py      # App de consulta (Solo lectura) y su API
├── ventana.py, bandeja.py     # Ventana WebView2 común e icono de bandeja
├── copia_correo.py            # Motor IMAP, verificación, .eml e índice.jsonl (también CLI)
├── liberar.py                 # Liberación segura de espacio en servidor IMAP
├── buscar.py                  # Búsqueda, lectura segura HTML/adjuntos y exportación MBOX
├── catalogo.py                # Catálogo SQLite FTS5 (trigram) publicado en NAS + incremental
├── buzones.py, almacen.py     # Configuración de buzones, bloqueos y credenciales de Windows
├── tareas.py, historial.py    # Programador de tareas de Windows e historial local
├── dav.py, importar.py        # CardDAV/CalDAV y conversión PST/OST/MBOX/EML
├── para_outlook.py, pdf.py    # Exportación .msg/.eml para Outlook e informes PDF
├── extras.py, extras_api.py   # Segunda copia, ensayo de restauración y utilidades
├── disco.py, registro.py      # Comprobación de discos/NAS sin bloqueo y logging
├── ui/                        # HTML, CSS y JS (app.js, viewer.js, vistas.js, liberar.js, extras.js)
├── scripts/                   # Empaquetado e instaladores (construir.py, instalador.nsi, instalar*.ps1)
├── tests/                     # 22 módulos unittest (__init__.py añade raíz y tests/ a sys.path)
├── docs/                      # Notas de versión y capturas
└── licencias/                 # Licencias de terceros
```

## Cómo ejecutar y probar

```powershell
# Ejecutar la app principal (aislando datos en pruebas)
$env:COPIA_CORREO_DATOS = Join-Path $env:LOCALAPPDATA 'CopiaCorreoPiloto'
.\.venv\Scripts\python.exe app.py

# Ejecutar el Visor (solo lectura)
.\.venv\Scripts\python.exe viewer.py

# Ejecutar un archivo de pruebas concreto
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_viewer.py" -v

# Ejecutar toda la suite
.\.venv\Scripts\python.exe -m unittest discover -s tests

# Compilar instalador y portables (requiere PyInstaller y NSIS en herramientas/nsis/)
.\.venv\Scripts\python.exe scripts/construir.py
```

## Detalles clave de `catalogo.py` (rama `feature/catalogo-fts5`)

- `FORMATO = 2`: `textos` incluye `adjuntos_nombres` y `carpetas` incluye `firma`.
- La búsqueda rápida usa la tabla virtual `textos_fts` (`tokenize='trigram'`) sobre texto normalizado con `buscar._plano()` para soportar **subcadenas**, **búsqueda sin tildes** y **nombres de adjuntos**. Los términos de 1–2 caracteres usan `LIKE`.
- Publicación versionada en red: `catalogo-<hash12>.db.gz` + `catalogo.json` (no bloquea descargas concurrentes).
- En lectores con copia local compatible, `catalogo.abrir()` intenta `actualizar_incremental()` antes de volver a descargar el `.db.gz` completo.

## Convenciones de pruebas y Git

- Toda prueba usa servidores IMAP locales en memoria (`tests/test_copia_correo.py`) y `COPIA_CORREO_DATOS` temporal: **nunca** apuntes pruebas a buzones reales.
- Cuando toques `buscar.py` o `catalogo.py`, ejecuta `test_viewer.py` y `test_busqueda.py`.
- Cuando toques `liberar.py`, ejecuta `test_liberar.py`.
- Cuando toques `ui/`, `viewer.py` o exposición de APIs, ejecuta `test_ui.py` y `test_seguridad.py`.
- Prefiere commits atómicos (`feat(...)`, `fix(...)`, `perf(...)`, `test(...)`, `docs(...)`, `chore(...)`).
