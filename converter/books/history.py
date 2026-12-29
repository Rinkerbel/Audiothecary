"""What can be undone in the list of books. No window code in here.

A step has the books it changed, with what they had before and after it. Undoing one only touches what that step
changed, so it also fits a file that got its tags in the meantime. Books can also come and go: they were added or
removed, or files became one book or several.
"""

from contextlib import contextmanager
from dataclasses import dataclass, field, replace

from converter.audio.engine import read_cover
from converter.journal import books, short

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
    locked: frozenset = frozenset()
    untimed: tuple = ()

    @property
    def about_chapters(self):
        return self.chapters, self.unsure, self.lost, self.locked, self.untimed

    @classmethod
    def of(cls, book):
        return cls({name: tuple(values) for name, values in book.tags.items()}, book.new_cover,
                   tuple(book.chapters), dict(book.unsure), tuple(book.lost), book.locked,
                   tuple(book.untimed))


@dataclass
class Step:
    changed: list = field(default_factory=list)     # (row, State before, State after)
    removed: list = field(default_factory=list)     # (place in the list, row)
    added: list = field(default_factory=list)       # the same, with the place that they got
    text: str = ""          # what it is called, if the removed ones became the added ones: the same files
    joins: tuple = ()       # and what JoinStore had about them, before and after
    why: str = ""           # what the user did, for the log
    batch: object = None    # what was added or renamed in the same batch is one step
    renames: list = field(default_factory=list)     # (row, [(path before, path after)], whether it is the book's own file)

    @property
    def rows(self):
        """Those that it is about, for the user."""
        if self.removed and self.added:
            return [row for _, row in min(self.removed, self.added, key=len)]
        return [row for row, *_ in self.changed or self.renames] or [row for _, row in self.removed or self.added]

    def moves(self, redo):
        """(rows that leave the list, (place, row) that come into it)"""
        out, into = (self.removed, self.added) if redo else (self.added, self.removed)
        return [row for _, row in out], sorted(into, key=lambda entry: entry[0])

    def fields(self):
        """What is different, such as ["author", "cover"]."""
        found = []
        for _, old, new in self.changed:
            names = [n for n in {**old.tags, **new.tags} if old.tags.get(n) != new.tags.get(n)]
            found += [_NAMES.get(name, name.lower()) for name in names]
            found += ["cover"] * (old.cover != new.cover)
            found += ["chapters"] * (old.about_chapters != new.about_chapters)
        usual = list(dict.fromkeys(_NAMES.values()))
        return sorted(dict.fromkeys(found), key=lambda name: usual.index(name) if name in usual else len(usual))

    def what(self):
        """Such as "author and cover", or an empty text if books came or went."""
        found = self.fields()
        if len(found) > 3:
            found = ["changes"]
        return " and ".join(filter(None, [", ".join(found[:-1]), *found[-1:]]))

    def __str__(self):
        if self.text:
            return self.text
        if self.renames:
            return f"renaming {self._files()}"
        how = "removing " if self.removed else "adding " if self.added else f"{self.what()} of "
        return how + books(len(self.rows))

    def _files(self):
        return f"{len(self.renames)} file{'' if len(self.renames) == 1 else 's'}"

    def names(self):
        return [row.book.title or row.book.path.stem for row in self.rows]

    def about(self):
        """For the list of steps, so that the place to go back to is easy to find: what became what, in which book."""
        count, name = len(self.rows), short(self.names()[0], 40)
        if self.text.startswith("joining"):
            return f"{self.text.replace('joining', 'joined')}: {name}"
        if self.text.startswith("separating"):
            return f"separated: {name}" if count == 1 else self.text.replace("separating", "separated")
        if self.text:
            return f"{self.text} of {name}"
        if self.renames:
            old, new = self.renames[0][1][0]
            return f"renamed {short(old.name, 40)} to {short(new.name, 40)}" if count == 1 else f"renamed {self._files()}"
        if not self.changed:
            how = "removed" if self.removed else "added"
            return f"{how}: {name}" if count == 1 else f"{how} {books(count)}"
        found = self.fields()
        what = " and ".join(found) if len(found) < 3 else f"{found[0]}, {found[1]} and more"
        if count > 1:
            return f"{what} of {books(count)}"
        row, old, new = self.changed[0]
        # As it was called then, and not what later steps made of it.
        name = short(next((state.tags[tag][0] for state in (old, new) for tag in ("ALBUM", "TITLE")
                           if any(state.tags.get(tag, ()))), row.book.path.stem), 40)
        if found == ["cover"]:
            return f"cover removed ({name})" if new.cover == b"" else f"cover of {name}"
        if len(found) > 1 or found == ["chapters"]:
            return f"{what} of {name}"
        value = next((values for tag, values in new.tags.items() if old.tags.get(tag) != values and any(values)), None)
        return f"{what}: {short('; '.join(value), 40)} ({name})" if value else f"{what} removed ({name})"

    def details(self, back=False):
        """A line for everything that is different, for the debug log. With back, it was undone."""
        for row, old, new in self.changed:
            old, new = (new, old) if back else (old, new)
            name = short(row.book.title or row.book.path.stem, 60)
            for tag in {**old.tags, **new.tags}:
                if old.tags.get(tag) != new.tags.get(tag):
                    was, now = (f"“{short('; '.join(tags[tag]))}”" if tag in tags else "nothing"
                                for tags in (old.tags, new.tags))
                    yield f"{name}: {tag} from {was} to {now}"
            if old.cover != new.cover:
                was, now = ("the one in the file" if cover is None else f"{len(cover)} bytes" if cover else "none"
                            for cover in (old.cover, new.cover))
                yield f"{name}: cover from {was} to {now}"
            if old.chapters != new.chapters:
                yield f"{name}: chapters from {len(old.chapters)} to {len(new.chapters)}" + "".join(
                    f", {start:.3f} “{short(text, 40)}”" for start, text in new.chapters[:5])


