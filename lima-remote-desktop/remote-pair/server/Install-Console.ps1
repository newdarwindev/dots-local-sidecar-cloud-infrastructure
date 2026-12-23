# Copy the console scripts and TOML into %LOCALAPPDATA%\RemotePair before running.
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'RemotePair'
if ($root -ne $PSScriptRoot) { throw "Run from $root" }
foreach ($file in 'Agent.ps1','Console.ps1','console.toml') {
    if (!(Test-Path -LiteralPath (Join-Path $root $file))) { throw "Missing $file" }
}
foreach ($cmd in 'tmux.exe','alacritty.exe','codex.cmd') { Get-Command $cmd | Out-Null }
$zip = Join-Path $root 'VirtualDesktop-1.5.11.zip'
if (!(Test-Path -LiteralPath $zip)) {
    Invoke-WebRequest -UseBasicParsing -Uri 'https://www.powershellgallery.com/api/v2/package/VirtualDesktop/1.5.11' -OutFile $zip
}
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash -ne 'ecff46b242f114086e199a9cbc6c5a1cb87409a5926459021f26ebd980409dda') {
    throw 'Unexpected VirtualDesktop build'
}
Expand-Archive -LiteralPath $zip -DestinationPath "$root\VirtualDesktop" -Force
$me = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$task = 'Strix Console'
$action = New-ScheduledTaskAction -Execute "$PSHOME\powershell.exe" -WorkingDirectory $root -Argument (
    '-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -File "' + $root + '\Console.ps1"')
$principal = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartInterval (New-TimeSpan -Minutes 1) -RestartCount 999
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $me
Register-ScheduledTask -TaskName $task -Action $action -Principal $principal -Settings $settings -Trigger $trigger -Force | Out-Null
Start-ScheduledTask -TaskName $task
