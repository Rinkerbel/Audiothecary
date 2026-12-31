"""Small facts beside each other: an icon, a large value and a bar for each of them."""

from dataclasses import dataclass
from html import escape

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPalette
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from converter.window.look import accent, faint, icon, tone, working
from converter.window.theme import follow
from converter.window.widgets import OneLine, wrap

FULL, SOFT, GREY, ODD = range(4)        # how a part of a bar is coloured


@dataclass(frozen=True)
class Fact:
    icon: str
    name: str
    value: str
    more: str = ""          # beside the value, smaller
    detail: str = ""        # below it
    bar: tuple = ()         # (colour, from, to) with shares of 1
    tip: str = ""
    link: tuple = ()        # (text, address of a page about it, or what to call)

    def __str__(self):
        return f"{self.name}: {' '.join(filter(None, (self.value, self.more)))}. {self.detail}".strip()


class Bar(QWidget):
    def __init__(self):
        super().__init__()
        self.parts = ()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self):
        return QSize(60, 5)

    def show_parts(self, parts):
        self.parts = parts
        self.update()

    def paintEvent(self, _):
        painter, area, colours = QPainter(self), QRectF(self.rect()), {
            FULL: accent(), SOFT: accent(), GREY: faint(self.palette(), 0.55), ODD: tone(self.palette(), "odd")}
        colours[SOFT].setAlphaF(0.35)
        painter.setRenderHint(QPainter.Antialiasing)
        shape = QPainterPath()
        shape.addRoundedRect(area, 2.5, 2.5)
        painter.setClipPath(shape)
        painter.fillRect(area, faint(self.palette(), 0.18))
        for kind, first, last in self.parts:
            if first == last:
                continue
            left = area.width() * max(0, min(1, first))
            # A little is still something.
            painter.fillRect(QRectF(left, 0, max(3, area.width() * max(0, min(1, last)) - left), area.height()), colours[kind])


class _Tile(QFrame):
    def __init__(self, parent, steady):
        super().__init__(parent)        # without that, it would be a window of its own for a moment
        self.fact = None
        self.setObjectName("tile")
        self.setStyleSheet("#tile { background: palette(base); border: 1px solid palette(midlight); border-radius: 6px; }")
        self.picture, self.name, self.value, self.more = QLabel(), QLabel(), QLabel(), QLabel()
        self.detail, self.bar = OneLine() if steady else QLabel(wordWrap=True), Bar()
        self.link = QLabel(openExternalLinks=True, textInteractionFlags=Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
        self.link.linkActivated.connect(lambda _: callable(self.fact.link[1]) and self.fact.link[1]())
        font = self.font()
        font.setPointSizeF(font.pointSizeF() * 1.15)
        font.setBold(True)
        self.value.setFont(font)
        for label in (self.name, self.more, self.detail, self.link):
            small = label.font()
            small.setPointSizeF(small.pointSizeF() * 0.92)
            label.setFont(small)
            label.setForegroundRole(QPalette.PlaceholderText)
        for label in (self.name, self.value, self.more, self.detail):
            label.setTextFormat(Qt.PlainText)
        line = QHBoxLayout()
        line.addWidget(self.value)
        line.addWidget(self.more, 1, Qt.AlignBottom)
        text = QVBoxLayout()
        text.setSpacing(3)
        text.addWidget(self.name)
        text.addLayout(line)
        text.addWidget(self.bar)
        # Beside each other, so that the tile is as high with a link as without one.
        below = QHBoxLayout()
        below.addWidget(self.detail, 1, Qt.AlignTop)
        below.addWidget(self.link, 0, Qt.AlignTop)
        text.addLayout(below)
        text.addStretch()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 12, 8)
        layout.setSpacing(10)
        layout.addWidget(self.picture, 0, Qt.AlignTop)
        layout.addLayout(text, 1)
        follow(self, self._colour)

    def _colour(self):
        if self.fact:
            self.picture.setPixmap(icon(self.fact.icon, accent()).pixmap(24, 24))
            text, address = self.fact.link or ("", "")
            self.link.setOpenExternalLinks(not callable(address))
            text, address = escape(text), "#" if callable(address) else escape(address)
            self.link.setText(f'<a href="{address}" style="color: {working(self.palette()).name()}">{text}</a>')

    def show_fact(self, fact):
        if fact == self.fact:
            return
        self.fact = fact
        self._colour()
        for label, text in ((self.name, fact.name), (self.value, fact.value), (self.more, fact.more),
                            (self.detail, fact.detail)):
            label.setText(text)
        self.detail.setVisible(bool(fact.detail))
        self.link.setVisible(bool(fact.link and fact.link[1]))
        self.bar.setVisible(bool(fact.bar))
        self.bar.show_parts(fact.bar)
        self.setToolTip(wrap(fact.tip))


