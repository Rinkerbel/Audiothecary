"""Chapters that were not compared yet, what was heard and the pauses stay with their book, whatever happens to its files."""

import shutil

import pytest

from converter.audio import chapter_fit, pauses
from converter.audio.engine import FOLDER, REPLACE, read_book
from converter.audio.pauses import Pause
from converter.audio.transcript import Transcript
from converter.books import kept_pauses, transcripts
from converter.window import app
from converter.window.rename_dialog import RenameDialog
from test_app import drop, wait, window  # noqa: F401
from test_engine import TOOLS, digest, make_source  # noqa: F401
from test_tagged_copies import convert, edit, end, start_again, update

CHAPTERS = [(0, "One"), (3.123, "Two"), (6.4567, "Three")]
HEARD = [[0, 5, [[0.5, "some"], [1.0, "words"]]]]


@pytest.fixture
def books(window, tmp_path, monkeypatch):  # noqa: F811
    """The window with two books. One has new chapters that nobody compared yet, and was heard."""
    made = tmp_path / "in"
    made.mkdir()
    for name in "ab":
        make_source(made, f"{name}.m4b", [5, 5], "aac", extra=["-metadata", f"album=Book {name}", "-metadata", "artist=A B"])
    drop(window, made)
    window.output.setText(str(tmp_path / "out"))
    window.also_rename.setChecked(True)
    window.names.setCurrentText("{title}")
    monkeypatch.setattr(RenameDialog, "exec", lambda _: True)
    monkeypatch.setattr(app.MessageBox, "question", lambda *_: app.MessageBox.Yes)
    monkeypatch.setattr(app.MessageBox, "warning", lambda *_: app.MessageBox.Yes)
    trash = tmp_path / "bin"
    trash.mkdir()
    monkeypatch.setattr(app.Window, "_trash", staticmethod(lambda path: bool(shutil.move(path, trash / path.name))))
    one, two = sorted(window.rows, key=lambda row: row.book.path.name)
    transcripts.save(one.book, Transcript.from_list(HEARD))
    kept_pauses.save(one.book, pauses_of())
    one.book.set_chapters(CHAPTERS)
    one.book.unsure = chapter_fit.unchecked(one.book.chapters)
    window._edited([one])
    return window, one, two


def pauses_of():
    return [Pause(2.0, 2.9)]


def is_whole(row):
    """Everything is still with this book."""
    book = row.book
    assert [name for _, name in book.chapters] == ["One", "Two", "Three"]
    assert list(book.doubts.values()) == [chapter_fit.UNCHECKED] * 2 and set(book.doubts) == {s for s, _ in book.chapters[1:]}
    assert transcripts.load(book).as_list() == Transcript.from_list(HEARD).as_list()
    assert [(one.start, one.end) for one in kept_pauses.load(book)] == [(2.0, 2.9)]


def is_empty(row):
    assert not row.book.doubts and not transcripts.load(row.book).runs and kept_pauses.load(row.book) is None


def test_a_copy_then_converted_and_undone(books, tmp_path):
    window, one, two = books
    before = {path.name: (digest(path), path.stat().st_mtime_ns) for path in (tmp_path / "in").iterdir()}
    edit(window, one, title="First")
    update(window)
    assert one.status == "Tags copied"
    is_whole(one)
    edit(window, one, title="Second")
    update(window)
    convert(window)
    assert one.there and read_book(tmp_path / "out" / "Second.m4b", TOOLS).chapter_names == ["One", "Two", "Three"]
    is_whole(one)
    is_empty(two)
    while window.history.done:
        window.undo()
        wait(lambda: not window.renaming)
    assert one.book.title == "Book a" and not one.book.doubts and not one.book.is_edited()
    assert transcripts.load(one.book).runs and kept_pauses.load(one.book)
    while window.history.undone:
        window.undo(redo=True)
        wait(lambda: not window.renaming)
    is_whole(one)
    assert {path.name: (digest(path), path.stat().st_mtime_ns) for path in (tmp_path / "in").iterdir()} == before


@pytest.mark.parametrize("converting", [False, True])
def test_originals_that_are_changed(books, tmp_path, converting):
    window, one, two = books
    window.save_to(REPLACE)
    edit(window, one, title="New")
    (convert if converting else update)(window)
    assert one.book.path == tmp_path / "in" / "New.m4b" and not one.book.is_edited()
    is_whole(one)
    is_empty(two)
    window._save_list()
    again = start_again(window, REPLACE)
    drop(again, tmp_path / "in")
    row = next(row for row in again.rows if row.book.path.stem == "New")
    is_whole(row)
    end(again)
    window.undo()
    wait(lambda: not window.renaming)
    is_whole(one)


def test_at_the_next_start(books, tmp_path):
    window, one, _ = books
    window.save_to(FOLDER)
    update(window)
    window._save_list()
    again = start_again(window)
    again.output.setText(str(tmp_path / "out"))
    drop(again, tmp_path / "in")
    is_whole(next(row for row in again.rows if row.book.path.stem == "a"))
    end(again)
