"""What the reader says around this place, like the lyrics of a song. Selected words can become the name of the chapter."""

from bisect import bisect_right
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPoint, QRectF, QSizeF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetricsF, QMouseEvent, QPainter, QPalette, QPen, QPyTextObject, QTextBlockFormat, QTextCharFormat,
    QTextCursor, QTextFormat,
)
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QTextEdit

from converter.audio.transcript import Run
from converter.window.look import accent, faint, is_dark, mix, tone, working

ENDS = " \t\n.,;:!?…\"“”„«»-–—"     # left out around selected words
BEFORE, MORE, HERE, LABEL = "before", "more", "here", "label"
TEXTS = {BEFORE: "+ {} s before", MORE: "+ {} s more", HERE: "+ transcribe {} s from here"}
TIPS = {BEFORE: "Transcribes the {} seconds before this", MORE: "Transcribes the {} seconds after this",
        HERE: "Transcribes {} seconds from where the player is"}
BUSY = "Transcribing…"
LONGEST = 28            # letters of a name that are shown
GRIP = 5                # pixels beside the end of a selection where it can be dragged


@dataclass(frozen=True)
class Pill:
    """A small button in the text. at is the place in the book that it is about, and seconds how much
    it transcribes."""
    kind: str
    at: float
    start: float
    seconds: int = 0


def short(name):
    return name if len(name) <= LONGEST else name[:LONGEST - 1].rstrip() + "…"


class _Pills(QPyTextObject):
    """Draws the buttons and the name of the chapter between the words. Each is one letter for the text."""

    KIND, TEXT, NUMBER = QTextFormat.UserObject + 1, QTextFormat.UserProperty + 1, QTextFormat.UserProperty + 2

    def __init__(self, bar):
        super().__init__(bar)
        self.bar = bar

    def font(self):
        font = QFont(self.bar.font())
        if font.pointSizeF() > 0:
            font.setPointSizeF(font.pointSizeF() - 1)
        return font

    def intrinsicSize(self, document, place, form):
        metrics = QFontMetricsF(self.font())
        return QSizeF(metrics.horizontalAdvance(form.property(self.TEXT)) + 18, metrics.height() + 4)

    def drawObject(self, painter, rect, document, place, form):
        bar, palette = self.bar, self.bar.palette()
        pill = bar.pills[form.property(self.NUMBER)][1]
        room, text = QRectF(rect).adjusted(1, 1, -1, -1), form.property(self.TEXT)
        # The bottom of the button is on the line of the letters. Its own letters have to be there.
        room.translate(0, QFontMetricsF(self.font()).descent() + 2)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setFont(self.font())
        if pill.kind == LABEL:
            painter.setPen(Qt.NoPen)
            painter.setBrush(tone(palette, "odd"))
            painter.drawRoundedRect(room, 4, 4)
            painter.setPen(Qt.black if is_dark(palette) else Qt.white)
        else:
            busy, over = bar.is_busy(pill), bar.over == pill
            painter.setBrush(faint(palette, 0.1) if over else Qt.NoBrush)
            pen = QPen(working(palette) if busy else faint(palette, 0.6 if over else 0.4), 1.6 if busy else 1)
            if busy:
                pen.setDashPattern([3, 2.5])
                pen.setDashOffset(-bar.turn)
            painter.setPen(pen)
            painter.drawRoundedRect(room, room.height() / 2, room.height() / 2)
            painter.setPen(faint(palette, 0.35 if bar.busy and not busy else 0.78))
        painter.drawText(room, Qt.AlignCenter, text)
        painter.restore()


class _Choice(QAbstractButton):
    """One of the buttons for the selected words."""

    def __init__(self, main, action):
        super().__init__()
        self.main = main
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(lambda: action())

    def sizeHint(self):
        size = self.fontMetrics().size(Qt.TextShowMnemonic, self.text())
        return size.grownBy(self.contentsMargins()) + type(size)(22, 10)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event):
        painter, palette = QPainter(self), self.palette()
        painter.setRenderHint(QPainter.Antialiasing)
        room, strong = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), self.underMouse() or self.hasFocus()
        if self.main:
            color = accent().lighter(112) if strong else accent()
            painter.setPen(Qt.NoPen)
            painter.setBrush(color.darker(115) if self.isDown() else color)
        else:
            painter.setPen(QPen(faint(palette, 0.6 if strong else 0.35), 1))
            painter.setBrush(mix(palette.color(QPalette.Text), palette.color(QPalette.Base), 0.12 if strong else 0.03))
        painter.drawRoundedRect(room, 5, 5)
        painter.setPen(Qt.white if self.main else palette.color(QPalette.Text))
        painter.drawText(self.rect(), Qt.AlignCenter | Qt.TextShowMnemonic, self.text())


