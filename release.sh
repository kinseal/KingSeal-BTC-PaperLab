#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
VERSION="$(tr -d '[:space:]' < VERSION)"
if ! [[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "Invalid VERSION: $VERSION" >&2
  exit 1
fi
if ! grep -q "^APP_VERSION = \"$VERSION\"$" main.py; then
  echo "APP_VERSION in main.py does not match VERSION ($VERSION)." >&2
  exit 1
fi
python3 -m py_compile main.py updater.py
python3 -m unittest discover -s tests -v
bash -n run.sh install_desktop.sh release.sh sync_github.sh
mkdir -p dist
rm -f dist/KingSeal_BTC_PaperLab.zip dist/KingSeal_BTC_PaperLab.zip.sha256
zip -q -j -X dist/KingSeal_BTC_PaperLab.zip main.py updater.py run.sh install_desktop.sh README.md VERSION release.sh
sha256sum dist/KingSeal_BTC_PaperLab.zip | tee dist/KingSeal_BTC_PaperLab.zip.sha256

echo
echo "Release archive created: $ROOT/dist/KingSeal_BTC_PaperLab.zip"
echo "Upload it to a GitHub Release tagged v$VERSION using the exact asset name KingSeal_BTC_PaperLab.zip."
