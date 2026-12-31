"""Tests for changing the chapters of a book."""

import copy

import pytest

from converter.window import widgets
from test_app import window  # noqa: F401
from test_lookup import AUDNEXUS, audnexus_chapters, make_book, result, server  # noqa: F401
from converter.books.edits import EditStore
from converter.online import lookup
from converter.window.chapter_editor import NAME, START, ChapterEditor, NamesDialog, read_time, time_text
from converter.window.dialogs import TagEditor
from converter.window.lookup_dialog import Choice


def book_with(chapters, duration=7200):
    book = make_book(title="A book")
    book.duration, book.file_chapters, book.chapters = duration, list(chapters), list(chapters)
    return book


BOOK = [(0.0, "One"), (600.5, "Two"), (4000.0, "Three")]


@pytest.mark.parametrize("text, seconds", [
    ("1:02:03.45", 3723.45), ("62:03", 3723), ("90", 90), ("0:00:01,5", 1.5), (" 5. ", 5),
    ("", None), ("1:2:3:4", None), ("abc", None), ("-5", None), ("1.5:00", None)])
def test_times(text, seconds):
    assert read_time(text) == seconds
    if seconds is not None:
        assert read_time(time_text(seconds)) == seconds


def test_editing(window):  # noqa: F811
    editor = ChapterEditor(book_with(BOOK))
    table = editor.table

    def type_in(row, column, text):
        table.item(row, column).setText(text)
    assert not editor.is_changed and not editor.undo_button.isEnabled()
    type_in(1, NAME, "  A  new\tname ")
    type_in(1, START, "10:01")
    assert editor.chapters[1] == (601, "A new name") and table.item(1, START).text() == "0:10:01.000"
    for wrong in ("x", "0", "1:06:40", "2:00:00"):
        type_in(1, START, wrong)
        assert editor.note.text() and editor.chapters[1][0] == 601
        assert table.item(1, START).text() == "0:10:01.000"
    type_in(2, START, "2:00:00")
    assert "before 2:00:00.000" in editor.note.text()
    type_in(2, START, "1:00:00")
    assert not editor.note.text()

    table.selectRow(2)
    editor.add()
    assert editor.chapters[3] == (5400, "New chapter") and table.currentRow() == 3
    table.selectRow(1)
    editor.remove()             # a part of the one before now
    assert [name for _, name in editor.chapters] == ["One", "Three", "New chapter"]
    table.selectRow(0)
    editor.remove()
    assert editor.chapters[0] == (0, "Three")
    editor.set_names(["Chapter 1", "Chapter 2"])
    assert [name for _, name in editor.chapters] == ["Chapter 1", "Chapter 2"]
    editor.set_names(["Only this"])
    assert [name for _, name in editor.chapters] == ["Only this", "Chapter 2"]
    editor.set_names(["a", "b", "too many"])
    assert len(editor.chapters) == 2
    table.selectAll()
    editor.remove()
    assert editor.chapters == [] and "no chapters" in editor.note.text()
    editor.add()
    assert editor.chapters == [(0, "Chapter 1")]
    editor.undo()
    assert editor.chapters == BOOK and not editor.is_changed


def test_list_of_names(window):  # noqa: F811
    dialog = NamesDialog(["a", "b", "c"])
    assert dialog.names() == ["a", "b", "c"] and "3 titles for 3" in dialog.note.text()
    dialog.edit.setPlainText(" x \n\ny\n\n")
    assert dialog.names() == ["x", "", "y"]
    dialog.edit.setPlainText("x")
    assert "keep their titles" in dialog.note.text()
    dialog.edit.setPlainText("1\n2\n3\n4")
    assert "1 does not have a time yet" in dialog.note.text()


