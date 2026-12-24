"""Windows that can only be seen once they are in their place and drawn.

Windows shows a new window at once: first where it was made, and empty until the app has drawn it. That is a flash of a frame
or of something white. So it is hidden for that time, in a way that the window itself does not notice.
"""

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QEvent, QObject, Qt, QTimer

LONGEST = 250       # milliseconds after which it can be seen in any case


def cloak(handle, hidden):
    """Whether Windows leaves this window out of the picture on the screen."""
    value, dwm = ctypes.c_int(hidden), ctypes.windll.dwmapi
    if not hidden:
        for _ in range(2):      # what was painted is on the window only after the next pictures of the screen
            dwm.DwmFlush()
    dwm.DwmSetWindowAttribute(ctypes.c_void_p(handle), 13, ctypes.byref(value), 4)     # DWMWA_CLOAK


def room(handle):
    """The width and height inside the window in real pixels, as Windows knows them, or None."""
    rect = wintypes.RECT()
    there = ctypes.windll.user32.GetClientRect(ctypes.c_void_p(handle), ctypes.byref(rect))
    return (rect.right, rect.bottom) if there else None


class Curtain(QObject):
    """One does it for all windows that are given to add()."""

    def __init__(self, hide=cloak if sys.platform == "win32" else None, room=room if sys.platform == "win32" else None):
        super().__init__()
        self.hide, self.room, self.hidden = hide, room, {}      # window: its handle

    def add(self, window):
        if self.hide:
            window.installEventFilter(self)     # a second time changes nothing

    def eventFilter(self, window, event):
        if event.type() == QEvent.Show and not event.spontaneous():
            self._close(window)
        elif event.type() == QEvent.Paint and window in self.hidden and self._is_whole(window):
            # What is painted now is on the window when the app gets to its next task.
            QTimer.singleShot(0, window, lambda: self._open(window))
        elif event.type() == QEvent.Hide:
            self._open(window)
        return False

    def _close(self, window):
        # The file windows of Windows itself have no window here.
        if window in self.hidden or not window.windowHandle() or window.testAttribute(Qt.WA_DontShowOnScreen):
            return
        self.hidden[window] = int(window.winId())
        self.hide(self.hidden[window], True)
        QTimer.singleShot(LONGEST, window, lambda: self._open(window))

    def _is_whole(self, window):
        """Not if Windows has already made it larger and the app does not know that yet, as when it opens maximized."""
        there, scale = self.room and self.room(self.hidden[window]), window.devicePixelRatioF()
        return not there or all(abs(real - size * scale) < 2 for real, size in zip(there, window.size().toTuple()))

    def _open(self, window):
        if handle := self.hidden.pop(window, None):
            self.hide(handle, False)
