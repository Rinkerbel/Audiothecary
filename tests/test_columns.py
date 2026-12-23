"""Headings and cells of the list line up, with space and a line between the columns."""

from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QLineEdit

import settings
from engine import Book
from fields import Field, default_columns
from join_dialog import JoinDialog
from table import OLDER_WIDTHS, WIDER, BookModel, BookTable, Row, make_column
from test_app import cell, window       # noqa: F401  (a fixture)
from widgets import PADDING, NumberBox


@pytest.fixture
def full(window):
    window.resize(1500, 900)
    columns = [Field("HHH", name="HHH"), Field("HH", name="part", kind="number"), *default_columns()]
    window.set_columns([columns[0], *[c for c in columns[2:]]])
    for number in range(3):
        book = Book(Path(f"C:/x/{number}.m4b"), duration=3600, size=10_000_000)
        for name in ("HHH", "title", "part"):
            book.set(name, "HHH")
        window.model.add(Row(book))
    window._refresh()
    QApplication.processEvents()
    return window


def ink(picture, left, right, rows):
    """The first and last column between left and right with something drawn on it."""
    found = [x for x in range(left, right)
             if any(picture.pixel(x, y) != picture.pixel(left, y) for y in rows)]
    return found[0] - left, found[-1] - left


def places(window, label):
    """Where the heading and the first cell have their text, inside the column."""
    table = window.table
    column = [c.label for c in window.model.columns].index(label)
    header = table.horizontalHeader()
    left, width = header.sectionViewportPosition(column), header.sectionSize(column)
    top = table.rowViewportPosition(0)
    head, body = header.grab().toImage(), table.viewport().grab().toImage()
    middle = header.height() // 2
    return (ink(head, left + 2, left + width - 2, range(middle - 1, middle + 2)),
            ink(body, left + 2, left + width - 2, range(top + 8, top + table.rowHeight(0) - 8)), width)


def test_a_heading_begins_where_its_cells_do(full):
    for order in (None, Qt.AscendingOrder, Qt.DescendingOrder):
        if order is not None:
            column = [c.label for c in full.model.columns].index("HHH")
            full.table.sortByColumn(column, order)
            QApplication.processEvents()
        heading, text, _ = places(full, "HHH")
        # The same letters, so the same place.
        assert heading[0] == text[0] and PADDING - 2 <= text[0] + 2 <= PADDING + 3


def test_amounts_and_their_headings_end_together(full):
    model = full.model
    sides = {column.label: model.headerData(n, Qt.Horizontal, Qt.TextAlignmentRole) & int(Qt.AlignRight) != 0
             for n, column in enumerate(model.columns)}
    assert {name for name, right in sides.items() if right} == {
        "Length", "Size", "New size", "Bitrate", "Sample rate"} & set(sides)
    assert not make_column(Field("Mine", name="MINE", kind="number")).right
    heading, text, width = places(full, "Length")
    assert abs(heading[1] - text[1]) <= 2 and text[1] + 2 <= width - PADDING + 1


def test_a_line_between_the_columns(full):
    table = full.table
    full.rows[1].status = "Done"
    full._refresh()
    table.select_rows([full.rows[2]])
    QApplication.processEvents()
    body = table.viewport().grab().toImage()
    edge = table.columnViewportPosition(0) + table.columnWidth(0) - 1
    for row in range(3):
        y = table.rowViewportPosition(row) + 3
        assert body.pixel(edge, y) != body.pixel(edge - 1, y) == body.pixel(edge - 3, y)
        assert body.pixel(edge + 1, y) == body.pixel(edge - 1, y)       # the colour reaches the line


def test_the_editor_lies_over_the_text(full):
    table = full.table
    for label, kind in (("HHH", QLineEdit), ("Part", NumberBox)):
        place = cell(full, label)
        table.setCurrentIndex(place)
        table.edit(place)
        editor = next(e for e in table.viewport().findChildren(kind) if e.isVisible())
        assert editor.geometry().left() == table.visualRect(place).left()
        assert editor.width() >= table.visualRect(place).width() - 1
        line = editor if kind is QLineEdit else editor.lineEdit()
        margin = line.textMargins().left() + 2 + (0 if kind is QLineEdit else line.x())
        assert abs(margin - PADDING) <= 1
        table.closeEditor(editor, table.itemDelegate().EndEditHint.NoHint)


