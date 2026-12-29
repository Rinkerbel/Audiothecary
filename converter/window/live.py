"""What the window for listening shows while it works: where the model is in the book, the text that it hears, the chapters in
it, and numbers about it."""

import time
from statistics import median

from PySide6.QtCore import QDateTime, QLocale, Qt, QTimer
from PySide6.QtGui import QPalette, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QLabel, QPlainTextEdit, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from converter.audio import counts, durations, room
from converter.audio.chapter_names import heard_title
from converter.audio.listening import CLIP, SoFar
from converter.window.look import faint, working
from converter.window.progress import Countdown, counted
from converter.window.scan_bar import ScanBar
from converter.window.table import clock
from converter.window.tiles import FULL, Fact, Tiles
from converter.window.widgets import CutTips, WholeRows, wrap
from converter.window.work import Work

CALM = 2            # seconds between two guesses of the time that is left. In between, it is counted down
OFTEN = 200         # milliseconds between two looks at the numbers, so that a quick model does not keep the window busy
MOST = 1000         # lines
SAME = 5            # seconds. A chapter that moves less, because it was heard again, is not a new one
AT_ONCE = 8         # new chapters that can stand out together. With more, nothing does


def _times(sound, seconds):
    """How many times as quick as listening oneself, or an empty text as long as that says nothing."""
    if seconds < 1 or not sound:
        return ""
    quick = sound / seconds
    return f"{quick:,.0f}" if quick >= 10 else f"{quick:.1f}"


def _newer(starts, before):
    """Those of these starts of chapters that were not known before."""
    return {start for start in starts if not any(abs(start - old) < SAME for old in before)}


def _count(number, one):
    return f"{number:,} {one}{'' if number == 1 else 's'}"


def _not_heard(which):
    """The row for chapters that are missing. These are numbers, or titles if there is a list of them."""
    if not all(name.isdecimal() for name in which):
        return f"{which[0]}: not heard yet" if len(which) == 1 else f"{counts.chapters(len(which))} not heard yet"
    return (f"Chapter {which[0]} not heard yet" if len(which) == 1 else
            f"Chapters {which[0]} {'and' if len(which) == 2 else 'to'} {which[-1]} not heard yet")


class Gauge:
    """How busy the part of the computer is that does the work."""

    def __init__(self, owner):
        self.asking = Work(owner)
        self.begin(None)

    def begin(self, card):
        self.card, self.before, self.looked = card, room.processor_time(), time.monotonic()
        self.share, self.use, self.memory = None, None, room.memory()
        self.silent = not (card and "nvidia" in card.name.lower())      # whether the card does not tell

    def look(self):
        now = time.monotonic()
        if now - self.looked < CALM:
            return
        self.looked = now
        times = room.processor_time()
        if times and self.before and times[1] > self.before[1]:
            self.share = min(1, max(0, (times[0] - self.before[0]) / (times[1] - self.before[1])))
        self.before, self.memory = times, room.memory()
        if not self.silent and not self.asking.busy:
            name = self.card.name

            def then(use, _):
                self.use, self.silent = use, use is None
            self.asking.start(lambda *_: room.card_use(name), then)

    def fact(self, card=True):
        """Without card, it is always the processor."""
        name, share, memory = (("Graphics card", self.use.share, self.use.memory) if self.use and card else
                               ("Processor", self.share, self.memory))
        return Fact("memory", name, "Measuring…" if share is None else f"{share:.0%}", "" if share is None else "busy",
                    f"Memory: {room.text(memory.total - memory.free)} of {room.text(memory.total)}" if memory else "",
                    ((FULL, 0, share or 0),), "With everything that runs on this computer")


