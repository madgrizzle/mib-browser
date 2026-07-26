#!/usr/bin/env bash
# Launch the console MIB browser.
set -euo pipefail
cd "$(dirname "$0")"
exec python3 -m mib_browser "$@"
