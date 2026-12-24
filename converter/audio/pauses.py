"""Finds the pauses in the sound of a book, and gives short clips of it. No window code in here."""

import io
import wave
from array import array
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from converter.audio.engine import IN_BACKGROUND, ConversionError, _execute, _last_lines, processors

# Speech is still clear in this, and it is quick to go through. The hiss of old tapes is mostly gone.
RATE, STEP = 2000, 40       # samples a second, and samples that are looked at together
SECONDS = STEP / RATE
PIECE = 600                 # seconds that one ffmpeg reads
SHORTEST = 0.4              # seconds. Shorter ones are between words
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
            command = [tools.ffmpeg, "-nostdin", "-v", "error"]
            if first:
                command += ["-ss", f"{first + file.offset:.6f}"]
            last = min(last, file.duration) if file.duration else last
            command += ["-i", str(file.path), "-map", "0:a:0", "-t", f"{last - first:.6f}",
                        "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"]
            code, output, messages = _execute(command, tools, f"Listening to {file.path}",
                                              options=IN_BACKGROUND)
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
    return [sum(map(abs, samples[i:i + STEP])) / STEP for i in range(0, len(samples) - STEP + 1, STEP)]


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
                    found.append(Pause(begin + since * SECONDS, begin + end * SECONDS))
                since, loud = None, 0
    return found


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
        levels = loudness(sound(book, start, start + PIECE, tools))
        done.append(start)
        progress(len(done) / len(starts))
        return start, levels

    with ThreadPoolExecutor(max(1, processors() // 2)) as pool:
        parts = list(pool.map(piece, starts))
    found = []
    for start, levels in parts:         # each by itself, because a tape can become louder
        for pause in in_levels(levels, start):
            if found and pause.start - found[-1].end < 2 * SECONDS:     # goes on over the edge
                pause = Pause(found.pop().start, pause.end)
            found.append(pause)
    return found
