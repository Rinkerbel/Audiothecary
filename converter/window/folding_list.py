"""A list in columns with headers that can be closed, which looks like the library."""

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QFontMetrics, QPainter
from PySide6.QtWidgets import QAbstractButton, QAbstractItemView, QStyle, QStyleOptionViewItem, QTreeWidget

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
        option.state &= ~QStyle.State_HasFocus      # its frame lies over the text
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


class _Headings(LinedHeader):
    def room_before(self, index):
        return self.parent().indentation() if index == self.parent().arrow_column() else 0


class _FoldButton(QAbstractButton):
    """The arrow in the heading of the column with the arrows. It lies on the heading, right above them."""

    def __init__(self, tree):
        super().__init__(tree.header())
        self.tree = tree
        self.setFocusPolicy(Qt.TabFocus)
        self.setAttribute(Qt.WA_Hover)
        for moved in (tree.header().sectionResized, tree.header().geometriesChanged, tree.horizontalScrollBar().valueChanged):
            moved.connect(self.place)

    def place(self):
        header = self.tree.header()
        self.setGeometry(header.sectionViewportPosition(self.tree.arrow_column()), 0, self.tree.indentation(), header.height())

    def sizeHint(self):
        return self.size()

    def paintEvent(self, event):
        strong = self.isEnabled() and (self.underMouse() or self.hasFocus())
        self.tree.paint_arrow(QPainter(self), self.rect(), self.tree.any_open(), 1 if strong else 0.68 if self.isEnabled() else 0.3)


class FoldingList(QTreeWidget):
    """Enter and space do nothing in it, but tell the window. Alt or Shift and a click on an arrow does the same to all headers
    beside it. fold_button, in the heading, does it to all of them."""

    entered, spaced = Signal(), Signal()

    def __init__(self, headings):
        super().__init__(columnCount=len(headings), uniformRowHeights=True, expandsOnDoubleClick=False)
        self.setHeader(_Headings(self))
        self.setHeaderLabels(headings)
        self.header().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setItemDelegate(_Lines(self))
        _Tips(self)
        self.folding = False
        self.fold_button = _FoldButton(self)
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

    def arrow_column(self):
        return max(self.treePosition(), 0)

    def any_open(self):
        return any(item.isExpanded() for item in self._headers(0) if not item.data(0, STAYS_CLOSED))

    def show_fold(self, *_):
        """What the button does now."""
        if self.folding:
            return
        text = "Collapse all" if self.any_open() else "Expand all"
        self.fold_button.setText(text)
        self.fold_button.update()
        self.fold_button.setToolTip(wrap(f"{text} (Alt+click)"))
        self.fold_button.setEnabled(bool(self._headers(0)))

    def fold(self, headers, closed):
        self.scheduleDelayedItemsLayout()       # or Qt measures the list again for every header
        self.folding = True
        for item in headers:
            item.setExpanded(not closed)
        self.folding = False
        self.show_fold()

    def fold_all(self):
        closed = self.any_open()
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
        right = self.visualRect(index.siblingAtColumn(self.arrow_column())).left()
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
            self.paint_arrow(painter, rect, self.isExpanded(index), 0.68)

    def paint_arrow(self, painter, rect, is_open, share):
        """At the right of rect, share as strong as text."""
        room, side = self.indentation(), 14
        look.paint_icon(painter, "open" if is_open else "closed",
                        QRectF(rect.right() - room + (room - side) / 2 + 1, rect.center().y() - side / 2 + 1, side, side),
                        look.faint(self.palette(), share))
