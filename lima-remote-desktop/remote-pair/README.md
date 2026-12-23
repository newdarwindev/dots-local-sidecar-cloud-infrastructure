# Strix remote workspaces

Run one RDP connection per target and share it between the physical XFCE
session and the user's incoming XRDP session. Each FreeRDP client runs on a
private X display. GTK viewers connect over account-only Unix sockets.
Neither the relay display nor the SSH forward listens on a TCP port.

| Session | Appended workspaces |
| --- | --- |
| Physical X11 seat | Windows, Windows SSH, GNOME, GNOME SSH |
| Incoming XRDP | Windows, GNOME |

Wide XRDP workspaces fit the desktop to its source aspect ratio on the left.
At least 270 spare pixels enable a borderless terminal on the right.
Windows uses Inconsolata Medium at 12 px in XRDP. Linux uses Fira Code
Medium at 10.5 px, with Hack as a fallback. Install both Inconsolata and
Fira Code on the relay for matching 6 × 14 pixel cells. Each physical
view keeps its target's font, fits the shared grid in half-pixel steps
and centers the text without stretching the spaces between characters.
The relay owns one named `ssh-<alias>` tmux session per host. Its prefix
is Ctrl+A. Ctrl+B reaches the target. Both native terminals attach to their
own `<short-hostname>-console` on a desktop named **Strix console**.
Each starts two Codex panes in separate folders under `~/Projects/RemotePair`
using the existing account's approval and permission settings.

## Optional Codex diagnostics

For a Windows target with Python 3.11 or later, copy
[`CodexDiagnostics.py`](server/CodexDiagnostics.py) to
`%LOCALAPPDATA%\RemotePair` alongside `Console.ps1`. Check that `python` is on
the SSH user's PATH. Set `codex_diagnostics = yes` in that target's private
relay section. Install the updated relay files and restart the corresponding
`strix-rdp-view@<display-number>` user services. Each XFCE login creates a
fullscreen **Diagnostics** workspace immediately after that target's SSH
workspace, or after the combined desktop in XRDP. Select the incoming view
with `strix-rdp <alias>-diagnostics`.

The read-only terminal shows completed commands, output, status, timings and
assistant updates from Windows Codex sessions under `~/Projects/RemotePair`.
The original terminal remains interactive. Each display uses a separate
SSH stream, with unscaled Inconsolata Medium cells and a monospace fallback.
Scrolling back pauses the view until you scroll to the bottom.

The reader looks for recent session files every five seconds and follows
appended events every second. It keeps the last result onscreen when idle.
On reconnect it replays up to 80 events from the last 4 MiB of each eligible
file among the 32 most recent session files. Large command outputs show the
last 16,000 characters. The reader writes no transcript and starts no agents.
Treat the display like a private shell because commands can include private
data. Set the option to `no` and restart the viewers to stop the streams.
Remove the unused XFCE workspace manually if desired.

## Prepare private settings

Copy [targets.example.ini](targets.example.ini) outside the checkout. Use
the same lower-case aliases in SSH and the profile. Specify the Windows
computer name as the domain. Set `console` if the Windows alias differs
from its lower-case hostname. Enter each server's independently verified
64-digit RDP certificate SHA-256 fingerprint, login and source resolution.
Never publish the populated file, SSH identities, host keys, compiled
clients or encrypted credentials.

On Strix create `/var/lib/strix-rdp` and its `ssh`, `credentials` and
`client` directories owned by the desktop account with mode 0700. Install
the private profile as `targets.ini` with mode 0600. Provide two private
OpenSSH configs named `ssh/config` and `ssh/shell_config`. For each alias
define HostName, User, HostKeyAlias, an absolute IdentityFile and an
absolute UserKnownHostsFile containing independently verified keys. Use
different keys for forwarding and terminal access. Both configs use these
defaults after their host blocks.

```sshconfig
Host *
    IdentitiesOnly yes
    IdentityAgent none
    PreferredAuthentications publickey
    StrictHostKeyChecking yes
    BatchMode yes
    ConnectionAttempts 1
    ExitOnForwardFailure yes
    ForwardAgent no
    ForwardX11 no
    ControlMaster no
    ControlPath none
    ConnectTimeout 10
    ServerAliveInterval 10
    ServerAliveCountMax 3
    StreamLocalBindMask 0177
```

