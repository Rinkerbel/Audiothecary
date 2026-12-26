"""Metadata of books apart from their files: taking it from one book to another, a file with it, and what the app
remembers of every book that it read or that was edited. No window code in here.

What is remembered is in a small database, because every edit then only writes the book that it is about.
"""

import base64
import copy
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from bisect import bisect_left, bisect_right
from collections import defaultdict
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field, replace
from functools import cached_property
from pathlib import Path

from converter.audio import engine
from converter.books.pictures import COVERS, Pictures
from converter.books.same_book import Facts, difference
from converter.books.suggestions import simple
from converter.journal import say, short

TITLE, PEOPLE, SERIES, CHAPTERS, COVER, OTHER = "title", "people", "series", "chapters", "cover", "other"
KINDS = {TITLE: "Title", PEOPLE: "Author and narrator", SERIES: "Series", CHAPTERS: "Chapters", COVER: "Cover",
         OTHER: "Other tags"}
FIELDS = {TITLE: ("title", "SUBTITLE"), PEOPLE: ("author", "narrator"), SERIES: ("series", "part")}
SAME_LENGTH = 2             # seconds between two copies of one recording
CLOSE = 0.01                # as part of the length: times that can be moved to the pauses nearby
SAME_ALONE, LONG = 0.5, 30 * 60     # seconds, for a book that nothing but its length is known of
FILE_KIND, FILE_VERSION = "audiobook metadata", 1
MOST_BYTES = 500_000_000
MOST_SEEN, MOST_OF_ONE = 5000, 3        # books that were only read, and how many states of one file
EDITED, LISTED, SEEN, FILE = "edited", "listed", "seen", "file"         # where something is known from
_AUTOMATIC = re.compile(r"\W*(?:(?:chapter|track|part|kapitel|hoofdstuk|teil|deel|disc|cd|file)\W*)?\d*\W*", re.IGNORECASE)
# The tags that the other kinds are about, and what a program writes about itself.
_NOT_OTHER = {"TITLE", "ALBUM", "SUBTITLE", "ARTIST", "AUTHOR", "COMPOSER", "NARRATOR", "GROUPING", "ENCODER",
              "ENCODED_BY", "TRACK", "DISC", *engine.LONE_PARTS, *engine.OTHER_SERIES, *engine.OTHER_PARTS,
              *(tag for pair in engine.SERIES_TAGS for tag in pair)}


