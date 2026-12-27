"""Tests that everything that can be edited is really stored and shown, also if it was empty."""

import copy
from itertools import permutations

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget

from test_app import window  # noqa: F401
from test_lookup import make_book
from converter.audio import engine
from converter.books import history
from converter.books.edits import EditStore
from converter.books.fields import default_columns, default_fields
from converter.online import lookup
from converter.window.book_info import DIFFERENT
from converter.window.dialogs import TagEditor
from converter.window.series_view import SeriesView
from converter.window.table import Row
from converter.window.widgets import NumberBox
from sources.audnexus import source as AUDNEXUS

EDITABLE = [field.name for field in default_columns() if not field.is_info]


def cell(window, name, row=0):  # noqa: F811
    column = [field.name for field in window.model.fields].index(name)
    return window.model.index(row, column)


@pytest.mark.parametrize("name", EDITABLE)
def test_every_column_from_empty(window, tmp_path, name):  # noqa: F811
    book = make_book()
    book.path, book.size = tmp_path / "x.m4b", 5
    before = copy.deepcopy(book)
    window.model.add(Row(book))
    value = "2020-01-02" if name == "DATE" else "3"
    assert window.model.data(cell(window, name), Qt.EditRole) == ""
    assert window.model.setData(cell(window, name), value)
    assert window.model.data(cell(window, name)) == value == book.get(name)
    assert window.model.data(cell(window, name), Qt.FontRole).bold() and book.is_edited()
    # Nothing else that is shown has changed.
    assert [n for n in EDITABLE if book.get(n)] == [name]
    EditStore(tmp_path).remember([book])
    again = copy.deepcopy(before)
    EditStore(tmp_path).apply(again)
    assert again.get(name) == value
    assert window.model.setData(cell(window, name), "") and book.get(name) == ""
    assert book.tags == {} and not book.is_edited()


NUMBERED = {"PART": ["3"], "SERIES-PART": ["3"], "SERIES INDEX": ["3"], "BOOKNUMBER": ["3"]}


@pytest.mark.parametrize("tags", [
    {"SERIES": ["S"], "PART": ["3"]}, {"PART": ["3"]}, {"SERIES INDEX": ["3"], "PART": ["4"]}, NUMBERED,
    {"SHOW": ["S"], "EPISODE_ID": ["3"]}, {"SHOW": ["S; T"], "PART": ["3"], "MOVEMENTNAME": ["Other"], "MOVEMENT": ["9"]},
    {"MOVEMENTNAME": ["S"], "MOVEMENT": ["3/7"]}, {"GROUPING": ["Fiction; S #3"]},
    {"SERIES": ["S"], "SHOW": ["Other"], "EPISODE_ID": ["9"], "GROUPING": ["Other #9"]},
    {"TITLE": ["T", "U"]}, {"TITLE": ["Chapter 1"], "ALBUM": ["T"]},
    {"ARTIST": ["A"], "AUTHOR": ["A"], "ALBUMARTIST": ["A"], "COMPOSER": ["N"], "NARRATOR": ["N"]},
    {"DATE": ["2020"], "RELEASEDATE": ["2021-02-03"], "PUBLISHDATE": ["2022"]},
    {"RELEASEDATE": ["2020-02-03"], "DATE": ["2020"], "PUBLISHDATE": ["2020-02-03"]},
    {"PUBLISHER": ["P"], "LABEL": ["Q"], "ORGANIZATION": ["P"]}, {"DESCRIPTION": ["D"], "LONGDESCRIPTION": ["D and more"]},
], ids=lambda tags: "+".join(tags))
def test_removing_other_tags_changes_no_field(window, tags):  # noqa: F811
    """One by one and all at once, in one book and in two, and undoing it brings back what was there."""
    def book():
        return engine.Book(engine.Path("x.m4b"), tags=copy.deepcopy(tags), file_tags=copy.deepcopy(tags))
    names = [field.name for field in default_fields()]
    for count in (1, 2):
        first = TagEditor([book() for _ in range(count)], window, default_fields())
        others = [name for name, *_ in first._rows()]
        for chosen in [[name] for name in others] + [others]:
            books = [book() for _ in range(count)]
            rows, before = [Row(one) for one in books], [{name: one.get(name) for name in names} for one in books]
            steps = history.History(rows)
            for row in rows:
                row.known = history.State.of(row.book)
            editor = TagEditor(books, window, default_fields())
            editor.others.clearSelection()
            editor.others.setSelectionMode(editor.others.SelectionMode.MultiSelection)
            for number, (name, *_) in enumerate(editor._rows()):
                if name in chosen:
                    editor.others.selectRow(number)
            editor.remove_tags()
            assert len(editor.done_steps) == bool(chosen)
            editor.accept()
            assert [{name: one.get(name) for name in names} for one in books] == before, chosen
            assert not any(name in one.tags for name in chosen for one in books)
            steps.edited(rows)
            steps.go()
            assert all(one.tags == tags for one in books)


