@echo off
rem Lanza el .py del mismo nombre con el Python del entorno virtual del proyecto (.venv),
rem buscandolo en esta carpeta y en las carpetas superiores.
setlocal
set "DIR=%~dp0"
set "BUSCAR=%DIR%"
:buscar
if exist "%BUSCAR%.venv\Scripts\python.exe" goto encontrado
for %%I in ("%BUSCAR%..") do set "PADRE=%%~fI\"
if /I "%PADRE%"=="%BUSCAR%" goto noencontrado
set "BUSCAR=%PADRE%"
goto buscar

:encontrado
"%BUSCAR%.venv\Scripts\python.exe" "%DIR%%~n0.py" %*
echo.
pause
exit /b

:noencontrado
echo No se encontro la carpeta .venv del proyecto.
pause
