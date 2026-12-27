"""Tests for the window of the online lookup, with made-up answers."""

import copy
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QStyle, QStyleOptionViewItem, QWidget

from test_app import wait, window  # noqa: F401  (window is a fixture)
from test_engine import cover, m4b  # noqa: F401
import test_lookup
from test_lookup import (  # noqa: F401
    DEFAULTS, HOBBIT, SHORT, audnexus_chapters, make_book, server, with_chapters,
)
from converter.audio.engine import read_book
from converter.books.fields import default_fields
from converter.online import lookup
from converter.window import app
from converter.window.dialogs import TagEditor
from converter.window.lookup_dialog import NAME, NEW, NEW_NAME, OLD, REMOVES, TICK, Choice, LookupDialog, Online
from sources import audnexus, sevenseas
from converter.window.widgets import NumberBox, picture_info, wrap


@pytest.fixture
def pictures(monkeypatch, cover):  # noqa: F811
    """The covers come from here, not from the internet. It lists who asked for a small one."""
    QApplication.instance() or QApplication([])
    asked, data = [], cover if isinstance(cover, bytes) else cover.read_bytes()
    monkeypatch.setattr(lookup, "download_cover",
                        lambda source, found, stopped=None, small=False:
                        asked.append(small) or data)
    asked.append(data)
    return asked


def open_dialog(*books, covers_only=False, **options):
    options = {"sources": {s.name: s for s in DEFAULTS}, "source": "Audnexus", **options}
    dialog = LookupDialog(list(books), default_fields(), Online(**options), None, covers_only)
    dialog.show()
    return dialog


def search(dialog):
    """The first search starts by itself."""
    if not dialog.searching:
        dialog.go.click()
    wait(lambda: not dialog.searching)


def edit(table, row, column, kind, text):
    """Double-click a cell, type another text and go somewhere else."""
    table.scrollToItem(table.item(row, column))
    place = table.visualItemRect(table.item(row, column)).center()
    QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=place)
    QTest.mouseDClick(table.viewport(), Qt.LeftButton, pos=place)
    editor = next(e for e in table.viewport().findChildren(kind) if e.isVisible())
    editor.selectAll()
    target = editor.lineEdit() if isinstance(editor, NumberBox) else editor
    QTest.keyClick(target, Qt.Key_Delete)
    QTest.keyClicks(target, text)
    delegate = table.itemDelegateForColumn(column)
    delegate.commitData.emit(editor)
    delegate.closeEditor.emit(editor)
    QApplication.processEvents()


def row_of(dialog, name):
    return next(r for r in range(dialog.values.rowCount())
                if dialog.values.item(r, NAME).text() == name)


def rows(table):
    return [[table.item(r, c).text() for c in range(table.columnCount())]
            for r in range(table.rowCount())]


def test_searches_at_once(server, pictures):
    server.answers = [(200, {}, [HOBBIT])]
    dialog = open_dialog(make_book(title="The Hobbit", author="Tolkien"))
    assert dialog.searching and dialog.text.text() == "The Hobbit Tolkien"
    wait(lambda: not dialog.searching)
    assert "1 book by title and author" in dialog.status.text()
    wait(dialog.finish.isEnabled)
    wait(dialog.new_info.text)
    assert dialog.new_info.text() == picture_info(pictures[0])
    assert ", JPEG, " in dialog.new_info.text() and dialog.now_info.text() == ""
    assert True in pictures[1:] and False in pictures[1:]       # the size of the whole one is shown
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
    assert found[1][0] == "The Hobbit (abridged)" and found[1][4] == "3:42 (-7 h 22 min)"
    # Only the empty fields are ticked, and equal ones cannot be.
    assert set(dialog.ticked()) == {"narrator", "series", "part", "DATE", "PUBLISHER", "ASIN",
                                    "DESCRIPTION", "ISBN"}
    wait(dialog.finish.isEnabled)
    assert not dialog.chapters.isEnabled() and "no chapters" in dialog.names_note.text()
    language = row_of(dialog, "Language")
    assert not dialog.values.item(language, TICK).flags() & Qt.ItemIsUserCheckable
    assert not dialog.cover.isChecked()
    dialog.values.item(row_of(dialog, "Author"), TICK).setCheckState(Qt.Checked)
    wait(dialog.finish.isEnabled)
    dialog.finish.click()
    choice = dialog.chosen[0]
    values = choice.values
    assert dialog.result() and choice.cover is None and choice.chapters is None
    assert values["author"] == "J.R.R. Tolkien" and "GENRE" not in values
    assert vars(book) == vars(before)


