# Instala o actualiza «Thebits Mail Backup» con la última versión publicada.
# Sin permisos de administrador. Comprueba el SHA-256 antes de ejecutar nada.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$repo = 'Adriachampion/copia-correo'
$version = Invoke-RestMethod "https://api.github.com/repos/$repo/releases/latest" -Headers @{ 'User-Agent' = 'copia-correo' }
$setup = $version.assets | Where-Object { $_.name -like '*Setup*.exe' } | Select-Object -First 1
$suma = $version.assets | Where-Object { $setup -and $_.name -eq "$($setup.name).sha256" } | Select-Object -First 1
if (-not $setup -or -not $suma) { Write-Host 'La última versión no tiene instalador.'; return }

$carpeta = Join-Path $env:TEMP ('copia-correo-' + [guid]::NewGuid())
New-Item -ItemType Directory $carpeta | Out-Null
try {
    $exe = Join-Path $carpeta $setup.name
    $anotada = Join-Path $carpeta $suma.name
    Write-Host "Descargando $($setup.name)..."
    Invoke-WebRequest $setup.browser_download_url -OutFile $exe -UseBasicParsing
    Invoke-WebRequest $suma.browser_download_url -OutFile $anotada -UseBasicParsing
    $esperada = ((Get-Content $anotada -Raw).Trim() -split '\s+')[0]
    if ((Get-FileHash $exe -Algorithm SHA256).Hash -ne $esperada) {
        Write-Host 'La descarga no coincide con su SHA-256: no se instala.'
        return
    }
    Write-Host 'Instalando...'
    $proceso = Start-Process $exe -ArgumentList '/S' -Wait -PassThru
    if ($proceso.ExitCode -ne 0) {
        Write-Host 'No se ha instalado. Cierra «Thebits Mail Backup» y repite el comando.'
        return
    }
    Write-Host "Thebits Mail Backup $($version.tag_name) instalada. Ábrela desde el escritorio o el menú Inicio."
}
finally {
    Remove-Item $carpeta -Recurse -Force -ErrorAction SilentlyContinue
}
