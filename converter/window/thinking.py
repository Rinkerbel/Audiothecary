"""What moves while a chatbot is searching: the mortar of the logo with books, pages and letters that fly around it and into it, and a
glow that runs around the box that was asked in. At the end, there is a mark for whether something was found."""

import functools
import math
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QConicalGradient, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF, QRegion, QTransform
from PySide6.QtWidgets import QFrame, QSizePolicy, QWidget

from converter.window import look
from converter.window.frames import Frames, Glide, is_calm

COLORS = ("#d9623a", "#f79a5b", "#ffd9a3", "#5fe0bd", "#17a08f", "#5fe0bd", "#ffd9a3", "#f79a5b")      # copper and what grows on it
SIDE = 48           # pixels
LIGHT = 2.4         # seconds in which the light goes over the text
AWAY, ENDING = 0.42, 1.2        # seconds until the mortar is gone at the end, and until its mark stands still
FLASH = 1.1
STRIPS = 5          # of a page, so that it can curl
SIZE, DOWN = 0.66, 0.20         # of the mortar, in a space that goes from -1 to 1
FAR = 3.4           # from where the space is seen


def _part(value):
    return min(1.0, max(0.0, value))


def _soft(value):
    value = _part(value)
    return value * value * (3 - 2 * value)


def _unit(vector):
    length = math.hypot(*vector) or 1
    return [value / length for value in vector]


def _cross(one, other):
    return (one[1] * other[2] - one[2] * other[1], one[2] * other[0] - one[0] * other[2], one[0] * other[1] - one[1] * other[0])


@functools.lru_cache(512)
def _color(turns, light=0.0):
    """turns goes once through COLORS from 0 to 1. light goes from -1, black, to 1, white."""
    whole = turns % 1 * len(COLORS)
    one, other = QColor(COLORS[int(whole)]), QColor(COLORS[(int(whole) + 1) % len(COLORS)])
    share = whole % 1
    parts = [a + (b - a) * share for a, b in zip(one.getRgb()[:3], other.getRgb()[:3])]
    return QColor(*(round(value + (255 - value) * light if light > 0 else value * (1 + light)) for value in parts))


# ---------------------------------------------------------------- what flies around the mortar and into it

# It is one story with the same sheets from beginning to end, so that everything turns into what comes next: books fall apart into
# pages, those line up as a trail that flows into the mortar, a whirlwind of pages and letters bursts out, each letter melts into
# a page, and the pages gather into books in the air. Only the very first books come out of the mortar.
SHEETS = 16                     # a book has four, two on each side. Those two are one page, except in the trail
GAP = 2 * math.pi / SHEETS      # between two of them in the trail
TURNING = 1.3                   # how far everything turns in a second
LOOP = 24.6                     # seconds
APART, LINED, INTO, OUT, BACK = 3.4, 6.0, 10.6, 16.9, 21.8          # when the first sheet does it, in seconds
CREAM, AQUA = (0.17, 0.06), (0.42, 0.47)        # the front and the back of a sheet


def _mix(one, other, share):
    return [a + (b - a) * share for a, b in zip(one, other)]


class _Sheet:
    """Where a sheet is, how it is turned and how it is bent. Two of them can be mixed."""

    def __init__(self, angle, far, high, along, up, bend, big, tall, tint):
        self.place, self.along, self.up, self.bend, self.look = (angle, far, high), along, up, bend, (big, tall, *tint)

    def mixed(self, other, share):
        if share <= 0 or share >= 1:
            return other if share >= 1 else self
        both = [_mix(getattr(self, name), getattr(other, name), share) for name in ("place", "along", "up", "look")]
        bend = [_mix(one, two, share) for one, two in zip(self.bend, other.bend)]
        (angle, far, high), along, up, (big, tall, *tint) = both
        return _Sheet(angle, far, high, along, up, bend, big, tall, tint)


