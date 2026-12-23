#!/bin/bash
# Run on the GNOME host with firewalld. Leave unrelated runtime rules intact.
set -euo pipefail
name=rdp-tunnel-only
firewall-cmd --state
if ! firewall-cmd --permanent --info-policy="$name" >/dev/null 2>&1; then
    firewall-cmd --permanent --new-policy="$name"
fi
policy=(firewall-cmd --permanent --policy="$name")
"${policy[@]}" --set-priority=-31000
"${policy[@]}" --add-ingress-zone=ANY
"${policy[@]}" --add-egress-zone=HOST
for proto in tcp udp; do
    rule="port port=\"3389\" protocol=\"$proto\" reject"
    "${policy[@]}" --add-rich-rule="rule $rule"
    while read -r zone; do
        firewall-cmd --zone="$zone" --add-rich-rule="rule priority=\"-31000\" $rule"
    done < <(firewall-cmd --get-active-zones | awk '/^[^ ]/{print $1}')
done
firewall-cmd --check-config
echo 'The current zones are protected. Review runtime rules before reloading firewalld.'
