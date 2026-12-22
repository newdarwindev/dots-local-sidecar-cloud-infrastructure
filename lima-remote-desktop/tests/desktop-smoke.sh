#!/usr/bin/env bash
# Exercise the real Xfwm, VTE, tmux and supervisors on a disposable display.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ${1:-} != --inside ]]; then
    umask 077
    root=$(mktemp -d)
    trap 'rm -rf "$root"' EXIT
    export HOME="$root/home" XDG_CONFIG_HOME="$root/config" XDG_CACHE_HOME="$root/cache"
    export XDG_RUNTIME_DIR="$root/run" TMUX_TMPDIR="$root/socket" WORKBENCH_FIXTURES="$root"
    export XDG_SESSION_ID=fixture NO_AT_BRIDGE=1
    unset TMUX TMUX_PANE SESSION_MANAGER
    mkdir -p "$HOME" "$XDG_RUNTIME_DIR" "$TMUX_TMPDIR"
    xvfb-run -a -s "-screen 0 ${1:-1365x769}x24" dbus-run-session -- bash tests/desktop-smoke.sh --inside
    exit
fi

root=${WORKBENCH_FIXTURES:?}
bin=$HOME/.local/bin
mkdir -p "$bin" "$XDG_RUNTIME_DIR" "$TMUX_TMPDIR" "$XDG_CONFIG_HOME/lima-remote-desktop" \
    "$root/remote-bin" "$root"/slots/{0..3} "$HOME/.local/state/runspindle-fleet"
export PATH="$bin:$PATH"
cleanup() {
    if [[ -n ${supervisor:-} ]]; then
        touch "$root/logout"
        wait "$supervisor" || true
    fi
    tmux kill-server 2>/dev/null || true
    kill "$wm" 2>/dev/null || true
}
python3 guest/dark-theme.py
xfwm4 --compositor=off >"$root/xfwm.log" 2>&1 &
wm=$!
trap cleanup EXIT
cp tests/fixtures/polls.json "$root/"
for name in sleep nvidia-smi ps df kubectl find sqlite3; do
    ln -s "$PWD/tests/mock-command.py" "$root/remote-bin/$name"
done
for name in remote-workspace remote-pane-metrics remote-ssh-session rdp-dashboard-tile rdp-login-dashboard; do
    install -m700 "guest/$name.sh" "$bin/$name"
