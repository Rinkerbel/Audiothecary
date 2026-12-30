"""The settings of the encoder, the tag editor and the window for a new cover."""

import copy
import time
from contextlib import contextmanager
from dataclasses import dataclass, field as entry, replace

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
    QPushButton, QScrollArea, QSlider, QSpinBox, QSplitter, QTableWidget,
    QTableWidgetItem, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from converter import journal
from converter.audio import engine
from converter.audio.engine import AAC_CUTOFFS, BANDWIDTHS, FRAME_LENGTHS, MODES, AacSettings, OpusSettings
from converter.books import settings, suggestions
from converter.books.fields import (
    COLUMN_KINDS, INFO_KINDS, KINDS, PLAYER_FIELDS, Field, default_columns, default_fields, info_column,
    name_of, problem)
from converter.window.book_info import Value
from converter.window.chapter_editor import ChapterEditor
from converter.window.completer import Suggest
from converter.window.cover_options import CoverOptions
from converter.window.lookup_dialog import Choice, LookupDialog, Online, can_look_up
from converter.window.theme import follow
from converter.window.undo_buttons import UndoButtons
from converter.window.widgets import (
    DateButton, LongText, MessageBox, NumberBox, OkCancel, Picture, WholeRows, is_number, line_up, wrap)


# ---------------------------------------------------------------- encoder settings

