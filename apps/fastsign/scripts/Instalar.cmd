@echo off
rem Instala FastSign para el usuario actual y añade el botón «Firmar PDF» a Word.
rem Si habia una instalacion de FirmaWord (el nombre anterior), la sustituye.
rem No necesita permisos de administrador. Cierra Word antes de ejecutarlo.
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1" -Origen "%~dp0FastSign"
if errorlevel 1 (
  echo.
  echo No se ha podido instalar. Revisa el mensaje de arriba.
) else (
  echo.
  echo Listo. Abre Word: el botón «Firmar PDF» está en la pestaña Inicio.
)
pause
