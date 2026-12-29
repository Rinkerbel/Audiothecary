"""Decides where the app keeps its files: the settings, the edits, the log, the sources and so on."""

import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

from converter import FRESH, told

NAME = "Audiothecary data" if sys.platform == "win32" else "audiothecary-data"
# From before the app was called Audiothecary.
OLD_NAME = "Voice Audiobook Converter data" if sys.platform == "win32" else "voice-audiobook-converter-data"
INSTALLED = "installed"         # a file that the installer and the packages put next to the app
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


def beside(app_folder):
    """The data folder next to the app. One with the old name stays as it is, so older versions still find it too."""
    folder, old = Path(app_folder) / NAME, Path(app_folder) / OLD_NAME
    return old if old.is_dir() and not folder.exists() else folder


def is_new(settings):
    """Whether the app starts for the first time, by its file with settings. Not with a folder that a script chose."""
    return (not told("DATA") or FRESH) and not Path(settings).exists()


def of_user():
    """The folder for an app that is installed: in .config on Linux, and in AppData on Windows. There it is in Local, because
    Roaming can be copied over a network at every login, and the models for listening are large."""
    from PySide6.QtCore import QStandardPaths
    place = QStandardPaths.writableLocation(QStandardPaths.GenericConfigLocation)
    return Path(place) / ("Audiothecary" if sys.platform == "win32" else "audiothecary")


def _filled(folder):
    return folder.is_dir() and any(folder.iterdir())


def _free(folder):
    """Whether no app uses this folder. One that does would go on writing where it was."""
    from PySide6.QtCore import QLockFile
    if in_use(folder):
        return False
    lock = QLockFile(str(folder / "app.lock"))
    lock.setStaleLockTime(0)
    if lock.tryLock(100):
        lock.unlock()
        return True
    return lock.error() != QLockFile.LockFailedError


def _with_old(folder, before):
    """(folder, lines for the log), after everything from the folder of before is in it. before is the settings file of
    versions up to 1.7, in a folder with the first name of the app. If it cannot be moved now, that folder is used once more.
    """
    old, said = before.parent, []
    if not _filled(folder) and _filled(old):
        if not _free(old):
            return old, [f"Left your data in {old} for now, because the app is open there"]
        try:
            folder.parent.mkdir(parents=True, exist_ok=True)
            if folder.is_dir():
                folder.rmdir()          # it is empty, and Windows would not replace it
            os.rename(old, folder)
            said.append(f"Moved your data from {old} to {folder}")
        except OSError as error:
            # Such as from another drive. It only gets its name when it is complete.
            copy = folder.with_name(folder.name + ".new")
            shutil.rmtree(copy, ignore_errors=True)
            try:
                shutil.copytree(old, copy)
                os.rename(copy, folder)
            except OSError as problem:
                shutil.rmtree(copy, ignore_errors=True)
                return old, [f"Left your data in {old}, because it could not be moved to {folder}: {problem}"]
            said.append(f"Copied your data from {old} to {folder}, because it could not be moved: {error}")
    # By itself, because the last start can have ended between the two. If it fails, the app must not go on: it would write
    # new settings, and never look at these again.
    if (folder / before.name).is_file() and not (folder / "settings.ini").exists():
        os.rename(folder / before.name, folder / "settings.ini")
    return folder, said


def find(app_folder, other, before, packed=hasattr(sys, "_MEIPASS")):
    """The folder for everything, and lines for the log.

    It is next to the app. If the app is installed or may not write there, it is other, which is among the settings of the
    user. An installed app also uses one next to it that is there already. See _with_old for before.

    What older versions left next to the app moves into it. That happens one by one, so a start that was interrupted does
    no harm.
    """
    app_folder, other = Path(app_folder), Path(other)
    folder = beside(app_folder)
    if (app_folder / INSTALLED).is_file() and not folder.is_dir():
        other, said = _with_old(other, before)
        other.mkdir(parents=True, exist_ok=True)        # the log and the lock need it at once
        return other, said
    try:
        folder.mkdir(exist_ok=True)
        tempfile.TemporaryFile(dir=folder).close()
        if (folder / "settings.ini").exists():
            with open(folder / "settings.ini", "r+b"):
                pass
    except OSError as error:
        other, moved = _with_old(other, before)
        said = [f"Nothing can be saved next to the app, so its files are in {other}. {error}", *moved]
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


def chosen():
    """The folder that the environment names, which is made if only itself is missing, or None."""
    if not (place := told("DATA")):
        return None
    folder = Path(place).resolve()
    folder.mkdir(exist_ok=True)
    tempfile.TemporaryFile(dir=folder).close()
    return folder


def in_use(folder):
    """Whether an app has its log in this folder open. That also finds versions that do not know take()."""
    log = Path(folder) / "converter.log"
    if sys.platform != "win32" or not log.is_file():
        return False
    import ctypes
    from ctypes import wintypes
    system = ctypes.WinDLL("kernel32", use_last_error=True)
    system.CreateFileW.restype = wintypes.HANDLE
    system.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                   wintypes.DWORD, wintypes.HANDLE]
    system.CloseHandle.argtypes = [wintypes.HANDLE]
    for _ in range(4):          # a virus scanner can have it open for a moment
        # To read it, while nobody else has it open.
        handle = system.CreateFileW(str(log), 0x80000000, 0, None, 3, 0, None)
        if handle != wintypes.HANDLE(-1).value:
            system.CloseHandle(handle)
            return False
        if ctypes.get_last_error() != 32:       # not that another program has it open
            return False
        time.sleep(0.15)
    return True


_lock = None


def take(folder):
    """Keep the folder for this app until it ends. False if another one has it, because both would write their own
    list and edits into the same files."""
    global _lock
    from PySide6.QtCore import QLockFile
    if in_use(folder):
        return False
    lock = QLockFile(str(Path(folder) / "app.lock"))
    lock.setStaleLockTime(0)        # only one of an app that is gone does not count
    if not lock.tryLock(100) and lock.error() == QLockFile.LockFailedError:
        return False
    _lock = lock
    return True
