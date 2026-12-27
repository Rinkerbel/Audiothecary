"""The folders of a file in large letters and on the next line its name, with below each part what it is. A part can be selected."""

import os
import re

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QFontMetricsF, QKeySequence, QPainter, QPalette, QTextLayout, QTextOption
from PySide6.QtWidgets import QApplication, QSizePolicy, QWidget

from converter.window import look

LARGER = 1.25       # than the usual letters
MOST_LINES = 5
APART = 5           # pixels before and after the sign between two folders


class PathView(QWidget):
    """text() has a / between the levels, whatever the system writes there. parts are (start, end, label)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.IBeamCursor)
        self.setAccessibleName("Folders and file name")
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self._text, self.parts, self.fits = "", [], True
        self.anchor = self.cursor_at = 0
        self.longest = ""       # of all texts that will be shown, so that the height stays the same

    def text(self):
        return self._text

    def show_path(self, text, parts=(), fits=True):
        if text != self._text:
            self._text = text
            self.deselect()
        self.parts, self.fits = list(parts), fits
        said = ", ".join(f"{label}: {text[start:end]}" for start, end, label in self.parts)
        self.setAccessibleDescription(f"{text}. {said}" if said else text)
        self.updateGeometry()
        self.update()

    # ---- what is selected

    def setSelection(self, start, length):
        self.anchor, self.cursor_at = start, start + length
        self.update()

    def deselect(self):
        self.setSelection(0, 0)

    def selectionStart(self):
        return min(self.anchor, self.cursor_at)

    def selectedText(self):
        return self._text[self.selectionStart():max(self.anchor, self.cursor_at)]

    def hasSelectedText(self):
        return self.anchor != self.cursor_at

    def _word_at(self, place):
        """The part that was read there. Else all there is between two dashes or folders, if nothing of it was read, so that
        a name of several words is chosen at once. Else the word."""
        for start, end, _ in self.parts:
            if start <= place < end:
                return start, end
        for piece in re.finditer(r"[^/]+?(?=\s+[-\u2013\u2014]\s+|/|$)", self._text):
            start, end = piece.start() + len(piece[0]) - len(piece[0].lstrip(" -\u2013\u2014")), piece.end()
            if start <= place < end and not any(first < end and last > start for first, last, _ in self.parts) \
                    and not re.search(r"[(\[{]", self._text[start:end]):
                return start, end
        start = end = place
        while start and self._text[start - 1].isalnum():
            start -= 1
        while end < len(self._text) and self._text[end].isalnum():
            end += 1
        return start, end

    # ---- where it is

    def _font(self):
        font = QFont(self.font())
        font.setPointSizeF(font.pointSizeF() * LARGER)
        return font

    def _small(self):
        font = QFont(self.font())
        font.setPointSizeF(font.pointSizeF() * 0.88)
        return font

    def _heights(self):
        """(of the letters, of a whole line with its labels)"""
        letters = QFontMetricsF(self._font()).height() + 2
        return letters, letters + 4 + QFontMetricsF(self._small()).height() + 6

    def _laid_out(self, text, width, colors=()):
        """colors are (start, end, color) for all letters."""
        name = text.rfind("/")
        shown = text.replace("/", os.sep)
        layout = QTextLayout(shown if name < 0 else shown[:name] + "\u2028" + shown[name + 1:], self._font())
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        option.setTextDirection(Qt.LeftToRight)
        layout.setTextOption(option)
        apart = {place for sign, letter in enumerate(text) if letter == "/" for place in (sign - 1, sign) if place >= 0}
        # Qt takes only one format for a letter, so each piece has its own.
        borders = sorted({0, len(text), *(place + more for place in apart for more in (0, 1)),
                          *(place for start, end, _ in colors for place in (start, end))})
        pieces = []
        for first, last in zip(borders, borders[1:]):
            piece = QTextLayout.FormatRange()
            piece.start, piece.length = first, last - first
            if first in apart:
                piece.format.setFontLetterSpacingType(QFont.AbsoluteSpacing)
                piece.format.setFontLetterSpacing(APART)
            for start, end, color in colors:
                if start <= first < end:
                    piece.format.setForeground(color)
            pieces.append(piece)
        layout.setFormats(pieces)
        layout.beginLayout()
        high = self._heights()[1]
        while (line := layout.createLine()).isValid():
            line.setLineWidth(max(width, 40))
            line.setPosition(QPointF(0, (layout.lineCount() - 1) * high))
        layout.endLayout()
        return layout

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        lines = min(MOST_LINES, max(self._laid_out(text, width).lineCount() for text in (self.longest, self._text)) or 1)
        return round(lines * self._heights()[1])

    def sizeHint(self):
        size = super().sizeHint()
        size.setHeight(self.heightForWidth(max(self.width(), 200)))
        return size

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.updateGeometry()

    def place_at(self, point):
        """Which letter is there."""
        layout = self._laid_out(self._text, self.width())
        number = min(max(int(point.y() // self._heights()[1]), 0), layout.lineCount() - 1)
        return layout.lineAt(number).xToCursor(point.x()) if layout.lineCount() else 0

    def rects(self, start, end):
        """Of the letters from start to end, one for every line."""
        layout, high, found = self._laid_out(self._text, self.width()), self._heights()[0], []
        name = self._text.rfind("/")
        for number in range(layout.lineCount()):
            line = layout.lineAt(number)
            first, last = max(start, line.textStart()), min(end, line.textStart() + line.textLength())
            if first < last:
                left, right = line.cursorToX(first)[0], line.cursorToX(last)[0]
                if first <= name < last:        # the line ends with that sign, for which Qt has no room
                    right = line.cursorToX(name)[0] + QFontMetricsF(self._font()).horizontalAdvance(os.sep)
                elif "/" in self._text[last - 1:last + 1]:
                    right -= APART
                found.append(QRectF(left, line.y(), right - left, high))
        return found

    # ---- the mouse and the keyboard

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            place = self.place_at(event.position())
            self.setSelection(place, 0)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self.cursor_at = self.place_at(event.position())
            self.update()

    def mouseDoubleClickEvent(self, event):
        # Between two letters, xToCursor takes the nearer one, which can be the one after the word.
        point = event.position()
        place = self.place_at(point)
        if place and any(rect.contains(point) for rect in self.rects(place - 1, place)):
            place -= 1
        start, end = self._word_at(place)
        self.setSelection(start, end - start)

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Copy):
            QApplication.clipboard().setText(self.selectedText().replace("/", os.sep))
            return
        if event.matches(QKeySequence.SelectAll):
            self.setSelection(0, len(self._text))
            return
        keys = {Qt.Key_Left: self.cursor_at - 1, Qt.Key_Right: self.cursor_at + 1, Qt.Key_Home: 0, Qt.Key_End: len(self._text)}
        if event.key() not in keys:
            super().keyPressEvent(event)
            return
        self.cursor_at = min(max(keys[event.key()], 0), len(self._text))
        if not event.modifiers() & Qt.ShiftModifier:
            self.anchor = self.cursor_at
        self.update()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.update()

    # ---- drawing

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        palette, letters = self.palette(), self._heights()[0]
        muted = palette.color(QPalette.PlaceholderText)
        parts = self.parts if self.fits else ()
        colors = [(0, len(self._text), muted), *((start, end, palette.color(QPalette.WindowText)) for start, end, _ in parts)]
        layout, chosen = self._laid_out(self._text, self.width(), colors), []
        if self.hasSelectedText():
            piece = QTextLayout.FormatRange()
            piece.start, piece.length = self.selectionStart(), len(self.selectedText())
            piece.format.setForeground(palette.color(QPalette.Active, QPalette.HighlightedText))
            chosen.append(piece)
            # Qt would also color the space beside the sign between two folders, which is not in the text.
            for rect in self.rects(piece.start, piece.start + piece.length):
                painter.fillRect(rect.translated(0, 1), palette.color(QPalette.Active, QPalette.Highlight))
        layout.draw(painter, QPointF(0, 1), chosen)
        if (name := self._text.rfind("/")) >= 0:        # the line ends there, so Qt does not draw this one
            line = layout.lineForTextPosition(name)
            painter.setFont(self._font())
            inside = self.selectionStart() <= name < self.selectionStart() + len(self.selectedText())
            painter.setPen(palette.color(QPalette.Active, QPalette.HighlightedText) if inside else muted)
            painter.drawText(QPointF(line.cursorToX(name)[0], line.y() + 1 + line.ascent()), os.sep)
        if self.hasFocus():
            before_sign = self._text[self.cursor_at:self.cursor_at + 1] == "/"
            layout.drawCursor(painter, QPointF(-APART if before_sign else 0, 1), self.cursor_at)
        small = QFontMetricsF(self._small())
        painter.setFont(self._small())
        taken = {}      # how far the labels of a line are, so that they never cover each other
        for start, end, label in sorted(self.parts):
            for number, rect in enumerate(self.rects(start, end)):
                painter.fillRect(QRectF(rect.left(), rect.top() + letters + 2, rect.width(), 2), look.accent())
                if number:
                    continue
                wide = small.horizontalAdvance(label) + 2
                left = min(max(rect.center().x() - wide / 2, taken.get(rect.top(), 0)), max(self.width() - wide, 0))
                taken[rect.top()] = left + wide + 5
                painter.setPen(muted)
                painter.drawText(QRectF(left, rect.top() + letters + 5, wide, small.height()), Qt.AlignCenter, label)
