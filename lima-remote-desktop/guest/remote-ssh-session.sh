#!/usr/bin/env bash
set -euo pipefail

machine=$1
ssh_config=$(ssh -G "$machine" 2>/dev/null)
user=$(awk '$1 == "user" {print $2; exit}' <<< "$ssh_config")
host=$(awk '$1 == "hostname" {print $2; exit}' <<< "$ssh_config")
tmux select-pane -t "$TMUX_PANE" -T "${user}@${host}"
printf 'Connecting to %s over SSH\n' "$machine"
ssh -o StrictHostKeyChecking=yes -o ConnectTimeout=8 -o ServerAliveInterval=30 "$machine"
