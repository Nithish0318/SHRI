$ErrorActionPreference = "Stop"

$python = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Error "Virtual environment not found. Run .\scripts\setup.ps1 first."
    exit 1
}

& $python -m pip show pyinstaller | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "PyInstaller is not installed. Install with: $python -m pip install -e '.[release]'"
    exit 1
}

if (Test-Path "frontend\package.json") {
    Push-Location frontend
    npm run build
    $buildCode = $LASTEXITCODE
    Pop-Location
    if ($buildCode -ne 0) { exit $buildCode }
}

& $python -m PyInstaller `
    --noconfirm `
    --onedir `
    --windowed `
    --name SHRI `
    --add-data "shri\config\defaults.json;shri\config" `
    --add-data "shri\config\personality.yaml;shri\config" `
    --add-data "frontend\dist;frontend\dist" `
    --collect-submodules PySide6 `
    shri\__main__.py

exit $LASTEXITCODE
