"""Movement that keeps up with the screen, also one that shows more than 60 pictures a second."""

import ctypes
import math
import sys
import time

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QApplication


def is_calm():
    """Whether the user asked the system for no animations."""
    if sys.platform == "win32":
        wanted = ctypes.c_int(1)
        ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(wanted), 0)      # SPI_GETCLIENTAREAANIMATION
        return not wanted.value
    style = QApplication.styleHints()       # has to stay as long as its hints are used
    hints = style.accessibility()
    return "reduce" in str(getattr(hints, "motionPreference", str)()).lower()


class Frames(QTimer):
    """Calls tick as often as the screen of the widget shows another picture, from start() to stop().

    The animations of Qt itself only move 60 times a second.
    """
    moved = 0.0         # when anything moved last, for garbage.py

    def __init__(self, widget, tick):
        super().__init__(widget, timerType=Qt.PreciseTimer, timeout=lambda: self._next())
        self.widget, self.tick = widget, tick

    def _next(self):
        Frames.moved = time.monotonic()
        self.tick()

    def start(self):
        if not self.isActive():
            rate = self.widget.screen().refreshRate()
            self.setInterval(max(4, int(1000 / max(30, rate))))     # rather a picture too much than one too few
            super().start()


class Glide:
    """A number that moves to another one instead of jumping there. changed is called for every step."""

    def __init__(self, widget, changed, time):
        self.now, self.aim, self.changed, self.length = 0.0, 0.0, changed, time / 1000
        self.first, self.began = 0.0, 0.0
        self.frames = Frames(widget, self._step)

    @property
    def moving(self):
        return self.frames.isActive()

    def stop(self):
        self.frames.stop()

    def _step(self):
        share = min(1, (time.monotonic() - self.began) / self.length)
        self.now = self.aim + (self.first - self.aim) * (1 - share) ** 3        # slower towards the end
        if share == 1:
            self.stop()
        self.changed()

    def jump(self, value):
        self.stop()
        self.now = self.aim = float(value)

    def shift(self, by):
        """Where it goes to moves too, and it moves along."""
        self.aim += by
        self.first += by

    def to(self, value):
        if abs(value - self.aim) < 1e-6:
            return
        self.aim, self.first, self.began = float(value), self.now, time.monotonic()
        self.frames.start()


class Turning(QObject):
    """The icons of books that are worked on, which turn. All of them share one timer.

    A view tells with seen() where it painted one. After that, only those small places are painted again, without the rows that
    they are in, so it takes hardly any time. The timer stops when there are none, or when nobody can see them.
    """
    ROUND = 1.0         # seconds for one turn

    def __init__(self, widget, draw):
        """draw(painter, rect, color, degrees)"""
        super().__init__(widget)
        self.draw, self.places, self.watched = draw, {}, set()
        self.frames = Frames(widget, self._tick)

    def seen(self, view, rect, color, ground):
        """view is a viewport, and ground is the colour behind the icon."""
        if is_calm():
            return
        self.places.setdefault(view, {})[rect.getRect()] = rect, QColor(color), QColor(ground)
        for widget in {view, view.window()} - self.watched:
            widget.installEventFilter(self)
            self.watched.add(widget)
        self.frames.start()

    @classmethod
    def angle(cls):
        return time.monotonic() / cls.ROUND % 1 * 360

    @staticmethod
    def _region(places):
        region = QRegion()
        for rect, _, _ in places.values():
            region += rect.toAlignedRect()
        return region

    def _tick(self):
        shown = [view for view, places in self.places.items()
                 if places and view.isVisible() and not view.window().isMinimized()]
        for view in shown:
            view.update(self._region(self.places[view]))
        if not shown:
            self.frames.stop()

    def eventFilter(self, _, event):
        if event.type() in (QEvent.Show, QEvent.WindowStateChange) and any(self.places.values()):
            self.frames.start()
        return False

    def paint(self, view, event):
        """For the start of paintEvent. Whether there was nothing else to paint."""
        places = self.places.get(view)
        if not places:
            return False
        if event.region().subtracted(self._region(places)).isEmpty():
            painter, pictures, sharp = QPainter(view), {}, view.devicePixelRatioF()
            for rect, color, ground in places.values():         # mostly all the same
                whole = rect.toAlignedRect()
                if sharp != int(sharp):     # a picture would not be on whole pixels, so it would shake
                    painter.fillRect(whole.adjusted(-1, -1, 1, 1), ground)
                    self.draw(painter, rect, color, self.angle())
                    continue
                inside = rect.translated(-whole.left(), -whole.top())
                look = inside.getRect(), color.rgba(), ground.rgba()
                if look not in pictures:
                    pictures[look] = self._picture(whole.size(), inside, color, ground, sharp)
                painter.drawPixmap(whole.topLeft(), pictures[look])
            return True
        # Those that are still there are painted again now, and say so.
        self.places[view] = {key: place for key, place in places.items()
                             if not event.region().intersects(place[0].toAlignedRect())}
        return False

    def _picture(self, size, rect, color, ground, sharp):
        picture = QPixmap(math.ceil(size.width() * sharp), math.ceil(size.height() * sharp))
        picture.setDevicePixelRatio(sharp)
        picture.fill(ground)
        painter = QPainter(picture)
        self.draw(painter, rect, color, self.angle())
        painter.end()
        return picture

    def scrolled(self, view):
        """The icons are in other places now."""
        if self.places.get(view):
            self.places[view] = {}
            view.update()
