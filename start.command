#!/bin/bash
# Auto Sub Resume: double-click this file on a Mac to start.
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python isn't installed. Install it from https://www.python.org/downloads/ then double-click this file again."
  read -r -p "Press Enter to close."
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "First start: setting things up (about a minute)..."
  python3 -m venv .venv || { echo "Couldn't set up. See the README."; read -r -p "Press Enter to close."; exit 1; }
fi

.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt || {
  echo "Couldn't install what the app needs. Check your internet connection and try again."
  read -r -p "Press Enter to close."
  exit 1
}

.venv/bin/python -m autosubresume
