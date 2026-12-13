#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python=python3
if ! command -v python3 >/dev/null; then python=python; fi
"$python" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else "Python 3.12+ required.")'
exec "$python" -m ml_brain.scripts.jev_smoke "$@"
