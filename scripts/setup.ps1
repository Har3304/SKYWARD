# One-time setup (Windows 11 PowerShell). No credentials needed. NOT executed in the build environment (Linux only).
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
python -m venv .venv
.\.venv\Scripts\python -m pip install -q --upgrade pip
.\.venv\Scripts\pip install -q -r backend\requirements.txt
Push-Location frontend; npm ci --no-audit --no-fund; npm run build; Pop-Location
Write-Host "Setup complete. Start with: .\scripts\demo.ps1"
