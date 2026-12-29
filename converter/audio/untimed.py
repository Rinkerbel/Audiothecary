"""Titles that have no time yet, beside the chapters of a book. No window code in here.

Each is (start, title) with the start of the chapter that it comes after, or 0 in a book without chapters. They are in the order of
the book. They are never written into a file, because a player could do nothing with them.
"""

from bisect import bisect_right
from difflib import SequenceMatcher

from converter.audio.chapter_compare import CLOSE, same_name
from converter.audio.listening import FEWEST, OPENING, OPENING_NAME, never_said, usual_words


def tidy(untimed, chapters):
    """Each after a chapter that is there. One that was after a chapter that went away is after the one before that."""
    starts = [start for start, _ in chapters]
    return sorted(((starts[max(0, bisect_right(starts, start) - 1)] if starts else 0, title) for start, title in untimed),
                  key=lambda one: one[0])


def after_change(untimed, before, chapters):
    """What they are once the chapters before became these. A new chapter that has the title of one in its place is that one."""
    if len(before) == len(chapters):
        new = {old: start for (old, _), (start, _) in zip(before, chapters)}
        return tidy([(new.get(start, start), title) for start, title in untimed], chapters)
    known = {start for start, _ in before}
    for start, name in chapters:
        place = next((n for n, (_, title) in enumerate(untimed) if start not in known and same_name(title, name)
                      and between(untimed, n, before)[0] <= start < (between(untimed, n, before)[1] or float("inf"))), None)
        if place is not None:
            untimed = _without(untimed, place, start)
    return tidy(untimed, chapters)


def _without(untimed, place, start):
    """Without the one that has this start now. Those that come later in the list are after it."""
    return [*untimed[:place], *((max(after, start), title) for after, title in untimed[place + 1:])]


def between(untimed, place, chapters, duration=0):
    """The start of the chapter before one of them and that of the chapter after it. duration is for after the last chapter."""
    after = untimed[place][0]
    return after, next((start for start, _ in chapters if start > after), duration)


def stretch(untimed, place, chapters, duration):
    """From where to where one of them can start."""
    low, high = between(untimed, place, chapters, duration)
    return (low + CLOSE if chapters else 0), (high or float("inf")) - CLOSE


def with_time(untimed, place, start, chapters):
    """(chapters, untimed) after one of them got its start. In a book without chapters, what comes before it is an opening, because
    the first chapter always starts with the book."""
    title, start = untimed[place][1], round(start, 3)
    if not chapters:
        chapters, start = ([(0, OPENING_NAME)], start) if start > OPENING else ([], 0)
    new = sorted([*chapters, (start, title)])
    return new, tidy(_without(untimed, place, start), new)


def lines(chapters, untimed):
    """The order of both: the number of a chapter, or ~n for the title n without a time."""
    found, n = [], 0
    for row in range(len(chapters)):
        found.append(row)
        until = chapters[row + 1][0] if row + 1 < len(chapters) else float("inf")
        while n < len(untimed) and untimed[n][0] < until:
            found.append(~n)
            n += 1
    return found or [~n for n in range(len(untimed))]


def titles(chapters, untimed):
    """All of them in order."""
    return [chapters[line][1] if line >= 0 else untimed[~line][1] for line in lines(chapters, untimed)]


# ---- which title is which chapter

def _number(name):
    head = usual_words().heading(name + ".")
    return head.number if head else 0


def _matches(names, others):
    """{place in names: place in others} of those that are the same one, which never cross each other."""
    one, two = ([" ".join(name.split()).casefold() for name in some] for some in (names, others))
    found = {block.a + n: block.b + n for block in SequenceMatcher(None, one, two, autojunk=False).get_matching_blocks()
             for n in range(block.size)}
    # Between those, the ones that only say the same.
    borders = [(-1, -1), *sorted(found.items()), (len(names), len(others))]
    for (low, first), (high, last) in zip(borders, borders[1:]):
        for place in range(low + 1, high):
            number = _number(names[place])
            other = next((n for n in range(first + 1, last) if same_name(names[place], others[n])
                          or number and number == _number(others[n])), None)
            if other is not None:
                found[place] = first = other
    return found


def _after(names, found, chapters):
    """[(start, title)] of the names that are none of the chapters. found has those that are, as from _matches()."""
    left, start = [], chapters[0][0] if chapters else 0
    for place, name in enumerate(names):
        if place in found:
            start = chapters[found[place]][0]
        elif name.strip():
            left.append((start, name))
    return left


def filled_in(names, chapters):
    """(chapters, untimed) for a list with more titles than there are chapters. If the chapters are recognised in it, the other titles
    get a place between them. Otherwise the first titles are for the chapters that there are, and the others come after those."""
    mine = [name for _, name in chapters]
    found = _matches(names, mine)
    known = {row: place for place, row in found.items()}
    strange = [row for row, name in enumerate(mine) if row not in known and not never_said(name)]
    # Nothing can come before the first chapter, so a list in which something does is not in step with them.
    if not known or strange or any(names[:known.get(0, 0)]):
        known = {row: row for row in range(len(mine))}
        found = known
    return ([(start, names[known[row]] if row in known else name) for row, (start, name) in enumerate(chapters)],
            _after(names, found, chapters))


def not_heard(names, untimed, chapters, asked=True, gone=()):
    """What still has no time once these chapters were found by listening. names are all titles in order. untimed are those that had no
    time before. The others only count if it was asked to listen for them, but not if they are gone: the window asks about those
    chapters in another way."""
    found, waiting = _matches(names, [name for _, name in chapters]), {title for _, title in untimed}
    asked = asked and len(found) >= FEWEST      # otherwise the chapters are not those of this list
    return [(start, title) for start, title in _after(names, found, chapters)
            if title in waiting or asked and not never_said(title) and not any(same_name(title, other) for other in gone)]
