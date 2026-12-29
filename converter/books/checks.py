"""Looks for what may need attention before books are converted. No window code in here."""

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import NamedTuple

from converter.audio import chapter_fit
from converter.audio.engine import SEPARATOR
from converter.books import kept_heard, suggestions
from converter.books.fields import as_shown
from converter.online.lookup import volume

# The name of every check, and what the user sees.
KINDS = {
    "swapped": "Author and narrator swapped",
    "title": "Title", "author": "Author", "narrator": "Narrator", "cover": "Cover", "series": "Series and part",
    "gaps": "Missing volumes", "spelling": "Typing errors and different spellings",
    "style": "Titles written in another way than in the rest of the series",
    "missing": "Fields that only the rest of the series has", "differs": "Fields that differ from the rest of the series",
    "double": "Books that are there twice",
    "chapters": "Chapters", "names": "Chapters with only numbers", "genre": "Genre", "description": "Description"}
# What there was before the settings said which kinds the app had when they were saved.
FIRST_KINDS = {"swapped", "title", "author", "narrator", "cover", "series", "gaps", "spelling", "double", "chapters",
               "names", "genre", "description"}
USUALLY_OFF = {"names", "genre", "description"}
LONG_BOOK, LONG_CHAPTER, SHORT_CHAPTER = 1.5 * 3600, 3 * 3600, 3
SMALL_COVER = 15_000
FEWEST = 3              # books of a series that agree before another one stands out
MOST_OF_THEM = 0.6      # and what share of the series they are
NEARLY_ALL = 0.8        # the same for a field that has another value, which can be right
_NUMBERED = re.compile(r"\W*(?:(?:chapter|track|part|section|kapitel|hoofdstuk|chapitre|cap[ií]tulo)\W*)?\d*\W*", re.IGNORECASE)
_LEFTOVERS = re.compile(r"\b(?:un)?abridged\b|\.(?:m4b|m4a|mp3|opus|aax)\b|\b\d{2,3} ?kbps\b|\w_\w", re.IGNORECASE)
_NOBODY = {"unknown", "unknown author", "unknown artist", "unknown narrator", "various", "various artists", "n a",
           "none", "null", "author", "artist", "narrator", "audiobook", "untitled", "unknown album"}
# What a book can lack although the rest of its series has it. A value that all others share is offered.
_IN_SERIES = {"author": "author", "narrator": "narrator", "GENRE": "genre", "PUBLISHER": "publisher",
              "LANGUAGE": "language", "DATE": "release date", "ASIN": "ASIN", "ISBN": "ISBN",
              "DESCRIPTION": "description"}
_SHARED = ("author", "narrator", "GENRE", "PUBLISHER", "LANGUAGE")
_ALIKE = ("author", "GENRE", "PUBLISHER", "LANGUAGE")        # a series can get another narrator
_AROUND = re.compile(r"^(?:the|a|an)\s+|\s*[(\[]?\b(?:series|saga|audio ?books?|light novels?)[)\]]?$", re.IGNORECASE)
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")


@dataclass(frozen=True)
class Remark:
    kind: str
    text: str
    field: str = ""         # the field of the tag editor that it is about, "chapters", or "listen" for finding those
    fix: tuple = ()         # what would solve it, as (field, new value) pairs
    lacks: bool = False     # whether something is not there at all, and not only odd


# What there is to do about remarks, in the order in which they are shown.
FIX, LOOK, GO_ON, FILL_IN, FIND = range(5)
TO_DO = {FIX: "Can be fixed for you", LOOK: "Needs your check", GO_ON: "Not finished", FILL_IN: "Missing data", FIND: "Missing books"}


def to_do(remark):
    if remark.fix:
        return FIX
    if remark.kind == "gaps":
        return FIND
    # The kinds that are not in KINDS are from preparing, about what it could not do.
    if remark.field == "listen" or remark.kind not in KINDS:
        return GO_ON
    return FILL_IN if remark.lacks else LOOK


def _clock(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}"


def _swap(book):
    return ("author", book.get("narrator")), ("narrator", book.get("author"))


