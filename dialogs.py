"""The Opus settings, the tag editor and the window for a new cover."""

import copy
import html
import re
from dataclasses import replace

from PySide6.QtCore import QBuffer, QByteArray, QDate, QIODevice, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCalendarWidget, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSlider, QSpinBox, QTableWidget,
    QTableWidgetItem, QToolButton, QVBoxLayout, QWidget, QWidgetAction,
)

import engine
from engine import BANDWIDTHS, FRAME_LENGTHS, MODES, OpusSettings
from fields import (
    COLUMN_KINDS, INFO_KINDS, KINDS, VOICE_FIELDS, Field, default_columns, default_fields,
    info_column, name_of, problem,
)
from lookup_dialog import Choice, LookupDialog


def wrap(text):
    """Only rich text gets line breaks in a tooltip."""
    return "<p>" + html.escape(text).replace("\n\n", "</p><p>") + "</p>"


# ---------------------------------------------------------------- Opus settings

class OpusDialog(QDialog):
    """All options of the Opus encoder."""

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
                       "Auto: switches between Opus's speech and music methods throughout the "
                       "file.\n\n"
                       "Voice (recommended): clearer speech at low bitrates.\n\n"
                       "Music: better for music, weaker for speech at low bitrates.")
        self._form_row(form, "Bandwidth:", self.bandwidth,
                       "Highest sound frequency kept. Lower sounds duller. Recommended: Auto.")
        self._form_row(form, "File type:", self.container,
                       "m4b (recommended): widest tag support.\n\n"
                       "opus: fallback for players that cannot play Opus in m4b.")

        self.vbr = QCheckBox("Enable variable bitrate encoding")
        self.constrained = QCheckBox("Constrain bitrate to target value")
        self.vbr.setToolTip(wrap("Uses more data for complex sound and less for simple sound. "
                                 "Recommended: on."))
        self.constrained.setToolTip(wrap("Limits how far the bitrate can rise for a moment. Has "
                                         "little or no effect on speech. Recommended: off."))
        self.vbr.toggled.connect(self.constrained.setEnabled)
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
        self.phase.setToolTip(wrap("Can help when stereo sounds hollow on a mono speaker. "
                                   "Recommended: off."))
        quality = QGroupBox("Quality")
        grid = QGridLayout(quality)
        self._row(grid, 0, "Bitrate:", self.bitrate, self.bitrate_box,
                  "Higher sounds better and makes larger files. Recommended for speech: 32 kbps.")
        self._row(grid, 1, "Complexity:", self.complexity, complexity_label,
                  "Higher sounds better but converts slower. Recommended: 10.")
        grid.addWidget(self.phase, 2, 0, 1, 3)

        self.frame, frame_label = self._slider(
            0, len(FRAME_LENGTHS) - 1, lambda i: f"{FRAME_LENGTHS[i]:g} ms")
        self.loss, loss_label = self._slider(0, 100, lambda v: f"{v}%")
        self.dtx = QCheckBox("Enable discontinuous transmission")
        self.dtx.setToolTip(wrap("Sends almost no data during silence, which can make background "
                                 "sound cut in and out. Recommended: off."))
        stream = QGroupBox("Stream")
        grid = QGridLayout(stream)
        self._row(grid, 0, "Frame length:", self.frame, frame_label,
                  "Sound per packet. Shorter means less delay, which files do not need. "
                  "Recommended: 20 ms.")
        self._row(grid, 1, "Expected packet loss:", self.loss, loss_label,
                  "Protection for unreliable network connections. Recommended for files: 0%.")
        grid.addWidget(self.dtx, 2, 0, 1, 3)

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

    def show_settings(self, s):
        self.mode.setCurrentIndex(max(0, self.mode.findData(s.mode)))
        self.bandwidth.setCurrentIndex(max(0, self.bandwidth.findData(s.bandwidth)))
        self.container.setCurrentIndex(max(0, self.container.findData(s.container)))
        self.vbr.setChecked(s.vbr != "off")
        self.constrained.setChecked(s.vbr == "constrained")
        self.constrained.setEnabled(s.vbr != "off")
        self.bitrate.setValue(s.bitrate)
        self.complexity.setValue(s.complexity)
        self.phase.setChecked(s.disable_phase_inversion)
        self.frame.setValue(FRAME_LENGTHS.index(s.frame_length)
                            if s.frame_length in FRAME_LENGTHS else FRAME_LENGTHS.index(20))
        self.loss.setValue(s.packet_loss)
        self.dtx.setChecked(s.dtx)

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

