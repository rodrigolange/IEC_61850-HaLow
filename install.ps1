[CmdletBinding()]
param(
    [switch]$SkipSimulator,
    [switch]$SkipGui
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path

function Write-Step([string]$Message) {
    Write-Host "`n==> $Message" -ForegroundColor Cyan
}

Write-Host "HaLow GOOSE Simulator installer" -ForegroundColor White
Write-Host "Project: $ProjectRoot" -ForegroundColor DarkGray

if (-not $SkipGui) {
    Write-Step "Preparing the Windows Python GUI"
    $PythonLauncher = Get-Command py.exe -ErrorAction SilentlyContinue
    $PythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($PythonLauncher) {
        $CreateVenv = { & $PythonLauncher.Source -3 -m venv (Join-Path $ProjectRoot ".venv") }
    } elseif ($PythonCommand) {
        $CreateVenv = { & $PythonCommand.Source -m venv (Join-Path $ProjectRoot ".venv") }
    } else {
        throw "Python 3 was not found. Install Python 3.11+ from python.org, enable 'Add Python to PATH', and run install.ps1 again."
    }

    $VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $VenvPython)) {
        & $CreateVenv
    }
    & $VenvPython -m pip install --upgrade pip
    & $VenvPython -m pip install -r (Join-Path $ProjectRoot "GUI\requirements.txt")
}

if (-not $SkipSimulator) {
    Write-Step "Checking Windows Subsystem for Linux"
    $Wsl = Get-Command wsl.exe -ErrorAction SilentlyContinue
    if (-not $Wsl) {
        throw "WSL2 is not installed. Open an Administrator PowerShell, run 'wsl --install -d Ubuntu', restart Windows if requested, then run this installer again."
    }
    $Distributions = @(& $Wsl.Source --list --quiet 2>$null) | Where-Object { $_.Trim() }
    if ($Distributions.Count -eq 0) {
        throw "No WSL distribution is installed. Run 'wsl --install -d Ubuntu', complete the Ubuntu first-run setup, and rerun install.ps1."
    }

    Write-Step "Installing and building the simulator inside WSL2"
    # Run the dependency installer as WSL root so GUI-triggered installation
    # never blocks on an invisible sudo password prompt.
    & $Wsl.Source --user root --cd $ProjectRoot bash ./scripts/install_wsl.sh
    if ($LASTEXITCODE -ne 0) {
        throw "The WSL simulator installation failed with exit code $LASTEXITCODE."
    }
}

Write-Step "Installation complete"
Write-Host "Start the application with: .\launch_gui.ps1" -ForegroundColor Green

