"""Remembers which book a converted file was made from."""

import json
import os
from pathlib import Path

from converter.audio.engine import JOINED


class MadeStore:
    def __init__(self, folder):
        self.file = Path(folder) / "converted.json"
        try:
            self.targets = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.targets = {}           # original: the file that was made from it last
        self.originals = {self._key(new): old for old, new in self.targets.items()}

    @staticmethod
    def _key(path):
        return os.path.normcase(path)

    def target(self, book):
        path = self.targets.get(self._key(book.key))
        return Path(path) if path and os.path.isfile(path) else None

    def belongs_to_another(self, path, book):
        """Only while that other book is still there. It may be this one, moved."""
        original = self.originals.get(self._key(path))
        return bool(original and original != self._key(book.key) and os.path.isfile(path)
                    and os.path.isfile(original.removesuffix(JOINED)))

    def remember(self, book, target):
        old = self.targets.get(self._key(book.key))
        if old == str(target):
            return
        self.originals.pop(self._key(old or ""), None)
        self.targets.pop(self.originals.get(self._key(target)), None)
        self.targets[self._key(book.key)] = str(target)
        self.originals[self._key(target)] = self._key(book.key)
        self.file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.file.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.targets, ensure_ascii=False, indent=1),
                             encoding="utf-8")
        os.replace(temporary, self.file)
