"""Metadata of books apart from their files: taking it from one book to another, a file with it, and what the app
remembers of every book that was edited. No window code in here.

What is remembered is in a small database, because every edit then only writes the book that it is about.
"""

import base64
import json
import sqlite3
import time
from bisect import bisect_left, bisect_right
from contextlib import closing
from dataclasses import asdict, dataclass, field
from functools import cached_property
from pathlib import Path

from converter.audio import engine
from converter.books.same_book import Facts, difference
from converter.books.suggestions import simple
from converter.journal import short

TITLE, PEOPLE, SERIES, CHAPTERS, COVER, OTHER = "title", "people", "series", "chapters", "cover", "other"
KINDS = {TITLE: "Title", PEOPLE: "Author and narrator", SERIES: "Series", CHAPTERS: "Chapters", COVER: "Cover",
         OTHER: "Other tags"}
FIELDS = {TITLE: ("title", "SUBTITLE"), PEOPLE: ("author", "narrator"), SERIES: ("series", "part")}
SAME_LENGTH = 2             # seconds between two copies of one recording
CLOSE = 0.01                # as part of the length: times that can be moved to the pauses nearby
SAME_ALONE, LONG = 0.5, 30 * 60     # seconds, for a book that nothing but its length is known of
FILE_KIND, FILE_VERSION = "audiobook metadata", 1
MOST_BYTES = 500_000_000
# The tags that the other kinds are about, and what a program writes about itself.
_NOT_OTHER = {"TITLE", "ALBUM", "SUBTITLE", "ARTIST", "AUTHOR", "COMPOSER", "NARRATOR", "GROUPING", "ENCODER",
              "ENCODED_BY", "TRACK", "DISC", *engine.LONE_PARTS, *engine.OTHER_SERIES, *engine.OTHER_PARTS,
              *(tag for pair in engine.SERIES_TAGS for tag in pair)}


class CannotRead(Exception):
    """The message can be shown to the user."""


@dataclass
class Record:
    """What is known about one book. cover is None if nobody looked, and empty if there is none."""
    place: str                      # its file
    title: str
    author: str
    duration: float
    tags: dict
    chapters: list
    names: list = field(default_factory=list)       # all titles that it had
    unsure: list = field(default_factory=list)      # as in engine.Book, as pairs
    lost: tuple = ("", 0)
    cover: bytes | None = None
    when: float = 0

    @classmethod
    def of(cls, book, cover=None):
        old = book.original_tags()
        titles = [book.title, *(old.get(name, [""])[0] for name in ("ALBUM", "TITLE"))]
        return cls(str(book.originals[0]), book.title or book.path.stem, book.author, book.duration,
                   {name: list(values) for name, values in book.tags.items()}, [list(c) for c in book.chapters],
                   list(dict.fromkeys(filter(None, map(simple, titles)))), [list(x) for x in book.doubts.items()],
                   tuple(book.lost if book.not_heard else ("", 0)), cover, time.time())

    def as_book(self):
        """To read its tags in the same way as those of a file."""
        return engine.Book(Path(self.place), duration=self.duration, tags=self.tags,
                           chapters=[tuple(chapter) for chapter in self.chapters])

    def fits(self, book):
        """Whether this seems to be the same recording as that of the book."""
        if abs(self.duration - book.duration) > SAME_LENGTH:
            return False
        asin = self.tags.get("ASIN")
        names = {simple(book.title), simple(book.path.stem)} - {""}
        return bool(asin and asin == book.tags.get("ASIN") or names & {*self.names, simple(Path(self.place).stem)})

    def may_fit(self, book):
        """Whether only the length says so, for a long book whose file does not tell what it is."""
        return (nameless(book) and book.duration > LONG and abs(self.duration - book.duration) <= SAME_ALONE)


def nameless(book):
    return not book.title.strip() and not book.author.strip()


def _others(book):
    """{field: text} of the tags that have no kind of their own."""
    return {name: book.get(name) for name in book.tags if name not in _NOT_OTHER}


def _chapters_differ(one, other):
    return len(one) != len(other) or any(abs(a[0] - b[0]) > 0.05 or a[1] != b[1] for a, b in zip(one, other))


def chapters_do_not_fit(record, book):
    return bool(engine.chapter_problem([tuple(chapter) for chapter in record.chapters], book.duration))


def has(record, kind):
    """Whether the record has anything of this kind."""
    known = record.as_book()
    if kind in FIELDS:
        return any(known.get(name) for name in FIELDS[kind])
    return bool(record.cover if kind == COVER else len(record.chapters) > 1 if kind == CHAPTERS else _others(known))


