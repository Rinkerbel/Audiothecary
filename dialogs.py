"""The Opus settings, the tag editor and the window for a new cover."""

import html

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSlider, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

import engine
from engine import BANDWIDTHS, FRAME_LENGTHS, MODES, OpusSettings


def wrap(text):
    """Only rich text gets line breaks in a tooltip."""
    return "<p>" + html.escape(text).replace("\n\n", "</p><p>") + "</p>"


# ---------------------------------------------------------------- Opus settings

class OpusDialog(QDialog):
    """The same options as fre:ac's Opus window."""

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Opus settings")

        self.mode = QComboBox()
        for label, value in MODES:
            self.mode.addItem(label, value)
        self.bandwidth = QComboBox()
        for label, value in BANDWIDTHS:
            self.bandwidth.addItem(label, value)
        self.container = QComboBox()
        self.container.addItem(".m4b", "m4b")
        self.container.addItem(".opus", "opus")
        basic = QGroupBox("Basic settings")
        form = QFormLayout(basic)
        self._form_row(form, "Encoder mode:", self.mode,
                       "Auto: Opus listens and switches between its speech and music methods by "
                       "itself.\n\n"
                       "Voice: tells Opus to expect speech, so it leans towards its speech "
                       "method.\n\n"
                       "Music: tells Opus to expect music, so it leans towards its music "
                       "method.\n\n"
                       "These are the same three modes as in fre:ac.")
        self._form_row(form, "Bandwidth:", self.bandwidth,
                       "The highest sound frequency that is kept. Lower values sound duller and "
                       "leave more bits for the rest. Auto picks it from the bitrate.")
        self._form_row(form, "File type:", self.container,
                       ".m4b: Voice can also search for the narrator and genre.\n\n"
                       ".opus: for when .m4b does not play on your phone.")

        self.vbr = QCheckBox("Enable variable bitrate encoding")
        self.constrained = QCheckBox("Constrain bitrate to target value")
        self.vbr.setToolTip("Spends more bits on difficult moments and fewer on silence. The bitrate "
                            "is then an average to aim for.")
        self.constrained.setToolTip("Keeps every moment close to the bitrate. This is for live "
                                    "streaming, so books do not need it. Not available in Voice "
                                    "mode.")
        self.vbr.toggled.connect(self._show_available)
        variable = QGroupBox("Variable bitrate")
        box = QVBoxLayout(variable)
        box.addWidget(self.vbr)
        box.addWidget(self.constrained)

        self.bitrate, self.bitrate_box = QSlider(Qt.Horizontal), QSpinBox()
        for control in (self.bitrate, self.bitrate_box):
            control.setRange(6, 256)
        self.bitrate_box.setSuffix(" kbps")
        self.bitrate.valueChanged.connect(self.bitrate_box.setValue)
        self.bitrate_box.valueChanged.connect(self.bitrate.setValue)
        self.complexity, complexity_label = self._slider(0, 10, str)
        self.phase = QCheckBox("Disable intensity stereo phase inversion")
        self.phase.setToolTip("Only useful if stereo books sound hollow on a mono speaker.")
        quality = QGroupBox("Quality")
        grid = QGridLayout(quality)
        self._row(grid, 0, "Bitrate:", self.bitrate, self.bitrate_box,
                  "Decides the size and most of the quality. 24 to 32 kbps suits speech.")
        self._row(grid, 1, "Complexity:", self.complexity, complexity_label,
                  "How hard the encoder works. 10 sounds best and is the slowest. It hardly changes "
                  "the size, and playing the book costs the same.")
        grid.addWidget(self.phase, 2, 0, 1, 3)

        self.frame, frame_label = self._slider(
            0, len(FRAME_LENGTHS) - 1, lambda i: f"{FRAME_LENGTHS[i]:g} ms")
        self.loss, loss_label = self._slider(0, 100, lambda v: f"{v}%")
        self.dtx = QCheckBox("Enable discontinuous transmission")
        self.dtx.setToolTip("Meant for phone calls. It can make background sound cut in and out. "
                            "Not available in Music mode.")
        stream = QGroupBox("Stream")
        grid = QGridLayout(stream)
        self._row(grid, 0, "Frame length:", self.frame, frame_label,
                  "How much sound goes into one packet. 20 ms is the normal choice. Under 10 ms, the "
                  "speech method does not work.")
        self._row(grid, 1, "Expected packet loss:", self.loss, loss_label,
                  "For live calls over a bad connection. Leave it at 0% for books. Not available in "
                  "Music mode.")
        grid.addWidget(self.dtx, 2, 0, 1, 3)
        self.mode.currentIndexChanged.connect(self._show_available)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel
                                   | QDialogButtonBox.RestoreDefaults)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.RestoreDefaults).clicked.connect(
            lambda: self.show_settings(OpusSettings()))

        layout = QVBoxLayout(self)
        for widget in (basic, variable, quality, stream, buttons):
            layout.addWidget(widget)
        self.setMinimumWidth(460)
        self.show_settings(settings)

    @staticmethod
    def _slider(low, high, text):
        slider, label = QSlider(Qt.Horizontal), QLabel()
        slider.setRange(low, high)
        slider.valueChanged.connect(lambda value: label.setText(text(value)))
        label.setText(text(low))
        return slider, label

    @staticmethod
    def _form_row(form, text, widget, tip):
        label = QLabel(text, toolTip=wrap(tip))
        widget.setToolTip(wrap(tip))
        form.addRow(label, widget)

    @staticmethod
    def _row(grid, row, text, slider, value, tip):
        label = QLabel(text)
        for widget in (label, slider, value):
            widget.setToolTip(wrap(tip))
        grid.addWidget(label, row, 0)
        grid.addWidget(slider, row, 1)
        grid.addWidget(value, row, 2)
        value.setMinimumWidth(80)

    def _show_available(self):
        """Grey out what does not go with the chosen mode. OpusSettings then ignores it."""
        mode = self.mode.currentData()
        self.constrained.setEnabled(self.vbr.isChecked() and mode != "voice")
        self.loss.setEnabled(mode != "music")
        self.dtx.setEnabled(mode != "music")

    def show_settings(self, s):
        self.mode.setCurrentIndex(max(0, self.mode.findData(s.mode)))
        self.bandwidth.setCurrentIndex(max(0, self.bandwidth.findData(s.bandwidth)))
        self.container.setCurrentIndex(max(0, self.container.findData(s.container)))
        self.vbr.setChecked(s.vbr != "off")
        self.constrained.setChecked(s.vbr == "constrained")
        self.bitrate.setValue(s.bitrate)
        self.complexity.setValue(s.complexity)
        self.phase.setChecked(s.disable_phase_inversion)
        self.frame.setValue(FRAME_LENGTHS.index(s.frame_length)
                            if s.frame_length in FRAME_LENGTHS else FRAME_LENGTHS.index(20))
        self.loss.setValue(s.packet_loss)
        self.dtx.setChecked(s.dtx)
        self._show_available()

    def settings(self):
        vbr = "off"
        if self.vbr.isChecked():
            vbr = "constrained" if self.constrained.isChecked() else "on"
        return OpusSettings(
            container=self.container.currentData(), mode=self.mode.currentData(),
            bandwidth=self.bandwidth.currentData(), bitrate=self.bitrate.value(), vbr=vbr,
            complexity=self.complexity.value(), frame_length=FRAME_LENGTHS[self.frame.value()],
            packet_loss=self.loss.value(), dtx=self.dtx.isChecked(),
            disable_phase_inversion=self.phase.isChecked())


