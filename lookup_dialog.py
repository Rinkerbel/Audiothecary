"""The window that finds a book online and shows what could be taken over."""

import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPalette, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QPlainTextEdit, QPushButton, QStyledItemDelegate, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

import lookup
from fields import Field
from sources import BUILT_IN
from widgets import NumberBox, picture_info

RESULT_COLUMNS = ["Title", "Author", "Narrator", "Series", "Length", "Language", "Match"]
THUMBNAIL, PREVIEW = 56, 190
PATIENCE = 90       # seconds, then a source has no answer
TICK, NAME, OLD, NEW = range(4)     # columns of the comparison
REMOVES = "(removes this tag)"
# Offered as well, if the tag editor has no field for them.
MORE_FIELDS = [Field("Subtitle", "SUBTITLE"), Field("ISBN", "ISBN"),
               Field("Copyright", "COPYRIGHT")]


@dataclass
class Choice:
    """What to take over for one book."""
    values: dict = field(default_factory=dict)      # tag or field: text
    cover: bytes | None = None                      # None: it stays as it is
    chapters: list | None = None                    # all names, or None


@dataclass
class Online:
    """What the lookup can ask, and what was chosen last. The window changes source and region."""
    sources: dict = field(default_factory=lambda: {s.name: s for s in BUILT_IN})
    source: str = BUILT_IN[0].name
    region: str = "us"
    read_cover: Callable = lambda book: None        # gives the picture of a book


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


