# SPDX-License-Identifier: GPL-3.0-or-later
"""The menu of "Start Audiothecary.bat" and "Start Audiothecary.sh", which starts the app from the code without a build. First
it asks for the version, and then for the data. One key is enough for every choice. The version is the newest one, a branch
that is not in it yet, a tag, a pull request, also that of somebody else, or a branch of the folder that is worked in.

Real data is the usual list and settings, in the folder that data-folder.txt names. Without that file, it is the data folder
next to app.py if there is one, or else that of the installed app. Dev data is kept between starts, and all versions share
it. Temp data can be wiped at every start, and each version has its own. Both begin empty.

The code goes into folders of its own, .newest and .branches, so the folder that is worked in does not change. Only a local
branch that is checked out runs from where it is, with the changes that are not committed yet. All data uses the speech
models of the real data, through a link to their folder.
"""

import json
import os
import re
import select
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import cache
from pathlib import Path
from urllib.parse import quote, unquote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from converter.books import data_folder  # noqa: E402

# None of these are in git.
WHERE = "data-folder.txt"
NEWEST, BRANCHES = ".newest", ".branches"
# In .branches, which has everything but the newest version. They have a space, which no branch can have in its name.
DEV, TEMP, NEWEST_TEMP = "development data", "temporary data", "temporary data of the newest version"
LAST = "{} was last used by.txt"
REAL = "real data"
SHORTCUT = "Audiothecary (dev)"
SCRIPT = "Start Audiothecary.bat" if sys.platform == "win32" else "Start Audiothecary.sh"
OWN = WHERE, NEWEST, BRANCHES, f"{SHORTCUT}.*", ".venv", "bin"
MARKER = "made by the start menu.txt"       # only a folder with this file is ever deleted with D
MARK = "This folder is only for trying a branch of the app. The start menu can delete everything in it.\n"

MODELS = "speech"           # the folder with them in a data folder
BACKUP = "backup before "
# Not in a back-up: the log, and what belongs to an app that is open.
LEFT_OUT = "app.lock", "converter.log", "converter.log.1"
REMOTE = "refs/remotes/origin/"
TAGS, PULLS = "refs/start-menu/tags/", "refs/start-menu/pulls/"         # not among those of the folder that is worked in
# What a version begins with. Without one of these, it is a branch on GitHub, or the newest version if it is empty.
TAG, PULL, LOCAL = "tag ", "pull request ", "local "
FOLDER = LOCAL + "folder"               # the only version if the code did not come with git
WHEN = "format-local:%Y-%m-%d %H:%M"
MENU_ENTRY = "X-Audiothecary-Start-Menu=true"
APP_ENTRY = "X-Audiothecary-Wrote-This=true"        # like in converter/window/desktop_entry.py
PAGE = 9                    # so that one key is enough
NAME = 28                   # the least width of the first column, so that the others are at the same place in all lists
# Colors of the terminal.
TITLE, KEYS, GOOD, CAREFUL, BAD = "1", "1;33", "32", "33", "31"
HEADS, NAMES, COMMITS, DATES, OTHERS, TEXTS = "90", "1;36", "38;5;141", "94", "38;5;173", "38;5;247"
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


class Problem(Exception):
    """Why nothing can be started."""


# ---------------------------------------------------------------- the screens

def key():
    """The next key, without Enter."""
    if sys.platform == "win32" and sys.stdin.isatty():
        import msvcrt
        pressed = msvcrt.getwch()
        if pressed in "\0\xe0":         # such as an arrow, which gives two
            msvcrt.getwch()
            return " "
    elif sys.stdin.isatty():
        pressed = linux_key()
    else:
        while (pressed := sys.stdin.read(1)) in ("\r", "\n"):
            pass
    if pressed == "\x03":        # Ctrl+C
        raise KeyboardInterrupt
    if not pressed:
        raise Problem("Nothing was chosen.")
    return pressed.casefold()


def linux_key():
    import termios
    import tty
    screen = sys.stdin.fileno()
    before = termios.tcgetattr(screen)
    try:
        tty.setcbreak(screen, termios.TCSADRAIN)        # keys that were typed ahead stay, and Ctrl+C still works
        pressed = os.read(screen, 1)
        if pressed == b"\x1b" or pressed >= b"\x80":     # such as an arrow or an accent, which give several bytes
            while select.select([screen], [], [], 0.05)[0] and os.read(screen, 1):
                pass
            return " "
    finally:
        termios.tcsetattr(screen, termios.TCSADRAIN, before)
    return "" if pressed == b"\x04" else pressed.decode()       # Ctrl+D, the end of the input


def forget_keys():
    """Those that were pressed while something was busy, because they were not meant for the next screen."""
    if sys.platform == "win32" and sys.stdin.isatty():
        import msvcrt
        while msvcrt.kbhit():
            msvcrt.getwch()
    elif sys.stdin.isatty():
        import termios
        termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)


@cache
def has_colors():
    """Whether the window shows colors. A console of Windows has to be told."""
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    if sys.platform != "win32":
        return True
    import ctypes
    from ctypes import wintypes
    windows = ctypes.WinDLL("kernel32")
    windows.GetStdHandle.restype = wintypes.HANDLE
    screen, mode = wintypes.HANDLE(windows.GetStdHandle(-11)), wintypes.DWORD()
    return bool(windows.GetConsoleMode(screen, ctypes.byref(mode)) and windows.SetConsoleMode(screen, mode.value | 4))


