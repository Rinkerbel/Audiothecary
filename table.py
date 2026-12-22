"""The list of books: its columns, sorting and editing in place."""

import re
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import (
    QAbstractTableModel, QEvent, QItemSelectionModel, QModelIndex, QSortFilterProxyModel, Qt, Signal,
)
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QMenu, QStyle, QStyledItemDelegate, QTableView,
)

import engine
from fields import STORED_AS, default_fields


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
    parts: list | None = None   # (seconds done, seconds in total) for every part
    new_size: int = 0           # of the converted file, 0 without one that still counts
    estimate: float = 0
    saved: object = None        # the tags and cover that the converted file has
    made: object = None         # the file and the settings it was converted with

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
    key: str = ""               # the name under which its place and width are saved

    def __post_init__(self):
        self.key = self.key or self.label.casefold()


def _field_column(field):
    """The column of a tag field."""
    key = field.name.casefold()
    if key in STORED_AS and field.name not in STORED_AS:
        key = "tag:" + key      # the tag TITLE is something else than the field title
    width, shown = {"title": (260, True), "author": (140, True), "narrator": (140, True),
                    "series": (150, True), "part": (45, True)}.get(
        field.name, ({"long": 200, "number": 60, "date": 90}.get(field.kind, 120), False))
    return Column(field.label, width, lambda row: row.book.get(field.name), shown, field.name,
                  right=field.kind == "number", key=key)


# The columns after those of the tag fields.
FILE_COLUMNS = [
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


# See-through, so that they fit on the rows of a light and of a dark theme.
GREEN, RED = QColor(40, 180, 90, 70), QColor(230, 60, 50, 75)
ROW_COLORS = {"Done": GREEN, "Already converted": GREEN, "Failed": RED, "Not converted": RED}


class BookModel(QAbstractTableModel):
    edited = Signal(object)

    def __init__(self):
        super().__init__()
        self.rows, self.locked = [], False
        self.columns = []
        self.set_fields(default_fields())

    def set_fields(self, fields):
        self.beginResetModel()
        self.columns = [*map(_field_column, fields), *FILE_COLUMNS]
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.columns[section].label

    def data(self, index, role=Qt.DisplayRole):
        row, column = self.rows[index.row()], self.columns[index.column()]
        if role == Qt.EditRole:
            return column.text(row)
        if role == Qt.DisplayRole:
            text = " ".join(column.text(row).split())[:300]
            # Voice also shows the file name of a book without a title.
            return row.book.path.stem if column.key == "title" and not text else text
        if role == Qt.ToolTipRole:
            return (row.detail if column.key == "status" and row.detail else column.text(row))[:1500]
        if role == Qt.TextAlignmentRole and column.right:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.BackgroundRole and row.status in ROW_COLORS:
            return QBrush(ROW_COLORS[row.status])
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
        if (index.isValid() and self.columns[index.column()].edits and not self.locked
                and "\n" not in self.columns[index.column()].text(self.rows[index.row()])):
            flags |= Qt.ItemIsEditable
        return flags

    def setData(self, index, value, role=Qt.EditRole):
        row, column = self.rows[index.row()], self.columns[index.column()]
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
            self.dataChanged.emit(self.index(first, 0), self.index(last, len(self.columns) - 1))


class Sorter(QSortFilterProxyModel):
    def lessThan(self, left, right):
        model = self.sourceModel()
        rows, column = model.rows, model.columns[left.column()]
        key = column.sort or (lambda row: natural(column.text(row)))
        return key(rows[left.row()]) < key(rows[right.row()])


class TintedDelegate(QStyledItemDelegate):
    """Keeps the colour of a finished or failed book visible while its row is selected."""

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        tint = index.data(Qt.BackgroundRole)
        if tint and option.state & QStyle.State_Selected:
            painter.fillRect(option.rect, tint)


class BookTable(QTableView):
    def __init__(self, model):
        super().__init__()
        self.books = model
        self.sorter = Sorter()
        self.sorter.setSourceModel(model)
        self.setModel(self.sorter)
        self.setItemDelegate(TintedDelegate(self))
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

    def set_fields(self, fields):
        """Change the tag columns. The others, and those that stay, keep their place and width."""
        state, chosen = self.layout_state(), self.selected_rows()
        self.books.set_fields(fields)
        self.reset_columns()
        self.restore_layout(state)
        select = QItemSelectionModel.Select | QItemSelectionModel.Rows
        for row in chosen:
            index = self.books.index(self.books.rows.index(row), 0)
            self.selectionModel().select(self.sorter.mapFromSource(index), select)

    def reset_columns(self):
        header = self.horizontalHeader()
        for index, column in enumerate(self.books.columns):
            header.moveSection(header.visualIndex(index), index)
            self.setColumnWidth(index, column.width)
            self.setColumnHidden(index, not column.shown)
        self.setSortingEnabled(True)
        header.setSortIndicator(-1, Qt.AscendingOrder)      # the order in which they were added

    def column_menu(self):
        menu = QMenu(self)
        for index, column in enumerate(self.books.columns):
            action = menu.addAction(column.label)
            action.setCheckable(True)
            action.setChecked(not self.isColumnHidden(index))
            action.setEnabled(column.key != "title")
            action.toggled.connect(lambda on, i=index: self.setColumnHidden(i, not on))
        menu.addSeparator()
        menu.addAction("Reset columns", self.reset_columns)
        return menu

    def layout_state(self):
        header, columns = self.horizontalHeader(), self.books.columns
        return {"columns": [[columns[i].key, self.columnWidth(i) or columns[i].width,
                             not self.isColumnHidden(i)]
                            for i in map(header.logicalIndex, range(len(columns)))],
                "sort": [columns[header.sortIndicatorSection()].key
                         if 0 <= header.sortIndicatorSection() < len(columns) else "",
                         header.sortIndicatorOrder() == Qt.DescendingOrder]}

    def restore_layout(self, state):
        header, keys = self.horizontalHeader(), [column.key for column in self.books.columns]
        # Skip the columns of fields that are no longer there.
        for position, (key, width, shown) in enumerate(c for c in state["columns"] if c[0] in keys):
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
