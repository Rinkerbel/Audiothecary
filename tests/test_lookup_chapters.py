"""Adding or replacing chapters with the online lookup, for books that are not as long as theirs."""

import pytest
from PySide6.QtCore import Qt

from converter.audio import chapter_fit, engine
from converter.books import checks
from converter.books.edits import EditStore
from converter.window.dialogs import TagEditor
from converter.window.lookup_dialog import TICK
from test_app import wait, window  # noqa: F401  (a fixture)
from test_engine import cover  # noqa: F401  (a fixture)
from test_lookup import HOBBIT, audnexus_chapters, make_book, server  # noqa: F401  (a fixture)
from test_lookup_dialog import open_dialog, pictures, row_of, search  # noqa: F401  (a fixture)

THEIRS = 40_000                 # seconds, with an intro of 4 and an outro of 6
STARTS, NAMES = [0, 1004, 20_004, 39_004], ["Prologue", "The Road", "The Hill", "Home"]


def answers(server, *lengths):  # noqa: F811
    found = audnexus_chapters(STARTS, NAMES, brandIntroDurationMs=4000, brandOutroDurationMs=6000,
                              runtimeLengthMs=THEIRS * 1000)
    server.answers = [answer for _ in lengths or [0] for answer in ((200, {}, [HOBBIT]), (200, {}, found))]


def book_of(seconds, chapters=(), name="x.m4b"):
    book = make_book(name, title="The Hobbit", author="J.R.R. Tolkien")
    book.duration, book.size = seconds, 5
    book.chapters, book.file_chapters = list(chapters), list(chapters)
    book.file_tags = {name: list(values) for name, values in book.tags.items()}
    return book


def looked_up(*books):
    dialog = open_dialog(*books)
    search(dialog)
    wait(dialog.finish.isEnabled)
    wait(lambda: dialog.names.names or "Not offered" in dialog.names.note)
    return dialog


def test_no_chapters_and_the_same_length(server, pictures):  # noqa: F811
    answers(server)
    dialog = looked_up(book_of(THEIRS))
    assert dialog.chapters.text() == "Add these chapters" and dialog.tabs.tabText(1) == "Chapters (4)"
    assert dialog.names.starts == STARTS and "estimates" not in dialog.names_note.text()
    dialog.reject()


@pytest.mark.parametrize("more, words, starts", [
    # Without the outro and the intro it would be even shorter, so nothing is left out for a longer one.
    (192, "3 min 12 s longer", [round(s * 40192 / 40000, 3) for s in STARTS]),
    # The 10 seconds of the intro and outro explain some of it.
    (-190, "3 min 10 s shorter", [round(max(0, s - 4) * 39810 / 39990, 3) for s in STARTS])])
def test_estimated_times(server, pictures, tmp_path, more, words, starts):  # noqa: F811
    answers(server)
    book = book_of(THEIRS + more)
    dialog = looked_up(book)
    assert f"Your book is {words} than the one of Audnexus" in dialog.names_note.text()
    assert dialog.chapters.isEnabled() and not dialog.chapters.isChecked()
    assert dialog.names.starts == starts and starts[-1] < book.duration
    dialog.chapters.click()
    dialog.finish.click()
    wait(lambda: not dialog.isVisible())
    dialog.chosen[0].use_chapters(book)
    assert book.is_edited() and book.chapter_names == NAMES
    assert set(book.doubts.values()) == {chapter_fit.UNCHECKED} and 0 not in book.doubts
    assert any("not compared" in remark.text for _, remark in checks.check([book]))
    EditStore(tmp_path).remember([book])
    again = book_of(THEIRS + more)
    EditStore(tmp_path).apply(again)
    assert again.chapters == book.chapters


def test_another_edition(server, pictures):  # noqa: F811
    answers(server)
    dialog = looked_up(book_of(THEIRS * 0.85))
    assert not dialog.chapters.isEnabled() and not dialog.names.names
    note = dialog.names_note.text()
    assert "11:06:40" in note and "9:26:40" in note and "another edition" in note
    dialog.reject()


@pytest.mark.parametrize("own", [
    [(0, "a"), (5000, "b")], [(0, "a"), (5000, "b"), (9000, "c"), (12_000, "d")]])
def test_a_book_with_other_chapters(server, pictures, own):  # noqa: F811
    answers(server)
    dialog = looked_up(book_of(THEIRS + 192, own))
    assert dialog.chapters.text() == "Replace the chapters and their times"
    assert dialog.tabs.tabText(1) == "Chapter titles (4)" and not dialog.chapters.isChecked()
    note = dialog.names_note.text()
    assert f"take the place of the {len(own)} chapters" in note and "estimates" in note
    dialog.reject()


def test_back_and_next_keep_the_choice(server, pictures):  # noqa: F811
    answers(server, 1, 2)
    dialog = looked_up(book_of(THEIRS + 192), book_of(THEIRS - 190, name="y.m4b"))
    dialog.chapters.click()
    dialog._edit_name(1, "My name")
    dialog.go_to(1)
    wait(lambda: not dialog.searching and dialog.names.names)
    assert not dialog.chapters.isChecked()
    dialog.go_to(0)
    wait(lambda: not dialog.waiting)
    assert dialog.chapters.isChecked() and dialog.names.names[1] == "My name"
    assert dialog.chapters.text() == "Add these chapters" and "estimates" in dialog.names_note.text()
    dialog.reject()


def test_from_the_tag_editor(window, server, pictures, monkeypatch):  # noqa: F811
    """With one book, they are shown in its tab, where they can be checked."""
    answers(server)
    book = book_of(THEIRS + 192)
    dialog = looked_up(book)
    dialog.chapters.click()
    dialog.finish.click()
    wait(lambda: not dialog.isVisible())
    editor = TagEditor([book], window)
    editor.use_found(dialog.chosen)
    assert editor.tabs.tabText(1) == "Chapters (4)" and not book.chapters
    editor.accept()
    assert book.chapter_names == NAMES and not engine.chapter_problem(book.chapters, book.duration)


@pytest.mark.parametrize("genre, same", [
    ("Fantasy; Epic", True), ("Fantasy\\\\Epic", True), ("Fantasy, Epic", False), ("Fantasy", False)])
def test_genres(server, pictures, genre, same):  # noqa: F811
    found = {**HOBBIT, "genres": [{"name": "Fantasy", "type": "genre"}, {"name": "Epic", "type": "tag"}]}
    server.answers = [(200, {}, [found])]
    book = make_book(title="The Hobbit", author="J.R.R. Tolkien", GENRE=genre)
    dialog = open_dialog(book)
    search(dialog)
    wait(dialog.finish.isEnabled)
    tick = dialog.values.item(row_of(dialog, "Genre"), TICK)
    assert bool(tick.flags() & Qt.ItemIsUserCheckable) != same
    dialog.reject()
