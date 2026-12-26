"""What a book that was just added gets from all that is known about it, also if several copies each have a part of that. No
window code in here."""

from dataclasses import dataclass, field
from pathlib import Path

from converter.audio import engine
from converter.books import library
from converter.books.library import EDITED, KINDS_OF_OFFERS, LISTED, SEEN, VERSION
from converter.books.suggestions import simple

ORDER = (EDITED, LISTED, SEEN)          # whose values go first
MANY_COVERS = 5     # of so many entries the cover is looked for
# Another recording of the same book has its own, unless it is about as long.
_OF_ONE_RECORDING = {"ASIN", "ISBN", "PUBLISHER", "DATE", "RELEASETIME", "COPYRIGHT"}


@dataclass
class Found:
    """What a book would get."""
    book: object
    edits: bool                                     # whether it also replaces what the book has
    before: list                                    # the chapters of the book
    texts: dict = field(default_factory=dict)       # {tag or field: text}
    chapters: object = None                         # the Record that they are from
    cover: bytes | None = None
    places: dict = field(default_factory=dict)      # {what it is: the file that it is from}

    def __bool__(self):
        return bool(self.texts or self.chapters or self.cover)

    @property
    def seconds(self):
        """How far the length of the recording with these chapters is from that of the book."""
        return abs(self.chapters.duration - self.book.duration) if self.chapters else 0

    def told(self):
        """For the log."""
        by_place = {}
        for name, place in self.places.items():
            by_place.setdefault(place, []).append(name)
        return "; ".join(f"{', '.join(names)} from {place}" for place, names in by_place.items())


def gather(offer, complete, listed, tools, edits=False):
    """What there is for the book of an Offer: what it does not have, or with edits all that is different in the entry that
    the user edited.

    complete is Library.complete, and listed has {place: book} of the list, for their covers.
    """
    book, found = offer.book, Found(offer.book, edits, list(offer.book.chapters))
    ones = sorted(map(complete, [offer.known] if edits else offer.ones), key=lambda one: (ORDER.index(one.how), -one.record.when))

    def wants(name):
        return name not in KINDS_OF_OFFERS or name in offer.gets

    def add(one, name, text):
        now = book.get(name)
        if text and text != now and (edits or not now) and name not in found.texts:
            found.texts[name], found.places[name] = text, one.record.place

    for one in ones:
        known = one.record.as_book()
        near = offer.how != VERSION or library.apart(one.record, book) <= library.CLOSE
        for name in ("title", "SUBTITLE", "author", "narrator", *library.others(known)):
            if wants(name) and (near or name not in _OF_ONE_RECORDING):
                add(one, name, known.get(name))
    _series(ones, book, found, wants, add)
    if wants("chapters"):
        if best := _best_chapters(ones, book):
            found.chapters, found.places["chapters"] = best.record, best.record.place
    if wants("cover") and (edits or not book.has_cover):
        for one in [one for one in ones if one.cover][:MANY_COVERS]:
            if cover := _cover(one, listed, tools):
                if not book.has_cover or len(cover) != book.cover_size:
                    found.cover, found.places["cover"] = cover, one.record.place
                break
    return found


def _series(ones, book, found, wants, add):
    """A part only goes with its own series."""
    known = [(one, one.record.as_book()) for one in ones]
    if wants("series") and (found.edits or not book.series):
        for one, other in known:
            add(one, "series", other.series)
    series = found.texts.get("series", book.series)
    for one, other in known:
        if series and simple(other.series) == simple(series):
            add(one, "part", other.part)


def _best_chapters(ones, book):
    """Those with names before those that only count, and more before fewer."""
    some = [one for one in ones if len(one.record.chapters) > 1 and not library.chapters_do_not_fit(one.record, book)
            and library.chapters_differ(one.record.chapters, book.chapters)]
    return min(some, default=None, key=lambda one: (library.are_automatic(name for _, name in one.record.chapters),
                                                    -len(one.record.chapters)))


def _cover(one, listed, tools):
    """The files can be anything by now, or gone."""
    try:
        if one.record.cover:
            return one.record.cover
        if other := listed.get(one.record.place):
            return engine.read_cover(other, tools)
    except (engine.ConversionError, OSError):
        return None
    for place, size in [(one.record.place, one.size), *one.copies] if one.how == SEEN else ():
        path = Path(place)
        try:
            if path.is_file() and path.stat().st_size == size:
                if cover := engine.read_cover(engine.read_book(path, tools), tools):
                    return cover
        except engine.Cancelled:
            raise
        except Exception:
            pass
    return None


def put(found):
    """Into the book. What it got in the meantime stays, unless these are edits. Gives whether there was anything."""
    book, done = found.book, False
    for name, text in found.texts.items():
        if found.edits or not book.get(name):
            book.set(name, text)
            done = True
    if (record := found.chapters) and book.chapters == found.before:
        book.set_chapters([tuple(chapter) for chapter in record.chapters])
        book.unsure, book.lost = {start: why for start, why in record.unsure}, tuple(record.lost)
        done = True
    if found.cover and (found.edits or not book.has_cover):
        book.set_cover(found.cover)
        done = True
    return done
