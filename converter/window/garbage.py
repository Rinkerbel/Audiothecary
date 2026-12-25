"""Cleans up in the thread of the windows only.

Python looks for objects that only point to each other in whichever thread happens to make new ones. If it finds a timer or
another object of Qt there, that is deleted while the windows may be using it, which can end the whole app without a
message. So it does not do that by itself any more, and a timer of the window does.
"""

import gc
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from converter.window.frames import Frames

OFTEN = 50          # milliseconds, so that there is never much to do
SHARE = 0.02        # of the time that looking through everything may take
PATIENCE = 60       # seconds that it waits at most for a moment when nothing moves


class _Whole:
    """When everything was looked through, which can take long enough to see."""
    after = 0.0         # not before this time
    waiting = None      # since when it waits for a quiet moment


def start(qt=None):
    """qt is the QApplication. Without one, look() has to be called from time to time."""
    if gc.isenabled():
        gc.disable()
        gc.freeze()         # what is there now stays, so that it is not looked through again and again
    if qt and not hasattr(qt, "garbage"):
        qt.garbage = QTimer(qt, interval=OFTEN, timeout=look)
        qt.garbage.start()


def _is_quiet():
    return not QApplication.mouseButtons() and time.monotonic() - Frames.moved > 0.2


def look():
    """Clean up if Python would do it now."""
    new, middle, old = (count > limit for count, limit in zip(gc.get_count(), gc.get_threshold()))
    now = time.monotonic()
    if old and now >= _Whole.after:
        _Whole.waiting = _Whole.waiting or now
        if _is_quiet() or now - _Whole.waiting > PATIENCE:
            gc.collect()
            ended = time.monotonic()
            _Whole.after, _Whole.waiting = ended + (ended - now) / SHARE, None
            return
    if middle:
        gc.collect(1)
    elif new:
        gc.collect(0)
