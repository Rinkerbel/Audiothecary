"""The column that says which chapters are right. It only has green boxes, and one for all of them in place of a heading."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from converter.window.look import is_dark, mix, tone
from converter.window.widgets import AllBox, CenteredTicks

FAINT = 0.4             # of the green while the table cannot be used


def fill_green(palette):
    """For a box that is ticked, so that this can be seen from afar. The tick itself must be easy to see on the green."""
    green, back = tone(palette, "good"), palette.color(QPalette.Active, QPalette.Base)
    tick = QColor("#10291b" if is_dark(palette) else "white")
    for group, fill in ((QPalette.Active, green), (QPalette.Inactive, green), (QPalette.Disabled, mix(green, back, FAINT))):
        for role in (QPalette.Base, QPalette.Window, QPalette.WindowText):
            palette.setColor(group, role, fill)
        palette.setColor(group, QPalette.Text, tick)


class VerifiedTicks(CenteredTicks):
    def initStyleOption(self, option, index):
        usual = QPalette(option.palette)
        super().initStyleOption(option, index)
        if option.checkState == Qt.Checked:
            option.palette = usual
            fill_green(option.palette)


class VerifiedAll(AllBox):
    def __init__(self, table, column):
        super().__init__(table, column)
        # While another column is shown or hidden, the header does not know yet where this one will be.
        self.settled = QTimer(self, singleShot=True, interval=0)
        self.settled.timeout.connect(self.place)
        self.header.sectionResized.connect(lambda *_: self.settled.start())

    def _color(self):
        super()._color()
        if self.checkState() != Qt.Unchecked:
            palette = QPalette(QApplication.palette())
            fill_green(palette)
            self.setPalette(palette)

    def show_state(self, ticked, possible, busy=False):
        super().show_state(ticked, possible)
        self.setEnabled(possible > 0 and not busy)
        self.setAccessibleName("No chapter is verified" if self.all_ticked else "All chapters are verified")
        self._color()
