"""Tooltips say something that cannot be read anyway."""

from dataclasses import replace

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QHelpEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QWidget,
)

from converter.audio import engine
from converter.audio.engine import Book, OpusSettings
from converter.books.fields import default_fields
from converter.window.book_info import Value
from converter.window.dialogs import EncoderDialog, TagEditor
from converter.window.join_dialog import JoinDialog
from converter.window.lookup_dialog import LookupDialog, Online
from converter.window.source_dialog import SourcesDialog
import test_lookup
from test_app import window  # noqa: F401  (a fixture)
from converter.window.widgets import CutTips, wrap


def test_the_opus_settings_say_everything_once(window):  # noqa: F811
    # With a changed option, so that the advanced ones are open.
    dialog = EncoderDialog(OpusSettings(dtx=True, complexity=5))
    dialog.show()
    visible = {wrap(w.text()) for kind in (QLabel, QAbstractButton) for w in dialog.findChildren(kind)
               if w.isVisible() and w.text()}
    assert wrap("Higher sounds better but converts slower.") in visible
    double = [w.toolTip() for w in dialog.findChildren(QWidget) if w.toolTip() in visible]
    assert not double
    # Screen readers do not connect the text below with the option by themselves.
    assert dialog.complexity.accessibleDescription() == "Higher sounds better but converts slower."
    assert "silence" in dialog.dtx.accessibleDescription() and not dialog.dtx.toolTip()
    assert "Auto: switches" in dialog.mode.toolTip()        # that is not shown anywhere else
    assert dialog.bitrates[32].accessibleName() == "32 kbps"
    dialog.reject()


def test_a_value_only_has_one_when_it_is_cut(window):  # noqa: F811
    value = Value()
    value.show()
    value.resize(400, 24)
    value.show_text("Short")
    assert value.toolTip() == ""
    value.show_text("Short", "Something else")
    assert value.toolTip() == wrap("Something else")
    value.show_text("A text that needs much more room than there is. " * 5)
    assert "much more room" in value.toolTip()
    value.show_text("Rather short")
    value.resize(40, 24)
    QApplication.processEvents()
    assert value.toolTip() == wrap("Rather short")


def test_cells_only_show_one_when_they_are_cut(window):  # noqa: F811
    table = QTableWidget(1, 3)
    for column, (text, tip) in enumerate((("Short", "Short"), ("Quite a long text " * 9,) * 2, ("Short", "More"))):
        table.setItem(0, column, QTableWidgetItem(text.strip()))
        table.item(0, column).setToolTip(wrap(tip))
    table.show()
    tips = CutTips(table)

    def is_hidden(column):
        place = table.visualItemRect(table.item(0, column)).center()
        return tips.eventFilter(table.viewport(), QHelpEvent(QEvent.ToolTip, place, QPoint()))
    assert [is_hidden(column) for column in range(3)] == [True, False, False]


def test_every_tooltip_can_wrap(window, tmp_path, monkeypatch):  # noqa: F811
    """Only formatted ones wrap by themselves."""
    for source in test_lookup.DEFAULTS:         # the window of the lookup starts to search by itself
        monkeypatch.setattr(type(source), "search", lambda *_: [])
    book = Book(tmp_path / "x.m4b", duration=100, chapters=[(0, "One")])
    dialogs = [EncoderDialog(OpusSettings()), TagEditor([book]), TagEditor([book, replace(book)]),
               LookupDialog([book, replace(book)], default_fields(), Online(sources={
                   s.name: s for s in test_lookup.DEFAULTS})), JoinDialog([book, replace(book)]), SourcesDialog()]
    for place in (window, *dialogs):
        for widget in (place, *place.findChildren(QWidget)):
            tip = widget.toolTip()
            assert not tip or tip.startswith("<p>"), tip
    for dialog in dialogs:
        dialog.reject()


def test_no_hint_about_the_separator(window, tmp_path):  # noqa: F811
    editor = TagEditor([Book(tmp_path / "x.m4b", duration=100)])
    assert not [w.toolTip() for w in editor.findChildren(QWidget) if engine.SEPARATOR in w.toolTip()]
    assert "comma" in editor.fields["author"].toolTip() and "eparate" not in editor.fields["title"].toolTip()
    editor.reject()


def is_highlighted(button):
    """Whether being the default can be seen."""
    was, now = button.isDefault(), button.grab().toImage()
    button.setDefault(False)
    plain = button.grab().toImage()
    button.setDefault(was)
    return now != plain


def test_no_button_is_highlighted(window, tmp_path):  # noqa: F811
    book = Book(tmp_path / "x.m4b", duration=100)
    window.show()
    for place in (window, EncoderDialog(OpusSettings()), TagEditor([book]), JoinDialog([book, replace(book)])):
        place.show()
        QApplication.processEvents()
        buttons = place.findChildren(QPushButton)
        assert buttons and not any(map(is_highlighted, buttons))
        if place is not window:
            assert any(button.isDefault() for button in buttons)
            done = []
            place.accepted.connect(lambda: done.append(1))
            QTest.keyClick(place, Qt.Key_Return)
            assert done         # Enter is still OK
