#!/data/data/com.termux/files/usr/bin/bash
# One-command setup of the trading firm on an Android phone (Termux), trading through MetaApi (MT5 in the cloud).
#
# In Termux (install it from F-Droid or GitHub, not the old Play Store version) paste:
#   curl -fsSL https://raw.githubusercontent.com/Mortada2003/iq/ccr-f96d9c25-oo9ndt/trading_firm/setup_termux.sh | bash
#
# It installs Python with numpy and pandas, downloads the firm, and makes two commands:
#   firm        start the firm (the dashboard opens at http://127.0.0.1:8765 in the phone's browser)
#   firm-update get the newest code, keeping what the firm learned (brain/), your accounts and config.json
set -e

BRANCH="ccr-f96d9c25-oo9ndt"
ZIP="https://codeload.github.com/Mortada2003/iq/zip/refs/heads/$BRANCH"
DEST="$HOME/trading_firm"
WORK="$(mktemp -d)"
PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"

say() { printf '\033[1;36m==> %s\033[0m\n' "$1"; }

say "Termux packages (python, numpy, pandas) - a few minutes the first time"
pkg update -y
pkg install -y python curl unzip tur-repo
pkg update -y
pkg install -y python-numpy python-pandas
python -c "import numpy, pandas; print('    numpy', numpy.__version__, '/ pandas', pandas.__version__)"

say "Trading firm code"
curl -fsSL "$ZIP" -o "$WORK/code.zip"
unzip -q "$WORK/code.zip" -d "$WORK/code"
SRC="$(find "$WORK/code" -maxdepth 2 -type d -name trading_firm | head -n 1)"
[ -f "$SRC/server.py" ] || { echo "the download has no trading_firm/server.py"; exit 1; }
mkdir -p "$DEST"
for f in "$SRC"/* "$SRC"/.gitignore; do
  name="$(basename "$f")"
  case "$name" in
    tests|__pycache__) continue ;;
    config.json|accounts.json) [ -e "$DEST/$name" ] && continue ;;   # never overwrite your settings or accounts
  esac
  cp -r "$f" "$DEST/"
done
rm -rf "$WORK"
echo "    $DEST"

say "Commands: firm, firm-update"
cat > "$PREFIX/bin/firm" <<EOF
#!$PREFIX/bin/bash
# keep running with the screen off (also turn off battery optimisation for Termux in Android settings)
termux-wake-lock 2>/dev/null || true
cd "$DEST"
( sleep 3; termux-open-url http://127.0.0.1:8765 2>/dev/null || true ) &
exec python server.py --no-browser
EOF
cat > "$PREFIX/bin/firm-update" <<EOF
#!$PREFIX/bin/bash
curl -fsSL https://raw.githubusercontent.com/Mortada2003/iq/$BRANCH/trading_firm/setup_termux.sh | bash
EOF
chmod +x "$PREFIX/bin/firm" "$PREFIX/bin/firm-update"

# start by itself after the phone restarts, if the Termux:Boot app is installed
mkdir -p "$HOME/.termux/boot"
printf '#!%s/bin/bash\nfirm > "%s/firm.log" 2>&1\n' "$PREFIX" "$HOME" > "$HOME/.termux/boot/start-firm"
chmod +x "$HOME/.termux/boot/start-firm"

cat <<'EOF'

DONE. Now:
  1) Type  firm  and press Enter. The dashboard opens in the phone's browser (http://127.0.0.1:8765).
  2) Accounts tab > add account > connection: "MT5 سحابي عن طريق MetaApi". Paste the Account ID,
     region and API token from app.metaapi.cloud. Test it, then start on a DEMO account first.
  3) Leave Termux running. In Android settings turn off battery optimisation for Termux,
     keep the phone on the charger and on Wi-Fi.
EOF
