"""The progress of a run outside of the window: on the taskbar icon of Windows and in the title."""

import ctypes
import sys
import time

NOTHING, UNKNOWN, NORMAL, ERROR = 0, 1, 2, 4         # the states of ITaskbarList3
OFTEN = 0.25                                         # seconds between two changes at least


class _GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16),
                ("d", ctypes.c_ubyte * 8)]


class Taskbar:
    """ITaskbarList3 of Windows, which has no other way to it in Qt 6."""

    def __init__(self):
        ole = ctypes.OleDLL("ole32")                # raises OSError when a call fails
        kind, wanted = _GUID(), _GUID()
        ole.CLSIDFromString(ctypes.c_wchar_p("{56FDF344-FD6D-11D0-958A-006097C9A090}"), ctypes.byref(kind))
        ole.CLSIDFromString(ctypes.c_wchar_p("{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}"), ctypes.byref(wanted))
        self.pointer = ctypes.c_void_p()
        ole.CoCreateInstance(ctypes.byref(kind), None, 1, ctypes.byref(wanted), ctypes.byref(self.pointer))
        self._call(3)                               # HrInit

    def _call(self, number, *args):
        """Call a method by its place in the interface."""
        methods = ctypes.cast(self.pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        method = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *(type(arg) for arg in args))
        method(methods[number])(self.pointer, *args)

    def show(self, window, state, percent):
        window = ctypes.c_void_p(window)
        self._call(10, window, ctypes.c_int(state))
        if state in (NORMAL, ERROR):
            self._call(9, window, ctypes.c_ulonglong(percent), ctypes.c_ulonglong(100))


class RunProgress:
    """Shows the share of a run for a window. taskbar makes the object for it, or is None."""

    def __init__(self, window, name, log, taskbar=Taskbar if sys.platform == "win32" else None):
        self.window, self.name, self.log = window, name, log
        self.make, self.taskbar = taskbar, None
        self.shown, self.changed = (NOTHING, 0), 0.0
        # Windows says with this when the icon is there, also after a restart of Explorer.
        self.created = (ctypes.windll.user32.RegisterWindowMessageW("TaskbarButtonCreated")
                        if sys.platform == "win32" else 0)

    def show(self, share, failed=False):
        """share is from 0 to 1. Red once a book has failed."""
        percent = int(share * 100)
        state = (ERROR, max(percent, 1)) if failed else (NORMAL, percent) if percent else (UNKNOWN, 0)
        now = time.monotonic()
        if state == self.shown or state[0] == self.shown[0] and now - self.changed < OFTEN:
            return
        self.changed = now
        self._put(state)
        self.window.setWindowTitle(f"{percent}% - {self.name}" if percent else self.name)

    def finish(self, failed=False):
        """After the run. A red bar stays until the user comes to the window."""
        self.window.setWindowTitle(self.name)
        self._put((ERROR, 100) if failed and not self.window.isActiveWindow() else (NOTHING, 0))

    def clear(self):
        if self.shown != (NOTHING, 0):
            self._put((NOTHING, 0))

    def again(self):
        """The icon is a new one, so it shows nothing yet."""
        if self.shown != (NOTHING, 0):
            self._put(self.shown)

    def _put(self, state):
        self.shown = state
        if not self.make:
            return
        try:
            self.taskbar = self.taskbar or self.make()
            self.taskbar.show(int(self.window.winId()), *state)
        except (OSError, AttributeError) as error:
            self.make = None            # not worth trying again
            self.log(f"The taskbar cannot show the progress: {error}")
