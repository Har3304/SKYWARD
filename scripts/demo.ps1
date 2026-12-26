# One-command demo (Windows). NOT executed in the build environment (Linux only).
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (-not (Test-Path .venv\Scripts\python.exe) -or -not (Test-Path frontend\dist\index.html)) { & .\scripts\setup.ps1 }
Set-Location backend
Write-Host "SKYWARD: open http://127.0.0.1:8000 and choose 'Open the demo workspace'"
& ..\.venv\Scripts\python -m skyward.cli serve 8000
