"""Metadata of books apart from their files: taking it from one book to another, a file with it, and what the app
remembers of every book that was edited. No window code in here.

What is remembered is in a small database, because every edit then only writes the book that it is about.
"""

import base64
import json
import sqlite3
import time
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


def _others(book):
    """{field: text} of the tags that have no kind of their own."""
    return {name: book.get(name) for name in book.tags if name not in _NOT_OTHER}


def _chapters_differ(one, other):
    return len(one) != len(other) or any(abs(a[0] - b[0]) > 0.05 or a[1] != b[1] for a, b in zip(one, other))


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
            and not engine.chapter_problem(chapters, book.duration)):
        found[CHAPTERS] = [("chapters", str(len(book.chapters) or ""), str(len(chapters)))]
    if record.cover and (not book.has_cover or len(record.cover) != book.cover_size):
        found[COVER] = [("cover", f"{book.cover_size // 1000} kB" if book.has_cover else "",
                         f"{len(record.cover) // 1000} kB")]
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

    def like(self, book):
        """Records of the same recording in another place that would change something, the newest first."""
        near = self._read("where duration between ? and ?", (book.duration - SAME_LENGTH, book.duration + SAME_LENGTH))
        own = {str(path) for path in book.originals}
        return [record for record in near if record.place not in own and record.fits(book) and differences(record, book)]

    def forget(self, places):
        with closing(self._open()) as base, base:
            base.executemany("delete from books where place = ?", [(place,) for place in places])