def paint(text, color):
    return f"\033[{color}m{text}\033[0m" if text and color and has_colors() else text


def width(text):
    """How many places it takes. Letters such as Japanese ones take two."""
    return sum(0 if unicodedata.combining(letter) else 2 if unicodedata.east_asian_width(letter) in "WF" else 1
               for letter in text)


def shortened(text, places):
    if width(text) <= places:
        return text
    while text and width(text) >= places:
        text = text[:-1]
    return text.rstrip() + "…"


def table(rows):
    """(the line above it, [text]) for rows of (version, {column: text or (text, color)}, description). The description gets a
    line of its own, and a column that is empty in all rows is left out."""
    if not rows:
        return "", []
    cells = [{name: cell if isinstance(cell, tuple) else (cell, "") for name, cell in row[1].items()} for row in rows]
    names = [name for name in cells[0] if any(row[name][0] for row in cells)]
    widths = [max(width(name), *(width(row[name][0]) for row in cells)) for name in names]
    room = shutil.get_terminal_size((120, 30)).columns - 6         # after the number, and one place stays free at the end
    # In a narrow window, the names become shorter first, and then the last columns are left out.
    while (rest := room - sum(widths[1:]) - 2 * len(widths[1:])) < min(widths[0], 16) and len(widths) > 1:
        names.pop()
        widths.pop()
    widths[0] = min(max(widths[0], NAME), rest)

    def line(texts):
        texts = [(shortened(text, places), color, places) for (text, color), places in zip(texts, widths, strict=True)]
        return "  ".join(paint(text, color) + " " * (places - width(text)) for text, color, places in texts).rstrip()
    return line([(name, HEADS) for name in names]), [
        line([row[name] for name in names]) + (f"\n     {paint(shortened(text, room), TEXTS)}" if text else "")
        for row, (_, _, text) in zip(cells, rows, strict=True)]


def clear_screen():
    if sys.stdout.isatty():
        os.system("cls" if sys.platform == "win32" else "clear")
    else:
        print("\n" + "-" * 40)


def choose(title, choices, back="Back", said="", above="", apart=False):
    """The key of one of the choices, which are (key, text), or None for 0. It replaces the screen before. With apart, there is
    an empty line between the choices."""
    clear_screen()
    print(f"\n {paint(title, TITLE)}\n")
    if said:
        print(f" {paint(said, CAREFUL)}\n")
    if above:
        print(f"     {above}")
    letters = False
    for place, (name, text) in enumerate(choices):
        if name.isalpha() and not letters or apart and place and name.isdecimal():
            print()
        letters = letters or name.isalpha()
        print(f"  {paint(name.upper(), KEYS)}  {text}")
    print(f"\n  {paint('0', KEYS)}  {back}\n\n Type a number: ", end="", flush=True)
    while (pressed := key()) != "0":
        if pressed in [name for name, _ in choices]:
            print(pressed.upper())
            return pressed
    print(0)
    return None


def git(*args, root, limit=60):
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


