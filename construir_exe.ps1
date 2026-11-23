# Genera dist\TableroFreightliner.exe (un solo archivo, no requiere Python).
# Uso, desde la carpeta del proyecto:  .\construir_exe.ps1
# Opcional: -Python "ruta\a\python.exe" para usar otro entorno.
param([string]$Python = "$PSScriptRoot\.venv\Scripts\python.exe")
Set-Location $PSScriptRoot
if (-not (Test-Path $Python)) {
    py -3.12 -m venv .venv
    $Python = "$PSScriptRoot\.venv\Scripts\python.exe"
    & $Python -m pip install -q -r requirements.txt
}
& $Python -m pip install -q pyinstaller
& $Python -m PyInstaller --noconfirm --clean --onefile --windowed --log-level WARN `
    --name TableroFreightliner `
    --paths "$PSScriptRoot" `
    --hidden-import can.interfaces.pcan `
    --hidden-import can.interfaces.virtual `
    --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.Qt3DCore `
    --distpath "$PSScriptRoot\dist" --workpath "$PSScriptRoot\build" --specpath "$PSScriptRoot\build" `
    "$PSScriptRoot\tablero.py" 2>&1 | ForEach-Object { "$_" }
if ($LASTEXITCODE -ne 0) { Write-Host "Falló la construcción (código $LASTEXITCODE)"; exit $LASTEXITCODE }
Write-Host "Listo: $PSScriptRoot\dist\TableroFreightliner.exe"
