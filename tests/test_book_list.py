"""The list of books that is still there after a restart, and files that are gone."""

import json
import os
import threading
import shutil
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication

from converter.audio import engine
from converter.books import book_list
from converter.books.checks import Remark
from converter.window import app
from converter.window.table import MISSING, RED, Row
from test_app import cell, delete, drop, finish, wait, window     # noqa: F401  (a fixture)
from test_engine import cover, ffmpeg, m4b                         # noqa: F401  (a fixture)
from test_join_window import split_book
from test_lookup_dialog import make_book


@pytest.fixture
def start(window):
    """Closes the window and starts again, as often as needed."""
    opened = [window]

    def again():
        opened[-1].close()
        new = app.Window(window.store)
        opened.append(new)
        new.show()
        new.restore_list()
        wait(lambda: not new.reading and not new.checking)
        return new
    yield again
    for new in opened[1:]:
        new.close()
        new.deleteLater()


def files(folder, m4b, *names):
    folder.mkdir(exist_ok=True)
    for name in names:
        shutil.copyfile(m4b, folder / name)
    return [folder / name for name in names]


def check(window):
    window.check_files()
    wait(lambda: not window.checking)


def test_the_same_books_after_a_restart(window, start, m4b, tmp_path, monkeypatch):
    files(tmp_path / "in", m4b, "b.m4b", "a.m4b")
    split_book(tmp_path / "in" / "Tale", 3)
    drop(window, tmp_path / "in")
    window.rows[0].book.set("title", "Better")
    window._edited([window.rows[0]])
    window.model.rows.reverse()
    before = [row.book for row in window.rows]
    monkeypatch.setattr(engine, "read_book", lambda *_: pytest.fail("read again"))
    after = start()
    assert len(after.rows) == 3 and after.rows[2].book.title == "Better"
    for old, new in zip(before, [row.book for row in after.rows]):
        same = {name: value for name, value in vars(old).items() if name not in ("files", "measured")}
        assert {name: vars(new)[name] for name in same} == same
        assert [vars(file) for file in new.files] == [vars(file) for file in old.files]
    assert {row.status for row in after.rows} == {"Ready"}
    assert after.table.selected_rows() == after.rows[:1]
    after._clear()
    assert start().rows == []


def test_missing_books_are_red(window, start, m4b, tmp_path, monkeypatch):
    one, two = files(tmp_path / "in", m4b, "a.m4b", "b.m4b")
    tale = split_book(tmp_path / "in" / "Tale", 3)
    drop(window, tmp_path / "in")
    window.close()
    one.unlink()
    tale[1].unlink()
    after = start()
    by_name = {row.book.originals[0].name: row for row in after.rows}
    assert {name: row.status for name, row in by_name.items()} == {
        "a.m4b": MISSING, "b.m4b": "Ready", "Tale 1.mp3": MISSING}
    assert str(one) in by_name["a.m4b"].detail and "1 of the 3 files" in by_name["Tale 1.mp3"].detail
    place = after.rows.index(by_name["a.m4b"])
    assert cell(after, "Status", place).data() == MISSING
    assert cell(after, "Status", place).data(Qt.BackgroundRole).color() == RED
    assert cell(after, "Title", place).data()       # still known without the file
    after.table.select_rows([by_name["a.m4b"]])
    assert MISSING in after.info.status.text()
    after.table.select_rows([by_name["a.m4b"]])
    menu = {a.text(): a.isEnabled() for a in after._book_menu().actions() if a.text()}
    assert {name for name, on in menu.items() if on} == {"Remove from list\tDel", "Remove missing books"}
    assert not any(a.isEnabled() for a in after._cover_menu().actions())
    assert not after.model.flags(cell(after, "Title", place)) & Qt.ItemIsEditable

    # Only the others are converted, which is asked first.
    asked = []
    monkeypatch.setattr(app.MessageBox, "choose", lambda *given: asked.append(given[2]) or 0)
    after.start_button.click()
    finish(after)
    assert {name: row.status for name, row in by_name.items()} == {
        "a.m4b": MISSING, "b.m4b": "Done", "Tale 1.mp3": MISSING}
    after.table.select_rows([by_name["a.m4b"]])
    assert asked == ["Convert 1 of 3 books?\n\n2 books are left out, because their files were not found."]
    assert not after.selected_button.isEnabled() and "not found" in after.selected_button.toolTip()

    # One is back, and the other is removed.
    shutil.copyfile(two, one)
    check(after)
    assert by_name["a.m4b"].status == "Ready" and by_name["a.m4b"].detail == ""
    action = next(a for a in after._book_menu().actions() if a.text() == "Remove missing books")
    action.trigger()
    assert len(after.rows) == 2 and by_name["Tale 1.mp3"] not in after.rows
    assert not next(a for a in after._book_menu().actions() if a.text() == "Remove missing books").isEnabled()
    assert len(start().rows) == 2


