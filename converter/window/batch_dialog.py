"""The window that looks up many books by itself, and offers those where one result clearly fits."""

import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout,
)

from converter import journal
from converter.books import settings
from converter.online import combine, lookup
from converter.window.widgets import CutTips, OkCancel, Ticks, WholeRows, line_up, picture_info, wrap

TICK, BOOK, RESULT, MATCH, FILLS = range(5)


class _Signals(QObject):
    done = Signal(int, object)
    finished = Signal()


class BatchDialog(QDialog):
    """taken() has the place of a book and what to use, as (values, cover, chapters) of the ticked ones.

    Only empty fields are filled, so nothing gets lost without the user seeing it.
    """

    def __init__(self, books, fields, source, region="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("All clear matches")
        self.books, self.names, self.source, self.region = books, {f.name: f.label for f in fields}, source, region
        self.found, self.stopped, self.count = {}, threading.Event(), 0
        self.signals = _Signals()
        self.signals.done.connect(self._show)
        self.signals.finished.connect(self._finished)
        self.status = QLabel(f"Searching {source.name}…", wordWrap=True)
        self.table = QTableWidget(len(books), 5)
        self.table.setHorizontalHeaderLabels(["", "Book", "Found", "Match", "Fills in"])
        line_up(self.table)
        for column, width in ((TICK, 34), (BOOK, 230), (RESULT, 260), (MATCH, 70)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(FILLS, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        self.table.setItemDelegateForColumn(TICK, Ticks(self.table))
        self.table.itemChanged.connect(self._ticked)
        CutTips(self.table)
        for row, book in enumerate(books):
            self._fill(row, book.title or book.path.name, "", "", "")
        self.stop_button = QPushButton("Stop")
        self.stop_button.setAutoDefault(False)
        self.stop_button.clicked.connect(self.stop)
        self.box = OkCancel(self)
        bottom = QHBoxLayout()
        bottom.addWidget(QLabel("Only empty fields are filled."), 1)
        bottom.addWidget(self.stop_button)
        bottom.addWidget(self.box)
        layout = QVBoxLayout(self)
        layout.addWidget(self.status)
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)
        self.resize(940, 520)
        settings.keep_size(self, "all_matches")
        self._ticked()
        journal.say(f"Looking online for {journal.books(len(books))} on {source.name}")
        self.worker = threading.Thread(target=self._work, daemon=True)
        self.worker.start()

    def _fill(self, row, *texts):
        tick = QTableWidgetItem()
        tick.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        self.table.setItem(row, TICK, tick)
        for column, text in enumerate(texts, BOOK):
            item = QTableWidgetItem(" ".join(text.split()))
            item.setToolTip(wrap(text))
            self.table.setItem(row, column, item)

    # ---- in the thread

    def _work(self):
        for number, book in enumerate(self.books):
            try:
                answer = self._look(book)
            except lookup.Stopped:
                break
            except Exception as error:
                answer = str(error) if isinstance(error, lookup.LookupFailed) else f"{type(error).__name__}: {error}"
            if self.stopped.is_set():
                break
            self._tell(self.signals.done, number, answer)
        self._tell(self.signals.finished)

    @staticmethod
    def _tell(signal, *what):
        try:
            signal.emit(*what)
        except RuntimeError:
            pass        # the window is gone

    def _look(self, book):
        """(result, whether it is clear, values, cover, chapters), or None."""
        result, clear = combine.clear_match(self.source, book, self.region, self.stopped)
        if not result:
            return None
        values = {name: text for name, text in result.values.items()
                  if name in self.names and not book.get(name).strip()}
        cover = chapters = None
        if clear and result.cover and not book.has_cover:
            data = lookup.download_cover(self.source, result, self.stopped)
            cover = data if picture_info(data) else None
        if clear:
            try:
                offered = lookup.chapters(self.source, result, book, self.stopped)
                chapters = offered if offered.names and offered.suggested else None
            except lookup.LookupFailed:
                pass
        return result, clear, values, cover, chapters

    # ---- in the window

    def _show(self, row, answer):
        self.count += 1
        self.status.setText(f"Searching {self.source.name}… {self.count} of {len(self.books)}")
        name = self.books[row].title or self.books[row].path.name
        self.table.blockSignals(True)
        if answer is None or isinstance(answer, str):
            journal.say(f"  {name}: {answer or 'nothing was found'}", not answer)
            self._fill(row, name, answer or "Nothing was found", "", "")
        else:
            result, clear, values, cover, chapters = answer
            fills = [self.names[field] for field in values]
            fills += ["Cover"] * bool(cover) + ["Chapter names"] * bool(chapters)
            about = ", ".join(filter(None, [result.values.get("title"), result.values.get("author"),
                                            result.values.get("narrator")]))
            self._fill(row, name, about, f"{lookup.score(result, self.books[row]):.0%}",
                       ", ".join(fills) or "Nothing new")
            if fills:
                self.found[row] = values, cover, chapters
                tick = self.table.item(row, TICK)
                tick.setFlags(tick.flags() | Qt.ItemIsUserCheckable)
                tick.setCheckState(Qt.Checked if clear else Qt.Unchecked)
        self.table.blockSignals(False)
        self._ticked()

    def _finished(self):
        self.stop_button.setEnabled(False)
        fits = sum(self.table.item(row, TICK).checkState() == Qt.Checked for row in self.found)
        journal.say(f"{'Stopped. ' if self.stopped.is_set() else ''}{fits} of {journal.books(len(self.books))} have a "
                    f"clear match on {self.source.name}")
        self.status.setText(f"{'Stopped. ' if self.stopped.is_set() else ''}{fits} of {len(self.books)} books have a "
                            "clear match. Tick others only if the title and the narrator are right.")

    def _ticked(self, *_):
        self.box.button(OkCancel.Ok).setEnabled(bool(self.taken()))

    def taken(self):
        return {row: found for row, found in sorted(self.found.items())
                if self.table.item(row, TICK).checkState() == Qt.Checked}

    def stop(self):
        self.stopped.set()
        self.stop_button.setEnabled(False)

    def done(self, result):
        self.stopped.set()
        super().done(result)
