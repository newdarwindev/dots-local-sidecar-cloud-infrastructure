# Lima remote desktop

An optional personal workstation for macOS on Apple silicon. The Ubuntu 24.04
guest starts Xfce with two RDP windows above two SSH panes. The guest uses a dark
theme, hides both panels until edge hover, and raises the selected window with a
2-pixel cyan focus outline. The window layout corrects client resizes.
The two RDP clients occupy the top three sevenths of the work area. The left
client gets 15.75% of its width. The lower four sevenths hold the full-width
SSH Workbench, with its vertical divider aligned to the desktops. FreeRDP
scales the left desktop proportionally below its 320-pixel minimum.
The supervisor reopens the terminal if
it closes, keeping the tmux session and its SSH processes intact.

This VM is independent of the [primary infrastructure VM](../primary-infrastructure/README.md).
Running infrastructure validation or cloning the repository does not start it.

The optional [Strix remote pair](remote-pair/README.md) adds two nested desktops,
paired SSH terminals and independent fullscreen consoles on the physical seat.

## Create the VM and configure private targets

With Lima 2.2.1 or newer available on the Mac, run `./install.sh` from this
directory to create a **new** `remote-desktop` instance. The script refuses an
existing instance. Keep a working instance and its private keyring in place. To
migrate its settings, compare the files in [guest](guest/) with the installed
files under `~/.local/bin` in that guest and review any alias or keyring-item
name differences before replacing them. Update the workstation scripts together.
The installer maps `bounded-log.py` and `dashboard-status.py` to
`rdp-bounded-log` and `rdp-dashboard-status`, respectively. The status window
requires `python3-gi` and `gir1.2-gtk-3.0`. The installer includes Noto Color
Emoji for new guests. Existing monochrome font setups can keep their fonts.

Use a private directory outside the checkout. Copy
[`targets.example.sh`](targets.example.sh) there as `targets.env`, then set
the two RDP account names, the right-hand RDP DNS name or IPv4 address, and
both colon-separated SHA-256 certificate fingerprints. Treat the file as trusted
shell configuration. Obtain fingerprints from the servers over an independently
authenticated channel, such as authenticated SSH and
`openssl x509 -in /etc/xrdp/cert.pem -noout -fingerprint -sha256`.
Use the fingerprint value after the equals sign.