Limit forwarding keys on the server to the relay source and the loopback
RDP port with `restrict,port-forwarding,permitopen="127.0.0.1:3389"`
and a forced command that refuses shells. Terminal keys need
`restrict,pty` and the same source limit. Use a dedicated account where
possible. Windows OpenSSH may use a shared administrators key file.
Verify public-key SSH before restricting direct RDP. Use a trusted Mac
SSH profile for each target and the `strix` alias.

## Install

1. On the Mac install Homebrew FreeRDP with SDL and the Swift compiler.
   Run `python3 mac/build.py /private/path/targets.ini /private/new-output`.
   Put the binaries and [strix-rdp](mac/strix-rdp) on PATH. The Windows
   client accepts `--setup` for verified login Keychain enrollment.
   The separate Windows enrollment executable verifies the password before
   sending it to the relay for encrypted storage.
2. On the GNOME host configure desktop sharing with TLS and NLA, public-key
   SSH and firewalld. Run [tunnel-only.sh](server/tunnel-only.sh) as root.
   Review runtime-only firewall changes before `firewall-cmd --reload`.
   Verify the `rdp-tunnel-only` policy is active. Create the private
   `~/.config/credstore.encrypted` directory. Run the GNOME Mac client with
   `--provision` and then `--enroll-strix`. These operations expect a TPM2
   on the GNOME host and do not overwrite existing credentials.
3. Run `server/install-gnome.sh handheld` as the signed-in GNOME user,
   substituting the actual alias. It restarts desktop sharing. This setup
   uses oo7, libsecret, Python GI and Xlib, Xwayland, wmctrl, xprop, kitty,
   tmux and Codex. The first launch saves previous workspace settings in
   `~/.local/state/remote-pair/workspaces.json` and enables fixed slots.
4. On Windows install [psmux](https://github.com/psmux/psmux), Alacritty
   and Codex. Copy the PowerShell scripts and `console.toml` into
   `%LOCALAPPDATA%\RemotePair`. Run `Install-Console.ps1` there in Windows
   PowerShell. It verifies [VirtualDesktop 1.5.11](https://www.powershellgallery.com/packages/VirtualDesktop/1.5.11)
   and registers a limited interactive logon task. `ConsoleDisplay.ps1`
   reports the physical display state. With `-Apply` it sets the locked
   display timeout to 10 seconds on AC and battery, replacing an unlimited
   normal display timer with seven days. Save its previous values to undo.
5. On the XFCE relay install FreeRDP 3 for X11, TigerVNC standalone,
   tightvncpasswd, xauth, xset, wmctrl, tmux, a C compiler, X11 headers,
   Python GI, GTK 3, Wnck 3, GtkVnc 2 and VTE 2.91. Run
   [relay/install.sh](relay/install.sh) in the desktop account. The XFCE
   autostart and the optional Lima guest hook start the same user units.
   If a guest has only a local DNS routing domain, install the
   [networkd drop-in](guest/80-lima-dns-default-route.conf) under the
   matching uplink's `.network.d` directory and reconfigure that link.

## Check and recover

Use each Mac client's `--check` to verify NLA via SSH without opening
another desktop. RDP still needs its own credential. The Mac uses a
non-synchronizing Keychain item and pipes the credential into FreeRDP.
The relay uses systemd encrypted credentials. Verify direct TCP 3389
is blocked from other machines and established RDP peers are loopback.

Run `strix-rdp list` or `strix-rdp <alias>` for the unique incoming
desktop. Inspect `systemctl --user status strix-rdp@<alias>`,
`strix-terminal@<alias>` and `strix-rdp-view@<display-number>` on the relay.
The viewer, SSH worker and RDP backend recover independently. Authentication
rejection stops login retries to protect the account. Verify any changed
pin independently, update both profiles and rebuild the Mac clients.
Re-enroll a changed password before restarting its relay unit.

Viewer disconnects preserve running agents. A reboot or end of the target
user session starts fresh processes at the next sign-in. GNOME sharing
requires an available desktop session. To uninstall, remove the relay
autostart and stop its user units, disable the GNOME console service and
remove the Windows **Strix Console** task. Stop the target tmux servers
only after saving work. Restore previous workspace and power values as needed.
