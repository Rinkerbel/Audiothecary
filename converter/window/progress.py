"""A progress bar that can have a section for every part of a book that is encoded by itself."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPalette
from PySide6.QtWidgets import QWidget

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
