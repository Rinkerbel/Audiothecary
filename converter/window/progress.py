"""A progress bar that can have a section for every part of a book that is encoded by itself."""

import math
import time
from collections import deque
from statistics import median

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer
from PySide6.QtGui import QPainter, QPainterPath, QPalette
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QWidget

from converter.audio import durations
from converter.window.widgets import OneLine

GAP = 2
NARROWEST = 5       # sections thinner than this lose their gaps


def sections(parts, width):
    """Where every part goes, as (left, width, share that is done)."""
    if not parts:
        return [(0, width, 0)]
    gap = GAP if width / len(parts) >= NARROWEST + GAP else 0
    scale = (width - gap * (len(parts) - 1)) / sum(length for _, length in parts)
    left, found = 0, []
    for done, length in parts:
        found.append((left, length * scale, min(1, max(0, done / length))))
        left += length * scale + gap
    return found


def time_left(spent, share, shown=False):
    """What is left of this step as a text, going by what it took so far. Empty if it is too early to say, or almost done.

    shown says whether there is a time already. If not, a step that ends soon does not get one any more.
    """
    if spent < 3 or not 0.05 <= share < 1:
        return ""
    left = spent * (1 - share) / share
    return "" if left < (5 if shown else 15) else f"About {durations.length(5 * round(left / 5), 60)} left."


class Countdown:
    """Seconds that are left, which go down with the clock. A new guess does not count at once: a single one that is far off
    is hardly seen, and when more of them agree, the time goes there, slowly at first and at the end. If the work
    itself changed, it goes there right away."""

    LOOKS = 5                   # as many of the last guesses count, and the one in the middle is where it goes
    QUICK, SLOW = 8, 30         # seconds in which it goes most of the way (63%)
    PART = 0.05                 # of what is left, which is how long that takes between these two
    RIGHT_AWAY = 0.6            # the same seconds if the work changed
    MOST_OF_IT = 2.146          # how often the time of the spring below fits in that

    def __init__(self):
        self.ends = deque(maxlen=self.LOOKS)        # when it would be done, for each guess
        self.goal = self.away = self.since = 0      # where it goes, how far it was from there, and when
        self.speed, self.pace = 0, self.QUICK       # how quick it moved then, which goes on when the goal changes
        self.turns = 0

    def tell(self, guess, now, turns=0):
        """turns is another number as soon as the work itself changed. The guesses from before are worth nothing then."""
        away, self.speed = self._moved(now)
        if self.pace == self.RIGHT_AWAY:
            self.speed = 0          # it is there, and would go too far if it slowed down like the others
        shown = max(now, self.goal + away) if self.ends else now + guess        # nobody sees less than nothing
        changed, self.turns = turns != self.turns, turns
        if changed:
            self.ends.clear()
        self.ends.append(now + guess)
        goal = median(self.ends)
        self.away, self.goal, self.since = shown - goal, goal, now
        self.pace = self.RIGHT_AWAY if changed else min(self.SLOW, max(self.QUICK, self.PART * (goal - now)))

    def _moved(self, now):
        """(how far it is from the goal, how quick that changes), like a spring that does not swing. With a fixed curve instead,
        it would start again from standing still with every guess."""
        stiff, passed = self.MOST_OF_IT / self.pace, now - self.since
        pull, fades = self.speed + stiff * self.away, math.exp(-stiff * passed)
        return (self.away + pull * passed) * fades, (self.speed - stiff * pull * passed) * fades

    def left(self, now):
        return max(0, self.goal + self._moved(now)[0] - now) if self.ends else None


def counted(seconds):
    """What is left as a text for a Countdown, with every second. The word in front says that it is a guess, because seconds that
    go by look exact."""
    return "Almost done" if seconds < 1 else f"About {durations.length(seconds, math.inf)}"


