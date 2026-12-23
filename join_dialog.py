"""The window for the order of the files that are one book, and where its chapters come from."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

import joining
import settings
from table import clock
from widgets import WholeRows, line_up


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
        self.table.setItemDelegate(WholeRows(self.table))
        line_up(self.table, 3)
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
        for key, label in joining.CHAPTERS.items():
            self.chapters.addItem(label, key)
        inside = joining.with_chapters(files)
        about = ""
        if not inside:
            about = "These files have no chapters of their own, so there are none to merge."
            merge = self.chapters.findData("files")
            self.chapters.model().item(merge).setEnabled(False)
            self.chapters.setItemData(merge, about, Qt.ToolTipRole)
        elif inside < len(files):
            about = (f"{inside} of the {len(files)} files {'has' if inside == 1 else 'have'} chapters of "
                     f"{'its' if inside == 1 else 'their'} own. When they are merged, each of the "
                     "others is one chapter.")
        usual = chapters or joining.join(self.files).chapters_from
        self.chapters.setCurrentIndex(max(0, self.chapters.findData(usual)))
        row = QHBoxLayout()
        row.addWidget(QLabel("Chapters:"))
        row.addWidget(self.chapters, 1)
        self.result = QLabel()
        self.chapters.currentIndexChanged.connect(self._show_result)
        self.about = QLabel(about, wordWrap=True)
        self.about.setVisible(bool(about))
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
        layout.addWidget(self.result)
        layout.addWidget(self.about)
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
                if column == 3:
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
        self._show_result()

    def _show_result(self):
        """What comes out with this order and choice."""
        count, goes_on = joining.preview(self.files, self.chapters.currentData())
        text = f"{count or 'no'} chapter{'' if count == 1 else 's'}"
        if goes_on:
            text += f", {goes_on} of them {'goes' if goes_on == 1 else 'go'} on in the next file"
        self.result.setText(f"The book gets: {text}")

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
