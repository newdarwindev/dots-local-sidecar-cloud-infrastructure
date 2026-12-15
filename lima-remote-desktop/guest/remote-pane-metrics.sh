#!/usr/bin/env bash
set -euo pipefail

target=${1:-}
[[ $target =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || exit 0

umask 077
cache_dir=${XDG_RUNTIME_DIR:-"$HOME/.cache"}/remote-pane-metrics
mkdir -p -- "$cache_dir"
cache="$cache_dir/$target"

color_metrics() {
    local field color percent
    local -a fields
    read -r -a fields <<< "$1"
    for field in "${fields[@]}"; do
        case "$field" in
            ⚙️*) color='#89b4fa' ;;
            ▰*) color='#94e2d5' ;;
            🖥*) color='#74c7ec' ;;
            🎮*) color='#cba6f7' ;;
            🏃*) color='#f5c2e7' ;;
            🌡️*) color='#89dceb' ;;
            ♨️*) color='#fab387' ;;
            🚨*) color='#f38ba8' ;;
            🧪*) color='#a6e3a1' ;;
            🗃️*) color='#f9e2af' ;;
            🌿*) color='#94e2d5' ;;
            🧱*) color='#fab387' ;;
            💾*) color='#b4befe' ;;
            *) color='#81859a' ;;
        esac
        if [[ $field =~ ^(⚙️|▰)([0-9]+)% ]]; then
            percent=${BASH_REMATCH[2]}
            if (( percent >= 95 )); then
                color='#f38ba8'
            elif (( percent >= 80 )); then
                color='#fab387'
            fi
        fi
        printf '#[fg=%s]%s ' "$color" "$field"
    done
}

