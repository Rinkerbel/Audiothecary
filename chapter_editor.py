"""The chapters of one book: their names and when they start."""

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from engine import chapter_problem
from table import clock
from widgets import WholeRows, line_up

START, LENGTH, NAME = range(3)
SHORTEST = 0.001


def time_text(seconds):
    """1:02:03.450"""
    ms = round(seconds * 1000)
    return f"{ms // 3_600_000}:{ms // 60_000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def read_time(text):
    """The seconds in a text such as 1:02:03.45, 62:03 or 90, or None."""
    match = re.fullmatch(r"(?:(?:(\d+):)?(\d+):)?(\d+(?:[.,]\d*)?)", text.strip())
    if not match:
        return None
    return int(match[1] or 0) * 3600 + int(match[2] or 0) * 60 + float(match[3].replace(",", "."))


class NamesDialog(QDialog):
    """All names as one text, to paste a list or to copy it."""

    def __init__(self, names, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Names of the chapters")
        self.count = len(names)
        self.edit = QPlainTextEdit("\n".join(names), lineWrapMode=QPlainTextEdit.NoWrap)
        self.edit.selectAll()       # so that pasting replaces everything
        self.edit.textChanged.connect(self._show_count)
        self.note = QLabel(wordWrap=True)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("One name on every line, in the order of the chapters:"))
        layout.addWidget(self.edit, 1)
        layout.addWidget(self.note)
        layout.addWidget(box)
        self.resize(460, 480)
        self._show_count()

    def names(self):
        """Without empty lines at the end, which often come along when a list is copied."""
        return [" ".join(line.split()) for line in self.edit.toPlainText().rstrip().split("\n")]

    def _show_count(self):
        names = len(self.names()) if self.edit.toPlainText().strip() else 0
        text = f"{names} names for {self.count} chapters."
        if names < self.count:
            text += " The other chapters keep their names."
        elif names > self.count:
            text += " The names that are left over are not used."
        self.note.setText(text)


