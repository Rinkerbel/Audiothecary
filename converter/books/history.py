"""What can be undone in the list of books. No window code in here.

A step has the books it changed, with what they had before and after it. Undoing one only touches what that step
changed, so it also fits a file that got its tags in the meantime.
"""

from contextlib import contextmanager
from dataclasses import dataclass, field, replace

from converter.audio.engine import read_cover

MOST = 100
_NAMES = {"ALBUM": "title", "TITLE": "title", "ARTIST": "author", "AUTHOR": "author", "COMPOSER": "narrator",
          "NARRATOR": "narrator", "SERIES": "series", "SHOW": "series", "MOVEMENTNAME": "series",
          "GROUPING": "series", "SERIES-PART": "part", "MOVEMENT": "part", "PART": "part"}


@dataclass(frozen=True)
class State:
    """What can be edited in a book. The bytes of the cover are those of the book, not a copy."""
    tags: dict
    cover: bytes | None         # None: the one in the file
    chapters: tuple
    unsure: dict
    lost: tuple

    @classmethod
    def of(cls, book):
        return cls({name: tuple(values) for name, values in book.tags.items()}, book.new_cover,
                   tuple(book.chapters), dict(book.unsure), tuple(book.lost))


@dataclass
class Step:
    changed: list = field(default_factory=list)     # (row, State before, State after)
    removed: list = field(default_factory=list)     # (place in the list, row)

    def what(self):
        """Such as "author and cover", or an empty text if books were removed."""
        found = []
        for _, old, new in self.changed:
            names = [n for n in {**old.tags, **new.tags} if old.tags.get(n) != new.tags.get(n)]
            found += [_NAMES.get(name, name.lower()) for name in names]
            found += ["cover"] * (old.cover != new.cover)
            found += ["chapters"] * ((old.chapters, old.unsure, old.lost) != (new.chapters, new.unsure, new.lost))
        usual = list(dict.fromkeys(_NAMES.values()))
        found = sorted(dict.fromkeys(found), key=lambda name: usual.index(name) if name in usual else len(usual))
        if len(found) > 3:
            found = ["changes"]
        return " and ".join(filter(None, [", ".join(found[:-1]), *found[-1:]]))

    def __str__(self):
        count = len(self.removed or self.changed)
        books = f"{count} book{'' if count == 1 else 's'}"
        return f"removing {books}" if self.removed else f"{self.what()} of {books}"


def _change(book, now, then):
    """Give a book what is different between two states."""
    for name in {**now.tags, **then.tags}:
        if now.tags.get(name) != then.tags.get(name):
            if name in then.tags:
                book.tags[name] = list(then.tags[name])
            else:
                book.tags.pop(name, None)
    if now.cover != then.cover:
        book.set_cover(then.cover)
        if then.cover is None:
            book.has_cover = book.file_has_cover
    if (now.chapters, now.unsure, now.lost) != (then.chapters, then.unsure, then.lost):
        book.chapters, book.unsure, book.lost = list(then.chapters), dict(then.unsure), then.lost


class History:
    """rows is the list of the window. Its rows have a book, and known is where they keep their State."""

    def __init__(self, rows):
        self.rows, self.done, self.undone = rows, [], []
        self.open = None        # the step that several changes go into, see together

    def _add(self, step):
        self.done = [*self.done, step][-MOST:]
        self.undone.clear()

    def edited(self, rows):
        """These may have changed."""
        changed = []
        for row in rows:
            before, row.known = row.known, State.of(row.book)
            if before != row.known:
                changed.append((row, before, row.known))
        if not changed:
            return
        if self.open is None:
            self._add(Step(changed))
            return
        for row, before, after in changed:
            mine = next((n for n, entry in enumerate(self.open.changed) if entry[0] is row), None)
            if mine is None:
                self.open.changed.append((row, before, after))
            else:
                self.open.changed[mine] = row, self.open.changed[mine][1], after

    @contextmanager
    def together(self):
        """Everything in here is one step."""
        self.open = Step()
        try:
            yield
        finally:
            step, self.open = self.open, None
            if step.changed:
                self._add(step)

    def removed(self, rows):
        """These are about to be taken out of the list."""
        gone = set(rows)
        if gone:
            self._add(Step(removed=[(place, row) for place, row in enumerate(self.rows) if row in gone]))

    def forget(self, rows):
        """These books are something else now, because files were joined or separated."""
        gone = set(rows)
        for steps in (self.done, self.undone):
            for step in steps:
                step.changed = [entry for entry in step.changed if entry[0] not in gone]
                step.removed = [entry for entry in step.removed if entry[1] not in gone]
            steps[:] = [step for step in steps if step.changed or step.removed]

    # ---- a file that gets new content

    def cover_in_file(self, row, tools):
        """The cover that is in the file of a book, if a step needs it after the file is written again."""
        states = [state for steps in (self.done, self.undone) for step in steps for one, *both in step.changed
                  if one is row for state in both]
        if not any(state.cover is None for state in states) or all(state.cover is None for state in states):
            return None
        return read_cover(replace(row.book, new_cover=None, has_cover=row.book.file_has_cover), tools) or b""

    def rewritten(self, row, cover, written):
        """The file had this cover and now has the other one. In steps, None always means the one in the file."""
        def now(state):
            if state.cover is None:
                return state if cover is None else replace(state, cover=cover)
            return replace(state, cover=None) if state.cover == written else state
        for steps in (self.done, self.undone):
            for step in steps:
                step.changed = [(one, now(old), now(new)) if one is row else (one, old, new)
                                for one, old, new in step.changed]
        row.known = State.of(row.book)

    # ---- going back and forth

    def next(self, redo=False):
        """The step that comes next, or None. Those about books that left the list in another way are dropped."""
        steps, there = self.undone if redo else self.done, set(self.rows)
        while steps:
            step = steps[-1]
            step.changed = [entry for entry in step.changed if entry[0] in there]
            if step.changed or step.removed and (not redo or any(row in there for _, row in step.removed)):
                return step
            steps.pop()
        return None

    def go(self, redo=False):
        """Take the next step back, or again. Books that were removed are for the window to put back or take out."""
        step = self.next(redo)
        if step:
            (self.undone if redo else self.done).pop()
            (self.done if redo else self.undone).append(step)
            for row, old, new in step.changed:
                _change(row.book, *((old, new) if redo else (new, old)))
                row.known = State.of(row.book)
        return step