if [[ ${2:-} == --watch ]]; then
    pane=$3
    [[ $pane =~ ^%[0-9]+$ ]] || exit 1
    exec 8>"$cache.watch.${pane#%}.lock"
    flock -n 8 || exit 0
    ssh_config=$(ssh -G "$target" 2>/dev/null) || ssh_config=
    ssh_user=$(awk '$1 == "user" {print $2; exit}' <<< "$ssh_config")
    ssh_host=$(awk '$1 == "hostname" {print $2; exit}' <<< "$ssh_config")
    ssh_host=${ssh_host:-$target}
    tmux set-option -p -t "$pane" @remote_user_initial "${ssh_user:0:1}" \; \
        set-option -p -t "$pane" @remote_hostname "$ssh_host"
    frames=(🕛 🕒 🕕 🕘)
    frame=0
    previous=
    previous_title=$(tmux show-options -p -qv -t "$pane" @remote_app_title)
    while pane_state=$(tmux display-message -p -t "$pane" '#{@remote_target} #{pane_title}') &&
        [[ ${pane_state%% *} == "$target" ]]; do
        application_title=${pane_state#* }
        if [[ $application_title == "$ssh_user@$ssh_host" || $application_title == "$ssh_host" ||
            $application_title == "$ssh_user" || $application_title == "$target" ]]; then
            application_title=
        fi
        application_title=${application_title%" | $ssh_user"}
        # Titles come from programs in the SSH pane. Keep them as plain text.
        application_title=${application_title//[[:cntrl:]#]/}
        if [[ $application_title != "$previous_title" ]]; then
            tmux set-option -p -t "$pane" @remote_app_title "$application_title"
            previous_title=$application_title
        fi
        now=$(date +%s)
        attempted=0
        if [[ -f $cache.attempt ]]; then
            read -r attempted < "$cache.attempt" || attempted=0
        fi
        if (( now - attempted >= 10 )); then
            "$0" "$target" --poll 8>&- </dev/null >/dev/null 2>&1 &
        fi
        metrics='⚙️-- ▰--/--G'
        elapsed=--
        icon=🔴
        tint=#f38ba8
        if [[ -f $cache ]] && read -r updated metrics < "$cache"; then
            age=$((now > updated ? now - updated : 0))
            if (( age < 60 )); then
                elapsed="${age}s"
            else
                printf -v elapsed '%dm%02ds' "$((age / 60))" "$((age % 60))"
            fi
            if (( age < 15 )); then
                icon=🟢
                tint=#a6e3a1
            elif (( age < 35 )); then
                icon=🟡
                tint=#f9e2af
            fi
        fi
        if ! flock -n "$cache.lock" true; then
            icon=${frames[frame]}
            tint=#89b4fa
            frame=$(((frame + 1) % ${#frames[@]}))
        else
            frame=0
        fi
        line="$metrics  $icon $elapsed"
        if [[ $line != "$previous" ]]; then
            read -r cpu_badge memory_badge _ <<< "$metrics"
            details=$(color_metrics "$metrics")
            core=$(color_metrics "$cpu_badge $memory_badge")
            freshness="#[fg=$tint]$icon #[fg=#949ab2]$elapsed"
            tmux set-option -p -t "$pane" @remote_metrics "$line" \; \
                set-option -p -t "$pane" @remote_freshness "$freshness" \; \
                set-option -p -t "$pane" @remote_core "${core% }" \; \
                set-option -p -t "$pane" @remote_details "${details% }"
            previous=$line
        fi
        sleep 0.25
    done
    exit 0
fi

if [[ ${2:-} != --poll ]]; then
    exit 2
fi

# Several tmux clients can request the same target at once.
exec 9>"$cache.lock"
flock -n 9 || exit 0
now=$(date +%s)
attempted=0
if [[ -f $cache.attempt ]]; then
    read -r attempted < "$cache.attempt" || attempted=0
fi
(( now - attempted >= 10 )) || exit 0
printf '%s\n' "$now" > "$cache.attempt"

# Give fast polls enough time to show several animation frames.
sleep 0.8 &
animation_delay=$!
config="${XDG_CONFIG_HOME:-$HOME/.config}/lima-remote-desktop/ssh-metrics.conf"
if [[ -r $config ]]; then
    # shellcheck disable=SC1090
    source "$config"
fi
args=(generic)
if [[ $target == "${SSH_RIGHT_TARGET:-rdp-right}" ]]; then
    args=(compute)
elif [[ $target == "${SSH_LEFT_TARGET:-rdp-left}" ]]; then
    args=(services "${METRICS_NAMESPACE:-default}" "${LANGFUSE_WEB_PREFIX:-langfuse-web-}"
        "${CLICKHOUSE_POD:-langfuse-clickhouse-0-0-0}" "${WEED_PREFIX:-langfuse-s3-all-in-one-}")
fi
for arg in "${args[@]}"; do
    [[ $arg =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || exit 2
done
output=$(timeout 6 ssh -T -o BatchMode=yes -o ConnectTimeout=3 \
    -o ConnectionAttempts=1 -o StrictHostKeyChecking=yes -- "$target" "bash -se -- ${args[*]}" 2>/dev/null <<'REMOTE'
read -r _ user nice system idle iowait irq softirq steal _ < "${METRICS_PROC_ROOT:-/proc}/stat"
busy1=$((user + nice + system + irq + softirq + steal))
total1=$((busy1 + idle + iowait))
sleep 0.2
read -r _ user nice system idle iowait irq softirq steal _ < "${METRICS_PROC_ROOT:-/proc}/stat"
busy2=$((user + nice + system + irq + softirq + steal))
total2=$((busy2 + idle + iowait))
delta=$((total2 - total1))
(( delta > 0 )) || exit 1
cpu=$((100 * (busy2 - busy1) / delta))
mem_total=$(awk '/^MemTotal:/ {print $2}' "${METRICS_PROC_ROOT:-/proc}/meminfo")
mem_available=$(awk '/^MemAvailable:/ {print $2}' "${METRICS_PROC_ROOT:-/proc}/meminfo")
mem=$((100 * (mem_total - mem_available) / mem_total))
available_tenths=$(((mem_available * 10 + 524288) / 1048576))
printf '⚙️%d%% ▰%d%%/%d.%dG' "$cpu" "$mem" "$((available_tenths / 10))" "$((available_tenths % 10))"

if [[ $1 == compute ]]; then
    vms=$(ps -eo comm= | awk '/^qemu-system/ {n++} END {print n+0}')
    gpu=$(timeout 1.5 nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader,nounits |
        awk -F, 'NF==2 {u+=$1; t+=$2} END {if (t) printf "%.1f/%.0fG", u/1024,t/1024}')
    fleet="$HOME/.local/state/runspindle-fleet/fleet.sqlite"
    slots=$(find "${METRICS_RUNNER_SLOTS:-/var/lib/runspindle-fleet/slots}" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' |
        awk '/^[0-9]+$/ {n++} END {if(n) print n}')
    busy=$(timeout 1 sqlite3 -readonly "$fleet" "
        SELECT count(*) FROM resources
        WHERE phase != 'destroyed' AND json_extract(details, '$.job_observation.status') = 'in_progress';
    " 2>/dev/null) || busy=
    printf ' 🖥%s 🎮%s 🏃%s/%s' "$vms" "${gpu:---}" "${busy:---}" "${slots:---}"
elif [[ $1 == services ]]; then
    temperature=--
    thermal_icon=🌡️
    for sensor in "${METRICS_NVME_ROOT:-/sys/class/nvme/nvme0}"/hwmon* "${METRICS_NVME_ROOT:-/sys/class/nvme/nvme0}"/device/hwmon/hwmon*; do
        [[ -r $sensor/temp1_input ]] || continue
        read -r raw < "$sensor/temp1_input"
        read -r warning < "$sensor/temp1_max" || warning=0
        read -r critical < "$sensor/temp1_crit" || critical=0
        temperature="$((raw / 1000))°"
        if (( critical > 0 && raw >= critical )); then
            thermal_icon=🚨
        elif (( warning > 0 && raw >= warning )); then
            thermal_icon=♨️
        fi
        break
    done

    namespace=$2
    workload_status() {
        awk -v prefix="$1" '
            $1 ~ prefix && $3 != "Completed" {
                split($2, ready, "/")
                if ($3 == "Running" && ready[1] == ready[2] && ready[2] > 0) ok++
                else failed++
            }
            END {print ok && !failed ? "✅" : ok ? "⚠️" : failed ? "❌" : "❔"}
        ' <<< "$pods"
    }
    pods=$(kubectl -n "$namespace" get pods --no-headers --request-timeout=1s 2>/dev/null) || pods=
    langfuse=$(workload_status "^$3")
    clickhouse=$(workload_status "^$4$")
    weed=$(workload_status "^$5")
    merges=$(timeout 2 kubectl -n "$namespace" exec "$4" -c clickhouse-server \
        -- clickhouse-client --query 'SELECT count() FROM system.merges' 2>/dev/null) || merges=
    [[ $merges =~ ^[0-9]+$ ]] || merges=--
    disk=$(df -h --output=avail /var/lib/rancher/k3s/storage 2>/dev/null | awk 'NR==2 {print $1}')
    printf ' %s%s 🧪%s 🗃️%s 🌿%s 🧱%s 💾%s' "$thermal_icon" "$temperature" \
        "$langfuse" "$clickhouse" "$weed" "$merges" "${disk:---}"
fi
REMOTE
) || output=
wait "$animation_delay"
[[ $output =~ ^⚙️[0-9]+%\ ▰[0-9]+% && $output != *[[:cntrl:]#]* ]] || exit 0
printf '%s %s\n' "$(date +%s)" "$output" > "$cache.tmp"
mv -f -- "$cache.tmp" "$cache"
