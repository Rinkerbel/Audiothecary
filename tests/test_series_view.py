"""The view that groups the books by series, and what both views draw."""

import copy
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QHelpEvent, QImage, QMouseEvent, QPainter, QPalette, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from converter.audio import engine
from converter.audio.engine import Book
from converter.window import app, look
from converter.window.look import ChapterStrip, Thumbs
from converter.window.series_view import ABOUT, DETAILS, SeriesView, groups, in_lines
from converter.window.table import Row
from converter.window.widgets import PADDING, wrap
from test_app import cell, wait, window     # noqa: F401  (a fixture)
from test_engine import cover               # noqa: F401  (a fixture)


def make(title, series="", part="", chapters=3, status="Ready", detail=""):
    tags = {"ALBUM": [title], "ARTIST": ["A"], "COMPOSER": ["N"]}
    if series:
        tags |= {"SERIES": [series], "PART": [part]}
    book = Book(Path(f"/x/{title}.m4b"), duration=3600, size=1000, tags=tags, file_tags=dict(tags),
                chapters=[(n * 3600 / chapters, str(n)) for n in range(chapters)])
    return Row(book, status, detail)


@pytest.fixture
def books(window):  # noqa: F811
    window.resize(1200, 900)
    window.model.add(make("Lone"), make("B10", "Tales", "10"), make("Z", "alpha", "1"), make("B2", "tales", "2"))
    window._refresh()
    window.as_series.click()
    QApplication.processEvents()
    return window


def titles(rows):
    return [row.book.title for row in rows]


def click(view, row, keys=Qt.NoModifier, button=Qt.LeftButton):
    QTest.mouseClick(view.viewport(), button, keys, view.rect_of(row).center())


def test_groups():
    rows = [make("Lone"), make("B10", "Tales", "10"), make("Z", "alpha", "1"), make("B2", "tales", "2")]
    # Large and small letters make no difference, and the name is that of the first book.
    assert [(name, titles(members)) for name, members in groups(rows)] == [
        ("alpha", ["Z"]), ("Tales", ["B2", "B10"]), ("", ["Lone"])]
    assert groups([]) == []


def test_the_order_of_the_view_is_used(books):
    assert titles(books.ordered_rows()) == ["Z", "B2", "B10", "Lone"]
    books.as_table.click()
    assert titles(books.ordered_rows()) == ["Lone", "B10", "Z", "B2"]


def test_clicks_select_in_the_table_too(books):
    view, rows = books.series, {row.book.title: row for row in books.rows}
    click(view, rows["B2"])
    assert titles(books.table.selected_rows()) == ["B2"] and books.info.title.full == "B2"
    click(view, rows["Lone"], Qt.ShiftModifier)
    assert sorted(titles(books.table.selected_rows())) == ["B10", "B2", "Lone"]
    click(view, rows["B10"], Qt.ControlModifier)
    assert sorted(titles(books.table.selected_rows())) == ["B2", "Lone"]
    top = next(top for top, _, _, group in view.places if group and group[0].casefold() == "tales")
    QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(30, top + 5))
    assert sorted(titles(books.table.selected_rows())) == ["B10", "B2"]
    click(view, rows["Z"], button=Qt.RightButton)
    assert titles(books.table.selected_rows()) == ["Z"]


def test_keys(books, monkeypatch):
    view = books.series
    view.setFocus()
    books.table.select_rows([books.rows[2]])        # Z, the first one here
    QTest.keyClick(view, Qt.Key_Down)
    assert titles(books.table.selected_rows()) == ["B2"]
    QTest.keyClick(view, Qt.Key_Down, Qt.ShiftModifier)
    assert sorted(titles(books.table.selected_rows())) == ["B10", "B2"]
    QTest.keyClick(view, Qt.Key_End)
    assert titles(books.table.selected_rows()) == ["Lone"]
    QTest.keyClick(view, Qt.Key_A, Qt.ControlModifier)
    assert len(books.table.selected_rows()) == 4
    opened = []
    monkeypatch.setattr(books, "edit_tags", lambda: opened.append(1))
    view.opened.disconnect()
    view.opened.connect(books.edit_tags)
    QTest.mouseDClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, view.rect_of(books.rows[0]).center())
    assert opened == [1]
    books._remove_selected()
    wait(lambda: not view.places)
    assert not view.grab().isNull()


def test_changes_are_shown(books):
    view, row = books.series, books.rows[0]
    row.book.set("series", "Alpha")
    row.book.set("part", "2")
    books._edited([row])
    wait(lambda: [len(rows) for _, rows in view.groups] == [2, 2])
    books.model.add(make("New"))
    wait(lambda: view.groups[-1][0] == "")
    row.status, row.parts, row.share = "Converting, 50%, 6x", [(5, 5), (0, 5)], 0.5
    books.model.refresh(row)
    QApplication.processEvents()
    assert not view.grab().isNull()


def test_scrolling_to_a_book(books):
    books.model.add(*[make(f"More {n}") for n in range(40)])
    last, view = books.rows[-1], books.series
    books.show_row(last)
    assert view.viewport().rect().contains(view.rect_of(last))
    books.show_row(books.rows[2])
    assert view.verticalScrollBar().value() == 0        # with the name of its series


def test_the_view_is_remembered(books):
    info = books.info
    assert info.standing and not info.arrow.isVisible() and not info.values["Sound"].isVisible()
    assert books.books.orientation() == Qt.Horizontal and info.width() < books.series.width()
    books.close()
    again = app.Window(books.store)
    again.show()
    QApplication.processEvents()
    assert again.as_series.isChecked() and again.info.standing and again.lists.currentWidget() is again.series
    again.as_table.click()
    QApplication.processEvents()
    assert not again.info.standing and again.info.arrow.isVisible()
    assert again.books.orientation() == Qt.Vertical and again.info.width() > again.width() - 40
    again.close()
    again.deleteLater()


