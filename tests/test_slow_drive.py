"""Books on a slow drive: the window goes on, says what it does, and can be told to stop."""

import builtins
import os
import re
import shutil
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication

from converter.audio import engine
from converter.window import work
from converter.window.app import Adding
from test_app import cell, drop, wait, window  # noqa: F401  (fixture)
from test_engine import cover, m4b  # noqa: F401  (fixture)

disk = SimpleNamespace()
LONGEST = 0.1       # seconds that the window may stand still


@pytest.fixture
def slow(tmp_path, monkeypatch):
    """A folder in which everything that asks the disk takes half a second. Says what was asked by the window itself."""
    folder = tmp_path / "slow"
    folder.mkdir()
    disk.asked, disk.on, disk.wait, disk.count = [], True, 0.5, 0
    window_thread = threading.get_ident()

    def slowly(where, name):
        usual = getattr(where, name)

        def asks(path, *more, **given):
            if disk.on and isinstance(path, (str, os.PathLike)) and str(folder).lower() in str(path).lower():
                if threading.get_ident() == window_thread:
                    disk.asked.append(f"{name} {path}")
                disk.count += 1
                time.sleep(disk.wait)
            return usual(path, *more, **given)
        monkeypatch.setattr(where, name, asks)
    for name in ("resolve", "stat", "exists", "is_file", "is_dir", "iterdir", "open", "read_bytes"):
        slowly(Path, name)
    for name in ("isfile", "exists", "isdir", "samefile", "realpath", "getsize"):
        slowly(os.path, name)
    for name in ("stat", "scandir", "listdir"):
        slowly(os, name)
    slowly(builtins, "open")
    usual = engine._run

    def run(command, *more, **given):
        if disk.on and any(str(folder).lower() in str(part).lower() for part in command):
            time.sleep(disk.wait)
        return usual(command, *more, **given)
    monkeypatch.setattr(engine, "_run", run)
    monkeypatch.setattr(work.Soon, "PATIENCE", 0.05)
    yield folder
    disk.on = False


class Pulse:
    """Measures the longest time that the window did not answer."""

    def __init__(self):
        self.timer, self.last, self.longest = QTimer(interval=5), time.perf_counter(), 0
        self.timer.timeout.connect(self._beat)
        self.timer.start()

    def _beat(self):
        now = time.perf_counter()
        self.longest, self.last = max(self.longest, now - self.last), now

    def start(self):
        QApplication.processEvents()
        self.longest, self.last = 0, time.perf_counter()

    def check(self):
        self._beat()
        assert not disk.asked, disk.asked
        # Other tests run at the same time, so a single long step says little. What asks the disk takes 0.5.
        assert self.longest < (LONGEST if "PYTEST_XDIST_WORKER" not in os.environ else 0.45), self.longest


def test_from_the_drop_to_the_row(window, m4b, slow, monkeypatch):  # noqa: F811
    books = slow_books(slow, m4b, 6)            # more than are read at the same time
    said, pulse = set(), Pulse()
    window.show()
    pulse.start()
    began = time.perf_counter()
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(slow))])
    window.dropEvent(QDropEvent(QPointF(5, 5), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier))
    assert time.perf_counter() - began < 0.4 and not window.left.text()
    height = window.height()

    def ready():
        said.add(window.left.text())
        return not window.reading and not window.checking and not window.targets.busy
    wait(ready)
    assert any(text.startswith("Looking for audiobooks") for text in said)
    assert any(re.match(r"Reading [2-6] of 6: b[1-5]", text) for text in said), said
    assert not window.left.text() and window.cancel_adding.isHidden()
    wait(lambda: not window.total.isVisible())
    assert window.height() == height
    assert len(window.rows) == len(books) and window.output.text() == str(slow / "Converted")
    # Everything that somebody does with them afterwards.
    window.table.selectRow(1)
    window.table.sortByColumn(0, window.table.horizontalHeader().sortIndicatorOrder())
    window.rows[0].book.set("title", "Else")
    window._edited(window.rows[:1])
    window.checked = 0
    QApplication.sendEvent(window, QEvent(QEvent.WindowActivate))
    window._book_menu()
    window._cover_menu()
    window._remove_selected()
    window.undo()
    wait(ready)
    window.replace.click()
    window.save_to(engine.NEXT_TO)
    wait(ready)
    pulse.check()
    assert disk.count > 20


def slow_books(folder, source, count):
    disk.on = False
    books = [Path(shutil.copy(source, folder / f"b{n}.m4b")) for n in range(count)]
    disk.on = True
    return books


def test_cancel_keeps_what_was_read(window, m4b, slow):  # noqa: F811
    slow_books(slow, m4b, 5)
    disk.wait = 0.2
    window.add_paths([str(slow)])
    wait(lambda: len(window.rows) == 1 and window.cancel_adding.isVisible())
    window.cancel_adding.click()
    began = time.monotonic()
    wait(lambda: not window.reading)
    assert time.monotonic() - began < 4 and 1 <= len(window.rows) < 5
    assert window.left.text().startswith("Cancelled. ") and window.left.text().endswith("added.")
    assert window.cancel_adding.isHidden()
    window.add_paths([str(slow)])       # the rest
    disk.wait = 0
    wait(lambda: not window.reading)
    assert len(window.rows) == 5


