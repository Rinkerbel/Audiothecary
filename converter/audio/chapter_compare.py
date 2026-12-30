"""Puts two lists of chapters of one book beside each other. No window code in here."""

import re
from bisect import bisect_left
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from functools import lru_cache
from typing import NamedTuple

from converter.audio import chapter_words, durations
from converter.audio.listening import OPENING_NAME, has_no_title, never_said, usual_words

NEAR = 60           # seconds in which two chapters can be the same one, whatever their names are
SAME = 0.5          # seconds that nobody would hear
CLOSE = 1           # seconds. Two chapters are never that near to each other
ALIKE = 0.86        # how much two titles must be alike to be one that was misheard. Daniel and Danielle are less
SAME_KIND = 0.7     # the same for two words for one thing, such as Epilogue and Epilog
SHORTEST = 5        # letters. In a shorter word, one other letter often makes another word


@dataclass(frozen=True)
class Pair:
    old: tuple | None       # (start, name)
    new: tuple | None

    @property
    def moved(self):
        """How many seconds later the new one starts, 0 if that is the same moment."""
        by = self.new[0] - self.old[0] if self.old and self.new else 0
        return by if abs(by) > SAME else 0

    @property
    def renamed(self):
        return bool(self.old and self.new and self.old[1] != self.new[1])

    @property
    def is_same(self):
        return bool(self.old and self.new and not self.moved and not self.renamed)


# ---- names that say the same

@lru_cache(1)
def _kinds(version):
    """{word: what it stands for} of the words for a prologue and an epilogue in all languages. Speech recognition mixes those up."""
    return {chapter_words.folded(word): kind for kind in ("prologue", "epilogue")
            for language in chapter_words.languages().values() for word in language.has(kind)}


@lru_cache(4096)
def _parts(name, version):
    """The words of a name without signs and capitals. Every number is a number, however it is written."""
    words, found, at = usual_words(), [], 0
    said = sorted([*words.chapters.all(name), *words.parts.all(name)], key=lambda one: one.start)
    roman = chapter_words.roman(name.strip(" ."))
    if roman:
        return (roman,)

    def add(text):
        place = 0
        while token := re.compile(r"[^\W_]+(?:['’][^\W_]+)*").search(text, place):
            if number := chapter_words.number_at(text, token.start(), words.numbers):
                found.append(number[0])
                place = number[1]
                continue
            word = chapter_words.folded(token[0]).replace("'", "")
            found.append(int(word) if word.isdecimal() else word)
            place = token.end()
    for one in said:
        if one.start >= at:
            add(name[at:one.start])
            found += ["chapter" if one in words.chapters.all(name) else "part", one.number]
            at = one.end
    add(name[at:])
    return tuple(found)


def _alike(one, two, least):
    return SequenceMatcher(None, one, two, autojunk=False).ratio() >= least


def same_name(one, two):
    """Whether two names say the same: "Chapter One" and "Chapter 1", or "Epilogue" and "Epilog". Also if a word was only misheard
    a little, but never with another number."""
    return same_words(words_of(one), words_of(two))


def words_of(name):
    """The words of a name, with every number as a number, and a word for a chapter in any language as "chapter"."""
    return _parts(name, chapter_words.version)


def same_words(one, two):
    """The same as same_name(), for what words_of() gave."""
    if one == two:
        return True
    if [part for part in one if isinstance(part, int)] != [part for part in two if isinstance(part, int)]:
        return False
    if "".join(map(str, one)) == "".join(map(str, two)):       # Tea Party and Teaparty
        return True
    if len(one) != len(two):
        return False
    kinds = _kinds(chapter_words.version)
    for mine, other in zip(one, two):
        if mine == other:
            continue
        if not isinstance(mine, str) or not isinstance(other, str) or re.search(r"\d", mine + other):
            return False
        kind = kinds.get(mine)
        if not (kind and kind == kinds.get(other) and _alike(mine, other, SAME_KIND)
                or min(len(mine), len(other)) >= SHORTEST and mine[0] == other[0] and _alike(mine, other, ALIKE)):
            return False
    return True


_COUNTS = re.compile(r"\d{1,3}(?=\s*[.):]\s+\S)")
_SIGNS = re.compile(r"[\s:：.,)|–—-]*")


