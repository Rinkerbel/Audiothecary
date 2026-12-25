"""The window that fills in tags from the names of the files and from the files next to them."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from converter.books import fill, name_parser, settings, side_files
from converter.books.fields import default_fields
from converter.window.widgets import CutTips, OkCancel, Ticks, WholeRows, line_up, wrap

AUTOMATIC = "Automatic"
LABELS = {field.name: field.label for field in default_fields()} | {
    "SUBTITLE": "Subtitle", fill.COVER: "Cover", fill.CHAPTERS: "Chapters"}
TICK, BOOK, FIELD, NOW, NEW, FROM = range(6)


class FillDialog(QDialog):
    """chosen() has the offers that were ticked. Nothing is changed here."""

    def __init__(self, books, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Fill in from files")
        self.books, self.offers = books, []
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.beside = {id(book): side_files.read(book) for book in books}
        finally:
            QApplication.restoreOverrideCursor()
        self.pattern = QComboBox(editable=True)
        self.pattern.addItems([AUTOMATIC, *name_parser.PATTERNS])
        self.pattern.lineEdit().setPlaceholderText(AUTOMATIC)
        self.pattern.editTextChanged.connect(self.refresh)
        top = QHBoxLayout()
        top.addWidget(QLabel("File names:"))
        top.addWidget(self.pattern, 1)
        self.about = QLabel(wordWrap=True)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["", "Book", "Field", "Now", "New", "From"])
        line_up(self.table)
        header = self.table.horizontalHeader()
        for column, width in ((TICK, 34), (BOOK, 170), (FIELD, 90), (NOW, 150), (FROM, 120)):
            self.table.setColumnWidth(column, width)
        header.setSectionResizeMode(NEW, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        self.table.setItemDelegateForColumn(TICK, Ticks(self.table))
        self.table.itemChanged.connect(self._count)
        CutTips(self.table)
        self.note = QLabel(wordWrap=True)
        empty, everything, nothing = (QPushButton(text) for text in ("Only empty fields", "All", "None"))
        self.box = OkCancel(self)
        bottom = QHBoxLayout()
        for button, which in ((empty, lambda offer: offer.fills), (everything, lambda offer: True),
                              (nothing, lambda offer: False)):
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, w=which: self.tick(w))
            bottom.addWidget(button)
        bottom.addStretch()
        bottom.addWidget(self.box)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.about)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.note)
        layout.addLayout(bottom)
        self.resize(860, 540)
        settings.keep_size(self, "fill_in")
        self.refresh()

    def refresh(self, *_):
        text, problem = self.pattern.currentText().strip(), ""
        pattern = "" if text.casefold() == AUTOMATIC.casefold() else text
        try:
            self.offers = fill.offers(self.books, pattern, self.beside)
        except ValueError as error:
            self.offers, problem = [], str(error)
        known = ", ".join(f"%{name}%" for name in name_parser.PLACES)
        self.about.setText(problem or (f"A pattern can have {known}. A / stands for a folder." if pattern else ""))
        self.about.setVisible(bool(self.about.text()))
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.offers))
        for row, offer in enumerate(self.offers):
            tick = QTableWidgetItem()
            tick.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            tick.setCheckState(Qt.Checked if offer.fills else Qt.Unchecked)
            self.table.setItem(row, TICK, tick)
            for column, shown in ((BOOK, offer.book.title or offer.book.path.name), (FIELD, LABELS[offer.name]),
                                  (NOW, offer.now), (NEW, offer.new), (FROM, offer.source)):
                item = QTableWidgetItem(" ".join(shown.split()))
                item.setToolTip(wrap(shown))
                self.table.setItem(row, column, item)
        self.table.blockSignals(False)
        self._count()

    def tick(self, which):
        self.table.blockSignals(True)
        for row, offer in enumerate(self.offers):
            self.table.item(row, TICK).setCheckState(Qt.Checked if which(offer) else Qt.Unchecked)
        self.table.blockSignals(False)
        self._count()

    def chosen(self):
        return [offer for row, offer in enumerate(self.offers)
                if self.table.item(row, TICK).checkState() == Qt.Checked]

    def _count(self, *_):
        chosen = self.chosen()
        books = len({id(offer.book) for offer in chosen})
        lines = [line for side in self.beside.values() for line in side.problems]
        if not self.offers:
            lines.insert(0, "Nothing new was found.")
        elif chosen:
            lines.insert(0, f"{len(chosen)} of {len(self.offers)} are filled in, for {books} "
                            f"book{'' if books == 1 else 's'}.")
        self.note.setText("\n".join(lines[:4]))
        self.box.button(OkCancel.Ok).setEnabled(bool(chosen))
