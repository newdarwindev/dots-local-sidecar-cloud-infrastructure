#!/usr/bin/env bash
set -euo pipefail

if ! read -r left top width height < <(wmctrl -d | awk '$2 == "*" {
    split($8, position, ","); split($9, size, "x");
    print position[1], position[2], size[1], size[2]
}'); then
    exit 0
fi

split_x=$(((width * 63 + 200) / 400))
split_y=$((height * 3 / 7))

# FreeRDP needs the inside of each two-pixel Xfwm frame on first connect.
case ${1:-} in
    rdp-left)  echo "$((split_x - 4))x$((split_y - 4))"; exit 0 ;;
    rdp-right) echo "$((width - split_x - 4))x$((split_y - 4))"; exit 0 ;;
    '') ;;
    *) exit 2 ;;
esac

fit_frame() {
    local id=$1 x=$2 y=$3 outer_width=$4 outer_height=$5
    local border_left=0 border_right=0 border_top=0 border_bottom=0 extents

    extents=$(xprop -id "$id" _NET_FRAME_EXTENTS 2>/dev/null) || return 0
    if [[ "$extents" =~ =[[:space:]]([0-9]+),[[:space:]]([0-9]+),[[:space:]]([0-9]+),[[:space:]]([0-9]+) ]]; then
        border_left=${BASH_REMATCH[1]}
        border_right=${BASH_REMATCH[2]}
        border_top=${BASH_REMATCH[3]}
        border_bottom=${BASH_REMATCH[4]}
    fi
    wmctrl -ir "$id" -e "0,$x,$y,$((outer_width - border_left - border_right)),$((outer_height - border_top - border_bottom))"
}

while read -r id _desktop class _machine title; do
    case "${class,,}" in
        *dashboard-rdp-left*)
            if (( split_x < 324 )) && xprop -id "$id" WM_NORMAL_HINTS | grep -q 'minimum size: 320 by'; then
                xprop -id "$id" -remove WM_NORMAL_HINTS
                sleep 0.1
            fi
            fit_frame "$id" "$left" "$top" "$split_x" "$split_y"
            ;;
        *dashboard-rdp-right*)
            fit_frame "$id" "$((left + split_x))" "$top" "$((width - split_x))" "$split_y"
            ;;
        xfce4-terminal.xfce4-terminal)
            [[ $title == 'SSH Workbench' ]] || continue
            # VTE otherwise rounds the window dimensions down to whole cells.
            if xprop -id "$id" WM_NORMAL_HINTS | awk '/resize increment/ {found=1} END {exit !found}'; then
                xprop -id "$id" -remove WM_NORMAL_HINTS
                sleep 0.1
            fi
            fit_frame "$id" "$left" "$((top + split_y))" "$width" "$((height - split_y))"
            ;;
    esac
done < <(wmctrl -lx)

# A vertical separator for every pane. Preserve any deliberate zoom.
layout=$(tmux display-message -p -t remote-ssh:Hosts '#{window_zoomed_flag} #{window_layout}' 2>/dev/null) || exit 0
if [[ $layout == '0 '*"["* ]]; then
    tmux select-layout -t remote-ssh:Hosts even-horizontal
fi

# Match only the two managed, side-by-side SSH panes. A smaller attached
# client can change the tmux grid independently of the Xfce work area.
metrics=${XDG_CONFIG_HOME:-$HOME/.config}/lima-remote-desktop/ssh-metrics.conf
if [[ -r $metrics ]]; then
    # shellcheck disable=SC1090
    source "$metrics"
fi
if read -r pane cols < <(
    tmux list-panes -t remote-ssh:Hosts \
        -F '#{pane_id} #{@remote_target} #{pane_left} #{pane_top} #{pane_width} #{window_width} #{window_zoomed_flag}' 2>/dev/null |
    awk -v l="${SSH_LEFT_TARGET:-rdp-left}" -v r="${SSH_RIGHT_TARGET:-rdp-right}" \
        'NR == 1 && $2 == l && $3 == 0 && !$7 {
             pane = $1; top = $4; current = $5; target = int($6 * 63 / 400 + .5)
         }
         NR == 2 && $2 == r && $3 == current + 1 && $4 == top { paired = 1 }
         END { if (NR == 2 && paired && pane && target > 0 && current != target) print pane, target }'
); then
    tmux resize-pane -t "$pane" -x "$cols"
fi
