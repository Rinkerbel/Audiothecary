"""Finds the pauses in the sound of a book, and gives short clips of it. No window code in here."""

import io
import tempfile
import wave
from array import array
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from converter.audio.engine import IN_BACKGROUND, ConversionError, _execute, _last_lines, jump, levels_of, processors

# Speech is still clear in this, and it is quick to go through. The hiss of old tapes is mostly gone.
RATE, STEP = 2000, 40       # samples a second, and samples that are looked at together
SECONDS = STEP / RATE
PIECE = 600                 # seconds that one ffmpeg reads
IN_A_PIPE = 60              # seconds of sound at most that come straight from ffmpeg. More goes through a file
SHORTEST = 0.4              # seconds. Shorter ones are between words
LONG = 0.7                  # seconds. A pause between chapters is hardly ever shorter
FADING = 1                  # seconds. A sound that gets louder for longer than this is music. A breath is shorter
BEFORE_SPEECH = 0.25        # where a chapter starts: so long before the first word


@dataclass(frozen=True)
class Pause:
    start: float
    end: float

    @property
    def length(self):
        return self.end - self.start

    @property
    def mark(self):
        """Where a chapter after this pause starts."""
        return max((self.start + self.end) / 2, self.end - BEFORE_SPEECH)


def sound(book, start, end, tools, rate=RATE):
    """The samples of a stretch, in mono. The times are those of the chapters of the book.

    For a book of several files, every file begins where the ones before end according to their own
    lengths, as in its chapters.
    """
    end = min(end, book.duration) if book.duration else end
    samples, before = array("h"), 0
    for file in book.files or [book]:
        first, last = max(start, before) - before, end - before
        if first < file.duration and last > 0 or not file.duration:
            before_it, after_it = jump(first + file.offset if first else 0)
            last = min(last, file.duration) if file.duration else last
            command = [tools.ffmpeg, "-nostdin", "-v", "error", *before_it, "-i", str(file.path), "-map", "0:a:0", *after_it,
                       "-t", f"{last - first:.6f}", "-ac", "1", "-ar", str(rate), "-f", "s16le"]
            what = f"Listening to {file.path}"
            if end - start <= IN_A_PIPE:
                code, output, messages = _execute([*command, "-"], tools, what, options=IN_BACKGROUND)
            else:
                # A pipe gives it in thousands of little pieces. If a dozen of these run at once, the window waits for seconds
                # until all of them are taken in.
                with tempfile.TemporaryDirectory(prefix="audiothecary-", ignore_cleanup_errors=True) as folder:
                    target = Path(folder) / "sound"
                    code, _, messages = _execute([*command, str(target)], tools, what, options=IN_BACKGROUND)
                    output = target.read_bytes() if target.exists() else b""
            if code:
                raise ConversionError(_last_lines(messages) or "The sound could not be read.")
            samples.frombytes(output[:len(output) // 2 * 2])
        before += file.duration
    return samples


def clip(book, start, end, tools):
    """A stretch as the content of a .wav file."""
    rate, content = 24000, io.BytesIO()
    with wave.open(content, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(sound(book, max(0, start), end, tools, rate).tobytes())
    return content.getvalue()


def loudness(samples):
    return [level / STEP for level in levels_of(samples, STEP)]


def quiet_below(levels):
    """How loud a pause can be in this recording. A tape hisses in its pauses, so that is measured."""
    order = sorted(levels)
    if not order:
        return 0
    floor, speech = order[len(order) // 50], order[len(order) * 7 // 10]
    return floor + 0.12 * (speech - floor)


def in_levels(levels, begin=0, shortest=SHORTEST, most=None):
    """The pauses in a list of loudness. begin is the time of its first one."""
    most = quiet_below(levels) if most is None else most
    found, since, loud = [], None, 0
    for number, level in enumerate([*levels, float("inf"), float("inf"), float("inf")]):
        if level <= most:
            since, loud = number if since is None else since, 0
        elif since is not None:
            loud += 1
            if loud == 3 or number >= len(levels):      # a click on the tape does not end it
                end = number - loud + 1
                if (end - since) * SECONDS >= shortest:
                    since, end = _without_fading(levels, since, end, most, shortest)
                    found.append(Pause(begin + since * SECONDS, begin + end * SECONDS))
                since, loud = None, 0
    return found


def _without_fading(levels, since, end, most, shortest):
    """Music can fade in or out for seconds, and its quiet part is no pause. So this looks where the sound is really no louder
    than the quietest part. Speech begins and ends at once, and then nothing changes."""
    if (end - since) * SECONDS < 2 * FADING:
        return since, end
    near, total = 5, [0]            # an average, because a single level says little
    for level in levels[since:end]:
        total.append(total[-1] + level)
    smooth = [(total[min(n + near + 1, end - since)] - total[max(0, n - near)])
              / (min(n + near + 1, end - since) - max(0, n - near)) for n in range(end - since)]
    quiet = sorted(smooth)[len(smooth) // 10]
    limit = quiet + 0.15 * (most - quiet)
    first, last = 0, len(smooth)
    while last and smooth[last - 1] > limit:
        last -= 1
    while first < last and smooth[first] > limit:
        first += 1
    first, last = first if first * SECONDS > FADING else 0, last if (len(smooth) - last) * SECONDS > FADING else len(smooth)
    # What is left has to be long enough for a chapter, because the pause was.
    return (since + first, since + last) if (last - first) * SECONDS >= max(shortest, LONG) else (since, end)


def around(book, place, tools, reach=20):
    """The pauses near a place, in order."""
    start = max(0, place - reach)
    levels = loudness(sound(book, start, place + reach, tools))
    return in_levels(levels, start)


def everywhere(book, tools, progress=lambda share: None):
    """All pauses of the book, by reading it once in several pieces at the same time."""
    starts = list(range(0, max(1, int(book.duration)), PIECE))
    done = []

    def piece(start):
        # Each by itself, because a tape can become louder. And before it counts as done, because it takes a while for a long book.
        found = list(in_levels(loudness(sound(book, start, start + PIECE, tools)), start))
        done.append(start)
        progress(len(done) / len(starts))
        return found

    with ThreadPoolExecutor(max(1, processors() // 2)) as pool:
        parts = list(pool.map(piece, starts))
    found = []
    for part in parts:
        for pause in part:
            if found and pause.start - found[-1].end < 2 * SECONDS:     # goes on over the edge
                pause = Pause(found.pop().start, pause.end)
            found.append(pause)
    return found


class Nearby:
    """The pauses of parts of a book, which are listened to one after the other as somebody looks around in it."""

    PART, MORE = 120, 15        # seconds of a part, and on both sides of it so that pauses at its edges are whole

    def __init__(self, duration):
        self.duration, self.parts, self.found = duration, {}, None
        self.whole = 0, []      # how many parts there were, and their pauses together

    def copy(self):
        """One that another thread can add to."""
        other = Nearby(self.duration)
        other.parts, other.found = dict(self.parts), self.found
        return other

    def all(self, found):
        """The pauses of the whole book are known."""
        self.found = list(found)

    def missing(self, begin, end):
        """The first part that is needed for this stretch and not there yet, or None."""
        if self.found is not None:
            return None
        last = int(max(begin, min(end, self.duration - 0.001) if self.duration else end) // self.PART)
        return next((part for part in range(int(max(0, begin) // self.PART), last + 1) if part not in self.parts), None)

    def listen(self, book, part, tools):
        """Takes a moment. add() has to get what this gives."""
        start, end = part * self.PART - self.MORE, (part + 1) * self.PART + self.MORE
        if self.duration:       # at the end of the book there may be only silence, which needs speech to compare with
            end = min(end, self.duration)
            start = min(start, end - self.PART)
        start = max(0, start)
        return in_levels(loudness(sound(book, start, end, tools)), start)

    def add(self, part, found):
        begin, end = part * self.PART, (part + 1) * self.PART
        self.parts[part] = [Pause(max(pause.start, begin), min(pause.end, end))
                            for pause in found if pause.end > begin and pause.start < end]

    def spans(self):
        """The stretches that are known."""
        if self.found is not None:
            return [(0, self.duration)]
        spans = []
        for part in sorted(self.parts):
            begin, end = part * self.PART, (part + 1) * self.PART
            if self.duration:
                end = min(end, self.duration)
            if spans and spans[-1][1] == begin:
                spans[-1] = spans[-1][0], end
            else:
                spans.append((begin, end))
        return spans

    def pauses(self):
        if self.found is not None:
            return self.found
        if self.whole[0] == len(self.parts):
            return self.whole[1]
        whole = []
        for part in sorted(self.parts):
            for pause in self.parts[part]:
                if whole and pause.start - whole[-1].end < 2 * SECONDS:     # goes on over the edge
                    pause = Pause(whole.pop().start, pause.end)
                whole.append(pause)
        self.whole = len(self.parts), [pause for pause in whole if pause.length >= SHORTEST]
        return self.whole[1]
