"""Gives files names from the tags of their books. An existing file is never replaced. No window code in here."""

import codecs
import os
import re
import sys
import threading
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from converter.audio import engine
from converter.books import naming

# Files that belong to a book if they have its name. All others, such as cover.jpg and e-books, keep theirs.
SIDES = (".cue", ".jpg", ".jpeg", ".png", ".json", ".metadata.json", ".opf", ".txt", ".nfo")


_one_at_a_time = threading.Lock()       # books that are updated together can be in the same folder, see _change_cues


@dataclass(eq=False)
class Item:
    """A file that Update files writes. keeps is what stays at the end of its name."""
    book: engine.Book
    path: Path
    keeps: str = ""
    replaced: tuple = ()        # the names of its originals, if the file at path takes their place


@dataclass(eq=False)
class Rename:
    item: Item
    moves: list = field(default_factory=list)       # (path now, path then), that of the book first
    why: str = ""           # why it keeps its name
    clash: tuple = ()       # the name that it cannot get, and that in a few words

    @property
    def path(self):
        """Where the book is after it."""
        return self.moves[0][1] if self.moves else self.item.path


def _key(name):
    """Names that only differ in upper and lower case are the same file for Windows and for most phones."""
    return unicodedata.normalize("NFC", name).casefold()


def look(items):
    """The names in the folders of these files, by folder. This asks the disk."""
    found = {}
    for item in items:
        folder = item.path.parent
        if folder not in found:
            found[folder] = os.listdir(folder)
    return found


def _sides(path, names, replaced=()):
    """The files that have the name of this one. If another audiobook has it too, nobody knows whose they are."""
    stem, own = _key(path.stem), {_key(name) for name in (path.name, *replaced)}
    if any(_key(Path(name).stem) == stem and Path(name).suffix.lower() in engine.EXTENSIONS and _key(name) not in own
           for name in names):
        return []
    wanted = {stem + ending for ending in SIDES}
    return [name for name in names if _key(name) in wanted]


def plan(items, pattern, names, digits=naming.Digits()):
    """A Rename for each of them. names is from look(). A name that is taken, or that two of them would get, is given to
    nobody. digits is a naming.Digits, which knows the other books of a series."""
    found, uses_title = [], "{title}" in pattern.casefold()
    for item in items:
        path, one = item.path, Rename(item)
        found.append(one)
        if uses_title and not item.book.title:
            one.why = "It has no title."
            continue
        new = naming.file_name(pattern, item.book, path.parent, item.keeps + path.suffix, digits)
        if not new:
            one.why = "Its tags give no name."
            continue
        new += item.keeps
        there = {_key(name) for name in names[path.parent]} - {_key(path.name)}
        numbered = re.fullmatch(rf"{re.escape(new.removesuffix(item.keeps))} \(\d+\){re.escape(item.keeps)}", path.stem)
        if numbered and _key(new + path.suffix) in there:
            continue            # it got the number because the name was taken, and it still is
        one.moves = [(path.parent / name, path.parent / (new + name[len(path.stem):]))
                     for name in (path.name, *_sides(path, names[path.parent], item.replaced))]
        if new == path.stem:
            one.moves = []
    wanted = Counter((new.parent, _key(new.name)) for one in found for _, new in one.moves)
    there = {folder: set(map(_key, inside)) for folder, inside in names.items()}
    for one in found:
        own = {_key(old.name) for old, _ in one.moves}
        for _, new in one.moves:
            if wanted[new.parent, _key(new.name)] > 1:
                one.why, one.clash = f"Another book would also be called {new.name}.", (new.name, "Two books would get it")
            elif _key(new.name) in there[new.parent] - own:
                one.why, one.clash = f"There is already a file called {new.name}.", (new.name, "This name is taken")
        if one.why:
            one.moves = []
    return found


def _give_name(old, new):
    """Never replaces a file."""
    if sys.platform != "win32" and _key(old.name) != _key(new.name):
        try:
            os.link(old, new)           # unlike a new name, this never replaces one here
        except FileExistsError:
            raise
        except OSError:                 # a drive without links
            pass
        else:
            os.unlink(old)
            return
    if new.exists() and not (_key(old.name) == _key(new.name) and os.path.samefile(old, new)):
        raise FileExistsError(f"There is already a file called {new.name}.")
    for number in range(20):
        try:
            os.rename(old, new)
            return
        except PermissionError:     # Windows does not allow it while a virus scanner or the app itself still reads the file
            if number == 19:
                raise
            time.sleep(0.1)


def why_not(error):
    """An OSError as a sentence, without the two long paths."""
    return f"{error.strerror or error}".rstrip(".") + "."


def _with_new_name(data, old, new):
    """The bytes of a .cue whose FILE line has the new name, or nothing if it does not name the old one. All else stays."""
    codings = (["utf-16-le"] if data.startswith(codecs.BOM_UTF16_LE) else ["utf-16-be"] if data.startswith(codecs.BOM_UTF16_BE)
               else ["utf-8", "cp1252"])
    for coding in codings:
        try:
            text = data.decode(coding)
        except UnicodeDecodeError:
            continue
        line = re.compile(rf'(^\ufeff?[ \t]*(?i:FILE)[ \t]+)("?){re.escape(old)}\2(?=[ \t\r\n]|$)', re.MULTILINE)
        # Upper and lower case count, so that undoing it gives exactly what was there.
        changed = line.sub(lambda match: f"{match[1]}{match[2]}{new}{match[2]}", text)
        if changed == text:
            return None
        try:
            return changed.encode(coding)
        except UnicodeEncodeError:
            raise OSError("Its .cue file cannot hold the new name.") from None
    return None


def _change_cues(old, new, done):
    """Every .cue in the folder that names the audio file, or other programs would no longer find it. done gets what they
    were."""
    for path in sorted(new.parent.glob("*.[cC][uU][eE]")):
        try:
            if path.stat().st_size > 1_000_000:
                continue
            before = path.read_bytes()
        except FileNotFoundError:       # another program took it away
            continue
        if (after := _with_new_name(before, old.name, new.name)) is not None:
            _write(path, after)
            done.append((path, before))


def _write(path, data):
    part = path.with_name(path.name + ".part")
    try:
        part.write_bytes(data)
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def carry_out(moves):
    """All of them or none, and the .cue files that name the book. Raises OSError. Files besides that of the book may be gone
    in the meantime. Gives what was done."""
    with _one_at_a_time:
        return _carry_out(moves)


def _carry_out(moves):
    done, cues = [], []
    try:
        for number, (old, new) in enumerate(moves):
            if number and not old.exists():
                continue
            _give_name(old, new)
            done.append((old, new))
        _change_cues(*moves[0], cues)
    except OSError:
        for path, before in cues:
            _write(path, before)
        for old, new in reversed(done):
            _give_name(new, old)
        raise
    return done