DIFFERENT = "<different values>"
SEVERAL = (f"Values separated by {engine.SEPARATOR} are stored as separate values of one tag. Some "
           "players only show the first.")


class NumberEdit(QLineEdit):
    """A text field in which the up and down keys change the number."""

    def keyPressEvent(self, event):
        step = {Qt.Key_Up: 1, Qt.Key_Down: -1}.get(event.key())
        if step and re.fullmatch(r"\d*", self.text()):
            self.setText(str(max(0, int(self.text() or 0) + step)))
            self.setModified(True)
        else:
            super().keyPressEvent(event)


def _calendar_icon(color):
    picture = QPixmap(32, 32)
    picture.fill(Qt.transparent)
    painter = QPainter(picture)
    painter.setPen(QPen(color, 2))
    painter.drawRect(4, 7, 24, 21)
    painter.fillRect(4, 7, 24, 6, color)
    painter.fillRect(9, 3, 3, 5, color)
    painter.fillRect(20, 3, 3, 5, color)
    for x in (9, 15, 21):
        for y in (17, 22):
            painter.fillRect(x, y, 3, 3, color)
    painter.end()
    return QIcon(picture)


class DateButton(QToolButton):
    """Opens a calendar for a text field. Any other text, such as only a year, stays possible."""

    def __init__(self, edit):
        super().__init__(toolTip="Pick a date")
        self.edit = edit
        self.setIcon(_calendar_icon(self.palette().color(QPalette.ButtonText)))
        self.setFocusPolicy(Qt.NoFocus)
        self.calendar = QCalendarWidget()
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


