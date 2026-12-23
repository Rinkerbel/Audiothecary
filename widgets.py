"""Small controls that more than one window uses."""

import re
from decimal import Decimal

from PySide6.QtCore import QBuffer, QDate, QEvent, QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor, QFont, QIcon, QImageReader, QPainter, QPalette, QPen, QPixmap, QTextCharFormat,
    QValidator,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractSpinBox, QCalendarWidget, QMenu, QPlainTextEdit, QToolButton,
    QVBoxLayout, QWidget, QWidgetAction,
)

NUMBER = re.compile(r"\d*\.?\d*")


# The app connects these to its settings.
def load(name, usual):
    return usual


def save(name, value):
    pass


def size_text(data):
    return f"{len(data) / 1e6:.2f} MB" if len(data) >= 1e6 else f"{len(data) / 1e3:.0f} kB"


def picture_info(data):
    """Such as "2400 × 2400, JPEG, 512 kB". Empty if this is no picture."""
    buffer = QBuffer()
    buffer.setData(data or b"")
    reader = QImageReader(buffer)
    size, kind = reader.size(), bytes(reader.format()).decode().upper()
    if not size.isValid():
        return ""
    return f"{size.width()} × {size.height()}, {kind}, {size_text(data)}"


def is_number(text):
    """Also true for an empty text."""
    return bool(NUMBER.fullmatch(text))


class Picture(QWidget):
    """Shows a cover as large as it fits, or the outline of a book if there is none."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.picture, self.text, self.scaled = QPixmap(), "", None

    def show_picture(self, data, text="No cover"):
        """text is shown if data is no picture. Without a text there is no outline either."""
        self.picture, self.text, self.scaled = QPixmap(), text, None
        if data:
            self.picture.loadFromData(data)
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.scaled = None

    def paintEvent(self, event):
        painter = QPainter(self)
        if self.picture.isNull():
            if self.text:
                self._outline(painter)
            return
        ratio = self.devicePixelRatioF()
        if self.scaled is None:
            self.scaled = self.picture.scaled(self.size() * ratio, Qt.KeepAspectRatio,
                                              Qt.SmoothTransformation)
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
        painter.drawRoundedRect(frame, 6, 6)
        # A closed book, seen from the front.
        book = QRectF(0, 0, side * 0.26, side * 0.34)
        book.moveCenter(QPointF(frame.center().x(), frame.top() + side * 0.36))
        painter.drawRoundedRect(book, 3, 3)
        spine = book.left() + book.width() * 0.18
        painter.drawLine(QPointF(spine, book.top()), QPointF(spine, book.bottom()))
        for line in (0.28, 0.42):
            y = book.top() + book.height() * line
            painter.drawLine(QPointF(spine + book.width() * 0.16, y),
                             QPointF(book.right() - book.width() * 0.16, y))
        painter.drawText(QRectF(frame.left() + 4, frame.top() + side * 0.58, side - 8, side * 0.4),
                         Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, self.text)


class _Handle(QWidget):
    """The line under something that can be dragged to make it higher."""

    moved = Signal(int)
    released = Signal()

    def __init__(self):
        super().__init__(toolTip="Drag to change the height")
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


class LongText(QWidget):
    """A field for long text, which can be dragged higher. The height is remembered by name."""

    def __init__(self, text, name):
        super().__init__()
        self.edit, self.handle = QPlainTextEdit(text), _Handle()
        self.edit.setTabChangesFocus(True)
        self.name = "Window/height_of_" + re.sub(r"\W+", "_", name.lower())
        usual = self.edit.fontMetrics().lineSpacing() * 4 + 16
        self.edit.setFixedHeight(min(2000, max(40, load(self.name, usual))))
        self.handle.moved.connect(self._grow)
        self.handle.released.connect(lambda: save(self.name, self.edit.height()))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.edit)
        layout.addWidget(self.handle)

    def _grow(self, by):
        self.edit.setFixedHeight(min(2000, max(40, self.edit.height() + by)))


class RowDragger(QObject):
    """Lets the rows of a table be dragged higher at their lower border."""

    released = Signal(int)

    def __init__(self, table):
        super().__init__(table)
        self.table, self.row, self.start = table, None, 0
        table.viewport().setMouseTracking(True)
        table.viewport().installEventFilter(self)

    def _border(self, y):
        """The row whose lower border is here, or None."""
        row = self.table.rowAt(y)
        for number in (row, row - 1 if row >= 0 else self.table.rowCount() - 1):
            if number >= 0:
                bottom = self.table.rowViewportPosition(number) + self.table.rowHeight(number)
                if abs(bottom - y) <= 4:
                    return number
        return None

    def eventFilter(self, viewport, event):
        kind = event.type()
        if kind not in (QEvent.MouseMove, QEvent.MouseButtonPress, QEvent.MouseButtonRelease,
                        QEvent.MouseButtonDblClick):
            return False
        y = round(event.position().y())
        if kind == QEvent.MouseMove:
            if self.row is not None:
                self.table.setRowHeight(self.row, max(24, self.height + y - self.start))
                return True
            if self._border(y) is None:
                viewport.unsetCursor()
            else:
                viewport.setCursor(Qt.SplitVCursor)
            return False
        if kind == QEvent.MouseButtonRelease:
            row, self.row = self.row, None
            if row is not None:
                self.released.emit(row)
            return row is not None
        self.row = self._border(y) if event.button() == Qt.LeftButton else None
        if self.row is not None:
            self.start, self.height = y, self.table.rowHeight(self.row)
        return self.row is not None


class NumberBox(QAbstractSpinBox):
    """A field for a number such as 3 or 1.5, which can be empty.

    Another text that is there already, such as "1-3", stays until somebody changes it. The text and
    whether it was changed are in lineEdit(), as for any other field.
    """

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.before = text
        self.lineEdit().setText(text)
        self.lineEdit().setModified(False)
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
            self.lineEdit().setModified(True)

    def wheelEvent(self, event):
        event.ignore()      # scrolling the window must not change a number


def _draw(color, paint):
    picture = QPixmap(32, 32)
    picture.fill(Qt.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(color, 2))
    paint(painter)
    painter.end()
    return QIcon(picture)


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
    return _draw(color, paint)


def _arrow_icon(color, left):
    def paint(painter):
        painter.setPen(QPen(color, 4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        tip, back = (12, 20) if left else (20, 12)
        painter.drawPolyline([QPointF(back, 8), QPointF(tip, 16), QPointF(back, 24)])
    return _draw(color, paint)


class Calendar(QCalendarWidget):
    """The calendar of Qt in the colours of the app instead of its own red and blue."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        palette = self.palette()
        text, bar = palette.color(QPalette.Text), palette.color(QPalette.Button)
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
        today.setToolTip("Today")
        self.setDateTextFormat(QDate.currentDate(), today)
        self.findChild(object, "qt_calendar_navigationbar").setStyleSheet(
            f"#qt_calendar_navigationbar {{ background: {bar.name()}; }}"
            f"QToolButton {{ color: {palette.color(QPalette.ButtonText).name()}; }}")
        for name, left in (("prevmonth", True), ("nextmonth", False)):
            self.findChild(QToolButton, "qt_calendar_" + name).setIcon(
                _arrow_icon(palette.color(QPalette.ButtonText), left))


class DateButton(QToolButton):
    """Opens a calendar for a text field. Any other text, such as only a year, stays possible."""

    def __init__(self, edit):
        super().__init__(toolTip="Pick a date")
        self.edit = edit
        self.setIcon(_calendar_icon(self.palette().color(QPalette.ButtonText)))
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
        self.edit.setModified(True)
        self.popup.hide()
