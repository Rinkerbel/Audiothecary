"""The window that copies metadata from one book to another, whichever file it belongs to."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from converter.audio import engine
from converter.books import library, settings
from converter.window.table import clock
from converter.window.widgets import MessageBox, OkCancel, Ticks, WholeRows, line_up, wrap
from converter.window.work import Work

BOOK, SOURCE, FIRST = range(3)
KINDS = list(library.KINDS)
NOTHING = "Nothing"
MISSING = {library.TITLE: "title", library.PEOPLE: "author or narrator", library.SERIES: "series",
           library.CHAPTERS: "chapters", library.COVER: "cover", library.OTHER: "other tags"}


def _why_not(record, book, kind, looking=False):
    """Why there is nothing to tick."""
    if kind == library.COVER and record.cover is None:
        return "Looking for the cover…" if looking else "No cover is known"
    if not library.has(record, kind):
        return f"The source has no {MISSING[kind]}"
    if kind == library.CHAPTERS and library.chapters_do_not_fit(record, book):
        late = sum(start >= book.duration for start, _ in record.chapters)
        return (f"{late} of the {len(record.chapters)} chapters would be after the end of this book" if late else
                "The chapters do not fit the length of this book")
    return "Already the same"


def _apart(record, book):
    """Such as "14 seconds" or "3 minutes", for two lengths."""
    seconds = round(abs(record.duration - book.duration))
    count, unit = (seconds, "second") if seconds < 100 else (round(seconds / 60), "minute")
    return f"{count} {unit}{'' if count == 1 else 's'}"


def _shown(text, most=150):
    text = " ".join(text.split())
    return text if len(text) <= most else text[:most] + "…"


def _name(record):
    return " · ".join(filter(None, (record.title, clock(record.duration), str(Path(record.place).parent.name))))


class MetadataDialog(QDialog):
    """records are the books that something can be copied from. chosen() has (book, Record, kinds) after exec().

    covers has {place: book} of those whose cover nobody read yet. That happens when one of them is chosen.
    """

    def __init__(self, books, records, tools, parent=None, covers=None):
        super().__init__(parent)
        self.setWindowTitle("Copy metadata")
        self.books, self.records, self.tools = books, list(records), tools
        self.work, self.sources, self.from_file = Work(self), [], []
        self.covers, self.looking = covers or {}, Work(self)
        about = QLabel("Choose for every book which one to copy from, and tick what it should get. A click on a "
                       "heading ticks the whole column. With several rows selected, a tick counts for all of them.",
                       wordWrap=True)
        self.table = QTableWidget(len(books), FIRST + len(KINDS))
        self.table.setHorizontalHeaderLabels(["Book", "Copy from", *library.KINDS.values()])
        line_up(self.table)
        header = self.table.horizontalHeader()
        self.table.setColumnWidth(BOOK, 220)
        header.setSectionResizeMode(SOURCE, QHeaderView.Stretch)
        for column in range(FIRST, FIRST + len(KINDS)):
            self.table.setColumnWidth(column, header.fontMetrics().horizontalAdvance(
                self.table.horizontalHeaderItem(column).text()) + 26)
        header.sectionClicked.connect(self._switch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        for column in range(FIRST, FIRST + len(KINDS)):
            self.table.setItemDelegateForColumn(column, Ticks(self.table))
        self.note = QLabel(wordWrap=True)
        self.add = QPushButton("From a file…")
        self.add.setAutoDefault(False)
        self.add.setToolTip(wrap("Metadata that was exported, or another audiobook"))
        self.add.clicked.connect(self.choose_file)
        self.warning = QLabel(wordWrap=True)        # about chapters of another recording
        self.warning.hide()
        self.box = OkCancel(self)
        bottom = QHBoxLayout()
        bottom.addWidget(self.add)
        bottom.addWidget(self.note, 1)
        bottom.addWidget(self.box)
        layout = QVBoxLayout(self)
        layout.addWidget(about)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.warning)
        layout.addLayout(bottom)
        for row, book in enumerate(books):
            item = QTableWidgetItem(book.title or book.path.name)
            item.setToolTip(wrap(str(book.originals[0])))
            self.table.setItem(row, BOOK, item)
            source = QComboBox()
            source.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            source.activated.connect(lambda _, row=row: self._show(row))
            self.sources.append(source)
            self.table.setCellWidget(row, SOURCE, source)
            self._fill(row)
        self.table.itemChanged.connect(self._ticked)
        self.resize(1000, 460)
        settings.keep_size(self, "metadata")
        self._count()

    def _fill(self, row, chosen=None):
        """The sources of one book, those that seem to be the same recording first, or else other versions of the book."""
        book, source = self.books[row], self.sources[row]
        own = {str(path) for path in book.originals}
        others = [record for record in self.records if record.place not in own or record in self.from_file]
        like = ([record for record in others if record.fits(book)]
                or [record for record in others if record.may_fit(book)] or library.versions(book, others))
        ones = {id(record) for record in like}
        rest = sorted((record for record in others if id(record) not in ones),
                      key=lambda record: (abs(record.duration - book.duration), record.title))
        source.clear()
        source.addItem(NOTHING, None)
        for record in like:
            source.addItem(_name(record), record)
        if like and rest:
            source.insertSeparator(source.count())
        for record in rest:
            source.addItem(_name(record), record)
        useful = next((record for record in like if library.differences(record, book)
                       or record.place in self.covers and not book.has_cover), None)
        chosen = chosen if chosen is not None else useful
        place = next((n for n in range(source.count()) if source.itemData(n) is chosen), 0) if chosen else 0
        source.setCurrentIndex(place)
        self._show(row)

    def _show(self, row):
        book, record = self.books[row], self.sources[row].currentData()
        changes, good = library.advised(record, book) if record else ({}, ())
        if record and record.cover is None and record.place in self.covers:
            self._look_for_covers()
        self.table.blockSignals(True)
        for column, kind in enumerate(KINDS, FIRST):
            item = QTableWidgetItem()
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            if kind in changes:
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if kind in good else Qt.Unchecked)
                tip = "\n".join(f"{name.capitalize()}: {_shown(now) or 'nothing'} → {_shown(new)}"
                                for name, now, new in changes[kind][:12])
                if kind == library.CHAPTERS and kind not in good:
                    tip += f"\nThe lengths differ by {_apart(record, book)}, so the times are probably wrong."
                item.setToolTip(wrap(tip))
            elif record:
                item.setToolTip(wrap(_why_not(record, book, kind, record.place in self.covers)))
            self.table.setItem(row, column, item)
        self.table.blockSignals(False)
        self._count()

    def _look_for_covers(self):
        """In the background, those of the books that are chosen now."""
        if self.looking.busy:
            return
        wanted = [record for source in self.sources if (record := source.currentData()) and record.cover is None
                  and record.place in self.covers]
        if not wanted:
            return
        books = [(record.place, self.covers[record.place]) for record in wanted]

        def job(stopped, _):
            tools, found = self.tools.until(stopped), {}
            for place, book in books:
                try:
                    found[place] = engine.read_cover(book, tools) or b""
                except (engine.ConversionError, OSError):
                    found[place] = None
            return found

        def then(found, _):
            for place in dict(books):
                del self.covers[place]
            for record in wanted:
                record.cover = (found or {}).get(record.place)
            for row, source in enumerate(self.sources):
                if any(source.currentData() is record for record in wanted):
                    ticks = {column: self.table.item(row, column).checkState() for column in range(FIRST, FIRST + len(KINDS))
                             if self.table.item(row, column).flags() & Qt.ItemIsUserCheckable}
                    self._show(row)
                    for column, state in ticks.items():     # what the user changed in the meantime
                        self._set([row], column, state)
            self._look_for_covers()
        self.looking.start(job, then)

    # ---- ticks

    def _set(self, rows, column, state):
        self.table.blockSignals(True)
        for row in rows:
            item = self.table.item(row, column)
            if item.flags() & Qt.ItemIsUserCheckable:
                item.setCheckState(state)
        self.table.blockSignals(False)
        self._count()

    def _ticked(self, item):
        rows = {index.row() for index in self.table.selectionModel().selectedRows()}
        if item.column() >= FIRST:
            self._set(rows if item.row() in rows else {item.row()}, item.column(), item.checkState())

    def _switch(self, column):
        """All of this column, or none if all are ticked."""
        if column >= FIRST:
            items = [self.table.item(row, column) for row in range(len(self.books))]
            on = any(item.flags() & Qt.ItemIsUserCheckable and item.checkState() != Qt.Checked for item in items)
            self._set(range(len(self.books)), column, Qt.Checked if on else Qt.Unchecked)

    def chosen(self):
        found = []
        for row, book in enumerate(self.books):
            kinds = [kind for column, kind in enumerate(KINDS, FIRST)
                     if (item := self.table.item(row, column)) and item.flags() & Qt.ItemIsUserCheckable
                     and item.checkState() == Qt.Checked]
            if kinds:
                found.append((book, self.sources[row].currentData(), kinds))
        return found

    def _warn(self):
        """What to know about chapters of a recording that is a little longer or shorter."""
        lines, column = [], FIRST + KINDS.index(library.CHAPTERS)
        for row, (book, source) in enumerate(zip(self.books, self.sources)):
            record, item = source.currentData(), self.table.item(row, column)
            if not record or not item or len(record.chapters) < 2:
                continue
            name = f"{book.title or book.path.stem}: " if len(self.books) > 1 else ""
            if library.chapters_do_not_fit(record, book):
                lines.append(f"{name}{_why_not(record, book, library.CHAPTERS)}, so they cannot be copied.")
            elif item.checkState() == Qt.Checked and abs(record.duration - book.duration) > library.SAME_LENGTH:
                lines.append(f"{name}The lengths differ by {_apart(record, book)}, so check the chapters with "
                             "Snap all to pauses afterwards.")
            elif item.flags() & Qt.ItemIsUserCheckable and library.apart(record, book) > library.CLOSE:
                lines.append(f"{name}The lengths differ by {_apart(record, book)}, so the chapters are not ticked.")
        more = [f"And {len(lines) - 3} more books like that."] if len(lines) > 4 else []
        self.warning.setText("\n".join(lines[:3] + more if more else lines))
        self.warning.setVisible(bool(lines))

    def _count(self):
        self._warn()
        count = len(self.chosen())
        self.box.button(self.box.StandardButton.Ok).setEnabled(bool(count))
        self.note.setText(f"{count} book{' gets' if count == 1 else 's get'} new metadata." if count else
                          "Nothing is ticked.")

    # ---- a file

    def choose_file(self):
        kinds = " ".join("*" + kind for kind in [".json", *sorted(engine.EXTENSIONS)])
        path, _ = QFileDialog.getOpenFileName(self, "Metadata from a file", "", f"Metadata and audiobooks ({kinds})")
        if path:
            self.read_file(Path(path))

    def read_file(self, path):
        def job(stopped, _):
            if path.suffix.lower() not in engine.EXTENSIONS:
                return library.read(path)
            tools = self.tools.until(stopped)
            book = engine.read_book(path, tools)
            return [library.Record.of(book, engine.read_cover(book, tools) or b"")]

        def then(records, problem):
            self.add.setEnabled(True)
            if problem:
                self._count()
                MessageBox.warning(self, "Metadata", str(problem))
                return
            self.from_file += records       # also one of the same file, because it can have other tags now
            self.records = records + self.records
            alone = records[0] if len(records) == len(self.books) == 1 else None
            for row, book in enumerate(self.books):
                new = next((record for record in records if record.fits(book)), alone)
                self._fill(row, new or self.sources[row].currentData())
        self.add.setEnabled(False)
        self.note.setText(f"Reading {path.name}…")
        self.work.start(job, then)

    def done(self, result):
        self.work.stop()
        self.looking.stop()
        super().done(result)
