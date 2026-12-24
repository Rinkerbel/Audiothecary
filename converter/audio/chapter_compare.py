"""Puts two lists of chapters of one book beside each other. No window code in here."""

from bisect import bisect_left
from dataclasses import dataclass

NEAR = 60           # seconds in which two chapters can be the same one, whatever their names are
SAME = 0.5          # seconds that nobody would hear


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
            other = next((n for n in range(first + 1, last) if new[n][1].casefold() == old[place][1].casefold()), None)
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
