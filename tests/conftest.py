"""Fixtures for all tests."""

import os
import sys
from pathlib import Path

import pytest
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMainWindow, QMenu, QMessageBox, QWidget

ROOT = Path(__file__).parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

from converter.audio import player
from converter.online import source_files
from converter.books import phone
from converter.window import app, garbage, names_online, sound, widgets, work

garbage.start()
work.Soon.PATIENCE = 30     # other tests run at the same time, and those about slow drives set it themselves
app.Window._usual_places = staticmethod(lambda: [])     # never the real desktop
names_online.possible = lambda *_: False     # never a real chatbot
names_online.make_asker = lambda *_: None
phone.temporary_folders = lambda: []        # that is where the files of the tests are
OWN_COMPUTER = ("", "localhost", "127.0.0.1", "::1", "0.0.0.0", "::")
reached = []        # where the tests wanted to connect to, as text


def _no_real_sites(event, given):
    """Python calls this for everything that it does. Also in threads, whose errors no test would see."""
    if event == "socket.getaddrinfo":
        host = given[0]
    elif event in ("socket.connect", "socket.sendto") and isinstance(given[1], tuple):
        host = given[1][0]
    else:
        return
    host = host.decode() if isinstance(host, bytes) else host or ""
    if host not in OWN_COMPUTER:
        reached.append(f"{host}, in {os.environ.get('PYTEST_CURRENT_TEST', 'no test')}")
        raise OSError(f"Tests may only connect to this computer, not to {host}")


sys.addaudithook(_no_real_sites)


@pytest.fixture(scope="session", autouse=True)
def letters():
    """Without a screen, Qt finds no fonts on Windows. Every letter would be a wide box, and nothing would fit."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if sys.platform != "win32":
        yield
        return
    qt = QApplication.instance() or QApplication([])
    if not QFontDatabase.families():
        for name in ("segoeui", "segoeuib", "segoeuii"):
            QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"], "Fonts", f"{name}.ttf")))
        qt.setFont(QFont("Segoe UI", 9))
    yield


@pytest.fixture(autouse=True)
def no_real_sites():
    """A test that connects to a real site fails, even if the app handles that there is no answer."""
    yield
    if reached:
        places = "\n".join(dict.fromkeys(reached))
        reached.clear()
        pytest.fail("Tests may only connect to this computer. Something wanted to connect to:\n" + places)


@pytest.fixture(autouse=True)
def clean_up():
    """As the app does it, also for tests without windows."""
    garbage.start(QApplication.instance())
    yield
    garbage.start(QApplication.instance())
    garbage.look()


@pytest.fixture(autouse=True)
def no_included_sources(monkeypatch, tmp_path_factory):
    """The windows of the tests only have the sources that a test gives them. test_included_sources.py has the real ones."""
    monkeypatch.setattr(source_files, "INCLUDED", tmp_path_factory.getbasetemp() / "no sources")


@pytest.fixture
def own_modules():
    """Lets a test load sources of its own, and puts the modules of the other tests back."""
    names = lambda: [n for n in sys.modules if n.split(".")[0] == "sources"]
    before, folder = {n: sys.modules[n] for n in names()}, source_files._Finder.folder
    yield
    for name in names():
        del sys.modules[name]
    sys.modules.update(before)
    source_files._Finder.folder = folder


real_questions = {name: getattr(app.Window, name) for name in ("_open_remarks", "_ask_where_to_write")}


@pytest.fixture(autouse=True)
def fewer_questions(monkeypatch):
    """Books that are made up lack a lot, and the app would ask about that before converting any of them. It would also ask
    before each first copy with new tags. test_what_is_left_out.py has the real ones."""
    monkeypatch.setattr(app.Window, "_open_remarks", lambda window: [])
    monkeypatch.setattr(app.Window, "_ask_where_to_write", lambda *_: set())


real_output = app.Window._usual_output


@pytest.fixture(autouse=True)
def usual_output(monkeypatch, tmp_path):
    """Beside the books of most tests, and never the real documents. test_output_folder.py has the real one."""
    monkeypatch.setattr(app.Window, "_documents", staticmethod(lambda: str(tmp_path / "Documents")))
    monkeypatch.setattr(app.Window, "_usual_output", lambda window: str(tmp_path / "in" / "Converted"))


@pytest.fixture(autouse=True)
def silence(monkeypatch):
    """The recordings of the tests are loud noise, which nobody should hear from their speakers."""
    monkeypatch.setattr(sound, "open_sink", lambda: None)
    monkeypatch.setattr(player.Player, "play", lambda *_: pytest.fail("A test plays a clip"))


@pytest.fixture(autouse=True)
def no_loose_parts(monkeypatch):
    """A button that is shown before it has a place in a window is a small white window of its own for a moment."""
    loose, usual = [], QWidget.setVisible

    def set_visible(widget, on):
        code = sys._getframe(1).f_code
        if on and widget.isWindow() and not isinstance(widget, (QDialog, QMainWindow, QMenu)) \
                and Path(code.co_filename).is_relative_to(ROOT / "converter"):
            loose.append(f"{type(widget).__name__} in {code.co_qualname}")
        usual(widget, on)
    monkeypatch.setattr(QWidget, "setVisible", set_visible)
    yield
    if loose:
        pytest.fail("Shown before it was in a window:\n" + "\n".join(loose))


@pytest.fixture(autouse=True)
def no_waiting_windows(monkeypatch):
    """A window that waits for an answer would wait for ever, so it is closed and the test fails.

    A test that expects one replaces these itself.
    """
    opened = []

    def instead_of(name, answer):
        def opens(*given, **_):
            texts = [text for text in given if isinstance(text, str)]
            first = given[0] if given else None
            if not texts and first is not None:
                texts = [getattr(first, part)() for part in ("windowTitle", "text") if hasattr(first, part)]
            opened.append(f"{name}: {type(first).__name__} {' | '.join(texts)}")
            return answer
        return opens

    for kind, name, answer in (
            (QDialog, "exec", 0), (QMessageBox, "exec", 0), (widgets, "open_menu", None),
            (QMessageBox, "question", QMessageBox.No), (QMessageBox, "warning", QMessageBox.Ok),
            (QMessageBox, "information", QMessageBox.Ok), (QMessageBox, "critical", QMessageBox.Ok),
            (QFileDialog, "getOpenFileName", ("", "")), (QFileDialog, "getOpenFileNames", ([], "")),
            (QFileDialog, "getSaveFileName", ("", "")), (QFileDialog, "getExistingDirectory", "")):
        monkeypatch.setattr(kind, name, instead_of(f"{kind.__name__}.{name}", answer))
    # Not question() and the others themselves, so that a call with something missing fails here too.
    monkeypatch.setattr(widgets.MessageBox, "_show", lambda icon, parent, title, text, buttons, default=None: instead_of(
        icon.name.lower(), QMessageBox.No if icon == QMessageBox.Question else QMessageBox.Ok)(parent, title, text))
    yield
    if opened:
        pytest.fail("A window waited for an answer:\n" + "\n".join(opened))
