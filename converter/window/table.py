"""The list of books: its columns, sorting and editing in place."""

import re
from dataclasses import dataclass
from typing import Callable, NamedTuple

from PySide6.QtCore import (
    QAbstractTableModel, QEvent, QItemSelection, QItemSelectionModel, QModelIndex, QPersistentModelIndex, QPointF, QRectF,
    QSortFilterProxyModel, Qt, QTimer, Signal,
)
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QHeaderView, QLineEdit, QStyle, QStyledItemDelegate,
    QStyleOptionViewItem, QTableView,
)

from converter.audio import engine
from converter.books import kept_heard
from converter.books.fields import INFO, STORED_AS, as_listed, default_columns, info_column
from converter.books.history import State
from converter.books.sizes import size_text
from converter.window import look, widgets
from converter.window.frames import Turning
from converter.window.widgets import (
    PADDING, Header, NumberBox, StayingMenu, column_line, line_color, paint_sheets, row_line, wrap)


def clock(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes // 60}:{minutes % 60:02}:{seconds:02}"


@dataclass(eq=False)
class Row:
    book: engine.Book
    status: str = "Ready"
    detail: str = ""
    seconds: float = 0          # converted so far
    started: float = 0
    share: float = 0            # of the work that is done
    parts: list | None = None   # (seconds done, seconds in total) for every part
    new_size: int = 0           # of the converted file, 0 without one that still counts
    estimate: float = 0
    saved: object = None        # the tags, cover and chapters that the converted file has
    made: object = None         # the file and the settings it was converted with
    there: bool = False         # whether it has a converted file
    copied: object = None       # without one, the copy of its original that only got other tags
    remarks: tuple = ()         # what Check books says about it
    colored: str = ""           # the status that the list shows with a colour behind the whole row
    known: object = None        # what the book had after the last edit, see history.py

    def __post_init__(self):
        self.use(self.book)

    def use(self, book):
        """Show this book, which was read from the file again."""
        self.book, self.known = book, State.of(book)

    @property
    def running(self):
        return self.status.startswith("Converting") or self.status in (*engine.STAGES, engine.UPDATING)

    def edits(self):
        return ({name: list(values) for name, values in self.book.tags.items()},
                self.book.new_cover, list(self.book.chapters))

    def written(self):
        """The tags of the converted file or of the copy, if there is one and this app wrote it. Other edits than those are bold."""
        return self.saved[0] if (self.there or self.copied) and self.saved is not None else None

    @property
    def settled(self):
        """The status once the converted file or the copy has all edits."""
        if self.copied and not self.there:
            return COPIED
        return "Done" if self.made and self.made[1] else CONVERTED      # without settings, it was not converted just now

    def has_unsaved_edits(self):
        return self.book.is_edited() if self.saved is None else self.saved != self.edits()


def status(row):
    """What the list shows, which also says that a book has several files."""
    files = f", {len(row.book.files)} files" if row.book.files else ""
    return row.status + (files if row.status == "Ready" else "")


def by_need(row):
    """Sorts by how much a book needs somebody: first what failed, then what Check books has something to say about, and
    finished books last."""
    kind = "attention" if look.needs_attention(row) else look.status_icon(row)
    kinds = ["bad", "attention", "stopped", "busy", "waiting", "ready", "good"]
    # Without how far it is, or books in work would keep changing places.
    return kinds.index(kind), -len(row.remarks) if kind == "attention" else 0, row.status.split(",")[0]


def joined_from(book, most=10):
    """The files of a joined book, for a tooltip."""
    names = [file.path.name for file in book.files]
    more = [f"and {len(names) - most} more"] if len(names) > most else []
    return "\n".join([f"Joined from {len(names)} files:", *names[:most], *more])


WIDER = 12          # than the numbers below, because cells got more padding later
LAYOUT = 4          # goes up when the usual widths change
# What was usual before, without WIDER, for columns that are narrower now.
OLDER_WIDTHS = {"title": 250, "author": 130, "narrator": 130, "series": 140, "part": 45, "status": 165,
                "size": 70}
WIDTHS_IN_2 = {"title": 218, "size": 70}        # the same for layout 2
WIDTHS_IN_3 = {"description": 120}
LONG = "description"                            # the column that gets the room that the others do not need
# These never get narrower or wider for it: the size and the status change during the work, and names of files can be endless.
KEPT = {"file name", "size", "status", LONG}


@dataclass
class Column:
    label: str
    width: int
    text: Callable
    shown: bool = False
    edits: str = ""             # the tag or field that editing changes
    sort: Callable | None = None
    right: bool = False
    number: bool = False        # only numbers can be typed
    key: str = ""               # the name under which its place and width are saved

    def __post_init__(self):
        self.key = self.key or self.label.casefold()
        self.width += WIDER


def sizes(row):
    """The size of the file, and of the new one."""
    new = size_text(row.new_size) if row.new_size else "~" + size_text(row.estimate) if row.estimate else ""
    return size_text(row.book.size) + (f" → {new}" if new else "")


# For the columns about the file: width, text, and what to sort by if that is not the text.
def _chapters(row):
    """Also those of a search that was stopped, unless the book has other ones."""
    now, stopped = len(row.book.chapters), kept_heard.stopped(row.book)
    if stopped and stopped.found and (now < 2 or now == stopped.found):
        return f"{stopped.found} so far"
    return str(now or "None")


FILE_COLUMNS = {
    "Cover": (50, lambda r: "Yes" if r.book.has_cover else "No"),
    "File name": (200, lambda r: f"{len(r.book.files)} files, {r.book.files[0].path.name} …"
                  if r.book.files else r.book.path.name),
    "Files": (50, lambda r: str(len(r.book.files)) if r.book.files else "",
              lambda r: len(r.book.files)),
    "Folder": (250, lambda r: str(r.book.path.parent)),
    "Container": (120, lambda r: r.book.container),
    "Codec": (60, lambda r: r.book.codec),
    "Codec profile": (90, lambda r: r.book.profile),
    "Bitrate": (75, lambda r: f"{r.book.bitrate // 1000} kbps" if r.book.bitrate else "",
                lambda r: r.book.bitrate),
    "Sample rate": (85, lambda r: f"{r.book.sample_rate} Hz" if r.book.sample_rate else "",
                    lambda r: r.book.sample_rate),
    "Channels": (65, lambda r: str(r.book.channels or ""), lambda r: r.book.channels),
    "Channel layout": (100, lambda r: r.book.channel_layout),
    "Chapters": (65, _chapters, lambda r: len(r.book.chapters)),
    "Length": (70, lambda r: clock(r.book.duration) if r.book.duration else "",
               lambda r: r.book.duration),
    "Size": (140, sizes, lambda r: r.book.size),
    "New size": (75, lambda r: size_text(r.new_size) if r.new_size else "~" + size_text(r.estimate),
                 lambda r: r.new_size or r.estimate),
    "Status": (143, lambda r: status(r), by_need),
}
# Amounts end on one line, so that they can be compared. Other numbers are more like a name.
AMOUNTS = {"length", "new size", "bitrate", "sample rate"}
INFO_BY_NAME = {info_column(label).name: values for label, values in FILE_COLUMNS.items()}
WIDTHS = {"title": 250, "author": 113, "narrator": 113, "series": 118, "part": 38, "LANGUAGE": 70, "DESCRIPTION": 240}
SHOWN = {"title", "author", "narrator", "series", "part",
         *(INFO + name for name in ("chapters", "length", "size", "status"))}
DEFAULT_NAMES = [column.name for column in default_columns()]


def make_column(field):
    shown = field.name in SHOWN or field.name not in DEFAULT_NAMES
    if field.is_info:
        width, text, *sort = INFO_BY_NAME[field.name]
        return Column(field.label, width, text, shown, sort=sort[0] if sort else None,
                      right=field.name.removeprefix(INFO) in AMOUNTS,
                      key=field.name.removeprefix(INFO))
    key = field.name.casefold()
    if INFO + key in INFO_BY_NAME or key in STORED_AS and field.name not in STORED_AS:
        key = "tag:" + key      # the tag TITLE is something else than the field title
    order = {"number": by_number, "date": by_date}.get(field.kind, natural)
    return Column(field.label, WIDTHS.get(field.name, 90 if field.kind == "date" else 120),
                  lambda row: row.book.get(field.name), shown, field.name,
                  lambda row: order(as_listed(field.name, row.book.get(field.name))), False,
                  field.kind == "number", key)


def natural(text):
    """Sorts 2 before 10, and empty cells last."""
    parts = re.split(r"(\d+)", text.casefold())
    return (not text, [(0, int(p), "") if p.isdecimal() else (1, 0, p) for p in parts if p])


def by_number(text):
    """Sorts by the first number. What has none comes after that, and empty cells last."""
    match = re.search(r"-?\d+(?:[.,]\d+)?", text)
    return (not text, match is None, float(match[0].replace(",", ".")) if match else 0,
            natural(text))


def by_date(text):
    """Sorts dates such as 2006, 2006-01 and 2006-01-31. Other text comes after that."""
    match = re.match(r"\s*(\d{4})(?:-(\d\d?))?(?:-(\d\d?))?", text)
    return (not text, match is None, [int(p or 0) for p in match.groups()] if match else [],
            natural(text))


# See-through, so that they fit on the rows of a light and of a dark theme. Only red ones are painted, because
# a book that is fine needs no attention.
GREEN, RED = QColor(40, 180, 90, 28), QColor(230, 60, 50, 28)
MISSING = "File not found"
CONVERTED = "Already converted"
CHANGED = "Tags changed"        # the converted file, or the copy, does not have the newest edits
UPDATED = "Updated"             # only the tags, in the converted file or in that of the book itself
COPIED = "Tags copied"          # a copy of the original has them. The book is not converted
FINISHED = "Done", UPDATED, COPIED
ROW_COLORS = {"Done": GREEN, UPDATED: GREEN, COPIED: GREEN, CONVERTED: GREEN, "Failed": RED, "Not converted": RED,
              MISSING: RED}
ROW_BRUSHES = {status: QBrush(color) for status, color in ROW_COLORS.items() if color == RED}
CAN_SELECT = Qt.ItemIsSelectable | Qt.ItemIsEnabled
CAN_EDIT = CAN_SELECT | Qt.ItemIsEditable
NUMBERS, WORDS = Qt.AlignRight | Qt.AlignVCenter, Qt.AlignLeft | Qt.AlignVCenter


class Cell(NamedTuple):
    text: str           # to edit
    shown: str          # on one line
    empty: bool
    changed: bool       # by the user
    editable: bool


class BookModel(QAbstractTableModel):
    edited = Signal(object)

    def __init__(self):
        super().__init__()
        self.rows, self.locked = [], False
        self.columns = []
        self.cells = {}         # what the cells of a row show, see _cells
        self.badge = 0          # the column that marks joined books, see BookTable._fill_view
        self.set_columns(default_columns())

    def set_columns(self, fields):
        self.beginResetModel()
        self.cells.clear()
        self.fields, self.columns = fields, list(map(make_column, fields))
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.columns[section].label
        if orientation == Qt.Horizontal and role == Qt.TextAlignmentRole:
            return int(NUMBERS if self.columns[section].right else WORDS)

    def _cells(self, row):
        """The cells of a row. They are worked out once, and again when refresh() is called.

        While the list is painted, each of them is asked for many times.
        """
        cells = self.cells.get(row)
        if cells is None:
            cells = self.cells[row] = self._work_out(row)
        return cells

    @staticmethod
    def _original(row):
        return engine.Book(row.book.path, tags=row.book.original_tags())

    def _work_out(self, row):
        book, found = row.book, []
        original = self._original(row) if book.is_edited() else None
        if (written := row.written()) is not None:
            original = engine.Book(book.path, tags=written) if written != book.tags else None
        for column in self.columns:
            text = column.text(row)
            shown = " ".join(as_listed(column.edits, text).split())[:300]
            empty = not shown
            if empty and column.key == "title":
                shown = book.path.stem      # players also show it for a book without a title
            changed = bool(original and column.edits
                           and original.get(column.edits) != book.get(column.edits))
            # A one-line editor would lose the line breaks of long texts. The tag editor keeps them.
            found.append(Cell(text, shown, empty, changed, bool(column.edits) and "\n" not in text))
        return found

    def cell(self, index):
        return self._cells(self.rows[index.row()])[index.column()]

    def data(self, index, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            return self.cell(index).shown
        if role == Qt.EditRole:
            return self.cell(index).text
        row, column = self.rows[index.row()], self.columns[index.column()]
        if role == Qt.ToolTipRole:
            text = self._tooltip(index, row, column)
            if row.status == MISSING:
                return wrap(row.detail)
            if index.column() == self.badge and row.book.files:
                return wrap(f"{text[:500]}\n\n{joined_from(row.book)}")
            return text if self.is_empty(index) else wrap(text)
        if role == Qt.TextAlignmentRole and column.right:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.BackgroundRole and row.status in ROW_BRUSHES:
            return ROW_BRUSHES[row.status]
        if role == Qt.FontRole and self.cell(index).changed:
            font = QFont()
            font.setBold(True)
            return font

    def _tooltip(self, index, row, column):
        if column.key == "chapters" and (stopped := kept_heard.stopped(row.book)):
            now = len(row.book.chapters)
            return f"The book has {now or 'no'} chapter{'' if now == 1 else 's'} now. {stopped}"
        if not self.is_empty(index):
            return column.key == "status" and look.status_tip(row) or as_listed(column.edits, column.text(row))
        if column.key == "title":
            return "No title. This is the file name, which players usually show then."
        if column.key == "files":
            return "A single file"
        return "No " + (column.label if column.label[:2].isupper() else
                        column.label[:1].lower() + column.label[1:])

    def is_empty(self, index):
        return self.cell(index).empty

    def flags(self, index):
        if index.isValid() and not self.locked and self.cell(index).editable and (
                self.rows[index.row()].status != MISSING):
            return CAN_EDIT
        return CAN_SELECT

    def lock(self, on):
        """While books are converted, nothing can be edited."""
        self.locked = on

    def setData(self, index, value, role=Qt.EditRole):
        row, column = self.rows[index.row()], self.columns[index.column()]
        if role != Qt.EditRole or not column.edits or self.locked:
            return False
        if value != column.text(row):
            row.book.set(column.edits, value)
            self.edited.emit(row)
        return True

    def add(self, *rows):
        if rows:
            self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows) + len(rows) - 1)
            self.rows.extend(rows)
            self.endInsertRows()

    def restore(self, entries):
        """Put rows back that were removed, as (place, row)."""
        self.beginResetModel()
        for place, row in entries:
            self.rows.insert(place, row)
        self.cells.clear()
        self.endResetModel()

    def remove(self, rows):
        self.beginResetModel()
        self.rows[:] = [row for row in self.rows if row not in rows]
        self.cells.clear()
        self.endResetModel()

    def refresh(self, row=None):
        """Look at one row or all of them again, and only paint what is different now."""
        places = [self.rows.index(row)] if row else range(len(self.rows))
        changed = []            # (row, first column, last column)
        for place in places:
            row = self.rows[place]
            old, new = self.cells.get(row), self._work_out(row)
            self.cells[row] = new
            colored, row.colored = row.colored, row.status if row.status in ROW_BRUSHES else ""
            if old is None or colored != row.colored:
                changed.append((place, 0, len(self.columns) - 1))
            elif old != new:
                columns = [i for i, (a, b) in enumerate(zip(old, new)) if a != b]
                changed.append((place, columns[0], columns[-1]))
        if len(changed) > 20:
            rows, first, last = zip(*changed)
            changed = [(min(rows), min(first), max(last))]
            self.dataChanged.emit(self.index(changed[0][0], changed[0][1]),
                                  self.index(max(rows), changed[0][2]))
            return
        for place, first, last in changed:
            self.dataChanged.emit(self.index(place, first), self.index(place, last))


