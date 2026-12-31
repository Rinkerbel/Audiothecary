"""What the two views of the books and the details share: icons, colours, small covers and thin bars."""

import hashlib
import math
import os
import re
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPalette, QPen, QPixmap, QTextLayout,
    QTextOption,
)
from PySide6.QtWidgets import QApplication, QLabel, QSizePolicy, QToolTip, QVBoxLayout, QWidget

from converter.audio import durations, engine
from converter.window.drawing import draw
from converter.window.frames import Turning, is_calm
from converter.window.progress import sections
from converter.window.theme import follow
from converter.window.widgets import wrap
from converter.window.work import Message

# ---------------------------------------------------------------- icons, on 24 x 24


def _line(painter, *numbers):
    painter.drawPolyline([QPointF(x, y) for x, y in zip(numbers[::2], numbers[1::2])])


def _circle(painter, x, y, radius):
    painter.drawEllipse(QPointF(x, y), radius, radius)


def _folder(painter):
    _line(painter, 3, 19, 3, 5, 9, 5, 11.5, 8, 21, 8, 21, 19, 3, 19)


def _paint(painter, name, color):
    match name:
        case "good":
            _circle(painter, 12, 12, 9)
            _line(painter, 8, 12.3, 11, 15.3, 16.3, 9.3)
        case "bad":
            _circle(painter, 12, 12, 9)
            _line(painter, 12, 7.5, 12, 12.8)
            painter.drawPoint(QPointF(12, 16.3))
        case "attention":
            _line(painter, 12, 3.5, 21.5, 20, 2.5, 20, 12, 3.5)
            _line(painter, 12, 9.5, 12, 14)
            painter.drawPoint(QPointF(12, 17))
        case "star":
            painter.setBrush(color)
            painter.drawPolygon([QPointF(12 + size * math.sin(n * math.pi / 5), 12.8 - size * math.cos(n * math.pi / 5))
                                 for n in range(10) for size in ((4.2, 9.5)[n % 2 == 0],)])
        case "half star":           # only the left half is filled
            points = [QPointF(12 + size * math.sin(n * math.pi / 5), 12.8 - size * math.cos(n * math.pi / 5))
                      for n in range(10) for size in ((4.2, 9.5)[n % 2 == 0],)]
            painter.drawPolygon(points)
            painter.setBrush(color)
            painter.drawPolygon([points[0], *points[5:]])
        case "check":
            _line(painter, 3.5, 6, 5.5, 8, 9, 4)
            _line(painter, 3.5, 15, 5.5, 17, 9, 13)
            _line(painter, 12.5, 6.5, 20.5, 6.5)
            _line(painter, 12.5, 15.5, 20.5, 15.5)
        case "prepare":
            _line(painter, 13.5, 3, 5.5, 13.5, 12, 13.5, 10.5, 21, 18.5, 10.5, 12, 10.5, 13.5, 3)
        case "waiting":
            _circle(painter, 12, 12, 9)
            _line(painter, 12, 7, 12, 12, 15.2, 14)
        case "ready":
            _circle(painter, 12, 12, 9)
        case "stopped":
            _circle(painter, 12, 12, 9)
            painter.setBrush(color)
            painter.drawRect(QRectF(9.5, 9.5, 5, 5))
        case "busy" if is_calm():       # not like something that should turn
            _circle(painter, 12, 12, 9)
            painter.setBrush(color)
            painter.drawPolygon([QPointF(10, 8.3), QPointF(16, 12), QPointF(10, 15.7)])
        case "busy":
            _arc(painter, Turning.angle())
        case "add file":
            _line(painter, 13, 3, 6, 3, 6, 21, 18, 21, 18, 8, 13, 3, 13, 8, 18, 8)
            _line(painter, 12, 11.5, 12, 17.5)
            _line(painter, 9, 14.5, 15, 14.5)
        case "add folder":
            _folder(painter)
            _line(painter, 12, 10.8, 12, 16.2)
            _line(painter, 9.3, 13.5, 14.7, 13.5)
        case "folder":
            _folder(painter)
        case "clear":
            _line(painter, 4, 6.5, 20, 6.5)
            _line(painter, 6.5, 6.5, 7.5, 20.5, 16.5, 20.5, 17.5, 6.5)
            _line(painter, 9, 6.5, 9, 3.5, 15, 3.5, 15, 6.5)
        case "settings":
            for y, x in ((8, 14), (16, 10)):
                _line(painter, 4, y, x - 3, y)
                _line(painter, x + 3, y, 20, y)
                _circle(painter, x, y, 2.6)
        case "tag":
            _line(painter, 3, 3, 12, 3, 21, 12, 12, 21, 3, 12, 3, 3)
            _circle(painter, 7.6, 7.6, 0.8)
        case "start":
            painter.setBrush(color)
            painter.drawPolygon([QPointF(8, 5), QPointF(19, 12), QPointF(8, 19)])
        case "stop":
            painter.setBrush(color)
            painter.drawRect(QRectF(6.5, 6.5, 11, 11))
        case "author":
            _line(painter, 4, 20, 6.5, 9, 13, 7, 17, 11, 15, 17.5, 4, 20)       # the nib of a pen
            _line(painter, 4, 20, 10.5, 13.5)
            _line(painter, 15.5, 4.5, 19.5, 8.5)
        case "narrator":
            painter.drawRoundedRect(QRectF(9, 3, 6, 11), 3, 3)
            painter.drawArc(QRectF(5.5, 5.5, 13, 13), 180 * 16, 180 * 16)
            _line(painter, 12, 18.5, 12, 21.5)
        case "files":
            painter.drawRoundedRect(QRectF(4, 8, 12, 13), 1.5, 1.5)
            _line(painter, 9, 4, 20, 4, 20, 16)
        case "open":
            _line(painter, 6, 9, 12, 15, 18, 9)
        case "undo" | "redo":
            if name == "redo":          # the same in a mirror
                painter.translate(24, 0)
                painter.scale(-1, 1)
            _line(painter, 8.5, 4, 3.5, 9, 8.5, 14)
            _line(painter, 3.5, 9, 14.5, 9)
            painter.drawArc(QRectF(9, 9, 11, 11), 90 * 16, -180 * 16)
            _line(painter, 14.5, 20, 9, 20)
        case "closed":
            _line(painter, 9, 6, 15, 12, 9, 18)
        case "memory":
            painter.drawRoundedRect(QRectF(5, 5, 14, 14), 1.5, 1.5)
            painter.drawRect(QRectF(9.5, 9.5, 5, 5))
            for at in (9, 15):
                for line in ((at, 2.5, at, 5), (at, 19, at, 21.5), (2.5, at, 5, at), (19, at, 21.5, at)):
                    _line(painter, *line)
        case "download":
            _line(painter, 12, 4, 12, 15)
            _line(painter, 7.5, 10.8, 12, 15.3, 16.5, 10.8)
            _line(painter, 4, 20, 20, 20)
        case "private":
            painter.drawRoundedRect(QRectF(5, 11, 14, 9.5), 1.5, 1.5)
            painter.drawArc(QRectF(8, 4, 8, 8), 0, 180 * 16)
            _line(painter, 8, 8, 8, 11)
            _line(painter, 16, 8, 16, 11)
        case "sent":
            _line(painter, 12, 15, 12, 4)
            _line(painter, 7.5, 8.2, 12, 3.7, 16.5, 8.2)
            _line(painter, 4, 14, 4, 20, 20, 20, 20, 14)
        case "cost":
            _circle(painter, 12, 12, 9)
            painter.drawArc(QRectF(9, 7.5, 6, 4.5), 30 * 16, 240 * 16)
            painter.drawArc(QRectF(9, 12, 6, 4.5), 90 * 16, -240 * 16)
            _line(painter, 12, 5.8, 12, 18.2)
        case "search":
            _circle(painter, 10.5, 10.5, 6.5)
            _line(painter, 15.3, 15.3, 20.5, 20.5)
        case "about":
            _circle(painter, 12, 12, 9)
            _line(painter, 12, 11, 12, 16.5)
            painter.drawPoint(QPointF(12, 7.6))
        case "question":
            _circle(painter, 12, 12, 9)
            path = QPainterPath(QPointF(9.2, 9.6))
            path.cubicTo(9.2, 5.9, 14.8, 5.9, 14.8, 9.4)
            path.cubicTo(14.8, 11.6, 12, 11.6, 12, 13.8)
            painter.drawPath(path)
            painter.drawPoint(QPointF(12, 16.8))
        case "new chapter":
            _line(painter, 5, 21, 5, 4, 15.5, 4, 13, 8, 15.5, 12, 5, 12)
            _line(painter, 18, 14, 18, 21)
            _line(painter, 14.5, 17.5, 21.5, 17.5)
        case "flag":
            _line(painter, 5, 21, 5, 4, 19, 4, 16, 8.5, 19, 13, 5, 13)
        case "bin":
            _line(painter, 4, 6.5, 20, 6.5)
            _line(painter, 9, 6.5, 9, 4, 15, 4, 15, 6.5)
            _line(painter, 6, 6.5, 7, 20.5, 17, 20.5, 18, 6.5)
            _line(painter, 10.3, 10.5, 10.3, 16.5)
            _line(painter, 13.7, 10.5, 13.7, 16.5)
        case "start here":          # a flag that is put down
            _line(painter, 8, 21, 8, 4, 19, 4, 16.2, 8, 19, 12, 8, 12)
            _line(painter, 3.5, 21, 12.5, 21)
        case "pause before" | "pause after":
            if name == "pause after":
                painter.translate(24, 0)
                painter.scale(-1, 1)
            _line(painter, 4.5, 5, 4.5, 19)
            _line(painter, 20, 12, 9, 12)
            _line(painter, 13, 7.5, 8.5, 12, 13, 16.5)
        case "snap":                # a magnet
            painter.drawArc(QRectF(5, 8, 14, 12), 180 * 16, 180 * 16)
            painter.drawArc(QRectF(9.5, 11, 5, 4.5), 180 * 16, 180 * 16)
            _line(painter, 5, 14, 5, 4.5, 9.5, 4.5, 9.5, 13.2)
            _line(painter, 19, 14, 19, 4.5, 14.5, 4.5, 14.5, 13.2)
            _line(painter, 5, 8, 9.5, 8)
            _line(painter, 14.5, 8, 19, 8)
        case "table":
            for y in (5.5, 12, 18.5):
                _line(painter, 3.5, y, 20.5, y)
        case "genre":               # three books on a shelf
            _line(painter, 4, 20, 4, 6, 8, 6, 8, 20, 4, 20)
            _line(painter, 8, 6, 8, 3.5, 12.5, 3.5, 12.5, 20, 8, 20)
            _line(painter, 12.5, 7.5, 16, 6.5, 20.5, 19, 16.8, 20.2, 12.5, 8.5)
        case "date":
            painter.drawRoundedRect(QRectF(3.5, 5, 17, 15.5), 1.5, 1.5)
            _line(painter, 3.5, 10, 20.5, 10)
            _line(painter, 8, 2.8, 8, 6.8)
            _line(painter, 16, 2.8, 16, 6.8)
        case "publisher":
            _line(painter, 5, 20.5, 5, 3.5, 15, 3.5, 15, 20.5)
            _line(painter, 15, 10, 20, 10, 20, 20.5)
            _line(painter, 2.5, 20.5, 21.5, 20.5)
            for y in (8, 12, 16):
                _line(painter, 8.8, y, 11.2, y)
        case "language":
            _circle(painter, 12, 12, 9)
            painter.drawEllipse(QPointF(12, 12), 4, 9)
            _line(painter, 3, 12, 21, 12)
        case "codec":
            for x, half in ((4, 2.5), (8, 6), (12, 9), (16, 5), (20, 2)):
                _line(painter, x, 12 - half, x, 12 + half)
        case "bitrate":
            painter.drawArc(QRectF(3, 5, 18, 18), -20 * 16, 220 * 16)
            _line(painter, 12, 14, 16, 9)
        case "sample rate":
            path = QPainterPath(QPointF(2.5, 12))
            path.cubicTo(6, 0, 8.5, 0, 12, 12)
            path.cubicTo(15.5, 24, 18, 24, 21.5, 12)
            painter.drawPath(path)
        case "channels" | "channel layout":
            _line(painter, 4, 9, 8, 9, 13, 4.5, 13, 19.5, 8, 15, 4, 15, 4, 9)
            painter.drawArc(QRectF(11.5, 7.5, 6, 9), -60 * 16, 120 * 16)
            if name == "channel layout":
                painter.drawArc(QRectF(11.5, 4, 10, 16), -60 * 16, 120 * 16)
        case "container":
            _line(painter, 12, 3, 20, 7.5, 20, 16.5, 12, 21, 4, 16.5, 4, 7.5, 12, 3)
            _line(painter, 4, 7.5, 12, 12, 20, 7.5)
            _line(painter, 12, 12, 12, 21)
        case "number":              # a bar code
            for x in (3.5, 7, 12, 15.5, 20.5):
                _line(painter, x, 5, x, 19)
        case "file":
            _line(painter, 13, 3, 6, 3, 6, 21, 18, 21, 18, 8, 13, 3, 13, 8, 18, 8)
        case "text":
            for y, right in ((5.5, 20.5), (12, 20.5), (18.5, 13)):
                _line(painter, 3.5, y, right, y)
        case "series":
            _line(painter, 3.5, 4.5, 20.5, 4.5)
            for y in (9, 16):
                painter.drawRect(QRectF(3.5, y, 4.5, 4.5))
                _line(painter, 12, y + 2.2, 20.5, y + 2.2)