def _page_bend(roll, now):
    """How far along and how far out each edge between the strips is."""
    shares = [strip / STRIPS for strip in range(STRIPS + 1)]
    return [((share - 0.5) * 1.05, 0.28 * math.sin(share * math.pi + roll) + 0.09 * math.sin(share * 6 - now * 6)) for share in shares]


# How a sheet is turned is told by how much of it goes ahead, up and outwards.

def _in_book(number, now):
    """One half of a book that flaps."""
    book, half, inner = number // 4, 1 if number % 4 < 2 else -1, number % 2
    swing, come = now * 1.3 + book * 2.4, _soft((now - 0.35 * book) / 1.3)
    beat, bend = math.sin(now * 6.5 + book * 1.7) * come + 1.2 * (1 - come), []
    for strip in range(STRIPS + 1):
        share = strip / STRIPS
        bent = 0.30 + 0.62 * beat * (0.55 + 0.45 * share) + (0.28 + 0.22 * inner) * math.sin(share * math.pi)
        bend.append((share * 0.92 * math.cos(bent), half * share * 0.92 * math.sin(bent)))
    return _Sheet(book * 4 * GAP + 1.5 * GAP - 2.4 * (1 - come), 0.06 + 0.58 * come, -0.05 + (0.41 + 0.13 * math.sin(swing)) * come,
                  (0, 0, half), (1, 0.14 * math.cos(swing), 0), bend, 0.31 * come, 0.62, (0.15, 0.04))


def _loose(number, now):
    """Two sheets stay together, or there would be too many pages to see one."""
    pair = number // 2
    roll = now * 1.6 + pair * 1.9
    return _Sheet((pair * 2 + 0.5) * GAP + 0.16 * math.sin(now * 0.9 + pair * 2.1), 0.76 + 0.06 * math.sin(now * 1.1 + pair),
                  0.20 + 0.34 * math.sin(now * 0.8 + pair * 2.4), (1, 0.25 * math.sin(roll * 0.7), 0),
                  (0, 0.85 + 0.35 * math.cos(roll * 0.5), 0.6 * math.sin(roll)), _page_bend(roll, now), 0.29, 0.72, CREAM)


def _in_trail(number, now, since):
    """All of them take the same way: around the mortar, up, and into it from above."""
    way = _part(since / 2.7)
    inside = _soft((way - 0.72) / 0.28)
    angle = number * GAP - 2.6 * way ** 1.6
    return _Sheet(angle, 0.80 - 0.74 * _soft((way - 0.12) / 0.80), 0.16 + 0.44 * _soft(way / 0.70) - 0.66 * inside
                  + 0.07 * math.sin(3 * number * GAP - now * 2) * (1 - _soft(way / 0.4)),
                  (1, 0.35 * math.sin(way * math.pi), 0), (0, 1, 0.40 * math.sin(now * 2.2 - number * 0.7)),
                  _page_bend(0.5 * math.sin(now * 1.5 - number * 0.7), now), 0.26 * (1 - 0.4 * inside) * (1 - _soft((way - 0.93) / 0.07)),
                  0.72, (CREAM[0], AQUA[1]))


def _level(pair, letter):
    """How high a page or letter is in the whirlwind, from 0 to 1. Its neighbors are somewhere else."""
    return 0.25 + 0.05 * ((3, 14, 8, 1, 12, 5, 10, 7) if letter else (10, 2, 13, 6, 0, 11, 4, 15))[pair]


def _whirling(level, at):
    """How far something has turned in the whirlwind. Low ones are faster, but all make whole rounds, so that each ends at its book."""
    slow = LOOP - BACK
    ends = _part((at - BACK) / slow)
    rounds = 2 if level > 0.6 else 3
    return 2 * math.pi * rounds * (min(at, BACK) - OUT + slow * (ends - ends ** 3 + ends ** 4 / 2)) / (BACK - OUT + slow / 2)


