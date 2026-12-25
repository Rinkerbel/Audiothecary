"""Starts the newest version from GitHub without a build. "Start newest version.bat" calls this.

The code is in a folder of its own, .newest, so the folder that is worked in does not matter and does not change.

With --fresh, which "Start fresh.bat" uses, the app is as if it was just installed: its data is in .fresh, and the usual data
folder is not needed and not changed.
"""

import os
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from converter.books import data_folder  # noqa: E402

FOLDER, WHERE = ".newest", "data-folder.txt"        # both are not in git
BACKUP = "backup before newest"
WORTH_IT = "settings.ini", "edits.json", "book-list.json", "joined.json", "converted.json", "library.db"
FRESH, MARKER = ".fresh", "made by Start fresh.txt"          # only a folder with this file is ever emptied
MARK = "This folder is only for trying the app as if it was new. Start fresh.bat can delete everything in it.\n"
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


class Problem(Exception):
    """Why nothing can be started."""


def git(*args, root=ROOT, limit=60):
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, encoding="utf-8", errors="replace",
                              timeout=limit, stdin=subprocess.DEVNULL,
                              env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}, **QUIET)
    except FileNotFoundError:
        raise Problem("Git was not found.") from None
    except subprocess.TimeoutExpired:
        raise OSError("it took too long") from None
    if done.returncode:
        raise OSError((done.stderr.strip().splitlines() or ["git failed"])[-1])
    return done.stdout


def named(root):
    """The data folder in the small file, or None. It can be missing."""
    try:
        place = (root / WHERE).read_text(encoding="utf-8-sig").strip().strip('"')
    except FileNotFoundError:
        place = ""
    return Path(place) if place else None


def data_of(root):
    """The folder with the list, the edits and the settings: the one in the small file, or next to the app."""
    place = named(root)
    if place and not place.is_dir():
        raise Problem(f"The folder with your list, edits and settings is not there: {place}\n"
                      "If you moved or renamed it, put it back, or write its new place into "
                      f"{root / WHERE}.\nTo try the app without it, as if it was new, use \"Start fresh.bat\".")
    return place or data_folder.beside(root)


# ---------------------------------------------------------------- a fresh start

def own_folder(root):
    """The folder for fresh starts, if it is there. Never another one that somebody put in its place."""
    folder = root / FRESH
    if not os.path.lexists(folder):
        return None
    usual = (named(root) or data_folder.beside(root)).resolve()
    real = folder.resolve()
    if folder.is_symlink() or folder.is_junction() or real != root.resolve() / FRESH or not folder.is_dir():
        raise Problem(f"{folder} is a link or a file, so it is not used and not changed.")
    if usual == real or real in usual.parents or usual in real.parents:
        raise Problem(f"Your usual data folder is in {folder} or around it, so nothing is changed there.")
    marker = folder / MARKER
    if any(folder.iterdir()) and not (marker.is_file() and not marker.is_symlink()
                                      and marker.read_text(encoding="utf-8", errors="replace") == MARK):
        raise Problem(f"{folder} was not made by a fresh start, so it is not used and not changed.")
    return folder


def empty(folder):
    """Deletes what a fresh start left. The marker goes last, so this can go on if something could not be deleted."""
    for path in folder.iterdir():
        if path.name == MARKER:
            continue
        if path.is_dir() and not path.is_symlink() and not path.is_junction():
            shutil.rmtree(path)
        elif path.is_junction():
            path.rmdir()            # only the link
        else:
            path.unlink()


def size_of(folder):
    """Such as "1.5 GB"."""
    total = sum(os.lstat(os.path.join(place, name)).st_size for place, _, names in os.walk(folder) for name in names)
    return f"{total / 1e9:.1f} GB" if total >= 1e9 else f"{max(1, round(total / 1e6))} MB"


def wants_empty(size):
    print(f"\nThere is something from the last fresh start ({size}, with any speech models that you downloaded there).")
    try:
        answer = input("Go on with the last fresh start, or begin empty again?\n"
                       "Press Enter to go on, or type E and press Enter to delete it and begin empty: ")
    except EOFError:
        return False
    return answer.strip().casefold() in ("e", "empty")


def fresh_data(root):
    """The data folder of a fresh start, after the question whether it should be empty."""
    folder = own_folder(root)
    data = root / FRESH / data_folder.NAME
    if folder and data_folder.in_use(data):
        raise Problem("The fresh start is open already. Close it first.")
    if folder and data.is_dir() and any(data.iterdir()) and wants_empty(size_of(folder)):
        try:
            empty(folder)
        except OSError as error:
            raise Problem(f"Not everything from the last fresh start could be deleted: {error}") from None
    (root / FRESH).mkdir(exist_ok=True)
    (root / FRESH / MARKER).write_text(MARK, encoding="utf-8", newline="\n")
    data.mkdir(exist_ok=True)
    return data


# ---------------------------------------------------------------- the code


