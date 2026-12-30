"""Tests that everything follows the theme, by comparing it with windows that were made in it."""

import gc
import sys

import pytest
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialogButtonBox, QLineEdit, QMenu, QPlainTextEdit, QPushButton, QRadioButton, QSpinBox,
    QStyle, QStyleOptionButton, QTableWidget, QTabWidget, QWidget,
)

from test_app import wait, window  # noqa: F401
from test_lookup import HOBBIT, make_book, server  # noqa: F401
from test_lookup_dialog import cover, open_dialog, pictures, search  # noqa: F401
from converter.audio.engine import OpusSettings
from converter.books import settings
from converter.online import lookup
from converter.online.source_files import State
from converter.window import app, look, theme
from converter.window.dialogs import EncoderDialog, TagEditor
from converter.window.drawing import draw
from converter.window.source_dialog import SourcesDialog
from converter.window.table import Row
from converter.window.widgets import Calendar, DateButton

LIGHT = QPalette(QColor("#f0f0f0"))
DARK = QPalette(QColor("#3c3c3c"), QColor("#1e1e1e"))
DARK.setColor(QPalette.Base, QColor("#2d2d2d"))


@pytest.fixture
def switch():
    qt = QApplication.instance() or QApplication([])
    before, flash = QPalette(qt.palette()), qt.cursorFlashTime()
    qt.setCursorFlashTime(0)        # a blinking cursor is only in some of the pictures

    def switch(palette):
        qt.setPalette(palette)
        for _ in range(5):
            qt.processEvents()
    yield switch
    switch(before)
    qt.setCursorFlashTime(flash)


def same_after_a_switch(switch, make):
    """Whether a widget looks the same if the theme changes later."""
    for first, then in ((LIGHT, DARK), (DARK, LIGHT)):
        pictures = []
        for start in (first, then):
            switch(start)
            widget = make()
            widget.show()
            switch(then)
            pictures.append(widget.grab().toImage())
            widget.close()
        assert pictures[0].size() == pictures[1].size()
        if pictures[0] != pictures[1]:
            wrong = [(x, y) for x in range(pictures[0].width()) for y in range(pictures[0].height())
                     if pictures[0].pixel(x, y) != pictures[1].pixel(x, y)]
            pytest.fail(f"{len(wrong)} pixels differ, from {min(wrong)} to {max(wrong)}")


@pytest.mark.parametrize("view", ["table", "series"])
def test_main_window(switch, tmp_path, view):
    count = []

    def make():
        count.append(1)
        made = app.Window(app.QSettings(str(tmp_path / f"{len(count)}.ini"), app.QSettings.IniFormat))
        for status, tags in (("Done", {"title": "A"}), ("Failed", {}), ("Ready", {"title": "C"})):
            made.model.add(Row(make_book(**tags), status=status))
        made.table.selectRow(1)
        made.as_series.setChecked(view == "series")
        made.look_again.stop()      # its warning signs would come in the middle on a slow computer
        made.puzzle.show_states([State("x.py", "X", 1, broken=len(count) > 100)])
        return made
    same_after_a_switch(switch, make)


@pytest.mark.parametrize("make", [
    Calendar, lambda: EncoderDialog(OpusSettings()), lambda: QCheckBox("x"),
    lambda: TagEditor([make_book(title="x", DATE="2020-01-01")])], ids="calendar opus box tags".split())
def test_other_windows(switch, make):
    same_after_a_switch(switch, make)


def test_sources_window(switch):
    def make():
        made = SourcesDialog()
        made.show_states([State("x.py", "X", 1, status="Up to date")])
        return made
    same_after_a_switch(switch, make)


def test_lookup_window(switch, server, pictures, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "store", None)        # nor the dividers of the window before
    def make():
        server.answers = [(200, {}, [HOBBIT]), (404, {}, {})]
        lookup._answers.clear()
        dialog = open_dialog(make_book(title="The Hobbit", author="Tolkien"))
        search(dialog)
        wait(dialog.finish.isEnabled)
        # The found cover comes later, and is then converted by another thread. Until then there are dots.
        wait(lambda: dialog.icons and dialog.new_info.text() and dialog.options.after.text() not in ("", "…"))
        dialog.resize(1000, 700)        # not the size that another test left
        dialog._say("The search failed.", True)
        return dialog
    same_after_a_switch(switch, make)


