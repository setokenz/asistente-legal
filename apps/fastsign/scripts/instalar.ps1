# Instala FastSign desde una carpeta, sin ventana. Lo usan «Actualizar ahora» e Instalar.cmd.
# Quien lo instala por primera vez usa FastSign-Instalar.exe; los dos comparten el mismo código
# (src\FastSign.Instalador), que también sustituye a FirmaWord, el nombre anterior.
# Uso: .\instalar.ps1 -Origen <carpeta con FastSign.exe, FastSignBoton.dll y Desinstalar.exe>
param(
    [Parameter(Mandatory)] [string] $Origen,
    [string] $Destino = (Join-Path $env:USERPROFILE 'FastSign')
)
$ErrorActionPreference = 'Stop'

$programa = Join-Path $Origen 'Desinstalar.exe'
if (-not (Test-Path $programa)) { throw "Falta Desinstalar.exe en $Origen" }

$aviso = [IO.Path]::GetTempFileName()
try {
    # La tubería hace que PowerShell espere a que termine.
    & $programa /aplicar $Origen.TrimEnd('\') $Destino.TrimEnd('\') $aviso | Out-Null
    if ($LASTEXITCODE -ne 0) { throw (Get-Content $aviso -Raw -Encoding UTF8) }
}
finally {
    Remove-Item $aviso -ErrorAction SilentlyContinue
}

"Instalado en $Destino"