class ChapterEditor(QWidget):
    changed = Signal()

    def __init__(self, book):
        super().__init__()
        self.duration = book.duration
        self.original, self.before = list(book.file_chapters), list(book.chapters)
        self.chapters = list(book.chapters)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Start", "Length", "Name"])
        self.table.horizontalHeader().setSectionResizeMode(NAME, QHeaderView.Stretch)
        line_up(self.table, START, LENGTH)
        self.table.setColumnWidth(START, 110)
        self.table.setColumnWidth(LENGTH, 80)
        self.table.verticalHeader().setDefaultAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        self.table.itemChanged.connect(self._edited)
        self.table.itemSelectionChanged.connect(self._refresh)
        self.add_button = self._button(
            "Add", "Adds a chapter in the middle of the selected one", self.add)
        self.remove_button = self._button(
            "Remove", "The selected chapters become a part of the one before", self.remove)
        self.number_button = self._button(
            "Number all", "Names them Chapter 1, Chapter 2 and so on", self.number)
        self.names_button = self._button(
            "Paste names…", "Shows all names as one text, where you can paste a list",
            self.ask_names)
        self.undo_button = self._button(
            "Undo changes", "Brings back the chapters that are in the file", self.undo)
        side = QVBoxLayout()
        for button in (self.add_button, self.remove_button, self.number_button, self.names_button,
                       self.undo_button):
            side.addWidget(button)
        side.addStretch()
        self.note = QLabel(wordWrap=True)
        middle = QHBoxLayout()
        middle.addWidget(self.table, 1)
        middle.addLayout(side)
        layout = QVBoxLayout(self)
        layout.addLayout(middle, 1)
        layout.addWidget(self.note)
        self.show_chapters(self.chapters)

    @staticmethod
    def _button(text, tip, action):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.setToolTip(tip)
        button.clicked.connect(lambda: action())
        return button

    @property
    def is_changed(self):
        return self.chapters != self.before

    def show_chapters(self, chapters, selected=None, say=""):
        self.chapters = list(chapters)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.chapters))
        for row, (start, name) in enumerate(self.chapters):
            end = self.chapters[row + 1][0] if row + 1 < len(self.chapters) else self.duration
            for column, text in ((START, time_text(start)), (NAME, name),
                                 (LENGTH, clock(end - start) if end > start else "")):
                item = self.table.item(row, column)
                if item is None:
                    item = QTableWidgetItem()
                    self.table.setItem(row, column, item)
                item.setText(text)
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable)
                item.setToolTip("The first chapter always starts with the book"
                                if column == START and row == 0 else "")
                if column == LENGTH or column == START and row == 0:
                    item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                if column != NAME:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.table.blockSignals(False)
        if selected is not None and self.chapters:
            self.table.selectRow(min(selected, len(self.chapters) - 1))
        self.note.setText(say or ("" if self.chapters else "This book has no chapters."))
        self._refresh()
        self.changed.emit()

    def _refresh(self):
        some = bool(self.chapters)
        self.remove_button.setEnabled(bool(self.table.selectedIndexes()))
        self.number_button.setEnabled(some)
        self.names_button.setEnabled(some)
        self.undo_button.setEnabled(self.chapters != self.original)

    def _edited(self, item):
        row, text = item.row(), item.text()
        start, name = self.chapters[row]
        problem = ""
        if item.column() == NAME:
            name = " ".join(text.split())
        elif text != time_text(start):
            new = read_time(text)
            low = self.chapters[row - 1][0]
            high = (self.chapters[row + 1][0] if row + 1 < len(self.chapters)
                    else self.duration or float("inf"))
            if new is None:
                problem = f"“{text}” is not a time. Write it like 1:02:03 or 62:03.5."
            elif not low + SHORTEST <= new <= high - SHORTEST:
                problem = f"This chapter must start after {time_text(low)}"
                problem += f" and before {time_text(high)}." if high != float("inf") else "."
            else:
                start = new
        self.show_chapters([*self.chapters[:row], (start, name), *self.chapters[row + 1:]],
                           say=problem)

    def problem(self):
        """Why these chapters cannot be used, for a file that had strange ones."""
        same = [start for start, _ in self.chapters] == [start for start, _ in self.original]
        return "" if same else chapter_problem(self.chapters, self.duration)

    def apply(self, book):
        if self.is_changed:
            book.chapters = list(self.chapters)

    def finish(self):
        """Take over a cell that is still being typed in."""
        self.setFocus()

    def add(self):
        self.finish()
        row = self.table.currentRow()
        if not self.chapters:
            self.show_chapters([(0, "Chapter 1")], 0)
            row = -1
        else:
            row = row if row >= 0 else len(self.chapters) - 1
            start = self.chapters[row][0]
            last = row + 1 == len(self.chapters)
            end = self.chapters[row + 1][0] if not last else self.duration or start + 120
            middle = round((start + end) / 2, 3)
            if not start + SHORTEST <= middle <= end - SHORTEST:
                self.note.setText("This chapter is too short for another one.")
                return
            self.show_chapters([*self.chapters[:row + 1], (middle, "New chapter"),
                                *self.chapters[row + 1:]], row + 1)
        item = self.table.item(row + 1, NAME if row < 0 else START)
        self.table.setCurrentItem(item)
        self.table.scrollToItem(item)
        self.table.editItem(item)

    def remove(self):
        self.finish()
        gone = {index.row() for index in self.table.selectedIndexes()}
        kept = [chapter for row, chapter in enumerate(self.chapters) if row not in gone]
        if kept and 0 in gone:      # there is none before it, so the next one gets its time
            kept[0] = self.chapters[0][0], kept[0][1]
        self.show_chapters(kept, max(0, min(gone, default=0) - 1))

    def number(self):
        self.finish()
        self.set_names([f"Chapter {number}" for number in range(1, len(self.chapters) + 1)])

    def set_names(self, names):
        """New names for the first chapters, or for all."""
        names = [*names, *(name for _, name in self.chapters[len(names):])]
        self.show_chapters([(start, name) for (start, _), name in zip(self.chapters, names)])

    def ask_names(self):
        self.finish()
        dialog = NamesDialog([name for _, name in self.chapters], self)
        if dialog.exec():
            self.set_names(dialog.names())

    def undo(self):
        self.finish()
        self.show_chapters(self.original)