class Bubble(QFrame):
    """The two buttons that float below the selected words."""

    def __init__(self, parent, use, add):
        super().__init__(parent)
        self.use, self.add = _Choice(True, use), _Choice(False, add)
        self.use.setText("Use as name")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(5)
        for button in (self.use, self.add):
            button.setFont(self.font())
            layout.addWidget(button)
        self.setCursor(Qt.ArrowCursor)
        self.hide()

    def paintEvent(self, event):
        painter, palette = QPainter(self), self.palette()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(faint(palette, 0.3), 1))
        painter.setBrush(palette.color(QPalette.Base))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)


class TranscriptBar(QTextEdit):
    """sought: a word was clicked. named: the selected words, and whether they are added to the name that there is.
    wanted: the kind of a small button in the text, and the place that it is about."""

    sought = Signal(float)
    named = Signal(str, bool)
    wanted = Signal(str, float)
    LINES = 4       # the two buttons fit below or above the words then
    SPREAD = 1.4    # of the lines, so that there is room for the small buttons

    def __init__(self):
        super().__init__(readOnly=True)
        self.words, self.times = [], []     # (first place in the text, the one after it), and when each word is said
        self.pills = []                     # (place in the text, Pill)
        self.now, self.name, self.content, self.pressed = -1, None, None, None
        self.busy, self.over, self.turn, self.gripped = None, None, 0, False
        self.start, self.moved = None, False    # of the chapter, and whether it was scrolled since that was shown
        self.setAccessibleName("What the reader says")
        self.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        font = QFont(self.font())
        if font.pointSizeF() > 0:
            font.setPointSizeF(font.pointSizeF() + 1)
        self.setFont(font)
        self.document().setDocumentMargin(6)
        self.drawer = _Pills(self)
        self.document().documentLayout().registerHandler(_Pills.KIND, self.drawer)
        self.line = round(self.fontMetrics().lineSpacing() * self.SPREAD)
        self.setFixedHeight(self.line * self.LINES + 12 + 2 * self.frameWidth())
        self.viewport().setMouseTracking(True)
        self.spinner = QTimer(self, interval=50, timeout=self._spin)
        self.bubble = Bubble(self.viewport(), lambda: self._take(False), lambda: self._take(True))
        self.selectionChanged.connect(self._selected)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)
        self._soften()

    def _soften(self):
        """Selected words keep their colour. What is behind them is drawn here, see paintEvent."""
        text, tint = self.palette().color(QPalette.Text), QColor(Qt.transparent)
        palette = self.palette()
        if palette.color(QPalette.Highlight) != tint or palette.color(QPalette.HighlightedText) != text:
            changed = QPalette()
            changed.setColor(QPalette.Highlight, tint)
            changed.setColor(QPalette.HighlightedText, text)
            self.setPalette(changed)

    # ---- the text

    def show_parts(self, parts, start, label):
        """parts are Runs and Pills in order. label is written where the chapter starts."""
        content = [part if isinstance(part, Pill) else (part.start, list(part.words)) for part in parts], start, label
        if self.busy:           # its button stays, wherever the player goes
            if content[1:] == (self.content or content)[1:]:
                return
        if content == self.content or self._only_moved(content):
            return
        self.content = content
        self._write(parts, start, label)

    def _only_moved(self, content):
        """Whether only the button for where the player is has another place. It needs no new text for that."""
        old = self.content
        if not old or old[1:] != content[1:] or len(old[0]) != len(content[0]):
            return False
        moved = [(one, two) for one, two in zip(old[0], content[0]) if one != two]
        if not all(isinstance(one, Pill) and isinstance(two, Pill) and one.kind == two.kind == HERE
                   and one.seconds == two.seconds for one, two in moved):
            return False
        new = dict(moved)
        self.pills = [(place, new.get(pill, pill)) for place, pill in self.pills]
        self.over = new.get(self.over, self.over)
        self.content = content
        return True

    def _write(self, parts, start, label):
        # The label stays where it is, if this is the same chapter with more words or another name.
        high = self._label_top() if start == self.start and self.pills else None
        self.start = start
        self.blockSignals(True)
        self.clear()
        self.words, self.times, self.pills, self.now, self.over = [], [], [], -1, None
        self.setExtraSelections([])
        cursor, plain, before = QTextCursor(self.document()), QTextCharFormat(), QTextCharFormat()
        lines = QTextBlockFormat()
        lines.setLineHeight(self.line, QTextBlockFormat.FixedHeight.value)
        cursor.setBlockFormat(lines)
        before.setForeground(faint(self.palette(), 0.62))
        mark = Pill(LABEL, start, start) if label else None

        def label_here():
            nonlocal mark
            self._insert(cursor, mark, short(label), plain)
            mark = None
        for part in parts:
            if mark and part.start >= start and (isinstance(part, Run) or part.kind != BEFORE):
                label_here()
            if isinstance(part, Pill):
                self._insert(cursor, part, TEXTS[part.kind].format(part.seconds), plain)
                continue
            for time, word in part.words:
                if mark and time >= start - 0.3:
                    label_here()
                first = cursor.position()
                cursor.insertText(word, before if mark else plain)
                self.words.append((first, cursor.position()))
                self.times.append(time)
                cursor.insertText(" ", plain)
        if mark:
            label_here()
        self.blockSignals(False)
        bar = self.verticalScrollBar()
        self.moved = high is not None and self.moved
        if self.moved:
            bar.setValue(bar.value() + self._label_top() - high)
        else:
            self._to_label()
        self._selected()

    def _label_top(self):
        cursor = QTextCursor(self.document())
        cursor.setPosition(next((place for place, pill in self.pills if pill.kind == LABEL), 0))
        return self.cursorRect(cursor).center().y()

    def _to_label(self):
        """Begins with the line of the label, which is the start of the chapter."""
        bar = self.verticalScrollBar()
        bar.setValue(bar.value() + self._label_top() - self.line // 2 - 6)
        self.moved = False

    def _insert(self, cursor, pill, text, plain):
        form = QTextCharFormat()
        form.setObjectType(_Pills.KIND)
        form.setProperty(_Pills.TEXT, text)
        form.setProperty(_Pills.NUMBER, len(self.pills))
        self.pills.append((cursor.position(), pill))
        cursor.insertText("\N{OBJECT REPLACEMENT CHARACTER}", form)
        cursor.insertText(" ", plain)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.PaletteChange and hasattr(self, "bubble"):
            self._soften()
            if self.content:        # the colours are in the text
                parts, start, label = self.content
                self._write([part if isinstance(part, Pill) else Run(part[0], part[0], part[1]) for part in parts],
                            start, label)
                self._write_busy()

    # ---- the small buttons

    def is_busy(self, pill):
        return self.busy == (pill.kind, pill.at)

    def show_busy(self, busy):
        """(kind, at) of the button whose work goes on, or None."""
        self.busy = busy
        if busy:
            self.spinner.start()
        else:
            self.spinner.stop()
            self.content = None         # the text of the button is another one again
        self._write_busy()

    def _write_busy(self):
        for number, (place, pill) in enumerate(self.pills):
            if self.busy and self.is_busy(pill):
                form = QTextCharFormat()
                form.setProperty(_Pills.TEXT, BUSY)
                cursor = QTextCursor(self.document())
                cursor.setPosition(place)
                cursor.setPosition(place + 1, QTextCursor.KeepAnchor)
                cursor.mergeCharFormat(form)
                self._scroll_to(number)
        self.viewport().update()

    def _spin(self):
        self.turn = (self.turn + 0.45) % 5.5        # the length of one dash and the gap after it
        self.viewport().update()

    def pill_room(self, number):
        """Where one of them is, in the window of the text."""
        place, pill = self.pills[number]
        cursor = QTextCursor(self.document())
        cursor.setPosition(place)
        form = QTextCursor(cursor)
        form.movePosition(QTextCursor.Right)
        size, line = self.drawer.intrinsicSize(None, 0, form.charFormat()), self.cursorRect(cursor)
        return QRectF(line.left(), line.top(), size.width(), line.height())

    def pill_at(self, point):
        return next((pill for number, (_, pill) in enumerate(self.pills)
                     if pill.kind != LABEL and self.pill_room(number).contains(point)), None)

    # ---- the word that is said now

    def show_place(self, place, follow):
        """Marks the word that is said now. follow scrolls to it."""
        now = bisect_right(self.times, place) - 1
        if now >= 0 and place - self.times[now] > 1.5:      # nothing is known of this place, or it is a pause
            now = -1
        if now == self.now:
            return
        self.now = now
        marks = []
        if now >= 0:
            mark = QTextEdit.ExtraSelection()
            mark.cursor = self._cursor(now, now)
            mark.format.setForeground(QColor(Qt.white))
            marks.append(mark)
            if follow and not self.textCursor().hasSelection():
                place, bar = self.cursorRect(mark.cursor), self.verticalScrollBar()
                if place.top() < 0 or place.bottom() > self.viewport().height():
                    bar.setValue(bar.value() + place.center().y() - self.line // 2 - 6)
        self.setExtraSelections(marks)

    def _scroll_to(self, number):
        """Shows all of a small button. It can be on another line now, because its text is longer."""
        room, bar = self.pill_room(number), self.verticalScrollBar()
        bar.setValue(round(bar.value() + min(0, room.top() - 6) + max(0, room.bottom() + 6 - self.viewport().height())))

    def _cursor(self, first, last):
        cursor = QTextCursor(self.document())
        cursor.setPosition(self.words[first][0])
        cursor.setPosition(self.words[last][1], QTextCursor.KeepAnchor)
        return cursor

    # ---- the mouse

    def word_at(self, position):
        """The number of the word at a place in the text, or -1."""
        row = bisect_right(self.words, (position, float("inf"))) - 1
        return row if row >= 0 and position <= self.words[row][1] else -1

    def _rooms(self, first, after, more=0):
        """What is behind a part of the text, one rectangle for each line, with the letters in the middle. more is how
        much higher and lower it gets."""
        layout = self.document().firstBlock().layout()
        metrics, corner = QFontMetricsF(self.font()), layout.position()
        half, found = metrics.height() / 2 + 1.5 + more, []
        for number in range(layout.lineCount()):
            line = layout.lineAt(number)
            begin, end = max(first, line.textStart()), min(after, line.textStart() + line.textLength())
            if begin < end:
                left, right = (corner.x() + line.cursorToX(place)[0] for place in (begin, end))
                middle = corner.y() + line.y() + line.ascent() - metrics.capHeight() / 2
                found.append(QRectF(left - self.horizontalScrollBar().value(),
                                    middle - half - self.verticalScrollBar().value(), right - left, 2 * half))
        return found

    def _ends(self):
        """The thin lines at both ends of the selection, or None."""
        chosen = self.textCursor()
        rooms = self._rooms(chosen.selectionStart(), chosen.selectionEnd(), 3) if chosen.hasSelection() else None
        if not rooms:
            return None
        return [QRectF(x - 1, room.top(), 2, room.height()) for x, room in
                ((rooms[0].left() - 1, rooms[0]), (rooms[-1].right() + 1, rooms[-1]))]

    def _grip(self, point):
        """0 or 1 for the end of the selection that is under the mouse, or None."""
        for number, end in enumerate(self._ends() or ()):
            if abs(point.x() - end.center().x()) <= GRIP and end.top() - 2 <= point.y() <= end.bottom() + 2:
                return number
        return None

    def mousePressEvent(self, event):
        point = event.position().toPoint()
        self.pressed = point
        if event.button() == Qt.LeftButton:
            if self.pill_at(point):
                return
            if (grip := self._grip(point)) is not None:
                chosen, other = self.textCursor(), QTextCursor(self.document())
                ends = chosen.selectionStart(), chosen.selectionEnd()
                other.setPosition(ends[1 - grip])
                other.setPosition(ends[grip], QTextCursor.KeepAnchor)
                self.setTextCursor(other)
                # With Shift, the other end stays where it is.
                event = QMouseEvent(event.type(), event.position(), event.globalPosition(), event.button(), event.buttons(),
                                    event.modifiers() | Qt.ShiftModifier)
                self.gripped = True
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        point = event.position().toPoint()
        if event.buttons() & Qt.LeftButton:
            if self.pressed is None or not self.pill_at(self.pressed):
                super().mouseMoveEvent(event)
            return
        over = self.pill_at(point)
        if over != self.over:
            self.over = over
            tip = "Click to stop" if over and self.is_busy(over) else TIPS[over.kind].format(over.seconds) if over and not self.busy else ""
            self.viewport().setToolTip(f"<p>{tip}</p>" if tip else "")
            self.viewport().update()
        self.viewport().setCursor(Qt.PointingHandCursor if over else Qt.SizeHorCursor if self._grip(point) is not None
                                  else Qt.IBeamCursor)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.over = None
        self.viewport().update()

    def mouseReleaseEvent(self, event):
        point, pressed, gripped = event.position().toPoint(), self.pressed, self.gripped
        self.pressed, self.gripped = None, False
        if event.button() == Qt.LeftButton and pressed is not None and (pill := self.pill_at(pressed)):
            if self.pill_at(point) == pill and (not self.busy or self.is_busy(pill)):
                self.wanted.emit(pill.kind, pill.at)
            return
        super().mouseReleaseEvent(event)
        if event.button() != Qt.LeftButton:
            return
        if self.textCursor().hasSelection():
            self._whole_words()
        elif not gripped and pressed is not None and (point - pressed).manhattanLength() < GRIP:
            word = self.word_at(self.cursorForPosition(pressed).position())
            if word >= 0:
                self.sought.emit(self.times[word])

    def _chosen(self):
        """The numbers of the first and the last word that are selected, or None."""
        cursor = self.textCursor()
        rows = [row for row, (first, after) in enumerate(self.words)
                if first < cursor.selectionEnd() and after > cursor.selectionStart()]
        return (rows[0], rows[-1]) if cursor.hasSelection() and rows else None

    def _whole_words(self):
        if chosen := self._chosen():
            self.setTextCursor(self._cursor(*chosen))

    def paintEvent(self, event):
        # Qt's own background goes from line to line, and the letters are not in the middle of that.
        painter, chosen = QPainter(self.viewport()), self.textCursor()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        if self.now >= 0:
            painter.setBrush(accent())
            for room in self._rooms(*self.words[self.now]):
                painter.drawRoundedRect(room.adjusted(-2, 0, 2, 0), 3, 3)
        if ends := self._ends():            # with a thin line at both ends, where the selection can be dragged
            painter.setBrush(mix(accent(), self.palette().color(QPalette.Base), 0.38))
            for room in self._rooms(chosen.selectionStart(), chosen.selectionEnd()):
                painter.drawRect(room.adjusted(-1, 0, 1, 0))
            painter.setBrush(working(self.palette()))
            for end in ends:
                painter.drawRoundedRect(end, 1, 1)
        painter.end()
        super().paintEvent(event)

    # ---- names

    def show_name(self, name):
        """The name of the chapter that can get the selected words, or None if there is none."""
        if name != self.name:
            self.name = name
            self._selected()

    def chosen_text(self):
        chosen = self._chosen()
        if not chosen:
            return ""
        text = self.document().toPlainText()
        return " ".join(text[first:after] for first, after in self.words[chosen[0]:chosen[1] + 1]).strip(ENDS)

    def _selected(self):
        useful = self.name is not None and bool(self.chosen_text())
        if useful:
            self.bubble.add.setText(f"Add to “{short(self.name).replace('&', '&&')}”")
            self.bubble.add.setVisible(bool(self.name))
            self.bubble.adjustSize()
        self.bubble.setVisible(useful)
        self._place_bubble()
        self.viewport().update()

    def _scrolled(self):
        self.moved = True
        self._place_bubble()

    def _place_bubble(self):
        if self.bubble.isHidden() or not (ends := self._ends()):
            return
        (top, bottom), room = ends, self.viewport().size()
        y = round(bottom.bottom()) + 3
        if y + self.bubble.height() > room.height():        # above it, or as low as possible
            above = round(top.top()) - self.bubble.height() - 3
            y = above if above >= 0 else room.height() - self.bubble.height()
        x = round(top.left()) if top.top() == bottom.top() else 6
        self.bubble.move(QPoint(max(0, min(x, room.width() - self.bubble.width())), y))

    def resizeEvent(self, event):
        moved = self.moved
        super().resizeEvent(event)
        if not moved:
            self._to_label()
        self._place_bubble()

    def _take(self, adding):
        text = self.chosen_text()
        cursor = self.textCursor()
        cursor.clearSelection()
        self.setTextCursor(cursor)
        if text:
            self.named.emit(text, adding)
