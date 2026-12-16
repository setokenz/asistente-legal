# Instala el firmador en una carpeta fija y registra el botón en Word (solo para el usuario actual).
# Uso: .\instalar.ps1 -Origen <carpeta con FirmaWord.exe y FirmaWordBoton.dll>
param(
    [Parameter(Mandatory)] [string] $Origen,
    [string] $Destino = (Join-Path $env:USERPROFILE 'FirmaWord')
)
$ErrorActionPreference = 'Stop'

if (Get-Process WINWORD -ErrorAction SilentlyContinue) {
    throw 'Cierra Word antes de instalar.'
}
foreach ($f in 'FirmaWord.exe', 'FirmaWordBoton.dll') {
    if (-not (Test-Path (Join-Path $Origen $f))) { throw "Falta $f en $Origen" }
}

New-Item -ItemType Directory -Force $Destino | Out-Null
Copy-Item (Join-Path $Origen '*') $Destino -Recurse -Force

$clsid   = '{7E2C4B1A-9D3F-4C58-A6E1-5B0F8D2C7A94}'
$progId  = 'FirmaWord.Boton'
$dll     = Join-Path $Destino 'FirmaWordBoton.dll'
$nombre  = [Reflection.AssemblyName]::GetAssemblyName($dll).FullName
$clases  = 'HKCU:\Software\Classes'

function Set-Clave($ruta, [hashtable] $valores) {
    New-Item -Path $ruta -Force | Out-Null
    foreach ($k in $valores.Keys) {
        $tipo = if ($valores[$k] -is [int]) { 'DWord' } else { 'String' }
        New-ItemProperty -Path $ruta -Name $k -Value $valores[$k] -PropertyType $tipo -Force | Out-Null
    }
}

# Clase COM del complemento, cargada por el .NET Framework que trae Windows.
Set-Clave "$clases\$progId"                       @{ '(default)' = 'Botón Firmar PDF' }
Set-Clave "$clases\$progId\CLSID"                 @{ '(default)' = $clsid }
Set-Clave "$clases\CLSID\$clsid"                  @{ '(default)' = 'Botón Firmar PDF' }
Set-Clave "$clases\CLSID\$clsid\ProgId"           @{ '(default)' = $progId }
Set-Clave "$clases\CLSID\$clsid\InprocServer32"   @{
    '(default)'      = 'mscoree.dll'
    'ThreadingModel' = 'Both'
    'Class'          = 'FirmaWord.Boton.Connect'
    'Assembly'       = $nombre
    'RuntimeVersion' = 'v4.0.30319'
    'CodeBase'       = ([Uri] $dll).AbsoluteUri
}

# Alta del complemento en Word: 3 = cargar al iniciar.
Set-Clave "HKCU:\Software\Microsoft\Office\Word\Addins\$progId" @{
    'FriendlyName' = 'Firmar PDF'
    'Description'  = 'Convierte el documento a PDF, lo muestra y lo firma con certificado digital.'
    'LoadBehavior' = 3
}

"Instalado en $Destino"
