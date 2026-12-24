#!/bin/bash
# Starts Meshwright on macOS and Linux:  ./start.sh  or  ./start.sh model.glb
HERE=$(cd "$(dirname "$(readlink "$0" || echo "$0")")" && pwd) || exit 1
PY=$HERE/.venv/bin/python
if ! "$PY" -c "pass" 2>/dev/null; then
    echo "Meshwright is not installed here yet, or its folder was moved. Run this first:" >&2
    echo "    $HERE/install.sh" >&2
    exit 1
fi
exec "$PY" "$HERE/packaging/launcher.py" "$@"
