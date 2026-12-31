"""Books from a phone without a drive letter. There is none here, so the same code gets files of this computer from Windows."""

import ctypes
import errno
import os
import struct
import sys
import shutil
import threading
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent

from converter.audio.engine import Cancelled
from converter.audio import joining
from converter.books import copying, library, phone
from converter.window import app
from converter.window.widgets import MessageBox
from test_app import drop, wait, window  # noqa: F401  (fixture)
from test_engine import TOOLS, cover, digest, m4b  # noqa: F401  (fixture)

on_windows = pytest.mark.skipif(sys.platform != "win32", reason="only Windows shows phones like this")


def listed(folder, own):
    """A Shell IDList Array, as Explorer makes it."""
    places, data = [], b""
    for part in (folder, *own):
        places.append(4 + 4 * (len(own) + 1) + len(data))
        data += part
    return struct.pack(f"<{len(own) + 2}I", len(own), *places) + data


def ids(*paths):
    shell, folder, own = ctypes.windll.shell32, None, []
    shell.ILFindLastID.restype, shell.ILFindLastID.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    for path in paths:
        found = ctypes.c_void_p()
        assert shell.SHParseDisplayName(str(path), None, ctypes.byref(found), 0, None) == 0
        whole, size = ctypes.string_at(found, shell.ILGetSize(found)), shell.ILFindLastID(found) - found.value
        folder = whole[:size] + b"\0\0"
        own.append(whole[size:])
        shell.ILFree(found)
    return listed(folder, own)


def in_thread(data, folder, tell=lambda *_: None, go_on=lambda: None):
    """Everything in this data as one drop, in a thread. Gives the paths, and what went wrong as text."""
    queue, paths = copying.Queue(), []
    drop = copying.Drop(lambda go_on: phone.look(data, go_on), phone.count(data), lambda: phone.names(data), True, phone.connected)
    drop.folder = str(folder)
    drop.known.set()

    def news(_):
        if state := queue.state():
            tell(state.number, state.count, state.entry.name, state.entry.done, state.entry.size)
    queue.changed = news
    thread = threading.Thread(target=drop.run, args=(queue, go_on, lambda group, entry, path: path and paths.append(path)))
    thread.start()
    thread.join()
    assert not queue.entries
    return paths, "\n".join(drop.problems)


@pytest.fixture
def device(tmp_path):
    """A folder with books, as they would be on a phone."""
    folder = tmp_path / "device"
    (folder / "Tales" / "CD 1").mkdir(parents=True)
    (folder / "one.m4b").write_bytes(os.urandom(3_500_000))
    (folder / "Tales" / "CD 1" / "a.mp3").write_bytes(b"a" * 5000)
    (folder / "Tales" / "CD 1" / "notes.txt").write_bytes(b"no book")
    return folder


def files(folder):
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file())


@on_windows
def test_files_and_folders(device, tmp_path):
    before = {path: path.read_bytes() for path in device.rglob("*") if path.is_file()}
    heard, out, data = [], tmp_path / "out", ids(device / "one.m4b", device / "Tales")
    assert not phone.is_away(data)          # these have a path
    paths, problem = in_thread(data, out, lambda *how_far: heard.append(how_far))
    assert not problem and files(out) == [os.path.join("Tales", "CD 1", "a.mp3"), "one.m4b"]
    assert paths == [out / "one.m4b", out / "Tales" / "CD 1" / "a.mp3"]
    assert (out / "one.m4b").read_bytes() == before[device / "one.m4b"]
    assert (1, 2, "one.m4b", 0, 3_500_000) in heard and (1, 2, "one.m4b", 3_500_000, 3_500_000) in heard
    assert before == {path: path.read_bytes() for path in device.rglob("*") if path.is_file()}
    # Again: the same content is not kept twice, and another file is never replaced.
    assert in_thread(data, out)[0] == paths and len(files(out)) == 2
    (out / "one.m4b").write_bytes(b"mine")
    paths, _ = in_thread(data, out)
    assert paths[0].name == "one (2).m4b" and (out / "one.m4b").read_bytes() == b"mine"