def test_the_button(window, monkeypatch):  # noqa: F811
    used = []
    monkeypatch.setattr(theme, "use", used.append)
    button = window.theme
    assert button.name == "auto" and "follows" in button.accessibleName() and not button.toolTip()
    icons = []
    for name in ("light", "dark", "auto"):
        icons.append(button.icon().pixmap(20, 20).toImage())
        button.click()
        assert button.name == name == used[-1] == window.store.value("Window/theme")
        assert name in button.accessibleName() or name == "auto"
    assert icons[0] != icons[1] != icons[2] != icons[0]
    assert button.focusPolicy() != Qt.NoFocus
    window.store.setValue("Window/theme", "pink")
    assert theme.ThemeButton(window.store).name == "auto"
    theme.use("pink")
    assert DateButton(app.QLineEdit()).icon().isNull() is False


# ---------------------------------------------------------------- the rounded style

@pytest.fixture
def rounded(window):  # noqa: F811
    qt = QApplication.instance()
    before = qt.style().name()

    def use(style):
        gc.collect()        # a new style goes through all widgets, also those of other tests
        style()
    use(lambda: app.use_style(qt))
    yield window
    use(lambda: qt.setStyle(before))


@pytest.mark.parametrize("make", [
    lambda: EncoderDialog(OpusSettings()), lambda: TagEditor([make_book(title="x", DATE="2020-01-01")]),
    lambda: QCheckBox("x")], ids="opus tags box".split())
def test_rounded_windows_follow_the_theme(rounded, switch, make):
    same_after_a_switch(switch, make)