def pick(title, rows, more=(), said=""):
    """The place of one of the rows of a table, the key of one of the (key, text) in more, or None for 0. It can have several
    pages."""
    first = 0
    while True:
        above, texts = table(rows)
        lines = 1 + max((text.count("\n") + 1 for text in texts), default=1)        # with an empty one
        # What is around the list takes up to 12 lines, and all of it has to fit in the window.
        page = max(3, min(PAGE, (shutil.get_terminal_size((120, 40)).lines - 12) // lines))
        first -= first % page           # the window can have another size now
        choices = [(str(number), text) for number, text in enumerate(texts[first:first + page], 1)]
        if first + page < len(texts):
            choices.append(("n", "Next page"))
        pages = f", page {first // page + 1} of {(len(texts) - 1) // page + 1}" if len(texts) > page else ""
        answer = choose(title + pages, [*choices, *more], said=said or ("" if texts else "There are none."), above=above,
                        apart=True)
        said = ""
        if not answer:
            if not first:
                return None
            first = max(0, first - page)
        elif answer == "n":
            first += page
        else:
            return first + int(answer) - 1 if answer.isdecimal() else answer


# ---------------------------------------------------------------- the data folders

def real_data(root):
    try:
        named = (root / WHERE).read_text(encoding="utf-8-sig").strip().strip('"')
    except FileNotFoundError:
        named = ""
    if named:
        if not Path(named).is_dir():
            raise Problem(f"The folder with your real data is not there: {named}\n"
                          f"If you moved or renamed it, put it back, or write its new place into {root / WHERE}.")
        return Path(named)
    if (beside := data_folder.beside(root)).is_dir():       # the app makes it when it is started without this menu
        return beside
    # The same folder as that of the installed app.
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "Audiothecary"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "audiothecary"


def temp_data(root, version):
    return folder_of(root, version) / TEMP if version else root / BRANCHES / NEWEST_TEMP


def in_use(data):
    """Whether an app is open with this data folder. One that still shows the window of the first start has no log yet, only
    its lock, which nobody else can write to on Windows while the app is open."""
    if data_folder.in_use(data):
        return True
    if sys.platform != "win32":         # there, a file that is open can still be written to
        from PySide6.QtCore import QLockFile
        if not (data / "app.lock").exists():
            return False
        lock = QLockFile(str(data / "app.lock"))
        lock.setStaleLockTime(0)        # only one of an app that is gone does not count, like in the app
        return not lock.tryLock(0) and lock.error() == QLockFile.LockFailedError
    try:
        with open(data / "app.lock", "r+b"):
            return False
    except PermissionError:
        return True
    except OSError:         # such as that there is none
        return False


def last_user(root, kind):
    """The version that used the real or the dev data last, or None if that is not known."""
    file = root / BRANCHES / LAST.format(kind)
    return file.read_text(encoding="utf-8").strip() if file.is_file() else None


def is_open(root, version):
    """Whether an app with the code of this version is open, with any data."""
    return in_use(temp_data(root, version)) or any(
        in_use(data) and last_user(root, kind) == version
        for kind, data in ((DEV, root / BRANCHES / DEV), (REAL, real_data(root))))


def is_junction(path):
    """Only Windows has them, and Path.is_junction() is not there before Python 3.12."""
    try:
        return sys.platform == "win32" and os.lstat(path).st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
    except OSError:         # such as that there is nothing
        return False


def share_models(root, data):
    """Makes the folder with the speech models of the real data that of this data folder too. So a model has to be downloaded
    only once, and one that is deleted in the app is gone everywhere."""
    real, link = real_data(root) / MODELS, data / MODELS
    if link.is_symlink() or is_junction(link):
        if link.resolve() == real.resolve() and link.is_dir():
            return
        drop_link(data)         # the real data was somewhere else then
    if link.exists():
        return                  # models of its own, which were downloaded without the link
    real.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        import _winapi
        _winapi.CreateJunction(str(real), str(link))        # a symbolic link needs more rights
    else:
        link.symlink_to(real, target_is_directory=True)


def drop_link(data):
    """Takes the link to the shared speech models out of a data folder, so that what deletes the folder cannot reach them."""
    link = data / MODELS
    if link.is_symlink():
        link.unlink()
    elif is_junction(link):
        link.rmdir()            # only the link


def clear(root, data):
    """Deletes temp data, and never something else that a link or data-folder.txt put in its place."""
    place, real = data.resolve(), real_data(root).resolve()
    if place != root.resolve() / data.relative_to(root) or not data.is_relative_to(root / BRANCHES) \
            or place == real or place in real.parents or real in place.parents:
        raise Problem(f"{data} is a link, or your real data is there, so it is not deleted.")
    drop_link(data)
    if data.exists():
        shutil.rmtree(data)


def copy_file(source, target):
    """A database without the empty space in it, which can be most of it."""
    if Path(source).suffix != ".db":
        shutil.copy2(source, target)
        return
    try:
        with closing(sqlite3.connect(source)) as base:
            base.execute("vacuum into ?", (str(target),))
    except sqlite3.Error:
        Path(target).unlink(missing_ok=True)
        shutil.copy2(source, target)


def back_up(root, version):
    """Before another version gets the real data, because it may save it in a way that the newest version cannot read. Not
    again when the same one had it last: then the one from before that is worth more."""
    real = real_data(root)
    files = [path for path in real.iterdir() if path.is_file() and path.name not in LEFT_OUT]
    target = real / (BACKUP + quote(version, safe=" "))
    if not files or last_user(root, REAL) == version and target.is_dir():
        return
    unfinished = target.with_name(target.name + ".tmp")
    shutil.rmtree(unfinished, ignore_errors=True)
    unfinished.mkdir()
    for file in files:
        copy_file(file, unfinished / file.name)
    if target.exists():
        shutil.rmtree(target)
    os.rename(unfinished, target)
    print(f"A back-up of your list and settings is in {target}")


# ---------------------------------------------------------------- the question about the data

def last_used(data):
    """When the app last saved something in this data folder, or an empty text if it never did."""
    times = [path.stat().st_mtime for path in data.iterdir() if path.is_file()] if data.is_dir() else []
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(max(times))) if times else ""


def data_for(root, version):
    """(REAL, DEV or TEMP, its folder), after the question which one, or None to go back."""
    real, dev, temp, said = real_data(root), root / BRANCHES / DEV, temp_data(root, version), ""
    while True:
        answer = choose(f"{label(version)}: data", [
            ("1", paint("Real data", CAREFUL)), ("2", "Dev data"), ("3", "Temp data"),
            ("4", "Temp data without speech models")], said=said)
        if not answer:
            return None
        kind, data = {"1": (REAL, real), "2": (DEV, dev)}.get(answer, (TEMP, temp))
        if in_use(data):
            said = "The app is open with this data already. Close it first, or choose other data."
            continue
        wipe = kind == TEMP
        if wipe and (when := last_used(temp)):
            chosen = choose(f"{label(version)}: temp data from {when}", [("1", "Keep"), ("2", "Wipe")])
            if not chosen:
                said = ""
                continue
            wipe = chosen == "2"
        break
    clear_screen()
    try:
        if kind == REAL:
            real.mkdir(parents=True, exist_ok=True)
            if version:
                back_up(root, version)
        else:
            if wipe:
                clear(root, data)
            data.mkdir(parents=True, exist_ok=True)
            if answer == "4":
                drop_link(data)
            else:
                share_models(root, data)
    except (OSError, shutil.Error) as error:
        raise Problem(f"The {kind} could not be made ready: {error}") from None
    return kind, data


# ---------------------------------------------------------------- the code

def install(wanted):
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


def update(root, code, ref):
    """Brings a folder to what GitHub had when it was last asked."""
    install(git("show", f"{ref}:requirements.txt", root=root))
    if (code / ".git").exists():
        git("checkout", "--quiet", "--force", "--detach", ref, root=code)
    else:
        # Forced, because git can still know a folder that was deleted by hand.
        git("worktree", "add", "--quiet", "--force", "--detach", str(code), ref, root=root)


def code_of_newest(root, running):
    """(the folder, a remark if it could not be updated)"""
    code, why = root / NEWEST, ""
    there = (code / ".git").exists()
    if there and running:           # it may still read its files
        return code, ""
    print("Getting the newest version...")
    try:
        git("fetch", "--quiet", "origin", f"+refs/heads/main:{REMOTE}main", root=root, limit=20)
    except OSError as error:
        why = f"GitHub could not be reached ({error})"
    try:
        update(root, code, REMOTE + "main")
    except (OSError, subprocess.CalledProcessError) as error:
        if not there:
            raise Problem(f"The newest version could not be put into {code}: {error}") from None
        why = f"The update did not work ({error})"
    if why:
        when = git("log", "-1", "--format=%cd", f"--date={WHEN}", root=code).strip()
        why += f", so this is the version of {when}."
    return code, why


def code_of_other(root, version, running):
    """That of every version but the newest one."""
    if place := place_of(root, version):
        try:
            install((place / "requirements.txt").read_text(encoding="utf-8"))
        except (OSError, subprocess.CalledProcessError) as error:
            raise Problem(f"What {version} needs could not be installed: {error}") from None
        return place
    code = folder_of(root, version) / "code"
    if not running or not (code / ".git").exists():
        print(f"Getting {version}...")
        try:
            update(root, code, ref_of(version))
        except (OSError, subprocess.CalledProcessError) as error:
            raise Problem(f"{label(version)} could not be put into {code}: {error}") from None
    return code


def about_ffmpeg(root, code):
    """A remark if the ffmpeg in bin lacks something that this version builds into it."""
    ffmpeg = root / "bin" / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    if not ffmpeg.is_file():
        raise Problem(f"The app's own ffmpeg is missing. It should be in {ffmpeg.parent}, see CONTRIBUTING.md.")
    script = (code / "ffmpeg" / "build.sh").read_text(encoding="utf-8")
    said = subprocess.run([str(ffmpeg), "-buildconf"], capture_output=True, encoding="utf-8", errors="replace",
                          **QUIET).stdout

    def parts(text):
        return {(kind, name) for kind, names in re.findall(r"--enable-(\w+)='?([\w,]+)", text)
                for name in names.split(",")}
    lacking = sorted(name for _, name in parts(script) - parts(said))
    return (f"The ffmpeg in bin is older than this version needs (without {', '.join(lacking)}), so some things will not "
            "work.") if lacking else ""


# ---------------------------------------------------------------- the lists of versions

def kind_of(version):
    """TAG, PULL, LOCAL, or an empty text for a branch on GitHub."""
    return next((kind for kind in (TAG, PULL, LOCAL) if version.startswith(kind)), "")


def label(version):
    return version[:1].upper() + version[1:] if kind_of(version) else version or "Newest"


def ref_of(version):
    kind = kind_of(version)
    return {TAG: TAGS, PULL: PULLS, LOCAL: "refs/heads/", "": REMOTE}[kind] + version.removeprefix(kind)


def folder_of(root, version):
    return root / BRANCHES / quote(version, safe=" ")   # a name can have a / or a character that Windows does not allow


def is_ours(folder):
    marker = folder / MARKER
    return not folder.is_symlink() and not is_junction(folder) and marker.is_file() and not marker.is_symlink() \
        and marker.read_text(encoding="utf-8", errors="replace") == MARK


def plain(text):
    """Without what could control the terminal, because anybody can choose the title of a pull request."""
    return "".join(letter if letter.isprintable() else " " for letter in text)


def pulls_on_github(root, state="open"):
    """The newest pull requests, as GitHub describes them."""
    try:
        name = re.search(r"github\.com[:/]([^/]+/[^/]+?)(\.git)?/?$", git("remote", "get-url", "origin", root=root).strip())[1]
        address = f"https://api.github.com/repos/{name}/pulls?state={state}&per_page=100"
        with urllib.request.urlopen(address, timeout=8) as answer:
            return json.load(answer)
    except (ValueError, TypeError) as error:
        raise OSError(f"the list could not be read: {error}") from None


def is_foreign(pull):
    """Whether its branch is in a copy of somebody else, which can be deleted already."""
    return (pull["head"]["repo"] or {}).get("full_name") != pull["base"]["repo"]["full_name"]


def commits(root, refs, *more, order="committerdate"):
    """[(name, commit, date and time, description)] of everything below refs, the newest first."""
    said = git("for-each-ref", f"--sort=-{order}", *more,
               f"--format=%(refname)%09%(objectname:short)%09%({order}:{WHEN})%09%(contents:subject)", refs, root=root)
    lines = [line.split("\t", 3) for line in said.splitlines()]
    return [(ref.removeprefix(refs), commit, when, plain(subject)) for ref, commit, when, subject in lines]


def tags(root):
    """The rows of a table, like the three after it."""
    return [(TAG + name, {"Tag": (name, NAMES), "Commit": (commit, COMMITS), "Date": (when, DATES)}, "")
            for name, commit, when, _ in commits(root, TAGS, order="creatordate")]


def branches(root):
    """Without those that are in the newest version already."""
    try:
        # That of somebody else has a branch that is not here, but maybe with the name of one that is.
        known = {pull["head"]["ref"]: pull for pull in pulls_on_github(root) if not is_foreign(pull)}
    except OSError:
        known = {}              # the list works without
    found = []
    for name, commit, when, subject in commits(root, REMOTE, f"--no-merged={REMOTE}main"):
        pull = known.get(name)
        found.append((name, {"Branch": (name, NAMES), "Commit": (commit, COMMITS), "Date": (when, DATES),
                             "Pull request": (str(pull["number"]) if pull else "", OTHERS)},
                      plain(pull["title"]) if pull else subject))
    return found


def pulls(root):
    """All open ones, with who made them, because their code runs here."""
    known = {str(pull["number"]): pull for pull in pulls_on_github(root)}
    # Only the open ones, because GitHub keeps all that there ever were. What is no longer open goes.
    for name, *_ in commits(root, PULLS):
        if name not in known:
            git("update-ref", "-d", PULLS + name, root=root)
    if known:
        git("fetch", "--quiet", "--no-tags", "origin", *(f"+refs/pull/{name}/head:{PULLS}{name}" for name in known), root=root)
    found = []
    for name, commit, when, _ in commits(root, PULLS):
        pull = known[name]
        foreign = is_foreign(pull)
        found.append((PULL + name, {
            "Pull request": (name, NAMES), "Commit": (commit, COMMITS), "Date": (when, DATES),
            "By": (plain((pull["user"] or {}).get("login", "somebody")), CAREFUL if foreign else OTHERS),
            "Branch": ("in their own copy", CAREFUL) if foreign else plain(pull["head"]["ref"])}, plain(pull["title"])))
    return found


def why_no_git(root):
    """Why there are no versions to choose from, or an empty text. A download of the code from GitHub has none."""
    if not (root / ".git").exists():
        return "This folder was not made with git clone, so there are no other versions."
    return "" if shutil.which("git") else "Git was not found, so there are no other versions."


def checked_out(root):
    """{branch: the folder where it is checked out}, for the folder that is worked in and others that belong to it. HEAD stands
    for the first one if it is not on a branch."""
    found, folder = {}, None
    for line in git("worktree", "list", "--porcelain", root=root).splitlines():
        word, _, rest = line.partition(" ")
        if word == "worktree":
            folder = Path(rest)
        elif word == "branch" and folder.is_dir():
            found[rest.removeprefix("refs/heads/")] = folder
        elif word == "detached" and folder.resolve() == root.resolve():
            found["HEAD"] = root
    return found


def place_of(root, version):
    """Where a local branch is checked out, or None."""
    if version == FOLDER and why_no_git(root):
        return root
    return checked_out(root).get(version.removeprefix(LOCAL)) if version.startswith(LOCAL) else None


def changes(folder):
    """How many files there are not committed yet, without what belongs to this menu."""
    return len(git("status", "--porcelain", "--", ".", *(f":(exclude){path}" for path in OWN), root=folder).splitlines())


def distance(root, ref, other):
    """(how many commits only ref has, how many only the other one has)"""
    ahead, behind = git("rev-list", "--left-right", "--count", f"{ref}...{other}", root=root).split()
    return int(ahead), int(behind)


def on_github(root, name, ref, follows, there, closed):
    """How a local branch compares to the one on GitHub, for the table. follows is the one that git compares it to."""
    if not follows.startswith("refs/remotes/") or follows == REMOTE + "main" and name != "main":
        follows = REMOTE + name         # one that was only made from main follows main, but it is not main
        if follows not in there:
            if closed is None:
                return "not there", CAREFUL         # nobody can say whether it ever was
            return ("removed", BAD) if name in closed else ("only on this PC", CAREFUL)
    if follows not in there:
        return "removed", BAD
    ahead, behind = distance(root, ref, follows)
    texts = [f"{behind} behind"] * bool(behind) + [f"{ahead} ahead"] * bool(ahead)
    return (", ".join(texts), CAREFUL) if texts else ("up to date", GOOD)


def to_main(root, name, ref, closed):
    """How a local branch compares to main on GitHub, for the table."""
    if name == "main":
        return ""
    ahead, behind = distance(root, ref, REMOTE + "main")
    pull = (closed or {}).get(name)
    # Main can have the same work as other commits, and then only the pull request knows.
    if not ahead or pull and pull["merged_at"] and pull["head"]["sha"] == git("rev-parse", ref, root=root).strip():
        return "merged", GOOD
    return (f"{behind} behind", CAREFUL) if behind else ("up to date", GOOD)


def local(root):
    """All branches of the folder that is worked in. The one that is checked out there comes first."""
    try:
        closed = {}
        for pull in pulls_on_github(root, "closed"):
            if not is_foreign(pull):
                closed.setdefault(pull["head"]["ref"], pull)        # the newest one with this name
    except OSError:
        closed = None           # the list works without
    places, found = checked_out(root), commits(root, "refs/heads/")
    if "HEAD" in places:
        commit, when, subject = git("log", "-1", "--format=%h%x09%cd%x09%s", f"--date={WHEN}", root=root).strip().split("\t", 2)
        found.insert(0, ("HEAD", commit, when, plain(subject)))
    there = set(git("for-each-ref", "--format=%(refname)", "refs/remotes/", root=root).split())
    follows = dict(line.split("\t") for line in
                   git("for-each-ref", "--format=%(refname)%09%(upstream)", "refs/heads/", root=root).splitlines())

    def row(one):
        name, commit, when, subject = one
        place, ref = places.get(name), "HEAD" if name == "HEAD" else f"refs/heads/{name}"
        here = bool(place) and place.resolve() == root.resolve()
        count = changes(place) if place else 0
        return not here, (LOCAL + name, {
            "Branch": (name, NAMES), "Commit": (commit, COMMITS), "Date": (when, DATES),
            "GitHub": "" if name == "HEAD" else on_github(root, name, ref, follows[ref], there, closed),
            "Changes": (f"{count} file{'s' * (count != 1)}" if count else "", CAREFUL),
            "Main": to_main(root, name, ref, closed) if REMOTE + "main" in there else "",
            "Open in": ("this folder", GOOD) if here else (place.name if place else "", OTHERS)}, subject)
    with ThreadPoolExecutor(8) as several:          # git takes a moment to start, and this asks it a lot
        return [one for _, one in sorted(several.map(row, found), key=lambda one: one[0])]


def left_over(root, kind, names):
    """The folders that D deletes: of all tags, or of what is not among these versions any more."""
    place, keep = root / BRANCHES, set() if kind == TAG else {folder_of(root, name) for name in names}
    return [folder for folder in sorted(place.iterdir()) if kind_of(folder.name) == kind and folder not in keep
            and is_ours(folder)] if place.is_dir() else []


def remove(root, folder):
    """The code of a version and its temp data."""
    version = unquote(folder.name)
    if is_open(root, version):
        raise Problem(f"The app is still open with {version}. Close it first.")
    try:
        clear(root, folder / TEMP)
        if (folder / "code").exists():
            git("worktree", "remove", "--force", str(folder / "code"), root=root)
        for path in folder.iterdir():
            if path.name != MARKER:         # it goes last, so this can go on if something could not be deleted
                shutil.rmtree(path) if path.is_dir() else path.unlink()
        shutil.rmtree(folder)
    except OSError as error:
        raise Problem(f"Not everything in {folder} could be deleted: {error}") from None


def choose_other(root, kind):
    """A version of this kind, or None to go back."""
    title, which, listed = {"": ("Branches", "finished branches", branches), TAG: ("Tags", "all tags", tags),
                            PULL: ("Pull requests", "closed pull requests", pulls),
                            LOCAL: ("Local branches", "branches that are gone", local)}[kind]
    clear_screen()
    said, found = "", []
    print("Looking on GitHub...")
    try:
        if kind != PULL:
            git("fetch", "--quiet", "--prune", "--no-tags", "origin", f"+refs/heads/*:{REMOTE}*", f"+refs/tags/*:{TAGS}*",
                root=root)
    except OSError as error:
        said = f"GitHub could not be reached ({error}), so " + (
            "GitHub and Main are from the last time." if kind == LOCAL else "this is the list from the last time.")
    offline = bool(said) and kind != LOCAL
    try:
        found = listed(root)
    except OSError as error:
        if kind != PULL:
            raise
        said, offline = f"GitHub could not be reached ({error}), so this is the list from the last time.", True
        found = [(PULL + name, {"Pull request": (name, NAMES), "Commit": (commit, COMMITS), "Date": (when, DATES)}, subject)
                 for name, commit, when, subject in commits(root, PULLS)]
    forget_keys()
    while True:
        old = [] if offline else left_over(root, kind, [name for name, *_ in found])
        more = [("d", f"Delete the code and temp data of {which} ({len(old)})")] if old else []
        answer = pick(title, found, more, said)
        said = ""
        if answer is None:
            return None
        if answer != "d":
            return found[answer][0]
        if choose("Delete these?", [("1", paint("Delete", BAD))], said="\n ".join(unquote(folder.name) for folder in old)):
            try:
                for folder in old:
                    remove(root, folder)
                said = "Deleted."
            except Problem as problem:
                said = str(problem)


# ---------------------------------------------------------------- the temp data there is

def size_of(data):
    """Without the shared speech models, which are only linked."""
    total = 0
    for place, folders, names in os.walk(data):
        folders[:] = [name for name in folders if not (Path(place) / name).is_symlink() and not is_junction(Path(place) / name)]
        total += sum(os.lstat(os.path.join(place, name)).st_size for name in names)
    return f"{total / 1e9:.1f} GB" if total >= 1e9 else f"{total / 1e6:.1f} MB"


def all_temp(root):
    """[(version, its temp data)], the newest version first."""
    place = root / BRANCHES
    versions = ["", *(unquote(folder.name) for folder in sorted(place.iterdir()) if is_ours(folder))] if place.is_dir() else []
    return [(version, data) for version in versions if (data := temp_data(root, version)).is_dir()]


def delete_temp(root):
    """Only the temp data. The code of a version stays."""
    said = ""
    while True:
        found = all_temp(root)
        rows = [(version, {"Temp data of": (label(version), NAMES), "Size": (size_of(data), OTHERS),
                           "Last used": (last_used(data) or "not yet", DATES)}, "") for version, data in found]
        answer = pick("Delete temp data", rows, [("d", "Delete all")] if len(found) > 1 else [], said)
        said = ""
        if answer is None:
            return
        gone = range(len(found)) if answer == "d" else [answer]
        if not choose("Delete this temp data?", [("1", paint("Delete", BAD))],
                      said="\n ".join(label(found[one][0]) for one in gone)):
            continue
        clear_screen()
        print("Deleting...")
        problems = []
        for version, data in (found[one] for one in gone):
            try:
                if in_use(data):
                    raise Problem(f"The app is still open with the temp data of {label(version)}. Close it first.")
                clear(root, data)
            except (Problem, OSError) as problem:
                problems.append(str(problem))
        said = "\n ".join(problems) or "Deleted."
        forget_keys()


# ---------------------------------------------------------------- the start

def prepare(root, version=""):
    """(the folder of the code, what the app is told), after the question about the data, or None to go back."""
    running = is_open(root, version)
    if version:
        folder = folder_of(root, version)
        if folder.exists() and not is_ours(folder):
            raise Problem(f"{folder} was not made by the start menu, so it is not used and not changed.")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / MARKER).write_text(MARK, encoding="utf-8", newline="\n")
    (root / BRANCHES).mkdir(exist_ok=True)
    if not (chosen := data_for(root, version)):
        # Nothing was started, so there is nothing for D to delete either.
        if version and [path.name for path in folder.iterdir()] == [MARKER]:
            shutil.rmtree(folder)
        return None
    kind, data = chosen
    code, remark = (code_of_other(root, version, running), "") if version else code_of_newest(root, running)
    ffmpeg = about_ffmpeg(root, code)
    # Then the app shows its welcome.
    is_new = kind == TEMP or kind == REAL and not (data / "settings.ini").exists()
    if kind != TEMP:
        (root / BRANCHES / LAST.format(kind)).write_text(version, encoding="utf-8", newline="\n")
    word = {REAL: "your real data", DEV: "the dev data", TEMP: "temp data"}[kind]
    about = f"This is the code in this folder, with {word}." if version == FOLDER and why_no_git(root) else \
        f"This is {version if kind_of(version) else f'the branch {version}'}, with {word}." if version else \
        f"This is the newest version, with {word}." if kind != REAL else ""
    commit = "" if why_no_git(root) else git("rev-parse", "--short=7", "HEAD", root=code).strip()
    if commit and version.startswith(LOCAL) and changes(code):
        commit += " with changes"
    return code, {"AUDIOTHECARY_DATA": str(data), "AUDIOTHECARY_BIN": str(root / "bin"),
                  "AUDIOTHECARY_NEWEST": f"{version} {commit}".strip(), "AUDIOTHECARY_FRESH": "1" if is_new else "",
                  "AUDIOTHECARY_NOTE": " ".join(filter(None, (about, remark, ffmpeg)))}


