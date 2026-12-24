"""Copies books from a phone or the folder for temporary files, one file at a time, also if there are several drops. No window
code in here.

Each drop has a thread of its own, which looks at once what it has, because what Windows gives for a file on a phone can only
be used in the thread that asked for it. The queue says whose turn it is to copy.
"""

import os
import shutil
import threading
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path

from converter.audio.engine import EXTENSIONS, Cancelled
from converter.books import phone
from converter.books.phone import CannotCopy

EXPECTED, WAITING, COPYING, ENDED = range(4)        # an expected one is only known by its name


class _Skipped(Exception):
    pass


@dataclass(eq=False)
class Entry:
    """A file in the queue."""
    drop: object
    name: str
    state: int = EXPECTED
    found: phone.Found | None = None
    key: object = None
    size: int = 0           # 0 if the device does not say it
    done: int = 0
    disk: object = None     # where it needs space, if it does
    path: Path | None = None
    skipped: bool = False

    @property
    def is_book(self):
        return self.state == EXPECTED or Path(self.name).suffix.lower() in EXTENSIONS

    @property
    def title(self):
        name = Path(self.name)
        return name.stem if name.suffix.lower() in EXTENSIONS else self.name


@dataclass
class State:
    """What the window shows of the queue."""
    entry: Entry
    number: int
    count: int
    waiting: list       # titles, empty if they are not known yet

    def text(self):
        done = "" if self.entry.size else f", {self.entry.done / 1e6:.0f} MB"
        text = f"Copying {self.number} of {self.count}: {self.entry.title}{done}"
        known = list(filter(None, self.waiting))
        if known:
            more = len(self.waiting) - len(known[:2])
            text += f". Waiting: {', '.join(known[:2])}" + (f" and {more} more" if more else "")
        return text

    def everything(self):
        """For the tooltip."""
        names = [name or "still looking what it is" for name in self.waiting]
        return "\n".join([f"Copying: {self.entry.title}", *(["", "Waiting:", *names] if names else [])])


class Queue:
    def __init__(self, changed=lambda progress: None):
        """changed(progress) is called from any thread. progress says that there are only more bytes."""
        self.turn, self.entries, self.now, self.changed = threading.Condition(), [], None, changed

    def expect(self, drop, count):
        """This many things were dropped, but nobody has looked at them yet."""
        with self.turn:
            self.entries += [Entry(drop, "") for _ in range(count)]
        self.changed(False)

    def name(self, drop, names):
        with self.turn:
            for entry, name in zip([entry for entry in self.entries if entry.drop is drop], names):
                entry.name = name
        self.changed(False)

    def put(self, drop, found, folder):
        """Entries for what was found, in the place of what was expected. Without those that wait already."""
        Path(folder).mkdir(parents=True, exist_ok=True)
        disk, new = os.stat(folder).st_dev, []
        with self.turn:
            known = {entry.key: entry for entry in self.entries if entry.key and not entry.skipped
                     and (entry.state in (WAITING, COPYING) or entry.path and entry.path.exists())}
            for one in found:
                key = one.key and (one.key, one.subfolder, str(folder))
                entry = Entry(drop, one.name, WAITING, one, key, one.size)
                if there := known.get(key) if key else None:
                    if there.state != ENDED:
                        continue
                    entry.state, entry.path = ENDED, there.path         # copied a moment ago
                elif not one.path or os.stat(one.path).st_dev != disk:
                    entry.disk = disk
                new.append(entry)
                if key:
                    known[key] = entry
            waits = sum(max(0, entry.size - entry.done) for entry in self.entries
                        if entry.disk == disk and entry.state in (WAITING, COPYING) and not entry.skipped)
            wanted, free = sum(entry.size for entry in new if entry.disk), shutil.disk_usage(folder).free
            if wanted and wanted + waits + phone.SPARE > free:
                raise CannotCopy(f"There is not enough space in {folder}: {(wanted + waits) / 1e9:.1f} GB are needed"
                                 + (" with those that wait" if waits else "") + f", and {free / 1e9:.1f} GB are free.")
            place = next((n for n, entry in enumerate(self.entries) if entry.drop is drop), len(self.entries))
            self.entries = [entry for entry in self.entries if entry.drop is not drop]
            self.entries[place:place] = new
            self.turn.notify_all()
        self.changed(False)
        return new

    def copy(self, entry, folder, go_on):
        """Waits for its turn. Gives the path of the copy, or nothing if it was skipped."""
        with self.turn:
            while entry.state == WAITING and not entry.skipped and (self.now or entry is not next(
                    one for one in self.entries if one.state == WAITING and not one.skipped)):
                self.turn.wait(0.1)
                go_on()
            if entry.state == ENDED or entry.skipped:
                entry.state = ENDED
                return entry.path
            self.now, entry.state = entry, COPYING
        self.changed(False)

        def tell(done):
            entry.done = done
            self.changed(True)

        def may_go_on():
            go_on()
            if entry.skipped:
                raise _Skipped()
        try:
            may_go_on()
            entry.path = phone.keep_one(entry.found, Path(folder), tell, may_go_on)
            return entry.path
        except _Skipped:
            return None
        finally:
            with self.turn:
                self.now, entry.state, entry.found = None, ENDED, None
                self.turn.notify_all()
            self.changed(False)

    def skip(self, *entries):
        with self.turn:
            for entry in entries:
                entry.skipped = entry.skipped or entry.state != ENDED
            self.turn.notify_all()
        self.changed(False)

    def leave(self, drop):
        """Nothing more comes from this drop."""
        with self.turn:
            self.entries = [entry for entry in self.entries if entry.drop is not drop or entry.state == ENDED]
            for entry in self.entries:
                if entry.drop is drop:
                    entry.found = None
            if all(entry.state == ENDED for entry in self.entries):
                self.entries = []
            self.turn.notify_all()
        self.changed(False)

    def state(self):
        """State, or None while nothing is copied."""
        with self.turn:
            books = [entry for entry in self.entries if entry.is_book]
            active = [entry for entry in books if entry.state != ENDED and not entry.skipped]
            now = self.now or next((entry for entry in active if entry.state == WAITING), None)
            if not now:
                return None
            waiting = [entry.title for entry in active if entry is not now]
            ended = len(books) - len(active)
            return State(now, max(1, min(ended + now.is_book, len(books))), max(1, len(books)), waiting)