@on_windows
def test_cancel_removes_only_the_unfinished_copy(device, tmp_path):
    out, done = tmp_path / "out", []
    out.mkdir()
    (out / "mine.m4b").write_bytes(b"mine")

    def go_on():
        if done and done[-1][0] == 2:
            raise Cancelled()
    paths, problem = in_thread(ids(device / "Tales", device / "one.m4b"), out, lambda *how: how[3] and done.append(how), go_on)
    assert [path.name for path in paths] == ["a.mp3"] and not problem
    assert files(out) == [os.path.join("Tales", "CD 1", "a.mp3"), "mine.m4b"]


@on_windows
def test_what_can_go_wrong(device, tmp_path, monkeypatch):
    data, out = ids(device / "one.m4b"), tmp_path / "out"
    with monkeypatch.context() as patch:
        patch.setattr(copying.shutil, "disk_usage", lambda _: SimpleNamespace(free=1000))
        assert "not enough space" in in_thread(data, out)[1]
    with monkeypatch.context() as patch:            # another program filled the disk in the meantime
        def full(*_):
            raise OSError(errno.ENOSPC, "No space left on device")
        patch.setattr(phone, "memoryview", full, raising=False)
        paths, problem = in_thread(data, out)
        assert not paths and problem == "one.m4b: No space left on device" and not files(out)
    with monkeypatch.context() as patch:            # the cable was pulled out: an error, or just no more bytes
        usual, count = phone._Com.read, []

        def lost(self, buffer):
            count.append(1)
            if len(count) > 1:
                phone._check(-2147024875)
            return usual(self, buffer)
        patch.setattr(phone._Com, "read", lost)
        assert phone.GONE in in_thread(data, out)[1] and not files(out)
        patch.setattr(phone._Com, "read", lambda self, buffer: 0)
        assert phone.GONE in in_thread(data, out)[1] and not files(out)
    (device / "one.m4b").unlink()
    assert in_thread(data, out)[1] and not files(out)
    for broken in (b"", b"\1", b"\xff" * 40, struct.pack("<III", 1, 900, 900)):
        assert not phone.is_away(broken) and in_thread(broken, out)[0] == []


def test_names_that_windows_does_not_allow():
    assert [phone._clean(name) for name in ("a:b?.m4b", "../x.m4b", "con.m4b", "..", "a. ")] == [
        "a_b_.m4b", ".._x.m4b", "_con.m4b", "_", "a"]


def dropped(window, data):  # noqa: F811
    enter = QDragEnterEvent(QPoint(5, 5), Qt.CopyAction | Qt.MoveAction, data, Qt.LeftButton, Qt.NoModifier)
    enter.setDropAction(Qt.MoveAction)
    enter.ignore()
    window.dragEnterEvent(enter)
    assert enter.isAccepted() and enter.dropAction() == Qt.CopyAction       # a phone would lose its file by a move
    event = QDropEvent(QPointF(5, 5), Qt.CopyAction | Qt.MoveAction, data, Qt.LeftButton, Qt.NoModifier)
    window.dropEvent(event)
    assert event.dropAction() == Qt.CopyAction


@on_windows
def test_a_drop_in_the_window(window, m4b, tmp_path, monkeypatch):  # noqa: F811
    before, asked, data = digest(m4b), [], QMimeData()
    data.setData(phone.FORMAT, ids(m4b))
    monkeypatch.setattr(phone, "is_away", lambda _: True)       # as if it had no path
    monkeypatch.setattr(app.Window, "_ask_phone_folder", lambda _, usual, direct: asked.append(usual) or str(tmp_path / "From phone"))
    monkeypatch.setattr(window, "_usual_places", lambda: [str(tmp_path / "Desktop"), str(tmp_path)])      # there is no desktop
    dropped(window, data)
    wait(lambda: window.rows and not window.reading)
    assert window.rows[0].book.path == tmp_path / "From phone" / m4b.name and asked == [str(tmp_path / "Copied books")]
    assert digest(m4b) == before == digest(window.rows[0].book.path)
    assert window.only_copies.text.text() == (
        f"The app cannot change files on the phone or media device. You work on copies in {tmp_path / 'From phone'}. "
        "Copy them back when you are done.") and not window.only_copies.isHidden()
    window._show_details()
    shown = window.info.values["File"]
    assert "Copy from a phone or media device: " in shown.tip[1] and "You work on copies in" in shown.tip[0]
    window._clear()
    dropped(window, data)               # it is not asked twice
    wait(lambda: window.rows and not window.reading)
    assert len(asked) == 1 and len(files(tmp_path / "From phone")) == 1