def test_the_width_for_the_whole_text(full):
    full.table.resizeColumnToContents(0)
    row = full.rows[0]
    delegate = full.table.itemDelegate()
    from test_badge import option
    how = option(full, cell(full, "HHH"), full.table.columnWidth(0))
    assert how.rect.width() >= how.fontMetrics.horizontalAdvance(row.book.get("HHH"))
    assert delegate.inset > 0


@pytest.mark.parametrize("extra", [0, WIDER], ids=["rc3", "rc4"])
def test_widths_from_before(window, extra):
    table = window.table
    now = {column.key: column.width for column in window.model.columns}
    old = {"sort": ["", False], "columns": [
        ["title", OLDER_WIDTHS["title"] + extra, True], ["author", 222, True],
        ["length", now["length"] - WIDER + extra, True]]}
    table.restore_layout(old)
    assert [table.widths[name] for name in ("title", "author", "length")] == [now["title"], 222, now["length"]]
    table.widths["title"] = OLDER_WIDTHS["title"] + extra       # chosen now, so it stays
    window._save_columns()
    again = BookTable(BookModel())
    again.restore_layout(settings.load_layout(window.store))
    assert again.widths["title"] == OLDER_WIDTHS["title"] + extra


def test_the_usual_columns_fit_beside_a_scroll_bar(window):
    window.resize(1200, 700)
    for number in range(60):
        window.model.add(Row(Book(Path(f"C:/x/{number}.m4b"), duration=3600, size=10)))
    window._refresh()
    QApplication.processEvents()
    assert window.table.verticalScrollBar().isVisible()
    assert not window.table.horizontalScrollBar().isVisible()
    assert sum(column.width for column in window.model.columns if column.shown) <= 1160


def test_headings_of_the_join_window(window):
    dialog = JoinDialog([Book(Path(f"C:/x/{n}.mp3"), duration=9) for n in range(2)], parent=window)
    head = [dialog.table.horizontalHeaderItem(n).textAlignment() for n in range(4)]
    assert head[3] & int(Qt.AlignRight) and not any(int(a) & int(Qt.AlignRight) for a in head[:3])
    assert dialog.table.horizontalHeader().defaultAlignment() & Qt.AlignLeft


def check_no_hole(table):
    header, end = table.horizontalHeader(), 0
    for index in map(header.logicalIndex, range(header.count())):
        if table.isColumnHidden(index):
            assert header.sectionSize(index) == 0
            continue
        assert header.sectionPosition(index) == end
        end += header.sectionSize(index)
    assert header.length() == end
    wanted = sum(table.widths.get(c.key, c.width) for n, c in enumerate(table.books.columns)
                 if not table.isColumnHidden(n))
    assert end == max(wanted, table.viewport().width())


def test_hiding_a_column_leaves_no_hole(window):
    window.resize(1900, 900)
    QApplication.processEvents()
    table = window.table
    header = table.horizontalHeader()
    check_no_hole(table)
    shown = [n for n in map(header.logicalIndex, range(header.count())) if not table.isColumnHidden(n)]
    widths = [table.columnWidth(n) for n in shown[:-1]]
    for index in (shown[1], shown[len(shown) // 2], shown[-1], shown[0]):
        table._show_column(index, False)
        check_no_hole(table)
    table.restore_layout(table.layout_state())
    check_no_hole(table)
    window.set_columns(table.ordered_columns())
    check_no_hole(table)
    header.moveSection(header.visualIndex(shown[2]), 0)
    check_no_hole(table)
    again = BookTable(BookModel())
    again.resize(table.size())
    again.show()
    again.restore_layout(settings.load_layout(window.store))
    QApplication.processEvents()
    check_no_hole(again)
    header.moveSection(0, header.visualIndex(shown[1]))
    for index in (shown[0], shown[-1], shown[1], shown[len(shown) // 2]):
        table._show_column(index, True)
        check_no_hole(table)
    assert [table.columnWidth(n) for n in shown[:-1]] == widths
    table._show_column(shown[1], False)
    table.reset_columns()
    check_no_hole(table)
