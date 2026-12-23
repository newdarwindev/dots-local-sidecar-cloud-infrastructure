#!/bin/bash
# Install into an existing GNOME desktop-sharing account.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
alias_name=${1:?Pass the GNOME alias from targets.ini}
[[ "$alias_name" =~ ^[a-z][a-z0-9-]{0,30}$ ]] || exit 2
credential="$HOME/.config/credstore.encrypted/$alias_name-rdp"
test -s "$credential" || { echo 'Enroll the encrypted credential first.' >&2; exit 1; }
for program in kitty tmux codex wmctrl xprop; do command -v "$program" >/dev/null; done
python3 -c 'from Xlib import display; import gi; gi.require_version("Secret", "1")'
units="$HOME/.config/systemd/user"
bin="$HOME/.local/libexec"
conf="$units/gnome-remote-desktop.service.d"
install -d -m 0700 "$bin" "$conf"
install -m 0755 paired-console console-window.py "$bin/"
install -m 0644 paired-mux.service paired-console.service "$units/"
sed "s/remote-rdp/$alias_name-rdp/g" gnome-rdp-session.py > "$bin/gnome-rdp-session.py"
chmod 0700 "$bin/gnome-rdp-session.py"
sed "s/remote-rdp/$alias_name-rdp/g" 80-tunnel.conf > "$conf/80-tunnel.conf"
systemctl --user daemon-reload
systemctl --user enable --now paired-console.service
systemctl --user enable gnome-remote-desktop.service
systemctl --user restart gnome-remote-desktop.service