def _alone(book):
    """What can be said about a book without the others."""
    title = book.title
    if not title:
        yield Remark("title", "It has no title.", "title", lacks=True)
    elif suggestions.simple(title) in _NOBODY:
        yield Remark("title", f"The title is “{title}”.", "title", lacks=True)
    elif match := _LEFTOVERS.search(title):
        yield Remark("title", f"The title has “{match[0]}” in it.", "title")
    elif re.match(r"0\d\b", title):
        yield Remark("title", "The title begins with a number.", "title")
    for name in ("author", "narrator"):
        value = book.get(name)
        if not value.strip():
            yield Remark(name, f"It has no {name}.", name, lacks=True)
        elif suggestions.simple(value) in _NOBODY:
            yield Remark(name, f"The {name} is “{value}”.", name, lacks=True)
    said, part = suggestions.number(volume(title)), suggestions.number(book.part)
    if said is not None and part is not None and said != part:
        yield Remark("series", f"The title says {volume(title)}, but the part is {book.part}.", "part",
                     (("part", volume(title)),))
    if book.looks_swapped():
        yield Remark("swapped", "The author and the narrator seem to be swapped.", "author", _swap(book))
    if not book.has_cover:
        yield Remark("cover", "It has no cover.", "cover", lacks=True)
    elif 0 < book.cover_size < SMALL_COVER:
        yield Remark("cover", f"The cover is only {max(1, book.cover_size // 1000)} kB, so it is probably small.",
                     "cover")
    if book.series and not book.part:
        yield Remark("series", "It has a series but no part.", "part", lacks=True)
    elif book.part and not book.series:
        yield Remark("series", "It has a part but no series.", "series", lacks=True)
    elif book.part and not re.match(r"\d", book.part):
        yield Remark("series", f"The part is “{book.part}”, which is no number.", "part")
    if not book.genre:
        yield Remark("genre", "It has no genre.", "GENRE", lacks=True)
    if not book.get("DESCRIPTION").strip():
        yield Remark("description", "It has no description.", "DESCRIPTION", lacks=True)
    yield from _chapters(book)


def _chapters(book):
    starts, names = [start for start, _ in book.chapters], book.chapter_names
    if doubts := book.doubts:
        unsure = [name for start, name in book.chapters if start in doubts]
        if set(doubts.values()) <= {chapter_fit.UNCHECKED, chapter_fit.MOST_ARE_OFF, chapter_fit.ALL_ARE_OFF}:
            what = ("do not seem to fit this recording" if chapter_fit.UNCHECKED not in doubts.values() else
                    "come from somewhere else and were not compared with this recording yet")
            yield Remark("chapters", f"The times of the chapters {what}.", "chapters")
            unsure = []
        more = f" and {len(unsure) - 6} more" if len(unsure) > 6 else ""
        if unsure:
            yield Remark("chapters", f"Not sure about {', '.join(unsure[:6])}{more}.", "chapters")
    if book.not_heard:
        yield Remark("chapters", f"Chapters that were n{book.not_heard[1:]}", "chapters")
    if book.untimed:
        names = [title for _, title in book.untimed]
        more = f" and {len(names) - 6} more" if len(names) > 6 else ""
        yield Remark("chapters", f"Without a time: {', '.join(names[:6])}{more}.", "chapters")
    if stopped := kept_heard.stopped(book):
        yield Remark("chapters", str(stopped), "listen")
    if len(starts) < 2:
        if book.duration > LONG_BOOK and not stopped:       # which says enough
            yield Remark("chapters", f"It is {_clock(book.duration)} long and has no chapters.", "chapters", lacks=True)
        return
    odd = odd_chapters(book.chapters, book.duration, book.locks)
    if odd.long:
        row, length = odd.long
        yield Remark("chapters", f"Chapter {row + 1} is {_clock(length)} long, so some may be missing.", "chapters")
    if odd.short:
        yield Remark("chapters", f"{len(odd.short)} chapter{' is' if len(odd.short) == 1 else 's are'} shorter than "
                                 f"{SHORT_CHAPTER} seconds, the first is number {odd.short[0] + 1}.", "chapters")
    if odd.late:
        yield Remark("chapters", f"The first chapter starts at {_clock(starts[0])}.", "chapters")
    if all(_NUMBERED.fullmatch(name) for name in names):
        yield Remark("names", f"All {len(names)} chapters have only a number.", "chapters")


