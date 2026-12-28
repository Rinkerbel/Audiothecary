"""Small controls that more than one window uses."""

import html
import math
import re
from decimal import Decimal

from PySide6.QtCore import QDate, QEvent, QObject, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPalette, QPen,
    QPixmap, QTextCharFormat, QValidator,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractSpinBox, QApplication, QCalendarWidget, QCheckBox, QDialogButtonBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QMenu,
    QLayout, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QSplitterHandle, QStyle, QStyledItemDelegate, QStyleOptionButton, QStyleOptionHeader, QStyleOptionHeaderV2,
    QStyleOptionViewItem, QStylePainter,
    QToolButton, QToolTip, QTreeView, QVBoxLayout, QWidget, QWidgetAction,
)

from converter.books.sizes import size_text
from converter.window.drawing import draw
from converter.window.theme import follow

NUMBER = re.compile(r"\d*\.?\d*")


def wrap(text, most=2000, lines=40):
    """A text for a tooltip, as a box that fits on the screen. HTML in the text is not formatted."""
    text = text.strip()
    short = "\n".join(text.split("\n")[:lines])[:most]
    if not short:
        return ""
    short = html.escape(short + (" …" if short != text else ""))
    return "<p>" + short.replace("\n\n", "</p><p>").replace("\n", "<br>") + "</p>"


# The app connects these to its settings.
def load(name, usual):
    return usual


def save(name, value):
    pass


PICTURES = ((b"\xff\xd8", "JPEG"), (b"\x89PNG", "PNG"), (b"GIF8", "GIF"), (b"BM", "BMP"),
            (b"II*\0", "TIFF"), (b"MM\0*", "TIFF"))


def settle(window):
    """Asks all parts again how large they want to be. As long as a window is hidden, a change in one of them does not reach
    the layouts around it, so the window would open in a wrong size and get the right one a moment later."""
    for part in reversed((window, *window.findChildren(QWidget))):      # what is inside comes first
        part.ensurePolished()
        part.updateGeometry()
    for layout in reversed(window.findChildren(QLayout)):
        layout.invalidate()
    window.layout().activate()


def keep_on_screen(window, middle):
    """After it got another size: around the same middle, but not beyond the edges of its screen."""
    room, frame = window.screen().availableGeometry(), window.frameGeometry()
    frame.moveCenter(middle)
    frame.moveLeft(max(room.left(), min(frame.left(), room.right() - frame.width() + 1)))
    frame.moveTop(max(room.top(), min(frame.top(), room.bottom() - frame.height() + 1)))
    window.move(frame.topLeft())


def picture_info(data):
    """Such as "2400 × 2400, JPEG, 512 kB". Empty if this is no picture.

    Not with a QImageReader on a QBuffer: Qt then calls Python while it holds its lock for pictures, and the
    whole app freezes if another thread reads a picture at that moment.
    """
    data = data or b""
    image = QImage.fromData(data)
    if image.isNull():
        return ""
    kind = "WEBP" if data[:4] == b"RIFF" else next((name for start, name in PICTURES if data.startswith(start)), "")
    return ", ".join(filter(None, [f"{image.width()} × {image.height()}", kind, size_text(len(data))]))


def is_number(text):
    """Also true for an empty text."""
    return bool(NUMBER.fullmatch(text))


