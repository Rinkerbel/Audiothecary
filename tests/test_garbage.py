"""Threads may not touch objects of Qt that the window deletes, and may not delete them."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = '''
import faulthandler, gc, sys, threading, time, weakref
faulthandler.enable()
from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication
from converter.window import garbage
qt = QApplication([])
if sys.argv[1] == "app":
    garbage.start(qt)
where, stop = set(), threading.Event()
gc.callbacks.append(lambda phase, about: where.add(threading.current_thread() is threading.main_thread()))

class Circle:
    def __init__(self):
        self.me = self

def busy():
    while not stop.is_set():
        for _ in range(1000):
            Circle()
        time.sleep(0.001)

for _ in range(3):
    threading.Thread(target=busy, daemon=True).start()
made, ends = [], time.monotonic() + 3
while time.monotonic() < ends:
    thing = QObject()
    thing.timer, thing.me = QTimer(thing, interval=1), thing
    thing.timer.start()
    made.append(weakref.ref(thing))
    del thing
    qt.processEvents()
stop.set()
time.sleep(0.1)
print("ended", "elsewhere" if False in where else "here", sum(one() is None for one in made) > len(made) / 2)
'''


CLOSING = '''
import gc, sys, threading, time
gc.disable()
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Signal
from converter.window.work import Message
qt = QCoreApplication([])

class Asker(QObject):
    signal = Signal(object)
    def __init__(self, window):
        super().__init__(window)
        self.message = Message(self)
        for one in self.signal, self.message:
            one.connect(self.answered)
    def answered(self, answer):
        pass

def work(asker, begin):
    begin.wait()
    for _ in range(30):
        try:
            (asker.message if sys.argv[1] == "app" else asker.signal).emit({})
        except RuntimeError:
            return

ends = time.monotonic() + 4
while time.monotonic() < ends:
    window, begin = QObject(), threading.Event()
    threads = [threading.Thread(target=work, args=(Asker(window), begin)) for _ in range(8)]
    for thread in threads:
        thread.start()
    begin.set()
    qt.processEvents()
    window.deleteLater()
    qt.sendPostedEvents(None, QEvent.DeferredDelete)
    for thread in threads:
        while thread.is_alive():
            qt.processEvents()
print("ended")
'''


def run(how, script=SCRIPT):
    root = Path(__file__).parents[1]
    return subprocess.run([sys.executable, "-c", script, how], capture_output=True, text=True, timeout=120, cwd=root,
                          env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(root)})


def test_only_the_window_cleans_up():
    done = run("app")
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["ended", "here", "True"]


def test_python_itself_does_it_anywhere():
    """Otherwise the test above would say nothing."""
    done = run("python")
    assert done.returncode or "elsewhere" in done.stdout


def test_messages_for_a_window_that_is_closing():
    done = run("app", CLOSING)
    assert done.returncode == 0 and "ended" in done.stdout, done.stderr


@pytest.mark.parametrize("quiet, waited, whole", [(True, 0, True), (False, 0, False), (False, 100, True)])
def test_everything_waits_for_a_quiet_moment(monkeypatch, quiet, waited, whole):
    from converter.window import garbage
    done = []
    monkeypatch.setattr(garbage.gc, "get_count", lambda: (0, 0, 10 ** 6))
    monkeypatch.setattr(garbage.gc, "collect", lambda *which: done.append(which))
    monkeypatch.setattr(garbage, "_is_quiet", lambda: quiet)
    monkeypatch.setattr(garbage._Whole, "after", 0)
    monkeypatch.setattr(garbage._Whole, "waiting", garbage.time.monotonic() - waited if waited else None)
    garbage.look()
    assert done == ([()] if whole else [])
