"""Tests for titles that have no time yet, beside the chapters of a book."""

import copy

import pytest
from PySide6.QtCore import Qt

from converter.audio import untimed
from converter.audio.listening import Locked, Result
from converter.books import checks
from converter.books.edits import EditStore
from converter.books.history import State, change
from converter.window import listen_dialog
from converter.window.chapter_editor import LENGTH, LOCK, NAME, NO_TIME, START, ChapterEditor, NamesDialog
from converter.window.heard_books import Found
from converter.window.listen_dialog import ListenDialog
from converter.window.snap_dialog import SnapReview, snapped
from test_app import window  # noqa: F401
from test_chapter_editor import book_with
from test_listening import TOOLS, choose, listener, wait  # noqa: F401

CHAPTERS = [(0, "Chapter 1"), (600, "Chapter 2"), (3000, "Chapter 5")]
WAITING = [(600, "Chapter 3"), (600, "Chapter 4"), (3000, "Epilogue")]


@pytest.fixture
def editor(window):  # noqa: F811
    book = book_with(CHAPTERS)
    book.untimed = list(WAITING)
    editor = ChapterEditor(book, TOOLS)
    editor.show()
    yield editor
    editor.stop()


def titles(editor):
    return [editor.table.item(line, NAME).text() for line in range(editor.table.rowCount())]


def shown(editor):
    return [button.text() for button in editor.review.findChildren(type(editor.review.right_button)) if button.isVisibleTo(editor.review)]


# ---- without a window

def test_a_list_with_more_titles_than_chapters():
    chapters = [(0, "Opening"), (10, "Chapter 1"), (50, "Chapter 2"), (90, "Chapter 4")]
    names = ["Chapter 1: A", "Chapter 2: B", "Chapter 3: C", "Chapter 4: D", "Epilogue"]

    def filled_in(names, chapters, in_order=False):
        return untimed.taken_over(untimed.lined_up(names, chapters, in_order), chapters)
    assert filled_in(names, chapters) == (
        [(0, "Opening"), (10, "Chapter 1: A"), (50, "Chapter 2: B"), (90, "Chapter 4: D")], [(50, "Chapter 3: C"), (90, "Epilogue")])
    assert filled_in(["A", "B", "C"], [(0, "x"), (5, "y")]) == ([(0, "A"), (5, "B")], [(5, "C")])      # nothing says which is which
    # The prologue would come before the start of the book.
    assert filled_in(["Prologue", *names[:4]], chapters[1:]) == (
        [(10, "Chapter 1: A"), (50, "Chapter 2: B"), (90, "Chapter 4: D")], [(50, "Chapter 3: C")])
    assert filled_in(["Prologue", *names[:3]], chapters[1:], in_order=True) == (
        [(10, "Prologue"), (50, "Chapter 1: A"), (90, "Chapter 2: B")], [(90, "Chapter 3: C")])
    assert filled_in(["A", "", "B"], []) == ([], [(0, "A"), (0, "B")])


def test_they_follow_their_chapter():
    moved = [(0, "Chapter 1"), (700, "Chapter 2"), (3000, "Chapter 5")]
    assert untimed.after_change(WAITING, CHAPTERS, moved) == [(700, "Chapter 3"), (700, "Chapter 4"), (3000, "Epilogue")]
    assert untimed.after_change(WAITING, CHAPTERS, CHAPTERS[::2]) == [(0, "Chapter 3"), (0, "Chapter 4"), (3000, "Epilogue")]
    # A new chapter in its place with its title is that one, but not one that is somewhere else.
    more = sorted([*CHAPTERS, (900, "Chapter Three")])
    assert untimed.after_change(WAITING, CHAPTERS, more) == [(900, "Chapter 4"), (3000, "Epilogue")]
    assert len(untimed.after_change(WAITING, CHAPTERS, sorted([*CHAPTERS, (100, "Chapter 3")]))) == 3


def test_what_listening_did_not_find():
    names = [name for _, name in sorted([*CHAPTERS, *WAITING])]
    found = [(0, "Chapter 1"), (600, "Chapter 2"), (1500, "Chapter 4"), (3000, "Chapter 5")]
    assert untimed.titles(CHAPTERS, WAITING) == names
    assert untimed.not_heard(names, WAITING, found) == [(600, "Chapter 3"), (3000, "Epilogue")]
    # One that had a time is asked about in another way, and nothing was asked if it did not listen for the list.
    assert untimed.not_heard(names, [], found, gone=["Epilogue"]) == [(600, "Chapter 3")]
    assert untimed.not_heard(names, WAITING[:1], found, asked=False) == [(600, "Chapter 3")]
    assert untimed.not_heard(["The Hill", "The Mill", "The Boy"], [], found) == []       # another list than the chapters are from


