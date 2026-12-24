"""All that is known about one recording, from several entries of the library that each have a part of it. No window code in
here."""

import hashlib
from dataclasses import dataclass, field

from converter.books import library
from converter.books.library import CHAPTERS, COVER, EDITED, FIELDS, FILE, KINDS, LISTED, OTHER, SEEN, SERIES, Known, Record
from converter.books.suggestions import simple

ORDER = (FILE, EDITED, LISTED, SEEN)        # whose values are proposed first
OWN = "own"         # a choice: what the book has itself
MANY_COVERS = 5     # of so many entries the cover is looked for


@dataclass
class Choice:
    """One of the values that something has."""
    values: dict                # {field: text}, empty for chapters and covers
    sources: dict               # {field: the Known that it is from}
    key: object = None          # tells it from the others

    @property
    def one(self):
        return next(iter(self.sources.values()))


def _same(text, other):
    return " ".join(text.split()).casefold() == " ".join(other.split()).casefold()


def _order(one):
    return ORDER.index(one.how), -one.record.when


def _texts(ones, name):
    found = []
    for one in ones:
        text = one.record.as_book().get(name)
        if text and not any(_same(text, other.values[name]) for other in found):
            found.append(Choice({name: text}, {name: one}, text))
    return found


def _series(ones):
    """A part only goes with its own series."""
    found = []
    for one in ones:
        book = one.record.as_book()
        if not book.series:
            continue
        there = [other for other in found if simple(other.values["series"]) == simple(book.series)]
        if any(not book.part or _same(book.part, other.values.get("part", "")) for other in there):
            continue
        if open_ := next((other for other in there if "part" not in other.values), None):
            open_.values["part"], open_.sources["part"] = book.part, one
            continue
        found.append(Choice({"series": book.series} | ({"part": book.part} if book.part else {}),
                            {"series": one} | ({"part": one} if book.part else {})))
    for choice in found:
        choice.key = tuple(choice.values.values())
    return found


def _chapters(ones, book):
    """Those with names before those that only count, and more before fewer."""
    some = [one for one in ones if len(one.record.chapters) > 1]
    some = [one for one in some if not library.chapters_do_not_fit(one.record, book)] or some
    found = []
    for one in sorted(some, key=lambda one: (library.are_automatic(name for _, name in one.record.chapters),
                                             -len(one.record.chapters))):
        if all(library._chapters_differ(one.record.chapters, other.one.record.chapters) for other in found):
            found.append(Choice({}, {CHAPTERS: one}, tuple(map(tuple, one.record.chapters))))
    return found


def _covers(ones):
    found = {}
    for one in ones:
        if one.record.cover:
            key = hashlib.sha256(one.record.cover).hexdigest()
            found.setdefault(key, Choice({}, {COVER: one}, key))
    return list(found.values())


