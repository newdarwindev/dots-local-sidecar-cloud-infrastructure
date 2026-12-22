# Stean on the right RDP desktop

The Lima setup installs an inactive helper under `~/.local/share/lima-strix`.
To enable it, set the existing `SSH_RIGHT_TARGET` in the private
`ssh-metrics.conf` to the right host's verified SSH alias. Save a single
line containing the remote short hostname and the GitHub organization,
separated by one space, in `~/.config/lima-remote-desktop/stean-target`.
Use mode 0600. Keep both files local. Removing the latter disables the
helper on the next connection. The desktop still connects if the helper fails.

## What a connection does

The helper uses the guest's existing SSH connection settings and requires
an exact hostname match and a single online X11 XRDP session for that user.
It stages code under the remote user runtime directory. A transient user unit
named `lima-stean-<session>.service` runs for that login. Reconnecting with
the same version reuses the unit. The remote user can stop it with
`systemctl --user stop lima-stean-<session>.service` using the login number.

The profile expects Xfce with named Stean workstation and telemetry desktops,
a Stean viewer socket, existing Conky feeds and the usual Stean user services.
The remote desktop needs GTK 3, GtkVnc 2, PyGObject, Cairo, Conky with Cairo
Lua bindings, Lato, wmctrl, X11 tools, tmux and systemd user services.
Only the XRDP display gets a dedicated always-visible 23-pixel panel. The
physical session keeps its panel configuration. The control rail changes
the viewport. Full mode leaves the area over both Conkys transparent to
drawing and pointer input. Back restores the normal panel and viewport.

The profile uses the host's existing repository and Actions data. It can
read open PR metadata in a single batched GitHub CLI query every three
minutes, with a longer interval when the remaining budget is low.
A changed PR head invalidates cached details. The Actions table and storage
display make no additional GitHub calls. Kubernetes, Docker, Podman, process
and service counters use the existing local read access.

* **Repositories** shows merge state, successful, failed and waiting checks
  (P/F/W), review decision, open threads, files, head and update age.
  Cancelled checks count as failures. An asterisk flags other or partial
  results. A KPI-only success leaves validation unverified.
* **Actions** shows slot states, runner inventory, queue and run limits,
  recent outcomes and the oldest jobs with run and attempt numbers. Q means
  queued. Red ages exceed the configured limit. When idle, recent results
  fill the available job rows. The health count includes the queue alarm
  displayed above the table. The table pins failures when they fit and
  cycles warnings. PR rows show the head SHA, runs show ID and attempt and
  unrun or disabled workflows show their workflow ID.
* **Workloads** lists active virtual machines, pods and containers. Larger
  inventories page through the same area. VM CPU is the share of total host
  capacity. Storage lists free space and percent used for the root, builds,
  fleet, Stean Deck, Docker and Kubernetes volumes with pool and swap totals.

## Guest display settings

Install the files below as the desktop user of each matching Stean guest.
Use the matching role directory from this folder. The files leave the
managed Stean application sources and launchers in place.

```bash
set -eu
role=$(hostname -s)
case "$role" in
    viewer) service=stean-desktop ;;
    left|right) service=stean-ui ;;
    *) exit 1 ;;
esac
dest="$HOME/.local/share/lima-stean"
unit="$service.service.d/85-lima-reading.conf"
install -d -m700 "$dest"
install -m600 terminal_size.py "$dest/"
if [ "$role" = right ]; then
    install -m600 columns.py "$dest/"
fi
install -D -m600 "$role/$unit" "$HOME/.config/systemd/user/$unit"
systemctl --user daemon-reload
```

The next service start applies the role's DPI and sets zoom only for
verified Stean terminal windows. The right guest arranges the passive
observers in columns. To revert, run
`python3 -IB ~/.local/share/lima-stean/columns.py --restore` on the right
guest. Remove the corresponding 85-lima-reading.conf file on each guest,
reload the user manager and use the standard session settings on next
login. Ctrl+0 resets an individual managed terminal's zoom.
