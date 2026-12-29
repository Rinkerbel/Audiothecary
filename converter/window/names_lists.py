"""What the window that looks online for chapter titles shows: the lists that were found, and the titles of one of them."""

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QListWidget, QListWidgetItem, QStyle, QStyleOptionViewItem, QTableWidget, QTableWidgetItem,
)

from converter.window import look
from converter.window.series_view import small_font
from converter.window.theme import follow
from converter.window.widgets import CutTips, WholeRows, line_up, wrap

PARTS = Qt.UserRole + 1     # (where it is from, which edition, how many chapters, whether that fits the book)
SIDE, ICON = 10, 14


class _TwoLines(WholeRows):
    """Where a list is from with the edition below it, and how many chapters it has at the right."""

    def sizeHint(self, option, index):
        return QSize(100, 2 * option.fontMetrics.height() + 14)

    @staticmethod
    def count_width(metrics, count, fits):
        return metrics.horizontalAdvance(count) + 4 + (ICON + 5 if fits else 0)

    def paint(self, painter, option, index):
        first, second, count, fits = index.data(PARTS)
        option = QStyleOptionViewItem(option)
        self.initStyleOption(option, index)
        option.text, font, palette = "", option.font, option.palette
        option.widget.style().drawControl(QStyle.CE_ItemViewItem, option, painter, option.widget)
        painter.save()
        above, below = look.halves(QRectF(option.rect).adjusted(SIDE, 0, -SIDE, 0), option.fontMetrics)
        if not second:
            above.moveCenter(QRectF(option.rect).center())
        width = self.count_width(option.fontMetrics, count, fits)
        color = look.tone(palette, "good") if fits else look.faint(palette, 0.68)
        look.paint_text(painter, above, count, color, font, Qt.AlignRight)
        if fits:
            look.paint_icon(painter, "good", QRectF(above.right() - width, above.center().y() - ICON / 2, ICON, ICON), color)
        bold = QFont(font)
        bold.setBold(True)
        look.paint_text(painter, above.adjusted(0, 0, -width - SIDE, 0), first, look.faint(palette, 1), bold)
        look.paint_text(painter, below, second, look.faint(palette, 0.68), small_font(font))
        painter.fillRect(option.rect.left(), option.rect.bottom(), option.rect.width(), 1, look.faint(palette, 0.1))
        painter.restore()


class _Tips(CutTips):
    def repeats(self, index):
        first, second, count, fits = index.data(PARTS)
        font, room = self.table.font(), self.table.visualRect(index).width() - 2 * SIDE
        bold = QFont(font)
        bold.setBold(True)
        beside = _TwoLines.count_width(QFontMetrics(font), count, fits) + SIDE
        return (QFontMetrics(bold).horizontalAdvance(first) <= room - beside
                and QFontMetrics(small_font(font)).horizontalAdvance(second) <= room)


class FoundLists(QListWidget):
    def __init__(self):
        super().__init__()
        self.setAccessibleName("Lists that were found")
        self.setItemDelegate(_TwoLines(self))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        follow(self, lambda: look.soften_selection(self))
        _Tips(self)

    def add(self, one, fits):
        first, second = (one.site, one.about) if one.site else one.about.partition(", ")[::2]
        count = f"{len(one.names)} chapter{'' if len(one.names) == 1 else 's'}"
        # The text is not painted. It is for screen readers.
        item = QListWidgetItem(f"{count} from {one.site}: {one.about}" if one.site else f"{count}: {one.about}")
        item.setData(PARTS, (first, second, count, fits))
        item.setToolTip(wrap(", ".join(filter(None, (first, second)))))
        self.addItem(item)


class TitlesTable(QTableWidget):
    """The chapters of the book, each with the title that it gets."""

    def __init__(self, now):
        super().__init__(0, 3)
        self.now = now
        self.setAccessibleName("Titles")
        self.setHorizontalHeaderLabels(["", "Now", "New title"])
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 8)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setItemDelegate(WholeRows(self))
        line_up(self, 0)
        header = self.horizontalHeader()
        header.setSectionsClickable(False)
        header.setHighlightSections(False)
        header.setMinimumSectionSize(20)
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Interactive)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        widest = max(map(self.fontMetrics().horizontalAdvance, [*now, "Chapter 100"]))
        self.setColumnWidth(1, min(widest + 14, 180))
        self.setColumnHidden(1, not now)
        CutTips(self)
        self.new, self.brings_chapters = [], False
        follow(self, self._fill)

    def show_titles(self, new, brings_chapters=False):
        """brings_chapters is whether the list also has the times of its chapters, so that none of its titles is left over."""
        self.new, self.brings_chapters = new, brings_chapters
        self._fill()
        self.scrollToTop()

    def titles(self):
        return [self.item(row, 2).text() for row in range(self.rowCount())]

    def _fill(self):
        new, now = self.new, self.now
        rows = len(new) if self.brings_chapters else max(len(new), len(now))
        weak = look.faint(self.palette(), 0.68)
        self.setRowCount(rows)
        for row in range(rows):
            before = now[row] if row < len(now) else ""
            # A chapter that the list has no title for keeps its own.
            title = new[row] if row < len(new) else before if new else ""
            changes = row < len(new) and (row < len(now) or self.brings_chapters)
            for column, text in enumerate((str(row + 1), before, title)):
                item = QTableWidgetItem(text)
                item.setToolTip(wrap(text))
                if column == 0:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if column < 2 or not changes:
                    item.setForeground(weak)
                self.setItem(row, column, item)