def corner_and_edge(widget):
    """The colours in the corner and in the middle of the left edge."""
    picture = widget.grab().toImage()
    return picture.pixelColor(0, 0).name(), picture.pixelColor(0, picture.height() // 2).name()


def test_corners_are_round(rounded, switch):
    switch(LIGHT)
    for part in (QPushButton("x"), QLineEdit("x"), QComboBox(), QSpinBox(), QPlainTextEdit("x"), QTableWidget(3, 3)):
        holder = QWidget()
        part.setParent(holder)
        part.resize(120, 30 if part.sizeHint().height() < 60 else 90)
        holder.show()
        corner, edge = corner_and_edge(holder)
        assert corner == LIGHT.color(QPalette.Window).name() != edge, part
        holder.close()


def test_menus_and_lists_open(rounded, switch):
    switch(DARK)
    menu, box = QMenu(rounded), QComboBox(rounded)
    box.addItems(["one", "two"])
    menu.addAction("Edit").setCheckable(True)
    menu.addSeparator()
    menu.addMenu("More").addAction("x")
    menu.popup(rounded.pos())
    menu.setActiveAction(menu.actions()[0])
    assert menu.testAttribute(Qt.WA_TranslucentBackground) and menu.isVisible()
    assert menu.grab().toImage().pixelColor(0, 0).alpha() < 60
    menu.close()
    box.show()
    box.showPopup()
    assert box.view().window().grab().toImage().pixelColor(0, 0).alpha() < 60
    box.hidePopup()


def test_a_choice_is_round_and_a_tick_is_not(rounded, switch):
    switch(LIGHT)
    corners = []
    for part in (QRadioButton("x"), QCheckBox("x")):
        part.setChecked(True)
        part.show()
        option = QStyleOptionButton()
        part.initStyleOption(option)
        kind = QStyle.SE_RadioButtonIndicator if isinstance(part, QRadioButton) else QStyle.SE_CheckBoxIndicator
        spot = part.style().subElementRect(kind, option, part).topLeft() + QPoint(1, 1)
        corners.append(part.grab().toImage().pixelColor(spot).name())
        part.close()
    assert corners[0] == LIGHT.color(QPalette.Window).name() != corners[1]


@pytest.mark.parametrize("typing", [False, True], ids=["choice", "typing"])
@pytest.mark.parametrize("palette", [LIGHT, DARK], ids=["light", "dark"])
def test_a_list_that_drops_down_looks_like_a_menu(rounded, switch, palette, typing):
    """The text stays as it is on the chosen line, and the line is never in the full colour of a selection."""
    switch(palette)
    box = QComboBox(rounded, editable=typing)
    box.addItems(["a", "b"])
    box.show()
    box.showPopup()
    view = box.view()
    view.setCurrentIndex(view.model().index(1, 0))
    QApplication.processEvents()
    picture = view.viewport().grab().toImage()
    middles = [picture.pixelColor(view.visualRect(view.model().index(row, 0)).center()) for row in range(2)]
    assert middles[0] != middles[1] and abs(middles[0].lightness() - middles[1].lightness()) < 40
    assert view.visualRect(view.model().index(0, 0)).height() >= box.fontMetrics().height() + 8
    box.hidePopup()


def test_the_buttons_of_qt_are_written_like_ours(rounded):
    box = QDialogButtonBox(QDialogButtonBox.RestoreDefaults)
    assert box.buttons()[0].text().replace("&", "") == "Restore defaults"


def test_scroll_bars_work(rounded):
    text = QPlainTextEdit("\n".join("line" for _ in range(200)))
    text.resize(200, 200)
    text.show()
    QApplication.processEvents()
    bar = text.verticalScrollBar()
    QTest.mousePress(bar, Qt.LeftButton, pos=bar.rect().center())
    QTest.mouseRelease(bar, Qt.LeftButton, pos=bar.rect().center())
    assert 0 < bar.value() < bar.maximum()
    before = bar.value()
    QTest.mouseClick(bar, Qt.LeftButton, pos=bar.rect().bottomLeft() - bar.rect().topLeft())
    assert bar.value() > before
    text.close()


def on_screen(widget):
    """As it is on the screen now. grab() would draw it again."""
    QApplication.processEvents()
    return widget.screen().grabWindow(widget.winId()).toImage()


@pytest.mark.parametrize("make", [QPlainTextEdit, QTableWidget], ids=["text", "table"])
def test_scrolling_leaves_no_bits_of_the_line(rounded, switch, make):
    switch(LIGHT)
    holder, area = QWidget(), make()
    if make is QTableWidget:
        area.setColumnCount(1)
        area.setRowCount(60)
        area.setVerticalScrollMode(QTableWidget.ScrollPerPixel)
        area.horizontalHeader().hide()
        area.verticalHeader().hide()
    else:
        area.setPlainText("\n".join("line" for _ in range(60)))
    area.setParent(holder)
    area.setGeometry(10, 10, 200, 90)
    holder.resize(220, 110)
    holder.show()
    for _ in range(4):
        QApplication.processEvents()
        area.verticalScrollBar().setValue(area.verticalScrollBar().value() + 3)
    scrolled = on_screen(holder)
    for widget in (holder, *holder.findChildren(QWidget)):
        QWidget.update(widget)
    assert scrolled == on_screen(holder)
    holder.close()


def test_lists_touch_their_line(rounded, switch):
    switch(LIGHT)
    holder, table = QWidget(), QTableWidget(30, 1)
    table.setParent(holder)
    table.resize(300, 200)
    holder.show()
    QApplication.processEvents()
    heads, rows = table.horizontalHeader(), table.viewport()
    assert table.frameWidth() == 1 and table.verticalHeader().geometry().left() == 1
    assert not table.verticalHeader().mask().isEmpty() and rows.mask().isEmpty()
    table.verticalHeader().hide()
    QApplication.processEvents()
    assert not heads.mask().contains(heads.rect().topLeft()) and not rows.mask().contains(rows.rect().bottomLeft())
    table.verticalHeader().show()
    table.resize(400, 300)          # the corners go along
    QApplication.processEvents()
    assert table.verticalHeader().mask().boundingRect().bottom() == table.verticalHeader().height() - 1
    table.setFrameShape(QTableWidget.NoFrame)
    table.resize(300, 200)
    QApplication.processEvents()
    assert rows.mask().isEmpty() and heads.mask().isEmpty()
    holder.close()


def test_a_page_does_not_cover_the_round_corners(rounded):
    tabs = QTabWidget()
    for name in "ab":
        page = QWidget()
        page.setAutoFillBackground(True)
        tabs.addTab(page, name)
    tabs.resize(300, 200)

    def picture():
        tabs.show()
        QApplication.processEvents()
        return tabs.grab().toImage()
    filled = picture()
    tabs.widget(0).setAutoFillBackground(False)
    assert picture() == filled


def test_a_menu_of_a_list_is_not_cut(rounded):
    """However small the list is, and wherever it is on the screen."""
    holder = QWidget()
    table = QTableWidget(3, 3, holder)
    for place, height in ((QPoint(0, 0), 60), (QPoint(20, 100), 200), (QPoint(100, 300), 110)):
        holder.setGeometry(QRect(place, QSize(300, height)))
        table.resize(holder.size())
        holder.show()
        QApplication.processEvents()
        menu = QMenu(table)
        for number in range(31):
            menu.addAction(f"Column {number}")
        menu.popup(table.mapToGlobal(QPoint(20, 10)))
        QApplication.processEvents()
        assert menu.mask().isEmpty()
        room = menu.screen().availableGeometry()
        assert room.contains(menu.geometry())
        for action in menu.actions():
            assert menu.rect().contains(menu.actionGeometry(action))
        # What is in the list itself still gets round corners.
        assert any(not part.mask().isEmpty() for part in table.findChildren(QWidget, options=Qt.FindDirectChildrenOnly))
        menu.close()
    holder.close()


@pytest.mark.skipif(sys.platform in ("win32", "darwin"), reason="Qt knows the theme there")
def test_a_desktop_that_qt_does_not_know(switch, monkeypatch):
    """The offscreen windows of the tests are such a desktop: Qt does not follow what it is asked."""
    said = []
    monkeypatch.setattr(theme._Desktop, "_asked", lambda _: said[-1])
    monkeypatch.setattr(theme._Desktop, "_listen", lambda _: None)
    colour = lambda: QApplication.palette().color(QPalette.Window).lightness()
    usual = colour()
    try:
        theme.use("dark")
        assert colour() < 80
        theme.use("light")
        assert colour() > 200
        said.append(Qt.ColorScheme.Dark)
        theme.use("auto")
        assert colour() < 80
        said.append(Qt.ColorScheme.Light)       # changed in the settings of the desktop
        theme._desktop.changed("org.freedesktop.appearance", "color-scheme", None)
        assert colour() > 200
        said.append(Qt.ColorScheme.Unknown)
        theme.use("auto")
        assert colour() == usual
        theme.use("light")
        said.append(Qt.ColorScheme.Dark)
        theme._desktop.changed("org.freedesktop.appearance", "color-scheme", None)
        assert colour() > 200                   # the choice of the user counts more
    finally:
        said.append(Qt.ColorScheme.Unknown)
        theme.use("auto")


def test_icons_are_drawn_for_every_size():
    red, blue = QColor("red"), QColor("blue")
    icon = draw(red, lambda painter: painter.fillRect(8, 8, 16, 16, red), lambda painter: painter.fillRect(8, 8, 16, 16, blue))
    copy = QIcon(icon)
    del icon
    gc.collect()
    for side in (16, 40, 96, 256):              # a picture that is made larger or smaller has soft edges
        image = copy.pixmap(QSize(side, side), 1.0).toImage()
        row = [image.pixelColor(x, side // 2).alpha() for x in range(side)]
        assert image.width() == side and set(row) == {0, 255} and row.count(255) == side // 2
    assert copy.pixmap(QSize(16, 16), 1.0, QIcon.Disabled).toImage().pixelColor(8, 8) == blue
    see_through = QColor(0, 0, 0, 128)
    image = look.icon("stop", see_through).pixmap(QSize(256, 256), 1.0).toImage()
    row = [image.pixelColor(x, 128).alpha() for x in range(256)]
    assert max(row) in (127, 128) and sum(0 < alpha < 127 for alpha in row) <= 4
