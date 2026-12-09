# Stops the logger and removes the auto-start shortcut. Logs are kept.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (Test-Path "$here\.venv\Scripts\python.exe") {
    & "$here\.venv\Scripts\python.exe" "$here\logger_ctl.py" stop
}
$lnk = Join-Path ([Environment]::GetFolderPath("Startup")) "ProcessMiningLogger.lnk"
if (Test-Path $lnk) { Remove-Item $lnk; Write-Host "Removed $lnk" }
Write-Host "Logs are still in $here\logs"
