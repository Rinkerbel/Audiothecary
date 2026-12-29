"""Typing in the list of books, one value below the other."""

import time

import pytest
from PySide6.QtCore import QEvent, QItemSelectionModel, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QAbstractItemView, QLineEdit

from converter.window.table import Row
from converter.window.widgets import NumberBox
from test_app import cell, window  # noqa: F401
from test_lookup_dialog import make_book


@pytest.fixture
def table(window):  # noqa: F811
    window.model.add(*(Row(make_book(title=title, author="A", part="1")) for title in ("Cee", "Bee", "Dee")))
    window.table._show_column(cell(window, "Release date").column(), True)
    window.activateWindow()
    window.table.setFocus()
    QApplication.processEvents()
    return window.table


def go(table, name, row=0):
    table.setCurrentIndex(cell(table.window(), name).siblingAtRow(row))


def write(table, text):
    """Every key goes where the keyboard is, as with somebody who types."""
    for key in text:
        QTest.keyClicks(QApplication.focusWidget(), key)


def press(key, *how):
    QTest.keyClick(QApplication.focusWidget(), key, *how)
    QApplication.processEvents()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def dates(table):
    return [row.book.get("DATE") for row in table.books.rows]


def test_one_date_below_the_other(table):
    go(table, "Release date")
    write(table, "1984")
    assert isinstance(QApplication.focusWidget(), QLineEdit) and dates(table) == ["", "", ""]
    press(Qt.Key_Down)
    assert QApplication.focusWidget() is table and table.selected_rows() == [table.books.rows[1]]
    write(table, "1985")
    press(Qt.Key_Return)
    write(table, "1986")
    press(Qt.Key_Down)
    assert dates(table) == ["1984", "1985", "1986"] and table.currentIndex().row() == 2      # there is no next one
    press(Qt.Key_Up)
    write(table, "1999")            # replaces what was there
    press(Qt.Key_Escape)
    assert dates(table)[1] == "1985"
    write(table, "2000")
    press(Qt.Key_Return, Qt.ShiftModifier)
    assert dates(table) == ["1984", "2000", "1986"] and table.currentIndex().row() == 0


def test_in_a_sorted_list(table):
    """The book moves with its new title, and the next one is still the one that was below it."""
    go(table, "Title")
    table.sortByColumn(table.currentIndex().column(), Qt.AscendingOrder)
    go(table, "Title")
    write(table, "Zed")
    press(Qt.Key_Down)
    assert [row.book.title for row in table.ordered_rows()] == ["Cee", "Dee", "Zed"]
    assert table.selected_rows()[0].book.title == "Cee"


def test_numbers(table):
    go(table, "Part")
    write(table, "12")
    press(Qt.Key_Down)
    write(table, "x")               # is no number
    press(Qt.Key_Down)
    assert [row.book.part for row in table.books.rows] == ["12", "1", "1"]
    go(table, "Part")
    press(Qt.Key_F2)
    assert isinstance(QApplication.focusWidget(), NumberBox)
    press(Qt.Key_Up)                # counts, because nothing was typed
    press(Qt.Key_Return)
    assert table.books.rows[0].book.part == "13" and table.currentIndex().row() == 1


def test_where_nothing_can_be_typed(table):
    go(table, "Length", 2)
    write(table, "b")
    assert table.currentIndex().row() == 2 and table.state() == QAbstractItemView.NoState
    go(table, "Title", 2)
    for key in (Qt.Key_Backspace, Qt.Key_Escape, Qt.Key_Space):
        press(key)
        assert table.state() == QAbstractItemView.NoState and table.currentIndex().row() == 2
    table.books.lock(True)          # while books are converted
    write(table, "c")
    assert table.state() == QAbstractItemView.NoState and table.currentIndex().row() == 2


def click(table, name, row=0, how=QTest.mouseClick):
    place = table.visualRect(cell(table.window(), name).siblingAtRow(row)).center()
    how(table.viewport(), Qt.LeftButton, Qt.NoModifier, place)


