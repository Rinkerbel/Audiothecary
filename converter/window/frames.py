"""Movement that keeps up with the screen, also one that shows more than 60 pictures a second."""

import time

from PySide6.QtCore import Qt, QTimer


class Frames(QTimer):
    """Calls tick as often as the screen of the widget shows another picture, from start() to stop().

    The animations of Qt itself only move 60 times a second.
    """

    def __init__(self, widget, tick):
        super().__init__(widget, timerType=Qt.PreciseTimer, timeout=lambda: self.tick())
        self.widget, self.tick = widget, tick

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

    def to(self, value):
        if abs(value - self.aim) < 1e-6:
            return
        self.aim, self.first, self.began = float(value), self.now, time.monotonic()
        self.frames.start()
