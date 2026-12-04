#!/usr/bin/env bash
set -euo pipefail

source "${XDG_CONFIG_HOME:-$HOME/.config}/lima-remote-desktop/ssh-metrics.conf" 2>/dev/null || true
left=${SSH_LEFT_TARGET:-rdp-left}
right=${SSH_RIGHT_TARGET:-rdp-right}
for target in "$left" "$right"; do
    [[ $target =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || exit 2
done

# Wait for Xfwm before requesting window placement.
for _ in {1..30}; do
    wmctrl -m >/dev/null 2>&1 && break
    sleep 0.25
done

"$HOME/.local/bin/desktop-preferences"

if ! tmux has-session -t '=remote-ssh' 2>/dev/null; then
    tmux new-session -d -s remote-ssh -n Hosts -x 184 -y 35
    tmux set-window-option -t remote-ssh:Hosts remain-on-exit on
    tmux set-option -t remote-ssh status off
    tmux set-window-option -t remote-ssh:Hosts pane-border-style "fg=colour238,bg=default"
    tmux set-window-option -t remote-ssh:Hosts pane-active-border-style "fg=#53c6ff,bg=default"
    tmux set-window-option -t remote-ssh:Hosts pane-border-status top
    tmux select-pane -t remote-ssh:Hosts.0 -T "$left"
    tmux set-option -p -t remote-ssh:Hosts.0 @remote_target "$left"
    tmux respawn-pane -k -t remote-ssh:Hosts.0 "$HOME/.local/bin/remote-ssh-session $left"
    tmux split-window -h -t remote-ssh:Hosts "$HOME/.local/bin/remote-ssh-session $right"
    tmux set-option -p -t remote-ssh:Hosts.1 @remote_target "$right"
    tmux select-pane -t remote-ssh:Hosts.0
    tmux bind-key R respawn-pane -k
fi

tmux set-option -t remote-ssh mouse on
tmux set-window-option -t remote-ssh:Hosts pane-border-format ' #[fg=#a6e3a1,bold]#{?@remote_user_initial,#{@remote_user_initial}…,?}#[fg=#9399b2]@#[fg=#89b4fa]#{?@remote_hostname,#{@remote_hostname},#{@remote_target}}#[default]  #{s/ [^ ]*$//:@remote_metrics_styled} #[fg=#626674]#{s/^.* //:@remote_metrics_styled}#[default]#{?@remote_app_title,  #[fg=#cba6f7]✦#{@remote_app_title}#[default],} '
tmux set-window-option -t remote-ssh:Hosts window-size smallest
while read -r pane host dead; do
    if [[ $dead == 1 && ( $host == "$left" || $host == "$right" ) ]]; then
        tmux respawn-pane -t "$pane" "$HOME/.local/bin/remote-ssh-session $host"
    fi
    if [[ $host == "$left" || $host == "$right" ]]; then
        tmux run-shell -b "~/.local/bin/remote-pane-metrics $host --watch $pane"
    fi
done < <(tmux list-panes -t remote-ssh:Hosts -F '#{pane_id} #{@remote_target} #{pane_dead}')

if ! wmctrl -a 'SSH Workbench'; then
    xfce4-terminal --disable-server --title='SSH Workbench' --hide-menubar \
        --hide-toolbar --hide-scrollbar --command='tmux attach-session -t =remote-ssh' &
fi
exec "$HOME/.local/bin/rdp-login-dashboard"
