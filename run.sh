#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if ! python3 -c 'import tkinter' >/dev/null 2>&1; then
  echo "Tkinter is missing. On Ubuntu/Linux Lite run: sudo apt install python3-tk"
  exit 1
fi
exec python3 main.py
