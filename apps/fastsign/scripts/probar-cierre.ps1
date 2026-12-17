# Comprueba que el firmador, lanzado sobre un Word abierto, termina del todo al cerrar su ventana.
# Uso: .\probar-cierre.ps1 -Exe <ruta a FirmaWord.exe>
param([Parameter(Mandatory)] [string] $Exe)
$ErrorActionPreference = 'Stop'
if (Get-Process WINWORD -ErrorAction SilentlyContinue) { throw 'Cierra Word antes de la prueba.' }

$word = New-Object -ComObject Word.Application
$p = $null
try {
    $word.Visible = $true
    $doc = $word.Documents.Add()
    $doc.Content.Text = 'Prueba de cierre del firmador.'
    Start-Sleep 2

    $p = Start-Process $Exe -PassThru
    Start-Sleep 8
    $p.Refresh()
    "Ventana: '$($p.MainWindowTitle)'"
    $p.CloseMainWindow() | Out-Null
    $doc.Close($false)
}
finally {
    $word.Quit()
}
$termino = $p.WaitForExit(8000)
"Termina al cerrar la ventana: $termino"
if (-not $termino) { Stop-Process -Id $p.Id -Force; 'Se quedaba colgado: proceso de prueba detenido.' }
