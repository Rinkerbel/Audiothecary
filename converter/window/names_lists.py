"""What the window that looks online for chapter titles shows: the lists that were found, and the titles of one of them."""

from PySide6.QtCore import QEvent, QRectF, QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QListWidget, QListWidgetItem, QStyle, QStyleOptionViewItem, QTableWidget, QTableWidgetItem,
    QToolTip,
)

from converter.online.ask_names import NO_LIST, NOTHING
from converter.window import look
from converter.window.chapter_player import exact
from converter.window.series_view import small_font
from converter.window.theme import follow
from converter.window.widgets import CutTips, WholeRows, line_up, wrap

PARTS = Qt.UserRole + 1     # (where it is from, which edition, how many chapters, why it fits the book or nothing)
SIDE, ICON = 10, 14
START, NOW, NEW = 1, 2, 3    # the columns of the titles
NO_TIME = "\u2014"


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
    """What the check mark means, and where the list is from only if that is cut off."""

    def eventFilter(self, watched, event):
        if event.type() != QEvent.ToolTip:
            return False
        index = self.table.indexAt(event.pos())
        QToolTip.showText(event.globalPos(), wrap(self.text(index)) if index.isValid() else "", self.table.viewport())
        return True

    def text(self, index):
        first, second, count, fits = index.data(PARTS)
        font, room = self.table.font(), self.table.visualRect(index).width() - 2 * SIDE
        bold = QFont(font)
        bold.setBold(True)
        beside = _TwoLines.count_width(QFontMetrics(font), count, fits) + SIDE
        cut = (QFontMetrics(bold).horizontalAdvance(first) > room - beside
               or QFontMetrics(small_font(font)).horizontalAdvance(second) > room)
        return "\n\n".join(filter(None, [", ".join(filter(None, (first, second))) if cut else "", fits]))


class FoundLists(QListWidget):
    def __init__(self):
        super().__init__()
        self.setAccessibleName("Lists that were found")
        self.setItemDelegate(_TwoLines(self))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        follow(self, lambda: look.soften_selection(self))
        self.tips = _Tips(self)

    def add(self, one, fits="", times=False):
        """fits is why it gets a check mark, if it does. times is whether the book gets its times too."""
        first, second = (one.site, one.about) if one.site else one.about.partition(", ")[::2]
        count = f"{len(one.names)} chapter{'' if len(one.names) == 1 else 's'}{' with times' if times else ''}"
        if not one.names:
            count, second = NO_LIST if one.about == NO_LIST else NOTHING, one.reason
        # The text is not painted. It is for screen readers.
        item = QListWidgetItem(f"{count} from {one.site}: {second}" if one.site else f"{count}: {one.about}")
        item.setData(PARTS, (first, second, count, fits))
        self.addItem(item)


class TitlesTable(QTableWidget):
    """The chapters of the book, each with the title that it gets."""

    def __init__(self, now):
        super().__init__(0, 4)
        self.setAccessibleName("Titles")
        self.setHorizontalHeaderLabels(["", "Start", "Now", "New title"])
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
        header.setSectionResizeMode(NOW, QHeaderView.Interactive)
        header.setSectionResizeMode(NEW, QHeaderView.Stretch)
        header.setSectionResizeMode(START, QHeaderView.ResizeToContents)
        widest = max(map(self.fontMetrics().horizontalAdvance, [*now, "Chapter 100"]))
        self.setColumnWidth(NOW, min(widest + 14, 180))
        CutTips(self)
        self.lines, self.timed = [], False
        follow(self, self._fill)

    def show_titles(self, lines, timed=False):
        """lines has (number of the chapter, or empty for a title that no chapter gets, start or None, title now, title that it
        gets). timed is whether the starts are from the list too."""
        self.lines, self.timed = lines, timed
        self._fill()
        self.scrollToTop()

    def titles(self):
        return [self.item(row, NEW).text() for row in range(self.rowCount())]

    def _fill(self):
        bold, used = QFont(self.font()), False
        bold.setBold(True)
        self.setRowCount(len(self.lines))
        for row, (number, start, before, title) in enumerate(self.lines):
            used = used or bool(number)     # nothing can come before the first chapter
            for column, text in enumerate((str(number), NO_TIME if start is None else exact(start), before, title)):
                item = QTableWidgetItem(text)
                item.setToolTip(wrap(text))
                if column in (0, START):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if not used:
                    item.setForeground(self.palette().color(QPalette.PlaceholderText))
                elif column == START and self.timed or column == NEW and title != before:       # what is different
                    item.setFont(bold)
                self.setItem(row, column, item)
