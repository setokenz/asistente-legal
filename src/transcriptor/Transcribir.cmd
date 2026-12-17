@echo off
rem Arrastra un vídeo (MP4, MKV…) sobre este archivo para transcribirlo.
rem La primera vez instala lo necesario; requiere Python 3.10 o posterior.
chcp 65001 >nul
set PYTHONUTF8=1
if "%~1"=="" (
  echo Arrastra un vídeo sobre este archivo para transcribirlo.
  pause
  exit /b 1
)
py -c "import docx, imageio_ffmpeg" 2>nul
if errorlevel 1 (
  echo Instalando lo necesario, solo esta vez...
  py -m pip install --quiet "%~dp0."
  if errorlevel 1 (
    echo.
    echo No se ha podido instalar. Comprueba que Python está instalado: https://www.python.org/downloads/
    pause
    exit /b 1
  )
)
pushd "%~dp0"
py -m transcriptor %*
popd
echo.
pause
