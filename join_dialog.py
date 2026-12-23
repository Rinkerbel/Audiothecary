"""The window for the order of the files that are one book, and where its chapters come from."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

import joining
import settings
from table import clock


class JoinDialog(QDialog):
    """Afterwards, files has the order and chapters a key of joining.CHAPTERS."""

    def __init__(self, files, chapters="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Join into one book")
        self.files = list(files)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["File", "Track", "Title", "Length"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        header = self.table.horizontalHeader()
        for column, mode in enumerate((QHeaderView.Stretch, QHeaderView.ResizeToContents,
                                       QHeaderView.Stretch, QHeaderView.ResizeToContents)):
            header.setSectionResizeMode(column, mode)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.up, self.down = QPushButton("Move up"), QPushButton("Move down")
        self.by_track, self.by_name = QPushButton("Order by track"), QPushButton("Order by name")
        self.by_track.setToolTip("By disc and track number")
        self.by_name.setToolTip("By file name, with 2 before 10")
        self.up.clicked.connect(lambda: self.move(-1))
        self.down.clicked.connect(lambda: self.move(1))
        self.by_track.clicked.connect(lambda: self.order("track"))
        self.by_name.clicked.connect(lambda: self.order("name"))
        side = QVBoxLayout()
        for button in (self.up, self.down, self.by_track, self.by_name):
            button.setAutoDefault(False)
            side.addWidget(button)
        side.addStretch()
        places = [joining.place(book) for book in files]
        self.by_track.setEnabled(None not in places and len(set(places)) == len(places))
        middle = QHBoxLayout()
        middle.addWidget(self.table, 1)
        middle.addLayout(side)

        self.chapters = QComboBox()
        inside = any(book.chapters for book in files)
        for key, label in joining.CHAPTERS.items():
            if key != "files" or inside:
                self.chapters.addItem(label, key)
        usual = chapters or joining.join(self.files).chapters_from
        self.chapters.setCurrentIndex(max(0, self.chapters.findData(usual)))
        row = QHBoxLayout()
        row.addWidget(QLabel("Chapters:"))
        row.addWidget(self.chapters, 1)
        self.note = QLabel("The files stay as they are. The names and times of the chapters can be "
                           "changed afterwards with Edit tags, or looked up there.")
        self.note.setWordWrap(True)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        self.total = QLabel()
        layout = QVBoxLayout(self)
        layout.addLayout(middle, 1)
        layout.addWidget(self.total)
        layout.addLayout(row)
        layout.addWidget(self.note)
        layout.addWidget(box)
        self.resize(760, 520)
        settings.keep_size(self, "join")
        self._show([0])

    def _show(self, selected):
        self.table.setRowCount(len(self.files))
        # Files of several folders can have the same name.
        folders = len({book.path.parent for book in self.files}) > 1
        for row, book in enumerate(self.files):
            place = joining.place(book)
            disc = book.tag("DISCNUMBER") and f"{place[0]}-" if place else ""
            name = f"{book.path.parent.name}/{book.path.name}" if folders else book.path.name
            for column, text in enumerate((name, f"{disc}{place[1]}" if place else "",
                                           book.tag("TITLE"), clock(book.duration))):
                item = QTableWidgetItem(text)
                item.setToolTip(str(book.path) if column == 0 else "")
                if column in (1, 3):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(row, column, item)
        self.total.setText(f"{len(self.files)} files, "
                           f"{clock(sum(book.duration for book in self.files))} in total")
        self.table.clearSelection()
        self.table.setSelectionMode(QAbstractItemView.MultiSelection)
        for row in selected:
            self.table.selectRow(row)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        if selected:
            self.table.scrollToItem(self.table.item(selected[0], 0))
        self._selection_changed()

    def _rows(self):
        return sorted(index.row() for index in self.table.selectionModel().selectedRows())

    def _selection_changed(self):
        rows = self._rows()
        self.up.setEnabled(bool(rows) and rows[0] > 0)
        self.down.setEnabled(bool(rows) and rows[-1] < len(self.files) - 1)

    def move(self, step):
        rows = self._rows()
        for row in rows if step < 0 else reversed(rows):
            self.files.insert(row + step, self.files.pop(row))
        self._show([row + step for row in rows])

    def order(self, by):
        self.files = joining.in_order(self.files, by)
        self._show([0])

    def accept(self):
        self.chapters_from = self.chapters.currentData()
        super().accept()
