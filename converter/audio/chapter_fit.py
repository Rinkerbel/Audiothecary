"""Moves chapters that were made for another file of the same reading to the pauses of this one.

The other file can have an introduction, an advertisement or longer pauses that this one lacks. So the
distance between where a chapter should be and where it is changes only now and then. Of all ways to give
every chapter a pause, this takes the one with long pauses and few changes of that distance.
"""

from bisect import bisect_left
from dataclasses import dataclass, field
from math import log
from statistics import median

from converter.audio.pauses import LONG

SHORTEST = LONG         # seconds, of a pause between chapters
CANDIDATES = 120        # for one chapter, the longest ones
CHANGE = 0.35           # what a change of the distance costs, and for every time it is ten times as large
NOTHING = 0.6           # what a chapter without a pause costs
CLEARLY = 0.3           # by how much a chapter must fit better than chance would
FEWEST = 5              # chapters. With less, chance fits as well
NEARBY = 20             # seconds in which a pause is looked for if there is only one chapter to go by
FAR = 5                 # seconds that a chapter can move otherwise than those around it, before somebody should look at it
SOUND_AFTER = 3         # seconds of sound that have to come after the start of a chapter
AT_A_PAUSE = 0.6        # which part of the chapters has to start at a pause before the others are the odd ones
UNCHECKED = "This time comes from somewhere else and was not compared with this recording yet."
NO_PAUSE = "There is no pause here, so this time may not fit this recording."
ALL_ARE_OFF = "All of these chapters seem to be a few seconds too early or too late: there is a longer pause beside each."
AROUND = 15             # seconds in which such a longer pause is looked for
MOST_ARE_OFF = "Most of these chapters do not start at a pause, so this time may not fit this recording."


@dataclass
class Fit:
    starts: list        # of all chapters
    doubtful: list      # for each, whether to listen to it
    fits: bool          # whether these chapters belong to this recording at all
    far: list = field(default_factory=list)     # the numbers of those that moved a lot, unlike those around them


def _gain(length, usual):
    """What a pause of this length is worth: 0 for a usual one, about 1 for one that is four times as long."""
    return log(max(length, 0.1) / usual) / log(4)


def _cost(before, after):
    change = abs(after - before)
    return 0 if change < 0.3 else CHANGE * (1 + log(change / 0.3, 10))


def _best(expected, pauses, usual, reach, locked):
    """The best pause for each chapter, and what all of them are worth together."""
    marks, ways = [pause.mark for pause in pauses], []
    for number, place in enumerate(expected):
        if number in locked:
            ways.append([(locked[number], 0, True)])
            continue
        near = pauses[bisect_left(marks, place - reach):bisect_left(marks, place + reach)]
        near = sorted(near, key=lambda pause: -pause.length)[:CANDIDATES]
        ways.append([(pause.mark, _gain(pause.length, usual), True) for pause in near])
    # state: (distance, value so far, how it came here). A chapter without a pause keeps the distance.
    states = [(0.0, 0.0, None)]
    for number, place in enumerate(expected):
        new = []
        for start, gain, _ in ways[number]:
            distance = start - place
            came = max(states, key=lambda s: s[1] - _cost(s[0], distance))
            value = came[1] - _cost(came[0], distance) + gain
            new.append((distance, value, (came[2], start, gain)))
        if number not in locked:
            last = max(states, key=lambda s: s[1])
            new.append((last[0], last[1] - NOTHING, (last[2], place + last[0], None)))
        states = new
    _, value, way = max(states, key=lambda s: s[1])
    found = []
    while way:
        way, start, gain = way
        found.append((start, gain))
    return found[::-1], value


def fit(expected, pauses, duration, locked=None, others=()):
    """New starts for chapters that should be at the times in expected. The first one always stays at 0.

    locked has the chapters that are right already, as number: start. others are further guesses of all
    the times, of which the best one counts.
    """
    locked = {0: 0.0, **(locked or {})}
    pauses = [pause for pause in pauses if pause.length >= SHORTEST]
    if len(expected) < 2 or len(pauses) < len(expected):
        return Fit(list(expected), [True] * len(expected), False)
    usual = median(pause.length for pause in pauses)
    results = []
    for guess in [expected, *others]:
        reach = max(30, 0.03 * duration, *(abs(start - guess[n]) + 30 for n, start in locked.items()))
        results.append((*_best(guess, pauses, usual, reach, locked), guess, reach))
    found, value, guess, reach = max(results, key=lambda result: result[1])

    # How well would chapters fit that have nothing to do with this recording?
    count = len(expected) - 1
    lengths = [b - a for a, b in zip(guess, guess[1:])]
    chance = []
    for turn in range(1, 6):
        at = turn * len(lengths) // 6
        turned, place = [guess[0]], guess[0]
        for length in reversed(lengths[at:] + lengths[:at]):
            place += length * (0.94 + 0.02 * turn)
            turned.append(place)
        chance.append(_best(turned, pauses, usual, reach, {0: 0.0})[1])
    fits = len(expected) >= FEWEST and (value - max(chance)) / count > CLEARLY

    starts, doubtful = [], []
    for number, (start, gain) in enumerate(found):
        low = starts[-1] + 1 if starts else 0
        start = min(max(start, low), max(low, duration - 1)) if number else 0.0
        starts.append(start if number in locked else round(start, 3))
        doubtful.append(number not in locked and (gain is None or gain < 0.35))
    if any(b <= a for a, b in zip(starts, starts[1:])) or duration and starts[-1] >= duration:
        fits = False
    return Fit(starts, doubtful, fits)


