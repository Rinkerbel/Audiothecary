"""The book from left to right while a model listens to it: where it listens now, where it has listened and will, and the
chapters that it found."""

import time as clocks

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from converter.window.chapter_player import TimeTip, gliding, smaller
from converter.window.frames import Frames, Glide, is_calm
from converter.window.look import faint, mix, working
from converter.window.table import clock

JUMP = 320              # milliseconds in which it goes from one place to the next
RIPPLE = 1.4            # seconds of the ring around a chapter that was just found
BREATH = 1.8            # seconds from one ring around the place where it listens to the next
OFTEN = 50              # milliseconds between two pictures of that. More would take time from a model on the processor
NEAR = 5                # pixels from the mouse to what it is about


def gone(began, length):
    """The share of something short that has passed."""
    return (clocks.monotonic() - began) / length


class ScanBar(QWidget):
    """begin(), then plan() for the places where it will listen, heard() for each of them, and show_chapters(). sweep() is for
    a step that goes through the whole book from its start."""

    EDGE, PIN, LINE, THICK = 10, 13, 33, 8       # pixels: at both ends, to the head of a chapter, to the line, and how high it is

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Where the model listens in the book")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.tip = TimeTip(self)
        self.head = Glide(self, self.update, JUMP)          # in seconds of the book
        self.rings = Frames(self, self._ring)
        self.breath = QTimer(self, interval=OFTEN, timeout=self._breathe)
        self.setFixedHeight(self.LINE + 13 + self.fontMetrics().height())
        self.begin(0)
        self.end()

    def begin(self, duration):
        """Another book."""
        self.duration, self.swept = max(0.001, duration), None
        self.planned, self.places = [], {}          # {where it listened: seconds}
        self.chapters, self.sure, self.new, self.waiting = [], [], {}, []
        self.head.jump(0)
        self.calm, self.listens = is_calm(), False
        if not self.calm:
            self.breath.start()
        self.update()

    def end(self):
        self.breath.stop()
        self.rings.stop()
        self.new, self.listens = {}, False

    # ---- what happens

    def plan(self, marks):
        """It listens there from now on, in this order."""
        self.planned, self.swept = list(marks), None
        self._go()

    def heard(self, mark, length, now=True):
        """now is False for what was heard in an earlier search."""
        if mark in self.planned:
            self.planned.remove(mark)
        # The same place is sometimes heard again, only its first words or longer.
        self.places[mark] = max(length, self.places.get(mark, 0))
        if now:
            self.swept = None
            self._go(mark)
        else:
            self.update()

    def _go(self, last=None):
        """To the place where it listens now, which is the first one that it has not told about."""
        if self.planned or last is not None:
            self.listens = True
            self._move(self.planned[0] if self.planned else last)
        self.update()

    def _move(self, place):
        self.head.jump(place) if self.calm or not self.isVisible() else self.head.to(place)

    def sweep(self, share):
        self.swept, self.listens = share, True
        self.head.jump(share * self.duration)
        self.update()

    def show_chapters(self, chapters, missing, new=(), waiting=()):
        """chapters are (start, name), and missing the (from, to, …) in which there are more of them. new are the starts of
        those that get a ring, and waiting are the chapters that the book has at a time where they were not heard yet."""
        self.chapters, self.waiting = list(chapters), list(waiting)
        starts = [start for start, _ in chapters]
        self.sure = [(one, two) for one, two in zip(starts, starts[1:])
                     if not any(begin < two and one < end for begin, end, *_ in missing)]
        if not self.calm and self.isVisible():
            self.new.update({start: clocks.monotonic() for start in new})
            if self.new:
                self.rings.start()
        self.update()

    # ---- what moves

    def _ring(self):
        self.new = {start: began for start, began in self.new.items() if gone(began, RIPPLE) < 1}
        if not self.new:
            self.rings.stop()
        self.update()

    def _breathe(self):
        if self.listens and self.isVisible() and not self.window().isMinimized():
            self.update(round(self.x(self.head.now)) - 20, 0, 40, self.height())

    # ---- the mouse

    def x(self, time):
        return self.EDGE + min(1, max(0, time / self.duration)) * (self.width() - 2 * self.EDGE)

    def about(self, x):
        """(time, title) of the chapter at x, or only the time. What was heard is in the text below, so it is not here too."""
        wide = max(1, self.width() - 2 * self.EDGE)
        time = min(1, max(0, (x - self.EDGE) / wide)) * self.duration
        start, name = min([*self.chapters, *self.waiting], key=lambda chapter: abs(chapter[0] - time), default=(None, ""))
        if start is not None and abs(start - time) <= NEAR / wide * self.duration:
            return start, " ".join(name.split())
        return time, ""

    def mouseMoveEvent(self, event):
        if self.duration > 1:
            time, text = self.about(event.position().x())
            self.tip.tell(self, self.x(time), 0, clock(time), text)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.tip.hide()

    def hideEvent(self, event):
        super().hideEvent(event)
        try:
            self.tip.hide()
        except RuntimeError:
            pass                # it belongs to the window, which is gone

    # ---- the drawing

    def paintEvent(self, event):
        painter, palette = QPainter(self), self.palette()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        color, high = working(palette), self.THICK / 2
        self._paint_line(painter, palette, color, high)
        self._paint_chapters(painter, palette, color)
        self._paint_head(painter, palette, color)
        self._paint_times(painter, palette)

    def stretches(self):
        """[(left, right)] of what was heard, in pixels. Pieces that overlap or almost touch are one, because the edges of
        each would look like stripes."""
        found = []
        for mark, length in sorted(self.places.items()):
            left = self.x(mark) - 0.5
            right = max(left + 1.2, self.x(mark + length))
            if found and left - found[-1][1] < 1:
                found[-1] = found[-1][0], max(right, found[-1][1])
            else:
                found.append((left, right))
        return found

    def _paint_line(self, painter, palette, color, high):
        line = QRectF(self.EDGE, self.LINE - high, self.width() - 2 * self.EDGE, 2 * high)
        shape = QPainterPath()
        shape.addRoundedRect(line, high, high)
        painter.fillPath(shape, faint(palette, 0.14))
        light = working(palette)
        light.setAlphaF(0.42)
        painter.save()
        painter.setClipPath(shape)
        for one, two in self.sure if self.swept is None else [(0, self.swept * self.duration)]:
            painter.fillRect(QRectF(self.x(one), line.top(), self.x(two) - self.x(one), line.height()), light)
        painter.restore()
        # Taller than the line, so that it is not mistaken for what is still to come.
        painter.setBrush(mix(palette.color(QPalette.Text), palette.color(QPalette.Window), 0.42))
        stretches = self.stretches()
        for left, right in stretches:
            corner = min(2, (right - left) / 4)
            painter.drawRoundedRect(QRectF(left, self.LINE - 7, right - left, 14), corner, corner)
        for x in map(self.x, self.planned):
            if not any(left - 1 < x < right + 1 for left, right in stretches):
                painter.fillRect(QRectF(x - 0.5, self.LINE - 2, 1, 4), faint(palette, 0.55))

    def _paint_chapters(self, painter, palette, color):
        starts = [self.x(start) for start, _ in self.chapters]
        every = sorted([*starts, *(self.x(start) for start, _ in self.waiting)])
        closest = min((two - one for one, two in zip(every, every[1:])), default=99)
        size = min(4, max(1.6, closest / 2 - 0.5))          # the heads of many chapters must not become one line
        grey = mix(palette.color(QPalette.Text), palette.color(QPalette.Window), 0.5)
        for start, _ in self.waiting:
            x = self.x(start)
            painter.fillRect(QRectF(x - 0.5, self.PIN + size, 1, self.LINE + 7 - self.PIN - size), grey)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(grey, 1.2))
            painter.drawEllipse(QPointF(x, self.PIN), size - 0.4, size - 0.4)
            painter.setPen(Qt.NoPen)
        for (start, _), x in zip(self.chapters, starts):
            painter.fillRect(QRectF(x - 1, self.PIN, 2, self.LINE + 7 - self.PIN), color)
            painter.setBrush(color)
            painter.drawEllipse(QPointF(x, self.PIN), size, size)
            if began := self.new.get(start):
                share = min(1, gone(began, RIPPLE))
                ring = working(self.palette())
                ring.setAlphaF(1 - share)
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(ring, 2))
                painter.drawEllipse(QPointF(x, self.PIN), 3 + 9 * share, 3 + 9 * share)
                painter.setPen(Qt.NoPen)

    def _paint_head(self, painter, palette, color):
        if not self.listens:
            return
        middle = QPointF(self.x(self.head.now), self.LINE)
        if self.breath.isActive():
            share = clocks.monotonic() / BREATH % 1
            ring = working(palette)
            ring.setAlphaF(0.4 * (1 - share))
            painter.setBrush(ring)
            painter.drawEllipse(middle, 8 + 9 * share, 8 + 9 * share)
        painter.setBrush(color)
        painter.drawEllipse(middle, 8, 8)
        painter.setBrush(palette.color(QPalette.Base))
        painter.drawEllipse(middle, 3, 3)

    def _paint_times(self, painter, palette):
        """Below the line: that of the place where it listens, and of both ends if there is room for them."""
        if self.duration <= 1:
            return
        painter.setFont(gliding(smaller(self.font())))
        metrics, top = painter.fontMetrics(), self.LINE + 11
        high, right = metrics.height(), self.width() - 2

        def write(left, text, color):
            painter.setPen(color)
            painter.drawText(QRectF(left, top, metrics.horizontalAdvance(text) + 2, high), Qt.AlignLeft | Qt.TextDontClip, text)
        begin, end = right, 0
        if self.listens:
            text = clock(self.head.now)
            wide = metrics.horizontalAdvance(text)
            begin = min(max(2, self.x(self.head.now) - wide / 2), right - wide)
            end = begin + wide
            write(begin, text, palette.color(QPalette.Text))
        weak = palette.color(QPalette.PlaceholderText)
        if 2 + metrics.horizontalAdvance(clock(0)) + 8 < begin:
            write(2, clock(0), weak)
        if (left := right - metrics.horizontalAdvance(clock(self.duration))) > end + 8:
            write(left, clock(self.duration), weak)
