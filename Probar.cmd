@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv-prueba\Scripts\python.exe" (
  py -3.12 -m venv .venv-prueba
  if errorlevel 1 goto python
)
".venv-prueba\Scripts\python.exe" -c "import webview" 2>nul
if errorlevel 1 (
  ".venv-prueba\Scripts\python.exe" -m pip install pywebview==6.2.1
  if errorlevel 1 goto error
)
".venv-prueba\Scripts\python.exe" prueba_local.py
if errorlevel 1 goto error
exit /b 0
:python
echo Se necesita Python 3.12 y el lanzador py de Windows.
:error
echo No se pudo iniciar la prueba. Revisa el mensaje anterior.
pause
exit /b 1