def menu(root):
    """What to start, or None to start nothing."""
    kinds, why = {"2": "", "3": TAG, "4": PULL, "5": LOCAL}, why_no_git(root)
    versions = [("1", "This folder")] if why else [("1", "Newest"), ("2", "Branch"), ("3", "Tag"), ("4", "Pull request"),
                                                   ("5", "Local")]
    while answer := choose("Audiothecary", [*versions, ("s", "Shortcuts"), ("d", "Delete temp data")], back="Close", said=why):
        if answer in "sd":
            (shortcuts if answer == "s" else delete_temp)(root)
            continue
        only = (FOLDER if why else "") if answer == "1" else None
        # 0 at the data goes back to the list, and 0 there to the first screen.
        while (version := choose_other(root, kinds[answer]) if only is None else only) is not None:
            if chosen := prepare(root, version):
                return chosen
            if only is not None:
                break
    return None


# ---------------------------------------------------------------- the shortcuts

def home_data():
    """Where Linux has the files of the user for the desktop."""
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")


def shortcut_places(root):
    """[(name, file)]"""
    if sys.platform == "win32":
        menu = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs" / f"{SHORTCUT}.lnk"
    else:
        menu = home_data() / "applications/audiothecary-dev.desktop"
    return [("Start menu", menu), ("This folder", root / (SHORTCUT + menu.suffix))]