def change(book, now, then):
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
    if now.about_chapters != then.about_chapters:
        book.chapters, book.unsure, book.lost, book.locked = list(then.chapters), dict(then.unsure), then.lost, then.locked
        book.untimed = list(then.untimed)


class History:
    """rows is the list of the window. Its rows have a book, and known is where they keep their State.

    told(step, how) hears of every step, so that none is missing in the log. how is empty, "Undone" or "Redone".
    """

    def __init__(self, rows, told=lambda step, how: None):
        self.rows, self.done, self.undone, self.told = rows, [], [], told
        self.open = None        # the step that several changes go into, see together

    def _add(self, step):
        self.done = [*self.done, step][-MOST:]
        self.undone.clear()
        self.told(step, "")

    def edited(self, rows, why=""):
        """These may have changed. why is what the user did, for the log."""
        changed = []
        for row in rows:
            before, row.known = row.known, State.of(row.book)
            if before != row.known:
                changed.append((row, before, row.known))
        if not changed:
            return
        if self.open is None:
            self._add(Step(changed, why=why))
            return
        self.open.why = self.open.why or why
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

    def places(self, rows):
        """(place, row) for each of these, as Step wants them."""
        wanted = set(rows)
        return [(place, row) for place, row in enumerate(self.rows) if row in wanted]

    def removed(self, rows):
        """These are about to be taken out of the list."""
        if rows:
            self._add(Step(removed=self.places(rows)))

    def added(self, row, batch):
        """This one was just put at the end of the list. Those of the same batch are one step."""
        entry = len(self.rows) - 1, row
        if self.done and self.done[-1].batch is batch:
            self.done[-1].added.append(entry)
        else:
            self._add(Step(added=[entry], batch=batch))

    def renamed(self, row, moves, own, batch):
        """The file of this book has another name now. Those of the same batch are one step."""
        if self.done and self.done[-1].batch is batch:
            self.done[-1].renames.append((row, moves, own))
        else:
            self._add(Step(renames=[(row, moves, own)], batch=batch))

    def exchanged(self, before, rows, text, joins=()):
        """The rows in before, from places(), became these: the same files as one book or as several."""
        self._add(Step(removed=before, added=self.places(rows), text=text, joins=joins))

    def settled(self, row):
        """The files of this book were written again, so they can no longer be what they were before they were joined
        or separated."""
        others = set()
        for step in [*self.done, *self.undone]:
            sides = [{one for _, one in side} for side in (step.removed, step.added)]
            if step.text and row in sides[0] | sides[1]:
                others |= sides[row in sides[0]]
        for steps in (self.done, self.undone) if others else ():
            for step in steps:
                step.changed = [entry for entry in step.changed if entry[0] not in others]
            steps[:] = [step for step in steps if (step.changed or step.removed or step.added or step.renames)
                        and not others & {one for _, one in (*step.removed, *step.added)}]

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
            step.renames = [entry for entry in step.renames if entry[0] in there]
            out, into = step.moves(redo)
            if step.changed or step.renames or (all if step.text else any)(row in there for row in out) and out or into and not out:
                return step
            steps.pop()
        return None

    def list(self, redo=False, most=15):
        """The last steps as text, the newest first."""
        self.next(redo)
        return [step.about() for step in reversed((self.undone if redo else self.done)[-most:])]

    def go(self, redo=False):
        """Take the next step back, or again. Books that come or go are for the window, see Step.moves()."""
        step = self.next(redo)
        if step:
            (self.undone if redo else self.done).pop()
            (self.done if redo else self.undone).append(step)
            for row, old, new in step.changed:
                change(row.book, *((old, new) if redo else (new, old)))
                row.known = State.of(row.book)
            self.told(step, "Redone" if redo else "Undone")
        return step