def test_it_listens_between_verified_chapters_if_a_title_is_missing_there():
    chapters = [(0, "Chapter 1"), (100, "Chapter 2"), (200, "Chapter 3")]
    assert Locked.of(chapters, {0, 100, 200}).length == 200
    assert Locked.of(chapters, {0, 100, 200}, [(100, "Interlude")]).length == 100


def test_they_are_kept_but_are_no_chapters(window, tmp_path):  # noqa: F811
    book = book_with(CHAPTERS)
    before, edited = State.of(book), book.is_edited()
    book.untimed = list(WAITING)
    assert book.is_edited() == edited and book.chapters == CHAPTERS
    EditStore(tmp_path).remember([book])
    again = book_with(CHAPTERS)
    EditStore(tmp_path).apply(again)
    assert again.untimed == WAITING and again.chapters == CHAPTERS
    assert "Without a time: Chapter 3, Chapter 4, Epilogue." in [remark.text for remark in checks._chapters(again)]
    change(again, State.of(again), before)
    assert again.untimed == []
    book.set_chapters(CHAPTERS[:2])         # others, from somewhere else
    assert book.untimed == []


# ---- in the chapter editor

def test_they_have_a_row_in_their_place(editor):
    assert titles(editor) == ["Chapter 1", "Chapter 2", "Chapter 3", "Chapter 4", "Chapter 5", "Epilogue"]
    table = editor.table
    assert table.item(2, START).text() == NO_TIME and table.item(2, LENGTH).text() == ""
    assert table.item(2, LOCK).data(Qt.CheckStateRole) is None and table.item(1, LOCK).checkState() == Qt.Unchecked
    # The numbers are those that the chapters have in the file.
    assert [table.verticalHeaderItem(line).text() for line in range(6)] == ["1", "2", "", "", "3", ""]
    assert editor.review.text.text() == "3 titles have no time yet." and shown(editor) == ["Next (3)", "Find all 3 by listening…"]
    assert not editor.is_changed and not editor.problem()


def test_a_time_from_the_player(editor):
    editor.review.next_button.click()
    assert editor._waits() == 0 and editor.place == 600
    assert editor.review.text.text() == "“Chapter 3” has no time yet. It is somewhere between 0:10:00 and 0:50:00."
    assert shown(editor) == ["Starts here", "Leave it out", "Next (2)", "Find all 3 by listening…"]
    assert not editor.review.right_button.isEnabled()       # Chapter 2 starts here
    editor.go_to(1000)
    assert editor._waits() == 0 and editor.review.right_button.isEnabled()      # it stays selected
    editor.review.right_button.click()
    assert editor.chapters[2] == (1000, "Chapter 3") and editor.untimed == [(1000, "Chapter 4"), (3000, "Epilogue")]
    assert editor._row() == 2 and editor.is_changed
    editor.go_back()
    assert editor.chapters == CHAPTERS and editor.untimed == WAITING and not editor.is_changed
    editor.go_on()
    editor.table.selectRow(5)
    assert editor.place == 3000
    editor.go_to(3500)
    editor.start_here()         # the button above the close-up does the same
    assert editor.chapters[-1] == (3500, "Epilogue") and len(editor.untimed) == 1


def test_the_selection_leaves_if_the_player_does(editor):
    editor.table.selectRow(3)
    editor.go_to(3100)
    assert editor._waits() == -1 and editor._row() == 2


def test_typing_in_the_list(editor):
    editor.table.item(3, START).setText("20:00")
    assert editor.chapters[2] == (1200, "Chapter 4") and editor.untimed == [(600, "Chapter 3"), (3000, "Epilogue")]
    editor.table.item(2, START).setText("30:00")            # after the one that follows it
    assert "must start after 0:10:01.000 and before 0:19:59.000" in editor.note.text() and len(editor.chapters) == 4
    assert editor.table.item(2, START).text() == NO_TIME
    editor.table.item(2, NAME).setText(" Chapter 3:  The Lake")
    assert editor.untimed[0] == (600, "Chapter 3: The Lake")
    editor.table.item(4, NAME).setText("Chapter Five")      # the last row but one, which is the fourth chapter
    assert editor.chapters[3] == (3000, "Chapter Five")


def test_leaving_them_out(editor):
    editor.table.selectRow(2)
    editor.review.back_button.click()
    assert editor.untimed == WAITING[1:] and editor._waits() == 0 and editor.chapters == CHAPTERS
    editor.table.selectAll()
    editor.remove()
    assert editor.chapters == [] and editor.untimed == [] and editor.review.isHidden()
    editor.go_back()
    assert editor.untimed == WAITING[1:]
    editor.undo_button.click()
    assert editor.untimed == [] and editor.chapters == CHAPTERS and not editor.undo_button.isEnabled()