@on_windows
def test_cancel_in_the_window(window, m4b, tmp_path, monkeypatch):  # noqa: F811
    window.store.setValue("Adding/phone_folder", str(tmp_path / "to"))
    (tmp_path / "to").mkdir()
    usual, waiting = phone._Com.read, threading.Event()

    def slow(self, buffer):
        waiting.wait(5)
        return usual(self, buffer)
    monkeypatch.setattr(phone._Com, "read", slow)
    window.adding_soon.setInterval(0)
    window._from_phone(ids(m4b))
    wait(lambda: window.left.text().startswith("Copying 1 of 1: " + m4b.stem))
    window.cancel_adding.click()
    waiting.set()
    wait(lambda: not window.reading)
    assert not window.rows and not files(tmp_path / "to") and window.left.text().startswith("Cancelled.")


@on_windows
def test_files_that_windows_does_not_give(window, tmp_path, monkeypatch, m4b):  # noqa: F811
    said, data = [], QMimeData()
    monkeypatch.setattr(MessageBox, "information", lambda *given: said.append(given[2]))
    data.setData(phone.VIRTUAL, b"\0" * 4)
    dropped(window, data)
    wait(lambda: said)
    assert "Copy them to this computer first" in said[0] and not window.rows


# ---------------------------------------------------------------- the folder for temporary files

@pytest.fixture
def temp(window, tmp_path, monkeypatch):  # noqa: F811
    """A folder for temporary files. What is brought to a folder that stays goes to "From phone"."""
    folder = tmp_path / "Local" / "Temp"
    folder.mkdir(parents=True)
    monkeypatch.setattr(phone, "temporary_folders", lambda: [str(folder)])
    monkeypatch.setattr(app.Window, "_ask_phone_folder", lambda *_: str(tmp_path / "From phone"))
    return folder


def test_which_places_are_temporary(tmp_path, monkeypatch):
    monkeypatch.setattr(phone, "temporary_folders", lambda: [str(tmp_path / "Temp")])
    assert phone.looks_temporary(tmp_path / "Temp" / "a" / "b.m4b") and phone.looks_temporary(tmp_path / "Temp")
    assert not phone.looks_temporary(tmp_path / "Temporary" / "b.m4b") and not phone.looks_temporary(tmp_path)


@on_windows
def test_short_names(tmp_path, monkeypatch):
    folder = tmp_path / "A long name with spaces"
    folder.mkdir()
    (folder / "a.m4b").write_bytes(b"book")
    short = ctypes.create_unicode_buffer(500)
    ctypes.windll.kernel32.GetShortPathNameW(str(folder), short, 500)
    for known, given in ((str(folder), short.value), (short.value, str(folder))):
        monkeypatch.setattr(phone, "temporary_folders", lambda known=known: [known])
        rest, found, gone = phone.hold([os.path.join(given, "a.m4b")])
        assert not rest and not gone and len(found) == 1
        phone.release(found)
    assert files(folder) == ["a.m4b"]


def test_a_temporary_file_that_is_deleted_right_after_the_drop(window, m4b, temp, tmp_path, monkeypatch):  # noqa: F811
    before = digest(m4b)
    dropped_file = temp / m4b.name
    shutil.copyfile(m4b, dropped_file)

    def ask(*_):
        assert not dropped_file.exists()        # it is gone long before the answer
        return str(tmp_path / "From phone")
    monkeypatch.setattr(app.Window, "_ask_phone_folder", ask)
    window.output.setText(str(temp / "Converted"))
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(dropped_file))])
    window.dropEvent(QDropEvent(QPointF(5, 5), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier))
    wait(lambda: files(temp) != [m4b.name] or window.rows)
    dropped_file.unlink()                       # as Explorer does
    wait(lambda: not window.reading)
    kept = tmp_path / "From phone" / m4b.name
    assert [row.book.path for row in window.rows] == [kept] and digest(kept) == before and not files(temp)
    assert window.output.text() == str(tmp_path / "in" / "Converted")
    assert str(tmp_path / "From phone") in window.only_copies.text.text()
    # The same file again is the same book, and another one with its name does not replace it.
    window.only_copies.hide()
    shutil.copyfile(m4b, dropped_file)
    drop(window, dropped_file)
    assert len(window.rows) == 1 and files(kept.parent) == [m4b.name]
    dropped_file.write_bytes(m4b.read_bytes() + b"\0" * 8)
    drop(window, dropped_file)
    assert files(kept.parent) == [f"{m4b.stem} (2).m4b", m4b.name] and digest(kept) == before
    window.library_work.submit(int).result()
    assert not [one for one in window.library.known() if phone.looks_temporary(one.record.place)]


