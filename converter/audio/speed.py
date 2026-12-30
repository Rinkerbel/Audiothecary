"""How long finding chapters takes: a short test, what earlier runs took, and an estimate from both. No window code."""

import math
import time
import wave
from contextlib import contextmanager
from dataclasses import dataclass, replace
from statistics import median

from converter.audio import durations, graphics, listening, pauses, speech
from converter.audio.engine import Book, Cancelled, cores, processors

MANY, FEWEST = 12, 3        # places that the test listens to, and after which it can end
LONGEST = 20                # seconds after which it ends, as soon as it has heard enough
SAMPLES = 6                 # how many times the short recording is repeated
READ = 300                  # seconds of sound that it reads
LEAST = 0.001               # seconds for a place. No computer is that quick
ENOUGH = 10                 # places after which a run says something about the speed
CERTAIN = 20                # places for which what was known before counts in what is measured
SMALL_STEPS = 4             # starts of the program for only a few places, such as those with a long title
LAST_STEPS = 35             # places after the rounds: long titles, and the end of the last chapter
MUSIC = 7                   # how many times as long as finding the pauses it takes to find speech in the same sound
KEPT = 20                   # books of which it is known how much they needed
# How much books needed compared to usual_work, until there are enough books of this computer. A few need much more, because
# long stretches are searched for chapters that are missing. When chapters are checked, it is for each of them.
USUAL = {"plain": (0.9, 0.95, 1, 1.1, 1.6), "search": (0.9, 1, 1.05, 1.6, 4), "check": (1, 1, 1.2, 2, 4)}


@dataclass(frozen=True)
class Speed:
    """How quickly this computer listens: seconds for one start of the program, and for every place."""
    start: float
    each: float

    def seconds(self, places, small_steps=0):
        return (math.ceil(places / speech.TOGETHER) + small_steps) * self.start + places * self.each

    def __str__(self):
        return f"{self.start:.3f} {self.each:.4f}"

    @classmethod
    def of(cls, text):
        """What was saved, or None. Versions before 1.7 only saved the second number."""
        try:
            numbers = [float(part) for part in text.split()]
        except ValueError:
            return None
        # Some versions saved the least there is for a place, when their test had measured nothing.
        if len(numbers) not in (1, 2) or min(numbers) < 0 or numbers[-1] <= LEAST:
            return None
        return cls(*([0.0] * (2 - len(numbers))), *numbers)

    def after(self, places, starts, seconds):
        """The speed that goes with a run that took this long. The more it listened to, the less counts what was known."""
        each = max(2 * LEAST, (seconds - starts * self.start) / places)
        return Speed(self.start, (CERTAIN * self.each + places * each) / (CERTAIN + places))


def guess(model, card):
    """Seconds for a place without a test. The numbers fit two computers: one with 12 cores and an RTX 4090, and a laptop with
    8 cores, an RTX 3050 and the graphics in its processor."""
    if card:
        # Listening is work for the card, so a weak one takes long. For writing, which goes word by word, it hardly matters.
        weaker = 85 / (graphics.power(card) or (0.4 if card.built_in else 8))
        listens, writes = model.on_card
        return listens * weaker ** 0.6 + writes * weaker ** 0.2
    count = cores()
    # Only the large models are sometimes quicker when every core does two things: much if nothing else runs, or not at all.
    twice = 1.2 if model.effort >= speech.LARGE and processors() > count else 1
    return 2.2 * model.effort / count ** 0.7 / twice