@pytest.mark.parametrize("tag", NUMBERED)
def test_an_empty_part_is_empty_everywhere(tag):
    for series in ({}, {"SERIES": ["S"]}):
        book = engine.Book(engine.Path("x.m4b"), tags={**series, "PART": ["3"], tag: ["3"]})
        book.set("part", "")
        assert book.part == "" and book.tags == series


@pytest.mark.parametrize("order", permutations(["title", "series", "part"]))
def test_part_and_series_in_any_order(window, order):  # noqa: F811
    values = {"title": "T", "series": "S", "part": "3"}
    window.model.add(Row(make_book()))
    for name in order:
        window.model.setData(cell(window, name), values[name])
    book = window.rows[0].book
    tags = copy.deepcopy(book.tags)
    assert {name: book.get(name) for name in values} == values
    book.set("series", "")
    assert (book.series, book.part) == ("", "3")
    book.set("series", "Other")
    assert (book.series, book.part) == ("Other", "3")
    book.undo_edits()
    assert (book.series, book.part) == ("", "")


@pytest.mark.parametrize("count", [1, 2])
@pytest.mark.parametrize("first, then", [("series", "part"), ("part", "series")])
def test_part_in_the_tag_editor(window, count, first, then):  # noqa: F811
    books, values = [make_book(title=str(n)) for n in range(count)], {"series": "S", "part": "3"}
    for name in (first, then):
        editor = TagEditor(books, window, default_fields())
        editor._type(editor.fields[name], values[name])
        editor.accept()
        assert all(book.get(name) == values[name] for book in books)
        assert TagEditor(books, window, default_fields()).fields[name].text() == values[name]
    assert all((book.series, book.part) == ("S", "3") for book in books)


@pytest.mark.parametrize("tags, series, part", [
    ({"SERIES-PART": ["4"]}, "", "4"), ({"PART": ["4; 5"]}, "", "4"), ({"SERIES INDEX": ["2"]}, "", "2"),
    ({"TRACKNUMBER": ["7/12"], "DISCNUMBER": ["1"], "MOVEMENT": ["3"], "VOLUME": ["11"]}, "", ""),
    ({"GROUPING": ["Saga #2"]}, "Saga", "2"), ({"MOVEMENTNAME": ["M"], "MOVEMENT": ["3/9"]}, "M", "3")])
def test_part_that_the_file_has(tags, series, part):
    book = make_book()
    book.tags = {name: list(values) for name, values in tags.items()}
    assert (book.series, book.part) == (series, part)
    book.set("series", "")
    assert (book.series, book.part) == ("", "" if "GROUPING" in tags else part)
    book.set("part", "")
    assert (book.series, book.part) == ("", "")
    book.set("part", "9")
    book.set("series", "New")
    assert (book.series, book.part) == ("New", "9")
    assert book.tags["SERIES"] == ["New"] and book.tags["SERIES-PART"] == ["9"]


def test_part_without_a_series_elsewhere(window):  # noqa: F811
    book = make_book(title="Some Tale", part="3")
    window.model.add(Row(book))
    window.table.selectRow(0)
    assert "none, part 3" in window.info.text() and "together with a series" in window.info.text()
    assert all("3" not in search.text for search in lookup.searches(book, AUDNEXUS))
    book.set("series", "Saga")
    window._show_details()
    assert "Saga, part 3" in window.info.text() and "together with" not in window.info.text()
    assert engine.is_reserved("SERIES-PART") is False


CLICK_ELSEWHERE = "click elsewhere"
KEYS = [Qt.Key_Return, Qt.Key_Enter, Qt.Key_Tab, Qt.Key_Escape, CLICK_ELSEWHERE]


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("name, before", [("part", ""), ("part", "2"), ("part", "1-3"), ("DATE", ""),
                                          ("DATE", "2019"), ("author", ""), ("author", "Somebody")])
