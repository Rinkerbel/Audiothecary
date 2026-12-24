"""The settings of the encoder, the tag editor and the window for a new cover."""

import copy
from dataclasses import replace

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog,
    QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
    QPushButton, QScrollArea, QSlider, QSpinBox, QSplitter, QTableWidget,
    QTableWidgetItem, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from converter.audio import engine
from converter.audio.engine import BANDWIDTHS, FRAME_LENGTHS, MODES, AacSettings, OpusSettings
from converter.books import settings, suggestions
from converter.books.fields import (
    COLUMN_KINDS, INFO_KINDS, KINDS, VOICE_FIELDS, Field, default_columns, default_fields, info_column,
    name_of, problem)
from converter.window.book_info import Value
from converter.window.chapter_editor import ChapterEditor
from converter.window.completer import Suggest
from converter.window.cover_options import CoverOptions
from converter.window.lookup_dialog import Choice, LookupDialog, Online, can_look_up
from converter.window.theme import follow
from converter.window.widgets import (
    DateButton, LongText, MessageBox, NumberBox, OkCancel, Picture, WholeRows, is_number, line_up, wrap)


# ---------------------------------------------------------------- encoder settings

class EncoderDialog(QDialog):
    """Opus or AAC, with their options. The three of Opus that matter most are always visible.

    chosen has the settings of one encoder, and other those of the other one, which are kept as well.
    size(settings) gives a line about the size of the books with these settings.
    """

    NAMES = {"bandwidth": "bandwidth", "vbr": "variable bitrate", "complexity": "complexity",
             "frame_length": "frame length", "packet_loss": "packet loss",
             "dtx": "discontinuous transmission", "disable_phase_inversion": "phase inversion"}

    def __init__(self, chosen, parent=None, size=None, other=None):
        super().__init__(parent)
        self.setWindowTitle("Encoder settings")
        self.size_of = size or (lambda _: "")

        self.encoder = QComboBox()
        self.encoder.addItem("Opus (recommended)", "opus")
        self.encoder.addItem("AAC (plays everywhere)", "aac")
        self.bitrate, self.bitrate_box, self.bitrates, quick = self._bitrates(6, 256, (24, 32, 48, 64))
        self.aac_bitrate, aac_box, self.aac_bitrates, aac_quick = self._bitrates(16, 320, (48, 64, 96, 128))
        self.mode, self.container, self.bandwidth = QComboBox(), QComboBox(), QComboBox()
        for box, choices in ((self.mode, MODES), (self.bandwidth, BANDWIDTHS),
                             (self.container, [(".m4b", "m4b"), (".opus", "opus")])):
            for label, value in choices:
                box.addItem(label, value)
        self.size_text = QLabel()

        top = QGridLayout()
        self._row(top, 0, "Bitrate:", self.bitrate, self.bitrate_box)
        top.addLayout(quick, 1, 1, 1, 2)
        self._hint(top, 2, "Recommended for speech: 32 kbps.")
        self._row(top, 3, "Encoder mode:", self.mode, None,
                  "Auto: switches between Opus's speech and music methods throughout the file.\n\n"
                  "Voice: clearer speech at low bitrates.\n\n"
                  "Music: better for music, weaker for speech at low bitrates.")
        self._hint(top, 4, "Recommended: Voice, for clearer speech at low bitrates.")
        self._row(top, 5, "File type:", self.container, None)
        self._hint(top, 6, "Recommended: .m4b, for the widest tag support. Use .opus for players "
                           "that cannot play Opus in m4b.")

        head, aac, foot = QGridLayout(), QGridLayout(), QGridLayout()
        self._row(head, 0, "Encoder:", self.encoder, None)
        self._hint(head, 1, "AAC is for players that do not know Opus. At 32 kbps, Opus sounds clearly better.")
        self._row(aac, 0, "Bitrate:", self.aac_bitrate, aac_box)
        aac.addLayout(aac_quick, 1, 1, 1, 2)
        self._hint(aac, 2, "Recommended for speech: 64 kbps. The file type is always .m4b.")
        self._row(foot, 0, "Size:", self.size_text, None)
        captions = max(self.fontMetrics().horizontalAdvance(text) for text in ("Encoder mode:", "Bitrate:"))
        for grid in (head, top, aac, foot):
            grid.setColumnMinimumWidth(0, captions)
            grid.setColumnStretch(1, 1)

        self.vbr = QCheckBox("Variable bitrate")
        self.constrained = QCheckBox("Constrain the bitrate")
        self.vbr.toggled.connect(self.constrained.setEnabled)
        self.complexity, complexity_label = self._slider(0, 10, str)
        self.frame, frame_label = self._slider(
            0, len(FRAME_LENGTHS) - 1, lambda i: f"{FRAME_LENGTHS[i]:g} ms")
        self.loss, loss_label = self._slider(0, 100, lambda v: f"{v}%")
        self.dtx = QCheckBox("Discontinuous transmission")
        self.phase = QCheckBox("Disable intensity stereo phase inversion")
        self.advanced = QWidget()
        grid = QGridLayout(self.advanced)
        grid.setContentsMargins(18, 0, 0, 0)
        grid.setColumnStretch(1, 1)
        for row, (caption, widget, value, tip) in enumerate((
                ("Bandwidth:", self.bandwidth, None,
                 "The highest sound frequency that is kept. Lower sounds duller."),
                (None, self.vbr, None,
                 "Uses more data for complex sound and less for simple sound."),
                (None, self.constrained, None,
                 "Limits how far the bitrate can rise for a moment."),
                ("Complexity:", self.complexity, complexity_label,
                 "Higher sounds better but converts slower."),
                ("Frame length:", self.frame, frame_label,
                 "Sound per packet. Shorter means less delay and more overhead."),
                ("Expected packet loss:", self.loss, loss_label,
                 "Adds protection for unreliable network connections."),
                (None, self.dtx, None, "Sends almost no data during silence. Background sound can "
                                       "cut in and out."),
                (None, self.phase, None,
                 "Can help when stereo sounds hollow on a mono speaker."))):
            # The text is below the option, so a tooltip would only repeat it. Screen readers need it here.
            widget.setAccessibleDescription(tip)
            if caption:
                self._row(grid, 2 * row, caption, widget, value)
            else:
                grid.addWidget(widget, 2 * row, 0, 1, 3)
            self._hint(grid, 2 * row + 1, tip, 1 if caption else 0)

        self.fold = QToolButton(text="Advanced", checkable=True, autoRaise=True)
        self.fold.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.fold.toggled.connect(self._unfold)
        self.changes = QLabel()
        self.changes.setForegroundRole(QPalette.PlaceholderText)
        line = QHBoxLayout()
        line.addWidget(self.fold)
        line.addWidget(self.changes, 1)

        buttons = OkCancel(self, lambda: self.show_settings(type(self.settings())()))
        self.restore = buttons.restore

        layout = QVBoxLayout(self)
        self.opus_options, self.aac_options = QWidget(), QWidget()
        inside = QVBoxLayout(self.opus_options)
        inside.addLayout(top)
        inside.addLayout(line)
        inside.addWidget(self.advanced)
        inside.setContentsMargins(0, 0, 0, 0)
        aac.setContentsMargins(0, 0, 0, 0)
        self.aac_options.setLayout(aac)
        layout.addLayout(head)
        layout.addWidget(self.opus_options)
        layout.addWidget(self.aac_options)
        layout.addLayout(foot)
        layout.addStretch()
        layout.addWidget(buttons)
        self.setMinimumWidth(500)
        if other:
            self.show_settings(other)
        self.show_settings(chosen)
        self.fold.setChecked(bool(self.differences(self.NAMES)))
        self._unfold(self.fold.isChecked())
        self.encoder.currentIndexChanged.connect(self._encoder_changed)
        for signal in (self.bitrate.valueChanged, self.aac_bitrate.valueChanged, self.mode.currentIndexChanged,
                       self.container.currentIndexChanged, self.bandwidth.currentIndexChanged,
                       self.vbr.toggled, self.constrained.toggled, self.complexity.valueChanged,
                       self.frame.valueChanged, self.loss.valueChanged, self.dtx.toggled,
                       self.phase.toggled):
            signal.connect(self._changed)
        follow(self, self._color)

    def _bitrates(self, low, high, numbers):
        """A slider, a field and buttons for the same number."""
        slider, box, buttons, quick = QSlider(Qt.Horizontal), QSpinBox(), {}, QHBoxLayout()
        for control in (slider, box):
            control.setRange(low, high)
        box.setSuffix(" kbps")
        slider.valueChanged.connect(box.setValue)
        box.valueChanged.connect(slider.setValue)

        def pick(number):
            slider.setValue(number)
            self._changed()
        for number in numbers:
            button = QPushButton(str(number), checkable=True, autoDefault=False)
            button.setAccessibleName(f"{number} kbps")
            button.clicked.connect(lambda _, n=number: pick(n))
            quick.addWidget(button)
            buttons[number] = button
        quick.addStretch()
        return slider, box, buttons, quick

    def _encoder_changed(self):
        self._show_encoder()
        self._changed()
        QTimer.singleShot(0, self, self.adjustSize)

    def _show_encoder(self):
        aac = self.encoder.currentData() == "aac"
        self.opus_options.setVisible(not aac)
        self.aac_options.setVisible(aac)

    def _unfold(self, on):
        self.fold.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.advanced.setVisible(on)
        if not on:
            QTimer.singleShot(0, self, self.adjustSize)

    def differences(self, names):
        """What is not as in the defaults, as text."""
        now, usual, texts = self.opus(), OpusSettings(), []
        for name in names:
            value = getattr(now, name)
            if value == getattr(usual, name):
                continue
            if name == "bandwidth":
                value = self.bandwidth.currentText()
            elif name == "disable_phase_inversion":
                value = "off"
            elif value is True:
                value = "on"
            elif name == "frame_length":
                value = f"{value:g} ms"
            elif name == "packet_loss":
                value = f"{value}%"
            elif name == "bitrate":
                value = f"{value} kbps"
            texts.append(f"{names[name]} {value}")
        return texts

    def _color(self):
        for button in (*self.bitrates.values(), *self.aac_bitrates.values()):
            usual, palette = self.palette(), QPalette()
            if button.isChecked():      # a pressed button alone is hard to see on a dark background
                palette.setColor(QPalette.Button, usual.color(QPalette.Active, QPalette.Highlight))
                palette.setColor(QPalette.ButtonText,
                                 usual.color(QPalette.Active, QPalette.HighlightedText))
            button.setPalette(palette)

    def _changed(self, *_):
        for slider, buttons in ((self.bitrate, self.bitrates), (self.aac_bitrate, self.aac_bitrates)):
            for number, button in buttons.items():
                button.setChecked(number == slider.value())
        self._color()
        self.size_text.setText(self.size_of(self.settings()) or "No books in the list")
        advanced = self.differences(self.NAMES)
        self.changes.setText("changed: " + ", ".join(advanced) if advanced else "all as usual")
        self.restore.setEnabled(self.settings() != type(self.settings())())

    @staticmethod
    def _hint(grid, row, text, column=1):
        label = QLabel(text, wordWrap=True)
        label.setForegroundRole(QPalette.PlaceholderText)
        label.setIndent(0 if column else 22)
        grid.addWidget(label, row, column, 1, 3 - column)

    @staticmethod
    def _slider(low, high, text):
        slider, label = QSlider(Qt.Horizontal), QLabel()
        slider.setRange(low, high)
        slider.valueChanged.connect(lambda value: label.setText(text(value)))
        label.setText(text(low))
        return slider, label

    @staticmethod
    def _row(grid, row, text, widget, value, tip=""):
        label = QLabel(text)
        for part in filter(None, (label, widget, value)):
            part.setToolTip(wrap(tip) if tip else "")
        grid.addWidget(label, row, 0)
        grid.addWidget(widget, row, 1, 1, 1 if value else 2)
        if value:
            grid.addWidget(value, row, 2)
            value.setMinimumWidth(80)

    def show_settings(self, s):
        """Those of one encoder, which becomes the chosen one."""
        self.encoder.setCurrentIndex(self.encoder.findData(s.codec))
        self._show_encoder()
        if isinstance(s, AacSettings):
            self.aac_bitrate.setValue(s.bitrate)
            self._changed()
            return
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
        self._changed()

    def settings(self):
        """Those of the chosen encoder."""
        return self.aac() if self.encoder.currentData() == "aac" else self.opus()

    def aac(self):
        return AacSettings(self.aac_bitrate.value())

    def opus(self):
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
HINTS = {"GENRE": "Separate several genres with ;", "author": "Separate several names with a comma.",
         "narrator": "Separate several names with a comma."}


