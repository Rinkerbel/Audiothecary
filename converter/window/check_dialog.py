"""The window with what may need attention before books are converted."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QMenu, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from converter.books import checks, settings
from converter.window.widgets import CutTips, WholeRows, line_up, wrap


class CheckDialog(QDialog):
    """Shows remarks(kinds, hidden) and asks for a book to be opened with edit(book, field)."""

    edit = Signal(object, str)
    swap = Signal(object)
    changed = Signal()          # the kinds or the hidden remarks

    def __init__(self, books, kinds=None, hidden=(), parent=None):
        super().__init__(parent)
        self.setWindowTitle("Check books")
        self.books, self.hidden = books, {tuple(entry) for entry in hidden}
        self.kinds = set(checks.KINDS) - checks.USUALLY_OFF if kinds is None else set(kinds)
        self.found = []
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Book", "Remark"])
        line_up(self.table)
        self.table.setColumnWidth(0, 270)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        self.table.doubleClicked.connect(lambda _: self.open_book())
        self.table.itemSelectionChanged.connect(self._can_do)
        CutTips(self.table)
        self.count = QLabel()
        self.open, self.swap_names, self.hide_them, self.what = (QPushButton(text) for text in (
            "Edit book…", "Swap names", "Hide", "What to check"))
        self.swap_names.clicked.connect(self.swap_selected)
        self.close_button = QPushButton("Close")
        self.open.clicked.connect(self.open_book)
        self.hide_them.clicked.connect(self.hide_selected)
        self.close_button.clicked.connect(self.reject)
        menu = QMenu(self.what)
        for kind, label in checks.KINDS.items():
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(kind in self.kinds)
            action.toggled.connect(lambda on, k=kind: self.choose(k, on))
        menu.addSeparator()
        self.show_again = menu.addAction("Show hidden remarks again", self.show_hidden)
        self.what.setMenu(menu)
        bottom = QHBoxLayout()
        for button in (self.open, self.swap_names, self.hide_them, self.what):
            button.setAutoDefault(False)
            bottom.addWidget(button)
        bottom.addStretch()
        bottom.addWidget(self.close_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.count)
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)
        self.resize(780, 520)
        settings.keep_size(self, "check_books")
        self.refresh()

    @staticmethod
    def entry(book, remark):
        """What a hidden remark is remembered by. If the text changes, it is a new one."""
        return (book.key, remark.kind, remark.text)

    def refresh(self):
        row = self.table.currentRow()
        everything = checks.check(self.books, self.kinds)
        self.found = [(book, remark) for book, remark in everything
                      if self.entry(book, remark) not in self.hidden]
        self.table.setRowCount(len(self.found))
        before = None
        for number, (book, remark) in enumerate(self.found):
            name = book.title or book.path.name
            for column, text in enumerate((name if book is not before else "", remark.text)):
                item = QTableWidgetItem(text)
                item.setToolTip(wrap(text))
                self.table.setItem(number, column, item)
            before = book
        books = len({id(book) for book, _ in self.found})
        out = len(everything) - len(self.found)
        text = (f"{len(self.found)} remark{'' if len(self.found) == 1 else 's'} about {books} of "
                f"{len(self.books)} books" if self.found else "Nothing needs attention")
        self.count.setText(text + (f", {out} hidden." if out else "."))
        self.show_again.setEnabled(bool(self.hidden))
        if self.found:
            self.table.selectRow(min(max(row, 0), len(self.found) - 1))
        self._can_do()

    def _selected(self):
        return [self.found[index.row()] for index in self.table.selectionModel().selectedRows()]

    def _can_do(self):
        chosen = self._selected()
        self.open.setEnabled(len({id(book) for book, _ in chosen}) == 1)
        self.hide_them.setEnabled(bool(chosen))
        self.swap_names.setVisible(any(remark.kind == "swapped" for _, remark in self.found))
        self.swap_names.setEnabled(any(remark.kind == "swapped" for _, remark in chosen))

    def swap_selected(self):
        for book, remark in self._selected():
            if remark.kind == "swapped":
                self.swap.emit(book)
        self.refresh()

    def open_book(self):
        if self.open.isEnabled() and (chosen := self._selected()):
            self.edit.emit(chosen[0][0], chosen[0][1].field)
            self.refresh()

    def hide_selected(self):
        self.hidden |= {self.entry(book, remark) for book, remark in self._selected()}
        self.changed.emit()
        self.refresh()

    def show_hidden(self):
        self.hidden = set()
        self.changed.emit()
        self.refresh()

    def choose(self, kind, on):
        (self.kinds.add if on else self.kinds.discard)(kind)
        self.changed.emit()
        self.refresh()