def _arc(painter, degrees):
    painter.drawArc(QRectF(3, 3, 18, 18), round((90 - degrees) * 16), -230 * 16)


def paint_turning(painter, rect, color, degrees):
    """The icon for a book that is worked on, see Turning."""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.translate(rect.topLeft())
    painter.scale(rect.width() / 24, rect.height() / 24)
    painter.setPen(QPen(color, 2.0, Qt.SolidLine, Qt.RoundCap))
    _arc(painter, degrees)
    painter.restore()


def paint_icon(painter, name, rect, color, thick=2.0):
    if color.alpha() < 255:
        # Drawn as a whole first. Otherwise, lines of a see-through colour are darker where they meet.
        solid, drawn = QColor(color), painter.worldTransform()
        sharp = painter.device().devicePixelRatioF() * math.hypot(drawn.m11(), drawn.m12())
        solid.setAlpha(255)
        painter.save()
        painter.setOpacity(painter.opacity() * color.alphaF())
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawPixmap(rect.topLeft(), _solid(name, round(rect.width() * sharp), sharp, solid.rgb(), thick))
        painter.restore()
        return
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.translate(rect.topLeft())
    painter.scale(rect.width() / 24, rect.height() / 24)
    painter.setPen(QPen(color, thick, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(Qt.NoBrush)
    _paint(painter, name, color)
    painter.restore()


@lru_cache(300)
def _solid(name, side, sharp, rgb, thick):
    picture = QPixmap(side, side)
    picture.fill(Qt.transparent)
    painter = QPainter(picture)
    paint_icon(painter, name, QRectF(0, 0, side, side), QColor(rgb), thick)
    painter.end()
    picture.setDevicePixelRatio(sharp)
    return picture


@lru_cache(200)
def _icon(name, rgba):
    color = QColor.fromRgba(rgba)
    return draw(color, lambda painter: paint_icon(painter, name, QRectF(2, 2, 28, 28), color, 1.8))


def icon(name, color):
    return _icon(name, color.rgba())


def give_icon(button, name):
    """The icon keeps the colour of the text of the button, also when the theme changes."""
    button.setIconSize(QSize(18, 18))
    button.icon_name = name

    def update():
        button.setIcon(icon(button.icon_name, button.palette().color(QPalette.Active, QPalette.ButtonText)))
    button.update_icon = update
    follow(button, update)


def change_icon(button, name):
    if button.icon_name != name:
        button.icon_name = name
        button.update_icon()


def icon_label(name, about):
    """An icon in front of a text. about is what it stands for, for screen readers."""
    label = QLabel()
    label.setAccessibleName(about)
    follow(label, lambda: label.setPixmap(
        icon(name, label.palette().color(QPalette.PlaceholderText)).pixmap(18, 18)))
    return label


class _Bubble(QWidget):
    """Texts in a box with a point at what they are about. It is a part of the window, so it is at the same place everywhere."""

    POINT = 7           # pixels that it stands out

    def __init__(self, lines, mark):
        window = mark.window()
        super().__init__(window)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9 + self.POINT, 12, 9)
        layout.setSpacing(5)
        for line in lines:
            label = QLabel(line, textFormat=Qt.PlainText)
            label.setForegroundRole(QPalette.ToolTipText)
            if label.sizeHint().width() > window.width() - 60:
                label.setWordWrap(True)
                label.setFixedWidth(window.width() - 60)
            layout.addWidget(label)
        self.adjustSize()
        under = mark.mapTo(window, mark.rect().center() + QPoint(0, mark.height() // 2 + 1))
        self.move(max(8, min(under.x() - 24, window.width() - self.width() - 8)), under.y())
        self.at = under.x() - self.x()
        self.show()
        self.raise_()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        shape, point = QPainterPath(), QPainterPath()
        shape.addRoundedRect(QRectF(self.rect()).adjusted(0.5, self.POINT + 0.5, -0.5, -0.5), 6, 6)
        low = self.POINT + 1
        point.addPolygon([QPointF(self.at - self.POINT, low), QPointF(self.at, 1), QPointF(self.at + self.POINT, low)])
        point.closeSubpath()
        painter.setPen(QPen(faint(self.palette(), 0.35), 1))
        painter.setBrush(self.palette().color(QPalette.ToolTipBase))
        painter.drawPath(shape.united(point))


class HelpMark(QLabel):
    """A question mark that explains something as long as the mouse is on it, without the wait of a tooltip. Also with Tab."""

    def __init__(self, about):
        super().__init__(focusPolicy=Qt.TabFocus)
        self.setAccessibleName(about)
        self.setCursor(Qt.WhatsThisCursor)
        self.lines, self.bubble = (), None
        follow(self, self._draw)

    def tell(self, *lines):
        self.lines = lines
        self.setAccessibleDescription(" ".join(lines))

    def _draw(self):
        role = QPalette.Text if self.bubble else QPalette.PlaceholderText
        self.setPixmap(icon("question", self.palette().color(role)).pixmap(18, 18))

    def _show(self, shown):
        if self.bubble:
            self.bubble.hide()
            self.bubble.deleteLater()
        self.bubble = _Bubble(self.lines, self) if shown else None
        self._draw()

    def event(self, event):
        if event.type() in (QEvent.Enter, QEvent.FocusIn):
            self._show(True)
        elif event.type() in (QEvent.Leave, QEvent.FocusOut, QEvent.Hide):
            self._show(False)
        return super().event(event)


# ---------------------------------------------------------------- colours

TONES = {"good": ("#1d7a43", "#66c98b"), "bad": ("#b3261e", "#ff9382"), "odd": ("#8a5a00", "#e9b657")}


def is_dark(palette):
    return palette.color(QPalette.Base).lightness() < 128


def tone(palette, name):
    """The colour for a text that is good, bad or odd. It is easy to read on a light and a dark list."""
    return QColor(TONES[name][is_dark(palette)])


def mix(color, back, share):
    return QColor(*(round(share * c + (1 - share) * b)
                    for c, b in zip(color.getRgb()[:3], back.getRgb()[:3])))


def faint(palette, share):
    """A hint of the text colour."""
    color = QColor(palette.color(QPalette.Active, QPalette.Text))
    color.setAlphaF(share)
    return color


def accent():
    """The colour of the system for what is selected, which the lists only use for progress."""
    return QApplication.palette().color(QPalette.Active, QPalette.Highlight)


def working(palette):
    """The same for thin bars and icons, which need more contrast on a dark row that is selected."""
    return accent().lighter(140) if is_dark(palette) else accent()


def soften_selection(view):
    """Selected rows get a light tint instead of the full colour, so that everything on them can still be
    read."""
    palette, usual = view.palette(), QApplication.palette()
    text, base = palette.color(QPalette.Text), palette.color(QPalette.Base)
    changed, different = QPalette(), False
    for group, share in ((QPalette.Active, 0.34 if is_dark(palette) else 0.18),
                         (QPalette.Inactive, 0.24 if is_dark(palette) else 0.12)):
        for role, color in ((QPalette.Highlight, mix(accent(), base, share)),
                            (QPalette.HighlightedText, text)):
            changed.setColor(group, role, color)
            different |= palette.color(group, role) != color
    # Setting it causes another palette change, which then ends here.
    if different:
        view.setPalette(changed)


# ---------------------------------------------------------------- the status and the size of a book

ICONS = {"Done": "good", "Updated": "good", "Tags copied": "good", "Already converted": "good", "Waiting": "waiting",
         "Failed": "bad", "Not converted": "bad", "File not found": "bad", "Stopped": "stopped"}


def status_icon(row):
    return "busy" if row.running else ICONS.get(row.status, "ready")


def needs_attention(row):
    """Whether Check books has something to say about a book. One that is in work or failed shows that instead."""
    return bool(row.remarks) and status_icon(row) in ("ready", "good")


def status_tip(row):
    """What the mouse shows on the status of a book: why it failed, or what to look at."""
    return "\n".join(filter(None, [*row.remarks, row.detail])) if needs_attention(row) else row.detail


def paint_bar(painter, rect, share, color, back):
    """A thin bar with round ends."""
    round_ = rect.height() / 2
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(back)
    painter.drawRoundedRect(rect, round_, round_)
    if share > 0:
        painter.setBrush(color)
        painter.drawRoundedRect(QRectF(rect.left(), rect.top(), max(rect.height(), rect.width() * min(1, share)),
                                       rect.height()), round_, round_)


def paint_progress(painter, rect, row, palette):
    """How far a book is, with a section for every part that is encoded by itself."""
    back = faint(palette, 0.2)
    if not row.parts or len(row.parts) < 2:
        paint_bar(painter, rect, row.share, working(palette), back)
        return
    painter.setRenderHint(QPainter.Antialiasing, False)
    for left, width, share in sections(row.parts, rect.width()):
        place = QRectF(rect.left() + left, rect.top(), width, rect.height())
        painter.fillRect(place, back)
        place.setWidth(width * share)
        painter.fillRect(place, working(palette))


LINE = 5        # how high a thin bar is


def paint_text(painter, rect, text, color, font, align=Qt.AlignLeft):
    painter.setFont(font)
    painter.setPen(color)
    painter.drawText(rect, int(align | Qt.AlignVCenter | Qt.TextSingleLine),
                     painter.fontMetrics().elidedText(text, Qt.ElideRight, int(rect.width()) + 1))


def paint_lines(painter, rect, text, color, font, count):
    """The same over several lines, and only the last one of them is cut off."""
    painter.setFont(font)
    painter.setPen(color)
    metrics, high, layout = painter.fontMetrics(), rect.height() / count, QTextLayout(text, font)
    how = QTextOption()
    how.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)       # an address of a site can be longer than a line
    layout.setTextOption(how)
    layout.beginLayout()
    for number in range(count):
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(rect.width())
        start, end = line.textStart(), line.textStart() + line.textLength()
        shown = text[start:end] if number < count - 1 else metrics.elidedText(text[start:], Qt.ElideRight, int(rect.width()) + 1)
        painter.drawText(QRectF(rect.left(), rect.top() + number * high, rect.width(), high),
                         int(Qt.AlignLeft | Qt.AlignVCenter | Qt.TextSingleLine), shown)
    layout.endLayout()


def fitting(font, text, width):
    """The same font, or a somewhat smaller one if the text would be cut off."""
    for percent in range(100, 75, -5):
        smaller = QFont(font)
        smaller.setPointSizeF(font.pointSizeF() * percent / 100)
        if QFontMetrics(smaller).horizontalAdvance(text) <= width:
            break
    return smaller


def halves(rect, metrics):
    """Room for two lines of text in a row."""
    height = metrics.height()
    top = rect.top() + (rect.height() - 2 * height - 1) / 2
    return (QRectF(rect.left(), top, rect.width(), height),
            QRectF(rect.left(), top + height + 1, rect.width(), height))


def paint_status(painter, rect, row, palette, font, small, seen=lambda place, color: None):
    """An icon with a word. Books in work have a bar, and those that failed say why. seen(place, color) hears where an icon is
    that has to turn."""
    kind, metrics = "attention" if needs_attention(row) else status_icon(row), painter.fontMetrics()
    strong = palette.color(QPalette.Active, QPalette.Text)
    weak = faint(palette, 0.68)
    color = {"good": tone(palette, "good"), "bad": tone(palette, "bad"), "busy": working(palette),
             "attention": tone(palette, "odd")}.get(kind, weak)
    side = 18
    place = QRectF(rect.left(), rect.top() + (rect.height() - side) / 2, side, side)
    paint_icon(painter, kind, place, color)
    if kind == "busy":
        seen(place, color)
    room = QRectF(rect).adjusted(side + 8, 0, 0, 0)
    if row.running and row.status != engine.UPDATING:
        first, second = halves(room, metrics)
        words = row.status.split(", ")
        if len(words) == 1:             # a step such as joining the parts
            paint_text(painter, first, words[0], strong, fitting(font, words[0], first.width()))
        else:
            bold = QFont(font)
            bold.setBold(True)
            paint_text(painter, first, words[1], strong, bold)
            taken = painter.fontMetrics().horizontalAdvance(words[1] + "  ")
            paint_text(painter, first.adjusted(taken, 0, 0, 0), " ".join(words[2:]), strong, font)
        paint_progress(painter, QRectF(second.left(), second.center().y() - 1, second.width(), LINE), row, palette)
    elif kind == "bad" and row.detail:
        first, second = halves(room, metrics)
        paint_text(painter, first, row.status, color, font)
        paint_text(painter, second, " ".join(row.detail.split()), strong, small)
    else:
        paint_text(painter, room, row.status, color if kind == "good" or kind == "bad" else strong, font)


def paint_size(painter, rect, text, row, palette, font, small):
    """The old and the new size. The bar shows how much of the old one is left."""
    first, second = halves(rect, painter.fontMetrics())
    new = row.new_size or row.estimate
    if not (new and row.book.size):
        paint_text(painter, rect, text, palette.color(QPalette.Active, QPalette.Text), font)
        return
    paint_text(painter, first, text, palette.color(QPalette.Active, QPalette.Text), font)
    share, weak = new / row.book.size, faint(palette, 0.68)
    done = tone(palette, "good") if row.new_size and share < 1 else None
    painter.setFont(small)
    room = painter.fontMetrics().horizontalAdvance("−100%") + 4
    paint_bar(painter, QRectF(second.left(), second.center().y() - 1, second.width() - room - 4, LINE),
              share, done or faint(palette, 0.5), faint(palette, 0.16))
    percent = round(100 * share - 100)
    paint_text(painter, second.adjusted(second.width() - room, 0, 0, 0),
               f"{'−' if percent < 0 else '+' if percent else ''}{abs(percent)}%", done or weak, small, Qt.AlignRight)


# ---------------------------------------------------------------- small covers

class Thumbs(QObject):
    """The covers for the lists. They are read one after the other, and only once they come into view.

    Small copies are kept in folder, because reading one of those takes far less time than opening the audiobook and
    decoding the whole picture. That is so quick that the copies for what is in view are read while it is painted. In a thread,
    the covers would appear one by one.
    """

    ready = Signal()
    SIDE, MOST, WAITING = 128, 500, 60
    AT_ONCE = 0.1       # seconds that reading them may take before the window reacts again. The others come from the thread

    def __init__(self, read, parent=None, folder=None):
        super().__init__(parent)
        self.folder = folder and Path(folder)
        self.read = read                    # gives the bytes of the cover of a book, or None
        self.known, self.asked, self.paused = OrderedDict(), OrderedDict(), False
        self.busy, self.scaled, self.spent = False, {}, 0
        self.pool = ThreadPoolExecutor(1, thread_name_prefix="small cover")
        self._read = Message(self)
        self._read.connect(self._done)

    @staticmethod
    def _key(book):
        return book.key, book.size, book.modified, book.has_cover, book.new_cover and hash(book.new_cover)

    def _copy(self, book):
        """The file for the small copy. Another picture, or a file that was changed, gets another name."""
        if book.new_cover:
            facts = hashlib.sha256(book.new_cover).hexdigest()
        else:
            facts = [(str(file.path), file.size, file.modified, file.has_cover) for file in book.files or [book]]
            if book.files and book.cover_file:
                about = book.cover_file.stat()
                facts.append((str(book.cover_file), about.st_size, about.st_mtime_ns))
        return self.folder / hashlib.sha256(repr((self.SIDE, facts)).encode()).hexdigest()[:32]

    def tidy(self, books):
        """Remove the copies for books that are no longer in the list."""
        if self.folder:
            self.pool.submit(self._tidy, list(books))

    def _tidy(self, books):
        wanted = set()
        for book in books:
            try:
                wanted.add(self._copy(book).name)
            except OSError:
                pass            # the picture in its folder is gone
        try:
            for file in self.folder.iterdir():
                if re.fullmatch(r"[0-9a-f]{32}(\.tmp)?", file.name) and file.name not in wanted:
                    file.unlink()
        except OSError:
            pass                # there are none yet, or one is in use

    def find(self, book):
        """The cover as a QImage. None if the book has none, or if it comes later."""
        if not book.has_cover:
            return None
        key = self._key(book)
        if key in self.known:
            self.known.move_to_end(key)
            return self.known[key]
        if image := self._at_once(book):
            self._keep(key, image)
            return image
        self.asked[key] = book
        self.asked.move_to_end(key)
        while len(self.asked) > self.WAITING:       # scrolled past long ago
            self.asked.popitem(last=False)
        self._next()
        return None

    def _at_once(self, book):
        """The small copy, if there is one and there is still time for it."""
        if not self.folder or self.spent >= self.AT_ONCE or book.files and book.cover_file:
            return None             # a picture beside the book can be on a drive that has to start first
        if not self.spent:
            QTimer.singleShot(0, self, self._go_on)
        began, image = time.monotonic(), None
        try:
            image = QImage(str(self._copy(book)))
        except OSError:
            pass
        self.spent += max(time.monotonic() - began, 1e-6)
        return None if image is None or image.isNull() else image

    def _go_on(self):
        self.spent = 0

    def forget(self):
        self.known.clear()
        self.scaled.clear()

    def same(self, old, new):
        """The file got another name or other tags, so the picture does not have to be read again."""
        if (image := self.known.get(self._key(old))) and new.has_cover:
            self.known[self._key(new)] = image

    def pause(self, on):
        """While originals are replaced, nothing else may have them open."""
        self.paused = on
        self._next()

    def _next(self):
        if self.asked and not self.busy and not self.paused:
            self.busy = True
            self.pool.submit(self._work, *self.asked.popitem())

    def _work(self, key, book):
        image = copy = None
        try:
            copy = self.folder and self._copy(book)
            if copy and copy.exists():
                image = QImage(str(copy))
        except OSError:
            pass
        if not image or image.isNull():
            image = self._make(book, copy)
        self._read.emit(key, image)

    def _make(self, book, copy):
        """Read the cover of the book, and keep a small copy of it."""
        try:
            image = QImage.fromData(self.read(book) or b"")
        except Exception:
            return None                     # converting reports real problems
        if image.isNull():
            return None
        image = image.scaled(QSize(self.SIDE, self.SIDE), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        if copy:
            try:
                copy.parent.mkdir(parents=True, exist_ok=True)
                new = copy.with_suffix(".tmp")
                if image.save(str(new), "PNG"):
                    os.replace(new, copy)
            except OSError:
                pass                        # it is only slower the next time
        return image

    def _keep(self, key, image):
        self.known[key] = image
        while len(self.known) > self.MOST:
            self.known.popitem(last=False)

    def _done(self, key, image):
        self.busy = False
        self._keep(key, image)
        self._next()
        self.ready.emit()

    def paint(self, painter, rect, book, palette):
        """The cover with round corners, as large as it fits, or the outline of a book, which is always square."""
        image = self.find(book)
        if image is None:
            side = min(rect.width(), rect.height())
            rect = QRectF(rect.center().x() - side / 2, rect.center().y() - side / 2, side, side)
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(faint(palette, 0.35), 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
            if not book.has_cover:
                inside = QRectF(0, 0, rect.width() * 0.36, rect.height() * 0.46)
                inside.moveCenter(rect.center())
                painter.drawRoundedRect(inside, 1.5, 1.5)
                spine = inside.left() + inside.width() * 0.25
                painter.drawLine(QPointF(spine, inside.top()), QPointF(spine, inside.bottom()))
            painter.restore()
            return
        sharp = painter.device().devicePixelRatioF()
        key = image.cacheKey(), round(rect.width() * sharp), round(rect.height() * sharp)
        if key not in self.scaled:
            if len(self.scaled) > 2 * self.MOST:
                self.scaled.clear()
            small = QPixmap.fromImage(image.scaled(QSize(*key[1:]), Qt.KeepAspectRatio, Qt.SmoothTransformation))
            picture = QPixmap(small.size())
            picture.fill(Qt.transparent)
            path = QPainterPath()
            path.addRoundedRect(QRectF(small.rect()), 4 * sharp, 4 * sharp)
            rounded = QPainter(picture)
            rounded.setRenderHint(QPainter.Antialiasing)
            rounded.fillPath(path, QBrush(small))
            rounded.end()
            picture.setDevicePixelRatio(sharp)
            self.scaled[key] = picture
        picture = self.scaled[key]
        size = picture.deviceIndependentSize()
        painter.drawPixmap(QPointF(rect.left() + (rect.width() - size.width()) / 2,
                                   rect.top() + (rect.height() - size.height()) / 2), picture)


# ---------------------------------------------------------------- chapters

def shares(lengths, width, least):
    """How many pixels each of these lengths gets. Very short ones get a little more, so that they can be seen, and all
    others are in proportion."""
    least = min(least, width / len(lengths) / 2) if lengths else 0
    short = set()
    while True:
        left = width - least * len(short)
        total = sum(length for number, length in enumerate(lengths) if number not in short)
        scale = left / total if total else 0
        more = {number for number, length in enumerate(lengths) if number not in short and length * scale < least}
        if not more:
            return [least if number in short else length * scale for number, length in enumerate(lengths)]
        short |= more


class ChapterStrip(QWidget):
    """The chapters of a book in a row, each as wide as it is long.

    If there are too many of them, neighbours share a block, and a line below says how many. A very short one, such as an
    introduction, is a little wider than it should be. Hovering over a block says what is in it.
    """

    NARROWEST = 5       # pixels that a block has on average at least
    LEAST = 8           # and what a short one gets, if there is room for that
    HEIGHT = 10
    STEPS = (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000)

    def __init__(self):
        super().__init__()
        self.lengths, self.names = [], []
        self.bar, self.note = _Blocks(self), QLabel()
        self.note.setForegroundRole(QPalette.PlaceholderText)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self.bar)
        layout.addWidget(self.note)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def show_chapters(self, lengths, names=()):
        self.lengths = lengths if len(lengths) > 1 and sum(lengths) else []
        self.names = list(names)
        self.setVisible(bool(self.lengths))
        self._say()
        self.bar.update()

    def together(self, width):
        """How many chapters share a block in this width."""
        count = len(self.lengths)
        return next((step for step in self.STEPS if width / -(-count // step) >= self.NARROWEST), count)

    def blocks(self, width):
        """Every block as (left, width, first chapter, the one after its last)."""
        step = self.together(width)
        starts = range(0, len(self.lengths), step)
        found, left = [], 0
        for first, wide in zip(starts, shares([sum(self.lengths[start:start + step]) for start in starts], width,
                                              self.LEAST)):
            found.append((left, wide, first, min(first + step, len(self.lengths))))
            left += wide
        return found

    def about(self, first, after):
        """What is in a block: the chapters with their lengths, or only the first and last of many."""
        def line(number):
            name = " ".join(self.names[number].split()) if number < len(self.names) else ""
            return f"{number + 1}. {name or 'Chapter without a name'}"
        if after - first <= 5:
            return "\n".join(f"{line(number)}, {_time(self.lengths[number])}" for number in range(first, after))
        return (f"{line(first)}\n…\n{line(after - 1)}\n\n{after - first} chapters, "
                f"{_time(sum(self.lengths[first:after]))}")

    def _say(self):
        step = self.together(max(1, self.width())) if self.lengths else 1
        self.note.setText(f"About {step} chapters in each block" if step > 1 else "")
        self.note.setVisible(step > 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._say()


def _time(seconds):
    return durations.length(seconds, 3600).replace(" ", "\N{NO-BREAK SPACE}")


class _Blocks(QWidget):
    def __init__(self, strip):
        super().__init__()
        self.strip, self.under = strip, None
        self.setFixedHeight(strip.HEIGHT)
        self.setMouseTracking(True)

    def block_at(self, x):
        """(first chapter, the one after the last) of the block here, or None."""
        if not self.strip.lengths:
            return None
        return next(((first, after) for left, wide, first, after in self.strip.blocks(self.width())
                     if left <= x < left + wide), None)

    def _hover(self, block, point=None):
        if block != self.under:
            self.under = block
            self.update()
            if block and QToolTip.isVisible():      # it follows the mouse once it is there
                self._tell(point)

    def _tell(self, point):
        QToolTip.showText(point, wrap(self.strip.about(*self.under)), self)

    def mouseMoveEvent(self, event):
        self._hover(self.block_at(event.position().x()), event.globalPosition().toPoint())

    def leaveEvent(self, event):
        self._hover(None)

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            self._hover(self.block_at(event.pos().x()), event.globalPos())
            if self.under:
                self._tell(event.globalPos())
            return True
        return super().event(event)

    def paintEvent(self, event):
        painter, back = QPainter(self), self.palette().color(QPalette.Window)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        color = mix(accent(), back, 0.8)
        light = mix(accent(), self.palette().color(QPalette.WindowText), 0.65)
        for left, wide, first, after in self.strip.blocks(self.width()):
            painter.setBrush(light if (first, after) == self.under else color)
            painter.drawRoundedRect(QRectF(left, 0, max(1, wide - 2), self.height()), 2.5, 2.5)