def is_shortcut(path):
    """Whether this menu made it, so that nothing else is ever deleted or replaced."""
    try:
        text = path.read_bytes()
    except FileNotFoundError:
        return False
    return MENU_ENTRY.encode() in text or SCRIPT.encode("utf-16-le") in text or SCRIPT.encode() in text


def entry(name, icon, *more, root):
    """The text of a .desktop file that opens this menu."""
    # The command is read twice: as text, and then like in a shell.
    script = str(root / SCRIPT).replace("%", "%%")
    for sign in '\\"`$':
        script = script.replace(sign, "\\" + sign)
    script, icon = script.replace("\\", "\\\\"), str(icon).replace("\\", "\\\\")
    return "\n".join(["[Desktop Entry]", "Type=Application", f"Name={name}", f'Exec="{script}"', f"Icon={icon}",
                      "Terminal=false", *more, MENU_ENTRY, ""])


def write_icon(path):
    """As a picture that every desktop can show."""
    if path.exists():
        return
    from PySide6.QtGui import QImageReader
    reader, sizes = QImageReader(str(ROOT / "converter" / "icon.ico")), {}
    for number in range(reader.imageCount()):
        reader.jumpToImage(number)
        sizes[reader.size().width()] = number
    if sizes:
        reader.jumpToImage(sizes[max(sizes)])
    path.parent.mkdir(parents=True, exist_ok=True)
    if not reader.read().scaled(256, 256).save(str(path), "PNG"):
        raise OSError(f"{path} could not be written")


