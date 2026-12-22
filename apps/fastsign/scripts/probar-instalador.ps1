# Prueba el instalador de verdad en este equipo: instala con la ventana (con Word abierto a
# propósito), comprueba el botón en Word, desinstala y vuelve a instalar por la vía de
# «Actualizar ahora». Al terminar queda instalada la versión de paquete\.
# Uso: .\empaquetar.ps1 ; .\probar-instalador.ps1 -Capturas <carpeta>     (con Word cerrado)
param([Parameter(Mandatory)] [string] $Capturas)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Drawing, System.IO.Compression.FileSystem
Add-Type @'
using System; using System.Runtime.InteropServices;
public static class Ventana {
  public struct Marco { public int I, A, D, B; }
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr dc, uint f);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out Marco m);
}
'@
if (Get-Process WINWORD, FastSign -ErrorAction SilentlyContinue) { throw 'Cierra Word y FastSign antes de probar.' }

$paquete = Join-Path (Split-Path $PSScriptRoot) 'paquete'
$destino = Join-Path $env:USERPROFILE 'FastSign'
$ficha   = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\FastSign'
$boton   = 'HKCU:\Software\Microsoft\Office\Word\Addins\FastSign.Boton'
New-Item -ItemType Directory -Force $Capturas | Out-Null
$script:fallos = 0

function Test-Paso($nombre, $ok) { if (-not $ok) { $script:fallos++ }; '{0}  {1}' -f $(if ($ok) { 'OK   ' } else { 'FALLO' }), $nombre }
function Get-Huellas {
    $r = Join-Path $destino 'Recursos'
    if (Test-Path $r) { (Get-ChildItem $r -File | Sort-Object Name | ForEach-Object { $_.Name + (Get-FileHash $_.FullName).Hash }) -join '|' } else { '' }
}
# Ventana cuyo título es $titulo; solo mira las del instalador.
function Get-Ventana($titulo, $segundos = 30) {
    $cond = New-Object Windows.Automation.PropertyCondition ([Windows.Automation.AutomationElement]::NameProperty), $titulo
    for ($i = 0; $i -lt $segundos * 4; $i++) {
        $v = [Windows.Automation.AutomationElement]::RootElement.FindFirst('Children', $cond)
        if ($v) { return $v }
        Start-Sleep -Milliseconds 250
    }
    throw "No aparece la ventana «$titulo»"
}
function Wait-Texto($v, $texto, $segundos = 90) {
    $cond = New-Object Windows.Automation.PropertyCondition ([Windows.Automation.AutomationElement]::NameProperty), $texto
    for ($i = 0; $i -lt $segundos * 4; $i++) {
        if ($v.FindFirst('Descendants', $cond)) { return $true }
        Start-Sleep -Milliseconds 250
    }
    return $false
}
function Invoke-Boton($v, $texto) {
    $cond = New-Object Windows.Automation.PropertyCondition ([Windows.Automation.AutomationElement]::NameProperty), $texto
    foreach ($b in $v.FindAll('Descendants', $cond)) {
        $p = $null
        if ($b.TryGetCurrentPattern([Windows.Automation.InvokePattern]::Pattern, [ref] $p)) { $p.Invoke(); return }
    }
    throw "No está el botón «$texto»"
}
function Save-Captura($v, $nombre) {
    Start-Sleep -Milliseconds 300
    $h = [IntPtr] $v.Current.NativeWindowHandle
    $m = New-Object Ventana+Marco
    [Ventana]::GetWindowRect($h, [ref] $m) | Out-Null
    $bmp = New-Object Drawing.Bitmap ($m.D - $m.I), ($m.B - $m.A)
    $g = [Drawing.Graphics]::FromImage($bmp); $dc = $g.GetHdc()
    [Ventana]::PrintWindow($h, $dc, 2) | Out-Null
    $g.ReleaseHdc($dc); $g.Dispose()
    $bmp.Save((Join-Path $Capturas "$nombre.png")); $bmp.Dispose()
}