class Live(QWidget):
    """begin(), then plan() for the places where it will listen, and begins_chapter() and said() for every piece. sweep() is
    while the pauses are looked for. All numbers are measured."""

    def __init__(self):
        super().__init__()
        self.tiles, self.bar, self.gauge = Tiles(3, steady=True), ScanBar(), Gauge(self)
        self.text = QPlainTextEdit(readOnly=True, maximumBlockCount=MOST)
        self.text.setAccessibleName("What the model hears")
        self.text.setPlaceholderText("What the model hears appears here.")
        self.list = QTableWidget(0, 2)
        self.list.setAccessibleName("Chapters found")
        self.list.horizontalHeader().hide()
        self.list.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.list.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.list.verticalHeader().hide()
        self.list.verticalHeader().setMinimumSectionSize(1)
        self.list.verticalHeader().setDefaultSectionSize(self.list.fontMetrics().height() + 5)
        self.list.setShowGrid(False)
        self.list.setWordWrap(False)
        self.list.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.list.setSelectionMode(QAbstractItemView.NoSelection)
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.setItemDelegate(WholeRows(self.list))
        CutTips(self.list)
        self.both = QSplitter(Qt.Horizontal, childrenCollapsible=False)
        for title, part, share in (("What the model hears", self.text, 3), ("Chapters found", self.list, 2)):
            side, label = QWidget(), QLabel(title)
            label.setForegroundRole(QPalette.PlaceholderText)
            inside = QVBoxLayout(side)
            inside.setContentsMargins(0, 0, 0, 0)
            inside.setSpacing(3)
            inside.addWidget(label)
            inside.addWidget(part, 1)
            self.both.addWidget(side)
            self.both.setStretchFactor(self.both.count() - 1, share)
            part.setMinimumWidth(180)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tiles)
        layout.addWidget(self.bar)
        layout.addWidget(self.both, 1)
        self.timer = QTimer(self, interval=OFTEN)
        self.timer.timeout.connect(self._show)
        self.begin()
        self.end()

    def begin(self, words=(), names=(), language="", forecast=None, lengths=(), card=None, cost=None):
        """forecast is a speed.Forecast, if anybody knows how long it takes. lengths are the seconds of every book. If the work is
        not done on this computer, cost(places) gives the dollars for it, or None if that is not known."""
        self.forecast, self.left, self.looked = forecast, Countdown(), None
        self.so_far_of = lambda: SoFar(words, names, language)
        self.english = language in ("", "en")
        self.lengths, self.cost = list(lengths), cost
        self.so_far, self.waiting = {}, []          # what was heard, for every book
        self.book, self.told = -1, None             # told is the last book whose name is in the text
        self.uncounted, self.before = False, 0      # before is how many places were heard in an earlier search
        self.places = self.spoken = 0
        self.sound = self.busy = 0          # seconds of what was heard, and how long that took
        self.listens = False                # until then, there is nothing to say about the model
        self.last = time.monotonic()
        self.gauge.begin(card)
        self.text.clear()
        self._turn_to(0)
        self._show()
        self.timer.start()

    def end(self):
        self._show()
        self.timer.stop()
        self.bar.end()
        self.gauge.asking.stop()

    def _turn_to(self, book):
        """Every book has its own chapters. What still arrives about an earlier one does not bring that back."""
        if book > self.book:
            self.book, self.chapters, self.missing = book, [], []
            self.bar.begin(self._length())
            self._list()

    def _length(self):
        return self.lengths[self.book] if self.book < len(self.lengths) else 0

    def sweep(self, book, share):
        """It goes through the whole book, and this share is done."""
        self._turn_to(book)
        if book == self.book:
            self.bar.sweep(share)

    def plan(self, book, marks):
        """Where it listens next."""
        self.listens = True
        self.last = time.monotonic()        # what it did until now, such as finding the pauses, says nothing about the model
        self._turn_to(book)
        if book == self.book:
            self.bar.plan(marks)

    def begins_chapter(self, book, mark, text):
        """Whether a piece begins like a chapter. text has the silences in it, if they are known. For the thread that listens,
        because comparing it with a list of names takes too long for the window."""
        if book not in self.so_far:
            self.so_far[book] = self.so_far_of()
        return self.so_far[book].add(mark, text)

    def said(self, book, name, mark, text, length, is_chapter, before=False):
        """before is for a piece that was heard in an earlier search. It has chapters, but says nothing about the speed."""
        self.listens = True
        self._turn_to(book)
        if book == self.book:
            self.bar.heard(mark, length, not before)
        self.uncounted = self.uncounted or is_chapter
        if before:
            self.before += 1
            return
        now = time.monotonic()
        self.busy, self.last = self.busy + now - self.last, now
        self.sound += length
        self.places += 1
        self.spoken += len(text.split())
        if book != self.told:
            self.told = book
            if name:
                self.waiting.append((name, "", True))
        self.waiting.append((clock(mark), " ".join(text.split()), is_chapter))

    # ---- the numbers

    def facts(self):
        if not self.listens:        # finding the pauses is work for the processor
            return [self._time_fact(), self.gauge.fact(card=False)]
        quick = _times(self.sound, self.busy)
        return [
            self._time_fact(),
            Fact("start", "Speed", f"{quick} times" if quick else "Measuring…", "", "as quick as playing it" if quick else ""),
            self._chapters_fact(),
            Fact("narrator", "Sound", durations.length(self.sound, 60), "",
                 f"Heard in {_count(self.places, 'place')}" + (f", and {self.before:,} before" if self.before else "")),
            Fact("text", "Words", f"{self.spoken:,}", "",
                 f"About {self.spoken / self.busy:.0f} every second" if self.busy > 1 and self.spoken >= self.busy else "Heard until now"),
            self._cost_fact() if self.cost else self.gauge.fact()]

    def _time_fact(self):
        """For everything, and not only for this step."""
        now = time.monotonic()
        if self.forecast and (self.looked is None or now - self.looked >= CALM):
            self.left.tell(self.forecast.left(), now)
            self.looked = now
            self.ends = QDateTime.currentDateTime().addSecs(round(self.left.left(now)))
        if self.looked is None:
            return Fact("waiting", "Time left", "Not known")
        books, ends = self.forecast.books, QLocale().toString(self.ends.time(), QLocale.ShortFormat)
        return Fact("waiting", "Time left", counted(self.left.left(now)), "",
                    f"{books} books, done around {ends}" if books > 1 else f"Done around {ends}",
                    tip="This is an estimate, not a real countdown. It is based on how quick listening was before and on what is "
                        f"expected of {'these books' if books > 1 else 'this book'}, so it can also go up. It gets more exact while it "
                        "listens. If chapters are missing, the search for them takes longer.")

    def _chapters_fact(self):
        missing = sum(len(which) for *_, which in self.missing)
        lengths = [two - one for one, two in self.bar.sure]
        return Fact("search", "Chapters", str(len(self.chapters)), "so far",
                    f"{missing:,} not heard yet" if missing else
                    f"Mostly about {durations.length(median(lengths), 60)} long" if len(lengths) > 1 else "None is missing so far"
                    if len(self.chapters) > 1 else "They appear below")

    def _cost_fact(self):
        dollars = self.cost(max(self.places, self.sound / CLIP))        # a long piece costs more
        value = "Not known" if dollars is None else "Free" if not dollars and self.cost(1) == 0 else f"${dollars:.3f}"
        return Fact("cost", "Cost", value, "", f"{_count(self.places, 'request')} sent",
                    tip="Going by the price that is known. An account with a free part can pay less.")

    # ---- the text and the list

    def _show(self):
        if self.waiting:
            self._write()
        if self.uncounted:
            self.uncounted = False
            self._find()
        if self.timer.isActive():
            self.gauge.look()
        self.tiles.show_facts(self.facts())

    def _find(self):
        if self.book not in self.so_far:
            return
        chapters, missing = self.so_far[self.book].found()
        if self.english:
            chapters = [(start, heard_title(name)) for start, name in chapters]
        if (chapters, missing) != (self.chapters, self.missing):
            new = _newer([start for start, _ in chapters], [start for start, _ in self.chapters])
            self.chapters, self.missing = chapters, missing
            if len(new) > AT_ONCE:      # those of an earlier search that it goes on with
                new = set()
            self.bar.show_chapters(chapters, missing, new)
            self._list(new)

    def _list(self, new=()):
        """The chapters in the order of the book, with a row wherever one is missing. The new ones stand out until the next."""
        rows = sorted([*((start, 1, name) for start, name in self.chapters),
                       *((end, 0, _not_heard(which)) for _, end, which in self.missing)])
        self.list.setRowCount(len(rows))
        for row, (start, there, text) in enumerate(rows):
            for column, shown in enumerate((clock(start) if there else "", " ".join(text.split()))):
                item = QTableWidgetItem(shown)
                item.setToolTip(wrap(shown))
                if not there:
                    item.setForeground(faint(self.palette(), 0.6))
                elif start in new:
                    item.setForeground(working(self.palette()))
                    font = self.list.font()
                    font.setBold(True)
                    item.setFont(font)
                elif not column:
                    item.setForeground(faint(self.palette(), 0.6))
                self.list.setItem(row, column, item)
        if new and not self.list.underMouse():
            last = max(row for row, (start, there, _) in enumerate(rows) if there and start in new)
            self.list.scrollToItem(self.list.item(last, 1))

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