def _in_whirl(pair, letter, now, at, wild):
    """A funnel that grows out of the mortar. Every page and letter has a way of its own in it, and tumbles as long as wild is 1."""
    since, level = at - OUT - pair * 0.135, _level(pair, letter)
    own = pair * 2.4 + letter * 1.3
    out = _part(since / 1.3) - 1             # it shoots out, a bit too far, and comes back
    high = level * (1 + 2.6 * out ** 3 + 1.6 * out ** 2)
    roll = now * (2.2 + 0.9 * math.sin(own)) + own
    return _Sheet((pair * 2 + 0.5) * GAP + (3.0 if letter else 1.6) * (pair * 0.618 % 1 - 0.5) + 0.45 * wild * math.sin(now * 1.9 + own)
                  - 2.0 * (high - level) - _whirling(level, at),
                  0.05 + (0.62 + 0.08 * math.sin(now * 2.3 + own * 1.7)) * high ** 1.1, -0.06 + (0.69 + 0.10 * math.sin(now * 1.7 + own * 2.9)) * high,
                  (1, 0.7 * wild * math.sin(roll * 0.8), 0.3 * wild * math.cos(roll)),
                  (0.3 * wild * math.cos(roll * 0.9), 0.9 + 0.3 * wild * math.cos(roll * 0.5), wild * math.sin(roll) + 0.6 * (1 - wild)),
                  _page_bend(roll, now), (0.17 + 0.12 * high) * _soft(since / 0.3), 0.72, (CREAM[0], AQUA[1]))


def _flying(now):
    """All parts of what flies, those at the back first."""
    scene, spin = _Scene(now), -now * TURNING
    for number in range(SHEETS):
        pair, later = number // 2, number // 4 * 0.6            # one book after the other
        at = (now - later) % LOOP + later if now > LOOP else now
        if at < OUT + pair * 0.135:
            sheet = _in_trail(number, now, at - INTO - number * GAP / TURNING)
            if at < LINED + number * 0.1 + 1.7:
                sheet = _loose(number, now).mixed(sheet, _soft((at - LINED - number * 0.1) / 1.7))
            if at < APART + later + 1.5:
                sheet = _in_book(number, now).mixed(sheet, _soft((at - APART - later) / 1.5))
            scene.sheet(sheet, spin)
        else:
            back = _part((at - BACK - later) / (LOOP - BACK))
            sheet, book = _in_whirl(pair, 0, now, at, 1 - _soft(back / 0.55)), _in_book(number, now)
            book.place = book.place[0] - _whirling(_level(pair, 0), at), *book.place[1:]
            page, melted = scene.sheet(sheet.mixed(book, _soft(back)), spin), _soft((at - BACK - later + 0.3) / 1.1)
            if number % 2 and page and melted < 1:
                scene.letter(pair, _in_whirl(pair, 1, now, at, 1), spin, page, _soft((at - BACK - later + 1.0) / 1.5), 1 - melted)
    return sorted(scene.parts, key=lambda part: part[0])


def _around(angle, far, high):
    """The place at this angle, the way ahead there, and outwards."""
    cos, sin = math.cos(angle), math.sin(angle)
    return (cos * far, high, sin * far), (sin, 0.0, -cos), (cos, 0.0, sin)


