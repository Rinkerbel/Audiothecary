"""The window with the chapter names of a printed book, for a book whose recording has none."""

import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QSplitter,
    QVBoxLayout,
)

from converter import journal
from converter.books import settings
from converter.online import lookup
from converter.window.widgets import OkCancel


class _Signals(QObject):
    ready = Signal(int, object, str)


class NamesOnline(QDialog):
    """chosen() is the lookup.NameList that was picked."""

    def __init__(self, book, sources, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Chapter names of the printed book, from {' and '.join(source.name for source in sources)}")
        self.count, self.sources = len(book.chapters), sources
        self.lists, self.number, self.stopped = [], 0, threading.Event()
        self.signals = _Signals()
        self.signals.ready.connect(self._answered)
        self.title, self.author = QLineEdit(lookup._simple(book.title)), QLineEdit(book.author)
        self.title.setPlaceholderText("Title")
        self.author.setPlaceholderText("Author")
        self.go = QPushButton("Search")
        self.go.clicked.connect(self.search)
        line = QHBoxLayout()
        line.addWidget(self.title, 2)
        line.addWidget(self.author, 1)
        line.addWidget(self.go)
        for edit in (self.title, self.author):
            edit.returnPressed.connect(self.search)
        self.status = QLabel(wordWrap=True)
        self.editions = QListWidget()
        self.names = QPlainTextEdit(readOnly=True)
        self.editions.currentRowChanged.connect(self._show)
        halves = QSplitter(Qt.Horizontal, childrenCollapsible=False)
        halves.addWidget(self.editions)
        halves.addWidget(self.names)
        self.box = OkCancel(self)
        for button in (self.go, *self.box.buttons()):
            button.setAutoDefault(False)
        layout = QVBoxLayout(self)
        layout.addLayout(line)
        layout.addWidget(self.status)
        layout.addWidget(halves, 1)
        layout.addWidget(self.box)
        self.resize(780, 480)
        settings.keep_size(self, "names_online", halves=halves)
        self._show(-1)
        if self.title.text():
            self.search()

    def search(self):
        title, author = self.title.text().strip(), self.author.text().strip()
        if not title:
            return
        self.stopped.set()
        self.stopped = stopped = threading.Event()
        self.number += 1
        number, sources = self.number, self.sources
        journal.say(f"Looking for the printed book {title} {author} on "
                    + ", ".join(source.name for source in sources))
        self.editions.clear()
        self.status.setText(f"Searching {', '.join(source.name for source in sources)}…")

        def work():
            found, problems = [], []
            for source in sources:
                try:
                    found += lookup.book_names(source, title, author, stopped)
                except lookup.Stopped:
                    return
                except Exception as error:
                    problems.append(str(error) if isinstance(error, lookup.LookupFailed)
                                    else f"{source.name} does not work: {type(error).__name__}: {error}")
            try:
                self.signals.ready.emit(number, found, " ".join(problems))
            except RuntimeError:
                pass        # the window is gone
        threading.Thread(target=work, daemon=True).start()

    def _answered(self, number, found, problems):
        if number != self.number:
            return
        # A list as long as the book most likely is the right one. Otherwise they stay in their order.
        journal.say(problems or f"Found {len(found)} lists of chapters")
        self.lists = sorted(found, key=lambda one: len(one.names) != self.count)
        for one in self.lists:
            self.editions.addItem(QListWidgetItem(f"{len(one.names)} chapters: {one.about}"))
        self.status.setText(problems or (
            f"Your book has {self.count or 'no'} chapters. Names are filled in from the first chapter on."
            if found else "No edition with a table of contents was found. Most books have none."))
        self.editions.setCurrentRow(0 if self.lists else -1)

    def _show(self, row):
        one = self.lists[row] if 0 <= row < len(self.lists) else None
        self.names.setPlainText("\n".join(one.names) if one else "")
        self.box.button(OkCancel.Ok).setEnabled(bool(one))

    def chosen(self):
        return self.lists[self.editions.currentRow()]

    def done(self, result):
        self.stopped.set()
        super().done(result)
