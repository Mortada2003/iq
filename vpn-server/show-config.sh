#!/usr/bin/env bash
# Prints connection details and QR codes for the proxy and the VPN.
set -euo pipefail
cd "$(dirname "$0")"
[ -f .env ] || { echo "No .env: run install.sh first." >&2; exit 1; }
# shellcheck disable=SC1091
set -a; . ./.env; set +a

VLESS_LINK="vless://${VLESS_UUID}@${SERVER_IP}:443?encryption=none&flow=xtls-rprx-vision&security=reality&sni=${REALITY_SNI}&fp=chrome&pbk=${REALITY_PUBLIC}&sid=${REALITY_SHORT_ID}&type=tcp#My-Private-Proxy"

cat <<EOF

================== Private proxy (Xray) ==================
1) VLESS-Reality (best, hard to block). Import into v2rayNG / Streisand / Hiddify / v2rayN:

$VLESS_LINK

EOF
command -v qrencode >/dev/null && qrencode -t ansiutf8 "$VLESS_LINK"
cat <<EOF

2) SOCKS5 : ${SERVER_IP}:1080   user: ${PROXY_USER}   pass: ${PROXY_PASS}
3) HTTP   : ${SERVER_IP}:8080   user: ${PROXY_USER}   pass: ${PROXY_PASS}
   (SOCKS5/HTTP are not encrypted: use them for apps/browsers, use VLESS or VPN for privacy)

================== Private VPN (WireGuard) ===============
Web panel password: ${WG_UI_PASS}
EOF
if [ "${UI_BIND:-127.0.0.1}" = "0.0.0.0" ]; then
  echo "Web panel: http://${SERVER_IP}:51821"
else
  cat <<EOF
Web panel is private (localhost only). From your computer run:
    ssh -L 51821:127.0.0.1:51821 root@${SERVER_IP}
then open http://localhost:51821
EOF
fi
cat <<EOF
In the panel press "+ New", then scan the QR with the WireGuard app.
==========================================================
EOF
