"""A list in columns with headers that can be closed, which looks like the library."""

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QTreeWidget

from converter.window import look
from converter.window.series_view import small_font
from converter.window.widgets import CutTips, LinedHeader, Ticks

MORE = Qt.UserRole + 100        # a weaker text behind the name of a header, such as how many lines it has


class _Lines(Ticks):
    """Lines that are a little higher than their text."""

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(option.fontMetrics.height() + 10)
        return size

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if more := index.data(MORE):
            self.initStyleOption(option, index)
            left = option.rect.left() + option.fontMetrics.horizontalAdvance(option.text) + 18
            if left < option.rect.right():
                painter.save()
                look.paint_text(painter, QRectF(left, option.rect.top(), option.rect.right() - left, option.rect.height()), more,
                                look.faint(option.palette, 0.68), small_font(self.parent().font()))
                painter.restore()


class FoldingList(QTreeWidget):
    """Enter and space do nothing in it, but tell the window."""

    entered, spaced = Signal(), Signal()

    def __init__(self, headings):
        super().__init__(columnCount=len(headings), uniformRowHeights=True, expandsOnDoubleClick=False, allColumnsShowFocus=True)
        self.setHeader(LinedHeader(self))
        self.setHeaderLabels(headings)
        self.header().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setItemDelegate(_Lines(self))
        CutTips(self)

    def as_heading(self, item, column, more=""):
        font = self.font()
        font.setBold(True)
        item.setFont(column, font)
        item.setData(column, MORE, more)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.entered.emit()
        elif event.key() == Qt.Key_Space:
            self.spaced.emit()
        else:
            super().keyPressEvent(event)

    def drawRow(self, painter, option, index):
        palette = self.palette()
        if not index.parent().isValid():
            painter.fillRect(option.rect, look.faint(palette, 0.06))
        super().drawRow(painter, option, index)
        painter.fillRect(option.rect.left(), option.rect.bottom(), self.viewport().width(), 1, look.faint(palette, 0.1))

    def drawBranches(self, painter, rect, index):
        if self.model().hasChildren(index):
            room, side = self.indentation(), 14
            look.paint_icon(painter, "open" if self.isExpanded(index) else "closed",
                            QRectF(rect.right() - room + (room - side) / 2 + 1, rect.center().y() - side / 2 + 1, side, side),
                            look.faint(self.palette(), 0.68))