def install(root, wanted):
    """What the app needs, if that is not the same as the last time."""
    stamp = Path(sys.prefix) / "newest-requirements.txt"
    if stamp.exists() and stamp.read_text(encoding="utf-8") == wanted:
        return
    print("Installing what this version needs...")
    unfinished = stamp.with_suffix(".tmp")
    unfinished.write_text(wanted, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r",
                    str(unfinished)], check=True)
    os.replace(unfinished, stamp)


def update(root, running=False):
    """Bring the folder to the newest version. Gives a remark if that did not work, but an older one is there."""
    new = root / FOLDER
    there = (new / ".git").exists()
    if there and running:       # it may still read its files
        return ""
    print("Getting the newest version...")
    why = ""
    try:
        git("fetch", "--quiet", "origin", "+refs/heads/main:refs/remotes/origin/main", root=root, limit=20)
    except OSError as error:
        why = f"GitHub could not be reached ({error})"
    try:
        install(root, git("show", "origin/main:requirements.txt", root=root))
        if there:
            git("checkout", "--quiet", "--force", "--detach", "origin/main", root=new)
        else:
            git("worktree", "prune", root=root)
            git("worktree", "add", "--quiet", "--detach", str(new), "origin/main", root=root)
    except (OSError, subprocess.CalledProcessError) as error:
        if not there:
            raise Problem(f"The newest version could not be put into {new}: {error}") from None
        why = f"The update did not work ({error})"
    return f"{why}, so this is the version of {git('log', '-1', '--format=%cd', '--date=format:%d %B, %H:%M', root=new).strip()}." if why else ""


def about_ffmpeg(root):
    """A remark if the ffmpeg in bin lacks something that this version builds into it."""
    ffmpeg = root / "bin" / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    if not ffmpeg.is_file():
        raise Problem(f"The app's own ffmpeg is missing. It should be in {ffmpeg.parent}, see BUILDING.md.")
    script = (root / FOLDER / "ffmpeg" / "build.sh").read_text(encoding="utf-8")
    said = subprocess.run([str(ffmpeg), "-buildconf"], capture_output=True, encoding="utf-8", errors="replace",
                          **QUIET).stdout

    def parts(text):
        return {(kind, name) for kind, names in re.findall(r"--enable-(\w+)='?([\w,]+)", text)
                for name in names.split(",")}
    lacking = sorted(name for _, name in parts(script) - parts(said))
    return (f"The ffmpeg in bin is older than this version needs (without {', '.join(lacking)}), so some things will not "
            "work.") if lacking else ""


def _copy_database(file, copy):
    """Without the empty space in it, which can be most of it."""
    copy.unlink(missing_ok=True)            # of a start that was interrupted
    try:
        with closing(sqlite3.connect(file)) as base:
            base.execute("vacuum into ?", (str(copy),))
    except sqlite3.Error:
        copy.unlink(missing_ok=True)
        shutil.copy2(file, copy)


def back_up(data):
    """Once, before the first start with a data folder that another version of the app made."""
    target = data / BACKUP
    files = [data / name for name in WORTH_IT if (data / name).is_file()]
    if target.exists() or not files:
        return
    unfinished = data / (BACKUP + ".tmp")
    unfinished.mkdir(exist_ok=True)
    for file in files:
        if file.suffix == ".db":
            _copy_database(file, unfinished / file.name)
        else:
            shutil.copy2(file, unfinished)
    os.rename(unfinished, target)


def is_running(root):
    """Whether one of the two apps that use the code is open, the usual one or a fresh start."""
    return any(map(data_folder.in_use, (named(root) or data_folder.beside(root), root / FRESH / data_folder.NAME)))


def prepare(root, fresh=False):
    """Everything before the start: the folder of the code, and what the app is told."""
    data = fresh_data(root) if fresh else data_of(root)
    remarks = [update(root, is_running(root)), about_ffmpeg(root)]
    if not fresh and not data_folder.in_use(data):
        back_up(data)
    new = root / FOLDER
    return new, {"AUDIOTHECARY_DATA": str(data), "AUDIOTHECARY_BIN": str(root / "bin"),
                 "AUDIOTHECARY_NEWEST": git("rev-parse", "--short=7", "HEAD", root=new).strip(),
                 "AUDIOTHECARY_FRESH": "1" if fresh else "",
                 "AUDIOTHECARY_NOTE": " ".join(filter(None, remarks))}


def main():
    fresh, given = "--fresh" in sys.argv[1:], [one for one in sys.argv[1:] if one != "--fresh"]
    try:
        new, told = prepare(ROOT, fresh)
    except (Problem, OSError) as error:
        print(f"\nThe newest version could not be started.\n{error}")
        return 1
    if told["AUDIOTHECARY_NOTE"]:
        print(told["AUDIOTHECARY_NOTE"])
    python = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen([str(python if python.exists() else sys.executable), str(new / "app.py"), *given],
                     env={**os.environ, **told}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
    return 0


if __name__ == "__main__":
    sys.exit(main())
