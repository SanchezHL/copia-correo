# Archivo de correo en NAS · piloto

Esta rama amplía la 1.8.0 de Adriachampion/copia-correo (5e86d12). La distribución oficial no incluye estos cambios. Para probarlos utiliza el código de la rama feature/archivo-integrado. Las ramas se encadenan y conservan sus commits. No mezclarlas individualmente en orden arbitrario.

![Visor con mensajes de prueba](docs/capturas/archivo.png)

## Prueba en Windows

Usa un usuario de prueba de Windows, Python 3.12 y WebView2. Cierra la aplicación original antes de iniciar esta versión porque ambas usan la misma identidad de aplicación. Para aislar la configuración ejecuta desde la carpeta de código en PowerShell.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install pywebview==6.2.1
$env:COPIA_CORREO_DATOS = Join-Path $env:LOCALAPPDATA 'CopiaCorreoPiloto'
.\.venv\Scripts\python.exe app.py
```

Para importar PST y compilar el instalador, sigue las dependencias de desarrollo del README original y usa NSIS descomprimido en herramientas/nsis/<versión>/makensis.exe. Ejecuta construir.py en Windows. No uses instalar.ps1 para probar esta rama porque descarga la distribución original.

1. En un único equipo configura el buzón de ensayo y el destino compartido, por ejemplo `\\NAS\Correo`. Concede permisos de escritura al usuario que ejecutará la copia, también si se programa. Mantén desactivada la limpieza. Guarda una segunda copia independiente.
2. Tras la primera copia completa, revisa las carpetas en Ajustes. Desmarcar una carpeta solo la excluye de futuras copias. Las subcarpetas tienen su propia casilla. Las carpetas nuevas se incluyen. La limpieza programada requiere incluir todas las carpetas. La selección no se aplica a Gmail.
3. En los demás ordenadores concede solo lectura por SMB. En Buscar elige **Abrir archivo del NAS en solo lectura** y selecciona la carpeta del buzón que contiene resumen.json. Elige un buzón cada vez. No necesitas sus credenciales para leer los EML. La restauración sí requiere acceso de escritura al buzón IMAP de destino.
4. Deja terminar la primera indexación. Cada equipo lee los EML completos esa primera vez, incluidos los adjuntos. El índice contiene texto del correo, direcciones y nombres de ficheros. Protege el disco del equipo y el NAS. No se cifra en la aplicación. Para reconstruirlo cierra la aplicación y aparta la carpeta local `%LOCALAPPDATA%\CopiaCorreo\Indices`. Abrir externamente un EML genera una copia temporal que puede permanecer en el equipo.
5. Busca palabras o prefijos. Los filtros se combinan y las carpetas incluyen descendientes. Las páginas muestran hasta 60 resultados. Los adjuntos se buscan por nombre. La vista HTML elimina atributos, enlaces activos e imágenes. Responder abre un mensaje nuevo con asunto y destinatario. Para reenviar usa el cliente asociado a EML. Actualiza el índice tras realizar otra copia. Sin red pueden usarse los resultados ya indexados si el visor sigue abierto. Para abrir el mensaje se necesita el NAS.

## Migración opcional

Las copias antiguas siguen siendo legibles. El árbol de la interfaz usa el delimitador IMAP guardado. Las carpetas físicas nuevas conservan sufijos de identificación para evitar colisiones en Windows. Para convertir una copia plana, suspende las escrituras y usa una carpeta de destino inexistente en un recurso con espacio suficiente.

```powershell
.\.venv\Scripts\python.exe archivo_nas.py "\\NAS\Correo\ana@ejemplo.es" "\\NAS\Piloto\ana@ejemplo.es"
```

El migrador verifica el origen, crea una copia temporal, reorganiza los mensajes y comprueba el resultado antes de publicarlo. No cambia la configuración ni elimina el original. Compara los recuentos, verifica la copia completa, abre adjuntos y restaura una muestra en un buzón vacío antes de cambiar el destino de escritura. Evita mezclar clientes de versiones distintas.

## Limpieza y límites

La bandera IMAP se conserva por defecto en cada buzón. La política afecta tanto a Liberar espacio como a la limpieza programada. Si se retira la marca, el correo puede volver a cumplir el criterio de antigüedad. La aplicación no controla borrados de otros clientes. Una configuración programada heredada requiere confirmación en Ajustes. El resumen de Liberar espacio permite revisar volumen y candidatos antes de confirmar.

Se exigen UIDPLUS, CONDSTORE y MODSEQ comprobable. Se valida el archivo, se contrasta el cuerpo remoto y se vuelve a leer la marca antes y después de STORE condicional. Esto aumenta el tráfico durante la limpieza. IMAP no ofrece una operación única que condicione EXPUNGE al estado de la bandera. Queda una ventana breve tras la última comprobación. Tampoco se garantiza la durabilidad de la caché del NAS frente a pérdida eléctrica. Mantén el borrado desactivado durante el piloto.

Usa un único escritor y lectores con permisos SMB restringidos. La copia y la limpieza usan un bloqueo en el recurso compartido. Antes de desplegar, prueba dos escritores sobre el NAS real, interrupción de SMB durante escritura y reconexión. Valida la bandera desde el Outlook utilizado y la restauración completa en un servidor de pruebas. No se han certificado Windows, Outlook, servidores de producción ni el NAS físico. No se incluye un instalador compilado.

## Pruebas reproducibles

```powershell
python -m unittest test_archivo test_copia_correo test_liberar test_limpieza test_motor test_fidelidad test_errores test_revision
python medir_indice.py
```

La medición genera 100 000 filas en SQLite e informa de la mediana de siete consultas por caso. Mide el catálogo local, sin transferencia SMB, análisis MIME ni renderizado. En Linux se ejecutaron los casos portables del motor, excluyendo las credenciales de Windows. Se simularon msvcrt y winreg para las pruebas de limpieza programada, contador e historial. La comprobación del visor usó Chromium y datos simulados.
