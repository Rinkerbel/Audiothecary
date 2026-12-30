"""The parts of the player below the list of chapters: its buttons, the bar of the book and the close-up of the sound."""

import math
import time as clocks
from bisect import bisect_left, bisect_right

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from converter.window.frames import Frames, Glide
from converter.window.look import accent, faint, is_dark, mix, paint_icon, shares, tone, working
from converter.window.table import clock
from converter.window.widgets import wrap

SPAN = 60                   # seconds that the close-up shows
CLOSEST, WIDEST = 10, 600   # and what it can be made to show
LEAD = 20                   # of those before the start of a chapter
SNAP = 9                    # pixels in which a flag jumps to a pause
GRIP = 4                    # pixels that the mouse moves before a flag comes along
PATIENCE = 4                # seconds after somebody looked around in which that stays, also if the player is in view
BACK = "Back to the player"
OLD = "old start"
WIDEST = 130        # pixels, of the name of a chapter that is gone
QUICK, CALM = 130, 260      # milliseconds of a change that is not a jump


def exact(seconds):
    """1:02:03.450"""
    ms = round(seconds * 1000)
    return f"{ms // 3_600_000}:{ms // 60_000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def smaller(font, by=1.0):
    font = QFont(font)
    if font.pointSizeF() > 0:
        font.setPointSizeF(max(6, font.pointSizeF() - by))
    return font


def gliding(font):
    """For text that moves. With this hinting, Windows can put letters between two pixels, so they do not tremble, and it
    is sharper than without any."""
    font = QFont(font)
    font.setHintingPreference(QFont.PreferVerticalHinting)
    return font


class _DrawnButton(QAbstractButton):
    """A button that is only a drawing. It never keeps the focus after a click, so that the keys stay with the player."""

    def __init__(self, name, tip, action):
        super().__init__()
        self.setText(name)          # for screen readers, because it is not drawn
        self.setToolTip(wrap(tip))
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.clicked.connect(lambda: action())

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def _ink(self):
        color = self.palette().color(QPalette.Active, QPalette.WindowText)
        if not self.isEnabled():
            color.setAlphaF(0.35)
        return color


