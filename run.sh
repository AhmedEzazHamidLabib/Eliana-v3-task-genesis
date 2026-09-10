#!/usr/bin/env bash
# One-command launcher for macOS / Linux. All the logic lives in run.py; this
# only finds a Python to start it with (run.py then builds the venv on the
# Python it prefers). Usage: ./run.sh [ui|cli|voice|clm|test|doctor] [--debug] [--open]
set -euo pipefail
cd "$(dirname "$0")"
for py in python3.13 python3.12 python3.11 python3 python; do
  if command -v "$py" >/dev/null 2>&1; then
    exec "$py" run.py "$@"
  fi
done
echo "run.sh: no python found on PATH. Install Python 3.11+ from https://www.python.org/downloads/ and retry." >&2
exit 1
