"""Remembers tag and cover edits between starts, because the originals are never changed."""

import json
import os
from pathlib import Path

from converter.audio.engine import JOINED, real
from converter.books.pictures import Pictures


class EditStore:
    def __init__(self, folder, pictures=None):
        self.folder = Path(folder)
        self.pictures = pictures or Pictures(folder)
        self.pictures.users.append(self._used)
        self.covers = self.pictures.folder
        self.file = self.folder / "edits.json"
        self.unreadable = False
        try:
            self.edits = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.edits, self.unreadable = {}, self.file.exists()
        self.moved = self.pictures.gather()

    def _used(self):
        if self.unreadable:         # nobody knows what it names
            raise ValueError("edits.json could not be read")
        return {edit["cover"] for edit in list(self.edits.values())}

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
        if names and book.has_opening and len(names) == len(book.chapters) - 1:     # from before the opening was put there
            names = [book.chapters[0][1], *names]
        if names and len(names) == len(book.chapters):
            book.set_chapter_names(names)
        # What listening was not sure about. Older versions did not write it.
        book.unsure = {start: why for start, why in edit.get("unsure", ())}
        book.lost = tuple(edit.get("lost", ("", 0)))
        book.lock(set(edit.get("locked", ())))
        book.untimed = [(start, title) for start, title in edit.get("untimed", ())]
        if edit["cover"] is not None:
            try:
                book.set_cover(self.pictures.read(edit["cover"]) if edit["cover"] else b"")
            except OSError:
                pass    # the picture is gone, so keep the one in the file

    def knows(self, book):
        return self.key(book) in self.edits

    def move(self, book, new):
        """The same file is in another place now."""
        with self.pictures.lock:
            if (edit := self.edits.pop(self.key(book), None)) is not None:
                self.edits[self.key(new)] = edit
                self._save()

    def forget(self, book):
        """For an original that was replaced by the converted book, which has the edits."""
        with self.pictures.lock:
            if (edit := self.edits.pop(self.key(book), None)) is not None:
                self._save()
                self.pictures.release([edit["cover"]])

    def cover(self, key):
        """The one that was chosen for this book, if there is one."""
        edit = self.edits.get(key)
        try:
            return self.pictures.read(edit["cover"]) if edit and edit["cover"] else None
        except OSError:
            return None

    def drop_cover(self, key):
        """The other edits of this book stay."""
        with self.pictures.lock:
            if (edit := self.edits.get(key)) and edit["cover"]:
                name, edit["cover"] = edit["cover"], None
                self._save()
                self.pictures.release([name])

    def remember(self, books):
        with self.pictures.lock:        # so that nobody removes a picture that is about to be used
            before = {edit["cover"] for book in books if (edit := self.edits.get(self.key(book)))}
            for book in books:
                self._remember(book)
            self._save()
            self.pictures.release(before)

    def _remember(self, book):
        if not (book.is_edited() or book.doubts or book.not_heard or book.locks or book.untimed):
            self.edits.pop(self.key(book), None)
            return
        before = book.original_tags()
        cover = None if book.new_cover is None else self.pictures.put(book.new_cover) if book.new_cover else ""
        same_times = [c[0] for c in book.chapters] == [c[0] for c in book.file_chapters]
        self.edits[self.key(book)] = {
            "size": book.size, "cover": cover,
            # Only the names, which older versions understand too, or also the times.
            "chapters": (book.chapter_names if same_times
                         and book.chapters != book.file_chapters else None),
            "new_chapters": None if same_times else book.chapters,
            "unsure": list(book.doubts.items()), "lost": book.lost if book.not_heard else ("", 0),
            "locked": sorted(book.locks), "untimed": book.untimed,
            "set": {n: v for n, v in book.tags.items() if before.get(n) != v},
            "removed": [n for n in before if n not in book.tags]}

    def _save(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        temporary = self.file.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.edits, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, self.file)
        self.unreadable = False