def test_without_links_the_file_is_copied(window, m4b, temp, tmp_path, monkeypatch):  # noqa: F811
    folder = temp / "Tales"
    folder.mkdir()
    shutil.copyfile(m4b, folder / "a.m4b")
    (folder / "cover.jpg").write_bytes(b"picture")

    def no_link(*_):
        raise OSError(errno.EXDEV, "another disk")
    monkeypatch.setattr(phone.os, "link", no_link)
    drop(window, folder)
    assert files(tmp_path / "From phone") == [os.path.join("Tales", "a.m4b"), os.path.join("Tales", "cover.jpg")]
    assert len(window.rows) == 1 and digest(window.rows[0].book.path) == digest(m4b) and files(temp)


def test_nothing_is_added_without_a_folder(window, m4b, temp, tmp_path, monkeypatch):  # noqa: F811
    said = []
    shutil.copyfile(m4b, temp / "a.m4b")
    # While somebody thinks about the question, the line at the bottom shows what is going on.
    monkeypatch.setattr(app.Window, "_ask_phone_folder", lambda here, *_: here._show_adding_now() or "")
    drop(window, temp / "a.m4b")
    assert not window.rows and files(temp) == ["a.m4b"] and "Nothing was copied" in window.left.text()
    monkeypatch.setattr(MessageBox, "warning", lambda *given: said.append(given[2]))
    drop(window, temp / "gone.m4b")
    assert "gone already" in said[0] and not window.rows
    monkeypatch.setattr(app.Window, "_ask_phone_folder", lambda *_: str(temp / "From phone"))
    drop(window, temp / "a.m4b")
    assert "for temporary files" in said[1] and not window.rows and files(temp) == ["a.m4b"]


def test_other_files_stay_where_they_are(window, m4b, temp):  # noqa: F811
    drop(window, m4b)
    assert window.rows[0].book.path == m4b and window.only_copies.isHidden()


def start_again(window, monkeypatch):  # noqa: F811
    """The app with the same data folder, as after an earlier version."""
    window._save_list()
    window.library_work.submit(int).result()
    window.library.finish()
    window.closing.set()
    again = app.Window(window.store)
    again.show()
    again.restore_list()
    wait(lambda: not again.restoring and not again.reading and not again.checking)
    again.library_work.submit(int).result()
    return again


def close(window):  # noqa: F811
    window.closing.set()
    window.deleteLater()


@pytest.fixture
def from_before(window, m4b, temp, monkeypatch):  # noqa: F811
    """The list has an edited book and a joined one in the temporary folder, as an earlier version left them."""
    book, folder = temp / "book.m4b", temp / "Two parts"
    shutil.copyfile(m4b, book)
    folder.mkdir()
    for name in "ab":
        shutil.copyfile(m4b, folder / f"{name}.m4b")
    with monkeypatch.context() as patch:
        patch.setattr(phone, "temporary_folders", lambda: [])
        drop(window, book)
        window.rows[0].book.set("title", "My title")
        window.rows[0].book.set_chapters([(0, "One"), (1, "Two"), (2, "Three")])
        window._edited([window.rows[0]])
        drop(window, folder)
        window.table.select_rows(window.rows[1:])
        joined = joining.join([row.book for row in window.rows[1:]])
        window._exchange(window.rows[1:], [joined], "joining 2 files", lambda: window.joins.join(joined))
        joined.set("title", "Both")
        window._edited([window.rows[1]])
        window.output.setText(str(temp / "Converted"))
        window.library_work.submit(int).result()
    return book