def _copy(book):
    """A copy to edit. What editing never changes is shared, because a book can have many files."""
    new = copy.copy(book)
    new.tags = {name: list(values) for name, values in book.tags.items()}
    new.chapters = list(book.chapters)
    return new


class TagEditor(QDialog):
    """Edits one book, or several at once. From one book, Back and Next go through the list.

    OK, Back and Next save the books that are shown. Nothing else changes a book.
    """

    fields_changed = Signal(object)
    saved = Signal(object)      # the books that were just changed

    def __init__(self, books, parent=None, fields=None, lookup=None, start="", in_list=(),
                 tools=None, volumes=(), known=()):
        """start is the name of the field that has the cursor first. in_list has the books to go
        through from a single one, in their order. tools is the ffmpeg to listen with.
        volumes are the last ones of series that may not be in the list, see suggestions.Volumes.
        known are the books whose values are suggested, usually those of in_list."""
        super().__init__(parent)
        self.tools, self.volumes = tools, volumes
        self.lookup = lookup or Online()
        self.books = books      # those that are shown
        single = len(books) == 1
        self.in_list = list(in_list) or books
        self.at = next((n for n, book in enumerate(self.in_list) if book is books[0]), 0)
        self.online = {}        # place in self.books: the Choice of what was found online
        self.shown = fields or default_fields()
        self.known_books, self.suggested = list(known) or self.in_list, {}
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setMinimumHeight(120)
        self.splitter = QSplitter(Qt.Vertical, childrenCollapsible=False)
        self.splitter.setAutoFillBackground(True)       # or the tab shines through in its lower part
        self.splitter.addWidget(self.scroll)
        self._fill({})
        self.chapters = None
        self.tabs = QTabWidget(tabBarAutoHide=True)
        self.tabs.addTab(self.splitter, "Tags")
        self._show_chapters()
        self.note = QLabel()
        self.note.setWordWrap(True)
        self._show_note()
        online = QPushButton("Look up online…")
        online.setAutoDefault(False)
        online.clicked.connect(self.look_up)
        customize = QPushButton("Customize fields…")
        customize.setAutoDefault(False)
        customize.clicked.connect(self.customize)
        self.previous = QPushButton("From series")
        self.previous.setAutoDefault(False)
        self.previous.setToolTip(wrap("Fills the empty fields from another volume of the series"))
        self.previous.setMenu(QMenu(self.previous))
        self.previous.menu().aboutToShow.connect(self._list_volumes)
        box = OkCancel(self)
        self.cancel = box.cancel
        bottom = QHBoxLayout()
        bottom.addWidget(online)
        bottom.addWidget(self.previous)
        bottom.addWidget(customize)
        self.heading = Value()
        self.back, self.next = QPushButton("Back"), QPushButton("Next")
        for button, step, key in ((self.back, -1, "Alt+Left"), (self.next, 1, "Alt+Right")):
            button.setAutoDefault(False)
            button.setFocusPolicy(Qt.TabFocus)      # a click leaves the cursor in its field
            button.setToolTip(wrap(f"Saves this book ({key})"))
            bottom.addWidget(button)
            button.setVisible(single)
            if single:
                button.clicked.connect(lambda _, s=step: self.go_to(self.at + s))
                QShortcut(QKeySequence(key), self, activated=button.click)
        bottom.addWidget(box)
        outer = QVBoxLayout(self)
        outer.addWidget(self.heading)
        self.heading.setVisible(single)
        self._show_place()
        outer.addWidget(self.tabs, 1)
        outer.addWidget(self.note)
        outer.addLayout(bottom)
        self.resize(800, min(820, self.screen().availableGeometry().height() * 9 // 10))
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setSizes([520, 170])
        settings.keep_size(self, "tag_editor", dividers=self.splitter)
        if start in ("chapters", "listen") and self.chapters:
            self.tabs.setCurrentIndex(1)
            if start == "listen":
                QTimer.singleShot(0, self.chapters, self.chapters.find_by_listening)
        if start in self.fields:
            self.fields[start].setFocus()
            QTimer.singleShot(0, self, lambda: self.scroll.ensureWidgetVisible(self.fields[start]))

    def _fill(self, typed):
        """Build the form. typed holds what was changed already, as tag or field: text."""
        form = QFormLayout()
        self.fields, self.start = {}, {}
        for field in self.shown:
            values = {book.get(field.name) for book in self.books}
            text = values.pop() if len(values) == 1 else None
            if field.kind == "long" or "\n" in (text or ""):
                shown = LongText(text or "", field.tag)
                edit = shown.edit
            else:
                shown = edit = QLineEdit(text or "")
            if field.kind == "number" and isinstance(edit, QLineEdit):
                shown = NumberBox(text or "")
                edit = shown.lineEdit()
            self.fields[field.name], self.start[field.name] = edit, self._text(edit)
            if field.name in suggestions.FIELDS and isinstance(edit, QLineEdit):
                Suggest(edit, self._known(field.name), field.name == "GENRE")
            row = QHBoxLayout()
            row.addWidget(shown, 1)
            if isinstance(shown, NumberBox) and not is_number(text or ""):
                row.addWidget(QLabel("Not a plain number. It stays unless you change it."))
            if field.kind == "date" and isinstance(edit, QLineEdit):
                row.addWidget(DateButton(edit))
            if text is None:
                edit.setPlaceholderText(DIFFERENT)
                clear = QPushButton("Clear")
                clear.setAutoDefault(False)
                clear.setToolTip(wrap("Removes this tag from all selected books"))
                clear.clicked.connect(lambda _, e=edit: self._clear(e))
                row.addWidget(clear)
            if field.name in typed:
                self._type(edit, typed[field.name])
            caption = QLabel(field.label + ":")
            for widget in (caption, edit):
                widget.setToolTip(wrap(HINTS.get(field.name, "")))
            form.addRow(caption, row)

        self.others = QTableWidget(0, 2)
        self.others.setHorizontalHeaderLabels(["Tag", "Value"])
        self.others.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        line_up(self.others)
        self.others.setColumnWidth(0, 200)
        self.others.verticalHeader().hide()
        self.others.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.others.setItemDelegate(WholeRows(self.others))
        self.others.setMinimumHeight(70)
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

        inside, lower = QWidget(), QWidget()
        layout = QVBoxLayout(inside)
        layout.addLayout(form)
        layout.addStretch()
        self.scroll.setWidget(inside)
        layout = QVBoxLayout(lower)
        layout.setContentsMargins(9, 0, 9, 0)
        layout.addLayout(buttons)
        layout.addWidget(self.others, 1)
        sizes = self.splitter.sizes()
        if self.splitter.count() > 1:
            old = self.splitter.widget(1)
            old.setParent(None)
            old.deleteLater()
        self.splitter.addWidget(lower)
        self.splitter.setSizes(sizes)

    # ---- what other books have

    def _known(self, name):
        """The values to suggest. They are collected once, because Back and Next build the form again."""
        if name not in self.suggested:
            self.suggested[name] = suggestions.values(name, self.known_books)
        return self.suggested[name]

    def _list_volumes(self):
        """Look when it is asked for, with what was typed until then."""
        menu = self.previous.menu()
        menu.clear()
        found = suggestions.volumes(self._with_changes()[0], [
            book for book in self.known_books if not any(book is ours for ours in self.books)], self.volumes)
        for volume in found[:12]:
            part = f" {volume['part']}" if volume["part"] else ""
            text = f"{volume['series']}{part}: {volume['title']}".replace("&", "&&")
            menu.addAction(text, lambda v=volume: self.continue_from(v))
        if not found:
            menu.addAction("No other volume is known").setEnabled(False)

    def continue_from(self, volume):
        present = {"title": self._with_changes()[0].title}
        for name in [*suggestions.FROM_VOLUME, "part"]:
            edit = self.fields.get(name)
            different = edit is not None and edit.placeholderText() == DIFFERENT and not self._text(edit)
            present[name] = DIFFERENT if different else self._with_changes()[0].get(name)
        found = suggestions.continued(volume, present)
        if len(self.books) > 1:
            found.pop("part", None)
        self._fill({**dict(self.changes()), **found})

    # ---- one book after the other

    def _show_place(self):
        if len(self.books) > 1:
            self.setWindowTitle(f"Edit {len(self.books)} books")
            return
        book, count = self.books[0], len(self.in_list)
        title = book.title or book.path.name
        self.setWindowTitle(f"Edit book: {title}")
        self.heading.show_text(f"Book {self.at + 1} of {count}: {title}")
        self.back.setEnabled(self.at > 0)
        self.next.setEnabled(self.at + 1 < count)
        self.cancel.setToolTip(wrap("Discards the changes to this book. The books before it are saved."
                                    if count > 1 else ""))

    def _show_chapters(self):
        """The tab with the chapters, which only a single book has."""
        if self.chapters:
            room = self.tabs.widget(1)
            self.tabs.removeTab(1)
            self.chapters.stop()
            room.deleteLater()      # with the editor in it
            self.chapters = None
        if len(self.books) == 1:
            self.chapters = ChapterEditor(self.books[0], self.tools, self.lookup.sources.values())
            self.chapters.changed.connect(self._count_chapters)
            room = QScrollArea(widgetResizable=True)        # for a low screen
            room.setFrameShape(QScrollArea.NoFrame)
            room.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            room.setWidget(self.chapters)
            room.setMinimumWidth(self.chapters.minimumSizeHint().width())
            self.tabs.addTab(room, "")
            self._count_chapters()

    def go_to(self, number):
        """Save this book and show another one, unless something here cannot be saved."""
        if len(self.books) > 1 or not 0 <= number < len(self.in_list):
            return
        focus = next((name for name, edit in self.fields.items() if edit.hasFocus()), "")
        place = self.scroll.verticalScrollBar().value()
        in_table = self.others.hasFocus(), bool(self.chapters and self.chapters.table.hasFocus())
        if not self._save():
            return
        tab = self.tabs.currentIndex()
        self.setUpdatesEnabled(False)
        self.at, self.online, self.books = number, {}, [self.in_list[number]]
        self._fill({})
        self._show_chapters()
        self.tabs.setCurrentIndex(tab)
        self._show_place()
        self._show_note()
        inside = self.scroll.widget()
        inside.show()
        inside.layout().activate()
        self.scroll.verticalScrollBar().setValue(place)
        if focus in self.fields:
            edit = self.fields[focus]
            edit.setFocus()
            if isinstance(edit, QLineEdit):
                edit.selectAll()        # so that typing replaces it
        elif in_table[0]:
            self.others.setFocus()
        elif in_table[1] and self.chapters:
            self.chapters.table.setFocus()
        self.setUpdatesEnabled(True)

    def _is_changed(self):
        return bool(self.changes() or self.online or self.chapters and self.chapters.is_changed)

    def _save(self):
        """Put the changes into the books that are shown, or say why that is not possible."""
        self.setFocus()     # finishes a cell that is still being typed in
        changes = self.changes()
        for name, _ in changes:
            if engine.is_reserved(name) or "=" in name:
                MessageBox.warning(self, "Tags", f"{name} cannot be used as a tag. "
                                                  "Choose another name.")
                return False
        if self.chapters and (text := self.chapters.problem()):
            self.tabs.setCurrentIndex(1)
            MessageBox.warning(self, "Chapters", text)
            return False
        if self._is_changed():
            self._apply(self.books, changes)
            self.saved.emit(self.books)
        return True

    def _count_chapters(self):
        self.tabs.setTabText(1, f"Chapters ({len(self.chapters.chapters)})")

    def _show_note(self):
        """Says what OK saves that is not in the fields. Without that, the line is not there."""
        text = ""
        extra = {"cover": any(c.cover is not None for c in self.online.values()),
                 "chapters": any(c.chapters for c in self.online.values())}
        if len(self.books) > 1 and self.online:
            text = f"OK also saves what was found online for {len(self.online)} of these books."
        elif any(extra.values()):
            text = f"OK also saves the new {' and '.join(n for n, new in extra.items() if new)}."
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def _with_changes(self):
        """Copies of the books with everything that OK would save."""
        books = [_copy(book) for book in self.books]
        self._apply(books, self.changes())
        return books

    def _apply(self, books, changes):
        for number, book in enumerate(books):
            choice = self.online.get(number, Choice())
            for name, text in [*choice.values.items(), *changes]:
                book.set(name, text)
            if choice.cover is not None:
                book.set_cover(choice.cover)
            if self.chapters:
                self.chapters.apply(book)       # also what was found online
            elif choice.chapters:
                choice.use_chapters(book)

    def look_up(self):
        self.setFocus()     # finishes a cell that is still being typed in
        if not can_look_up(self.lookup, self):
            return
        dialog = LookupDialog(self._with_changes(), self.shown, self.lookup, self)
        if dialog.exec():
            self.use_found(dialog.chosen)

    def use_found(self, chosen):
        for number, choice in chosen.items():
            before = self.online.get(number, Choice())
            values = {**before.values, **choice.values}
            if len(self.books) == 1:
                # Show them in the fields, where they can still be changed.
                self._fill({**dict(self.changes()), **values})
                values = {}
                if choice.starts:
                    self.chapters.show_found(list(zip(choice.starts, choice.chapters)), choice.exact_starts)
                elif choice.chapters:
                    self.chapters.set_names(choice.chapters)
            new = choice if choice.chapters else before
            self.online[number] = Choice(
                values, before.cover if choice.cover is None else choice.cover,
                new.chapters, new.starts, new.exact_starts)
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
    def _text(edit):
        return edit.text() if isinstance(edit, QLineEdit) else edit.toPlainText()

    @staticmethod
    def _type(edit, text):
        edit.setText(text) if isinstance(edit, QLineEdit) else edit.setPlainText(text)
        # Also if it is the text that was there: an empty one clears the tag of several books.
        edit.setProperty("typed", True)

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
            # Not isModified(), because Enter in a number field sets that back.
            if self._text(edit) != self.start[name] or edit.property("typed"):
                found.append((name, self._text(edit).strip()))
        found += [(name, "") for name in self.removed if name in self.before]
        for row in range(self.others.rowCount()):
            name = self.others.item(row, 0).text().strip().upper()
            text = self.others.item(row, 1).text()
            if name and text != self.before.get(name, ""):
                found.append((name, text))
        return found

    def accept(self):
        if self._save():
            super().accept()

    def done(self, result):
        if self.chapters:
            self.chapters.stop()
        super().done(result)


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
        line_up(self.table)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setItemDelegate(WholeRows(self.table))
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
        box = OkCancel(self, self.restore)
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
            MessageBox.warning(self, self.title, text)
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

class CoverDialog(QDialog):
    """Shows a new cover and offers to convert it. The result is in self.data."""

    def __init__(self, original, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Cover")
        self.data = original
        self.preview = Picture()
        self.preview.setMinimumSize(280, 280)
        self.options = CoverOptions()
        self.options.changed.connect(lambda: self.preview.show_picture(self.options.data))
        self.options.show_original(original)
        box = OkCancel(self)
        layout = QVBoxLayout(self)
        layout.addWidget(self.preview, 1)
        layout.addWidget(self.options)
        layout.addWidget(box)
        self.resize(420, 520)
        settings.keep_size(self, "cover")

    def accept(self):
        self.data = self.options.result()
        super().accept()
