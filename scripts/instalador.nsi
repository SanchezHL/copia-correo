; Instalador por usuario, sin permisos de administrador. Lo llama construir.py.
Unicode true
!include "MUI2.nsh"

!define NOMBRE "Thebits Mail Backup"
!define CLAVE "Software\Microsoft\Windows\CurrentVersion\Uninstall\CopiaCorreo"
!define WEBVIEW "Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"

Name "${NOMBRE}"
OutFile "${SALIDA}"
InstallDir "$LOCALAPPDATA\Programs\CopiaCorreo"
RequestExecutionLevel user
SetCompressor /SOLID lzma

VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1034 "ProductName" "${NOMBRE}"
VIAddVersionKey /LANG=1034 "CompanyName" "Thebits"
VIAddVersionKey /LANG=1034 "FileDescription" "Instalador de ${NOMBRE}"
VIAddVersionKey /LANG=1034 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1034 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1034 "LegalCopyright" "Thebits"

!define MUI_ICON "build\icono.ico"
!define MUI_UNICON "build\icono.ico"
!define MUI_WELCOMEPAGE_TEXT "Se va a instalar ${NOMBRE} ${VERSION} para tu usuario de Windows.$\r$\n$\r$\nSi ya lo tenías, se actualiza y se conservan tus buzones y tus copias."
!define MUI_FINISHPAGE_RUN "$INSTDIR\CopiaCorreo.exe"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Spanish"

; El .exe está bloqueado si la app está abierta o hay una copia programada en marcha
!macro CERRADA
  IfFileExists "$INSTDIR\CopiaCorreo.exe" 0 libre
  reintentar:
    ClearErrors
    FileOpen $0 "$INSTDIR\CopiaCorreo.exe" a
    IfErrors 0 cerrar
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "${NOMBRE} está abierta o haciendo una copia. Ciérrala (si tiene un icono junto al reloj, botón derecho > Salir) y pulsa Reintentar." /SD IDCANCEL IDRETRY reintentar
    Abort
  cerrar:
    FileClose $0
  libre:
!macroend

Section
  !insertmacro CERRADA
  RMDir /r "$INSTDIR\_internal"  ; que no se mezclen versiones
  SetOutPath "$INSTDIR"
  File /r "dist\CopiaCorreo\*.*"
  WriteUninstaller "$INSTDIR\Desinstalar.exe"
  ; el nombre anterior: fuera sus accesos, que no queden dos
  Delete "$SMPROGRAMS\Copia de correo.lnk"
  Delete "$DESKTOP\Copia de correo.lnk"
  CreateShortcut "$SMPROGRAMS\${NOMBRE}.lnk" "$INSTDIR\CopiaCorreo.exe"
  CreateShortcut "$DESKTOP\${NOMBRE}.lnk" "$INSTDIR\CopiaCorreo.exe"
  WriteRegStr HKCU "${CLAVE}" "DisplayName" "${NOMBRE}"
  WriteRegStr HKCU "${CLAVE}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${CLAVE}" "Publisher" "Thebits"
  WriteRegStr HKCU "${CLAVE}" "DisplayIcon" "$INSTDIR\CopiaCorreo.exe"
  WriteRegStr HKCU "${CLAVE}" "UninstallString" '"$INSTDIR\Desinstalar.exe"'
  WriteRegDWORD HKCU "${CLAVE}" "NoModify" 1
  WriteRegDWORD HKCU "${CLAVE}" "NoRepair" 1

  ReadRegStr $0 HKLM "SOFTWARE\WOW6432Node\${WEBVIEW}" "pv"
  StrCmp $0 "" 0 hay
  ReadRegStr $0 HKLM "SOFTWARE\${WEBVIEW}" "pv"
  StrCmp $0 "" 0 hay
  ReadRegStr $0 HKCU "Software\${WEBVIEW}" "pv"
  StrCmp $0 "" 0 hay
  MessageBox MB_OK|MB_ICONINFORMATION "Falta un componente gratuito de Windows (WebView2). Al abrir el programa te llevará a instalarlo." /SD IDOK
  hay:
SectionEnd

Section "Uninstall"
  !insertmacro CERRADA
  MessageBox MB_YESNO|MB_ICONQUESTION "¿Borrar también las contraseñas de correo guardadas en este equipo?$\r$\n$\r$\nTus copias de correo no se borran en ningún caso." /SD IDNO IDNO sinclaves
    ExecWait '"$INSTDIR\CopiaCorreo.exe" --desinstalar --credenciales'
    Goto borrar
  sinclaves:
    ExecWait '"$INSTDIR\CopiaCorreo.exe" --desinstalar'
  borrar:
  ; sin RMDir /r de la carpeta entera: alguien pudo guardar ahí una copia
  Delete "$INSTDIR\CopiaCorreo.exe"
  Delete "$INSTDIR\Desinstalar.exe"
  RMDir /r "$INSTDIR\_internal"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\${NOMBRE}.lnk"
  Delete "$DESKTOP\${NOMBRE}.lnk"
  DeleteRegKey HKCU "${CLAVE}"
SectionEnd
