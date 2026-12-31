"""The window that fills in tags from the names of the files and from the files next to them."""

import copy
import os

from PySide6.QtCore import QEvent, QPersistentModelIndex, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetrics, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMenu, QPlainTextEdit, QPushButton, QSizePolicy, QStyle, QStyleOptionButton, QStyleOptionViewItem,
    QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidgetAction,
)

from converter.audio import engine
from converter.books import fill, name_parser, naming, settings, side_files
from converter.books.fields import as_shown, default_fields
from converter.window import look
from converter.window.cover_menu import CoverMenu, choose_cover, convert_cover, cover_menu, save_cover
from converter.window.covers import Covers
from converter.window.path_view import PathView
from converter.window.table import CellEditing, CellFields
from converter.window.widgets import (
    PADDING, CutTips, Header, OkCancel, OneLine, Picture, Splitter, Ticks, WholeRows, column_line, line_color, row_line, wrap)
from converter.window.work import Soon

LABELS = {field.name: field.label for field in default_fields()} | {
    "SUBTITLE": "Subtitle", fill.COVER: "Cover", fill.CHAPTERS: "Chapters"}
PLACES = naming.PLACES | {"skip": "Not used"}
WIDTHS = {"title": 190, "author": 130, "narrator": 130, "series": 180, "part": 70, "DATE": 115, "GENRE": 110, "PUBLISHER": 130}
# What a name can say is a column. Everything else is only in the files next to a book, and shown below the list.
FIELDS = [name for name in fill.ORDER if name in name_parser.PLACES.values()]
MORE = [name for name in fill.ORDER if name not in FIELDS]
FILE, FIRST = 0, 1
LEVELS = 3          # the file and the folders around it that are always shown
LINES = [name for name in ("SUBTITLE", "LANGUAGE") if name in MORE]       # of these, those with a field of one line
EMPTY = "–"
TYPED = "Typed here"
OLD = Qt.UserRole + 1       # on a cell: the value that a new one replaces
SHORT = Qt.UserRole + 2     # on a file name: the same without what all names begin with


class _Cells(CellFields, Ticks):
    """A new value is bold, with the old one small and muted below it."""

    def __init__(self, parent):
        super().__init__(parent)
        # The style leaves this much beside a text, and the rest of the padding is added here.
        self.inset = PADDING - 1 - parent.style().pixelMetric(QStyle.PM_FocusFrameHMargin, None, parent)

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.state &= ~QStyle.State_HasFocus
        if option.rect.width():         # not when the size for the whole text is asked for
            option.rect = option.rect.adjusted(self.inset, 0, -self.inset, 0)
        short = index.data(SHORT)
        if short and option.fontMetrics.horizontalAdvance(option.text) > option.rect.width() - 34:
            option.text = short

    def has_number(self, index):
        return index.column() >= FIRST and FIELDS[index.column() - FIRST] == "part"

    def _small(self, font):
        small = QFont(font)
        small.setPointSizeF(small.pointSizeF() * 0.88)
        return small

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setWidth(size.width() + 2 * self.inset)
        if old := index.data(OLD):
            wide = QFontMetrics(self._small(option.font)).horizontalAdvance(old) + 2 * PADDING + 2
            size.setWidth(max(size.width(), wide))
        return size

    def paint(self, painter, option, index):
        table = self.parent()
        if option.state & QStyle.State_Selected:        # the text gets less room than the cell, so the style leaves some out
            group = QPalette.Active if option.state & QStyle.State_Active else QPalette.Inactive
            painter.fillRect(option.rect, option.palette.brush(group, QPalette.Highlight))
        if old := index.data(OLD):
            self._paint_both(painter, option, index, old)
        else:
            super().paint(painter, option, index)
        line, room = line_color(table.palette()), table.viewport().size()
        column_line(painter, option.rect, line, room.width())
        row_line(painter, option.rect, line, room.height())
        self.paint_current(painter, option, index, index.column() == FILE)

    def _paint_both(self, painter, option, index, old):
        own = QStyleOptionViewItem(option)
        self.initStyleOption(own, index)
        upper, lower = look.halves(option.rect.adjusted(PADDING, 0, -PADDING, 0), own.fontMetrics)
        painter.save()
        look.paint_text(painter, upper, own.text, own.palette.color(QPalette.Text), own.font)
        look.paint_text(painter, lower, old, own.palette.color(QPalette.PlaceholderText), self._small(option.font))
        painter.restore()


