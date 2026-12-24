"""Runs what takes long outside the window, and gives the answer to it."""

import threading

from PySide6.QtCore import QObject, Signal

from converter.audio.engine import Cancelled


class Work(QObject):
    """Runs one thing at a time in a thread and gives the answer to the window."""
    ready = Signal(int, object, object)
    share = Signal(int, float)

    def __init__(self, parent):
        super().__init__(parent)
        self.number, self.stopped, self.then = 0, threading.Event(), None
        self.ready.connect(self._answered)

    @property
    def busy(self):
        return self.then is not None

    def start(self, job, then):
        """job(stopped, progress) runs in the thread, then(result, problem) here."""
        self.stop()
        self.number += 1
        number, stopped, self.then = self.number, threading.Event(), then
        self.stopped = stopped

        def tell(signal, *values):
            if not stopped.is_set():
                try:
                    signal.emit(number, *values)
                except RuntimeError:
                    pass            # the window is gone

        def work():
            result = problem = None
            try:
                result = job(stopped, lambda share: tell(self.share, share))
            except Cancelled:
                return
            except Exception as error:
                problem = error
            tell(self.ready, result, problem)
        threading.Thread(target=work, daemon=True).start()

    def _answered(self, number, result, problem):
        if number == self.number and self.then:
            then, self.then = self.then, None
            then(result, problem)

    def stop(self):
        self.stopped.set()
        self.then = None