def test_looking_when_the_window_is_used_again(window, m4b, tmp_path):
    [one] = files(tmp_path / "in", m4b, "a.m4b")
    drop(window, one)
    wait(lambda: not window.checking)
    one.rename(one.with_name("moved.m4b"))
    window.checked = 0
    QApplication.sendEvent(window, QEvent(QEvent.WindowActivate))
    wait(lambda: window.rows[0].status == MISSING)
    window.checked = time.monotonic()       # not again and again
    QApplication.sendEvent(window, QEvent(QEvent.WindowActivate))
    assert not window.checking


def test_a_file_that_goes_away_before_converting(window, m4b, tmp_path):
    one, two = files(tmp_path / "in", m4b, "a.m4b", "b.m4b")
    drop(window, tmp_path / "in")
    delete(one)
    window.start_button.click()
    assert sorted(finish(window)) == ["Done", MISSING]
    assert "1 of 2 books" in window.left.text() and "1 book was left out" in window.left.text()
    check(window)
    assert sorted(row.status for row in window.rows) == ["Done", MISSING]
    # A book that was converted is also red once its original is gone, and as before when it is back.
    done = next(row for row in window.rows if row.status == "Done")
    away = done.book.path.rename(tmp_path / "away.m4b")
    check(window)
    assert done.status == MISSING and str(done.book.path) in done.detail
    away.rename(done.book.path)
    check(window)
    assert done.status == "Done"


def test_changed_files_are_read_again(window, start, m4b, tmp_path):
    one, two = files(tmp_path / "in", m4b, "a.m4b", "b.m4b")
    drop(window, tmp_path / "in")
    window.close()
    ffmpeg("-i", one, "-map", "0:a", "-c", "copy", "-metadata", "album=From another program",
           tmp_path / "new.m4b")
    (tmp_path / "new.m4b").replace(one)
    after = start()
    assert [row.book.title for row in after.rows] == ["From another program", window.rows[1].book.title]
    assert after.rows[0].book.size == one.stat().st_size


def test_a_list_that_cannot_be_read(window, start, m4b, tmp_path):
    drop(window, *files(tmp_path / "in", m4b, "a.m4b", "b.m4b"))
    window.close()
    file = window.list.file
    saved = json.loads(file.read_text())
    del saved["books"][0]["files"][0]["size"]
    file.write_text(json.dumps(saved))
    after = start()
    assert [row.book.path.name for row in after.rows] == ["b.m4b"] and "A part of" in after.log.toPlainText()
    after.close()
    file.write_text("{")
    store = book_list.ListStore(file.parent)
    assert store.load() == ([], 1)
    assert (file.parent / "book-list-old.json").read_text() == "{"
    file.write_text('{"version": 99, "books": []}')
    assert store.load() == ([], 1)
    file.unlink()
    assert store.load() == ([], 0)


def test_closing_before_the_list_is_there_keeps_it(window, m4b, tmp_path):
    drop(window, *files(tmp_path / "in", m4b, "a.m4b"))
    window.close()
    before = window.list.file.read_bytes()
    second = app.Window(window.store)
    second.restoring = True
    second.close()
    assert window.list.file.read_bytes() == before
    second.deleteLater()