def test_chapter_names(server, pictures):
    names = ["Prologue", "The Road"]
    server.answers = [(200, {}, [HOBBIT]), (200, {}, audnexus_chapters([0, 64], names))]
    dialog = open_dialog(with_chapters([0, 60], ["Chapter 1", "Chapter 2"]))
    search(dialog)
    wait(dialog.finish.isEnabled)
    assert rows(dialog.names_table) == [["", "0:00:00", "Chapter 1", "Prologue"],
                                        ["", "0:01:00", "Chapter 2", "The Road"]]
    assert dialog.chapters.isChecked() and dialog.tabs.tabText(1) == "Chapter titles (2)"
    dialog.finish.click()
    assert dialog.chosen[0].chapters == names


def test_editor_hides_other_names_of_a_field(pictures):
    book = make_book(title="x", DATE="2022", **{"RELEASE DATE": "2022-03-15", "OTHER": "1"})
    editor = TagEditor([book])
    assert editor.fields["DATE"].text() == "2022-03-15"
    assert [row[0] for row in rows(editor.others)] == ["OTHER"]


def test_several_books(server, pictures):
    server.answers = [(200, {}, [HOBBIT]), (200, {}, []), (200, {}, [SHORT])]
    books = [make_book(title=t) for t in ("The Hobbit", "Nothing", "Hobbit")]
    dialog = open_dialog(*books)
    assert dialog.heading.text().startswith("Book 1 of 3: The Hobbit")
    assert dialog.searching and dialog.skip.isEnabled() and not (dialog.next.isEnabled() or dialog.finish.isEnabled())
    search(dialog)
    wait(dialog.next.isEnabled)
    dialog.next.click()
    wait(lambda: not dialog.searching)
    assert "Nothing was found on Audnexus" in dialog.status.text()
    assert not dialog.warning.isVisible()       # that is no failure
    dialog.next.click()                         # uses nothing, because there is nothing
    wait(lambda: not dialog.searching)
    assert not dialog.next.isEnabled() and not dialog.skip.isEnabled()
    dialog.cover.setChecked(True)
    wait(dialog.finish.isEnabled)
    dialog.finish.click()
    wait(lambda: not dialog.isVisible())
    assert dialog.result() and set(dialog.chosen) == {0, 2} and dialog.chosen[2].cover == pictures[0]


def test_cancel_only_leaves_out_its_own_page(server, pictures):
    server.answers = [(200, {}, [HOBBIT]), (404, {}, {}), (200, {}, [HOBBIT]), (404, {}, {})]
    books = [make_book(title="The Hobbit"), make_book(title="Hobbit")]
    editor = TagEditor(books, lookup=Online(sources={s.name: s for s in DEFAULTS}, source="Audnexus"))

    def run(dialog):
        dialog.show()
        for button in (dialog.next, dialog.reject):
            search(dialog)
            wait(dialog.finish.isEnabled)
            assert dialog.ticked()
            button.click() if button is dialog.next else button()
        return dialog.result()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(LookupDialog, "exec", run)
        editor.look_up()
    assert list(editor.online) == [0] and editor.online[0].values["author"] == "J.R.R. Tolkien"
    editor.reject()


def test_problem_and_own_words(server, pictures, monkeypatch):
    monkeypatch.setattr(lookup, "TRIES", 1)
    server.answers = [(500, {}, {}), (200, {}, [HOBBIT]), (404, {}, {})]
    dialog = open_dialog(make_book(title="The Hobbit"), region="de")
    search(dialog)
    assert "failed" in dialog.status.text() and "error 500" in dialog.status.text()
    assert dialog.go.text() == "Search" and dialog.warning.isVisible()
    assert not dialog.person.isVisible()
    dialog.text.setText("bilbo")
    search(dialog)
    assert server.asked[1][1] == {"q": ["bilbo"], "region": ["de"]}
    assert "your text" in dialog.status.text()
    dialog.reject()


def test_the_field_shows_what_was_searched(server, pictures):
    """The ISBN finds nothing, so it goes on with the title and the author."""
    server.answers = [(200, {}, []), (200, {}, [HOBBIT]), (200, {}, [HOBBIT])]
    dialog = open_dialog(make_book(ISBN="9780000000019", title="The Hobbit", author="Tolkien"))
    assert dialog.text.text() == "9780000000019"
    search(dialog)
    assert dialog.text.text() == "The Hobbit Tolkien"
    assert dialog.status.text() == (
        "Nothing for ISBN 9780000000019. Found 1 book by title and author: The Hobbit Tolkien")
    asked = len(server.asked)
    dialog.go.click()           # asks for the same again, and not for the ISBN first
    wait(lambda: not dialog.searching)
    assert len(server.asked) == asked + 1 and server.asked[-1] == server.asked[-2]
    assert dialog.text.text() == "The Hobbit Tolkien" and "by title and author" in dialog.status.text()
    dialog.reject()


def type_and_enter(dialog, text):
    dialog.text.selectAll()
    QTest.keyClicks(dialog.text, text)
    QTest.keyClick(dialog.text, Qt.Key_Return)
    wait(lambda: not dialog.searching)


