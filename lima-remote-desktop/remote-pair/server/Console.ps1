# Run as the signed-in user. No credentials or elevation are required.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$session = $env:COMPUTERNAME.ToLowerInvariant() + '-console'
$title = 'Strix console'
$config = Join-Path $PSScriptRoot 'console.toml'
$statusFile = Join-Path $PSScriptRoot 'console-status.json'
$tmux = (Get-Command tmux.exe).Source
$terminal = (Get-Command alacritty.exe).Source
Import-Module "$PSScriptRoot\VirtualDesktop\VirtualDesktop.psd1"

function Get-ConsoleDesktop {
    $found = @(Get-DesktopList | Where-Object { $_.Name -eq $title })
    if ($found.Count -gt 1) { throw 'Duplicate console desktop name' }
    if ($found.Count -eq 1) { return Get-Desktop $found[0].Number }
    $created = New-Desktop
    Set-DesktopName -Desktop $created -Name $title | Out-Null
    return $created
}

function Start-ConsoleSession {
    $names = @(& $tmux list-sessions -F '#{session_name}')
    if ($names -contains $session) { return }
    & $tmux new-session -d -s $session -n agents -- powershell.exe -NoLogo -NoProfile -File "$PSScriptRoot\Agent.ps1" left
    if ($LASTEXITCODE) { throw 'Could not create tmux session' }
    & $tmux split-window -h -t $session -- powershell.exe -NoLogo -NoProfile -File "$PSScriptRoot\Agent.ps1" right
    if ($LASTEXITCODE) { throw 'Could not create second pane' }
    & $tmux select-layout -t $session even-horizontal | Out-Null
    & $tmux set-option -t $session mouse on
    & $tmux set-option -t $session status off
}

function Get-ConsoleClient {
    $sid = (Get-Process -Id $PID).SessionId
    $windows = Get-CimInstance Win32_Process -Filter "Name='alacritty.exe' AND SessionId=$sid"
    $own = $windows | Where-Object {
        $_.ExecutablePath -eq $terminal -and $_.CommandLine.Contains($config) -and
        $_.CommandLine.Contains("attach-session -t $session")
    } | Select-Object -First 1
    if ($own) { return Get-Process -Id $own.ProcessId }
    $options = '--config-file "' + $config + '" --title "' + $title + '" -e "' + $tmux + '" attach-session -t ' + $session
    return Start-Process -FilePath $terminal -ArgumentList $options -PassThru
}

$failures = 0
$client = $null
$last = ''
for (;;) {
    try {
        if (!$client -or $client.HasExited) {
            Start-ConsoleSession
            & $tmux set-option -w -t $session window-size smallest
            $client = Get-ConsoleClient
            for ($i = 0; $i -lt 80; $i++) {
                $client.Refresh()
                if ($client.HasExited -or $client.MainWindowHandle -ne 0) { break }
                Start-Sleep -Milliseconds 125
            }
        }
        $client.Refresh()
        if ($client.HasExited) { throw 'Console window exited' }
        $hwnd = $client.MainWindowHandle
        if (!$hwnd -or !$client.Responding) { throw 'Console window is unresponsive' }
        $desktop = Get-ConsoleDesktop
        $index = Get-DesktopIndex $desktop
        if ((Get-DesktopFromWindow $hwnd | Get-DesktopIndex) -ne $index) {
            Move-Window -Desktop $desktop -Hwnd $hwnd | Out-Null
        }
        $actual = Get-DesktopFromWindow $hwnd
        if ((Get-DesktopName $actual) -ne $title) { throw 'Window placement failed' }
        $state = @{ session=$session; workspace=$index+1; name=$title; window=$client.Id; handle=$hwnd.ToInt64() } | ConvertTo-Json -Compress
        if ($last -ne $state) {
            $state | Set-Content -LiteralPath $statusFile
            $last = $state
        }
        $failures = 0
        Start-Sleep -Seconds 6
    } catch {
        $failures++
        $last = ''
        @{ error=$_.Exception.Message; line=$_.InvocationInfo.ScriptLineNumber; attempts=$failures } |
            ConvertTo-Json -Compress | Set-Content -LiteralPath $statusFile
        if ($failures -ge 3 -and $client -and !$client.HasExited -and !$client.Responding) {
            # Only replace our GUI client. The detached server holds the agents.
            $client.Kill()
        }
        Start-Sleep -Seconds ([Math]::Min(30, 3 * $failures))
    }
}
