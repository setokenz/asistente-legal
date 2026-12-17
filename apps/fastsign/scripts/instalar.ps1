# Instala FastSign en una carpeta fija y registra el botón en Word (solo para el usuario actual).
# Si encuentra FirmaWord, el nombre anterior del programa, lo desinstala antes.
# Uso: .\instalar.ps1 -Origen <carpeta con FastSign.exe y FastSignBoton.dll>
param(
    [Parameter(Mandatory)] [string] $Origen,
    [string] $Destino = (Join-Path $env:USERPROFILE 'FastSign')
)
$ErrorActionPreference = 'Stop'

if (Get-Process WINWORD -ErrorAction SilentlyContinue) {
    throw 'Cierra Word antes de instalar.'
}
foreach ($f in 'FastSign.exe', 'FastSignBoton.dll') {
    if (-not (Test-Path (Join-Path $Origen $f))) { throw "Falta $f en $Origen" }
}

$clases  = 'HKCU:\Software\Classes'
$addins  = 'HKCU:\Software\Microsoft\Office\Word\Addins'

New-Item -ItemType Directory -Force $Destino | Out-Null
Copy-Item (Join-Path $Origen '*') $Destino -Recurse -Force

# --- Desinstalar FirmaWord --------------------------------------------------------------
# Word reconoce cada complemento por su nombre interno. Si el antiguo siguiera registrado,
# aparecerían dos botones «Firmar PDF», uno de ellos roto. Se quitan sus tres claves del
# registro y su carpeta. La configuración (%APPDATA%\FirmaWord) no se toca: FastSign la
# copia a su propia carpeta la primera vez que se abre.
$progIdAnterior  = 'FirmaWord.Boton'
$clsidAnterior   = '{7E2C4B1A-9D3F-4C58-A6E1-5B0F8D2C7A94}'
$carpetaAnterior = Join-Path $env:USERPROFILE 'FirmaWord'

foreach ($clave in "$addins\$progIdAnterior", "$clases\$progIdAnterior", "$clases\CLSID\$clsidAnterior") {
    if (Test-Path $clave) { Remove-Item $clave -Recurse -Force; "Quitado del registro: $clave" }
}
# La carpeta solo se borra si de verdad es una instalación de FirmaWord.
if ((Test-Path (Join-Path $carpetaAnterior 'FirmaWord.exe')) -and
    ((Resolve-Path $carpetaAnterior).Path -ne (Resolve-Path $Destino).Path)) {
    # Antes se rescata la imagen de firma que el usuario hubiera dejado junto al programa.
    $recursos = Join-Path $carpetaAnterior 'Recursos'
    if (Test-Path $recursos) {
        New-Item -ItemType Directory -Force (Join-Path $Destino 'Recursos') | Out-Null
        Get-ChildItem $recursos -File | ForEach-Object {
            $copia = Join-Path $Destino "Recursos\$($_.Name)"
            if (-not (Test-Path $copia)) { Copy-Item $_.FullName $copia }
        }
    }
    Remove-Item $carpetaAnterior -Recurse -Force
    "FirmaWord desinstalado: $carpetaAnterior"
}

# --- Registrar FastSign -----------------------------------------------------------------
$clsid   = '{C26E6D75-9572-4B06-945A-8DFAB06737B5}'
$progId  = 'FastSign.Boton'
$dll     = Join-Path $Destino 'FastSignBoton.dll'
$nombre  = [Reflection.AssemblyName]::GetAssemblyName($dll).FullName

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
    'Class'          = 'FastSign.Boton.Connect'
    'Assembly'       = $nombre
    'RuntimeVersion' = 'v4.0.30319'
    'CodeBase'       = ([Uri] $dll).AbsoluteUri
}

# Alta del complemento en Word: 3 = cargar al iniciar.
Set-Clave "$addins\$progId" @{
    'FriendlyName' = 'FastSign'
    'Description'  = 'Convierte el documento a PDF, lo muestra y lo firma con certificado digital.'
    'LoadBehavior' = 3
}

"Instalado en $Destino"
