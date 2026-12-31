"""A field with words as tags. Enter adds what was typed, and a tag that was added has a button that removes it."""

from PySide6.QtCore import QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter, QPalette, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QToolButton, QWidget

from converter.audio import chapter_words
from converter.window.look import accent, faint
from converter.window.rounded import ROUND, line, shape
from converter.window.widgets import wrap

GAP = 4             # pixels between two tags, and around them
LONGEST = 120       # letters of a word in a tooltip
TYPING = 110        # pixels that the place to type in needs. With less, it goes to the next line


class Tag(QWidget):
    removed = Signal()

    def __init__(self, ways, own, parent):
        """ways are the ways to say it. The tag shows the first one, and how many others there are. own is for one that did not
        come with the app."""
        super().__init__(parent)
        self.word, self.ways, self.own, self.lit = ways[0], ways, own, False
        label = QLabel(self.word, textFormat=Qt.PlainText)
        side = label.fontMetrics().height()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(7, 2, 3 if own else 7, 2)
        layout.setSpacing(3)
        layout.addWidget(label)
        if len(ways) > 1:
            more = QLabel(f"+{len(ways) - 1}")
            more.setEnabled(False)          # only to make it gray
            layout.addWidget(more)
            # Every way on a line of its own, which Qt would break in two otherwise.
            self.setToolTip(wrap("\n".join(way[:LONGEST] for way in ways)).replace("<p>", '<p style="white-space: nowrap">'))
            label.setAccessibleName(", ".join(ways))
        if own:
            self.button = QToolButton(text="✕", autoRaise=True, focusPolicy=Qt.NoFocus)
            self.button.setFixedSize(side, side)
            self.button.setAccessibleName(f"Remove {self.word}")
            self.button.clicked.connect(self.removed)
            layout.addWidget(self.button)
        self.setMinimumHeight(side + 4)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(accent() if self.own else faint(self.palette(), 0.2), 1))
        fill = accent() if self.lit else faint(self.palette(), 0.07)
        if self.lit:
            fill.setAlphaF(0.4)
        painter.setBrush(fill)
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
    """usual are the words that came with the app. They always stay, so that a later version can have better ones."""

    changed = Signal()

    def __init__(self, usual, name, add):
        super().__init__(frameShape=QFrame.StyledPanel)
        self.setCursor(Qt.IBeamCursor)
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.usual, self.tags = usual, []
        self.typing = _Typing(self, frame=False, placeholderText=add)
        self.typing.setAccessibleName(f"{name}: {add}")
        self.typing.entered.connect(self.take)
        self.typing.back.connect(self._take_back)
        self.typing.textEdited.connect(self._typed)
        self.setFocusProxy(self.typing)

    def text(self):
        """With what was typed and not added yet, because it is easy to forget the Enter."""
        return chapter_words.joined([*(tag.ways for tag in self.tags), *self._new()])

    def setText(self, text):
        """The usual words, and what this text has besides them."""
        for tag in self.tags:
            tag.hide()
            tag.deleteLater()
        self.tags = []
        self.typing.clear()
        self._add(chapter_words.groups(self.usual), False)
        self._add(chapter_words.groups(chapter_words.added(text, self.usual)), True)
        self.changed.emit()

    def take(self):
        """What was typed becomes a tag."""
        new = self._new()
        self.typing.clear()
        self._add(new, True)
        self.changed.emit()

    def remove(self, tag):
        self.tags.remove(tag)
        tag.hide()
        tag.deleteLater()
        self._place_again()
        self.changed.emit()

    def light(self, tag):
        """Only this tag stands out, or none."""
        for one in self.tags:
            if one.lit != (one is tag):
                one.lit = one is tag
                one.update()

    def _new(self):
        there = chapter_words.joined(tag.ways for tag in self.tags)
        return chapter_words.groups(chapter_words.added(self.typing.text(), there))

    def _add(self, found, own):
        for ways in found:
            tag = Tag(ways, own, self)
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
        if self.tags and self.tags[-1].own:
            word = "/".join(self.tags[-1].ways)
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

    def paintEvent(self, event):
        """Not with autoFillBackground, which also fills the corners outside the rounded line."""
        shape(QPainter(self), self.rect(), ROUND, line(self.palette()), self.palette().brush(QPalette.Base))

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
