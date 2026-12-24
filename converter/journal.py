"""Writes to the log from anywhere in the app: from any window, from other threads, and without the main window.

The log never gets keys, tokens, cookies or what is in settings.ini.
"""

import logging
import queue
import re
import threading
import time

write = None        # the main window puts its own here: write(text, debug)
_hidden = set()
_SECRET = re.compile(r"(?i)([?&][^=&]*(?:key|token|secret|auth|pass|sign|session)[^=&]*=)[^&]*")


def say(text, debug=False):
    """debug is for what only the debug log has."""
    if write:
        try:
            write(text, debug)
        except RuntimeError:
            pass            # the window is gone


def short(text, most=100):
    """One line of at most this length."""
    text = " ".join(str(text).split())
    return text if len(text) <= most else text[:most - 1] + "…"


def listed(names, most=10):
    """Such as "A, B and 3 more"."""
    names = [short(name) for name in names]
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def books(count):
    return f"{count} book{'' if count == 1 else 's'}"


def hide(texts):
    """These are keys, so they never get into the log, whoever writes them."""
    _hidden.update(text for text in texts if text and len(text) > 5)


def clean(text):
    for secret in sorted(_hidden, key=len, reverse=True):
        text = text.replace(secret, "…")
    return text


def address(text):
    """An address without what nobody may see."""
    return short(_SECRET.sub(r"\1…", re.sub(r"//[^/@]*@", "//", clean(text))), 300)


class Writer:
    """Gives lines to a logging handler in the background, so that a slow or full disk never holds up the app."""

    def __init__(self, handler):
        self.handler, self.lines, self.thread = handler, queue.Queue(20_000), None
        self.baseFilename = handler.baseFilename

    def write(self, line):
        try:
            self.lines.put_nowait(logging.makeLogRecord({"msg": line}))
        except queue.Full:
            return
        if self.thread is None:
            self.thread = threading.Thread(target=self._work, daemon=True)
            self.thread.start()

    def _work(self):
        while (record := self.lines.get()) is not None:
            try:
                self.handler.handle(record)
            except Exception:       # the lines after it may work again
                pass
            self.lines.task_done()
        self.lines.task_done()

    def flush(self, seconds=2):
        """Wait until everything is written, but not for ever."""
        end = time.monotonic() + seconds
        while self.lines.unfinished_tasks and time.monotonic() < end:
            time.sleep(0.002)

    def close(self):
        self.flush()
        if self.thread:
            self.lines.put(None)
            self.thread.join(1)
            self.thread = None
        self.handler.close()
