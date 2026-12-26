"""The bar below the close-up for chapters that somebody should look at: those with a warning sign, and those that are different
from before."""

from typing import NamedTuple

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from converter.window.look import tone
from converter.window.widgets import wrap


class Choices(NamedTuple):
    """What there is to choose for one chapter."""
    right: str = ""             # what the button for it says as it is now. Empty if the text is not about one chapter
    back: str = ""              # and that for how it was before, if that was something else
    name: str = ""              # the same for its old name
    start: bool = False         # whether it had another start


class ReviewBar(QWidget):
    right = Signal()            # this chapter is right as it is now
    put_back = Signal()         # it goes back to where it started, or one that is new goes away, or one that is gone comes back
    old_name = Signal()
    other_start = Signal()      # to its old start, or from there to the new one
    next_one = Signal()
    all_right = Signal()
    all_back = Signal()

    def __init__(self):
        super().__init__()
        self.said = None
        self.text = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.right_button = self._button("It is right", self.right, "Nothing about it changes, and it is done")
        self.back_button = self._button("Put it back", self.put_back, "As it was before")
        self.name_button = self._button("Use the old name", self.old_name, "What it was called before")
        self.other_button = self._button("Go to the old start", self.other_start)
        self.next_button = self._button("Next", self.next_one)
        self.all_right_button = self._button("All are right", self.all_right, "For every chapter that is left")
        self.all_back_button = self._button("Put all back", self.all_back, "Every chapter that is left goes back to how it was before")
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        for button in (self.right_button, self.back_button, self.name_button, self.other_button):
            buttons.addWidget(button)
        buttons.addStretch()
        for button in (self.next_button, self.all_right_button, self.all_back_button):
            buttons.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 8, 6)
        layout.setSpacing(5)
        layout.addWidget(self.text)
        layout.addLayout(buttons)
        self.hide()

    @staticmethod
    def _button(text, signal, tip=""):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.setFocusPolicy(Qt.TabFocus)      # after a click, the keys still belong to the player
        button.setToolTip(wrap(tip))
        button.clicked.connect(lambda: signal.emit())
        return button

    def show_chapter(self, text, choices, at_old=False, others=0, all_back=False, ready=False):
        """others is how many more there are to look at, and all_back whether any of them was different before."""
        said = text, choices, at_old, others, all_back, ready
        if said == self.said:
            return
        self.said = said
        self.text.setText(text)
        for button, label in ((self.right_button, choices.right), (self.back_button, choices.back), (self.name_button, choices.name)):
            button.setText(label or button.text())
            button.setVisible(bool(label))
        self.other_button.setVisible(choices.start)
        self.other_button.setText("Go to the new start" if at_old else "Go to the old start")
        self.next_button.setText(f"Next ({others})")
        self.next_button.setVisible(others > 0)
        self.all_back_button.setVisible(all_back)
        for button in self.findChildren(QPushButton):
            button.setEnabled(ready)
        self.setVisible(bool(text))

    def paintEvent(self, event):
        painter, color = QPainter(self), tone(self.palette(), "odd")
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        room = QRectF(self.rect())
        color.setAlphaF(0.13)
        painter.setBrush(color)
        painter.drawRoundedRect(room, 5, 5)
        color.setAlphaF(1)
        painter.setBrush(color)
        painter.drawRoundedRect(QRectF(0, 0, 4, room.height()), 2, 2)