# What says which book it is.
_FOR_NAMES = {"ALBUM", "TITLE", "ARTIST", "COMPOSER", "NARRATOR", "ASIN", "GROUPING", *engine.LONE_PARTS,
              *engine.OTHER_SERIES, *engine.OTHER_PARTS, *(tag for pair in engine.SERIES_TAGS for tag in pair)}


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
    how = "edited"      # where it is known from, see Known. This is not a field, so it is not written into files.
    sources = None      # {field: Known} if it is put together from several, see together.py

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
    where something is, and so does one that was only read. Its narrator and chapters are for about the same length."""
    if record.sources is not None:
        from converter.books import together
        return together.advised(record, book)
    changes, more = differences(record, book), len(record.chapters) > len(book.chapters)
    if abs(record.duration - book.duration) <= SAME_LENGTH and record.how != SEEN:
        return changes, {kind for kind in changes if kind != CHAPTERS or more or record.how != LISTED or len(book.chapters) < 2}
    close, good = apart(record, book) <= CLOSE, set()
    for kind, some in changes.items():
        if kind == CHAPTERS:
            good |= {kind} if close and (more or record.how != SEEN) else set()
        elif empty := [change for change in some if not change[1] and (close or change[0] != "narrator")]:
            changes[kind] = empty
            good.add(kind)
    return changes, good


def are_automatic(names):
    """Whether they only count, such as "Track 01". Then they say nothing about the book."""
    return all(_AUTOMATIC.fullmatch(name) for name in names)


@dataclass(eq=False)
class Known:
    """A book that another one could get something from. The record of one that was only read is not complete here, see
    Library.complete()."""
    record: Record
    how: str                # EDITED, LISTED, SEEN or FILE
    cover: bool             # whether it has one
    count: int = 0          # of its chapters
    named: bool = False     # whether those have names of their own
    size: int = 0           # of the file, for one that was only read
    digest: str = ""        # empty if the record is complete
    mark: str = ""          # which chapters
    has: tuple = ()         # what it has, in the order in which it is told to the user
    copies: list = field(default_factory=list)      # (place, size) of other files with nothing more than this one
    parts: list = field(default_factory=list)       # Known of its single files, see without_parts()

    @classmethod
    def of(cls, record, how=LISTED, cover=None, size=0, digest=""):
        known, record.how = record.as_book(), how
        cover = bool(record.cover) if cover is None else bool(cover)
        return cls(record, how, cover, len(record.chapters), not are_automatic(name for _, name in record.chapters), size,
                   digest, _mark(record.chapters), (*["chapters"] * (len(record.chapters) > 1), *["cover"] * cover,
                            *(name for name in ("title", "series", "author", "narrator") if known.get(name))))

    @cached_property
    def facts(self):
        return Facts(self.record.as_book())

    def gives(self, book, without=()):
        """What the book lacks and this one has. without has what somebody took out of it on purpose, see was_taken_out."""
        def lacks(name):
            if name == "cover":
                return not book.has_cover
            if name != "chapters":
                return not book.get(name)
            count = len(book.chapters)
            return count < 2 or self.count > count and (
                self.count >= 1.5 * count + 2 or self.named and are_automatic(book.chapter_names))
        return [name for name in self.has if lacks(name)
                and (self.mark if name == "chapters" else name) not in without]


def lacking(book):
    """What a book does not have. One chapter for all of it is as good as none."""
    return [*["chapters"] * (len(book.chapters) < 2), *["cover"] * (not book.has_cover),
            *(name for name in ("title", "series", "author", "narrator") if not book.get(name))]


SAME, MAYBE, VERSION = "same", "maybe", "version"


class Shelf:
    """Finds what is known about a book, also among thousands."""

    def __init__(self, known):
        self.known = sorted(known, key=lambda one: one.record.duration)
        self.lengths = [one.record.duration for one in self.known]

    @cached_property
    def _index(self):
        """Words, names and volumes: the books with them."""
        words, names, volumes = defaultdict(list), defaultdict(list), defaultdict(list)
        for one in self.known:
            for word in one.facts.words:
                words[word].append(one)
            for name in one.facts.own[0]:
                names[name].append(one)
            volumes[one.facts.own[1:]].append(one)
        return words, names, volumes

    @cached_property
    def _series(self):
        found = defaultdict(list)
        for one in self.known:
            _, series, part = one.facts.own
            if series and part:
                found[series].append((part, one))
        return found

    def volumes(self, book, most=3):
        """The closest other volumes of the series of a book, each of them once."""
        _, series, part = Facts(book, book.originals[0].stem).own
        others = {}
        for other, one in self._series.get(series, ()):
            if other != part and (other not in others or len(one.has) > len(others[other].has)):
                others[other] = one

        def number(text):
            return float(text) if re.fullmatch(r"\d+(\.\d+)?", text) else 9999
        return [others[other] for other in sorted(others, key=lambda text: (
            abs(number(text) - number(part or "0")), number(text)))[:most]]

    def candidates(self, facts):
        """Those that could be another version. A word that very many have says nothing."""
        words, names, volumes = self._index
        most, found = max(50, len(self.known) // 50), {}
        groups = [group for word in facts.words if len(group := words.get(word, ())) <= most]
        groups += [names.get(name, ()) for name in facts.own[0]]
        if all(facts.own[1:]):
            groups.append(volumes.get(facts.own[1:], ()))
        for group in groups:
            found |= dict.fromkeys(group)
        return list(found)

    def like(self, book, without=()):
        """(SAME, MAYBE, VERSION or nothing, [(Known, what the book would get)]), the best one first.

        SAME is the same recording, MAYBE only has the same length, and VERSION is of the same book. What is known about
        the file itself only counts if it had more before.
        """
        own = {str(path) for path in book.originals}

        def useful(one):
            return one.how == FILE or one.record.place not in own or one.how != LISTED and one.gives(book, without)

        def order(entry):
            one, gets = entry
            return (one.how != FILE, not gets, "chapters" not in gets, (EDITED, LISTED, SEEN, FILE).index(one.how),
                    -one.named, -one.count, -len(one.has), -one.record.when)
        near = [one for one in self.known[bisect_left(self.lengths, book.duration - SAME_LENGTH):
                                          bisect_right(self.lengths, book.duration + SAME_LENGTH)] if useful(one)]
        for fits, how in ((Record.fits, SAME), (Record.may_fit, MAYBE)):
            if found := [(one, one.gives(book, without)) for one in near if fits(one.record, book)]:
                return how, sorted(found, key=order)
        found = self.versions(book, without)
        return VERSION if found else "", found

    def versions(self, book, without=()):
        """As like(), for other versions of the same book that have something it lacks: the closest length first."""
        own, found = {str(path) for path in book.originals}, []
        facts = Facts(book, book.originals[0].stem)
        for one in self.candidates(facts):
            gets = [name for name in one.gives(book, without)
                    if name != "narrator" or apart(one.record, book) <= CLOSE]
            if gets and one.record.place not in own and not difference(facts, one.facts):
                found.append((one, gets))
        return sorted(found, key=lambda entry: (abs(entry[0].record.duration - book.duration), -len(entry[0].has),
                                                -entry[0].count))


def grouped(ones):
    """[(Known, the others that are the same recording with nothing more)], in the same order."""
    found = []
    for one in ones:
        for head, others in found:
            if (head.record.fits(one.record.as_book()) and set(one.has) <= set(head.has)
                    and (one.count < 2 or one.mark == head.mark) and one.record.author == head.record.author
                    and simple(one.record.title) == simple(head.record.title)):
                others.append(one)
                break
        else:
            found.append((one, []))
    return found


def _folder_name(folder):
    """The folders for copies say nothing about a book. "From phone" is what the app called them first."""
    return "Copied" if folder in ("From phone", "Copied books") else folder


def told_apart(places):
    """For files that look the same in a list: as much of each path as says which one it is."""
    paths = [Path(place) for place in places]
    for levels in range(1, max((len(path.parts) for path in paths), default=1)):
        found = [os.sep.join(map(_folder_name, path.parts[:-1][-levels:])) for path in paths]
        if len(set(found)) == len(set(places)):
            return found
    return [path.name for path in paths] if len({path.name for path in paths}) == len(set(places)) else list(places)


@dataclass
class Offer:
    """Where a book that was just added could get its metadata from."""
    book: engine.Book
    known: Known
    how: str        # SAME, MAYBE or VERSION
    gets: list      # what the book lacks and would get
    copies: int = 0     # how many entries of the same recording have that together, if one alone does not
    count: int = 0      # of the chapters that it would get

    @property
    def title(self):
        return self.known.record.title


def offers(books, listed, library, say=None):
    """An Offer for every one of these books that is known already, with something that it does not have.

    First the same recording, then one of the same length if nothing says what the book is, and then another version of
    the book. say(text) hears why there is none for a book that lacks something.
    """
    shelf = Shelf([*(Known.of(Record.of(other), LISTED, other.has_cover) for other in listed), *library.known()])
    taken_out, found = library.taken_out() if books else {}, []
    for book in books:
        without = taken_out.get(book.size, ())
        how, ways = shelf.like(book, without)
        own = {str(path) for path in book.originals}
        good = next(((one, gets) for one, gets in ways if gets or one.how == EDITED and one.record.place not in own
                     and set(differences(one.record, book)) - {_KIND_OF[name] for name in map(_plain, without)}), None)
        if not good and how != VERSION and (ways := shelf.versions(book, without)):
            how, good = VERSION, ways[0]
        if good:
            found.append(Offer(book, good[0], how, good[1], count=good[0].count))
            every = [name for name in _KIND_OF if any(name in gets for _, gets in ways)]
            if how == SAME and set(every) - set(good[1]):
                best = max((one for one, gets in ways if "chapters" in gets), key=lambda one: (one.named, one.count),
                           default=good[0])
                found[-1] = Offer(book, good[0], how, every, len(ways), best.count)
        elif say and set(lacking(book)) - set(map(_plain, without)):
            say(_why_none(book, shelf, own))
    return found


_KIND_OF = {"chapters": CHAPTERS, "cover": COVER, "title": TITLE, "series": SERIES, "author": PEOPLE, "narrator": PEOPLE}


def _why_none(book, shelf, own):
    """For the debug log: what is most like this book, and why it is not offered."""
    name = f"No metadata to offer for “{short(book.title or book.path.stem, 60)}”"
    facts, place = Facts(book, book.originals[0].stem), bisect_left(shelf.lengths, book.duration)
    every = [one for one in [*shelf.candidates(facts), *shelf.known[max(0, place - 10):place + 10]]
             if one.record.place not in own]
    if not every:
        return f"{name}: no other book is known"

    def alike(one):
        words = facts.words | one.facts.words
        return len(facts.words & one.facts.words) / max(1, len(words)), -abs(one.record.duration - book.duration)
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

def _digest(record, cover):
    text = json.dumps([sorted(record.tags.items()), record.chapters, round(record.duration, 1), bool(cover)])
    return hashlib.sha256(text.encode()).hexdigest()[:20]


def was_taken_out(book):
    """What the file of a book has, and the edited book no longer, so that nobody is asked whether it is missing. For
    chapters with which ones, because others can be found for the book later."""
    before = copy.copy(book)
    before.undo_edits()
    fewer = {_mark(before.chapters)} if len(book.chapters) < len(before.chapters) else set()
    return set(lacking(book)) - set(lacking(before)) - {"chapters"} | fewer


def still_out(names, book):
    """Which of these from an earlier time this book still does not have."""
    return {name for name in names if name != _plain(name) or name in lacking(book)}


def _mark(chapters):
    """Tells these chapters from others."""
    text = json.dumps([[round(start, 1), name] for start, name in chapters])
    return f"chapters:{hashlib.sha256(text.encode()).hexdigest()[:12]}"


def _plain(name):
    return name.partition(":")[0]


def sources(listed, known):
    """What somebody can choose from: all of these Known, but only once for every file, unless it had more before."""
    best = {}
    for one in sorted([*known, *listed], key=lambda one: ((EDITED, LISTED, SEEN).index(one.how), -one.record.when)):
        there = best.setdefault(one.record.place, [])
        if not any(other.count >= one.count and set(other.has) >= set(one.has) for other in there):
            there.append(one)
    return [one for some in best.values() for one in some]


def without_parts(known, listed, joined):
    """These Known without the single files of books that were joined from them, which only say something about a part.

    listed has (files, seconds) of the joined books in the list, and joined the files of others that were joined once. For
    those, the files are left out if the whole book is known too.
    """
    def key(place):
        return os.path.normcase(str(place))
    by_place, gone = defaultdict(list), set()
    for one in known:
        one.parts = []
        by_place[key(one.record.place)].append(one)
    groups = [({key(file) for file in files}, seconds) for files, seconds in listed]
    there = set().union(*(files for files, _ in groups))
    groups += [(files, None) for files in ({key(file) for file in some} for some in joined) if not files & there]
    for files, seconds in groups:
        ones = [one for file in files for one in by_place.get(file, ())]
        if seconds is None:
            seconds = sum(min(one.record.duration for one in by_place[file]) for file in files if file in by_place)
        whole = [one for one in ones if one.record.duration >= seconds - SAME_LENGTH]
        if len(ones) == len(whole) or not whole and files.isdisjoint(there):
            continue
        parts = [one for one in ones if one not in whole]
        gone |= set(map(id, parts))
        for one in whole:
            one.parts = parts
    return [one for one in known if id(one) not in gone]


def _says_anything(record, cover):
    """Not only a title that is the name of the file, which every program can read from the file itself."""
    known = record.as_book()
    named = known.title and simple(known.title) != simple(Path(record.place).stem)
    return bool(named or cover or len(record.chapters) > 1 or known.author or known.narrator or known.series
                or _others(known))


def _has_all_of(one, its_cover, other, cover):
    """Whether a Record has everything of another one of the same recording."""
    chapters = len(other.chapters) < 2 or _mark(one.chapters) == _mark(other.chapters)
    return bool(chapters and (its_cover or not cover) and all(
        one.tags.get(name) == values for name, values in other.tags.items() if name not in ("ENCODER", "ENCODED_BY")))


# Of a row in books. Older versions write covers there, and one that is empty says that the book has none.
_HAS_COVER = "coalesce(length(cover), (select 1 from cover_of where cover_of.place = books.place), 0)"


def _picture(digest):
    """The name of its file."""
    return "cover-" + digest[:24]


class Library:
    """The metadata of every book that was edited, and what was in the files of all others that were read, also after they
    are gone from the list.

    What see() and expect() get is known at once, and flush() and put() write it, which can be in the background.
    """

    def __init__(self, folder, pictures=None):
        self.file = Path(folder) / "library.db"
        self.pictures = pictures or Pictures(folder)
        self.pictures.users.append(self._used)
        self.lock = threading.RLock()       # for what is in memory
        self.writing, self.preparing = threading.Lock(), threading.Lock()
        self.waiting, self.expected = [], {}
        self.loaded = {}                    # (place, digest): Known, so that thousands are only read once
        self.loading, self.tidy = threading.Lock(), False

    def _open(self, wait=10):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        base = sqlite3.connect(self.file, timeout=wait)
        with self.preparing:        # or two threads add the same column to a new file
            base.execute("create table if not exists books (place text primary key, duration real, data text, cover blob)")
            base.execute("create table if not exists seen (place text, digest text, data text, cover int, count int, size int, "
                         "seen real, primary key (place, digest))")
            base.execute("create table if not exists taken_out (size int primary key, names text)")
            # cover_of says which picture a book has. The pictures are files, see pictures.py, and only older versions put them
            # into covers, from where _tidy() takes them.
            base.execute("create table if not exists covers (digest text primary key, data blob)")
            base.execute("create table if not exists cover_of (place text primary key, digest text)")
            # Other files with nothing more than what is known from the file "of".
            base.execute("create table if not exists copies (place text primary key, size int, seen real, of text, digest text)")
            if not any(name == "duration" for _, name, *_ in base.execute("pragma table_info(seen)")):
                base.execute("alter table seen add column duration real")
                base.execute("update seen set duration = json_extract(data, '$.duration')")
                base.commit()
            base.execute("create index if not exists seen_duration on seen (duration)")
        return base

    # ---- those that were edited

    def expect(self, records, undone=()):
        """They will be written, but maybe after their covers are read. Those that were undone are forgotten."""
        with self.lock:
            self.expected |= {record.place: record for record in records}
            for place in undone:
                self.expected.pop(place, None)

    def finish(self):
        """Before the app closes: what is still to be written, without a look at the covers."""
        self.flush()
        with self.lock:
            left = list(self.expected.values())
        if left:
            self.put(left)

    def put(self, records):
        """Replaces what was known. A record without a look at the cover keeps the one from before."""
        with self.pictures.holding([record.cover for record in records if record.cover]):
            with self._changing() as base:
                for record in records:
                    base.execute(
                        "insert into books (place, duration, data) values (?, ?, ?) on conflict (place) do update set "
                        "duration = excluded.duration, data = excluded.data",
                        (record.place, record.duration, json.dumps(asdict(record) | {"cover": None}, ensure_ascii=False)))
                    if record.cover is not None:
                        self._note_cover(base, record.place, record.cover)
        self._shrink(always=False)
        with self.lock:
            for record in records:
                if self.expected.get(record.place) is record:
                    del self.expected[record.place]

    @contextmanager
    def _changing(self):
        """One change of the books. Afterwards the pictures that no book has any more are gone."""
        with closing(self._open()) as base:
            with base:
                before = self._names(base)
                yield base
                base.execute("delete from cover_of where place not in (select place from books)")
                base.execute("delete from covers where digest not in (select digest from cover_of)")
                left = before - self._names(base)
        self.pictures.release(left)

    @staticmethod
    def _note_cover(base, place, cover):
        """Its file is there already."""
        base.execute("update books set cover = ? where place = ?", (None if cover else b"", place))
        base.execute("delete from cover_of where place = ?", (place,))
        if cover:
            base.execute("insert into cover_of values (?, ?)", (place, hashlib.sha256(cover).hexdigest()))

    @staticmethod
    def _names(base):
        """Of the pictures that books have."""
        return {_picture(digest) for digest, in base.execute("select distinct digest from cover_of")}

    def _used(self):
        if not self.file.exists():
            return set()
        with closing(self._open(wait=0.2)) as base:         # the window can be waiting for this
            return self._names(base)

    def _cover(self, base, place):
        """None if nobody looked, or if the picture is gone."""
        for sql in ("select cover from books where place = ?",
                    "select data from covers join cover_of on covers.digest = cover_of.digest where cover_of.place = ?"):
            row = base.execute(sql, (place,)).fetchone()
            if row and row[0] is not None:
                return row[0]
        if row := base.execute("select digest from cover_of where place = ?", (place,)).fetchone():
            try:
                return self.pictures.read(_picture(row[0]))
            except OSError:
                pass
        return None

    def with_covers(self):
        """The places of the edited books that have one."""
        if not self.file.exists():
            return []
        with closing(self._open()) as base:
            return [place for place, in base.execute("select place from cover_of")]

    def cover(self, place):
        with closing(self._open()) as base:
            return self._cover(base, place)

    def drop_cover(self, place):
        """What else is known about this book stays."""
        with self._changing() as base:
            base.execute("delete from cover_of where place = ?", (place,))

    def all(self):
        """The edited ones with their covers, the newest first."""
        if not self.file.exists():
            return []
        with closing(self._open()) as base:
            records = [Record(**json.loads(data) | {"cover": self._cover(base, place)})
                       for place, data in base.execute("select place, data from books").fetchall()]
        return sorted(records, key=lambda record: -record.when)

    def places(self):
        """Of the edited books."""
        if not self.file.exists():
            return set()
        with closing(self._open()) as base:
            return {place for place, in base.execute("select place from books")}

    def forget(self, places):
        with self.lock:
            for place in places:
                self.expected.pop(place, None)
        with self._changing() as base:
            base.executemany("delete from books where place = ?", [(place,) for place in places])
        self._shrink(always=False)

    # ---- those that were read

    def see(self, records):
        """[(Record, whether it has a cover, size of the file, whether what was edited is still about this file)] of what
        is in files."""
        with self.lock:
            self.waiting += [(record, bool(cover), size, mine, _digest(record, cover))
                             for record, cover, size, mine in records]

    def take_out(self, size, names):
        """The file of this size was written without them on purpose."""
        with closing(self._open()) as base, base:
            base.execute("insert or replace into taken_out values (?, ?)", (size, json.dumps(sorted(names))))

    def taken_out(self):
        """{size of a file: what somebody took out of it}"""
        if not self.file.exists():
            return {}
        with closing(self._open()) as base:
            return {size: json.loads(names) for size, names in base.execute("select size, names from taken_out")}

    def flush(self):
        with self.writing:
            if not self.tidy and self.file.exists():
                self._tidy()
            self.tidy = True
            self._flush()

    def _tidy(self):
        """At the start: what older versions wrote in another way."""
        with closing(self._open()) as base:
            older = base.execute("pragma user_version").fetchone()[0] < 1
            if older:
                self._leave_out_double_ones(base)
            try:
                moved = self._covers_into_files(base)
            except (OSError, sqlite3.Error) as error:       # such as a full disk. The next start goes on with it
                say(f"The covers in library.db could not be moved to the folder {COVERS}: {error}")
                moved = False
        self._shrink(always=older or moved)

    def _covers_into_files(self, base):
        """One by one, and until then each is read where it was. Gives whether there were any."""
        def move(cover, note):
            with self.pictures.holding([cover]):
                if self.pictures.read(self.pictures.name(cover)) != cover:
                    raise OSError("a picture was not written as it is")
                with base:
                    note()

        places = base.execute("select place from books where length(cover) > 0").fetchall()
        for place, in places:
            [(cover,)] = base.execute("select cover from books where place is ?", (place,))
            move(cover, lambda: self._note_cover(base, place, cover))
        digests = base.execute("select digest from covers").fetchall()
        for digest, in digests:
            [(cover,)] = base.execute("select data from covers where digest = ?", (digest,))
            move(cover, lambda: base.execute("delete from covers where digest = ?", (digest,)))
        return bool(places or digests)

    def _leave_out_double_ones(self, base):
        """And empty ones."""
        with base:
            rows = base.execute("select data, cover, size, digest from seen order by count desc, seen desc").fetchall()
            base.execute("delete from seen")
            for data, cover, size, digest in rows:
                self._store(base, Record(**json.loads(data)), bool(cover), size, digest)
            base.execute("pragma user_version = 1")

    def _shrink(self, always=True):
        """Gives the space of what was removed back to the disk. If not always, only if it is worth the time."""
        try:
            with closing(self._open()) as base:
                base.isolation_level = None
                (pages,), (free,), (size,) = (base.execute(f"pragma {name}").fetchone()
                                              for name in ("page_count", "freelist_count", "page_size"))
                if always or free * size > 5_000_000 and free > pages / 10:
                    base.execute("vacuum")
        except sqlite3.Error:
            pass                # the space is used again by the next books

    def _store(self, base, record, cover, size, digest):
        """Adds what was in a file, unless that says nothing, or nothing more than what is known already."""
        if not _says_anything(record, cover):
            return
        near = base.execute("select place, digest, data, cover from seen where duration between ? and ?",
                            (record.duration - SAME_LENGTH, record.duration + SAME_LENGTH)).fetchall()
        for place, other, data, its_cover in near:
            if (place, other) == (record.place, digest):
                base.execute("update seen set seen = max(seen, ?), size = max(size, ?) where place = ? and digest = ?",
                             (record.when, size, place, digest))
                return
        for place, other, data, its_cover in near:
            known = Record(**json.loads(data))
            if not known.fits(record.as_book()):
                continue
            if _has_all_of(known, its_cover, record, cover):
                base.execute("update seen set seen = max(seen, ?) where place = ? and digest = ?", (record.when, place, other))
                if place != record.place:
                    base.execute("insert or replace into copies values (?, ?, ?, ?, ?)",
                                 (record.place, size, record.when, place, other))
                return
            if _has_all_of(record, cover, known, its_cover):
                [(its_size, when)] = base.execute("select size, seen from seen where place = ? and digest = ?", (place, other))
                base.execute("delete from seen where place = ? and digest = ?", (place, other))
                base.execute("update copies set of = ?, digest = ? where of = ? and digest = ?",
                             (record.place, digest, place, other))
                if place != record.place:
                    base.execute("insert or replace into copies values (?, ?, ?, ?, ?)",
                                 (place, its_size, when, record.place, digest))
        base.execute("delete from copies where place = ?", (record.place,))
        base.execute("insert into seen (place, digest, data, cover, count, size, seen, duration) values (?, ?, ?, ?, ?, ?, ?, ?)",
                     (record.place, digest, json.dumps(asdict(record) | {"cover": None}, ensure_ascii=False), cover,
                      len(record.chapters), size, record.when, record.duration))

    def _flush(self):
        with self.lock:
            now = list(self.waiting)
        if not now:
            return
        with closing(self._open()) as base, base:
            edited = {}
            for place in {record.place for record, _, _, mine, _ in now if not mine}:
                if row := base.execute(f"select data, {_HAS_COVER} from books where place = ?",
                                       (place,)).fetchone():
                    edited[place] = Record(**json.loads(row[0])), bool(row[1]), 0
            # The edits were written into the file, or this is another file by now. Later edits would replace what is
            # known from before, so that stays here.
            old = [(record, cover, size, _digest(record, cover)) for record, cover, size in edited.values()]
            for record, cover, size, digest in [*old, *((r, cover, size, digest) for r, cover, size, _, digest in now)]:
                self._store(base, record, cover, size, digest)
            for place in {record.place for record, *_ in now}:
                states = base.execute("select digest from seen where place = ? order by seen desc", (place,)).fetchall()
                if len(states) > MOST_OF_ONE:       # the newest ones, and the one with the most chapters
                    base.execute("delete from seen where place = ?1 and digest not in (select digest from seen where "
                                 "place = ?1 order by seen desc limit ?2) and digest not in (select digest from seen "
                                 "where place = ?1 order by count desc, seen desc limit 1)", (place, MOST_OF_ONE))
            base.execute("delete from seen where rowid not in (select rowid from seen order by seen desc limit ?)",
                         (MOST_SEEN,))
            base.execute("delete from copies where not exists "
                         "(select 1 from seen where seen.place = copies.of and seen.digest = copies.digest)")
        with self.lock:
            del self.waiting[:len(now)]

    def known(self):
        """All of them as Known, without the covers. Of those that were only read there is just enough to compare them,
        because there can be thousands."""
        with self.lock:
            expected, waiting = dict(self.expected), list(self.waiting)
        found = {place: Known.of(record, EDITED) for place, record in expected.items()}
        seen = {(record.place, digest): Known.of(record, SEEN, cover, size) for record, cover, size, _, digest in waiting
                if _says_anything(record, cover)}
        if not self.file.exists():
            return [*found.values(), *seen.values()]
        with self.loading, closing(self._open()) as base:       # the window can still use what is in memory
            base.execute("begin")       # all of it from one moment, also if a file gets another name meanwhile
            for data, cover in base.execute(f"select data, {_HAS_COVER} from books"):
                record = Record(**json.loads(data))
                # What is still to be written is newer, but its cover may not be known yet.
                found[record.place] = Known.of(expected.get(record.place, record), EDITED, cover)
            there = dict.fromkeys(base.execute("select place, digest from seen").fetchall())
            new = [key for key in there if key not in self.loaded]
            rows = base.execute("select place, digest, data, cover, size from seen") if len(new) > 100 else (
                row for key in new for row in base.execute(
                    "select place, digest, data, cover, size from seen where place = ? and digest = ?", key))
            for place, digest, data, cover, size in rows:
                one = Known.of(Record(**json.loads(data)), SEEN, cover, size, digest)
                one.record.chapters = []
                one.record.tags = {name: one.record.tags[name] for name in _FOR_NAMES if name in one.record.tags}
                self.loaded[place, digest] = one
            copies = defaultdict(list)
            for place, size, of, digest in base.execute("select place, size, of, digest from copies"):
                copies[of, digest].append((place, size))
            self.loaded = {key: self.loaded[key] for key in there}
            for key, one in self.loaded.items():
                one.copies = copies.get(key, [])
            return [*found.values(), *{**self.loaded, **seen}.values()]

    def drop(self, ones, listed=()):
        """Forgets these Known, and their single files if they were joined. Of a file in listed, the places of the books in
        the list, only this state of it."""
        ones = [*ones, *(part for one in ones for part in one.parts)]
        whole = {one.record.place for one in ones} - set(listed)
        states = {(one.record.place, one.digest) for one in ones if one.record.place not in whole and one.how == SEEN}
        with self.writing:
            with self.lock:
                self.waiting = [entry for entry in self.waiting if entry[0].place not in whole]
                for place in whole:
                    self.expected.pop(place, None)
            with self._changing() as base:
                for table in ("books", "seen", "copies"):
                    base.executemany(f"delete from {table} where place = ?", [(place,) for place in whole])
                base.executemany("delete from copies where of = ?", [(place,) for place in whole])
                for sql in ("delete from seen where place = ? and digest = ?", "delete from copies where of = ? and digest = ?"):
                    base.executemany(sql, list(states))
        threading.Thread(target=self._shrink, daemon=True).start()

    def move(self, places):
        """{path before: path now} of the same files. What is known about a file at the new place already stays."""
        places = {str(old): str(new) for old, new in places.items()}
        self.flush()
        with self.lock:
            for old, new in places.items():
                if record := self.expected.pop(old, None):
                    self.expected.setdefault(new, replace(record, place=new))
        if not self.file.exists():
            return
        with self.writing, closing(self._open()) as base, base:
            for old, new in places.items():
                base.execute("update or ignore cover_of set place = ? where place = ?", (new, old))
                for table in ("books", "seen"):
                    base.execute(f"update or ignore {table} set place = ?1, data = json_set(data, '$.place', ?1) "
                                 "where place = ?2", (new, old))
                base.execute("update or ignore copies set place = ? where place = ?", (new, old))
                base.execute("update copies set of = ? where of = ?", (new, old))

    def size(self):
        """Of the file and the covers of these books, in bytes."""
        return self.file.stat().st_size + self.parts()[0] if self.file.exists() else 0

    def parts(self):
        """What takes the space, in bytes: (covers, how many, chapters and tags)."""
        if not self.file.exists():
            return 0, 0, 0
        with closing(self._open()) as base:
            sizes = [size for name in self._names(base) if (size := self.pictures.size(name))]
            texts = sum(base.execute(f"select coalesce(sum(length(data)), 0) from {table}").fetchone()[0]
                        for table in ("books", "seen"))
        return sum(sizes), len(sizes), texts

    def complete(self, one):
        """A copy of a Known with all that is known about it. The cover of one that was only read is not."""
        one = copy.copy(one)
        if one.how == EDITED and one.cover and one.record.cover is None and self.file.exists():
            with closing(self._open()) as base:
                one.record = replace(one.record, cover=self._cover(base, one.record.place))
        if one.digest and self.file.exists():
            with closing(self._open()) as base:
                row = base.execute("select data from seen where place = ? and digest = ?",
                                   (one.record.place, one.digest)).fetchone()
            if row:
                one.record, one.digest = Record(**json.loads(row[0])), ""
        one.record = replace(one.record)
        one.record.how = one.how
        return one