class Sorter(QSortFilterProxyModel):
    def lessThan(self, left, right):
        model = self.sourceModel()
        rows, column = model.rows, model.columns[left.column()]
        empty = [model.is_empty(index) for index in (left, right)]
        if empty[0] != empty[1]:        # empty cells are last in both directions
            return empty[self.sortOrder() == Qt.AscendingOrder]
        key = column.sort or (lambda row: natural(column.text(row)))
        return key(rows[left.row()]) < key(rows[right.row()])


class CellFields:
    """For the delegate of a CellEditing table: the fields in which its cells are edited. Those for a number, see
    has_number(index), are for numbers."""

    def createEditor(self, parent, option, index):
        if self.has_number(index):
            box = NumberBox(index.data(Qt.EditRole) or "", parent)
            box.selectAll()     # what is typed replaces it, as in the other fields
            return box
        return super().createEditor(parent, option, index)

    def eventFilter(self, editor, event):
        """Enter and the arrows go on in the same column of the next row, for typing one value after the other."""
        if event.type() == QEvent.KeyPress and not event.modifiers() & ~(Qt.KeypadModifier | Qt.ShiftModifier):
            key, back = event.key(), event.modifiers() & Qt.ShiftModifier
            steps = {Qt.Key_Return: -1 if back else 1, Qt.Key_Enter: -1 if back else 1}
            if not back and not (isinstance(editor, NumberBox) and not self.parent().typing):
                steps |= {Qt.Key_Down: 1, Qt.Key_Up: -1}        # in a number that was clicked, they count
            if key in steps:
                # The row can get another place in the list with its new value, so the next one is looked for before that.
                table = self.parent()
                there = table.next_cell(steps[key])
                self.commitData.emit(editor)
                self.closeEditor.emit(editor, QStyledItemDelegate.NoHint)
                table.setCurrentIndex(QModelIndex(there))
                return True
        return super().eventFilter(editor, event)

    def room_before(self, index):
        """What a cell has in front of its text, besides the padding."""
        return 0

    def updateEditorGeometry(self, editor, option, index):
        """Over the whole cell, with its text where the text of the cell is."""
        side = self.room_before(index)
        editor.setGeometry(option.rect.adjusted(side, 0, -1, 0))
        if isinstance(editor, NumberBox):
            line = editor.lineEdit()
            line.setTextMargins(max(0, PADDING - line.geometry().left() - 2), 0, 0, 0)
        elif isinstance(editor, QLineEdit):
            editor.setTextMargins(PADDING - 2, 0, PADDING - 2, 0)

    def setEditorData(self, editor, index):
        if not isinstance(editor, NumberBox):
            super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        if not isinstance(editor, NumberBox):
            super().setModelData(editor, model, index)
        elif editor.lineEdit().text() != editor.start:
            model.setData(index, editor.lineEdit().text())

    def paint_current(self, painter, option, index, first=False):
        """A frame around the cell that would be edited, and a mark at the start of a selected row. first is for the first
        column on the screen."""
        table = self.parent()
        if first and option.state & QStyle.State_Selected:
            painter.fillRect(option.rect.adjusted(0, 0, 3 - option.rect.width(), 0), look.accent())
        if index == table.currentIndex() and option.state & QStyle.State_Active and table.hasFocus() and (
                index.flags() & Qt.ItemIsEditable):
            painter.save()
            painter.setPen(QPen(look.accent(), 1))
            painter.drawRect(option.rect.adjusted(4 if first else 1, 1, -3, -3))
            painter.restore()


