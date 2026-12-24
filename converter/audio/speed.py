"""How long finding chapters takes: a short test, what earlier runs took, and an estimate from both. No window code."""

import math
import time
from dataclasses import dataclass

from converter.audio import listening, pauses, speech
from converter.audio.engine import processors

FEW, MANY = 1, 9            # places that the test listens to, in two starts of the program
READ = 300                  # seconds of sound that it reads
ENOUGH = 10                 # places after which a run says something about the speed
USUAL_SHARE = 0.4           # of the places it might listen to, until earlier books say more


@dataclass(frozen=True)
class Speed:
    """How quickly this computer listens: seconds for one start of the program, and for every place."""
    start: float
    each: float

    def seconds(self, places):
        return math.ceil(places / speech.TOGETHER) * self.start + places * self.each

    def __str__(self):
        return f"{self.start:.3f} {self.each:.4f}"

    @classmethod
    def of(cls, text):
        """What was saved, or None. Versions before 1.7 only saved the second number."""
        try:
            numbers = [float(part) for part in text.split()]
        except ValueError:
            return None
        if len(numbers) not in (1, 2) or min(numbers) < 0 or numbers[-1] == 0:
            return None
        return cls(*([0.0] * (2 - len(numbers))), *numbers)

    def after(self, places, starts, seconds):
        """The speed that goes with a run that took this long, half of it by what was known before."""
        each = max(0.001, (seconds - starts * self.start) / places)
        return Speed(self.start, (self.each + each) / 2)


def test(engine, book, tools):
    """Listens to a few places of this book. Nothing of it is kept."""
    def took(count, first):
        step = max(1, (book.duration - 10) / (MANY + FEW))
        spots = [listening.Spot(at, at) for at in (step * (first + n) for n in range(count))]
        began = time.monotonic()
        engine.hear(book, spots, tools)
        return time.monotonic() - began
    took(FEW, 0)            # the first start also reads the model from the disk
    one, many = took(FEW, 0), took(MANY, FEW)
    each = max(0.001, (many - one) / (MANY - FEW))
    return Speed(max(0.0, one - FEW * each), each)


def test_reading(book, tools):
    """Seconds for an hour of sound, when it is read to find the pauses."""
    length = min(READ, book.duration)
    began = time.monotonic()
    pauses.loudness(pauses.sound(book, 0, length, tools))
    at_once = min(max(1, processors() // 2), math.ceil(book.duration / pauses.PIECE))
    return (time.monotonic() - began) / length * 3600 / at_once


def usual_places(few, most, share):
    """How many places of those that it might listen to it usually needs. share is that of earlier books."""
    return min(most, max(few, round(most * share)))


def learned(before, now):
    """A value that follows what happens, without jumping because of one book."""
    return now if before is None else (2 * before + now) / 3


def how_long(seconds, most=False):
    """Such as "4 min" or "1.5 h". The most is rounded up."""
    whole = max(1, math.ceil(seconds / 60) if most else round(seconds / 60))
    return f"{whole} min" if whole < 90 else f"{whole / 60:.1f} h".replace(".0 ", " ")
