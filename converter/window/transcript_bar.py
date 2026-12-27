"""What the reader says around this place, like the lyrics of a song. Selected words can become the name of a chapter."""

import time as clocks
from bisect import bisect_right
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetricsF, QPainter, QPalette, QPen
from PySide6.QtWidgets import QAbstractButton, QAbstractScrollArea, QApplication, QFrame, QHBoxLayout

from converter.audio.transcript import ends_sentence
from converter.window.chapter_player import BACK, CALM, PATIENCE, QUICK, Choice, smaller
from converter.window.frames import Frames, Glide
from converter.window.look import accent, faint, is_dark, mix, tone, working
from converter.window.widgets import wrap

ENDS = " \t\n.,;:!?…\"“”„«»-–—"     # left out around selected words
BEFORE, MORE, HERE = "before", "more", "here"
TEXTS = {BEFORE: "+ {}s before", MORE: "+ {}s more", HERE: "+ {}s from here"}
BUSY = "Transcribing…"
LONGEST = 28            # letters of a name that are shown on a button
GRIP = 5                # pixels beside the end of a selection where it can be dragged
# Seconds before its start at which a word is marked: about half the time until the next look at the clock, so that
# the mark comes as often a little early as a little late.
LEAD = 0.01


@dataclass(frozen=True)
class Word:
    time: float
    text: str
    main: bool = True       # whether it belongs to the chapter that is selected


@dataclass(frozen=True)
class Tag:
    """The start of a chapter."""
    row: int
    time: float
    text: str
    main: bool = True


@dataclass(frozen=True)
class Pill:
    """A small button. at is the place in the book that it is about, and seconds how much it transcribes."""
    kind: str
    at: float
    seconds: int = 0

    @property
    def time(self):
        return self.at


@dataclass(frozen=True)
class Gap:
    """A line of its own that says how much is left out."""
    time: float
    text: str


def short(name):
    return name if len(name) <= LONGEST else name[:LONGEST - 1].rstrip() + "…"


def _tight(text):
    """Whether this is written without spaces, as in Japanese and Chinese."""
    return bool(text) and ("\u3040" <= text[0] <= "\u30ff" or "\u3400" <= text[0] <= "\u9fff" or
                           "\u3000" <= text[0] <= "\u303f" or "\uff00" <= text[0] <= "\uffef")


def _from_right(text):
    return any("\u0590" <= letter <= "\u08ff" for letter in text)


class Bubble(QFrame):
    """The buttons that float below the selected words."""

    def __init__(self, parent, use, add, divide):
        super().__init__(parent)
        self.use, self.add = Choice("Use as title", True, use), Choice("", False, add)
        self.divide = Choice("New chapter", False, divide)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(5)
        for button in (self.use, self.add, self.divide):
            layout.addWidget(button)
        self.setCursor(Qt.ArrowCursor)
        self.hide()

    def paintEvent(self, event):
        painter, palette = QPainter(self), self.palette()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(faint(palette, 0.3), 1))
        painter.setBrush(palette.color(QPalette.Base))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)


