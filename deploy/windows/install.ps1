<#
Sets up the paper day trader on Windows and starts it at every sign-in.
Run from anywhere:
  powershell -ExecutionPolicy Bypass -File deploy\windows\install.ps1
Options:  -DryRun (show what it would do)   -NoTask (do not start at sign-in)   -SkipTests
#>
param(
    [switch]$DryRun,
    [switch]$NoTask,
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"
$AppDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$TaskName = "PaperDayTrader"

function Step($text) { Write-Host "==> $text" -ForegroundColor Cyan }

function Invoke-Checked {
    param([string]$Description, [scriptblock]$Block)
    if ($DryRun) { Write-Host "[dry-run] $Description"; return }
    $global:LASTEXITCODE = 0
    & $Block
    if ($global:LASTEXITCODE -ne 0) { throw "Failed: $Description (exit code $global:LASTEXITCODE)" }
}

if ($AppDir -match "\s") {
    throw "The folder path contains a space ($AppDir). Move the project to a path without spaces, such as C:\paper-trading-bot."
}

# Find Python 3.10 or newer (the 'py' launcher first, then 'python').
function Find-Python {
    foreach ($candidate in @(@("py", "-3"), @("python"))) {
        if (-not (Get-Command $candidate[0] -ErrorAction SilentlyContinue)) { continue }
        try {
            $extra = @($candidate | Select-Object -Skip 1)
            $answer = & $candidate[0] @extra -c "import sys; print(1 if sys.version_info >= (3, 10) else 0)" 2>$null
            if ("$answer".Trim() -eq "1") { return , $candidate }
        } catch { }
    }
    return $null
}

$python = Find-Python
if (-not $python) {
    throw "Python 3.10 or newer was not found. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run this again."
}
$pyExe = $python[0]
$pyArgs = @($python | Select-Object -Skip 1)
$venvPython = Join-Path $AppDir ".venv\Scripts\python.exe"

Step "Setting up Python in $AppDir\.venv"
Invoke-Checked "create the virtual environment" { & $pyExe @pyArgs -m venv (Join-Path $AppDir ".venv") }
Invoke-Checked "upgrade pip" { & $venvPython -m pip install --quiet --upgrade pip }
Invoke-Checked "install requirements" { & $venvPython -m pip install --quiet -r (Join-Path $AppDir "requirements.txt") }

if (-not $SkipTests) {
    Step "Running the test suite"
    Push-Location $AppDir
    try { Invoke-Checked "run the tests" { & $venvPython -m pytest -q } } finally { Pop-Location }
}

$argsFile = Join-Path $AppDir "deploy\windows\trader_args.txt"
if (-not (Test-Path $argsFile)) {
    Step "Creating $argsFile (edit it to change what runs)"
    if (-not $DryRun) { Copy-Item (Join-Path $AppDir "deploy\windows\trader_args.example.txt") $argsFile }
}

if (-not $NoTask) {
    Step "Registering the '$TaskName' task so the trader starts when you sign in"
    $bat = Join-Path $AppDir "deploy\windows\run_trader.bat"
    $argument = '/c start "Paper day trader" /min "' + $bat + '"'
    if ($DryRun) {
        Write-Host "[dry-run] cmd.exe $argument"
    } else {
        $action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument $argument
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero)
        Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Description "Paper day trader (simulated trades only)" -Force | Out-Null
        Start-ScheduledTask -TaskName $TaskName
    }
}

Write-Host ""
Write-Host "Done. The day trader runs in a minimized window called 'Paper day trader' on your taskbar." -ForegroundColor Green
Write-Host "  Live output:  open that window            Log file: data\logs\day_trader.log"
Write-Host "  Dashboard:    double-click deploy\windows\open_dashboard.bat"
Write-Host "  Settings:     edit deploy\windows\trader_args.txt, then close the trader window and run:"
Write-Host "                Start-ScheduledTask -TaskName $TaskName"
Write-Host "  It trades paper money only, and only while the US market is open."
Write-Host "  Remember to set Windows power settings so the PC never goes to sleep."
