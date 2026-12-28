"""The window with what may need attention before books are converted."""

from PySide6.QtCore import QItemSelectionModel, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QMenu, QPushButton, QTreeWidgetItem, QVBoxLayout,
)

from converter.audio.engine import SEPARATOR
from converter.books import checks, kept_heard, settings
from converter.books.fields import as_shown, default_fields
from converter.books.history import State
from converter.window.folding_list import FoldingList
from converter.window.many_books import title_of
from converter.window.widgets import wrap

NAME, REMARK, FIX = range(3)
MANY = 20           # remarks. A header with more is closed at first, so that the others are not far below it
LABELS = {field.name: field.label for field in default_fields()}

ONLINE, SNAP, LISTEN = "online", "snap", "listen"       # fields of remarks that another window solves
KINDS = {**checks.KINDS, "lookup": "Not looked up", "covers": "Cover", "snapping": "Not snapped to pauses", "files": "Files"}   # and those of others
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
        self.closed = {}            # {a header: whether the user closed or opened it}, for as long as the window is open
        self.list = FoldingList(["", "Remark", "Fix"])
        self.list.setAccessibleName("Remarks")
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.header().setStretchLastSection(False)
        self.list.itemDoubleClicked.connect(self._double_clicked)
        self.list.entered.connect(self.open_books)
        self.list.itemSelectionChanged.connect(self._can_do)
        self.list.itemCollapsed.connect(lambda item: self.closed.update({item.data(NAME, Qt.UserRole): True}))
        self.list.itemExpanded.connect(lambda item: self.closed.update({item.data(NAME, Qt.UserRole): False}))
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
        layout.addWidget(self.list, 1)
        layout.addLayout(bottom)
        self.resize(1000, 560)
        settings.keep_size(self, "check_books")
        self.refresh()

    @staticmethod
    def entry(book, remark):
        """What a hidden remark is remembered by. If the text changes, it is a new one."""
        return (book.key, remark.kind, remark.text)

    def refresh(self):
        place = next(iter(self._selected_numbers()), 0)
        order = {id(book): number for number, book in enumerate(self.books) if self.only is None or id(book) in self.only}
        everything = sorted((entry for entry in (*self.more, *checks.check(self.books, self.kinds)) if id(entry[0]) in order),
                            key=lambda entry: order[id(entry[0])])
        self.found = [(book, remark) for book, remark in everything
                      if self.entry(book, remark) not in self.hidden]
        if self.order.currentIndex():
            kinds = [*dict.fromkeys(remark.kind for _, remark in self.more), *checks.KINDS]
            self.found.sort(key=lambda entry: kinds.index(entry[1].kind))
        self._fill()
        books = len({id(book) for book, _ in self.found})
        out = len(everything) - len(self.found)
        text = (f"{len(self.found)} remark{'' if len(self.found) == 1 else 's'} about {books} of "
                f"{len(order)} books" if self.found else "Nothing needs attention")
        self.count.setText(text + (f", {out} hidden." if out else "."))
        self.show_again.setEnabled(bool(self.hidden))
        self.select([min(place, len(self.found) - 1)] if self.found else [])

    def _fill(self):
        """A header for every book with its remarks below it, or for every kind of remark with its books."""
        by_kind, scrolled = bool(self.order.currentIndex()), self.list.verticalScrollBar().value()
        self.list.blockSignals(True)
        self.list.clear()
        self.lines = []             # that of every remark in self.found
        # With a header for the book, its remarks have the room of its name too.
        self.list.setColumnHidden(REMARK, not by_kind)
        self.list.headerItem().setText(NAME, "Book" if by_kind else "Remark")
        self.list.header().setSectionResizeMode(NAME, QHeaderView.Interactive if by_kind else QHeaderView.Stretch)
        self.list.header().setSectionResizeMode(REMARK, QHeaderView.Stretch)
        self.list.setColumnWidth(FIX, 270)
        if by_kind:
            self.list.setColumnWidth(NAME, 300)
        groups = {}
        for number, (book, remark) in enumerate(self.found):
            groups.setdefault(remark.kind if by_kind else str(id(book)), []).append((number, book, remark))
        for key, entries in groups.items():
            header, count = QTreeWidgetItem(self.list), len(entries)
            name = KINDS.get(key, key) if by_kind else title_of(entries[0][1])
            header.setText(NAME, name)
            header.setToolTip(NAME, wrap(name))
            header.setData(NAME, Qt.UserRole, key)
            header.setFirstColumnSpanned(True)
            self.list.as_heading(header, NAME, f"{count} {'book' if by_kind else 'remark'}{'' if count == 1 else 's'}")
            for number, book, remark in entries:
                line = QTreeWidgetItem(header)
                line.setData(NAME, Qt.UserRole, number)
                for column, text in ((NAME, title_of(book) if by_kind else remark.text), (REMARK, remark.text), (FIX, self.about_fix(remark))):
                    line.setText(column, text)
                    line.setToolTip(column, wrap(text))
                self.lines.append(line)
            header.setExpanded(not self.closed.get(key, count > MANY))
        self.list.blockSignals(False)
        self.list.doItemsLayout()           # until then it cannot scroll that far
        self.list.verticalScrollBar().setValue(scrolled)

    def select(self, numbers):
        """These of the remarks in self.found. If there is only one and its header is closed, the header is selected."""
        lines = [self.lines[number] for number in numbers]
        self.list.blockSignals(True)
        self.list.clearSelection()
        if len(lines) > 1:
            for line in lines:
                line.parent().setExpanded(True)
        elif lines and not lines[0].parent().isExpanded():
            lines = [lines[0].parent()]
        if lines:
            self.list.setCurrentItem(lines[0], NAME, QItemSelectionModel.NoUpdate)
        for line in lines:
            line.setSelected(True)
        self.list.blockSignals(False)
        self._can_do()

    def _selected_numbers(self):
        """Places in self.found. A header stands for everything below it."""
        numbers = set()
        for item in self.list.selectedItems():
            lines = [item] if item.parent() else [item.child(n) for n in range(item.childCount())]
            numbers.update(line.data(NAME, Qt.UserRole) for line in lines)
        return sorted(numbers)

    def _selected(self):
        return [self.found[number] for number in self._selected_numbers()]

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
        self.select([number for number, (_, remark) in enumerate(self.found) if remark.fix])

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

    def _double_clicked(self, item):
        # Below a kind of remark there can be hundreds of books, which nobody wants to open with a double click.
        if self.order.currentIndex() and not item.parent():
            item.setExpanded(not item.isExpanded())
        else:
            self.open_books()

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
