"""What the windows that change something in many books have in common: a list with ticks, which fills as the work goes on."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from converter.window.progress import ProgressBar
from converter.window.widgets import BothEnds, CutTips, OkCancel, Ticks, TicksAll, WholeRows, line_up, wrap
from converter.window.work import Work

TICK, BOOK = 0, 1


def title_of(book):
    return book.title or book.path.name


class ManyBooks(QDialog):
    """A row for every book, with a tick for those that can change. self.results has what was found, by its row.

    One that inherits from this fills the rows with show_row, and starts its work with self.work.
    """

    one = Signal(int, int, object)          # the number of the work, a row and what was found for it

    def __init__(self, books, headings, widths, title, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.books, self.results, self.work, self.complete = list(books), {}, Work(self), False
        self.one.connect(self._one)
        self.work.share.connect(lambda number, share: number == self.work.number and self.show_share(share))
        self.table = QTableWidget(len(self.books), len(headings) + 2)
        self.table.setHorizontalHeaderLabels(["", "Book", *headings])
        line_up(self.table)
        for column, width in enumerate((34, *widths)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(len(headings) + 1, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        self.table.setItemDelegateForColumn(TICK, Ticks(self.table))
        self.table.setItemDelegateForColumn(BOOK, BothEnds(self.table))
        CutTips(self.table)
        self.all = TicksAll(self.table, TICK)
        self.all.ticked.connect(lambda: self.ticked())
        for row in range(len(self.books)):
            self.show_row(row)
        self.table.itemChanged.connect(lambda item: self.ticked() if item.column() == TICK else None)
        self.bar, self.note = ProgressBar(10), QLabel(wordWrap=True)
        self.bar.hide()
        self.stop_button = QPushButton("Stop")
        self.stop_button.setAutoDefault(False)
        self.stop_button.clicked.connect(self.stop)
        self.stop_button.hide()
        self.box = OkCancel(self)
        self.bottom = QHBoxLayout()
        self.bottom.addStretch(1)       # more than the box asks for, or Stop would be in the middle
        self.bottom.addWidget(self.stop_button)
        self.bottom.addWidget(self.box)
        self.body = QHBoxLayout()
        self.body.addWidget(self.table, 1)
        layout = QVBoxLayout(self)
        layout.addLayout(self.body, 1)
        layout.addWidget(self.bar)
        layout.addWidget(self.note)
        layout.addLayout(self.bottom)

    def show_row(self, row, *texts, tick=None):
        """Without a tick, the book cannot be chosen."""
        box = QTableWidgetItem()
        box.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        if tick is not None:
            box.setFlags(box.flags() | Qt.ItemIsUserCheckable)
            box.setCheckState(Qt.Checked if tick else Qt.Unchecked)
        self.table.blockSignals(True)
        self.table.setItem(row, TICK, box)
        for column in range(BOOK, self.table.columnCount()):
            text = title_of(self.books[row]) if column == BOOK else texts[column - 2] if column - 2 < len(texts) else ""
            item = QTableWidgetItem(" ".join(text.split()))
            item.setToolTip(wrap(text))
            self.table.setItem(row, column, item)
        self.table.blockSignals(False)

    def start(self, job, then):
        """job(stopped, progress, tell) runs in the thread, and tell(row, found) gives what it found to found_one here."""
        self.results.clear()
        self.complete = False       # whether it came to the end, and was not stopped
        self.bar.show_parts([(0, 1)])
        self.bar.show()
        self.stop_button.show()

        def finished(result, problem):
            self._ended()
            self.complete = True
            self.ticked()
            then(problem)       # what went wrong is said last

        def work(stopped, progress):
            def tell(row, found):
                if not stopped.is_set():
                    try:
                        self.one.emit(number, row, found)
                    except RuntimeError:
                        pass            # the window is gone
            job(stopped, progress, tell)
        number = self.work.number + 1       # the one that it gets now
        self.work.start(work, finished)
        self.ticked()

    def _one(self, number, row, found):
        if number == self.work.number and self.work.busy:
            self.results[row] = found
            self.found_one(row, found)
            self.ticked()

    def _ended(self):
        self.bar.hide()
        self.stop_button.hide()

    def show_share(self, share):
        self.bar.show_parts([(share, 1)])

    def stop(self):
        self.work.stop()
        self._ended()
        self.ticked()

    def taken(self):
        """What was found for the ticked books, by their row."""
        return {row: found for row, found in sorted(self.results.items())
                if self.table.item(row, TICK).checkState() == Qt.Checked}

    def ticked(self):
        self.all.look()
        self.box.button(OkCancel.Ok).setEnabled(bool(self.taken()) and not self.work.busy)

    def selected(self):
        """The one selected row, or None."""
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if len(rows) == 1 else None

    def done(self, result):
        self.work.stop()
        super().done(result)