@pytest.mark.parametrize("typed", ["9780000000019", "978-0-00-000001-9"])
def test_a_typed_isbn_is_what_is_searched(server, pictures, typed):
    """Also if it is the one of the book, which found nothing before. Then nothing else is searched."""
    server.answers = [(200, {}, []), (200, {}, [HOBBIT])] + [(200, {}, [])] * 9
    dialog = open_dialog(make_book(ISBN="9780000000019", title="The Hobbit", author="Tolkien"))
    search(dialog)
    assert dialog.text.text() == "The Hobbit Tolkien"
    asked = len(server.asked)
    for again in range(1, 3):           # Enter a second time asks for the same
        type_and_enter(dialog, typed)
        assert len(server.asked) == asked + again and server.asked[-1] == server.asked[0]
        assert dialog.text.text() == typed
        assert dialog.status.text().startswith("Nothing was found for ISBN 9780000000019 on ")
    dialog.region.setCurrentIndex((dialog.region.currentIndex() + 1) % dialog.region.count())
    dialog._other_region()              # it stays what the user wants
    assert dialog.text.text() == typed and dialog.text.isModified()
    dialog.reject()


def test_a_typed_isbn_that_finds_the_book(server, pictures):
    server.answers = [(200, {}, []), (200, {}, [HOBBIT]), (200, {}, [HOBBIT])] + [(200, {}, [HOBBIT])] * 5
    dialog = open_dialog(make_book(ISBN="9780000000019", title="The Hobbit", author="Tolkien"))
    search(dialog)
    type_and_enter(dialog, "978-1-4703-3758-2")
    assert dialog.text.text() == "978-1-4703-3758-2"
    assert dialog.status.text() == "Found 1 book by ISBN: 9781470337582"
    dialog.reject()


def test_enter_during_a_search(server, pictures):
    """Other words start a new search, instead of only stopping the old one."""
    server.answers = [(429, {"Retry-After": "20"}, {}), (200, {}, [HOBBIT])]
    dialog = open_dialog(make_book(title="The Hobbit"))
    wait(lambda: server.asked)
    type_and_enter(dialog, "bilbo")
    assert server.asked[-1][1]["q"] == ["bilbo"] and "bilbo" in dialog.status.text()
    dialog.reject()


def test_the_field_stays_when_nothing_was_found(server, pictures):
    server.answers = [(200, {}, [])] * 9
    dialog = open_dialog(make_book(ISBN="9780000000019", title="The Hobbit", author="Tolkien"))
    search(dialog)
    assert "Nothing was found" in dialog.status.text() and dialog.text.text() == "9780000000019"
    dialog.reject()


def test_another_region_starts_with_the_best_way(server, pictures):
    server.answers = [(200, {}, []), (200, {}, [HOBBIT]), (200, {}, [HOBBIT])] + [(200, {}, [])] * 20
    dialog = open_dialog(make_book(ISBN="9780000000019", title="The Hobbit", author="Tolkien"))
    search(dialog)
    assert dialog.text.text() == "The Hobbit Tolkien"
    dialog.region.setCurrentIndex((dialog.region.currentIndex() + 1) % dialog.region.count())
    dialog._other_region()
    assert dialog.text.text() == "9780000000019"
    wait(lambda: not dialog.searching)
    dialog.text.setText("my own words")
    dialog.region.setCurrentIndex((dialog.region.currentIndex() + 1) % dialog.region.count())
    dialog._other_region()
    assert dialog.text.text() == "my own words"
    dialog.reject()


def test_what_somebody_types_during_a_search_stays(server, pictures):
    server.answers = [(200, {}, []), (200, {}, [HOBBIT])]
    dialog = open_dialog(make_book(ISBN="9780000000019", title="The Hobbit", author="Tolkien"))
    dialog.text.setText("something else")
    wait(lambda: not dialog.searching)
    assert dialog.text.text() == "something else"
    dialog.reject()


def test_stop(server, pictures, monkeypatch):
    server.answers = [(429, {"Retry-After": "20"}, {})]
    dialog = open_dialog(make_book(title="The Hobbit"))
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
    names = ["Prologue", *book.chapter_names[1:]]
    chosen = {0: Choice({"PUBLISHER": "Recorded Books", "title": "Found"}, pictures[0], names)}

    editor = TagEditor([book], window, window.fields)
    editor._type(editor.fields["LANGUAGE"], "Typed")
    editor.use_found(chosen)
    assert editor.fields["PUBLISHER"].text() == "Recorded Books"
    assert editor.fields["LANGUAGE"].text() == "Typed"
    assert "cover and chapters" in editor.note.text()
    editor.reject()
    assert vars(book) == vars(before)

    editor.accept()
    window._edited([window.rows[0]])
    assert (book.title, book.get("LANGUAGE"), book.new_cover) == ("Found", "Typed", pictures[0])
    assert book.chapter_names == names
    again = read_book(m4b, app.engine.find_tools())
    window.edits.apply(again)
    assert again.chapter_names == names and again.title == "Found"
    book.undo_edits()
    assert book.chapter_names == before.chapter_names and not book.is_edited()
    assert book.tags == before.tags and book.new_cover is None


