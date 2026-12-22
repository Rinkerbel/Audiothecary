"""One progress bar with a section for every part that is encoded by itself."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter, QPalette
from PySide6.QtWidgets import QProgressBar

PART_GAP, BOOK_GAP = 2, 7
NARROWEST = 5       # sections thinner than this lose their gaps


class SegmentedBar(QProgressBar):
    def __init__(self):
        super().__init__(maximum=1000)
        self.books = []

    def show_books(self, books):
        """books is a list with, for every book, a list of (seconds done, seconds in total)."""
        self.books = [[p for p in parts if p[1] > 0] for parts in books]
        self.books = [parts for parts in self.books if parts]
        total = sum(length for parts in self.books for _, length in parts)
        done = sum(min(part) for parts in self.books for part in parts)
        self.setValue(round(1000 * done / total) if total else 0)
        self.update()

    def sections(self, width):
        """Where every section goes, as (left, width, share that is done)."""
        parts = sum(map(len, self.books))
        total = sum(length for book in self.books for _, length in book)
        if not total:
            return [(0, width, self.value() / self.maximum() if self.value() > 0 else 0)]
        book_gap = BOOK_GAP if width / len(self.books) >= 2 * BOOK_GAP else 0
        part_gap = PART_GAP if width / parts >= NARROWEST + PART_GAP else 0
        gaps = book_gap * (len(self.books) - 1) + part_gap * (parts - len(self.books))
        scale, left, found = (width - gaps) / total, 0, []
        for book in self.books:
            for done, length in book:
                found.append((left, length * scale, min(1, max(0, done / length))))
                left += length * scale + part_gap
            left += book_gap - part_gap
        return found

    def paintEvent(self, event):
        painter, colors = QPainter(self), self.palette()
        empty = colors.color(QPalette.Text)
        empty.setAlpha(38)
        area, filled = QRectF(self.rect()).adjusted(0, 2, 0, -2), []
        for left, width, share in self.sections(area.width()):
            section = QRectF(left, area.top(), width, area.height())
            painter.fillRect(section, empty)
            if share:
                section.setWidth(width * share)
                painter.fillRect(section, colors.color(QPalette.Active, QPalette.Highlight))
                filled.append(section.toAlignedRect())
        # The percentage keeps its contrast where the bar runs underneath it.
        text = f"{max(0, self.value()) * 100 // self.maximum()}%"
        painter.setPen(colors.color(QPalette.Active, QPalette.Text))
        painter.drawText(self.rect(), Qt.AlignCenter, text)
        painter.setPen(colors.color(QPalette.Active, QPalette.HighlightedText))
        for section in filled:
            painter.setClipRect(section)
            painter.drawText(self.rect(), Qt.AlignCenter, text)
