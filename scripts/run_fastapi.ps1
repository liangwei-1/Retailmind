$ErrorActionPreference = "Stop"

$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
$env:PYTHONPATH = Join-Path $Root "src"

python -m uvicorn retailmind.api_fastapi:app --host 127.0.0.1 --port 8000 --reload
