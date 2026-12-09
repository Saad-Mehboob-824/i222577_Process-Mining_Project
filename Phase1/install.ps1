# Sets up the logger: virtual environment, dependencies, and auto-start at login.
#   powershell -ExecutionPolicy Bypass -File install.ps1              # install + autostart + start now
#   powershell -ExecutionPolicy Bypass -File install.ps1 -NoAutostart # install only
param([switch]$NoAutostart)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here

if (-not (Test-Path "$here\.venv\Scripts\python.exe")) {
    Write-Host "Creating virtual environment..."
    python -m venv "$here\.venv"
}
& "$here\.venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
& "$here\.venv\Scripts\python.exe" -m pip install --quiet -r "$here\requirements.txt"
Write-Host "Dependencies installed."

if (-not $NoAutostart) {
    # A shortcut in the per-user Startup folder runs the logger at every login.
    # No admin rights needed, and it runs inside your desktop session (required
    # for seeing windows and clicks; a Windows *service* could not).
    $startup = [Environment]::GetFolderPath("Startup")
    $lnk = Join-Path $startup "ProcessMiningLogger.lnk"
    $shell = New-Object -ComObject WScript.Shell
    $s = $shell.CreateShortcut($lnk)
    $s.TargetPath = "$here\.venv\Scripts\pythonw.exe"
    $s.Arguments = "-m logger.main"
    $s.WorkingDirectory = $here
    $s.Description = "Process mining activity logger"
    $s.Save()
    Write-Host "Autostart shortcut created: $lnk"

    Start-Process -FilePath "$here\.venv\Scripts\pythonw.exe" -ArgumentList "-m logger.main" -WorkingDirectory $here
    Start-Sleep -Seconds 2
    & "$here\.venv\Scripts\python.exe" "$here\logger_ctl.py" status
}
