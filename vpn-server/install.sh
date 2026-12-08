#!/usr/bin/env bash
# Private VPN (WireGuard via wg-easy) + private proxy (Xray: VLESS-Reality, SOCKS5, HTTP)
# Tested target: fresh Ubuntu 22.04 / 24.04 or Debian 12 VPS, run as root.
#
#   Usage:  sudo bash install.sh
#   Options (env vars):
#     UI_PUBLIC=yes     expose the WireGuard web UI on the internet (default: localhost only)
#     REALITY_SNI=...   site Reality imitates (default: www.microsoft.com)
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

REALITY_SNI="${REALITY_SNI:-www.microsoft.com}"
UI_PUBLIC="${UI_PUBLIC:-no}"
XRAY_IMAGE="teddysun/xray:latest"
WG_IMAGE="ghcr.io/wg-easy/wg-easy:14"

log()  { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31mError: %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "Run as root:  sudo bash install.sh"
command -v apt-get >/dev/null || die "This script supports Ubuntu/Debian only."

# ---------------------------------------------------------------- packages
log "Installing packages (curl, qrencode, ufw, openssl)"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq curl ca-certificates qrencode ufw openssl jq >/dev/null

if ! command -v docker >/dev/null; then
  log "Installing Docker"
  curl -fsSL https://get.docker.com | sh
fi
systemctl enable --now docker >/dev/null 2>&1 || true
docker compose version >/dev/null 2>&1 || die "docker compose plugin missing."

# ---------------------------------------------------------------- kernel
log "Enabling IP forwarding"
cat >/etc/sysctl.d/99-vpn.conf <<'EOF'
net.ipv4.ip_forward=1
net.ipv4.conf.all.src_valid_mark=1
net.core.default_qdisc=fq
net.ipv4.tcp_congestion_control=bbr
EOF
sysctl --system >/dev/null 2>&1 || true

# ---------------------------------------------------------------- secrets
if [ -f .env ]; then
  log "Existing .env found: keeping current keys and passwords"
  # shellcheck disable=SC1091
  set -a; . ./.env; set +a
else
  log "Generating keys and passwords"
  SERVER_IP="$(curl -4 -fsS https://api.ipify.org || curl -4 -fsS https://ifconfig.me)"
  [ -n "$SERVER_IP" ] || die "Could not detect the public IP."

  docker pull -q "$XRAY_IMAGE" >/dev/null
  docker pull -q "$WG_IMAGE" >/dev/null
  xray() { docker run --rm --entrypoint /usr/bin/xray "$XRAY_IMAGE" "$@"; }

  VLESS_UUID="$(xray uuid | tr -d '\r\n')"
  KEYS="$(xray x25519)"
  # Older Xray prints "Private key:/Public key:", newer prints "PrivateKey:/Password:".
  REALITY_PRIVATE="$(printf '%s\n' "$KEYS" | awk -F': *' 'tolower($1) ~ /^private ?key$/ {print $2}' | tr -d '\r ')"
  REALITY_PUBLIC="$(printf '%s\n' "$KEYS" | awk -F': *' 'tolower($1) ~ /^(public ?key|password)$/ {print $2}' | tr -d '\r ')"
  [ -n "$REALITY_PRIVATE" ] && [ -n "$REALITY_PUBLIC" ] || die "Failed to parse Reality keys:\n$KEYS"
  REALITY_SHORT_ID="$(openssl rand -hex 8)"

  PROXY_USER="user$(openssl rand -hex 2)"
  PROXY_PASS="$(openssl rand -base64 18 | tr -dc 'A-Za-z0-9' | head -c 20)"
  WG_UI_PASS="$(openssl rand -base64 18 | tr -dc 'A-Za-z0-9' | head -c 16)"
  WG_HASH_LINE="$(docker run --rm "$WG_IMAGE" wgpw "$WG_UI_PASS" | grep PASSWORD_HASH)"

  umask 077
  cat >.env <<EOF
SERVER_IP=$SERVER_IP
REALITY_SNI=$REALITY_SNI
VLESS_UUID=$VLESS_UUID
REALITY_PRIVATE=$REALITY_PRIVATE
REALITY_PUBLIC=$REALITY_PUBLIC
REALITY_SHORT_ID=$REALITY_SHORT_ID
PROXY_USER=$PROXY_USER
PROXY_PASS=$PROXY_PASS
WG_UI_PASS=$WG_UI_PASS
$WG_HASH_LINE
EOF
  umask 022
fi

if [ "$UI_PUBLIC" = "yes" ]; then UI_BIND="0.0.0.0"; else UI_BIND="127.0.0.1"; fi
grep -q '^UI_BIND=' .env && sed -i "s/^UI_BIND=.*/UI_BIND=$UI_BIND/" .env || echo "UI_BIND=$UI_BIND" >>.env

# ---------------------------------------------------------------- xray config
mkdir -p xray
if [ -f xray/config.json ] && [ "${RESET_XRAY:-no}" != "yes" ]; then
  log "Keeping existing Xray config (users preserved). RESET_XRAY=yes to rebuild it."
else
log "Writing Xray config"
umask 077
cat >xray/config.json <<EOF
{
  "log": { "loglevel": "warning" },
  "inbounds": [
    {
      "tag": "vless-reality",
      "port": 443,
      "protocol": "vless",
      "settings": {
        "clients": [ { "id": "$VLESS_UUID", "flow": "xtls-rprx-vision", "email": "main" } ],
        "decryption": "none"
      },
      "streamSettings": {
        "network": "tcp",
        "security": "reality",
        "realitySettings": {
          "dest": "$REALITY_SNI:443",
          "serverNames": [ "$REALITY_SNI" ],
          "privateKey": "$REALITY_PRIVATE",
          "shortIds": [ "$REALITY_SHORT_ID" ]
        }
      },
      "sniffing": { "enabled": true, "destOverride": ["http", "tls", "quic"] }
    },
    {
      "tag": "socks5",
      "port": 1080,
      "protocol": "socks",
      "settings": {
        "auth": "password",
        "accounts": [ { "user": "$PROXY_USER", "pass": "$PROXY_PASS" } ],
        "udp": true
      }
    },
    {
      "tag": "http",
      "port": 8080,
      "protocol": "http",
      "settings": {
        "accounts": [ { "user": "$PROXY_USER", "pass": "$PROXY_PASS" } ]
      }
    }
  ],
  "outbounds": [
    { "tag": "direct", "protocol": "freedom" },
    { "tag": "block", "protocol": "blackhole" }
  ],
  "routing": {
    "rules": [
      { "type": "field", "ip": ["geoip:private"], "outboundTag": "block" }
    ]
  }
}
EOF
umask 022
chmod 644 xray/config.json   # container user must read it; dir stays root-only below
fi
chmod 700 xray

# ---------------------------------------------------------------- firewall
log "Configuring firewall (ufw)"
SSH_PORT="$(ss -tlnp 2>/dev/null | awk '/sshd/ {split($4,a,":"); print a[length(a)]; exit}')"
ufw allow "${SSH_PORT:-22}/tcp" >/dev/null
ufw allow 443/tcp   >/dev/null   # VLESS Reality
ufw allow 1080/tcp  >/dev/null   # SOCKS5
ufw allow 1080/udp  >/dev/null
ufw allow 8080/tcp  >/dev/null   # HTTP proxy
ufw allow 51820/udp >/dev/null   # WireGuard
[ "$UI_PUBLIC" = "yes" ] && ufw allow 51821/tcp >/dev/null
# Let Docker-forwarded VPN traffic through ufw
sed -i 's/^DEFAULT_FORWARD_POLICY=.*/DEFAULT_FORWARD_POLICY="ACCEPT"/' /etc/default/ufw
ufw --force enable >/dev/null

# ---------------------------------------------------------------- start
log "Starting containers"
docker compose up -d

sleep 3
bash "$DIR/show-config.sh"
