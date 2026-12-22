#!/bin/sh
# Starts the converter. The first time, this also downloads what it needs into the .venv folder.
set -e
here=$(dirname "$(readlink -f "$0")")
if [ ! -e "$here/.venv/ready" ]; then
    echo "Setting up for the first time. This can take a few minutes..."
    python3 -m venv "$here/.venv" || {
        echo "On Debian and Ubuntu, first run: sudo apt install python3-venv"
        exit 1
    }
    "$here/.venv/bin/python" -m pip install -q -r "$here/requirements.txt"
    touch "$here/.venv/ready"
fi
exec "$here/.venv/bin/python" "$here/app.py" "$@"
