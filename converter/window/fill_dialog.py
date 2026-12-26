"""The window that fills in tags from the names of the files and from the files next to them."""

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPushButton,
    QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidgetAction,
)

from converter.books import fill, name_parser, naming, settings, side_files
from converter.books.fields import as_shown, default_fields
from converter.window.widgets import CutTips, OkCancel, Ticks, WholeRows, line_up, wrap

LABELS = {field.name: field.label for field in default_fields()} | {
    "SUBTITLE": "Subtitle", fill.COVER: "Cover", fill.CHAPTERS: "Chapters"}
PLACES = naming.PLACES | {"skip": "Anything"}
WIDTHS = {"title": 230, "series": 200, "SUBTITLE": 150, "part": 70, "DATE": 95, "DESCRIPTION": 200}
FILE = 0
LEVELS = 3          # the file and the folders around it that are always shown


class _Cells(Ticks):
    """The books of a series often differ only at the end of their titles."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.textElideMode = Qt.ElideMiddle


class _Name(QLineEdit):
    """The name of a file, of which a part can be selected. It shows its end, where the books of a series differ."""

    def __init__(self):
        super().__init__(readOnly=True, frame=False)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setCursor(Qt.IBeamCursor)

    def show_name(self, text, fits):
        if text != self.text():
            self.setText(text)
        self.setCursorPosition(len(text))
        colors = QPalette(self.parent().palette()) if self.parent() else QPalette()
        colors.setColor(QPalette.Base, Qt.transparent)
        if not fits:
            colors.setColor(QPalette.Text, colors.color(QPalette.PlaceholderText))
        self.setPalette(colors)


class _Fitting(QMenu):
    """The patterns with what they read, each column as wide as it needs. The columns of a normal menu cannot be told apart
    from the space for keys, which makes it far too wide."""

    chosen = Signal(str)
    MOST = 420          # pixels for what a pattern reads. The rest is in its tooltip

    def __init__(self, parent):
        super().__init__(parent)
        self.table = QTableWidget(0, 3)
        self.table.setAccessibleName("Patterns that fit")
        self.table.horizontalHeader().hide()
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setMinimumSectionSize(1)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setFrameShape(QFrame.NoFrame)
        self.table.setMouseTracking(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setItemDelegate(WholeRows(self.table))
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.entered.connect(lambda index: self.table.selectRow(index.row()))
        self.table.clicked.connect(lambda index: self.take(index.row()))
        self.table.installEventFilter(self)
        CutTips(self.table)
        action = QWidgetAction(self)
        action.setDefaultWidget(self.table)
        self.addAction(action)
        self.patterns = []

    def show_rows(self, rows):
        rows = [("Automatic", "", ""), *(rows or [("None of the usual ones", "", "")])]
        self.patterns = ["", *(pattern for pattern, fits, _ in rows[1:] if fits)]
        self.table.clearSelection()
        self.table.setRowCount(len(rows))
        for row, texts in enumerate(rows):
            for column, text in enumerate(texts):
                item = QTableWidgetItem(text)
                item.setToolTip(wrap(text))
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable if row < len(self.patterns) else Qt.NoItemFlags)
                self.table.setItem(row, column, item)
        self.table.resizeColumnsToContents()
        self.table.resizeRowsToContents()
        for column, room in enumerate((14, 14, 6)):
            self.table.setColumnWidth(column, min(self.table.columnWidth(column) + room, self.MOST))
        self.table.setFixedSize(self.table.horizontalHeader().length(), self.table.verticalHeader().length())

    def showEvent(self, event):
        super().showEvent(event)
        self.table.setFocus()
        self.table.selectRow(0)

    def eventFilter(self, table, event):
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.take(self.table.currentRow())
            return True
        if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            self.close()
            return True
        return super().eventFilter(table, event)

    def take(self, row):
        if 0 <= row < len(self.patterns):
            self.close()
            self.chosen.emit(self.patterns[row])


class FillDialog(QDialog):
    """A row for every book with its file name, and a column for every field that something was found for.

    chosen() has the offers that were ticked. Nothing is changed here. With only_pattern, it is about how the names are read,
    which is then in self.read_as, and there are no ticks: every empty field gets filled.
    """

    def __init__(self, books, parent=None, only_pattern=False, pattern=""):
        super().__init__(parent)
        self.only_pattern, self.read_as = only_pattern, pattern
        self.setWindowTitle("How to read the file names" if only_pattern else "Fill in from files")
        self.books, self.offers, self.cells = books, [], {}
        self.wanted = set()     # the fields that the user chose a part of a name for
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.beside = {id(book): side_files.read(book) for book in books}
        finally:
            QApplication.restoreOverrideCursor()
        self.pattern = QLineEdit(pattern, clearButtonEnabled=True)
        self.pattern.setPlaceholderText("Automatic")
        self.pattern.setAccessibleName("Pattern for the file names")
        self.later = QTimer(self, singleShot=True, interval=150 if len(books) > 50 else 0)
        self.later.timeout.connect(self.refresh)
        self.pattern.textChanged.connect(lambda: self.later.start())
        self.fitting = QPushButton("Patterns that fit")
        self.fitting.setMenu(_Fitting(self.fitting))
        self.fitting.menu().aboutToShow.connect(self._fill_menu)
        self.fitting.menu().chosen.connect(self.pattern.setText)
        top = QHBoxLayout()
        top.addWidget(QLabel("File names:"))
        top.addWidget(self.pattern, 1)
        top.addWidget(self.fitting)
        places = QHBoxLayout()
        places.setSpacing(4)
        places.addWidget(QLabel("The selected part of a name is:"))
        for name, label in PLACES.items():
            button = QToolButton(text=label)
            button.setFocusPolicy(Qt.NoFocus)       # so that the selection stays
            button.setToolTip(wrap("Select a part of a file name in the list first"))
            button.clicked.connect(lambda _=False, name=name: self.put(name))
            places.addWidget(button)
        places.addStretch()
        self.about = QLabel(wordWrap=True)
        self.table = QTableWidget(len(books), 1)
        self.table.setHorizontalHeaderLabels(["File"])
        line_up(self.table)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.setColumnWidth(FILE, 400)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        # A selected cell has the colour of selected text, which could then not be seen in the name of a file.
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setItemDelegate(_Cells(self.table))
        self.names = [_Name() for _ in books]
        for row, name in enumerate(self.names):
            name.setToolTip(wrap(str(books[row].path)))
            name.selectionChanged.connect(lambda name=name: self._only_selection(name))
            self.table.setCellWidget(row, FILE, name)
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
            if only_pattern:
                button.hide()
        for button in (self.fitting, empty, everything, nothing):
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
        rows, count = [], len(self.books)
        for pattern, fits, values in name_parser.fitting(self.books, settings.load_patterns(settings.store))[:10]:
            read = ", ".join(f"{LABELS[name]}: {text}" for name, text in values.items())
            rows.append((pattern, f"{fits} of {count}", read))
        self.fitting.menu().show_rows(rows)

    def _only_selection(self, name):
        """One part of one name is selected at a time."""
        if name.hasSelectedText():
            for other in self.names:
                if other is not name and other.hasSelectedText():
                    other.deselect()

    def put(self, name):
        """The part of a name that is selected in the list becomes this field. Without one, it goes into the pattern."""
        if chosen := next((one for one in self.names if one.hasSelectedText()), None):
            start = chosen.selectionStart()
            pattern = name_parser.mark(chosen.text(), self._pattern(), start, start + len(chosen.selectedText()), name)
            chosen.deselect()
            self.wanted.add(name_parser.PLACES.get(name, name))
            self.pattern.setText(pattern)
            return
        start, chosen = self.pattern.selectionStart(), self.pattern.selectedText()
        if chosen.strip():
            start += len(chosen) - len(chosen.lstrip())
            self.pattern.setSelection(start, len(chosen.strip()))
        self.pattern.insert(f"{{{name}}}")
        self.pattern.setFocus()

    def _pattern(self):
        text = self.pattern.text().strip()
        return "" if text.casefold() == "automatic" else text

    # ---- the list

    def refresh(self, *_):
        pattern, problem, unread, clashes = self._pattern(), "", set(), {}
        try:
            self.offers = fill.offers(self.books, pattern, self.beside)
            if pattern:
                unread = {id(book) for book in self.books if not name_parser.with_pattern(book, pattern)}
                clashes = {row: found for row, book in enumerate(self.books) if id(book) in unread
                           and (found := name_parser.clashes(book, pattern))}
        except ValueError as error:
            self.offers, problem = [], str(error)
        self.readable = not problem
        if not pattern:
            self.wanted.clear()
        fits = len(self.books) - len(unread)
        self.about.setText(problem or (
            f"The pattern fits {fits} of {len(self.books)} file names. The other names are grey."
            + (" Where a field has two values, the list shows both." if clashes else "") if unread else
            "The pattern fits every file name." if pattern else
            "The names are read automatically. If that is wrong, select a part of a file name in the list and press "
            "the button for it, or choose a pattern."))
        names = sorted({offer.name for offer in self.offers} | {name for found in clashes.values() for name in found},
                       key=fill.ORDER.index)
        self.table.blockSignals(True)
        before = [self.table.horizontalHeaderItem(column).data(Qt.UserRole) for column in range(self.table.columnCount())]
        self.table.setColumnCount(1 + len(names))
        self.cells = {}
        for column, name in enumerate(names, 1):
            heading = QTableWidgetItem(LABELS[name])
            heading.setData(Qt.UserRole, name)
            if not self.only_pattern:
                heading.setToolTip(wrap("Click to tick or clear the whole column"))
            self.table.setHorizontalHeaderItem(column, heading)
            if column >= len(before) or before[column] != name:
                self.table.setColumnWidth(column, WIDTHS.get(name, 140))
        places = {(id(offer.book), offer.name): offer for offer in self.offers}
        for row, book in enumerate(self.books):
            self.names[row].show_name(name_parser.shown(book, pattern, LEVELS), id(book) not in unread)
            for column, name in enumerate(names, 1):
                if name in clashes.get(row, ()):
                    cell = QTableWidgetItem(" or ".join(f"“{text}”" for text in clashes[row][name]))
                    cell.setToolTip(wrap(f"The file name says two things, so it is not used: {cell.text()}"))
                    cell.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                    self.table.setItem(row, column, cell)
                    continue
                self.table.setItem(row, column, self._cell(places.get((id(book), name)), book, name, row, column))
        self.table.blockSignals(False)
        self._count()

    def _cell(self, offer, book, name, row, column):
        """An offer with its tick, or in grey what the book has already."""
        if offer and (offer.fills or not self.only_pattern):
            new, old = as_shown(name, offer.new), as_shown(name, offer.now)
            text = " ".join(new.split())
            cell = QTableWidgetItem(text if offer.fills else f"{text}  (now {' '.join(old.split())})")
            cell.setToolTip(wrap(f"New: {new}\nNow: {old or 'empty'}\nFrom: {offer.source}"))
            cell.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            if not self.only_pattern:
                cell.setFlags(cell.flags() | Qt.ItemIsUserCheckable)
                chosen = name in self.wanted and offer.source == fill.FILE_NAME
                cell.setCheckState(Qt.Checked if offer.fills or chosen else Qt.Unchecked)
                self.cells[row, column] = offer
            return cell
        now = (("There already" if book.has_cover else "") if name == fill.COVER else
               f"{len(book.chapters)} chapters" if name == fill.CHAPTERS and book.chapters else
               "" if name == fill.CHAPTERS else " ".join(as_shown(name, book.get(name)).split()))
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
        if self.only_pattern:
            self.note.setText("Empty fields get what is in the list. What a book has already is grey and stays."
                              if self.readable else "")
            self.box.button(OkCancel.Ok).setEnabled(self.readable)
            return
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
        self.read_as = self._pattern()
        super().accept()
