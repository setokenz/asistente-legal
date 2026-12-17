# Abre Word un momento y comprueba que ha cargado el complemento del botón.
$ErrorActionPreference = 'Stop'
if (Get-Process WINWORD -ErrorAction SilentlyContinue) { throw 'Cierra Word antes de comprobar.' }

$word = New-Object -ComObject Word.Application
try {
    $complemento = $word.COMAddIns | Where-Object { $_.ProgId -eq 'FirmaWord.Boton' }
    if (-not $complemento) { 'RESULTADO: Word no ve el complemento' }
    else { "RESULTADO: complemento visto por Word, cargado = $($complemento.Connect)" }
}
finally {
    $word.Quit()
}