done
install -m700 guest/dashboard-status.py "$bin/rdp-dashboard-status"
install -m700 guest/bounded-log.py "$bin/rdp-bounded-log"
install -m700 tests/mock-command.py "$bin/mock-command"
cat >"$bin/stub" <<'EOF'
#!/usr/bin/env bash
set -eu
root=$WORKBENCH_FIXTURES
case ${0##*/} in
    loginctl)
        if [[ -e $root/logout ]]; then echo closing
        elif [[ -e $root/timeout ]]; then rm "$root/timeout"; exit 1
        else echo active; fi ;;
    desktop-preferences)
        xfconf-query -c xfwm4 -p /general/theme -n -t string -s 'Lima Dark' ;;
    busctl) if [[ -e $root/locked ]]; then echo 'b true'; else echo 'b false'; fi ;;
    secret-tool) echo fixture ;;
    ssh)
        case " $* " in
            *' -O check '*) exit 0 ;;
            *' -NT '*) exec sleep 120 ;;
            *) exec "$HOME/.local/bin/fixture/ssh" "$@" ;;
        esac ;;
    xfreerdp)
        read -r input
        [[ $input == fixture && " $* " == *' /from-stdin:force '* && " $* " == *' /cert:fingerprint:sha256:'* ]]
        for arg in "$@"; do
            if [[ $arg == /wm-class:* ]]; then
                name=${arg#*:}
                echo "$$" >>"$root/$name"
                exec xmessage -name "$name" -bg '#222532' -fg white "$name"
            fi
        done
        exit 2 ;;
esac
EOF
chmod 700 "$bin/stub"
mkdir "$bin/fixture"
ln -s ../mock-command "$bin/fixture/ssh"
for name in loginctl desktop-preferences busctl secret-tool ssh xfreerdp; do
    ln -s stub "$bin/$name"
done
pin=$(printf 'AA:%.0s' {1..31})AA
cat >"$XDG_CONFIG_HOME/lima-remote-desktop/targets.env" <<EOF
LEFT_RDP_USER=demo
RIGHT_RDP_USER=demo
RIGHT_RDP_HOST=example.test
LEFT_CERT_SHA256=$pin
RIGHT_CERT_SHA256=$pin
EOF

await_window() {
    local id
    for _ in {1..80}; do
        id=$(wmctrl -lx 2>/dev/null | awk -v pattern="$1" '$3 ~ pattern {print $1}') || true
        if [[ -n $id ]]; then echo "$id"; return; fi
        sleep 0.25
    done
    wmctrl -lx >&2 || true
    echo "Missing window $1" >&2
    cat "$root/xfwm.log" "$XDG_CACHE_HOME/remote-workspace.log" "$XDG_RUNTIME_DIR"/rdp-login-dashboard/*.log >&2
    return 1
}
check_frame() {
    local geometry
    for _ in {1..40}; do
        geometry=$(xwininfo -id "$1" | awk '
        /Absolute upper-left X:/ {x=$NF}
        /Absolute upper-left Y:/ {y=$NF}
        /Width:/ {w=$NF}
        /Height:/ {h=$NF}
        END {print x-2,y-2,w+4,h+4}')
        [[ $geometry == "$2 $3 $4 $5" ]] && break
        sleep 0.25
    done
    [[ $geometry == "$2 $3 $4 $5" ]] ||
        { echo "Wrong frame $* ($geometry)"; return 1; }
    timeout 3s xdotool windowactivate --sync "$1"
    [[ $(xdotool getactivewindow) == "$(($1))" ]]
}

touch "$root/locked" "$root/timeout"
remote-workspace &
supervisor=$!
terminal=$(await_window '^xfce4-terminal[.]')
[[ ! -e $root/dashboard-rdp-left && ! -e $root/dashboard-rdp-right ]]
read -r width height < <(xdotool getdisplaygeometry)
x=$(((width * 63 + 200) / 400))
y=$((height * 3 / 7))
[[ $(rdp-dashboard-tile rdp-left) == "$((x-4))x$((y-4))" ]]
[[ $(rdp-dashboard-tile rdp-right) == "$((width-x-4))x$((y-4))" ]]
await_window 'rdp-dashboard-status' >/dev/null
check_frame "$terminal" 0 "$y" "$width" "$((height - y))"
if [[ -n ${PREVIEW_PNG:-} ]]; then
    sleep 1
    python3 -c 'import os; from PIL import ImageGrab; ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(os.environ["PREVIEW_PNG"] + ".locked.png")'
fi
rm "$root/locked"
left=$(await_window 'dashboard-rdp-left')
right=$(await_window 'dashboard-rdp-right')
[[ $(wmctrl -lx) != *'Lima dashboard status'* ]]
check_frame "$left" 0 0 "$x" "$y"
check_frame "$right" "$x" 0 "$((width - x))" "$y"
check_frame "$terminal" 0 "$y" "$width" "$((height - y))"
for _ in {1..24}; do
    read -r cols first top < <(tmux display-message -p -t remote-ssh:Hosts.0 '#{window_width} #{pane_width} #{pane_top}')
    read -r start second_top < <(tmux display-message -p -t remote-ssh:Hosts.1 '#{pane_left} #{pane_top}')
    if (( first == (cols * 63 + 200) / 400 && start == first+1 && top == second_top )); then break; fi
    sleep 0.25
done
(( first == (cols * 63 + 200) / 400 && start == first+1 && top == second_top ))
for pane in 1 0; do
    xdotool mousemove "$(((x + width * pane) / 2))" "$((y + 70))" click 1
    for _ in {1..10}; do
        selected=$(tmux display-message -p -t remote-ssh:Hosts '#{pane_index}')
        [[ $selected == "$pane" ]] && break
        sleep 0.1
    done
    [[ $selected == "$pane" ]]
done
echo "Verified locked startup, focus, pane clicks and exact frames at ${width}x$height"
if [[ -n ${PREVIEW_PNG:-} ]]; then
    python3 - "$y" <<'PYTHON'
import os
import sys
from PIL import ImageGrab

screen = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
y = int(sys.argv[1]) + 50
assert [screen.getpixel((x, y)) for x in range(3)] == [(83, 198, 255)] * 2 + [(25, 27, 37)]
assert screen.getpixel((0, 50)) == (32, 36, 43)
screen.save(os.environ["PREVIEW_PNG"])
PYTHON
fi
wmctrl -ir "$right" -e '0,10,20,300,200'
terminal_pid=$(xdotool getwindowpid "$terminal")
kill "$(head -1 "$root/dashboard-rdp-left")"
tmux detach-client -s remote-ssh
sleep 5
check_frame "$right" "$x" 0 "$((width - x))" "$y"
new_terminal=$(await_window '^xfce4-terminal[.]')
[[ $(xdotool getwindowpid "$new_terminal") != "$terminal_pid" ]]
new_left=$(await_window 'dashboard-rdp-left')
check_frame "$new_left" 0 0 "$x" "$y"
check_frame "$new_terminal" 0 "$y" "$width" "$((height - y))"
[[ $(wc -l <"$root/dashboard-rdp-left") == 2 && $(wc -l <"$root/dashboard-rdp-right") == 1 &&
    $(await_window 'dashboard-rdp-right') == "$right" ]]
[[ $(tmux list-panes -t remote-ssh:Hosts -F '#{pane_dead}' | grep -cx 0) == 2 ]]
echo "Verified resize repair, terminal return, independent RDP retry and preserved SSH panes"
touch "$root/logout"
wait "$supervisor"
supervisor=
for _ in {1..20}; do
    windows=$(xwininfo -root -tree)
    if [[ $windows != *dashboard-rdp-* && $windows != *'SSH Workbench'* &&
          $windows != *'Lima dashboard status'* ]]; then break; fi
    sleep 0.1
done
[[ $windows != *dashboard-rdp-* && $windows != *'SSH Workbench'* &&
   $windows != *'Lima dashboard status'* ]]
echo "Verified logout cleanup"
