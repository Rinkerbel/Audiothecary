"""Tests for the window of the online lookup, with made-up answers."""

import copy
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from test_app import wait, window  # noqa: F401  (window is a fixture)
from test_engine import cover, m4b  # noqa: F401
from test_lookup import HOBBIT, SHORT, make_book, server  # noqa: F401
import app
import lookup
from dialogs import TagEditor
from engine import read_book
from fields import default_fields
from lookup_dialog import LookupDialog


@pytest.fixture
def pictures(monkeypatch, cover):  # noqa: F811
    """The covers come from here instead of the internet. It lists the sizes that were asked for."""
    QApplication.instance() or QApplication([])
    asked, data = [], cover if isinstance(cover, bytes) else cover.read_bytes()
    monkeypatch.setattr(lookup, "download_cover",
                        lambda found, stopped=None, size=None: asked.append(size) or data)
    asked.append(data)
    return asked


def open_dialog(*books, **options):
    dialog = LookupDialog(list(books), default_fields(), **options)
    dialog.show()
    return dialog


def search(dialog):
    dialog.go.click()
    wait(lambda: not dialog.searching)


def rows(table):
    return [[table.item(r, c).text() for c in range(table.columnCount())]
            for r in range(table.rowCount())]


def test_nothing_is_sent_before_the_click(server, pictures):
    dialog = open_dialog(make_book(title="The Hobbit", author="Tolkien"))
    for _ in range(20):
        QApplication.processEvents()
        time.sleep(0.01)
    assert not server.asked and pictures[1:] == []
    assert dialog.text.text() == "The Hobbit Tolkien" and not dialog.use.isEnabled()
    dialog.reject()


def test_compare_and_use(server, pictures):
    server.answers = [(200, {}, [SHORT, HOBBIT])]
    book = make_book(title="The Hobbit", author="Tolkien, J.R.R.", GENRE="Audiobook",
                     LANGUAGE="English")
    before = copy.deepcopy(book)
    dialog = open_dialog(book)
    search(dialog)
    assert "2 books by title and author" in dialog.status.text()
    found = rows(dialog.found)
    assert found[0][4:6] == ["11:04 (same)", "English"] and found[0][6].startswith("Best match")
    assert found[1][0] == "The Hobbit (abridged)" and found[1][4] == "3:42 (-442 min)"
    # Only the empty fields are ticked, and equal ones cannot be.
    assert set(dialog.ticked()) == {"narrator", "series", "part", "DATE", "PUBLISHER", "ASIN",
                                    "DESCRIPTION"}
    language = next(r for r, row in enumerate(rows(dialog.values)) if row[0] == "Language")
    assert not dialog.values.item(language, 0).flags() & Qt.ItemIsUserCheckable
    assert not dialog.cover.isChecked()
    dialog.values.item(1, 0).setCheckState(Qt.Checked)
    dialog.use.click()
    values, picture = dialog.chosen[0]
    assert dialog.result() and picture is None
    assert values["author"] == "J.R.R. Tolkien" and "GENRE" not in values
    assert vars(book) == vars(before)


def test_several_books(server, pictures):
    server.answers = [(200, {}, [HOBBIT]), (200, {}, []), (200, {}, [SHORT])]
    books = [make_book(title=t) for t in ("The Hobbit", "Nothing", "Hobbit")]
    dialog = open_dialog(*books)
    assert dialog.heading.text().startswith("Book 1 of 3: The Hobbit")
    assert not dialog.finish.isEnabled()
    search(dialog)
    dialog.use.click()
    wait(lambda: not dialog.searching)
    assert "Nothing was found" in dialog.status.text() and dialog.finish.isEnabled()
    dialog.skip.click()
    wait(lambda: not dialog.searching)
    dialog.cover.setChecked(True)
    dialog.use.click()
    wait(lambda: not dialog.isVisible())
    assert set(dialog.chosen) == {0, 2} and dialog.chosen[2][1] == pictures[0]


def test_problem_and_own_words(server, pictures, monkeypatch):
    monkeypatch.setattr(lookup, "TRIES", 1)
    server.answers = [(500, {}, {}), (200, {}, [HOBBIT])]
    dialog = open_dialog(make_book(title="The Hobbit"), region="de")
    search(dialog)
    assert "error 500" in dialog.status.text() and dialog.go.text() == "Search"
    dialog.text.setText("bilbo")
    search(dialog)
    assert server.asked[1][1] == {"q": ["bilbo"], "region": ["de"]}
    assert "your text" in dialog.status.text()
    dialog.reject()


def test_stop(server, pictures, monkeypatch):
    server.answers = [(429, {"Retry-After": "20"}, {})]
    dialog = open_dialog(make_book(title="The Hobbit"))
    dialog.go.click()
    wait(lambda: server.asked)
    started = time.monotonic()
    dialog.go.click()
    assert dialog.status.text() == "Stopped." and not dialog.searching
    assert time.monotonic() - started < 1
    dialog.reject()


def test_editor_saves_only_with_ok(window, m4b, pictures):  # noqa: F811
    window.add_paths([str(m4b)])
    wait(lambda: window.rows and not window.reading)
    book = window.rows[0].book
    before = copy.deepcopy(book)
    chosen = {0: ({"PUBLISHER": "Recorded Books", "title": "Found"}, pictures[0])}

    editor = TagEditor([book], window, window.fields)
    editor._type(editor.fields["LANGUAGE"], "Typed")
    editor.use_found(chosen)
    assert editor.fields["PUBLISHER"].text() == "Recorded Books"
    assert editor.fields["LANGUAGE"].text() == "Typed" and "new cover" in editor.note.text()
    editor.reject()
    assert vars(book) == vars(before)

    editor.accept()
    window._edited([window.rows[0]])
    assert (book.title, book.get("LANGUAGE"), book.new_cover) == ("Found", "Typed", pictures[0])
    book.undo_edits()
    assert book.tags == before.tags and book.new_cover is None


def test_editor_with_several_books(pictures):
    books = [make_book(title="One"), make_book(title="Two", LANGUAGE="German")]
    editor = TagEditor(books)
    editor.use_found({1: ({"LANGUAGE": "English", "part": "2", "series": "S"}, None)})
    assert "1 of these books" in editor.note.text()
    editor._type(editor.fields["GENRE"], "Fantasy")
    assert [b.get("LANGUAGE") for b in editor._with_changes()] == ["", "English"]
    editor.accept()
    assert [(b.title, b.get("LANGUAGE"), b.series, b.genre) for b in books] == [
        ("One", "", "", "Fantasy"), ("Two", "English", "S", "Fantasy")]


def test_region_is_remembered(window, pictures):  # noqa: F811
    editor = TagEditor([make_book(title="x")], window, region="uk")
    editor.region_changed.connect(lambda r: window.store.setValue("lookup_region", r))
    dialog = open_dialog(make_book(title="x"), region=editor.region)
    dialog.region_changed.connect(editor._set_region)
    assert dialog.region.currentText() == "United Kingdom"
    dialog.region.setCurrentText("Germany")
    assert editor.region == window.store.value("lookup_region") == "de"
    dialog.reject()
