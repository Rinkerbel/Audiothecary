"""The column that says which chapters are right, with a box for all of them in its heading."""

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionViewItem

from converter.window.look import is_dark, mix, tone
from converter.window.widgets import AllBox, Ticks

NAME = "Verified"
GAP = 6                 # between a box and what is behind it


FAINT = 0.4             # of the green while the table cannot be used


def fill_green(palette):
    """For a box that is ticked, so that this can be seen from afar. The tick itself must be easy to see on the green."""
    green, back = tone(palette, "good"), palette.color(QPalette.Active, QPalette.Base)
    tick = QColor("#10291b" if is_dark(palette) else "white")
    for group, fill in ((QPalette.Active, green), (QPalette.Inactive, green), (QPalette.Disabled, mix(green, back, FAINT))):
        for role in (QPalette.Base, QPalette.Window, QPalette.WindowText):
            palette.setColor(group, role, fill)
        palette.setColor(group, QPalette.Text, tick)


class VerifiedTicks(Ticks):
    """Boxes that are green if they are ticked, with a small label behind them."""

    def paint(self, painter, option, index):
        own, table = QStyleOptionViewItem(option), self.parent()
        self.initStyleOption(own, index)
        own.state &= ~QStyle.State_HasFocus
        style, green = table.style(), tone(option.palette, "good")
        box = QStyleOptionViewItem(own)
        box.rect = style.subElementRect(QStyle.SE_ItemViewItemCheckIndicator, own, table)
        verified = own.checkState == Qt.Checked
        box.state |= QStyle.State_On if verified else QStyle.State_Off
        own.features &= ~QStyleOptionViewItem.HasCheckIndicator
        style.drawControl(QStyle.CE_ItemViewItem, own, painter, table)
        if verified:
            fill_green(box.palette)
        style.drawPrimitive(QStyle.PE_IndicatorItemViewItemCheck, box, painter, table)
        if verified:
            self._label(painter, own, box.rect.right() + GAP, green)

    def _label(self, painter, option, left, green):
        font = QFont(option.font)
        font.setPointSizeF(font.pointSizeF() * 0.88)
        metrics, back = QFontMetrics(font), option.palette.color(QPalette.Base)
        room = QRectF(left, 0, metrics.horizontalAdvance(NAME) + 14, metrics.height() + 3)
        room.moveTop(option.rect.center().y() + 0.5 - room.height() / 2)
        painter.save()
        if not option.state & QStyle.State_Enabled:
            painter.setOpacity(FAINT)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(mix(green, back, 0.18))
        painter.drawRoundedRect(room, room.height() / 2, room.height() / 2)
        painter.setPen(green)
        painter.setFont(font)
        painter.drawText(room, Qt.AlignCenter, NAME)
        painter.restore()


class VerifiedAll(AllBox):
    """The box before the heading of that column."""

    def __init__(self, table, column):
        super().__init__(table, column)
        self.header.boxes[column] = self.sizeHint().width() + GAP
        # While another column is shown or hidden, the header does not know yet where this one will be.
        self.settled = QTimer(self, singleShot=True, interval=0)
        self.settled.timeout.connect(self.place)
        self.header.sectionResized.connect(lambda *_: self.settled.start())

    def place(self):
        self.resize(self.sizeHint())
        self.move(self.header.sectionViewportPosition(self.column) + self.header.padding(), (self.header.height() - self.height()) // 2)

    def _color(self):
        super()._color()
        if self.checkState() != Qt.Unchecked:
            palette = QPalette(QApplication.palette())
            fill_green(palette)
            self.setPalette(palette)

    def show_state(self, ticked, possible, busy=False):
        super().show_state(ticked, possible)
        self.setEnabled(possible > 0 and not busy)
        self.setAccessibleName("No chapter is verified" if self.all_ticked else "All chapters are verified")
        self._color()
