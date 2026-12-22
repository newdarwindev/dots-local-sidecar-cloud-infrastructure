#!/usr/bin/env bash
set -euo pipefail
umask 077

source_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
sudo apt-get update -qq
sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    dbus-x11 fonts-dejavu-mono fonts-noto-color-emoji freerdp2-x11 gir1.2-gtk-3.0 gnome-keyring libsecret-tools \
    lightdm lightdm-gtk-greeter python3-gi tmux wmctrl x11-utils x11-xserver-utils \
    xdotool xfce4 xfce4-terminal xserver-xorg

install -d -m 700 "$HOME/.local/bin" "$HOME/.config/autostart" "$HOME/.config/lima-remote-desktop"
for file in "$source_dir"/{desktop-preferences,rdp-dashboard-tile,rdp-login-dashboard,remote-pane-metrics,remote-ssh-session,remote-workspace}.sh; do
    name="${file##*/}"
    install -m 700 "$file" "$HOME/.local/bin/${name%.sh}"
done
install -m 700 "$source_dir/dashboard-status.py" "$HOME/.local/bin/rdp-dashboard-status"
install -m 700 "$source_dir/bounded-log.py" "$HOME/.local/bin/rdp-bounded-log"
install -m 700 "$source_dir/secret-service.py" "$HOME/.local/bin/lima-rdp-secret-service"
companion="$HOME/.local/share/lima-strix"
install -d -m 700 "$companion"
install -m 600 "$source_dir"/lima-strix/{desktop.py,start.py,repos.lua} "$companion/"
install -m 700 "$source_dir/lima-strix/attach" "$companion/attach"
python3 "$source_dir/dark-theme.py"

cat > "$HOME/.config/autostart/remote-workspace.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=SSH and Remote Desktops
Exec="$HOME/.local/bin/remote-workspace"
Icon=utilities-terminal
OnlyShowIn=XFCE;
Terminal=false
DESKTOP
sudo install -d -m 755 /etc/X11/xorg.conf.d
# Keep the virtual console visible while the dashboard is unattended.
sudo tee /etc/X11/xorg.conf.d/60-remote-desktop-display.conf >/dev/null <<'CONF'
Section "ServerFlags"
    Option "BlankTime" "0"
    Option "StandbyTime" "0"
    Option "SuspendTime" "0"
    Option "OffTime" "0"
EndSection
CONF

sudo install -d -m 755 /etc/lightdm/lightdm.conf.d
sudo tee /usr/local/sbin/remote-desktop-autologin-restart >/dev/null <<'SCRIPT'
#!/usr/bin/env bash
set -euo pipefail
# LightDM only autologins at seat startup. If the desktop session exits, restart
# the seat so the configured autologin user is restored instead of leaving the
# viewer at the greeter.
if systemctl is-active --quiet lightdm.service; then
    systemctl --no-block try-restart lightdm.service
fi
SCRIPT
sudo chmod 755 /usr/local/sbin/remote-desktop-autologin-restart
printf '[Seat:*]\nautologin-user=%s\nautologin-user-timeout=0\nuser-session=xfce\nsession-cleanup-script=/usr/local/sbin/remote-desktop-autologin-restart\n' "$(id -un)" |
    sudo tee /etc/lightdm/lightdm.conf.d/60-remote-desktop.conf >/dev/null
sudo systemctl set-default graphical.target