class _Scene:
    """Collects what is seen at a moment as (how near, corners, color, letter)."""

    def __init__(self, now):
        self.now, self.parts = now, []
        lean, tilt = 0.30 + 0.05 * math.sin(now * 0.6), 0.06 * math.sin(now * 0.5)
        self.turned = math.cos(lean), math.sin(lean), math.cos(tilt), math.sin(tilt)

    def seen(self, x, y, z):
        lean_cos, lean_sin, tilt_cos, tilt_sin = self.turned
        y, z = y * lean_cos - z * lean_sin, y * lean_sin + z * lean_cos
        return x * tilt_cos - y * tilt_sin, x * tilt_sin + y * tilt_cos, z

    def sheet(self, sheet, spin):
        """Returns where a letter on it is: its place, the way it is written, the way up, how big, and how near."""
        big, tall, front, back = sheet.look
        angle, far, high = sheet.place
        middle, ahead, out = _around(angle + spin, far, high)
        x, y, z = self.seen(*middle)
        if z > 0:           # smaller where it would hide the wave on the bowl
            big *= 1 - 0.5 * _soft((0.62 - abs(x)) / 0.3) * _soft((0.05 - y) / 0.2)
        if big < 0.01:
            return None
        along, up = ([ahead[i] * way[0] + (way[1] if i == 1 else 0) + out[i] * way[2] for i in range(3)] for way in (sheet.along, sheet.up))
        along = _unit(along)
        bent = _unit(_cross(along, up))
        up, edges = _cross(bent, along), []
        for far, aside in sheet.bend:
            edge = [middle[i] + (along[i] * far + bent[i] * aside) * big for i in range(3)]
            edges.append([self.seen(*(edge[i] + up[i] * side * tall * big for i in range(3))) for side in (-1, 1)])
        for strip, ((low, high), (next_low, next_high)) in enumerate(zip(edges, edges[1:])):
            facing = _unit(_cross([b - a for a, b in zip(low, next_low)], [b - a for a, b in zip(low, high)]))[2]
            light = -0.30 + 0.52 * abs(facing) + 0.10 * _soft(0.5 + low[2] * 0.62)
            self.parts.append(((low[2] + high[2] + next_low[2] + next_high[2]) / 4, (low, next_low, next_high, high),
                               _color(round(front + 0.07 * strip / STRIPS if facing > 0 else back, 3), round(light, 2)), ""))
            if strip == STRIPS // 2:
                ahead, up = _unit([b - a for a, b in zip(low, next_low)]), _unit([b - a for a, b in zip(low, high)])
                written = [(a + b) / 2 for a, b in zip(low, next_high)], ahead if facing > 0 else [-way for way in ahead], up
        return *written, big * 3.9, max(part[0] for part in self.parts[-STRIPS:]) + 0.001

    def letter(self, pair, sheet, spin, page, landed, clear):
        """A letter that flies like the sheet, or is on the page, or something between the two."""
        angle, far, high = sheet.place
        place, turned = self.seen(*_around(angle + spin, far, high)[0]), math.sin(self.now * 2 + pair) * 0.7
        cos, sin = math.cos(turned), math.sin(turned)
        *turns, (big, near) = (_mix(one, other, landed) for one, other in zip(
            (place, (cos, sin, 0), (-sin, cos, 0), (sheet.look[0] * 4.4, place[2])), (*page[:3], page[3:])))
        color = QColor(_color((0.44, 0.02, 0.48, 0.10)[pair % 4], 0.0))
        color.setAlphaF(clear)
        if big > 0.02:
            self.parts.append((near, (*turns, big), color, "audiothe"[pair]))


def _inside(part):
    _, ((x, y, z), *_), *_ = part
    return y < 0.20 * SIZE - DOWN + 0.10 and math.hypot(x, z) < 0.46


@functools.lru_cache
def _letter(text):
    font = QFont(["Georgia", "DejaVu Serif"], weight=QFont.Bold)
    font.setStyleHint(QFont.Serif)
    font.setPixelSize(100)
    path = QPainterPath()
    path.addText(0, 0, font, text)
    return path.translated(-path.boundingRect().center())


def _paint_parts(painter, parts):
    half = SIDE / 2
    for _, corners, color, letter in parts:
        x, y, z = corners[0]
        scale = FAR / (FAR - z) * half * 0.9
        painter.setBrush(color)
        if letter:
            painter.save()
            painter.setPen(Qt.NoPen)
            painter.translate(half + x * scale, half - y * scale)
            _, ahead, up, big = corners
            big *= scale * 0.0033
            painter.setTransform(QTransform(ahead[0] * big, -ahead[1] * big, -up[0] * big, up[1] * big, 0, 0), True)
            painter.drawPath(_letter(letter))
            painter.restore()
            continue
        shape = QPolygonF()
        for x, y, z in corners:
            scale = FAR / (FAR - z) * half * 0.9
            shape.append(QPointF(half + x * scale, half - y * scale))
        painter.setPen(QPen(color, 0.25))       # or there are fine lines between the strips
        painter.drawPolygon(shape)


