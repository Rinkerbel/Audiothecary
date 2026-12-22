"""The list of books: its columns, sorting and editing in place."""

import re
from dataclasses import dataclass, field
from typing import Callable

from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPalette
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QMenu, QTableView

import engine


def clock(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes // 60}:{minutes % 60:02}:{seconds:02}"


def megabytes(size):
    return f"{size / 1e6:.0f} MB" if size >= 1e7 else f"{size / 1e6:.1f} MB"


@dataclass(eq=False)
class Row:
    book: engine.Book
    status: str = "Ready"
    detail: str = ""
    seconds: float = 0          # converted so far
    started: float = 0
    new_size: int = 0           # 0 until it is converted
    estimate: float = 0
    saved: object = None        # the tags and cover that the converted file has

    def edits(self):
        return {name: list(values) for name, values in self.book.tags.items()}, self.book.new_cover

    def has_unsaved_edits(self):
        return self.book.is_edited() if self.saved is None else self.saved != self.edits()


@dataclass
class Column:
    label: str
    width: int
    text: Callable
    shown: bool = False
    edits: str = ""             # the tag or field that editing changes
    sort: Callable | None = None
    right: bool = False
    key: str = field(init=False)

    def __post_init__(self):
        self.key = self.label.casefold()


def _tag(label, width, name, shown=False, **more):
    return Column(label, width, lambda row: row.book.get(name), shown, name, **more)


COLUMNS = [
    _tag("Title", 260, "title", True),
    _tag("Author", 140, "author", True),
    _tag("Narrator", 140, "narrator", True),
    _tag("Series", 150, "series", True),
    _tag("Part", 45, "part", True, right=True),
    _tag("Genre", 100, "GENRE"),
    _tag("Date", 80, "DATE"),
    _tag("Publisher", 120, "PUBLISHER"),
    _tag("Language", 70, "LANGUAGE"),
    _tag("Subtitle", 150, "SUBTITLE"),
    _tag("Track title", 150, "TITLE"),
    _tag("Album artist", 120, "ALBUMARTIST"),
    _tag("Track number", 60, "TRACKNUMBER", right=True),
    _tag("Copyright", 150, "COPYRIGHT"),
    _tag("Description", 200, "DESCRIPTION"),
    _tag("Comment", 200, "COMMENT"),
    _tag("ASIN", 100, "ASIN"),
    Column("Cover", 50, lambda r: "Yes" if r.book.has_cover else "No"),
    Column("File name", 200, lambda r: r.book.path.name),
    Column("Folder", 250, lambda r: str(r.book.path.parent)),
    Column("Codec", 60, lambda r: r.book.codec),
    Column("Bitrate", 75, lambda r: f"{r.book.bitrate // 1000} kbps", sort=lambda r: r.book.bitrate,
           right=True),
    Column("Channels", 65, lambda r: str(r.book.channels), right=True),
    Column("Chapters", 65, lambda r: str(len(r.book.chapters)), True, right=True),
    Column("Length", 70, lambda r: clock(r.book.duration), True, sort=lambda r: r.book.duration,
           right=True),
    Column("Size", 70, lambda r: megabytes(r.book.size), True, sort=lambda r: r.book.size,
           right=True),
    Column("New size", 75, lambda r: megabytes(r.new_size) if r.new_size
           else "~" + megabytes(r.estimate), True, sort=lambda r: r.new_size or r.estimate,
           right=True),
    Column("Status", 175, lambda r: r.status, True),
]


def natural(text):
    """Sorts 2 before 10, and empty cells last."""
    parts = re.split(r"(\d+)", text.casefold())
    return (not text, [(0, int(p), "") if p.isdecimal() else (1, 0, p) for p in parts if p])


class BookModel(QAbstractTableModel):
    edited = Signal(object)

    def __init__(self):
        super().__init__()
        self.rows, self.locked = [], False

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLUMNS[section].label

    def data(self, index, role=Qt.DisplayRole):
        row, column = self.rows[index.row()], COLUMNS[index.column()]
        if role == Qt.EditRole:
            return column.text(row)
        if role == Qt.DisplayRole:
            text = " ".join(column.text(row).split())[:300]
            # Voice also shows the file name of a book without a title.
            return row.book.path.stem if column.label == "Title" and not text else text
        if role == Qt.ToolTipRole:
            return (row.detail if column.label == "Status" and row.detail else column.text(row))[:1500]
        if role == Qt.TextAlignmentRole and column.right:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.FontRole and column.edits and self._is_changed(row, column):
            font = QFont()
            font.setBold(True)
            return font

    @staticmethod
    def _is_changed(row, column):
        original = engine.Book(row.book.path, tags=row.book.original_tags())
        return original.get(column.edits) != row.book.get(column.edits)

    def flags(self, index):
        flags = Qt.ItemIsSelectable | Qt.ItemIsEnabled
        # A one-line editor would lose the line breaks of long texts. The tag editor keeps them.
        if (index.isValid() and COLUMNS[index.column()].edits and not self.locked
                and "\n" not in COLUMNS[index.column()].text(self.rows[index.row()])):
            flags |= Qt.ItemIsEditable
        return flags

    def setData(self, index, value, role=Qt.EditRole):
        row, column = self.rows[index.row()], COLUMNS[index.column()]
        if role != Qt.EditRole or not column.edits or self.locked:
            return False
        if value != column.text(row):
            row.book.set(column.edits, value)
            self.edited.emit(row)
        return True

    def add(self, row):
        self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows))
        self.rows.append(row)
        self.endInsertRows()

    def remove(self, rows):
        self.beginResetModel()
        self.rows[:] = [row for row in self.rows if row not in rows]
        self.endResetModel()

    def refresh(self, row=None):
        if self.rows:
            first = self.rows.index(row) if row else 0
            last = first if row else len(self.rows) - 1
            self.dataChanged.emit(self.index(first, 0), self.index(last, len(COLUMNS) - 1))


