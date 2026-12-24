"""A progress bar that can have a section for every part of a book that is encoded by itself."""

import time

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QPainter, QPainterPath, QPalette
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QToolButton, QWidget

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
    """What the app does now, with a bar while it takes long, or what came of it. Without any of that, it takes no room.

    It stays for LEAST seconds, so that short work does not make it flicker.
    """
    LEAST = 1.0

    def __init__(self):
        super().__init__()
        self.line, self.message = OneLine(), QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.bar, self.percent = ProgressBar(10), QLabel()
        self.bar.setFixedWidth(260)
        font = self.percent.font()
        font.setBold(True)
        self.percent.setFont(font)
        self.percent.setFixedWidth(self.percent.fontMetrics().horizontalAdvance("100%") + 8)
        self.percent.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.cancel = QToolButton(text="Cancel", autoRaise=True)
        self.cancel.setFixedHeight(self.line.fontMetrics().height() + 4)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.line, 1)
        layout.addWidget(self.message, 1)
        for widget in (self.bar, self.percent, self.cancel):
            layout.addWidget(widget)
        policy = QSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.said, self.shown, self.later = "", 0, QTimer(self, singleShot=True)
        self.later.timeout.connect(self._show)
        self._show()

    def minimumSizeHint(self):
        """No height, so that a small window does not grow when this appears."""
        return QSize(300, 0)

    def text(self):
        return self.said

    def setText(self, text):
        self.said = text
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
        left = self.shown + self.LEAST - time.monotonic()
        if not self.said and not self.bar.parts and not self.isHidden() and left > 0:
            self.cancel.hide()
            self.later.start(round(left * 1000))
            return
        self.later.stop()
        self._show()

    def _show(self):
        runs = bool(self.bar.parts)
        if self.isHidden() and (self.said or runs):
            self.shown = time.monotonic()
        # What came of it can be long, and then it gets more lines.
        for widget, on in ((self.line, runs), (self.message, not runs)):
            widget.setText(self.said if on else "")
            widget.setVisible(on)
        self.bar.setVisible(runs)
        self.percent.setVisible(runs and bool(self.percent.text()))
        self.setVisible(bool(self.said or runs))
