@echo off
setlocal

rem === Moverse a la carpeta del .bat (evita el error de system32) ===
cd /d "%~dp0"

rem === Ubicacion final del programa (puedes cambiarla) ===
set "SALIDA=%USERPROFILE%\Desktop\DiagnosticoPC"

rem === Carpeta del .bat (donde esta diagnostico_inicial_v5.py) ===
set "ORIGEN=%~dp0"

rem === Carpeta temporal para archivos de compilacion ===
set "TEMPBUILD=%TEMP%\build_diagnostico"

rem === Verificar que diagnostico_inicial_v5.py sea la version nueva ===
findstr /c:"def info_juegos" "%ORIGEN%diagnostico_inicial_v5.py" >nul 2>&1
if errorlevel 1 (
    echo ERROR: el diagnostico_inicial_v5.py de esta carpeta es una version antigua o no existe.
    echo Reemplazalo por el nuevo y vuelve a ejecutar este archivo.
    pause
    exit /b 1
)

rem === Lector de sensores oficial (LibreHardwareMonitor v0.9.6) ===
set "LHM_URL=https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases/download/v0.9.6/LibreHardwareMonitor.zip"
set "LHM_SHA=086D9F1B5A99E643EDC2CFAAAC16051685B551E4C5AC0B32A57C58C0E529C001"

echo Instalando dependencias...
pip install psutil pyinstaller

if not exist "%ORIGEN%lhm\LibreHardwareMonitorLib.dll" (
    echo.
    echo Descargando LibreHardwareMonitor v0.9.6 ^(lector de sensores oficial^)...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; try { $z=Join-Path $env:TEMP 'lhm.zip'; $x=Join-Path $env:TEMP 'lhm_x'; Invoke-WebRequest -Uri '%LHM_URL%' -OutFile $z -UseBasicParsing; if ((Get-FileHash -LiteralPath $z -Algorithm SHA256).Hash -ne '%LHM_SHA%') { Write-Host 'El archivo descargado no coincide con el hash esperado. Se omite.'; exit 1 }; if (Test-Path $x) { Remove-Item $x -Recurse -Force }; Expand-Archive -LiteralPath $z -DestinationPath $x -Force; New-Item -ItemType Directory -Force -Path '%ORIGEN%lhm' | Out-Null; Get-ChildItem -LiteralPath $x -Filter *.dll | Where-Object { $_.Name -notlike 'Aga*' -and $_.Name -notlike 'OxyPlot*' } | Copy-Item -Destination '%ORIGEN%lhm' -Force; Remove-Item $z,$x -Recurse -Force } catch { Write-Host ('No se pudo descargar: ' + $_.Exception.Message); exit 1 }"
)

set "ADDLHM="
if exist "%ORIGEN%lhm\LibreHardwareMonitorLib.dll" (
    set ADDLHM=--add-data "%ORIGEN%lhm\*.dll;."
    echo Lector de sensores listo: se incluira dentro del .exe.
) else (
    echo AVISO: no se pudo obtener el lector de sensores. El .exe se creara sin temperaturas de CPU.
)

rem === Borrar el .exe anterior para no quedarnos con uno viejo ===
if exist "%SALIDA%\DiagnosticoPC.exe" del /f /q "%SALIDA%\DiagnosticoPC.exe"
if exist "%SALIDA%\DiagnosticoPC.exe" (
    echo ERROR: no se pudo reemplazar el .exe anterior. Cierralo si esta abierto y reintenta.
    pause
    exit /b 1
)

echo.
echo Generando ejecutable...
pyinstaller --noconfirm --onefile --uac-admin --name DiagnosticoPC %ADDLHM% ^
  --distpath "%SALIDA%" ^
  --workpath "%TEMPBUILD%\work" ^
  --specpath "%TEMPBUILD%" ^
  "%ORIGEN%diagnostico_inicial_v5.py"

if exist "%SALIDA%\DiagnosticoPC.exe" (
    echo.
    echo ===========================================
    echo Listo. Tu programa esta en:
    echo %SALIDA%\DiagnosticoPC.exe
    for %%f in ("%SALIDA%\DiagnosticoPC.exe") do echo Creado el: %%~tf
    echo ===========================================
    explorer "%SALIDA%"
) else (
    echo.
    echo ERROR: no se pudo generar el .exe. Revisa los mensajes de arriba.
)

rmdir /s /q "%TEMPBUILD%" 2>nul
pause