def test_editor_with_several_books(pictures):
    books = [make_book(title="One"), make_book(title="Two", LANGUAGE="German")]
    editor = TagEditor(books)
    editor.use_found({1: Choice({"LANGUAGE": "English", "part": "2", "series": "S"})})
    assert "1 of these books" in editor.note.text()
    editor._type(editor.fields["GENRE"], "Fantasy")
    assert [b.get("LANGUAGE") for b in editor._with_changes()] == ["", "English"]
    editor.accept()
    assert [(b.title, b.get("LANGUAGE"), b.series, b.genre) for b in books] == [
        ("One", "", "", "Fantasy"), ("Two", "English", "S", "Fantasy")]


def test_found_values_can_be_edited(server, pictures):
    server.answers = [(200, {}, [HOBBIT]), (404, {}, {})]
    dialog = open_dialog(make_book(title="The Hobbit", author="Tolkien", LANGUAGE="English",
                                   GENRE="Audiobook"))
    search(dialog)
    wait(dialog.finish.isEnabled)
    values, table = dialog.ticked(), dialog.values
    assert "author" not in values and "LANGUAGE" not in values and "GENRE" not in values
    edit(table, row_of(dialog, "Author"), NEW, QLineEdit, "J. R. R. Tolkien")
    edit(table, row_of(dialog, "Language"), NEW, QLineEdit, "British English")
    edit(table, row_of(dialog, "Part"), NEW, NumberBox, "x2")
    edit(table, row_of(dialog, "Genre"), NEW, QLineEdit, "")
    assert table.item(row_of(dialog, "Genre"), NEW).text() == REMOVES
    assert table.item(row_of(dialog, "Description"), NEW).text() == "One & two\nThree\nfour"
    table.cellWidget(row_of(dialog, "Description"), NEW).setPlainText("Mine")
    assert dialog.ticked() == {**values, "author": "J. R. R. Tolkien", "part": "2", "GENRE": "",
                               "LANGUAGE": "British English", "DESCRIPTION": "Mine"}
    # What the book has already changes nothing, so it cannot be ticked.
    edit(table, row_of(dialog, "Author"), NEW, QLineEdit, "Tolkien")
    assert "author" not in dialog.ticked()
    dialog.finish.click()
    assert dialog.chosen[0].values["GENRE"] == ""


def test_found_chapter_names_can_be_edited(server, pictures):
    server.answers = [(200, {}, [HOBBIT]),
                      (200, {}, audnexus_chapters([0, 64], ["Prologue", "The Road"]))]
    dialog = open_dialog(with_chapters([0, 60], ["Chapter 1", "A name"]))
    search(dialog)
    wait(dialog.finish.isEnabled)
    dialog.tabs.setCurrentIndex(1)
    QApplication.processEvents()
    assert not dialog.chapters.isChecked()
    edit(dialog.names_table, 1, NEW_NAME, QLineEdit, "Mine")
    assert dialog.chapters.isChecked()
    edit(dialog.names_table, 0, NEW_NAME, QLineEdit, "")
    dialog.finish.click()
    assert dialog.chosen[0].chapters == ["Chapter 1", "Mine"]          # only what has a tick


def test_another_source(server, pictures):
    server.answers = [(200, {}, [HOBBIT]), (200, {}, [{
        "link": server.address + "/x/", "title": {"rendered": "The Hobbit"}}]),
        (200, {}, b'<div id="volume-meta"><p><b>Length:</b> 11 hrs</p>'
                  b'<div id="single-book-retailers">')]
    dialog = open_dialog(make_book(title="The Hobbit", author="Tolkien"))
    search(dialog)
    wait(dialog.finish.isEnabled)
    dialog.place.setCurrentText("Seven Seas")
    assert dialog.online.source == "Seven Seas" and not dialog.region.isVisible()
    assert dialog.text.text() == "The Hobbit" and not dialog.found.rowCount()
    search(dialog)                                  # it searches by itself
    wait(dialog.finish.isEnabled)
    assert rows(dialog.found)[0][4] == "11:00 (-4 min)"
    assert dialog.ticked()["PUBLISHER"] == "Seven Seas Siren"
    dialog._set_value(row_of(dialog, "Publisher"), "Mine", True)
    asked = len(server.asked)
    dialog.place.setCurrentText("Audnexus")
    wait(dialog.finish.isEnabled)
    assert rows(dialog.found)[0][4] != "11:00 (-4 min)"
    dialog.place.setCurrentText("Seven Seas")       # as it was left, without asking anything
    wait(dialog.finish.isEnabled)
    assert dialog.ticked()["PUBLISHER"] == "Mine" and not dialog.searching
    assert len(server.asked) == asked
    server.answers = [(200, {}, [])] * 3
    dialog.go.click()                               # the same words again: ask the site
    wait(lambda: not dialog.searching)
    assert len(server.asked) > asked and not dialog.found.rowCount()
    dialog.reject()


