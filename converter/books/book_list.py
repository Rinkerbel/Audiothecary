"""Remembers the list of books between starts, with what was read from their files."""

import json
import os
import shutil
from pathlib import Path

from converter.audio import engine, joining
from converter.audio.engine import Book

VERSION = 1

# What reading a file gives. With it, the book can be shown without its file.
FACTS = ("size", "modified", "duration", "codec", "bitrate", "channels", "channel_layout",
         "sample_rate", "profile", "container", "offset", "track_language", "file_tags",
         "file_chapters", "file_has_cover", "file_cover_size", "made_here")


def _save(file):
    return {"path": str(file.path), "real": str(engine.real(file.path)), "subfolder": str(file.subfolder),
            **{name: getattr(file, name) for name in FACTS}}


def _load(facts):
    book = Book(Path(facts["path"]), Path(facts["subfolder"]),
                chapters=[(float(start), str(name)) for start, name in facts["file_chapters"]])
    for name in FACTS:
        if name != "file_chapters":
            # Lists of version 1.6 and older do not have the last one.
            setattr(book, name, facts.get(name, False) if name == "made_here" else facts[name])
    book.has_cover = book.file_has_cover
    book.tags = {name: list(values) for name, values in book.file_tags.items()}
    engine._fill_in(book)
    engine.is_known_as(book.path, facts["real"])
    return book


def _picture(entry):
    if not entry["picture"]:
        return None, 0
    path, size = entry["picture"]
    return Path(path), int(size)


class ListStore:
    def __init__(self, folder):
        self.file, self.written = Path(folder) / "book-list.json", None

    def save(self, books):
        """Edits are not here, because edits.json has them."""
        text = json.dumps({"version": VERSION, "books": [
            {"files": [_save(file) for file in book.files or [book]],
             "chapters": book.chapters_from if book.files else None,
             "picture": [str(book.cover_file), book.file_cover_size] if book.cover_file else None}
            for book in books]}, ensure_ascii=False)
        if text == self.written:
            return
        self.file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.file.with_suffix(".tmp")
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, self.file)
        self.written = text

    def load(self):
        """The books in their order, and how many could not be understood.

        If there are such, the file is also kept under another name.
        """
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8"))
            entries = list(saved["books"]) if saved["version"] == VERSION else [None]
        except FileNotFoundError:
            return [], 0
        except (OSError, ValueError, KeyError, TypeError):
            entries = [None]
        found, bad = [], 0
        for entry in entries:
            try:
                files = [_load(facts) for facts in entry["files"]]
                found.append(files[0] if entry["chapters"] is None
                             else joining.join(files, entry["chapters"], _picture(entry)))
            except (KeyError, TypeError, ValueError, AttributeError, IndexError):
                bad += 1
        if bad:
            try:
                shutil.copyfile(self.file, self.file.with_name("book-list-old.json"))
            except OSError:
                pass
        return found, bad


def is_connected(path, drives):
    """Whether the drive or network folder of a file is there. drives keeps the answers, because
    each of them can take long."""
    if path.anchor not in drives:
        try:
            os.stat(path.anchor or ".")
            drives[path.anchor] = True
        except PermissionError:
            drives[path.anchor] = True
        except OSError:
            drives[path.anchor] = False
    return drives[path.anchor]


def look(book, drives=None):
    """The files of a book that are gone, and those that are different from when they were read."""
    gone, changed, drives = [], [], {} if drives is None else drives
    for file in book.files or [book]:
        if not is_connected(file.path, drives):
            gone.append(file.path)
            continue
        try:
            facts = file.path.stat()
        except PermissionError:
            continue            # it is there, and converting says what is wrong
        except OSError:
            gone.append(file.path)
            continue
        if (facts.st_size, facts.st_mtime_ns) != (file.size, file.modified):
            changed.append(file.path)
    return gone, changed


def read_again(book, tools):
    """The same book as its files are now."""
    if not book.files:
        return engine.read_book(book.path, tools, book.subfolder)
    return joining.join([engine.read_book(file.path, tools, file.subfolder) for file in book.files],
                        book.chapters_from)
