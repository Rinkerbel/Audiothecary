"""The light and the dark theme, and the button that switches between them."""

import sys

from PySide6.QtCore import SLOT, QEvent, QObject, QPointF, QSize, Qt, Slot
from PySide6.QtGui import QColor, QGuiApplication, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QApplication, QToolButton

from converter.window.drawing import draw

SYSTEM = "Windows" if sys.platform == "win32" else "the system"
TEXTS = {"auto": f"follows {SYSTEM}", "light": "light", "dark": "dark"}
SCHEMES = {"auto": Qt.ColorScheme.Unknown, "light": Qt.ColorScheme.Light,
           "dark": Qt.ColorScheme.Dark}


def use(name):
    """Change the theme of the whole app at once."""
    wanted = SCHEMES.get(name, SCHEMES["auto"])
    QGuiApplication.styleHints().setColorScheme(wanted)
    if sys.platform not in ("win32", "darwin"):
        _desktop.use(wanted)


def dark_palette():
    """The colours that Qt itself has for its dark theme."""
    palette, role = QPalette(), QPalette.ColorRole
    for roles, color, disabled in (
            ((role.WindowText, role.Text, role.ButtonText), "#f0f0f0", "#828282"),
            ((role.Window, role.Button), "#323232", "#323232"), ((role.Base,), "#242424", "#323232"),
            ((role.AlternateBase,), "#2b2b2b", "#2b2b2b"), ((role.Light, role.BrightText), "#4b4b4b", "#4b4b4b"),
            ((role.Midlight,), "#2a2a2a", "#2a2a2a"), ((role.Mid,), "#262626", "#262626"),
            ((role.Dark,), "#212121", "#bebebe"), ((role.Shadow,), "#191919", "#252525"),
            ((role.Highlight, role.Accent), "#308cc6", "#919191"), ((role.HighlightedText,), "#f0f0f0", "#f0f0f0"),
            ((role.Link,), "#308cc6", "#308cc6"), ((role.LinkVisited,), "#ff00ff", "#ff00ff"),
            ((role.PlaceholderText,), "#80f0f0f0", "#80f0f0f0"),
            ((role.ToolTipBase,), "#ffffdc", "#ffffdc"), ((role.ToolTipText,), "#000000", "#000000")):
        for one in roles:
            palette.setColor(one, QColor(color))
            palette.setColor(QPalette.Disabled, one, QColor(disabled))
    return palette


class _Desktop(QObject):
    """On Linux, Qt only knows the theme of some desktops, such as GNOME. On others, such as COSMIC, it stays light whatever it
    is asked. Then the app takes the colours itself, and asks the desktop in the way that they all have in common."""

    PLACE = ("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.Settings")
    THEME = ("org.freedesktop.appearance", "color-scheme")
    PATIENCE = 1000         # milliseconds, because the window waits for it

    def __init__(self):
        super().__init__()
        self.wanted, self.own, self.listens = SCHEMES["auto"], False, False

    def use(self, wanted):
        self.wanted = wanted
        if self.own:
            QApplication.setPalette(QPalette())         # back to that of the system
            self.own = False
        known = QGuiApplication.styleHints().colorScheme()
        if wanted == SCHEMES["auto"]:
            if known != SCHEMES["auto"]:
                return
            self._listen()
            wanted = self._asked()
        elif known == wanted:
            return
        now = SCHEMES["dark" if QApplication.palette().color(QPalette.Window).lightness() < 128 else "light"]
        if wanted not in (SCHEMES["auto"], now):
            QApplication.setPalette(dark_palette() if wanted == SCHEMES["dark"] else QApplication.style().standardPalette())
            self.own = True

    def _asked(self):
        """What the desktop has now, or auto if it does not say."""
        try:
            from PySide6.QtDBus import QDBus, QDBusConnection, QDBusMessage
        except ImportError:
            return SCHEMES["auto"]
        question = QDBusMessage.createMethodCall(*self.PLACE, "Read")
        question.setArguments(list(self.THEME))
        answer = QDBusConnection.sessionBus().call(question, QDBus.Block, self.PATIENCE)
        value = answer.arguments()[0] if answer.type() == QDBusMessage.ReplyMessage and answer.arguments() else 0
        while hasattr(value, "variant"):        # it is wrapped twice
            value = value.variant()
        return {1: SCHEMES["dark"], 2: SCHEMES["light"]}.get(value, SCHEMES["auto"])

    def _listen(self):
        if self.listens:
            return
        self.listens = True
        try:
            from PySide6.QtDBus import QDBusConnection
        except ImportError:
            return
        QDBusConnection.sessionBus().connect(*self.PLACE, "SettingChanged", self,
                                             SLOT("changed(QString,QString,QDBusVariant)"))

    @Slot(str, str, "QDBusVariant")
    def changed(self, group, key, _):
        if (group, key) == self.THEME and self.wanted == SCHEMES["auto"]:
            self.use(self.wanted)


_desktop = _Desktop()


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
        self.setAccessibleName(f"Theme: {TEXTS[self.name]}")