# ---------------------------------------------------------------- tag editor

# (label, tag or field, lines). Lower case names are the fields that Voice shows.
FIELDS = [
    ("Title", "title", 1), ("Subtitle", "SUBTITLE", 1), ("Author", "author", 1),
    ("Narrator", "narrator", 1), ("Series", "series", 1), ("Part", "part", 1),
    ("Genre", "GENRE", 1), ("Date", "DATE", 1), ("Publisher", "PUBLISHER", 1),
    ("Language", "LANGUAGE", 1), ("Track title", "TITLE", 1), ("Track number", "TRACKNUMBER", 1),
    ("Album artist", "ALBUMARTIST", 1), ("Copyright", "COPYRIGHT", 1), ("ASIN", "ASIN", 1),
    ("Description", "DESCRIPTION", 3), ("Long description", "LONGDESCRIPTION", 3),
    ("Comment", "COMMENT", 3),
]
STORED_AS = {"title": "ALBUM", "author": "ARTIST", "narrator": "COMPOSER", "series": "SERIES",
             "part": "SERIES-PART"}
SHOWN = {STORED_AS.get(name, name) for _, name, _ in FIELDS}
DIFFERENT = "<different values>"


class TagEditor(QDialog):
    """Edits one book, or the tags of several books at once."""

    def __init__(self, books, parent=None):
        super().__init__(parent)
        self.books = books
        many = len(books) > 1
        self.setWindowTitle(f"Edit the tags of {len(books)} books" if many
                            else f"Edit tags: {books[0].title or books[0].path.name}")
        form = QFormLayout()
        self.fields = {}
        for label, name, lines in FIELDS:
            values = {book.get(name) for book in books}
            text = values.pop() if len(values) == 1 else None
            if lines == 1:
                edit = QLineEdit(text or "")
                if "\n" in edit.text():
                    edit.setCursorPosition(0)
            else:
                edit = QPlainTextEdit(text or "")
                edit.setTabChangesFocus(True)
                edit.setFixedHeight(edit.fontMetrics().lineSpacing() * lines + 16)
            self.fields[name] = edit
            row = QHBoxLayout()
            row.addWidget(edit)
            if text is None:
                edit.setPlaceholderText(DIFFERENT)
                clear = QPushButton("Clear")
                clear.setAutoDefault(False)
                clear.setToolTip("Removes this tag from all selected books")
                clear.clicked.connect(lambda _, e=edit: self._clear(e))
                row.addWidget(clear)
            caption = QLabel(label + ":")
            caption.setToolTip(f"Stored as {STORED_AS.get(name, name)}")
            form.addRow(caption, row)

        self.others = QTableWidget(0, 2)
        self.others.setHorizontalHeaderLabels(["Tag", "Value"])
        self.others.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.others.setColumnWidth(0, 200)
        self.others.verticalHeader().hide()
        self.others.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.others.setMinimumHeight(170)
        self.removed, self.before = set(), {}
        for name in sorted({n for book in books for n in book.tags} - SHOWN):
            values = {book.get(name) for book in books}
            self.before[name] = values.pop() if len(values) == 1 else DIFFERENT
            self._add_row(name, self.before[name])
        add, remove = QPushButton("Add tag"), QPushButton("Remove tag")
        for button in (add, remove):
            button.setAutoDefault(False)
        add.clicked.connect(self.add_tag)
        remove.clicked.connect(self.remove_tags)
        buttons = QHBoxLayout()
        buttons.addWidget(QLabel("Other tags"))
        buttons.addStretch()
        buttons.addWidget(add)
        buttons.addWidget(remove)

        inside = QWidget()
        layout = QVBoxLayout(inside)
        layout.addLayout(form)
        layout.addLayout(buttons)
        layout.addWidget(self.others, 1)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidget(inside)
        note = QLabel("The converted book gets these tags. The original file is not changed. "
                      f"Put {engine.SEPARATOR} between several values of one tag.")
        note.setWordWrap(True)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        outer = QVBoxLayout(self)
        outer.addWidget(scroll, 1)
        outer.addWidget(note)
        outer.addWidget(box)
        self.resize(720, 780)

    @staticmethod
    def _clear(edit):
        edit.clear()
        edit.setPlaceholderText("(will be removed)")
        if isinstance(edit, QLineEdit):
            edit.setModified(True)
        else:
            edit.document().setModified(True)

    def _add_row(self, name, value):
        row = self.others.rowCount()
        self.others.insertRow(row)
        item = QTableWidgetItem(name)
        if name:
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        self.others.setItem(row, 0, item)
        self.others.setItem(row, 1, QTableWidgetItem(value))
        return item

    def add_tag(self):
        item = self._add_row("", "")
        self.others.scrollToItem(item)
        self.others.editItem(item)

    def remove_tags(self):
        for row in sorted({i.row() for i in self.others.selectedIndexes()}, reverse=True):
            self.removed.add(self.others.item(row, 0).text())
            self.others.removeRow(row)

    def changes(self):
        """What to set, as (tag or field, text) pairs."""
        found = []
        for name, edit in self.fields.items():
            if isinstance(edit, QLineEdit):
                changed, text = edit.isModified(), edit.text()
            else:
                changed, text = edit.document().isModified(), edit.toPlainText()
            if changed:
                found.append((name, text.strip()))
        found += [(name, "") for name in self.removed if name in self.before]
        for row in range(self.others.rowCount()):
            name = self.others.item(row, 0).text().strip().upper()
            text = self.others.item(row, 1).text()
            if name and text != self.before.get(name, ""):
                found.append((name, text))
        return found

    def accept(self):
        self.setFocus()     # finishes a cell that is still being typed in
        changes = self.changes()
        for name, _ in changes:
            if engine.is_reserved(name) or "=" in name:
                QMessageBox.warning(self, "Tags", f"{name} cannot be used as a tag. "
                                                  "Choose another name.")
                return
        for book in self.books:
            for name, text in changes:
                book.set(name, text)
        super().accept()