class RoundButton(_DrawnButton):
    """play, pause, stop, back, on, previous or next, drawn in the colours of the app."""

    BIG = "play", "pause", "stop"

    def __init__(self, kind, name, action):
        super().__init__(name, "", action)
        self.kind = kind
        self.setFixedSize(self.sizeHint())

    def sizeHint(self):
        side = 44 if self.kind in self.BIG else 34
        return QSize(side, side)

    def change(self, kind, name):
        if kind != self.kind:
            self.kind = kind
            self.setText(name)
            self.update()

    def paintEvent(self, event):
        painter, palette = QPainter(self), self.palette()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        over = self.isEnabled() and self.underMouse()
        if self.kind in self.BIG:
            self._paint_big(painter, over)
        else:
            if over or self.isDown() or self.hasFocus():
                painter.setBrush(faint(palette, 0.18 if self.isDown() or self.hasFocus() else 0.1))
                painter.drawEllipse(QRectF(self.rect()))
            self._paint_small(painter, self._ink())

    def _paint_big(self, painter, over):
        color = accent().lighter(112) if over or self.hasFocus() else accent()
        if not self.isEnabled():
            color = faint(self.palette(), 0.25)
        painter.setBrush(color.darker(115) if self.isDown() else color)
        painter.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))
        painter.setBrush(Qt.white)
        if self.kind == "pause":
            for x in (15.5, 24):
                painter.drawRoundedRect(QRectF(x, 13.5, 4.8, 17), 1.5, 1.5)
        elif self.kind == "stop":
            painter.drawRoundedRect(QRectF(15, 15, 14, 14), 2, 2)
        else:
            painter.setPen(QPen(Qt.white, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPolygon(QPolygonF([QPointF(18, 14), QPointF(18, 30), QPointF(31, 22)]))

    def _paint_small(self, painter, color):
        pen = QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        if self.kind in ("back", "on"):
            way, circle = 1 if self.kind == "back" else -1, QRectF(7, 8, 20, 20)
            painter.setPen(pen)
            painter.drawArc(circle, (55 if way > 0 else 125) * 16, -290 * way * 16)
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawPolygon(QPolygonF([QPointF(17 + 5.5 * way, 3.4), QPointF(17 + 5.5 * way, 12.6),
                                           QPointF(17 - 1.5 * way, 8)]))
            font = QFont(self.font())
            font.setPixelSize(9)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(color)
            painter.drawText(circle, Qt.AlignCenter, "10")
            return
        if self.kind == "next":
            painter.translate(34, 0)
            painter.scale(-1, 1)
        painter.setPen(pen)
        painter.setBrush(color)
        painter.drawPolygon(QPolygonF([QPointF(23.5, 11), QPointF(23.5, 23), QPointF(14.5, 17)]))
        painter.drawLine(QPointF(11, 11), QPointF(11, 23))


class ToolButton(_DrawnButton):
    """A small button with an icon, or with a short text such as −0.1 s. The tooltip says what an icon does."""

    HIGH = 28

    def __init__(self, icon, tip, action, text=""):
        super().__init__(text or tip, tip, action)
        self.icon_name, self.drawn = icon, text
        self.setFixedSize(self.sizeHint())

    def sizeHint(self):
        wide = self.fontMetrics().horizontalAdvance(self.drawn) + 14 if self.drawn else self.HIGH + 4
        return QSize(wide, self.HIGH)

    def paintEvent(self, event):
        painter, palette, room = QPainter(self), self.palette(), QRectF(self.rect())
        painter.setRenderHint(QPainter.Antialiasing)
        if self.isEnabled() and (self.underMouse() or self.isDown() or self.hasFocus()):
            painter.setPen(Qt.NoPen)
            painter.setBrush(faint(palette, 0.18 if self.isDown() or self.hasFocus() else 0.1))
            painter.drawRoundedRect(room, 5, 5)
        if self.drawn:
            painter.setPen(self._ink())
            painter.drawText(room, Qt.AlignCenter, self.drawn)
        else:
            place = QRectF(0, 0, 18, 18)
            place.moveCenter(room.center())
            paint_icon(painter, self.icon_name, place, self._ink(), 1.8)


class TimeTip(QWidget):
    """The time at the mouse, in the middle above it, and above that a title if there is one. An ordinary tooltip is large,
    and covers what it is about. It becomes wider or narrower smoothly for another title, while the time stays right above
    the mouse: it does not move for a title, nor for its own digits."""

    WIDEST = 460        # pixels of a title

    def __init__(self, owner):
        super().__init__(owner)
        self.text, self.title, self.point = "", "", None        # point is what it is above, in the window
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.wide = Glide(self, self._place, QUICK)
        self.hide()

    def tell(self, line, x, top, text, title=""):
        """x and top are a place in line."""
        window, metrics = line.window(), self.fontMetrics()
        if self.parentWidget() is not window:
            self.setParent(window)
        self.text = text
        self.title = metrics.elidedText(title, Qt.ElideRight, min(self.WIDEST, window.width() - 30))
        self.point = line.mapTo(window, QPointF(x, top).toPoint())
        wide = max(self._time_wide(), metrics.horizontalAdvance(self.title)) + 14
        if title and self.isVisible():
            self.wide.to(wide)
        else:
            self.wide.jump(wide)
        self._place()
        self.raise_()
        self.show()
        self.update()

    def _slots(self):
        """The room for every character of the time. All digits get as much."""
        metrics = QFontMetricsF(self.font())
        digit = max(map(metrics.horizontalAdvance, "0123456789"))
        return [digit if letter.isdigit() else metrics.horizontalAdvance(letter) for letter in self.text]

    def _time_wide(self):
        return math.ceil(sum(self._slots()))

    def time_left(self):
        """Where the time begins in here."""
        wide = self._time_wide()
        return min(max(9, self.point.x() - wide // 2), self.parentWidget().width() - wide - 9) - self.x()

    def _place(self):
        wide, line = round(self.wide.now), self.fontMetrics().height()
        self.resize(wide, line * (2 if self.title else 1) + 6)
        self.move(min(max(2, self.point.x() - wide // 2), self.parentWidget().width() - wide - 2),
                  self.point.y() - self.height() - 3)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.wide.stop()

    def paintEvent(self, event):
        painter, palette = QPainter(self), self.palette()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        text, back = palette.color(QPalette.Active, QPalette.WindowText), palette.color(QPalette.Window)
        painter.setBrush(mix(text, back, 0.9))
        painter.drawRoundedRect(QRectF(self.rect()), 5, 5)
        painter.setPen(back)
        room = self.rect().adjusted(0, 3, 0, -3)
        if self.title:
            painter.drawText(room, Qt.AlignHCenter | Qt.AlignTop, self.title)
            painter.setPen(mix(back, text, 0.72))
        x = self.time_left()
        for letter, wide in zip(self.text, self._slots()):
            painter.drawText(QRectF(x, room.top(), wide, room.height()), Qt.AlignHCenter | Qt.AlignBottom | Qt.TextDontClip, letter)
            x += wide


class _Line(QWidget):
    """A stretch of time from left to right that is clicked or dragged to go somewhere.

    While it is dragged, only the line itself follows. sought comes once it is let go.
    """

    sought = Signal(float)
    EDGE = 9        # pixels at both ends
    TOP = 0         # where the time at the mouse is written, above this

    def __init__(self, name):
        super().__init__()
        self.begin, self.end, self.place, self.dragged = 0, 1, 0, None
        self.tip = TimeTip(self)
        self.setAccessibleName(name)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def x(self, time):
        return self.EDGE + (time - self.begin) / max(0.001, self.end - self.begin) * (self.width() - 2 * self.EDGE)

    def time(self, x):
        share = (x - self.EDGE) / max(1, self.width() - 2 * self.EDGE)
        return self.begin + min(1, max(0, share)) * (self.end - self.begin)

    @property
    def shown(self):
        """Where the mark is drawn."""
        return self.place if self.dragged is None else self.dragged

    def about(self, time):
        return clock(time)

    def title(self, time):
        """What is above the time at the mouse."""
        return ""

    def _tell(self, time):
        self.tip.tell(self, self.x(time), self.TOP, self.about(time), self.title(time))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.dragged = self.time(event.position().x())
            self._tell(self.dragged)
            self.update()

    def mouseMoveEvent(self, event):
        time = self.time(event.position().x())
        if self.dragged is not None:
            self.dragged = time
            self.update()
        self._tell(time)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.dragged is not None:
            time, self.dragged = self.dragged, None
            self.sought.emit(time)
            self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.tip.hide()

    def hideEvent(self, event):
        super().hideEvent(event)
        try:
            self.tip.hide()
        except RuntimeError:
            pass                # it belongs to the window, which is gone


class BookBar(_Line):
    """The whole book, with a gap between its chapters. Every chapter is as wide as it is long, except that very short
    ones, such as the credits, stay wide enough to be seen."""

    GAP, LEAST = 2, 8       # pixels between two chapters, and of a chapter

    def __init__(self):
        super().__init__("Place in the book")
        self.setFixedHeight(22)
        self.chapters, self.row, self.edges, self.under = [], -1, [], None

    def show_place(self, chapters, row, duration, place):
        """row is the chapter that stands out, or -1."""
        changed = chapters != self.chapters or max(duration, 0.001) != self.end
        self.place, self.end, self.row = place, max(duration, 0.001), row
        if changed or not self.edges:
            self.chapters = list(chapters)
            self._lay_out()
        self.update()

    def _lay_out(self):
        """Where every chapter begins, as (time, pixel). In between, both grow evenly."""
        starts = [start for start, _ in self.chapters if start < self.end] or [0]
        if starts[0] > 0:
            starts.insert(0, 0)
        times = [*starts, self.end]
        wide = max(1, self.width() - 2 * self.EDGE)
        self.edges, x = [], self.EDGE
        for time, more in zip(times, [*shares([two - one for one, two in zip(times, times[1:])], wide, self.LEAST), 0]):
            self.edges.append((time, x))
            x += more

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._lay_out()

    def _between(self, value, one, two):
        """From the times to the pixels, or the other way round."""
        row = min(max(1, bisect_right(self.edges, value, key=lambda edge: edge[one])), len(self.edges) - 1)
        first, second = self.edges[row - 1], self.edges[row]
        size = second[one] - first[one]
        share = (value - first[one]) / size if size else 0
        return first[two] + min(1, max(0, share)) * (second[two] - first[two])

    def x(self, time):
        return self._between(time, 0, 1)

    def time(self, x):
        return self._between(x, 1, 0)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        self._hover(self._row_at(self.time(event.position().x())))

    def _row_at(self, time):
        return bisect_right(self.chapters, time, key=lambda chapter: chapter[0]) - 1

    def title(self, time):
        row = self._row_at(time)
        return " ".join(self.chapters[row][1].split()) or f"Chapter {row + 1}" if row >= 0 else ""

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._hover(None)

    def _hover(self, row):
        if row != self.under:
            self.under = row
            self.update()

    def paintEvent(self, event):
        painter, palette = QPainter(self), self.palette()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        ready = self.isEnabled()
        y, at, color = self.height() / 2, self.x(self.shown), working(palette) if ready else faint(palette, 0.3)
        parts = self.parts()
        for row, (left, right) in enumerate(parts):
            strong = len(parts) > 1 and row == self.row
            high = 8 if ready and row == self.under and len(parts) > 1 else 6
            room = QRectF(left, y - high / 2, right - left, high)
            painter.setBrush(faint(palette, 0.34 if strong else 0.17))
            painter.drawRoundedRect(room, 2.5, 2.5)
            if at > left:
                painter.save()
                painter.setClipRect(QRectF(left, 0, at - left, self.height()))
                painter.setBrush(color)
                painter.drawRoundedRect(room, 2.5, 2.5)
                painter.restore()
        painter.setBrush(color)
        painter.drawEllipse(QPointF(at, y), 8, 8)
        painter.setBrush(palette.color(QPalette.Base))
        painter.drawEllipse(QPointF(at, y), 3, 3)

    def parts(self):
        """(left, right) of every chapter. Without a gap where they are too narrow for one."""
        found = []
        for number, ((_, left), (_, right)) in enumerate(zip(self.edges, self.edges[1:])):
            last = number == len(self.edges) - 2
            found.append((left, right if last or right - left < 2 * self.GAP else right - self.GAP))
        return found


class Choice(QAbstractButton):
    """A small button that floats above something."""

    def __init__(self, text, main, action):
        super().__init__()
        self.main = main
        self.setText(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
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


class CloseUp(_Line):
    """About a minute of the book. The gaps are pauses, and flags are where chapters start.

    Flags can be dragged, and jump to a pause nearby. With Shift, they go exactly where the mouse is. The wheel and the
    middle button move what is shown, and the wheel with Ctrl shows more or less of it. While it is playing it follows the
    player, until somebody looks somewhere else.
    """

    flag_moved = Signal(int, float)         # the row of the chapter and where it starts now
    flag_dragged = Signal(int, float)       # the same on the way there
    flag_menu = Signal(int, object)         # the row, and the point on the screen
    flag_clicked = Signal(int)
    old_clicked = Signal(int)               # the same for the mark at its old start
    gone_clicked = Signal(float)            # and for one that is gone: where it started
    turned = Signal()                       # it shows another part of the book

    def __init__(self):
        super().__init__("Sound around this place")
        self.setFixedHeight(round(self.TOP + 35))
        self.flags, self.selected, self.over = [], None, None
        self.olds = []          # (row, where it started before) of chapters that moved
        self.gone = []          # (where it started, its name) of chapters that are not there any more
        self.holds = None       # (row, time) of the flag that is dragged
        self.grip = 0           # how far the mouse is from the start of that flag, in pixels
        self.pressed = None     # (row, x) of the flag below the mouse button, which is not dragged yet
        self.grabbed = None     # (x, begin) while the middle button is down
        self.known, self.pauses = [], []        # the parts that were listened to, as (start, end), and all their pauses
        self.duration, self.span, self.movable = 0, SPAN, False
        self.away, self.looked_at = False, -PATIENCE        # whether somebody looks at another part than the player, since when
        self.playing, self.catching = False, False      # catching: whether it glides to the player, which goes on meanwhile
        self.end = SPAN
        self.glide = Glide(self, self._glided, CALM)
        self.clock, self.frames = None, Frames(self, self._play_on)     # clock gives the place while it is playing
        self.told = 0           # where it began when turned was sent
        self.home = Choice(BACK, False, self.return_to_player)
        self.home.setParent(self)
        self.home.setFocusPolicy(Qt.NoFocus)
        self.home.resize(self.home.sizeHint().width(), 19)      # below the sound
        self.home.hide()

    @property
    def TOP(self):
        """Where the sound is drawn, below the flags. The time at the mouse comes right above that, so over the flags."""
        return QFontMetricsF(self.font()).height() + 6

    # ---- which part is shown

    def _glided(self):
        self.begin, self.end = self.glide.now, self.glide.now + self.span
        # Not for every picture, because this takes longer than moving.
        if abs(self.begin - self.told) > self.span / 60 or not self.glide.moving and not self.frames.isActive():
            self.told = self.begin
            self.turned.emit()
        self._show_home()
        self.update()

    def look_around(self):
        """What is in view stays there for now, wherever the player goes."""
        self.away, self.looked_at = True, clocks.monotonic()

    def return_to_player(self):
        self.away = False
        if self.playing:
            self._follow()
        elif not self.begin <= self.place <= self.end:
            self.show_from(self.place - 0.4 * self.span)
        self._show_home()

    def _show_home(self):
        """At the side where the player is."""
        self.home.setVisible(self.away and not self.begin <= self.place <= self.end)
        if not self.home.isHidden():
            self.home.move(self.EDGE if self.place < self.begin else self.width() - self.EDGE - self.home.width(),
                           self.height() - self.home.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._show_home()

    def _inside(self, begin):
        return max(0, min(begin, self.duration - self.span) if self.duration else begin)

    def show_from(self, begin, smoothly=True):
        begin, self.catching = self._inside(begin), False
        # Something far away would only be a blur on the way.
        if not smoothly or not self.isVisible() or abs(begin - self.begin) > 3 * self.span:
            self.glide.jump(begin)
            self._glided()
        elif not self.glide.moving or abs(begin - self.glide.aim) > 1e-6:
            if not self.glide.moving:
                self.glide.now = self.glide.aim = self.begin
            self.glide.to(begin)

    def shows(self, start):
        """Whether the start of a chapter is well in view."""
        return self.begin + 0.08 * self.span <= start <= self.begin + 0.83 * self.span

    def turn_to(self, place, start=None, playing=False):
        """Show this place. With the start of a chapter, that has some room before it. While it is playing, the sound
        moves along below the mark once that is past the middle."""
        began, self.place, self.playing = playing and not self.playing, place, playing
        if began or start is not None:
            self.away = False
        if start is not None:
            self.show_from(start - LEAD * self.span / SPAN)
        elif playing:
            self._follow()
        elif not self.away and not self.begin <= place <= self.end:
            self.show_from(place - 0.4 * self.span)
        self._show_home()
        if playing and self.clock and self.isVisible():
            self.frames.start()
        else:
            self.frames.stop()
        self.update()

    def _follow(self):
        if self.dragged is not None or self.holds or self.grabbed:
            return
        if self.away:       # once the player is in view again, it goes on by itself after a while
            if not self.begin <= self.place <= self.end or clocks.monotonic() - self.looked_at < PATIENCE:
                return
            self.away = False
        if self.glide.moving and self.catching:         # not to a place worked out before, because the sound can begin later
            self.glide.shift(self._inside(self.place - 0.6 * self.span) - self.glide.aim)
            return
        if self.glide.moving and self.glide.aim <= self.place <= self.glide.aim + self.span:
            return          # it is on its way there
        middle = self.begin + 0.6 * self.span
        if middle < self.place < middle + 1.5:
            self.show_from(self.place - 0.6 * self.span, smoothly=False)
        elif self.place > middle:
            self.show_from(self.place - 0.6 * self.span)
            self.catching = True
        elif self.place < self.begin:
            self.show_from(self.place - 0.2 * self.span)

    def _play_on(self):
        """For every picture. In between, turn_to only comes a few times a second."""
        if not self.isVisible():
            self.frames.stop()
            return
        self.place = self.clock()
        self._follow()
        self._show_home()
        self.update()

    def wheelEvent(self, event):
        by = event.angleDelta().y() or event.angleDelta().x()
        if event.modifiers() & Qt.ControlModifier:
            # Around the player while it is playing, so that it stays in view, and else around the mouse.
            follows = self.playing and self.begin <= self.place <= self.end
            at = self.place if follows else self.time(event.position().x())
            share = (at - self.begin) / self.span
            most = min(WIDEST, self.duration or WIDEST)
            self.span = min(max(self.span * 0.8 ** (by / 120), min(CLOSEST, most)), most)
            self.show_from(at - share * self.span, smoothly=False)
            if not follows:
                self.look_around()
        else:
            self.look_around()
            self.show_from((self.glide.aim if self.glide.moving else self.begin) - by / 120 * self.span / 6)
        self._show_home()
        self.tip.hide()
        event.accept()

    # ---- chapters and pauses

    def show_chapters(self, chapters, selected, movable=True, olds=(), gone=()):
        """selected is the row whose flag stands out, or -1."""
        self.flags, self.olds, self.gone = list(chapters), list(olds), list(gone)
        self.selected = selected if 0 <= selected < len(self.flags) else None
        self.movable = movable
        self.update()

    def show_pauses(self, known, pauses):
        """All pauses in the parts that are known."""
        if known != self.known or pauses is not self.pauses:
            self.known, self.pauses = known, pauses
            self.update()

    def about(self, time):
        return exact(time)

    # ---- the flags

    def _time_of(self, row):
        return self.holds[1] if self.holds and self.holds[0] == row else self.flags[row][0]

    def labels(self):
        """(row, text, rectangle, x) of every flag that is in view, from left to right. A name runs on up to the next flag,
        also if one of its ends is out of view."""
        metrics = QFontMetricsF(gliding(self.font()))
        rows = [row for row in range(len(self.flags)) if self.begin <= self._time_of(row) <= self.end]
        first = rows[0] if rows else sum(start < self.begin for start, _ in self.flags)
        rows = [first - 1] * (first > 0) + rows
        after = [self._time_of(rows[-1] + 1)] if rows and rows[-1] + 1 < len(self.flags) else [float("inf")]
        places, found = [self.x(time) for time in [*map(self._time_of, rows), *after]], []
        for row, x, after in zip(rows, places, places[1:]):
            held = self.holds and self.holds[0] == row
            text = exact(self.holds[1]) if held else " ".join(self.flags[row][1].split()) or f"Chapter {row + 1}"
            wide = metrics.horizontalAdvance(text) + 12
            left = wide
            if found:       # the flag before it keeps at least half of what is between them
                room = x - max(0, found[-1][3])
                left = min(wide, max(room / 2, room - found[-1][2].width() - 4))
            if self.width() - x < min(60, left) and after > self.width():       # near the edge, so it points the other way
                wide = left
                place = QRectF(x + 1 - wide, 0, wide, metrics.height() + 2)
                if found and found[-1][2].right() > place.left() - 4:
                    row_before, _, there, x_before = found[-1]
                    there = QRectF(there.left(), 0, max(8, place.left() - 4 - there.left()), there.height())
                    name = " ".join(self.flags[row_before][1].split()) or f"Chapter {row_before + 1}"
                    found[-1] = row_before, metrics.elidedText(name, Qt.ElideRight, there.width() - 10), there, x_before
            else:
                wide = min(wide, max(after - x - 4, 0))
                place = QRectF(x - 1, 0, max(wide, 8), metrics.height() + 2)
            if place.right() <= 0:
                continue
            found.append((row, metrics.elidedText(text, Qt.ElideRight, place.width() - 10), place, x))
        return found

    def flag_at(self, point):
        """The row of the flag at this place, or None. The selected one is on top."""
        found = [row for row, _, place, x in self.labels()
                 if place.adjusted(-3, 0, 3, 3).contains(point) or abs(point.x() - x) <= 4]
        return self.selected if self.selected in found else found[0] if found else None

    def old_marks(self):
        """(row, x, rectangle of its text) for every old start that is in view."""
        metrics, found = QFontMetricsF(gliding(smaller(self.font()))), []
        wide, top = metrics.horizontalAdvance(OLD) + 10, self.TOP + 19
        for row, old in self.olds:
            if self.begin <= old <= self.end:
                x = self.x(old)
                # At the side where its flag is not, if there is room.
                left = x + wide > self.width() or x >= wide and row < len(self.flags) and self._time_of(row) > old
                found.append((row, x, QRectF(x - wide if left else x, top, wide, self.height() - top - 1)))
        return found

    def gone_marks(self):
        """(start, x, rectangle of its text, that text) for every chapter in view that is gone."""
        metrics, found = QFontMetricsF(gliding(smaller(self.font()))), []
        for start, name in self.gone:
            if self.begin <= start <= self.end:
                x, text = self.x(start), metrics.elidedText(f"gone: {' '.join(name.split())}" if name else "gone", Qt.ElideRight, WIDEST)
                wide = metrics.horizontalAdvance(text) + 10
                found.append((start, x, QRectF(x - wide if x + wide > self.width() else x, self.TOP + 19, wide,
                                               self.height() - self.TOP - 20), text))
        return found

    def gone_at(self, point):
        return next((start for start, x, place, _ in self.gone_marks()
                     if place.contains(point) or abs(point.x() - x) <= 4 and point.y() >= self.TOP - 4), None)

    def old_at(self, point):
        return next((row for row, x, place in self.old_marks()
                     if place.contains(point) or abs(point.x() - x) <= 4 and point.y() >= self.TOP - 4), None)

    def snapped(self, time, freely=False):
        near = min((pause.mark for pause in self.pauses), key=lambda mark: abs(mark - time), default=None)
        if not freely and near is not None and abs(self.x(near) - self.x(time)) <= SNAP:
            return near
        return time

    def mousePressEvent(self, event):
        self.tip.hide()
        if event.button() == Qt.MiddleButton:
            self.glide.stop()
            self.grabbed = event.position().x(), self.begin
            self.look_around()
            self.setCursor(Qt.ClosedHandCursor)
            return
        row = self.flag_at(event.position())
        if event.button() == Qt.LeftButton and row is not None:
            self.pressed = row, event.position().x()
        elif event.button() == Qt.RightButton and row is not None:
            self.flag_menu.emit(row, event.globalPosition().toPoint())
        elif event.button() == Qt.LeftButton and (old := self.old_at(event.position())) is not None:
            self.old_clicked.emit(old)
        elif event.button() == Qt.LeftButton and (gone := self.gone_at(event.position())) is not None:
            self.gone_clicked.emit(gone)
        else:
            self.away = False
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        x = event.position().x()
        if self.grabbed:
            pixels = max(1, self.width() - 2 * self.EDGE)
            self.show_from(self.grabbed[1] - (x - self.grabbed[0]) * self.span / pixels, smoothly=False)
            return
        if self.pressed and self.movable and abs(x - self.pressed[1]) >= GRIP:
            start = self.flags[self.pressed[0]][0]
            self.grip = self.pressed[1] - self.x(start)         # so that it does not jump to the mouse
            self.holds, self.pressed = (self.pressed[0], start), None
        if self.pressed:
            return
        if self.holds:
            row = self.holds[0]
            low = self.flags[row - 1][0] + 0.001 if row else 0
            high = (self.flags[row + 1][0] if row + 1 < len(self.flags) else self.duration or float("inf")) - 0.001
            time = self.snapped(self.time(x - self.grip), bool(event.modifiers() & Qt.ShiftModifier))
            self.holds = row, min(max(time, low), high)
            self.flag_dragged.emit(*self.holds)
            self.update()
            return
        over = None if self.dragged is not None else self.flag_at(event.position())
        if over != self.over:
            self.over = over
            self.update()
        old = over is None and self.dragged is None and (self.old_at(event.position()) is not None
                                                         or self.gone_at(event.position()) is not None)
        self.setCursor(Qt.PointingHandCursor if old else Qt.ArrowCursor if over is None else Qt.SizeHorCursor if self.movable else
                       Qt.PointingHandCursor)
        if over is None:
            super().mouseMoveEvent(event)
        else:
            self.tip.hide()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MiddleButton and self.grabbed:
            self.grabbed = None
            self.look_around()
            self.setCursor(Qt.ArrowCursor)
        elif event.button() == Qt.LeftButton and self.pressed:
            (row, _), self.pressed = self.pressed, None
            if row < len(self.flags):
                self.flag_clicked.emit(row)
        elif event.button() == Qt.LeftButton and self.holds:
            (row, time), self.holds = self.holds, None
            self.look_around()          # at where the flag is now
            self.flag_moved.emit(row, time)
            self.update()
        else:
            super().mouseReleaseEvent(event)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.over = None
        self.update()

    def hold(self, row, time):
        """Shows a flag somewhere else while its tag in the transcript is dragged. None for row ends that."""
        self.holds = None if row is None else (row, time)
        self.update()

    # ---- drawing

    def _between(self, begin, end):
        """The pauses that are seen from begin to end."""
        first = bisect_right(self.pauses, begin, key=lambda pause: pause.end)
        return self.pauses[first:bisect_left(self.pauses, end, lo=first, key=lambda pause: pause.start)]

    @staticmethod
    def _write(painter, text, middle, line, color):
        painter.setPen(color)
        painter.drawText(QPointF(middle - QFontMetricsF(painter.font()).horizontalAdvance(text) / 2, line), text)

    def lengths(self, font):
        """(text, middle) for the longer pauses. If two are too close to each other, the longer one is written, so that
        it does not depend on what else is in view."""
        more = 50 * self.span / max(1, self.width() - 2 * self.EDGE)       # so much of a text can be in view
        spots, metrics = [], QFontMetricsF(font)
        for pause in self._between(self.begin - 3 * more, self.end + 3 * more):
            if pause.length >= 1:
                text = f"{pause.length:.1f} s"
                spots.append((self.x((pause.start + pause.end) / 2), metrics.horizontalAdvance(text) / 2, pause.length, text))
        spots.sort()
        hidden = set()
        for one, (x, half, length, _) in enumerate(spots):
            for two in range(one + 1, len(spots)):
                if spots[two][0] - x > 100:
                    break
                if spots[two][0] - x < half + spots[two][1] + 6:
                    hidden.add(two if length >= spots[two][2] else one)
        return [(text, x) for number, (x, half, _, text) in enumerate(spots)
                if number not in hidden and -half < x < self.width() + half]

    def paintEvent(self, event):
        painter, palette = QPainter(self), self.palette()
        painter.setRenderHint(QPainter.Antialiasing)
        small = gliding(smaller(self.font()))
        painter.setFont(small)
        metrics = QFontMetricsF(small)
        top, high, at = self.TOP, 15, self.x(self.shown)
        strong, weak = working(palette) if self.isEnabled() else faint(palette, 0.3), faint(palette, 0.28)
        last = min(self.end, self.duration) if self.duration else self.end
        pauses = self._between(self.begin, self.end)
        painter.setPen(Qt.NoPen)
        painter.setBrush(faint(palette, 0.12))      # a thin line where nothing was listened to yet
        edge = self.begin
        for start, end in [*self.known, (last, last)]:
            if (until := min(start, last)) > edge:
                painter.drawRect(QRectF(self.x(edge), top + high / 2 - 1, self.x(until) - self.x(edge), 2))
            edge = max(edge, end)
        painter.setClipRect(QRectF(self.EDGE, 0, self.width() - 2 * self.EDGE, self.height()))
        for first, after in self.known:
            edge = first
            for start, end in [*((p.start, p.end) for p in pauses if p.end > first and p.start < after), (after, after)]:
                left, right = max(edge, self.begin - 5), min(start, self.end + 5, last)
                if right > left:
                    self._speech(painter, left, right, top, high, strong, weak)
                edge = max(edge, end)
        painter.setClipping(False)
        line = top + high + metrics.ascent() + 2
        marks = [*((x, place, OLD) for _, x, place in self.old_marks()), *((x, place, text) for _, x, place, text in self.gone_marks())]
        for text, middle in self.lengths(small):
            if not any(place.left() - 18 < middle < place.right() + 18 for _, place, _ in marks):
                self._write(painter, text, middle, line, faint(palette, 0.62))
        self._old_starts(painter, marks, top, high)
        labels = self.labels()
        painter.setFont(gliding(self.font()))
        for label in sorted(labels, key=lambda label: label[0] == self.selected):
            self._flag(painter, label, top + high + 5)
        if self.begin <= self.shown <= self.end:
            painter.setPen(Qt.NoPen)
            painter.setBrush(palette.color(QPalette.Active, QPalette.WindowText))
            painter.drawRoundedRect(QRectF(at - 1.25, top - 4, 2.5, high + 8), 1.2, 1.2)
            painter.drawEllipse(QPointF(at, top + high + 4), 4, 4)

    def _old_starts(self, painter, marks, top, high):
        """A dashed line where a chapter started before, and an arrow from there to its flag if it still has one."""
        color, y = tone(self.palette(), "odd"), top - 2.5
        painter.save()
        painter.setClipRect(QRectF(self.EDGE, 0, self.width() - 2 * self.EDGE, self.height()))
        for row, old in self.olds:
            if row >= len(self.flags):
                continue
            one, two = self.x(old), self.x(self._time_of(row))
            if max(one, two) < self.EDGE or min(one, two) > self.width() - self.EDGE or abs(two - one) < 5:
                continue
            way = 1 if two > one else -1
            # If its flag is out of view, the head is at the edge.
            tip = min(max(two - 2 * way, self.EDGE + 1), self.width() - self.EDGE - 1)
            painter.setPen(QPen(color, 1.5))
            painter.drawLine(QPointF(max(one, 0) if way > 0 else min(one, self.width()), y), QPointF(tip, y))
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawPolygon(QPolygonF([QPointF(tip, y), QPointF(tip - 6 * way, y - 3.5), QPointF(tip - 6 * way, y + 3.5)]))
        painter.restore()
        for x, place, text in marks:
            painter.setPen(QPen(color, 1.5, Qt.DashLine))
            painter.drawLine(QPointF(x, y), QPointF(x, place.top()))
            painter.setPen(QPen(color, 1))
            painter.setBrush(self.palette().color(QPalette.Window))
            painter.drawRoundedRect(place.adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
            metrics = QFontMetricsF(painter.font())
            self._write(painter, text, place.center().x(), place.center().y() + (metrics.ascent() - metrics.descent()) / 2,
                        self.palette().color(QPalette.WindowText))

    def _speech(self, painter, start, end, top, high, strong, weak):
        left, right, at = self.x(start), self.x(end), self.x(self.shown)
        room = QRectF(left, top, right - left, high)
        painter.setBrush(weak)
        painter.drawRoundedRect(room, 2.5, 2.5)
        if at > left:
            painter.save()
            painter.setClipRect(QRectF(left, top, at - left, high), Qt.IntersectClip)
            painter.setBrush(strong)
            painter.drawRoundedRect(room, 2.5, 2.5)
            painter.restore()

    def _flag(self, painter, label, bottom):
        (row, text, place, x), palette = label, self.palette()
        odd, back = tone(palette, "odd"), palette.color(QPalette.Window)
        main = row == self.selected or bool(self.holds and self.holds[0] == row)
        over = row == self.over
        tag, stem = QPainterPath(), QPainterPath()      # one shape, so that nothing of the stem shows behind the tag
        tag.addRoundedRect(place, 3, 3)
        stem.addRect(QRectF(x - 1, place.center().y(), 2, bottom - place.center().y()))
        painter.setPen(Qt.NoPen)
        painter.setBrush((odd.lighter(108) if over else odd) if main else mix(odd, back, 0.6 if over else 0.4))
        painter.drawPath(tag.united(stem))
        metrics = QFontMetricsF(painter.font())
        self._write(painter, text, place.center().x(), place.center().y() + (metrics.ascent() - metrics.descent()) / 2,
                    QColor(Qt.black if is_dark(palette) else Qt.white) if main else palette.color(QPalette.WindowText))


class ChapterLabel(QWidget):
    """The chapter that the tools next to it are about, with the colour of its flag."""

    def __init__(self):
        super().__init__()
        self.start, self.name = None, ""
        self.setFixedHeight(ToolButton.HIGH)
        self.setMinimumWidth(110)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def show_chapter(self, start, name):
        """None for start if it has no time yet. Without a name too, there is no chapter, or several are selected."""
        self.start, self.name = start, " ".join(name.split())
        self.update()

    def paintEvent(self, event):
        painter, palette = QPainter(self), self.palette()
        painter.setRenderHint(QPainter.Antialiasing)
        if self.start is None and not self.name:
            painter.setPen(faint(palette, 0.6))
            painter.drawText(self.rect(), Qt.AlignVCenter | Qt.AlignLeft, "Select a chapter to change it")
            return
        middle, metrics = self.height() / 2, QFontMetricsF(self.font())
        paint_icon(painter, "flag", QRectF(0, middle - 8, 16, 16), tone(palette, "odd"), 1.8)
        time = "No time yet" if self.start is None else exact(self.start)
        wide = metrics.horizontalAdvance(time)
        name = metrics.elidedText(self.name or "Without a title", Qt.ElideRight, self.width() - 22 - wide - 10)
        base = middle + metrics.capHeight() / 2
        painter.setPen(palette.color(QPalette.WindowText))
        painter.drawText(QPointF(22, base), name)
        painter.setPen(faint(palette, 0.6))
        painter.drawText(QPointF(22 + metrics.horizontalAdvance(name) + 8, base), time)