# ---------------------------------------------------------------- the mortar

def _bowl():
    path = QPainterPath(QPointF(-0.72, 0.05))
    path.lineTo(0.72, 0.05)
    path.cubicTo(0.72, 0.36, 0.58, 0.60, 0.34, 0.72)
    path.lineTo(0.44, 0.92)
    path.lineTo(-0.44, 0.92)
    path.lineTo(-0.34, 0.72)
    path.cubicTo(-0.58, 0.60, -0.72, 0.36, -0.72, 0.05)
    return path


BOWL = _bowl()


# The bowl, the thick strand of its wave and the thin ones, on a dark ground and on a light one.
MORTAR = {True: ("#23808f", "#d9623a", "#99ddb4"), False: ("#24606c", "#d9623a", "#5fe0bd")}


def _paint_mortar(painter, now, dark):
    """It is on a picture of its own first, because only that can cut the wave off at the edge of the bowl without steps."""
    sharp = painter.device().devicePixelRatioF()
    picture = QImage(round(SIDE * sharp), round(SIDE * sharp), QImage.Format_ARGB32_Premultiplied)
    picture.setDevicePixelRatio(sharp)
    picture.fill(Qt.transparent)
    bowl = QPainter(picture)
    bowl.setRenderHint(QPainter.Antialiasing)
    bowl.translate(SIDE / 2, SIDE / 2 * (1 + 0.9 * DOWN))
    bowl.scale(SIDE / 2 * 0.9 * SIZE, SIDE / 2 * 0.9 * SIZE)
    bowl.setPen(Qt.NoPen)
    body, thick, thin = map(QColor, MORTAR[dark])
    bowl.setBrush(body)
    bowl.drawPath(BOWL)
    bowl.setCompositionMode(QPainter.CompositionMode_SourceAtop)
    bowl.setBrush(Qt.NoBrush)
    for late in (2, 1, 0):      # thin strands that follow a thick one
        wave = QPolygonF([QPointF(x, 0.33 + (0.17 + 0.03 * math.sin(now * 4)) * math.sin(x * 6.6 + now * 4.2 - late * 0.75))
                         for x in (-0.8 + 1.6 * step / 32 for step in range(33))])
        bowl.setPen(QPen(thin if late else thick, 0.055 if late else 0.15))
        bowl.drawPolyline(wave)
    bowl.setCompositionMode(QPainter.CompositionMode_DestinationOver)
    bowl.setPen(Qt.NoPen)
    bowl.setBrush(body)
    bowl.drawRoundedRect(QRectF(-0.84, -0.26, 1.68, 0.24), 0.05, 0.05)
    angle = -now * 3
    far = 0.5 + 0.5 * math.sin(angle)       # the pestle goes around, so it looks shorter at the back
    bowl.translate(math.cos(angle) * 0.30, -0.14)
    bowl.rotate(math.degrees(0.02 - 0.42 * math.cos(angle)))
    bowl.setBrush(thick)
    bowl.drawRoundedRect(QRectF(-0.15, -0.78 + 0.10 * far, 0.30, 0.78 - 0.10 * far), 0.05, 0.05)
    bowl.end()
    painter.drawImage(QPointF(0, 0), picture)


