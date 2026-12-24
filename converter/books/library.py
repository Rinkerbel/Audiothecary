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
from pathlib import Path

from converter.audio import engine
from converter.books.suggestions import simple

TITLE, PEOPLE, SERIES, CHAPTERS, COVER, OTHER = "title", "people", "series", "chapters", "cover", "other"
KINDS = {TITLE: "Title", PEOPLE: "Author and narrator", SERIES: "Series", CHAPTERS: "Chapters", COVER: "Cover",
         OTHER: "Other tags"}
FIELDS = {TITLE: ("title", "SUBTITLE"), PEOPLE: ("author", "narrator"), SERIES: ("series", "part")}
SAME_LENGTH = 2             # seconds between two copies of one recording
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


def has_more(other, book):
    """Whether the other book has something important that this one lacks."""
    return (any(other.get(name) and not book.get(name) for name in ("title", "author", "narrator", "series"))
            or other.has_cover and not book.has_cover or len(other.chapters) > 1 and not book.chapters)


@dataclass
class Offer:
    """Where a book that was just added could get its metadata from."""
    book: engine.Book
    title: str          # of the other one
    sure: bool          # otherwise only the length says that it is the same recording
    edited: bool        # it is one that was edited before, and not one of the list


def offers(books, listed, library):
    """An Offer for every one of these books that is known already: edited before, or in the list with more metadata."""
    by_length = sorted(listed, key=lambda other: other.duration)
    lengths, found = [other.duration for other in by_length], []
    for book, records in library.near(books):
        own = {str(path) for path in book.originals}
        ways = [(record, record, True) for record in records if record.place not in own and differences(record, book)]
        near = by_length[bisect_left(lengths, book.duration - SAME_LENGTH):
                         bisect_right(lengths, book.duration + SAME_LENGTH)]
        ways += [(Record.of(other), other, False) for other in near if other is not book and has_more(other, book)]
        for fits, sure in ((Record.fits, True), (Record.may_fit, False)):
            if good := next((way for way in ways if fits(way[0], book)), None):
                found.append(Offer(book, good[0].title, sure, good[2]))
                break
    return found


def take(record, book, kinds):
    """Puts these kinds into the book. Its file does not change."""
    changes = differences(record, book)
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

    def near(self, books):
        """(book, records of about the same length, the newest first) for each of these."""
        base = self._open() if self.file.exists() else None
        try:
            for book in books:
                found = base.execute("select data from books where duration between ? and ?", (
                    book.duration - SAME_LENGTH, book.duration + SAME_LENGTH)).fetchall() if base else []
                records = [Record(**json.loads(data)) for data, in found]
                yield book, sorted(records, key=lambda record: -record.when)
        finally:
            if base:
                base.close()

    def forget(self, places):
        with closing(self._open()) as base, base:
            base.executemany("delete from books where place = ?", [(place,) for place in places])
