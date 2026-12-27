"""The list of places that may be chapters, for a book whose reader says no numbers."""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QPushButton, QSlider, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from converter.audio import pauses, speech
from converter.audio.engine import chapter_problem
from converter.audio.listening import OPENING, Words, places_between, usual_weight
from converter.audio.player import Player
from converter.books import settings
from converter.window.chapter_player import BookBar
from converter.window.look import accent, faint
from converter.window.table import clock
from converter.window.widgets import CutTips, Ticks, WholeRows, line_up, quiet, wrap
from converter.window.work import Work

MOST = 60               # places that it listens to at a time

TICK, START, PAUSE, HEARD, NAME = range(5)
LISTEN = 20             # seconds that are played
UNSURE = "The reader says no numbers. This title is only the first words that were heard, so look if it is right."
NO_NUMBER = "The reader says no numbers, so only the pause before it says that a chapter begins here."


class Strip(BookBar):
    """The whole book with the chapters that are ticked. It only shows them."""

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAccessibleName("The chapters in the book")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        for row, (left, right) in enumerate(self.parts()):
            painter.setBrush(accent() if row == self.row else faint(self.palette(), 0.34))
            painter.drawRoundedRect(left, self.height() / 2 - 4, right - left, 8, 2.5, 2.5)


class LikelyList(QWidget):
    """The places of a Result, of which the likely ones are ticked. chapters() and doubtful() have what the user made of it.
    With whole False they are only of a part of the book, and then nothing is ticked at first."""

    changed = Signal()

    def __init__(self, book, places, tools, parent=None, whole=True):
        super().__init__(parent)
        self.whole = whole
        self.book, self.places, self.tools = book, places, tools
        self.names = [place.name for place in places]
        self.own = {}               # {row: whether the user ticked it}. The slider leaves these alone
        self.renamed = set()        # rows whose name the user typed
        self.weights = sorted({place.weight for place in places if place.weight})
        self.player, self.work, self.playing = Player(), Work(self), None
        self.watch = QTimer(self, interval=100, timeout=self._watch)
        self.about = QLabel(wordWrap=True)
        self.slider = QSlider(Qt.Horizontal, minimum=0, maximum=max(1, len(self.weights)))
        self.slider.setAccessibleName("How many places are chapters")
        self.slider.setToolTip(wrap("The longer the pause before a place, the sooner it is ticked. Those that you ticked or "
                                    "unticked yourself stay as they are."))
        least = usual_weight(places, book.duration)
        # To the right are more places, so the shortest pause that counts goes down.
        self.slider.setValue(sum(weight >= least for weight in self.weights) if whole else 0)
        self.choice = QWidget()
        choice = QHBoxLayout(self.choice)
        choice.setContentsMargins(0, 0, 0, 0)
        choice.addWidget(QLabel("Fewer"))
        choice.addWidget(self.slider, 1)
        choice.addWidget(QLabel("More"))
        self.only = QCheckBox("Only the ticked ones")
        self.only.toggled.connect(self._filter)
        choice.addSpacing(12)
        choice.addWidget(self.only)
        self.strip = Strip()
        self.table = QTableWidget(len(places), 5)
        self.table.setHorizontalHeaderLabels(["", "Start", "Pause", "What was heard", "Title"])
        line_up(self.table, START, PAUSE)
        for column, width in ((TICK, 34), (START, 80), (PAUSE, 65), (NAME, 220)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(HEARD, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setItemDelegate(WholeRows(self.table))
        self.table.setItemDelegateForColumn(TICK, Ticks(self.table))
        self.table.setMinimumHeight(220)
        CutTips(self.table)
        self._fill()
        self.table.itemChanged.connect(self._changed)
        self.table.itemSelectionChanged.connect(self._show_strip)
        self.slider.valueChanged.connect(self._slide)
        self.play = QPushButton("Play")
        self.play.setAutoDefault(False)
        self.play.clicked.connect(self._play)
        self.note = QLabel(wordWrap=True)
        self.bottom = QHBoxLayout()
        self.bottom.addWidget(self.play)
        self.bottom.addWidget(self.note, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for part in (self.about, self.choice, self.strip):
            layout.addWidget(part)
        for part in (self.choice, self.strip):
            part.setVisible(whole)
        layout.addWidget(self.table, 1)
        layout.addLayout(self.bottom)
        self._slide()

    def _fill(self):
        for row, place in enumerate(self.places):
            tick = QTableWidgetItem()
            tick.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            tick.setCheckState(Qt.Unchecked)
            self.table.setItem(row, TICK, tick)
            texts = ((START, clock(place.start)), (PAUSE, f"{place.pause:.1f} s" if place.pause else ""),
                     (HEARD, place.text or "(nothing)"), (NAME, ""))
            for column, text in texts:
                item = QTableWidgetItem(text)
                if column == NAME:
                    self.table.setItem(row, column, item)
                    self._show_name(row)
                    continue
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                item.setToolTip(wrap(text))
                if column in (START, PAUSE):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(row, column, item)

    def _show_name(self, row):
        item, sure = self.table.item(row, NAME), row in self.renamed or self.places[row].sure or self.places[row].credits
        item.setText(self.names[row])
        item.setForeground(self.palette().text() if sure else self.palette().placeholderText())
        item.setToolTip(wrap("Double-click to change it." if sure else UNSURE))

    # ---- which ones

    def _likely(self, row):
        count = self.slider.value()
        least = self.weights[-count] if count and self.weights else float("inf")
        place = self.places[row]
        # There is no pause before the start of the book, so only a title tells that it is a chapter.
        return place.weight >= least or self.whole and not place.start and place.sure and not place.credits

    def _slide(self):
        self.table.blockSignals(True)
        for row in range(len(self.places)):
            ticked = self.own.get(row, self._likely(row))
            self.table.item(row, TICK).setCheckState(Qt.Checked if ticked else Qt.Unchecked)
        self.table.blockSignals(False)
        self._filter()
        self._count()

    def _changed(self, item):
        row = item.row()
        if item.column() == TICK:
            self.own[row] = item.checkState() == Qt.Checked
        elif (name := " ".join(item.text().split())) != self.names[row]:
            self.names[row] = name
            self.renamed.add(row)
        self.table.blockSignals(True)
        self._show_name(row)
        self.table.blockSignals(False)
        self._count()

    def rows(self):
        return [row for row in range(len(self.places)) if self.table.item(row, TICK).checkState() == Qt.Checked]

    def chapters(self):
        """Those that are ticked. What comes before the first one is the opening."""
        found = [(self.places[row].start, self.names[row]) for row in self.rows()]
        if found and found[0][0] <= OPENING:
            return [(0, found[0][1]), *found[1:]]
        return [(0, "Opening"), *found] if found else []

    def chosen(self):
        """(start, name) of only those that are ticked."""
        return [(self.places[row].start, self.names[row]) for row in self.rows()]

    def doubtful(self):
        return {self.places[row].start if self.places[row].start > OPENING else 0:
                NO_NUMBER if self.places[row].sure or row in self.renamed else UNSURE for row in self.rows()
                if row not in self.own or not (self.places[row].sure or row in self.renamed)}

    @property
    def problem(self):
        chapters = self.chapters()
        return "Tick at least two places." if len(chapters) < 2 else chapter_problem(chapters, self.book.duration)

    def _filter(self):
        """One that was just unticked stays until the next time, so that it does not vanish under the mouse."""
        ticked = set(self.rows())
        for row in range(len(self.places)):
            self.table.setRowHidden(row, self.only.isChecked() and row not in ticked)

    def _count(self):
        ticked = len(self.rows())
        if self.whole:
            self.about.setText(f"The reader says no numbers. {ticked} of {len(self.places)} places with a long pause before them "
                               f"{'is' if ticked == 1 else 'are'} ticked as chapters. Titles in grey are only the first words, so "
                               "look at those. Double-click a title to change it.")
        self._show_strip()
        self.changed.emit()

    def _show_strip(self):
        chapters, row = self.chapters() or [(0, "")], self._row()
        start = self.places[row].start if row is not None and row in self.rows() else None
        at = next((n for n, chapter in enumerate(chapters) if chapter[0] == start), -1)
        self.strip.show_place(chapters, at, self.book.duration, 0)
        if hasattr(self, "play"):
            self.play.setEnabled(row is not None or self.playing is not None)

    # ---- playing

    def _row(self):
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else None

    def _play(self):
        again, row = self.playing is not None, self._row()
        self.stop()
        if again or row is None:
            return
        start = self.places[row].start
        end = min(start + LISTEN, self.book.duration or start + LISTEN)

        def then(content, problem):
            if not problem:
                try:
                    self.player.play(content, end - start)
                    self.watch.start()
                    return
                except OSError as error:
                    problem = error
            self.stop()
            self.note.setText(f"The sound could not be played. {problem}")
        self.playing = row
        self.play.setText("Stop")
        self.work.start(lambda stopped, _: pauses.clip(self.book, start, end, self.tools.until(stopped)), then)

    def _watch(self):
        if not self.player.playing():
            self.stop()

    def stop(self):
        self.work.stop()
        self.watch.stop()
        self.player.stop()
        self.playing = None
        self.note.setText("")
        self.play.setText("Play")
        self._show_strip()


class LikelyDialog(QDialog):
    """The list in a window of its own, for one of several books."""

    def __init__(self, book, places, tools, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Chapters of {book.title or book.path.name}")
        self.list = LikelyList(book, places, tools, self)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.use = box.addButton("Use these chapters", QDialogButtonBox.AcceptRole)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        quiet(box)
        layout = QVBoxLayout(self)
        layout.addWidget(self.list, 1)
        layout.addWidget(box)
        self.list.changed.connect(self._refresh)
        self.resize(860, 640)
        settings.keep_size(self, "likely_chapters")
        self._refresh()

    def _refresh(self):
        self.use.setEnabled(not self.list.problem)
        self.use.setToolTip(wrap(self.list.problem or ""))

    def done(self, result):
        self.list.stop()
        super().done(result)


class MissingDialog(QDialog):
    """Looks for a chapter that is missing between two others, in what was heard there already. engine is (what can listen, its
    name) or None. known(start, end) is as for places_between(). hear_more(memory) gets what was heard here, as
    {name: {Spot: text}}. After exec(), chosen() has the new chapters."""

    def __init__(self, book, chapter, end, found, known, engine, tools, hear_more, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Look for a missing chapter")
        self.book, self.begin, self.end, self.pauses, self.known = book, chapter[0], end, found, known
        self.engine, self.tools, self.hear_more = engine, tools, hear_more
        self.work, self.list, self.ticked = Work(self), None, {}
        self.words = Words(language=engine[0].language if engine else "")
        self.about, self.note = QLabel(wordWrap=True), QLabel(wordWrap=True)
        name = chapter[1] or "this chapter"
        self.about.setText(f"These are the places with a pause between {clock(self.begin)} and {clock(end)}, in “{name}”. Tick "
                           "where a new chapter begins. Double-click its title to change it.")
        self.more = QPushButton()
        self.more.clicked.connect(self.listen)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.use = box.addButton("Add", QDialogButtonBox.AcceptRole)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        self.room = QVBoxLayout()
        layout = QVBoxLayout(self)
        layout.addWidget(self.about)
        layout.addLayout(self.room, 1)
        layout.addWidget(self.note)
        layout.addWidget(box)
        quiet(self)
        self.more.setAutoDefault(False)
        self.resize(820, 520)
        settings.keep_size(self, "missing_chapter")
        self.show_places()

    def show_places(self):
        """With the ticks and names that the user gave already."""
        before = {start: name for start, name in self.chosen()}
        if self.list:
            self.list.stop()
            self.list.bottom.removeWidget(self.more)
            self.more.setParent(self)       # it stays, and the list goes
            self.room.removeWidget(self.list)
            self.list.hide()
            self.list.deleteLater()
        places, self.unheard = places_between(self.pauses, self.begin, self.end, self.known, self.words, self.book.duration)
        self.list = LikelyList(self.book, places, self.tools, self, whole=False)
        self.list.about.hide()
        for row, place in enumerate(places):
            if place.start in before:
                self.list.table.item(row, NAME).setText(before[place.start])
                self.list.table.item(row, TICK).setCheckState(Qt.Checked)
        self.list.bottom.insertWidget(1, self.more)
        self.more.show()
        self.room.addWidget(self.list)
        if places:
            best = max(range(len(places)), key=lambda row: (bool(self.words.heading(places[row].text)), places[row].sure, places[row].pause))
            self.list.table.selectRow(best)
            self.list.table.scrollToItem(self.list.table.item(best, NAME), QAbstractItemView.PositionAtCenter)
        self.list.changed.connect(self._refresh)
        self._refresh()

    def chosen(self):
        return self.list.chosen() if self.list else []

    def _refresh(self):
        count, busy = len(self.chosen()), self.work.busy
        self.use.setText("Add" if not count else f"Add {count} chapter{'' if count == 1 else 's'}")
        self.use.setEnabled(bool(count) and not busy)
        some = min(MOST, len(self.unheard))
        self.more.setText("Stop" if busy else f"Listen in {some} more place{'' if some == 1 else 's'}")
        self.more.setEnabled(busy or bool(some and self.engine))
        self.more.setToolTip("" if self.engine or not some else wrap("There is no speech model yet. Find by listening… has them."))
        if not busy:
            self.note.setText("" if self.unheard else "It listened after every pause here.")

    def listen(self):
        """Also after the shorter pauses, the longest first."""
        if self.work.busy:
            self.work.stop()
            self._refresh()
            return
        engine, name = self.engine
        spots, memory = sorted(self.unheard[:MOST], key=lambda spot: spot.listen), {}

        def then(_, problem):
            self.hear_more(memory)
            self.show_places()
            if problem:
                self.note.setText(f"It could not listen. {problem}")
        self.work.start(lambda stopped, _: speech.Remembering(engine, memory).hear(self.book, spots, self.tools.until(stopped)), then)
        self._refresh()
        self.note.setText(f"Listening with {name}…")

    def done(self, result):
        self.work.stop()
        self.list.stop()
        super().done(result)