class ProgressBar(QWidget):
    def __init__(self, height=22):
        super().__init__()
        self.setMinimumWidth(80)
        self.setFixedHeight(height)
        self.show_parts([])

    def show_parts(self, parts, text=""):
        """parts is a list of (seconds done, seconds in total), and text is written on the bar."""
        self.parts, self.text = [part for part in parts if part[1] > 0], text
        self.update()

    def share(self):
        total = sum(length for _, length in self.parts)
        return sum(min(part) for part in self.parts) / total if total else 0

    def sections(self, width):
        return sections(self.parts, width)

    def paintEvent(self, event):
        painter, colors = QPainter(self), self.palette()
        empty = colors.color(QPalette.Text)
        empty.setAlpha(38)
        area, filled = QRectF(self.rect()).adjusted(0, 2, 0, -2), []
        shape = QPainterPath()
        shape.addRoundedRect(area, 6, 6)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setClipPath(shape)
        for left, width, share in self.sections(area.width()):
            section = QRectF(left, area.top(), width, area.height())
            painter.fillRect(section, empty)
            if share:
                section.setWidth(width * share)
                painter.fillRect(section, colors.color(QPalette.Active, QPalette.Highlight))
                filled.append(section.toAlignedRect())
        painter.setClipping(False)
        # The text keeps its contrast where the bar runs underneath it.
        place = self.rect().adjusted(8, 0, -8, 0)
        text = painter.fontMetrics().elidedText(self.text, Qt.ElideRight, place.width())
        painter.setPen(colors.color(QPalette.Active, QPalette.Text))
        painter.drawText(place, Qt.AlignCenter, text)
        painter.setPen(colors.color(QPalette.Active, QPalette.HighlightedText))
        for section in filled:
            painter.setClipRect(section)
            painter.drawText(place, Qt.AlignCenter, text)


class BottomLine(QWidget):
    """What the app does now, with a bar while it takes long, or what came of it.

    It is always one line high, also without a text, so that nothing in the window moves for it. What was shown stays for LEAST
    seconds, so that short work does not make it flicker.
    """
    LEAST = 1.0

    def __init__(self):
        super().__init__()
        self.line, self.bar, self.percent = OneLine(), ProgressBar(10), QLabel()
        self.bar.setFixedWidth(260)
        self.cancel = QToolButton(text="Cancel", autoRaise=True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        # The text comes last, so that nothing moves when it changes, and it is beside its bar in the widest window.
        for widget in (self.bar, self.cancel, self.percent):
            layout.addWidget(widget)
        layout.addWidget(self.line, 1)
        self.said, self.tip, self.shown, self.later = "", "", None, QTimer(self, singleShot=True)
        self.later.timeout.connect(self._show)
        self._measure()
        self._show()

    def _measure(self):
        font = self.font()
        font.setBold(True)
        self.percent.setFont(font)
        self.percent.setFixedWidth(self.percent.fontMetrics().horizontalAdvance("100%") + 2)
        height = self.fontMetrics().height()
        self.cancel.setFixedHeight(height)
        self.setFixedHeight(height)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.FontChange and hasattr(self, "later"):
            self._measure()

    def text(self):
        return self.said

    def setText(self, text, tip=""):
        """tip is a longer text for the tooltip."""
        self.said, self.tip = text, tip
        self._changed()

    def show_parts(self, parts, percent=True):
        """See ProgressBar. None of them means that nothing runs any more."""
        parts = [part for part in parts if part[1] > 0]
        if parts or self.said:
            self.bar.show_parts(parts)
            self.percent.setText(f"{self.bar.share():.0%}" if parts and percent else "")
        else:
            self.bar.parts = []         # but it is still seen for a moment
        self._changed()

    def _changed(self):
        if not self.said and not self.bar.parts and self.shown and (left := self.shown + self.LEAST - time.monotonic()) > 0:
            self.cancel.hide()
            self.later.start(round(left * 1000))
            return
        self.later.stop()
        self._show()

    def _show(self):
        runs = bool(self.bar.parts)
        self.shown = (self.shown or time.monotonic()) if self.said or runs else None
        self.line.tip = self.tip
        self.line.setText(self.said)
        self.bar.setVisible(runs)
        self.percent.setVisible(runs and bool(self.percent.text()))