Prepare SSH `config` entries named `rdp-left` and `rdp-right` with the correct
remote usernames and a dedicated `IdentityFile ~/.ssh/rdp_ed25519`. Use
`IdentitiesOnly yes` and a `known_hosts` file with independently verified host
keys. The left profile tunnels xrdp from the target loopback through the SSH
alias. The right profile uses the existing TLS-protected RDP endpoint directly.
The left target's xrdp listener should be bound to `127.0.0.1:3389`
(`port=tcp://127.0.0.1:3389` in xrdp's configuration) and verified before use.

Run these commands with `PRIVATE` set to the private directory you prepared. The
files go directly into the guest user's home with restrictive permissions.

```sh
for file in config known_hosts rdp_ed25519; do
  limactl shell --workdir /tmp remote-desktop bash -se -c '
    umask 077
    install -d -m 700 "$HOME/.ssh"
    cat > "$HOME/.ssh/$1"
    chmod 600 "$HOME/.ssh/$1"
  ' install "$file" < "$PRIVATE/$file"
done

limactl shell --workdir /tmp remote-desktop bash -se -c '
  umask 077
  install -d -m 700 "$HOME/.config/lima-remote-desktop"
  cat > "$HOME/.config/lima-remote-desktop/targets.env"
  chmod 600 "$HOME/.config/lima-remote-desktop/targets.env"
' < "$PRIVATE/targets.env"
```

For xrdp servers that already run an Xfce desktop under the same account, a
new RDP session may exit immediately if it shares the existing session bus.
On a host configured to honor a per-user `startwm.sh`, use an isolated
`dbus-run-session -- xfce4-session` and a dedicated
`XDG_CACHE_HOME=$HOME/.cache/xrdp`. Review any existing startup script before
changing it.

## Enroll and start the dashboard

From a terminal in the Mac's graphical login session, run the following with
the VM running and its desktop signed in.

```sh
/usr/bin/python3 keyring.py enroll
/usr/bin/python3 keyring.py install-agent
limactl restart remote-desktop
```

Enrollment prompts without echo and saves the two items in the encrypted guest
Login collection. The Mac's login keychain keeps the independent unlock secret
under `Lima.remote-desktop.login`. The user LaunchAgent unlocks the collection
once per active, unlocked Xfce login and keyring service instance while the
Mac keychain is available. If GNOME Keyring restarts, the agent recognizes
the new service instance and can restore access on its next 10-second check.
The guest signs in automatically, and FreeRDP reads the passwords via standard
input using the configured certificate pins. Lima ignores guest port forwards,
including the dashboard's loopback SSH tunnel. Keep local targets, SSH keys,
keyring files, and VM state outside Git.

While the login keyring is locked, the desktop shows a waiting message without
taking keyboard focus from SSH. The dashboard waits for unlock before starting
either RDP client. A manual lock during the same service instance stays in
effect. Unlock through the guest's normal keyring interface or save your work
and start a new graphical login. Signing out may terminate SSH processes
associated with that login.

For an existing enrollment, install the matching guest dashboard scripts and
`secret-service.py` as `~/.local/bin/lima-rdp-secret-service` (mode 0700).
Run `/usr/bin/python3 keyring.py install-agent` on the Mac to refresh the agent
without repeating enrollment. A legacy marker allows recovery only if the
service started after that marker was written.

An RDP disconnection retries only the affected tile after 10 seconds. Each
tile keeps its current log and one rotated log of up to 1 MiB each. For
existing profiles that use different local names, `targets.env` also accepts
`LEFT_RDP_SSH_ALIAS`, `LEFT_RDP_SECRET_HOST`, `RIGHT_RDP_SECRET_HOST`,
`LEFT_RDP_TITLE` and `RIGHT_RDP_TITLE`.

## Confirm the result

After restart, confirm that both RDP desktops load and the two SSH panes reach
the intended hosts. Click each tile to test focus, then move the pointer to
the top center or bottom center to check panel reveal and hide. If a pane or
session fails, check the expected SSH alias, the configured certificate pin and
the guest's per-session client logs under
`$XDG_RUNTIME_DIR/rdp-login-dashboard/`. Keep runtime logs private.

To stop future automatic keyring unlocks, unload the user LaunchAgent with
`launchctl bootout "gui/$(id -u)/local.lima.remote-desktop.keyring"` and remove
its `local.lima.remote-desktop.keyring.plist` from `~/Library/LaunchAgents`.
This leaves the VM and its encrypted keyring available for recovery.

## SSH pane metrics

![Animated tmux pane headers driven by synthetic fixtures](docs/workbench.gif)

Pane headers identify the SSH destination as `u…@hostname`. The separate
purple ✦ badge shows the title sent by the active program, such as Codex.
Click a pane to focus it. A dropped SSH transport shows `retrying` for 10
seconds before reconnecting. A normal shell exit leaves the pane visible.
Use **Ctrl-b**, then **:** and enter `respawn-pane` to reopen it.

Headers adapt to each pane's width. The host and poll age stay at the left.
With an application title, CPU and memory appear from 66 columns and the full
metrics from 96 columns. Without a title the thresholds are 54 and 82.
Hostnames are shortened to 12 characters below 64 columns and 22 otherwise.
The Workbench uses DejaVu Sans Mono at 5 points. The two managed panes
retain their live SSH sessions during resize. A zoomed pane is left alone.

The optional [Stean profile](stean/README.md) adds the workstation, telemetry
and compact Conky panels to the right RDP desktop.

The memory badge reads used percentage and available GiB. For example,
`▰63%/5.9G` means 63% used with 5.9 GiB available. CPU and memory badges change
to amber at 80% and red at 95%.

The left pane displays NVMe temperature, Langfuse, ClickHouse and SeaweedFS
readiness, active ClickHouse merges, and free space on the K3s data filesystem.
The right pane displays running QEMU VMs, VRAM used out of total, and busy
Runspindle jobs out of local slots. ✅ means ready, ⚠️ partially ready, ❌
unhealthy, and ❔ unknown. The separate SSH indicator counts seconds since the
last successful poll, uses 🟢 / 🟡 / 🔴 for freshness, and rotates through clock
emoji during the poll. Unavailable values display `--`.

The guest uses the SSH aliases `rdp-left` and `rdp-right` by default. Override
aliases or Kubernetes workload names in the guest user's private
`~/.config/lima-remote-desktop/ssh-metrics.conf`, a trusted shell config:

```sh
SSH_LEFT_TARGET=rdp-left
SSH_RIGHT_TARGET=rdp-right
METRICS_NAMESPACE=default
LANGFUSE_WEB_PREFIX=langfuse-web-
CLICKHOUSE_POD=langfuse-clickhouse-0-0-0
WEED_PREFIX=langfuse-s3-all-in-one-
```

Keep local names, addresses and credentials outside the checkout. Configure
SSH keys and verified host keys for unattended polling. On a Lima network that
resolves the hostnames over IPv4, set `AddressFamily inet` on the two SSH
aliases if dual-stack lookup stalls. Workload probes use the SSH user's existing
Kubernetes access. The runner badge reads local fleet state through SQLite in
read-only mode. The NVMe badge uses the controller's published thresholds.

To exercise the real tmux workbench with mocked SSH and remote commands, run
the fixture test on Ubuntu with `tmux`, `python3-pyte`, `python3-pil`,
`fonts-dejavu-core`, and `fonts-noto-color-emoji` installed:

```sh
python3 lima-remote-desktop/tests/workbench-preview.py --output /tmp/workbench.gif
```

Run the offline checks and a private Xfce display test on Ubuntu with the
additional packages `dbus-x11`, `gir1.2-gtk-3.0`, `python3-gi`, `wmctrl`,
`x11-utils`, `xauth`, `xdotool`, `xfce4-terminal`, `xfwm4` and `xvfb`.
The desktop test launches real Xfwm, Xfce Terminal and tmux with synthetic SSH
and RDP peers. It checks locked startup, exact tile geometry, mouse focus,
resize correction, independent recovery and logout. Set `PREVIEW_PNG` to a
writable absolute PNG path to check frame colors and save screenshots.

```sh
python3 lima-remote-desktop/tests/test_workbench.py
python3 lima-remote-desktop/tests/test_keyring_agent.py
python3 lima-remote-desktop/tests/test_stean.py
luac -p lima-remote-desktop/guest/lima-strix/repos.lua
PREVIEW_PNG=/tmp/desktop.png bash lima-remote-desktop/tests/desktop-smoke.sh 1365x769
```

The [preview workflow](../.github/workflows/workbench-preview.yml) runs the
tmux fixture playback and updates the README animation on branch builds.
The desktop and offline checks run locally. Live RDP authentication, the guest's own
panels and end-to-end connectivity require the separate desktop checks above.
