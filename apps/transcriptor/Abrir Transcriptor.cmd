@echo off
rem Abre el Transcriptor en el navegador. Haz doble clic en este archivo.
rem La primera vez instala lo necesario; requiere Python 3.10 o posterior.
chcp 65001 >nul
set PYTHONUTF8=1
rem Se usa el programa de esta carpeta tal cual, así una versión nueva descargada se usa sin reinstalar.
set "PYTHONPATH=%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Falta Python. Instálalo desde https://www.python.org/downloads/
  echo marcando la casilla "Add python.exe to PATH" y vuelve a abrir este archivo.
  pause
  exit /b 1
)
py -c "import docx, imageio_ffmpeg, anthropic" 2>nul
if errorlevel 1 (
  echo Instalando lo necesario, solo esta vez...
  py -m pip install --quiet --disable-pip-version-check "python-docx>=1.1" "imageio-ffmpeg>=0.5" "anthropic>=2.20"
  if errorlevel 1 (
    echo.
    echo No se ha podido instalar. Comprueba la conexión a internet y vuelve a intentarlo.
    pause
    exit /b 1
  )
)
rem Todo en una línea: este archivo puede cambiar mientras el programa está abierto, al actualizarse.
(py -m transcriptor.web & if errorlevel 1 pause) & exit /b
