# Compila FastSign y deja en paquete\ los dos archivos que se publican en cada versión:
#   FastSign-Instalar.exe      lo que descarga el usuario
#   FastSign-windows-x64.zip   lo que descarga «Actualizar ahora»
# Uso: .\empaquetar.ps1        (el número de versión sale de FastSign.csproj)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$raiz   = Split-Path $PSScriptRoot
$src    = Join-Path $raiz 'src'
$salida = Join-Path $raiz 'paquete'
$zipDir = Join-Path $salida 'zip'
$app    = Join-Path $zipDir 'FastSign'
$version = ([xml](Get-Content "$src\FastSign\FastSign.csproj" -Raw)).SelectSingleNode('//Version').InnerText
$limpio = '-p:DebugType=none', '-p:DebugSymbols=false', '-p:ContinuousIntegrationBuild=true', '-p:Deterministic=true', '--nologo', '-v:q'

function Invoke-Dotnet { & dotnet @args; if ($LASTEXITCODE -ne 0) { throw "Ha fallado: dotnet $args" } }

if (Test-Path $salida) { Remove-Item $salida -Recurse -Force }
New-Item -ItemType Directory -Force $app | Out-Null

Invoke-Dotnet publish "$src\FastSign\FastSign.csproj" -c Release -r win-x64 --self-contained true -o $app @limpio
Invoke-Dotnet build "$src\FastSign.Boton\FastSign.Boton.csproj" -c Release -o "$salida\boton" @limpio
Copy-Item "$salida\boton\FastSignBoton.dll" $app
Invoke-Dotnet build "$src\FastSign.Instalador\FastSign.Instalador.csproj" -c Release --no-incremental "-p:Version=$version" -o "$salida\desinstalador" @limpio
Copy-Item "$salida\desinstalador\Desinstalar.exe" $app

# La imagen de firma de quien compila no debe acabar en el paquete.
if (Test-Path "$app\Recursos") { throw 'El paquete lleva una carpeta Recursos con la imagen de firma de este equipo.' }

Copy-Item "$PSScriptRoot\Instalar.cmd", "$PSScriptRoot\instalar.ps1", "$raiz\..\..\LICENSE" $zipDir
Copy-Item "$raiz\..\..\LICENSE" $app
[IO.Compression.ZipFile]::CreateFromDirectory($zipDir, "$salida\FastSign-windows-x64.zip")

$carga = "$salida\carga.zip"
[IO.Compression.ZipFile]::CreateFromDirectory($app, $carga)
Invoke-Dotnet build "$src\FastSign.Instalador\FastSign.Instalador.csproj" -c Release --no-incremental "-p:Version=$version" "-p:Carga=$carga" -o "$salida\instalador" @limpio
Copy-Item "$salida\instalador\FastSign-Instalar.exe" $salida

'boton', 'desinstalador', 'instalador', 'zip', 'carga.zip' | ForEach-Object { Remove-Item "$salida\$_" -Recurse -Force }
"FastSign $version"
Get-ChildItem $salida | ForEach-Object { '{0}  {1:N0} bytes  {2}' -f $_.Name, $_.Length, (Get-FileHash $_.FullName).Hash }
