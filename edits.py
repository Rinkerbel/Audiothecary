"""Remembers tag and cover edits between starts, because the originals are never changed."""

import hashlib
import json
import os
from pathlib import Path

from engine import JOINED, real


class EditStore:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.file = self.folder / "edits.json"
        try:
            self.edits = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.edits = {}

    @staticmethod
    def _key(book):
        if book.files:
            first = min(book.originals, key=str)
            return os.path.normcase(real(first)) + os.path.normcase(JOINED)
        return os.path.normcase(real(book.path))

    def apply(self, book):
        """Bring back the edits of a book that was just read."""
        edit = self.edits.get(self._key(book))
        # Another size means that another file has this name now.
        if not edit or edit["size"] != book.size:
            return
        book.tags.update({name: list(values) for name, values in edit["set"].items()})
        for name in edit["removed"]:
            book.tags.pop(name, None)
        if times := edit.get("new_chapters"):
            try:
                book.set_chapters([tuple(chapter) for chapter in times])
            except ValueError:
                pass
        names = edit.get("chapters")
        if names and len(names) == len(book.chapters):
            book.set_chapter_names(names)
        if edit["cover"] is not None:
            try:
                book.set_cover((self.folder / edit["cover"]).read_bytes() if edit["cover"] else b"")
            except OSError:
                pass    # the picture is gone, so keep the one in the file

    def forget(self, book):
        """For an original that was replaced by the converted book, which has the edits."""
        if self.edits.pop(self._key(book), None) is not None:
            self.remember([])

    def remember(self, books):
        for book in books:
            if not book.is_edited():
                self.edits.pop(self._key(book), None)
                continue
            before = book.original_tags()
            cover = None if book.new_cover is None else ""
            if book.new_cover:
                cover = "cover-" + hashlib.sha256(book.new_cover).hexdigest()[:24]
                if not (self.folder / cover).exists():
                    self.folder.mkdir(parents=True, exist_ok=True)
                    (self.folder / cover).write_bytes(book.new_cover)
            same_times = [c[0] for c in book.chapters] == [c[0] for c in book.file_chapters]
            self.edits[self._key(book)] = {
                "size": book.size, "cover": cover,
                # Only the names, which older versions understand too, or also the times.
                "chapters": (book.chapter_names if same_times
                             and book.chapters != book.file_chapters else None),
                "new_chapters": None if same_times else book.chapters,
                "set": {n: v for n, v in book.tags.items() if before.get(n) != v},
                "removed": [n for n in before if n not in book.tags]}
        self.folder.mkdir(parents=True, exist_ok=True)
        temporary = self.file.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.edits, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, self.file)
        used = {edit["cover"] for edit in self.edits.values()}
        for path in self.folder.glob("cover-*"):
            if path.name not in used:
                path.unlink(missing_ok=True)
