#!/usr/bin/env bash
set -euo pipefail

machine=$1
ssh_config=$(ssh -G "$machine" 2>/dev/null)
user=$(awk '$1 == "user" {print $2; exit}' <<< "$ssh_config")
host=$(awk '$1 == "hostname" {print $2; exit}' <<< "$ssh_config")
tmux select-pane -t "$TMUX_PANE" -T "${user}@${host}"
printf 'Connecting to %s over SSH\n' "$machine"
while :; do
    tmux set-option -p -t "$TMUX_PANE" @remote_retry 0
    status=0
    ssh -o StrictHostKeyChecking=yes -o ConnectTimeout=8 \
        -o ServerAliveInterval=15 -o ServerAliveCountMax=2 "$machine" || status=$?
    (( status == 255 )) || exit "$status"
    tmux set-option -p -t "$TMUX_PANE" @remote_retry 1
    printf 'SSH to %s disconnected. Retrying in 10 seconds.\n' "$machine"
    sleep 10
done
