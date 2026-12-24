"""What is known of the words of a book, with about when each of them is said. No window code in here."""

import re
from bisect import bisect_right
from dataclasses import dataclass, field
from difflib import SequenceMatcher

OVERLAP = 3         # seconds that a further piece shares with what is known, so that no word is cut in two
TAIL = 30           # words on both sides that are compared to find where two pieces meet
SLACK = 7           # seconds that the time of a word can be off
SAME = 3            # words in a row that say that it is the same place


@dataclass
class Run:
    """A stretch of the book that was listened to."""
    start: float
    end: float
    words: list = field(default_factory=list)       # (time, word)


def _bare(word):
    return re.sub(r"[\W_]+", "", word.lower())


def timed(text, start, end, pauses=()):
    """(time, word) for every word of a text. Speech recognition only gives the text, so the words are spread over
    what is not a pause, longer words longer."""
    said = text.split()
    parts, at = [], start
    for pause in pauses or ():
        if pause.end > start and pause.start < end:
            if pause.start > at:
                parts.append((at, pause.start))
            at = max(at, pause.end)
    if at < end or not parts:
        parts.append((at, max(end, at)))
    total, letters = sum(two - one for one, two in parts), sum(len(word) + 1 for word in said)
    found, passed, number, before = [], 0, 0, 0
    for word in said:
        want = passed / letters * total
        while number + 1 < len(parts) and want >= before + parts[number][1] - parts[number][0] - 1e-6:
            before += parts[number][1] - parts[number][0]
            number += 1
        found.append((round(parts[number][0] + want - before, 2), word))
        passed += len(word) + 1
    return found


def _joined(one, two):
    """Two runs that overlap, where two begins later. They meet at words that both of them heard."""
    near = [n for n, (time, _) in enumerate(one.words) if time >= two.start - SLACK][-TAIL:]
    first = near[0] if near else len(one.words)
    tail, head = [_bare(word) for _, word in one.words[first:]], [_bare(word) for time, word in two.words[:TAIL] if time <= one.end + SLACK]
    match = SequenceMatcher(None, tail, head, autojunk=False).find_longest_match()
    if match.size >= SAME:
        words = one.words[:first + match.a + match.size]
        last = words[-1][0]
        words = words + [(max(last, time), word) for time, word in two.words[match.b + match.size:]]
    else:
        middle = (two.start + one.end) / 2
        words = [w for w in one.words if w[0] < middle] + [w for w in two.words if w[0] >= middle]
    return Run(one.start, two.end, words)


class Transcript:
    def __init__(self, runs=()):
        self.runs = list(runs)      # in order, and they do not overlap

    def add(self, start, end, text, pauses=()):
        """What was heard in a piece. What was known already stays. Says whether anything is new."""
        new = Run(start, end, timed(text, start, end, pauses))
        if any(run.start <= start + 0.01 and run.end >= end - 0.01 for run in self.runs):
            return False
        kept = []
        for run in self.runs:
            if run.end <= new.start or run.start >= new.end:
                kept.append(run)
            elif run.start < new.start:
                new = _joined(run, new)
            elif run.end > new.end:
                new = _joined(new, run)
            # What is left is a run inside the new one, which has the words around it too.
        self.runs = sorted([*kept, new], key=lambda run: run.start)
        return True

    def add_heard(self, memory, pauses=()):
        """What finding chapters by listening heard: {engine: {Spot: text}}. The last engine is the best one."""
        new = False
        for name in reversed(list(memory)):
            if name != "voiceless":         # stretches without speech, not a text
                for spot, text in sorted(memory[name].items(), key=lambda item: item[0].listen):
                    new |= self.add(spot.listen, spot.listen + spot.length, text, pauses)
        return new

    def at(self, place):
        """The run at this place, or None."""
        row = bisect_right(self.runs, place, key=lambda run: run.start) - 1
        return self.runs[row] if row >= 0 and place < self.runs[row].end else None

    def between(self, start, end):
        return [run for run in self.runs if run.end > start and run.start < end]

    def as_list(self):
        return [[round(run.start, 3), round(run.end, 3), run.words] for run in self.runs]

    @classmethod
    def from_list(cls, runs):
        return cls(Run(start, end, [(time, word) for time, word in words]) for start, end, words in runs)
