#!/bin/sh
# Run as the XFCE account on the relay, after preparing private settings.
set -eu
cd "$(dirname "$0")"
umask 077
dest=/usr/local/libexec/strix-rdp
data=/var/lib/strix-rdp
[ -r "$data/targets.ini" ] && [ -r "$data/ssh/config" ] && [ -r "$data/ssh/shell_config" ] || {
    echo "Configure the private relay directory first." >&2
    exit 1
}
python3 -B -c 'from profiles import HOSTS; print("Validated",len(HOSTS),"targets")'
for program in xfreerdp3 Xtigervnc tightvncpasswd tmux wmctrl xauth xset; do
    command -v "$program" >/dev/null
done
tmp=$(mktemp -d)
trap 'rm "$tmp/display.so" 2>/dev/null || true; rmdir "$tmp"' EXIT
cc -std=c11 -Wall -Werror -O2 -fPIC -shared -Wl,-z,relro,-z,now display.c -o "$tmp/display.so" -lX11
sudo install -d -m 0755 "$dest" /etc/systemd/user /etc/xdg/autostart
sudo install -m 0644 profiles.py terminal.py display.c "$dest/"
sudo install -m 0755 backend.py console.py switch.py view.py start "$dest/"
sudo install -m 0755 "$tmp/display.so" "$dest/display.so.new"
sudo mv "$dest/display.so.new" "$dest/display.so"
sudo install -m 0644 strix-rdp@.service strix-rdp-view@.service strix-terminal@.service /etc/systemd/user/
sudo install -m 0644 strix-rdp.desktop /etc/xdg/autostart/
systemctl --user daemon-reload
"$dest/start"
