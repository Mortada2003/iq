#!/usr/bin/env bash
# Manage proxy users. Each user gets their own VLESS-Reality key and their own
# SOCKS5/HTTP password, so one person can be removed without affecting the others.
#
#   bash users.sh add NAME      create a user and print their link + QR
#   bash users.sh del NAME      remove a user
#   bash users.sh list          list users
#   bash users.sh show NAME     print a user's link, QR and proxy login again
#   bash users.sh reset NAME    give a user a new key and password (old ones stop working)
#
# WireGuard VPN devices are managed separately in the wg-easy web panel.
set -euo pipefail
cd "$(dirname "$0")"

CONFIG="xray/config.json"
die() { printf '\033[1;31mError: %s\033[0m\n' "$*" >&2; exit 1; }

[ -f .env ] && [ -f "$CONFIG" ] || die "Run install.sh first."
command -v jq >/dev/null || die "jq is missing: apt-get install -y jq"
# shellcheck disable=SC1091
set -a; . ./.env; set +a

valid_name() {
  [[ "$1" =~ ^[A-Za-z0-9_-]{1,32}$ ]] || die "Name must be 1-32 letters, digits, _ or -"
}

exists() {
  jq -e --arg n "$1" '.inbounds[] | select(.tag=="vless-reality") | .settings.clients[] | select(.email==$n)' \
    "$CONFIG" >/dev/null
}

new_uuid() { cat /proc/sys/kernel/random/uuid; }
new_pass() { openssl rand -base64 24 | tr -dc 'A-Za-z0-9' | head -c 20; }

# Apply a jq filter to the config atomically, keep a backup, then restart Xray.
apply() {
  local tmp
  tmp="$(mktemp "$CONFIG.XXXX")"
  jq "$@" "$CONFIG" >"$tmp"
  cp -p "$CONFIG" "$CONFIG.bak"
  chmod 644 "$tmp"
  mv "$tmp" "$CONFIG"
  restart_xray
}

restart_xray() {
  if command -v docker >/dev/null && docker ps --format '{{.Names}}' 2>/dev/null | grep -qx xray; then
    docker restart xray >/dev/null
    sleep 2
    if ! docker ps --format '{{.Names}}' | grep -qx xray; then
      cp -p "$CONFIG.bak" "$CONFIG"
      docker restart xray >/dev/null || true
      die "Xray failed to start with the new config; previous config restored."
    fi
  fi
}

remove_filter='
  (.inbounds[] | select(.tag=="vless-reality") | .settings.clients) |= map(select(.email != $n))
  | (.inbounds[] | select(.tag=="socks5" or .tag=="http") | .settings.accounts) |= map(select(.user != $n))'

add_filter='
  (.inbounds[] | select(.tag=="vless-reality") | .settings.clients) += [{id:$id, flow:"xtls-rprx-vision", email:$n}]
  | (.inbounds[] | select(.tag=="socks5" or .tag=="http") | .settings.accounts) += [{user:$n, pass:$p}]'

show() {
  local name="$1" id pass link
  id="$(jq -r --arg n "$name" '.inbounds[] | select(.tag=="vless-reality") | .settings.clients[] | select(.email==$n) | .id' "$CONFIG")"
  pass="$(jq -r --arg n "$name" '[.inbounds[] | select(.tag=="socks5") | .settings.accounts[] | select(.user==$n) | .pass][0] // empty' "$CONFIG")"
  [ -n "$id" ] || die "No user named '$name'."
  link="vless://${id}@${SERVER_IP}:443?encryption=none&flow=xtls-rprx-vision&security=reality&sni=${REALITY_SNI}&fp=chrome&pbk=${REALITY_PUBLIC}&sid=${REALITY_SHORT_ID}&type=tcp#${name}"

  printf '\n===== User: %s =====\nVLESS-Reality link (v2rayNG / Hiddify / Streisand):\n\n%s\n\n' "$name" "$link"
  command -v qrencode >/dev/null && qrencode -t ansiutf8 "$link"
  if [ -n "$pass" ]; then
    printf '\nSOCKS5 : %s:1080   user: %s   pass: %s\n' "$SERVER_IP" "$name" "$pass"
    printf 'HTTP   : %s:8080   user: %s   pass: %s\n' "$SERVER_IP" "$name" "$pass"
  fi
  echo
}

cmd="${1:-}"; name="${2:-}"
case "$cmd" in
  add)
    valid_name "$name"
    exists "$name" && die "User '$name' already exists."
    apply --arg n "$name" --arg id "$(new_uuid)" --arg p "$(new_pass)" "$add_filter"
    echo "User '$name' added."
    show "$name"
    ;;
  del|delete|remove)
    valid_name "$name"
    exists "$name" || die "No user named '$name'."
    apply --arg n "$name" "$remove_filter"
    echo "User '$name' removed."
    ;;
  reset)
    valid_name "$name"
    exists "$name" || die "No user named '$name'."
    apply --arg n "$name" --arg id "$(new_uuid)" --arg p "$(new_pass)" "$remove_filter | $add_filter"
    echo "User '$name' has a new key and password."
    show "$name"
    ;;
  show)
    valid_name "$name"
    show "$name"
    ;;
  list|ls)
    jq -r '.inbounds[] | select(.tag=="vless-reality") | .settings.clients[] | (.email // "(no name)")' "$CONFIG" \
      | nl -w2 -s'. '
    ;;
  *)
    sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