def test_saved_and_undone(window, tmp_path, monkeypatch):  # noqa: F811
    book = book_with(BOOK)
    book.path, book.size = tmp_path / "x.m4b", 5
    before = copy.deepcopy(book)
    editor = TagEditor([book], window, window.fields)
    assert editor.tabs.tabText(1) == "Chapters (3)"
    editor.chapters.table.selectRow(2)
    editor.chapters.remove()
    assert editor.tabs.tabText(1) == "Chapters (2)" and book.chapters == BOOK
    assert editor._with_changes()[0].chapters == BOOK[:2]
    editor.accept()
    assert book.chapters == BOOK[:2] and book.is_edited()
    EditStore(tmp_path).remember([book])
    again = copy.deepcopy(before)
    EditStore(tmp_path).apply(again)
    assert again.chapters == book.chapters
    # Only new names are saved so that older versions understand them.
    book.undo_edits()
    book.set_chapter_names(["1", "2", "3"])
    EditStore(tmp_path).remember([book])
    assert '"new_chapters": null' in (tmp_path / "edits.json").read_text()
    again = copy.deepcopy(before)
    EditStore(tmp_path).apply(again)
    assert again.chapter_names == ["1", "2", "3"] and [c[0] for c in again.chapters] == [0, 600.5, 4000]
    several = TagEditor([book, again], window)
    assert several.chapters is None and several.tabs.count() == 1

    # A file with strange chapters can be renamed, but its times must be right once they change.
    strange = book_with([(0, "a"), (0, "b"), (9, "c")])
    editor = TagEditor([strange], window)
    editor.chapters.set_names(["x"])
    editor.accept()
    assert strange.chapter_names == ["x", "b", "c"]
    said = []
    monkeypatch.setattr(widgets.MessageBox, "warning", lambda *args: said.append(args[2]))
    editor = TagEditor([strange], window)
    editor.chapters.table.selectRow(2)
    editor.chapters.remove()
    editor.accept()
    assert "after the one before" in said[0] and len(strange.chapters) == 3


@pytest.mark.parametrize("duration, starts", [
    (7200, [0, 64, 3604]), (7196, [0, 60, 3600]), (7191, [0, 60, 3600]), (7195, [0, 64, 3604]),
    (6400, None), (8000, None)])
def test_found_chapters_with_times(server, duration, starts):  # noqa: F811
    """They are exact if the book is as long as theirs, with or without the intro and outro."""
    more = {"brandOutroDurationMs": 5000, "runtimeLengthMs": 7_200_000, "brandIntroDurationMs": 4000}
    server.answers = [(200, {}, audnexus_chapters([0, 64, 3604], ["Intro", "One", "Two"], **more))]
    book = book_with([], duration)
    offered = lookup.chapters(AUDNEXUS, result(), book)
    assert offered.starts == (starts or [])
    if starts:
        assert "no chapters" in offered.note and offered.names == ["Intro", "One", "Two"]
        assert "estimates" not in offered.note
    else:
        assert "2:00:00" in offered.note and "another edition" in offered.note


def test_found_times_in_the_editor(window):  # noqa: F811
    book = book_with(BOOK)
    editor = TagEditor([book], window)
    editor.use_found({0: Choice({}, None, ["A", "B"], [0, 50])})
    assert editor.chapters.chapters == [(0, "A"), (50, "B")] and "chapters" in editor.note.text()
    editor.accept()
    assert book.chapters == [(0, "A"), (50, "B")]
    several = [book_with(BOOK), book_with(BOOK)]
    editor = TagEditor(several, window)
    editor.use_found({1: Choice({}, None, ["A"], [0]), 0: Choice({}, None, ["1", "2", "3"])})
    editor.accept()
    assert several[1].chapters == [(0, "A")] and several[0].chapter_names == ["1", "2", "3"]


def test_the_first_chapter_can_start_later(window):  # noqa: F811
    editor = ChapterEditor(book_with(BOOK))
    editor.lock_all()
    editor.table.item(0, START).setText("0:40")
    assert editor.chapters == [(0, "Opening"), (40, "One"), *BOOK[1:]]
    assert editor.locked == {40, 600.5, 4000} and editor._row() == 1       # it stays verified, and nobody looked at the opening
    editor.nudge(1)
    assert editor.chapters[1][0] == 41
    editor.table.item(1, START).setText("0")
    assert editor.chapters == BOOK and editor.locked == {0, 600.5, 4000}
    editor.table.item(0, START).setText("0:40")
    editor.table.item(0, NAME).setText("Music")         # somebody wants to keep it, so it does not go away
    editor.table.item(1, START).setText("0")
    assert editor.chapters[:2] == [(0, "Music"), (40, "One")] and "must start after" in editor.note.text()
    editor._drop(1, 0.001)
    assert editor.chapters[1][0] == 0.001
    editor.undo()
    editor._drop(0, 12.5)               # the flag was dragged
    assert editor.chapters[:2] == [(0, "Opening"), (12.5, "One")]
    editor._drop(1, 0.001)
    assert editor.chapters == BOOK
    editor.nudge(-1)
    editor.snap(-1)
    assert editor.chapters == BOOK
