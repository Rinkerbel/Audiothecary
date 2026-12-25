"""How a new cover is saved: its format, quality and size."""

import threading

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QComboBox, QGridLayout, QLabel, QSlider, QSpinBox, QWidget

from converter.books import settings
from converter.window.widgets import picture_info, wrap

ORIGINAL, JPEG, PNG = "Original", "JPEG", "PNG"
SIZES = [0, 2400, 2000, 1500, 1000, 600]      # pixels on the longest side, 0 for no limit


def can_stay(data):
    """Whether audiobook files can hold this picture as it is."""
    return data.startswith((b"\x89PNG", b"\xff\xd8"))


def convert(data, kind=ORIGINAL, quality=90, longest=0):
    """The picture as it should be saved. The same bytes if there is nothing to gain."""
    image = QImage.fromData(data)
    smaller = bool(longest and max(image.width(), image.height()) > longest)
    if kind == ORIGINAL and not can_stay(data):
        kind = JPEG
    if image.isNull() or kind == ORIGINAL and not smaller:
        return data
    if kind == ORIGINAL:        # smaller, but of the same type
        kind = PNG if data.startswith(b"\x89PNG") else JPEG
    if smaller:
        image = image.scaled(longest, longest, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if kind == JPEG and image.hasAlphaChannel():        # JPEG has no transparency
        flat = QImage(image.size(), QImage.Format_RGB32)
        flat.fill(QColor("white"))
        painter = QPainter(flat)
        painter.drawImage(0, 0, image)
        painter.end()
        image = flat
    result = QByteArray()
    buffer = QBuffer(result)
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, kind, quality if kind == JPEG else -1)
    # Saving a JPEG once more can make it larger, and never better.
    same = data.startswith(b"\xff\xd8" if kind == JPEG else b"\x89PNG")
    return data if same and not smaller and len(result) >= len(data) else result.data()


class _Results(QObject):
    ready = Signal(int, object)


class CoverOptions(QWidget):
    """The controls. self.data is the converted picture. The choice is remembered for all covers."""

    touched = Signal()      # somebody changed a control
    changed = Signal()      # self.data is new

    def __init__(self, show_before=True, show_after=True, usual=0):
        super().__init__()
        self.original, self.data, self.number = b"", b"", 0
        self.kind = QComboBox()
        self.kind.addItems([ORIGINAL, JPEG, PNG])
        self.slider, self.quality = QSlider(Qt.Horizontal), QSpinBox(suffix="%")
        for control in (self.slider, self.quality):
            control.setRange(10, 100)
        self.longest = QComboBox()
        for size in SIZES:
            self.longest.addItem(f"{size} pixels" if size else ORIGINAL, size)
        self.before, self.after = QLabel(), QLabel()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(1, 1)
        for row, (caption, *widgets) in enumerate((
                ("Format:", self.kind), ("Quality:", self.slider, self.quality),
                ("Largest size:", self.longest), ("Before:", self.before),
                ("After:", self.after))):
            if widgets[0] is self.before and not show_before or widgets[0] is self.after and not show_after:
                continue
            grid.addWidget(QLabel(caption), row, 0)
            for column, widget in enumerate(widgets, 1):
                grid.addWidget(widget, row, column, 1, 3 - len(widgets))
        self._load(usual)
        self.slider.valueChanged.connect(self.quality.setValue)
        self.quality.valueChanged.connect(self.slider.setValue)
        self.quality.valueChanged.connect(self._touched)
        self.kind.activated.connect(self._touched)
        self.longest.activated.connect(self._touched)
        # Converting takes a moment, so wait until the slider rests, and do it in another thread.
        self.pause = QTimer(self, singleShot=True, interval=250)
        self.pause.timeout.connect(self._convert)
        self.results = _Results()
        self.results.ready.connect(self._converted)

    def _load(self, usual):
        read = settings.store.value if settings.store is not None else lambda _, usual, *kind: usual
        self.kind.setCurrentIndex(max(0, self.kind.findText(read("Cover/format", JPEG, str))))
        self.quality.setValue(read("Cover/quality", 90, int))
        self.slider.setValue(self.quality.value())
        self.longest.setCurrentIndex(max(0, self.longest.findData(
            read("Cover/largest_size", usual, int))))

    def _touched(self):
        if settings.store is not None:
            if self.kind.isEnabled():
                settings.store.setValue("Cover/format", self.kind.currentText())
            settings.store.setValue("Cover/quality", self.quality.value())
            settings.store.setValue("Cover/largest_size", self.longest.currentData())
        self._quality_matters()
        self.pause.start()
        self.touched.emit()

    def _quality_matters(self):
        on = self.kind.currentText() == JPEG
        self.slider.setEnabled(on)
        self.quality.setEnabled(on)

    def show_original(self, data):
        """Another picture, or nothing."""
        self.pause.stop()
        self.number += 1
        self.original = self.data = data or b""
        first = self.kind.model().item(0)
        usable = not data or can_stay(data)
        first.setEnabled(usable)
        first.setToolTip(wrap("" if usable else "Audiobook files cannot hold this type."))
        if not usable and self.kind.currentText() == ORIGINAL:
            self.kind.setCurrentText(JPEG)
        self._quality_matters()
        self.before.setText(picture_info(self.original))
        self.after.setText("…" if data else "")
        if data:
            self._convert()

    def choice(self):
        """The format, the quality and the largest size, as convert() wants them."""
        return self.kind.currentText(), self.quality.value(), self.longest.currentData()

    def _choice(self):
        return self.original, *self.choice()

    def _convert(self):
        self.number += 1
        number, choice, ready = self.number, self._choice(), self.results.ready

        def work():
            result = convert(*choice)
            try:
                ready.emit(number, result)
            except RuntimeError:
                pass        # the window is gone

        threading.Thread(target=work, daemon=True).start()

    def _converted(self, number, data):
        if number == self.number:
            self.number += 1        # it is known now
            self.data = data
            same = data == self.original
            self.after.setText(picture_info(data) + (" (unchanged)" if same else ""))
            self.changed.emit()

    def result(self):
        """The converted picture for what is chosen now, also if that was just a moment ago."""
        self.pause.stop()
        return convert(*self._choice()) if self.original else b""