@dataclass(eq=False)
class Group:
    """Files that can be one book together."""
    same: object            # see Drop
    entries: list = field(default_factory=list)
    looked: int = 0         # for the window: how many it has heard of, because it is behind the copying
    paths: list = field(default_factory=list)
    read: list = field(default_factory=list)        # for the window: what waits for the others
    broken: bool = False                            # one of them was skipped or could not be copied


class Drop:
    """What was dropped at once. The window sets folder, and then known."""

    def __init__(self, look, count=0, names=list, direct=False, connected=nullcontext, same=lambda one: one.subfolder,
                 moves=()):
        """look(go_on) gives Found, and names() what is known before that. same(found) is equal for files that can be one book
        together, but those that were not in a folder never are. moves is for the window: the books that these are."""
        self.look, self.count, self.names, self.direct = look, count, names, direct
        self.connected, self.same, self.moves, self.kept = connected, same, moves, False
        self.folder, self.known, self.problems, self.saw = "", threading.Event(), [], False

    def run(self, queue, go_on, kept):
        """In a thread. kept(group, entry, path) hears of every file, without a path if there is no copy. What went wrong is
        in problems then."""
        found = []
        try:
            with self.connected():
                try:
                    self._run(queue, go_on, kept, found)
                finally:
                    phone.release(found)
                    found.clear()
                    queue.leave(self)
        except Cancelled:
            pass
        except (CannotCopy, OSError) as error:
            self.problems.append(str(error))

    def _run(self, queue, go_on, kept, found):
        if names := self.names():
            queue.name(self, names)
        found += self.look(go_on)
        self.saw = bool(found)
        while not self.known.wait(0.1):
            go_on()
        if not self.folder:
            return
        entries, groups = queue.put(self, found, self.folder), {}
        for number, entry in enumerate(entries):
            same = self.same(entry.found)
            group = groups.setdefault(number if same == Path() else same, Group(same))
            group.entries.append(entry)
        for entry in entries:
            group, path, lost = next(group for group in groups.values() if entry in group.entries), None, False
            try:
                path = queue.copy(entry, self.folder, go_on)
            except (CannotCopy, OSError) as error:
                text = error.strerror if isinstance(error, OSError) and error.strerror else str(error)
                self.problems.append(f"{entry.name}: {text}")
                lost = phone.GONE in text
            group.broken |= not path
            kept(group, entry, path)
            if group.broken and group.read:
                queue.skip(*group.entries)      # a part of a book is not shown as if it were all of it
            if lost:
                return          # the others are on the same device