def test_titles_as_text(editor, monkeypatch):
    typed = []

    def run(dialog):
        typed.append((dialog.edit.toPlainText().split("\n"), dialog.note.text()))
        dialog.edit.setPlainText("\n".join(new))
        return True
    monkeypatch.setattr(NamesDialog, "exec", run)
    new = ["1", "2", "3", "4", "5", "End"]
    editor.names_button.click()
    assert typed[0] == ([name for _, name in sorted([*CHAPTERS, *WAITING])], "6 titles for 3 chapters. 3 do not have a time yet.")
    assert [name for _, name in editor.chapters] == ["1", "2", "5"] and editor.untimed == [(600, "3"), (600, "4"), (3000, "End")]
    new = ["A", "B", "C"]
    editor.names_button.click()
    assert [name for _, name in editor.chapters] == new and editor.untimed == []


def test_a_book_without_chapters(window, monkeypatch):  # noqa: F811
    editor = ChapterEditor(book_with([]), TOOLS)
    monkeypatch.setattr(NamesDialog, "exec", lambda dialog: dialog.edit.setPlainText("Chapter 1\nChapter 2\nChapter 3") or True)
    editor.names_button.click()
    assert editor.chapters == [(0, "Chapter 1")] and titles(editor) == ["Chapter 1", "Chapter 2", "Chapter 3"]
    editor.go_to(40)
    editor.here_button.click()          # it does not start with the book after all
    assert editor.chapters == [(0, "Opening"), (40, "Chapter 1")] and editor.untimed == [(40, "Chapter 2"), (40, "Chapter 3")]
    assert editor._row() == 1 and editor.place == 40
    editor.remove()
    editor.table.selectRow(0)
    editor.remove()                     # the next title gets its place
    assert editor.chapters == [(0, "Chapter 2")] and editor.untimed == [(0, "Chapter 3")]
    editor.stop()


def test_your_own_ears_get_the_titles(editor):
    assert editor._usual_name(1000) == "Chapter 3" and editor._usual_name(300) == "Chapter 2"


def test_kept_while_another_book_is_shown(editor):
    editor.table.item(2, START).setText("20:00")
    kept, book = editor.kept(), copy.copy(editor.book)
    editor.apply(book)
    again = ChapterEditor(book, TOOLS)
    assert again.untimed == [(1200, "Chapter 4"), (3000, "Epilogue")] and again.bring_back(kept)
    again.go_back()
    assert again.untimed == WAITING


def test_in_the_window_for_snapping(window):  # noqa: F811
    book = book_with(CHAPTERS)
    book.untimed = list(WAITING)
    found, *_ = snapped(book, [])
    found.chapters = [(0, "Chapter 1"), (610, "Chapter 2"), (3000, "Chapter 5")]
    dialog = SnapReview(book, found, TOOLS)
    assert dialog.editor.untimed[0] == (610, "Chapter 3") and book.untimed == WAITING
    dialog.editor.stop()


def test_after_listening_to_several_books(window):  # noqa: F811
    book = book_with(CHAPTERS)
    book.untimed = list(WAITING)
    found = Found([book])
    found.put(0, Result([*CHAPTERS[:2], (1500, "Chapter 3"), CHAPTERS[2]], {}, [4]))
    book.take_heard(found.results[0])
    assert book.untimed == [(1500, "Chapter 4"), (3000, "Epilogue")]


def test_finding_them_by_listening(listener, monkeypatch):  # noqa: F811
    book = listener.book
    book.chapters = [(0, "Chapter 1"), (65, "Chapter 3")]
    book.untimed = [(0, "Chapter 2"), (65, "Chapter 4"), (65, "Chapter 5")]
    editor = ChapterEditor(book, TOOLS)

    def run(dialog):
        assert dialog.what.currentData() == listen_dialog.LISTED and "5 titles in the list, also the 3 without" in dialog.what.currentText()
        choose(dialog, "groq")
        dialog.key.setText("made-up")
        dialog.start()
        wait(lambda: not dialog.work.busy, 20)
        return dialog.result()
    monkeypatch.setattr(ListenDialog, "exec", run)
    editor.review.listen_button.click()
    assert [name for _, name in editor.chapters] == ["Chapter 1", "Chapter 2", "Chapter 3", "Chapter 4"]
    assert editor.untimed == [(editor.chapters[-1][0], "Chapter 5")] and editor.lost == ("", 0)