def test_the_list_is_saved_without_closing(window, m4b, tmp_path):
    drop(window, *files(tmp_path / "in", m4b, "a.m4b"))
    wait(lambda: window.list.file.exists())
    assert len(json.loads(window.list.file.read_text())["books"]) == 1


def test_a_replaced_original_is_not_missing(window, start, m4b, tmp_path, monkeypatch):
    [one] = files(tmp_path / "in", m4b, "a.m4b")
    drop(window, one)
    monkeypatch.setattr(app.Window, "_trash", staticmethod(lambda path: Path(path).unlink() or True))
    monkeypatch.setattr(app.MessageBox, "choose", lambda *_: 0)
    window.settings.container = "opus"
    window.save_to(engine.REPLACE)
    window.start_button.click()
    assert finish(window) == ["Done"] and not one.exists()
    check(window)
    assert window.rows[0].status == "Done"
    after = start()
    assert after.rows[0].book.path == one.with_suffix(".opus") and after.rows[0].status != MISSING


def test_given_books_are_not_there_twice(window, start, m4b, tmp_path):
    files(tmp_path / "in", m4b, "a.m4b")
    split_book(tmp_path / "in" / "Tale", 3)
    drop(window, tmp_path / "in")
    window.close()
    second = app.Window(window.store)
    second.restore_list()
    second.add_paths([str(tmp_path / "in")])        # as main() does with what it was started with
    wait(lambda: not second.reading and not second.checking)
    assert len(second.rows) == 2
    second.close()
    second.deleteLater()


def test_a_drive_that_answers_late_or_not(window, m4b, tmp_path, monkeypatch):
    drop(window, *files(tmp_path / "in", m4b, "a.m4b", "b.m4b"))
    window.close()
    answer, asked, here = threading.Event(), [], threading.get_ident()

    def slow(path, drives):
        assert threading.get_ident() != here
        asked.append(path)
        answer.wait(20)
        return False
    monkeypatch.setattr(book_list, "is_connected", slow)
    monkeypatch.setattr(engine, "plan_targets", lambda *_: pytest.fail("looked at the drive"))
    second = app.Window(window.store)
    second.restore_list()
    wait(lambda: asked)
    assert len(second.rows) == 2 and second.rows[0].book.title     # shown before the drive answers
    second._refresh()
    answer.set()
    wait(lambda: not second.checking)
    assert [row.status for row in second.rows] == [MISSING, MISSING] and second.output_away
    second.close()
    second.deleteLater()


def test_drives():
    drives = {}
    assert book_list.is_connected(Path(__file__).resolve(), drives) and len(drives) == 1
    away = Path("Q:/none/a.m4b") if os.name == "nt" else Path("/a.m4b")
    if os.name == "nt" and not os.path.exists("Q:/"):
        assert book_list.look(engine.Book(away))[0] == [away]


def test_sorting_by_what_needs_somebody(window):  # noqa: F811
    made = [("a", "Done", ()), ("b", "Ready", ()), ("c", "Ready", ("No cover.",)), ("d", "Converting, 5%", ()), ("e", "Failed", ()),
            ("f", "Ready", ("No cover.", "No title.")), ("g", "Tags changed", ()), ("h", MISSING, ())]
    rows = [Row(make_book(title=title), status, remarks=remarks) for title, status, remarks in made]
    window.model.add(*rows)
    column = next(n for n, one in enumerate(window.model.columns) if one.key == "status")
    window.table.sortByColumn(column, Qt.AscendingOrder)
    order = lambda: "".join(row.book.title for row in window.table.ordered_rows())
    assert order() == "ehfcdbga"
    window.table.sortByColumn(column, Qt.DescendingOrder)
    assert order() == "agbdcfhe"
    window.table.sortByColumn(column, Qt.AscendingOrder)
    window._show_remarks(window.remark_check, [(rows[1].book, Remark("cover", "No cover."))])
    assert order()[:3] == "ehb"             # at once, when something is found
    for row in rows:
        row.status = "Done"
