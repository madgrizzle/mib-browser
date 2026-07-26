#!/usr/bin/env bash
# Build a local wheelhouse for fully offline installs (no PyPI at install time).
# Run this on a machine that CAN reach the internet, then copy the project
# (including offline_wheels/) to the disconnected host.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
WHEELHOUSE="${ROOT}/offline_wheels"
mkdir -p "$WHEELHOUSE"

echo "Downloading wheels into ${WHEELHOUSE} …"
python3 -m pip download \
  -r requirements.txt \
  -d "$WHEELHOUSE"

echo
echo "Done. On the offline host, install with:"
echo "  pip install --no-index --find-links=offline_wheels -r requirements.txt"
echo "Then run: python -m mib_browser"
