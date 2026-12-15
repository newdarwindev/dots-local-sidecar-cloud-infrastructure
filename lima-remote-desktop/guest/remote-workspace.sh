#!/usr/bin/env bash
set -euo pipefail

# This is an Xfce autostart entry. Run it from the logged-in desktop session,
# not from SSH/launchd, so XDG_RUNTIME_DIR, D-Bus and the tmux socket are correct.
umask 077
runtime_dir="${XDG_RUNTIME_DIR:?Xfce must provide XDG_RUNTIME_DIR}"
session_open() {
    local state
    # Allow logind to catch up after a busy guest or host sleep. Never transfer
    # ownership to another login just because X reused the same display.
    for _ in 1 2 3; do
        if state=$(timeout -k 1s 2s loginctl show-session "${XDG_SESSION_ID:?}" -p State --value); then
            [[ $state == active || $state == online ]]
            return
        fi
        sleep 1
    done
    return 1
}

case ${1:-} in
    --panes-only|--supervise) ;;
    '')
        install -d -m 700 "$runtime_dir/remote-workspace"
        # The lock belongs to flock, never to tmux or the GUI clients.
        while session_open; do
            status=0
            flock --close --timeout 20 --conflict-exit-code 75 \
                "$runtime_dir/remote-workspace/autostart.lock" "$0" --supervise || status=$?
            (( status == 75 )) || exit "$status"
        done
        exit 0
        ;;
    *) exit 2 ;;
esac

config="${XDG_CONFIG_HOME:-$HOME/.config}/lima-remote-desktop/ssh-metrics.conf"
if [[ -r $config ]]; then
    # shellcheck disable=SC1090
    source "$config"
