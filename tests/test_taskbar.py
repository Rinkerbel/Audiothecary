"""The progress on the taskbar icon and in the title, with a taskbar that only remembers."""

import sys

import pytest

from converter.audio import engine
from converter.window import app, taskbar
from converter.window.taskbar import ERROR, NORMAL, NOTHING, UNKNOWN, RunProgress
from test_app import drop, wait, window  # noqa: F401  (fixture)
from test_engine import TOOLS, cover, m4b  # noqa: F401  (fixtures)


class Fake:
    def __init__(self):
        self.calls = []

    def show(self, window, state, percent):
        self.calls.append((state, percent))


class Shown:
    active, title = False, ""

    def winId(self):
        return 5

    def isActiveWindow(self):
        return self.active

    def setWindowTitle(self, title):
        self.title = title


@pytest.fixture
def made(monkeypatch):
    monkeypatch.setattr(taskbar, "OFTEN", 0)
    bar, shown = Fake(), Shown()
    return bar, shown, RunProgress(shown, "App", print, lambda: bar)


def test_states(made):
    bar, shown, progress = made
    progress.show(0)
    assert shown.title == "App"
    for share in (0.2, 0.201, 0.42):                # the same percent is not sent again
        progress.show(share)
    assert bar.calls == [(UNKNOWN, 0), (NORMAL, 20), (NORMAL, 42)] and shown.title == "42% - App"
    progress.show(0.42, failed=True)
    progress.again()                                # Explorer started again
    assert bar.calls[3:] == [(ERROR, 42)] * 2
    progress.finish(failed=True)
    assert bar.calls[-1] == (ERROR, 100) and shown.title == "App"
    progress.clear()                                # the user came to the window
    assert bar.calls[-1] == (NOTHING, 0)
    count = len(bar.calls)
    progress.clear()
    progress.again()
    assert len(bar.calls) == count
    shown.active = True
    progress.show(0.5)
    progress.finish(failed=True)
    assert bar.calls[-1] == (NOTHING, 0)


def test_not_too_often(made, monkeypatch):
    bar, _, progress = made
    monkeypatch.setattr(taskbar, "OFTEN", 100)
    for share in (0.1, 0.2, 0.3):
        progress.show(share)
    progress.show(0.3, failed=True)                 # another color does not wait
    assert bar.calls == [(NORMAL, 10), (ERROR, 30)]


def test_without_a_taskbar(capsys):
    def broken():
        raise OSError("no such class")
    shown = Shown()
    for make, said in ((broken, 1), (None, 0)):
        progress = RunProgress(shown, "App", print, make)
        progress.show(0.2)
        progress.show(0.9, failed=True)
        progress.finish()
        assert capsys.readouterr().out.count("no such class") == said and shown.title == "App"


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows has it")
def test_the_real_object():
    """Windows takes the calls. The window does not exist, so nothing can be seen."""
    taskbar.ctypes.windll.ole32.CoInitialize(None)          # the app gets this from Qt
    real = taskbar.Taskbar()
    try:
        real.show(0, NORMAL, 50)
    except OSError:
        pass            # it may refuse a window that is not there


def test_a_run(window, m4b, monkeypatch):  # noqa: F811
    monkeypatch.setattr(taskbar, "OFTEN", 0)
    bar, titles, flashed = Fake(), [], []
    window.outside.make, window.outside.taskbar = (lambda: bar), None
    real = window.setWindowTitle
    monkeypatch.setattr(window, "setWindowTitle", lambda text: titles.append(text) or real(text))
    monkeypatch.setattr(app.QApplication, "alert", lambda *args: flashed.append(args))
    monkeypatch.setattr(window, "isActiveWindow", lambda: False)
    drop(window, m4b)
    window.start_button.click()
    wait(lambda: not window.running)
    assert bar.calls[0][0] == UNKNOWN and (NORMAL, 100) in bar.calls and bar.calls[-1] == (NOTHING, 0)
    assert "100% - " + app.NAME in titles and window.windowTitle() == app.NAME and len(flashed) == 1

    def broken(*args):
        raise engine.ConversionError("no room")
    monkeypatch.setattr(engine, "_write_tags", broken)
    window.replace.setChecked(True)
    window.start_button.click()
    wait(lambda: not window.running)
    assert window.rows[0].status == "Failed" and bar.calls[-1] == (ERROR, 100)
    window.event(app.QEvent(app.QEvent.WindowActivate))
    assert bar.calls[-1] == (NOTHING, 0)
