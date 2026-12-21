[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $Python)) {
    Write-Host "The GUI environment is missing; installing it now..." -ForegroundColor Cyan
    & (Join-Path $ProjectRoot "install.ps1") -SkipSimulator
}

Set-Location -LiteralPath $ProjectRoot
& $Python (Join-Path $ProjectRoot "GUI\halow_goose_gui.py")

