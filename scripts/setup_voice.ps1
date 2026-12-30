$ErrorActionPreference = "Stop"

$venvPython = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Error "Virtual environment not found at $venvPython. Run .\scripts\setup.ps1 first."
}

Write-Host "Installing SHRI voice dependencies (sounddevice, numpy, openwakeword)..."
& $venvPython -m pip install -e ".[voice]"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$runtimeVoiceDir = Join-Path $env:LOCALAPPDATA "SHRI\voice"
$runtimeModelDir = Join-Path $runtimeVoiceDir "models"
New-Item -ItemType Directory -Force -Path $runtimeVoiceDir | Out-Null
New-Item -ItemType Directory -Force -Path $runtimeModelDir | Out-Null

$tinyasrRepo = Join-Path $PSScriptRoot "..\build\tinyasr"
if (-not (Test-Path $tinyasrRepo)) {
    Write-Host "Cloning dkaraush/tinyasr..."
    git clone --depth 1 https://github.com/dkaraush/tinyasr.git $tinyasrRepo
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

$dllTarget = Join-Path $runtimeVoiceDir "tinyasr.dll"
$builtDll = Join-Path $tinyasrRepo "target\release\tinyasr.dll"

if (-not (Test-Path $builtDll)) {
    Write-Host "Building tinyasr.dll via Cargo (c-api)..."
    $vcvars = @(
        "C:\Program Files\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat",
        "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat",
        "C:\Program Files (x86)\Microsoft Visual Studio\2019\BuildTools\VC\Auxiliary\Build\vcvars64.bat",
        "C:\Program Files (x86)\Microsoft Visual Studio\2019\Community\VC\Auxiliary\Build\vcvars64.bat"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1

    if ($vcvars) {
        cmd /c "`"$vcvars`" && cd /d `"$tinyasrRepo`" && cargo rustc --release --features c-api --crate-type cdylib"
    } else {
        Push-Location $tinyasrRepo
        try {
            cargo rustc --release --features c-api --crate-type cdylib
        } finally {
            Pop-Location
        }
    }
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Copy-Item -Force $builtDll $dllTarget

Write-Host "Extracting TinyASR models (en, ta, silero_vad, tinylid) to $runtimeModelDir..."
& $venvPython -c @"
import gzip, pathlib
src = pathlib.Path(r'$tinyasrRepo') / 'models'
dst = pathlib.Path(r'$runtimeModelDir')
for name in ('en-es-it-pt.tzf', 'ta-te-kn-ml.tzf', 'silero_vad.onnx', 'tinylid.bin'):
    out = dst / name
    if not out.exists():
        out.write_bytes(gzip.decompress((src / f'{name}.gz').read_bytes()))
"@
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Downloading openWakeWord default models (hey_jarvis)..."
& $venvPython -c "import openwakeword.utils; openwakeword.utils.download_models(['hey_jarvis'])"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Voice setup complete. Run '.venv\Scripts\python.exe -m shri.doctor' to verify."