def test_two_drops_are_counted_together(window, m4b, slow):  # noqa: F811
    books = slow_books(slow, m4b, 2)
    disk.wait = 0.2
    window.add_paths([str(books[0])])
    window.add_paths([str(books[1])])
    seen = set()

    def ready():
        seen.add(window.left.text())
        return not window.reading
    wait(ready)
    assert any(" of 2: " in text for text in seen), seen
    assert len(window.rows) == 2


def test_something_quick_is_not_shown(window, m4b):  # noqa: F811
    window.adding_soon.setInterval(60_000)
    seen = set()
    window.left.setText("Before")
    window.add_paths([str(m4b)])
    wait(lambda: seen.add(window.left.text()) or not window.reading)
    assert seen == {"Before"} and "Reading" not in window.count.text()


def test_converting_from_a_slow_drive(window, m4b, slow, tmp_path):  # noqa: F811
    slow_books(slow, m4b, 1)
    disk.wait = 0.2
    window.output.setText(str(tmp_path / "out"))
    drop(window, slow)
    wait(lambda: not window.targets.busy)
    pulse = Pulse()
    pulse.start()
    window.start_button.click()
    assert window.running or window.left.text() == "Looking at the files…"
    wait(lambda: window.running)
    wait(lambda: not window.running)
    pulse.check()
    assert window.rows[0].status == "Done", window.rows[0].detail


def test_what_it_says():
    adding = Adding(searching=1)
    assert adding.text() == "Looking for audiobooks… 0 found"
    adding.found = 12
    adding.done, adding.name, adding.searching = 2, "a.m4b", 0
    assert adding.text() == "Reading 3 of 12: a.m4b"


def test_only_the_newest_question_counts(window):  # noqa: F811
    soon, go, got = work.Soon(window), threading.Event(), []
    soon.PATIENCE = 0.01
    soon.ask(lambda: go.wait(5), lambda *_: got.append("old"))
    for number in range(3):
        soon.ask(lambda number=number: number, lambda result, _: got.append(result))
    assert soon.busy and not got
    go.set()
    wait(lambda: got)
    assert got == [2] and not soon.busy


@pytest.mark.parametrize("size", [9, 12, 16])
def test_the_line_at_the_bottom(window, size):  # noqa: F811
    """Nothing in the window moves when it comes, changes or goes, and it stays for a moment."""
    line, font = window.left, window.font()
    font.setPointSize(size)
    window.setFont(font)
    line.setFont(font)
    QApplication.processEvents()
    window.resize(max(1180, window.minimumSizeHint().width()), 900)

    def places():
        QApplication.processEvents()
        assert line.cancel.height() == line.height() >= line.line.fontMetrics().height()
        return [(widget.mapTo(window, widget.rect().topLeft()).toTuple(), widget.size().toTuple())
                for widget in (window, window.books, window.summary, line, window.start_button)]
    idle = places()
    if size == 9:
        above, below = window.summary.mapTo(window, window.summary.rect().bottomLeft()).y(), idle[-1][0][1]
        assert 24 <= below - above <= 34        # the text of the row above is not as high as its buttons
    line.setText("Reading 3 of 12: " + "a long name " * 60)
    line.show_parts([(2, 12)], False)
    line.cancel.show()
    assert places() == idle and line.bar.isVisible() and not line.percent.isVisible()
    assert line.text().startswith("Reading 3") and line.line.toolTip()
    line.setText("Copying 1 of 2: b")
    line.show_parts([(2, 12)])
    assert places() == idle and line.percent.isVisible()
    line.cancel.hide()
    line.setText("1 of 2 books finished")       # converting
    line.show_parts([(2, 12), (3, 12)])
    assert places() == idle
    line.setText("")
    line.show_parts([])
    assert not line.text() and line.bar.isVisible()     # not for the blink of an eye
    line.setText("Reading 4 of 12: b")
    line.show_parts([(3, 12)], False)
    assert not line.later.isActive()
    line.setText("")
    line.show_parts([])
    wait(lambda: not line.bar.isVisible())
    assert places() == idle and not line.line.text()
    line.setText("What came of it. " * 40)
    assert places() == idle and not line.bar.isVisible() and line.line.toolTip()


def test_a_long_start_says_so(window, monkeypatch):  # noqa: F811
    go = threading.Event()
    monkeypatch.setattr(window.list, "load", lambda: go.wait(20) and ([], 0))
    window.loading_soon.setInterval(10)
    window.restore_list()
    wait(lambda: window.left.text() == "Loading the list…")
    assert window.count.text() == "0 books"
    go.set()
    wait(lambda: not window.reading)
    assert not window.left.text()
