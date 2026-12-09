#!/usr/bin/env sh
# Phase 2 on macOS / Linux. First run creates .venv and installs requirements.txt.
cd "$(dirname "$0")" || exit 1
PORT="${1:-8520}"
if [ ! -x .venv/bin/python ]; then
  echo "First run: creating .venv and installing pm4py and pandas. This takes a few minutes."
  python3 -m venv .venv || { echo "Install Python 3.10 or newer and try again."; exit 1; }
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt || exit 1
fi
echo "Open http://localhost:$PORT"
exec .venv/bin/python server.py "$PORT"
