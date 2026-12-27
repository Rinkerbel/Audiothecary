"""The entry of the app in the menu of a Linux desktop.

On Wayland, a window cannot bring its own icon. The taskbar takes that of the entry with the same name as the app, so without
one, it shows nothing. The app is one file that nobody installs, so it writes the entry itself.
"""

import os
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtGui import QGuiApplication, QIcon

from converter.audio.engine import ROOT

ID = "audiothecary"
FILE = f"applications/{ID}.desktop"
OURS = "X-Audiothecary-Wrote-This=true"


def _text(value):
    """As the entry wants it, where a backslash begins something special."""
    return str(value).replace("\\", "\\\\")


def _argument(value):
    """One part of a command. It is read twice: as text, and then like in a shell."""
    for sign in '\\"`$':
        value = value.replace(sign, "\\" + sign)
    return _text('"' + value.replace("%", "%%") + '"')


def command():
    """How this app was started."""
    program = os.path.abspath(sys.executable)
    return [program] if hasattr(sys, "_MEIPASS") else [program, str(ROOT / "app.py")]


def entry(command, icon):
    return "\n".join([
        "[Desktop Entry]", "Type=Application", "Name=Audiothecary", "Comment=Prepares audiobooks for any player",
        f"Exec={' '.join(map(_argument, command))} %F",
        f"TryExec={_text(command[0])}",         # the entry is hidden when the app is deleted
        f"Icon={_text(icon)}", "Terminal=false", "Categories=AudioVideo;Audio;", f"StartupWMClass={ID}", OURS, ""])


def write(folder, command, picture):
    """Into the folder for the data of all apps, only if something is different. One that the user made stays as it is."""
    path, icon = Path(folder) / FILE, Path(folder) / f"icons/hicolor/256x256/apps/{ID}.png"
    before = path.read_text(encoding="utf-8") if path.exists() else None
    if before is not None and OURS not in before:
        return
    if not icon.exists():
        icon.parent.mkdir(parents=True, exist_ok=True)
        if not picture.save(str(icon), "PNG"):
            raise OSError(f"{icon} could not be written")
    if (text := entry(command, icon)) != before:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def add(icon):
    """icon is the path of the picture of the app. The entry has to be there before the first window. Gives what did not work,
    or an empty text."""
    flatpak = os.environ.get("FLATPAK_ID")      # which gives the entry its own name
    QGuiApplication.setDesktopFileName(flatpak or ID)
    if flatpak or not QGuiApplication.platformName().startswith("wayland"):
        return ""
    home = QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)
    places = map(Path, QStandardPaths.standardLocations(QStandardPaths.GenericDataLocation))
    if any((place / FILE).exists() for place in places if place != Path(home)):
        return ""           # a package brought one
    try:
        write(home, command(), QIcon(str(icon)).pixmap(256, 256))
    except (OSError, UnicodeError) as error:
        return f"The entry for the menu of the desktop could not be written, so the taskbar may show no icon: {error}"
    return ""