def test_books_in_the_list_are_moved_with_their_edits(window, from_before, temp, tmp_path, monkeypatch):  # noqa: F811
    again = start_again(window, monkeypatch)
    single, joined = [row.book for row in again.rows]
    stays = tmp_path / "From phone"
    assert single.path == stays / "book.m4b" and (single.title, len(single.chapters)) == ("My title", 3)
    assert joined.title == "Both" and [path.parent.parent for path in joined.originals] == [stays] * 2
    assert again.output.text() == str(tmp_path / "in" / "Converted") and not again.only_copies.isHidden()
    assert not [path for path in files(temp) if "audiothecary" in path] and from_before.exists()
    for name in ("edits.json", "joined.json"):
        text = (again.library.file.parent / name).read_text(encoding="utf-8").casefold()
        assert "from phone" in text and str(temp).casefold().replace("\\", "\\\\") not in text
    known = again.library.known()
    assert {one.record.title for one in known if one.how == library.EDITED} == {"My title", "Both"}
    assert not [one for one in known if phone.looks_temporary(one.record.place)]
    close(again)
    last = start_again(again, monkeypatch)      # and it stays like that
    assert [row.book.title for row in last.rows] == ["My title", "Both"] and last.rows[0].book.path == single.path
    close(last)


def test_edits_of_a_book_whose_file_is_gone_stay_known(window, m4b, from_before, tmp_path, monkeypatch):  # noqa: F811
    from_before.unlink()
    again = start_again(window, monkeypatch)
    gone = next(row for row in again.rows if row.book.title == "My title")
    assert gone.status == app.MISSING and gone.book.path == from_before
    again._take_out([gone])
    close(again)
    last = start_again(again, monkeypatch)
    [known] = [one for one in last.library.known() if one.record.title == "My title"]
    assert known.how == library.EDITED and [name for _, name in last.library.complete(known).record.chapters] == [
        "One", "Two", "Three"]
    other = tmp_path / "elsewhere" / "book.m4b"
    other.parent.mkdir()
    shutil.copyfile(m4b, other)
    drop(last, other)
    wait(lambda: not last.looking.busy)
    assert last.offered and last.offered[0].known.record.title == "My title"
    close(last)


def test_what_is_said_about_copies(window, m4b, temp, tmp_path, monkeypatch):  # noqa: F811
    shutil.copyfile(m4b, temp / "a.m4b")
    drop(window, temp / "a.m4b")
    row, window.job = window.rows[0], [(window.rows[0], None, True)]
    assert window._about_copy(row.book)[0] == "Copy from a phone, media device or another program"
    window.updating = True
    window._finished(row, "Done", "Saved.")
    window.updating = False
    assert row.detail == ("Saved. The app cannot change the file where it came from, a phone, media device or another program. "
                          "Copy this one back when you are done.")
    window._finished(row, "Done", "Saved.")
    assert row.detail == "Saved."               # the converted file is another one
    window.save_to(app.engine.REPLACE)
    window._note("Adding/direct_copies", row.book.path)
    window._finished(row, "Done", "Saved.")
    assert row.detail == ("Saved. The app cannot change files on the phone or media device. "
                          "Copy this one back when you are done.")
    window.store.setValue("Adding/phone_folder", str(tmp_path / "another"))     # and after another folder was chosen
    again = app.Window(window.store)
    assert again._about_copy(row.book)[0] == "Copy from a phone or media device"
    close(again)
    drop(window, m4b)
    assert window._about_copy(window.rows[1].book) is None


@pytest.mark.parametrize("direct, begins", [
    (True, "The app cannot change files on a phone or media device. It works on a copy on this computer.\n\nCopy them to X"),
    (False, "These files come from a phone, media device or another program, and the app cannot change them there. It works")])
def test_the_question(window, monkeypatch, direct, begins):  # noqa: F811
    asked = []
    monkeypatch.setattr(MessageBox, "exec", lambda box: asked.append(box.text()))
    assert window._ask_phone_folder("X", direct) == "" and asked[0].startswith(begins)
    assert "You can change this later, after adding books from there." in asked[0]