def test_keys_that_end_an_edit_in_the_list(window, name, before, key):  # noqa: F811
    for number in range(2):
        window.model.add(Row(make_book(title=f"T{number}", series="S", **{name: before})))
    window.show()
    table = window.table
    book = window.rows[0].book
    tags = copy.deepcopy(book.tags)

    def edit(typed):
        index = table.sorter.mapFromSource(cell(window, name))
        table.setCurrentIndex(index)
        table.setFocus()
        QTest.keyClick(table, Qt.Key_F2)
        editor = next(e for e in table.viewport().findChildren(QWidget)
                      if isinstance(e, (NumberBox, QLineEdit)) and e.parent() is table.viewport()
                      and e.isVisible())
        line = editor.lineEdit() if isinstance(editor, NumberBox) else editor
        if typed:
            line.selectAll()
            QTest.keyClicks(editor, typed)
            assert line.text() == typed
        if key == CLICK_ELSEWHERE:
            window.setFocus()
            other = table.sorter.mapFromSource(cell(window, "title", 1))
            QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=table.visualRect(other).center())
            table.commitData(editor)        # what losing the focus does on a real screen
        else:
            QTest.keyClick(editor, key)
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QApplication.processEvents()

    edit("")                    # nothing typed
    assert book.get(name) == before and book.tags == tags
    typed = "2020" if name == "DATE" else "7"
    edit(typed)
    assert book.get(name) == (before if key == Qt.Key_Escape else typed)


@pytest.mark.parametrize("key", [Qt.Key_Return, Qt.Key_Enter])
@pytest.mark.parametrize("name", ["part", "DATE", "author"])
def test_enter_in_the_tag_editor(window, name, key):  # noqa: F811
    for books in ([make_book(title="a", part="1-3")], [make_book(title="a"), make_book(title="b")]):
        old = books[0].get(name)
        editor = TagEditor(books, window, default_fields())
        editor.show()
        field = editor.fields[name]
        box = field.parent() if isinstance(field.parent(), NumberBox) else field
        box.setFocus()
        QTest.keyClick(box, key)        # nothing typed
        QTest.keyClick(editor, key)
        assert not editor.isVisible() and books[0].get(name) == old
        editor = TagEditor(books, window, default_fields())
        editor.show()
        field = editor.fields[name]
        box = field.parent() if isinstance(field.parent(), NumberBox) else field
        box.setFocus()
        field.selectAll()
        QTest.keyClicks(box, "2020")
        QTest.keyClick(box, key)
        if editor.isVisible():
            QTest.keyClick(editor, key)
        assert not editor.isVisible() and all(book.get(name) == "2020" for book in books)


def test_a_language_is_shown_by_its_name(window):  # noqa: F811
    """The book keeps the code, and that is what can be edited."""
    books = [make_book(title="a", LANGUAGE="eng"), make_book(title="b", LANGUAGE="English"), make_book(title="c", LANGUAGE="ger")]
    for book in books:
        window.model.add(Row(book))
    rows = window.model.rows
    column = [each.name for each in window.model.fields].index("LANGUAGE")
    cells = [window.model.index(number, column) for number in range(3)]
    assert [cell.data() for cell in cells] == ["English", "English", "German"]
    assert cells[0].data(Qt.EditRole) == "eng" and "English" in cells[0].data(Qt.ToolTipRole)
    assert [SeriesView.detail(window.model.columns[column], row) for row in rows] == ["English", "English", "German"]
    order = window.model.columns[column].sort
    assert order(rows[0]) == order(rows[1]) < order(rows[2])
    window.info.show_rows(rows[:2])
    assert window.info.values["Language"].full == "English"
    window.info.show_rows(rows)
    assert window.info.values["Language"].full == DIFFERENT
    assert books[0].get("LANGUAGE") == "eng"


def test_clear_and_enter_for_several_books(window):  # noqa: F811
    books = [make_book(title="a", part="1"), make_book(title="b", part="2")]
    editor = TagEditor(books, window, default_fields())
    editor._clear(editor.fields["part"])
    QTest.keyClick(editor.fields["part"].parent(), Qt.Key_Return)
    editor.accept()
    assert [book.part for book in books] == ["", ""]