def draw(painter, now, dark):
    now += 0.5 * math.sin(0.7 * now)        # it takes a run and glides, but never comes to a stop
    parts = _flying(now)
    inside = [part for part in parts if _inside(part)]
    others = [part for part in parts if not _inside(part)]
    _paint_parts(painter, [part for part in others if part[0] <= 0])
    painter.save()          # or what is inside would show in the gap below the rim
    painter.setClipRect(QRectF(0, 0, SIDE, SIDE / 2 * (1 + 0.9 * (DOWN - 0.14 * SIZE))), Qt.IntersectClip)
    _paint_parts(painter, inside)
    painter.restore()
    _paint_mortar(painter, now, dark)
    _paint_parts(painter, [part for part in others if part[0] > 0])


# ---------------------------------------------------------------- the end

CHECK, DASH = ((-0.50, 0.04), (-0.14, 0.40), (0.54, -0.38)), ((-0.34, 0), (0.34, 0))


def _paint_mark(painter, points, share, color):
    """The first share of a line through these points."""
    half = SIDE / 2
    lengths = [math.dist(one, other) for one, other in zip(points, points[1:])]
    left, path = share * sum(lengths), QPainterPath(QPointF(half + points[0][0] * half * 0.8, half + points[0][1] * half * 0.8))
    for length, (x, y), (to_x, to_y) in zip(lengths, points, points[1:]):
        part = min(1, left / length)
        if part > 0:
            path.lineTo(half + (x + (to_x - x) * part) * half * 0.8, half + (y + (to_y - y) * part) * half * 0.8)
        left -= length
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(color, half * 0.15, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.drawPath(path)


def draw_end(painter, now, age, found, dark, calm_color):
    """The mortar goes into its own middle, a ring goes out from there, and a mark draws itself. age is since the end began."""
    half, away = SIDE / 2, _soft(age / AWAY)
    if away < 1:
        painter.save()
        painter.setOpacity(1 - away ** 3)
        painter.translate(half, half)
        painter.scale(1 - 0.85 * away * away, 1 - 0.85 * away * away)
        painter.translate(-half, -half)
        draw(painter, now, dark)
        painter.restore()
    ring = _part((age - 0.34) / 0.75)
    if found and 0 < ring < 1:
        painter.save()
        painter.setOpacity((1 - ring) ** 1.5)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(_color(0), half * 0.13 * (1 - ring)))
        wide = half * 0.95 * (1 - (1 - ring) ** 3)
        painter.drawEllipse(QPointF(half, half), wide, wide)
        painter.restore()
    share = 1 - (1 - _part((age - 0.46) / 0.38)) ** 3
    if share > 0:
        _paint_mark(painter, CHECK if found else DASH, share, _color(0.5) if found else calm_color)


class Thinking(QWidget):
    """say() shows it with a text. end() puts a mark there, and hide() takes it away. It stands still for those who asked their
    system for no movement."""

    def __init__(self, font=None):
        super().__init__()
        if font:
            self.setFont(font)
        self.text, self.began, self.ended, self.found = "", 0.0, 0.0, None      # found is None as long as it searches
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.frames = Frames(self, self._next)
        self.hide()

    def sizeHint(self):
        return QSize(SIDE + (10 + self.fontMetrics().horizontalAdvance(self.text) + 2 if self.text else 4), SIDE)

    def say(self, text):
        if self.isHidden() or self.found is not None:
            self.began = time.monotonic()
        self.text, self.found = text, None
        self.setAccessibleName(text)
        self._show()

    def end(self, found):
        """The text is for whoever calls this. The movement is only there if it was still searching."""
        if self.found == found and not self.isHidden():
            return
        searched = self.found is None and not self.isHidden()
        self.ended = time.monotonic() - (0 if searched and not is_calm() else ENDING)
        self.text, self.found = "", found
        self.setAccessibleName("")
        self._show()

    def _show(self):
        self.updateGeometry()
        self.show()
        if not is_calm():
            self.frames.start()
        self.update()

    def _next(self):
        if self.found is not None and time.monotonic() - self.ended > ENDING:
            self.frames.stop()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if not is_calm():
            self.frames.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.frames.stop()

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        now = time.monotonic()
        if self.found is None:
            self.paint_at(painter, now - self.began if self.frames.isActive() else 0.6)
        else:
            draw_end(painter, now - self.began, now - self.ended, self.found, look.is_dark(self.palette()),
                     look.faint(self.palette(), 0.6))

    def paint_at(self, painter, now):
        draw(painter, now, look.is_dark(self.palette()))
        room = QRectF(SIDE + 10, 0, self.width() - SIDE - 10, SIDE)
        dim, bright = look.faint(self.palette(), 0.6), look.faint(self.palette(), 1)
        width = max(room.width(), 1)
        at = room.left() + width * (1.6 * (now % LIGHT) / LIGHT - 0.3)
        light = QLinearGradient(at - 55, 0, at + 55, 0)
        for place, color in ((0, dim), (0.3, QColor(COLORS[0])), (0.5, bright), (0.7, QColor(COLORS[4])), (1, dim)):
            light.setColorAt(place, color)
        painter.setPen(QPen(QBrush(light), 1))
        painter.setFont(self.font())
        painter.drawText(room, int(Qt.AlignLeft | Qt.AlignVCenter | Qt.TextSingleLine), self.text)


