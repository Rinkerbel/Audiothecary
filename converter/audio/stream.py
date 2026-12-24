"""The sound of a book from any place on, for a player. No window code in here."""

import subprocess
import threading
from array import array

from converter.audio.engine import NO_WINDOW, _last_lines, jump

AHEAD = 4           # seconds that are read before they are needed
PORTION = 32768     # bytes
SOFTLY = 0.015      # seconds


class Stream:
    """Reads the book in a thread, a little ahead of whoever takes the samples. They have 16 bits.

    ffmpeg jumps to the exact sample, also in a file of 20 hours. The next file of the book follows without a gap.
    """

    def __init__(self, book, start, tools, rate, channels, until=None):
        self.book, self.start, self.tools, self.rate, self.channels = book, max(0, start), tools, rate, channels
        self.until, self.problem = until, ""
        self.second = rate * channels * 2           # bytes
        self.samples, self.ended, self.stopped, self.begun = bytearray(), False, False, False
        self.changed, self.process = threading.Condition(), None
        threading.Thread(target=self._work, daemon=True).start()

    def read(self, most):
        """What is there, up to so many bytes. ended says whether more will follow."""
        with self.changed:
            piece = bytes(self.samples[:most - most % (2 * self.channels)])
            del self.samples[:len(piece)]
            self.changed.notify_all()
            return piece

    def _softly(self, piece):
        """The first moment gets louder from nothing, so that what is left of the word before is hardly heard."""
        samples, count = array("h", piece), round(SOFTLY * self.rate) * self.channels
        for number in range(min(count, len(samples))):
            samples[number] = samples[number] * (number // self.channels) * self.channels // count
        return samples.tobytes()

    @property
    def finished(self):
        with self.changed:
            return self.ended and not self.samples

    def stop(self):
        with self.changed:
            self.stopped = True
            if self.process:
                self.process.kill()
            self.changed.notify_all()

    def _work(self):
        try:
            before = 0
            for file in self.book.files or [self.book]:
                first = max(self.start, before) - before
                last = file.duration or None
                if self.until is not None:
                    last = min(last or self.until - before, self.until - before)
                if (last is None or first < last) and not self.stopped and not self.problem:
                    self._read(file, first, last)
                before += file.duration
        except OSError as error:
            self.problem = str(error)
        with self.changed:
            self.ended = True

    def _read(self, file, first, last):
        before, after = jump(first + file.offset if first else 0)
        command = [self.tools.ffmpeg, "-nostdin", "-v", "error", *before, "-i", str(file.path), "-map", "0:a:0", *after]
        if last is not None:
            command += ["-t", f"{last - first:.6f}"]
        command += ["-ac", str(self.channels), "-ar", str(self.rate), "-f", "s16le", "-"]
        with self.changed:
            if self.stopped:
                return
            # There are hardly any messages, so the pipe for them cannot become full.
            self.process = process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                                      stderr=subprocess.PIPE, **NO_WINDOW)
        with process:
            while piece := process.stdout.read(PORTION):
                if first and not self.begun:
                    piece = self._softly(piece)
                self.begun = True
                with self.changed:
                    self.changed.wait_for(lambda: self.stopped or len(self.samples) < AHEAD * self.second)
                    if self.stopped:
                        break
                    self.samples += piece
            messages = b"" if self.stopped else process.stderr.read()
        with self.changed:
            self.process = None
            if process.returncode and not self.stopped:
                self.problem = _last_lines(messages) or "The sound could not be read."