# ---------------------------------------------------------------- cover

def to_jpeg(image, quality):
    flat = QImage(image.size(), QImage.Format_RGB32)
    flat.fill(QColor("white"))      # JPEG has no transparency
    painter = QPainter(flat)
    painter.drawImage(0, 0, image)
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    flat.save(buffer, "JPEG", quality)
    return data.data()


def _size(data):
    return f"{len(data) / 1e6:.2f} MB" if len(data) >= 1e6 else f"{len(data) / 1e3:.0f} kB"


class CoverDialog(QDialog):
    """Shows a new cover and offers to compress it. The result is in self.data."""

    def __init__(self, original, compress=True, quality=90, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Cover")
        self.original, self.data = original, original
        self.image = QImage.fromData(original)
        # Audiobook files only hold these two kinds.
        self.usable = original.startswith((b"\x89PNG", b"\xff\xd8"))
        self.preview = QLabel(alignment=Qt.AlignCenter)
        self.preview.setFixedSize(320, 320)
        self.compress = QCheckBox("Compress as JPEG")
        self.compress.setChecked(compress or not self.usable)
        self.compress.setEnabled(self.usable)
        self.slider, self.quality = QSlider(Qt.Horizontal), QSpinBox(suffix="%")
        for control in (self.slider, self.quality):
            control.setRange(10, 100)
            control.setValue(quality)
        self.slider.valueChanged.connect(self.quality.setValue)
        self.quality.valueChanged.connect(self.slider.setValue)
        self.quality.valueChanged.connect(self.update_result)
        self.compress.toggled.connect(self.update_result)
        self.result = QLabel()
        grid = QGridLayout()
        grid.addWidget(self.compress, 0, 0, 1, 3)
        grid.addWidget(QLabel("Quality:"), 1, 0)
        grid.addWidget(self.slider, 1, 1)
        grid.addWidget(self.quality, 1, 2)
        grid.addWidget(self.result, 2, 0, 1, 3)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.preview, 0, Qt.AlignCenter)
        layout.addLayout(grid)
        layout.addWidget(box)
        self.update_result()

    def update_result(self):
        on = self.compress.isChecked()
        self.slider.setEnabled(on)
        self.quality.setEnabled(on)
        self.data = to_jpeg(self.image, self.quality.value()) if on else self.original
        self.result.setText(f"{self.image.width()} × {self.image.height()} pixels. "
                            f"Before: {_size(self.original)}. Now: {_size(self.data)}.")
        self.preview.setPixmap(QPixmap.fromImage(QImage.fromData(self.data)).scaled(
            self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
