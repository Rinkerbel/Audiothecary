"""The window that shows the chapters of a book beside those that were found, before they replace them. Those that were
found can be changed there already."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from converter.audio import pauses
from converter.audio.chapter_compare import Pair, compare, summary
from converter.audio.chapter_import import seconds as read_time
from converter.audio.engine import chapter_problem
from converter.audio.player import Player
from converter.books import settings
from converter.window.table import clock
from converter.window.widgets import CutTips, WholeRows, line_up, wrap
from converter.window.work import Work

OLD_START, OLD_NAME, NEW_START, NEW_NAME, DIFFERENCE = range(5)
LISTEN = 20                 # seconds that are played


def difference(pair, doubt=""):
    """What changes for one chapter, in words."""
    if not pair.old:
        words = ["New."]
    elif not pair.new:
        words = ["Goes away."]
    else:
        by = abs(pair.moved)
        words = [f"{f'{by:.1f} s' if by < 60 else f'{int(by) // 60}:{int(by) % 60:02} min'} "
                 f"{'later' if pair.moved > 0 else 'earlier'}."] if by else []
        words += ["Another name."] if pair.renamed else []
    return " ".join([*words, doubt]).strip()


class CompareDialog(QDialog):
    """exec() is true if the found chapters should be used. answered is false if the window was just closed.
    doubts has start: why, for those that are not sure. chapters(), doubtful() and is_edited have what the user made
    of the new ones."""

    def __init__(self, book, old, new, doubts, tools, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Compare the chapters of {book.title or book.path.name}")
        self.book, self.tools, self.pairs = book, tools, compare(old, new)
        self.found, self.doubts = list(self.pairs), doubts
        self.player, self.work, self.playing = Player(), Work(self), None
        self.table = QTableWidget(len(self.pairs), 5)
        self.table.setHorizontalHeaderLabels(["Starts now", "Name now", "Found at", "Name found", "Difference"])
        line_up(self.table)
        for column, width in ((OLD_START, 85), (OLD_NAME, 190), (NEW_START, 85), (NEW_NAME, 190)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(DIFFERENCE, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setItemDelegate(WholeRows(self.table))
        self.table.itemSelectionChanged.connect(self._refresh)
        CutTips(self.table)
        self.about = QLabel(wordWrap=True)
        for row in range(len(self.pairs)):
            self._show(row)
        self.table.itemChanged.connect(self._typed)
        self.only = QCheckBox("Only the differences")
        self.only.toggled.connect(self._filter)
        self.note = QLabel(wordWrap=True)
        self.note.hide()
        self.play_old = self._button("Play the old start", lambda: self._play(self.play_old))
        self.play_new = self._button("Play the new start", lambda: self._play(self.play_new))
        self.swap = self._button("", self._swap)
        self.keep = self._button("Keep the old ones", lambda: self._answer(False))
        self.use = self._button("Use the new ones", lambda: self._answer(True))
        self.answered = False
        self.watch = QTimer(self, interval=100, timeout=self._watch)
        top, bottom = QHBoxLayout(), QHBoxLayout()
        top.addWidget(self.about, 1)
        top.addWidget(self.only)
        for button in (self.play_old, self.play_new, self.swap):
            bottom.addWidget(button)
        bottom.addStretch()
        for button in (self.keep, self.use):
            bottom.addWidget(button)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.note)
        layout.addLayout(bottom)
        self.resize(820, 560)
        settings.keep_size(self, "compare_chapters")
        self._refresh()

    # ---- the new chapters

    @property
    def is_edited(self):
        return self.pairs != self.found

    def chapters(self):
        return sorted(pair.new for pair in self.pairs if pair.new)

    def doubtful(self):
        """Without those whose start the user changed."""
        return {start: why for start, why in self.doubts.items()
                if any(pair.new and pair.new[0] == start for pair in self.pairs)}

    def _show(self, row):
        pair = self.pairs[row]
        doubt = self.doubts.get(pair.new[0], "") if pair.new else ""
        cells = [text for one in (pair.old, pair.new) for text in ((clock(one[0]), one[1]) if one else ("", ""))]
        self.table.blockSignals(True)
        for column, text in enumerate((*cells, difference(pair, doubt) if pair.old or pair.new else "Left out.")):
            item = QTableWidgetItem(text)
            item.setToolTip(wrap(text))
            if column in (OLD_START, NEW_START):
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            # The first one stays at the start of the book.
            if not (pair.new and (column == NEW_NAME or column == NEW_START and pair.new[0])):
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(row, column, item)
        self.table.blockSignals(False)
        self.about.setText(f"{summary([pair for pair in self.pairs if pair.old or pair.new])} "
                           "Double-click a new name or time to change it.")

    def _change(self, row, new):
        """Put this in place of the new chapter of a row, if the chapters are still good then."""
        before = self.pairs[row]
        self.pairs[row] = Pair(before.old, new)
        problem = chapter_problem(self.chapters(), self.book.duration)
        if problem:
            self.pairs[row] = before
        self._show(row)
        self._refresh()
        self._say(problem)

    def _typed(self, item):
        row, column, text = item.row(), item.column(), " ".join(item.text().split())
        start, name = self.pairs[row].new
        if column == NEW_NAME:
            self._change(row, (start, text))
        elif text == clock(start) or (new := read_time(text)) is not None and new == start:
            self._show(row)
        elif new is None:
            self._show(row)
            self._say(f"“{text}” is not a time. Write it like 1:02:03 or 62:03.5.")
        else:
            self._change(row, (round(new, 3), name))

    def _other(self, row):
        """(text for the button, the new chapter that it makes) for a row, or None if there is no other choice."""
        pair, found = self.pairs[row], self.found[row]
        if pair != found:
            return "Back to the found one", found.new
        if pair.old and pair.old != pair.new:
            return "Keep this old one", pair.old
        return None if pair.old or not pair.new[0] else ("Leave this one out", None)

    def _swap(self):
        if (row := self._row()) is not None and (other := self._other(row)):
            self._change(row, other[1])

    def _say(self, text):
        self.note.setText(text)
        self.note.setVisible(bool(text))

    @staticmethod
    def _button(text, action):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.clicked.connect(lambda: action())
        return button

    def _answer(self, new):
        self.answered = True
        self.done(new)

    def _filter(self, only):
        for row, pair in enumerate(self.pairs):
            self.table.setRowHidden(row, only and pair.is_same and not self.table.item(row, DIFFERENCE).text())

    # ---- playing

    def _row(self):
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else None

    def _chapter(self, button):
        row = self._row()
        pair = self.pairs[row] if row is not None else None
        return pair and (pair.old if button is self.play_old else pair.new)

    def _refresh(self):
        for button, text in ((self.play_old, "Play the old start"), (self.play_new, "Play the new start")):
            button.setText("Stop" if button is self.playing else text)
            button.setEnabled(button is self.playing or bool(self._chapter(button)))
        other = self._other(row) if (row := self._row()) is not None else None
        self.swap.setText(other[0] if other else "Keep this old one")
        self.swap.setEnabled(bool(other))
        self.use.setEnabled(bool(self.chapters()))

    def _play(self, button):
        again = button is self.playing
        self.stop()
        if again or not (chapter := self._chapter(button)):
            return
        start = chapter[0]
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
            self.note.show()
        self.playing = button
        self.work.start(lambda stopped, _: pauses.clip(self.book, start, end, self.tools.until(stopped)), then)
        self._refresh()

    def _watch(self):
        if not self.player.playing():
            self.stop()

    def stop(self):
        self.work.stop()
        self.watch.stop()
        self.player.stop()
        self.playing = None
        self.note.hide()
        self._refresh()

    def done(self, result):
        self.stop()
        super().done(result)