class TagEditor(QDialog):
    """Edits one book, or the tags of several books at once."""

    fields_changed = Signal(object)
    region_changed = Signal(str)

    def __init__(self, books, parent=None, fields=None, region="us",
                 read_cover=lambda book: None):
        super().__init__(parent)
        self.region, self.read_cover = region, read_cover
        self.online = {}        # number of a book: the Choice of what was found online
        self.books, self.shown = books, fields or default_fields()
        self.setWindowTitle(f"Edit the tags of {len(books)} books" if len(books) > 1
                            else f"Edit tags: {books[0].title or books[0].path.name}")
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self._fill({})
        self.note = QLabel()
        self.note.setWordWrap(True)
        self._show_note()
        online = QPushButton("Look up online…")
        online.setAutoDefault(False)
        online.setToolTip("Finds the tags and the cover of the book on Audnexus")
        online.clicked.connect(self.look_up)
        customize = QPushButton("Customize fields…")
        customize.setAutoDefault(False)
        customize.setToolTip("Choose which tags have their own field here")
        customize.clicked.connect(self.customize)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(online)
        bottom.addWidget(customize)
        bottom.addWidget(box)
        outer = QVBoxLayout(self)
        outer.addWidget(self.scroll, 1)
        outer.addWidget(self.note)
        outer.addLayout(bottom)
        self.resize(720, 720)

    def _fill(self, typed):
        """Build the form. typed holds what was changed already, as tag or field: text."""
        form = QFormLayout()
        self.fields = {}
        for field in self.shown:
            values = {book.get(field.name) for book in self.books}
            text = values.pop() if len(values) == 1 else None
            if field.kind == "long" or "\n" in (text or ""):
                edit = QPlainTextEdit(text or "")
                edit.setTabChangesFocus(True)
                edit.setFixedHeight(edit.fontMetrics().lineSpacing() * 4 + 16)
            else:
                edit = NumberEdit(text or "") if field.kind == "number" else QLineEdit(text or "")
            self.fields[field.name] = edit
            row = QHBoxLayout()
            row.addWidget(edit)
            if field.kind == "date" and isinstance(edit, QLineEdit):
                row.addWidget(DateButton(edit))
            if text is None:
                edit.setPlaceholderText(DIFFERENT)
                clear = QPushButton("Clear")
                clear.setAutoDefault(False)
                clear.setToolTip("Removes this tag from all selected books")
                clear.clicked.connect(lambda _, e=edit: self._clear(e))
                row.addWidget(clear)
            if field.name in typed:
                self._type(edit, typed[field.name])
            caption = QLabel(field.label + ":")
            tag = self.books[0].tag_of(field.name) if field.tag == field.name else field.tag
            for widget in (caption, edit):
                widget.setToolTip(wrap(f"Stored as {tag}.\n\n{SEVERAL}"))
            form.addRow(caption, row)

        self.others = QTableWidget(0, 2)
        self.others.setHorizontalHeaderLabels(["Tag", "Value"])
        self.others.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.others.setColumnWidth(0, 200)
        self.others.verticalHeader().hide()
        self.others.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.others.setMinimumHeight(170)
        self.others.setToolTip(wrap(SEVERAL))
        self.removed, self.before = set(), {}
        taken = {field.tag for field in self.shown} | {field.name for field in self.shown}
        taken |= {book.tag_of(field.name) for book in self.books for field in self.shown}
        names = {n for book in self.books for n in book.tags}
        for name in sorted((names | set(typed)) - taken):
            if name in names:
                values = {book.get(name) for book in self.books}
                self.before[name] = values.pop() if len(values) == 1 else DIFFERENT
            text = typed.get(name, self.before.get(name, ""))
            if text:
                self._add_row(name, text)
            else:
                self.removed.add(name)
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
        self.scroll.setWidget(inside)

    def _show_note(self):
        text = "The converted book gets these tags. The original file is not changed."
        extra = {"cover": any(c.cover is not None for c in self.online.values()),
                 "chapter names": any(c.chapters for c in self.online.values())}
        if len(self.books) > 1 and self.online:
            text += f" OK also saves what was found online for {len(self.online)} of these books."
        elif any(extra.values()):
            text += f" OK also saves the new {' and '.join(n for n, new in extra.items() if new)}."
        self.note.setText(text)

    def _with_changes(self):
        """Copies of the books with everything that OK would save."""
        books = [copy.deepcopy(book) for book in self.books]
        self._apply(books, self.changes())
        return books

    def _apply(self, books, changes):
        for number, book in enumerate(books):
            choice = self.online.get(number, Choice())
            for name, text in [*choice.values.items(), *changes]:
                book.set(name, text)
            if choice.cover is not None:
                book.set_cover(choice.cover)
            if choice.chapters:
                book.set_chapter_names(choice.chapters)

    def look_up(self):
        self.setFocus()     # finishes a cell that is still being typed in
        dialog = LookupDialog(self._with_changes(), self.shown, self.region, self.read_cover, self)
        dialog.region_changed.connect(self._set_region)
        if dialog.exec():
            self.use_found(dialog.chosen)

    def _set_region(self, region):
        self.region = region
        self.region_changed.emit(region)

    def use_found(self, chosen):
        for number, choice in chosen.items():
            before = self.online.get(number, Choice())
            values = {**before.values, **choice.values}
            if len(self.books) == 1:
                # Show them in the fields, where they can still be changed.
                self._fill({**dict(self.changes()), **values})
                values = {}
            self.online[number] = Choice(
                values, before.cover if choice.cover is None else choice.cover,
                choice.chapters or before.chapters)
        self._show_note()

    def customize(self):
        self.setFocus()     # finishes a cell that is still being typed in
        dialog = FieldsDialog(self.shown, self)
        if dialog.exec():
            self.set_shown(dialog.fields)

    def set_shown(self, fields):
        typed = dict(self.changes())
        self.shown = fields
        self._fill(typed)
        self.fields_changed.emit(fields)

    @staticmethod
    def _type(edit, text):
        if isinstance(edit, QLineEdit):
            edit.setText(text)
            edit.setModified(True)
        else:
            edit.setPlainText(text)
            edit.document().setModified(True)

    def _clear(self, edit):
        self._type(edit, "")
        edit.setPlaceholderText("(will be removed)")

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
        self._apply(self.books, changes)
        super().accept()