class TintedDelegate(CellFields, QStyledItemDelegate):
    """Paints covers, sizes and the status, and keeps a failed book visible while its row is selected."""

    def __init__(self, parent):
        super().__init__(parent)
        self.dimmed, self.badges, self.lines, self.fonts = {}, {}, {}, {}
        # The style leaves this much beside a text, and the rest of the padding is added here.
        self.inset = PADDING - 1 - parent.style().pixelMetric(QStyle.PM_FocusFrameHMargin, None, parent)

    def has_number(self, index):
        return self.parent().books.columns[index.column()].number

    def room_before(self, index):
        return self._cover_room(index.column())

    def _dim(self, palette, strength):
        """The palette with a weaker text. It is made once for every palette."""
        key = palette.cacheKey(), strength
        if key not in self.dimmed:
            if len(self.dimmed) > 20:
                self.dimmed.clear()
            weak = QPalette(palette)
            for group in (QPalette.Active, QPalette.Inactive, QPalette.Disabled):
                for role in (QPalette.Text, QPalette.HighlightedText):
                    color = weak.color(group, role)
                    color.setAlphaF(strength)
                    weak.setColor(group, role, color)
            self.dimmed[key] = weak
        return self.dimmed[key]

    def initStyleOption(self, option, index):
        """Fills in everything itself, because the usual way asks the model for every single thing."""
        table = self.parent()
        books, place = table.books, table.sorter.mapToSource(index)
        row, column = books.rows[place.row()], place.column()
        cell = books._cells(row)[column]
        option.index = index
        option.state &= ~QStyle.State_HasFocus      # paint() shows where typing goes
        option.features |= QStyleOptionViewItem.HasDisplay
        option.displayAlignment = NUMBERS if books.columns[column].right else WORDS
        option.text = cell.shown or "–"     # only here, so that searching and sorting do not see it
        if cell.empty:
            option.palette = self._dim(option.palette, 0.75 if cell.shown else 0.6)
        if cell.changed or cell.empty and cell.shown:       # the name of the file instead of a title
            font = QFont(option.font)
            font.setBold(cell.changed)
            font.setItalic(cell.empty)
            option.font, option.fontMetrics = font, QFontMetrics(font)
        width = option.rect.width()
        if width:       # not when the size for the whole text is asked for
            option.rect = option.rect.adjusted(
                self.inset + self._cover_room(index.column()), 0, -self.inset, 0)
        if row.book.files and column == books.badge:
            # The badge is only painted, so that searching, sorting and editing do not see it.
            taken = self._badge(row, width)[1]
            if taken:
                option.text = option.fontMetrics.elidedText(
                    option.text, Qt.ElideRight, width - self._cover_room(index.column()) - taken - 2 * PADDING)

    def _cover_room(self, column):
        """What the cover needs in front of the text, in the column that has it."""
        table = self.parent()
        return table.cover_side() + self.COVER_GAP if column == table.books.badge else 0

    COVER_GAP = 6       # besides the padding of the text
    GAP = 4             # pixels beside the badge and in it

    def _badge(self, row, width):
        """The text of the badge of a joined book, how wide it is, and its font.

        In a narrow column it is only the number, or nothing at all if the title would not have room
        for a few letters.
        """
        font, count = self.parent().font(), len(row.book.files)
        key = font.key(), count
        if key not in self.badges:
            if len(self.badges) > 500:
                self.badges.clear()
            small = QFont(font)
            small.setPointSizeF(font.pointSizeF() * 0.9)
            metrics = QFontMetrics(small)
            bold = QFont(font)
            bold.setBold(True)
            self.badges[key] = small, QFontMetrics(bold).horizontalAdvance("Some…"), [(text, metrics.horizontalAdvance(text) + metrics.ascent()
                                        + 4 * self.GAP) for text in (f"{count} files", str(count))]
        font, least, (long, short) = self.badges[key]
        width -= self._cover_room(self.parent().books.badge)
        room = width - 2 * PADDING - least
        text, taken = (long if long[1] <= min(0.4 * width, room) else
                       short if short[1] <= min(0.6 * width, room) else ("", 0))
        return text, taken, font

    def _paint_badge(self, painter, option, row, right):
        text, taken, font = self._badge(row, option.rect.width())
        if not text:
            return
        selected = option.state & QStyle.State_Selected
        group = QPalette.Active if option.state & QStyle.State_Active else QPalette.Inactive
        color = option.palette.color(group, QPalette.HighlightedText if selected else QPalette.Text)
        sharp, height = painter.device().devicePixelRatioF(), option.rect.height()
        key = font.key(), text, color.rgba(), sharp, height
        if key not in self.badges:
            self.badges[key] = self._draw_badge(font, text, color, sharp, taken - self.GAP, height)
        # At the end of the cell, or at its start where the text is at the end.
        x = (option.rect.left() + PADDING if right else
             option.rect.right() + 1 - PADDING - taken + self.GAP)
        painter.drawPixmap(x, option.rect.top(), self.badges[key])

    def _draw_badge(self, font, text, color, sharp, width, height):
        """The badge as a picture as high as its row. It is drawn once for each colour and number."""
        picture = QPixmap(round(width * sharp), round(height * sharp))
        picture.setDevicePixelRatio(sharp)
        picture.fill(Qt.transparent)
        metrics = QFontMetrics(font)
        box = QRectF(0, 0, width, min(height - 4, metrics.height() + 2))
        box.moveCenter(QPointF(width / 2, height / 2))
        painter = QPainter(picture)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        color.setAlphaF(0.12)
        painter.setBrush(color)
        painter.drawRoundedRect(box, 4, 4)
        color.setAlphaF(0.8)
        painter.setPen(color)
        painter.setFont(font)
        painter.drawText(box.adjusted(0, 0, -self.GAP, 0), Qt.AlignRight | Qt.AlignVCenter, text)
        side = metrics.ascent()
        painter.translate(box.left() + self.GAP, box.center().y() - side / 2)
        painter.scale(side / 32, side / 32)
        paint_sheets(painter, color)
        painter.end()
        return picture

    def sizeHint(self, option, index):
        """With room for the badge, for a double click on the border of the column."""
        option = QStyleOptionViewItem(option)
        option.rect = option.rect.adjusted(0, 0, -option.rect.width(), 0)      # for the whole text
        size, books = super().sizeHint(option, index), self.parent().books
        place = self.parent().sorter.mapToSource(index)
        row = books.rows[place.row()]
        cover = self._cover_room(place.column())
        size.setWidth(size.width() + 2 * self.inset + cover)
        if row.book.files and place.column() == books.badge:
            taken = self._badge(row, 10000)[1]
            size.setWidth(max(size.width() + taken, int(taken / 0.4) + 1 + cover))
        return size

    def width_for(self, column, most):
        """What the longest text of a column needs, at most this much. sizeHint asks the style for every cell, which would
        take too long for a whole list each time that something changes."""
        books, cover = self.parent().books, self._cover_room(column)
        plain, bold = QFont(self.parent().font()), QFont(self.parent().font())
        bold.setBold(True)
        metrics, widest = (QFontMetrics(plain), QFontMetrics(bold)), 0
        for row in books.rows:
            cell = books._cells(row)[column]
            wide = metrics[cell.changed].horizontalAdvance(cell.shown) + 2 * PADDING + 4 + cover
            if row.book.files and column == books.badge:
                taken = self._badge(row, 10000)[1]
                wide = max(wide + taken, int(taken / 0.4) + 1 + cover)
            widest = max(widest, wide)
            if widest >= most:
                return most
        return widest

    def _line(self, palette):
        key = palette.cacheKey()
        if key not in self.lines:
            self.lines.clear()
            self.lines[key] = line_color(palette)
        return self.lines[key]

    def paint(self, painter, option, index):
        table = self.parent()
        place = table.sorter.mapToSource(index)
        row, column = table.books.rows[place.row()], place.column()
        # The text gets less room than the cell, so the style would not fill all of it.
        if option.state & QStyle.State_Selected:
            group = QPalette.Active if option.state & QStyle.State_Active else QPalette.Inactive
            painter.fillRect(option.rect, option.palette.brush(group, QPalette.Highlight))
        elif row.status in ROW_BRUSHES:
            painter.fillRect(option.rect, ROW_BRUSHES[row.status])
        paint = {"status": self._paint_status, "size": self._paint_size}.get(table.books.columns[column].key)
        if paint:
            paint(painter, option, row)
        else:
            super().paint(painter, self._odd(option, row, column), index)
        line, room = self._line(table.palette()), table.viewport().size()
        column_line(painter, option.rect, line, room.width())
        row_line(painter, option.rect, line, room.height())
        if column == table.books.badge:
            self._paint_cover(painter, option, row)
        self.paint_current(painter, option, index, column == table.first_column())
        if row.book.files and column == table.books.badge:
            self._paint_badge(painter, option, row, table.books.columns[column].right)
        tint = ROW_BRUSHES.get(row.status)
        if tint and option.state & QStyle.State_Selected:
            painter.fillRect(option.rect, tint)

    def _odd(self, option, row, column):
        """A book without chapters stands out, because it is often a mistake."""
        if self.parent().books.columns[column].key != "chapters" or row.book.chapters:
            return option
        option = QStyleOptionViewItem(option)
        option.palette = QPalette(option.palette)
        for role in (QPalette.Text, QPalette.HighlightedText):
            option.palette.setColor(role, look.tone(option.palette, "odd"))
        return option

    def _small(self, font):
        if font.key() not in self.fonts:
            small = QFont(font)
            small.setPointSizeF(font.pointSizeF() * 0.9)
            self.fonts[font.key()] = small
        return self.fonts[font.key()]

    def _paint_status(self, painter, option, row):
        painter.save()
        painter.setFont(option.font)
        look.paint_status(painter, option.rect.adjusted(PADDING, 0, -PADDING, 0), row, option.palette,
                          option.font, self._small(option.font), lambda place, color: self._turns(option, place, color))
        painter.restore()

    def _turns(self, option, place, color):
        group = QPalette.Active if option.state & QStyle.State_Active else QPalette.Inactive
        chosen = option.state & QStyle.State_Selected
        table = self.parent()
        table.turning.seen(table.viewport(), place, color, option.palette.color(
            group, QPalette.Highlight if chosen else QPalette.Base))

    def _paint_size(self, painter, option, row):
        painter.save()
        painter.setFont(option.font)
        look.paint_size(painter, option.rect.adjusted(PADDING, 0, -PADDING, 0), sizes(row), row,
                        option.palette, option.font, self._small(option.font))
        painter.restore()

    def _paint_cover(self, painter, option, row):
        side = self.parent().cover_side()
        self.parent().thumbs.paint(painter, QRectF(
            option.rect.left() + PADDING, option.rect.top() + (option.rect.height() - 1 - side) / 2, side, side),
            row.book, option.palette)