def test_typing_right_after_a_click(table):
    """The cell is the current one, so the click also edits it, but only once it cannot become a double click."""
    table.resize(1500, 400)
    go(table, "Release date")
    click(table, "Release date")
    write(table, "1984")
    press(Qt.Key_Down)
    go(table, "Release date", 1)
    click(table, "Release date", 1)
    write(table, "1985")
    press(Qt.Key_Return)
    QTest.qWait(QApplication.doubleClickInterval() + 100)
    assert dates(table) == ["1984", "1985", ""] and table.state() == QAbstractItemView.NoState


def test_a_click_edits_and_a_double_click_does_not(table):
    table.resize(1500, 400)
    table.doubleClicked.disconnect()        # opens the tag editor
    go(table, "Release date")
    click(table, "Release date", how=QTest.mouseDClick)
    QTest.qWait(QApplication.doubleClickInterval() + 100)
    assert table.state() == QAbstractItemView.NoState
    click(table, "Release date")
    assert table.state() == QAbstractItemView.NoState
    wait_for_the_field(table)
    write(table, "1984")
    press(Qt.Key_Return)
    go(table, "Release date", 1)
    click(table, "Release date", 1)         # and going away before that edits nothing
    press(Qt.Key_Up)
    QTest.qWait(QApplication.doubleClickInterval() + 100)
    assert table.state() == QAbstractItemView.NoState and dates(table) == ["1984", "", ""]


def wait_for_a_click():
    QTest.qWait(QApplication.doubleClickInterval() + 100)


def wait_for_the_field(table):
    """On a busy computer, the field can come later than the time for a click."""
    until = time.monotonic() + 5
    while table.state() != QAbstractItemView.EditingState and time.monotonic() < until:
        QTest.qWait(20)
    assert table.state() == QAbstractItemView.EditingState


def test_a_click_on_another_cell_only_goes_there(table):
    table.resize(1500, 400)
    go(table, "Title")
    click(table, "Release date")            # the book is selected already
    wait_for_a_click()
    assert table.state() == QAbstractItemView.NoState and table.currentIndex() == cell(table.window(), "Release date")
    click(table, "Release date")
    wait_for_the_field(table)


def test_a_click_on_one_of_several_books_only_selects_it(table):
    table.resize(1500, 400)
    table.selectAll()
    table.selectionModel().setCurrentIndex(cell(table.window(), "Title"), QItemSelectionModel.NoUpdate)
    click(table, "Title")
    wait_for_a_click()
    assert table.state() == QAbstractItemView.NoState and len(table.selected_rows()) == 1


@pytest.mark.parametrize("name, key, title, part", [("Title", "x", "Ceex", "1"), ("Part", "2", "Cee", "12")])
@pytest.mark.parametrize("how", ["F2", "click", "typing right after the click"])
def test_the_text_that_was_there_stays(table, name, key, title, part, how):
    table.resize(1500, 400)
    go(table, name)
    if how == "F2":
        press(Qt.Key_F2)
    else:
        click(table, name)                  # to the right of the text
        if how == "click":
            wait_for_the_field(table)
    write(table, key)
    press(Qt.Key_Return)
    book = table.books.rows[0].book
    assert (book.title, book.part) == (title, part)


def test_the_cursor_is_where_the_click_was(table):
    table.resize(1500, 400)
    long = "A very long title" * 20
    go(table, "Title")
    table.model().setData(table.currentIndex(), long)
    area = table.visualRect(table.currentIndex())
    for x, low, high in ((table.cover_side() + 12, 0, 2), (area.width() // 2, 3, 100)):
        QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier, area.topLeft() + QPoint(x, area.height() // 2))
        wait_for_the_field(table)
        line = QApplication.focusWidget()
        assert line.text() == long and not line.hasSelectedText() and low <= line.cursorPosition() <= high
        press(Qt.Key_Escape)
