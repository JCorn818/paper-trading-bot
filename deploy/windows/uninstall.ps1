<#
Stops the trader from starting at sign-in. Your data folder is NOT touched.
  powershell -ExecutionPolicy Bypass -File deploy\windows\uninstall.ps1
Then close the 'Paper day trader' window if it is still open.
#>
$ErrorActionPreference = "Stop"
$TaskName = "PaperDayTrader"

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed the '$TaskName' task."
} else {
    Write-Host "No '$TaskName' task was found."
}
Write-Host "Close the 'Paper day trader' window if it is still open. Your paper accounts in the data folder were not touched."