class Sorter(QSortFilterProxyModel):
    def lessThan(self, left, right):
        rows, column = self.sourceModel().rows, COLUMNS[left.column()]
        key = column.sort or (lambda row: natural(column.text(row)))
        return key(rows[left.row()]) < key(rows[right.row()])


class BookTable(QTableView):
    def __init__(self, model):
        super().__init__()
        self.books = model
        self.sorter = Sorter()
        self.sorter.setSourceModel(model)
        self.setModel(self.sorter)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        # One click on a selected row edits the cell, a double click is for the tag editor.
        self.setEditTriggers(QAbstractItemView.SelectedClicked | QAbstractItemView.EditKeyPressed)
        self.setAlternatingRowColors(True)
        self._soften_rows()
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().hide()
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        header = self.horizontalHeader()
        header.setSectionsMovable(True)
        header.setHighlightSections(False)
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setSortIndicatorClearable(True)
        header.setContextMenuPolicy(Qt.CustomContextMenu)
        header.customContextMenuRequested.connect(
            lambda point: self.column_menu().exec(header.mapToGlobal(point)))
        self.reset_columns()

    def _soften_rows(self):
        """Every other row gets a hint of the text colour. Fusion's own colour can be bright blue."""
        palette = self.palette()
        base, text = palette.color(QPalette.Base), palette.color(QPalette.Text)
        mix = QColor(*(round(0.96 * b + 0.04 * t)
                       for b, t in zip(base.getRgb()[:3], text.getRgb()[:3])))
        # Setting it causes another palette change, which then ends here.
        if palette.color(QPalette.AlternateBase) != mix:
            palette.setColor(QPalette.AlternateBase, mix)
            self.setPalette(palette)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.PaletteChange:
            self._soften_rows()

    def reset_columns(self):
        header = self.horizontalHeader()
        for index, column in enumerate(COLUMNS):
            header.moveSection(header.visualIndex(index), index)
            self.setColumnWidth(index, column.width)
            self.setColumnHidden(index, not column.shown)
        self.setSortingEnabled(True)
        header.setSortIndicator(-1, Qt.AscendingOrder)      # the order in which they were added

    def column_menu(self):
        menu = QMenu(self)
        for index, column in enumerate(COLUMNS):
            action = menu.addAction(column.label)
            action.setCheckable(True)
            action.setChecked(not self.isColumnHidden(index))
            action.setEnabled(column.label != "Title")
            action.toggled.connect(lambda on, i=index: self.setColumnHidden(i, not on))
        menu.addSeparator()
        menu.addAction("Reset columns", self.reset_columns)
        return menu

    def layout_state(self):
        header = self.horizontalHeader()
        return {"columns": [[COLUMNS[i].key, self.columnWidth(i) or COLUMNS[i].width,
                             not self.isColumnHidden(i)]
                            for i in map(header.logicalIndex, range(len(COLUMNS)))],
                "sort": [COLUMNS[header.sortIndicatorSection()].key
                         if 0 <= header.sortIndicatorSection() < len(COLUMNS) else "",
                         header.sortIndicatorOrder() == Qt.DescendingOrder]}

    def restore_layout(self, state):
        header, keys = self.horizontalHeader(), [column.key for column in COLUMNS]
        for position, (key, width, shown) in enumerate(state["columns"]):
            if key in keys:
                index = keys.index(key)
                header.moveSection(header.visualIndex(index), position)
                self.setColumnWidth(index, max(20, int(width)))
                self.setColumnHidden(index, not shown)
        key, descending = state["sort"]
        header.setSortIndicator(keys.index(key) if key in keys else -1,
                                Qt.DescendingOrder if descending else Qt.AscendingOrder)

    def ordered_rows(self):
        """All rows from top to bottom, as they are sorted now."""
        return [self.books.rows[self.sorter.mapToSource(self.sorter.index(i, 0)).row()]
                for i in range(self.sorter.rowCount())]

    def selected_rows(self):
        chosen = sorted(index.row() for index in self.selectionModel().selectedRows())
        return [self.books.rows[self.sorter.mapToSource(self.sorter.index(i, 0)).row()]
                for i in chosen]

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.books.rows:
            painter = QPainter(self.viewport())
            painter.setPen(self.palette().placeholderText().color())
            painter.drawText(self.viewport().rect(), Qt.AlignCenter,
                             "Drop audiobooks or folders here\n\n"
                             "m4b, m4a, mp3, opus, ogg, flac and mka. Every file becomes one book.")
