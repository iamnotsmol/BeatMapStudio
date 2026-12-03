#!/usr/bin/env bash
# Build a one-folder app on Linux/macOS (unsigned).  Usage: bash packaging/build_unix.sh
set -euo pipefail
python3 -m venv .venv
. .venv/bin/activate
pip install --upgrade pip
pip install -r requirements-dev.txt
python -m pytest -q
pyinstaller packaging/BeatMapStudio.spec --noconfirm --distpath dist --workpath build
echo "Built dist/BeatMapStudio/"