class _Ticks(QStyledItemDelegate):
    """Checkboxes that can be seen on a dark background too."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        text, back = (option.palette.color(role) for role in (QPalette.Text, QPalette.Base))
        if index.flags() & Qt.ItemIsUserCheckable and text.lightness() > back.lightness():
            option.palette.setColor(QPalette.Base, back.lighter(170))
            option.palette.setColor(QPalette.Window, QColor("#c0c0c0"))    # makes the frame


class _Editor(QStyledItemDelegate):
    """Edits a whole text, of which the cell only shows one line. It calls edited(row, text)."""

    def __init__(self, table, edited, kind=lambda row: "text"):
        super().__init__(table)
        self.edited, self.kind = edited, kind

    def createEditor(self, parent, option, index):
        text, kind = index.data(Qt.UserRole), self.kind(index.row())
        if kind == "long" or "\n" in text:
            return QPlainTextEdit(text, parent)
        return NumberBox(text, parent) if kind == "number" else QLineEdit(text, parent)

    def updateEditorGeometry(self, editor, option, index):
        place = option.rect
        if isinstance(editor, QPlainTextEdit):
            inside = editor.parent().rect()
            place.setHeight(min(150, inside.height()))
            place.moveBottom(min(place.bottom(), inside.bottom()))
        editor.setGeometry(place)

    def setEditorData(self, editor, index):
        pass        # createEditor did that, and a second time would undo what was typed

    def setModelData(self, editor, model, index):
        text = (editor.toPlainText() if isinstance(editor, QPlainTextEdit) else
                editor.lineEdit().text() if isinstance(editor, NumberBox) else editor.text())
        if text.strip() != index.data(Qt.UserRole):
            self.edited(index.row(), text.strip())


class LookupDialog(QDialog):
    """Goes through the books one by one. The result is in self.chosen, and nothing else changes.

    chosen has a Choice for the number of every book for which something was taken over.
    """

    def __init__(self, books, fields, online=None, parent=None):
        super().__init__(parent)
        self.online = online or Online()
        names = {f.name for f in fields}
        self.fields = [*fields, *(f for f in MORE_FIELDS if f.name not in names)]
        self.books, self.names, self.ways = books, lookup.Chapters(), []
        self.at, self.chosen, self.results, self.searching = -1, {}, [], False
        self.jobs, self.number = {}, 0      # number: (what to do with the answer, its Event)
        self.waiting = False
        self.answers = _Answers()
        self.answers.ready.connect(self._answered)

        self.heading, self.status = QLabel(), QLabel(wordWrap=True)
        self.heading.setTextFormat(Qt.PlainText)
        self.status.setTextFormat(Qt.PlainText)
        self.text = QLineEdit()
        self.text.setToolTip("Words, an ASIN or an ISBN")
        self.text.returnPressed.connect(self.search)
        self.place, self.region = QComboBox(), QComboBox()
        for name, source in self.online.sources.items():
            self.place.addItem(name)
            self.place.setItemData(self.place.count() - 1, source.about, Qt.ToolTipRole)
        self.place.setCurrentIndex(max(0, self.place.findText(self.online.source)))
        self.place.setToolTip("Where to search. Only this site is asked.")
        self.place.currentIndexChanged.connect(self._other_source)
        self.region.setToolTip("The store to search. Each has its own editions and ASINs.")
        self.region.activated.connect(self._other_region)
        self._list_regions()
        self.go = QPushButton("Search")
        self.go.clicked.connect(self.search)
        line = QHBoxLayout()
        line.addWidget(self.text, 1)
        line.addWidget(self.place)
        line.addWidget(self.region)
        line.addWidget(self.go)

        self.found = _table(RESULT_COLUMNS)
        self.found.setIconSize(QSize(THUMBNAIL, THUMBNAIL))
        self.found.verticalHeader().setDefaultSectionSize(THUMBNAIL + 4)
        for column, width in enumerate((270, 140, 140, 150, 110, 70)):
            self.found.setColumnWidth(column, width)
        self.found.horizontalHeader().setStretchLastSection(True)
        self.found.itemSelectionChanged.connect(self._compare)

        self.values = _table(["", "Field", "Current", "Found"])
        self.values.setSelectionMode(QAbstractItemView.NoSelection)
        self.values.setEditTriggers(QAbstractItemView.DoubleClicked
                                    | QAbstractItemView.EditKeyPressed)
        self.values.setItemDelegateForColumn(
            NEW, _Editor(self.values, self._edit_value, self._kind))
        self.values.setItemDelegateForColumn(TICK, _Ticks(self.values))
        self.values.setToolTip("Double-click a found value to change it")
        self.values.horizontalHeader().setMinimumSectionSize(28)
        self.values.setColumnWidth(TICK, 28)
        self.values.setColumnWidth(NAME, 110)
        for column in (OLD, NEW):
            self.values.horizontalHeader().setSectionResizeMode(column, QHeaderView.Stretch)
        self.values.itemChanged.connect(self._ticks_changed)
        self.names_table = _table(["Start", "Current", "Found"])
        self.names_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.names_table.setEditTriggers(self.values.editTriggers())
        self.names_table.setItemDelegateForColumn(2, _Editor(self.names_table, self._edit_name))
        self.names_table.setToolTip("Double-click a found name to change it")
        self.names_table.setColumnWidth(0, 80)
        for column in (1, 2):
            self.names_table.horizontalHeader().setSectionResizeMode(column, QHeaderView.Stretch)
        self.names_note = QLabel(wordWrap=True)
        page = QWidget()
        inside = QVBoxLayout(page)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.addWidget(self.names_table, 1)
        inside.addWidget(self.names_note)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.values, "Tags")
        self.tabs.addTab(page, "Chapter names")
        self.now, self.new = QLabel(alignment=Qt.AlignCenter), QLabel(alignment=Qt.AlignCenter)
        self.cover = QCheckBox("Replace the cover")
        self.cover.toggled.connect(self._ticks_changed)
        self.chapters = QCheckBox("Replace the chapter names")
        self.chapters.setToolTip("The chapters keep their times")
        self.chapters.toggled.connect(self._ticks_changed)
        covers = QGridLayout()
        self.now_info, self.new_info = QLabel(), QLabel()
        for column, info in enumerate((self.now_info, self.new_info)):
            info.setAlignment(Qt.AlignCenter)
            covers.addWidget(info, 2, column)
        for column, (caption, label) in enumerate((("Current", self.now), ("Found", self.new))):
            label.setFixedSize(PREVIEW, PREVIEW)
            covers.addWidget(QLabel(caption, alignment=Qt.AlignCenter), 0, column)
            covers.addWidget(label, 1, column)
        covers.addWidget(self.cover, 3, 0, 1, 2)
        covers.addWidget(self.chapters, 4, 0, 1, 2)
        covers.setRowStretch(5, 1)
        lower = QHBoxLayout()
        lower.addWidget(self.tabs, 1)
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
        number, stopped, ready = self.number, threading.Event(), self.answers.ready
        self.jobs[number] = then, stopped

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
        QTimer.singleShot(int(PATIENCE * 1000), self, lambda: self._give_up(number))

    def _answered(self, number, result, problem):
        if number in self.jobs:
            then, _ = self.jobs.pop(number)
            then(result, problem)

    def _give_up(self, number):
        if number in self.jobs:
            self.jobs[number][1].set()
            self._answered(number, None, lookup.LookupFailed(
                f"{self.source.name} takes too long. Try again later."))

    def _stop(self):
        for _, stopped in self.jobs.values():
            stopped.set()
        self.jobs.clear()
        self._set_searching(False)

    def _set_searching(self, on):
        self.searching = on
        self.go.setText("Stop" if on else "Search")

    def done(self, result):
        self._stop()
        super().done(result)

    def _explain(self, problem):
        """What to tell the user. The log gets the details of what nobody expected."""
        if isinstance(problem, lookup.LookupFailed):
            return str(problem)
        sys.excepthook(type(problem), problem, problem.__traceback__)
        return (f"{self.source.name} does not work: {type(problem).__name__}: {problem}. "
                "The log has more.")

    # ---- where to search

    @property
    def source(self):
        return self.online.sources[self.place.currentText()]

    def _list_regions(self):
        self.region.clear()
        for code, name in self.source.regions.items():
            self.region.addItem(name, code)
        self.region.setCurrentIndex(max(0, self.region.findData(self.online.region)))
        self.region.setVisible(bool(self.source.regions))

    def _other_region(self):
        self.online.region = self.region.currentData()

    def _other_source(self):
        self.online.source = self.source.name
        usual = not self.ways or self.text.text().strip() == self.ways[0].text
        self._stop()
        self._show([])      # another source knows nothing about these
        self._list_regions()
        self.ways = lookup.searches(self.book, self.source)
        if usual:
            self.text.setText(self.ways[0].text if self.ways else "")
        self.status.setText(f"Press Search to ask {self.source.name}.")

    # ---- one book after the other

    @property
    def book(self):
        return self.books[self.at]

    def next_book(self):
        if self.at + 1 == len(self.books):
            self.accept()
            return
        self._stop()
        self.at += 1
        book = self.book
        place = f"Book {self.at + 1} of {len(self.books)}: " if len(self.books) > 1 else ""
        length = f", {_hours(round(book.duration / 60))}" if book.duration else ""
        self.heading.setText(f"{place}{book.title or book.path.name}{length}")
        self.ways = lookup.searches(book, self.source)
        self.text.setText(self.ways[0].text if self.ways else "")
        self.finish.setEnabled(bool(self.chosen))
        self._show([])
        self.status.setText("This book has no tags to search with. Type a title.")
        self._picture(self.now, self.now_info, None, "")
        self._start(lambda stopped: self.online.read_cover(book),
                    lambda data, _: self._picture(self.now, self.now_info, data))
        self.search()

    def search(self):
        if self.searching:
            self._stop()
            self.status.setText("Stopped.")
            return
        text, region, book = self.text.text().strip(), self.region.currentData() or "", self.book
        source = self.source
        if not text:
            return
        self._show([])
        self._set_searching(True)
        self.status.setText(f"Searching {source.name}…")
        if self.ways and text == self.ways[0].text:
            self._start(lambda stopped: lookup.find(source, book, region, stopped), self._searched)
        else:
            way = lookup.typed(text, source)
            self._start(
                lambda stopped: (way, lookup.search(source, way, region, book, stopped)),
                self._searched)

    def _searched(self, answer, problem):
        self._set_searching(False)
        if problem:
            self.status.setText(self._explain(problem))
            return
        way, results = answer
        if not results:
            self.status.setText("Nothing was found. Try other words or another place.")
            return
        count = "1 book" if len(results) == 1 else f"{len(results)} books"
        self.status.setText(f"Found {count} by {way.by}: {way.text}")
        self._show(results)

    def _show(self, results):
        self.results, source = results, self.source
        self.found.clearSelection()
        self.found.setRowCount(len(results))
        self.clear = lookup.is_clear(results, self.book)
        for row, result in enumerate(results):
            for column in range(len(RESULT_COLUMNS)):
                self.found.setItem(row, column, QTableWidgetItem())
            self._show_result(row)
            self._start(lambda stopped, r=result: lookup.download_cover(source, r, stopped, True),
                        lambda data, _, r=row: self._thumbnail(r, data))
        if results:
            self.found.selectRow(0)
        else:
            self._compare()

    def _show_result(self, row):
        result, best = self.results[row], self.clear and row == 0
        value = lambda name: result.values.get(name, "")
        length = _hours(result.minutes) if result.minutes else ""
        if length and self.book.duration:
            more = result.minutes - round(self.book.duration / 60)
            length += f" ({more:+} min)" if more else " (same)"
        texts = [value("title") + (" (abridged)" if result.abridged else ""), value("author"),
                 value("narrator"), f"{value('series')} {value('part')}", length,
                 value("LANGUAGE"),
                 "Best match" if best else f"{lookup.score(result, self.book):.0%}"]
        for column, text in enumerate(texts):
            item = self.found.item(row, column)
            item.setText(" ".join(text.split()))
            item.setToolTip(text)
            font = item.font()
            font.setBold(best)
            item.setFont(font)

    def _thumbnail(self, row, data):
        picture = QPixmap()
        if data and picture.loadFromData(data):
            self.found.item(row, 0).setIcon(QIcon(picture))

    @staticmethod
    def _picture(label, info, data, otherwise="No cover"):
        picture = QPixmap()
        if data and picture.loadFromData(data):
            label.setPixmap(picture.scaled(label.size(), Qt.KeepAspectRatio,
                                           Qt.SmoothTransformation))
            info.setText(picture_info(data))
        else:
            label.setPixmap(QPixmap())
            label.setText(otherwise)
            info.setText("")

    # ---- comparing

    def selected(self):
        rows = self.found.selectionModel().selectedRows()
        return self.results[rows[0].row()] if rows and self.results else None

    def _compare(self):
        result, source = self.selected(), self.source
        self._show_values(None)
        self._picture(self.new, self.new_info, None, "")
        self.cover.setChecked(False)
        self.cover.setEnabled(False)
        self._show_names(lookup.Chapters())
        if not result:
            return
        # Whoever is quick would miss what is still on its way, so wait for it.
        self.waiting = True
        if not source.has_details:
            self._show_details(result)
            return
        self.names_note.setText("")

        def details(detailed, problem):
            if result is not self.selected():
                return
            row = self.results.index(result)
            if problem:
                self.status.setText("Not all details could be read. " + self._explain(problem))
            else:
                self.results[row] = detailed
                self._show_result(row)
            self._show_details(self.results[row])

        self._start(lambda stopped: lookup.details(source, result, stopped), details)

    def _show_details(self, result):
        source, book = self.source, self.book
        self._show_values(result)
        self._show_names(lookup.Chapters(note="Looking for the names of the chapters…"))
        self.cover.setEnabled(bool(result.cover))
        self.waiting = True
        self._ticks_changed()
        self._picture(self.new, self.new_info, None, "Loading…" if result.cover else "No cover")
        # The whole picture, because its size and type are shown.
        self._start(lambda stopped: lookup.download_cover(source, result, stopped),
                    lambda data, _: result is self.selected()
                    and self._picture(self.new, self.new_info, data))
        self._start(lambda stopped: lookup.chapters(source, result, book, stopped),
                    lambda names, problem: result is self.selected() and self._show_names(
                        names or lookup.Chapters(note=self._explain(problem))))

    def _show_values(self, result):
        self.values.blockSignals(True)
        self.values.setRowCount(0)
        for shown in self.fields if result else []:
            new, old = result.values.get(shown.name, ""), self.book.get(shown.name)
            if not new:
                continue
            row = self.values.rowCount()
            self.values.insertRow(row)
            for column, text in enumerate(("", shown.label, old, "")):
                item = _cell(text, text)
                item.setFlags(Qt.ItemIsEnabled)
                self.values.setItem(row, column, item)
            self.values.item(row, NAME).setData(Qt.UserRole, shown)
            self.values.item(row, NEW).setFlags(Qt.ItemIsEnabled | Qt.ItemIsEditable)
            self._set_value(row, new, not old)
        self.values.blockSignals(False)

    def _set_value(self, row, text, ticked):
        """Show a found value. It can only be ticked if it would change something."""
        old = self.book.get(self.values.item(row, NAME).data(Qt.UserRole).name)
        tick, new = self.values.item(row, TICK), self.values.item(row, NEW)
        new.setData(Qt.UserRole, text)
        new.setText(" ".join(text.split()) or (REMOVES if old else ""))
        new.setToolTip(text or new.text())
        font = new.font()
        font.setItalic(not text)
        new.setFont(font)
        differs = text != old
        tick.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable if differs else Qt.NoItemFlags)
        tick.setCheckState(Qt.Checked if differs and ticked else Qt.Unchecked)
        color = self.palette().color(QPalette.Active if differs else QPalette.Disabled,
                                     QPalette.Text)
        for column in (NAME, OLD, NEW):
            self.values.item(row, column).setForeground(color)

    def _kind(self, row):
        return self.values.item(row, NAME).data(Qt.UserRole).kind

    def _edit_value(self, row, text):
        self.values.blockSignals(True)
        self._set_value(row, text, True)
        self.values.blockSignals(False)
        self._ticks_changed()

    def _edit_name(self, row, text):
        if text:        # a chapter always has a name
            self.names.names[row] = text
            self._set_name(row, text)
            self.chapters.setChecked(True)

    def _set_name(self, row, text):
        item = _cell(text, text)
        item.setData(Qt.UserRole, text)
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsEditable)
        self.names_table.setItem(row, 2, item)

    def _show_names(self, names):
        self.names, self.waiting = names, False
        self.names_note.setText(names.note)
        self.names_note.setVisible(bool(names.note))
        self.tabs.setTabText(1, f"Chapter names ({len(names.names)})" if names.names
                             else "Chapter names")
        self.names_table.setRowCount(len(names.names))
        for row, (new, (start, old)) in enumerate(zip(names.names, self.book.chapters)):
            seconds = int(start)
            clock = f"{seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}"
            for column, text in enumerate((clock, old)):
                item = _cell(text, text)
                item.setFlags(Qt.ItemIsEnabled)
                self.names_table.setItem(row, column, item)
            self._set_name(row, new)
        self.chapters.setEnabled(bool(names.names))
        self.chapters.setChecked(names.suggested)
        self._ticks_changed()

    def ticked(self):
        return {self.values.item(row, NAME).data(Qt.UserRole).name:
                self.values.item(row, NEW).data(Qt.UserRole)
                for row in range(self.values.rowCount())
                if self.values.item(row, TICK).checkState() == Qt.Checked}

    def _ticks_changed(self):
        self.use.setEnabled(bool(self.selected() and not self.waiting and (
            self.ticked() or self.cover.isChecked() or self.chapters.isChecked())))

    def take_over(self):
        self.setFocus()     # finishes a cell that is still being typed in
        choice, result, source = Choice(self.ticked()), self.selected(), self.source
        if self.chapters.isChecked():
            choice.chapters = self.names.names
        if not self.cover.isChecked():
            self.chosen[self.at] = choice
            self.next_book()
            return

        def with_cover(data, problem):
            if data and not QImage.fromData(data).isNull():
                choice.cover = data
                self.chosen[self.at] = choice
                self.next_book()
            else:
                self.status.setText(self._explain(problem) if problem else
                                    "The cover could not be downloaded.")
                self.use.setEnabled(True)

        self.use.setEnabled(False)
        self.status.setText("Getting the cover…")
        self._start(lambda stopped: lookup.download_cover(source, result, stopped), with_cover)
