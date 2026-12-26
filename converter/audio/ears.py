"""Finding chapters with your own ears: which pauses to listen after, and which one is next."""

import re

from converter.audio.chapter_fit import before_sound
from converter.audio.listening import OPENING, SHORT_PAUSE, heading

PER_HOUR, FEWEST = 6, 20        # places at first. The user can ask for more
SAME_PLACE = 0.5                # seconds between a place and the start of a chapter there
ALMOST = 0.1                    # seconds that a place can differ, because kept pauses are rounded


# "Chapter 2", and with a title: "Chapter 2: The Garden" or "2. The Garden". Without a sign after it, a number at the start
# is a part of the title, as in "20 Years Later".
_NUMBERED = [re.compile(r"(.*?)(\d{1,4})"), re.compile(r"([^\W\d]+ )(\d{1,4})\b\D.*"), re.compile(r"()(\d{1,4}) ?[:.)–—-] .*")]


def next_name(chapters, place):
    """What a chapter there is probably called: the number after that of the one before. If none of them has a number, they
    are counted, but not what comes before the first chapter or between them, such as a prologue."""
    titles = 0
    for start, name in reversed(chapters):
        if start >= place - SAME_PLACE:
            continue
        said = heading(name)
        names = [name.strip(), *([said.name] if said and said.sure else [])]       # which is "Chapter 2" for "Chapter Two"
        if found := next(filter(None, (one.fullmatch(name) for name in names for one in _NUMBERED)), None):
            return f"{found[1]}{int(found[2]) + 1}"
        titles += not said and name.strip().casefold() not in ("", "opening")
    return f"Chapter {titles + 1}"


def full_name(typed, usual):
    """Only a number is enough for a name without a title."""
    typed = " ".join(typed.split())
    return re.sub(r"\d+$", typed, usual) if typed.isdecimal() else typed


class Round:
    """The pauses that somebody goes through. skipped are the places without a chapter, and those with one are in the chapters
    themselves, so that undo needs nothing here."""

    def __init__(self, pauses, duration, skipped=()):
        self.pauses = [pause for pause in before_sound(pauses, duration) if pause.length >= SHORT_PAUSE and pause.mark >= OPENING]
        self.skipped, self.at = set(skipped), None          # the Pause that it is about
        lengths = sorted((pause.length for pause in self.pauses), reverse=True)
        most = max(FEWEST, round((duration or 0) / 3600 * PER_HOUR))
        # Rounded down, so that the last one of them is still there.
        self.shortest = int(lengths[min(most, len(lengths)) - 1] * 10) / 10 if lengths else SHORT_PAUSE

    @property
    def places(self):
        return [pause for pause in self.pauses if pause.length >= self.shortest]

    def row_at(self, chapters):
        """The chapter that starts at this place, or None."""
        return self._row(self.at, chapters) if self.at else None

    @staticmethod
    def _row(pause, chapters):
        return next((row for row, (start, _) in enumerate(chapters)
                     if row and (pause.start - 0.05 <= start <= pause.end + SAME_PLACE)), None)

    def _is_skipped(self, pause):
        return any(abs(pause.mark - place) < ALMOST for place in self.skipped)

    def skip(self):
        self.skipped.add(round(self.at.mark, 2))

    def keep(self):
        self.skipped = {place for place in self.skipped if abs(place - self.at.mark) >= ALMOST}

    def left(self, chapters):
        """The places that nobody decided about."""
        return [pause for pause in self.places if not self._is_skipped(pause) and self._row(pause, chapters) is None]

    def go_on(self, chapters):
        """To the next place that is left, or to one before it that was passed. Says whether there is one."""
        left, now = self.left(chapters), self.at.mark if self.at else -1
        self.at = next((pause for pause in left if pause.mark > now), left[0] if left else None)
        return self.at is not None

    def go_back(self):
        """To the place before this one, also if that was decided."""
        before = [pause for pause in self.places if self.at and pause.mark < self.at.mark]
        if before:
            self.at = before[-1]
        return bool(before)