class _Hint(QLabel):
    """A text on as many lines as it needs. A window can be made too low for a usual one, which is cut off then."""

    def __init__(self, text):
        super().__init__(text, wordWrap=True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setMinimumHeight(self.heightForWidth(self.width()))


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
        self.cutoff = QComboBox()
        for limit in AAC_CUTOFFS:
            self.cutoff.addItem(f"{limit // 1000} kHz" if limit else "Automatic", limit)
        self.size_text = QLabel()

        top = QGridLayout()
        self._row(top, 0, "Bitrate:", self.bitrate, self.bitrate_box)
        top.addLayout(quick, 1, 1, 1, 2)
        self._hint(top, 2, "Recommended for speech: 32 kbps.")
        self._row(top, 3, "Encoder mode:", self.mode, None,
                  "Auto: switches between Opus's speech and music methods throughout the file.\n\n"
                  "Voice: for speech, which is clearer at low bitrates.\n\n"
                  "Music: better for music, weaker for speech at low bitrates.")
        self._hint(top, 4, "Recommended: Voice. It is meant for speech.")
        self._row(top, 5, "File type:", self.container, None)
        self._hint(top, 6, "Recommended: .m4b, for the widest tag support. Use .opus for players "
                           "that cannot play Opus in m4b.")

        head, aac, foot = QGridLayout(), QGridLayout(), QGridLayout()
        self._row(head, 0, "Encoder:", self.encoder, None)
        self._hint(head, 1, "AAC is for players that do not know Opus. It is AAC-LC, the usual kind. At 32 kbps, Opus sounds clearly better.")
        self._row(aac, 0, "Bitrate:", self.aac_bitrate, aac_box)
        aac.addLayout(aac_quick, 1, 1, 1, 2)
        self._hint(aac, 2, "Recommended for speech: 64 kbps. The file type is always .m4b.")
        about = "Lower leaves more of the bitrate for the voice, but sounds duller. Useful at 48 kbps or less."
        self.cutoff.setAccessibleDescription(about)
        self._row(aac, 3, "Maximum bandwidth:", self.cutoff, None)
        self._hint(aac, 4, about)
        self._row(foot, 0, "Size:", self.size_text, None)
        captions = max(self.fontMetrics().horizontalAdvance(text) for text in ("Encoder mode:", "Maximum bandwidth:"))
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
        self.setMinimumWidth(570)         # most texts on one line, so that all of it fits on a low screen
        if other:
            self.show_settings(other)
        self.show_settings(chosen)
        self.fold.setChecked(bool(self.differences(self.NAMES)))
        self._unfold(self.fold.isChecked())
        self.encoder.currentIndexChanged.connect(self._encoder_changed)
        for signal in (self.bitrate.valueChanged, self.aac_bitrate.valueChanged, self.cutoff.currentIndexChanged, self.mode.currentIndexChanged,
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
        label = _Hint(text)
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
            self.cutoff.setCurrentIndex(max(0, self.cutoff.findData(s.cutoff)))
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
        return AacSettings(self.aac_bitrate.value(), self.cutoff.currentData())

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
ADD_GENRE = "+GENRE"      # the field for genres that every book gets besides its own. No tag has this name.
HINTS = {"GENRE": "Separate several genres with ;", "author": "Separate several names with a comma.",
         "narrator": "Separate several names with a comma."}


def _copy(book):
    """A copy to edit. What editing never changes is shared, because a book can have many files."""
    new = copy.copy(book)
    new.tags = {name: list(values) for name, values in book.tags.items()}
    new.chapters = list(book.chapters)
    return new


PAUSE = 1.5         # seconds without typing, then more of it is a step of its own


@dataclass(frozen=True)
class Form:
    """What was typed on the page with the tags. Only what is not as in the books, so it also fits other fields."""
    changed: dict = entry(default_factory=dict)     # tag or field: (text, whether it counts even if it is the same),
                                                    # or None for a tag that was removed
    added: tuple = ()                               # (tag, text, whether the tag cannot be changed)
    online: dict = entry(default_factory=dict)      # see TagEditor.online


@dataclass
class Done:
    """A step in the tag editor."""
    what: str
    before: Form
    after: Form
    chapters: int = 0       # how many steps of the chapter editor belong to it
    key: object = None      # the field in which the typing may go on


@dataclass
class Kept:
    """A book that was shown before in the same window, so that its steps can still be undone."""
    base: object            # a copy from before the first change, which the steps are about
    form: Form              # as it was saved
    done: list
    undone: list
    chapters: dict          # see ChapterEditor.kept
    saved: tuple            # what the book had then. If it is different now, the steps do not fit any more


def _tags_of(book):
    return {name: list(values) for name, values in book.tags.items()}, book.new_cover


class _Keys(QObject):
    """Undo and redo for the whole window. Otherwise, the field with the cursor takes the keys for itself."""

    def eventFilter(self, thing, event):
        if event.type() not in (QEvent.ShortcutOverride, QEvent.KeyPress):
            return False
        back = event.matches(QKeySequence.Undo)
        if not back and not event.matches(QKeySequence.Redo) and event.keyCombination().toCombined() not in (
                (Qt.CTRL | Qt.Key_Y).toCombined(), (Qt.CTRL | Qt.SHIFT | Qt.Key_Z).toCombined()):
            return False
        event.accept()
        if event.type() == QEvent.KeyPress:
            if thing.isWindow():        # the suggestions
                thing.hide()
            self.parent().undo(not back)
        return True


def _called(label):
    """The name of a field inside of a sentence."""
    return label if label[:2].isupper() else label[:1].lower() + label[1:]


def _end_of_change(old, new):
    """Where the cursor belongs after one text became the other."""
    same = 0
    while same < min(len(old), len(new)) and old[-1 - same] == new[-1 - same]:
        same += 1
    return len(new) - same


class TagEditor(QDialog):
    """Edits one book, or several at once. From one book, Back and Next go through the list.

    OK, Back and Next save the books that are shown. Nothing else changes a book.
    """

    fields_changed = Signal(object)
    saved = Signal(object)      # the books that were just changed
    when_drawn = None           # what to do once the window can be seen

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
        self.saved_others = 0   # how many other books got something from the online lookup
        self.online = {}        # place in self.books: the Choice of what was found online
        self.kept, self.bases, self.saved_form = {}, [_copy(books[0])] if single else books, None     # see _bring_back
        self.shown = fields or default_fields()
        self.known_books, self.suggested = list(known) or self.in_list, {}
        self.described = {}     # what previous volumes are looked for in, by the id of the book
        # The steps of both pages, in the order in which they were done.
        self.done_steps, self.undone_steps, self.now, self.busy = [], [], Form(), 0
        self.chapter_steps, self.typed_at, self.by_hand = None, 0, False
        self.keys = _Keys(self)
        QApplication.instance().focusChanged.connect(self._watch)
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setMinimumHeight(120)
        self.splitter = QSplitter(Qt.Vertical, childrenCollapsible=False)
        self.splitter.setAutoFillBackground(True)       # or the tab shines through in its lower part
        self.splitter.addWidget(self.scroll)
        self._fill()
        self.chapters = None
        self.arrows = UndoButtons(self._steps, at_end=True)
        self.arrows.said.setFixedWidth(280)     # the corner of the tabs only looks at the size hint
        self.arrows.asked.connect(self.undo)
        for keys, redo in (("Ctrl+Z", False), ("Ctrl+Y", True), ("Ctrl+Shift+Z", True)):
            QShortcut(QKeySequence(keys), self, activated=lambda redo=redo: self.undo(redo))
        self.tabs = QTabWidget()
        self.tabs.setCornerWidget(self.arrows, Qt.TopRightCorner)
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
        self.previous = QPushButton("Fill from previous")
        self.previous.setAutoDefault(False)
        self.previous.clicked.connect(self.fill_from_previous)
        self.looking = QTimer(self, singleShot=True, interval=300)
        self.looking.timeout.connect(self._find_previous)
        for button in (self.previous, customize):       # nothing moves when the page changes
            policy = button.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            button.setSizePolicy(policy)
            self.tabs.currentChanged.connect(lambda page, button=button: button.setVisible(page == 0))
        self._start_over()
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
            if not single:
                button.hide()
            else:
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
        if start in ("chapters", "listen", "snap") and self.chapters:
            self.tabs.setCurrentIndex(1)
            if start == "chapters":
                self.chapters.show_odd()
            elif start == "listen":
                self.when_drawn = self.chapters.find_by_listening
            elif start == "snap" and self.chapters.fit_button.isEnabled():
                self.when_drawn = self.chapters.fit
        if start in self.fields:
            self.fields[start].setFocus()
            QTimer.singleShot(0, self, lambda: self.scroll.ensureWidgetVisible(self.fields[start]))

    def paintEvent(self, event):
        super().paintEvent(event)
        if then := self.when_drawn:     # a window that opens before this one is drawn leaves it white until then
            self.when_drawn = None
            QTimer.singleShot(0, self.chapters, then)

    def _fill(self):
        """Build the form with what the books have."""
        form = QFormLayout()
        self.fields, self.start, self.differing = {}, {}, set()
        for field in self.shown:
            values = {book.get(field.name) for book in self.bases}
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
            if isinstance(edit, QLineEdit):
                edit.textEdited.connect(self._by_hand)
            edit.textChanged.connect(lambda *_, f=field, e=edit: self._field_changed(f, e))
            if field.name in suggestions.FIELDS and isinstance(edit, QLineEdit):
                Suggest(edit, self._known(field.name), field.name == "GENRE")
            row = QHBoxLayout()
            row.addWidget(shown, 1)
            if isinstance(shown, NumberBox) and not is_number(text or ""):
                row.addWidget(QLabel("Not a plain number. It stays unless you change it."))
            if field.kind == "date" and isinstance(edit, QLineEdit):
                row.addWidget(DateButton(edit))
            if text is None:
                self.differing.add(field.name)
                edit.setPlaceholderText(DIFFERENT)
                clear = QPushButton("Clear")
                clear.setAutoDefault(False)
                clear.clicked.connect(lambda _, e=edit: self._clear(e))
                row.addWidget(clear)
            caption = QLabel(field.label + ":")
            for widget in (caption, edit):
                widget.setToolTip(wrap("\n".join(filter(None, (HINTS.get(field.name), self._saved_as(field))))))
            form.addRow(caption, row)
            if text is None and field.name == "GENRE":
                self._put_adding_genres(form)

        self.others = QTableWidget(0, 2)
        self.others.setHorizontalHeaderLabels(["Tag", "Value"])
        self.others.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        line_up(self.others)
        self.others.setColumnWidth(0, 200)
        self.others.verticalHeader().hide()
        self.others.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.others.setItemDelegate(WholeRows(self.others))
        self.others.setMinimumHeight(70)
        self.before = {}
        taken = {field.tag for field in self.shown} | {field.name for field in self.shown}
        taken |= {book.tag_of(field.name) for book in self.bases for field in self.shown}
        names = {n for book in self.bases for n in book.tags}
        for name in sorted(names - taken):
            values = {book.get(name) for book in self.bases}
            self.before[name] = values.pop() if len(values) == 1 else DIFFERENT
            self._put_row(name, self.before[name], True)
        self.others.itemChanged.connect(self._row_changed)
        add, remove = QPushButton("Add tag"), QPushButton("Remove tag")
        for button in (add, remove):
            button.setAutoDefault(False)
        add.clicked.connect(self.add_tag)
        remove.clicked.connect(self.remove_tags)
        # Not while a cell is edited, because then its field has the cursor.
        QShortcut(QKeySequence(Qt.Key_Delete), self.others, activated=self.remove_tags, context=Qt.WidgetShortcut)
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

    def _put_adding_genres(self, form):
        """A line below genres that differ, because what is typed in their own field replaces them."""
        field, edit = Field("Add genre", ADD_GENRE), QLineEdit()
        edit.setPlaceholderText("Every book keeps its own genres")
        edit.textEdited.connect(self._by_hand)
        edit.textChanged.connect(lambda *_: self._field_changed(field, edit))
        Suggest(edit, self._known("GENRE"), True)
        self.fields[ADD_GENRE], self.start[ADD_GENRE] = edit, ""
        caption = QLabel(field.label + ":")
        for widget in (caption, edit):
            widget.setToolTip(wrap("Every selected book gets this genre besides its own. " + HINTS["GENRE"]))
        form.addRow(caption, edit)

    def _saved_as(self, field):
        """The tag of a field, which has other names in the two kinds of files."""
        tags = {book.tag_of(field.tag) for book in self.books}
        # What a whole date is in is worked out when the file is written.
        tag = tags.pop() if len(tags) == 1 and field.tag != "DATE" else field.tag
        opus, m4b = engine.written_as(tag)
        return f"Saved as {opus}" if opus == m4b else f"Saved as {opus}, in .m4b files as {m4b}"

    # ---- undo and redo

    def _watch(self, _, now):
        """What gets the cursor in this window must not take the keys for undo and redo."""
        if now is not None and self.isAncestorOf(now):
            now.installEventFilter(self.keys)
            if isinstance(now, QLineEdit) and now.completer():
                now.completer().popup().installEventFilter(self.keys)

    def _steps(self, redo):
        """What can be undone or redone, the newest first."""
        return [self._called_step(step) for step in reversed((self.undone_steps if redo else self.done_steps)[-15:])]

    def _called_step(self, step):
        """With what was typed, such as "title: The Long Winter"."""
        if not step.key:
            return step.what
        name = step.key[0]
        text, typed = step.after.changed.get(name) or (self.start.get(name, self.before.get(name, "")), False)
        if not text and not typed and name in self.differing:
            return step.what        # every book has its own again
        return f"{step.what}: {journal.short(text, 40)}" if text.strip() else f"{step.what} removed"

    def _form(self):
        changed, there, added = {}, set(), []
        for name, edit in self.fields.items():
            text, typed = self._text(edit), bool(edit.property("typed"))
            if typed or text != self.start[name]:
                changed[name] = text, typed
        for name, text, own in self._rows():
            if own is None:
                there.add(name)
                if text != self.before[name]:
                    changed[name] = text, False
            else:
                added.append((name, text, own))
        changed |= {name: None for name in self.before if name not in there}
        return Form(changed, tuple(added), dict(self.online))

    def _add_step(self, step):
        self.now = step.after
        self.looking.start()
        if step.before == step.after and not step.chapters:
            return
        self.done_steps.append(step)
        self.undone_steps.clear()
        self.arrows.refresh()
        journal.say(f"Edit window, {self._about()}: {step.what}", True)

    def _about(self):
        return journal.listed([book.title or book.path.name for book in self.books], 3)

    @contextmanager
    def _as_one(self, what):
        """Everything in here is one step, also what changes the chapters."""
        before, self.chapter_steps = self.now, 0
        self.busy += 1
        try:
            yield
        finally:
            self.busy -= 1
            steps, self.chapter_steps = self.chapter_steps, None
            self._add_step(Done(what, before, self._form(), steps))

    def _chapters_stepped(self, what):
        if self.chapter_steps is None:
            self._add_step(Done(_called(what), self.now, self.now, 1))
        else:
            self.chapter_steps += 1

    def _by_hand(self, *_):
        self.by_hand = True     # and not a date that was picked, or a click on the arrows of a number

    def _field_changed(self, field, edit):
        by_hand, self.by_hand = self.by_hand or not isinstance(edit, QLineEdit), False
        if self.busy:
            return
        key, now, last = (field.name, by_hand), self._form(), self.done_steps[-1] if self.done_steps else None
        if last and last.key == key and time.monotonic() - self.typed_at < PAUSE:
            last.after = self.now = now
            if last.before == last.after:       # typed and taken away again
                self.done_steps.pop()
                self.arrows.refresh()
            self.looking.start()
        else:
            self._add_step(Done(_called(field.label), self.now, now, key=key))
        self.typed_at = time.monotonic()

    def _row_changed(self, item):
        if not self.busy:
            name = self.others.item(item.row(), 0).text().strip().upper()
            text = self.others.item(item.row(), 1)
            text = journal.short(text.text() if text else "", 40)
            self._add_step(Done((f"tag {name}" if name else "new tag") + (f": {text}" if text else ""),
                                self.now, self._form()))

    def _finish_cell(self):
        """What is still being typed in a cell counts too, so it is what is undone first."""
        for table in (self.others, self.chapters.table if self.chapters else None):
            if table and table.state() == QAbstractItemView.EditingState:
                self.setFocus()

    def undo(self, redo=False, count=1):
        """Steps back or forth again, on the page where they happened. Only for the books that are shown."""
        self._finish_cell()
        said = []
        while len(said) < count and (source := self.undone_steps if redo else self.done_steps):
            step = source[-1]
            if step.chapters and self.chapters.work.busy:
                self.arrows.tell("Wait until the chapters are ready")
                return
            source.pop()
            (self.done_steps if redo else self.undone_steps).append(step)
            if step.chapters:
                self.tabs.setCurrentIndex(1)
                for _ in range(step.chapters):
                    self.chapters.go_on() if redo else self.chapters.go_back()
            self.now = step.after if redo else step.before
            if step.before != step.after:
                self._go_to_form(self.now)
            said.append(self._called_step(step))
        self.typed_at = 0
        self.now = self._form()
        self.looking.start()
        self.arrows.refresh()
        self.arrows.told(redo, said)
        if said:
            journal.say(f"Edit window, {self._about()}: {'redone' if redo else 'undone'}: {', '.join(said)}", True)

    def _go_to_form(self, form):
        """Show it, with the cursor where something is different."""
        edit, row = self._show_form(form)
        if edit is not None or row is not None:
            self.tabs.setCurrentIndex(0)
        if edit is not None:
            edit.setFocus()
            self.scroll.ensureWidgetVisible(edit)
        elif row is not None:
            self.others.setFocus()
            row = min(row, self.others.rowCount() - 1)
            if row >= 0:
                self.others.setCurrentCell(row, 1)
                self.others.scrollToItem(self.others.item(row, 1))

    def _show_form(self, form):
        """Only touches what is different. Gives the first field and the first row that are, or None."""
        self.busy += 1
        fields, others = {}, dict.fromkeys(self.before, "")
        others |= self.before
        added = []
        for name, value in form.changed.items():
            text, typed = value or ("", True)
            if name in self.fields:
                fields[name] = text, typed
            elif name == ADD_GENRE:     # the field for the genres is not shown any more
                continue
            elif name not in self.before:       # it had a field when that was typed
                added += [(name, text, True)] if text else []
            elif typed and not text:
                del others[name]
            else:
                others[name] = text
        for name, text, fixed in form.added:
            if name in self.fields and text:    # it has a field now
                fields[name] = text, True
            else:
                added.append((name, text, fixed))
        first = None
        for name, edit in self.fields.items():
            text, typed = fields.get(name, (self.start[name], False))
            if text != self._text(edit) or typed != bool(edit.property("typed")):
                self._put(edit, text, typed)
                first = first if first is not None else edit
        now, wanted = self._rows(), [*((name, text, None) for name, text in others.items()), *added]
        place = None
        if now != wanted:
            place = next((n for n, (a, b) in enumerate(zip(now, wanted)) if a != b), min(len(now), len(wanted)))
            if [(name, own) for name, _, own in now] == [(name, own) for name, _, own in wanted]:
                for row, (_, text, _) in enumerate(wanted):
                    if self.others.item(row, 1).text() != text:
                        self.others.item(row, 1).setText(text)
            else:
                self.others.setRowCount(0)
                for name, text, own in wanted:
                    self._put_row(name, text, own is None, bool(own))
        self.online = dict(form.online)
        self.busy -= 1
        if hasattr(self, "note"):
            self._show_note()
        return first, place

    # ---- what other books have

    def _known(self, name):
        """The values to suggest. They are collected once, because Back and Next build the form again."""
        if name not in self.suggested:
            self.suggested[name] = suggestions.values(name, self.known_books)
        return self.suggested[name]

    def _others(self):
        """The other books that have a series, as suggestions.previous() wants them."""
        ours = {id(book) for book in self.books}
        for book in self.known_books:
            if id(book) not in self.described:
                self.described[id(book)] = suggestions.described(book) if book.series else None
        return [found for book in self.known_books if id(book) not in ours and (found := self.described[id(book)])]

    def _find_previous(self):
        """The volume before this book, with what was typed until now. For several books, it has to be the same one."""
        others, found = self._others(), []
        for book in self._with_changes():
            volume = suggestions.previous(book, others, self.volumes)
            if volume is None or found and volume != found[0]:
                found = []
                break
            found.append(volume)
        volume = found[0] if found else None
        self.previous.setEnabled(volume is not None)
        self.previous.setToolTip(wrap(
            f"Fills the empty fields from {f'{volume['series']} {volume['part']}'.strip()}: {volume['title']}"
            if volume else "No earlier volume of this series is known"))
        return volume

    def fill_from_previous(self):
        self._finish_cell()
        volume, book = self._find_previous(), self._with_changes()[0]
        if volume is None:
            return
        present = {"title": book.title}
        for name in [*suggestions.FROM_VOLUME, "part"]:
            edit = self.fields.get(name)
            different = name in self.differing and not self._text(edit)
            present[name] = DIFFERENT if different else book.get(name)
        found = suggestions.continued(volume, present, self._others())
        if len(self.books) > 1:
            found.pop("part", None)
        if not found:
            self.arrows.tell("No field is empty")
            return
        with self._as_one("filled from the previous volume"):
            self._set_values(found)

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

    def _show_chapters(self):
        """The tab with the chapters, which only a single book has."""
        if self.chapters:
            room = self.tabs.widget(1)
            self.tabs.removeTab(1)
            self.chapters.stop()
            room.deleteLater()      # with the editor in it
            self.chapters = None
        if len(self.books) == 1:
            self.chapters = ChapterEditor(self.books[0], self.tools, self.lookup.sources.values(),
                                          self.lookup.region)
            self.chapters.changed.connect(self._count_chapters)
            self.chapters.stepped.connect(self._chapters_stepped)
            self.chapters.logged.connect(journal.say)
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
        self._keep()
        self.at, self.online, self.books, self.saved_others = number, {}, [self.in_list[number]], 0
        kept = self.kept.get(id(self.books[0]))
        if kept and kept.saved != _tags_of(self.books[0]):
            kept = None
        self.bases = [kept.base if kept else _copy(self.books[0])]
        self._fill()
        self._show_chapters()
        self._start_over()
        if kept:
            self._bring_back(kept)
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

    def _keep(self):
        """This book, for when somebody comes back to it."""
        book = self.books[0]
        self.kept[id(book)] = Kept(self.bases[0], self._form(), self.done_steps, self.undone_steps,
                                   self.chapters.kept(), _tags_of(book))

    def _bring_back(self, kept):
        """The steps of a book that was shown before. The form is compared with the book from before all of them."""
        fits = self.chapters.bring_back(kept.chapters)
        self._show_form(kept.form)
        self.now = self.saved_form = self._form()
        if fits:
            self.done_steps, self.undone_steps = kept.done, kept.undone
        self.arrows.refresh()

    def _start_over(self):
        """Another book, whose steps have nothing to do with those before. The main window can undo what was saved."""
        self.done_steps, self.undone_steps, self.now, self.saved_form = [], [], self._form(), None
        self.arrows.refresh()
        self._find_previous()

    def _is_changed(self):
        if self.saved_form is not None:
            return self._form() != self.saved_form or self.chapters.is_changed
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
            for book in self.books:
                self.described.pop(id(book), None)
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
        elif any(extra.values()) and not (self.saved_form and self.online == self.saved_form.online):
            text = f"OK also saves the new {' and '.join(n for n, new in extra.items() if new)}."
        if others := self.saved_others:
            text = f"What was found online for {journal.books(others)} besides this one was saved. {text}".strip()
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
            if self.saved_form is not None:         # the changes are those since the first time that it was shown
                base = _copy(self.bases[number])
                book.tags, book.new_cover, book.has_cover = base.tags, base.new_cover, base.has_cover
            for name, text in [*choice.values.items(), *changes]:
                if name == ADD_GENRE:
                    name, text = "GENRE", "; ".join(engine.split_genres([*book.genres, text]))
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
        books, single = self._with_changes(), len(self.books) == 1 and len(self.in_list) > 1
        everything = [books[0] if n == self.at else book for n, book in enumerate(self.in_list)] if single else None
        dialog = LookupDialog(books, self.shown, self.lookup, self, around=(everything, self.at) if single else None)
        dialog.exec()
        if chosen := dict(dialog.chosen):       # also after Cancel, which is only about the page that it shows
            if single:
                here = chosen.pop(self.at, None)
                self._save_others(chosen)
                chosen = {0: here} if here else {}
            self.use_found(chosen)

    def _save_others(self, chosen):
        """What was found for other books than the one that is shown, by their place in the list. Back and Next in
        the lookup save them, like those of this window."""
        books = []
        for number, choice in chosen.items():
            book = self.in_list[number]
            for name, text in choice.values.items():
                book.set(name, text)
            if choice.cover is not None:
                book.set_cover(choice.cover)
            if choice.chapters:
                choice.use_chapters(book)
            self.described.pop(id(book), None)
            books.append(book)
        if books:
            self.saved.emit(books)
            self.saved_others = len(books)
            self._show_note()

    def use_found(self, chosen):
        with self._as_one("values from the online lookup"):
            self._use_found(chosen)

    def _use_found(self, chosen):
        for number, choice in chosen.items():
            before = self.online.get(number, Choice())
            values = {**before.values, **choice.values}
            if len(self.books) == 1:
                # Show them in the fields, where they can still be changed.
                self._set_values(values)
                values = {}
                if choice.starts:
                    self.chapters.show_found(list(zip(choice.starts, choice.chapters)), choice.exact_starts)
                elif choice.chapters:
                    self.chapters.set_names(choice.chapters, from_list=True)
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
        form = self._form()
        self.shown = fields
        self._fill()
        self._show_form(form)
        self.now = self._form()     # the steps before it fit the new fields too
        self.fields_changed.emit(fields)

    @staticmethod
    def _text(edit):
        return edit.text() if isinstance(edit, QLineEdit) else edit.toPlainText()

    def _put(self, edit, text, typed):
        """typed says that it counts even if it is the text that was there: an empty one clears the tag of several
        books."""
        place = _end_of_change(self._text(edit), text)
        edit.setProperty("typed", typed)
        if isinstance(edit, QLineEdit):
            edit.setText(text)
            edit.setCursorPosition(place)
        else:
            edit.setPlainText(text)
            cursor = edit.textCursor()
            cursor.setPosition(place)
            edit.setTextCursor(cursor)
        if any(self.fields.get(name) is edit for name in self.differing):
            edit.setPlaceholderText("(will be removed)" if typed and not text else DIFFERENT)

    def _type(self, edit, text):
        name = next(name for name, one in self.fields.items() if one is edit)
        label = _called(next(field.label for field in self.shown if field.name == name))
        with self._as_one(f"{label}: {journal.short(text, 40)}" if text else f"{label} removed"):
            self._put(edit, text, True)

    def _clear(self, edit):
        self._type(edit, "")

    def _set_values(self, values):
        """New texts for tags and fields, as if they were typed."""
        form = self._form()
        self._show_form(Form({**form.changed, **{name: (text, True) for name, text in values.items()}},
                             tuple(row for row in form.added if row[0].strip().upper() not in values), form.online))

    def _rows(self):
        """The other tags as (tag, text, own): None for one of the books, and otherwise whether the tag is fixed."""
        found = []
        for row in range(self.others.rowCount()):
            name = self.others.item(row, 0)
            fixed = not name.flags() & Qt.ItemIsEditable
            found.append((name.text(), self.others.item(row, 1).text(), None if name.data(Qt.UserRole) else fixed))
        return found

    def _put_row(self, name, value, of_books=False, fixed=True):
        """A line at the end of the other tags."""
        self.busy += 1
        row = self.others.rowCount()
        self.others.insertRow(row)
        item = QTableWidgetItem(name)
        item.setData(Qt.UserRole, of_books)
        if fixed:
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        self.others.setItem(row, 0, item)
        self.others.setItem(row, 1, QTableWidgetItem(value))
        self.busy -= 1
        return item

    def _add_row(self, name, value):
        with self._as_one(f"added tag {name.upper()}" if name else "added a tag"):
            return self._put_row(name, value, fixed=bool(name))

    def add_tag(self):
        self._finish_cell()
        item = self._add_row("", "")
        self.others.scrollToItem(item)
        self.others.editItem(item)

    def remove_tags(self):
        self._finish_cell()
        rows = sorted({i.row() for i in self.others.selectedIndexes()}, reverse=True)
        names = [self.others.item(row, 0).text() for row in rows]
        with self._as_one(f"removed tag {names[0]}" if len(rows) == 1 else f"removed {len(rows)} tags"):
            for row in rows:
                self.others.removeRow(row)

    def changes(self):
        """What to set, as (tag or field, text) pairs."""
        found = []
        for name, edit in self.fields.items():
            # Not isModified(), because Enter in a number field sets that back.
            if self._text(edit) != self.start[name] or edit.property("typed"):
                found.append((name, self._text(edit).strip()))
        there = {name for name, _, own in self._rows() if own is None}
        found += [(name, "") for name in self.before if name not in there]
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
        self.looking.stop()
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
    title, noun, fixed = "Customize fields", "field", PLAYER_FIELDS
    note = ("This only changes the tag editor. Books keep the tag of a removed field, under Other "
            "tags. The greyed out tags are the ones that players use, so those fields stay.")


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
        self.setWindowTitle("Convert or shrink cover")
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
