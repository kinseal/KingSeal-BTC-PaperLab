#!/usr/bin/env bash
set -euo pipefail
SOURCE_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="${KINGSEAL_APP_DIR:-$HOME/.local/opt/kingseal-btc-paperlab}"
APP_ID="kingseal-btc-paperlab"
APP_NAME="KingSeal Crypto PaperLab"
APP_ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
APP_LAUNCHER_DIR="$HOME/.local/share/applications"

if ! python3 -c 'import tkinter' >/dev/null 2>&1; then
  echo "Tkinter is missing. Install it with: sudo apt install python3-tk"
  exit 1
fi

mkdir -p "$APP_DIR" "$APP_ICON_DIR" "$APP_LAUNCHER_DIR"
for file in main.py updater.py run.sh install_desktop.sh README.md VERSION release.sh kingseal-btc-paperlab.png; do
  if [ -f "$SOURCE_DIR/$file" ] && [ "$(realpath "$SOURCE_DIR/$file")" != "$(realpath -m "$APP_DIR/$file")" ]; then
    install -m 0644 "$SOURCE_DIR/$file" "$APP_DIR/$file"
  fi
done
chmod 0755 "$APP_DIR/run.sh" "$APP_DIR/install_desktop.sh" "$APP_DIR/release.sh"

cat > "$APP_ICON_DIR/$APP_ID.svg" <<'SVG'
<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
  <defs>
    <linearGradient id="base" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#39465a"/><stop offset=".48" stop-color="#1b202b"/><stop offset="1" stop-color="#090b10"/></linearGradient>
    <linearGradient id="glass" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff" stop-opacity=".30"/><stop offset="1" stop-color="#ffffff" stop-opacity=".025"/></linearGradient>
    <linearGradient id="line" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#a9d8ff"/><stop offset="1" stop-color="#5b9ef0"/></linearGradient>
  </defs>
  <rect x="8" y="8" width="240" height="240" rx="58" fill="#050609"/>
  <rect x="12" y="12" width="232" height="232" rx="54" fill="url(#base)" stroke="#b9c9df" stroke-opacity=".42" stroke-width="2"/>
  <rect x="19" y="19" width="218" height="106" rx="46" fill="url(#glass)"/>
  <path d="M39 179 L78 146 L105 163 L151 111 L181 130 L216 84" fill="none" stroke="#30d158" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/>
  <path d="M39 197 H217" stroke="#dce8f8" stroke-opacity=".18" stroke-width="2"/>
  <text x="128" y="105" fill="url(#line)" font-family="DejaVu Sans, sans-serif" font-size="68" font-weight="700" text-anchor="middle">KS</text>
  <circle cx="211" cy="43" r="8" fill="#30d158"/>
</svg>
SVG

cat > "$APP_LAUNCHER_DIR/$APP_ID.desktop" <<DESKTOP
[Desktop Entry]
Version=1.0
Type=Application
Name=$APP_NAME
Comment=BTC/EUR market intelligence and paper trading simulator
Exec="$APP_DIR/run.sh"
Path=$APP_DIR
Icon=$APP_ID
Terminal=false
StartupNotify=true
StartupWMClass=KingSealBTC-PaperLab
Categories=Finance;Education;Utility;
DESKTOP
chmod 0755 "$APP_LAUNCHER_DIR/$APP_ID.desktop"

if [ -d "$HOME/Desktop" ]; then
  cp "$APP_LAUNCHER_DIR/$APP_ID.desktop" "$HOME/Desktop/$APP_ID.desktop"
  chmod 0755 "$HOME/Desktop/$APP_ID.desktop"
  if command -v gio >/dev/null 2>&1; then
    gio set "$HOME/Desktop/$APP_ID.desktop" metadata::trusted true 2>/dev/null || true
  fi
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APP_LAUNCHER_DIR" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "Installed application to: $APP_DIR"
echo "Installed application-menu launcher: $APP_LAUNCHER_DIR/$APP_ID.desktop"
echo "Installed icon: $APP_ICON_DIR/$APP_ID.svg"
if [ -d "$HOME/Desktop" ]; then echo "Desktop shortcut: $HOME/Desktop/$APP_ID.desktop"; fi
echo
echo "Start with: $APP_DIR/run.sh"
echo "To pin it to the Xfce panel: open Applications, find KingSeal BTC PaperLab, right-click it, then choose Add to Panel."