class TranscriptBar(QAbstractScrollArea):
    """Words, the starts of chapters and small buttons, line after line.

    sought: a word was clicked. named: the selected words, and whether they are added to the name that there is.
    divided: a new chapter at a place, with the selected words as its name. wanted: the kind of a small button, and the
    place that it is about. tag_dragged: a chapter is dragged between two words that are said at these times, or None at an
    end. tag_dropped: it is let go. tag_menu and word_menu: the right button on a chapter or elsewhere, with the point on the
    screen.
    """

    sought = Signal(float)
    opened = Signal(int)                    # the row of the chapter whose tag was clicked
    named = Signal(str, bool)
    divided = Signal(str, float)
    wanted = Signal(str, float)
    tag_dragged = Signal(int, object, object)
    tag_dropped = Signal()
    tag_menu = Signal(int, object)
    word_menu = Signal(object)
    pill_menu = Signal(str, float, str, object)     # the kind, place and text of a small button, and the point on the screen
    returned = Signal()                     # it has to follow the player again
    LINES, LEAST = 4, 2
    SPREAD = 1.4        # of the lines, so that there is room for the small buttons
    SIDE = 8            # pixels beside the text
    ABOVE = 6

    def __init__(self):
        super().__init__()
        font = QFont(self.font())
        if font.pointSizeF() > 0:
            font.setPointSizeF(font.pointSizeF() + 1)
        self.setFont(font)
        self.items, self.rooms = [], []         # what there is, and its rectangle in the whole text
        self.words, self.times = [], []         # the places of the words in items, and when each of them is said
        self.high = 0
        self.now, self.place, self.playing = None, 0, False     # now is the word that is said, as a place in items
        self.clock, self.frames = None, Frames(self, self._mark_on)     # clock gives the place while it is playing
        self.name, self.chosen = None, None     # chosen: the first and the last word, as places in words
        self.busy, self.over, self.turn = None, None, 0
        self.pressed, self.doing, self.fixed = None, None, 0
        self.clicked = None, -9, None       # the time of the word that was clicked last, when, and where
        self.picked = False                 # whether that was a double click
        self.scrolled_at = -PATIENCE
        self.away = False                       # whether somebody scrolled away from the player
        self.widths = {}
        self.line = round(self.fontMetrics().lineSpacing() * self.SPREAD)
        self.setAccessibleName("What the reader says")
        self.setFocusPolicy(Qt.NoFocus)         # the keys belong to the player
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMinimumHeight(self.height_for(self.LEAST))
        self.setFixedHeight(self.height_for(self.LINES))
        self.viewport().setMouseTracking(True)
        self.viewport().setCursor(Qt.ArrowCursor)
        self.spinner = QTimer(self, interval=50, timeout=self._spin)
        self.glide = Glide(self, lambda: self.verticalScrollBar().setValue(round(self.glide.now)), CALM)
        self.growth = Glide(self, self._lay_out, QUICK)       # the width of the button that is busy, or was
        self.sized = None
        self.bubble = Bubble(self.viewport(), lambda: self._take(False), lambda: self._take(True), self._divide)
        bar = self.verticalScrollBar()
        bar.valueChanged.connect(self._place_bubble)
        bar.valueChanged.connect(self._show_home)
        bar.sliderPressed.connect(self._scrolled)
        bar.actionTriggered.connect(self._scrolled)

        self.home = Choice(BACK, False, self.returned.emit)
        self.home.setParent(self.viewport())
        self.home.setFocusPolicy(Qt.NoFocus)
        self.home.adjustSize()
        self.home.hide()

    def _place_in_view(self):
        """Whether what is said now is in view."""
        times = [item.time for item in self.items]
        if not times:
            return True
        room, top = self.rooms[max(0, bisect_right(times, self.place + LEAD) - 1)], self.verticalScrollBar().value()
        return room.bottom() > top and room.top() < top + self.viewport().height()

    def _show_home(self, *_):
        self.home.setVisible(self.away and not self._place_in_view())
        if not self.home.isHidden():
            room = self.viewport().size()
            self.home.move(room.width() - self.home.width() - 6, room.height() - self.home.height() - 6)
            self.home.raise_()

    def height_for(self, lines):
        return self.line * lines + 2 * self.ABOVE + 2 * self.frameWidth()

    # ---- the layout

    def _wide(self, text, font):
        key = text, font.pointSizeF()
        if key not in self.widths:
            if len(self.widths) > 20000:
                self.widths.clear()
            self.widths[key] = QFontMetricsF(font).horizontalAdvance(text)
        return self.widths[key]

    def text_of(self, item):
        if isinstance(item, Pill):
            return BUSY if self.is_busy(item) else TEXTS[item.kind].format(item.seconds)
        if isinstance(item, Tag):           # as long as a line, because a name is hardly ever longer
            most = self.viewport().width() - 2 * self.SIDE - 14
            if self._wide(item.text, smaller(self.font())) > most:
                return QFontMetricsF(smaller(self.font())).elidedText(item.text, Qt.ElideRight, most)
        return item.text

    def _width_of(self, item):
        if isinstance(item, Word):
            return self._wide(item.text, self.font())
        wide = self._wide(self.text_of(item), smaller(self.font())) + (18 if isinstance(item, Pill) else 14)
        if isinstance(item, Pill) and (item.kind, item.at) == self.sized and self.growth.moving:
            return self.growth.now
        return wide

    def _lay_out(self):
        """A rectangle for everything. What is in view stays where it is."""
        kept = self._anchor()
        wide, space = self.viewport().width() - 2 * self.SIDE, self._wide(" ", self.font()) + 0.5
        rooms, x, y, before = [], 0, self.ABOVE, None
        for item in self.items:
            if isinstance(item, Gap):
                if x:
                    y += self.line
                rooms.append(QRectF(self.SIDE, y, wide, self.line))
                x, y, before = 0, y + self.line, None
                continue
            size = self._width_of(item)
            if before is not None:
                both = isinstance(item, Word) and isinstance(before, Word)
                x += (0 if _tight(item.text) and _tight(before.text) else space) if both else space + 3
            if x and x + size > wide:
                x, y = 0, y + self.line
            rooms.append(QRectF(self.SIDE + x, y, size, self.line))
            x, before = x + size, item
        if self.mirrored:
            for item, room in zip(self.items, rooms):
                if not isinstance(item, Gap):
                    room.moveLeft(self.viewport().width() - room.right())
        self.rooms, self.high = rooms, (y + self.line if x or not self.items else y) + self.ABOVE
        bar, seen = self.verticalScrollBar(), self.viewport().height()
        bar.setPageStep(seen)
        bar.setSingleStep(self.line)
        bar.setRange(0, max(0, round(self.high - seen)))
        if kept:
            number, high = kept
            by = round(self.rooms[number].top() - high) - bar.value()
            if by:
                moving, aim = self.glide.moving, self.glide.aim + by
                self.glide.stop()
                bar.setValue(bar.value() + by)
                if moving:          # it was on its way somewhere, which moved along
                    self._scroll_to(aim)
        self._place_bubble()
        self.viewport().update()

    def _anchor(self):
        """(place in the new items, how high it is in view) of something that was in view before, or None."""
        if not self.rooms or not self.old_items:
            return None
        top, bottom = self.verticalScrollBar().value(), self.verticalScrollBar().value() + self.viewport().height()
        seen = [number for number, room in enumerate(self.rooms) if room.bottom() > top and room.top() < bottom]
        places = {(type(item), item.time): number for number, item in enumerate(self.items)}
        # The word that is said now is what somebody looks at.
        seen.sort(key=lambda number: (not isinstance(self.old_items[number], Word),
                                      abs(self.old_items[number].time - self.place)))
        for number in seen:
            item = self.old_items[number]
            if (found := places.get((type(item), item.time))) is not None:
                return found, self.rooms[number].top() - top
        return None

    old_items = ()

    def show_items(self, items):
        items = list(items)
        if items == self.items:
            return
        chosen = self.chosen and [self.items[self.words[number]].time for number in self.chosen]
        self.old_items, self.items = self.items, items
        self.words = [number for number, item in enumerate(items) if isinstance(item, Word)]
        self.times = [items[number].time for number in self.words]
        self.mirrored = sum(_from_right(items[number].text) for number in self.words) > len(self.words) / 2
        self.chosen = None
        if chosen and all(time in self.times for time in chosen):
            self.chosen = self.times.index(chosen[0]), self.times.index(chosen[1])
        self.over = None
        self._lay_out()
        self.old_items = self.items
        self._find_now()
        self._show_bubble()

    mirrored = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.old_items = self.items
        self._lay_out()
        self._show_home()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.PaletteChange:
            self.viewport().update()

    # ---- the word that is said now

    def show_place(self, place, playing):
        """Marks the word that is said now, and scrolls to it, unless somebody scrolled away from it."""
        moved, began = place != self.place, playing and not self.playing
        self.place, self.playing = place, playing
        self._find_now()
        if playing and self.clock and self.isVisible():
            self.frames.start()
        else:
            self.frames.stop()
        if not moved and not began:
            return
        if not playing or began or clocks.monotonic() - self.scrolled_at > PATIENCE and self._place_in_view():
            self.away = False
        if self.doing is None and self.chosen is None and not self.away:
            self.follow()
        self._show_home()

    def _mark_on(self):
        """For every picture. In between, show_place only comes a few times a second, which is late for a word."""
        if not self.isVisible():
            self.frames.stop()
            return
        self.place = self.clock()
        self._find_now()

    def _find_now(self):
        row = bisect_right(self.times, self.place + LEAD) - 1
        # Nothing is known of this place, or it is a pause.
        now = self.words[row] if row >= 0 and self.place - self.times[row] <= 1.5 else None
        if now != self.now:
            self.now = now
            self.viewport().update()

    def follow(self):
        """The line that is said now is the second one, so that there is something to read after it."""
        if not self.items:
            return
        times = [item.time for item in self.items]
        number = max(0, bisect_right(times, self.place + LEAD) - 1)
        room, bar, seen = self.rooms[number], self.verticalScrollBar(), self.viewport().height()
        if not self.playing and room.top() - self.ABOVE >= bar.value() and room.bottom() + self.ABOVE <= bar.value() + seen:
            return
        # With only a few lines, more of them come after it.
        first = self.line if seen < 7 * self.line else 2 * self.line
        self._scroll_to(room.top() - self.ABOVE - first)

    def _scroll_to(self, value):
        bar = self.verticalScrollBar()
        value = min(max(0, round(value)), bar.maximum())
        if not self.isVisible():
            bar.setValue(value)
            return
        if not self.glide.moving:
            self.glide.jump(bar.value())
        self.glide.to(value)

    def _scrolled(self, *_):
        self.glide.stop()
        self.scrolled_at, self.away = clocks.monotonic(), True

    def wheelEvent(self, event):
        bar = self.verticalScrollBar()
        if not bar.maximum():
            event.ignore()
            return
        self.scrolled_at, self.away = clocks.monotonic(), True
        start = self.glide.aim if self.glide.moving else bar.value()
        self._scroll_to(start - event.angleDelta().y() / 120 * 2 * self.line)
        event.accept()

    # ---- the small buttons

    def is_busy(self, pill):
        return self.busy == (pill.kind, pill.at)

    def show_busy(self, busy):
        """(kind, at) of the button whose work goes on, or None."""
        about = busy or self.busy
        number = next((number for number, item in enumerate(self.items)
                       if isinstance(item, Pill) and (item.kind, item.at) == about), None)
        old = self.rooms[number].width() if number is not None else 0
        self.busy = busy
        if busy:
            self.spinner.start()
        else:
            self.spinner.stop()
        if number is not None:
            self.sized = None
            wide = self._width_of(self.items[number])
            self.sized = about
            self.growth.jump(old)
            if self.isVisible():
                self.growth.to(wide)
        self.old_items = self.items
        self._lay_out()
        if busy and number is not None:
            room, bar = self.rooms[number], self.verticalScrollBar()
            if room.top() < bar.value() or room.bottom() + self.ABOVE > bar.value() + self.viewport().height():
                self._scroll_to(room.bottom() + self.ABOVE - self.viewport().height())

    def _spin(self):
        self.turn = (self.turn + 0.45) % 5.5        # the length of one dash and the gap after it
        self.viewport().update()

    # ---- the mouse

    def _inside(self, point):
        return QPointF(point) + QPointF(0, self.verticalScrollBar().value())

    def item_at(self, point):
        """The place in items of what is here, or None."""
        point = self._inside(point)
        return next((number for number, room in enumerate(self.rooms)
                     if room.adjusted(-2, 0, 2, 0).contains(point)), None)

    def seen(self, number):
        """Where something is in view."""
        return self.rooms[number].translated(0, -self.verticalScrollBar().value())

    def _word_near(self, point):
        """The word that is closest to this point, as a place in words."""
        point = self._inside(point)
        if not self.words:
            return None

        def far(row):
            room = self.rooms[self.words[row]]
            down = max(0, room.top() - point.y(), point.y() - room.bottom())
            return down, max(0, room.left() - point.x(), point.x() - room.right())
        return min(range(len(self.words)), key=far)

    def _ends(self):
        """The thin lines at both ends of the selection in view, or None."""
        if not self.chosen:
            return None
        first, last = (self._letters(self.seen(self.words[row])).adjusted(0, -3, 0, 3) for row in self.chosen)
        left, right = (first.right() + 1, last.left() - 1) if self.mirrored else (first.left() - 1, last.right() + 1)
        return [QRectF(left - 1, first.top(), 2, first.height()), QRectF(right - 1, last.top(), 2, last.height())]

    def _grip(self, point):
        """0 or 1 for the end of the selection that is under the mouse, or None."""
        for number, end in enumerate(self._ends() or ()):
            if abs(point.x() - end.center().x()) <= GRIP and end.top() - 2 <= point.y() <= end.bottom() + 2:
                return number
        return None

    def mousePressEvent(self, event):
        point = event.position()
        number = self.item_at(point)
        item = None if number is None else self.items[number]
        if event.button() == Qt.RightButton:
            if isinstance(item, Tag):
                self.tag_menu.emit(item.row, event.globalPosition().toPoint())
            elif isinstance(item, Pill):
                self.pill_menu.emit(item.kind, item.at, self.text_of(item), event.globalPosition().toPoint())
            else:
                self.word_menu.emit(event.globalPosition().toPoint())
            return
        if event.button() != Qt.LeftButton:
            return
        self.pressed = point
        again, picked = self._clicked_before(point), self.picked
        self.picked = False
        if again is not None and picked:            # the third click
            self.doing = "picked"
            self.choose(self.sentence(again), floating=False)
        elif (grip := self._grip(point)) is not None:
            self.doing, self.fixed = "select", self.chosen[1 - grip]
        elif isinstance(item, Pill):
            self.doing = item
        elif isinstance(item, Tag):
            self.doing = item
        elif isinstance(item, Word) and event.modifiers() & Qt.ShiftModifier and self.chosen:
            row = self.words.index(number)          # from the end that is further away
            self.doing, self.fixed = "select", max(self.chosen, key=lambda end: abs(end - row))
            self.choose((min(self.fixed, row), max(self.fixed, row)), floating=False)
        elif isinstance(item, Word):
            self.doing, self.fixed = "word", self.words.index(number)
            self.clicked = item.time, clocks.monotonic(), point
        else:
            self.doing = None
            self.choose(None)

    def _clicked_before(self, point):
        """The word that was clicked just before at the same place, as a place in words, or None. The text can have moved
        since then, because the player went there."""
        time, when, where = self.clicked
        soon = QApplication.doubleClickInterval() * (2 if self.picked else 1) / 1000
        if time not in self.times or clocks.monotonic() - when > soon or (point - where).manhattanLength() > 2 * GRIP:
            return None
        return self.times.index(time)

    def mouseDoubleClickEvent(self, event):
        """Selects the word, and a third click its sentence."""
        row = self._clicked_before(event.position()) if event.button() == Qt.LeftButton else None
        if row is None or self.picked:
            self.mousePressEvent(event)
            return
        self.pressed, self.doing, self.picked = event.position(), "picked", True
        self.choose((row, row), floating=False)

    def _starts(self):
        """The words with which a sentence begins, as places in words. A chapter or a gap begins one too."""
        return [row for row, number in enumerate(self.words) if not row or self.words[row - 1] != number - 1 or ends_sentence(
            self.items[number - 1].text, self.items[number].text)]

    def sentence(self, row):
        """The first and the last word of the sentence with this one."""
        starts = self._starts()
        at = bisect_right(starts, row)
        return starts[at - 1], starts[at] - 1 if at < len(starts) else len(self.words) - 1

    def mouseMoveEvent(self, event):
        point = event.position()
        if not event.buttons() & Qt.LeftButton:
            self._hover(point)
            return
        far = self.pressed is not None and (point - self.pressed).manhattanLength() >= GRIP
        if self.doing == "word" and far:
            self.doing = "select"
        if self.doing == "select":
            other = self._word_near(point)
            self.choose((min(self.fixed, other), max(self.fixed, other)), floating=False)
        elif isinstance(self.doing, Tag) and self.doing.row > 0 and (far or self.pressed is None):
            self.pressed = None             # it is on its way now
            self.viewport().setCursor(Qt.ClosedHandCursor)
            self._drag_tag(point)
        if self.doing is not None and not isinstance(self.doing, Pill):
            high = self.viewport().height()     # near an edge, more comes into view
            by = -1 if point.y() < 4 else 1 if point.y() > high - 4 else 0
            if by and self.pressed is None or by and self.doing == "select":
                self._scroll_to(self.verticalScrollBar().value() + by * self.line)

    def _drag_tag(self, point):
        row, own = self._word_near(point), self.item_at(point)
        if row is None or own is not None and self.items[own] == Tag(self.doing.row, self.items[own].time, self.doing.text):
            return          # it is there already
        room, x = self.rooms[self.words[row]], point.x()
        after = (x > room.center().x()) != self.mirrored
        row += after
        self.tag_dragged.emit(self.doing.row, self.times[row - 1] if row else None,
                              self.times[row] if row < len(self.times) else None)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        doing, pressed, self.doing, self.pressed = self.doing, self.pressed, None, None
        number = self.item_at(event.position())
        if isinstance(doing, Pill):
            if number is not None and self.items[number] == doing and (not self.busy or self.is_busy(doing)):
                self.wanted.emit(doing.kind, doing.at)
        elif isinstance(doing, Tag):
            if pressed is None:
                self.tag_dropped.emit()
            else:
                self.opened.emit(doing.row)
        elif doing == "word":
            self.choose(None)
            self.sought.emit(self.times[self.fixed])
        elif doing in ("select", "picked"):
            self._show_bubble()
        self._hover(event.position())

    def _hover(self, point):
        number = self.item_at(point)
        item = None if number is None else self.items[number]
        over = number if isinstance(item, (Pill, Tag, Word)) else None
        if over != self.over:
            self.over = over
            whole = isinstance(item, Tag) and self.text_of(item) != item.text
            self.viewport().setToolTip(wrap(item.text) if whole else "")
            self.viewport().update()
        shape = Qt.ArrowCursor
        if self._grip(point) is not None:
            shape = Qt.SizeHorCursor
        elif isinstance(item, Tag):
            shape = Qt.OpenHandCursor if item.row > 0 else Qt.PointingHandCursor
        elif isinstance(item, (Pill, Word)):
            shape = Qt.PointingHandCursor
        self.viewport().setCursor(shape)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.over = None
        self.viewport().update()

    # ---- drawing

    def _letters(self, room):
        """What is behind the letters of a line. They are in the middle of it."""
        high = QFontMetricsF(self.font()).height() + 3
        return QRectF(room.left(), room.center().y() - high / 2, room.width(), high)

    def paintEvent(self, event):
        painter, palette = QPainter(self.viewport()), self.palette()
        painter.setRenderHint(QPainter.Antialiasing)
        top, seen = self.verticalScrollBar().value(), self.viewport().height()
        painter.translate(0, -top)
        metrics = QFontMetricsF(self.font())
        drop = metrics.capHeight() / 2          # from the middle of a line to where the letters stand
        text, weak = palette.color(QPalette.Active, QPalette.Text), faint(palette, 0.6)
        self._paint_chosen(painter)
        for number, (item, room) in enumerate(zip(self.items, self.rooms)):
            if room.bottom() < top or room.top() > top + seen:
                continue
            if isinstance(item, Word):
                if number == self.now:
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(accent())
                    painter.drawRoundedRect(self._letters(room).adjusted(-2, 0, 2, 0), 3, 3)
                elif number == self.over and self.doing is None:
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(faint(palette, 0.09))
                    painter.drawRoundedRect(self._letters(room).adjusted(-2, 0, 2, 0), 3, 3)
                painter.setFont(self.font())
                painter.setPen(Qt.white if number == self.now else text if item.main else weak)
                painter.drawText(QPointF(room.left(), room.center().y() + drop), item.text)
            elif isinstance(item, Gap):
                self._paint_gap(painter, item, room)
            else:
                self._paint_small(painter, item, room, number)
        if ends := self._ends():
            painter.resetTransform()
            painter.setPen(Qt.NoPen)
            painter.setBrush(working(palette))
            for end in ends:
                painter.drawRoundedRect(end, 1, 1)

    def _paint_chosen(self, painter):
        """Behind the selected words. What is between them, such as the start of a chapter, is left out."""
        if not self.chosen:
            return
        painter.setPen(Qt.NoPen)
        painter.setBrush(mix(accent(), self.palette().color(QPalette.Base), 0.38))
        numbers = self.words[self.chosen[0]:self.chosen[1] + 1]
        whole = None
        for number, after in zip(numbers, [*numbers[1:], None]):
            room = self._letters(self.rooms[number])
            whole = room if whole is None else whole.united(room)
            if after != number + 1 or self.rooms[after].top() != self.rooms[number].top():
                painter.drawRect(whole.adjusted(-1, 0, 1, 0))
                whole = None

    def _paint_gap(self, painter, item, room):
        font, palette = smaller(self.font()), self.palette()
        painter.setFont(font)
        wide = self._wide(item.text, font) + 24
        middle = QRectF(room.center().x() - wide / 2, room.top(), wide, room.height())
        painter.setPen(faint(palette, 0.6))
        painter.drawText(middle, Qt.AlignCenter, item.text)
        painter.setPen(QPen(faint(palette, 0.22), 1))
        y = round(room.center().y()) + 0.5
        painter.drawLine(QPointF(room.left(), y), QPointF(middle.left(), y))
        painter.drawLine(QPointF(middle.right(), y), QPointF(room.right(), y))

    def _paint_small(self, painter, item, room, number):
        """A button, or the start of a chapter."""
        palette, font, over = self.palette(), smaller(self.font()), number == self.over
        metrics = QFontMetricsF(font)
        high = metrics.height() + 4
        room = QRectF(room.left() + 0.5, room.center().y() - high / 2, room.width() - 1, high)
        painter.save()
        painter.setFont(font)
        if isinstance(item, Tag):
            odd, base = tone(palette, "odd"), palette.color(QPalette.Base)
            painter.setPen(Qt.NoPen)
            painter.setBrush((odd.lighter(108) if over else odd) if item.main else mix(odd, base, 0.45 if over else 0.3))
            painter.drawRoundedRect(room, 4, 4)
            painter.setPen((Qt.black if is_dark(palette) else Qt.white) if item.main else
                           palette.color(QPalette.Active, QPalette.Text))
        else:
            busy = self.is_busy(item)
            painter.setBrush(faint(palette, 0.1) if over and (busy or not self.busy) else Qt.NoBrush)
            pen = QPen(working(palette) if busy else faint(palette, 0.6 if over else 0.4), 1.6 if busy else 1)
            if busy:
                pen.setDashPattern([3, 2.5])
                pen.setDashOffset(-self.turn)
            painter.setPen(pen)
            painter.drawRoundedRect(room, high / 2, high / 2)
            painter.setPen(faint(palette, 0.35 if self.busy and not busy else 0.78))
        painter.setClipRect(room)
        painter.drawText(QPointF(room.center().x() - self._wide(self.text_of(item), font) / 2,
                                 room.center().y() + metrics.capHeight() / 2), self.text_of(item))
        painter.restore()

    # ---- names

    def show_name(self, name):
        """The name of the chapter that can get the selected words, or None if there is none."""
        if name != self.name:
            self.name = name
            self._show_bubble()

    def choose(self, chosen, floating=True):
        """The first and the last word, or None. The buttons come once the mouse is let go."""
        if chosen != self.chosen:
            self.chosen = chosen
            self.viewport().update()
        if floating:
            self._show_bubble()
        else:
            self.bubble.hide()

    def stretch(self):
        """The times of the first and the last of the selected words, or of those in view with the rest of their sentences.
        None if there are none."""
        if self.chosen:
            return self.times[self.chosen[0]], self.times[self.chosen[1]]
        room = QRectF(self.viewport().rect())
        seen = [row for row, number in enumerate(self.words) if room.contains(self.seen(number).center())]
        return (self.times[self.sentence(seen[0])[0]], self.times[self.sentence(seen[-1])[1]]) if seen else None

    def chosen_text(self, whole=False):
        """What is selected, without the marks around it unless whole."""
        if not self.chosen:
            return ""
        text = ""
        for number in self.words[self.chosen[0]:self.chosen[1] + 1]:
            word = self.items[number].text
            text += word if not text or _tight(word) and _tight(text[-1]) else " " + word
        return text if whole else text.strip(ENDS)

    def _show_bubble(self):
        useful = bool(self.chosen_text())
        if useful:
            self.bubble.use.setVisible(self.name is not None)
            self.bubble.add.setText(f"Add to “{short(self.name or '').replace('&', '&&')}”")
            self.bubble.add.setVisible(bool(self.name))
            self.bubble.adjustSize()
        self.bubble.setVisible(useful)
        self._place_bubble()

    def _place_bubble(self):
        if self.bubble.isHidden() or not (ends := self._ends()):
            return
        (top, bottom), room = ends, self.viewport().size()
        y = round(bottom.bottom()) + 3
        if y + self.bubble.height() > room.height():        # above it, or as low as possible
            above = round(top.top()) - self.bubble.height() - 3
            y = above if above >= 0 else room.height() - self.bubble.height()
        x = round(top.left()) if top.top() == bottom.top() else self.SIDE
        self.bubble.move(QPoint(max(0, min(x, room.width() - self.bubble.width())), y))

    def _take(self, adding):
        text = self.chosen_text()
        self.choose(None)
        if text:
            self.named.emit(text, adding)

    def _divide(self):
        text, time = self.chosen_text(), self.times[self.chosen[0]]
        self.choose(None)
        self.divided.emit(text, time)
