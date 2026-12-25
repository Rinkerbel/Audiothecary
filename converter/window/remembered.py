"""The window with every book that the app remembers: to choose one of them, to search, and to forget some."""

import time
from collections import Counter
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTableView, QVBoxLayout,
)

from converter import journal
from converter.books import library, settings
from converter.books.sizes import size_text
from converter.window.table import clock
from converter.window.widgets import MessageBox, OkCancel, WholeRows, quiet, wrap

COLUMNS = {"Title": 240, "Author": 150, "Series": 170, "Length": 75, "Chapters": 75, "From": 170, "When": 125}
RIGHT = ("Length", "Chapters")
FROM = {library.EDITED: "Edited", library.LISTED: "In the list", library.SEEN: "Only added", library.FILE: "From a file"}
VALUE = Qt.UserRole


def _number(part):
    try:
        return f"{float(part):09.2f}"
    except ValueError:
        return part


class _Model(QAbstractTableModel):
    def __init__(self, known, listed):
        super().__init__()
        self.known, self.rows, self.texts, self.listed = known, [], [], listed
        seem = [(one.record.title.casefold(), one.record.author.casefold()) for one in known]
        alike, folders = Counter(seem), {}
        for name in alike:
            if alike[name] > 1:
                same = [one for one, other in zip(known, seem) if other == name]
                folders |= dict(zip(map(id, same), library.told_apart([one.record.place for one in same])))
        for one in known:
            record, book = one.record, one.record.as_book()
            place = "In the list" if record.place in listed and one.how != library.SEEN else FROM[one.how]
            if folder := folders.get(id(one)):
                place += f", {folder}"
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(record.when)) if record.when else ""
            series = ", ".join(filter(None, (book.series, book.part)))
            self.rows.append((
                (record.title, record.author, series, clock(record.duration), str(one.count or ""), place, when),
                (record.title.casefold(), record.author.casefold(), f"{book.series} {_number(book.part)}".casefold(),
                 record.duration, one.count, place, record.when)))
            self.texts.append(" ".join((record.title, record.author, series, book.narrator,
                                        *(Path(place).name for place in (record.place, *(copy for copy, _ in one.copies))))
                                       ).casefold())

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return list(COLUMNS)[section]
        if orientation == Qt.Horizontal and role == Qt.TextAlignmentRole:
            return self._side(section)

    @staticmethod
    def _side(column):
        return (Qt.AlignRight if list(COLUMNS)[column] in RIGHT else Qt.AlignLeft) | Qt.AlignVCenter

    def data(self, index, role=Qt.DisplayRole):
        if role in (Qt.DisplayRole, VALUE):
            return self.rows[index.row()][role == VALUE][index.column()]
        if role == Qt.TextAlignmentRole:
            return self._side(index.column())
        if role == Qt.ToolTipRole:
            one = self.known[index.row()]
            return wrap("\n".join([one.record.place, *(copy for copy, _ in one.copies[:8])]))


class _Shown(QSortFilterProxyModel):
    """Those that have all words of the search and were not forgotten."""

    def __init__(self, model, parent):
        super().__init__(parent)
        self.words, self.gone = [], set()
        self.setSourceModel(model)
        self.setSortRole(VALUE)

    def filterAcceptsRow(self, row, parent):
        return row not in self.gone and all(word in self.sourceModel().texts[row] for word in self.words)