class Odd(NamedTuple):
    """The rows of chapters that somebody should look at because of their times."""
    long: tuple = ()        # (row, seconds) of the longest one, if others may be missing in it
    short: tuple = ()
    late: bool = False      # whether the first one does not start with the book

    def why(self, chapters):
        """{start: why} for the chapter editor."""
        found = {chapters[row][0]: f"It is shorter than {SHORT_CHAPTER} seconds." for row in self.short}
        if self.long:
            found[chapters[self.long[0]][0]] = f"It is {_clock(self.long[1])} long, so some chapters may be missing in it."
        if self.late:
            found[chapters[0][0]] = f"It is the first one, but starts at {_clock(chapters[0][0])}."
        return found


def odd_chapters(chapters, duration, verified=()):
    """verified has the starts of those that somebody found right already."""
    starts = [start for start, _ in chapters]
    if len(starts) < 2:
        return Odd()
    lengths = [end - start for start, end in zip(starts, [*starts[1:], duration or starts[-1] + 60])]
    waiting = [row for row, start in enumerate(starts) if start not in verified]
    longest = max(waiting, key=lengths.__getitem__, default=None)
    is_long = longest is not None and lengths[longest] > max(LONG_CHAPTER, 4 * sorted(lengths)[len(lengths) // 2])
    return Odd((longest, lengths[longest]) if is_long else (), tuple(row for row in waiting if lengths[row] < SHORT_CHAPTER),
               starts[0] > 1 and starts[0] not in verified)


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


def _one_slip(a, b):
    """Whether one letter is missing, too many, wrong, or in the place of its neighbour."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    start = next((n for n, (one, other) in enumerate(zip(a, b)) if one != other), min(len(a), len(b)))
    a, b = a[start:], b[start:]
    return a[1:] == b[1:] or a[1:] == b or a == b[1:] or a[:2] == b[1::-1] and a[2:] == b[2:]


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
                                               f"{_count(len(used[usual]))}.", name, ((name, usual),))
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
                                          f"“{other.title or other.path.name}”.", "author", _swap(book))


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


def _groups(books, better=None):
    """The books of every series, by its bare name. better has the right series of those where it seems to be wrong, by the
    id of the book."""
    series = defaultdict(list)
    for book in books:
        if name := (better or {}).get(id(book)) or book.series:
            series[_bare(name)].append(book)
    return series


def _name(group):
    """The usual name of the series of these books."""
    return Counter(book.series for book in group if book.series).most_common(1)[0][0]


def _series(groups):
    for group in groups.values():
        name = _name(group)
        parts = defaultdict(list)
        for book in group:
            if (number := suggestions.number(book.part)) is not None:
                parts[number].append(book)
        for number, same in parts.items():
            first = same[0]
            for book in same[1:]:
                if _bare(book.title) != _bare(first.title):
                    yield book, Remark("series", f"“{first.title}” is part {book.part} of {name} too.", "part")
        whole = sorted(number for number in parts if number == int(number))
        for before, after in zip(whole, whole[1:]):
            missing = [str(int(before) + step) for step in range(1, int(after - before))]
            if missing:
                which = (f"Part {missing[0]} of" if len(missing) == 1 else
                         f"Parts {missing[0]} and {missing[1]} of" if len(missing) == 2 else
                         f"Parts {missing[0]} to {missing[-1]} of")
                verb = "is" if len(missing) == 1 else "are"
                yield parts[after][0], Remark("gaps", f"{which} {name} {verb} not in the list.",
                                              "part")


def _parts(group):
    return {number for book in group if (number := suggestions.number(book.part)) is not None}


def _series_names(books):
    """Series that are most likely the same one under two names, and books that only name their series in the title."""
    groups = _groups(books)
    by_author = defaultdict(dict)
    for bare, group in groups.items():
        for author in {_bare(book.author) for book in group} - {""}:
            by_author[author][bare] = group
    said, alone = set(), defaultdict(list)
    for book in books:
        if not book.series and book.title:
            alone[_bare(book.author)].append(book)
    for author, theirs in by_author.items():
        order = sorted(theirs, key=lambda bare: -len(theirs[bare]))
        for number, bare in enumerate(order):
            for usual in order[:number]:
                if bare in said:
                    break
                one, other = theirs[bare][0].series, theirs[usual][0].series
                # With the same part in both, they are two series, such as one that goes on under a longer name.
                if not _parts(theirs[bare]) & _parts(theirs[usual]) and _same_series(one, other):
                    said.add(bare)
                    # A shorter name can also be that of a series before it, unless the titles have the longer one.
                    sure, longer = _same_series(one, other) == SURE, len(usual) > len(bare)
                    for book in theirs[bare]:
                        yield book, Remark("spelling", f"The series is “{book.series}”, but “{other}” in "
                                                       f"{_count(len(theirs[usual]))} by the same author.", "series",
                                           (("series", other),) if sure or longer and _bare(book.title).startswith(usual)
                                           else ())
        names = sorted(theirs, key=len, reverse=True)
        for book in alone[author]:
            title = _bare(book.title)
            if bare := next((bare for bare in names if len(bare) >= 5 and title.startswith(bare)), None):
                name, part = theirs[bare][0].series, book.part or volume(book.title)
                fix = (("series", name), ("part", part)) if part and not book.part else (("series", name),)
                yield book, Remark("series", f"It has no series, but its title begins with “{name}”.", "series", fix)


SURE, MAYBE = 2, 1


def _same_series(one, other):
    """SURE for names that differ by a slip or by words such as “The” and “series”, MAYBE for a subtitle, or 0."""
    one, other = _bare(_AROUND.sub("", one)), _bare(_AROUND.sub("", other))
    if re.findall(r"\d+", one) != re.findall(r"\d+", other):
        return 0
    shorter, longer = sorted((one, other), key=len)
    if one == other or len(shorter) >= 5 and _one_slip(one, other):
        return SURE
    return MAYBE if len(shorter) >= 5 and longer.startswith(shorter) else 0


def _title_words(groups):
    """Words in a title that are one slip away from a word that the other titles of the series have."""
    for group in groups.values():
        titles = [set(map(str.casefold, _WORD.findall(book.title))) for book in group]
        count = Counter(word for words in titles for word in words)
        in_name = {word.casefold(): word for word in _WORD.findall(_name(group))}
        for book, words in zip(group, titles):
            better = {}
            for word in words:
                if len(word) < 6 or word in in_name or 2 * count[word] > len(group) > 1:
                    continue
                known = [other for other in (*in_name, *count) if _one_slip(word, other)
                         and other not in words and not _plural(word, other)
                         and (other in in_name or count[other] >= max(FEWEST, MOST_OF_THEM * (len(group) - 1)))]
                if known:
                    better[word] = max(known, key=lambda other: (other in in_name, count[other]))
            if better:
                usual = {word: next((found for other in group for found in _WORD.findall(other.title)
                                     if found.casefold() == word), in_name.get(word, word)) for word in better.values()}
                usual |= {word: in_name[word] for word in better.values() if word in in_name}
                title = _WORD.sub(lambda match: usual[better[match[0].casefold()]] if match[0].casefold() in better
                                  else match[0], book.title)
                wrong = ", ".join(f"“{word}”" for word in _WORD.findall(book.title) if word.casefold() in better)
                right = ", ".join(f"“{word}”" for word in dict.fromkeys(usual.values()))
                if len(group) < FEWEST:         # nobody can say which of the two is wrong
                    yield book, Remark("spelling", f"The title has {wrong}, but the series {right}.", "title")
                else:
                    yield book, Remark("spelling", f"The title has {wrong}, but the rest of the series {right}.", "title",
                                       (("title", title),))


def _plural(one, other):
    return one + "s" == other or other + "s" == one


def _frame(book):
    """(what comes before the number of the book in its title, the number as it is written, what comes after), or None."""
    part = suggestions.number(book.part)
    if part is None:
        return None
    for match in re.finditer(r"\d+(?:\.\d+)?", book.title):
        if float(match[0]) == part:
            return book.title[:match.start()], match[0], book.title[match.end():]
    return None


def _styles(groups):
    """Titles such as “Tales 3”, where the others are “Tales, Vol. 1” and “Tales, Vol. 2”."""
    for group in groups.values():
        frames = {id(book): frame for book in group if (frame := _frame(book))}
        usual, count = Counter(frame[0] for frame in frames.values()).most_common(1)[0] if frames else ("", 0)
        if count < FEWEST or count < MOST_OF_THEM * len(group) or not usual.strip():
            continue
        example = next(book.title for book in group if frames.get(id(book), ("",))[0] == usual)
        for book in group:
            before, number, after = frames.get(id(book), (usual, "", ""))
            # Only if it says the same in another way. A title of its own is no mistake.
            if before != usual and _named(before) == _named(usual):
                yield book, Remark("style", f"The title is written in another way than “{example}”.", "title",
                                   (("title", usual + number + after),))


def _named(text):
    return re.sub(r"(?:volume|vol|book|part|no|number)$", "", _bare(text))


def _in_series(groups):
    """Fields that nearly all books of a series have, or have the same value in."""
    for group in groups.values():
        if len(group) <= FEWEST:
            continue
        series = _name(group)

        def of_others(count, others=len(group) - 1):
            return f"all {others} other books of {series}" if count == others else (
                f"{count} of the {others} other books of {series}")
        for name, label in _IN_SERIES.items():
            values = {id(book): book.get(name).strip() for book in group}
            there = [value for value in values.values() if value]
            others = len(group) - 1
            if len(there) < max(FEWEST, MOST_OF_THEM * others):
                continue
            usual, count = Counter(there).most_common(1)[0]
            shown = " / ".join(as_shown(name, usual).split(SEPARATOR))
            shared = name in _SHARED and count >= max(FEWEST, NEARLY_ALL * len(there))
            for book in group:
                value = values[id(book)]
                if not value:
                    yield book, Remark("missing", f"It has no {label}, but {of_others(len(there))} have one"
                                                  f"{f': “{shown}”' if shared else ''}.", name,
                                       ((name, usual),) if shared else (), lacks=True)
                elif (name in _ALIKE and value != usual and count >= max(FEWEST, NEARLY_ALL * others)
                      and not _nearly_same(_sorted(value), _sorted(usual))):
                    yield book, Remark("differs", f"The {label} is “{' / '.join(as_shown(name, value).split(SEPARATOR))}”, but “{shown}” in "
                                                  f"{of_others(count)}.", name,
                                       ((name, usual),))


def _sorted(value):
    """The bare text of a value, whatever the order of several genres in it."""
    return "".join(sorted(map(_bare, value.split(SEPARATOR))))


def _once(remarks):
    """The remarks about one book, without those that another one says better, and with one new value for a field at a time."""
    lacking = {remark.field: remark for remark in remarks if remark.kind == "missing"}
    # With swapped names, the rest of the series also says that the author is another one.
    result, fixed = [], {name for remark in remarks if remark.kind == "swapped" for name, _ in remark.fix}
    for remark in remarks:
        if remark.kind in ("author", "narrator", "genre", "description") and remark.text.startswith("It has no"):
            if remark.field in lacking:
                continue
        if remark.kind in ("spelling", "style", "differs") and remark.fix:
            if remark.field in fixed:
                continue
            fixed.add(remark.field)
        result.append(remark)
    return result


def check(books, kinds=None):
    """(book, remark) pairs in the order of the books. kinds are those to look for."""
    kinds = set(KINDS) - USUALLY_OFF if kinds is None else set(kinds)
    found = defaultdict(dict)       # a dict keeps the order and leaves out what is there twice
    for book in books:
        found[id(book)].update(dict.fromkeys(_alone(book)))
    # With the right names of the series first, because all others compare the books of one.
    among = [*_spellings(books, "series"), *_series_names(books)]
    better = {id(book): value for book, remark in reversed(among) for name, value in remark.fix if name == "series"}
    groups = _groups(books, better)
    among += [*_swapped(books), *_series(groups), *_double(books), *_title_words(groups), *_styles(groups),
              *_in_series(groups)]
    for name in ("author", "narrator", "PUBLISHER"):
        among += _spellings(books, name)
    for book, remark in among:
        found[id(book)][remark] = None
    order = list(KINDS)
    return [(book, remark) for book in books for remark in _once(sorted(
        (remark for remark in found[id(book)] if remark.kind in kinds), key=lambda remark: order.index(remark.kind)))]


def fix(found):
    """Solves the remarks that have a fix, as (book, remark) pairs. Gives the books that changed."""
    changed = {}
    for book, remark in found:
        for name, value in remark.fix:
            book.set(name, value)
            changed[id(book)] = book
    return list(changed.values())
