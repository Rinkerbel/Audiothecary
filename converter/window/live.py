"""What the window for listening shows while it works: the text that the model hears, and numbers about it."""

import time

from PySide6.QtCore import QDateTime, QLocale, QTimer
from PySide6.QtGui import QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QPlainTextEdit, QVBoxLayout, QWidget

from converter.audio import durations
from converter.audio.listening import SoFar
from converter.window.look import faint, working
from converter.window.progress import Countdown, counted
from converter.window.table import clock
from converter.window.tiles import Fact, Tiles

CALM = 2            # seconds between two guesses of the time that is left. In between, it is counted down
OFTEN = 200         # milliseconds between two looks at the numbers, so that a quick model does not keep the window busy
MOST = 1000         # lines


def _times(sound, seconds):
    """How many times as quick as listening oneself, or an empty text as long as that says nothing."""
    if seconds < 1 or not sound:
        return ""
    quick = sound / seconds
    return f"{quick:.0f}" if quick >= 10 else f"{quick:.1f}"


class Live(QWidget):
    """begin(), then begins_chapter() and said() for every piece and read() while the pauses are looked for. All numbers are measured."""

    def __init__(self):
        super().__init__()
        self.tiles, self.text = Tiles(), QPlainTextEdit(readOnly=True, maximumBlockCount=MOST)
        self.text.setAccessibleName("What the model hears")
        self.text.setPlaceholderText("What the model hears appears here.")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tiles)
        layout.addWidget(self.text, 1)
        self.timer = QTimer(self, interval=OFTEN)
        self.timer.timeout.connect(self._show)
        self.begin()

    def begin(self, words=(), names=(), language="", forecast=None):
        """forecast is a speed.Forecast, if anybody knows how long it takes."""
        self.forecast, self.left, self.looked = forecast, Countdown(), None
        self.so_far_of = lambda: SoFar(words, names, language)
        self.book, self.so_far, self.waiting = None, self.so_far_of(), []
        self.heard_in, self.uncounted = None, False
        self.places = self.spoken = self.chapters = 0
        self.sound = self.busy = 0          # seconds of what was heard, and how long that took
        self.sound_read, self.reading = 0, 0
        self.last = time.monotonic()
        self.text.clear()
        self._show()
        self.timer.start()

    def end(self):
        self._show()
        self.timer.stop()

    def new_step(self):
        """What it does from here on takes its own time."""
        self.last = time.monotonic()

    def read(self, sound, seconds):
        """Seconds of the book of which the pauses are known, and how long that took."""
        self.sound_read, self.reading = sound, seconds

    def begins_chapter(self, book, mark, text):
        """Whether a piece begins like a chapter. For the thread that listens, because comparing it with a list of names takes
        too long for the window."""
        if book != self.heard_in:
            if self.heard_in is not None:       # every book has its own chapters
                self.so_far = self.so_far_of()
            self.heard_in = book
        return self.so_far.add(mark, text)

    def said(self, book, name, mark, text, length, is_chapter, before=False):
        """before is for a piece that was heard in an earlier search. It has chapters, but says nothing about the speed."""
        self.uncounted = True
        if before:
            return
        now = time.monotonic()
        self.busy, self.last = self.busy + now - self.last, now
        self.sound += length
        self.places += 1
        self.spoken += len(text.split())
        if book != self.book:
            self.book = book
            if name:
                self.waiting.append((name, "", True))
        self.waiting.append((clock(mark), " ".join(text.split()), is_chapter))

    def facts(self):
        reads = self.sound_read and not self.places
        sound, seconds = (self.sound_read, self.reading) if reads else (self.sound, self.busy)
        quick = _times(sound, seconds)
        return [
            self._time_fact(),
            Fact("start", "Speed", f"{quick} times" if quick else "Measuring…", "as quick as playing it" if quick else ""),
            Fact("waiting", "Sound", durations.length(sound, 60), "read to find the pauses" if reads else
                 f"in {self.places} place{'' if self.places == 1 else 's'}, {self.spoken:,} "
                 f"word{'' if self.spoken == 1 else 's'}"),
            Fact("search", "Chapters", str(self.chapters), "so far")]

    def _time_fact(self):
        """For everything, and not only for this step."""
        now = time.monotonic()
        if self.forecast and (self.looked is None or now - self.looked >= CALM):
            self.left.tell(self.forecast.left(), now)
            self.looked = now
            self.ends = QDateTime.currentDateTime().addSecs(round(self.left.left(now)))
        if self.looked is None:
            return Fact("waiting", "Time left", "Not known")
        books = self.forecast.books
        return Fact("waiting", "Time left", counted(self.left.left(now)), f"for {books} books" if books > 1 else "",
                    f"Done around {QLocale().toString(self.ends.time(), QLocale.ShortFormat)}",
                    tip="It gets more exact with every round. If chapters are missing, the search for them takes longer.")

    def _show(self):
        if self.waiting:
            self._write()
        if self.uncounted:
            self.uncounted = False
            self.chapters = self.so_far.count()
        self.tiles.show_facts(self.facts())

    def _write(self):
        """At the end, and it only scrolls along if the end was in view."""
        bar = self.text.verticalScrollBar()
        follows, place = bar.value() >= bar.maximum() - 2, bar.value()
        cursor = QTextCursor(self.text.document())
        cursor.movePosition(QTextCursor.End)
        grey, usual, chapter = QTextCharFormat(), QTextCharFormat(), QTextCharFormat()
        grey.setForeground(faint(self.palette(), 0.6))
        chapter.setForeground(working(self.palette()))
        chapter.setFontWeight(700)
        cursor.beginEditBlock()
        for time_, text, is_chapter in self.waiting:
            if not self.text.document().isEmpty():
                cursor.insertBlock()
            if text or not is_chapter:
                cursor.insertText(f"{time_}  ", grey)
                cursor.insertText(text or "(nothing)", chapter if is_chapter else usual if text else grey)
            else:
                cursor.insertText(time_, chapter)       # the name of a book
        cursor.endEditBlock()
        self.waiting = []
        bar.setValue(bar.maximum() if follows else place)