$antes = Get-Huellas
$version = (Get-Item "$paquete\FastSign-Instalar.exe").VersionInfo.FileVersion -replace '\.0$'

# 1. Instalar con ventana y con Word abierto
$word = New-Object -ComObject Word.Application
try {
    Start-Process "$paquete\FastSign-Instalar.exe"
    $v = Get-Ventana 'Instalar FastSign'
    Test-Paso 'Se abre la ventana de instalación' (Wait-Texto $v 'Instalar' 10)
    Save-Captura $v '1-inicio'
    Invoke-Boton $v 'Instalar'
    Test-Paso 'Con Word abierto, pide cerrarlo' (Wait-Texto $v 'Cierra Word para continuar' 10)
    Save-Captura $v '2-cierra-word'
}
finally { $word.Quit(); [Runtime.InteropServices.Marshal]::ReleaseComObject($word) | Out-Null }
if (Wait-Texto $v 'Instalando FastSign…' 30) { Save-Captura $v '3-progreso' }
Test-Paso 'Al cerrar Word, sigue sola y termina' (Wait-Texto $v 'FastSign está instalado')
Save-Captura $v '4-final'
Invoke-Boton $v 'Cerrar'
Test-Paso "Instalada la versión $version" ((Get-ItemProperty $ficha).DisplayVersion -eq $version)
Test-Paso 'Conserva la imagen de firma' ((Get-Huellas) -eq $antes)
Test-Paso 'No deja carpetas a medias' (-not (Test-Path "$destino.nueva") -and -not (Test-Path "$destino.anterior"))
$r = & "$PSScriptRoot\comprobar.ps1"
Test-Paso "Word carga el botón ($r)" ($r -match 'cargado = True')
while (Get-Process WINWORD -ErrorAction SilentlyContinue) { Start-Sleep -Milliseconds 500 }

# 2. Desinstalar como desde Configuración de Windows
Start-Process (Get-ItemProperty $ficha).UninstallString.Trim('"')
$v = Get-Ventana 'Desinstalar FastSign'
Save-Captura $v '5-desinstalar'
Invoke-Boton $v 'Desinstalar'
Test-Paso 'Desinstala' (Wait-Texto $v 'FastSign está desinstalado' 60)
Save-Captura $v '6-desinstalado'
Invoke-Boton $v 'Cerrar'
Test-Paso 'Quita el programa, el botón y la ficha' (-not (Test-Path "$destino\FastSign.exe") -and -not (Test-Path $boton) -and -not (Test-Path $ficha))
Test-Paso 'Al desinstalar conserva la imagen de firma' ((Get-Huellas) -eq $antes)

# 3. Instalar por la vía de «Actualizar ahora»: el ZIP y su instalar.ps1
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('fastsign prueba ' + [Guid]::NewGuid().ToString('N'))
try {
    [IO.Compression.ZipFile]::ExtractToDirectory("$paquete\FastSign-windows-x64.zip", $tmp)
    & "$tmp\instalar.ps1" -Origen "$tmp\FastSign" -Destino $destino | Out-Null
    Test-Paso 'El ZIP de «Actualizar ahora» instala' ((Get-ItemProperty $ficha).DisplayVersion -eq $version)
    Test-Paso 'Y conserva la imagen de firma' ((Get-Huellas) -eq $antes)
    $motivo = ''
    try { & "$tmp\instalar.ps1" -Origen "$tmp\FastSign" -Destino 'Q:\no existe\FastSign' | Out-Null } catch { $motivo = $_.Exception.Message }
    Test-Paso "Si falla, dice por qué ($motivo)" ($motivo.Length -gt 0)
}
finally { Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue }
$r = & "$PSScriptRoot\comprobar.ps1"
Test-Paso "Word carga el botón tras actualizar ($r)" ($r -match 'cargado = True')

if ($script:fallos) { "RESULTADO: $($script:fallos) FALLOS" } else { 'RESULTADO: TODO CORRECTO' }
