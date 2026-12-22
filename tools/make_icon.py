"""Draws icon.ico: a book with a sound wave. Run it again after changing the drawing."""

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPen


def draw(size):
    image = QImage(size, size, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 64, size / 64)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#f4ecdc"))       # the pages
    p.drawRoundedRect(QRectF(9, 6, 48, 54), 5, 5)
    cover = QLinearGradient(0, 4, 0, 54)
    cover.setColorAt(0, QColor("#4a6cf0"))
    cover.setColorAt(1, QColor("#2b3fae"))
    p.setBrush(cover)
    p.drawRoundedRect(QRectF(6, 3, 50, 51), 5, 5)
    p.setBrush(QColor(0, 0, 0, 55))     # the spine
    p.drawRoundedRect(QRectF(6, 3, 8, 51), 4, 4)
    heights = [10, 24, 34, 18, 28, 12] if size > 24 else [14, 34, 22]
    step = 35 / (len(heights) - 1) if size > 24 else 13
    p.setPen(QPen(QColor("white"), 4 if size > 24 else 6.5, Qt.SolidLine, Qt.RoundCap))
    for number, height in enumerate(heights):
        x = 18.5 + number * step * 0.94 if size > 24 else 22 + number * step
        p.drawLine(QPointF(x, 28.5 - height / 2), QPointF(x, 28.5 + height / 2))
    p.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    return data.data()


app = QGuiApplication(sys.argv)
sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
pictures = [draw(size) for size in sizes]
offset = 6 + 16 * len(sizes)
header, body = struct.pack("<HHH", 0, 1, len(sizes)), b""
for size, picture in zip(sizes, pictures):
    header += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(picture),
                          offset + len(body))
    body += picture
(Path(__file__).resolve().parent.parent / "icon.ico").write_bytes(header + body)