def test_back_and_forth_changes_nothing(books):
    books.as_table.click()
    QApplication.processEvents()
    books.table.select_rows([books.rows[1]])
    books.books.setSizes([350, 350])          # more than the least that the details need
    QApplication.processEvents()
    sizes, dividers = books.books.sizes(), books.info.splitter.sizes()
    for closed in (False, True):
        if closed:
            books.info.arrow.click()
        QApplication.processEvents()
        books.as_series.click()
        QApplication.processEvents()
        assert not books.info.is_collapsed and books.info.author.isVisible()
        books.as_table.click()
        QApplication.processEvents()
        assert books.info.is_collapsed == closed
        assert books.info.values["Sound"].isVisible() != closed
    books.info.arrow.click()
    QApplication.processEvents()
    assert books.books.sizes() == sizes and books.info.splitter.sizes() == dividers


def test_a_collapsed_start_in_the_series_view(books):
    books.as_table.click()
    books.info.collapse(True)
    books.as_series.click()
    books.close()
    again = app.Window(books.store)
    again.show()
    QApplication.processEvents()
    assert not again.info.is_collapsed
    again.as_table.click()
    assert again.info.is_collapsed
    again.close()
    again.deleteLater()


def test_a_narrow_view_leaves_columns_out(books):
    columns = books.series._columns
    left_out = [[x is None for x in columns(width)] for width in range(3000, 300, -10)]
    # First nothing, then the length, and then the size too. At which width depends on the font.
    assert [now for now, before in zip(left_out, [None] + left_out) if now != before] == [
        [False, False, False], [True, False, False], [True, True, False]]
    books.resize(700, 700)
    assert not books.series.grab().isNull()


def test_why_a_book_failed(books):
    row = books.rows[0]
    row.status, row.detail = "Failed", "It is too short."
    view = books.series
    place = view.rect_of(row)
    assert "too short" in view.tooltip(QPoint(view.viewport().width() - 40, place.center().y()))
    assert view.tooltip(QPoint(200, place.center().y())) == ""


@pytest.mark.parametrize("count, width, together", [
    (41, 940, 1), (41, 290, 1), (120, 470, 2), (120, 290, 5), (400, 940, 5), (400, 290, 10), (9000, 290, 200)])
