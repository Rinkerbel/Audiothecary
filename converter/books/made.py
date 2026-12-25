"""Remembers which book a converted file was made from."""

import json
import os
from pathlib import Path

from converter.audio.engine import JOINED


class MadeStore:
    FILE, NAMES = "converted.json", "given-names.json"

    def __init__(self, folder):
        self.file = Path(folder) / self.FILE
        try:
            self.targets = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.targets = {}           # original: the file that was made from it last
        self.names = self.file.with_name(self.NAMES)
        try:
            self.given = set(json.loads(self.names.read_text(encoding="utf-8")))
        except (OSError, TypeError, ValueError):
            self.given = set()          # converted files whose name does not come from their original
        self.originals = {self._key(new): old for old, new in self.targets.items()}

    @staticmethod
    def _key(path):
        return os.path.normcase(path)

    def target(self, book):
        path = self.targets.get(self._key(book.key))
        return Path(path) if path and os.path.isfile(path) else None

    def gave_name(self, path):
        return self._key(path) in self.given

    def give_name(self, path):
        """The name of this file comes from the tags."""
        if (key := self._key(path)) not in self.given:
            self.given.add(key)
            self._write(self.names, sorted(self.given))

    def is_beside(self, path):
        """Whether this was made from a file in the same folder that is still there."""
        original = self.originals.get(self._key(path), "").removesuffix(JOINED)
        return bool(original) and os.path.dirname(original) == self._key(Path(path).parent) and os.path.isfile(original)

    def move(self, old, new):
        """The same file has another name now. It can be an original, a converted file, or both."""
        old_key, new_key = self._key(old), self._key(new)
        if old_key in self.targets:
            self.targets[new_key] = target = self.targets.pop(old_key)
            self.originals[self._key(target)] = new_key
            self.given.add(self._key(target))       # its name no longer follows from that of the original
            self._save()
            self._write(self.names, sorted(self.given))
        if old_key in self.originals:
            original = self.originals.pop(old_key)
            self.targets[original], self.originals[new_key] = str(new), original
            self.given = self.given - {old_key} | {new_key}
            self._save()
            self._write(self.names, sorted(self.given))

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
        self._save()

    def is_of(self, path):
        """Whether this was made from a file that is still there."""
        original = self.originals.get(self._key(path), "").removesuffix(JOINED)
        return bool(original) and os.path.isfile(original)

    def forget(self, path):
        """This file is something else now."""
        if original := self.originals.pop(self._key(path), None):
            self.targets.pop(original, None)
            self._save()

    def _save(self):
        self._write(self.file, self.targets)

    @staticmethod
    def _write(file, content):
        file.parent.mkdir(parents=True, exist_ok=True)
        temporary = file.with_suffix(".tmp")
        temporary.write_text(json.dumps(content, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, file)


class TaggedStore(MadeStore):
    """The same for copies of originals that only got other tags, see engine.copy_with_tags. They are not converted books."""
    FILE, NAMES = "tagged-copies.json", "tagged-copies-names.json"