class GlowingBox(QFrame):
    """A box with a glow that runs around its edge, from glow(True) to glow(False). flash() lights up the whole edge once."""
    EDGE = 9            # pixels, which its layout has to leave free
    ROUND = 4.5         # seconds for one time around

    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.StyledPanel)
        self.wanted, self.flashed = False, 0.0
        self.strength = Glide(self, self._edge, 500)
        self.frames = Frames(self, self._edge)

    def glow(self, wanted):
        if wanted == self.wanted:
            return
        self.wanted = wanted
        if is_calm():
            self.strength.jump(wanted)
            self._edge()
            return
        self.strength.to(wanted)
        self.frames.start()

    def flash(self):
        if not is_calm():
            self.flashed = time.monotonic()
            self.frames.start()

    def _flash(self):
        """How far the whole edge is lit up now, from 0 to 1."""
        age = time.monotonic() - self.flashed
        return _soft(age / 0.45) * (1 - _soft((age - 0.75) / FLASH)) if age < 0.75 + FLASH else 0.0

    def _edge(self):
        """Only the edge is painted again, because everything else in the box takes much longer."""
        if not self.wanted and not self.strength.now and not self._flash():
            self.frames.stop()
        self.update(QRegion(self.rect()) - QRegion(self.rect().adjusted(self.EDGE, self.EDGE, -self.EDGE, -self.EDGE)))

    def hideEvent(self, event):
        super().hideEvent(event)
        self.frames.stop()

    def showEvent(self, event):
        super().showEvent(event)
        if self.wanted and not is_calm():
            self.frames.start()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.strength.now or self._flash():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            self.paint_glow(painter, time.monotonic() if self.frames.isActive() else 0)

    def paint_glow(self, painter, now):
        flash = self._flash()
        # Around a wide box, a gradient by angle would race along the short sides. So the colours are a square that is made as
        # wide as the box.
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        colors = QConicalGradient(0.5, 0.5, -360 * now / self.ROUND)
        colors.setCoordinateMode(QConicalGradient.ObjectBoundingMode)
        for place in range(17):
            color = QColor(COLORS[place % len(COLORS)])
            # Two bright parts run around, and the rest is faint.
            bright = 0.25 + 0.75 * max(0, math.cos(2 * math.pi * place / 8)) ** 2
            color.setAlphaF(bright + (1 - bright) * flash)
            colors.setColorAt(place / 16, color)
        painter.setBrush(Qt.NoBrush)
        strongest = max(self.strength.now * (0.85 + 0.15 * math.sin(now * 2.6)), flash)
        for width, strength in ((14, 0.07), (9, 0.11), (5, 0.18), (1.8, 1)):
            painter.setOpacity(min(1, strongest * strength * (1 + 0.9 * flash)))
            painter.setPen(QPen(QBrush(colors), width))
            painter.drawRoundedRect(box, 5, 5)


