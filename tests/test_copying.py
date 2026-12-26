"""Several drops from a phone at once. The device is made up: it gives a piece of a file each time that the test allows it."""

import shutil
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from converter.books import copying, phone
from converter.window import app, widgets
from converter.window.widgets import MessageBox
from test_app import wait, window  # noqa: F401  (fixture)
from test_engine import cover, ffmpeg, m4b  # noqa: F401  (fixture)
from test_phone import files


class SlowFile(phone.Found):
    """A file on the device. Its last half waits for go."""

    def __init__(self, source, name, subfolder=Path(), key=None, lost=False):
        super().__init__(name, subfolder, source.stat().st_size, key=key or name)
        self.source, self.lost, self.go, self.reads = source, lost, threading.Event(), 0

    def chunks(self):
        self.reads += 1
        data = self.source.read_bytes()
        yield data[:len(data) // 2]
        while not self.go.wait(0.02):
            yield b""
        if self.lost:
            raise phone.CannotCopy(phone.GONE)
        yield data[len(data) // 2:]


@pytest.fixture
def device(window, m4b, tmp_path, monkeypatch):  # noqa: F811
    """drop(file, …) drops these, and file(name) makes one."""
    folder = tmp_path / "Copies"
    folder.mkdir()
    window.store.setValue("Adding/phone_folder", str(folder))
    window.output.setText(str(tmp_path / "out"))
    window.adding_soon.setInterval(0)

    def file(name, **more):
        """Each has another title and content."""
        source = tmp_path / "device" / f"{name}{len(list(tmp_path.glob('device/*')))}.m4b"
        source.parent.mkdir(exist_ok=True)
        shutil.copyfile(m4b, source)
        with open(source, "ab") as end:
            end.write(b"\0\0\0\x20free" + name.encode().ljust(24))
        return SlowFile(source, f"{name}.m4b", **more)

    def drop(*found, look=None):
        window._bring_over(copying.Drop(look or (lambda _: list(found)), len(found), lambda: [one.name for one in found], True))
    yield SimpleNamespace(file=file, drop=drop, folder=folder)
    window.adding and window.adding.stop.set()
    wait(lambda: not window.reading)


def names(window):  # noqa: F811
    return [row.book.path.stem for row in window.rows]


def says(window, text):  # noqa: F811
    try:
        wait(lambda: window.left.text() == text, 20)
    except AssertionError:
        pytest.fail(f"It says {window.left.text()!r}, not {text!r}")


def test_later_drops_count_at_once(window, device):  # noqa: F811
    a, b, c, d = map(device.file, "ABCD")
    device.drop(a)
    says(window, "Copying 1 of 1: A")
    wait(lambda: window.total_percent.text() == "50%")
    device.drop(b)
    says(window, "Copying 1 of 2: A. Waiting: B")
    device.drop(c, d)
    says(window, "Copying 1 of 4: A. Waiting: B, C and 1 more")
    assert window.left.line.toolTip().count("<br>") >= 2 and "D" in window.left.line.toolTip()
    assert not window.rows and window.total_percent.text() == "50%"     # of this file, so it does not go back
    a.go.set()
    wait(lambda: names(window) == ["A"])        # while the others are still copied
    says(window, "Copying 2 of 4: B. Waiting: C, D")
    for one, there in ((b, "AB"), (c, "ABC"), (d, "ABCD")):
        one.go.set()
        wait(lambda: names(window) == list(there))
    wait(lambda: not window.reading)
    assert names(window) == ["A", "B", "C", "D"] and files(device.folder) == ["A.m4b", "B.m4b", "C.m4b", "D.m4b"]
    assert not window.copies.entries and not window.only_copies.isHidden()


def test_a_device_that_does_not_answer_while_it_copies(window, device):  # noqa: F811
    """What was dropped still counts, by the names that Windows knows."""
    a, b, answer = device.file("A"), device.file("B"), threading.Event()
    device.drop(a)
    says(window, "Copying 1 of 1: A")
    device.drop(b, look=lambda _: answer.wait(20) and [b])
    says(window, "Copying 1 of 2: A. Waiting: B")
    a.go.set()
    b.go.set()
    wait(lambda: names(window) == ["A"])
    answer.set()
    wait(lambda: not window.reading)
    assert names(window) == ["A", "B"]


def cancel(window, monkeypatch, choice):  # noqa: F811
    """Clicks Cancel, and chooses this from the menu. Gives what was in it."""
    offered = []

    def choose(menu, _):
        offered.extend(action.text() for action in menu.actions())
        next(action for action in menu.actions() if action.text() == choice).trigger()
    monkeypatch.setattr(widgets, "open_menu", choose)
    window.cancel_adding.click()
    return offered


def test_skipping_one(window, device, monkeypatch):  # noqa: F811
    a, b = device.file("A"), device.file("B")
    device.drop(a)
    says(window, "Copying 1 of 1: A")
    device.drop(b)
    says(window, "Copying 1 of 2: A. Waiting: B")
    assert cancel(window, monkeypatch, "Skip this one") == ["Skip this one", "Stop all"]
    says(window, "Copying 2 of 2: B")
    assert files(device.folder) != ["A.m4b"]
    b.go.set()
    wait(lambda: not window.reading)
    assert names(window) == ["B"] and files(device.folder) == ["B.m4b"]


def test_stopping_all(window, device, monkeypatch):  # noqa: F811
    a, b, c = map(device.file, "ABC")
    a.go.set()
    device.drop(a, b)
    says(window, "Copying 2 of 2: B")
    device.drop(c)
    says(window, "Copying 2 of 3: B. Waiting: C")
    cancel(window, monkeypatch, "Stop all")
    wait(lambda: not window.reading)
    assert names(window) == ["A"] and files(device.folder) == ["A.m4b"] and not c.reads
    assert window.left.text() == "Cancelled. 1 book was added."
    c.go.set()
    device.drop(c)          # it can be dropped again
    wait(lambda: not window.reading)
    assert names(window) == ["A", "C"]


def test_cancel_with_only_one_has_no_menu(window, device):  # noqa: F811
    device.drop(device.file("A"))
    says(window, "Copying 1 of 1: A")
    window.cancel_adding.click()
    wait(lambda: not window.reading)
    assert not window.rows and not files(device.folder)


def test_the_same_book_twice(window, device):  # noqa: F811
    a, again, b = device.file("A"), device.file("A"), device.file("B")
    device.drop(a)
    says(window, "Copying 1 of 1: A")
    device.drop(again)
    device.drop(b)
    says(window, "Copying 1 of 2: A. Waiting: B")
    a.go.set()
    says(window, "Copying 2 of 2: B")
    device.drop(device.file("A"))           # and when it is complete already
    b.go.set()
    wait(lambda: not window.reading)
    assert names(window) == ["A", "B"] and files(device.folder) == ["A.m4b", "B.m4b"] and not again.reads


def test_an_error_in_the_first(window, device, monkeypatch):  # noqa: F811
    said = []
    monkeypatch.setattr(MessageBox, "warning", lambda *given: said.append(given[2]))
    a, never, b = device.file("A", lost=True), device.file("Never"), device.file("B")
    device.drop(a, never)
    says(window, "Copying 1 of 2: A. Waiting: Never")
    device.drop(b)
    says(window, "Copying 1 of 3: A. Waiting: Never, B")
    a.go.set()
    b.go.set()
    wait(lambda: not window.reading)
    assert names(window) == ["B"] and files(device.folder) == ["B.m4b"] and not never.reads
    assert len(said) == 1 and "A.m4b: " + phone.GONE in said[0] and window.no_direct


def test_the_files_of_a_split_book_wait_for_each_other(window, device, tmp_path, monkeypatch):  # noqa: F811
    def parts(name):
        found = []
        for number in (1, 2, 3):
            path = tmp_path / f"{name}{number}.mp3"
            ffmpeg("-f", "lavfi", "-i", "sine=d=2", "-metadata", f"album={name}", "-metadata", f"track={number}",
                   "-metadata", f"title={name} {number}", path)
            found.append(SlowFile(path, path.name, Path(name)))
        return found
    split, other, last = parts("Split"), parts("Other"), device.file("Last")
    device.drop(*split, *other, last)
    for one in split[:2]:
        one.go.set()
    says(window, "Copying 3 of 7: Split3. Waiting: Other1, Other2 and 2 more")
    assert not window.rows
    split[2].go.set()
    wait(lambda: len(window.rows) == 1)
    assert len(window.rows[0].book.files) == 3
    other[0].go.set()
    says(window, "Copying 5 of 7: Other2. Waiting: Other3, Last")
    wait(lambda: window.adding.done == 4)
    cancel(window, monkeypatch, "Skip this one")        # so the rest of this book says nothing either
    last.go.set()
    wait(lambda: not window.reading)
    assert len(window.rows) == 2 and window.rows[1].book.path.stem == "Last" and not any(one.reads for one in other[2:])


def test_space_for_everything_that_waits(window, device, monkeypatch):  # noqa: F811
    said = []
    monkeypatch.setattr(MessageBox, "warning", lambda *given: said.append(given[2]))
    a, b = device.file("A"), device.file("B")
    monkeypatch.setattr(copying.shutil, "disk_usage", lambda _: SimpleNamespace(free=phone.SPARE + a.size * 1.2))
    device.drop(a)
    says(window, "Copying 1 of 1: A")
    device.drop(b)
    wait(lambda: said)
    assert "not enough space" in said[0] and "with those that wait" in said[0]
    a.go.set()
    wait(lambda: not window.reading)
    assert names(window) == ["A"]


def test_closing_leaves_no_unfinished_copy(window, device):  # noqa: F811
    device.drop(device.file("A"))
    says(window, "Copying 1 of 1: A")
    device.drop(device.file("B"))
    says(window, "Copying 1 of 2: A. Waiting: B")
    wait(lambda: files(device.folder))
    window.close()
    assert not files(device.folder)
    window.reading = 0


def test_a_long_queue_is_cut_at_its_end(window):  # noqa: F811
    entries = [copying.Entry(None, name, copying.WAITING, size=10) for name in ("Now.m4b", *(f"{n} long name " * 9 for n in range(9)))]
    state = copying.State(entries[0], 1, 10, [entry.title for entry in entries[1:]])
    line = window.left
    line.setText(state.text(), state.everything())
    line.show_parts([(1, 2)])
    shown = line.line
    assert shown.text().endswith("and 7 more") and app.QLabel.text(shown).startswith("Copying 1 of 10: Now. Waiting: 0 long")
    assert "8 long name" in shown.toolTip()


@pytest.mark.parametrize("width", [1000, 3440])
def test_the_text_is_beside_its_bar(window, width):  # noqa: F811
    line = window.left
    line.resize(width, line.height())
    places = []
    for text in ("A", "Another one with a long name"):
        line.setText(text)
        line.show_parts([(1, 2)])
        line.cancel.show()
        line.layout().activate()
        places.append([widget.geometry().left() for widget in (line.bar, line.cancel, line.percent, line.line)])
    assert places[0] == places[1] == sorted(places[0])
    assert line.cancel.geometry().left() - line.bar.geometry().right() <= 11
    assert line.line.geometry().left() - line.percent.geometry().right() <= 11
