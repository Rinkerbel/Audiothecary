"""The window that shows the new names before originals get them. Files in the output folder get theirs without it."""

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from converter.books import naming, renaming, settings
from converter.window.places import PlacesButton
from converter.window.widgets import CutTips, OkCancel, WholeRows, line_up, wrap

NOW, NEW, NOTE = range(3)


class RenameDialog(QDialog):
    """plan has a renaming.Rename for each file. Nothing is changed here."""

    def __init__(self, items, names, pattern, parent=None, converting=False, digits=naming.Digits()):
        super().__init__(parent)
        self.setWindowTitle("Rename the files")
        self.items, self.names, self.plan, self.digits = items, names, [], digits
        self.pattern = QComboBox(editable=True)
        self.pattern.addItems(naming.FILE_NAMES)
        self.pattern.setCurrentText(pattern or naming.FILE_NAMES[0])
        self.pattern.editTextChanged.connect(self.refresh)
        top = QHBoxLayout()
        top.addWidget(QLabel("New name:"))
        top.addWidget(self.pattern, 1)
        top.addWidget(PlacesButton(self.pattern.lineEdit()))
        self.about = QLabel(("The new files take the place of the originals, under these names. " if converting else
                             "The tags are written into the original files, which get these names. ") + "What a book does not have is left out. Files with the same name, such as a .cue or a cover, are "
                            "renamed too. A .cue that names the audio file gets the new name in its text.", wordWrap=True)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Now", "New", "Note"])
        line_up(self.table)
        header = self.table.horizontalHeader()
        self.table.setColumnWidth(NOW, 270)
        self.table.setColumnWidth(NOTE, 200)
        header.setSectionResizeMode(NEW, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        CutTips(self.table)
        self.note = QLabel(wordWrap=True)
        self.box = OkCancel(self)
        self.box.button(OkCancel.Ok).setText("Convert and rename" if converting else "Update and rename")
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.about)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.note)
        layout.addWidget(self.box)
        self.resize(900, 480)
        settings.keep_size(self, "rename")
        self.refresh()

    def text(self):
        return self.pattern.currentText().strip()

    def refresh(self, *_):
        problem = naming.problem(self.text())
        self.plan = [] if problem else renaming.plan(self.items, self.text(), self.names, self.digits)
        self.table.setRowCount(len(self.plan))
        for row, one in enumerate(self.plan):
            sides = len(one.moves) - 1
            note = one.why or ("" if one.moves else "It has this name already.")
            if sides > 0:
                note = f"With {sides} file{'' if sides == 1 else 's'} of the same name"
            new = one.path.name if one.moves else ""
            if one.clash:
                new, note = one.clash
            for column, text in ((NOW, one.item.path.name), (NEW, new), (NOTE, note)):
                item = QTableWidgetItem(text)
                if one.clash and column == NEW:
                    item.setForeground(self.palette().color(QPalette.PlaceholderText))
                item.setToolTip(wrap("\n".join(f"{old.name} \u2192 {new.name}" for old, new in one.moves)
                                     if column == NOTE and sides > 0 else text))
                self.table.setItem(row, column, item)
        count, left = sum(bool(one.moves) for one in self.plan), sum(bool(one.why) for one in self.plan)
        text = problem or f"{count} of {len(self.plan)} files get a new name."
        if left:
            text += f" {left} cannot be renamed and only get{'s its' if left == 1 else ' their'} tags."
        self.note.setText(text)
        self.box.button(OkCancel.Ok).setEnabled(not problem)