class _Cell(QTableWidgetItem):
    """typed has what somebody typed there. The field in which that happens begins with the text as it is stored."""

    def __init__(self, shown, stored):
        super().__init__(shown)
        self.stored, self.typed = stored, None

    def data(self, role):
        return self.stored if role == Qt.EditRole else super().data(role)

    def setData(self, role, value):
        if role == Qt.EditRole:
            if value == self.stored:
                return
            self.typed = value.strip()
        super().setData(role, value)


class _Table(CellEditing, QTableWidget):
    def mouseDoubleClickEvent(self, event):
        super().mouseDoubleClickEvent(event)
        if self.currentItem() and self.currentItem().flags() & Qt.ItemIsEditable:
            self.clicked_cell = QPersistentModelIndex(self.currentIndex())
            self._edit_clicked()


class _Headings(Header):
    """Headings with a box: that of the first column is for all books, and the others are for one field."""

    switched = Signal(int)
    BOX = 16

    def __init__(self, parent, boxes=True):
        super().__init__(parent)
        self.boxes, self.off, self.some = boxes, set(), False       # some is for the first one
        if boxes:
            self.setMinimumSectionSize(2 * self.padding() + self.BOX + 14)      # the box and a letter or two
        self.setSectionsClickable(True)
        self.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.sectionClicked.connect(self.switched)

    def _text(self, index):
        text = super()._text(index)
        return text if index or not self.boxes else "      " + text

    def room_after(self, index):
        return self.BOX if index and self.boxes else 0

    def box(self, rect, index):
        left = rect.left() + self.padding() if not index else rect.right() - self.BOX - 6
        return QRect(left, rect.center().y() - self.BOX // 2 + 1, self.BOX, self.BOX)

    def paintSection(self, painter, rect, index):
        super().paintSection(painter, rect, index)
        if not self.boxes or not rect.isValid():
            return
        option = QStyleOptionButton()
        option.initFrom(self)
        option.rect, option.palette = self.box(rect, index), self.parent().palette()
        option.state = QStyle.State_Enabled | (
            QStyle.State_NoChange if not index and self.some else QStyle.State_Off if index in self.off else QStyle.State_On)
        self.style().drawPrimitive(QStyle.PE_IndicatorItemViewItemCheck, option, painter, self.parent())


def _muted(text=""):
    label = QLabel(text, textFormat=Qt.PlainText)
    label.setForegroundRole(QPalette.PlaceholderText)
    return label


def _bold(widget, on=True):
    font = QFont(widget.font())
    font.setBold(on)
    widget.setFont(font)
    return widget


class _Cover(Picture):
    clicked = Signal(QPoint)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(event.position().toPoint())


class _Beside(QFrame):
    """What is no column of the list: the cover, the chapters, the description. It is from the files next to a book, or what
    somebody types here."""

    typed = Signal(str, str)        # the field and its text

    def __init__(self, box):
        super().__init__()
        self.setFrameShape(QFrame.StyledPanel)
        self.box, self.about = _bold(box), OneLine()
        self.about.setForegroundRole(QPalette.PlaceholderText)
        self.about.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.cover, self.text = _Cover(), QPlainTextEdit(tabChangesFocus=True)
        self.cover.setFixedSize(116, 116)
        self.cover.setAccessibleName(LABELS[fill.COVER])
        self.text.setAccessibleName(LABELS["DESCRIPTION"])
        self.text.setPlaceholderText("No description")
        self.text.setMinimumHeight(60)
        self.text.textChanged.connect(lambda: self.typed.emit("DESCRIPTION", self.text.toPlainText()))
        top, grid, content = QHBoxLayout(), QGridLayout(), QHBoxLayout()
        top.addWidget(self.box)
        top.addWidget(self.about, 1)
        self.first = QComboBox()
        self.first.setAccessibleName("What goes first")
        self.first.setToolTip(wrap("For fields where the file name says something else than the files next to the book. It "
                                   "counts for all books."))
        room = self.first.sizePolicy()
        room.setRetainSizeWhenHidden(True)      # or everything below would move
        self.first.setSizePolicy(room)
        top.addWidget(self.first)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(4)
        self.chapters, self.fields, self.old = QLabel(textFormat=Qt.PlainText), {}, {}
        grid.addWidget(_muted(LABELS[fill.CHAPTERS]), 0, 0)
        grid.addWidget(self.chapters, 0, 1)
        for row, name in enumerate(LINES):
            self.fields[name], self.old[name] = edit, old = QLineEdit(placeholderText=EMPTY), _muted()
            edit.setAccessibleName(LABELS[name])
            edit.setFixedWidth(200)
            edit.textEdited.connect(lambda text, name=name: self.typed.emit(name, text))
            old.setMaximumWidth(200)
            grid.addWidget(_muted(LABELS[name]), 2 * row + 1, 0)
            grid.addWidget(edit, 2 * row + 1, 1)
            grid.addWidget(old, 2 * row + 2, 1)
        facts = QVBoxLayout()
        facts.addLayout(grid)
        facts.addStretch()
        content.setSpacing(18)
        content.addWidget(self.cover, 0, Qt.AlignTop)
        content.addLayout(facts)
        content.addWidget(self.text, 1)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(content, 1)

    def show_book(self, names, columns, values, can_change):
        """names of the files, the fields in the list that come from them too, and {field: (text, old text, is new)}."""
        self.box.setText("Also from " + " and ".join(filter(None, (", ".join(names[:-1]), *names[-1:])))
                         if names else "Nothing is next to this file")
        fields = [LABELS[name].lower() if name not in ("ASIN", "ISBN") else name for name in columns]
        self.about.setText(f"The {' and '.join(filter(None, (', '.join(fields[:-1]), *fields[-1:])))} above "
                           f"come{'s' if len(fields) == 1 else ''} from there too." if fields else "")
        text, _, new = values[fill.CHAPTERS]
        self.chapters.setText(text or EMPTY)
        _bold(self.chapters, new)
        for name, edit in self.fields.items():
            text, old, new = values[name]
            if text.strip() != edit.text().strip():     # or the cursor would jump, and a space at the end would go away
                edit.setText(text)
                edit.setCursorPosition(0)
            _bold(edit, new)
            edit.setReadOnly(not can_change)
            self.old[name].setText(old)
            self.old[name].setVisible(bool(old))
        text, old, _ = values["DESCRIPTION"]
        if text.strip() != self.text.toPlainText().strip():
            self.text.blockSignals(True)
            self.text.setPlainText(text)
            self.text.blockSignals(False)
        self.text.setReadOnly(not can_change)
        self.text.setToolTip(wrap(f"Now: {old}") if old else "")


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
    """A row for every book with what it gets. The path of the chosen one is above the list, where a part of it can be
    selected, and what is in the files next to it is below.

    A cell can also be edited. That counts for this book, whatever is read from its name later.

    look_up(book, window, then) searches for a cover online.

    known has (the authors, the series) that the library knows, which tells them apart in a name.

    chosen() has the offers that are used. Nothing is changed here. With only_pattern, it is about how the names are read,
    which is then in self.read_as, and there are no boxes: every empty field gets filled.
    """

    def __init__(self, books, parent=None, only_pattern=False, pattern="", tools=None, look_up=None, known=((), ())):
        super().__init__(parent)
        self.only_pattern, self.read_as = only_pattern, pattern
        self.setWindowTitle("How to read the file names" if only_pattern else "Fill in from files")
        self.books, self.offers, self.found, self.clashes, self.unread = books, [], {}, {}, set()
        self.guessed = fill.guessed(books, known)       # what the names say without a pattern
        self.readable = True
        self.own = {}           # {(row, field): what somebody typed, or a CoverInside, which is empty for none}
        self.before, self.undone, self.typing = [], [], None    # (own as it was, the place that changed), and what is typed now
        self.tools, self.look_up, self.fetching = tools, look_up, Soon(self)
        self.covers = Covers(lambda book: engine.read_cover(book, tools), self)
        self.covers.ready.connect(self._cover_read)
        self.shown_cover = None     # a new one, or the row of the book whose own cover it is
        self.differing = {}     # see _find_differing()
        self.wanted = set()     # the fields that the user chose a part of a name for
        self.off = set()        # the fields that stay as they are, and MORE for what is below the list
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            before = {}
            self.beside = {id(book): side_files.read(book, before) for book in books}
        finally:
            QApplication.restoreOverrideCursor()
        self.later = QTimer(self, singleShot=True, interval=150 if len(books) > 50 else 0)
        self.later.timeout.connect(self.refresh)

        names = QFrame()
        names.setFrameShape(QFrame.StyledPanel)
        self.which = _muted()
        self.path = PathView()
        self.path.longest = max((name_parser.shown(book, pattern, LEVELS) for book in books), key=len, default="")
        self.pattern = QLineEdit(pattern, clearButtonEnabled=True)
        self.pattern.setPlaceholderText("Automatic")
        self.pattern.setAccessibleName("Pattern for the file names")
        self.pattern.textChanged.connect(lambda: self.later.start())
        self.fitting = QPushButton("Patterns that fit")
        self.fitting.setAutoDefault(False)
        self.fitting.setMenu(_Fitting(self.fitting))
        self.fitting.menu().aboutToShow.connect(self._fill_menu)
        self.fitting.menu().chosen.connect(self.pattern.setText)
        top, places, line = QHBoxLayout(), QHBoxLayout(), QHBoxLayout()
        top.addWidget(_bold(QLabel("Folder and file name")))
        top.addWidget(self.which)
        top.addStretch()
        places.setSpacing(4)
        places.addWidget(QLabel("The selected part is:"))
        for name, label in PLACES.items():
            button = QToolButton(text=label)
            button.setFocusPolicy(Qt.NoFocus)       # so that the selection stays
            button.setToolTip(wrap("Select a part of the folders or the file name first. It counts for all books."))
            button.clicked.connect(lambda _=False, name=name: self.put(name))
            places.addWidget(button)
        places.addStretch()
        line.addWidget(QLabel("Pattern:"))
        line.addWidget(self.pattern, 1)
        line.addWidget(self.fitting)
        self.about = QLabel(wordWrap=True)
        inside = QVBoxLayout(names)
        inside.addLayout(top)
        inside.addWidget(self.path)
        inside.addLayout(places)
        inside.addLayout(line)
        inside.addWidget(self.about)

        self.table = _Table(len(books), FIRST + len(FIELDS))
        self.headings = _Headings(self.table, not only_pattern)
        self.table.setHorizontalHeader(self.headings)
        self.table.setHorizontalHeaderLabels(["File name", *(LABELS[name] for name in FIELDS)])
        self.headings.setSectionResizeMode(QHeaderView.Interactive)
        self.table.setColumnWidth(FILE, 260)
        for column, name in enumerate(FIELDS, FIRST):
            self.table.setColumnWidth(column, WIDTHS.get(name, 100))
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(max(44, 2 * self.fontMetrics().height() + 8))
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.begin_editing()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setItemDelegate(_Cells(self.table))
        look.soften_selection(self.table)
        own = [name_parser.all_levels(book)[-1] + ("" if book.files else book.path.suffix) for book in books]
        same = self._same_start(own)
        for row, (book, name) in enumerate(zip(books, own)):
            item = QTableWidgetItem(name)
            item.setData(SHORT, "…" + name[same:] if same else "")
            item.setToolTip(wrap(str(book.originals[0].parent if book.files else book.path)))
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            if not only_pattern:
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked)
            self.table.setItem(row, FILE, item)
        CutTips(self.table)
        self.table.itemChanged.connect(self._changed)
        self.table.currentCellChanged.connect(lambda row, _, before, __: row != before and self._show_book())
        if not only_pattern:
            self.headings.switched.connect(self.switch)

        self.box = OkCancel(self)
        box = QCheckBox()
        self.replace = QCheckBox("Also replace what books have already")
        self.replace.toggled.connect(self._show)
        self.details = _Beside(box)
        box.setChecked(True)
        box.toggled.connect(self._switch_more)
        files = {name for side in self.beside.values() for _, name in side.values.values()}
        [file] = files if len(files) == 1 else ["Other files"]
        self.details.first.addItems([f"{file} before the file name", f"File name before {file if len(files) == 1 else 'other files'}"])
        if settings.store is not None and not only_pattern:
            self.details.first.setCurrentIndex(settings.store.value("Filling/name_first", 0, int))
        self.details.first.activated.connect(self._switch_first)
        self.note = QLabel(wordWrap=True)
        parts = Splitter(Qt.Vertical)
        parts.setChildrenCollapsible(False)
        parts.addWidget(self.table)
        parts.addWidget(self.details)
        parts.setStretchFactor(0, 1)
        parts.setSizes([330, 190])
        if only_pattern:
            box.setEnabled(False)
            box.setStyleSheet("QCheckBox::indicator { width: 0; height: 0; }")
            self.replace.hide()
        else:
            self.details.typed.connect(lambda name, text: self._type(max(self.table.currentRow(), 0), name, text, True))
            self.cover_menu = CoverMenu(self.details.cover, self._cover_menu)
            for keys, redo in (("Ctrl+Z", False), ("Ctrl+Y", True), ("Ctrl+Shift+Z", True)):
                QShortcut(QKeySequence(keys), self, lambda redo=redo: self.undo(redo))
        bottom = QHBoxLayout()
        bottom.addWidget(self.replace)
        bottom.addWidget(self.note, 1)
        bottom.addWidget(self.box)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(names)
        layout.addWidget(parts, 1)
        layout.addLayout(bottom)
        self.resize(1160, 820)
        settings.keep_size(self, "fill_in", list=parts)
        if books:
            self.table.selectRow(0)
        self.refresh()

    @staticmethod
    def _same_start(names):
        """How many letters all names begin with, up to the start of a word. A few are no reason to leave them out."""
        start = os.path.commonprefix(names) if len(names) > 1 else ""
        length = len(start.rstrip("0123456789")) if start else 0
        while length and start[length - 1].isalnum():
            length -= 1
        return length if length > 12 else 0

    # ---- the pattern

    def _fill_menu(self):
        """Each says what it would read, so that nobody has to know how a pattern is written."""
        rows, count = [], len(self.books)
        for pattern, fits, values in name_parser.fitting(self.books, settings.load_patterns(settings.store))[:10]:
            read = ", ".join(f"{LABELS[name]}: {text}" for name, text in values.items())
            rows.append((pattern, f"{fits} of {count}", read))
        self.fitting.menu().show_rows(rows)

    def put(self, name):
        """The selected part of the path becomes this field. Without one, it goes into the pattern."""
        if self.path.hasSelectedText():
            start = self.path.selectionStart()
            pattern = name_parser.mark(self.path.text(), self._pattern(), start, start + len(self.path.selectedText()), name)
            self.path.deselect()
            if name_parser.PLACES[name]:
                self.wanted.add(name_parser.PLACES[name])
                self.off.discard(name_parser.PLACES[name])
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

    def refresh(self, *_):
        """Reads all names again."""
        pattern, problem, self.unread, self.clashes = self._pattern(), "", set(), {}
        if not pattern:
            self.wanted.clear()
        try:
            by_name = () if self.only_pattern else FIELDS if self.details.first.currentIndex() else self.wanted
            self.offers = fill.offers(self.books, pattern, self._used_beside(), by_name, self.guessed)
            if pattern:
                self.unread = {row for row, book in enumerate(self.books) if not name_parser.with_pattern(book, pattern)}
                self.clashes = {row: found for row in self.unread if (found := name_parser.clashes(self.books[row], pattern))}
        except ValueError as error:
            self.offers, problem = [], str(error)
        self.readable = not problem
        self._find_differing(pattern)
        rows = {id(book): row for row, book in enumerate(self.books)}
        self.found = {(rows[id(offer.book)], offer.name): offer for offer in self.offers}
        fits = len(self.books) - len(self.unread)
        self.about.setText(problem or (
            f"The pattern fits {fits} of {len(self.books)} file names. The other names are grey."
            + (" Where a field has two values, the list shows both." if self.clashes else "") if self.unread else
            "The pattern fits every file name." if pattern else
            "The names are read automatically. If that is wrong, select a part and press the button for it, or choose a "
            "pattern. It counts for all books."))
        self._show()

    def _used_beside(self):
        """What is next to each book, or nothing while the box for it is off."""
        return {key: side_files.Beside() for key in self.beside} if "MORE" in self.off else self.beside

    def _find_differing(self, pattern):
        """The fields for which a name and the files next to it say something else, with what is not used: {(row, field):
        (text, source)}. Only then there is something to choose."""
        self.differing = {}
        for row, book in enumerate(self.books if self.readable and not self.only_pattern else ()):
            side = self._used_beside()[id(book)].values
            for name, text in (name_parser.with_pattern(book, pattern) if pattern else self.guessed[id(book)]).items():
                if name in side and not fill.same(name, text, side[name][0]):
                    by_name = self.details.first.currentIndex() or name in self.wanted
                    self.differing[row, name] = side[name] if by_name else (text, fill.FILE_NAME)
        self.details.first.setVisible(bool(self.differing))

    # ---- what is used

    def _is_on(self, row):
        return self.only_pattern or self.table.item(row, FILE).checkState() == Qt.Checked

    def _is_used(self, row, offer):
        if not self._is_on(row) or (offer.name if offer.name in FIELDS else "MORE") in self.off:
            return False
        return offer.fills or not self.only_pattern and (
            self.replace.isChecked() or offer.name in self.wanted and offer.source == fill.FILE_NAME)

    def chosen(self):
        if self.only_pattern:
            return []
        used = {(row, name): offer for (row, name), offer in self.found.items()
                if (row, name) not in self.own and self._is_used(row, offer)}
        for (row, name), value in self.own.items():
            book = self.books[row]
            if not self._can_change(row, name):
                continue
            if name == fill.COVER:
                if value.data or book.has_cover:
                    used[row, name] = fill.Offer(book, name, self._now(book, name), "", TYPED, value)
            elif value.strip() != book.get(name):
                used[row, name] = fill.Offer(book, name, book.get(name), value.strip(), TYPED)
        return [used[key] for key in sorted(used, key=lambda key: (key[0], fill.ORDER.index(key[1])))]

    def _can_change(self, row, name):
        """Whether what somebody typed counts. The box below the list is only about the files next to a book."""
        return not self.only_pattern and self._is_on(row) and name not in self.off

    def _changed(self, item):
        """A box or a text."""
        if item.column() < FIRST:
            self._show()
        elif item.typed is not None:
            self._type(item.row(), FIELDS[item.column() - FIRST], item.typed)

    def _type(self, row, name, value, goes_on=False):
        """goes_on is for a field that says so with every letter. All of them are one step for undo()."""
        off = not self._is_on(row)      # below the list, a book without a tick can be changed too, and then gets one
        if off or not goes_on or self.typing != (row, name):
            self.before.append((dict(self.own), row, off))
        self.typing, self.undone = (row, name) if goes_on else None, []
        self.own[row, name] = value
        self._show_one(row, True if off else None)

    def undo(self, redo=False):
        """What was typed, one step back or forth."""
        steps, others = (self.undone, self.before) if redo else (self.before, self.undone)
        if not steps:
            return
        own, row, ticked = steps.pop()
        others.append((self.own, row, ticked))
        self.own, self.typing = own, None
        self._show_one(row, redo if ticked else None)
        self.table.setCurrentCell(row, max(self.table.currentColumn(), FIRST))

    def _show_one(self, row, tick=None):
        """tick is for a book whose own box changes with it."""
        self.table.blockSignals(True)
        if tick is not None:
            self.table.item(row, FILE).setCheckState(Qt.Checked if tick else Qt.Unchecked)
            self.table.blockSignals(False)
            self._show()
            return
        self._show_row(row)
        self.table.blockSignals(False)
        self._show_book()
        self._count()

    def switch(self, column):
        """All books, or one field of all of them, on or off."""
        if column >= FIRST:
            self.off ^= {FIELDS[column - FIRST]}
        else:
            on = not all(map(self._is_on, range(len(self.books))))
            self.table.blockSignals(True)
            for row in range(len(self.books)):
                self.table.item(row, FILE).setCheckState(Qt.Checked if on else Qt.Unchecked)
            self.table.blockSignals(False)
        self._show()

    def _switch_more(self, on):
        (self.off.discard if on else self.off.add)("MORE")
        self.refresh()

    def _switch_first(self, name):
        if settings.store is not None:
            settings.store.setValue("Filling/name_first", name)
        self.refresh()

    # ---- the cover

    def _as_filled(self, row):
        """The book with what it would get, to look for its cover."""
        book = copy.copy(self.books[row])
        book.tags = {name: list(values) for name, values in book.tags.items()}
        for offer in self.chosen():
            if offer.book is self.books[row] and offer.name not in (fill.COVER, fill.CHAPTERS):
                book.set(offer.name, offer.new)
        return book

    def _cover(self, row):
        """The new cover of a book, as something with read_bytes(), or None if it stays as it is."""
        offer = self.found.get((row, fill.COVER))
        if (row, fill.COVER) in self.own and self._can_change(row, fill.COVER):
            return self.own[row, fill.COVER]
        return offer.value if offer and self._is_used(row, offer) else None

    def _show_cover(self, row):
        new, picture = self._cover(row), self.details.cover
        shown = row if new is None else new
        if self.shown_cover is shown:
            return
        self.shown_cover = shown
        # An answer for the book before is of no use any more.
        known = self.covers.find(self.books[row] if new is None else None)
        if new is None:
            picture.show_picture(*((known[0],) if known else (None, None)))
            return
        try:
            picture.show_picture(new.read_bytes())
        except OSError:
            picture.show_picture(None)

    def _cover_read(self, book, image, _):
        if isinstance(self.shown_cover, int) and self.books[self.shown_cover] is book:
            self.details.cover.show_picture(image)

    def _cover_menu(self):
        row = max(self.table.currentRow(), 0)
        book, new, own = self.books[row], self._cover(row), self.own.get((row, fill.COVER))
        there = book.has_cover if new is None else new is not own or bool(own.data)

        def use(data):
            self._type(row, fill.COVER, side_files.CoverInside("The cover", data))

        def read():
            return engine.read_cover(book, self.tools) if new is None else new.read_bytes()
        return cover_menu(
            self, lambda: choose_cover(self, self.fetching, book.path.parent, use),
            self.look_up and (lambda: self.look_up(self._as_filled(row), self, use)),
            lambda: convert_cover(self, self.fetching, read, use),
            lambda: save_cover(self, self.fetching, read, book), lambda: use(b""), True, there, there)

    # ---- what is shown

    def _now(self, book, name):
        """What a book has."""
        if name == fill.COVER:
            return "There already" if book.has_cover else ""
        if name == fill.CHAPTERS:
            return str(len(book.chapters) or "")
        return as_shown(name, book.get(name))

    def _value(self, row, name):
        """(text, the old text that it replaces, whether it is new)"""
        offer, now = self.found.get((row, name)), self._now(self.books[row], name)
        if (row, name) in self.own and self._can_change(row, name):
            if name == fill.COVER:
                return "", "", True
            text = self.own[row, name]
            return (now, "", False) if text.strip() == self.books[row].get(name) else (as_shown(name, text), now, True)
        if not offer or not self._is_used(row, offer):
            return now, "", False
        return str(len(offer.value)) if name == fill.CHAPTERS else as_shown(name, offer.new), now, True

    def _show(self, *_):
        self.table.blockSignals(True)
        self.table.setUpdatesEnabled(False)
        for row in range(len(self.books)):
            self._show_row(row)
        self.table.setUpdatesEnabled(True)
        self.table.blockSignals(False)
        on = [self._is_on(row) for row in range(len(self.books))]
        self.headings.off = {FIELDS.index(name) + FIRST for name in self.off if name in FIELDS} | ({FILE} if not any(on) else set())
        self.headings.some = any(on) and not all(on)
        self.headings.viewport().update()
        self._show_book()
        self._count()

    def _show_row(self, row):
        muted, usual = (self.palette().color(role) for role in (QPalette.PlaceholderText, QPalette.Text))
        bold, on, book = QFont(self.table.font()), self._is_on(row), self.books[row]
        bold.setBold(True)
        self.table.item(row, FILE).setForeground(usual if on and row not in self.unread else muted)
        for column, name in enumerate(FIELDS, FIRST):
            offer, own = self.found.get((row, name)), (row, name) in self.own
            both = None if own else self.clashes.get(row, {}).get(name)
            text, old, new = self._value(row, name)
            text, old = " ".join(text.split()), " ".join(old.split())
            cell = _Cell(text or EMPTY, "" if both else book.get(name) if not new else
                         self.own[row, name] if own else offer.new)
            cell.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            if not self.only_pattern and self._can_change(row, name):
                cell.setFlags(cell.flags() | Qt.ItemIsEditable)
            cell.setToolTip(wrap(text))
            if both:
                cell.setText(" or ".join(f"“{value}”" for value in both))
                cell.setToolTip(wrap(f"The file name says two things, so it is not used: {cell.text()}"))
            elif new:
                cell.setFont(bold)
                cell.setData(OLD, old)
                cell.setToolTip(wrap(f"New: {text or 'empty'}\nNow: {old or 'empty'}\nFrom: {TYPED if own else offer.source}"))
            elif offer:
                cell.setToolTip(wrap(f"Stays: {text or 'empty'}\n{offer.source}: {as_shown(name, offer.new)}"))
            if (row, name) in self.differing and not own and not both:
                other, source = self.differing[row, name]
                cell.setToolTip(cell.toolTip() + wrap(f"Not used: {as_shown(name, other)}\nFrom: {source}"))
            cell.setForeground(usual if on and text and not both else muted)
            self.table.setItem(row, column, cell)

    def _show_book(self):
        """The path of the chosen book, and what is next to it."""
        row = max(self.table.currentRow(), 0)
        if not self.books:
            return
        book, pattern = self.books[row], self._pattern()
        self.which.setText(f"Book {row + 1} of {len(self.books)}" if len(self.books) > 1 else "")
        text, parts = name_parser.shown(book, pattern, LEVELS), []
        if self.readable and row not in self.unread or row in self.clashes:
            values = {} if pattern else self.guessed[id(book)]
            parts = [(start, end, LABELS[name]) for start, end, name in name_parser.spans(text, pattern, values)]
        self.path.show_path(text, parts, row not in self.unread or row in self.clashes)
        side = self.beside[id(book)]
        names = [name for _, name in side.values.values()] + [side.chapters_from] + ([side.cover.name] if side.cover else [])
        columns = [name for name in FIELDS if (row, name) not in self.own
                   and (offer := self.found.get((row, name))) and offer.source != fill.FILE_NAME
                   and self._is_used(row, offer)]
        self.details.show_book(list(dict.fromkeys(filter(None, names))), columns,
                               {name: self._value(row, name) for name in MORE}, not self.only_pattern)
        self._show_cover(row)

    def _count(self):
        if self.only_pattern:
            self.note.setText("Only empty fields get filled. What a book has already stays." if self.readable else "")
            self.box.button(OkCancel.Ok).setEnabled(self.readable)
            return
        chosen = self.chosen()
        books = len({id(offer.book) for offer in chosen})
        lines = [line for side in self.beside.values() for line in side.problems]
        if not self.offers and not chosen:
            lines.insert(0, "Nothing new was found." if self.readable else "")
        else:
            lines.insert(0, f"{books} of {len(self.books)} books change." if len(self.books) > 1 else
                         "" if chosen else "Nothing changes.")
        self.note.setText("\n".join(filter(None, lines[:4])))
        self.box.button(OkCancel.Ok).setEnabled(bool(chosen))

    def done(self, result):
        self.covers.find(None)
        self.covers.pool.shutdown(wait=False, cancel_futures=True)
        super().done(result)

    def accept(self):
        if self.later.isActive():
            self.later.stop()
            self.refresh()
        if self._pattern() and self.offers:
            settings.save_pattern(settings.store, self._pattern())
        self.read_as = self._pattern()
        super().accept()
