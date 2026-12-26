#!/bin/sh
# Starts the converter. The first time, this also downloads what it needs into the .venv folder.
# To use another data folder than the one next to the app: AUDIOTHECARY_DATA=/some/folder "./Start on Linux.sh"
set -e
here=$(dirname "$(readlink -f "$0")")
if [ ! -e "$here/.venv/ready-2" ]; then
    echo "Setting up for the first time. This is only needed once."
    echo "Step 1 of 2: making the .venv folder. Nothing is downloaded yet."
    python3 -m venv "$here/.venv" || {
        echo "On Debian and Ubuntu, first run: sudo apt install python3-venv"
        exit 1
    }
    echo "Step 2 of 2: downloading PySide6 (the window) and mutagen (tags) from pypi.org"
    "$here/.venv/bin/python" -m pip install --disable-pip-version-check --progress-bar on \
        -r "$here/requirements.txt"
    touch "$here/.venv/ready-2"
fi
exec "$here/.venv/bin/python" "$here/app.py" "$@"
