"""Draws icons, so that they fit any theme and size."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPen, QPixmap


def draw(color, paint):
    picture = QPixmap(32, 32)
    picture.fill(Qt.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(color, 2))
    paint(painter)
    painter.end()
    return QIcon(picture)
