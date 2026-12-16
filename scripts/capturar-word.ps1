# Abre Word un momento, comprueba el complemento y captura la cinta para ver el botón.
# Uso: .\capturar-word.ps1 -Salida <ruta.png>
param([Parameter(Mandatory)] [string] $Salida)
$ErrorActionPreference = 'Stop'
if (Get-Process WINWORD -ErrorAction SilentlyContinue) { throw 'Cierra Word antes de comprobar.' }

Add-Type -AssemblyName System.Drawing
Add-Type @'
using System; using System.Runtime.InteropServices;
public static class Ventana {
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr tras, int x, int y, int cx, int cy, uint f);
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    public struct RECT { public int L, T, R, B; }
}
'@
[Ventana]::SetProcessDPIAware() | Out-Null

$word = New-Object -ComObject Word.Application
try {
    $word.Visible = $true
    $word.WindowState = 1          # maximizada, para que quepa toda la cinta
    $doc = $word.Documents.Add()
    $complemento = $word.COMAddIns | Where-Object { $_.ProgId -eq 'FirmaWord.Boton' }
    "RESULTADO: complemento cargado = $($complemento.Connect)"
    $word.Activate()
    Start-Sleep 4

    $h = [IntPtr] $word.ActiveWindow.Hwnd
    # Encima de todo solo durante la captura, para no fotografiar otras ventanas.
    [Ventana]::SetWindowPos($h, [IntPtr](-1), 0, 0, 0, 0, 0x43) | Out-Null
    [Ventana]::SetForegroundWindow($h) | Out-Null
    Start-Sleep 2
    $r = New-Object Ventana+RECT
    [Ventana]::GetWindowRect($h, [ref] $r) | Out-Null
    $alto = [Math]::Min(260, $r.B - $r.T)   # solo la franja de la cinta
    $bmp = New-Object System.Drawing.Bitmap ($r.R - $r.L), $alto
    [System.Drawing.Graphics]::FromImage($bmp).CopyFromScreen($r.L, $r.T, 0, 0, $bmp.Size)
    $bmp.Save($Salida)
    "RESULTADO: captura guardada"
    $doc.Close($false)
}
finally {
    $word.Quit()
}
