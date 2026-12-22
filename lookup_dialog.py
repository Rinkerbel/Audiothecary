"""The window that finds a book online and shows what could be taken over."""

import threading

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

import lookup

RESULT_COLUMNS = ["Title", "Author", "Narrator", "Series", "Length", "Language", "Match"]
THUMBNAIL, PREVIEW = 56, 180


class _Answers(QObject):
    ready = Signal(int, object, object)     # number of the job, result, exception


def _hours(minutes):
    return f"{minutes // 60}:{minutes % 60:02}"


def _table(columns):
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.verticalHeader().hide()
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setWordWrap(False)
    return table


def _cell(text, tooltip=""):
    item = QTableWidgetItem(" ".join(text.split()))
    item.setToolTip(tooltip)
    return item


class LookupDialog(QDialog):
    """Goes through the books one by one. The result is in self.chosen, and nothing else changes.

    chosen has (values, cover) for the number of every book for which something was taken over. The
    cover is None if it stays as it is. read_cover gets a book and returns its picture.
    """

    region_changed = Signal(str)

    def __init__(self, books, fields, region="us", read_cover=lambda book: None, parent=None):
        super().__init__(parent)
        self.books, self.fields, self.read_cover = books, fields, read_cover
        self.at, self.chosen, self.results, self.searching = -1, {}, [], False
        self.jobs, self.number, self.stopped = {}, 0, threading.Event()
        self.answers = _Answers()
        self.answers.ready.connect(self._answered)

        self.heading, self.status = QLabel(), QLabel(wordWrap=True)
        self.heading.setTextFormat(Qt.PlainText)
        self.status.setTextFormat(Qt.PlainText)
        self.text = QLineEdit()
        self.text.setToolTip("Words, an ASIN or an ISBN")
        self.text.returnPressed.connect(self.search)
        self.region = QComboBox()
        for code, name in lookup.REGIONS.items():
            self.region.addItem(name, code)
        self.region.setCurrentIndex(max(0, self.region.findData(region)))
        self.region.setToolTip("The Audible store to search")
        self.region.currentIndexChanged.connect(
            lambda: self.region_changed.emit(self.region.currentData()))
        self.go = QPushButton("Search")
        self.go.clicked.connect(self.search)
        line = QHBoxLayout()
        line.addWidget(self.text, 1)
        line.addWidget(self.region)
        line.addWidget(self.go)

        self.found = _table(RESULT_COLUMNS)
        self.found.setIconSize(QSize(THUMBNAIL, THUMBNAIL))
        self.found.verticalHeader().setDefaultSectionSize(THUMBNAIL + 4)
        for column, width in enumerate((270, 140, 140, 150, 110, 70)):
            self.found.setColumnWidth(column, width)
        self.found.horizontalHeader().setStretchLastSection(True)
        self.found.itemSelectionChanged.connect(self._compare)

        self.values = _table(["Field", "Current", "Found"])
        self.values.setSelectionMode(QAbstractItemView.NoSelection)
        self.values.setColumnWidth(0, 120)
        for column in (1, 2):
            self.values.horizontalHeader().setSectionResizeMode(column, QHeaderView.Stretch)
        self.values.itemChanged.connect(self._ticks_changed)
        self.now, self.new = QLabel(alignment=Qt.AlignCenter), QLabel(alignment=Qt.AlignCenter)
        self.cover = QCheckBox("Replace the cover")
        self.cover.toggled.connect(self._ticks_changed)
        covers = QGridLayout()
        for column, (caption, label) in enumerate((("Current", self.now), ("Found", self.new))):
            label.setFixedSize(PREVIEW, PREVIEW)
            covers.addWidget(QLabel(caption, alignment=Qt.AlignCenter), 0, column)
            covers.addWidget(label, 1, column)
        covers.addWidget(self.cover, 2, 0, 1, 2, Qt.AlignCenter)
        covers.setRowStretch(3, 1)
        lower = QHBoxLayout()
        lower.addWidget(self.values, 1)
        lower.addLayout(covers)

        several = len(books) > 1
        self.use = QPushButton("Use and go to next" if several else "Use ticked values")
        self.use.clicked.connect(self.take_over)
        self.skip, self.finish = QPushButton("Skip"), QPushButton("Finish")
        self.skip.clicked.connect(self.next_book)
        self.finish.clicked.connect(self.accept)
        self.finish.setToolTip("Keeps what you took over so far and leaves out the other books")
        for button in (self.skip, self.finish):
            button.setVisible(several)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(QLabel("Your files do not change until you save and convert."), 1)
        for button in (self.use, self.skip, self.finish, cancel):
            bottom.addWidget(button)
        for button in (self.go, self.use, self.skip, self.finish, cancel):
            button.setAutoDefault(False)

        layout = QVBoxLayout(self)
        layout.addWidget(self.heading)
        layout.addLayout(line)
        layout.addWidget(self.status)
        layout.addWidget(self.found, 3)
        layout.addLayout(lower, 2)
        layout.addLayout(bottom)
        self.setWindowTitle("Look up online")
        self.resize(1020, 760)
        self.next_book()

    # ---- work that waits for the internet

    def _start(self, job, then):
        """Run job(stopped) in a thread and then(result, exception) here, unless it was stopped."""
        self.number += 1
        self.jobs[self.number] = then
        number, stopped, ready = self.number, self.stopped, self.answers.ready

        def work():
            result = problem = None
            try:
                result = job(stopped)
            except Exception as error:
                problem = error
            if not stopped.is_set():
                try:
                    ready.emit(number, result, problem)
                except RuntimeError:
                    pass        # the window is gone

        threading.Thread(target=work, daemon=True).start()

    def _answered(self, number, result, problem):
        if then := self.jobs.pop(number, None):
            then(result, problem)

    def _stop(self):
        self.stopped.set()
        self.stopped = threading.Event()
        self.jobs.clear()
        self._set_searching(False)

    def _set_searching(self, on):
        self.searching = on
        self.go.setText("Stop" if on else "Search")

    def done(self, result):
        self._stop()
        super().done(result)

    # ---- one book after the other

    @property
    def book(self):
        return self.books[self.at]

    def next_book(self):
        if self.at + 1 == len(self.books):
            self.accept()
            return
        # Whoever goes on to the next book wants to search for that one too.
        again = self.at >= 0
        self._stop()
        self.at += 1
        book = self.book
        place = f"Book {self.at + 1} of {len(self.books)}: " if len(self.books) > 1 else ""
        length = f", {_hours(round(book.duration / 60))}" if book.duration else ""
        self.heading.setText(f"{place}{book.title or book.path.name}{length}")
        self.ways = lookup.searches(book)
        self.text.setText(self.ways[0].text if self.ways else "")
        self.finish.setEnabled(bool(self.chosen))
        self._show([])
        self.status.setText(
            "Searches Audnexus by " + ", then ".join(w.by for w in self.ways[:4]) + "."
            if self.ways else "This book has no tags to search with. Type a title.")
        self.now.setPixmap(QPixmap())
        self.now.setText("")
        self._start(lambda stopped: self.read_cover(book),
                    lambda data, _: self._picture(self.now, data))
        if again:
            self.search()

    def search(self):
        if self.searching:
            self._stop()
            self.status.setText("Stopped.")
            return
        text, region, book = self.text.text().strip(), self.region.currentData(), self.book
        if not text:
            return
        self._show([])
        self._set_searching(True)
        self.status.setText("Searching…")
        if self.ways and text == self.ways[0].text:
            self._start(lambda stopped: lookup.find(book, region, stopped), self._searched)
        else:
            way = lookup.typed(text)
            self._start(lambda stopped: (way, lookup.search(way, region, book, stopped)),
                        self._searched)

    def _searched(self, answer, problem):
        self._set_searching(False)
        if problem:
            self.status.setText(str(problem))
            if not isinstance(problem, lookup.LookupFailed):
                raise problem       # so that it gets into the log
            return
        way, results = answer
        if not results:
            self.status.setText("Nothing was found. Try other words or another store.")
            return
        count = "1 book" if len(results) == 1 else f"{len(results)} books"
        self.status.setText(f"Found {count} by {way.by}: {way.text}")
        self._show(results)

    def _show(self, results):
        self.results = results
        self.found.clearSelection()
        self.found.setRowCount(len(results))
        clear = lookup.is_clear(results, self.book)
        for row, result in enumerate(results):
            value = lambda name: result.values.get(name, "")
            length = _hours(result.minutes) if result.minutes else ""
            if length and self.book.duration:
                more = result.minutes - round(self.book.duration / 60)
                length += f" ({more:+} min)" if more else " (same)"
            match = f"{lookup.score(result, self.book):.0%}"
            best = clear and row == 0
            texts = [value("title") + (" (abridged)" if result.abridged else ""), value("author"),
                     value("narrator"), f"{value('series')} {value('part')}", length,
                     value("LANGUAGE"), f"Best match, {match}" if best else match]
            for column, text in enumerate(texts):
                item = _cell(text, text)
                if best:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.found.setItem(row, column, item)
            self._start(lambda stopped, r=result: lookup.download_cover(r, stopped, 160),
                        lambda data, _, r=row: self._thumbnail(r, data))
        if results:
            self.found.selectRow(0)
        else:
            self._compare()

    def _thumbnail(self, row, data):
        picture = QPixmap()
        if data and picture.loadFromData(data):
            self.found.item(row, 0).setIcon(QIcon(picture))

    @staticmethod
    def _picture(label, data):
        picture = QPixmap()
        if data and picture.loadFromData(data):
            label.setPixmap(picture.scaled(label.size(), Qt.KeepAspectRatio,
                                           Qt.SmoothTransformation))
        else:
            label.setText("No cover")

    # ---- comparing

    def selected(self):
        rows = self.found.selectionModel().selectedRows()
        return self.results[rows[0].row()] if rows and self.results else None

    def _compare(self):
        result = self.selected()
        self.values.blockSignals(True)
        self.values.setRowCount(0)
        for field in self.fields if result else []:
            new, old = result.values.get(field.name, ""), self.book.get(field.name)
            if not new:
                continue
            row = self.values.rowCount()
            self.values.insertRow(row)
            name = _cell(field.label)
            name.setData(Qt.UserRole, field.name)
            if new == old:
                name.setFlags(Qt.NoItemFlags)
            else:
                name.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                name.setCheckState(Qt.Unchecked if old else Qt.Checked)
            self.values.setItem(row, 0, name)
            for column, text in ((1, old), (2, new)):
                item = _cell(text, text)
                if new == old:
                    item.setFlags(Qt.NoItemFlags)
                self.values.setItem(row, column, item)
        self.values.blockSignals(False)
        self.cover.setChecked(False)
        self.cover.setEnabled(bool(result and result.cover))
        self.new.setPixmap(QPixmap())
        self.new.setText("")
        if result:
            self._start(lambda stopped: lookup.download_cover(result, stopped, 500),
                        lambda data, _: result is self.selected()
                        and self._picture(self.new, data))
        self._ticks_changed()

    def ticked(self):
        rows = [row for row in range(self.values.rowCount())
                if self.values.item(row, 0).checkState() == Qt.Checked]
        return {self.values.item(row, 0).data(Qt.UserRole):
                self.selected().values[self.values.item(row, 0).data(Qt.UserRole)] for row in rows}

    def _ticks_changed(self):
        self.use.setEnabled(bool(self.selected() and (self.ticked() or self.cover.isChecked())))

    def take_over(self):
        values, result = self.ticked(), self.selected()
        if not self.cover.isChecked():
            self.chosen[self.at] = values, None
            self.next_book()
            return

        def with_cover(data, problem):
            if data and not QImage.fromData(data).isNull():
                self.chosen[self.at] = values, data
                self.next_book()
            else:
                self.status.setText(str(problem or "The cover could not be downloaded."))
                self.use.setEnabled(True)

        self.use.setEnabled(False)
        self.status.setText("Getting the cover…")
        self._start(lambda stopped: lookup.download_cover(result, stopped), with_cover)