def blurred(picture, size):
    """This picture so blurred that only its colours are left, a little darker, and cut off to fill this size."""
    most = max(size.width(), size.height(), 1)
    wide, high = (max(2, round(24 * side / most)) for side in (size.width(), size.height()))
    # As few pixels as that are enough for the colours, and quick to blur without another library.
    image = picture.toImage().convertToFormat(QImage.Format_RGB32)
    image = image.scaled(QSize(wide, high) * 8, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    image = image.copy((image.width() - wide * 8) // 2, (image.height() - high * 8) // 2, wide * 8, high * 8)
    image = image.scaled(wide, high, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    rows = [[QColor(image.pixel(x, y)).getRgb()[:3] for x in range(wide)] for y in range(high)]
    for _ in range(2):      # along the rows, and after turning it along the columns
        rows = [list(line) for line in zip(*map(_blur_line, rows))]
    small = QImage(wide, high, QImage.Format_RGB32)
    for y, line in enumerate(rows):
        for x, color in enumerate(line):
            small.setPixelColor(x, y, QColor(*(round(part * 0.7) for part in color)))
    while small.width() * 2 < size.width():     # in steps, because in one go the few pixels would be seen as stripes
        small = small.scaled(small.size() * 2, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return small.scaled(size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def _blur_line(line):
    found = []
    for place in range(len(line)):
        weights = [math.exp(-((place - other) / 3) ** 2 / 2) for other in range(len(line))]
        total = sum(weights)
        found.append(tuple(sum(weight * color[part] for weight, color in zip(weights, line)) / total for part in range(3)))
    return found


class Picture(QWidget):
    """Shows a cover as large as it fits, or the outline of a book if there is none."""

    ROUND = 6       # the corners, only here and not in the picture itself

    def __init__(self, parent=None):
        super().__init__(parent)
        self.picture, self.text, self.scaled = QPixmap(), "", None

    def show_picture(self, data, text=""):
        """data is a file or a QImage. If it is neither, the outline of a book is shown, with text below.

        With None as the text, the frame is empty, because the picture still has to be read.
        """
        self.picture, self.text, self.scaled = QPixmap(), text, None
        if isinstance(data, QImage):
            self.picture = QPixmap.fromImage(data)
        elif data:
            self.picture.loadFromData(data)
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.scaled = None

    def paintEvent(self, event):
        painter = QPainter(self)
        if self.picture.isNull():
            self._outline(painter)
            return
        ratio = self.devicePixelRatioF()
        if self.scaled is None:
            small = self.picture.scaled(self.size() * ratio, Qt.KeepAspectRatio,
                                        Qt.SmoothTransformation)
            self.scaled = QPixmap(small.size())
            self.scaled.fill(Qt.transparent)
            path = QPainterPath()
            path.addRoundedRect(QRectF(small.rect()), self.ROUND * ratio, self.ROUND * ratio)
            rounded = QPainter(self.scaled)
            rounded.setRenderHint(QPainter.Antialiasing)
            rounded.fillPath(path, QBrush(small))
            rounded.end()
            self.scaled.setDevicePixelRatio(ratio)
        size = self.scaled.deviceIndependentSize()
        painter.drawPixmap(QPointF((self.width() - size.width()) / 2,
                                   (self.height() - size.height()) / 2), self.scaled)

    def _outline(self, painter):
        painter.setRenderHint(QPainter.Antialiasing)
        color = self.palette().color(QPalette.PlaceholderText)
        painter.setPen(QPen(color, 1.5))
        side = min(self.width(), self.height()) - 3
        frame = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        painter.drawRoundedRect(frame, self.ROUND, self.ROUND)
        if self.text is None:
            return
        name = self.text if side > 80 else ""       # there is no room for it in a small one
        # A closed book, seen from the front.
        book = QRectF(0, 0, side * 0.26, side * 0.34)
        gap, below = side * 0.05, QRectF()
        if name:
            below = QRectF(painter.boundingRect(QRectF(0, 0, side - 12, side * 0.4),
                                                Qt.AlignHCenter | Qt.TextWordWrap, name))
        # The outline and its text are in the middle together.
        height = book.height() + (gap + below.height() if name else 0)
        book.moveTo(frame.center().x() - book.width() / 2, frame.center().y() - height / 2)
        painter.drawRoundedRect(book, 3, 3)
        spine = book.left() + book.width() * 0.18
        painter.drawLine(QPointF(spine, book.top()), QPointF(spine, book.bottom()))
        for line in (0.28, 0.42):
            y = book.top() + book.height() * line
            painter.drawLine(QPointF(spine + book.width() * 0.16, y),
                             QPointF(book.right() - book.width() * 0.16, y))
        if name:
            painter.drawText(QRectF(frame.left() + 6, book.bottom() + gap, side - 12,
                                    below.height() + 4),
                             Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, name)


def text_height(name, metrics):
    """How high the field for a long text is, which the user can change in the tag editor."""
    return min(2000, max(40, load(_height_key(name), metrics.lineSpacing() * 4 + 16)))


def _height_key(name):
    return "Window/height_of_" + re.sub(r"\W+", "_", name.lower())


class Handle(QWidget):
    """The line under something that can be dragged to make it higher."""

    moved = Signal(int)
    released = Signal()

    def __init__(self):
        super().__init__()
        self.setFixedHeight(8)
        self.setCursor(Qt.SizeVerCursor)
        self.start = 0

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(QPen(self.palette().color(QPalette.PlaceholderText), 1.5))
        middle = self.width() / 2
        for y in (3, 6):
            painter.drawLine(QPointF(middle - 12, y), QPointF(middle + 12, y))

    def mousePressEvent(self, event):
        self.start = event.globalPosition().y()

    def mouseMoveEvent(self, event):
        now = event.globalPosition().y()
        self.moved.emit(round(now - self.start))
        self.start = now

    def mouseReleaseEvent(self, event):
        self.released.emit()


class LogView(QPlainTextEdit):
    """Stays at the end, also when its size changes, unless the user has scrolled away from it."""

    def __init__(self, **options):
        super().__init__(**options)
        self.at_end, bar = True, self.verticalScrollBar()
        bar.valueChanged.connect(lambda value: setattr(self, "at_end", value >= bar.maximum()))
        bar.rangeChanged.connect(lambda _, last: self.at_end and bar.setValue(last))


class LongText(QWidget):
    """A field for long text, which can be dragged higher. The height is remembered by name."""

    def __init__(self, text, name):
        super().__init__()
        self.edit, self.handle = QPlainTextEdit(text), Handle()
        self.edit.setTabChangesFocus(True)
        self.edit.setFixedHeight(text_height(name, self.edit.fontMetrics()))
        self.handle.moved.connect(self._grow)
        self.handle.released.connect(lambda: save(_height_key(name), self.edit.height()))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.edit)
        layout.addWidget(self.handle)

    def _grow(self, by):
        self.edit.setFixedHeight(min(2000, max(40, self.edit.height() + by)))


class NumberBox(QAbstractSpinBox):
    """A field for a number such as 3 or 1.5, which can be empty.

    Another text that is there already, such as "1-3", stays until somebody changes it. The text is in
    lineEdit(). Whether it was changed is not, because Qt forgets that when Enter is pressed: compare it
    with start.
    """

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.before = self.start = text
        self.lineEdit().setText(text)
        self.lineEdit().textChanged.connect(self._remember)

    def _remember(self, text):
        self.before = text

    def validate(self, text, position):
        # Another text can be made shorter, or nobody could get rid of it.
        good = is_number(text) or text == self.before or len(text) < len(self.before)
        return QValidator.Acceptable if good else QValidator.Invalid, text, position

    def _number(self):
        text = self.lineEdit().text()
        return Decimal(text if text.strip(".") else "0") if is_number(text) else None

    def stepEnabled(self):
        number = self._number()
        if number is None:
            return QAbstractSpinBox.StepNone
        down = QAbstractSpinBox.StepDownEnabled if number > 0 else QAbstractSpinBox.StepNone
        return QAbstractSpinBox.StepUpEnabled | down

    def stepBy(self, steps):
        number = self._number()
        if number is not None:
            self.lineEdit().setText(str(max(Decimal(0), number + steps)))

    def wheelEvent(self, event):
        event.ignore()      # scrolling the window must not change a number


class Ticks(QStyledItemDelegate):
    """Checkboxes that can be seen on a dark background too."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        text, back = (option.palette.color(role) for role in (QPalette.Text, QPalette.Base))
        if index.flags() & Qt.ItemIsUserCheckable and text.lightness() > back.lightness():
            option.palette.setColor(QPalette.Base, back.lighter(170))
            option.palette.setColor(QPalette.Window, QColor("#c0c0c0"))    # makes the frame


class AllBox(QCheckBox):
    """The checkbox in the header of a column with ticks. It lies on the header, so it never sorts."""

    def __init__(self, table, column=0):
        header = table.header() if isinstance(table, QTreeView) else table.horizontalHeader()
        super().__init__(header)
        self.header, self.column = header, column
        self.setFocusPolicy(Qt.StrongFocus)
        self.header.sectionResized.connect(self.place)
        self.header.geometriesChanged.connect(self.place)
        follow(self, self._color)
        self.show_state(0, 0)

    def _color(self):
        usual, palette = QApplication.palette(), QPalette()
        text, back = usual.color(QPalette.Text), usual.color(QPalette.Base)
        if text.lightness() > back.lightness():         # as in Ticks
            palette.setColor(QPalette.Base, back.lighter(170))
            palette.setColor(QPalette.Window, QColor("#c0c0c0"))
        self.setPalette(palette)

    def place(self):
        size = self.sizeHint()
        self.move(self.header.sectionViewportPosition(self.column)
                  + (self.header.sectionSize(self.column) - size.width()) // 2,
                  (self.header.height() - size.height()) // 2)
        self.resize(size)

    def show_state(self, ticked, possible):
        """How many rows are ticked, and how many can be."""
        self.setEnabled(possible > 0)
        self.setTristate(0 < ticked < possible)
        self.setCheckState(Qt.Unchecked if not ticked else
                           Qt.Checked if ticked >= possible else Qt.PartiallyChecked)
        self.all_ticked = 0 < possible <= ticked
        self.setAccessibleName("Deselect all" if self.all_ticked else "Select all")


class TicksAll(AllBox):
    """The same for a table with only that column of ticks: it does all of the work itself. ticked is sent once after a click."""
    ticked = Signal()

    def __init__(self, table, column=0):
        super().__init__(table, column)
        self.table = table
        self.clicked.connect(self._tick)

    def _items(self):
        """The ticks that can be changed."""
        items = (self.table.item(row, self.column) for row in range(self.table.rowCount()))
        return [item for item in items if item and item.flags() & Qt.ItemIsUserCheckable]

    def look(self):
        """Shows how many there are now."""
        items = self._items()
        self.show_state(sum(item.checkState() == Qt.Checked for item in items), len(items))

    def _tick(self):
        on = Qt.Unchecked if self.all_ticked else Qt.Checked
        self.table.blockSignals(True)
        for item in self._items():
            item.setCheckState(on)
        self.table.blockSignals(False)
        self.table.viewport().update()
        self.look()
        self.ticked.emit()


class CenteredTicks(Ticks):
    """The same in the middle of the column. A click has to be on the box itself, as in other lists."""

    def _middle(self, option, index):
        """The option with only the room of the box."""
        own = QStyleOptionViewItem(option)
        self.initStyleOption(own, index)
        style = self.parent().style()
        wide = style.subElementRect(QStyle.SE_ItemViewItemCheckIndicator, own, self.parent()).width()
        margin = style.pixelMetric(QStyle.PM_FocusFrameHMargin, None, self.parent()) + 1
        narrow = QStyleOptionViewItem(option)
        narrow.rect = option.rect.adjusted((option.rect.width() - wide) // 2 - margin, 0, 0, 0)
        return narrow

    def paint(self, painter, option, index):
        back = QStyleOptionViewItem(option)
        self.initStyleOption(back, index)
        back.features &= ~QStyleOptionViewItem.HasCheckIndicator
        style = self.parent().style()
        style.drawControl(QStyle.CE_ItemViewItem, back, painter, self.parent())
        super().paint(painter, self._middle(option, index), index)

    def editorEvent(self, event, model, option, index):
        return super().editorEvent(event, model, self._middle(option, index), index)


def _calendar_icon(color):
    def paint(painter):
        painter.setRenderHint(QPainter.Antialiasing, False)
        painter.drawRect(4, 7, 24, 21)
        painter.fillRect(4, 7, 24, 6, color)
        painter.fillRect(9, 3, 3, 5, color)
        painter.fillRect(20, 3, 3, 5, color)
        for x in (9, 15, 21):
            for y in (17, 22):
                painter.fillRect(x, y, 3, 3, color)
    return draw(color, paint)


def puzzle_icon(color, dot=None):
    """A piece of a jigsaw puzzle, with a dot in the corner if that has a colour."""
    def paint(painter):
        piece = QPainterPath()
        piece.addRect(4, 11, 17, 17)
        for x, y in ((12.5, 9.5), (22.5, 19.5)):
            knob = QPainterPath()
            knob.addEllipse(QPointF(x, y), 4, 4)
            piece = piece.united(knob)
        hole = QPainterPath()
        hole.addEllipse(QPointF(5, 19.5), 3.5, 3.5)
        hole.addEllipse(QPointF(12.5, 27), 3.5, 3.5)
        painter.setPen(Qt.NoPen)
        painter.fillPath(piece.subtracted(hole), color)
        if dot:
            painter.setBrush(dot)
            painter.drawEllipse(QPointF(26, 6), 4.5, 4.5)
    return draw(color, paint)


def warning_icon(color):
    """An exclamation mark in a triangle."""
    def paint(painter):
        painter.setPen(QPen(color, 2.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPolygon([QPointF(16, 4), QPointF(29, 27), QPointF(3, 27)])
        painter.setPen(QPen(color, 3, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(16, 12, 16, 18)
        painter.drawPoint(16, 23)
    return draw(color, paint)


def paint_sheets(painter, color):
    """Two sheets behind each other, on 32 x 32: a book of several files."""
    painter.setPen(QPen(color, 2.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(Qt.NoBrush)
    painter.drawRoundedRect(QRectF(4, 10, 17, 19), 2, 2)
    painter.drawPolyline([QPointF(11, 4), QPointF(27, 4), QPointF(27, 23)])


def sheets_icon(color):
    return draw(color, lambda painter: paint_sheets(painter, color))


def _arrow_icon(color, left):
    def paint(painter):
        painter.setPen(QPen(color, 4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        tip, back = (12, 20) if left else (20, 12)
        painter.drawPolyline([QPointF(back, 8), QPointF(tip, 16), QPointF(back, 24)])
    return draw(color, paint)


PADDING = 10        # pixels on both sides of a cell and of its heading


def line_color(palette):
    """For the thin lines between columns: a hint of the text colour."""
    color = palette.color(QPalette.Text)
    color.setAlpha(34)
    return color


class _Quiet(QObject):
    """Draws a button like every other one, also while Enter would press it."""

    def eventFilter(self, button, event):
        if event.type() != QEvent.Paint or not button.isDefault():
            return False
        option = QStyleOptionButton()
        button.initStyleOption(option)
        option.features &= ~QStyleOptionButton.DefaultButton
        QStylePainter(button).drawControl(QStyle.CE_PushButton, option)
        return True


def quiet(place):
    """No button in place is highlighted only because Enter presses it. The keyboard focus still shows."""
    for button in place.findChildren(QPushButton):
        button.installEventFilter(_Quiet(button))


class OkCancel(QDialogButtonBox):
    """The buttons at the end of a window. restore is what a third one does, for the defaults."""

    def __init__(self, dialog, restore=None):
        kinds = QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        super().__init__(kinds | QDialogButtonBox.RestoreDefaults if restore else kinds)
        self.cancel = self.button(QDialogButtonBox.Cancel)
        self.accepted.connect(dialog.accept)
        self.rejected.connect(dialog.reject)
        if restore:
            self.restore = self.button(QDialogButtonBox.RestoreDefaults)
            self.restore.clicked.connect(lambda: restore())
        quiet(self)


class OneLine(QLabel):
    """A text that is shortened to the room that it has. text() is always the whole one, and so is the tooltip then."""

    def __init__(self, side=Qt.ElideRight):
        super().__init__(textFormat=Qt.PlainText)
        self.whole, self.side, self.tip = "", side, ""       # tip can be another tooltip
        self.setMinimumWidth(80)

    def text(self):
        return self.whole

    def setText(self, text):
        self.whole = text
        self._fit()
        self.updateGeometry()

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.whole) + 4, super().sizeHint().height())

    def _fit(self):
        line = self.fontMetrics().elidedText(self.whole, self.side, self.width())
        super().setText(line)
        self.setToolTip(wrap(self.tip or (self.whole if line != self.whole else "")))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()


class Notice(QFrame):
    """A line above the list with one or more buttons, which stays until it is used or closed."""

    clicked = Signal()

    def __init__(self, action, *others):
        super().__init__()
        self.setFrameShape(QFrame.StyledPanel)
        self.text, self.action, self.close_button = OneLine(Qt.ElideMiddle), QPushButton(action), QToolButton(text="✕")
        self.close_button.setAutoRaise(True)
        self.close_button.setAccessibleName("Close")
        self.action.clicked.connect(self.clicked)
        self.close_button.clicked.connect(self.hide)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 4, 4)
        layout.addWidget(self.text, 1)
        layout.addWidget(self.action)
        for button in others:
            layout.addWidget(button)
        layout.addWidget(self.close_button)
        self.hide()

    def tell(self, text):
        self.text.setText(text)
        self.show()


class MessageBox(QMessageBox):
    """The messages of Qt with quiet buttons."""

    def showEvent(self, event):
        quiet(self)
        super().showEvent(event)

    @classmethod
    def _show(cls, icon, parent, title, text, buttons, default=QMessageBox.NoButton):
        box = cls(icon, title, text, buttons, parent)
        box.setDefaultButton(default)
        return QMessageBox.StandardButton(box.exec())

    @staticmethod
    def question(parent, title, text, buttons, default):
        return MessageBox._show(QMessageBox.Question, parent, title, text, buttons, default)

    @staticmethod
    def choose(parent, title, text, choices, default=0):
        """The number of the choice that was clicked, or None after Cancel."""
        box = MessageBox(QMessageBox.Question, title, text, QMessageBox.Cancel, parent)
        # The first one is the answer that was expected, the others are something else instead.
        buttons = [box.addButton(choice, QMessageBox.ActionRole if number else QMessageBox.AcceptRole)
                   for number, choice in enumerate(choices)]
        box.setDefaultButton(box.button(QMessageBox.Cancel) if default is None else buttons[default])
        box.exec()
        return buttons.index(box.clickedButton()) if box.clickedButton() in buttons else None

    @staticmethod
    def warning(parent, title, text):
        return MessageBox._show(QMessageBox.Warning, parent, title, text, QMessageBox.Ok)

    @staticmethod
    def information(parent, title, text):
        return MessageBox._show(QMessageBox.Information, parent, title, text, QMessageBox.Ok)


class DirectMenu(QMenu):
    """An entry whose further menu opens beside it can be clicked itself too, for the usual choice of that menu."""

    def _take(self, action):
        if action is None or not action.menu() or not action.isEnabled():
            return False
        action.menu().close()
        self.close()
        action.trigger()
        return True

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or not self._take(self.actionAt(event.position().toPoint())):
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() not in (Qt.Key_Return, Qt.Key_Enter) or not self._take(self.activeAction()):
            super().keyPressEvent(event)


class StayingMenu(QMenu):
    """Stays open after a click on a checkbox, because the next one is often wanted too."""
    pressed = False

    def _tick(self, action):
        if action and action.isEnabled() and action.isCheckable():
            action.trigger()
            return True
        return False

    def mousePressEvent(self, event):
        self.pressed = True         # the button can also be let go here after it opened the menu
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        pressed, self.pressed = self.pressed, False
        if not (pressed and self._tick(self.actionAt(event.position().toPoint()))):
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() not in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter) or not self._tick(self.activeAction()):
            super().keyPressEvent(event)


def open_menu(menu, point):
    """All menus open here, because tests cannot replace QMenu.exec."""
    menu.exec(point)


def column_line(painter, rect, color, width):
    """The line at the end of a column. Headings and cells both draw it here, so it is the same. There is none at the
    edge of the table, whose width this is: the frame is there already."""
    if rect.right() < width - 1:
        painter.fillRect(rect.adjusted(rect.width() - 1, 0, 0, 0), color)


def row_line(painter, rect, color, height):
    """The same for the line below a row."""
    if rect.bottom() < height - 1:
        painter.fillRect(rect.adjusted(0, rect.height() - 1, 0, 0), color)


def heading(painter, rect, color, draw_it, width):
    """A heading with column_line instead of the line of the style, which is one pixel beside it.

    draw_it(rect) draws the heading so much wider that the line of the style is cut off.
    """
    painter.save()
    painter.setClipRect(rect)
    draw_it(rect.adjusted(0, 0, 2, 0))
    painter.restore()
    column_line(painter, rect, color, width)


class Header(QHeaderView):
    """Headings that begin or end where the text of their cells does.

    The model says how with Qt.TextAlignmentRole. The sort arrow is in the padding on the other side, so
    it never moves or covers the text.
    """

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.setSectionsClickable(True)
        self.setHighlightSections(False)

    def padding(self):
        return PADDING

    def room_before(self, index):
        """What a heading has in front of its text, besides the padding."""
        return 0

    def room_after(self, index):
        """What a heading has behind its text, besides the padding."""
        return 0

    def line(self):
        return line_color(self.palette())

    def _is_right(self, index):
        found = self.model().headerData(index, Qt.Horizontal, Qt.TextAlignmentRole)
        return bool(found) and bool(int(found) & int(Qt.AlignRight))

    def _text(self, index):
        return str(self.model().headerData(index, Qt.Horizontal, Qt.DisplayRole) or "")

    def paintSection(self, painter, rect, index):
        if not rect.isValid():
            return
        option = QStyleOptionHeaderV2()
        self.initStyleOption(option)
        self.initStyleOptionForIndex(option, index)
        option.rect, option.text = rect, ""
        option.sortIndicator = QStyleOptionHeader.SortIndicator.None_
        painter.save()

        def draw_it(wider):
            option.rect = wider
            self.style().drawControl(QStyle.CE_Header, option, painter, self)
        heading(painter, rect, self.line(), draw_it, self.viewport().width())
        right, inside = self._is_right(index), rect.adjusted(
            self.padding() + self.room_before(index), 0, -self.padding() - self.room_after(index), 0)
        text = option.fontMetrics.elidedText(self._text(index), Qt.ElideRight, inside.width())
        self.style().drawItemText(
            painter, inside, int((Qt.AlignRight if right else Qt.AlignLeft) | Qt.AlignVCenter),
            option.palette, self.isEnabled(), text, QPalette.ButtonText)
        if self.isSortIndicatorShown() and self.sortIndicatorSection() == index:
            middle = rect.left() + PADDING / 2 if right else rect.right() + 0.5 - PADDING / 2
            up = 1 if self.sortIndicatorOrder() == Qt.AscendingOrder else -1
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(option.palette.color(QPalette.ButtonText))
            y = rect.center().y() + 0.5
            painter.drawPolygon([QPointF(middle - 3.5, y + 2 * up), QPointF(middle + 3.5, y + 2 * up),
                                 QPointF(middle, y - 2 * up)])
        painter.restore()

    def sectionSizeFromContents(self, index):
        size = super().sectionSizeFromContents(index)
        size.setWidth(self.fontMetrics().horizontalAdvance(self._text(index)) + 2 * self.padding() + 2
                      + self.room_after(index))
        return size


class LinedHeader(Header):
    """The headings of a small table, with the lines of its grid."""

    def padding(self):
        """As much as the style leaves beside the text of a cell."""
        return self.style().pixelMetric(QStyle.PM_FocusFrameHMargin, None, self.parent()) + 1

    def line(self):
        grid = self.style().styleHint(QStyle.SH_Table_GridLineColor, QStyleOptionViewItem(), self.parent())
        return QColor.fromRgb(grid & 0xffffffff)


def line_up(table, *right):
    """Headings of a small table that begin where the text of their cells does. Those of the columns
    right end there."""
    before, header = table.horizontalHeader(), LinedHeader(table)
    modes = [before.sectionResizeMode(column) for column in range(before.count())]
    table.setHorizontalHeader(header)
    header.setSectionsClickable(True)
    header.setHighlightSections(True)
    for column, mode in enumerate(modes):
        header.setSectionResizeMode(column, mode)
    header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    for column in right:
        table.horizontalHeaderItem(column).setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)


class WholeRows(QStyledItemDelegate):
    """For tables where whole rows are selected: no frame around the current cell."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.state &= ~QStyle.State_HasFocus


class BothEnds(WholeRows):
    """For names that are too long: the books of a series often differ only at the end."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.textElideMode = Qt.ElideMiddle


class Divider(QSplitterHandle):
    """The handle between two parts of a window. It is not there to see while it cannot be used."""

    def paintEvent(self, event):
        if self.isEnabled():
            super().paintEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.EnabledChange:
            if self.isEnabled():
                self.setCursor(Qt.SplitVCursor if self.orientation() == Qt.Vertical else Qt.SplitHCursor)
            else:
                self.unsetCursor()
            self.update()


class Splitter(QSplitter):
    def createHandle(self):
        return Divider(self.orientation(), self)


class Calendar(QCalendarWidget):
    """The calendar of Qt in the colours of the app instead of its own red and blue."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        follow(self, self._color)

    def _color(self):
        usual, palette = QApplication.palette(), QPalette()
        text, bar, on_bar = (usual.color(role) for role in (
            QPalette.Text, QPalette.Button, QPalette.ButtonText))
        chosen = QColor("#2f6fb5")      # white is easy to read on it, in light and in dark
        for group in (QPalette.Active, QPalette.Inactive):
            palette.setColor(group, QPalette.AlternateBase, bar)
            palette.setColor(group, QPalette.Highlight, chosen)
            palette.setColor(group, QPalette.HighlightedText, QColor("white"))
        self.setPalette(palette)
        self.findChild(QAbstractItemView).setPalette(palette)
        plain = QTextCharFormat()
        plain.setForeground(text)
        for day in (Qt.Saturday, Qt.Sunday):
            self.setWeekdayTextFormat(day, plain)
        names = QTextCharFormat(plain)
        names.setBackground(bar)
        self.setHeaderTextFormat(names)
        today = QTextCharFormat(plain)
        today.setFontWeight(QFont.Bold)
        today.setFontUnderline(True)
        self.setDateTextFormat(QDate.currentDate(), today)
        self.findChild(object, "qt_calendar_navigationbar").setStyleSheet(
            f"#qt_calendar_navigationbar {{ background: {bar.name()}; }}"
            f"QToolButton {{ color: {on_bar.name()}; }}")
        for name, left in (("prevmonth", True), ("nextmonth", False)):
            self.findChild(QToolButton, "qt_calendar_" + name).setIcon(
                _arrow_icon(on_bar, left))


class DateButton(QToolButton):
    """Opens a calendar for a text field. Any other text, such as only a year, stays possible."""

    def __init__(self, edit):
        super().__init__()
        self.setAccessibleName("Pick a date")
        self.edit = edit
        follow(self, lambda: self.setIcon(
            _calendar_icon(self.palette().color(QPalette.ButtonText))))
        self.setFocusPolicy(Qt.NoFocus)
        self.calendar = Calendar()
        self.calendar.clicked.connect(self.pick)
        self.popup = QMenu(self)
        action = QWidgetAction(self.popup)
        action.setDefaultWidget(self.calendar)
        self.popup.addAction(action)
        self.clicked.connect(self.open)

    def open(self):
        text = self.edit.text().strip()
        date = QDate.fromString(text[:10], Qt.ISODate)
        if not date.isValid() and re.match(r"\d{4}", text):
            date = QDate(int(text[:4]), 1, 1)
        self.calendar.setSelectedDate(date if date.isValid() else QDate.currentDate())
        self.popup.popup(self.mapToGlobal(self.rect().bottomLeft()))

    def pick(self, date):
        self.edit.setText(date.toString(Qt.ISODate))
        self.popup.hide()


class ShortLabel(QLabel):
    """Shortens its text in a narrow window, instead of keeping the window wide."""

    def minimumSizeHint(self):
        return QSize(40, super().minimumSizeHint().height())

    def paintEvent(self, event):
        painter = QPainter(self)
        text = self.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.width())
        self.style().drawItemText(painter, self.rect(), int(Qt.AlignVCenter | Qt.AlignRight), self.palette(),
                                  self.isEnabled(), text, self.foregroundRole())


class CutTips(QObject):
    """Shows the tooltip of a cell only if it says more than the cell does."""

    def __init__(self, table):
        super().__init__(table)
        self.table = table
        table.viewport().installEventFilter(self)

    def repeats(self, index):
        """Whether the tooltip is the text of the cell, and all of it can be seen."""
        room, text = self.table.visualRect(index).width() - 8, index.data() or ""
        if index.data(Qt.DecorationRole):
            room -= self.table.iconSize().width() + 8
        return (index.data(Qt.ToolTipRole) == wrap(text)
                and QFontMetrics(index.data(Qt.FontRole) or self.table.font()).horizontalAdvance(text) <= room)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.ToolTip:
            index = self.table.indexAt(event.pos())
            if index.isValid() and self.repeats(index):
                QToolTip.hideText()
                return True
        return False
