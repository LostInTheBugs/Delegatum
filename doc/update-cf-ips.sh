#!/usr/bin/env bash
# Met à jour les sets nftables avec les plages IP Cloudflare.
# À placer dans /etc/cron.hourly/ ou appeler via systemd timer.
set -euo pipefail

TABLE="inet delegatum"

update_set() {
    local url="$1"
    local set_name="$2"
    local tmp_file
    tmp_file=$(mktemp)

    echo "Fetching $url ..."
    if ! curl -sf --max-time 10 "$url" > "$tmp_file"; then
        echo "ERROR: curl failed for $url — skipping." >&2
        rm -f "$tmp_file"
        exit 1
    fi

    # Extraire les CIDR (103.21.244.0/22) — pas seulement l'IP
    local cidrs
    cidrs=$(sed 's/ *$//' "$tmp_file" | grep -E '^[0-9.]+/[0-9]+$' || true)
    if [ -z "$cidrs" ]; then
        echo "ERROR: no CIDR found in $url" >&2
        rm -f "$tmp_file"
        exit 1
    fi

    # Construire la commande nft pour remplacer le set atomiquement
    local nft_cmds="nft flush set $TABLE $set_name"
    while IFS= read -r cidr; do
        nft_cmds+="; nft add element $TABLE $set_name { $cidr }"
    done <<< "$cidrs"

    echo "Replacing set $set_name with $(echo "$cidrs" | wc -l) entries ..."
    if ! eval "$nft_cmds" 2>&1; then
        echo "ERROR: nft command failed" >&2
        rm -f "$tmp_file"
        exit 1
    fi
    rm -f "$tmp_file"
    echo "OK: $set_name updated."
}

update_set "https://www.cloudflare.com/ips-v4" "cf-v4"
update_set "https://www.cloudflare.com/ips-v6" "cf-v6"
