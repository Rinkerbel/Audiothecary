"""The last column and row have no line of their own right beside the frame of the table."""

import subprocess
import sys

import pytest

SHOW = '''
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_SCALE_FACTOR"] = sys.argv[1]
sys.path[:0] = [sys.argv[3], sys.argv[3] + "/tests"]
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QHeaderView, QTableWidget, QTableWidgetItem
from converter.window import app
from converter.window.widgets import WholeRows, line_up
qt = QApplication([])
app.use_style(qt, sys.argv[2])

def lines(table):
    """The places of the lines, from the right edge and the bottom, and of those in the headings."""
    picture = table.grab().toImage()
    ratio = picture.devicePixelRatio()
    at = lambda x, y: picture.pixelColor(int((x + 0.5) * ratio), int((y + 0.5) * ratio)).rgb()
    view, head = table.viewport().geometry(), table.horizontalHeader()
    row = view.top() + table.rowHeight(0) // 2 + 6
    back = at(view.right() - 12, row)
    right = [view.right() - x for x in range(view.right() - 8, view.right() + 1) if at(x, row) != back]
    y = head.geometry().center().y()
    top = [view.right() - x for x in range(view.right() - 8, view.right() + 1) if at(x, y) != at(view.right() - 12, y)]
    x = view.right() - 12
    down = [view.bottom() - y for y in range(view.bottom() - 8, view.bottom() + 1) if at(x, y) != at(x, view.bottom() - 12)]
    return right, top, down

def table(room):
    table = QTableWidget(3, 2)
    line_up(table)
    table.verticalHeader().hide()
    table.setItemDelegate(WholeRows(table))
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    for row in range(3):
        for column in range(2):
            table.setItem(row, column, QTableWidgetItem(""))
    table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch if not room else QHeaderView.Fixed)
    table.resize(300, 10)
    table.show()
    qt.processEvents()
    height = table.horizontalHeader().height() + 3 * table.rowHeight(0) + 2
    table.resize(300, height + room)
    qt.processEvents()
    if room:
        table.setColumnWidth(1, table.viewport().width() - table.columnWidth(0) - room)
    qt.processEvents()
    return table

full, narrow = table(0), table(4)
assert lines(full) == ([], [], []), lines(full)
right, top, down = lines(narrow)       # beside the heading there is another colour
assert (right, top[0], down) == ([4], 4, [4]), lines(narrow)
low = table(0)
low.setRowCount(9)
for row in range(9):
    for column in range(2):
        low.setItem(row, column, QTableWidgetItem(""))
qt.processEvents()
before = lines(low)
low.verticalScrollBar().setValue(1)
qt.processEvents()
assert lines(low) == before
'''


@pytest.mark.parametrize("scale", ["1", "1.25", "1.5"])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_no_line_beside_the_frame(tmp_path, scale, theme, request):
    script = tmp_path / "show.py"
    script.write_text(SHOW, "utf-8")
    done = subprocess.run([sys.executable, str(script), scale, theme, str(request.config.rootpath)],
                          capture_output=True, text=True)
    assert not done.returncode, done.stderr
