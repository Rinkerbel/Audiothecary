"""The window with what may need attention before books are converted."""

from PySide6.QtCore import QItemSelectionModel, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTreeWidgetItem, QVBoxLayout,
)

from converter.audio.engine import SEPARATOR
from converter.books import checks, settings
from converter.books.fields import as_shown, default_fields
from converter.books.history import State
from converter.window import look
from converter.window.folding_list import STAYS_CLOSED, FoldingList
from converter.window.many_books import title_of
from converter.window.widgets import StayingMenu, wrap

NAME, REMARK, FIX = range(3)
MANY = 20           # remarks. A header with more is closed at first, so that the others are not far below it
LABELS = {field.name: field.label for field in default_fields()}

ONLINE, SNAP, LISTEN = "online", "snap", "listen"       # fields of remarks that another window solves
OTHER = {ONLINE: "Look up…", SNAP: "Snap chapters…", LISTEN: "Go on listening…"}


class CheckDialog(QDialog):
    """Shows remarks(kinds, hidden) and asks for books to be opened with edit(books, field). The books that it changed
    itself are in fixed(books). hidden has the entries of the remarks that the user ignores.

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
        self.found, self.ignored = [], []
        self.order = QComboBox()
        self.order.addItems(["By what to do", "By book"])
        self.order.setAccessibleName("Order")
        self.order.setCurrentIndex(settings.store.value("Check/by_book", 0, int) if settings.store is not None else 0)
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
        self.fix, self.choose_fixes, self.open, self.ignore, self.what = (QPushButton(text) for text in (
            "Fix", "Select all with a fix", "Edit book…", "Ignore", "What to check"))
        self.fix.setToolTip(wrap("Gives the selected books what the column Fix says. The main window can undo it."))
        self.ignore.setToolTip(wrap("Ignored remarks are at the bottom of the list, and give no warning sign in the main window"))
        self.fix.clicked.connect(self.fix_selected)
        self.choose_fixes.clicked.connect(self.select_fixes)
        self.close_button = QPushButton("Close")
        self.open.clicked.connect(self.open_books)
        self.ignore.clicked.connect(self.ignore_selected)
        self.close_button.clicked.connect(self.reject)
        menu = StayingMenu(self.what)
        for kind, label in checks.KINDS.items():
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(kind in self.kinds)
            action.toggled.connect(lambda on, k=kind: self.choose(k, on))
        self.what.setMenu(menu)
        bottom = QHBoxLayout()
        for button in (self.fix, self.choose_fixes, self.open, self.ignore, self.what):
            button.setAutoDefault(False)
            bottom.addWidget(button)
        bottom.addStretch()
        bottom.addWidget(self.close_button)
        top = QHBoxLayout()
        top.addStretch()
        top.addWidget(self.list.fold_button)
        top.addWidget(self.order)
        layout = QVBoxLayout(self)
        if said:
            layout.addWidget(QLabel(said, wordWrap=True, textFormat=Qt.PlainText))
        layout.addLayout(top)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.count)
        layout.addLayout(bottom)
        self.resize(1000, 560)
        settings.keep_size(self, "check_books")
        self.refresh()

    @staticmethod
    def entry(book, remark):
        """What an ignored remark is remembered by. If the text changes, it is a new one."""
        return (book.key, remark.kind, remark.text)

    def refresh(self):
        place = next(iter(self._selected_numbers()), 0)
        order = {id(book): number for number, book in enumerate(self.books) if self.only is None or id(book) in self.only}
        kinds = [*dict.fromkeys(remark.kind for _, remark in self.more), *checks.KINDS]
        to_do_first = not self.order.currentIndex()

        def rank(entry):
            book, kind = order[id(entry[0])], (checks.to_do(entry[1]), kinds.index(entry[1].kind))
            return (kind, book) if to_do_first else (book, kind)
        everything = sorted((entry for entry in (*self.more, *checks.check(self.books, self.kinds)) if id(entry[0]) in order), key=rank)
        self.found = [entry for entry in everything if self.entry(*entry) not in self.hidden]
        self.ignored = [entry for entry in everything if self.entry(*entry) in self.hidden]
        self._fill(to_do_first)
        books = len({id(book) for book, _ in self.found})
        text = (f"{len(self.found)} remark{'' if len(self.found) == 1 else 's'} about {books} of "
                f"{len(order)} books" if self.found else "Nothing needs attention")
        self.count.setText(text + (f", {len(self.ignored)} ignored." if self.ignored else "."))
        self.select([min(place, len(self.found) - 1)] if self.found else [])

    def _fill(self, to_do_first):
        """A header for every book with its remarks below it, or for each of checks.TO_DO with its books. The ignored ones have the same
        headers below one of their own."""
        scrolled = self.list.verticalScrollBar().value()
        self.list.blockSignals(True)
        self.list.clear()
        self.lines, self.headers = [], {}       # the line of every remark, first of those in found and then in ignored
        # With a header for the book, its remarks have the room of its name too.
        self.list.setColumnHidden(REMARK, not to_do_first)
        self.list.headerItem().setText(NAME, "Book" if to_do_first else "Remark")
        self.list.header().setSectionResizeMode(NAME, QHeaderView.Interactive if to_do_first else QHeaderView.Stretch)
        self.list.header().setSectionResizeMode(REMARK, QHeaderView.Stretch)
        self.list.setColumnWidth(FIX, 270)
        if to_do_first:
            self.list.setColumnWidth(NAME, 300)
        for number, (book, remark) in enumerate([*self.found, *self.ignored]):
            above = [("ignored", "Ignored")] if number >= len(self.found) else []
            if to_do_first:
                to_do = checks.to_do(remark)
                above.append((str(to_do), checks.TO_DO[to_do]))
            else:
                above.append((str(id(book)), title_of(book)))
            line = QTreeWidgetItem(self._header(above))
            line.setData(NAME, Qt.UserRole, number)
            for column, text in ((NAME, title_of(book) if to_do_first else remark.text), (REMARK, remark.text), (FIX, self.about_fix(remark))):
                line.setText(column, text)
                line.setToolTip(column, wrap(text))
                if number >= len(self.found):
                    line.setForeground(column, look.faint(self.palette(), 0.6))
            self.lines.append(line)
        for key, header in self.headers.items():
            count = len(self._below(header))
            self.list.as_heading(header, NAME, f"{count} remark{'' if count == 1 else 's'}")
            if key == "ignored":
                header.setData(NAME, STAYS_CLOSED, True)
            if key.startswith("ignored"):
                header.setForeground(NAME, look.faint(self.palette(), 0.6))
            lines = header.childCount() if not header.child(0).childCount() else 0
            header.setExpanded(not self.closed.get(key, key == "ignored" or lines > MANY))
        self.list.blockSignals(False)
        self.list.show_fold()
        self.list.doItemsLayout()           # until then it cannot scroll that far
        self.list.verticalScrollBar().setValue(scrolled)

    def _header(self, above):
        """The last of these headers, as (key, name) from the outer one. Those that are not there yet are made."""
        item, whole = None, ""
        for key, name in above:
            whole = f"{whole}/{key}" if whole else key
            if whole not in self.headers:
                new = self.headers[whole] = QTreeWidgetItem(item or self.list)
                new.setText(NAME, name)
                new.setToolTip(NAME, wrap(name))
                new.setData(NAME, Qt.UserRole, whole)
                new.setFirstColumnSpanned(True)
            item = self.headers[whole]
        return item

    def _below(self, item):
        """All remarks below a header, as their lines, or the line itself."""
        return [line for n in range(item.childCount()) for line in self._below(item.child(n))] if item.childCount() else [item]

    def select(self, numbers):
        """These of the remarks in self.found, and behind those in self.ignored. If there is only one and it is below a closed header,
        that header is selected."""
        lines = [self.lines[number] for number in numbers]
        self.list.blockSignals(True)
        self.list.clearSelection()
        for line in lines:
            above, header = [], line
            while header := header.parent():
                above.append(header)
            if len(lines) > 1:
                for header in above:
                    header.setExpanded(True)
            else:
                lines = [next((header for header in reversed(above) if not header.isExpanded()), line)]
        if lines:
            self.list.setCurrentItem(lines[0], NAME, QItemSelectionModel.NoUpdate)
        for line in lines:
            line.setSelected(True)
        self.list.blockSignals(False)
        self.list.show_fold()
        self._can_do()

    def _selected_numbers(self):
        """As in select. A header stands for everything below it."""
        return sorted({line.data(NAME, Qt.UserRole) for item in self.list.selectedItems() for line in self._below(item)})

    def _selected(self):
        every = [*self.found, *self.ignored]
        return [every[number] for number in self._selected_numbers()]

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
        self.ignore.setEnabled(bool(chosen))
        self.ignore.setText("Stop ignoring" if chosen and self._all_ignored(chosen) else "Ignore")
        self.fix.setEnabled(fixes > 0)
        self.fix.setText(f"Fix ({fixes})" if fixes > 1 else "Fix")
        self.choose_fixes.setEnabled(any(remark.fix for _, remark in self.found))

    def _reorder(self, by_book):
        if settings.store is not None:
            settings.store.setValue("Check/by_book", by_book)
        self.refresh()

    def select_fixes(self):
        self.select([number for number, (_, remark) in enumerate(self.found) if remark.fix])

    def fix_selected(self):
        if books := checks.fix(self._selected()):
            self.fixed.emit(books)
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
        # Below other headers than that of a book there can be hundreds of books, which nobody wants to open with a double click.
        if item.childCount() and (not self.order.currentIndex() or item is self.headers.get("ignored")):
            item.setExpanded(not item.isExpanded())
        else:
            self.open_books()

    def _all_ignored(self, chosen):
        return all(self.entry(*entry) in self.hidden for entry in chosen)

    def ignore_selected(self):
        """Or no longer, if they all are."""
        chosen = self._selected()
        entries = {self.entry(*entry) for entry in chosen}
        self.hidden = self.hidden - entries if self._all_ignored(chosen) else self.hidden | entries
        self.changed.emit()
        self.refresh()

    def choose(self, kind, on):
        (self.kinds.add if on else self.kinds.discard)(kind)
        self.changed.emit()
        self.refresh()