def head_of(name):
    """(what it counts, its number, the word for it or an empty text, how both are written, the signs after that, the rest) of a name
    that begins with a number, or None. It counts "chapter" or "part"."""
    words = usual_words()
    if match := _COUNTS.match(name):
        kind, number, word, end = "chapter", int(match[0]), "", match.end()
    else:
        kind, said = next(((kind, said) for kind, counted in (("chapter", words.chapters), ("part", words.parts))
                           if (said := counted.at_start(name))), ("", None))
        # Chapter 4.5 and Chapter 3-4 have another number than was read, and "Chapter one of my life" is a title.
        if not said or re.match(r"[.,\-–]\d|\s*[–-]\s*\d|\s+[^\W\d_A-Z]*[a-z]", name[said.end:]):
            return None
        number, word, end = said.number, said.name.casefold(), said.end
    signs = _SIGNS.match(name, end).end()
    return kind, number, word, name[:end], name[end:signs], name[signs:]


def with_own_number(own, name):
    """A name from elsewhere with its number written as in the name that the chapter has. For Chapter Three, both Chapter 3 and
    3. The Storm are the same chapter, so they become Chapter Three and Chapter Three. The Storm."""
    mine, other = head_of(own.strip()), head_of(name.strip())
    if not mine or not other or mine[:2] != other[:2]:
        return name
    (*_, word, number, signs, title), (*_, their_word, _, their_signs, their_title) = mine, other
    if not their_title:
        return number if title else own
    if word and their_word and word != their_word:      # Hoofdstuk is no word for a title that is in English
        return name
    return number + (signs if title else their_signs) + with_own_number(title, their_title)


def with_own_numbers(old, new):
    """The new chapters, each with its number written as in the name that the chapter has now."""
    names = {pair.new[0]: with_own_number(pair.old[1], pair.new[1]) for pair in compare(old, new) if pair.renamed}
    return [(start, names.get(start, name)) for start, name in new]


def with_old_names(old, new):
    """The new chapters, with the name that the book has now wherever the new one says the same. If both names are in the book, as
    those of Christina and Christine, they are two different ones."""
    version = chapter_words.version
    before, after = ({_parts(name, version) for _, name in chapters} for chapters in (old, new))
    names = {}
    for pair in compare(old, new):
        if pair.renamed and same_name(pair.old[1], pair.new[1]):
            mine, other = _parts(pair.old[1], version), _parts(pair.new[1], version)
            if mine == other or mine not in after and other not in before:
                names[pair.new[0]] = pair.old[1]
    return [(start, names.get(start, name)) for start, name in new]


def _with_own_titles(old, new, made_up):
    """The same for titles that nobody said, such as "Opening": that of the book is better, unless it belongs to another chapter."""
    version, names = chapter_words.version, {}
    after = [_parts(name, version) for _, name in new]
    for pair in compare(old, new):
        if not pair.old or not pair.new or pair.new[0] not in made_up or has_no_title(pair.old[1]):
            continue
        mine = _parts(pair.old[1], version)
        elsewhere = any(mine == other[place:place + len(mine)] for other in after for place in range(len(other)))
        # The credits can be near a last chapter that was not heard, so only the first chapter keeps any title.
        if never_said(pair.old[1]) or pair.new[0] == 0 and not elsewhere:
            names[pair.new[0]] = pair.old[1]
    return [(start, names.get(start, name)) for start, name in new]


def settled(result, old, locks=(), keeps_names=True):
    """A listening.Result beside the chapters that the book has. What is locked stays as it is, and so do titles that nobody says.
    Afterwards right has those that are locked from now on: they were heard, and are what they were before."""
    if not result.chapters:
        return result
    new, back, locks = result.chapters, set(), set(locks)
    if len(old) > 1:            # a single one often only has the title of the book
        new = _with_own_titles(old, new, result.made_up)
    if keeps_names:
        new = with_old_names(old, new)
    new = with_own_numbers(old, new)
    if old and old[0] == (0, OPENING_NAME) and 0 not in result.made_up:
        locks.discard(0)        # it only got that name because nothing was heard there
    chapters = []
    for pair in compare(old, new):
        if pair.old and (pair.old[0] in locks or not pair.new and len(old) > 1 and pair.old[1].strip() and never_said(pair.old[1])):
            chapters.append(pair.old)
            back.add(pair.old[0])
        elif pair.new:
            chapters.append(pair.new)
    chapters = sorted(chapter for chapter in chapters
                      if chapter[0] in back or not any(abs(chapter[0] - start) < CLOSE for start in back))
    heard = set(result.right)
    right = [pair.new[0] for pair in compare(old, chapters) if pair.is_same and pair.new[0] in heard or pair.new and pair.new[0] in locks]
    # The first one always starts with the book. If nobody says its title, there is nothing else that could be checked.
    if right and right[0] != 0 and chapters[0][0] == 0 and 0 not in result.doubtful and tuple(old[0]) == tuple(chapters[0]):
        right.insert(0, 0)
    stayed = sum(start in locks for start, _ in chapters)
    note = result.note + (f" {stayed} {'was' if stayed == 1 else 'were'} verified and stayed." if stayed else "")
    missing = result.missing
    if keeps_names:             # with a list, these are places in it
        numbers = {head.number for start, name in chapters if start in back and (head := usual_words().heading(name + "."))}
        if missing and not (missing := [number for number in missing if number not in numbers]):
            note = re.sub(r" Not heard: [^.]*\.", "", note)
    return replace(result, chapters=chapters, right=right, note=note, missing=missing,
                   doubtful={start: why for start, why in result.doubtful.items() if start not in back})


