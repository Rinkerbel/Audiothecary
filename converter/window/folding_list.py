"""A list in columns with headers that can be closed, which looks like the library."""

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QAbstractItemView, QPushButton, QStyleOptionViewItem, QTreeWidget

from converter.window import look
from converter.window.series_view import small_font
from converter.window.widgets import CutTips, LinedHeader, Ticks, wrap

MORE = Qt.UserRole + 100        # a weaker text behind the name of a header, such as how many lines it has
STAYS_CLOSED = Qt.UserRole + 101        # in the first column of a header that does not open with the others
GAP = 18            # between a name and that text


class _Lines(Ticks):
    """Lines that are a little higher than their text."""

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(option.fontMetrics.height() + 10)
        return size

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if more := index.data(MORE):        # a long name leaves room for it
            option.text = option.fontMetrics.elidedText(option.text, Qt.ElideRight, max(option.rect.width() - self.room(more), 40))

    def room(self, more):
        return GAP + QFontMetrics(small_font(self.parent().font())).horizontalAdvance(more) + 8

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if more := index.data(MORE):
            option = QStyleOptionViewItem(option)
            self.initStyleOption(option, index)
            left = option.rect.left() + option.fontMetrics.horizontalAdvance(option.text) + GAP
            if left < option.rect.right():
                painter.save()
                look.paint_text(painter, QRectF(left, option.rect.top(), option.rect.right() - left, option.rect.height()), more,
                                look.faint(option.palette, 0.68), small_font(self.parent().font()))
                painter.restore()


class _Tips(CutTips):
    def repeats(self, index):
        more, font = index.data(MORE), index.data(Qt.FontRole)
        return super().repeats(index) and (not more or QFontMetrics(font or self.table.font()).horizontalAdvance(index.data())
                                           <= self.table.visualRect(index).width() - self.table.itemDelegate().room(more))


class FoldingList(QTreeWidget):
    """Enter and space do nothing in it, but tell the window. Alt or Shift and a click on an arrow does the same to all headers
    beside it. fold_button does it to all of them."""

    entered, spaced = Signal(), Signal()

    def __init__(self, headings):
        super().__init__(columnCount=len(headings), uniformRowHeights=True, expandsOnDoubleClick=False, allColumnsShowFocus=True)
        self.setHeader(LinedHeader(self))
        self.setHeaderLabels(headings)
        self.header().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setItemDelegate(_Lines(self))
        _Tips(self)
        self.folding = False
        self.fold_button = QPushButton()
        self.fold_button.setAutoDefault(False)
        self.fold_button.setToolTip(wrap("Alt+click on an arrow opens or closes all headers like that one"))
        self.fold_button.clicked.connect(self.fold_all)
        self.itemExpanded.connect(self.show_fold)
        self.itemCollapsed.connect(self.show_fold)
        self.show_fold()

    def _headers(self, level=None):
        """All, or only those that are this deep."""
        found, level_now = [self.topLevelItem(row) for row in range(self.topLevelItemCount())], 0
        headers = []
        while found:
            found = [item for item in found if item.childCount()]
            if level in (None, level_now):
                headers += found
            found, level_now = [item.child(row) for item in found for row in range(item.childCount())], level_now + 1
        return headers

    def _any_open(self):
        return any(item.isExpanded() for item in self._headers(0) if not item.data(0, STAYS_CLOSED))

    def show_fold(self, *_):
        """What the button does now."""
        if self.folding:
            return
        self.fold_button.setText("Collapse all" if self._any_open() else "Expand all")
        self.fold_button.setEnabled(bool(self._headers(0)))

    def fold(self, headers, closed):
        self.scheduleDelayedItemsLayout()       # or Qt measures the list again for every header
        self.folding = True
        for item in headers:
            item.setExpanded(not closed)
        self.folding = False
        self.show_fold()

    def fold_all(self):
        closed = self._any_open()
        self.fold([item for item in self._headers() if closed or not item.data(0, STAYS_CLOSED)], closed)

    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if event.button() == Qt.LeftButton and event.modifiers() & (Qt.AltModifier | Qt.ShiftModifier) and (
                item := self.itemFromIndex(index)) and item.childCount() and self._on_arrow(event.position().x(), index):
            level, parent = 0, item.parent()
            while parent:
                level, parent = level + 1, parent.parent()
            stays = item.data(0, STAYS_CLOSED)
            self.fold([other for other in self._headers(level) if other.data(0, STAYS_CLOSED) == stays], item.isExpanded())
            return
        super().mousePressEvent(event)

    def _on_arrow(self, x, index):
        right = self.visualRect(index.siblingAtColumn(self.treePosition() if self.treePosition() >= 0 else 0)).left()
        return right - self.indentation() <= x < right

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
        elif index.siblingAtColumn(0).data(MORE):       # a header below another one
            painter.fillRect(option.rect, look.faint(palette, 0.03))
        super().drawRow(painter, option, index)
        painter.fillRect(option.rect.left(), option.rect.bottom(), self.viewport().width(), 1, look.faint(palette, 0.1))

    def drawBranches(self, painter, rect, index):
        if self.model().hasChildren(index):
            room, side = self.indentation(), 14
            look.paint_icon(painter, "open" if self.isExpanded(index) else "closed",
                            QRectF(rect.right() - room + (room - side) / 2 + 1, rect.center().y() - side / 2 + 1, side, side),
                            look.faint(self.palette(), 0.68))
