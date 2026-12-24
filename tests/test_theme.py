"""Tests that everything follows the theme, by comparing it with windows that were made in it."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QCheckBox

from test_app import wait, window  # noqa: F401
from test_lookup import HOBBIT, make_book, server  # noqa: F401
from test_lookup_dialog import cover, open_dialog, pictures, search  # noqa: F401
from converter.audio.engine import OpusSettings
from converter.online import lookup
from converter.online.source_files import State
from converter.window import app, theme
from converter.window.dialogs import EncoderDialog, TagEditor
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


def test_lookup_window(switch, server, pictures):  # noqa: F811
    def make():
        server.answers = [(200, {}, [HOBBIT]), (404, {}, {})]
        lookup._answers.clear()
        dialog = open_dialog(make_book(title="The Hobbit", author="Tolkien"))
        search(dialog)
        wait(dialog.use.isEnabled)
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
