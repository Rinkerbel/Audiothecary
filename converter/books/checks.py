"""Looks for what may need attention before books are converted. No window code in here."""

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher

from converter.books import suggestions

# The name of every check, and what the user sees.
KINDS = {
    "swapped": "Author and narrator swapped",
    "title": "Title", "author": "Author", "narrator": "Narrator", "cover": "Cover", "series": "Series and part",
    "gaps": "Missing volumes", "spelling": "Different spellings", "double": "Books that are there twice",
    "chapters": "Chapters", "names": "Chapters with only numbers", "genre": "Genre", "description": "Description"}
USUALLY_OFF = {"names", "genre", "description"}
LONG_BOOK, LONG_CHAPTER, SHORT_CHAPTER = 1.5 * 3600, 3 * 3600, 3
SMALL_COVER = 15_000
_NUMBERED = re.compile(r"\W*(?:(?:chapter|track|part|section|kapitel|hoofdstuk|chapitre|cap[ií]tulo)\W*)?\d*\W*", re.IGNORECASE)
_LEFTOVERS = re.compile(r"\b(?:un)?abridged\b|\.(?:m4b|m4a|mp3|opus|aax)\b|\b\d{2,3} ?kbps\b|\w_\w", re.IGNORECASE)
_NOBODY = {"unknown", "unknown author", "unknown artist", "unknown narrator", "various", "various artists", "n a",
           "none", "null", "author", "artist", "narrator", "audiobook", "untitled", "unknown album"}


@dataclass(frozen=True)
class Remark:
    kind: str
    text: str
    field: str = ""         # the field of the tag editor that it is about, or "chapters"


def _clock(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}"


def _alone(book):
    """What can be said about a book without the others."""
    title = book.title
    if not title:
        yield Remark("title", "It has no title.", "title")
    elif suggestions.simple(title) in _NOBODY:
        yield Remark("title", f"The title is “{title}”.", "title")
    elif match := _LEFTOVERS.search(title):
        yield Remark("title", f"The title has “{match[0]}” in it.", "title")
    elif re.match(r"0\d\b", title):
        yield Remark("title", "The title begins with a number.", "title")
    for name in ("author", "narrator"):
        value = book.get(name)
        if not value.strip():
            yield Remark(name, f"It has no {name}.", name)
        elif suggestions.simple(value) in _NOBODY:
            yield Remark(name, f"The {name} is “{value}”.", name)
    if book.looks_swapped():
        yield Remark("swapped", "The author and the narrator seem to be swapped.", "author")
    if not book.has_cover:
        yield Remark("cover", "It has no cover.", "cover")
    elif 0 < book.cover_size < SMALL_COVER:
        yield Remark("cover", f"The cover is only {max(1, book.cover_size // 1000)} kB, so it is probably small.",
                     "cover")
    if book.series and not book.part:
        yield Remark("series", "It has a series but no part.", "part")
    elif book.part and not book.series:
        yield Remark("series", "It has a part but no series.", "series")
    elif book.part and not re.match(r"\d", book.part):
        yield Remark("series", f"The part is “{book.part}”, which is no number.", "part")
    if not book.genre:
        yield Remark("genre", "It has no genre.", "GENRE")
    if not book.get("DESCRIPTION").strip():
        yield Remark("description", "It has no description.", "DESCRIPTION")
    yield from _chapters(book)