def differences(record, book):
    """{kind: [(field, now, new)]} of what the book would get. What the record does not have is left alone."""
    known, found = record.as_book(), {}
    wanted = {kind: {name: known.get(name) for name in names} for kind, names in FIELDS.items()}
    wanted[OTHER] = _others(known)
    for kind, values in wanted.items():
        if some := [(name, book.get(name), text) for name, text in values.items() if text and text != book.get(name)]:
            found[kind] = some
    chapters = [tuple(chapter) for chapter in record.chapters]
    if (len(chapters) > 1 and _chapters_differ(chapters, book.chapters)
            and not chapters_do_not_fit(record, book)):
        found[CHAPTERS] = [("chapters", str(len(book.chapters) or ""), str(len(chapters)))]
    if record.cover and (not book.has_cover or len(record.cover) != book.cover_size):
        found[COVER] = [("cover", f"{book.cover_size // 1000} kB" if book.has_cover else "",
                         f"{len(record.cover) // 1000} kB")]
    return found


def apart(record, book):
    """How far the lengths are from each other, as part of the longer one."""
    return abs(record.duration - book.duration) / max(record.duration, book.duration, 1)


def advised(record, book):
    """({kind: changes}, the kinds that make sense). As differences(), but another recording only fills what is empty,
    where something is. Its narrator and its chapters are for about the same length."""
    changes = differences(record, book)
    if abs(record.duration - book.duration) <= SAME_LENGTH:
        return changes, set(changes)
    close, good = apart(record, book) <= CLOSE, set()
    for kind, some in changes.items():
        if kind == CHAPTERS:
            good |= {kind} if close else set()
        elif empty := [change for change in some if not change[1] and (close or change[0] != "narrator")]:
            changes[kind] = empty
            good.add(kind)
    return changes, good


@dataclass
class Known:
    """A book that another one could get something from. cover says whether it has one."""
    record: Record
    edited: bool        # it is one that was edited before, and not one of the list
    cover: bool

    @cached_property
    def facts(self):
        return Facts(self.record.as_book())

    @cached_property
    def has(self):
        """What it has, in the order in which it is told to the user."""
        known = self.record.as_book()
        return [*["chapters"] * (len(known.chapters) > 1), *["cover"] * bool(self.cover),
                *(name for name in ("title", "series", "author", "narrator") if known.get(name))]


def lacking(book):
    """What a book does not have. One chapter for all of it is as good as none."""
    return [*["chapters"] * (len(book.chapters) < 2), *["cover"] * (not book.has_cover),
            *(name for name in ("title", "series", "author", "narrator") if not book.get(name))]


def _versions(book, known):
    """[(Known, what the book would get)] of other versions of the same book, the closest length first."""
    facts, missing, own, found = Facts(book, book.originals[0].stem), lacking(book), {str(p) for p in book.originals}, []
    for other in known if missing else ():
        gets = [name for name in other.has if name in missing
                and (name != "narrator" or apart(other.record, book) <= CLOSE)]
        if gets and other.record.place not in own and not difference(facts, other.facts):
            found.append((other, gets))
    return sorted(found, key=lambda one: (abs(one[0].record.duration - book.duration), -len(one[0].has)))


def versions(book, records):
    """Those records that are of another version of this book and have something that it lacks, the best one first."""
    return [other.record for other, _ in _versions(book, [Known(record, False, record.cover) for record in records])]


@dataclass
class Offer:
    """Where a book that was just added could get its metadata from."""
    book: engine.Book
    title: str              # of the other one
    sure: bool              # otherwise only the length says that it is the same recording
    edited: bool            # see Known
    missing: tuple = ()     # for another version of the book: what the new one lacks


def offers(books, listed, library, say=None):
    """An Offer for every one of these books that is known already: edited before, or in the list with more metadata.

    First the same recording, then one of the same length if nothing says what the book is, and then another version of
    the book. say(text) hears why there is none for a book that lacks something.
    """
    ours = [Known(Record.of(other), False, other.has_cover) for other in listed]
    listed_places = {known.record.place for known in ours}
    before, found = library.known(), []
    every = [*ours, *(known for known in before if known.record.place not in listed_places)]
    # By their length, because there can be many. The newest of those that were edited comes first.
    sides = [(some, [known.record.duration for known in some]) for some in
             (sorted(side, key=lambda known: known.record.duration) for side in (before, ours))]
    for book in books:
        own, missing, ways = {str(path) for path in book.originals}, set(lacking(book)), []
        for some, lengths in sides:
            near = some[bisect_left(lengths, book.duration - SAME_LENGTH):
                        bisect_right(lengths, book.duration + SAME_LENGTH)]
            ways += sorted((known for known in near if known.record.place not in own and (
                differences(known.record, book) if known.edited else missing.intersection(known.has))),
                key=lambda known: -known.record.when if known.edited else 0)
        for fits, sure in ((Record.fits, True), (Record.may_fit, False)):
            if good := next((known for known in ways if fits(known.record, book)), None):
                found.append(Offer(book, good.record.title, sure, good.edited))
                break
        else:
            if others := _versions(book, every):
                good, gets = others[0]
                found.append(Offer(book, good.record.title, False, good.edited, tuple(gets)))
            elif say and missing:
                say(_why_none(book, [known for known in every if known.record.place not in own]))
    return found