EMPTY = ("Drop audiobooks or folders here\n\n"
         "m4b, m4a, mp3, opus, ogg, flac and mka. The parts of a split book become one.")


class CellEditing:
    """For a table whose cells are edited in place, with CellFields. A click chooses a cell, and one more edits it."""

    def begin_editing(self):
        # As in the file manager of Windows: a click selects, one more click on the same cell edits it, and a double
        # click opens the book. Typing on a cell edits it as well.
        self.setEditTriggers(QAbstractItemView.SelectedClicked | QAbstractItemView.EditKeyPressed
                             | QAbstractItemView.AnyKeyPressed)
        self.typing = False     # whether the cell is edited because somebody typed on it
        # A click can become a double click, so its cell is edited a little later. Qt would do that too, but it loses
        # what is typed until then.
        self.clicked_cell, self.doubled = QPersistentModelIndex(), False
        self.again, self.click_place = False, None      # whether the click was on the current cell, and where
        self.click_wait = QTimer(self, singleShot=True, timeout=self._edit_clicked)

    def edit(self, index, *how):
        if not how:
            return super().edit(index)
        trigger, event = how
        if trigger == QAbstractItemView.SelectedClicked:
            if self.doubled or not self.again or self.state() == QAbstractItemView.EditingState or not index.flags() & Qt.ItemIsEditable:
                return False
            self.clicked_cell = QPersistentModelIndex(index)
            self.click_wait.start(QApplication.doubleClickInterval())
            return True
        typed = trigger == QAbstractItemView.AnyKeyPressed
        # Backspace and Escape come here as well, and a space selects.
        if typed and event.type() == QEvent.KeyPress and (not event.text().isprintable() or event.text().isspace()):
            return False
        if typed and self.click_wait.isActive() and self.clicked_cell == index:
            # Somebody who clicked to change the text should not lose it by typing before the field is there.
            self.click_wait.stop()
            self._edit_clicked()
            if editor := self.indexWidget(index):
                QApplication.sendEvent(editor, event)
                return True
        before, self.typing = self.typing, typed or self.typing and trigger == QAbstractItemView.NoEditTriggers
        if done := super().edit(index, trigger, event):
            self.click_wait.stop()
            if not self.typing:
                self._place_cursor(index)
            return done
        self.typing = before
        return False

    def _edit_clicked(self):
        if self.clicked_cell == self.currentIndex() and self.state() != QAbstractItemView.EditingState:
            self.typing = False
            super().edit(self.currentIndex())
            self._place_cursor(self.currentIndex(), self.click_place)

    def _place_cursor(self, index, place=None):
        """Qt selects the whole text, and then the first key would wipe it. The cursor goes to the place in the
        view, or to the end."""
        editor = self.indexWidget(index)
        line = editor.lineEdit() if isinstance(editor, NumberBox) else editor
        if isinstance(line, QLineEdit):
            line.setCursorPosition(len(line.text()) if place is None else
                                   line.cursorPositionAt(line.mapFrom(self.viewport(), place)))

    def mousePressEvent(self, event):
        self.click_wait.stop()
        self.doubled = False
        self.click_place = event.position().toPoint()
        index = self.indexAt(self.click_place)
        self.again = index == self.currentIndex() and len(self.selectionModel().selectedRows()) == 1
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        self.click_wait.stop()
        self.doubled = True         # until the next click, because the button is still released once more
        super().mouseDoubleClickEvent(event)

    def keyboardSearch(self, text):
        """Typing never goes to another book, also not where nothing can be edited."""

    def next_cell(self, step):
        """The cell above or below the current one, or the same at the end of the list."""
        now = self.currentIndex()
        there = now.siblingAtRow(now.row() + step)
        return QPersistentModelIndex(there if there.isValid() else now)