def test_many_chapters_share_blocks(window, count, width, together):  # noqa: F811
    strip = ChapterStrip()
    strip.setParent(window)
    strip.resize(width, 40)
    strip.show_chapters([60.0] * count)
    blocks = strip.blocks(width)
    assert strip.together(width) == together and len(blocks) == -(-count // together)
    assert abs(sum(block[1] for block in blocks) - width) < 0.01
    assert strip.note.text() == (f"About {together} chapters in each block" if together > 1 else "")
    assert not strip.grab().isNull()


def test_the_strip_needs_chapters(window):  # noqa: F811
    window.model.add(make("One", chapters=1), make("Many", chapters=9))
    window._refresh()
    window.table.select_rows([window.rows[0]])
    assert window.info.strip.isHidden()
    window.table.select_rows([window.rows[1]])
    assert window.info.strip.isVisible() and len(window.info.strip.lengths) == 9
    window.info.collapse(True)
    assert window.info.strip.isHidden()
    window.info.collapse(False)
    window.table.selectAll()
    assert window.info.strip.isHidden()


def test_small_covers(window, cover):  # noqa: F811
    asked = []
    thumbs = Thumbs(lambda book: asked.append(book) or book.new_cover)
    book, plain = make("A").book, make("B").book
    book.set_cover(cover)
    assert thumbs.find(plain) is None and not asked
    thumbs.pause(True)
    assert thumbs.find(book) is None and not thumbs.busy
    thumbs.pause(False)
    wait(lambda: thumbs.known)
    image = thumbs.find(book)
    assert isinstance(image, QImage) and max(image.width(), image.height()) == Thumbs.SIDE
    assert len(asked) == 1
    other = copy.copy(book)                 # another name or other tags, but the same picture
    other.path, other.size = book.path.with_name("new.m4b"), book.size + 9
    thumbs.same(book, other)
    assert thumbs.find(other) is image and thumbs.find(book) is image and len(asked) == 1
    del thumbs.known[thumbs._key(other)]
    book.set_cover(b"no picture")
    assert thumbs.find(book) is None
    wait(lambda: len(thumbs.known) == 2)
    assert thumbs.find(book) is None and len(asked) == 2      # it is not tried again and again


def test_an_older_layout_gets_one_column_for_both_sizes(window):  # noqa: F811
    table = window.table
    table.restore_layout({"layout": 2, "sort": ["", False], "columns": [
        ["title", 230, True], ["size", 82, True], ["new size", 87, True]]})
    now = {column.key: column.width for column in window.model.columns}
    keys = [column.key for column in window.model.columns]
    assert table.widths["title"] == now["title"] and table.widths["size"] == now["size"]
    assert table.isColumnHidden(keys.index("new size"))
    table._show_column(keys.index("new size"), True)
    table.restore_layout(table.layout_state())
    assert not table.isColumnHidden(keys.index("new size"))       # chosen since then


def test_every_status_has_an_icon(window):  # noqa: F811
    rows = [make(status, status=status, detail="Why") for status in (
        "Ready", "Waiting", "Done", "Failed", "Stopped", "Converting, 5%", "Joining the parts", "File not found",
        "Already converted", "Tags changed", "Updating", "Updated")]
    window.model.add(*rows)
    assert [look.status_icon(row) for row in rows] == [
        "ready", "waiting", "good", "bad", "stopped", "busy", "busy", "bad", "good", "ready", "busy", "good"]
    window.resize(1300, 900)
    window.model.refresh()
    assert not window.table.grab().isNull()
    window.as_series.click()
    assert not window.series.grab().isNull()


def test_fits_a_low_window(books):
    row = books.rows[0]
    row.book.chapters = [(row.book.duration * number / 400, str(number)) for number in range(400)]
    row.book.tags["DESCRIPTION"] = ["Something long. " * 50]
    books.table.select_rows([row])
    books._show_details()
    books.as_series.click()
    QApplication.processEvents()
    assert books.info.strip.note.isVisible() and books.minimumSizeHint().height() <= 700


def test_a_long_path_does_not_widen_the_details(books):
    books.resize(1000, 720)
    books.as_series.click()
    books.table.select_rows([books.rows[0]])
    QApplication.processEvents()
    before, status = books.books.sizes(), books.info.status
    path = "C:\\" + "\\".join(["Averylongfoldernamewithoutanyspaces" * 2] * 3) + "\\book.m4b"
    books.rows[0].status, books.rows[0].detail = "Done", "Saved as " + path
    books._show_details()
    for _ in range(5):
        QApplication.processEvents()
    assert books.books.sizes() == before and status.text() == "Done – Saved as " + path
    assert status.height() == 2 * status.fontMetrics().lineSpacing() and status.toPlainText().endswith("book.m4b")
    assert not status.verticalScrollBar().isVisible() and "Averylongfolder" in status.toolTip()
    status.selectAll()
    assert status.createMimeDataFromSelection().text() == status.text()
    height = status.height()
    books.rows[0].detail = ""
    books._show_details()
    assert status.text() == status.toPlainText() == "Done" and status.height() == height and not status.toolTip()


@pytest.mark.parametrize("height", [620, 700, 800, 1000])
def test_the_line_above_the_description(books, height):
    """It moves room between the cover and the description, within limits, and does nothing if there is none."""
    row, info = books.rows[0], books.info
    row.book.tags["DESCRIPTION"] = ["Something long. " * 90]
    books.resize(1200, height)
    books.as_series.click()
    books.table.select_rows([row])
    books._show_details()
    for _ in range(5):
        QApplication.processEvents()
    handle, texts = info.splitter.handle(1), info.description

    def drag(by):
        place = handle.rect().center()
        QTest.mousePress(handle, Qt.LeftButton, Qt.NoModifier, place)
        there = handle.mapToGlobal(place) + QPoint(0, by)
        QApplication.sendEvent(handle, QMouseEvent(QMouseEvent.MouseMove, QPointF(handle.mapFromGlobal(there)), QPointF(there),
                                                   Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        QTest.mouseRelease(handle, Qt.LeftButton, Qt.NoModifier, handle.mapFromGlobal(there))
        for _ in range(5):
            QApplication.processEvents()
    whole = info.cover.height() + texts.height()
    less, more = info.cover_room()
    handle.look()
    assert (handle.cursor().shape() == Qt.SplitVCursor) == bool(less or more)
    before = info.cover.height()
    drag(-5000)
    assert info.cover.height() == before - less == 60 and abs(info.cover.height() + texts.height() - whole) <= 6
    drag(5000)
    assert 60 <= info.cover.height() <= 240 and texts.height() >= 42
    assert info.cover_room()[1] <= 1 and abs(info.cover.height() + texts.height() - whole) <= 6
    kept = info.cover.height()
    row.status, row.detail = "Failed", "Something went wrong here. " * 20       # takes nothing from them
    books._show_details()
    QApplication.processEvents()
    assert info.cover.height() == kept
    info.cover.setFixedHeight(60)
    info.description.setFixedHeight(42)
    assert info.cover_room() == (0, 0)
    handle.look()
    assert handle.cursor().shape() == Qt.ArrowCursor


def names(view):
    return [name for name, _ in view.groups]


def name_at(view, name):
    """The middle of the arrow in front of the name of a series."""
    top = next(top for top, _, _, group in view.places if group and group[0] == name)
    return QPoint(16, top - view.verticalScrollBar().value() + view.height_of_name // 2)


def pick(menu, *path):
    """Choose from a menu, by the texts."""
    for text in path[:-1]:
        menu = next(action.menu() for action in menu.actions() if action.text() == text)
    next(action for action in menu.actions() if action.text() == path[-1]).trigger()


def test_order():
    rows = [make("Lone"), make("B", "Tales", "2"), make("Z", "alpha", "1"), make("A", "Tales", "1"), make("Abc")]
    rows[2].book.duration, rows[2].book.size = 9 * 3600, 10
    for row, date in ((rows[1], "2001"), (rows[3], "2005"), (rows[0], "1999-05")):
        row.book.set("DATE", date)

    def order(**how):
        return [(name, titles(members)) for name, members in groups(rows, **how)]

    alpha, tales, alone = ("alpha", ["Z"]), ("Tales", ["A", "B"]), ("", ["Abc", "Lone"])
    assert order() == [alpha, tales, alone]
    assert order(down=True) == [tales, alpha, alone]        # the books in a series stay as they are
    assert order(order="Total length") == [tales, alpha, alone]
    assert order(order="Total length", down=True) == [alpha, tales, alone]
    assert order(order="Total size") == [alpha, tales, alone]
    assert order(order="Number of books") == [alpha, tales, alone]
    for down in (False, True):                              # alpha has no date, so it is never the first
        assert order(order="Release date", down=down) == [tales, alpha, alone]
    assert order(order="Order added") == [tales, alpha, alone]
    assert order(order="Order added", down=True) == [alpha, tales, alone]
    # And the books in the groups.
    assert order(books="Release date") == [alpha, ("Tales", ["B", "A"]), ("", ["Lone", "Abc"])]
    assert order(books="Title", books_down=True) == [alpha, ("Tales", ["B", "A"]), ("", ["Lone", "Abc"])]
    assert order(books="Order added") == [alpha, ("Tales", ["B", "A"]), ("", ["Lone", "Abc"])]


def test_other_groups():
    rows = [make("A", "Tales", "2"), make("B", "Tales", "1"), make("C"), make("D")]
    for row, author, genre in zip(rows, ("Ann", "Bob", "ann", ""), ("Fantasy", "Crime", "Crime", "")):
        row.book.set("author", author)
        row.book.set("GENRE", genre)
    assert [(name, titles(found)) for name, found in groups(rows, "Author")] == [
        ("Ann", ["A", "C"]), ("Bob", ["B"]), ("", ["D"])]
    assert [(name, titles(found)) for name, found in groups(rows, "Genre")] == [
        ("Crime", ["B", "C"]), ("Fantasy", ["A"]), ("", ["D"])]
    assert [(name, titles(found)) for name, found in groups(rows, "Nothing")] == [("", ["B", "A", "C", "D"])]
    assert [name for name, _ in groups(rows, "Narrator")] == ["N"]


def test_grouping_in_the_view(books):
    view, row = books.series, books.rows[1]
    view.fold("Tales")
    pick(view.menu(), "Group by", "Author")
    assert names(view) == ["A"] and not view.is_folded(row) and len(view._open_rows()) == 4
    view.fold("A")
    assert view.is_folded(row) and not view._open_rows()
    assert not view.grab().isNull()
    pick(view.menu(), "Group by", "Nothing")
    assert len(view.places) == 4 and not view.grab().isNull()       # no headings
    books.show_row(row)
    click(view, row)
    QTest.keyClick(view, Qt.Key_Left)
    assert len(view._open_rows()) == 4
    menu = {action.text(): action for action in view.menu().actions()}
    assert not menu["Sort groups by"].isEnabled() and not menu["Collapse all"].isEnabled()
    pick(view.menu(), "Sort books by", "Title")
    pick(view.menu(), "Sort books by", "Descending")
    assert titles(books.ordered_rows()) == ["Z", "Lone", "B10", "B2"]
    pick(view.menu(), "Group by", "Series")
    assert view.is_folded(row)          # each way of grouping remembers its own


def test_a_short_chapter_is_no_sliver(window):  # noqa: F811
    strip = ChapterStrip()
    strip.setParent(window)
    strip.resize(600, 40)
    lengths = [10, 3600, 3000, 5, 5, 3300, 9000, 20]
    strip.show_chapters(lengths, ["Intro", "One", "Two", "Part 2", "Note", "Three", "Four", ""])
    def about(*block):
        return strip.about(*block).replace("\N{NO-BREAK SPACE}", " ")

    blocks = strip.blocks(600)
    assert [block[2:] for block in blocks] == [(n, n + 1) for n in range(8)]
    assert all(block[1] == pytest.approx(8) for block in blocks if lengths[block[2]] < 60)
    scale = (600 - 4 * 8) / (3600 + 3000 + 3300 + 9000)        # the others stay in proportion
    assert all(block[1] == pytest.approx(lengths[block[2]] * scale) for block in blocks if lengths[block[2]] > 60)
    assert about(0, 2) == "1. Intro, 10 s\n2. One, 1 h"
    assert about(7, 8) == "8. Chapter without a name, 20 s"
    assert about(0, 7) == "1. Intro\n…\n7. Four\n\n7 chapters, 5 h 15 min"
    assert strip.note.text() == ""
    strip.show_chapters([1, 1])
    assert [block[:2] for block in strip.blocks(100)] == [(0, 50), (50, 50)]
    strip.show_chapters([1, 100000, 1])
    assert [block[1] for block in strip.blocks(100)] == [8, 84, 8]


def test_hovering_over_a_block(books, monkeypatch):
    row, told = books.rows[0], []
    monkeypatch.setattr(look.QToolTip, "showText", lambda point, text, widget: told.append(text))
    row.book.chapters = [(0, "Intro"), (1, "One <b>"), (1800, "Two")]
    books.table.select_rows([row])
    books._show_details()
    QApplication.processEvents()
    bar = books.info.strip.bar
    assert bar.block_at(3) == (0, 1) and bar.block_at(bar.width() - 3) == (2, 3) and bar.block_at(-5) is None
    point = QPoint(3, 5)
    QApplication.sendEvent(bar, QHelpEvent(QEvent.ToolTip, point, bar.mapToGlobal(point)))
    assert "Intro" in told[-1] and bar.under == (0, 1)
    assert bar.block_at(20) == (1, 2)
    assert not bar.grab().isNull()
    QApplication.sendEvent(bar, QEvent(QEvent.Leave))
    assert bar.under is None


def test_a_book_with_several_genres(books):
    view, rows = books.series, {row.book.title: row for row in books.rows}
    for title, genre in (("Lone", "Fantasy; Romance; fantasy"), ("B2", "Romance"), ("Z", "Crime")):
        rows[title].book.set("GENRE", genre)
    pick(view.menu(), "Group by", "Genre")
    assert [(name, titles(found)) for name, found in view.groups] == [
        ("Crime", ["Z"]), ("Fantasy", ["Lone"]), ("Romance", ["B2", "Lone"]), ("", ["B10"])]
    assert titles(books.ordered_rows()) == ["Z", "Lone", "B2", "B10"]      # each is converted once
    # The keys pass both places of the same book, in both directions.
    view.setFocus()
    seen = []
    QTest.keyClick(view, Qt.Key_Home)
    for key in [Qt.Key_Down] * 5 + [Qt.Key_Up] * 4:
        seen.append(view.current[0] + "/" + titles(books.table.selected_rows())[0])
        QTest.keyClick(view, key)
    way = ["Crime/Z", "Fantasy/Lone", "Romance/B2", "Romance/Lone", "/B10"]
    assert seen[:5] == way and seen[5:] == way[:0:-1]
    # Collapsing is about the group that was clicked.
    top = [top for top, spot in view.tops.items() if spot == ("Romance", rows["Lone"])][0]
    point = QPoint(200, top - view.verticalScrollBar().value() + 20)
    QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, point)
    QTest.keyClick(view, Qt.Key_Left)
    assert view.closed == {"Genre: romance"} and not view.is_folded(rows["Lone"]) and view.is_folded(rows["B2"])
    QTest.keyClick(view, Qt.Key_Right)
    QTest.keyClick(view, Qt.Key_Home)
    QTest.keyClick(view, Qt.Key_End, Qt.ShiftModifier)
    assert len(books.table.selected_rows()) == 4 and not view.grab().isNull()


def test_see_through_icons_are_even(window):  # noqa: F811
    """Where the lines of an icon meet, they are no darker."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QPainter
    image = QImage(96, 96, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    look.paint_icon(painter, "author", QRectF(0, 0, 96, 96), QColor(0, 0, 0, 128))
    painter.end()
    assert max(image.pixelColor(x, y).alpha() for x in range(96) for y in range(96)) in (127, 128, 129)


def test_collapse_with_the_mouse(books):
    view = books.series
    books.table.clearSelection()
    QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, name_at(view, "Tales"))
    assert view.closed == {"Series: tales"} and not books.table.selected_rows()     # the arrow selects nothing
    assert titles(view._open_rows()) == ["Z", "Lone"]
    assert titles(books.ordered_rows()) == ["Z", "B2", "B10", "Lone"]       # they are still converted
    QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, name_at(view, "Tales") + QPoint(40, 0))
    assert sorted(titles(books.table.selected_rows())) == ["B10", "B2"]
    assert not view.grab().isNull()
    QTest.mouseDClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, name_at(view, "Tales") + QPoint(40, 0))
    assert not view.closed
    pick(view.menu(), "Collapse all")
    assert view.closed == {"Series: alpha", "Series: tales", "Series: "} and not view._open_rows()
    assert not view.grab().isNull()
    pick(view.menu(), "Expand all")
    assert not view.closed


def test_collapse_with_the_keys(books):
    view, rows = books.series, {row.book.title: row for row in books.rows}
    click(view, rows["B2"])
    QTest.keyClick(view, Qt.Key_Left)
    assert view.closed == {"Series: tales"} and titles(books.table.selected_rows()) == ["B2"]
    QTest.keyClick(view, Qt.Key_Down)
    assert titles(books.table.selected_rows()) == ["Lone"]
    view.fold("Tales", False)
    click(view, rows["B2"])
    QTest.keyClick(view, Qt.Key_Left)
    QTest.keyClick(view, Qt.Key_Up)
    assert titles(books.table.selected_rows()) == ["Z"]
    view.fold("Tales", False)
    click(view, rows["B2"])
    QTest.keyClick(view, Qt.Key_Left)
    QTest.keyClick(view, Qt.Key_Right)
    assert not view.closed
    pick(view.menu(), "Collapse all")
    QTest.keyClick(view, Qt.Key_Down)       # nothing to go to
    assert titles(books.table.selected_rows()) == ["B2"]


def test_a_collapsed_series_opens_for_a_book_in_it(books):
    view, row = books.series, books.rows[1]
    view.fold("Tales")
    books.table.select_rows([row])
    books.as_table.click()
    books.as_series.click()
    assert view.closed == {"Series: tales"}         # only looking at the other view changes nothing
    books.show_row(row)
    assert not view.closed


def test_how_a_collapsed_series_is_doing():
    rows = [make("A"), make("B"), make("C")]
    assert SeriesView.summary(rows) == ("", "")
    rows[0].status = "Done"
    assert SeriesView.summary(rows) == ("1 of 3 done", "")
    rows[1].status = "Converting, 5%"
    assert SeriesView.summary(rows)[0] == "Converting"
    rows[2].status = "Failed"
    assert SeriesView.summary(rows) == ("1 failed", "bad")
    for row in rows:
        row.status = "Done"
    assert SeriesView.summary(rows) == ("Done", "good")


def shown(view, row):
    return [view.detail(column, row) for column, *_ in view.details]


def test_details_have_a_fixed_order_and_place(books):
    view = books.series
    first, second = books.rows[:2]
    first.book.set("GENRE", "A very long genre " * 9)
    first.book.codec, second.book.codec = "aac", "opus"
    first.book.bitrate = 64000
    for name in ("Bitrate", "Codec", "Genre"):      # not in the order in which they are chosen
        pick(view.menu(), "Show for each book", name)
    assert [column.label for column, *_ in view.details] == ["Genre", "Codec", "Bitrate"]
    places = [[place.left() for _, _, place in view._spots_of_details(view.rect_of(row))] for row in (first, second)]
    assert places[0] == places[1] and places[0][0] == places[0][1] < places[0][2]       # the genre has a line of its own
    _, _, place = list(view._spots_of_details(view.rect_of(first)))[1]
    assert view.tooltip(place.center().toPoint()) == wrap("Codec: aac")
    _, _, place = list(view._spots_of_details(view.rect_of(second)))[0]
    assert view.tooltip(place.center().toPoint()) == ""     # it has none, and its place stays empty


def test_every_detail_has_an_icon_and_fits(books):
    view = books.series
    fill(books)
    view.extra = [column.key for column in view._offered()]
    for icon in {kind[0] for kind in DETAILS.values()}:
        picture = QPixmap(24, 24)
        picture.fill(Qt.transparent)
        painter = QPainter(picture)
        look.paint_icon(painter, icon, QRectF(0, 0, 24, 24), QColor("black"))
        painter.end()
        image = picture.toImage()
        assert any(image.pixelColor(x, y).alpha() for x in range(24) for y in range(24)), icon
    for width in (1500, 800, 640):
        books.resize(width, 700)
        QApplication.processEvents()
        view.arrange()
        row = view.rect_of(books.rows[0])
        spots = [place for *_, place in view._spots_of_details(row)]
        assert len(spots) == len(view.extra) > 10
        assert all(place.right() <= view.viewport().width() and place.bottom() <= row.bottom() + 1 for place in spots)
        assert not any(one.intersects(other) for one in spots for other in spots if one is not other)
        assert not view.grab().isNull()


def test_places_in_lines():
    assert in_lines([], 100) == in_lines([[], []], 100) == []
    assert in_lines([[30, 40], [], [50]], 100) == [(0, 0, 30), (0, 46, 40), (1, 0, 50)]
    assert in_lines([[60, 60], [500]], 100) == [(0, 0, 60), (1, 0, 60), (2, 0, 100)]


def fill(books):
    """Every detail that can be shown gets a value in the first book."""
    book = books.rows[0].book
    for column in books.series._offered():
        if column.edits:
            book.set(column.edits, f"Some {column.label} " * (30 if column.key == "description" else 1))
    book.codec, book.profile, book.bitrate, book.sample_rate, book.channels = "aac", "LC", 64000, 44100, 2
    book.channel_layout, book.container = "stereo", "mov,mp4"


def test_details_follow_what_is_shown(books):
    view, row = books.series, books.rows[0]
    fill(books)
    row.book.set("ISBN", "9780000000000")
    row.book.set("ASIN", "B000000000")

    def lines(*extra):
        view.extra = list(extra)
        view.arrange()
        found = {}
        for column, _, top, *_ in view.details:
            found.setdefault((column.key in ABOUT, top), []).append(column.key)
        return [keys for _, keys in sorted(found.items())]
    books.resize(1900, 900)
    QApplication.processEvents()
    assert lines("asin", "bitrate", "isbn", "codec", "genre", "language") == [
        ["genre", "language"], ["codec", "bitrate"], ["isbn", "asin"]]
    assert lines("asin", "isbn") == [["isbn", "asin"]]
    assert lines("asin", "publisher", "date") == [["asin"], ["date", "publisher"]]
    apart = [left for *_, left, _ in view.details]
    row.book.set("ASIN", "")
    assert lines("asin", "publisher", "date") == [["date", "publisher"]] and apart      # nothing is kept free for it


CHOICES = [[], ["genre"], ["genre", "date", "publisher", "language"], ["description"], ["codec"], ["file name"],
           ["genre", "codec", "bitrate", "file name"], ["genre", "description", "asin", "folder"], ["codec", "bitrate", "channels"],
           None]


@pytest.mark.parametrize("extra", CHOICES)
def test_nothing_in_a_row_overlaps(books, extra):
    """The details never go below the length, the size and the status, however wide the view is."""
    view, row = books.series, books.rows[0]
    fill(books)
    view.extra = [column.key for column in view._offered()] if extra is None else extra
    beside = set()
    for width in (*range(260, 2000, 37), 2560, 3840):
        view.setFixedWidth(width)
        view.resize(width, 600)
        view.arrange()
        rect, wide = view.rect_of(row), view.viewport().width()
        end = next(x for x in view._columns(wide) if x is not None)
        spots = [(column.key, place) for column, _, place in view._spots_of_details(rect)]
        assert len(spots) == len(view.extra)
        line = view.fontMetrics().height()
        names = QRectF(view._left(), rect.top() + 7, min(end - view._left() - 12, view.names_width), 2 * line)
        all_ = [names, *(place for _, place in spots)]
        assert not any(one.intersects(other) for number, one in enumerate(all_) for other in all_[:number]), width
        if end - view._left() > 72:
            assert all(place.right() <= end for _, place in spots), width
        assert all(place.left() >= view._left() and rect.top() <= place.top() and place.bottom() <= rect.bottom()
                   for _, place in spots), width
        others = [place for key, place in spots if key not in ABOUT]
        if others:
            beside.add(others[0].left() > names.right())
            assert len({place.left() > names.right() for place in others}) == 1     # all of them, or none
        else:
            assert view.names_width == max(60, end - view._left() - 12)
    if any(key not in ABOUT for key in view.extra):
        assert beside == {True, False}


def test_genres_with_commas(books):
    row, view = books.rows[0], books.series
    row.book.tags["GENRE"] = ["Fantasy; Isekai;", " fantasy ", "Light Novel"]
    books._refresh()
    said, stored = "Fantasy, Isekai, Light Novel", "Fantasy; Isekai;\\\\ fantasy \\\\Light Novel"
    view.extra = ["genre"]
    view.arrange()
    column, _, place = next(view._spots_of_details(view.rect_of(row)))
    assert view.detail(column, row) == said and said in view.tooltip(place.center().toPoint())
    index = books.model.index(books.rows.index(row), [c.key for c in books.model.columns].index("genre"))
    assert index.data() == said and said in index.data(Qt.ToolTipRole)
    assert index.data(Qt.EditRole) == stored == row.book.get("GENRE")
    click(view, row)
    assert books.info.values["Genre"].full == said


def test_more_details(books):
    view, row = books.series, books.rows[0]
    height = view.height_of_row
    row.book.set("GENRE", "Fantasy")
    row.book.channels = 2
    pick(view.menu(), "Show for each book", "Genre")
    assert shown(view, row) == ["Fantasy"]
    pick(view.menu(), "Show for each book", "Channels")
    assert shown(view, row) == ["Fantasy", "2 channels"] and shown(view, books.rows[1]) == ["", ""]
    assert not view.grab().isNull()
    offered = [action.text() for action in view.menu().actions()[3].menu().actions()]
    assert "Bitrate" in offered and not {"Title", "Status", "Size"} & set(offered)
    for name in ("Genre", "Channels"):
        pick(view.menu(), "Show for each book", name)
    assert view.height_of_row == height


def test_the_choices_are_remembered(books):
    view = books.series
    pick(view.menu(), "Sort groups by", "Total length")
    pick(view.menu(), "Sort groups by", "Descending")
    pick(view.menu(), "Sort books by", "Release date")
    pick(view.menu(), "Show for each book", "Genre")
    for name in ("Release date", "Publisher"):      # those are shown at first
        pick(view.menu(), "Show for each book", name)
    view.fold("Tales")
    assert books.series_options.isVisible()
    state = view.state()
    assert state["order"] == "Total length" and state["down"] and state["closed"] == ["Series: tales"]
    assert state["books"] == "Release date" and not state["books_down"] and len(state["extra"]) == 1
    books.close()
    again = app.Window(books.store)
    again.show()
    assert again.series.state() == state
    again.as_table.click()
    assert not again.series_options.isVisible()
    again.close()
    again.deleteLater()
    for wrong in (None, [], {"order": "x", "down": 3, "extra": "Genre", "closed": [1, "a"]}):
        view.restore({"order": "Name", "books": "Series and part"})
        view.restore(wrong)
        assert view.state() == {"by": "Series", "order": "Name", "down": False, "books": "Series and part",
                                "books_down": False, "extra": ["date", "publisher"], "chosen": True,
                                "closed": ["a"] if wrong else []}
    view.restore({"extra": []})             # of an older version, where nothing was shown at first
    assert view.extra == ["date", "publisher"]
    view.restore({"extra": [], "chosen": True})
    assert view.extra == []


def test_many_books_stay_quick(books):
    import time
    books.model.add(*[make(f"T{n}", f"Series {n // 5}", str(n % 5 + 1)) for n in range(1500)])
    view = books.series
    start = time.perf_counter()
    pick(view.menu(), "Collapse all")
    pick(view.menu(), "Expand all")
    click(view, view._open_rows()[0])
    QTest.keyClick(view, Qt.Key_Left)
    QTest.keyClick(view, Qt.Key_Down)
    assert time.perf_counter() - start < 12     # less than a second, but not on a busy computer


def test_small_copies_of_the_covers(window, cover, tmp_path):  # noqa: F811
    asked, folder = [], tmp_path / "copies"

    def fresh():
        """As after a new start of the app."""
        return Thumbs(lambda book: asked.append(book) or cover, folder=folder)

    def find(thumbs, book):
        thumbs.find(book)
        wait(lambda: thumbs.known)
        return thumbs.find(book)

    book, other = make("A").book, make("B").book
    book.has_cover = other.has_cover = True
    first = find(fresh(), book)
    assert len(asked) == 1 and len(list(folder.iterdir())) == 1
    again = find(fresh(), book)
    assert len(asked) == 1 and again.size() == first.size()         # from the copy
    book.modified = 5                                               # the file has another cover now, maybe
    assert find(fresh(), book) and len(asked) == 2
    copies = list(folder.iterdir())
    for copy in copies:
        copy.write_bytes(b"broken")
    assert find(fresh(), book) and len(asked) == 3
    assert find(fresh(), other) and len(asked) == 4

    mine = folder / "notes.txt"
    mine.write_text("keep")
    thumbs = fresh()
    thumbs.tidy([other])
    wait(lambda: len(list(folder.iterdir())) == 2)
    assert mine.exists() and find(thumbs, other) and len(asked) == 4
    folder.joinpath("x").mkdir()
    fresh().tidy([])
    wait(lambda: len(list(folder.iterdir())) == 2)


def test_copies_are_there_when_the_list_is_painted(window, cover, tmp_path):  # noqa: F811
    books = [make(name).book for name in "ABCDEF"]
    for number, book in enumerate(books):
        book.has_cover, book.modified = True, number
    first = Thumbs(lambda book: cover, folder=tmp_path)
    for book in books:
        first.find(book)
    wait(lambda: len(first.known) == len(books))
    again = Thumbs(lambda book: cover, folder=tmp_path)
    assert all(again.find(book) for book in books) and not again.asked
    slow = Thumbs(lambda book: cover, folder=tmp_path)      # a slow drive does not stop the window for long
    slow.AT_ONCE = 0
    assert not slow.find(books[0])
    wait(lambda: slow.known)
    slow.AT_ONCE = 1e-6
    assert slow.find(books[1]) and not slow.find(books[2])
    QApplication.processEvents()
    assert slow.find(books[3])


def test_a_chosen_cover_is_copied_too(window, cover, tmp_path):  # noqa: F811
    asked = []
    book = make("A").book
    book.set_cover(cover)
    for _ in range(2):
        thumbs = Thumbs(lambda book: asked.append(1) or book.new_cover, folder=tmp_path / "copies")
        thumbs.find(book)
        wait(lambda: thumbs.known)
        assert thumbs.find(book) is not None
    assert len(asked) == 1


def test_without_a_place_for_the_copies(window, cover, tmp_path):  # noqa: F811
    (tmp_path / "file").write_text("")
    book = make("A").book
    book.has_cover = True
    thumbs = Thumbs(lambda book: cover, folder=tmp_path / "file" / "copies")
    thumbs.find(book)
    wait(lambda: thumbs.known)
    assert thumbs.find(book) is not None
    thumbs.tidy([])


def test_the_number_of_books_does_not_widen_the_window(books):
    least = books.minimumSizeHint().width()
    books.reading += 1
    books._refresh()
    books.count.setText(books.count.text() * 4)
    QApplication.processEvents()
    assert books.minimumSizeHint().width() == least
    books.resize(least, 700)
    assert not books.grab().isNull()
    books.reading -= 1
    books._refresh()


def test_room_for_names():
    most = SeriesView._most
    assert most([50, 60], 300) == 60 and most([], 300) == 0
    assert most([20, 100, 200], 20 + 90 + 90 + 86) == 90       # the short one is shown as a whole
    assert most([100], 60) == 42


@pytest.mark.parametrize("name", ["light", "dark"])
def test_all_details_have_the_full_colour(books, monkeypatch, request, name):
    """Only the count beside the name of a group and the percentage of the size are weaker."""
    request.addfinalizer(lambda: app.theme.use("auto"))     # the tests after this one do not expect a dark theme
    app.use_style(QApplication.instance(), name)
    view, texts = books.series, []
    view.extra = ["genre"]
    for row, status in zip(books.rows, ("Ready", "Waiting", "Converting, 45%, 100x", "Failed")):
        row.status, row.detail = status, "It could not be read" if status == "Failed" else ""
        row.book.set("GENRE", "Fantasy")
    books.resize(1600, 900)         # room for the length and the size
    books.table.selectRow(0)
    QApplication.processEvents()
    paint = look.paint_text

    def spy(painter, rect, text, color, *more):
        texts.append((text, color.name(QColor.HexArgb)))
        paint(painter, rect, text, color, *more)
    for place in ("converter.window.look.paint_text", "converter.window.series_view.paint_text"):
        monkeypatch.setattr(place, spy)
    view.arrange()
    view.viewport().grab()
    full = view.palette().color(QPalette.Active, QPalette.Text).name(QColor.HexArgb)
    assert full.startswith("#ff")
    for text in ("A", "N", "Fantasy", "3 chapters", "Waiting", "45%", "100x", "It could not be read", "10", "B10"):
        assert {color for some, color in texts if some == text} == {full}, text
    texts.clear()
    books.as_table.click()
    books.table.viewport().grab()
    assert ("Waiting", full) in texts


def test_a_book_without_news_has_no_status(books, monkeypatch):
    """Otherwise every line says the same, and a book with a remark does not stand out."""
    said, row = [], books.rows[0]
    monkeypatch.setattr(look, "paint_text", lambda painter, rect, text, *_: said.append(text))
    picture = QImage(200, 40, QImage.Format_ARGB32)

    def words():
        said.clear()
        picture.fill(0)
        painter = QPainter(picture)
        look.paint_status(painter, QRectF(picture.rect()), row, books.palette(), books.font(), books.font())
        painter.end()
        return said, any(picture.pixel(x, y) for x in range(30) for y in range(40))
    assert row.status == "Ready" and not look.needs_attention(row) and words() == ([], False)
    row.remarks = ["It has no title."]
    assert words() == (["1 remark"], True)
    row.remarks = ["It has no title.", "It has no cover."]
    assert words() == (["2 remarks"], True)
    row.status = "Done"
    assert "Done" in words()[0]


def test_progress_does_not_look_at_the_whole_library(books, monkeypatch):
    """That takes long with many books, and there is progress many times a second."""
    view, rows = books.series, books.model.rows
    QApplication.processEvents()
    looked, painted = [], []
    monkeypatch.setattr(view, "arrange", lambda *_: looked.append(1))
    view.soon.timeout.disconnect()
    view.soon.timeout.connect(lambda: view.arrange())
    monkeypatch.setattr(books, "_progress", lambda row, parts: painted.append((row, parts)))
    for done in range(1, 9):
        books.signals.progress.emit(rows[0], [(done, 100)])
    wait(lambda: painted)
    assert painted == [(rows[0], [(8, 100)])]           # only the newest one
    for number in range(3):
        rows[0].status = f"Converting, {number}%"
        books.model.refresh(rows[0])
        QApplication.processEvents()
    assert not looked
    rows[0].book.set("series", "Another")
    rows[0].status = "Ready"
    books.model.refresh(rows[0])
    QApplication.processEvents()
    assert looked


def test_a_stage_is_newer_than_the_progress_before_it(books):
    row = books.model.rows[0]
    books.signals.progress.emit(row, [(99, 100)])
    books._show_stage(row, engine.JOINING)
    books._tell_progress()
    assert row.status == engine.JOINING
    row.status = "Ready"


def test_the_names_of_the_steps_are_not_cut_off(books):
    view, longest = books.series, max(engine.STAGES, key=len)
    room = view.viewport().width() - view._columns(view.viewport().width())[2] - PADDING - 26
    assert view.fontMetrics().horizontalAdvance(longest) <= room
    font = books.font()
    wide = QFontMetrics(font).horizontalAdvance(longest)
    assert look.fitting(font, longest, wide).pointSizeF() == font.pointSizeF()
    assert QFontMetrics(look.fitting(font, longest, wide * 0.86)).horizontalAdvance(longest) <= wide * 0.86


def test_a_description_has_several_lines(books):
    view, row = books.series, books.rows[0]
    row.book.set("DESCRIPTION", "A lamp that burns under water. " * 40)
    books.resize(1900, 900)
    QApplication.processEvents()

    def place():
        view.arrange()
        return next(place for column, _, place in view._spots_of_details(view.rect_of(row)) if column.key == "description")
    line = view.fontMetrics().height() + 1
    view.extra = ["description"]
    alone = place()
    assert view.lines == 2 and alone.height() == 2 * line and view.taller == 0
    assert alone.width() > 0.55 * (view._columns(view.viewport().width())[0] - view._left())       # the names are short
    row.book.set("PUBLISHER", "Example House")
    view.extra = ["description", "publisher"]
    assert place().height() == 3 * line     # the row is that high anyway
    before = view.grab().toImage()
    row.book.set("DESCRIPTION", "A lamp that burns under water. " * 4)
    assert place() and view.grab().toImage() != before
    row.book.set("DESCRIPTION", "Short.")
    assert place().height() == line and view.lines == 1
    books.resize(700, 900)
    QApplication.processEvents()
    row.book.set("DESCRIPTION", "A lamp that burns under water. " * 40)
    below = place()
    assert below.left() == view._left() and below.height() == 2 * line and below.bottom() <= view.rect_of(row).bottom()


def test_the_other_view_keeps_the_selection(books):
    chosen = [books.rows[1], books.rows[3]]
    books.table.select_rows(chosen)
    for button in (books.as_table, books.as_series, books.as_table):
        button.click()
        QApplication.processEvents()
        assert books.table.selected_rows() == chosen
        assert books.selected_button.text() == "Convert selected (2)"


def describe(window, row, text):
    row.book.set("DESCRIPTION", text)
    window.table.select_rows([row])
    window._show_details()
    for _ in range(9):
        QApplication.processEvents()
    return window.info.splitter.sizes()


def test_a_long_description_gets_more_width_below_the_table(books):
    info, row = books.info, books.rows[0]
    books.as_table.click()
    books.resize(1900, 900)
    facts, short = describe(books, row, "Short.")
    room = facts + short
    assert abs(short - room / 3) <= 1
    wide = describe(books, row, "A lamp that burns under water. " * 45)[1]
    assert short < wide < describe(books, row, "A lamp that burns under water. " * 400)[1]
    for value in (*info.TAGS, *info.FILE):      # and no other text is cut off for it
        assert info.values[value].text() == info.values[value].full != ""
    describe(books, row, "A lamp that burns under water. " * 45)
    assert info.description.verticalScrollBar().maximum() == 0
    handle = info.splitter.handle(1)
    QTest.mousePress(handle, Qt.LeftButton)
    handle.moveSplitter(900)
    QTest.mouseRelease(handle, Qt.LeftButton)
    chosen = info.splitter.sizes()
    # The app remembers thousandths of the width, so it can be a pixel off.
    assert chosen[1] != wide and abs(describe(books, row, "Short.")[1] - chosen[1]) <= 1
    books.as_series.click()
    books.as_table.click()
    QApplication.processEvents()
    assert abs(info.splitter.sizes()[1] - chosen[1]) <= 1
    assert books.store.value("Window/description_share", 0, int) == info.share > 0
    QTest.mouseDClick(handle, Qt.LeftButton)
    assert describe(books, row, "Short.") == [facts, short]


def test_the_cover_beside_the_library_stays_large(books):
    info, row = books.info, books.rows[0]
    books.resize(1600, 1000)        # high enough for the largest cover, also with the higher lines of Segoe UI
    for text in ("Short.", "A lamp that burns under water. " * 400, ""):
        describe(books, row, text)
        assert info.cover.height() == info.cover.highest, text
    describe(books, row, "A lamp that burns under water. " * 400)
    assert info.description.height() >= 42
    info.size_cover(100)
    QApplication.processEvents()
    assert info.cover.height() == 100
    QTest.mouseDClick(info.splitter.handle(1), Qt.LeftButton)
    QApplication.processEvents()
    assert info.cover.height() == info.cover.highest
