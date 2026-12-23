param([Parameter(Mandatory)][ValidateSet('left','right')][string]$Side)
$ErrorActionPreference = 'Stop'
$work = Join-Path $HOME "Projects\RemotePair\$Side"
[IO.Directory]::CreateDirectory($work) | Out-Null
Set-Location -LiteralPath $work
for (;;) {
    & codex.cmd -c check_for_update_on_startup=false
    if ($LASTEXITCODE -eq 0) { break }
    Write-Host 'Codex exited with an error. Retrying in 15 seconds.'
    Start-Sleep -Seconds 15
}
# Leave the shell available after a deliberate exit.
& powershell.exe -NoLogo