@dataclass(eq=False)
class Together(Known):
    """What several Known of the same recording have together, for one book. Where they disagree, the best one is proposed,
    and pick() takes another one. ones have to be complete, see Library.complete()."""
    ones: list = field(default_factory=list)
    book: object = None
    choices: dict = field(default_factory=dict)     # {field: [Choice]}, with a series and its part as one
    picks: dict = field(default_factory=dict)       # {field: key of a Choice, or OWN}

    @classmethod
    def made(cls, ones, book, picks=None):
        found = cls(None, SEEN, False, ones=sorted(ones, key=_order), book=book, picks=dict(picks or {}))
        found.refresh()
        return found

    def refresh(self):
        """Again, for example because another cover is known now."""
        ones, book = self.ones, self.book
        others = dict.fromkeys(name for one in ones for name in library._others(one.record.as_book()))
        names = [name for kind, names in FIELDS.items() if kind != SERIES for name in names] + list(others)
        choices = {name: _texts(ones, name) for name in names} | {
            "series": _series(ones), CHAPTERS: _chapters(ones, book), COVER: _covers(ones)}
        self.choices = {name: some for name, some in choices.items() if some}
        record = Record(ones[0].record.place, "", "", book.duration, {}, [], cover=None if self._may_have_cover() else b"")
        record.sources, record.picked, record.own = {}, set(), set()
        into = record.as_book()
        for name, some in self.choices.items():
            pick = self.picks.get(name)
            choice = next((one for one in some if one.key == pick), some[0])
            record.sources |= choice.sources
            if pick == OWN:
                record.own |= set(choice.sources)
            elif choice.key == pick:
                record.picked |= set(choice.sources)
            for part, text in choice.values.items():
                into.set(part, text)
            if name == CHAPTERS:
                known = choice.one.record
                record.chapters, record.unsure, record.lost = known.chapters, known.unsure, known.lost
                record.duration = known.duration
            elif name == COVER:
                record.cover = choice.one.record.cover
        record.title, record.author = into.title, into.author
        record.how = self.how = ones[0].how
        self.record = record
        self.cover, self.count = bool(record.cover) or self._may_have_cover(), len(record.chapters)

    def _may_have_cover(self):
        """Whether there is one that nobody looked at yet."""
        return any(one.cover and one.record.cover is None for one in self.ones)

    def pick(self, name, key):
        self.picks[name] = key
        self.refresh()

    def disagreements(self, kind):
        """{field: [Choice]} of this kind, where there are several."""
        names = FIELDS.get(kind) or ([kind] if kind in (CHAPTERS, COVER) else
                                     [name for name in self.choices if kind_of(name) == OTHER])
        return {name: self.choices[name] for name in names if len(self.choices.get(name, ())) > 1}

    @property
    def is_useful(self):
        """Whether it is more than one of them alone, or something else."""
        def has_all(one):
            known = one.record.as_book()
            return (one.cover or not self.cover) and all(
                not library._chapters_differ(one.record.chapters, self.record.chapters) if name == CHAPTERS
                else name == COVER or all(map(known.get, some[0].values)) for name, some in self.choices.items())
        return any(map(self.disagreements, KINDS)) or not any(map(has_all, self.ones))


def kind_of(name):
    if name in (CHAPTERS, COVER):
        return name
    return next((kind for kind, names in FIELDS.items() if name in names), OTHER)


def gain(one, book):
    """What a book would get from a complete Known without that the user ticks anything."""
    changes, good = library.advised(one.record, book)
    return ({name for kind in good for name, _, _ in changes[kind]}
            | ({COVER} if one.cover and one.record.cover is None and not book.has_cover else set()))


def is_more(one, other, book):
    """Whether a Together gives the book more than this Known."""
    mine, its = gain(one, book), gain(other, book) if other else set()
    return bool(mine - its) or CHAPTERS in mine and one.count > other.count


def advised(record, book):
    """As library.advised(), which calls this, for the record of a Together. What only was read does not replace what the
    book has, unless the user picked it."""
    changes, good = library.differences(record, book), set()
    for kind, some in list(changes.items()):
        some = [change for change in some if change[0] not in record.own]
        if not some:
            del changes[kind]
            continue

        def is_good(change):
            name, now, _ = change
            how = record.sources[name].how
            if name in record.picked or how in (EDITED, FILE):
                return True
            return len(record.chapters) > len(book.chapters) if name == CHAPTERS else how != SEEN or not now
        fills = list(filter(is_good, some))
        if kind == SERIES and book.series and simple(book.series) != simple(record.as_book().series) and not any(
                name == "series" for name, *_ in fills):
            fills = []              # a part of another series
        changes[kind] = fills or some
        good |= {kind} if fills else set()
    return changes, good


def told(record, book, kinds):
    """For the log: where what the book gets is from."""
    changes, places = advised(record, book)[0], {}
    for kind in KINDS:
        for name, _, _ in changes.get(kind, ()) if kind in kinds else ():
            one = record.sources[name]
            places.setdefault(f"{one.record.place} ({one.how})", []).append(name)
    return "; ".join(f"{', '.join(names)} from {place}" for place, names in places.items())