class RememberedBooks(QDialog):
    """With a book, one can be chosen for it. forgotten has those that were removed from the library in the end.

    listed has the places of the books in the list, which cannot be forgotten.
    """

    def __init__(self, known, of, listed, parent=None, book=None):
        super().__init__(parent)
        self.setWindowTitle("Another book" if book else "Remembered books")
        self.of, self.listed, self.forgotten, self.steps = of, set(listed), [], []
        self.model = _Model(known, self.listed)
        self.shown = _Shown(self.model, self)
        self.search = QLineEdit(placeholderText="Search for a title, author, narrator, series or file name",
                                clearButtonEnabled=True)
        self.table = QTableView(sortingEnabled=True, wordWrap=False)
        self.table.setModel(self.shown)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        self.table.setTextElideMode(Qt.ElideRight)
        self.table.verticalHeader().hide()
        for column, width in enumerate(COLUMNS.values()):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.sortByColumn(list(COLUMNS).index("When"), Qt.DescendingOrder)
        self.forget, self.back = QPushButton("Forget"), QPushButton("Undo")
        self.forget_all = QPushButton("Forget all…")
        self.about, self.note, self.space = QLabel(), QLabel(wordWrap=True), QLabel(wordWrap=True)
        self.space.setForegroundRole(QPalette.PlaceholderText)
        self.space.setText(self._about_space())
        if not self.space.text():
            self.space.hide()
        if book:
            self.box = OkCancel(self)
            self.table.doubleClicked.connect(lambda _: self.accept())
        else:
            self.box = QDialogButtonBox(QDialogButtonBox.Close)
            self.box.rejected.connect(self.reject)
            quiet(self.box)
        self.book = book
        self.forget.clicked.connect(self.forget_selected)
        self.forget_all.clicked.connect(self.forget_everything)
        self.back.clicked.connect(self.undo)
        QShortcut(QKeySequence(Qt.Key_Delete), self.table, self.forget_selected, context=Qt.WidgetShortcut)
        QShortcut(QKeySequence("Ctrl+Z"), self.table, self.undo, context=Qt.WidgetShortcut)
        bottom = QHBoxLayout()
        for button in (self.forget, self.forget_all, self.back):
            button.setAutoDefault(False)
            bottom.addWidget(button)
        bottom.addWidget(self.about, 1)
        bottom.addWidget(self.box)
        layout = QVBoxLayout(self)
        layout.addWidget(self.search)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.space)
        layout.addWidget(self.note)
        layout.addLayout(bottom)
        self.search.textChanged.connect(self._find)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._refresh())
        self.resize(1090, 560)
        settings.keep_size(self, "remembered")
        self.search.setFocus()
        self._refresh()

    def _about_space(self):
        """What takes the space, the most first."""
        if not self.of or not self.of.size():
            return ""
        covers, count, texts = self.of.parts()
        parts = sorted([(covers, f"{count} cover{'' if count == 1 else 's'}"), (texts, "chapters and tags"),
                        (max(0, self.of.size() - covers - texts), "the rest")], reverse=True)
        return ("Space: " + ", ".join(f"{size_text(size)} for {name}" for size, name in parts if size) + ".")

    def _find(self, text):
        self.shown.words = text.casefold().split()
        self._filter()

    def _filter(self):
        self.shown.invalidate()
        self._refresh()

    def _selected(self):
        return [self.shown.mapToSource(index).row() for index in self.table.selectionModel().selectedRows()]

    def _can_forget(self, rows):
        """Not those in the list, but an older state of their files."""
        return [row for row in rows if row not in self.shown.gone and self.model.known[row].how != library.FILE and (
            self.model.known[row].how == library.SEEN or self.model.known[row].record.place not in self.listed)]

    def _refresh(self):
        rows, there = self._selected(), len(self.model.known) - len(self.shown.gone)
        self.forget.setEnabled(bool(self.of and self._can_forget(rows)))
        self.forget_all.setEnabled(bool(self.of and self._can_forget(range(len(self.model.known)))))
        self.back.setVisible(bool(self.steps))
        size = f", {size_text(self.of.size())}" if self.of else ""
        self.about.setText(f"{there} book{'' if there == 1 else 's'}{size}")
        gone = len(self.shown.gone)
        self.note.setText(f"{journal.books(gone)} will be forgotten when you close this window. The files stay as they are."
                          if gone else "")
        self.note.setVisible(bool(gone))
        if self.book:
            self.box.button(QDialogButtonBox.Ok).setEnabled(len(rows) == 1)

    def _forget(self, rows):
        if rows:
            self.steps.append(set(rows))
            self.shown.gone |= set(rows)
            self._filter()

    def forget_selected(self):
        self._forget(self._can_forget(self._selected()))

    def forget_everything(self):
        rows = self._can_forget(range(len(self.model.known)))
        edited = sum(self.model.known[row].how == library.EDITED for row in rows)
        which = f", and {edited} of them {'was' if edited == 1 else 'were'} edited" if edited else ""
        text = (f"Forget {journal.books(len(rows))}{which}? Books in the list stay, and so do all files. You can undo it until "
                "you close this window.")
        if rows and MessageBox.question(self, "Remembered books", text, MessageBox.Yes | MessageBox.No,
                                        MessageBox.No) == MessageBox.Yes:
            self._forget(rows)

    def undo(self):
        if self.steps:
            self.shown.gone -= self.steps.pop()
            self._filter()

    def chosen(self):
        rows = self._selected()
        return self.model.known[rows[0]] if len(rows) == 1 else None

    def done(self, result):
        if self.shown.gone and not self.forgotten:
            ones = [self.model.known[row] for row in sorted(self.shown.gone)]
            try:
                self.of.drop(ones, self.listed)
                self.forgotten = ones
                journal.say(f"Forgot {journal.books(len(ones))}: {journal.listed([one.record.title for one in ones])}")
            except Exception as error:
                journal.say(f"The library of metadata could not be written: {error}")
                MessageBox.warning(self, "Remembered books", f"They could not be forgotten.\n\n{error}")
        super().done(result)
