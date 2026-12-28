"""The arrows for undo and redo, each with a list of the last steps, as in a word processor."""

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QKeySequence, QPainter, QPalette, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QLabel, QListWidget, QMenu, QSizePolicy, QStyledItemDelegate,
    QToolButton, QVBoxLayout, QWidget, QWidgetAction,
)

from converter.window.drawing import SIDE, draw
from converter.window.look import paint_icon
from converter.window.theme import follow
from converter.window.widgets import wrap

STAYS, FADES = 4000, 600        # milliseconds
WIDEST = 520


def _icon(name, color, weak):
    def paint_in(color):
        return lambda painter: paint_icon(painter, name, QRectF(0, 0, SIDE, SIDE), color)
    return draw(color, paint_in(color), paint_in(weak))


def capital(text):
    return text[:1].upper() + text[1:]


class Fading(QLabel):
    """Says something for a few seconds. It never asks for room, so nothing moves."""

    def __init__(self, align):
        super().__init__()
        self.setAlignment(align | Qt.AlignVCenter)
        self.setForegroundRole(QPalette.PlaceholderText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.strength = 1.0
        self.fade = QVariantAnimation(self, startValue=1.0, endValue=0.0, duration=FADES)
        self.fade.valueChanged.connect(self._weaken)
        self.fade.finished.connect(self.clear)
        self.wait = QTimer(self, singleShot=True, interval=STAYS)
        self.wait.timeout.connect(self.fade.start)

    def minimumSizeHint(self):
        return QSize(0, super().minimumSizeHint().height())

    def tell(self, text):
        self.fade.stop()
        self.strength = 1.0
        self.setText(text)
        self.wait.start()

    def _weaken(self, strength):
        self.strength = strength
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setOpacity(self.strength)
        room = self.rect().adjusted(8, 0, -8, 0)
        text = self.fontMetrics().elidedText(self.text(), Qt.ElideRight, room.width())
        self.style().drawItemText(painter, room, int(self.alignment()), self.palette(), True, text,
                                  self.foregroundRole())


class _OnlyText(QStyledItemDelegate):
    """What is behind the marked steps is one block, which the list draws."""

    def paint(self, painter, option, index):
        list_ = self.parent()
        painter.setPen(list_.palette().color(
            QPalette.HighlightedText if list_.steps_to(index.row()) <= list_.count_marked else QPalette.Text))
        room = option.rect.adjusted(10, 0, -10, 0)
        painter.drawText(room, Qt.AlignVCenter | Qt.TextSingleLine,
                         list_.fontMetrics().elidedText(index.data(), Qt.ElideRight, room.width()))


class Steps(QListWidget):
    """The last steps. Those from the newest to the pointer are marked, because all of them would be undone.

    The newest is at the top, or with up at the bottom. So it is always the one beside the arrow.
    """

    picked = Signal(int)        # how many

    def __init__(self, texts, up=False):
        super().__init__()
        self.up = up
        self.setFrameShape(QFrame.NoFrame)
        self.setSelectionMode(QAbstractItemView.MultiSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setItemDelegate(_OnlyText(self))
        self.setMouseTracking(True)
        self.viewport().setAutoFillBackground(False)
        self.addItems([capital(text) for text in (reversed(texts) if up else texts)])
        self.count_marked = 0
        height = self.fontMetrics().height() + 10
        for row in range(self.count()):
            self.item(row).setSizeHint(QSize(0, height))
        widest = max((self.fontMetrics().horizontalAdvance(self.item(row).text()) for row in range(self.count())), default=0)
        self.setFixedSize(min(WIDEST, max(220, widest + 28)), height * self.count())

    def steps_to(self, row):
        """How many steps there are from the newest to this one, with both."""
        return self.count() - row if self.up else row + 1

    def mark(self, count):
        self.count_marked = count = min(max(1, count), self.count())
        for row in range(self.count()):
            self.item(row).setSelected(self.steps_to(row) <= count)
        self.viewport().update()

    def paintEvent(self, event):
        if self.count():
            newest, last = (self.count() - 1, self.count() - self.count_marked) if self.up else (0, self.count_marked - 1)
            block = self.visualItemRect(self.item(newest)).united(self.visualItemRect(self.item(last)))
            painter = QPainter(self.viewport())
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(self.palette().color(QPalette.Active, QPalette.Highlight))
            painter.drawRoundedRect(block, 4, 4)
            painter.end()
        super().paintEvent(event)

    def mouseMoveEvent(self, event):
        if (row := self.indexAt(event.position().toPoint()).row()) >= 0:
            self.mark(self.steps_to(row))

    def mousePressEvent(self, event):
        self.mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event):
        pass

    def mouseReleaseEvent(self, event):
        if self.indexAt(event.position().toPoint()).isValid():
            self.mouseMoveEvent(event)
            self.picked.emit(self.count_marked)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Up, Qt.Key_Down):
            self.mark(self.count_marked + (1 if (key == Qt.Key_Down) != self.up else -1))
        elif key in (Qt.Key_Home, Qt.Key_End):
            self.mark(1 if (key == Qt.Key_Home) != self.up else self.count())
        elif key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.picked.emit(self.count_marked)
        else:
            event.ignore()      # Escape closes the menu


