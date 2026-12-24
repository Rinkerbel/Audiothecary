"""The sign in the list that a book was joined from several files."""

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem

from converter.audio import joining
from converter.audio.engine import Book
from converter.window.table import Row
from test_app import cell, window       # noqa: F401  (a fixture)


def add(window, count, title="A very long title that never fits in here", status="Ready"):
    files = [Book(Path(f"C:/x/{title[:6]}/Part {n}.mp3"), duration=60, sample_rate=44100, channels=2)
             for n in range(1, max(count, 1) + 1)]
    book = joining.join(files, "none") if count else files[0]
    book.set("title", title)
    row = Row(book, status=status)
    window.model.add(row)
    window._refresh()
    return row


def option(window, index, width=250):
    result = QStyleOptionViewItem()
    result.initFrom(window.table)
    result.rect = window.table.rect()
    result.rect.setRect(0, 0, width, 30)
    result.font = window.table.font()
    window.table.itemDelegate().initStyleOption(result, index)
    return result


def painted(window, index, width=250, selected=False):
    """The cell as a picture."""
    picture = QImage(width, 30, QImage.Format_RGB32)
    picture.fill(Qt.gray)        # the text can be black or white
    painter = QPainter(picture)
    how = option(window, index, width)
    if selected:
        how.state |= how.state.State_Selected
    window.table.itemDelegate().paint(painter, how, index)
    painter.end()
    return picture


def badge(window, row, width):
    return window.table.itemDelegate()._badge(row, width)[0]


def test_only_joined_books_have_a_badge(window, monkeypatch):
    joined, single = add(window, 12), add(window, 0)
    marked = []
    delegate = window.table.itemDelegate()
    monkeypatch.setattr(delegate, "_paint_badge", lambda *args: marked.append((args[2], args[3])))
    window.resize(1400, 800)
    window.show()
    window.table.grab()
    assert marked and set(marked) == {(joined, False)}
    # Where the title and the badge do not both fit, only the joined book has a shorter title.
    index = cell(window, "Title", 0)
    narrow = delegate.sizeHint(option(window, index), index).width() - 30
    assert option(window, index, narrow).text != joined.book.title
    assert option(window, cell(window, "Title", 1), narrow).text == single.book.title


def test_the_text_ends_before_the_badge(window):
    row = add(window, 12)
    index = cell(window, "Title")
    wide = window.table.itemDelegate().sizeHint(option(window, index), index).width()
    window.table.resizeColumnToContents(index.column())
    assert window.table.columnWidth(index.column()) >= wide
    assert option(window, index, wide).text == row.book.title and badge(window, row, wide) == "12 files"
    before = [badge(window, row, width) for width in range(wide, 5, -1)]
    kinds = [text for n, text in enumerate(before) if not n or before[n - 1] != text]
    assert kinds == ["12 files", "12", ""]
    for width in range(20, wide, 3):
        text, taken, _ = window.table.itemDelegate()._badge(row, width)
        how = option(window, index, width)
        if taken:
            assert how.fontMetrics.horizontalAdvance(how.text) <= width - taken
            assert len(how.text) >= 4 and how.text.endswith("…") or how.text == row.book.title


@pytest.mark.parametrize("status", ["Ready", "Done", "Failed"])
@pytest.mark.parametrize("selected", [False, True])
def test_the_badge_is_painted_at_the_right_end(window, status, selected):
    add(window, 12, "Tale", status)
    add(window, 0, "Tale", status)
    for row in window.rows:
        row.book.file_tags = dict(row.book.tags)
    window._refresh()
    with_badge, without = (painted(window, cell(window, "Title", n), 250, selected) for n in (0, 1))
    different = [x for x in range(250) if any(with_badge.pixel(x, y) != without.pixel(x, y)
                                              for y in range(30))]
    assert different and min(different) > 125 and 230 <= max(different) < 240


def test_the_badge_is_no_part_of_the_text(window):
    row = add(window, 12)
    index = cell(window, "Title")
    assert index.data() == index.data(Qt.EditRole) == row.book.title
    assert row.book.get("title") == row.book.title


def test_tooltips(window):
    add(window, 12)
    add(window, 3, "")
    add(window, 0)
    text = cell(window, "Title", 0).data(Qt.ToolTipRole)
    assert "A very long title" in text and "Joined from 12 files:<br>Part 1.mp3<br>Part 2.mp3" in text
    assert "Part 10.mp3<br>and 2 more" in text and "Part 11" not in text
    text = cell(window, "Title", 1).data(Qt.ToolTipRole)
    assert "No title" in text and "Part 3.mp3" in text and "more" not in text
    assert "Joined" not in cell(window, "Title", 2).data(Qt.ToolTipRole)
    assert "Joined" not in cell(window, "Author", 0).data(Qt.ToolTipRole)


def test_the_first_column_has_it_without_a_title(window):
    add(window, 12)
    table, keys = window.table, [column.key for column in window.model.columns]
    assert window.model.badge == keys.index("title")
    table.horizontalHeader().moveSection(0, 3)
    assert window.model.badge == keys.index("title")
    table._show_column(keys.index("title"), False)
    header = table.horizontalHeader()
    first = next(i for i in map(header.logicalIndex, range(header.count()))
                 if not table.isColumnHidden(i))
    assert window.model.badge == first != keys.index("title")
    assert "Joined from" in window.model.index(0, first).data(Qt.ToolTipRole)
    table._show_column(keys.index("title"), True)
    assert window.model.badge == keys.index("title")


def test_column_with_the_number_of_files(window):
    for count in (12, 0, 3):
        add(window, count, f"Tale {count}")
    keys = [column.key for column in window.model.columns]
    place = keys.index("files")
    assert window.table.isColumnHidden(place)       # until it is chosen
    window.table._show_column(place, True)
    assert [window.model.index(n, place).data() for n in range(3)] == ["12", "", "3"]
    assert "A single file" in window.model.index(1, place).data(Qt.ToolTipRole)
    window.table.sortByColumn(place, Qt.AscendingOrder)
    assert [len(row.book.files) for row in window.table.ordered_rows()] == [3, 12, 0]
    window.table.sortByColumn(place, Qt.DescendingOrder)
    assert [len(row.book.files) for row in window.table.ordered_rows()] == [12, 3, 0]


def test_the_selected_book_says_it_too(window):
    joined, single = add(window, 12), add(window, 0)
    info = window.info
    window.table.select_rows([joined])
    assert info.values["File"].full.startswith("Joined from 12 files in ")
    assert not info.joined.isVisible()
    info.collapse(True)
    QApplication.processEvents()
    assert info.joined.isVisible() and "Joined from 12 files:" in info.joined.toolTip()
    window.table.select_rows([single])
    assert not info.joined.isVisible()
    window.table.select_rows([joined, single])
    assert not info.joined.isVisible()
