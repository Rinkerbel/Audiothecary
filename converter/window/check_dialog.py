"""The window with what may need attention before books are converted."""

from PySide6.QtCore import QItemSelection, QItemSelectionModel, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QMenu, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from converter.audio.engine import SEPARATOR
from converter.books import checks, kept_heard, settings
from converter.books.fields import as_shown, default_fields
from converter.books.history import State
from converter.window.widgets import BothEnds, CutTips, WholeRows, line_up, wrap


BOOK, REMARK, FIX = range(3)
LABELS = {field.name: field.label for field in default_fields()}

ONLINE, SNAP, LISTEN = "online", "snap", "listen"       # fields of remarks that another window solves
OTHER = {ONLINE: "Look up…", SNAP: "Snap chapters…", LISTEN: "Go on listening…"}


class CheckDialog(QDialog):
    """Shows remarks(kinds, hidden) and asks for books to be opened with edit(books, field). The books that it changed
    itself are in fixed(books).

    more are other remarks, as (book, Remark) pairs. One of those goes away when its book was changed from here. said is a
    line above the list, and with only, the list is about these of the books.
    """

    edit = Signal(object, str)
    fixed = Signal(object)
    changed = Signal()          # the kinds or the hidden remarks

    def __init__(self, books, kinds=None, hidden=(), parent=None, more=(), said="", only=None):
        super().__init__(parent)
        self.setWindowTitle("Check books")
        self.more, self.only = list(more), None if only is None else {id(book) for book in only}
        self.books, self.hidden = books, {tuple(entry) for entry in hidden}
        self.kinds = set(checks.KINDS) - checks.USUALLY_OFF if kinds is None else set(kinds)
        self.found = []
        self.order = QComboBox()
        self.order.addItems(["By book", "By kind of remark"])
        self.order.setAccessibleName("Order")
        self.order.setCurrentIndex(settings.store.value("Check/by_kind", 0, int) if settings.store is not None else 0)
        self.order.currentIndexChanged.connect(self._reorder)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Book", "Remark", "Fix"])
        line_up(self.table)
        self.table.setColumnWidth(BOOK, 230)
        self.table.setColumnWidth(FIX, 270)
        self.table.horizontalHeader().setSectionResizeMode(REMARK, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        for column in (BOOK, FIX):
            self.table.setItemDelegateForColumn(column, BothEnds(self.table))
        self.table.doubleClicked.connect(lambda _: self.open_books())
        self.table.itemSelectionChanged.connect(self._can_do)
        CutTips(self.table)
        self.count = QLabel()
        self.fix, self.choose_fixes, self.open, self.fixed_button, self.hide_them, self.what = (QPushButton(text) for text in (
            "Fix", "Select all with a fix", "Edit book…", "Mark as fixed", "Hide", "What to check"))
        self.fix.setToolTip(wrap("Gives the selected books what the column Fix says. The main window can undo it."))
        self.fixed_button.setToolTip(wrap("For remarks about chapters that you listened to and that are right now. Their warning "
                                          "signs go away too. The main window can undo that. Also for a search for chapters that you do "
                                          "not want to finish."))
        self.fixed_button.clicked.connect(self.mark_as_fixed)
        self.fix.clicked.connect(self.fix_selected)
        self.choose_fixes.clicked.connect(self.select_fixes)
        self.close_button = QPushButton("Close")
        self.open.clicked.connect(self.open_books)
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
        for button in (self.fix, self.choose_fixes, self.open, self.fixed_button, self.hide_them, self.what):
            button.setAutoDefault(False)
            bottom.addWidget(button)
        bottom.addStretch()
        bottom.addWidget(self.close_button)
        top = QHBoxLayout()
        top.addWidget(self.count, 1)
        top.addWidget(self.order)
        layout = QVBoxLayout(self)
        if said:
            layout.addWidget(QLabel(said, wordWrap=True, textFormat=Qt.PlainText))
        layout.addLayout(top)
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)
        self.resize(1000, 560)
        settings.keep_size(self, "check_books")
        self.refresh()

    @staticmethod
    def entry(book, remark):
        """What a hidden remark is remembered by. If the text changes, it is a new one."""
        return (book.key, remark.kind, remark.text)

    def refresh(self):
        row = self.table.currentRow()
        order = {id(book): number for number, book in enumerate(self.books) if self.only is None or id(book) in self.only}
        everything = sorted((entry for entry in (*self.more, *checks.check(self.books, self.kinds)) if id(entry[0]) in order),
                            key=lambda entry: order[id(entry[0])])
        self.found = [(book, remark) for book, remark in everything
                      if self.entry(book, remark) not in self.hidden]
        self.table.setRowCount(len(self.found))
        if self.order.currentIndex():
            kinds = [*dict.fromkeys(remark.kind for _, remark in self.more), *checks.KINDS]
            self.found.sort(key=lambda entry: kinds.index(entry[1].kind))
        before = None
        for number, (book, remark) in enumerate(self.found):
            name = book.title or book.path.name
            for column, text in ((BOOK, name if book is not before else ""), (REMARK, remark.text),
                                 (FIX, self.about_fix(remark))):
                item = QTableWidgetItem(text)
                item.setToolTip(wrap(text))
                self.table.setItem(number, column, item)
            before = book
        books = len({id(book) for book, _ in self.found})
        out = len(everything) - len(self.found)
        text = (f"{len(self.found)} remark{'' if len(self.found) == 1 else 's'} about {books} of "
                f"{len(order)} books" if self.found else "Nothing needs attention")
        self.count.setText(text + (f", {out} hidden." if out else "."))
        self.show_again.setEnabled(bool(self.hidden))
        if self.found:
            self.table.selectRow(min(max(row, 0), len(self.found) - 1))
        self._can_do()

    def _selected(self):
        return [self.found[index.row()] for index in self.table.selectionModel().selectedRows()]

    @staticmethod
    def about_fix(remark):
        """Such as "Part: 7"."""
        return ", ".join(f"{LABELS.get(name, name)}: {' / '.join(as_shown(name, value).split(SEPARATOR)) or 'nothing'}"
                         for name, value in remark.fix)

    def _can_do(self):
        chosen = self._selected()
        books, fixes = len({id(book) for book, _ in chosen}), sum(bool(remark.fix) for _, remark in chosen)
        self.open.setEnabled(books > 0)
        fields = {remark.field for _, remark in chosen}
        self.open.setText(OTHER.get(*fields) if len(fields) == 1 and fields <= {*OTHER} else
                          "Edit books…" if books > 1 else "Edit book…")
        self.hide_them.setEnabled(bool(chosen))
        self.fixed_button.setEnabled(any(self._can_be_fixed(*entry) for entry in chosen))
        self.fix.setEnabled(fixes > 0)
        self.fix.setText(f"Fix ({fixes})" if fixes > 1 else "Fix")
        self.choose_fixes.setEnabled(any(remark.fix for _, remark in self.found))

    def _reorder(self, by_kind):
        if settings.store is not None:
            settings.store.setValue("Check/by_kind", by_kind)
        self.refresh()

    def select_fixes(self):
        self.table.clearSelection()
        chosen = QItemSelection()
        for row, (_, remark) in enumerate(self.found):
            if remark.fix:
                chosen.select(self.table.model().index(row, BOOK), self.table.model().index(row, FIX))
        self.table.selectionModel().select(chosen, QItemSelectionModel.Select)

    def fix_selected(self):
        if books := checks.fix(self._selected()):
            self.fixed.emit(books)
            self.refresh()

    def _can_be_fixed(self, book, remark):
        """Whether it only says that somebody has to look at it, so that it is solved once somebody did."""
        return remark.asks or any(book is other and remark is one for other, one in self.more)

    def mark_as_fixed(self):
        chosen = [entry for entry in self._selected() if self._can_be_fixed(*entry)]
        books = {}
        # Snapping and warning signs are about the same chapters.
        self.more = [(book, remark) for book, remark in self.more
                     if not any(book is other and remark is one for other, one in chosen)]
        for book, remark in chosen:
            if remark.asks == "unsure":
                book.unsure = {}
            elif remark.asks == "lost":
                book.lost = "", 0
            elif remark.asks == "stopped":
                kept_heard.finished(book)
            if remark.asks:
                books[id(book)] = book
        if books:
            self.fixed.emit(list(books.values()))
        self.refresh()

    def open_books(self):
        """All selected ones together, at the field that their remarks are about."""
        if chosen := self._selected():
            fields, books = {remark.field for _, remark in chosen}, {id(book): book for book, _ in chosen}
            before = {number: State.of(book) for number, book in books.items()}
            self.edit.emit(list(books.values()), fields.pop() if len(fields) == 1 else "")
            changed = {number for number, book in books.items() if State.of(book) != before[number]}
            self.more = [entry for entry in self.more if entry not in chosen or id(entry[0]) not in changed]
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
