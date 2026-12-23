"""The light and the dark theme, and the button that switches between them."""

import sys

from PySide6.QtCore import QEvent, QObject, QPointF, QSize, Qt
from PySide6.QtGui import QGuiApplication, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QToolButton

from drawing import draw

SYSTEM = "Windows" if sys.platform == "win32" else "the system"
TEXTS = {"auto": f"follows {SYSTEM}", "light": "light", "dark": "dark"}
SCHEMES = {"auto": Qt.ColorScheme.Unknown, "light": Qt.ColorScheme.Light,
           "dark": Qt.ColorScheme.Dark}


def use(name):
    """Change the theme of the whole app at once."""
    QGuiApplication.styleHints().setColorScheme(SCHEMES.get(name, SCHEMES["auto"]))


class _Follower(QObject):
    def __init__(self, widget, update):
        super().__init__(widget)
        self.update, self.busy = update, False
        widget.installEventFilter(self)

    def eventFilter(self, widget, event):
        if event.type() == QEvent.PaletteChange and not self.busy:
            self.busy = True        # update can change the palette itself
            try:
                self.update()
            finally:
                self.busy = False
        return False


def follow(widget, update):
    """Call update now, and again whenever the colours of the widget change."""
    follower = _Follower(widget, update)
    follower.busy = True
    update()
    follower.busy = False


def _icon(name, color):
    middle = QPointF(16, 16)

    def paint(painter):
        moon = QPainterPath()
        moon.addEllipse(middle, 11, 11)
        bite = QPainterPath()
        bite.addEllipse(QPointF(21, 12), 9.5, 9.5)
        if name == "dark":
            painter.fillPath(moon.subtracted(bite), color)
            return
        if name == "light":
            painter.setBrush(color)
            painter.drawEllipse(middle, 5.5, 5.5)
        else:                       # half of a sun and half of a full moon
            painter.drawEllipse(middle, 6.5, 6.5)
            half = QPainterPath()
            half.moveTo(16, 9.5)
            half.arcTo(9.5, 9.5, 13, 13, 90, -180)
            half.closeSubpath()
            painter.fillPath(half, color)
        painter.setPen(QPen(color, 2.5, Qt.SolidLine, Qt.RoundCap))
        for turn in range(8):
            if name == "light" or 3 <= turn <= 5 or turn in (2, 6):
                painter.save()
                painter.translate(middle)
                painter.rotate(45 * turn)
                painter.drawLine(QPointF(10, 0), QPointF(12.5, 0))
                painter.restore()
    return draw(color, paint)


class ThemeButton(QToolButton):
    def __init__(self, store):
        super().__init__(autoRaise=True)
        self.store = store
        self.name = store.value("Window/theme", "auto", str)
        if self.name not in TEXTS:
            self.name = "auto"
        self.setIconSize(QSize(20, 20))
        self.clicked.connect(self._next)
        follow(self, self._show)

    def _following(self):
        names = list(TEXTS)
        return names[(names.index(self.name) + 1) % len(names)]

    def _next(self):
        self.name = self._following()
        self.store.setValue("Window/theme", self.name)
        use(self.name)
        self._show()

    def _show(self):
        self.setIcon(_icon(self.name, self.palette().color(QPalette.PlaceholderText)))
        after = self._following()
        self.setAccessibleName(f"Theme: {TEXTS[self.name]}")
        self.setToolTip(f"Theme: {TEXTS[self.name]}. Click for "
                        f"{f'one that {TEXTS[after]}' if after == 'auto' else after}.")
