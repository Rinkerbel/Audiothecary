"""The window with what the app measured to tell how long listening takes, to look at it and to forget some of it."""

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from converter import journal
from converter.audio import durations, graphics, speed
from converter.books import settings
from converter.window import listen_dialog
from converter.window.widgets import MessageBox, WholeRows, quiet

COLUMNS = {"What": 270, "Runs on": 270, "Learned": 250}
LONG_BOOK = 10              # hours
WORK = {"plain": "How much to listen to, for finding chapters", "search": "The same, with a search for missing chapters",
        "check": "How much to listen to, for checking chapters"}


@dataclass(frozen=True)
class Learned:
    name: str               # in the settings
    what: str
    where: str
    value: str


def _card_of(text, cards):
    """The name of a card, from how the settings call it. One that is no longer in the computer is only known by that."""
    kind, _, name = text.partition("_")
    return next((listen_dialog.card_name(card) for card in cards if listen_dialog._short(card) == text),
                f"{name.replace('-', ' ')} ({'CUDA' if kind == 'cuda' else 'Vulkan'})")


def _model_and_card(name, models, cards):
    """(the Model or None, what it runs on) of the speed with this name. Earlier versions kept one for each kind of card."""
    model = max((model for model in models if name == model.key or name.endswith("_" + model.key)),
                key=lambda model: len(model.key), default=None)
    where = name.removesuffix(model.key).rstrip("_") if model else ""
    if not where:
        return model, "Processor" if model else "Not known"
    return model, {"gpu": "Graphics card (CUDA)", "vulkan": "Graphics card (Vulkan)"}.get(where) or _card_of(where, cards)


def everything(models):
    """[Learned] of all that the time estimates use."""
    if settings.store is None:
        return []
    settings.store.beginGroup("Speech")
    names = settings.store.childKeys()
    settings.store.endGroup()
    cards, found = graphics.cards(), []
    reading = listen_dialog._number("pace_reading")
    for name in names:
        if name.startswith("pace_") and name != "pace_reading" and (known := speed.Speed.of(listen_dialog._saved(name))):
            model, where = _model_and_card(name.removeprefix("pace_"), models, cards)
            took = speed.how_long(speed.for_hours(LONG_BOOK, known, reading or speed.guess_reading()))
            found.append(Learned(name, str(model or name.removeprefix("pace_")), where, f"About {took} for a book of {durations.minutes(LONG_BOOK * 60)}"))
    found.sort(key=lambda one: (one.where, one.what))
    if reading:
        found.append(Learned("pace_reading", "Finding the pauses", "Processor", f"{reading:.0f} s for an hour of sound"))
    for kind, what in WORK.items():
        if books := len(listen_dialog._saved(f"needs_{kind}").split()):
            found.append(Learned(f"needs_{kind}", what, "", f"From the last {f'{books} books' if books > 1 else 'book'}"))
    return found


class LearnedTimes(QDialog):
    """forgotten is whether something was removed in the end."""

    def __init__(self, models, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Learned times")
        self.known, self.gone, self.steps, self.forgotten = everything(models), set(), [], False
        about = QLabel("The app measures how quick your computer is, and learns from every book that you listen to. Forget "
                       "something if it no longer fits, and it is measured again.", wordWrap=True)
        self.table = QTreeWidget(rootIsDecorated=False, uniformRowHeights=True)
        self.table.setHeaderLabels(list(COLUMNS))
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setItemDelegate(WholeRows(self.table))
        for column, width in enumerate(COLUMNS.values()):
            self.table.setColumnWidth(column, width)
        for one in self.known:
            self.table.addTopLevelItem(QTreeWidgetItem([one.what, one.where, one.value]))
        self.forget, self.forget_all, self.back = QPushButton("Forget"), QPushButton("Forget all…"), QPushButton("Undo")
        self.note = QLabel()
        self.box = QDialogButtonBox(QDialogButtonBox.Close)
        self.box.rejected.connect(self.reject)
        quiet(self.box)
        self.forget.clicked.connect(self.forget_selected)
        self.forget_all.clicked.connect(self.forget_everything)
        self.back.clicked.connect(self.undo)
        QShortcut(QKeySequence(Qt.Key_Delete), self.table, self.forget_selected, context=Qt.WidgetShortcut)
        QShortcut(QKeySequence("Ctrl+Z"), self.table, self.undo, context=Qt.WidgetShortcut)
        bottom = QHBoxLayout()
        for button in (self.forget, self.forget_all, self.back):
            button.setAutoDefault(False)
            bottom.addWidget(button)
        bottom.addWidget(self.note, 1)
        bottom.addWidget(self.box)
        layout = QVBoxLayout(self)
        layout.addWidget(about)
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)
        self.table.itemSelectionChanged.connect(self._refresh)
        self.resize(830, 420)
        settings.keep_size(self, "learned")
        self._refresh()

    def _selected(self):
        return {self.table.indexOfTopLevelItem(item) for item in self.table.selectedItems()} - self.gone

    def _refresh(self):
        self.forget.setEnabled(bool(self._selected()))
        self.forget_all.setEnabled(len(self.gone) < len(self.known))
        self.back.setVisible(bool(self.steps))
        self.note.setText("Nothing was measured yet." if not self.known else
                          "This is forgotten when you close the window." if self.gone else "")

    def _forget(self, rows):
        if rows:
            self.steps.append(rows)
            self._show_gone(self.gone | rows)

    def _show_gone(self, gone):
        self.gone = gone
        for row in range(len(self.known)):
            self.table.topLevelItem(row).setHidden(row in gone)
        self.table.clearSelection()
        self._refresh()

    def forget_selected(self):
        self._forget(self._selected())

    def forget_everything(self):
        text = "Forget everything that was measured? The times are rough guesses then, until you test the speed or listen to a book."
        if MessageBox.question(self, "Learned times", text, MessageBox.Yes | MessageBox.No, MessageBox.No) == MessageBox.Yes:
            self._forget(set(range(len(self.known))) - self.gone)

    def undo(self):
        if self.steps:
            self._show_gone(self.gone - self.steps.pop())

    def done(self, result):
        if self.gone and not self.forgotten:
            for row in self.gone:
                listen_dialog._save(self.known[row].name, "")
            self.forgotten = True
            journal.say(f"Forgot learned times: {journal.listed([self.known[row].what for row in sorted(self.gone)])}")
        super().done(result)
