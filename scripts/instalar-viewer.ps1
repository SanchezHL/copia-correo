# Instala o actualiza «Thebits Mail Viewer» (solo consulta) con la última versión publicada.
# Sin permisos de administrador. Comprueba el SHA-256 antes de descomprimir nada.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$repo = 'Adriachampion/copia-correo'
$version = Invoke-RestMethod "https://api.github.com/repos/$repo/releases/latest" -Headers @{ 'User-Agent' = 'copia-correo' }
$zip = $version.assets | Where-Object { $_.name -like 'ThebitsMailViewer-*.zip' } | Select-Object -First 1
$suma = $version.assets | Where-Object { $zip -and $_.name -eq "$($zip.name).sha256" } | Select-Object -First 1
if (-not $zip -or -not $suma) { Write-Host 'La última versión no tiene Viewer.'; return }

$destino = Join-Path $env:LOCALAPPDATA 'Programs\ThebitsMailViewer'
if (Get-Process ThebitsMailViewer -ErrorAction SilentlyContinue) {
    Write-Host 'Cierra «Thebits Mail Viewer» y repite el comando.'
    return
}
$carpeta = Join-Path $env:TEMP ('viewer-' + [guid]::NewGuid())
New-Item -ItemType Directory $carpeta | Out-Null
try {
    $archivo = Join-Path $carpeta $zip.name
    $anotada = Join-Path $carpeta $suma.name
    Write-Host "Descargando $($zip.name)..."
    Invoke-WebRequest $zip.browser_download_url -OutFile $archivo -UseBasicParsing
    Invoke-WebRequest $suma.browser_download_url -OutFile $anotada -UseBasicParsing
    $esperada = ((Get-Content $anotada -Raw).Trim() -split '\s+')[0]
    if ((Get-FileHash $archivo -Algorithm SHA256).Hash -ne $esperada) {
        Write-Host 'La descarga no coincide con su SHA-256: no se instala.'
        return
    }
    Expand-Archive $archivo -DestinationPath $carpeta
    # el viewer.json que dejara el administrador junto al programa se conserva
    $ajustes = Join-Path $destino 'viewer.json'
    if (Test-Path $ajustes) { Copy-Item $ajustes (Join-Path $carpeta 'ThebitsMailViewer\viewer.json') }
    if (Test-Path $destino) { Remove-Item $destino -Recurse -Force }
    New-Item -ItemType Directory (Split-Path $destino) -Force | Out-Null
    Copy-Item (Join-Path $carpeta 'ThebitsMailViewer') $destino -Recurse
    $shell = New-Object -ComObject WScript.Shell
    foreach ($sitio in [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')) {
        $acceso = $shell.CreateShortcut((Join-Path $sitio 'Thebits Mail Viewer.lnk'))
        $acceso.TargetPath = Join-Path $destino 'ThebitsMailViewer.exe'
        $acceso.Save()
    }
    Write-Host "Thebits Mail Viewer $($version.tag_name) instalada. Ábrela desde el escritorio o el menú Inicio."
}
finally {
    Remove-Item $carpeta -Recurse -Force -ErrorAction SilentlyContinue
}
