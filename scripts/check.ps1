$ErrorActionPreference = "Stop"

$python = ".\.venv\Scripts\python.exe"
& $python -m ruff format --check shri tests
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $python -m ruff check shri tests
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $python -m mypy shri
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $python -m pytest -q -m "not live and not windows_device"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
