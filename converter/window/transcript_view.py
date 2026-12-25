"""Which words, chapters and small buttons the transcript shows around the player, and what it says about gaps."""

from bisect import bisect_left

from converter.window.transcript_bar import BEFORE, HERE, MORE, Gap, Pill, Tag, Word

AT_ONCE = 30                # seconds that a small button adds
BACK, AHEAD = 300, 600      # seconds around the player that are shown, or more if that does not fill the box
QUIET = 8                   # seconds without a word that are pointed out
EARLY = 0.1                 # seconds that a word can seem to be before the start of its chapter


def about(seconds):
    """45s, 1 min 26s, 12 min or 1 h 26 min"""
    seconds = round(seconds)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 600:
        return f"{seconds // 60} min" + (f" {seconds % 60}s" if seconds % 60 else "")
    minutes = round(seconds / 60)
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h" + (f" {minutes % 60} min" if minutes % 60 else "")


def arrange(runs, chapters, row, place, duration, first, last, busy=None, ready=True):
    """What is shown from first to last, in order. row is the chapter that stands out, and busy the (kind, at) of a
    button that works. Without ready there are no buttons."""
    runs = [run for run in runs if run.end > run.start]
    tags = [Tag(number, start, " ".join(name.split()) or f"Chapter {number + 1}", number == row)
            for number, (start, name) in enumerate(chapters)]
    begin = chapters[row][0] if 0 <= row < len(chapters) else 0
    end = chapters[row + 1][0] if 0 <= row < len(chapters) - 1 else float("inf")
    items, before = [], None
    for run in [*runs, None]:
        _gap(items, before, run, tags, place, duration, first, last, busy, ready)
        if run is None:
            break
        if run.end > first and run.start < last:
            _run(items, run, tags, first, last, begin, end, final=run is runs[-1] and run.end >= duration - 1)
        before = run
    return items


def _words_until(run, time):
    return bisect_left(run.words, time, key=lambda word: word[0])


def around(runs, place, duration, words):
    """(first, last) of what is shown around the player: far enough on both sides for this many words, if there are that many."""
    def enough(span, first, last, edge):
        while not edge(span) and sum(_words_until(run, last(span)) - _words_until(run, first(span)) for run in runs) < words:
            span *= 2
        return span
    if not any(run.words for run in runs):
        return place - BACK, place + AHEAD
    begin, end = min(run.start for run in runs), max(duration, max(run.end for run in runs))
    back = enough(BACK, lambda span: place - span, lambda span: place, lambda span: place - span <= begin)
    ahead = enough(AHEAD, lambda span: place, lambda span: place + span, lambda span: place + span >= end)
    return place - back, place + ahead


def _run(items, run, tags, first, last, begin, end, final):
    """The words of a run, with the chapters that start in it."""
    words = [Word(time, text, begin - EARLY <= time < end - EARLY) for time, text in run.words if first <= time <= last]
    times = [word.time for word in words]
    inside = {}
    for tag in tags:
        if max(run.start, first) <= tag.time <= last and (tag.time < run.end or final):
            inside.setdefault(bisect_left(times, tag.time - EARLY), []).append(tag)
    since = max(run.start, first)
    for number, word in enumerate([*words, None]):
        now = word.time if word else min(run.end, last)
        here = inside.get(number, [])
        if now - since >= QUIET or not words and now - since >= 1:
            # The chapters are at the end of a silence more often than at its start.
            early = [tag for tag in here if tag.time - since < 1]
            items += early
            items.append(Gap(since, f"~ {about(now - since)} without words"))
            here = [tag for tag in here if tag not in early]
        items += here
        if word:
            items.append(word)
            since = word.time


def _gap(items, before, after, tags, place, duration, first, last, busy, ready):
    """What is between two runs. Either can be None, at an end of the book.

    Of the chapters that start here, only the current one is shown, and those right beside the words. The others would
    be loose tags in a part of which nothing is known.
    """
    start = before.end if before else 0
    end = after.start if after else duration or max(place, start) + AT_ONCE
    size, found = end - start, []
    if end <= first or start >= last or size < 0:
        return

    def add(kind, at, room):
        if ready and round(room) >= 1:
            found.append((at, (MORE, BEFORE, None, HERE).index(kind), Pill(kind, at, min(AT_ONCE, round(room)))))
    if before:
        add(MORE, start, size)
    if after and (not before or size > AT_ONCE):
        add(BEFORE, end, size)
    covered = before and place < start + AT_ONCE or after and place > end - AT_ONCE
    if start <= place <= end and not covered:
        add(BEFORE, place, place - start)
        add(HERE, place, end - place)
    if busy and start <= busy[1] <= end and all((pill.kind, pill.at) != busy for _, _, pill in found):
        add(busy[0], busy[1], AT_ONCE)
    words = before and before.end > first or after and after.start < last       # whether any are in view beside it
    alone = not words and start <= place <= end         # then the current chapter is there, however long ago it started
    found += [(tag.time, 2, tag) for tag in tags if alone and tag.main and tag.time <= end
              or (start <= tag.time < end or tag.time == end and not after)
              and (tag.main or before and tag.time - start < 1 or after and end - tag.time < QUIET)]
    found.sort(key=lambda entry: entry[:2])
    # The button already says how much is missing. Without words there is nothing that it would be missing between.
    since, told = start, ready and size <= AT_ONCE or not words
    for at, _, item in found:
        if not first <= at <= last and not (alone and isinstance(item, Tag)):
            continue
        away = at - since
        if away >= 1 and not told and not (isinstance(item, Tag) and not before) and not (isinstance(item, Pill) and item.kind == BEFORE and item.seconds >= round(away)):
            if since >= first or before is None and start == 0 and first <= 0:
                items.append(Gap(since, f"~ {about(away)} not transcribed"))
        items.append(item)
        since = at
    # Such as after the start of a chapter from which on nothing is known.
    if after and found and not told and end - since >= 1 and first <= end <= last and since > start:
        items.append(Gap(since, f"~ {about(end - since)} not transcribed"))