class Tiles(QWidget):
    """Two beside each other, or more. The last one gets all of the width that is left, and less than a row share it evenly.
    steady is for numbers that change all the time: a longer text is shortened then, because a second line would move all that
    is below."""

    def __init__(self, columns=2, steady=False):
        super().__init__()
        self.steady = steady
        self.tiles, self.count, self.columns = [], 0, columns
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(8)

    @property
    def across(self):
        return max(1, min(self.columns, self.count))

    def _span(self, place):
        """How many columns this one gets."""
        return self.across - place % self.across if place == self.count - 1 else 1

    def _widths(self, least, width):
        """How the grid divides the width: evenly, but a column that needs more than its share takes that from the others, and
        then their texts can need another line."""
        left, widths = width - self.grid.horizontalSpacing() * (self.across - 1), [0] * self.across
        open_ones = sorted(range(self.across), key=lambda column: -least.get(column, 0))
        for done, column in enumerate(open_ones):
            widths[column] = max(least.get(column, 0), left // (self.across - done))
            left -= widths[column]
        return widths

    def keep_room(self, many, width):
        """Every row gets the height that the highest of these lists of facts needs in it, and every column the width, so that
        nothing moves when another list is shown."""
        rows, columns = {}, {}
        for facts in many:
            self.show_facts(facts)
            for place, tile in enumerate(self.tiles[:self.count]):
                tile.ensurePolished()
                tile.layout().activate()    # as long as it is hidden, it would still have the size for other facts
                if self._span(place) == 1:
                    column = place % self.across
                    columns[column] = max(columns.get(column, 0), tile.minimumSizeHint().width())
        for facts in many:
            self.show_facts(facts)
            widths = self._widths(columns, width)
            for place, tile in enumerate(self.tiles[:self.count]):
                row, column, span = place // self.across, place % self.across, self._span(place)
                wide = sum(widths[column:column + span]) + self.grid.horizontalSpacing() * (span - 1)
                tile.layout().activate()
                height = tile.heightForWidth(wide) if tile.hasHeightForWidth() else tile.sizeHint().height()
                rows[row] = max(rows.get(row, 0), height)
        for row in range(self.grid.rowCount()):
            self.grid.setRowMinimumHeight(row, rows.get(row, 0))
        for column in range(self.columns):
            self.grid.setColumnMinimumWidth(column, columns.get(column, 0))

    def show_facts(self, facts):
        while len(self.tiles) < len(facts):
            self.tiles.append(_Tile(self, self.steady))
        if len(facts) != self.count:
            self.count = len(facts)
            for column in range(self.columns):      # an empty one would still take its share of the width
                self.grid.setColumnStretch(column, int(column < self.across))
            for place, tile in enumerate(self.tiles):
                self.grid.removeWidget(tile)
                tile.setVisible(place < self.count)
                if place < self.count:
                    self.grid.addWidget(tile, place // self.across, place % self.across, 1, self._span(place))
        for tile, fact in zip(self.tiles, facts):
            tile.show_fact(fact)
