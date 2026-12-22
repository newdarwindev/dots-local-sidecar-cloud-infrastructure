#!/usr/bin/env bash
set -euo pipefail
umask 077

runtime_dir="${XDG_RUNTIME_DIR:?}/rdp-login-dashboard"
install -d -m 700 "$runtime_dir"
exec 9>"$runtime_dir/lock"
flock --nonblock --conflict-exit-code 75 9 || exit "$?"

status_pid=
show_status() {
    "$HOME/.local/bin/rdp-dashboard-status" "$1" 9>&- &
    status_pid=$!
}
hide_status() {
    [[ -n $status_pid ]] || return 0
    kill "$status_pid" 2>/dev/null || true
    wait "$status_pid" 2>/dev/null || true
    status_pid=
}
trap hide_status EXIT
trap 'exit 0' HUP INT TERM

config="${XDG_CONFIG_HOME:-$HOME/.config}/lima-remote-desktop/targets.env"
if [[ ! -r "$config" ]]; then
    show_status missing
    sleep 15
    exit 1
fi
# shellcheck disable=SC1090
source "$config"
fingerprint_pattern='^([0-9a-fA-F]{2}:){31}[0-9a-fA-F]{2}$'
if [[ ! ${LEFT_CERT_SHA256:-} =~ $fingerprint_pattern ||
      ! ${RIGHT_CERT_SHA256:-} =~ $fingerprint_pattern ||
      -z ${LEFT_RDP_USER:-} || -z ${RIGHT_RDP_USER:-} ||
      ! ${RIGHT_RDP_HOST:-} =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*$ ]]; then
    show_status invalid
    sleep 15
    exit 1
fi

keyring_ready() {
    [[ $(busctl --user --timeout=2s get-property org.freedesktop.secrets \
        /org/freedesktop/secrets/collection/login org.freedesktop.Secret.Collection Locked 2>/dev/null) == 'b false' ]]
}

# Share the lock with the Mac agent, including during initial login.
exec 8>"$runtime_dir/keyring.lock"
until flock -n 8 && keyring_ready; do
    flock -u 8
    if [[ -z $status_pid ]]; then show_status locked; fi
    sleep 3
done
exec 8>&-
hide_status

cleanup_connection() {
    local child
    # The short-lived display helper is normally gone by disconnect time.
    # Only stop jobs still owned by this connection.
    for child in "$client_pid" "$tunnel_pid" "$repos_pid"; do
        if [[ -n $child ]] && grep -Eq "^PPid:[[:space:]]*$BASHPID$" "/proc/$child/status" 2>/dev/null; then
            kill "$child" 2>/dev/null || true
        fi
    done
    wait
}

connect() {
    local slot=$1 endpoint=$2 account=$3 fingerprint=$4 title=$5
    local password client_size deadline tunnel_socket target_width target_height
    local -a sizing=(/dynamic-resolution)
    tunnel_pid=
    client_pid=
    repos_pid=
    trap cleanup_connection EXIT
    trap 'exit 0' HUP INT TERM

    # Concurrent short-lived D-Bus clients have crashed the guest keyring.
    # Serialize only this check and lookup, never the RDP sessions.
    exec 8>"$runtime_dir/keyring.lock"
    flock --timeout 10 8 || return 1
    keyring_ready || { echo 'Login keyring is locked or unavailable'; return 1; }
    password=$(timeout -k 1s 5s secret-tool lookup application rdp-dashboard \
        host "$slot") || { echo 'RDP credential unavailable'; return 1; }
    exec 8>&-
    client_size=$(timeout -k 1s 3s "$HOME/.local/bin/rdp-dashboard-tile" "$6") || return 1
    [[ $client_size =~ ^[0-9]+x[0-9]+$ ]] || return 1
    target_width=${client_size%x*}
    target_height=${client_size#*x}
    if (( target_width < 320 )); then
        # FreeRDP clamps dynamic resolution at 320. Scale a proportional
        # desktop into this narrower tile without hiding the right edge.
        client_size="320x$(((target_height * 320 / target_width + 1) / 2 * 2))"
        sizing=("/smart-sizing:${target_width}x${target_height}")
    fi

    if [[ $6 == rdp-left ]]; then
        tunnel_socket="$runtime_dir/left-$BASHPID.ssh"
        ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=8 \
            -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=2 \
            -M -S "$tunnel_socket" -NT -L 127.0.0.1:13389:127.0.0.1:3389 \
            "${LEFT_RDP_SSH_ALIAS:-rdp-left}" &
        tunnel_pid=$!
        deadline=$((SECONDS + 12))
        until timeout -k 1s 2s ssh -S "$tunnel_socket" -O check \
            "${LEFT_RDP_SSH_ALIAS:-rdp-left}" >/dev/null 2>&1; do
            kill -0 "$tunnel_pid" 2>/dev/null && (( SECONDS < deadline )) || return 1
            sleep 0.5
        done
    fi

    xfreerdp "/v:$endpoint" "/u:$account" /from-stdin:force /timeout:10000 \
        "/cert:fingerprint:sha256:$fingerprint" "/t:$title" "/wm-class:dashboard-$6" \
        "/size:$client_size" "${sizing[@]}" -clipboard \
        < <(printf '%s\n' "$password") &
    client_pid=$!
    unset password
    if [[ $6 == rdp-right && -x $HOME/.local/share/lima-strix/attach ]]; then
        "$HOME/.local/share/lima-strix/attach" "$client_pid" &
        repos_pid=$!
    fi
    if [[ -n $tunnel_pid ]]; then
        wait -n "$client_pid" "$tunnel_pid"
    else
        wait "$client_pid"
    fi
}

retry_tile() {
    local attempt_pid=
    # Keep one bounded log per tile across retries, even during a long session.
    exec > >("$HOME/.local/bin/rdp-bounded-log" "$runtime_dir/${6#rdp-}.log") 2>&1
    trap 'if [[ -n $attempt_pid ]]; then
        kill "$attempt_pid" 2>/dev/null || true
        wait "$attempt_pid" 2>/dev/null || true
    fi
    exit 0' HUP INT TERM
    while :; do
        (connect "$@") &
        attempt_pid=$!
        wait "$attempt_pid" || true
        sleep 10 &
        attempt_pid=$!
        wait "$attempt_pid" || true
        attempt_pid=
    done
}

retry_tile "${LEFT_RDP_SECRET_HOST:-rdp-left}" 127.0.0.1:13389 "$LEFT_RDP_USER" \
    "$LEFT_CERT_SHA256" "${LEFT_RDP_TITLE:-Left RDP}" rdp-left 9>&- &
left_pid=$!
retry_tile "${RIGHT_RDP_SECRET_HOST:-rdp-right}" "$RIGHT_RDP_HOST:3389" "$RIGHT_RDP_USER" \
    "$RIGHT_CERT_SHA256" "${RIGHT_RDP_TITLE:-Right RDP}" rdp-right 9>&- &
right_pid=$!
trap 'kill "$left_pid" "$right_pid" 2>/dev/null || true; wait || true' EXIT
trap 'exit 0' HUP INT TERM
wait -n "$left_pid" "$right_pid"