def test_back(server, pictures):
    data = pictures[0]
    server.answers = [(200, {}, [HOBBIT]), (404, {}, {}), (200, {}, [HOBBIT]), (404, {}, {})]
    dialog = open_dialog(make_book(title="The Hobbit", author="Tolkien"),
                         make_book(title="Hobbit", author="Tolkien"),
                         read_cover=lambda book: data)
    search(dialog)
    wait(dialog.next.isEnabled)
    assert not dialog.now.picture.isNull()
    assert not dialog.back.isEnabled()
    dialog._set_value(row_of(dialog, "Author"), "First", True)
    dialog.cover.setChecked(True)
    dialog.next.click()
    wait(lambda: not dialog.searching)
    wait(dialog.finish.isEnabled)
    dialog._set_value(row_of(dialog, "Author"), "Second", True)
    asked = len(server.asked)
    dialog.back.click()
    assert "Book 1 of 2" in dialog.heading.text()
    wait(dialog.next.isEnabled)
    assert dialog.ticked()["author"] == "First" and dialog.cover.isChecked()
    dialog._set_value(row_of(dialog, "Author"), "Changed", True)
    wait(lambda: dialog.options.original)
    dialog.next.click()
    wait(dialog.finish.isEnabled)
    assert dialog.ticked()["author"] == "Second" and len(server.asked) == asked
    dialog.back.click()
    wait(dialog.next.isEnabled)
    assert dialog.ticked()["author"] == "Changed"
    dialog.cover.setChecked(False)
    dialog._tick_all()
    if dialog.ticked():
        dialog._tick_all()
    dialog.next.click()             # nothing after all for the first book
    wait(dialog.finish.isEnabled)
    dialog.finish.click()
    assert list(dialog.chosen) == [1] and dialog.chosen[1].values["author"] == "Second"


def test_box_for_all_values(server, pictures):
    server.answers = [(200, {}, [HOBBIT]), (404, {}, {})]
    dialog = open_dialog(make_book(title="The Hobbit", author="Tolkien", GENRE="Audiobook"))
    assert not dialog.all.isEnabled()
    search(dialog)
    wait(dialog.finish.isEnabled)
    box, order = dialog.all, rows(dialog.values)
    assert box.checkState() == Qt.PartiallyChecked and box.accessibleName() == "Select all"
    dialog._edit_value(row_of(dialog, "Genre"), "")     # removes the tag
    dialog._set_value(row_of(dialog, "Genre"), "", False)
    QTest.mouseClick(box, Qt.LeftButton)
    assert box.checkState() == Qt.Checked and box.accessibleName() == "Deselect all"
    ticked = dialog.ticked()
    assert "author" in ticked
    assert "GENRE" not in ticked and "title" not in ticked      # the title is the same
    QTest.keyClick(box, Qt.Key_Space)
    assert box.checkState() == Qt.Unchecked and not dialog.ticked()
    assert [r[1:3] for r in rows(dialog.values)] == [r[1:3] for r in order]
    dialog.values.item(row_of(dialog, "Author"), TICK).setCheckState(Qt.Checked)
    assert box.checkState() == Qt.PartiallyChecked
    dialog.reject()


def test_places_without_a_cover(server, pictures, monkeypatch):
    """Only the drawn book, and below it that the picture is still on its way."""
    ready = threading.Event()
    monkeypatch.setattr(lookup, "download_cover", lambda *a, **k: ready.wait(20) and None)
    bare = {key: value for key, value in SHORT.items() if key != "image"}
    server.answers = [(200, {}, [HOBBIT, bare])]
    dialog = open_dialog(make_book(title="The Hobbit", author="Tolkien"))
    search(dialog)
    with_cover = next(i for i, r in enumerate(dialog.results) if r.cover)
    dialog.found.selectRow(with_cover)
    wait(lambda: dialog.new_info.text() == "Loading…")
    assert dialog.new.picture.isNull() and dialog.new.text == ""
    ready.set()             # and then it cannot be read
    wait(lambda: dialog.new_info.text() == "")
    assert dialog.new.text == ""
    dialog.found.selectRow(1 - with_cover)
    wait(lambda: not dialog.waiting)
    assert dialog.new_info.text() == dialog.new.text == "" and not dialog.selected().cover
    dialog.reject()


