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
import signal
import sqlite3
import stat
import struct
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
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
AGAIN = "last start.json"        # by now, the last ones
TIME = "%Y-%m-%d %H:%M"
SEEN = "last seen.json"
ANSWERS = "answers of GitHub.json"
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
# Colors of the terminal. Only its own 16 and what it makes of them, so that its theme decides how they look. For the row with
# the highlight, see highlight().
TITLE, KEYS, GOOD, CAREFUL, BAD = "1", "1;33", "32", "33", "31"
HEADS, NAMES, COMMITS, DATES, OTHERS, TEXTS = "90", "1;36", "95", "94", "36", "2"
OPEN, DRAFT, MERGED, CLOSED = "1;32", "90", "1;35", "31"        # pull requests, as on GitHub
REST = "Description"        # a column with this name takes the room that is left
CODES = r"\033\[[\d;]*m|\033\]8;;.*?\033\\"          # what paint() adds
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


class GitFailed(OSError):
    def __init__(self, said, code):
        super().__init__(said)
        self.code = code


class Problem(Exception):
    """Why nothing can be started."""


class NoKeys(Problem):
    """That nobody can choose any more."""


# ---------------------------------------------------------------- the screens

UP, DOWN, LEFT, RIGHT = "up", "down", "left", "right"
PAGE_UP, PAGE_DOWN, HOME, END = "page up", "page down", "home", "end"
ENTER = "enter"
BACK, CLOSE = ("v", "Back"), ("0", "Close")        # V is beside B and N. It does not close, so it can be pressed often
FORWARD = "forward"         # opens the menu again that was left with back, and does nothing else
CHANGED = "changed"         # no key, but there is something new to show
WINDOWS_KEYS = {"H": UP, "P": DOWN, "K": LEFT, "M": RIGHT, "I": PAGE_UP, "Q": PAGE_DOWN, "G": HOME, "O": END}
LINUX_KEYS = {"A": UP, "B": DOWN, "D": LEFT, "C": RIGHT, "5~": PAGE_UP, "6~": PAGE_DOWN,
              "H": HOME, "F": END, "1~": HOME, "4~": END}
MOUSE_ON, MOUSE_OFF = "\033[?1000h\033[?1003h\033[?1006h", "\033[?1006l\033[?1003l\033[?1000l"       # clicks, moves, how
# What is on which line of the window, as (first place, end, key or row), what the mouse is over, since when the screen is
# there, and when the last click was.
mouse = {"lines": {}, "over": None, "since": 0, "clicked": 0, "held": set(), "here": True, "used": False}
# The buttons at the side of a mouse, back and forward, by their numbers in Windows and in a terminal of Linux.
SIDES = {5: BACK[0], 6: FORWARD} if sys.platform == "win32" else {128: BACK[0], 129: FORWARD}


class Over(tuple):
    """That the mouse came over a key or a row, or over nothing."""
    __slots__ = ()

    def __new__(cls, what):
        return super().__new__(cls, (what,))


class Line(str):
    """A line of a screen, with the keys and rows on it for the mouse."""

    def __new__(cls, text, *spots):
        line = super().__new__(cls, text)
        line.spots = spots
        return line


def key(news=None):
    """The next key, without Enter. With a thread as news, it is CHANGED if that ends first. For the mouse, see moused()."""
    if sys.stdin.isatty():
        pressed = (windows_key if sys.platform == "win32" else linux_key)(news)
        if not isinstance(pressed, Over):
            mouse["over"] = None        # after a key, the mouse gets the highlight back as soon as it moves
        if pressed != CHANGED:
            mouse["used"] = True
        if not isinstance(pressed, str) or len(pressed) > 1:
            return pressed
    else:
        while (pressed := sys.stdin.read(1)) in ("\r", "\n"):
            pass
    if pressed == "\x03":        # Ctrl+C
        raise KeyboardInterrupt
    if not pressed:
        raise NoKeys("Nothing was chosen.")
    # Backspace is right above Enter, so it goes back too.
    return ENTER if pressed in "\r\n" else BACK[0] if pressed in "\x08\x7f" else pressed.casefold()


def windows_key(news):
    import ctypes
    import msvcrt
    from ctypes import wintypes
    windows = ctypes.WinDLL("kernel32")
    windows.GetStdHandle.restype = wintypes.HANDLE
    keys, screen = (wintypes.HANDLE(windows.GetStdHandle(number)) for number in (-10, -11))
    before, event, there = wintypes.DWORD(), ctypes.create_string_buffer(20), wintypes.DWORD()      # an INPUT_RECORD
    windows.GetConsoleMode(keys, ctypes.byref(before))
    # Mouse input, and no selecting with it, which would keep the clicks. Ctrl+C is a key then, as for getwch().
    windows.SetConsoleMode(keys, 0x10 | 0x80)
    try:
        ask_background()
        while True:
            if side := side_button(windows):
                return side
            if windows.WaitForSingleObject(keys, 30):
                if news and not news.is_alive():
                    return CHANGED
                continue
            if not windows.PeekConsoleInputW(keys, event, 1, ctypes.byref(there)):
                return ""
            kind, x, y, buttons, held, what = struct.unpack("<HxxhhIII", event.raw)
            if there.value and kind in (1, 2, 16):          # a key, the mouse, or that the tab of the terminal was changed
                mouse["here"] = kind != 16 or bool(x)
            if there.value and kind != 2 and msvcrt.kbhit():
                pressed = msvcrt.getwch()
                if pressed in "\0\xe0":         # such as an arrow, which gives two
                    return WINDOWS_KEYS.get(msvcrt.getwch(), " ")
                if pressed == "\x1b":
                    after_escape(msvcrt.getwch, lambda seconds: wait_for(msvcrt.kbhit, seconds))
                    return " "
                return pressed
            if there.value:
                windows.ReadConsoleInputW(keys, event, 1, ctypes.byref(there))
            if there.value and kind == 2:
                about = ctypes.create_string_buffer(22)         # a CONSOLE_SCREEN_BUFFER_INFO, for the part that is visible
                windows.GetConsoleScreenBufferInfo(screen, about)
                left, top = struct.unpack_from("<hh", about.raw, 10)
                wheel = (-1 if buttons < 1 << 31 else 1) if what == 4 else 0
                # 0x1F is Ctrl, Alt and Shift. A second click soon after the first one has 2 instead of 0.
                click = what in (0, 2) and buttons == 1 and not held & 0x1F
                if (found := moused(x - left, y - top, click, wheel)) is not None:
                    return found
    finally:
        windows.SetConsoleMode(keys, before)