class ListDialog(QDialog):
    """Changes a list of fields or columns. The result is in self.fields."""

    title = noun = note = ""
    source = "Tag"
    kinds, fixed = KINDS, []        # fixed ones can be renamed and moved, but not removed
    defaults = staticmethod(default_fields)

    def __init__(self, fields, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.title)
        self.fields = [replace(field) for field in fields]
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Display name", self.source, "Type"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.up, self.down = QPushButton("Move up"), QPushButton("Move down")
        self.add_button = QPushButton(f"Add {self.noun}")
        self.remove_button = QPushButton(f"Remove {self.noun}")
        self.up.clicked.connect(lambda: self.move(-1))
        self.down.clicked.connect(lambda: self.move(1))
        self.remove_button.clicked.connect(self.remove)
        self._set_up_adding()
        side = QVBoxLayout()
        for button in (self.add_button, self.remove_button, self.up, self.down):
            button.setAutoDefault(False)
            side.addWidget(button)
        side.addStretch()
        middle = QHBoxLayout()
        middle.addWidget(self.table, 1)
        middle.addLayout(side)
        note = QLabel(self.note)
        note.setWordWrap(True)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel
                               | QDialogButtonBox.RestoreDefaults)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        box.button(QDialogButtonBox.RestoreDefaults).clicked.connect(self.restore)
        layout = QVBoxLayout(self)
        layout.addLayout(middle, 1)
        layout.addWidget(note)
        layout.addWidget(box)
        self.resize(620, 520)
        self._show(0)

    def _set_up_adding(self):
        self.add_button.clicked.connect(lambda: self.add())

    def _show(self, selected):
        self.table.setRowCount(0)
        for row, field in enumerate(self.fields):
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(field.label))
            tag = QTableWidgetItem(f"({self._info_label(field)})" if field.is_info
                                   else field.tag)
            kind = QComboBox()
            for label, value in self.kinds:
                kind.addItem(label, value)
            kind.setCurrentIndex(kind.findData(field.kind))
            if field.is_info or field.name in self.fixed:
                tag.setFlags(Qt.ItemIsSelectable)
                kind.setEnabled(False)
            self.table.setItem(row, 1, tag)
            self.table.setCellWidget(row, 2, kind)
        self.table.selectRow(selected)
        self._selection_changed()

    @staticmethod
    def _info_label(field):
        return next(label for label in INFO_KINDS if info_column(label).name == field.name)

    def _read(self):
        self.setFocus()     # finishes a cell that is still being typed in
        for row, field in enumerate(self.fields):
            field.label = self.table.item(row, 0).text().strip()
            field.kind = self.table.cellWidget(row, 2).currentData()
            if not field.is_info and field.name not in self.fixed:
                field.name = name_of(self.table.item(row, 1).text())

    def _selection_changed(self):
        row, last = self.table.currentRow(), len(self.fields) - 1
        self.up.setEnabled(row > 0)
        self.down.setEnabled(0 <= row < last)
        self.remove_button.setEnabled(0 <= row <= last and self.fields[row].name not in self.fixed)

    def add(self, field=None):
        self._read()
        self.fields.append(field or Field("", ""))
        self._show(len(self.fields) - 1)
        self.table.editItem(self.table.item(len(self.fields) - 1, 0))

    def remove(self):
        self._read()
        row = self.table.currentRow()
        del self.fields[row]
        self._show(min(row, len(self.fields) - 1))

    def move(self, step):
        self._read()
        row = self.table.currentRow()
        self.fields.insert(row + step, self.fields.pop(row))
        self._show(row + step)

    def restore(self):
        self.fields = self.defaults()
        self._show(0)

    def accept(self):
        self._read()
        text = problem(self.fields, self.fixed)
        if text:
            QMessageBox.warning(self, self.title, text)
            return
        super().accept()


class FieldsDialog(ListDialog):
    title, noun, fixed = "Customize fields", "field", VOICE_FIELDS
    note = ("This only changes the tag editor. Books keep the tag of a removed field, under Other "
            "tags. The Voice app uses the greyed out tags, so those fields stay.")


class ColumnsDialog(ListDialog):
    title, noun, fixed, kinds = "Customize columns", "column", ["title"], COLUMN_KINDS
    source = "Tag or property"
    defaults = staticmethod(default_columns)
    note = ("This only changes the list of books, not their tags. The type decides how a column is "
            "sorted.")

    def _set_up_adding(self):
        """A column can show a tag or something about the file."""
        self.add_menu = QMenu(self)
        self.add_menu.aboutToShow.connect(self._fill_menu)
        self.add_button.setMenu(self.add_menu)

    def _fill_menu(self):
        self.add_menu.clear()
        self.add_menu.addAction("Tag", lambda: self.add())
        self.add_menu.addSeparator()
        there = {field.name for field in self.fields}
        for label in INFO_KINDS:
            column = info_column(label)
            action = self.add_menu.addAction(label, lambda c=column: self.add(c))
            action.setEnabled(column.name not in there)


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
        # Compressing takes a moment, so wait until the slider rests.
        self.pause = QTimer(self, singleShot=True, interval=250)
        self.pause.timeout.connect(self.update_result)
        self.quality.valueChanged.connect(lambda: self.pause.start())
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

    def accept(self):
        if self.pause.isActive():
            self.update_result()
        super().accept()

    def update_result(self):
        self.pause.stop()
        on = self.compress.isChecked()
        self.slider.setEnabled(on)
        self.quality.setEnabled(on)
        self.data = to_jpeg(self.image, self.quality.value()) if on else self.original
        self.result.setText(f"{self.image.width()} × {self.image.height()} pixels. "
                            f"Before: {_size(self.original)}. Now: {_size(self.data)}.")
        self.preview.setPixmap(QPixmap.fromImage(QImage.fromData(self.data)).scaled(
            self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
