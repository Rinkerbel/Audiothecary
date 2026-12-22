"""Small controls that more than one window uses."""

import re
from decimal import Decimal

from PySide6.QtCore import QBuffer, QDate, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QIcon, QImageReader, QPainter, QPalette, QPen, QPixmap, QTextCharFormat,
    QValidator,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractSpinBox, QCalendarWidget, QMenu, QToolButton, QWidget, QWidgetAction,
)

NUMBER = re.compile(r"\d*\.?\d*")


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
