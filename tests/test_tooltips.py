"""Tooltips say something that cannot be read anyway."""

from PySide6.QtCore import QEvent, QPoint
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QTableWidget, QTableWidgetItem, QWidget

from book_info import Value
from dialogs import OpusDialog
from engine import OpusSettings
from test_app import window  # noqa: F401  (a fixture)
from widgets import CutTips, wrap


def test_the_opus_settings_say_everything_once(window):  # noqa: F811
    # With a changed option, so that the advanced ones are open.
    dialog = OpusDialog(OpusSettings(dtx=True, complexity=5))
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
