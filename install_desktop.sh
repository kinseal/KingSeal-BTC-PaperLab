#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
if ! python3 -c 'import tkinter' >/dev/null 2>&1; then
  echo "Tkinter is missing. Install it with: sudo apt install python3-tk"
  exit 1
fi
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/kingseal-btc-paperlab.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=KingSeal BTC PaperLab
Comment=BTC/EUR live market data and paper trading simulator
Exec=$APP_DIR/run.sh
Path=$APP_DIR
Terminal=false
Categories=Finance;Education;
EOF
chmod +x "$HOME/.local/share/applications/kingseal-btc-paperlab.desktop"
echo "Installed launcher: KingSeal BTC PaperLab"
echo "Find it in your application menu. You can also run: $APP_DIR/run.sh"
