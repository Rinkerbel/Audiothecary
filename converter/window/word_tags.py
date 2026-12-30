"""A field with words as tags. Enter adds what was typed, and every tag has a button that removes it."""

from PySide6.QtCore import QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter, QPalette, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QToolButton, QWidget

from converter.audio import chapter_words
from converter.window.look import accent, faint

GAP = 4             # pixels between two tags, and around them
TYPING = 110        # pixels that the place to type in needs. With less, it goes to the next line


class Tag(QWidget):
    removed = Signal()

    def __init__(self, word, own, parent):
        super().__init__(parent)
        self.word, self.own = word, own         # own is for one that did not come with the app
        label, button = QLabel(word, textFormat=Qt.PlainText), QToolButton(text="✕", autoRaise=True, focusPolicy=Qt.NoFocus)
        side = label.fontMetrics().height()
        button.setFixedSize(side, side)
        button.setAccessibleName(f"Remove {word}")
        button.setToolTip("Remove")
        button.clicked.connect(self.removed)
        self.button = button
        layout = QHBoxLayout(self)
        layout.setContentsMargins(7, 2, 3, 2)
        layout.setSpacing(3)
        layout.addWidget(label)
        layout.addWidget(button)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(accent() if self.own else faint(self.palette(), 0.2), 1))
        painter.setBrush(faint(self.palette(), 0.07))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)


class _Typing(QLineEdit):
    entered = Signal()
    back = Signal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.entered.emit()         # and the window stays open
        elif event.key() == Qt.Key_Backspace and not self.text():
            self.back.emit()
        else:
            super().keyPressEvent(event)


class TagBox(QFrame):
    """usual are the words that came with the app."""

    changed = Signal()

    def __init__(self, usual, name, add):
        super().__init__(frameShape=QFrame.StyledPanel, autoFillBackground=True)
        self.setBackgroundRole(QPalette.Base)
        self.setCursor(Qt.IBeamCursor)
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.usual, self.tags = {chapter_words.folded(word) for word in chapter_words.split(usual)}, []
        self.typing = _Typing(self, frame=False, placeholderText=add)
        self.typing.setAccessibleName(f"{name}: {add}")
        self.typing.entered.connect(self.take)
        self.typing.back.connect(self._take_back)
        self.typing.textEdited.connect(self._typed)
        self.setFocusProxy(self.typing)

    def text(self):
        """With what was typed and not added yet, because it is easy to forget the Enter."""
        return ", ".join([*(tag.word for tag in self.tags), *self._new()])

    def setText(self, text):
        for tag in self.tags:
            tag.hide()
            tag.deleteLater()
        self.tags = []
        self.typing.clear()
        self._add(chapter_words.split(text))
        self.changed.emit()

    def take(self):
        """What was typed becomes a tag."""
        new = self._new()
        self.typing.clear()
        self._add(new)
        self.changed.emit()

    def remove(self, tag):
        self.tags.remove(tag)
        tag.hide()
        tag.deleteLater()
        self._place_again()
        self.changed.emit()

    def _new(self):
        there = {chapter_words.folded(tag.word) for tag in self.tags}
        return list({key: word for word in chapter_words.split(self.typing.text())
                     if (key := chapter_words.folded(word)) not in there}.values())

    def _add(self, words):
        for word in words:
            tag = Tag(word, chapter_words.folded(word) not in self.usual, self)
            tag.setCursor(Qt.ArrowCursor)
            tag.removed.connect(lambda tag=tag: self.remove(tag))
            tag.show()
            self.tags.append(tag)
        self._place_again()

    def _typed(self, text):
        if text.rstrip().endswith((",", "،", "，", "、")):
            self.take()
        else:
            self.changed.emit()

    def _take_back(self):
        """The last tag can be typed again, to change it."""
        if self.tags:
            word = self.tags[-1].word
            self.remove(self.tags[-1])
            self.typing.setText(word)
            self.changed.emit()

    def _places(self, width):
        """[(a tag or the place to type in, where it goes)] and the height of all."""
        edge, found = GAP + self.frameWidth(), []
        left, top, high = edge, edge, max(self.typing.sizeHint().height(), *(tag.sizeHint().height() for tag in self.tags), 0)
        for tag in self.tags:
            wide = min(tag.sizeHint().width(), width - 2 * edge)
            if left > edge and left + wide > width - edge:
                left, top = edge, top + high + GAP
            found.append((tag, QRect(left, top, wide, high)))
            left += wide + GAP
        if left > edge and left + TYPING > width - edge:
            left, top = edge, top + high + GAP
        found.append((self.typing, QRect(left, top, max(0, width - edge - left), high)))
        return found, top + high + edge

    def _place_again(self):
        for one, place in self._places(self.width())[0]:
            one.setGeometry(place)
        self.updateGeometry()

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._places(width)[1]

    def sizeHint(self):
        return QSize(300, self._places(max(self.width(), 300))[1])

    def minimumSizeHint(self):
        return QSize(TYPING + 4 * GAP, self._places(10 ** 6)[1])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_again()

    def mousePressEvent(self, event):
        self.typing.setFocus()