def _chapters(book):
    starts, names = [start for start, _ in book.chapters], book.chapter_names
    if doubts := book.doubts:
        unsure = [name for start, name in book.chapters if start in doubts]
        more = f" and {len(unsure) - 6} more" if len(unsure) > 6 else ""
        yield Remark("chapters", f"Not sure about {', '.join(unsure[:6])}{more}.", "chapters")
    if book.not_heard:
        yield Remark("chapters", f"Chapters that were n{book.not_heard[1:]}", "chapters")
    if len(starts) < 2:
        if book.duration > LONG_BOOK:
            yield Remark("chapters", f"It is {_clock(book.duration)} long and has no chapters.", "chapters")
        return
    lengths = [end - start for start, end in zip(starts, [*starts[1:], book.duration or starts[-1] + 60])]
    longest = max(range(len(lengths)), key=lengths.__getitem__)
    if lengths[longest] > LONG_CHAPTER and lengths[longest] > 4 * sorted(lengths)[len(lengths) // 2]:
        yield Remark("chapters", f"Chapter {longest + 1} is {_clock(lengths[longest])} long, so some may be missing.",
                     "chapters")
    short = [number + 1 for number, length in enumerate(lengths) if length < SHORT_CHAPTER]
    if short:
        yield Remark("chapters", f"{len(short)} chapter{' is' if len(short) == 1 else 's are'} shorter than "
                                 f"{SHORT_CHAPTER} seconds, the first is number {short[0]}.", "chapters")
    if starts[0] > 1:
        yield Remark("chapters", f"The first chapter starts at {_clock(starts[0])}.", "chapters")
    if all(_NUMBERED.fullmatch(name) for name in names):
        yield Remark("names", f"All {len(names)} chapters have only a number.", "chapters")


# ---------------------------------------------------------------- among the others

def _bare(text):
    """Without accents, points and case, so that J.R.R. Tolkien and J. R. R. Tolkien are the same."""
    text = unicodedata.normalize("NFKD", text.casefold())
    return re.sub(r"[\W_]", "", "".join(c for c in text if not unicodedata.combining(c)))


def _turned(name):
    """Tolkien, J.R.R. as it is written without the comma."""
    last, comma, first = name.partition(",")
    return _bare(first + last) if comma else ""


def _nearly_same(a, b):
    """Two bare names with one or two letters that differ. Never if a number does."""
    if a[:1] != b[:1] and a[-1:] != b[-1:] or re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return False
    matcher = SequenceMatcher(None, a, b, autojunk=False)
    return matcher.real_quick_ratio() >= 0.93 and matcher.quick_ratio() >= 0.93 and matcher.ratio() >= 0.93


def _spellings(books, name):
    """Values that differ only a little from one that is used more often."""
    used = defaultdict(list)
    for book in books:
        if value := book.get(name).strip():
            used[value].append(book)
    known, groups = {}, defaultdict(list)       # bare names, and those with the same beginning or end
    for value in sorted(used, key=lambda value: (-len(used[value]), value)):
        bare = _bare(value)
        usual = known.get(bare) or known.get(_turned(value))
        keys = {bare[:5], bare[-5:]} if len(bare) >= 8 else set()
        if not usual:
            near = dict.fromkeys(other for key in keys for other in groups[key] if abs(len(other) - len(bare)) <= 2)
            usual = next((known[other] for other in near if _nearly_same(bare, other)), None)
        if usual:
            for book in used[value]:
                yield book, Remark("spelling", f"The {name.lower()} is “{value}”, but “{usual}” in "
                                               f"{_count(len(used[usual]))}.", name)
            continue
        known[bare] = value
        if turned := _turned(value):
            known.setdefault(turned, value)
        for key in keys:
            groups[key].append(bare)


def _swapped(books):
    """Books whose names have the other role in the rest of the list, or in their series."""
    authors, narrators = defaultdict(list), defaultdict(list)
    for book in books:
        authors[_bare(book.author)].append(book)
        if _bare(book.author) != _bare(book.narrator):      # who reads their own books is a writer
            narrators[_bare(book.narrator)].append(book)
    for book in books:
        author, narrator = _bare(book.author), _bare(book.narrator)
        if not author or not narrator or author == narrator or book.looks_swapped():
            continue
        reads = narrators[author]
        # A narrator who also writes is common, so that only counts within a series.
        writes = [other for other in authors[narrator]
                  if book.series and _bare(other.series) == _bare(book.series)]
        only_reads = len(authors[author]) == 1 and (len(reads) > 1 or reads and authors[narrator])
        if only_reads or writes and len(authors[narrator]) > len(narrators[narrator]):
            other = (writes or reads)[0]
            yield book, Remark("swapped", "The author and the narrator seem to be swapped, compared with "
                                          f"“{other.title or other.path.name}”.", "author")


def _count(number):
    return "another book" if number == 1 else f"{number} other books"


def _double(books):
    for name, key in (("ASIN", lambda b: b.get("ASIN").strip().upper()),
                      ("title and author", lambda b: (_bare(b.title), _bare(b.author)) if b.title and b.author else "")):
        same = defaultdict(list)
        for book in books:
            if value := key(book):
                same[value].append(book)
        for group in same.values():
            for book in group[1:]:
                if name == "ASIN" or _nearly(book.duration, group[0].duration):
                    yield book, Remark("double", f"“{group[0].path.name}” has the same {name}.", "title")


def _nearly(one, other):
    return not one or not other or abs(one - other) < 0.1 * max(one, other)


def _series(books):
    series = defaultdict(list)
    for book in books:
        if book.series:
            series[_bare(book.series)].append(book)
    for group in series.values():
        parts = defaultdict(list)
        for book in group:
            if (number := suggestions.number(book.part)) is not None:
                parts[number].append(book)
        for number, same in parts.items():
            first = same[0]
            for book in same[1:]:
                if _bare(book.title) != _bare(first.title):
                    yield book, Remark("series", f"“{first.title}” is part {book.part} of {book.series} too.", "part")
        whole = sorted(number for number in parts if number == int(number))
        for before, after in zip(whole, whole[1:]):
            missing = [str(int(before) + step) for step in range(1, int(after - before))]
            if missing:
                which = (f"Part {missing[0]} of" if len(missing) == 1 else
                         f"Parts {missing[0]} and {missing[1]} of" if len(missing) == 2 else
                         f"Parts {missing[0]} to {missing[-1]} of")
                verb = "is" if len(missing) == 1 else "are"
                yield parts[after][0], Remark("gaps", f"{which} {parts[after][0].series} {verb} not in the list.",
                                              "part")


def check(books, kinds=None):
    """(book, remark) pairs in the order of the books. kinds are those to look for."""
    kinds = set(KINDS) - USUALLY_OFF if kinds is None else set(kinds)
    found = defaultdict(dict)       # a dict keeps the order and leaves out what is there twice
    for book in books:
        found[id(book)].update(dict.fromkeys(_alone(book)))
    among = [*_swapped(books), *_series(books), *_double(books)]
    for name in ("author", "narrator", "series", "PUBLISHER"):
        among += _spellings(books, name)
    for book, remark in among:
        found[id(book)][remark] = None
    order = list(KINDS)
    return [(book, remark) for book in books
            for remark in sorted(found[id(book)], key=lambda remark: order.index(remark.kind)) if remark.kind in kinds]
