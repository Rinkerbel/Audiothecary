"""The covers that the app keeps, for edits.json and for library.db: each picture once, exactly as it was, because it can be
written into a book.

They are files, because a database does not get smaller by itself when a picture in it is replaced.
"""

import hashlib
import os
import re
import threading
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

COVERS = "covers"
_COVER = re.compile(r"cover-[0-9a-f]{24}")


class Pictures:
    def __init__(self, folder):
        self.before = Path(folder)          # older versions put them next to edits.json
        self.folder = self.before / COVERS
        self.lock = threading.RLock()       # for a change of what is used together with the files
        self.users = []                     # functions that give the names of the pictures that somebody uses
        self.held = Counter()

    @staticmethod
    def name(data):
        return "cover-" + hashlib.sha256(data).hexdigest()[:24]

    @staticmethod
    def _in(folder):
        return [path for path in folder.glob("cover-*") if _COVER.fullmatch(path.name)]

    def path(self, name):
        path = self.folder / name
        return path if path.exists() else self.before / name

    def read(self, name):
        return self.path(name).read_bytes()

    def size(self, name):
        try:
            return self.path(name).stat().st_size
        except OSError:
            return 0

    def put(self, data):
        """Gives its name."""
        name = self.name(data)
        with self.lock:
            if self.size(name) != len(data):        # it is not there, or something is wrong with it
                self.folder.mkdir(parents=True, exist_ok=True)
                new = self.folder / (name + ".tmp")
                with open(new, "wb") as file:
                    file.write(data)
                    file.flush()
                    os.fsync(file.fileno())     # the database forgets its own copy after this
                os.replace(new, self.folder / name)
        return name

    @contextmanager
    def holding(self, pictures):
        """Writes them. Until the end of the block they stay, although nobody says yet that they are used."""
        names = Counter(self.name(data) for data in pictures)
        with self.lock:
            self.held += names
        try:
            for data in pictures:
                self.put(data)
            yield
        finally:
            with self.lock:
                self.held -= names

    def gather(self):
        """Moves those of older versions into the folder. Gives how many could be moved.

        One that could not be moved is still found where it is.
        """
        moved = 0
        for path in self._in(self.before):
            try:
                self.folder.mkdir(exist_ok=True)
                os.replace(path, self.folder / path.name)
                moved += 1
            except OSError:
                pass
        return moved

    def release(self, names=None):
        """Removes those of these names that nobody uses, or all that nobody uses."""
        with self.lock:
            if names is None:
                names = {path.name for path in self._in(self.before) + self._in(self.folder)}
            names = {name for name in names if name and not self.held[name]}
            if not names:
                return
            try:
                for used in self.users:
                    names -= set(used())
                for name in names:
                    for folder in (self.before, self.folder):
                        (folder / name).unlink(missing_ok=True)
            except Exception:
                pass        # it is not sure what is used, or a file is in use. The next start does it