fi
left=${SSH_LEFT_TARGET:-rdp-left}
right=${SSH_RIGHT_TARGET:-rdp-right}
for target in "$left" "$right"; do
    [[ $target =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || exit 2
done

if [[ $1 == --supervise ]]; then
    install -d "${XDG_CACHE_HOME:-$HOME/.cache}"
    exec >>"${XDG_CACHE_HOME:-$HOME/.cache}/remote-workspace.log" 2>&1
    until timeout -k 1s 2s wmctrl -m >/dev/null 2>&1; do
        session_open || exit 0
        sleep 2
    done
    "$HOME/.local/bin/desktop-preferences" || true
fi

if ! tmux has-session -t '=remote-ssh' 2>/dev/null; then
    tmux new-session -d -s remote-ssh -n Hosts -x 184 -y 35
    tmux set-window-option -t remote-ssh:Hosts remain-on-exit on
    tmux select-pane -t remote-ssh:Hosts.0 -T "$left"
    tmux set-option -p -t remote-ssh:Hosts.0 @remote_target "$left"
    tmux respawn-pane -k -t remote-ssh:Hosts.0 "$HOME/.local/bin/remote-ssh-session $left"
    tmux split-window -h -t remote-ssh:Hosts.0 "$HOME/.local/bin/remote-ssh-session $right"
    tmux set-option -p -t remote-ssh:Hosts.1 @remote_target "$right"
    tmux select-pane -t remote-ssh:Hosts.0
fi

tmux set-option -t remote-ssh mouse on
tmux set-window-option -t remote-ssh:Hosts remain-on-exit on
tmux set-window-option -t remote-ssh:Hosts remain-on-exit-format 'SSH ended. Press Ctrl-b : and enter respawn-pane'
tmux set-option -t remote-ssh status off
tmux set-window-option -t remote-ssh:Hosts pane-border-style "fg=colour238,bg=default"
tmux set-window-option -t remote-ssh:Hosts pane-active-border-style "fg=#53c6ff,bg=default"
tmux set-window-option -t remote-ssh:Hosts pane-border-status top
# Keep host and freshness visible first. Use the available cells for detail,
# leaving room for the application title on smaller terminals.
host='#{?@remote_hostname,#{@remote_hostname},#{@remote_target}}'
identity='#[fg=#a6e3a1,bold]#{?@remote_user_initial,#{@remote_user_initial}…,?}#[fg=#9399b2]@#[fg=#89b4fa]'
identity+="#{?#{e|<:#{pane_width},64},#{=|12|…:$host},#{=|22|…:$host}}#[default]"
freshness='#{?pane_dead,#[fg=#f38ba8]offline,#{?@remote_retry,#[fg=#fab387]retrying,#{@remote_freshness}}}#[default]'
metrics='#{?#{e|>=:#{pane_width},#{?@remote_app_title,96,82}},#{@remote_details},#{?#{e|>=:#{pane_width},#{?@remote_app_title,66,54}},#{@remote_core},}}'
title='#{?@remote_app_title, #[fg=#cba6f7]✦#{@remote_app_title}#[default],}'
tmux set-window-option -t remote-ssh:Hosts pane-border-format " $identity $freshness $metrics$title "
tmux set-window-option -t remote-ssh:Hosts window-size smallest
tmux set-window-option -t remote-ssh:Hosts fill-character ' '
while read -r pane host dead; do
    if [[ $dead == 1 && ( $host == "$left" || $host == "$right" ) ]]; then
        tmux respawn-pane -t "$pane" "$HOME/.local/bin/remote-ssh-session $host"
    fi
    if [[ $host == "$left" || $host == "$right" ]]; then
        # Expand HOME in tmux's shell, including when it contains spaces.
        # shellcheck disable=SC2016
        tmux run-shell -b '"$HOME/.local/bin/remote-pane-metrics" '"$host --watch $pane"
    fi
done < <(tmux list-panes -t remote-ssh:Hosts -F '#{pane_id} #{@remote_target} #{pane_dead}')

[[ $1 == --panes-only ]] && exit 0

terminal_pid=
dashboard_pid=
dashboard_retry=0
cleanup() {
    local child
    for child in "$terminal_pid" "$dashboard_pid"; do
        [[ -z $child ]] || kill "$child" 2>/dev/null || true
    done
    for child in "$terminal_pid" "$dashboard_pid"; do
        [[ -z $child ]] || wait "$child" 2>/dev/null || true
    done
}
trap cleanup EXIT
trap 'exit 0' HUP INT TERM

terminal_font() {
    # A smaller attached client limits both panes. Use spare horizontal space
    # on tall displays for larger text without narrowing the other client.
    local width height columns size=11
    columns=$(tmux list-clients -t '=remote-ssh' -F '#{client_width}' | sort -n | head -1)
    if [[ $columns =~ ^[1-9][0-9]*$ ]] &&
        read -r width height < <(timeout 2s xdotool getdisplaygeometry) && (( height >= 1100 )); then
        # DejaVu Sans Mono at 96 dpi is about 0.8 pixels per point per cell.
        size=$(( ((width - 8) * 5 + 2 * columns) / (4 * columns) ))
        if (( size < 11 )); then size=11; fi
        if (( size > 14 )); then size=14; fi
    fi
    printf 'DejaVu Sans Mono %s' "$size"
}

workbench_visible() {
    awk 'tolower($3) == "xfce4-terminal.xfce4-terminal" &&
        $5 == "SSH" && $6 == "Workbench" && NF == 6 {found=1}
        END {exit !found}'
}

while session_open; do
    # Xfwm may not publish _NET_CLIENT_LIST until the first window maps.
    if windows=$(timeout -k 1s 3s wmctrl -lx 2>/dev/null) ||
        timeout -k 1s 2s wmctrl -m >/dev/null 2>&1; then
        if ! workbench_visible <<< "$windows" &&
            { [[ -z $terminal_pid ]] || ! kill -0 "$terminal_pid" 2>/dev/null; }; then
            xfce4-terminal --disable-server --title='SSH Workbench' --dynamic-title-mode=none \
                --color-bg='#191b25' --color-text='#d8dee9' --font="$(terminal_font)" --hide-menubar \
                --hide-toolbar --hide-scrollbar --command='tmux attach-session -t =remote-ssh' &
            terminal_pid=$!
            # Wait briefly for VTE to map before the first placement pass.
            for _ in {1..10}; do
                sleep 0.1
                timeout 1s wmctrl -lx 2>/dev/null | workbench_visible && break
            done
        fi
        timeout -k 1s 5s "$HOME/.local/bin/rdp-dashboard-tile" || true
    fi
    if [[ -z $dashboard_pid ]] || ! kill -0 "$dashboard_pid" 2>/dev/null; then
        if (( SECONDS >= dashboard_retry )); then
            "$HOME/.local/bin/rdp-login-dashboard" &
            dashboard_pid=$!
            dashboard_retry=$((SECONDS + 15))
        fi
    fi
    sleep 3
done
