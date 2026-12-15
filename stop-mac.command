#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
exec "${MULTIVIEW_PYTHON:-$PWD/.venv/bin/python}" backend/control.py stop