class UndoButtons(QWidget):
    """steps(redo) gives the last steps as text, the newest first. asked says which way and how many of them.

    What just happened is said beside the arrows: after them, or before them with at_end. With up, the lists open above
    the arrows, for the bottom of a window.
    """

    asked = Signal(bool, int)

    def __init__(self, steps, at_end=False, up=False):
        super().__init__()
        self.up = up
        self.steps, self.locked, self.menu = steps, False, None
        self.said = Fading(Qt.AlignRight if at_end else Qt.AlignLeft)
        self.arrows, self.openers = {}, {}
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(0)
        for redo, name in ((False, "Undo"), (True, "Redo")):
            arrow, opener = QToolButton(autoRaise=True), QToolButton(autoRaise=True)
            self.arrows[redo], self.openers[redo] = arrow, opener
            arrow.setIconSize(QSize(20, 20))
            opener.setIconSize(QSize(10, 20))
            opener.setFixedWidth(14)
            arrow.setAccessibleName(name)
            opener.setAccessibleName(f"{name} several steps")
            arrow.clicked.connect(lambda _=False, redo=redo: self.asked.emit(redo, 1))
            opener.clicked.connect(lambda _=False, redo=redo: self.open(redo))
            for button in (arrow, opener):
                button.setFocusPolicy(Qt.TabFocus)      # a click leaves the cursor where it is
                line.addWidget(button)
        if at_end:
            line.insertWidget(0, self.said, 1)
        else:
            line.addWidget(self.said, 1)
        follow(self, self._paint)
        self.refresh()

    def _paint(self):
        color = self.palette().color(QPalette.PlaceholderText)
        weak = self.palette().color(QPalette.PlaceholderText)
        weak.setAlphaF(color.alphaF() * 0.35)
        for redo, name in ((False, "undo"), (True, "redo")):
            self.arrows[redo].setIcon(_icon(name, color, weak))
            self.openers[redo].setIcon(_icon("open", color, weak))

    def refresh(self, locked=None):
        """The steps are different, or nothing can be undone for now."""
        self.locked = self.locked if locked is None else locked
        for redo, keys in ((False, "Ctrl+Z"), (True, "Ctrl+Y")):
            steps, arrow = self.steps(redo), self.arrows[redo]
            for button in (arrow, self.openers[redo]):
                button.setEnabled(bool(steps) and not self.locked)
            arrow.setToolTip(wrap(f"{arrow.accessibleName()} {steps[0]} ({keys})" if steps else ""))

    def tell(self, text):
        self.said.tell(text)

    def told(self, redo, steps):
        """Say what was just undone, with the names of the steps."""
        if steps:
            what = steps[0] if len(steps) == 1 else f"{len(steps)} actions"
            self.tell(f"{'Redone' if redo else 'Undone'}: {what}")
        else:
            self.tell(f"Nothing to {'redo' if redo else 'undo'}")

    def open(self, redo):
        """The list with the steps. It is a menu, so that it looks and closes like one."""
        if not (texts := self.steps(redo)):
            return
        self.menu = menu = QMenu(self)
        inside, self.list = QWidget(), Steps(texts, self.up)
        layout = QVBoxLayout(inside)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.list)
        action = QWidgetAction(menu)
        action.setDefaultWidget(inside)
        menu.addAction(action)

        def pick(count):
            menu.close()
            self.asked.emit(redo, count)
        self.list.picked.connect(pick)
        self.list.mark(1)
        menu.aboutToHide.connect(menu.deleteLater)
        beside = self.arrows[redo].rect()
        place = self.arrows[redo].mapToGlobal(beside.topLeft() if self.up else beside.bottomLeft())
        if self.up:
            menu.ensurePolished()
            place.setY(place.y() - menu.sizeHint().height())
        menu.popup(place)
        self.list.setFocus()


class ChapterSteps(UndoButtons):
    """The same for a ChapterEditor that is in a window without other steps."""

    def __init__(self, editor):
        self.editor, self.done = editor, {False: [], True: []}      # what can be undone and redone, the newest last
        super().__init__(lambda redo: self.done[redo][:-16:-1], up=True)
        self.asked.connect(self.go)
        editor.stepped.connect(self._stepped)

    def _stepped(self, what):
        self.done[False].append(what)
        self.done[True].clear()
        self.refresh()

    def go(self, redo=False, count=1):
        self.editor.finish()        # what is still being typed is a step too
        if self.editor.work.busy:
            self.tell("Wait until the chapters are ready")
            return
        said = []
        while len(said) < count and self.done[redo]:
            said.append(self.done[redo].pop())
            self.done[not redo].append(said[-1])
            self.editor.go_on() if redo else self.editor.go_back()
        self.refresh()
        self.told(redo, said)


def step_keys(window, go):
    """The keys for undo and redo in a window. go(redo) does it."""
    for keys, redo in (("Ctrl+Z", False), ("Ctrl+Y", True), ("Ctrl+Shift+Z", True)):
        QShortcut(QKeySequence(keys), window, activated=lambda redo=redo: go(redo))
