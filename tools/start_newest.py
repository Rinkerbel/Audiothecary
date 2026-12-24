"""Starts the newest version from GitHub without a build. "Start newest version.bat" calls this.

The code is in a folder of its own, .newest, so the folder that is worked in does not matter and does not change.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from converter.books import data_folder  # noqa: E402

FOLDER, WHERE = ".newest", "data-folder.txt"        # both are not in git
BACKUP = "backup before newest"
WORTH_IT = "settings.ini", "edits.json", "book-list.json", "joined.json", "converted.json", "library.db"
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


def data_of(root):
    """The folder with the list, the edits and the settings: the one in the small file, or next to the app."""
    try:
        place = (root / WHERE).read_text(encoding="utf-8-sig").strip().strip('"')
    except FileNotFoundError:
        place = ""
    if place and not Path(place).is_dir():
        raise Problem(f"The data folder in {WHERE} is not there: {place}")
    return Path(place) if place else data_folder.beside(root)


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


def back_up(data):
    """Once, before the first start with a data folder that another version of the app made."""
    target = data / BACKUP
    files = [data / name for name in WORTH_IT if (data / name).is_file()]
    if target.exists() or not files:
        return
    unfinished = data / (BACKUP + ".tmp")
    unfinished.mkdir(exist_ok=True)
    for file in files:
        shutil.copy2(file, unfinished)
    os.rename(unfinished, target)


def prepare(root):
    """Everything before the start: the folder of the code, and what the app is told."""
    data = data_of(root)
    running = data_folder.in_use(data)
    remarks = [update(root, running), about_ffmpeg(root)]
    if not running:
        back_up(data)
    new = root / FOLDER
    return new, {"VOICE_CONVERTER_DATA": str(data), "VOICE_CONVERTER_BIN": str(root / "bin"),
                 "VOICE_CONVERTER_NEWEST": git("rev-parse", "--short=7", "HEAD", root=new).strip(),
                 "VOICE_CONVERTER_NOTE": " ".join(filter(None, remarks))}


def main():
    try:
        new, told = prepare(ROOT)
    except (Problem, OSError) as error:
        print(f"\nThe newest version could not be started.\n{error}")
        return 1
    if told["VOICE_CONVERTER_NOTE"]:
        print(told["VOICE_CONVERTER_NOTE"])
    python = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen([str(python if python.exists() else sys.executable), str(new / "app.py"), *sys.argv[1:]],
                     env={**os.environ, **told}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
    return 0


if __name__ == "__main__":
    sys.exit(main())