def before_sound(pauses, duration):
    """Without the pauses at the very end, after which there is hardly any sound. No chapter begins there, although the silence
    at the end of a book is often the longest one of all."""
    sound, last = 0, duration
    for number in range(len(pauses) - 1, -1, -1) if duration else ():
        sound += max(0, last - pauses[number].end)
        if sound >= SOUND_AFTER:
            return pauses[:number + 1]
        last = pauses[number].start
    return [] if duration else pauses


def near(place, pauses, low, high, way=0):
    """The most likely pause for one chapter, which has to start between low and high, or None. With way -1 or 1 it is the
    next one before or after the place."""
    found = [p for p in pauses if low + 1 <= p.mark <= high - 1 and abs(p.mark - place) <= NEARBY]
    if way:
        return min((p for p in found if (p.mark - place) * way > 0.05), key=lambda p: abs(p.mark - place), default=None)
    # Between chapters there is a long pause, so a longer one can be a little further away.
    return max(found, key=lambda p: p.length / (1 + abs(p.mark - place) / 5), default=None)


def each(starts, pauses, duration, locked=None):
    """Every chapter by itself goes to its most likely pause. Those without one stay, and are doubtful."""
    locked, new, doubtful = {0: 0.0, **(locked or {})}, [], []
    for number, place in enumerate(starts):
        after = starts[number + 1] if number + 1 < len(starts) else duration or float("inf")
        found = None if number in locked else near(place, pauses, new[-1], after)
        new.append(round(found.mark, 3) if found else place)
        doubtful.append(number not in locked and not found)
    return Fit(new, doubtful, True)


def snap(starts, pauses, duration, locked=None, others=()):
    """Every chapter goes to a pause: all of them together if they match this recording as a whole, also if that is longer or
    shorter, and otherwise each by itself. fits says which of the two it was. For the rest, see fit()."""
    pauses = before_sound(pauses, duration)
    result = fit(starts, pauses, duration, locked, others)
    if not result.fits:
        result = each(starts, pauses, duration, locked)
        result.fits = False
    result.far = min((moved_far(guess, result.starts) for guess in [starts, *others]), key=len)
    return result


def moved_far(before, after):
    """The numbers of the chapters that moved by more than FAR seconds, while none of those beside them moved about as much.
    If all of them from one on moved as much, something was only left out or added there."""
    moves, found = [new - old for old, new in zip(before, after)], []
    for number, move in enumerate(moves):
        beside = moves[max(0, number - 1):number] + moves[number + 1:number + 2]
        if abs(move) > FAR and all(abs(move - other) > FAR for other in beside):
            found.append(number)
    return found


def about_move(by):
    """What is said about a chapter of moved_far()."""
    far = abs(by)
    length = f"{far:.0f} seconds" if far < 100 else f"{far / 60:.0f} minutes"
    return f"This moved {length} {'later' if by > 0 else 'earlier'}, unlike the chapters around it."


# ---------------------------------------------------------------- chapters from a site or a file

def unchecked(chapters):
    """start: why, for new chapters of which nobody knows yet whether they fit. The first one always does."""
    return {start: UNCHECKED for start, _ in chapters[1:]}


def compared(starts, pauses):
    """start: why, for those that do not seem to fit. Between chapters there is a pause. The first one is left out."""
    long = [pause for pause in pauses if pause.length >= SHORTEST]
    ends = [pause.end for pause in long]

    def quiet(place):
        """How long the pause at this place is, or 0."""
        found = bisect_left(ends, place - 0.2)
        return long[found].length if found < len(long) and long[found].start - 0.5 <= place else 0
    off = [start for start in starts[1:] if not quiet(start)]
    if len(off) > (1 - AT_A_PAUSE) * (len(starts) - 1):
        return dict.fromkeys(starts[1:], MOST_ARE_OFF)
    if len(starts) > FEWEST:
        # After the name of a chapter there is a pause too, but the one before it is longer in most of them.
        def worth(by):
            return sum(min(quiet(start + by), 5) for start in starts[1:]) / (len(starts) - 1)
        if max(worth(by / 4) for by in range(-4 * AROUND, 4 * AROUND + 1) if abs(by) > 4) > 1.1 * worth(0) + 0.2:
            return dict.fromkeys(starts[1:], ALL_ARE_OFF)
    return dict.fromkeys(off, NO_PAUSE)


def without_these(why):
    """What is left of a warning once the chapters went to their pauses."""
    for one in (UNCHECKED, NO_PAUSE, MOST_ARE_OFF, ALL_ARE_OFF):
        why = why.replace(one, "")
    return " ".join(why.split())
