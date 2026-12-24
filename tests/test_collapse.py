"""Collapsing the details of the selected book."""

from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from converter.audio.engine import Book
from converter.window import app
from converter.window.table import Row
from test_app import wait, window     # noqa: F401  (a fixture)
from converter.window.widgets import wrap


def add(window, title="A title", author="An Author", narrator="A Reader", status="Ready", detail=""):
    tags = {"ALBUM": [title], "ARTIST": [author], "COMPOSER": [narrator], "NARRATOR": [narrator]}
    row = Row(Book(Path(f"C:/x/{title[:9]}.m4b"), duration=3600, tags=tags, file_tags=dict(tags)),
              status=status, detail=detail)
    window.model.add(row)
    window._refresh()
    window.table.select_rows([row])
    QApplication.processEvents()
    return row


def colors(widget):
    picture = widget.grab().toImage()
    return len({picture.pixel(x, y) for x in range(picture.width()) for y in range(picture.height())})


def test_collapse_and_expand(window):
    window.resize(1100, 800)
    add(window)
    info = window.info
    assert not info.is_collapsed and info.arrow.toolTip() == wrap("Collapse the book details")
    window.books.setSizes([200, 300])
    QApplication.processEvents()
    before, least = window.books.sizes(), window.minimumSizeHint().height()
    dividers = info.splitter.sizes()
    QTest.mouseClick(info.arrow, Qt.LeftButton)
    QApplication.processEvents()
    assert info.is_collapsed and info.arrow.toolTip() == wrap("Show the book details")
    assert info.arrow.arrowType() == Qt.RightArrow == window.log_button.arrowType()
    assert info.title.isVisible() and info.people.text() == "by An Author, read by A Reader"
    assert not info.author.isVisible() and not info.splitter.isVisible()
    assert info.height() < 100 and window.table.height() > before[0] + 150
    assert info.cover.isVisible() and 40 <= info.cover.width() == info.cover.height() < 80
    handle = window.books.handle(1)
    assert not handle.isEnabled() and handle.cursor().shape() != Qt.SplitVCursor
    assert colors(handle) == 1                  # nothing is drawn on it
    assert window.minimumSizeHint().height() < least
    info.arrow.click()
    QApplication.processEvents()
    assert window.books.sizes() == before and info.splitter.sizes() == dividers
    assert info.author.isVisible() and not info.people.isVisible()
    assert handle.isEnabled() and handle.cursor().shape() == Qt.SplitVCursor and colors(handle) > 1
    assert info.cover.width() >= 120


def test_no_handle_after_a_start_with_collapsed_details(tmp_path):
    qt = QApplication.instance() or QApplication([])
    store = QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat)
    store.setValue("Window/book_collapsed", True)
    store.setValue("Window/book_height", 300)
    window = app.Window(store)
    window.resize(1100, 900)
    window.show()
    add(window)
    handle = window.books.handle(1)
    assert window.info.is_collapsed and not handle.isEnabled() and colors(handle) == 1
    assert handle.height() <= 8
    window.info.arrow.click()
    qt.processEvents()
    assert colors(handle) > 1 and abs(window.info.height() - 300) <= 2
    window.close()
    window.deleteLater()
    qt.processEvents()


def test_warnings_stay_visible(window):
    window.info.collapse(True)
    row = add(window)
    problem = window.info.problem
    assert not problem.isVisible()
    window._finished(row, "Failed", "The length is different.")
    assert problem.isVisible() and "The length is different." in problem.toolTip()
    row.book.set("part", "3")
    window._edited([row])
    assert "together with a series" in problem.toolTip() and "Failed" in problem.toolTip()
    window.info.collapse(False)
    assert not problem.isVisible()      # the whole text is there
    window.info.collapse(True)
    assert problem.isVisible()
    add(window, "Another")
    assert not problem.isVisible()
    window.table.selectAll()
    assert window.info.title.full == "2 books selected" and not problem.isVisible()
    assert window.info.people.full == "by An Author, read by A Reader"
    window.table.clearSelection()
    assert window.info.people.full == ""


def test_long_names_are_shortened(window):
    window.info.collapse(True)
    width = window.width()
    add(window, "Title " * 60, "Author " * 40, "Reader " * 40)
    assert window.info.people.text().endswith("…") and window.info.title.text().endswith("…")
    assert "Reader" in window.info.people.toolTip() and window.width() == width


@pytest.mark.parametrize("log", [False, True])
def test_remembered(tmp_path, log):
    QApplication.instance() or QApplication([])
    store = lambda: QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat)
    first = app.Window(store())
    first.resize(1100, 850)
    first.show()
    first.log_button.setChecked(log)
    first.books.setSizes([250, 280])
    QApplication.processEvents()
    height = first.info.height()
    first.info.arrow.click()
    QApplication.processEvents()
    small = first.info.height()
    first.close()
    first.store.sync()
    second = app.Window(store())
    second.show()
    assert second.info.is_collapsed and second.info.height() == small   # at once, without a jump
    second.close()                      # without expanding it in between
    second.store.sync()
    third = app.Window(store())
    third.show()
    QApplication.processEvents()
    third.info.arrow.click()
    QApplication.processEvents()
    assert abs(third.info.height() - height) <= 1
    third.close()
