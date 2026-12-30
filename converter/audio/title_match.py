"""Finds which title of a list from elsewhere belongs to which chapter of a book. No window code in here.

The list can lack chapters that the recording has, such as the credits, and have some that nobody reads aloud. Its chapters can
also have no numbers, or other ones. So of all ways to put the titles on the chapters without changing their order, this takes the
one in which the titles and numbers are most alike.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from itertools import accumulate

from converter.audio.chapter_compare import same_words, with_own_number, words_of
from converter.audio.listening import never_said

ALIKE = 0.75            # how much two titles of several words must be alike
SEVERAL = 4             # words. In a title with less, one other word makes another title, as in The Hill and The Mill
PIECE = 0.85            # what it is worth if one is a piece of the other, such as the title without its subtitle
SAME_NUMBER = 0.3       # what the same number adds to titles that are alike, and another one takes away
ONLY_NUMBER = 0.7       # what the same number is worth if one of them has no title
OTHER_TITLE = 0.5       # and if both have one, which are not alike. The book can have it in another language
CREDITS = 0.6           # what two names for the credits are worth, such as Intro and Opening Credits
MOST = 10_000           # pairs of titles that are compared letter by letter, which takes about half a second

_COUNTED = {"track", "file", "disc", "disk", "cd"}      # their number says where a file was, and not which chapter it is
_NUMBERED = {"chapter", "part", "section", "book", "volume", "vol", *_COUNTED}
_BETWEEN = re.compile(r"\s*[:：|]\s*|\s+[-–—]\s+|(?<=\w\w)[.]\s+")


@dataclass(frozen=True)
class _Title:
    words: tuple        # without the number of the chapter and the word before it
    number: tuple       # of the chapter, or empty
    pieces: tuple       # the words of each piece, if there are several, such as those before and after a colon
    credits: bool


def _read(name):
    rest, heads = words_of(name), {}
    decimal = re.search(r"\d\.\d", name)
    while rest:
        if len(rest) > 1 and rest[0] in _NUMBERED and isinstance(rest[1], int):
            heads[rest[0]] = (rest[1],)
            if rest[0] == "chapter" and decimal and len(rest) > 2 and isinstance(rest[2], int):     # Chapter 4.5
                heads["chapter"], rest = rest[1:3], rest[1:]
            rest = rest[2:]
        elif isinstance(rest[0], int) and (len(rest) == 1 or rest[1] in _NUMBERED or re.match(r"\W*\d+\s*[.):–—-]", name)):
            heads.setdefault("", (rest[0],))
            rest = rest[1:]
        else:
            break
    if number := heads.get("chapter") or (() if _COUNTED & heads.keys() else heads.get("", ())):
        number = ("chapter", *heads.get("part", (0,)), *number)
    elif "part" in heads:
        number = ("part", *heads["part"])
    pieces = tuple(words_of(piece) for piece in _BETWEEN.split(name))
    if not rest and heads.keys() == {""}:       # only 001, which is what a file was called
        number = ()
    return _Title(rest, number, pieces if len(pieces) > 1 else (), bool(name.strip()) and never_said(name))


def _same_number(one, two):
    """None if one of them has none. A part only counts if both have it."""
    if not one.number or not two.number:
        return None
    if one.number[0] != two.number[0]:
        return False
    if one.number[0] == "chapter" and 0 in (one.number[1], two.number[1]):
        return one.number[2:] == two.number[2:]
    return one.number == two.number


def _misspelled(mine, other):
    """How much two titles that are not the same are alike, from 0 to 1."""
    if same_words(mine, other):
        return 0.95
    if min(len(mine), len(other)) < SEVERAL or ([word for word in mine if isinstance(word, int)]
                                                != [word for word in other if isinstance(word, int)]):
        return 0
    one, two = set(mine), set(other)
    if 2 * len(one & two) < min(len(one), len(two)):        # most pairs in a long book, and quick to see
        return 0
    ratio = SequenceMatcher(None, " ".join(map(str, mine)), " ".join(map(str, other)), autojunk=False).ratio()
    return ratio if ratio >= ALIKE else 0


def _alike(titles, chapters):
    """{(row of a chapter, place of a title): how much they say the same, from 0 to 1}, whatever their numbers are."""
    whole, pieces, found = defaultdict(list), defaultdict(list), {}
    for place, title in enumerate(titles):
        whole[title.words].append(place)
        for piece in title.pieces:
            pieces[piece].append(place)
    for row, chapter in enumerate(chapters):
        if chapter.words:
            found |= {(row, place): PIECE for piece in chapter.pieces if piece for place in whole.get(piece, ())}
            found |= {(row, place): PIECE for place in pieces.get(chapter.words, ()) if titles[place].words}
            found |= {(row, place): 1 for place in whole.get(chapter.words, ())}
    # Only those that are nowhere else can be written in another way.
    known, taken = {row for row, _ in found}, {place for _, place in found}
    rows = [row for row, chapter in enumerate(chapters) if chapter.words and row not in known]
    places = [place for place, title in enumerate(titles) if title.words and place not in taken]
    if len(rows) * len(places) <= MOST:
        found |= {(row, place): alike for row in rows for place in places
                  if (alike := _misspelled(titles[place].words, chapters[row].words))}
    return found


def _worth(titles, chapters, numbers):
    """{row of a chapter: {place of a title: how likely it is that they belong together}}, without those of which nothing says so."""
    worth, places = defaultdict(dict), defaultdict(list)
    for place, title in enumerate(titles):
        places[title.number[-1:]].append(place)
    for (row, place), alike in _alike(titles, chapters).items():
        if titles[place].credits == chapters[row].credits:
            same = _same_number(titles[place], chapters[row]) if numbers else None
            worth[row][place] = alike + (0 if same is None else SAME_NUMBER if same else -SAME_NUMBER)
    for row, chapter in enumerate(chapters):
        if chapter.credits:
            for place in (place for place, title in enumerate(titles) if title.credits):
                worth[row].setdefault(place, CREDITS)
        elif numbers and chapter.number:
            for place in places.get(chapter.number[-1:], ()):
                if _same_number(titles[place], chapter):
                    worth[row].setdefault(place, OTHER_TITLE if titles[place].words and chapter.words else ONLY_NUMBER)
    return worth


def _best(titles, chapters, numbers):
    """{row of a chapter: place of its title}, for the way that is worth most in all."""
    worth, sums = _worth(titles, chapters, numbers), [[0] * (len(titles) + 1)]      # sums of the first rows and places
    for row in range(len(chapters)):
        above = sums[-1]
        if here := worth.get(row):
            now = list(above)
            for place, value in here.items():
                now[place + 1] = max(now[place + 1], above[place] + value)
            above = list(accumulate(now, max))
        sums.append(above)
    found, row, place = {}, len(chapters), len(titles)
    while row and place:
        if sums[row][place] == sums[row][place - 1]:
            place -= 1
        elif sums[row][place] == sums[row - 1][place]:
            row -= 1
        else:
            row, place = row - 1, place - 1
            found[row] = place
    return dict(sorted(found.items()))


def _without_credits(titles, places, count):
    """The places of titles for this many chapters. If there are as many without the credits, those are not for a chapter."""
    without = [place for place in places if not titles[place].credits]
    return without if len(places) != count == len(without) else places


def _between(titles, chapters, found, numbers, recognised=True):
    """found with what belongs together because of the chapters around it: as many titles as chapters that have none. After the last
    one that is known, it does not have to be as many. If no chapter was recognised, all of them get other titles."""
    more, borders = dict(found), [(-1, -1), *found.items(), (len(chapters), len(titles))]
    last = max((row for row in found if not chapters[row].credits), default=-1)
    for (low, first), (high, end) in zip(borders, borders[1:]):
        rows = [row for row in range(low + 1, high) if not chapters[row].credits]
        places = _without_credits(titles, range(first + 1, end), len(rows))
        if recognised and (len(rows) != len(places) and low < last or any(chapters[row].words for row in rows)):
            continue
        more |= {row: place for row, place in zip(rows, places)
                 if not (numbers and _same_number(chapters[row], titles[place]) is False)}
    return dict(sorted(more.items()))


@dataclass(frozen=True)
class Matched:
    """What each chapter gets."""
    names: list         # of the list
    now: list           # the titles that the chapters have
    places: dict        # {row of a chapter: place in names}
    recognised: bool    # whether this comes from the titles and numbers, or the list is only filled in from the first chapter on
    better: dict = field(default_factory=dict)      # {row: title} of those that get another one than the list has, see _with_number

    @property
    def titles(self):
        """One for every chapter. Without one from the list, it keeps its own."""
        return [self.better.get(row, self.names[self.places[row]]) if row in self.places else name
                for row, name in enumerate(self.now)]

    @property
    def left(self):
        """The places of the titles that no chapter gets."""
        used = set(self.places.values())
        return [place for place, name in enumerate(self.names) if place not in used and name.strip()]

    @property
    def early(self):
        """Those of left that come before the first chapter. No chapter can start there."""
        return [place for row, place in self.lines[:next((n for n, (row, _) in enumerate(self.lines) if row is not None), 0)]]

    @property
    def has_all(self):
        """Whether each chapter gets a title, apart from the credits."""
        return all(row in self.places or never_said(name) for row, name in enumerate(self.now))

    @property
    def lines(self):
        """[(row, place)] of all chapters and all titles in order. row is None for a title that no chapter gets, and place is None
        for a chapter that keeps its own."""
        rows, after, start = [(row, self.places.get(row)) for row in range(len(self.now))], {}, None
        at = {place: row for row, place in self.places.items()}
        first = min(self.places, default=len(self.now)) - 1     # what comes before the first one that is known is right before it
        for place in range(len(self.names)):
            start = at.get(place, start)
            after.setdefault(first if start is None else start, []).append(place)
        left, lines = set(self.left), []
        for row, place in [(-1, None), *rows]:
            lines += [(row, place)] if row >= 0 else []
            lines += [(None, other) for other in after.get(row, []) if other in left]
        return lines


def from_the_first(names, now):
    """The first title for the first chapter and so on, whatever they are called."""
    return Matched(names, now, dict(zip(range(len(now)), range(len(names)))), False)


def _with_number(name, title, own, chapter):
    """What a chapter gets that was recognised. A list can lack what the chapter has already, such as Harbour for Chapter 4: Harbour,
    or the other way around only have the number."""
    if words_of(name) in chapter.pieces or title.words == chapter.words and chapter.number and not title.number:
        return own
    if title.words and chapter.words and chapter.number and not title.number and (sign := _BETWEEN.search(own)):
        before = _read(own[:sign.start()])
        if before.number and not before.words:
            return own[:sign.end()] + name
    return with_own_number(own, name)


def _only_counts(chapters, titles):
    """Whether the numbers of the chapters say nothing, because they only count the parts of the file."""
    if any(chapter.words for chapter in chapters):
        return False
    numbers = [chapter.number for chapter in chapters]
    if [number[-1:] for number in numbers] != [(n,) for n in range(1, len(numbers) + 1)]:
        return False
    # A program that names the parts of a file calls them Chapter 1 and so on too. If the list has as many titles, but not all of
    # these numbers, it begins with something else, such as a prologue.
    as_many = len(numbers) in (len(titles), sum(not title.credits for title in titles))
    return as_many and not set(numbers) <= {title.number for title in titles}


def _in_order(names, now):
    """The same as from_the_first(), but with the numbers written as in the book."""
    matched = from_the_first(names, now)
    return replace(matched, better={row: with_own_number(now[row], names[place]) for row, place in matched.places.items()})


def match(names, now):
    """The Matched of the titles of a list and those that the chapters have now."""
    titles, chapters = [_read(name) for name in names], [_read(name) for name in now]
    own = [chapter for chapter in chapters if not chapter.credits]
    numbers = any(title.number for title in titles) and not _only_counts(own, titles)
    found = _best(titles, chapters, numbers)
    known = sum(not chapters[row].credits for row in found)
    if len(names) == len(now):
        # If hardly anything is recognised in a list that is just as long, the book has other titles for the same chapters.
        if 2 * known <= sum(bool(chapter.words or numbers and chapter.number) for chapter in own):
            return _in_order(names, now)
    elif not own:
        return _in_order(names, now)
    if not known:
        return Matched(names, now, _between(titles, chapters, found, False, recognised=False), False)
    better = {row: _with_number(names[place], titles[place], now[row], chapters[row]) for row, place in found.items()}
    return Matched(names, now, _between(titles, chapters, found, numbers), True, better)