class BookTable(CellEditing, QTableView):
    customize = Signal()

    def cover_side(self):
        return self.verticalHeader().defaultSectionSize() - 11

    def __init__(self, model):
        super().__init__()
        self.books = model
        self.thumbs = look.Thumbs(lambda book: None, self)      # see show_covers
        self.turning = Turning(self, look.paint_turning)        # for both views
        self.first = 0
        self.sorter = Sorter()
        self.sorter.setSourceModel(model)
        self.setModel(self.sorter)
        self.setItemDelegate(TintedDelegate(self))
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.begin_editing()
        look.soften_selection(self)
        self.verticalHeader().setDefaultSectionSize(max(44, 2 * self.fontMetrics().height() + 8))
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().hide()
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        header = Header(self)
        self.setHorizontalHeader(header)
        header.setSectionsMovable(True)
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setSortIndicatorClearable(True)
        header.setContextMenuPolicy(Qt.CustomContextMenu)
        header.customContextMenuRequested.connect(
            lambda point: widgets.open_menu(self.column_menu(), header.mapToGlobal(point)))
        self.widths, self.filling = {}, False      # as chosen, without what fills the view
        header.sectionResized.connect(self._resized)
        header.sectionMoved.connect(lambda *_: self._fill_view())
        # The books say how much room the columns need. Many changes at once are only looked at once.
        self.needs = {}         # see _needed
        self.soon = QTimer(self, singleShot=True, interval=0, timeout=self._fill_view)
        for changed in (model.rowsInserted, model.rowsRemoved, model.modelReset):
            changed.connect(self._books_changed)
        model.dataChanged.connect(lambda first, last, *_: self._books_changed(
            columns=range(first.column(), last.column() + 1)))
        self.reset_columns()

    def _resized(self, index, before, now):
        if not self.filling and before and now:     # 0 is a hidden column
            self.widths[self.books.columns[index].key] = now
        self._fill_view()

    def _books_changed(self, *_, columns=None):
        """While books are converted, their status changes many times a second, and that needs no other widths."""
        keys = [column.key for column in self.books.columns]
        if columns is None or any(keys[column] not in KEPT - {LONG} for column in columns):
            self.needs.clear()
            if LONG in keys and not self.isColumnHidden(keys.index(LONG)):
                self.soon.start()

    def _needed(self, index, most):
        """How wide a column has to be for its heading and all of its texts, at most this much."""
        key = index, most, index == self.books.badge
        if key not in self.needs:
            heading = self.horizontalHeader().sectionSizeFromContents(index).width()
            self.needs[key] = min(most, max(heading, self.itemDelegate().width_for(index, most)))
        return self.needs[key]

    def _wanted_widths(self, shown, room):
        """{column: width}. A description is never short enough for its column. So unless somebody chose its width, it gets
        all the room that the texts of the other columns do not need. Columns with a chosen width keep that."""
        columns = self.books.columns
        widths = {i: self.widths.get(columns[i].key, columns[i].width) for i in shown}
        long = next((i for i in shown if columns[i].key == LONG), None)
        if long is None:
            return widths
        others = [i for i in shown if columns[i].key not in KEPT and widths[i] == columns[i].width]
        needed = {i: self._needed(i, 2 * widths[i]) for i in others}    # one very long title should not take everything
        least = {i: min(needed[i], widths[i]) for i in others}
        most = {i: max(needed[i], widths[i]) for i in others}
        room -= sum(widths[i] for i in shown if i != long and i not in others)
        if widths[long] == columns[long].width:
            free = max(widths[long], room - sum(needed.values()))
            widths[long] = max(widths[long], self._needed(long, free))
        room -= widths[long]
        for low, high in ((least, needed), (needed, most)):
            before, more = sum(low.values()), sum(high.values()) - sum(low.values())
            share = min(1, max(0, room - before) / more) if more else 0
            widths |= {i: low[i] + int((high[i] - low[i]) * share) for i in others}
            if share < 1 and more:
                break
        return widths

    def _fill_view(self):
        """The last column also gets the space that is left."""
        if self.filling:
            return
        self.filling = True
        header, columns = self.horizontalHeader(), self.books.columns
        shown = [i for i in map(header.logicalIndex, range(header.count()))
                 if i < len(columns) and not self.isColumnHidden(i)]
        badge = next((i for i in shown if columns[i].key == "title"), shown[0] if shown else 0)
        if badge != self.books.badge:
            self.books.badge = badge
            self.viewport().update()
        self.first = shown[0] if shown else 0
        room = self.viewport().width()
        widths = self._wanted_widths(shown, room)
        for index in shown:
            width = widths[index]
            if index == shown[-1]:
                width += max(0, room - sum(widths.values()))
            if self.columnWidth(index) != width:
                self.setColumnWidth(index, width)
        self.filling = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fill_view()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.PaletteChange:
            look.soften_selection(self)
        elif event.type() == QEvent.FontChange and hasattr(self, "needs"):
            self._books_changed()

    def show_covers(self, thumbs):
        self.thumbs = thumbs
        thumbs.ready.connect(self.viewport().update)

    def first_column(self):
        return self.first

    def sort_by_remarks(self):
        """The remarks are in no cell, so the list does not see that they are other ones."""
        column = self.horizontalHeader().sortIndicatorSection()
        if 0 <= column < len(self.books.columns) and self.books.columns[column].key == "status":
            self.sorter.invalidate()

    def set_columns(self, fields):
        """Change what columns there are, in this order. Those that stay keep their width."""
        state, chosen = self.layout_state(), self.selected_rows()
        before = {column[0]: column for column in state["columns"]}
        self.books.set_columns(fields)
        self.reset_columns()
        self.restore_layout({"layout": LAYOUT, "sort": state["sort"], "columns": [
            before.get(c.key, [c.key, c.width, c.shown]) for c in self.books.columns]})
        select = QItemSelectionModel.Select | QItemSelectionModel.Rows
        for row in chosen:
            index = self.books.index(self.books.rows.index(row), 0)
            self.selectionModel().select(self.sorter.mapFromSource(index), select)

    def ordered_columns(self):
        """The list of columns in the order in which they are on the screen now."""
        header = self.horizontalHeader()
        return [self.books.fields[header.logicalIndex(i)] for i in range(header.count())]

    def reset_columns(self):
        """The usual order, widths and choice. Added columns stay, after the others."""
        header = self.horizontalHeader()
        self.widths, self.filling = {}, True
        names = [field.name for field in self.books.fields]
        order = sorted(range(len(names)), key=lambda i: (
            DEFAULT_NAMES.index(names[i]) if names[i] in DEFAULT_NAMES else len(DEFAULT_NAMES), i))
        for position, index in enumerate(order):
            column = self.books.columns[index]
            header.moveSection(header.visualIndex(index), position)
            self.setColumnWidth(index, column.width)
            self._hide_column(index, not column.shown)
        self.filling = False
        self.setSortingEnabled(True)
        header.setSortIndicator(-1, Qt.AscendingOrder)      # the order in which they were added
        self._fill_view()

    def column_menu(self):
        menu = StayingMenu(self)
        for index, column in enumerate(self.books.columns):
            action = menu.addAction(column.label)
            action.setCheckable(True)
            action.setChecked(not self.isColumnHidden(index))
            action.setEnabled(column.key != "title")
            action.toggled.connect(lambda on, i=index: self._show_column(i, on))
        menu.addSeparator()
        menu.addAction("Restore default columns", self.reset_columns)
        menu.addAction("Customize columns…", self.customize.emit)
        return menu

    def _hide_column(self, index, hidden):
        """Qt changes the width of a column before it counts as hidden. _fill_view must not answer that,
        or the column would keep its place."""
        before, self.filling = self.filling, True
        self.setColumnHidden(index, hidden)
        self.filling = before

    def _show_column(self, index, on):
        self._hide_column(index, not on)
        self._fill_view()

    def layout_state(self):
        header, columns = self.horizontalHeader(), self.books.columns
        return {"layout": LAYOUT, "columns": [[columns[i].key, self.widths.get(columns[i].key, columns[i].width),
                             not self.isColumnHidden(i)]
                            for i in map(header.logicalIndex, range(len(columns)))],
                "sort": [columns[header.sortIndicatorSection()].key
                         if 0 <= header.sortIndicatorSection() < len(columns) else "",
                         header.sortIndicatorOrder() == Qt.DescendingOrder]}

    def restore_layout(self, state):
        header, keys = self.horizontalHeader(), [column.key for column in self.books.columns]
        self.filling = True
        # Skip the columns of fields that are no longer there.
        for position, (key, width, shown) in enumerate(c for c in state["columns"] if c[0] in keys):
            index = keys.index(key)
            header.moveSection(header.visualIndex(index), position)
            usual = self.books.columns[index].width
            layout = state.get("layout", 0)
            older = [OLDER_WIDTHS.get(key, usual - WIDER)] if layout < 2 else []
            older += [WIDTHS_IN_2[key]] if layout < 3 and key in WIDTHS_IN_2 else []
            older += [WIDTHS_IN_3[key]] if key in WIDTHS_IN_3 else []
            if layout < LAYOUT and int(width) in [w + more for w in older for more in (0, WIDER)]:
                width = usual       # nobody chose it
            if layout < 3 and key == "new size":
                shown = False       # it is in the column of the size now
            self.widths[key] = max(20, int(width))
            self.setColumnWidth(index, self.widths[key])
            self._hide_column(index, not shown)
        self.filling = False
        key, descending = state["sort"]
        header.setSortIndicator(keys.index(key) if key in keys else -1,
                                Qt.DescendingOrder if descending else Qt.AscendingOrder)
        self._fill_view()

    def ordered_rows(self):
        """All rows from top to bottom, as they are sorted now."""
        return [self.books.rows[self.sorter.mapToSource(self.sorter.index(i, 0)).row()]
                for i in range(self.sorter.rowCount())]

    def selected_rows(self):
        # Only whole rows are ever selected. Qt's selectedRows() would ask that of every cell, and this is needed many times.
        chosen = sorted({line for part in self.selectionModel().selection() if part.isValid()
                         for line in range(part.top(), part.bottom() + 1)})
        return [self.books.rows[self.sorter.mapToSource(self.sorter.index(i, 0)).row()]
                for i in chosen]

    def selection_of(self, rows):
        places = {row: place for place, row in enumerate(self.books.rows)}
        lines = sorted({self.sorter.mapFromSource(self.books.index(places[row], 0)).row() for row in rows} - {-1})
        # Those below each other are one piece, because Qt gets slow with hundreds of pieces.
        chosen, first = QItemSelection(), 0
        for number, line in enumerate(lines, 1):
            if number == len(lines) or lines[number] != line + 1:
                chosen.select(self.sorter.index(lines[first], 0), self.sorter.index(line, 0))
                first = number
        return chosen

    def select_rows(self, rows):
        self.selectionModel().select(self.selection_of(rows), QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)

    def show_row(self, row):
        self.select_rows([row])
        index = self.sorter.mapFromSource(self.books.index(self.books.rows.index(row), 0))
        self.selectionModel().setCurrentIndex(
            index.siblingAtColumn(max(self.currentIndex().column(), 0)),
            QItemSelectionModel.NoUpdate)
        self.scrollTo(self.currentIndex())

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.turning.scrolled(self.viewport())

    def paintEvent(self, event):
        if self.turning.paint(self.viewport(), event):
            return
        super().paintEvent(event)
        if not self.books.rows:
            painter = QPainter(self.viewport())
            painter.setPen(self.palette().placeholderText().color())
            painter.drawText(self.viewport().rect(), Qt.AlignCenter, EMPTY)