def _why_none(book, every):
    """For the debug log: what is most like this book, and why it is not offered."""
    name = f"No metadata to offer for “{short(book.title or book.path.stem, 60)}”"
    if not every:
        return f"{name}: no other book is known"
    facts = Facts(book, book.originals[0].stem)

    def alike(known):
        words = facts.words | known.facts.words
        return len(facts.words & known.facts.words) / max(1, len(words)), -abs(known.record.duration - book.duration)
    other = max(every, key=alike)
    why = difference(facts, other.facts) or "it has nothing that is missing here"
    seconds = other.record.duration - book.duration
    return (f"{name}. The nearest is “{short(other.record.title, 60)}”, {abs(seconds):.1f} s "
            f"{'longer' if seconds >= 0 else 'shorter'}, but {why}")


def take(record, book, kinds):
    """Puts these kinds into the book, see advised(). Its file does not change."""
    changes, _ = advised(record, book)
    for kind in (kind for kind in KINDS if kind in kinds and kind in changes):
        if kind == CHAPTERS:
            book.set_chapters([tuple(chapter) for chapter in record.chapters])
            book.unsure, book.lost = {start: why for start, why in record.unsure}, tuple(record.lost)
        elif kind == COVER:
            book.set_cover(record.cover)
        else:
            for name, _, text in changes[kind]:
                book.set(name, text)


# ---------------------------------------------------------------- a file with metadata

def _packed(record):
    return asdict(record) | {"cover": None if record.cover is None else base64.b64encode(record.cover).decode()}


def _unpacked(data):
    """A Record of what a file says, which can be anything."""
    number, text = (int, float), str
    record = Record(**{name: data[name] for name in ("place", "title", "author", "duration", "tags", "chapters",
                                                     "names", "unsure", "lost", "when")},
                    cover=None if data["cover"] is None else base64.b64decode(data["cover"], validate=True))
    good = (all(isinstance(x, text) for x in (record.place, record.title, record.author, *record.names))
            and isinstance(record.duration, number) and isinstance(record.tags, dict)
            and all(isinstance(name, text) and isinstance(values, list) and values
                    and all(isinstance(value, text) for value in values) for name, values in record.tags.items())
            and all(isinstance(start, number) and isinstance(name, text) for start, name in record.chapters)
            and all(isinstance(start, number) and isinstance(why, text) for start, why in record.unsure)
            and isinstance(record.lost[0], text) and isinstance(record.lost[1], int))
    if not good:
        raise ValueError("Something in it has the wrong form.")
    # Only the kind that the app itself would accept as a cover.
    if record.cover and not record.cover.startswith((b"\xff\xd8", b"\x89PNG")):
        record.cover = None
    record.lost = tuple(record.lost)
    return record


def write(path, records):
    path = Path(path)
    part = path.with_name(path.name + ".part")
    try:
        part.write_text(json.dumps({"kind": FILE_KIND, "version": FILE_VERSION, "books": list(map(_packed, records))},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)


def read(path):
    path = Path(path)
    try:
        if path.stat().st_size > MOST_BYTES:
            raise CannotRead(f"{path.name} is too large.")
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("kind") != FILE_KIND:
            raise CannotRead(f"{path.name} has no metadata that was exported by this app.")
        if data["version"] > FILE_VERSION:
            raise CannotRead(f"{path.name} was made by a newer version of this app.")
        return [_unpacked(book) for book in data["books"]]
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
        raise CannotRead(f"{path.name} could not be read. {error}") from None


# ---------------------------------------------------------------- what the app remembers

class Library:
    """The metadata of every book that was edited, also after it is gone from the list."""

    def __init__(self, folder):
        self.file = Path(folder) / "library.db"

    def _open(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        base = sqlite3.connect(self.file, timeout=10)
        base.execute("create table if not exists books (place text primary key, duration real, data text, cover blob)")
        return base

    def put(self, records):
        """Replaces what was known. A record without a look at the cover keeps the one from before."""
        with closing(self._open()) as base, base:
            for record in records:
                base.execute(
                    "insert into books values (?, ?, ?, ?) on conflict (place) do update set duration = excluded.duration, "
                    "data = excluded.data, cover = coalesce(excluded.cover, cover)",
                    (record.place, record.duration, json.dumps(asdict(record) | {"cover": None}, ensure_ascii=False),
                     record.cover))

    def _read(self, where="", values=()):
        if not self.file.exists():
            return []
        with closing(self._open()) as base:
            found = base.execute(f"select data, cover from books {where}", values).fetchall()
        records = [Record(**json.loads(data) | {"cover": cover}) for data, cover in found]
        return sorted(records, key=lambda record: -record.when)

    def all(self):
        return self._read()

    def knows(self, place):
        return bool(self._read("where place = ?", (str(place),)))

    def known(self):
        """All of them as Known, without reading the covers."""
        if not self.file.exists():
            return []
        with closing(self._open()) as base:
            found = base.execute("select data, coalesce(length(cover), 0) from books").fetchall()
        return [Known(Record(**json.loads(data)), True, bool(cover)) for data, cover in found]

    def forget(self, places):
        with closing(self._open()) as base, base:
            base.executemany("delete from books where place = ?", [(place,) for place in places])