def guess_reading():
    """Seconds for an hour of sound without a test. It took 12 for one core, and most computers are slower than that one."""
    return 20 / max(1, processors() // 2)


def usual_work(duration):
    """How many places a book of this length usually needs. It listens until nothing new comes, so a long book does not need
    many times as much as a short one. It goes for books of 4 to 30 hours that were measured. A short sound has few pauses."""
    hours = duration / 3600
    return min(75 + 6.8 * hours, 25 + 400 * hours)


def work(spot, model, card):
    """How much work a piece is, compared to one of the usual length."""
    if spot.length <= listening.CLIP:
        return 1
    if model and model.is_parakeet:
        return 1 + 0.02 * (spot.length - listening.CLIP) if card else spot.length / listening.CLIP
    # Whisper always looks at 30 seconds, except at the short pieces on the processor. What it writes takes time as well.
    return 1 + 0.085 * (spot.length - listening.CLIP) if card else 2.5 if spot.length < 20 else 3


def _how_far(passed, count, expected):
    """The share of a test that is done. Until something is heard, only the time says it: it slows down near the end, because
    the expected seconds can be too few."""
    share = passed / expected
    share = share if share < 0.7 else 1 - 0.3 * math.exp((0.7 - share) / 0.3)
    return max(share, count / MANY, passed / LONGEST if count >= FEWEST else 0)


def test(engine, book, tools, tell=lambda share: None, expected=LONGEST):
    """Listens to a few places of this book. Nothing of it is kept. tell gets the share that is done, and expected is how many
    seconds it probably takes."""
    step = max(1, (book.duration - 10) / MANY)
    spots, told, count, done = [listening.Spot(at, at) for at in (step * n for n in range(MANY))], [], 0, 0
    began = time.monotonic()

    def heard(*_):
        nonlocal count
        count += 1
        # What is there at one look counts as one moment.
        if told and time.monotonic() - told[-1][0] < 0.05:
            told.pop()
        told.append((time.monotonic(), count))

    def enough():
        nonlocal done
        share = min(1, _how_far(time.monotonic() - began, count, expected))
        if share >= done + 0.005:           # this is asked many times a second
            done = share
            tell(share)
        return tools.stopped() or count >= FEWEST and len(told) > 1 and time.monotonic() - began > LONGEST
    if getattr(engine, "card", None):
        # The first start with a card can take many seconds longer, because the driver prepares it. Later ones do not.
        engine.hear(book, spots[:1], tools)
        began = time.monotonic()
    engine.tell_heard = heard
    try:
        engine.hear(book, spots, replace(tools, stopped=enough))
        told.append((time.monotonic(), max(count, MANY)))
    except Cancelled:
        if tools.stopped():
            raise
    (first, before), (last, after) = told[0], told[-1]
    if after <= before:         # it told everything at the end
        return Speed(0.0, max(2 * LEAST, (last - began) / after))
    each = max(2 * LEAST, (last - first) / (after - before))
    return Speed(max(0.0, first - began - before * each), each)


@contextmanager
def sample_book(shelf, stopped=lambda: False):
    """Something to test the speed with when there is no book yet: a short recording, a few times after each other. It is gone
    afterwards."""
    one, book = shelf.folder / "sample.wav", shelf.folder / "sample book.wav"
    try:
        speech.fetch(speech.SAMPLE, one, stopped)
        with wave.open(str(one), "rb") as source, wave.open(str(book), "wb") as target:
            target.setparams(source.getparams())
            target.writeframes(source.readframes(source.getnframes()) * SAMPLES)
            seconds = SAMPLES * source.getnframes() / source.getframerate()
        yield Book(book, duration=seconds)
    finally:
        one.unlink(missing_ok=True)
        book.unlink(missing_ok=True)


def for_hours(hours, speed, reading):
    """Seconds that a book of this length usually takes, with those for reading an hour of sound."""
    return hours * reading + speed.seconds(usually(usual_work(hours * 3600), USUAL["plain"]), SMALL_STEPS)


def test_seconds(speed):
    """How long a test probably takes for a model of this Speed."""
    return max(1, min(speed.seconds(MANY), max(LONGEST, speed.seconds(FEWEST + 1))))


def test_reading(book, tools):
    """Seconds for an hour of sound, when it is read to find the pauses."""
    length = min(READ, book.duration)
    began = time.monotonic()
    pauses.loudness(pauses.sound(book, 0, length, tools))
    at_once = min(max(1, processors() // 2), math.ceil(book.duration / pauses.PIECE))
    return (time.monotonic() - began) / length * 3600 / at_once


def shares_of(text, kind):
    """How much earlier books needed, from what was saved. Until there are enough, the usual ones count too."""
    try:
        found = [float(part) for part in text.split()][-KEPT:]
    except ValueError:
        found = []
    return found if len(found) >= 2 * len(USUAL[kind]) else [*found, *USUAL[kind]]


def with_share(text, share):
    """What is saved after one more book."""
    return " ".join([*text.split()[1 - KEPT:], f"{share:.2f}"])


def usually(usual, shares, already=0):
    """How much work a book is in all, if it was this much already and is not done. The books that needed more tell it."""
    more = [share * usual for share in shares if share * usual > already]
    return median(more) if more else already * 1.1


def seldom_more(usual, shares):
    """What only one of ten books goes beyond."""
    return sorted(shares)[math.ceil(len(shares) * 0.9) - 1] * usual


def how_long(seconds, most=False):
    """Such as "4 min" or "1 h 30 min". The most is rounded up."""
    return durations.minutes(max(1, math.ceil(seconds / 60) if most else round(seconds / 60)))


# ---------------------------------------------------------------- while it runs

@dataclass
class Pace:
    """Seconds for a piece of the usual length: what was known, and what this run measures. trust is for how many pieces
    the first one counts."""
    known: float
    trust: float = CERTAIN
    work: float = 0
    seconds: float = 0

    def each(self, work=0, seconds=0):
        """Also with what is going on now."""
        return (self.trust * self.known + self.seconds + seconds) / (self.trust + self.work + work)


@dataclass
class Plan:
    """What is to be done for one book: seconds of sound to read, and how much work such a book usually is."""
    book: object
    to_read: float
    usual: float
    shares: list
    kind: str = ""              # of the shares, empty if it is no use to keep how much it was


class Forecast:
    """How long a whole run still takes, for all of its books. The thread that works tells it what happens, and that of the
    window asks."""

    def __init__(self, plans=(), pace=None, reading=20):
        """pace is that of the usual engine, and reading the seconds for an hour of sound."""
        self.plans, self.paces, self.reading = list(plans) or [Plan(None, 0, 1, [0])], {None: pace or Pace(1, 1)}, Pace(reading / 3600, 600)
        self.music = Pace(MUSIC * reading / 3600, 7200)
        self.rounds = True          # whether it can go on for long. Afterwards, there are a few steps of a known size
        self.last = False
        self.done = 0               # work on the first book of the plans
        self.ahead, self.other = 0, None        # work that the step still has, and the model for it
        self.now = None             # (kind of step, its size, when it began, share that is done, the pace)
        self.used = {}              # {None or the key of another model: (work, starts, seconds)}
        self.turns = 0              # how often there was suddenly much more or less to do, which is not a guess that varies

    def next(self, book):
        """The work on this book begins, so those before it are done."""
        while len(self.plans) > 1 and self.plans[0].book is not book:
            self.plans.pop(0)
        self.done, self.ahead, self.now, self.rounds, self.last = 0, 0, None, True, False

    def step(self, text):
        """What the window shows about the step says how far the search is."""
        before = self.rounds, self.last
        if text.startswith("Listening after") or not self.plans[0].kind or self.plans[0].kind == "check":
            self.rounds = True
        elif text.startswith(("Listening", "Looking for missing", "Searching", "Looking for the exact", "Looking for the end")):
            self.rounds, self.last = False, text.startswith("Looking for the end")
        self.turns += (self.rounds, self.last) != before

    def coming(self, remembered, new, other=None):
        """What a step listens to, which goes in portions. What was heard before takes no time, but it says how far the book
        is."""
        self.done, self.ahead, self.other = self.done + remembered, new, other
        usual = self.paces[None]
        if not self.rounds and new * self.paces.get(other, usual).each() > LAST_STEPS * usual.each():
            self.turns += 1         # such as a search through hours of the book, which nobody counted on

    def begin(self, kind, size=0, other=None):
        """A step: hear with its work, or read or music with their seconds of sound."""
        self.now = kind, size, time.monotonic(), 0, other
        self.turns += kind == "music"

    def progress(self, share):
        if now := self.now:
            self.now = (*now[:3], share, now[4])

    def end(self, starts=0):
        """The step is done, and what it took says something about the next ones."""
        if not self.now:
            return
        (kind, size, began, _, other), self.now = self.now, None
        took = time.monotonic() - began
        if kind == "read":
            self.reading.work, self.reading.seconds = self.reading.work + size, self.reading.seconds + took
            self.plans[0].to_read = 0
        elif kind == "music":
            self.music.work, self.music.seconds = self.music.work + size, self.music.seconds + took
        elif kind == "hear" and size:
            pace = self.paces.setdefault(other, Pace(1, 1))
            pace.work, pace.seconds = pace.work + size, pace.seconds + took
            work, before, seconds = self.used.get(other, (0, 0, 0))
            self.used[other] = work + size, before + starts, seconds + took
            self.done, self.ahead = self.done + size, max(0, self.ahead - size)

    def left(self):
        """Seconds until everything is done."""
        kind, size, began, share, other = self.now or ("", 0, 0, 0, self.other)
        spent, first, rest = time.monotonic() - began, self.plans[0], self.plans[1:]
        pace, reading, to_read, waits = self.paces[None].each(), self.reading.each(), first.to_read, 0
        ahead = max(self.ahead, size) if kind == "hear" else self.ahead
        if ahead:
            one = self.paces.get(other) or self.paces[None]
            going = one.each(size * share, spent) if kind == "hear" and share else one.each()
            waits = (ahead - (size * share if kind == "hear" else 0)) * going
            if other is None:
                pace = going
        if kind == "read":
            reading = self.reading.each(size * share, spent) if share else reading
            to_read = size * (1 - share)
        elif kind == "music":
            waits += size * (1 - share) * self.music.each(size * share, spent if share else 0)
        so_far = self.done + ahead
        more = max(0, usually(first.usual, first.shares, so_far) - so_far) if self.rounds else 0 if self.last else LAST_STEPS
        waits += to_read * reading + more * pace
        return waits + sum(plan.to_read * reading + usually(plan.usual, plan.shares) * pace for plan in rest)

    def share(self):
        """(kind, how much work this book was, compared to what is usual)"""
        return self.plans[0].kind, self.done / max(1, self.plans[0].usual)

    @property
    def books(self):
        """How many are not done yet."""
        return len(self.plans)
