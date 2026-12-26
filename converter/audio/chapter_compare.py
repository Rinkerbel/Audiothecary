"""Puts two lists of chapters of one book beside each other. No window code in here."""

import re
from bisect import bisect_left
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
from typing import NamedTuple

from converter.audio import chapter_words
from converter.audio.listening import usual_words

NEAR = 60           # seconds in which two chapters can be the same one, whatever their names are
SAME = 0.5          # seconds that nobody would hear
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
    version = chapter_words.version
    one, two = _parts(one, version), _parts(two, version)
    if one == two:
        return True
    if [part for part in one if isinstance(part, int)] != [part for part in two if isinstance(part, int)]:
        return False
    if "".join(map(str, one)) == "".join(map(str, two)):       # Tea Party and Teaparty
        return True
    if len(one) != len(two):
        return False
    kinds = _kinds(version)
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
              (sum(pair.renamed for pair in pairs), "with another name"),
              (sum(not pair.old for pair in pairs), "new"),
              (sum(not pair.new for pair in pairs), "gone"))
    return ", ".join(f"{count} {what}" for count, what in counts if count) + "."


class Was(NamedTuple):
    """What a chapter was before other ones were found or it was snapped."""
    start: float | None         # None for one that is new
    why: str = ""               # it was doubtful
    name: str | None = None     # only if it had another one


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
