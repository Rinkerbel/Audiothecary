"""A program that stands still in any step can be stopped, and leaves nothing behind."""

import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from mutagen.id3 import APIC, ID3
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from converter.audio import engine, joining
from converter.audio.engine import OpusSettings, convert, read_book
from converter.window import app
from test_app import drop, finish, wait, window     # noqa: F401  (a fixture)
from test_engine import TOOLS, cover, digest, m4b     # noqa: F401  (fixtures)
from test_join_window import split_book

# What the command of each step has, and no other one before it.
STEPS = {"measuring": ["null"], "quiet moments": ["s16le"], "encoding": ["libopus"],
         "joining": ["copy", "mp4"], "cover": ["image2pipe"], "checking": ["-show_format", ".part"]}


class Still:
    """In the place of ffmpeg from a certain step on: a program that does and says nothing."""

    def __init__(self, monkeypatch):
        self.real, self.words, self.stuck, self.there = subprocess.Popen, None, [], threading.Event()
        monkeypatch.setattr(engine.subprocess, "Popen", self.start)

    def start(self, command, **more):
        if self.words and all(any(part.endswith(word) for part in command) for word in self.words):
            command = [sys.executable, "-c", "import time; time.sleep(60)"]
            self.stuck.append(self.real(command, **more))
            self.there.set()
            return self.stuck[-1]
        return self.real(command, **more)


@pytest.fixture
def still(monkeypatch, tmp_path):
    (tmp_path / "temp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "temp"))
    return Still(monkeypatch)


def nothing_left(still, tmp_path, *folders):
    # Several can run at once, and the first one that ends is enough for convert. The window waits for all.
    wait(lambda: all(process.poll() is not None for process in still.stuck), 5)
    wait(lambda: not any(folder.exists() and list(folder.iterdir())
                         for folder in (tmp_path / "temp", *folders)), 5)
    assert still.stuck and not engine._running


@pytest.mark.parametrize("step", STEPS)
def test_every_step_of_a_conversion(step, still, cover, tmp_path):  # noqa: F811
    files = split_book(tmp_path / "in", 3)
    for path in files:
        tags = ID3(path)
        tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="", data=cover))
        tags.save()
    book, before = joining.join([read_book(path, TOOLS) for path in files], "each"), [*map(digest, files)]
    stop, out, ended = threading.Event(), tmp_path / "out", []

    def work():
        try:
            convert(book, out / "x.m4b", OpusSettings(), TOOLS, cancelled=stop, parts=2, pool=pool)
        except BaseException as error:
            ended.append(error)
    still.words = STEPS[step]
    with ThreadPoolExecutor(2) as pool:
        running = threading.Thread(target=work)
        running.start()
        assert still.there.wait(30)
        began = time.monotonic()
        stop.set()
        running.join(20)
        took = time.monotonic() - began
        assert not running.is_alive() and isinstance(ended[0], engine.Cancelled), ended
        nothing_left(still, tmp_path, out)
        assert took < 5         # about a quarter of a second, but not on a busy computer
        still.words = None
        convert(book, out / "x.m4b", OpusSettings(), TOOLS, parts=2, pool=pool)
    assert [path.name for path in out.iterdir()] == ["x.m4b"] and [*map(digest, files)] == before


@pytest.mark.parametrize("step", ["encoding", "checking"])
def test_closing_the_window(step, still, window, m4b, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app.MessageBox, "_show", lambda *_: app.MessageBox.Yes)
    before = digest(m4b)
    drop(window, m4b)
    still.words = STEPS[step]
    window.start_button.click()
    wait(still.there.is_set)
    window.close()
    assert not window.isVisible()
    wait(lambda: not window.running, 10)
    nothing_left(still, tmp_path, m4b.parent / engine.OUTPUT_FOLDER)
    assert digest(m4b) == before and window.rows[0].status == "Stopped"


def test_stop_and_start_again_in_place_of_the_original(still, window, m4b, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app.MessageBox, "_show", lambda *_: app.MessageBox.Yes)
    monkeypatch.setattr(app.MessageBox, "choose", lambda *_: 0)
    monkeypatch.setattr(window, "_trash", lambda path: path.unlink() or True)
    before = digest(m4b)
    drop(window, m4b)
    window.save_to(engine.REPLACE)
    still.words = STEPS["checking"]
    window.start_button.click()
    wait(still.there.is_set)
    window.start_button.click()
    assert finish(window) == ["Stopped"]
    assert digest(m4b) == before and [path.name for path in m4b.parent.glob("*.m4b*")] == [m4b.name]
    still.words = None
    window.start_button.click()
    assert finish(window) == ["Done"] and read_book(m4b, TOOLS).codec == "opus"