def write_shortcut(root, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        icon = root / BRANCHES / "icon.png"
        write_icon(icon)
        path.write_text(entry(SHORTCUT, icon, "Categories=AudioVideo;Audio;", root=root), encoding="utf-8")
        path.chmod(0o755)           # Mint only trusts one that can be executed
        return
    # Only Windows itself can write one. The paths go along in the environment, where no character in them means something.
    script = ("$ErrorActionPreference = 'Stop'; $one = (New-Object -ComObject WScript.Shell).CreateShortcut($env:MENU_FILE); "
              "$one.TargetPath = $env:MENU_SCRIPT; $one.WorkingDirectory = $env:MENU_ROOT; $one.IconLocation = $env:MENU_ICON; "
              "$one.Save()")
    done = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=60, **QUIET,
        env={**os.environ, "MENU_FILE": str(path), "MENU_SCRIPT": str(root / SCRIPT), "MENU_ROOT": str(root),
             "MENU_ICON": str(root / "converter" / "icon.ico")})
    if done.returncode or not path.is_file():
        raise OSError(done.stderr.strip() or "Windows did not write it")


def shortcuts(root):
    """Adds and removes them. Each needs the full path of the script, so after a move of the folder it has to be made again."""
    said = ""
    while True:
        places = shortcut_places(root)
        rows = [(name, {"Shortcut": (name, NAMES), "State": ("added", GOOD) if is_shortcut(path) else "not added"}, "")
                for name, path in places]
        answer = pick(f"Shortcuts: {SHORTCUT}", rows, said=said)
        if answer is None:
            return
        path = places[answer][1]
        try:
            if is_shortcut(path):
                path.unlink()
                said = "Removed."
            elif path.exists():
                said = f"{path} was not made by this menu, so it stays as it is."
            else:
                write_shortcut(root, path)
                said = "Added."
        except (ImportError, OSError, subprocess.SubprocessError) as error:
            said = f"That did not work: {error}"


