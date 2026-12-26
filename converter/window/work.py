"""Runs what takes long outside the window, and gives the answer to it."""

import inspect
import threading
import time
import weakref
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import shiboken6
from PySide6.QtCore import QCoreApplication, QObject, Qt, Signal

from converter.audio.engine import Cancelled


class _Post(QObject):
    """Brings messages from threads to the thread of the windows. There is one, and it is never deleted."""
    sent = Signal(object, object)

    def __init__(self):
        super().__init__()
        self.sent.connect(self._arrived, Qt.QueuedConnection)

    def _arrived(self, message, values):
        message.deliver(values)


_post = _Post()


def deliver():
    """Everything that threads have sent until now."""
    QCoreApplication.sendPostedEvents(_post)


class Message:
    """Like a signal, but any thread can send it at any moment, also while the window that it is for is being closed.

    With a signal of the window itself, Qt would look at an object that is deleted at that moment, and the app would end
    without a message.
    """

    def __init__(self, owner):
        """Nothing arrives any more once owner is deleted."""
        self.owner, self.wanted = weakref.ref(owner), []

    def connect(self, wanted):
        self.wanted.append(weakref.WeakMethod(wanted) if inspect.ismethod(wanted) else lambda: wanted)

    def emit(self, *values):
        if threading.current_thread() is threading.main_thread():
            self.deliver(values)
        else:
            _post.sent.emit(self, values)

    def deliver(self, values):
        for wanted in list(self.wanted):
            owner = self.owner()
            if owner is not None and shiboken6.isValid(owner) and (call := wanted()):
                call(*values)


class Work(QObject):
    """Runs one thing at a time in a thread and gives the answer to the window."""

    def __init__(self, parent):
        super().__init__(parent)
        self.ready, self.share = Message(self), Message(self)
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
                signal.emit(number, *values)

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


def ahead(job, things, at_once):
    """The futures of job(thing), in the order of the things. So many run at the same time, and only a few more wait."""
    with ThreadPoolExecutor(at_once) as pool:
        begun = deque()
        try:
            for thing in things:
                begun.append(pool.submit(job, thing))
                if len(begun) > 2 * at_once:
                    yield begun.popleft()
            while begun:
                yield begun.popleft()
        finally:
            for one in begun:
                one.cancel()


class Soon(QObject):
    """Asks something of the disk in a thread, and waits so shortly for the answer that nobody notices.

    A fast disk answers in that time, and then everything is as if it had been asked here. A slow one answers later.
    Only the newest question counts, so one that waits for another is replaced.
    """
    PATIENCE = 0.05         # seconds. Less than what a person sees as waiting.

    def __init__(self, parent):
        super().__init__(parent)
        self.ready = Message(self)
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
            self.ready.emit(one)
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
