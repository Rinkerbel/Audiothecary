"""The list stays quick. This counts what is done, because times differ between computers."""

import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from converter.audio import engine
from converter.audio.engine import Book
from converter.window import app, table
from converter.window.covers import Covers
from converter.window.table import Row
from test_app import cell, wait, window     # noqa: F401  (a fixture)
from test_engine import cover               # noqa: F401  (a fixture)


@pytest.fixture
def books(window):
    for number in range(200):
        tags = {"ALBUM": [f"Book {number}"], "ARTIST": ["A B"], "SERIES": ["S"],
                "SERIES-PART": [str(number)]}
        window.model.add(Row(Book(Path(f"C:/x/{number}.m4b"), duration=3600, size=10, tags=tags,
                                  file_tags={name: list(values) for name, values in tags.items()})))
    window.rows[3].book.set("title", "Edited")
    window.rows[5].status = "Failed"
    window.resize(1600, 900)
    window._refresh()
    paint(window)
    return window


def paint(window):
    QApplication.sendPostedEvents()
    QApplication.sendEvent(window, QEvent(QEvent.UpdateRequest))


def click(window, row, label="Title", kind=QTest.mouseClick):
    place = window.table.visualRect(cell(window, label, row)).center()
    kind(window.table.viewport(), Qt.LeftButton, Qt.NoModifier, place)


@pytest.fixture
def counted(books, monkeypatch):
    calls = {"rows": 0, "cells": 0, "book": 0}

    def count(name, function):
        def counting(*args, **more):
            calls[name] += 1
            return function(*args, **more)
        return counting
    monkeypatch.setattr(books.model, "_work_out", count("rows", books.model._work_out))
    monkeypatch.setattr(table.engine, "Book", count("book", engine.Book))
    monkeypatch.setattr(books.model, "_cells", count("cells", books.model._cells))
    return calls


def test_selecting_paints_two_rows_and_works_out_nothing(books, counted):
    click(books, 2)
    paint(books)
    counted.update(cells=0)
    click(books, 4)
    paint(books)
    shown = sum(not books.table.isColumnHidden(i) for i in range(len(books.model.columns)))
    # For every cell that is painted, the list asks a few times.
    assert 0 < counted["cells"] <= 8 * shown and counted["rows"] == counted["book"] == 0
    assert "Book 4" in books.info.text()


def test_resizing_works_out_nothing(books, counted):
    title = [column.key for column in books.model.columns].index("title")
    books.table.horizontalHeader().resizeSection(title, 333)
    paint(books)
    books.resize(1500, 850)
    QTest.qWait(20)
    assert counted["cells"] and counted["rows"] == counted["book"] == 0


def test_progress_only_paints_its_cell(books, counted):
    row = books.rows[2]
    changes = []
    books.model.dataChanged.connect(lambda a, b: changes.append((a.row(), b.row(), a.column(),
                                                                 b.column())))
    row.status = "Converting, 5%"
    books.model.refresh(row)
    status = [column.key for column in books.model.columns].index("status")
    row.status = "Converting, 6%"
    changes.clear()
    books.model.refresh(row)
    books.model.refresh()
    assert set(changes) == {(2, 2, status, status)}
    assert counted["rows"] == 2 + len(books.rows)
    for one in ("Failed", "Ready"):         # with a colour behind the whole row, and without it again
        changes.clear()
        row.status = one
        books.model.refresh(row)
        assert changes == [(2, 2, 0, len(books.model.columns) - 1)]


def test_the_list_shows_every_change(books):
    row = books.rows[2]
    row.book.set("title", "")
    books._edited([row])
    index = cell(books, "Title", 2)
    assert index.data() == "2" and books.model.is_empty(books.table.sorter.mapToSource(index))
    row.book.set("title", "One\nTwo")
    books._edited([row])
    assert index.data() == "One Two" and index.data(Qt.FontRole).bold()
    assert not index.flags() & Qt.ItemIsEditable
    books.running = True
    books._refresh()
    assert not cell(books, "Title", 4).flags() & Qt.ItemIsEditable
    books.running = False
    books._refresh()
    assert cell(books, "Title", 4).flags() & Qt.ItemIsEditable


@pytest.mark.parametrize("label", ["Title", "Part", "Status"])
def test_double_click_on_any_row_opens_the_editor(books, monkeypatch, label):
    opened = []
    monkeypatch.setattr(books, "edit_tags", lambda *a: opened.append(books.table.selected_rows()))
    for row in (3, 9, 9, 1):        # the third time it is selected already
        click(books, row, label)
        click(books, row, label, QTest.mouseDClick)
        QTest.qWait(1)
        assert opened.pop() == [books.rows[row]] and not opened
        assert books.table.state() != books.table.State.EditingState
        QTest.qWait(QApplication.doubleClickInterval() + 50)
        assert books.table.state() != books.table.State.EditingState


@pytest.mark.parametrize("label", ["Title", "Part"])
def test_a_click_on_a_selected_row_edits(books, label):
    click(books, 3, label)
    QTest.qWait(QApplication.doubleClickInterval() + 50)
    assert books.table.state() != books.table.State.EditingState
    click(books, 3, label)
    wait(lambda: books.table.state() == books.table.State.EditingState, 3)


# ---------------------------------------------------------------- covers

def with_cover(number):
    return Book(Path(f"C:/x/{number}.m4b"), size=number, has_cover=True)


def test_covers_are_read_in_the_background(books, cover):
    seen, book, asked = [], with_cover(1), []

    def read(book):
        asked.append((book.size, threading.current_thread() is threading.main_thread()))
        time.sleep(0.05)
        return cover if book.size != 7 else b"no picture"
    covers = Covers(read)
    covers.ready.connect(lambda book, image, about: seen.append((book.size, image, about)))
    others = [with_cover(n) for n in (2, 3, 4)]
    for one in (book, *others):         # as with the arrow key held down: only the last one is read
        assert covers.find(one) is None
    wait(lambda: seen)
    assert asked == [(4, False)] and seen[0][0] == 4 and "JPEG" in seen[0][2]
    image, about = covers.find(others[-1])
    assert isinstance(image, QImage) and "JPEG" in about and len(asked) == 1
    # Another one is selected while this one is read.
    covers.find(book)
    wait(lambda: len(asked) == 2)
    covers.find(None)
    wait(lambda: len(covers.kept) == 2)
    assert len(seen) == 1
    book.set_cover(cover + b"more")         # another cover is another picture
    assert covers.find(book) is None
    assert covers.find(Book(Path("x.m4b"))) == (None, "")
    broken = with_cover(7)
    covers.find(broken)
    wait(lambda: len(seen) == 2)
    assert seen[1][1].isNull() and seen[1][2] == ""
    covers.forget()
    assert covers.find(others[-1]) is None
    covers.find(None)


def test_no_old_cover_beside_a_new_book(books, cover, monkeypatch):
    monkeypatch.setattr(app.engine, "read_cover", lambda book, tools: cover)
    for row in books.rows[:3]:
        row.book.has_cover = True
    click(books, 1)
    assert books.cover.picture.isNull() and books.cover.text is None
    wait(lambda: not books.cover.picture.isNull())
    assert "JPEG" in books.info.values["Cover"].full
    click(books, 2)
    assert books.cover.picture.isNull() and books.info.values["Cover"].full == ""
    wait(lambda: not books.cover.picture.isNull())
    click(books, 1)         # known already
    assert not books.cover.picture.isNull()
    click(books, 4)
    assert books.cover.picture.isNull() and books.cover.text == ""