def side_button(windows):
    """The key for the back or forward button of the mouse, if one was just pressed. Windows Terminal keeps those to itself, so
    this asks Windows, and only counts them while the window with the menu is in front and its tab is open."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32")
    user.GetAsyncKeyState.restype = ctypes.c_short
    before, mouse["held"] = mouse["held"], {code for code in SIDES if user.GetAsyncKeyState(code) < 0}
    if not (new := mouse["held"] - before) or not mouse["here"]:
        return None
    for get in (windows.GetConsoleWindow, user.GetAncestor, user.GetForegroundWindow):
        get.restype = wintypes.HWND
    window = user.GetAncestor(wintypes.HWND(windows.GetConsoleWindow()), 3)         # in Windows Terminal, that is its owner
    return SIDES[min(new)] if window and window == user.GetForegroundWindow() else None


def linux_key(news):
    screen = sys.stdin.fileno()
    ask_background()
    while True:
        while news and not select.select([screen], [], [], 0.03)[0]:
            if not news.is_alive():
                return CHANGED
        pressed = os.read(screen, 1)
        if pressed != b"\x1b" and pressed < b"\x80":
            return "" if pressed == b"\x04" else pressed.decode()       # Ctrl+D, the end of the input
        # Such as an arrow or an accent, which give several bytes.
        rest = after_escape(lambda: os.read(screen, 1).decode(errors="replace"),
                            lambda seconds: bool(select.select([screen], [], [], seconds)[0]))
        if not rest.startswith(("[<", "[M")):
            return LINUX_KEYS.get(rest[1:], " ") if pressed == b"\x1b" else " "
        if (found := mouse_of_linux(rest)) is not None:
            return found


@contextmanager
def keys_of_linux():
    """As long as the menu is open, the terminal gives every key at once, and says what the mouse does. Not only while a screen
    waits for a key, because what the mouse does in between would be written on the screen then."""
    if sys.platform == "win32" or not sys.stdin.isatty():
        yield
        return
    import termios
    import tty
    screen = sys.stdin.fileno()
    before = termios.tcgetattr(screen)
    try:
        tty.setcbreak(screen, termios.TCSADRAIN)        # keys that were typed ahead stay, and Ctrl+C still works
        mode = termios.tcgetattr(screen)
        mode[6][termios.VSUSP] = b"\0"          # Ctrl+Z would leave the terminal like this
        termios.tcsetattr(screen, termios.TCSADRAIN, mode)
        if has_colors():
            print(MOUSE_ON, end="", flush=True)
        yield
    finally:
        if has_colors():
            print(MOUSE_OFF, end="", flush=True)
            time.sleep(0.05)            # what the mouse did just before can still be on its way
        termios.tcsetattr(screen, termios.TCSAFLUSH, before)


def mouse_of_linux(rest):
    """What moused() makes of what the terminal says about the mouse, such as "[<0;12;5M" for a click."""
    if not (found := re.fullmatch(r"\[<(\d+);(\d+);(\d+)([Mm])", rest)):
        return None         # an old terminal, which has another way to say it
    what, x, y = (int(number) for number in found.groups()[:3])
    if what in SIDES:
        return SIDES[what] if found[4] == "M" else None
    # 4, 8 and 16 are Shift, Alt and Ctrl, 32 is a move, and 64 and 65 are the wheel. A small m is the end of a click.
    return moused(x - 1, y - 1, what == 0 and found[4] == "M", {64: -1, 65: 1}.get(what, 0))


def moused(x, y, click, wheel):
    """What key() gives for the mouse at this place of the window: the key or the row that was clicked, an arrow for the wheel,
    or Over if it came to another key or row. None if there is nothing to do."""
    if wheel:
        return UP if wheel < 0 else DOWN
    under = next((what for first, end, what in mouse["lines"].get(y, ()) if first <= x < end), None)
    if click:
        # Not the second half of a double click on the screen before, also if it had to wait until this screen was there.
        now, before, since = time.monotonic(), mouse["clicked"], mouse["since"]
        mouse["clicked"] = now
        return under if now - since > 0.2 and (now - before > double_click() or before > since) else None
    if under == mouse["over"]:
        return None
    mouse["over"] = under
    return Over(under)


@cache
def double_click():
    """How long after a click a second one still belongs to it, and a little more. Everybody can set that in Windows."""
    if sys.platform != "win32":
        return 0.6
    import ctypes
    return ctypes.WinDLL("user32").GetDoubleClickTime() / 1000 + 0.1


def wait_for(ready, seconds):
    end = time.monotonic() + seconds
    while not (there := ready()) and time.monotonic() < end:
        time.sleep(0.005)
    return there


def after_escape(read, more):
    """What came after Escape or an accent: the rest of a key such as an arrow, or an answer of the terminal. It can come in
    pieces, and none of them may count as a key, because an answer has numbers in it. read gives the next character, and
    more(seconds) waits for one."""
    rest = ""
    while not (rest and is_whole(rest)) and more(1 if rest[:1] == "]" else 0.15):
        if not (one := read()):
            break
        rest += one
    hear_background(rest)
    return rest


def is_whole(rest):
    """Whether this is all that comes after Escape, for a key such as an arrow or for an answer of the terminal."""
    if rest.startswith("[M"):        # the mouse in an old terminal, with three characters that could be keys
        return len(rest) == 5
    return rest.endswith(("\x07", "\\")) if rest[0] == "]" else rest[0] not in "[O" or len(rest) > 1 and (
        rest[-1].isalpha() or rest[-1] == "~")


background = {}         # "asked", and "color" once the terminal said it


def ask_background():
    """Asks the terminal for the color behind its text. The answer comes like a key, so nothing waits for it, and nothing goes
    wrong with a terminal that does not know the question."""
    if "asked" not in background and has_colors():
        background["asked"] = True
        print("\033]11;?\033\\", end="", flush=True)


def hear_background(rest):
    if found := re.match(r"\]11;rgb:([0-9a-f]+)/([0-9a-f]+)/([0-9a-f]+)", rest, re.IGNORECASE):
        background["color"] = [int(part, 16) / (16 ** len(part) - 1) for part in found.groups()]


def highlight():
    """The color behind the row that the arrows are at: that of the terminal, but a little lighter, or darker in a light theme.
    So all colors on it stay readable. An empty text if the terminal did not say it."""
    if not (color := background.get("color")):
        return ""
    other = 1 if sum(color) < 1.5 else 0
    return "48;2;" + ";".join(str(round(255 * (part + (other - part) * 0.16))) for part in color)


def forget_keys():
    """Those that were pressed while something was busy, because they were not meant for the next screen."""
    if sys.platform == "win32" and sys.stdin.isatty():
        import ctypes
        from ctypes import wintypes
        windows = ctypes.WinDLL("kernel32")
        windows.GetStdHandle.restype = wintypes.HANDLE
        windows.FlushConsoleInputBuffer(wintypes.HANDLE(windows.GetStdHandle(-10)))     # also clicks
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


def paint(text, color, link=""):
    """With a link, a terminal that knows them opens it with Ctrl and a click. Others leave it out."""
    if not text or not has_colors():
        return text
    text = f"\033[{color}m{text}\033[0m" if color else text
    return f"\033]8;;{link}\033\\{text}\033]8;;\033\\" if link else text


def width(text):
    """How many places it takes. Letters such as Japanese ones take two."""
    if text.isascii():
        return len(text)
    return sum(0 if unicodedata.combining(letter) else 2 if unicodedata.east_asian_width(letter) in "WF" else 1
               for letter in text)


def shortened(text, places):
    if width(text) <= places:
        return text
    while text and width(text) >= places:
        text = text[:-1]
    return text.rstrip() + "…"


def parts_of(cell):
    """[(text, color, link)] of a cell, which is a text, (text, color), (text, color, link) or a list of those."""
    parts = cell if isinstance(cell, list) else [cell]
    return [(*((part,) if isinstance(part, str) else part), "", "")[:3] for part in parts]


class Table:
    """Rows of (version, {column: cell}, description), with every column at the same place. The description gets a line of its
    own, and a column that is empty in all rows is left out. above is the line with the names of the columns."""

    def __init__(self, rows, left=5, least=NAME):
        """left is the room before a row. The first column gets at least least places."""
        self.texts = [text for _, _, text in rows]
        self.cells = [{name: parts_of(cell) for name, cell in cells.items()} for _, cells, _ in rows]
        self.names, self.widths, self.above = [], [], ""
        self.room = room = shutil.get_terminal_size((120, 30)).columns - left - 1       # one place stays free at the end
        if not rows:
            return

        def long(parts):
            return sum(width(text) for text, _, _ in parts)
        longest = {name: max(long(row[name]) for row in self.cells) for name in self.cells[0]}
        self.names = [name for name, places in longest.items() if places]
        self.widths = [max(width(name), longest[name]) for name in self.names]
        if self.names[-1] == REST:
            self.widths[-1] = max(10, room - sum(self.widths[:-1]) - 2 * len(self.widths[1:]))
        # In a narrow window, the names become shorter first, and then the last columns are left out.
        while (rest := room - sum(self.widths[1:]) - 2 * len(self.widths[1:])) < min(self.widths[0], 16) and self.widths[1:]:
            self.names.pop()
            self.widths.pop()
        self.widths[0] = min(max(self.widths[0], least), rest)
        self.above = self._line([[(name, HEADS, "")] for name in self.names], False).rstrip()

    def _line(self, row, chosen):
        behind = highlight() if chosen else ""

        def colored(text, color, link=""):
            return paint(text, ";".join(filter(None, (color, behind))), link)
        texts, free = [], self.room
        for number, (parts, places) in enumerate(zip(row, self.widths, strict=True)):
            free -= places + 2
            for text, color, link in parts:
                text = shortened(text, places)
                places -= width(text)
                # Without a color for the whole row, only the first column shows where the arrows are.
                turned = chosen and not behind and not number
                texts.append(colored(text, f"{color};7".lstrip(";") if turned else color, link))
            texts.append(colored(" " * (places + 2 + min(free, 0)), ""))
            free = max(free, 0)
        return "".join(texts) + colored(" " * free, "")

    def lines(self, place, chosen=False):
        """Those of one row. The chosen one is as wide as the window, for the highlight."""
        lines = [self._line([self.cells[place][name] for name in self.names], chosen)]
        if text := shortened(self.texts[place], self.room):
            behind = highlight() if chosen else ""
            lines.append(paint(text + " " * (self.room - width(text) if chosen else 0), f"{TEXTS};{behind}".rstrip(";")))
        return lines


def rows_of(line, columns):
    """How many a line takes in the window, because a long one goes on below."""
    return max(1, -(-width(re.sub(CODES, "", line)) // columns))


def draw(lines):
    """Replaces the screen. Over the old lines if possible, because to clear it at every key would flicker."""
    columns, high = shutil.get_terminal_size((120, 30))
    at, mouse["lines"] = 0, {}
    for line in lines:
        mouse["lines"][at] = getattr(line, "spots", ())
        at += rows_of(line, columns)
    if at > high:           # the first ones are out of sight
        mouse["lines"] = {place - at + high: spots for place, spots in mouse["lines"].items()}
    if has_colors():
        print("\033[H" + "\n".join(line + "\033[K" for line in lines) + "\033[J", end="", flush=True)
    else:
        erase()
        print("\n".join(lines), end="", flush=True)


def clear_screen():
    """For a text while something takes a moment. A screen itself is drawn over the one before, so that nothing flickers or
    moves in between."""
    new_screen()
    erase()


def new_screen():
    mouse.update(lines={}, over=None, since=time.monotonic())


def erase():
    if has_colors():
        print("\033[H\033[2J\033[3J", end="")
    elif sys.stdout.isatty():
        os.system("cls" if sys.platform == "win32" else "clear")
    else:
        print("\n" + "-" * 40)


def controls(keys):
    """The lines with (key, text, whether it does something now), for the bottom of the window. A key that does nothing stays
    in its place, but gray, so that the others do not move."""
    room, lines, free = shutil.get_terminal_size((120, 30)).columns - 1, [], 0
    for name, text, works in keys:
        long = 2 + width(name + re.sub(CODES, "", text)) + 2
        if long > free:
            lines.append(Line(""))
            free = room
        spots = [(room - free + 1, room - free + long, name)] if works else []
        shown = f"  {paint(name.upper(), KEYS if works else HEADS)} {paint(text, '' if works else HEADS)} "
        lines[-1] = Line(lines[-1] + shown, *lines[-1].spots, *spots)
        free -= long
    return lines


def at_the_bottom(lines, below):
    """The lines of a screen with those below at the bottom of the window."""
    columns, high = shutil.get_terminal_size((120, 30))
    empty = high - sum(rows_of(line, columns) for line in [*lines, *below]) if sys.stdout.isatty() else 0
    return lines + [""] * max(1, empty) + below


def choose(title, choices, back=BACK, said="", news=None, place=0, forward=None, more=(), above=""):
    """The key of one of the choices, which are (key, text), or None to go back. It replaces the screen before. With a thread as
    news, it is CHANGED if that ends before a key. The highlight begins at place, which is None where something gets lost, so
    that Enter alone does nothing there. As a list with one place in it, it also says afterwards where the highlight was.
    forward is the choice that was left with back just before, more has (key, text, whether it does something now) for the
    bottom of the window, and above is a line above the choices."""
    new_screen()
    at, names = place if isinstance(place, list) else [place], [name for name, _ in choices]
    others = [name for name, _, works in more if works]
    while True:
        at[0] = min(at[0], len(names) - 1) if names and at[0] is not None else None
        draw(at_the_bottom(choices_lines(title, choices, said, at[0], above), controls([(*back, True), *more])))
        pressed, last = key(news) if news else key(), len(names) - 1
        if pressed == CHANGED or pressed in others:
            return pressed
        if pressed == FORWARD:
            pressed = forward
        if pressed == ENTER and at[0] is not None:
            pressed = names[at[0]]
        if pressed == back[0] or pressed in names:
            at[0] = names.index(pressed) if pressed in names else at[0]
            return None if pressed == back[0] else pressed
        if isinstance(pressed, Over):
            at[0] = names.index(pressed[0]) if pressed[0] in names else at[0]
        elif pressed in (UP, DOWN, HOME, END):
            now = at[0]
            at[0] = {UP: last if now is None else max(0, now - 1), DOWN: 0 if now is None else now + 1,
                     HOME: 0, END: last}[pressed]


def choices_lines(title, choices, said, at, above=""):
    """A choice with a longer name has no key of its own, only the highlight and the mouse."""
    lines = ["", f" {paint(title, TITLE)}", ""]
    if said:
        lines += [*(f" {paint(line, CAREFUL)}" for line in said.splitlines()), ""]
    lines += [f"     {paint(above, HEADS)}"] * bool(above)
    columns = shutil.get_terminal_size((120, 30)).columns
    for number, (name, text) in enumerate(choices):
        if number and name[0].isalpha() != choices[number - 1][0][0].isalpha():
            lines.append("")
        if number == at and has_colors():
            behind = highlight()
            text += " " * (columns - 6 - width(re.sub(CODES, "", text)) if behind else 0)
            behind = behind or "7"
            text = f"\033[{behind}m" + text.replace("\033[0m", f"\033[0;{behind}m") + "\033[0m"
        mark = ">" if number == at and not has_colors() else " "
        shown = paint(name.upper(), KEYS) if len(name) == 1 else " "
        lines.append(Line(f"{mark} {shown}  {text}", (0, columns, name)))
    return [*lines, "", " Type a number"]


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
        raise GitFailed((done.stderr.strip().splitlines() or ["git failed"])[-1], done.returncode)
    return done.stdout


def pick(title, rows, more=(), said="", at=0, apart=True, numbers=True, pages=(), below=None, forward=None):
    """The place of the row that was chosen, the key of one of the (key, text) in more, or None to go back, which always goes
    to the menu before. The arrows move the highlight, which begins at the row at. With apart, there is an empty line
    between the rows. pages has the address of each row on GitHub, and below gives a text for the row with the highlight.
    forward is the place of the row that was left with back just before."""
    new_screen()
    size = None
    while True:
        if size != (size := shutil.get_terminal_size((120, 40))):
            table = Table(rows, *(() if numbers else (2, 0)))
        high = apart + (2 if any(table.texts) else 1)
        first, last, page = 0, 0, 0
        # The controls can take two lines in a narrow window, and what is around the rows also has to fit in it.
        for _ in range(2):
            below_all = controls([(*BACK, True), ("b", "Previous", first > 0), ("n", "Next", last < len(rows)),
                                  *[("o", "Open on GitHub", True)] * any(pages), *((name, text, True) for name, text in more)])
            around = 5 - apart + len(below_all) + (1 + len(said.splitlines())) * bool(said) + (4 if below else 0)
            page = max(3, min(PAGE if numbers else max(len(rows), 1), (size.lines - around) // high))
            first = at - at % page
            last = min(first + page, len(rows))
        where = f"  {at + 1} of {len(rows)}" if len(rows) > page else ""
        lines = ["", f" {paint(title, TITLE)}{paint(where, HEADS)}", ""]
        if text := said or ("" if rows else "There are none."):
            lines += [*(f" {paint(line, CAREFUL)}" for line in text.splitlines()), ""]
        if rows:
            lines.append(" " * (5 if numbers else 2) + table.above)
        for place in range(first, last):
            if apart and place > first:
                lines.append("")
            chosen = place == at
            mark = ">" if chosen and not has_colors() else " "
            top, *others = table.lines(place, chosen)
            texts = [f"{mark} {paint(str(place - first + 1), KEYS)}  {top}" if numbers else f"{mark} {top}",
                     *(" " * 5 + line for line in others)]
            lines += [Line(text, (0, size.columns, place)) for text in texts]
        if below:
            text = textwrap.wrap(plain(below(at)), max(20, size.columns - 4)) if rows else []
            text = [*text[:2], text[2] + "…"] if len(text) > 3 else text
            lines += [""] + [f"  {paint(line, TEXTS)}" for line in text] + [""] * (3 - len(text))
        draw(at_the_bottom(lines, below_all))
        pressed = key()
        if isinstance(pressed, Over):
            at = pressed[0] if isinstance(pressed[0], int) else at
            continue
        if pressed == FORWARD:
            if forward is not None:
                return forward
            continue
        if isinstance(pressed, int):        # a row that was clicked
            return pressed
        said = ""
        if pressed == BACK[0]:
            return None
        if pressed in [name for name, _ in more]:
            return pressed
        if pressed == ENTER and rows:
            return at
        if numbers and pressed.isdecimal() and 0 < int(pressed) <= last - first:
            return first + int(pressed) - 1
        if pressed == "o" and any(pages):
            said = open_page(pages[at])
        at = {UP: at - 1, DOWN: at + 1, HOME: 0, END: len(rows) - 1,
              **dict.fromkeys(("n", RIGHT, PAGE_DOWN), first + page if last < len(rows) else at),
              **dict.fromkeys(("b", LEFT, PAGE_UP), first - page if first else at)}.get(pressed, at)
        at = max(0, min(at, len(rows) - 1))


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
    """Whether an app is open with this data folder. Its lock says so at once. A version from before that only has a log that is
    open, and to be sure of that takes more than half a second."""
    return is_locked(data) or data_folder.in_use(data)


def is_locked(data):
    lock = data / "app.lock"
    if not lock.exists():
        return False
    if sys.platform != "win32":         # there, a file that is open can still be written to
        from PySide6.QtCore import QLockFile
        lock = QLockFile(str(lock))
        lock.setStaleLockTime(0)        # only one of an app that is gone does not count, like in the app
        return not lock.tryLock(0) and lock.error() == QLockFile.LockFailedError
    try:
        with open(lock, "r+b"):
            return False
    except PermissionError:
        return True
    except OSError:         # such as that it is gone by now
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


BARE = "temp data no persistent data"       # it has to download a model, like for a new user
DATA = "temp data", BARE, "dev data", REAL


def data_text(name):
    """With what sets it apart from the one above it muted."""
    first, more = (name[:9], name[9:]) if name == BARE else (name, "")
    return first + paint(more, TEXTS)


def data_for(root, version, again=""):
    """(one of DATA, REAL, DEV or TEMP, its folder), after the question which one, or None to go back. again is the one of DATA
    if it is known already."""
    real, dev, temp, said = real_data(root), root / BRANCHES / DEV, temp_data(root, version), ""
    place = [0]
    while True:
        choices = [(str(number), data_text(text)[:1].upper() + data_text(text)[1:]) for number, text in enumerate(DATA, 1)]
        if not version and not why_no_git(root):
            count = len(new_commits(root))
            choices.append(("c", "Commits" + (f"    {paint(f'{count} new', GOOD)}" if count else "")))
        answer = again or choose(f"{label(version)}: data", choices, said=said, place=place)
        if answer == "c":
            show_commits(root)
            said = ""
            continue
        back, again = bool(again), ""          # then V at the next question goes back to the first screen
        if not answer:
            return None
        answer = answer if back else DATA[int(answer) - 1]
        kind, data = {REAL: (REAL, real), "dev data": (DEV, dev)}.get(answer, (TEMP, temp))
        if in_use(data):
            said = "The app is open with this data already. Close it first, or choose other data."
            continue
        wipe = kind == TEMP
        if wipe and (when := last_used(temp)):
            chosen = choose(f"{label(version)}: temp data from {when}", [("1", "Keep"), ("2", "Wipe")])
            if not chosen:
                said = ""
                if back:
                    return None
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
            if answer == BARE:
                drop_link(data)
            else:
                share_models(root, data)
    except (OSError, shutil.Error) as error:
        raise Problem(f"The {kind} could not be made ready: {error}") from None
    return answer, kind, data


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
            raise Problem(f"What {named(version)} needs could not be installed: {error}") from None
        return place
    code = folder_of(root, version) / "code"
    if not running or not (code / ".git").exists():
        print(f"Getting {named(version)}...")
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


def named(version):
    """How a version is called in a text."""
    return version.replace(PULL, PULL + "#", 1) if kind_of(version) == PULL else version


def label(version):
    return named(version)[:1].upper() + named(version)[1:] if kind_of(version) else version or "Newest"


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


@cache
def name_on_github(root):
    """Such as "someone/thing", or an empty text if the repository comes from somewhere else."""
    try:
        address = git("remote", "get-url", "origin", root=root).strip()
    except OSError:
        return ""
    found = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(\.git)?/?$", address)
    return found[1] if found else ""


def link(root, kind, name, repository=""):
    """The address of the page on GitHub, or an empty text. kind is tree for a branch, commit, pull or releases/tag."""
    repository = repository or name_on_github(root)
    return f"https://github.com/{repository}/{kind}/{quote(name)}" if repository else ""


def pulls_on_github(root):
    """The newest 100 pull requests and all open ones, as GitHub describes them. Without an account, it only answers 60 times
    in an hour, together for everything on this internet connection. So if it gives no answer, the last one is better than
    none, and on_the_net["late"] says that then."""
    if not (name := name_on_github(root)):
        raise OSError("this folder does not come from there")
    file, now = root / BRANCHES / ANSWERS, time.time()
    try:
        kept = json.loads(file.read_text(encoding="utf-8"))
        until, (when, known) = float(kept.get("until", 0)), kept.get(name, (0, None))
    except (OSError, ValueError, TypeError, AttributeError):
        until, when, known = 0, 0, None
    try:
        found = []
        for state in ("all", "open"):
            if not now < until < now + 4000:
                until, new = ask_github(f"repos/{name}/pulls?state={state}&per_page=100", now)
                there = {pull["number"] for pull in found}
                found += [short(pull) for pull in new or [] if pull["number"] not in there]
            if until > now or len(found) < 100:         # then the open ones are all among them
                break
        file.parent.mkdir(exist_ok=True)
        file.write_text(json.dumps({"until": until, name: (when, known) if until > now else (now, found)}), encoding="utf-8")
        if until > now:
            raise OSError(f"its limit is reached until {clock(until + 59)}")
        return found
    except OSError as error:
        on_the_net["late"] = f"GitHub did not answer ({error}), so " + (
            "the pull requests are missing." if known is None else f"the pull requests are from {clock(when)}.")
        if known is None:
            raise
        return known


def short(pull):
    """Only what the menu uses, because GitHub says a lot more."""
    def side(one):
        return {"ref": one.get("ref"), "sha": one.get("sha"), "user": one.get("user") and {"login": one["user"]["login"]},
                "repo": one["repo"] and {"full_name": one["repo"]["full_name"]}}
    return {**{name: pull.get(name) for name in ("number", "title", "state", "draft", "merged_at")},
            "user": pull["user"] and {"login": pull["user"]["login"]}, "head": side(pull["head"]), "base": side(pull["base"])}


on_the_net = {}         # what ask_once() got: "pulls", "late" if those are not from now, and "asked" if it got the rest


def ask_once(root):
    """Gets everything from GitHub that the menu shows, together, and only once for as long as the menu is open. So every list
    is there at once, and the limit of GitHub is far away."""
    if "asked" in on_the_net:
        return
    on_the_net.pop("late", None)
    try:
        on_the_net["pulls"] = pulls_on_github(root)
    except OSError:
        pass                # the lists work without
    known = open_pulls()
    try:
        fetch(root, known)
    except GitFailed:
        if not known:
            raise
        fetch(root)         # one of them can be gone
    if "pulls" in on_the_net:
        for name, *_ in commits(root, PULLS):
            if name not in known:           # GitHub has all that there ever were
                git("update-ref", "-d", PULLS + name, root=root)
    on_the_net["asked"] = True


def open_pulls():
    """{number: pull request}"""
    return {str(pull["number"]): pull for pull in on_the_net.get("pulls", ()) if pull["state"] == "open"}


def clock(when):
    return time.strftime("%H:%M", time.localtime(when))


def ask_github(what, now):
    """(0, the answer), or (until when it gives none because of its limit, None)."""
    try:
        with urllib.request.urlopen(f"https://api.github.com/{what}", timeout=8) as answer:
            return 0, json.load(answer)
    except urllib.error.HTTPError as error:
        if error.code not in (403, 429):
            raise
        head = error.headers
        try:
            until = float(head.get("X-RateLimit-Reset")) if head.get("X-RateLimit-Remaining") == "0" else \
                now + float(head.get("Retry-After"))
        except (TypeError, ValueError):
            until = 0
        return until if now < until < now + 4000 else now + 60, None
    except (ValueError, TypeError) as error:
        raise OSError(f"the list could not be read: {error}") from None


def number_of(root, pull):
    """The number of a pull request for a table, in the color that GitHub gives it."""
    if not pull:
        return ""
    color = MERGED if pull["merged_at"] else CLOSED if pull["state"] == "closed" else DRAFT if pull.get("draft") else OPEN
    return f"#{pull['number']}", color, link(root, "pull", str(pull["number"]))


def is_foreign(pull):
    """Whether its branch is in a copy of somebody else, which can be deleted already."""
    return (pull["head"]["repo"] or {}).get("full_name") != pull["base"]["repo"]["full_name"]


def commits(root, refs, *more, order="committerdate"):
    """[(name, cell for the commit, date and time, description)] of everything below refs, the newest first."""
    said = git("for-each-ref", f"--sort=-{order}", *more,
               f"--format=%(refname)%09%(objectname)%09%({order}:{WHEN})%09%(contents:subject)", refs, root=root)
    lines = [line.split("\t", 3) for line in said.splitlines()]
    return [(ref.removeprefix(refs), (commit[:7], COMMITS, link(root, "commit", commit)), when, plain(subject))
            for ref, commit, when, subject in lines]


def tags(root):
    """The rows of a table, like the three after it."""
    return [(TAG + name, {"Tag": (name, NAMES, link(root, "releases/tag", name)), "Commit": commit, "Date": (when, DATES)}, "")
            for name, commit, when, _ in commits(root, TAGS, order="creatordate")]


def together(work, rows):
    """[work(row)], several at once, because git takes a moment to start and the lists ask it a lot."""
    with ThreadPoolExecutor(8) as several:
        return list(several.map(work, rows))


def branches(root):
    """Without those that are in the newest version already."""
    # That of somebody else has a branch that is not here, but maybe with the name of one that is.
    known = {pull["head"]["ref"]: pull for pull in open_pulls().values() if not is_foreign(pull)}

    def row(one):
        name, commit, when, subject = one
        pull = known.get(name)
        return name, {"Branch": (name, NAMES, link(root, "tree", name)), "Commit": commit, "Date": (when, DATES),
                      "PR": number_of(root, pull), **to_main(root, REMOTE + name)}, plain(pull["title"]) if pull else subject
    return together(row, commits(root, REMOTE, f"--no-merged={REMOTE}main"))


def pulls(root):
    """All open ones, with who made them, because their code runs here."""
    known = open_pulls()
    if "pulls" not in on_the_net:           # then only what git has from the last time
        return [(PULL + name, {"PR": (f"#{name}", OPEN, link(root, "pull", name)), "Commit": commit, "Date": (when, DATES)},
                 subject) for name, commit, when, subject in commits(root, PULLS)]

    def row(one):
        name, commit, when, _ = one
        pull = known[name]
        author, branch = plain((pull["user"] or {}).get("login", "somebody")), plain(pull["head"]["ref"])
        # One from a fork has its owner in front, as on GitHub.
        foreign, owner = is_foreign(pull), plain((pull["head"].get("user") or {}).get("login", "unknown"))
        # Its repository can be deleted already.
        page = link(root, "tree", pull["head"]["ref"], pull["head"]["repo"]["full_name"]) if pull["head"]["repo"] else ""
        return PULL + name, {
            "PR": number_of(root, pull), "Commit": commit, "Date": (when, DATES),
            "Author": (author, CAREFUL if foreign else OTHERS),
            "Branch": (f"{owner}:{branch}" if foreign else branch, CAREFUL if foreign else NAMES, page),
            **to_main(root, PULLS + name), "State": ("draft" if pull.get("draft") else "", HEADS)}, plain(pull["title"])
    return together(row, [one for one in commits(root, PULLS) if one[0] in known])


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


def on_github(root, name, ref, follows, there, asked):
    """How a local branch compares to the one on GitHub, for the table. follows is the one that git compares it to."""
    if not follows.startswith("refs/remotes/") or follows == REMOTE + "main" and name != "main":
        follows = REMOTE + name         # one that was only made from main follows main, but it is not main
        if follows not in there:
            if asked is None:
                return "not there", CAREFUL         # nobody can say whether it ever was
            return ("deleted", BAD) if name in asked else ("only local", CAREFUL)
    if follows not in there:
        return "deleted", BAD
    ahead, behind = distance(root, ref, follows)
    texts = [(f"{ahead} ahead", GOOD)] * bool(ahead) + [(f"{behind} behind", CAREFUL)] * bool(behind)
    return ([texts[0], ", ", texts[1]] if len(texts) > 1 else texts) or ("up to date", GOOD)


NOT_COMPARED = {"Ahead": "", "Behind": "", "Lines": "", "Merge": ""}


def to_main(root, ref, pull=None):
    """The columns of a table that compare something to main on GitHub, as its page with the branches does. pull is
    its newest pull request."""
    ahead, behind = distance(root, ref, REMOTE + "main")
    # Main can have the same work as other commits, and then only the pull request knows.
    if not ahead or pull and pull["merged_at"] and pull["head"]["sha"] == git("rev-parse", ref, root=root).strip():
        return {**NOT_COMPARED, "Merge": ("merged", MERGED)}
    try:
        said = git("diff", "--shortstat", f"{REMOTE}main...{ref}", root=root)
    except GitFailed:           # they have no commit in common, such as when main was written anew
        return {**NOT_COMPARED, "Merge": ("unrelated", CAREFUL)}
    more, less = (int(found[1]) if (found := re.search(rf"(\d+) {word}", said)) else 0 for word in ("insertion", "deletion"))
    return {"Ahead": (str(ahead), GOOD), "Behind": (str(behind) if behind else "", CAREFUL),
            "Lines": [(f"+{more}", GOOD), " ", (f"-{less}", BAD)], "Merge": merges(root, ref)}


def merges(root, ref):
    """Whether it can go into main, for the table. This changes no branch and no folder."""
    try:
        git("merge-tree", "--write-tree", "--name-only", REMOTE + "main", ref, root=root)
    except GitFailed as error:
        # Everything else is an error, such as that git is older than 2.38.
        return ("conflicts", BAD) if error.code == 1 else ""
    return "clean", GOOD


def local(root):
    """All branches of the folder that is worked in. The one that is checked out there comes first."""
    asked = {} if "pulls" in on_the_net else None           # the list works without
    for pull in on_the_net.get("pulls", ()):
        if not is_foreign(pull):
            asked.setdefault(pull["head"]["ref"], pull)         # the newest one with this name
    places, found = checked_out(root), commits(root, "refs/heads/")
    if "HEAD" in places:
        commit, when, subject = git("log", "-1", "--format=%H%x09%cd%x09%s", f"--date={WHEN}", root=root).strip().split("\t", 2)
        found.insert(0, ("HEAD", (commit[:7], COMMITS, link(root, "commit", commit)), when, plain(subject)))
    there = set(git("for-each-ref", "--format=%(refname)", "refs/remotes/", root=root).split())
    follows = dict(line.split("\t") for line in
                   git("for-each-ref", "--format=%(refname)%09%(upstream)", "refs/heads/", root=root).splitlines())

    def row(one):
        name, commit, when, subject = one
        place, ref = places.get(name), "HEAD" if name == "HEAD" else f"refs/heads/{name}"
        here = bool(place) and place.resolve() == root.resolve()
        count = changes(place) if place else 0
        compared = "" if name == "HEAD" else on_github(root, name, ref, follows[ref], there, asked)
        # Git shows the one that is checked out in green too. Only what is on GitHub has a page there.
        shown = name, OPEN if here else NAMES, link(root, "tree", name) if REMOTE + name in there else ""
        known = git("for-each-ref", "--count=1", f"--contains={ref}", "refs/remotes/origin/", PULLS, root=root)
        return not here, (LOCAL + name, {
            "Branch": shown, "Commit": commit if known else commit[:2], "Date": (when, DATES), "GitHub": compared,
            "Changes": (f"{count} file{'s' * (count != 1)}" if count else "", CAREFUL),
            "PR": number_of(root, (asked or {}).get(name)),
            **(to_main(root, ref, (asked or {}).get(name)) if name != "main" and REMOTE + "main" in there else
               NOT_COMPARED),
            "Open in": ("this folder", GOOD) if here else (place.name if place else "", OTHERS)}, subject)
    return [one for _, one in sorted(together(row, found), key=lambda one: one[0])]


def remove(root, folder):
    """The code of a version and its temp data."""
    version = unquote(folder.name)
    if is_open(root, version):
        raise Problem(f"The app is still open with {named(version)}. Close it first.")
    try:
        if (folder / "code").exists() and changes(folder / "code"):
            raise Problem(f"{folder / 'code'} has changes that are not committed, so nothing of {named(version)} is deleted.")
        clear(root, folder / TEMP)
        if (folder / "code").exists():
            git("worktree", "remove", "--force", str(folder / "code"), root=root)
        for path in folder.iterdir():
            if path.name != MARKER:         # it goes last, so this can go on if something could not be deleted
                shutil.rmtree(path) if path.is_dir() else path.unlink()
        shutil.rmtree(folder)
    except OSError as error:
        raise Problem(f"Not everything in {folder} could be deleted: {error}") from None


def open_page(address):
    """In the browser. Gives what did not work, or an empty text."""
    if not address:
        return "That is not on GitHub."
    try:
        return "" if webbrowser.open(address) else f"No browser was found for {address}"
    except (OSError, webbrowser.Error) as error:
        return f"{address} could not be opened: {error}"


def fetch(root, known=()):
    """All branches and tags of GitHub, and the pull requests with these numbers. What is gone there goes here too."""
    git("fetch", "--quiet", "--prune", "--no-tags", "origin", f"+refs/heads/*:{REMOTE}*", f"+refs/tags/*:{TAGS}*",
        *(f"+refs/pull/{name}/head:{PULLS}{name}" for name in known), root=root)


def choose_other(root, kind, before=None):
    """A version of this kind, or None to go back. before is the one that was left with back just before."""
    title, listed = {"": ("Branches", branches), TAG: ("Tags", tags), PULL: ("Pull requests", pulls),
                     LOCAL: ("Local branches", local)}[kind]
    said = ""
    try:
        if "asked" not in on_the_net:
            clear_screen()
            print("Looking on GitHub...")
        ask_once(root)
        said = on_the_net.get("late", "") * (kind != TAG)
    except OSError as error:
        said = f"GitHub could not be reached ({error}), so this is from the last time."
    offline, found = "asked" not in on_the_net, listed(root)
    if kind != LOCAL and not offline:
        new = what_is_new(root, kind)
        for name, cells, _ in found:
            cells["New"] = new.get(name.removeprefix(kind), ""), GOOD
    forget_keys()
    pages = [next((part[2] for part in parts_of(next(iter(cells.values()))) if part[2]), "") for _, cells, _ in found]
    place = next((number for number, (name, *_) in enumerate(found) if name == before), None)
    answer = pick(title, found, said=said, at=place or 0, pages=pages, forward=place)
    return None if answer is None else found[answer][0]


# ---------------------------------------------------------------- what is new

# What was seen before the menu was opened: "commit", that of main, and {name: commit} for "branch", "tag" and "pull request".
# So what is new stays marked for as long as the menu is open, and after that, it was seen.
at_first = {}


def list_name(kind):
    return kind.strip() or "branch"


def there_now(root, kind):
    """{name: commit} of the branches, tags or pull requests, or None if nobody knows."""
    if kind == PULL:
        return {name: pull["head"]["sha"] for name, pull in open_pulls().items()} if "pulls" in on_the_net else None
    refs, more = (TAGS, ()) if kind == TAG else (REMOTE, (f"--no-merged={REMOTE}main",))
    lines = git("for-each-ref", *more, "--format=%(objectname) %(refname)", refs, root=root).splitlines()
    return {name.removeprefix(refs): commit for commit, name in (line.split(" ", 1) for line in lines)}


def read_seen(root):
    try:
        found = json.loads((root / BRANCHES / SEEN).read_text(encoding="utf-8"))
        return {name: what for name, what in found.items() if isinstance(what, str if name == "commit" else dict)}
    except (OSError, ValueError, AttributeError):
        return {}


def everything_is_seen(root):
    """For the next time that the menu is opened. As soon as GitHub answered, because a terminal can be closed at any time."""
    if "asked" not in on_the_net or "saved" in on_the_net:
        return
    on_the_net["saved"] = True
    try:
        now = {list_name(kind): there_now(root, kind) for kind in ("", TAG, PULL)}
        now = {name: what for name, what in now.items() if what is not None}
        for name, what in now.items():
            at_first.setdefault(name, dict(what))           # the first time, everything would be new
        now["commit"] = git("rev-parse", REMOTE + "main", root=root).strip()
        (root / BRANCHES).mkdir(exist_ok=True)
        (root / BRANCHES / SEEN).write_text(json.dumps({**read_seen(root), **now}), encoding="utf-8")
    except OSError:
        pass                    # then it is new the next time too


def updated(root):
    """How long ago GitHub answered the last time, also before this start of the menu, or an empty text."""
    try:
        minutes = int(time.time() - (root / BRANCHES / SEEN).stat().st_mtime) // 60
    except OSError:
        return ""
    count, unit = next((minutes // size, unit) for size, unit in ((1440, "day"), (60, "hour"), (1, "minute"))
                       if minutes >= size or size == 1)
    return f"{count} {unit}{'s' * (count != 1)} ago" if minutes > 0 else "just now"


def what_is_new(root, kind):
    """{name: "new" or "changed"} of the branches, tags or pull requests."""
    known, now = at_first.get(list_name(kind)), there_now(root, kind)
    if known is None or now is None:
        return {}
    return {one: "changed" if one in known else "new" for one, commit in now.items() if known.get(one) != commit}


def not_new_any_more(root, version):
    """For a branch, tag or pull request that is started. For the newest version, see new_commits()."""
    kind = kind_of(version)
    if version and kind != LOCAL and list_name(kind) in at_first:
        at_first[list_name(kind)][version.removeprefix(kind)] = git("rev-parse", ref_of(version), root=root).strip()


def behind_github(root):
    """How many local branches lack commits that are on GitHub."""
    def commits_of(refs):
        lines = git("for-each-ref", "--format=%(objectname) %(refname)", refs, root=root).splitlines()
        return {name.removeprefix(refs): commit for commit, name in (line.split(" ", 1) for line in lines)}
    there = commits_of(REMOTE)
    other = [(commit, there[name]) for name, commit in commits_of("refs/heads/").items() if there.get(name, commit) != commit]
    return sum(behind > 0 for _, behind in together(lambda two: distance(root, *two), other))


def notices(root):
    """{key of the first screen: what is new there}"""
    def look(name):
        try:
            if name == "1":
                count = len(new_commits(root))
                return f"{count} new commit{'s' * (count != 1)}" if count else ""
            if name == "5":
                count = behind_github(root)
                return f"{count} behind GitHub" if count else ""
            new = list(what_is_new(root, {"2": "", "3": TAG, "4": PULL}[name]).values())
            return ", ".join(f"{new.count(what)} {what}" for what in ("new", "changed") if what in new)
        except OSError:             # such as that main was never fetched
            return ""
    return dict(zip("12345", together(look, "12345"), strict=True))


# ---------------------------------------------------------------- the temp data there is

def size_of(data):
    """Without the shared speech models, which are only linked."""
    total = 0
    for place, folders, names in os.walk(data):
        folders[:] = [name for name in folders if not (Path(place) / name).is_symlink() and not is_junction(Path(place) / name)]
        total += sum(os.lstat(os.path.join(place, name)).st_size for name in names)
    return f"{total / 1e9:.1f} GB" if total >= 1e9 else f"{total / 1e6:.1f} MB"


def kept(root):
    """[(version, its folder)] of what D can delete, the newest version first. That one only has temp data there."""
    place = root / BRANCHES
    if not place.is_dir():
        return []
    newest = temp_data(root, "")
    return [("", newest)] * newest.is_dir() + [(unquote(one.name), one) for one in sorted(place.iterdir()) if is_ours(one)]


def finished(root):
    """{version: why it is finished, for a table} of those that D can delete. What GitHub said last decides."""
    def look(version):
        kind = kind_of(version)
        if not version or kind == TAG or place_of(root, version):
            return ""
        try:
            git("rev-parse", "--verify", "--quiet", ref_of(version), root=root)
        except GitFailed:
            return ("closed", CLOSED) if kind == PULL else ("deleted", BAD)
        try:
            return "" if distance(root, ref_of(version), REMOTE + "main")[0] else ("merged", MERGED)
        except OSError:
            return ""
    versions = [] if why_no_git(root) else [version for version, _ in kept(root)]
    return {version: why for version, why in zip(versions, together(look, versions), strict=True) if why}


def delete_temp(root):
    """With the code of the versions, which only takes a moment to get again."""
    said = ""
    while True:
        old = finished(root)
        found = sorted(kept(root), key=lambda one: one[0] not in old)
        rows = [(version, {"Temp data of": (label(version), NAMES), "Size": (size_of(folder), OTHERS),
                           "Last used": (last_used(temp_data(root, version)) or "not yet", DATES),
                           "State": old.get(version, "")}, "") for version, folder in found]
        more = [("f", f"Delete finished ({len(old)})")] * bool(old) + [("d", "Delete all")] * (len(found) > 1)
        answer = pick("Delete temp data", rows, more, said, apart=False)
        said = ""
        if answer is None:
            return
        gone = found if answer == "d" else [one for one in found if one[0] in old] if answer == "f" else [found[answer]]
        if not choose("Delete this temp data?", [("1", paint("Delete", BAD))], place=None,
                      said="\n".join(label(version) for version, _ in gone)):
            continue
        clear_screen()
        print("Deleting...")
        problems = []
        for version, folder in gone:
            try:
                if version:
                    remove(root, folder)
                elif in_use(folder):
                    raise Problem("The app is still open with the temp data of the newest version. Close it first.")
                else:
                    clear(root, folder)
            except (Problem, OSError) as problem:
                problems.append(str(problem))
        said = "\n".join(problems)
        forget_keys()


# ---------------------------------------------------------------- the dev data

def copy_real(root, dev):
    """Puts a copy of the real data in place of the dev data. Not the back-ups, and not the speech models, which are shared."""
    real, unfinished = real_data(root), dev.with_name(dev.name + " unfinished")
    if not real.is_dir():
        raise Problem("There is no real data yet.")

    def left_out(folder, names):
        # What a database keeps beside it while it is open belongs to the original, and would damage the copy.
        return {name for name in names if name.endswith(("-journal", "-wal", "-shm")) or Path(folder) == real and (
            name in (*LEFT_OUT, MODELS) or name.startswith(BACKUP))}
    clear(root, unfinished)
    shutil.copytree(real, unfinished, ignore=left_out, copy_function=copy_file)
    clear(root, dev)
    os.rename(unfinished, dev)


def dev_data(root):
    """Wipes the dev data, or replaces it."""
    dev, said = root / BRANCHES / DEV, ""
    while True:
        there = last_used(dev)
        state = f"Last used {there}, {size_of(dev)}" if there else "Empty"
        answer = choose("Dev data", [("1", "Wipe"), ("2", "Copy from real data")], said="\n".join(filter(None, (said, state))),
                        place=None)
        if not answer:
            return
        said = ""
        question = "Wipe the dev data?" if answer == "1" else "Replace the dev data with a copy of the real data?"
        if there and not choose(question, [("1", paint("Wipe" if answer == "1" else "Replace", BAD))], said=state,
                                    place=None):
            continue
        clear_screen()
        print("Wiping..." if answer == "1" else "Copying...")
        try:
            if in_use(dev):
                raise Problem("The app is open with the dev data. Close it first.")
            if answer == "1":
                clear(root, dev)
            else:
                (root / BRANCHES).mkdir(exist_ok=True)
                copy_real(root, dev)
        except (Problem, OSError, shutil.Error) as problem:
            said = str(problem)
        forget_keys()


# ---------------------------------------------------------------- the start

def prepare(root, version="", again=""):
    """(the folder of the code, what the app is told), after the question about the data, or None to go back."""
    running = is_open(root, version)
    if version:
        folder = folder_of(root, version)
        if folder.exists() and not is_ours(folder):
            raise Problem(f"{folder} was not made by the start menu, so it is not used and not changed.")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / MARKER).write_text(MARK, encoding="utf-8", newline="\n")
    (root / BRANCHES).mkdir(exist_ok=True)
    if not (chosen := data_for(root, version, again)):
        # Nothing was started, so there is nothing for D to delete either.
        if version and [path.name for path in folder.iterdir()] == [MARKER]:
            shutil.rmtree(folder)
        return None
    answer, kind, data = chosen
    code, remark = (code_of_other(root, version, running), "") if version else code_of_newest(root, running)
    ffmpeg = about_ffmpeg(root, code)
    # Then the app shows its welcome.
    is_new = kind == TEMP or kind == REAL and not (data / "settings.ini").exists()
    if kind != TEMP:
        (root / BRANCHES / LAST.format(kind)).write_text(version, encoding="utf-8", newline="\n")
    word = {REAL: "your real data", DEV: "the dev data", TEMP: "temp data"}[kind]
    about = f"This is the code in this folder, with {word}." if version == FOLDER and why_no_git(root) else \
        f"This is {named(version) if kind_of(version) else f'the branch {version}'}, with {word}." if version else \
        f"This is the newest version, with {word}." if kind != REAL else ""
    commit = "" if why_no_git(root) else git("rev-parse", "--short=7", "HEAD", root=code).strip()
    if commit and version.startswith(LOCAL) and changes(code):
        commit += " with changes"
    not_new_any_more(root, version)
    one = {"version": version, "data": answer, "when": time.strftime(TIME)}
    before = [other for other in last_starts(root) if (other["version"], other["data"]) != (version, answer)]
    (root / BRANCHES / AGAIN).write_text(json.dumps([one, *before[:19]]), encoding="utf-8")
    return code, {"AUDIOTHECARY_DATA": str(data), "AUDIOTHECARY_BIN": str(root / "bin"),
                  "AUDIOTHECARY_NEWEST": f"{named(version)} {commit}".strip(), "AUDIOTHECARY_FRESH": "1" if is_new else "",
                  "AUDIOTHECARY_NOTE": " ".join(filter(None, (about, remark, ffmpeg)))}


def last_starts(root):
    """[{"version", "data", "when"}], as prepare() wrote them, the last one first. Each version is there once with each data."""
    try:
        found = json.loads((root / BRANCHES / AGAIN).read_text(encoding="utf-8"))
        return [one for one in (found if isinstance(found, list) else [found])
                if one["data"] in DATA and isinstance(one["version"], str) and one["when"]]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def pid_of(data):
    """The number of the process that has this data folder open, or None. The app writes it into its lock."""
    try:
        pid = int((data / "app.lock").read_text(encoding="utf-8", errors="replace").split("\n")[0])
        if sys.platform == "win32":
            return pid if is_locked(data) else None
        os.kill(pid, 0)             # only asks whether it is there. is_locked() would take the lock for a moment
        return pid
    except PermissionError:
        return pid                  # of another user
    except (OSError, ValueError):
        return None


def running(root):
    """[{"version", "data", "when", "folder", "pid"}] of the apps that are open with one of the data folders here."""
    found = []

    def add(version, kind, folder):
        if pid := pid_of(folder):
            when = (folder / "app.lock").stat().st_mtime
            found.append({"version": version, "data": kind, "folder": folder, "pid": pid,
                          "when": time.strftime(TIME, time.localtime(when))})
    try:
        for version in ("", *(version for version, _ in kept(root) if version)):
            last = next((one["data"] for one in last_starts(root) if one["version"] == version
                         and one["data"] in ("temp data", BARE)), "temp data")
            add(version, last, temp_data(root, version))
        for kind, name, folder in ((DEV, "dev data", root / BRANCHES / DEV), (REAL, REAL, real_data(root))):
            wrote = root / BRANCHES / LAST.format(kind)
            # An app that this menu did not start can have the real data too, such as the installed one.
            ours = pid_of(folder) and wrote.is_file() and \
                -5 < (folder / "app.lock").stat().st_mtime - wrote.stat().st_mtime < 900
            add(last_user(root, kind) if ours else None, name, folder)
    except (OSError, Problem):
        pass                        # such as that it was closed just now
    return found


def recent(root, count):
    """The last starts, and all that are running, also if they are older or this menu did not start them."""
    open_now, found = running(root), []
    for one in last_starts(root):
        same = next((app for app in open_now if (app["version"], app["data"]) == (one["version"], one["data"])), None)
        if same:
            open_now.remove(same)
        found.append({**(same or {}), **one})
    found = sorted([*found, *open_now], key=lambda one: one["when"], reverse=True)
    return [one for number, one in enumerate(found) if number < count or "pid" in one]


def recent_choices(ones):
    """(the choices, the line above them) for the first screen. Only the first one has a key."""
    names = [label(one["version"]) if one["version"] is not None else "Another app" for one in ones]
    columns = shutil.get_terminal_size((120, 30)).columns - 6
    data = max(len(one["data"]) for one in ones)
    whens = columns - data - 32 >= 16               # a narrow window has no place for the time
    room = max(12, min(max(map(width, names)), columns - data - 13 - 19 * whens))
    choices = []
    for number, (one, name) in enumerate(zip(ones, names, strict=True)):
        name, kind = shortened(name, room), data_text(one["data"])
        choices.append((f"l{number or ''}", "".join([
            paint(name, NAMES), " " * (room - width(name)), "   ", kind[:1].upper(), kind[1:], " " * (data - len(one["data"])),
            f"   {paint(one['when'], DATES)}" * whens, "   " + paint("running", GOOD) if "pid" in one else ""])))
    return choices, f"{'Last started':<{room}}   {'Data':<{data}}" + "   Time" * whens


def close_app(root, one):
    """Closes a running app like its own button does, so that it saves the list and can ask something. By force only after
    another question. Gives what did not work, or an empty text."""
    name = label(one["version"]) if one["version"] is not None else "the app"
    about = f"{name}, {one['data']}, since {one['when']}"

    def is_there(for_sure=False):
        """For sure, before it gets a signal, because another program can have the number of one that is gone."""
        return pid_of(one["folder"]) == one["pid"] and (not for_sure or is_locked(one["folder"]))

    def is_gone(seconds):
        clear_screen()
        print("Closing...")
        return wait_for(lambda: not is_there(), seconds)
    if not choose("Close this app?", [("1", paint("Close", BAD))], said=about, place=None) or not is_there(True):
        return ""
    try:
        if ask_to_close(one["pid"]) and is_gone(6):
            return ""
        forget_keys()
        about += "\nIt is still open. Maybe it asks something in its window. By force, it saves nothing."
        if not choose("Force it to close?", [("1", paint("Force", BAD))], said=about, place=None) or not is_there(True):
            return ""
        started[:] = [app for app in started if app["name"] != (one["version"], one["data"])]       # it ends with an error
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(one["pid"])], capture_output=True, timeout=20, **QUIET)
        elif os.getpgid(one["pid"]) == one["pid"]:
            os.killpg(one["pid"], signal.SIGKILL)           # with what it started, such as ffmpeg
        else:
            os.kill(one["pid"], signal.SIGKILL)
        return "" if is_gone(6) else f"{name} could not be closed."
    except (OSError, subprocess.SubprocessError) as error:
        return f"{name} could not be closed: {error}"


def ask_to_close(pid):
    """Whether it could be asked. On Linux, the app closes its window at this signal, but a version from before that would end
    at once and save nothing."""
    if sys.platform == "win32":
        return close_windows(pid)
    caught = re.search(r"^SigCgt:\s*(\w+)", Path(f"/proc/{pid}/status").read_text(encoding="utf-8"), re.MULTILINE)
    if not caught or not int(caught[1], 16) >> signal.SIGUSR1 - 1 & 1:
        return False
    os.kill(pid, signal.SIGUSR1)
    return True


def close_windows(pid):
    """Tells the windows of a process to close, like a click on their button. taskkill does not reach those of Qt. A dialog that
    is open belongs to another window, so it stays, and with it the app. Whether there was one to tell."""
    import ctypes
    from ctypes import wintypes
    user, found = ctypes.WinDLL("user32"), []
    user.GetWindow.restype = wintypes.HWND

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(window, _):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(wintypes.HWND(window), ctypes.byref(owner))
        window = wintypes.HWND(window)
        # Qt also has windows without a title, which only it uses. 4 asks for the owner, which a dialog has.
        if owner.value == pid and user.IsWindowVisible(window) and user.GetWindowTextLengthW(window) \
                and not user.GetWindow(window, 4):
            found.append(window)
        return True
    user.EnumWindows(look, 0)
    for window in found:
        user.PostMessageW(window, 0x10, 0, 0)            # WM_CLOSE
    return bool(found)


class Watch:
    """Ends for key() when GitHub answered, when an app was opened or closed, or when the time beside R has changed."""

    def __init__(self, root, news):
        self.root, self.news, self.checked, self.apps = root, news, time.monotonic(), self.look(root)
        self.updated = updated(root)

    @staticmethod
    def look(root):
        return [(one["folder"], one["pid"]) for one in running(root)]

    def is_alive(self):
        if self.news and not self.news.is_alive():
            return False
        if time.monotonic() - self.checked < 1:
            return True
        self.checked = time.monotonic()
        return all(app["process"].poll() is None for app in started) and self.look(self.root) == self.apps \
            and updated(self.root) == self.updated


def start_again(root, last):
    """(what to start or None, why not), with the newest code of the same version."""
    version, kind = last["version"], kind_of(last["version"])
    if version and not place_of(root, version):
        clear_screen()
        if kind != LOCAL:
            print("Looking on GitHub...")
            try:
                if kind == PULL:
                    git("fetch", "--quiet", "--no-tags", "origin",
                        f"+refs/pull/{version.removeprefix(PULL)}/head:{ref_of(version)}", root=root)
                else:
                    fetch(root)
            except OSError:
                pass            # then with what was there the last time
        try:
            git("rev-parse", "--verify", "--quiet", ref_of(version), root=root)
        except OSError:
            return None, f"{label(version)} is not there any more."
    return prepare(root, version, last["data"]), ""


def look_for_news(root):
    """A thread that asks GitHub for the newest version and what is finished, while the first screen is there already."""
    def look():
        try:
            ask_once(root)
        except (OSError, Problem):
            pass                # then the screen stays as it is
    thread = threading.Thread(target=look, daemon=True)
    thread.start()
    return thread


def menu(root, again=False, said=""):
    """What to start, or None to start nothing. With again, it was open already, and said is what went wrong."""
    kinds, why = {"2": "", "3": TAG, "4": PULL, "5": LOCAL}, why_no_git(root)
    if not again:
        on_the_net.clear()
        at_first.clear()
        at_first.update(read_seen(root))
    # Without a person at the keys, nothing on the screen would change.
    watched = sys.stdin.isatty()
    news = look_for_news(root) if watched and not why and not again else None
    place = [0]             # of the highlight, so that it is still there after another screen
    left = None             # the choice whose menu was left with back
    names, refreshed = [], False

    def noticed(text, notice, color):
        """What is new, below each other for all choices."""
        return f"{text:<20}{paint(notice, color)}" if notice else text
    while True:
        everything_is_seen(root)
        watch = Watch(root, news) if watched else None
        new, ended = ({}, {}) if why else together(lambda look: look(root), (notices, finished))
        choices = [("1", "This folder")] if why else [
            *((name, noticed(text, new[name], CAREFUL if name == "5" else GOOD)) for name, text in
              zip("12345", ("Newest", "Branch", "Tag", "Pull request", "Local"), strict=True)), ("c", "Commits")]
        states, above = [state for state, _ in ended.values()], ""
        old = ", ".join(f"{states.count(state)} {state}" for state in ("merged", "closed", "deleted") if state in states)
        choices += [("s", "Shortcuts"), ("e", "Dev data"),
                    ("d", noticed("Delete temp data", old, CAREFUL))]
        # On top, so that Enter alone starts the last one again. The rest of the screen takes 19 lines.
        if ones := recent(root, max(1, min(5, shutil.get_terminal_size((120, 30)).lines - 19))):
            rows, above = recent_choices(ones)
            choices = rows + choices
        if names and place[0]:          # there can be more or less above it now
            place[0] = next((number for number, (name, _) in enumerate(choices) if name == names[place[0]]), 0)
        names = [name for name, _ in choices]
        said = "\n".join(filter(None, (said, *failed())))
        refresh = "Refresh from GitHub" + paint(f"  {updated(root)}", TEXTS)
        answer = choose("Audiothecary", choices, back=CLOSE, said=said or why, news=watch, place=place, forward=left,
                        more=() if why else [("r", refresh, not news)], above=above)
        if answer == CHANGED:
            if news and not news.is_alive():
                news = None
                if refreshed:           # then somebody waits for it
                    said = on_the_net.get("late", "") if "asked" in on_the_net else "GitHub could not be reached."
            continue
        said = ""
        if not answer:
            return None
        if answer == "r":
            on_the_net.clear()
            news, refreshed = look_for_news(root), True
            if not watched:
                news.join()
                news = None
            continue
        one = ones[int(answer[1:] or 0)] if answer[0] == "l" else None
        if one and "pid" in one:
            said = close_app(root, one)
            continue
        if news and answer not in "se":
            if news.is_alive():
                clear_screen()
                print("Looking on GitHub...")
            news.join()         # two at once would be in each other's way
            news = None
        left = None if one else answer          # a last one can start the app without another question
        if answer in "csed":
            {"c": show_commits, "s": shortcuts, "e": dev_data, "d": delete_temp}[answer](root)
            continue
        if one:
            chosen, said = start_again(root, one)
            if chosen:
                return chosen
            continue
        only = (FOLDER if why else "") if answer == "1" else None
        # V at the data goes back to the list, and V there to the first screen.
        version = None
        while (version := choose_other(root, kinds[answer], version) if only is None else only) is not None:
            if chosen := prepare(root, version):
                return chosen
            if only is not None:
                break


# ---------------------------------------------------------------- the commits

def new_commits(root, all_of_them=False):
    """Those of main that are new, by their full names. Not those that the newest version was started with already, but with
    all_of_them, those too, so that somebody who started it can still see what to try."""
    code = root / NEWEST
    try:
        started_with = git("rev-parse", "HEAD", root=code).strip() if (code / ".git").exists() else ""
        if not (before := at_first.get("commit") or started_with):
            return set()
        at_first["commit"] = before
        without = [before] + [started_with] * bool(started_with and not all_of_them)
        return set(git("rev-list", REMOTE + "main", *("^" + commit for commit in without), root=root).split())
    except OSError:             # such as that main was never fetched
        return set()


def show_commits(root):
    """All of main, to go through with the arrows. Below them is the whole text of the one that is chosen."""
    try:
        said = git("log", "--format=%H%x1f%cd%x1f%s%x1f%b%x1e", f"--date={WHEN}", REMOTE + "main", root=root)
    except OSError as error:
        choose("Commits", [], said=str(error))
        return
    found, new = [line.strip("\n").split("\x1f") for line in said.split("\x1e") if line.strip()], new_commits(root, True)
    rows = [(commit, {"Commit": (commit[:7], COMMITS, link(root, "commit", commit)), "Date": (when, DATES),
                      "New": ("new" if commit in new else "", GOOD), REST: plain(subject)}, "")
            for commit, when, subject, _ in found]
    pages, at, said = [link(root, "commit", commit) for commit, *_ in rows], 0, ""
    while (at := pick("Commits", rows, said=said, at=at, apart=False, numbers=False, pages=pages,
                      below=lambda place: found[place][3])) is not None:
        said = open_page(pages[at])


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
    said, answer = "", 0
    while True:
        places = shortcut_places(root)
        rows = [(name, {"Shortcut": (name, NAMES), "State": ("added", GOOD) if is_shortcut(path) else "not added"}, "")
                for name, path in places]
        answer = pick(f"Shortcuts: {SHORTCUT}", rows, said=said, at=answer, apart=False)
        if answer is None:
            return
        path, said = places[answer][1], ""
        try:
            if is_shortcut(path):
                path.unlink()
            elif path.exists():
                said = f"{path} was not made by this menu, so it stays as it is."
            else:
                write_shortcut(root, path)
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

started = []            # what this menu started: "process", "name" as (version, data), and "said", a file with its errors


def launch(code, told, given=(), name=("", "")):
    """Opens the app, and does not wait until it closes."""
    python = Path(sys.executable).with_name("pythonw.exe")
    command, env = [str(python if python.exists() else sys.executable), str(code / "app.py"), *given], {**os.environ, **told}
    if sys.platform == "win32":
        app = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        started.append({"process": app, "name": name, "said": None})
        return
    said = tempfile.TemporaryFile()
    # In a session of its own, so that it stays when the terminal closes.
    app = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=said,
                           start_new_session=True)
    started.append({"process": app, "name": name, "said": said})


def failed():
    """What to say about apps that this menu started and that ended with an error. A Linux can lack a library that the window
    needs, and then the app only says so here."""
    found = []
    for app in started[:]:
        if (code := app["process"].poll()) is None:
            continue
        started.remove(app)
        text = ""
        if app["said"]:
            app["said"].seek(0)
            text = "\n".join(app["said"].read().decode(errors="replace").strip()[-1500:].splitlines()[-6:])
            app["said"].close()
        if code:
            found.append(f"{label(app['name'][0])}, {app['name'][1]}, ended with an error ({code})." + f"\n{text}" * bool(text))
    return found


def main():
    sys.stdout.reconfigure(errors="replace")        # a title can have a letter that the window cannot show
    if sys.platform != "win32":
        try:
            keep_out_of_menu()
        except (ImportError, OSError) as error:         # the menu works without
            print(f"The entry for the desktop could not be written: {error}", file=sys.stderr)
    given, said, again, stays = sys.argv[1:], "", False, sys.stdin.isatty()
    try:
        with keys_of_linux():
            while True:
                mouse["used"] = False
                try:
                    if not (chosen := menu(ROOT, again, said)):
                        print()
                        return 0
                    last = last_starts(ROOT)[0]
                    launch(*chosen, given, (last["version"], last["data"]))
                    given, said = [], ""            # books that came along only go to the first app
                except (Problem, OSError) as error:
                    if not stays or isinstance(error, NoKeys) or not mouse["used"]:         # it would go on forever
                        raise
                    said = str(error)
                if not stays:
                    if sys.platform != "win32" and started:
                        wait_for(lambda: started[0]["process"].poll() is not None, 3)
                    if problems := failed():
                        raise Problem("\n".join(problems))
                    return 0
                again = True
    except (Problem, OSError) as error:
        print(f"\nThe app could not be started.\n{error}")
        return 1
    except KeyboardInterrupt:
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
