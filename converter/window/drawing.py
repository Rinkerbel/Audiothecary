"""Draws icons, so that they fit any theme and size."""

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QIcon, QIconEngine, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QStyleOption

SIDE = 32       # of the square that every icon is drawn on


class _Lines(QIconEngine):
    """Draws the icon again for every size and scale of a screen, because a picture gets blurry when it is made larger or
    smaller."""

    def __init__(self, color, paint_on, paint_disabled=None):
        super().__init__()
        self.color, self.paint_on, self.paint_disabled = color, paint_on, paint_disabled

    def clone(self):
        return _Lines(self.color, self.paint_on, self.paint_disabled)

    def pixmap(self, size, mode, state):
        """size is in the real pixels of the screen."""
        picture = QPixmap(size)
        picture.fill(Qt.transparent)
        side = min(size.width(), size.height())
        if side < 1:
            return picture
        off = mode == QIcon.Disabled
        painter = QPainter(picture)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate((size.width() - side) / 2, (size.height() - side) / 2)
        painter.scale(side / SIDE, side / SIDE)
        painter.setPen(QPen(self.color, 2))
        (self.paint_disabled if off and self.paint_disabled else self.paint_on)(painter)
        painter.end()
        if off and not self.paint_disabled:
            option = QStyleOption()
            option.palette = QApplication.palette()
            return QApplication.style().generatedIconPixmap(mode, picture, option)
        return picture

    def paint(self, painter, rect, mode, state):
        sharp = painter.device().devicePixelRatioF()
        picture = self.pixmap((rect.size().toSizeF() * sharp).toSize(), mode, state)
        picture.setDevicePixelRatio(sharp)
        painter.drawPixmap(QPoint(rect.topLeft()), picture)


def draw(color, paint, disabled=None):
    """paint(painter) draws on SIDE x SIDE, and disabled does it for a button that is off. Without that, it gets paler."""
    return QIcon(_Lines(color, paint, disabled))
