#!/bin/sh
# Opens a menu to start any version of Audiothecary from the code, with real, dev or temp data.
# The first time, it also downloads what the app needs into the .venv folder.
# Some file managers open a script in a text editor. For those, the menu can make a shortcut to double-click.
script=$(readlink -f "$0")
here=$(dirname "$script")
python="$here/.venv/bin/python"

# Some file managers hand over the file that was double-clicked, which is not a book.
case ${1-} in *.desktop) shift ;; esac

# A double-click gives no terminal, so this opens one.
if [ ! -t 0 ]; then
    case ${XDG_CURRENT_DESKTOP-} in *COSMIC*) first=cosmic-term ;; *) first=gnome-terminal ;; esac
    for terminal in $first cosmic-term gnome-terminal konsole ptyxis kitty alacritty xterm; do
        command -v "$terminal" >/dev/null || continue
        case $terminal in gnome-terminal | ptyxis | kitty) option=-- ;; *) option=-e ;; esac
        exec "$terminal" "$option" "$script" "$@"
    done
    echo "No terminal was found. Run this file in one." >&2
    exit 1
fi

failed() {
    printf '\n%s\nPress Enter to close. ' "$1"
    read -r _
    exit 1
}

# This also finds a .venv that stopped working because the system got a newer Python.
if ! "$python" -c "import PySide6.QtCore, mutagen" 2>/dev/null; then
    echo "Downloading what the app needs. This can take a few minutes."
    python3 -m venv --clear "$here/.venv" || failed "On Mint, Debian and Ubuntu, first run: sudo apt install python3-venv"
    "$python" -m pip install --disable-pip-version-check --progress-bar on -r "$here/requirements.txt" ||
        failed "The download did not work."
fi
"$python" "$here/tools/start_menu.py" "$@" || failed "The message above says why."
