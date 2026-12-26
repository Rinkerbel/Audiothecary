"""Remembers which edits are in the converted files, so that the list only marks what is different from those."""

import hashlib
import json
import os
from pathlib import Path

from converter.books.edits import EditStore


def _sum(content):
    return hashlib.sha256(content).hexdigest()[:24]


def _chapters(chapters):
    return _sum(json.dumps(chapters).encode())


def _times(chapters):
    return _sum(json.dumps([start for start, _ in chapters]).encode())


class WrittenStore:
    """Only has books that were edited. For the others, the file itself says what was written."""

    def __init__(self, folder):
        self.file = Path(folder) / "written.json"
        try:
            self.books = dict(json.loads(self.file.read_text(encoding="utf-8")))
        except (OSError, TypeError, ValueError):
            self.books = {}

    def remember(self, book, target):
        """What this book has now is in the converted file."""
        key, before = EditStore.key(book), book.original_tags()
        entry = {"size": book.size, "target": str(target), "cover": book.new_cover and _sum(book.new_cover),
                 "chapters": _chapters(book.chapters), "times": _times(book.chapters),
                 "set": {name: values for name, values in book.tags.items() if before.get(name) != values},
                 "removed": [name for name in before if name not in book.tags]} if book.is_edited() else None
        if entry is not None and book.new_cover == b"":
            entry["cover"] = ""
        if self.books.get(key) == entry:
            return
        if entry:
            self.books[key] = entry
        else:
            del self.books[key]
        self._save()

    def move(self, old_key, new_key, old, new):
        """A file has another name now: that of a book, whose keys these are, or one that was converted."""
        if entry := self.books.pop(old_key, None):
            self.books[new_key] = entry
        moved, place = [], os.path.normcase(old)
        for one in self.books.values():
            if isinstance(one, dict) and os.path.normcase(str(one.get("target", ""))) == place:
                one["target"] = str(new)
                moved.append(one)
        if entry or moved:
            self._save()

    def _save(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.file.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.books, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, self.file)

    def same_times(self, book, target):
        """Whether the converted file surely has the chapters at the same times as the book has them now."""
        entry = self.books.get(EditStore.key(book))
        if not entry:           # it was converted without edits
            return _times(book.chapters) == _times(book.file_chapters)
        try:
            return (entry["size"] == book.size and os.path.normcase(entry["target"]) == os.path.normcase(target)
                    and (entry["chapters"] == _chapters(book.chapters) or entry.get("times") == _times(book.chapters)))
        except (AttributeError, KeyError, TypeError):
            return False

    def of(self, book, target):
        """The tags, cover and chapters that the converted file has, as in Row.edits(), or None."""
        entry = self.books.get(EditStore.key(book))
        try:
            if not entry or entry["size"] != book.size or os.path.normcase(entry["target"]) != os.path.normcase(target):
                return None
            tags = {**book.original_tags(), **{name: list(values) for name, values in entry["set"].items()}}
            for name in entry["removed"]:
                tags.pop(name, None)
            # Of another picture or other chapters, it is only known that they are different.
            cover = entry["cover"] and (book.new_cover if book.new_cover and _sum(book.new_cover) == entry["cover"] else b"?")
            return (tags, b"" if cover == "" else cover,
                    list(book.chapters) if _chapters(book.chapters) == entry["chapters"] else None)
        except (AttributeError, KeyError, TypeError):
            return None
