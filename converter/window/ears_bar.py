"""The bar below the close-up for finding chapters with your own ears: a chapter or not, from one pause to the next."""

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from converter.window.look import accent
from converter.window.widgets import wrap


class NameField(QLineEdit):
    """Without a text, the space bar still plays."""

    played, left = Signal(), Signal()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Space and not self.text():
            self.played.emit()
        elif event.key() == Qt.Key_Escape:          # it would close the whole window
            self.left.emit()
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.returnPressed.emit()               # and this one too
        else:
            super().keyPressEvent(event)


class EarsBar(QWidget):
    named = Signal(str)         # a chapter starts here. Without a name, it gets the usual one
    skipped = Signal()
    again = Signal()
    before = Signal()
    played = Signal()
    stopped = Signal()
    shortest_changed = Signal(float)

    def __init__(self):
        super().__init__()
        self.place, self.usual, self.known = None, "", None
        self.text = QLabel(textFormat=Qt.PlainText)
        self.shortest = QDoubleSpinBox(decimals=1, singleStep=0.1, suffix=" s", keyboardTracking=False)
        self.shortest.setToolTip(wrap("With a lower number, it also stops at shorter pauses. That takes longer, but misses fewer "
                                      "chapters."))
        self.shortest.setAccessibleName("The shortest pause to listen after")
        self.shortest.valueChanged.connect(self.shortest_changed)
        self.name = NameField(placeholderText="Write the title here, or leave it empty to skip")
        self.name.setAccessibleName("Title of the chapter")
        self.name.returnPressed.connect(self._enter)
        self.name.textChanged.connect(self._show_buttons)
        self.name.played.connect(self.played)
        self.name.left.connect(self.stopped)
        self.chapter_button = self._button("", lambda: self.named.emit(self.name.text()), "A chapter starts here")
        self.skip_button = self._button("Skip", self.skipped.emit, "No chapter starts here")
        self.again_button = self._button("Play again", self.again.emit)
        self.back_button = self._button("Back", self.before.emit, "To the pause before this one")
        self.stop_button = self._button("Stop", self.stopped.emit, "Your chapters stay, and next time it goes on from here")
        top, bottom = QHBoxLayout(), QHBoxLayout()
        top.addWidget(self.text, 1)
        top.addWidget(QLabel("Pauses from", buddy=self.shortest))
        top.addWidget(self.shortest)
        bottom.setSpacing(6)
        bottom.addWidget(self.name, 1)
        for button in (self.chapter_button, self.skip_button, self.again_button, self.back_button, self.stop_button):
            bottom.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 8, 6)
        layout.setSpacing(5)
        layout.addLayout(top)
        layout.addLayout(bottom)
        self.hide()

    @staticmethod
    def _button(text, action, tip=""):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.setFocusPolicy(Qt.TabFocus)      # after a click, somebody can type the next name right away
        button.setToolTip(wrap(tip))
        button.clicked.connect(lambda: action())
        return button

    def _enter(self):
        if self.name.text().strip():
            self.named.emit(self.name.text())
        else:
            self.skipped.emit()

    def show_place(self, place, text, usual, name, first, ready):
        """usual is the name that it gets by itself, and name the one that it has if a chapter starts here already."""
        self.text.setText(text)
        self.usual, self.known = usual, name
        if place != self.place:         # what is typed stays as long as it is about the same place
            self.place = place
            self.name.setText(name or "")
            self.name.selectAll()
            self.name.setFocus()
        self.skip_button.setText("Skip" if name is None else "No chapter")
        self.back_button.setEnabled(ready and not first)
        for part in (self.chapter_button, self.skip_button, self.again_button, self.name, self.shortest):
            part.setEnabled(ready)
        self._show_buttons()
        self.show()

    def _show_buttons(self):
        typed = self.name.text().strip()
        self.chapter_button.setText("Keep" if self.known is not None else "Add" if typed else f"Add “{self.usual}”")

    def show_shortest(self, shortest, least, longest):
        self.shortest.blockSignals(True)
        self.shortest.setRange(least, max(least, longest))
        self.shortest.setValue(shortest)
        self.shortest.blockSignals(False)

    def end(self):
        self.place = None
        self.hide()

    def paintEvent(self, event):
        painter, color = QPainter(self), accent()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        room = QRectF(self.rect())
        color.setAlphaF(0.13)
        painter.setBrush(color)
        painter.drawRoundedRect(room, 5, 5)
        color.setAlphaF(1)
        painter.setBrush(color)
        painter.drawRoundedRect(QRectF(0, 0, 4, room.height()), 2, 2)
