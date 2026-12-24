"""Decides where the app keeps its files: the settings, the edits, the log, the sources and so on."""

import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

NAME = ("Voice Audiobook Converter data" if sys.platform == "win32"
        else "voice-audiobook-converter-data")
# What older versions put next to the app, without a folder.
LOOSE = re.compile(r"settings\.ini|settings-old\.ini|edits\.json|converted\.json|converter\.log(\.1)?|"
                   r"cover-[0-9a-f]{24}|lookup-cache|check-window|sources")


def _loose(app_folder, packed):
    for path in sorted(Path(app_folder).iterdir()):
        # In the source code, the folder "sources" belongs to the code.
        if LOOSE.fullmatch(path.name) and (path.name != "sources"
                                           or packed and any(path.glob("*.py"))):
            yield path


def _move(path, folder):
    """Move a file or folder, and say what happened."""
    target = folder / path.name
    if target.exists():
        return f"Left {path} alone, because there is one in {folder.name} already"
    try:
        os.rename(path, target)
    except OSError as error:
        if not path.is_file():
            return f"{path} could not be moved to {folder.name}: {error}"
        # Such as a file that is open in an older version of the app.
        copy = target.with_name(target.name + ".tmp")
        try:
            shutil.copyfile(path, copy)
            os.replace(copy, target)
        except OSError:
            copy.unlink(missing_ok=True)
            return f"{path} could not be moved to {folder.name}: {error}"
        return f"Copied {path} to {folder.name}, because it could not be moved: {error}"
    return f"Moved {path.name} to {folder}"


def find(app_folder, other, packed=hasattr(sys, "_MEIPASS")):
    """The folder for everything, and lines for the log.

    It is next to the app. Where the app may not write there, it is other, which is in the settings
    of the user. What older versions left next to the app moves into it. That happens one by one, so
    a start that was interrupted does no harm.
    """
    app_folder, other = Path(app_folder), Path(other)
    folder = app_folder / NAME
    try:
        folder.mkdir(exist_ok=True)
        tempfile.TemporaryFile(dir=folder).close()
        if (folder / "settings.ini").exists():
            with open(folder / "settings.ini", "r+b"):
                pass
    except OSError as error:
        said = [f"Nothing can be saved next to the app, so its files are in {other}. {error}"]
        try:
            other.mkdir(parents=True, exist_ok=True)
            if packed and not (other / "sources").exists():
                for place in (folder / "sources", app_folder / "sources"):
                    if any(place.glob("*.py")):
                        shutil.copytree(place, other / "sources")
                        said.append(f"Copied the sources from {place}")
                        break
        except OSError as problem:
            said.append(f"The sources could not be copied: {problem}")
        return other, said
    return folder, [_move(path, folder) for path in _loose(app_folder, packed)]
