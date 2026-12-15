#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:$PATH"
# Prevent idle sleep only while serving. Closing the lid can still suspend the Mac.
exec /usr/bin/caffeinate -i "${MULTIVIEW_PYTHON:-$PWD/.venv/bin/python}" backend/server.py
