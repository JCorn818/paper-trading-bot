<#
Saves the paper accounts (the data folder) as a dated zip in your user folder
and keeps the newest 14.
  powershell -ExecutionPolicy Bypass -File deploy\windows\backup.ps1
#>
$ErrorActionPreference = "Stop"
$AppDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Dest = Join-Path $env:USERPROFILE "paper-trader-backups"

if (-not (Test-Path (Join-Path $AppDir "data"))) {
    Write-Host "Nothing to back up yet: the data folder does not exist."
    exit 0
}

New-Item -ItemType Directory -Force -Path $Dest | Out-Null
$file = Join-Path $Dest ("data-" + (Get-Date -Format "yyyyMMdd-HHmm") + ".zip")
Compress-Archive -Path (Join-Path $AppDir "data\*") -DestinationPath $file
Write-Host "Saved $file"

Get-ChildItem $Dest -Filter "data-*.zip" | Sort-Object LastWriteTime -Descending | Select-Object -Skip 14 | Remove-Item -Force
