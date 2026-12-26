#!/usr/bin/env bash
# Auto Sub Resume: start on Linux (or macOS from a terminal):  ./start.sh
cd "$(dirname "$0")" || exit 1

PY=$(command -v python3 || command -v python)
if [ -z "$PY" ]; then
  echo "Python isn't installed. Install Python 3.9 or newer (e.g. sudo apt install python3 python3-venv), then run this again."
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "First start: setting things up (about a minute)..."
  "$PY" -m venv .venv || { echo "Couldn't create the setup folder. On Debian/Ubuntu run: sudo apt install python3-venv"; exit 1; }
fi

.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt || {
  echo "Couldn't install what the app needs. Check your internet connection and try again."
  exit 1
}

exec .venv/bin/python -m autosubresume "$@"
