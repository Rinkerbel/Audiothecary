"""Runs what takes long outside the window, and gives the answer to it."""

import threading
import time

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


class Soon(QObject):
    """Asks something of the disk in a thread, and waits so shortly for the answer that nobody notices.

    A fast disk answers in that time, and then everything is as if it had been asked here. A slow one answers later.
    Only the newest question counts, so one that waits for another is replaced.
    """
    PATIENCE = 0.05         # seconds. Less than what a person sees as waiting.
    ready = Signal(object)

    def __init__(self, parent):
        super().__init__(parent)
        self.asked, self.waiting, self.slow = None, None, False
        self.ready.connect(self._answer)

    @property
    def busy(self):
        return self.asked is not None

    def ask(self, job, then):
        """job() runs in the thread, then(result, problem) here."""
        if self.asked:
            self.waiting = job, then
            return
        self.asked = one = {"then": then, "result": None, "problem": None, "done": threading.Event()}

        def work():
            began = time.monotonic()
            try:
                one["result"] = job()
            except Exception as error:
                one["problem"] = error
            one["took"] = time.monotonic() - began
            one["done"].set()
            try:
                self.ready.emit(one)
            except RuntimeError:
                pass            # the window is gone
        threading.Thread(target=work, daemon=True).start()
        # After a slow answer, the next one is not waited for either.
        if not self.slow and one["done"].wait(self.PATIENCE):
            self._answer(one)
        else:
            self.slow = True

    def _answer(self, one):
        if one is not self.asked:
            return              # it was in time
        self.asked, self.slow = None, one["took"] > self.PATIENCE
        if self.waiting:
            (job, then), self.waiting = self.waiting, None
            self.ask(job, then)
        else:
            one["then"](one["result"], one["problem"])