def test_only_covers(server, pictures):
    server.answers = [(200, {}, [HOBBIT]), (404, {}, {})]
    dialog = open_dialog(make_book(title="The Hobbit", author="Tolkien"), covers_only=True)
    search(dialog)
    wait(dialog.finish.isEnabled)
    wait(lambda: dialog.options.original)
    assert not dialog.tabs.isVisible() and dialog.cover.isChecked()
    assert dialog.now.picture.isNull() and dialog.now.text == dialog.now_info.text() == ""
    assert ", JPEG, " in dialog.new_info.text() + dialog.options.after.text()
    dialog.options.kind.setCurrentText("PNG")
    dialog.finish.click()
    assert dialog.chosen[0].cover.startswith(b"\x89PNG") and not dialog.chosen[0].values


def click_header(dialog, column):
    header = dialog.found.horizontalHeader()
    place = QPoint(header.sectionViewportPosition(column) + 20, header.height() // 2)
    QTest.mouseClick(header.viewport(), Qt.LeftButton, pos=place)


def test_sort_the_results(server, pictures, monkeypatch):
    names = [("Tale Vol. 2", "B", "2", 300), ("Tale Vol. 10", "A", "10", 0), ("Tale Vol. 1", "", "1", 90)]
    found = [lookup.Found(title, address="https://api.audnex.us/" + part, minutes=minutes, values={
        "title": title, "author": author, "series": "Tale", "part": part})
        for title, author, part, minutes in names]
    monkeypatch.setattr(lookup, "find", lambda source, book, *a: (lookup.searches(book, source)[0], found))
    monkeypatch.setattr(lookup, "details", lambda source, result, stopped=None: result)
    dialog = open_dialog(make_book(title="Tale Vol. 2", author="B", part="2"),
                         make_book(title="Tale Vol. 2", author="B"))
    search(dialog)
    dialog.clear = True
    dialog._sort(-1, Qt.AscendingOrder)
    wait(lambda: len(dialog.icons) == 3)
    shown = lambda column=0: [row[column] for row in rows(dialog.found)]
    best = shown()
    assert best == [name[0] for name in names] and dialog.selected() is found[0]
    count = len(pictures)
    click_header(dialog, 0)
    assert shown() == ["Tale Vol. 1", "Tale Vol. 2", "Tale Vol. 10"]
    # The same one is selected, and it is still the best match.
    assert dialog.selected() is found[0] and dialog.found.item(1, 6).text() == "Best match"
    assert dialog.found.item(1, 0).font().bold() and not dialog.found.item(0, 0).font().bold()
    click_header(dialog, 0)
    assert shown() == ["Tale Vol. 10", "Tale Vol. 2", "Tale Vol. 1"]
    click_header(dialog, 0)
    assert shown() == best
    # Series with part, and what is empty is last in both directions.
    click_header(dialog, 3)
    assert shown(3) == ["Tale 1", "Tale 2", "Tale 10"]
    click_header(dialog, 1)
    assert shown(1) == ["A", "B", ""]
    click_header(dialog, 1)
    assert shown(1) == ["B", "A", ""]
    click_header(dialog, 4)
    assert shown() == ["Tale Vol. 1", "Tale Vol. 2", "Tale Vol. 10"]
    click_header(dialog, 4)
    assert shown() == ["Tale Vol. 2", "Tale Vol. 1", "Tale Vol. 10"] and len(pictures) == count
    assert all(not dialog.found.item(row, 0).icon().isNull() for row in range(3))

    # Rows and results fit together everywhere.
    dialog.found.selectRow(1)
    assert dialog.selected() is found[2] and dialog.chosen_result() == 2
    place = dialog.found.visualItemRect(dialog.found.item(1, 0)).center()
    asked = []
    monkeypatch.setattr(dialog, "_result_menu", asked.append)
    monkeypatch.setattr("converter.window.widgets.open_menu", lambda menu, point: None)
    dialog._show_result_menu(place)
    assert asked == [2]
    # Another book and back: the order stays, and so does what was selected.
    wait(lambda: not dialog.waiting)
    dialog.go_to(1)
    wait(lambda: not dialog.searching)
    assert shown() == ["Tale Vol. 2", "Tale Vol. 1", "Tale Vol. 10"]
    assert dialog.chosen_result() == 0          # the best match, in whatever row it is
    dialog.go_to(0)
    assert dialog.chosen_result() == 2
    dialog.reject()


def test_check_and_saved_page(server, pictures, tmp_path, monkeypatch):
    server.answers = [(202, {}, b"captcha")]
    dialog = open_dialog(make_book(title="The Hobbit", author="Tolkien"), source="Seven Seas")
    search(dialog)
    text = dialog.status.text()
    assert text.startswith("The search on Seven Seas failed.") and "you are a person" in text
    assert "or open a saved page" in text and dialog.person.isVisible()
    assert dialog.warning.isVisible() and "color" in dialog.status.styleSheet()
    assert dialog.saved_button.isVisible()
    monkeypatch.setattr("converter.window.check_window.make_reader", lambda *_: None)
    dialog._open_check()
    assert "save it" in dialog.status.text()
    page = tmp_path / "book.html"
    page.write_text(f'<!-- saved from url=(0030){server.address}/books/x/ -->'
                    '<h2 class="topper">The Hobbit (Audiobook)</h2><div id="volume-meta">'
                    '<p><b>Length:</b> 11 hrs</p><div id="single-book-retailers">')
    dialog.open_page(page)
    wait(dialog.finish.isEnabled)
    assert rows(dialog.found)[0][4] == "11:00 (-4 min)" and not dialog.person.isVisible()
    assert not dialog.warning.isVisible() and not dialog.status.styleSheet()
    page.write_text("something else")
    dialog.open_page(page)
    assert "cannot be read" in dialog.status.text() or "not a page" in dialog.status.text()
    dialog.reject()


def test_a_source_without_saved_pages(server, pictures, tmp_path):
    server.answers = [(403, {}, b"")]
    dialog = open_dialog(make_book(title="The Hobbit", author="Tolkien"))
    search(dialog)
    text = dialog.status.text()
    assert "The search on Audnexus failed." in text and "small window" in text and "saved" not in text
    assert dialog.person.isVisible() and not dialog.saved_button.isVisible()
    dialog._fill_menu()
    assert len(dialog.menu.actions()) == 1
    page = tmp_path / "book.html"
    page.write_text("<html>")
    dialog.open_page(page)
    assert "Audnexus cannot read saved pages" in dialog.status.text() and dialog.failed
    dialog.reject()


def test_details_that_fail(server, pictures):
    seas = {"link": server.address + "/books/x/", "title": {"rendered": "The Hobbit (Audiobook)"}}
    other = {"link": server.address + "/books/y/", "title": {"rendered": "Hobbit 2"}}
    server.answers = [(200, {}, [seas, other]), (400, {}, b""),
                      (200, {}, b'<h2 class="topper">Hobbit 2</h2>')]
    dialog = open_dialog(make_book(title="The Hobbit"), source="Seven Seas")
    search(dialog)
    dialog.found.selectRow(0)
    wait(lambda: dialog.failed)
    assert dialog.status.text().startswith("The details from Seven Seas could not be read.")
    dialog.found.selectRow(1)
    wait(lambda: not dialog.failed)
    assert dialog.status.text().startswith("Found 2 books") and not dialog.warning.isVisible()
    dialog.reject()


def test_drop_a_page_anywhere(server, pictures, tmp_path, monkeypatch):
    server.answers = [(200, {}, [{**HOBBIT, "summary": "long " * 200}]), (404, {}, {})]
    dialog = open_dialog(make_book(title="The Hobbit", DESCRIPTION="old " * 200))
    search(dialog)
    wait(dialog.finish.isEnabled)
    page = tmp_path / "book.html"
    page.write_text("<html>")
    got = []
    monkeypatch.setattr(dialog, "open_page", got.append)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(page))])
    seen = [w for w in dialog.findChildren(QWidget) if w.isVisible() and w.window() is dialog]
    assert len(seen) > 40
    for widget in seen:
        got.clear()
        middle = QPointF(widget.rect().center())
        enter = QDragEnterEvent(middle.toPoint(), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(widget, enter)
        assert enter.isAccepted(), widget
        QApplication.sendEvent(widget, QDropEvent(middle, Qt.CopyAction, mime, Qt.LeftButton,
                                                  Qt.NoModifier))
        assert [Path(p) for p in got] == [page], widget
    dialog.reject()


def test_source_with_a_mistake(server, pictures, monkeypatch):
    told = []
    monkeypatch.setattr("sys.excepthook", lambda *error: told.append(error))
    monkeypatch.setattr(sevenseas.source, "search", lambda *_: 1 / 0, raising=False)
    dialog = open_dialog(make_book(title="x"), source="Seven Seas")
    search(dialog)
    assert "Seven Seas does not work: ZeroDivisionError" in dialog.status.text() and told
    dialog.reject()


def test_source_that_never_answers(server, pictures, monkeypatch):
    monkeypatch.setattr("converter.window.lookup_dialog.PATIENCE", 0.1)
    monkeypatch.setattr(sevenseas.source, "search", lambda *_: time.sleep(1), raising=False)
    dialog = open_dialog(make_book(title="x"), source="Seven Seas")
    search(dialog)
    assert dialog.status.text() == ("The search on Seven Seas failed. Seven Seas takes too long. "
                                    "Try again later.")
    dialog.reject()


def test_place_is_remembered(window, pictures, server, monkeypatch):  # noqa: F811
    server.answers = [(404, {}, {})] * 5
    window.lookup.sources = {test_lookup.AUDNEXUS.name: test_lookup.AUDNEXUS}
    window.lookup.region = "uk"
    editor = TagEditor([make_book(title="x")], window, lookup=window.lookup)
    dialog = LookupDialog([make_book(title="x")], default_fields(), editor.lookup)
    assert dialog.region.currentText() == "Audible UK"
    dialog.region.setCurrentText("Audible Germany")
    dialog.region.activated.emit(dialog.region.currentIndex())
    assert window.lookup.region == "de"
    dialog.reject()


def test_menu_of_a_result(server, pictures, monkeypatch):
    server.answers = [(200, {}, [HOBBIT])]
    dialog = open_dialog(make_book(title="The Hobbit"))
    search(dialog)
    monkeypatch.setattr(audnexus, "ADDRESS", "https://api.audnex.us")
    monkeypatch.setattr(dialog.source, "hosts", ("https://api.audnex.us",))
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    browser, copy_link = dialog._result_menu(0).actions()
    assert browser.text() == "Open in browser" and copy_link.text() == "Copy link"
    browser.trigger()
    page = f"https://api.audnex.us/books/{HOBBIT['asin']}?region=us"
    assert opened == [page]
    copy_link.trigger()
    assert QApplication.clipboard().text() == page
    dialog.results[0].key = "no page"
    assert not dialog._result_menu(0).actions()[0].isEnabled()
    dialog.reject()


def test_editor_opens_at_the_description(pictures):
    editor = TagEditor([make_book(title="X")], None, default_fields(), start="DESCRIPTION")
    editor.show()
    QApplication.processEvents()
    assert editor.focusWidget() is editor.fields["DESCRIPTION"] or (
        editor.fields["DESCRIPTION"].isAncestorOf(editor.focusWidget()))
    editor.reject()


def test_long_texts_can_be_read(server, pictures):
    server.answers = [(200, {}, [{**HOBBIT, "summary": "A found line.<br>" * 60}])]
    old = "<p>Kept <b>as it is</b></p>\n" + "One more line.\n" * 60
    book = make_book(title="The Hobbit")
    book.set("DESCRIPTION", old.strip())
    book.set("narrator", "<i>Somebody</i>")
    dialog = open_dialog(book)
    dialog.resize(1200, 800)
    search(dialog)
    table, row = dialog.values, row_of(dialog, "Description")
    current, found = table.cellWidget(row, OLD), table.cellWidget(row, NEW)
    assert current.toPlainText() == old.strip() and current.isReadOnly() and not found.isReadOnly()
    # HTML is shown as it is stored, in the same kind of box for both.
    assert "&lt;b&gt;as it is&lt;/b&gt;" in current.toolTip()
    assert table.item(row_of(dialog, "Narrator"), OLD).toolTip() == (
        "<p>&lt;i&gt;Somebody&lt;/i&gt;</p>")
    for text in (current, found):
        assert text.toolTip().startswith("<p>") and text.toolTip().count("<br>") == 39
        assert text.toolTip().endswith(" …</p>")

    def wheel(steps):
        table.scrollToItem(table.item(row, NEW))
        QApplication.processEvents()
        place = QPointF(current.viewport().rect().center())
        event = QWheelEvent(place, current.viewport().mapToGlobal(place), QPoint(),
                            QPoint(0, steps * 120), Qt.NoButton, Qt.NoModifier,
                            Qt.NoScrollPhase, False)
        QApplication.sendEvent(current.viewport(), event)
        return event.isAccepted()

    bar = current.verticalScrollBar()
    wheel(-3)
    assert bar.value() > 0
    bar.setValue(0)
    # At its end it leaves the wheel to the table.
    assert not wheel(3)
    assert found.geometry() == table.visualItemRect(table.item(row, NEW))

    found.setPlainText("My own")
    assert dialog.ticked()["DESCRIPTION"] == "My own" and found.toolTip() == "<p>My own</p>"
    found.setPlainText("")
    assert dialog.ticked()["DESCRIPTION"] == "" and found.placeholderText() == REMOVES
    dialog.reject()


def test_no_frame_around_a_cell(server, pictures):
    server.answers = [(200, {}, [HOBBIT, SHORT])]
    dialog = open_dialog(make_book(title="The Hobbit"))
    search(dialog)
    option, index = QStyleOptionViewItem(), dialog.found.model().index(0, 1)
    option.state |= QStyle.State_HasFocus | QStyle.State_Selected
    dialog.found.itemDelegate().initStyleOption(option, index)
    assert not option.state & QStyle.State_HasFocus and option.state & QStyle.State_Selected
    dialog.found.selectRow(0)
    QTest.keyClick(dialog.found, Qt.Key_Down)       # the selected row follows the keyboard
    assert [i.row() for i in dialog.found.selectionModel().selectedRows()] == [1]
    dialog.reject()


def test_wrap():
    assert wrap("a < b\nc\n\nd") == "<p>a &lt; b<br>c</p><p>d</p>" and wrap(" ") == ""
    assert len(wrap("x" * 9000)) < 2100