def keep_out_of_menu():
    """On Wayland, the app adds itself to the apps of the desktop, for the icon in the taskbar. That entry would start the code
    without this menu, and with other data. So there is a hidden one in its place, which the app leaves alone."""
    name, home = "applications/audiothecary.desktop", home_data()
    path = home / name
    before = path.read_text(encoding="utf-8") if path.is_file() else ""
    places = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    if not os.environ.get("WAYLAND_DISPLAY") or any((Path(place) / name).is_file() for place in places if place):
        if MENU_ENTRY in before:
            path.unlink()           # it would hide the app that a package installed
        return
    if before and MENU_ENTRY not in before and APP_ENTRY not in before:
        return                      # the user made it
    write_icon(home / "icons/hicolor/256x256/apps/audiothecary.png")
    text = entry("Audiothecary", "audiothecary", "NoDisplay=true", "StartupWMClass=audiothecary", root=ROOT)
    if text != before:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------- the app

def launch(code, told, given=()):
    """Opens the app, and does not wait until it closes."""
    if told["AUDIOTHECARY_NOTE"]:
        print(told["AUDIOTHECARY_NOTE"])
    python = Path(sys.executable).with_name("pythonw.exe")
    command, env = [str(python if python.exists() else sys.executable), str(code / "app.py"), *given], {**os.environ, **told}
    if sys.platform == "win32":
        subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    with tempfile.TemporaryFile() as said:
        # In a session of its own, so that it stays when the terminal closes.
        app = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=said,
                               start_new_session=True)
        try:
            # A Linux can lack a library that the window needs. Then the app ends at once, and only says so here.
            ended = app.wait(3)
        except subprocess.TimeoutExpired:
            return
        if ended:
            said.seek(0)
            raise Problem(said.read().decode(errors="replace").strip()[-1500:] or f"It ended with code {ended}.")


def main():
    sys.stdout.reconfigure(errors="replace")        # a title can have a letter that the window cannot show
    if sys.platform != "win32":
        try:
            keep_out_of_menu()
        except (ImportError, OSError) as error:         # the menu works without
            print(f"The entry for the desktop could not be written: {error}", file=sys.stderr)
    try:
        if chosen := menu(ROOT):
            launch(*chosen, sys.argv[1:])
    except (Problem, OSError) as error:
        print(f"\nThe app could not be started.\n{error}")
        return 1
    except KeyboardInterrupt:
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
