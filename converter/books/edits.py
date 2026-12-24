"""Remembers tag and cover edits between starts, because the originals are never changed."""

import hashlib
import json
import os
import re
from pathlib import Path

from converter.audio.engine import JOINED, real


COVERS = "covers"           # the folder for the pictures that edits.json names
_COVER = re.compile(r"cover-[0-9a-f]{24}")


class EditStore:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.covers = self.folder / COVERS
        self.file = self.folder / "edits.json"
        try:
            self.edits = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.edits = {}
        self.moved = self._move_covers()

    def _move_covers(self):
        """Older versions put the covers next to edits.json. Gives how many could be moved.

        One that could not be moved is still found there.
        """
        moved = 0
        for path in self._pictures(self.folder):
            try:
                self.covers.mkdir(exist_ok=True)
                os.replace(path, self.covers / path.name)
                moved += 1
            except OSError:
                pass
        return moved

    @staticmethod
    def _pictures(folder):
        return [path for path in folder.glob("cover-*") if _COVER.fullmatch(path.name)]

    def _cover(self, name):
        path = self.covers / name
        return path if path.exists() else self.folder / name

    @staticmethod
    def key(book):
        if book.files:
            first = min(book.originals, key=str)
            return os.path.normcase(real(first)) + os.path.normcase(JOINED)
        return os.path.normcase(real(book.path))

    def apply(self, book):
        """Bring back the edits of a book that was just read."""
        edit = self.edits.get(self.key(book))
        # Another size means that another file has this name now.
        if not edit or edit["size"] != book.size:
            return
        book.tags.update({name: list(values) for name, values in edit["set"].items()})
        for name in edit["removed"]:
            book.tags.pop(name, None)
        # An empty list says that all were removed.
        if (times := edit.get("new_chapters")) is not None:
            try:
                book.set_chapters([tuple(chapter) for chapter in times])
            except ValueError:
                pass
        names = edit.get("chapters")
        if names and len(names) == len(book.chapters):
            book.set_chapter_names(names)
        # What listening was not sure about. Older versions did not write it.
        book.unsure = {start: why for start, why in edit.get("unsure", ())}
        book.lost = tuple(edit.get("lost", ("", 0)))
        if edit["cover"] is not None:
            try:
                book.set_cover(self._cover(edit["cover"]).read_bytes() if edit["cover"] else b"")
            except OSError:
                pass    # the picture is gone, so keep the one in the file

    def knows(self, book):
        return self.key(book) in self.edits

    def move(self, book, new):
        """The same file is in another place now."""
        if (edit := self.edits.pop(self.key(book), None)) is not None:
            self.edits[self.key(new)] = edit
            self.remember([])

    def forget(self, book):
        """For an original that was replaced by the converted book, which has the edits."""
        if self.edits.pop(self.key(book), None) is not None:
            self.remember([])

    def remember(self, books):
        for book in books:
            if not (book.is_edited() or book.doubts or book.not_heard):
                self.edits.pop(self.key(book), None)
                continue
            before = book.original_tags()
            cover = None if book.new_cover is None else ""
            if book.new_cover:
                cover = "cover-" + hashlib.sha256(book.new_cover).hexdigest()[:24]
                if not self._cover(cover).exists():
                    self.covers.mkdir(parents=True, exist_ok=True)
                    (self.covers / cover).write_bytes(book.new_cover)
            same_times = [c[0] for c in book.chapters] == [c[0] for c in book.file_chapters]
            self.edits[self.key(book)] = {
                "size": book.size, "cover": cover,
                # Only the names, which older versions understand too, or also the times.
                "chapters": (book.chapter_names if same_times
                             and book.chapters != book.file_chapters else None),
                "new_chapters": None if same_times else book.chapters,
                "unsure": list(book.doubts.items()), "lost": book.lost if book.not_heard else ("", 0),
                "set": {n: v for n, v in book.tags.items() if before.get(n) != v},
                "removed": [n for n in before if n not in book.tags]}
        self.folder.mkdir(parents=True, exist_ok=True)
        temporary = self.file.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.edits, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, self.file)
        used = {edit["cover"] for edit in self.edits.values()}
        for path in self._pictures(self.folder) + self._pictures(self.covers):
            if path.name not in used:
                path.unlink(missing_ok=True)
