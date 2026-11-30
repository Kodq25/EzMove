param([int]$Port = 8000)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
if (-not $env:NAVAPI_KEY -or $env:NAVAPI_KEY.Length -lt 32) {
    throw 'Set NAVAPI_KEY to a random secret of at least 32 characters first.'
}
& "$PSScriptRoot\.venv\Scripts\python.exe" -m uvicorn API.app:app --host 127.0.0.1 --port $Port --workers 1 --no-access-log
