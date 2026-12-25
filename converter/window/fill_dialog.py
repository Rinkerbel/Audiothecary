"""The window that fills in tags from the names of the files and from the files next to them."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPushButton,
    QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout,
)

from converter.books import fill, name_parser, settings, side_files
from converter.books.fields import default_fields
from converter.window.widgets import BothEnds, CutTips, OkCancel, Ticks, line_up, wrap

LABELS = {field.name: field.label for field in default_fields()} | {
    "SUBTITLE": "Subtitle", fill.COVER: "Cover", fill.CHAPTERS: "Chapters"}
PLACES = {"title": "Title", "author": "Author", "narrator": "Narrator", "series": "Series", "part": "Part", "year": "Year",
          "genre": "Genre", "publisher": "Publisher", "asin": "ASIN", "isbn": "ISBN", "skip": "Anything"}
WIDTHS = {"title": 230, "series": 200, "SUBTITLE": 150, "part": 70, "DATE": 95, "DESCRIPTION": 200}
FILE = 0


class _Cells(Ticks):
    """The books of a series often differ only at the end of their titles."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.textElideMode = Qt.ElideMiddle


class FillDialog(QDialog):
    """A row for every book with its file name, and a column for every field that something was found for.

    chosen() has the offers that were ticked. Nothing is changed here.
    """

    def __init__(self, books, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Fill in from files")
        self.books, self.offers, self.cells = books, [], {}
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.beside = {id(book): side_files.read(book) for book in books}
        finally:
            QApplication.restoreOverrideCursor()
        self.pattern = QLineEdit(clearButtonEnabled=True)
        self.pattern.setPlaceholderText("Automatic")
        self.pattern.setAccessibleName("Pattern for the file names")
        self.later = QTimer(self, singleShot=True, interval=150 if len(books) > 50 else 0)
        self.later.timeout.connect(self.refresh)
        self.pattern.textChanged.connect(lambda: self.later.start())
        self.fitting = QPushButton("Patterns that fit")
        self.fitting.setMenu(QMenu(self.fitting))
        self.fitting.menu().aboutToShow.connect(self._fill_menu)
        self.take = QPushButton("Use the selected file name")
        self.take.setToolTip(wrap("Puts the name of the selected file in the field. Then select a part of it, such as the "
                                  "author, and press the button for that."))
        self.take.clicked.connect(self.take_name)
        top = QHBoxLayout()
        top.addWidget(QLabel("File names:"))
        top.addWidget(self.pattern, 1)
        top.addWidget(self.fitting)
        top.addWidget(self.take)
        places = QHBoxLayout()
        places.setSpacing(4)
        places.addWidget(QLabel("Selected part is:"))
        for name, label in PLACES.items():
            button = QToolButton(text=label)
            button.setFocusPolicy(Qt.NoFocus)       # so that the selection stays
            button.setToolTip(wrap(f"Puts %{name}% in place of the selected text."))
            button.clicked.connect(lambda _=False, name=name: self.put(name))
            places.addWidget(button)
        places.addStretch()
        self.about = QLabel(wordWrap=True)
        self.table = QTableWidget(len(books), 1)
        self.table.setHorizontalHeaderLabels(["File"])
        line_up(self.table)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.setColumnWidth(FILE, 330)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setItemDelegate(_Cells(self.table))
        self.table.setItemDelegateForColumn(FILE, BothEnds(self.table))
        self.table.itemChanged.connect(self._count)
        self.table.horizontalHeader().sectionClicked.connect(self.tick_column)
        CutTips(self.table)
        self.note = QLabel(wordWrap=True)
        empty, everything, nothing = (QPushButton(text) for text in ("Only empty fields", "All", "None"))
        self.box = OkCancel(self)
        bottom = QHBoxLayout()
        for button, which in ((empty, lambda offer: offer.fills), (everything, lambda offer: True),
                              (nothing, lambda offer: False)):
            button.clicked.connect(lambda _=False, w=which: self.tick(w))
            bottom.addWidget(button)
        for button in (self.fitting, self.take, empty, everything, nothing):
            button.setAutoDefault(False)
        bottom.addStretch()
        bottom.addWidget(self.box)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(places)
        layout.addWidget(self.about)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.note)
        layout.addLayout(bottom)
        self.resize(1080, 600)
        settings.keep_size(self, "fill_in")
        self.refresh()

    # ---- the pattern

    def _fill_menu(self):
        """Each says what it would read, so that nobody has to know how a pattern is written."""
        menu, count = self.fitting.menu(), len(self.books)
        menu.clear()
        menu.addAction("Automatic", lambda: self.pattern.setText(""))
        menu.addSeparator()
        for pattern, fits, values in name_parser.fitting(self.books, settings.load_patterns(settings.store))[:10]:
            read = ", ".join(f"{LABELS[name]}: {text}" for name, text in values.items())
            text = f"{pattern}\t{f'{fits} of {count}. ' if count > 1 else ''}{read}"
            menu.addAction(text.replace("&", "&&"), lambda pattern=pattern: self.pattern.setText(pattern))
        if len(menu.actions()) < 3:
            menu.addAction("None of the usual ones").setEnabled(False)

    def _row(self):
        return max(0, self.table.currentRow())

    def take_name(self):
        self.pattern.setText(name_parser.shown(self.books[self._row()], self._pattern()))
        self.pattern.setFocus()

    def put(self, name):
        """The selected part of the text becomes this field, without the spaces around it."""
        place, start, chosen = f"%{name}%", self.pattern.selectionStart(), self.pattern.selectedText()
        if chosen.strip():
            start += len(chosen) - len(chosen.lstrip())
            self.pattern.setSelection(start, len(chosen.strip()))
        self.pattern.insert(place)
        self.pattern.setFocus()

    def _pattern(self):
        text = self.pattern.text().strip()
        return "" if text.casefold() == "automatic" else text

    # ---- the list

    def refresh(self, *_):
        pattern, problem, unread = self._pattern(), "", set()
        try:
            self.offers = fill.offers(self.books, pattern, self.beside)
            if pattern:
                unread = {id(book) for book in self.books if not name_parser.with_pattern(book, pattern)}
        except ValueError as error:
            self.offers, problem = [], str(error)
        fits = len(self.books) - len(unread)
        self.about.setText(problem or (
            f"The pattern fits {fits} of {len(self.books)} file names. The other names are grey." if unread else
            "The pattern fits every file name." if pattern else
            "The names are read automatically. If that is wrong, choose a pattern, or make one from a file name."))
        names = sorted({offer.name for offer in self.offers}, key=fill.ORDER.index)
        self.table.blockSignals(True)
        before = [self.table.horizontalHeaderItem(column).data(Qt.UserRole) for column in range(self.table.columnCount())]
        self.table.setColumnCount(1 + len(names))
        self.cells = {}
        for column, name in enumerate(names, 1):
            heading = QTableWidgetItem(LABELS[name])
            heading.setData(Qt.UserRole, name)
            heading.setToolTip(wrap("Click to tick or clear the whole column"))
            self.table.setHorizontalHeaderItem(column, heading)
            if column >= len(before) or before[column] != name:
                self.table.setColumnWidth(column, WIDTHS.get(name, 140))
        places = {(id(offer.book), offer.name): offer for offer in self.offers}
        for row, book in enumerate(self.books):
            file = QTableWidgetItem(name_parser.shown(book, pattern))
            file.setToolTip(wrap(str(book.path)))
            if id(book) in unread:
                file.setForeground(self.palette().color(QPalette.PlaceholderText))
            self.table.setItem(row, FILE, file)
            for column, name in enumerate(names, 1):
                self.table.setItem(row, column, self._cell(places.get((id(book), name)), book, name, row, column))
        self.table.blockSignals(False)
        self._count()

    def _cell(self, offer, book, name, row, column):
        """An offer with its tick, or in grey what the book has already."""
        if offer:
            text = " ".join(offer.new.split())
            cell = QTableWidgetItem(text if offer.fills else f"{text}  (now {' '.join(offer.now.split())})")
            cell.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            cell.setCheckState(Qt.Checked if offer.fills else Qt.Unchecked)
            cell.setToolTip(wrap(f"New: {offer.new}\nNow: {offer.now or 'empty'}\nFrom: {offer.source}"))
            self.cells[row, column] = offer
            return cell
        now = (("There already" if book.has_cover else "") if name == fill.COVER else
               f"{len(book.chapters)} chapters" if name == fill.CHAPTERS and book.chapters else
               "" if name == fill.CHAPTERS else " ".join(book.get(name).split()))
        cell = QTableWidgetItem(now)
        cell.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        cell.setForeground(self.palette().color(QPalette.PlaceholderText))
        cell.setToolTip(wrap(now))
        return cell

    def _ticked(self, place):
        return self.table.item(*place).checkState() == Qt.Checked

    def _set(self, places, on):
        self.table.blockSignals(True)
        for place in places:
            self.table.item(*place).setCheckState(Qt.Checked if on(self.cells[place]) else Qt.Unchecked)
        self.table.blockSignals(False)
        self._count()

    def tick(self, which):
        self._set(self.cells, which)

    def tick_column(self, column):
        places = [place for place in self.cells if place[1] == column]
        on = not all(map(self._ticked, places))
        self._set(places, lambda offer: on)

    def chosen(self):
        return [offer for place, offer in self.cells.items() if self._ticked(place)]

    def _count(self, *_):
        chosen = self.chosen()
        books, over = len({id(offer.book) for offer in chosen}), sum(not offer.fills for offer in chosen)
        lines = [line for side in self.beside.values() for line in side.problems]
        if not self.offers:
            lines.insert(0, "Nothing new was found.")
        elif chosen:
            lines.insert(0, f"{len(chosen)} of {len(self.offers)} are filled in, for {books} "
                            f"book{'' if books == 1 else 's'}." + (f" {over} replace{'s' if over == 1 else ''} what is there now."
                                                                   if over else ""))
        self.note.setText("\n".join(lines[:4]))
        self.box.button(OkCancel.Ok).setEnabled(bool(chosen))

    def accept(self):
        if self.later.isActive():
            self.later.stop()
            self.refresh()
        if self._pattern() and self.offers:
            settings.save_pattern(settings.store, self._pattern())
        super().accept()