def test_another_folder_for_copies(window, m4b, temp, tmp_path, monkeypatch):  # noqa: F811
    """Only new copies go there, and those from before are still known as copies."""
    first, second, said = tmp_path / "From phone", tmp_path / "Books", []
    assert not window._copies_folder()
    shutil.copyfile(m4b, temp / "a.m4b")
    drop(window, temp / "a.m4b")
    assert window._copies_folder() == str(first) and not window.change_copies.isHidden()
    second.mkdir()
    shutil.copyfile(m4b, second / "mine.m4b")
    monkeypatch.setattr(MessageBox, "warning", lambda *given: said.append(given[2]))
    monkeypatch.setattr(app.QFileDialog, "getExistingDirectory", lambda *_: str(temp))
    window.change_copies.click()
    wait(lambda: said)
    assert "temporary files" in said[0] and window._copies_folder() == str(first)
    (tmp_path / "file").write_bytes(b"")
    monkeypatch.setattr(app.QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path / "file"))
    window.change_copies.click()
    wait(lambda: len(said) == 2)
    assert "cannot write" in said[1] and window._copies_folder() == str(first)
    monkeypatch.setattr(app.QFileDialog, "getExistingDirectory", lambda *_: str(second))
    window.change_copies.click()
    wait(lambda: window._copies_folder() == str(second))
    (temp / "b.m4b").write_bytes(m4b.read_bytes() + b"\0" * 8)
    drop(window, temp / "b.m4b")
    drop(window, second / "mine.m4b")
    assert files(first) == ["a.m4b"] and files(second) == ["b.m4b", "mine.m4b"]
    again = app.Window(window.store)
    assert again._copies_folder() == str(second)
    copies = {row.book.path.name: again._copy_of(row.book) for row in window.rows}
    assert copies == {"a.m4b": (str(first), False), "b.m4b": (str(second), False), "mine.m4b": None}
    close(again)
    # A folder that is gone, such as on a drive that is not connected, is asked for again.
    shutil.rmtree(second)
    asked = []
    monkeypatch.setattr(app.Window, "_ask_phone_folder", lambda *_: asked.append(1) or str(first))
    (temp / "c.m4b").write_bytes(m4b.read_bytes() + b"\0" * 16)
    drop(window, temp / "c.m4b")
    assert asked and files(first) == ["a.m4b", "c.m4b"] and window._copies_folder() == str(first)


def test_a_folder_that_was_chosen_before_stays(window, m4b, tmp_path):  # noqa: F811
    """Also one of an earlier version, which only remembered the folder."""
    folder = tmp_path / "From phone"
    folder.mkdir()
    shutil.copyfile(m4b, folder / "a.m4b")
    window.store.remove("Adding/phone_folders")
    window.store.setValue("Adding/phone_folder", str(folder))
    again = app.Window(window.store)
    again.show()
    drop(again, folder / "a.m4b")
    assert again._copies_folder() == str(folder) and again._copy_of(again.rows[0].book)[0] == str(folder)
    close(again)


def test_where_the_folder_is_proposed(tmp_path, monkeypatch):
    desktop, documents, home = places = [tmp_path / name for name in ("Desktop", "Documents", "Home")]
    for place in places:
        place.mkdir()
    texts = list(map(str, places))
    assert phone.proposal(texts) == str(desktop) and not files(tmp_path)
    monkeypatch.setattr(phone, "temporary_folders", lambda: [str(desktop)])
    assert phone.proposal(texts) == str(documents)
    documents.rmdir()
    assert phone.proposal(texts) == phone.proposal(["", *texts]) == str(home)
    home.rmdir()
    assert phone.proposal(texts) == str(home)       # and choosing it says what is wrong


def test_a_folder_in_onedrive(window, tmp_path, monkeypatch):  # noqa: F811
    cloud = tmp_path / "OneDrive"
    (cloud / "Books").mkdir(parents=True)
    monkeypatch.setenv("OneDrive", str(cloud))
    asked, clicks = [], iter(["Another folder…", "Copy"])

    def answer(box):
        asked.append(box.text())
        click = next(clicks)
        monkeypatch.setattr(MessageBox, "clickedButton",
                            lambda box: next(button for button in box.buttons() if button.text().replace("&", "") == click))
    monkeypatch.setattr(MessageBox, "exec", answer)
    monkeypatch.setattr(app.QFileDialog, "getExistingDirectory", lambda *_: str(cloud / "Books"))
    assert window._ask_phone_folder(str(tmp_path / "Copied books"), True) == str(cloud / "Books")
    assert app.UPLOADED not in asked[0] and app.UPLOADED in asked[1] and len(asked) == 2
    answers = iter([MessageBox.No, MessageBox.Yes])
    monkeypatch.setattr(MessageBox, "question", lambda *_: next(answers))
    window._change_copies()
    assert not window._copies_folder()
    window._change_copies()
    wait(lambda: window._copies_folder() == str(cloud / "Books"))