def test_a_stop_after_the_original_was_replaced(window, m4b, monkeypatch):  # noqa: F811
    """Then the book is done, and the list knows its new file."""
    monkeypatch.setattr(app.MessageBox, "_show", lambda *_: app.MessageBox.Yes)
    monkeypatch.setattr(app.MessageBox, "choose", lambda *_: 0)
    monkeypatch.setattr(window, "_trash", lambda path: path.unlink() or window.stop.set() or True)
    drop(window, m4b)
    window.save_to(engine.REPLACE)
    window.start_button.click()
    assert finish(window) == ["Done"] and window.rows[0].book.codec == "opus"


@pytest.mark.parametrize("own", [True, False])
def test_updating_tags(own, still, m4b, tmp_path):  # noqa: F811
    """New chapters need ffmpeg, in the file itself and in a converted one."""
    book, target = read_book(m4b, TOOLS), m4b
    if not own:
        target = convert(book, tmp_path / "out" / "x.m4b", OpusSettings(), TOOLS)
    before, names = digest(target), sorted(target.parent.iterdir())
    book.set_chapters([(0, "All of it")])
    stop, ended = threading.Event(), []
    still.words = STEPS["joining"]

    def work():
        try:
            tools = TOOLS.until(stop)
            engine.save_tags(book, tools) if own else engine.update_tags(book, target, tools)
        except engine.Cancelled:
            ended.append(True)
    running = threading.Thread(target=work)
    running.start()
    assert still.there.wait(30)
    stop.set()
    running.join(20)
    assert ended and digest(target) == before
    assert sorted(path for path in target.parent.iterdir() if path != tmp_path / "temp") == [
        path for path in names if path != tmp_path / "temp"]
    nothing_left(still, tmp_path)
    still.words = None
    engine.save_tags(book, TOOLS) if own else engine.update_tags(book, target, TOOLS)
    assert [name for _, name in read_book(target, TOOLS).chapters] == ["All of it"]


def test_a_copy_can_be_stopped(tmp_path):
    (tmp_path / "a").write_bytes(b"x" * 9_000_000)
    engine.copy_file(tmp_path / "a", tmp_path / "b", TOOLS)
    assert digest(tmp_path / "a") == digest(tmp_path / "b")
    stop = threading.Event()
    stop.set()
    with pytest.raises(engine.Cancelled):
        engine.copy_file(tmp_path / "a", tmp_path / "c", TOOLS.until(stop))


def test_the_log_says_when_it_stands_still(monkeypatch):
    monkeypatch.setattr(engine, "STILL", 0.7)
    program = ("import time\n"
               "for n, wait in ((5, .1), (5, .1), (65, 2.5), (66, .1), (67, .1)):\n"
               "    print(f'out_time_us={n}000000', 'progress=continue', sep='\\n', flush=True)\n"
               "    end = time.time() + wait\n"
               "    while time.time() < end:\n"
               "        print(f'out_time_us={n}000000', flush=True); time.sleep(.05)\n")
    log, seen = [], []
    engine._execute([sys.executable, "-c", program], TOOLS.until(log=log.append), "Writing a.m4b", seen.append)
    assert len(log) == 2 and seen[-1] == 67, log
    assert log[0].startswith("Writing a.m4b: it has stood still at 00:01:05 since ")
    assert log[1].startswith("Writing a.m4b: it goes on after 00:00:0")
    # Without a position, what counts is the output.
    del log[:]
    engine._execute([sys.executable, "-c", "import time; time.sleep(1.5)"], TOOLS.until(log=log.append), "Reading a")
    assert len(log) == 1 and "Reading a: it has stood still since" in log[0]


def test_looking_for_a_stop_costs_no_time(monkeypatch, m4b):  # noqa: F811
    monkeypatch.setattr(engine, "LOOK", 30)
    began = time.monotonic()
    for _ in range(5):
        read_book(m4b, TOOLS)
    assert time.monotonic() - began < 20


def test_the_app_ends_after_closing_it_while_it_converts(still, window, m4b, monkeypatch):  # noqa: F811
    """The window is hidden until everything has stopped, and nobody could end an app without a window."""
    monkeypatch.setattr(app.MessageBox, "_show", lambda *_: app.MessageBox.Yes)
    drop(window, m4b)
    still.words = STEPS["encoding"]
    window.start_button.click()
    wait(still.there.is_set)
    late = []
    limit = QTimer(singleShot=True, interval=15000, timeout=lambda: (late.append(1), QApplication.exit()))
    limit.start()
    QTimer.singleShot(0, window.close)
    QApplication.exec()
    limit.stop()
    assert not late and not window.running and not window.isVisible()