# ---- the lists

def _nearest(starts, at):
    place = bisect_left(starts, at)
    return min((n for n in (place - 1, place) if 0 <= n < len(starts)), key=lambda n: abs(starts[n] - at))


def compare(old, new):
    """A Pair for every chapter, in the order of their starts."""
    if not old or not new:
        return [Pair(chapter, None) for chapter in old] + [Pair(None, chapter) for chapter in new]
    before, after = [start for start, _ in old], [start for start, _ in new]
    both = {}               # place in old: place in new. Two that are nearest to each other never cross others
    for place, start in enumerate(before):
        other = _nearest(after, start)
        if abs(after[other] - start) <= NEAR and _nearest(before, after[other]) == place:
            both[place] = other
    # Between those, one with the same name is the same chapter that moved further.
    borders = [(-1, -1), *sorted(both.items()), (len(old), len(new))]
    for (low, first), (high, last) in zip(borders, borders[1:]):
        for place in range(low + 1, high):
            other = next((n for n in range(first + 1, last) if same_name(new[n][1], old[place][1])), None)
            if other is not None:
                both[place], first = other, other
    taken = set(both.values())
    pairs = [Pair(chapter, new[both[place]] if place in both else None) for place, chapter in enumerate(old)]
    pairs += [Pair(None, chapter) for place, chapter in enumerate(new) if place not in taken]
    return sorted(pairs, key=lambda pair: (pair.new or pair.old)[0])


def summary(pairs):
    counts = ((sum(pair.is_same for pair in pairs), "the same"),
              (sum(bool(pair.moved) for pair in pairs), "moved"),
              (sum(pair.renamed for pair in pairs), "with another title"),
              (sum(not pair.old for pair in pairs), "new"),
              (sum(not pair.new for pair in pairs), "gone"))
    return ", ".join(f"{count} {what}" for count, what in counts if count) + "."


class Was(NamedTuple):
    """What a chapter was before other ones were found or it was snapped."""
    start: float | None         # None for one that is new
    why: str = ""               # it was doubtful
    name: str | None = None     # only if it had another one
    chosen: bool = False        # the user took the new one from a list, so it is only shown and nobody has to look at it


def differences(old, new, doubts=None):
    """({start of a new chapter: Was} of all that are different, {start: (name, why)} of the old ones that are gone). doubts are
    those of the old chapters."""
    doubts, was, gone = doubts or {}, {}, {}
    for pair in compare(old, new):
        if not pair.new:
            gone[pair.old[0]] = pair.old[1], doubts.get(pair.old[0], "")
        elif not pair.old:
            was[pair.new[0]] = Was(None)
        elif pair.old != pair.new:
            was[pair.new[0]] = Was(pair.old[0], doubts.get(pair.old[0], ""), pair.old[1] if pair.renamed else None)
    return was, gone


def difference(start, was):
    """What is different about a chapter with this start and this Was, or an empty text if nobody would notice."""
    if not was:
        return ""
    if was.start is None:
        return "New"
    by = start - was.start
    return ", ".join([*([f"{durations.length(abs(by)) if abs(by) >= 60 else f'{abs(by):.1f} s'} {'later' if by > 0 else 'earlier'}"]
                        if abs(by) > SAME else []),
                      *([f"was “{was.name}”" if was.name else "had no title"] if was.name is not None else [])])
