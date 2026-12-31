"""What the window for listening shows while it works: where the model is in the book, the text that it hears, the chapters in
it, and numbers about it."""

import time
from dataclasses import replace
from statistics import median

from PySide6.QtCore import QDateTime, QLocale, QSize, Qt, QTimer
from PySide6.QtGui import QFontMetrics, QIcon, QPalette, QPixmap, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QLabel, QPlainTextEdit, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from converter.audio import durations, room
from converter.audio.chapter_compare import with_own_number
from converter.audio.chapter_names import heard_title
from converter.audio.listening import CLIP, CheckedSoFar, SoFar
from converter.window.look import faint, icon, tone, working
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


def _between(known):
    """The (from, to) between two that were heard, with others in between that were not."""
    found, before, lost = [], 0, False
    for one in known:
        if one.heard:
            found += [(before, one.start)] if lost else []
            before, lost = one.start, False
        else:
            lost = lost or one.said
    return found


def _not_heard(which):
    """The row for chapters that are missing, which are numbers. The titles of a list have rows of their own."""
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
        self.list, self.about_list = QTableWidget(0, 2), QLabel()
        self.list.horizontalHeader().hide()
        self.list.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.list.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.list.verticalHeader().hide()
        self.list.verticalHeader().setMinimumSectionSize(1)
        self.list.verticalHeader().setDefaultSectionSize(self.list.fontMetrics().height() + 5)
        self.list.setShowGrid(False)
        self.list.setWordWrap(False)
        self.list.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.list.setSelectionMode(QAbstractItemView.NoSelection)
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.setIconSize(QSize(14, 14))
        self.list.setItemDelegate(WholeRows(self.list))
        CutTips(self.list)
        self.both = QSplitter(Qt.Horizontal, childrenCollapsible=False)
        for label, part, share in ((QLabel("What the model hears"), self.text, 3), (self.about_list, self.list, 2)):
            side = QWidget()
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
        blank = QPixmap(self.list.iconSize())       # keeps the times below each other
        blank.fill(Qt.transparent)
        self.no_icon = QIcon(blank)
        self.timer = QTimer(self, interval=OFTEN)
        self.timer.timeout.connect(self._show)
        self.begin()
        self.end()

    def begin(self, words=(), names=(), language="", forecast=None, lengths=(), card=None, cost=None, openings=(), checked=None,
              only_names=False):
        """forecast is a speed.Forecast, if anybody knows how long it takes. lengths are the seconds of every book. If the work is
        not done on this computer, cost(places) gives the dollars for it, or None if that is not known. names are the titles that
        it looks for, with their openings. checked has the chapters of each book, as {book: chapters}, of which it checks the
        starts, or with only_names writes down the titles."""
        self.forecast, self.left, self.looked = forecast, Countdown(), None
        self.lengths, self.cost, self.checked, self.only_names = list(lengths), cost, checked or {}, only_names
        self.so_far_of = lambda book: (
            CheckedSoFar(self.checked[book], self._length(book), words, language, only_names) if self.checked.get(book) else
            SoFar(words, names, language, openings))
        self.english = language in ("", "en")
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
            self.book, self.chapters, self.missing, self.known = book, [], [], None
            self.bar.begin(self._length(book))
            self._list()
            self._find()            # what is known before anything was heard

    def _length(self, book):
        return self.lengths[book] if book < len(self.lengths) else 0

    def _so_far(self, book):
        """Also for the thread that listens. If both make it at the same moment, one of them wins."""
        return self.so_far.get(book) or self.so_far.setdefault(book, self.so_far_of(book))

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

    def begins_chapter(self, book, mark, text, length=0):
        """Whether a piece begins like a chapter. text has the silences in it, if they are known. length is that of a searched()
        piece. For the thread that listens, because comparing it with a list of names takes too long for the window."""
        return self._so_far(book).add(mark, text, length)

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
            turns = self.forecast.turns         # first, so that a new number never comes with a guess from before it
            self.left.tell(self.forecast.left(), now, turns)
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

    def _known_fact(self):
        said = [one for one in self.known if one.said]
        heard = sum(bool(one.heard) for one in said)
        about = [f"{number:,} {what}" for number, what in (
            (sum(one.moved for one in said), "moved"), (sum(one.renamed for one in said), "renamed"),
            (sum(one.heard is False for one in said), "without a title" if self.only_names else "not at their time")) if number]
        return Fact("search", "Chapters", f"{heard:,}", f"of {len(said):,} heard", ", ".join(about) or self._usual_length() or "All are listed below",
                    ((FULL, 0, heard / len(said) if said else 0),))

    def _usual_length(self):
        lengths = [two - one for one, two in self.bar.sure]
        return f"Mostly about {durations.length(median(lengths), 60)} long" if len(lengths) > 1 else ""

    def _chapters_fact(self):
        if self.known:
            return self._known_fact()
        missing = sum(len(which) for *_, which in self.missing)
        return Fact("search", "Chapters", str(len(self.chapters)), "so far",
                    f"{missing:,} not heard yet" if missing else
                    self._usual_length() or "None is missing so far"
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
        so_far = self._so_far(self.book)
        chapters, missing = so_far.found()
        if known := so_far.known():
            known = [replace(one, name=with_own_number(one.was[1], heard_title(one.name) if self.english else one.name))
                     if one.renamed else one for one in known]
            chapters, missing = [(one.start, one.name) for one in known if one.heard], []
        elif self.english:
            chapters = [(start, heard_title(name)) for start, name in chapters]
        if (chapters, missing, known) != (self.chapters, self.missing, self.known):
            new = _newer([start for start, _ in chapters], [start for start, _ in self.chapters])
            self.chapters, self.missing, self.known = chapters, missing, known
            if len(new) > AT_ONCE:      # those of an earlier search that it goes on with
                new = set()
            self.bar.show_chapters(chapters, _between(known) if known else missing, new,
                                   [(one.start, one.name) for one in known or () if not one.heard and one.start is not None])
            self._list(new)

    def _list(self, new=()):
        """The new ones stand out until the next."""
        title = ("Chapters found" if not self.known else "Titles to find" if not self.checked.get(self.book) else
                 "Titles of the chapters" if self.only_names else "Chapters to check")
        self.about_list.setText(title)
        self.list.setAccessibleName(title)
        # As wide as the last time will be, so that the titles do not move when the first one gets a time, or a bold one.
        bold = self.list.font()
        bold.setBold(True)
        sign = self.list.iconSize().width() + 6 if self.checked.get(self.book) else 0
        self.list.setColumnWidth(0, QFontMetrics(bold).horizontalAdvance(clock(max(self._length(self.book), 1)).replace("1", "0")) + sign + 12)
        self._list_known(new) if self.known else self._list_found(new)

    def _list_found(self, new):
        """The chapters in the order of the book, with a row wherever one is missing."""
        rows = sorted([*((start, 1, name) for start, name in self.chapters),
                       *((end, 0, _not_heard(which)) for _, end, which in self.missing)])
        self.list.setRowCount(len(rows))
        for row, (start, there, text) in enumerate(rows):
            self._fill(row, clock(start) if there else "", text, there, there and start in new)
        self._scroll_to([row for row, (start, there, _) in enumerate(rows) if there and start in new])

    def _list_known(self, new):
        """All of them from the start, in their order. Those of a list get a time once they are heard. Those of a book have one, so
        they get a sign."""
        self.list.setRowCount(len(self.known))
        for row, one in enumerate(self.known):
            self._fill(row, "–" if one.start is None else clock(one.start), one.name, one.heard, one.heard and one.start in new)
            time_, name = self.list.item(row, 0), self.list.item(row, 1)
            if not one.said:
                for item in (time_, name):
                    item.setToolTip(wrap("Readers do not announce this, so nobody listens for it."))
            if one.was:
                time_.setIcon(self._list_icon(one.heard))
                if one.heard is False:
                    time_.setToolTip("No title was heard here" if self.only_names else "This title was not heard here yet")
            for item, changed, before in ((time_, one.moved, one.was and clock(one.was[0])), (name, one.renamed, one.was and one.was[1])):
                if changed:
                    self._make_bold(item)
                    item.setToolTip(wrap(f"Was {before or 'empty'}"))
        self._scroll_to([row for row, one in enumerate(self.known) if one.heard and one.start in new])

    def _list_icon(self, heard):
        return (self.no_icon if heard is None else icon("good", tone(self.palette(), "good")) if heard else
                icon("attention", tone(self.palette(), "odd")))

    def _make_bold(self, item):
        font = self.list.font()
        font.setBold(True)
        item.setFont(font)

    def _fill(self, row, time_, name, there, is_new):
        for column, shown in enumerate((time_, " ".join(name.split()))):
            item = QTableWidgetItem(shown)
            item.setToolTip(wrap(shown))
            if is_new:
                item.setForeground(working(self.palette()))
                self._make_bold(item)
            elif not there or not column:
                item.setForeground(faint(self.palette(), 0.6))
            self.list.setItem(row, column, item)

    def _scroll_to(self, rows):
        if rows and not self.list.underMouse():
            self.list.scrollToItem(self.list.item(max(rows), 1))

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
