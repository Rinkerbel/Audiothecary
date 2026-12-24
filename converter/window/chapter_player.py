"""The parts of the player below the list of chapters: its buttons, the bar of the book and the close-up of a minute."""

from bisect import bisect_right

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QFontMetricsF, QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QToolTip, QWidget

from converter.window.look import accent, faint, is_dark, tone, working
from converter.window.table import clock
from converter.window.widgets import wrap

MINUTE = 60         # seconds that the close-up shows
LEAD = 20           # of those before the start of a chapter
SNAP = 9            # pixels in which the flag jumps to a pause
STEP, BIG_STEP = 5, 30      # seconds for the arrow keys and the page keys


def exact(seconds):
    """1:02:03.450"""
    ms = round(seconds * 1000)
    return f"{ms // 3_600_000}:{ms // 60_000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def _smaller(font, by=1.0):
    font = QFont(font)
    if font.pointSizeF() > 0:
        font.setPointSizeF(max(6, font.pointSizeF() - by))
    return font


class RoundButton(QAbstractButton):
    """play, back, on, previous or next, drawn in the colours of the app."""

    def __init__(self, kind, name, tip, action):
        super().__init__()
        self.kind = kind
        self.setText(name)          # for screen readers, because it is not drawn
        self.setToolTip(wrap(tip))
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(self.sizeHint())
        self.clicked.connect(lambda: action())

    def sizeHint(self):
        side = 44 if self.kind in ("play", "pause") else 34
        return QSize(side, side)

    def change(self, kind, name):
        if kind != self.kind:
            self.kind = kind
            self.setText(name)
            self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event):
        painter, palette = QPainter(self), self.palette()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        over = self.isEnabled() and self.underMouse()
        if self.kind in ("play", "pause"):
            self._paint_big(painter, over)
        else:
            if over or self.isDown():
                painter.setBrush(faint(palette, 0.18 if self.isDown() else 0.1))
                painter.drawEllipse(QRectF(self.rect()))
            color = palette.color(QPalette.Active, QPalette.WindowText)
            if not self.isEnabled():
                color.setAlphaF(0.35)
            self._paint_small(painter, color)
        if self.hasFocus():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(palette.color(QPalette.WindowText), 1, Qt.DotLine))
            painter.drawEllipse(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))

    def _paint_big(self, painter, over):
        color = accent().lighter(112) if over else accent()
        if not self.isEnabled():
            color = faint(self.palette(), 0.25)
        painter.setBrush(color.darker(115) if self.isDown() else color)
        painter.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))
        painter.setBrush(Qt.white)
        if self.kind == "pause":
            for x in (15.5, 24):
                painter.drawRoundedRect(QRectF(x, 13.5, 4.8, 17), 1.5, 1.5)
        else:
            painter.setPen(QPen(Qt.white, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPolygon(QPolygonF([QPointF(18, 14), QPointF(18, 30), QPointF(31, 22)]))

    def _paint_small(self, painter, color):
        pen = QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        if self.kind in ("back", "on"):
            way, circle = 1 if self.kind == "back" else -1, QRectF(7, 8, 20, 20)
            painter.setPen(pen)
            painter.drawArc(circle, (55 if way > 0 else 125) * 16, -290 * way * 16)
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawPolygon(QPolygonF([QPointF(17 + 5.5 * way, 3.4), QPointF(17 + 5.5 * way, 12.6),
                                           QPointF(17 - 1.5 * way, 8)]))
            font = QFont(self.font())
            font.setPixelSize(9)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(color)
            painter.drawText(circle, Qt.AlignCenter, "10")
            return
        if self.kind == "next":
            painter.translate(34, 0)
            painter.scale(-1, 1)
        painter.setPen(pen)
        painter.setBrush(color)
        painter.drawPolygon(QPolygonF([QPointF(23.5, 11), QPointF(23.5, 23), QPointF(14.5, 17)]))
        painter.drawLine(QPointF(11, 11), QPointF(11, 23))


class _Line(QWidget):
    """A stretch of time from left to right that is clicked or dragged to go somewhere.

    While it is dragged, only the line itself follows. sought comes once it is let go.
    """

    sought = Signal(float)
    EDGE = 9        # pixels at both ends

    def __init__(self, name):
        super().__init__()
        self.begin, self.end, self.place, self.dragged = 0, 1, 0, None
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def x(self, time):
        return self.EDGE + (time - self.begin) / max(0.001, self.end - self.begin) * (self.width() - 2 * self.EDGE)

    def time(self, x):
        share = (x - self.EDGE) / max(1, self.width() - 2 * self.EDGE)
        return self.begin + min(1, max(0, share)) * (self.end - self.begin)

    @property
    def shown(self):
        """Where the mark is drawn."""
        return self.place if self.dragged is None else self.dragged

    def about(self, time):
        return clock(time)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.dragged = self.time(event.position().x())
            self.update()

    def mouseMoveEvent(self, event):
        time = self.time(event.position().x())
        if self.dragged is not None:
            self.dragged = time
            self.update()
        QToolTip.showText(event.globalPosition().toPoint(), self.about(time), self)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.dragged is not None:
            time, self.dragged = self.dragged, None
            self.sought.emit(time)
            self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        QToolTip.hideText()

    def keyPressEvent(self, event):
        by = {Qt.Key_Left: -STEP, Qt.Key_Right: STEP, Qt.Key_PageDown: BIG_STEP, Qt.Key_PageUp: -BIG_STEP}.get(event.key())
        if by is None:
            super().keyPressEvent(event)
        else:
            self.sought.emit(max(0, self.place + by))

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.update()


class BookBar(_Line):
    """The whole book, with a gap between its chapters.

    The one that is played gets much more room than the others. In a book of 20 hours, one pixel would otherwise be
    more than a minute.
    """

    ROOM = 0.5          # how much of the bar the chapter gets that is played, at least
    GAP = 3             # pixels between two chapters, if both are wide enough

    def __init__(self):
        super().__init__("Place in the book")
        self.setFixedHeight(22)
        self.chapters, self.row, self.edges, self.under = [], -1, [], None

    def show_place(self, chapters, row, duration, place):
        """row is the chapter that gets more room, or -1."""
        self.place, self.end = place, max(duration, 0.001)
        if (chapters, row) != (self.chapters, self.row) or not self.edges:
            self.chapters, self.row = list(chapters), row
            self._lay_out()
        self.update()

    def _lay_out(self):
        """Where every chapter begins, as (time, share of the bar). In between, both grow evenly."""
        starts = [start for start, _ in self.chapters if start < self.end] or [0]
        if starts[0] > 0:
            starts.insert(0, 0)
        times = [*starts, self.end]
        lengths = [two - one for one, two in zip(times, times[1:])]
        row = self.row if 0 <= self.row < len(lengths) else -1
        if len(lengths) > 1 and row >= 0 and lengths[row] / self.end < self.ROOM:
            others = self.end - lengths[row]
            shares = [self.ROOM if n == row else (1 - self.ROOM) * length / others for n, length in enumerate(lengths)]
        else:
            shares = [length / self.end for length in lengths]
        self.edges, share = [], 0
        for time, more in zip(times, [*shares, 0]):
            self.edges.append((time, share))
            share += more

    def _between(self, value, one, two):
        """From the times to the shares, or the other way round."""
        row = min(max(1, bisect_right(self.edges, value, key=lambda edge: edge[one])), len(self.edges) - 1)
        first, second = self.edges[row - 1], self.edges[row]
        size = second[one] - first[one]
        share = (value - first[one]) / size if size else 0
        return first[two] + min(1, max(0, share)) * (second[two] - first[two])

    def x(self, time):
        return self.EDGE + self._between(time, 0, 1) * (self.width() - 2 * self.EDGE)

    def time(self, x):
        return self._between(min(1, max(0, (x - self.EDGE) / max(1, self.width() - 2 * self.EDGE))), 1, 0)

    def _chapter(self, time):
        return bisect_right(self.chapters, time, key=lambda chapter: chapter[0]) - 1

    def about(self, time):
        row = self._chapter(time)
        if row < 0:
            return clock(time)
        start, name = self.chapters[row]
        return f"{name or f'Chapter {row + 1}'}\n{clock(time - start)} in the chapter, {clock(time)} in the book"

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        self._hover(self._chapter(self.time(event.position().x())))

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._hover(None)

    def _hover(self, row):
        if row != self.under:
            self.under = row
            self.update()

    def paintEvent(self, event):
        painter, palette = QPainter(self), self.palette()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        ready = self.isEnabled()
        y, at, color = self.height() / 2, self.x(self.shown), working(palette) if ready else faint(palette, 0.3)
        parts = self._parts()
        for row, (left, right) in enumerate(parts):
            strong = len(parts) > 1 and row == self.row
            high = 8 if ready and row == self.under and len(parts) > 1 else 6
            for one, two, brush in ((left, right, faint(palette, 0.3 if strong else 0.17)), (left, min(right, at), color)):
                if two > one:
                    painter.setBrush(brush)
                    painter.drawRoundedRect(QRectF(one, y - high / 2, two - one, high), 2, 2)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(at, y), 8, 8)
        painter.setBrush(palette.color(QPalette.Base))
        painter.drawEllipse(QPointF(at, y), 4.5 if self.hasFocus() else 3, 4.5 if self.hasFocus() else 3)

    def _parts(self):
        """(left, right) of every chapter. Without a gap where they are too narrow for one."""
        wide = self.width() - 2 * self.EDGE
        places = [self.EDGE + share * wide for _, share in self.edges]
        found = []
        for number, (left, right) in enumerate(zip(places, places[1:])):
            last = number == len(places) - 2
            found.append((left, right if last or right - left < 2 * self.GAP else right - self.GAP))
        return found


class CloseUp(_Line):
    """One minute of the book. The gaps are pauses, and a flag is where a chapter starts. That of the selected chapter
    can be dragged, and jumps to a pause nearby. With Shift, it goes exactly where the mouse is."""

    flag_moved = Signal(float)

    def __init__(self):
        super().__init__("One minute around this place")
        self.setFixedHeight(58)
        self.flags, self.selected, self.pauses, self.holds = [], None, None, None    # holds: where the flag is dragged to
        self.duration = 0
        self.movable = False
        self.end = MINUTE

    def shows(self, start):
        """Whether the start of a chapter is well in view."""
        return self.begin + 5 <= start <= self.begin + MINUTE - 10

    def turn_to(self, place, start=None):
        """Show the minute with this place. With the start of a chapter, that has some room before it."""
        begin = self.begin
        if start is not None:
            begin = start - LEAD
        elif not begin <= place <= begin + 0.92 * MINUTE:
            begin = place - 0.12 * MINUTE
        if self.duration:
            begin = min(begin, self.duration - MINUTE)
        begin = max(0, begin)
        if begin != self.begin:
            self.begin, self.end, self.pauses = begin, begin + MINUTE, None
        self.place = place
        self.update()

    def show_chapters(self, chapters, selected):
        """selected is the row whose flag can be moved, or -1. The first chapter always starts with the book."""
        self.flags = list(chapters)
        self.selected = selected if 0 <= selected < len(self.flags) else None
        self.movable = bool(self.selected)
        self.update()

    def show_pauses(self, begin, pauses):
        if begin == self.begin:
            self.pauses = [pause for pause in pauses if pause.end > self.begin and pause.start < self.end]
            self.update()

    def about(self, time):
        return exact(time)

    # ---- the flag

    def _label(self, metrics):
        """(text, rectangle) of the flag of the selected chapter, or None."""
        if self.selected is None:
            return None
        time = self.flags[self.selected][0] if self.holds is None else self.holds
        if not self.begin <= time <= self.end:
            return None
        text = "Chapter starts" if self.holds is None else exact(time)
        wide, x = metrics.horizontalAdvance(text) + 12, self.x(time)
        left = x - 1 if x + wide < self.width() else x + 1 - wide
        return text, QRectF(left, 0, wide, metrics.height() + 2)

    def _on_flag(self, point):
        found = self.movable and self._label(QFontMetricsF(_smaller(self.font())))
        return bool(found) and (found[1].adjusted(-3, 0, 3, 3).contains(point)
                                or abs(point.x() - self.x(self.flags[self.selected][0])) <= 4)

    def snapped(self, time, freely=False):
        near = min((pause.mark for pause in self.pauses or ()), key=lambda mark: abs(mark - time), default=None)
        if not freely and near is not None and abs(self.x(near) - self.x(time)) <= SNAP:
            return near
        return time

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._on_flag(event.position()):
            self.holds = self.flags[self.selected][0]
            self.update()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.holds is not None:
            self.holds = self.snapped(self.time(event.position().x()), bool(event.modifiers() & Qt.ShiftModifier))
            self.update()
            return
        over = self.dragged is None and self._on_flag(event.position())
        self.setCursor(Qt.SizeHorCursor if over else Qt.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.holds is not None:
            time, self.holds = self.holds, None
            if abs(time - self.flags[self.selected][0]) >= 0.001:
                self.flag_moved.emit(time)
            self.update()
        else:
            super().mouseReleaseEvent(event)

    # ---- drawing

    def paintEvent(self, event):
        painter, palette = QPainter(self), self.palette()
        painter.setRenderHint(QPainter.Antialiasing)
        small = _smaller(self.font())
        painter.setFont(small)
        metrics = QFontMetricsF(small)
        top, high, at = metrics.height() + 6, 15, self.x(self.shown)
        strong, weak = working(palette) if self.isEnabled() else faint(palette, 0.3), faint(palette, 0.28)
        last = min(self.end, self.duration) if self.duration else self.end
        painter.setPen(Qt.NoPen)
        edge = self.begin
        for start, end in [*((pause.start, pause.end) for pause in self.pauses or ()), (last, last)]:
            for one, two, color in ((edge, min(start, self.shown), strong), (max(edge, self.shown), start, weak)):
                if two > one:
                    painter.setBrush(color)
                    painter.drawRoundedRect(QRectF(self.x(one), top, self.x(two) - self.x(one), high), 2.5, 2.5)
            edge = end
        painter.setPen(faint(palette, 0.62))
        free = 0
        for pause in self.pauses or ():
            text = f"{pause.length:.1f} s"
            wide = metrics.horizontalAdvance(text)
            left = self.x((pause.start + pause.end) / 2) - wide / 2
            if pause.length >= 1 and left > free:
                painter.drawText(QPointF(left, top + high + metrics.ascent() + 2), text)
                free = left + wide + 6
        odd, dark = tone(palette, "odd"), is_dark(palette)
        for row, (time, _) in enumerate(self.flags):
            if row != self.selected and self.begin <= time <= self.end:
                painter.setPen(QPen(faint(palette, 0.6), 1.5))
                painter.drawLine(QPointF(self.x(time), top - 5), QPointF(self.x(time), top + high + 4))
        if label := self._label(metrics):
            text, place = label
            x = self.x(self.flags[self.selected][0] if self.holds is None else self.holds)
            painter.setPen(QPen(odd, 2))
            painter.drawLine(QPointF(x, 2), QPointF(x, top + high + 5))
            painter.setPen(Qt.NoPen)
            painter.setBrush(odd)
            painter.drawRoundedRect(place, 3, 3)
            painter.setPen(Qt.black if dark else Qt.white)
            painter.drawText(place, Qt.AlignCenter, text)
        color = palette.color(QPalette.Active, QPalette.WindowText)
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(QRectF(at - 1.25, top - 4, 2.5, high + 8), 1.2, 1.2)
        painter.drawEllipse(QPointF(at, top + high + 4), 5 if self.hasFocus() else 4, 5 if self.hasFocus() else 4)
