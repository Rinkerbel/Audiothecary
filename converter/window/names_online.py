"""The window that looks online for chapter names: at the sites that have them, with a model that searches the web, or in the
browser."""

import html
import threading

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton,
    QSplitter, QVBoxLayout, QWidget,
)

from converter import journal
from converter.books import settings
from converter.online import ask_names, lookup
from converter.window.listen_dialog import _save, _saved
from converter.window.widgets import OkCancel, wrap
from converter.window.work import Work


class _Signals(QObject):
    ready = Signal(int, object, str)


class NamesOnline(QDialog):
    """chosen() is the lookup.NameList that was picked. Only the sites are asked without a click."""

    def __init__(self, book, sources, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Look online for chapter names")
        self.count, self.sources = len(book.chapters), sources
        self.lists, self.number, self.stopped = [], 0, threading.Event()
        self.signals = _Signals()
        self.signals.ready.connect(self._answered)
        self.book = book
        self.title, self.author = QLineEdit(lookup._simple(book.title)), QLineEdit(book.author)
        self.title.setPlaceholderText("Title")
        self.author.setPlaceholderText("Author")
        self.go = QPushButton("Search")
        self.go.setToolTip(wrap("Looks for the printed book on " + " and ".join(source.name for source in sources)))
        self.go.setVisible(bool(sources))
        self.go.clicked.connect(self.search)
        self._make_asking()
        line = QHBoxLayout()
        line.addWidget(self.title, 2)
        line.addWidget(self.author, 1)
        line.addWidget(self.go)
        for edit in (self.title, self.author):
            edit.returnPressed.connect(self.search)
        self.status = QLabel(wordWrap=True)
        self.editions = QListWidget()
        self.names = QPlainTextEdit(readOnly=True)
        self.origin = QLabel(wordWrap=True, openExternalLinks=True, textFormat=Qt.RichText,
                             textInteractionFlags=Qt.TextBrowserInteraction)
        right = QWidget()
        inside = QVBoxLayout(right)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.addWidget(self.names, 1)
        inside.addWidget(self.origin)
        self.editions.currentRowChanged.connect(self._show)
        halves = QSplitter(Qt.Horizontal, childrenCollapsible=False)
        halves.addWidget(self.editions)
        halves.addWidget(right)
        self.box = OkCancel(self)
        for button in (self.go, self.ask, self.get_key, self.see_models, self.browser, self.paste, *self.box.buttons()):
            button.setAutoDefault(False)
        layout = QVBoxLayout(self)
        layout.addLayout(line)
        layout.addLayout(self.asking)
        layout.addWidget(self.about_models)
        layout.addLayout(self.browsing)
        layout.addWidget(self.status)
        layout.addWidget(halves, 1)
        layout.addWidget(self.box)
        self.resize(860, 580)
        settings.keep_size(self, "names_online_2", halves=halves)
        self._show(-1)
        if self.title.text():
            self.search()

    # ---- a model that searches the web, or the browser

    def _make_asking(self):
        self.work = Work(self)
        self.where, self.model = QComboBox(), QComboBox(editable=True)
        self.where.setAccessibleName("Service")
        self.model.setAccessibleName("Model")
        self.model.setMinimumWidth(190)
        for one in ask_names.SEARCHERS:
            self.where.addItem(ask_names.service_of(one).name, one)
        keys = [one.key for one in ask_names.SEARCHERS]
        # The one of the last time, or else one that has a key already.
        chosen = _saved("names_with") or next((key for key in keys if _saved(key + "_key")), keys[0])
        self.where.setCurrentIndex(keys.index(chosen) if chosen in keys else 0)
        self.key = QLineEdit(echoMode=QLineEdit.Password)
        self.key.setPlaceholderText("Your key")
        self.key.setToolTip(wrap("If you have a key of this service for finding chapters by listening, it is the same one. It is kept as plain text in "
                                 "settings.ini, and given to nobody else."))
        self.get_key = QPushButton("Get one…")
        self.get_key.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(ask_names.service_of(self.searcher).keys)))
        self.see_models = QPushButton("See models…")
        self.see_models.setToolTip(wrap("Opens the page where the service says which models it has"))
        self.see_models.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.searcher.page)))
        self.ask = QPushButton("Ask")
        self.ask.clicked.connect(self.ask_model)
        self.asking = QHBoxLayout()
        self.asking.addWidget(QLabel("With your own key:"))
        for thing, share in ((self.where, 0), (self.model, 0), (self.see_models, 0), (self.key, 1), (self.get_key, 0), (self.ask, 0)):
            self.asking.addWidget(thing, share)
        self.about_models = QLabel(wordWrap=True)
        self.place = QComboBox()
        self.place.setAccessibleName("Where to ask")
        self.place.addItems(list(ask_names.PLACES))
        self.place.setCurrentText(_saved("names_place") or "Google")
        self.browser = QPushButton("Ask in the browser")
        self.browser.setToolTip(wrap("Google opens its search with AI, which needs no account. For the others the question is "
                                     "copied, so that you can paste it there."))
        self.browser.clicked.connect(self.ask_in_browser)
        self.paste = QPushButton("Paste the answer")
        self.paste.setToolTip(wrap("Takes the list of names that you copied, with a name on every line"))
        self.paste.clicked.connect(self.paste_answer)
        self.browsing = QHBoxLayout()
        self.browsing.addWidget(QLabel("Or without a key:"))
        self.browsing.addWidget(self.place)
        self.browsing.addWidget(self.browser)
        self.browsing.addWidget(self.paste)
        self.browsing.addStretch()
        self.where.currentIndexChanged.connect(self._other_service)
        self.key.textChanged.connect(self._can_ask)
        self.title.textChanged.connect(self._can_ask)
        self._other_service()

    @property
    def searcher(self):
        return self.where.currentData()

    def _other_service(self):
        one = self.searcher
        self.model.clear()
        self.model.addItems(one.models)
        self.model.setCurrentText(_saved(one.key + "_names_model") or one.models[0])
        self.key.setText(_saved(one.key + "_key"))
        self.about_models.setText(one.about)
        self._can_ask()

    def _wanted(self):
        """The book as it is typed here, with the rest of its tags."""
        tags = {name: self.book.get(name) or "" for name in ("narrator", "series", "part")}
        return ask_names.Wanted(self.title.text().strip(), self.author.text().strip(), **tags)

    def _can_ask(self):
        self.get_key.setVisible(not self.key.text().strip())
        self.ask.setText("Stop" if self.work.busy else "Ask")
        self.ask.setEnabled(self.work.busy or bool(self.key.text().strip() and self.title.text().strip()))
        self.browser.setEnabled(bool(self.title.text().strip()))

    def ask_model(self):
        if self.work.busy:
            self.work.stop()
            self.status.setText("Stopped.")
            self._can_ask()
            return
        one, key, model = self.searcher, self.key.text().strip(), self.model.currentText().strip()
        book = self._wanted()
        journal.hide([key])
        _save("names_with", one.key)
        _save(one.key + "_key", key)
        _save(one.key + "_names_model", model if model != one.models[0] else "")
        name = ask_names.service_of(one).name
        journal.say(f"Asking {name} for the chapters of {book.title} {book.author}")

        def then(answer, problem):
            if problem:
                said = str(problem) if isinstance(problem, lookup.LookupFailed) else (
                    f"{name} does not work: {type(problem).__name__}: {problem}")
                journal.say(said)
                self.status.setText(said)
            else:
                journal.say(f"{name} gave {len(answer.names)} names, with {len(answer.sources)} sources")
                self._add(answer)
                self.status.setText("Compare these names with a source before you use them, because a model can be wrong.")
            self._can_ask()
        self.status.setText(f"{name} searches the web. This can take a minute.")
        self.work.start(lambda stopped, _: ask_names.ask(one, key, model, book, stopped), then)
        self._can_ask()

    def ask_in_browser(self):
        book = self._wanted()
        place = self.place.currentText()
        _save("names_place", place if place != "Google" else "")
        QGuiApplication.clipboard().setText(ask_names.for_browser(book))
        QDesktopServices.openUrl(QUrl(ask_names.browser_address(place, book)))
        self.status.setText(("" if place == "Google" else "The question is copied, so paste it there. ")
                            + "Copy the list of names in the browser, and then press Paste the answer.")

    def paste_answer(self):
        text = QGuiApplication.clipboard().text()
        asked = ask_names.question(self._wanted())
        names = [] if text.startswith(asked) else ask_names.names_in_text(text)
        if not names:
            self.status.setText("There is no list of names on the clipboard. Copy it in the browser first.")
            return
        self._add(ask_names.Answer("Pasted answer", names))
        self.status.setText("Look at these names before you use them. Lines that are not a chapter can be removed after OK.")

    def _add(self, answer):
        """Put an answer on top of the list and show it."""
        self.lists.insert(0, answer)
        self.editions.insertItem(0, QListWidgetItem(self._about(answer)))
        self.editions.setCurrentRow(0)
        self._show(0)

    @staticmethod
    def _about(one):
        return f"{len(one.names)} chapter{'' if len(one.names) == 1 else 's'}: {one.about}"

    @staticmethod
    def _origin(one):
        """Where the names of a model come from, with links."""
        def links(pairs):
            return ", ".join(f'<a href="{html.escape(address)}">{html.escape(text)}</a>' for text, address in pairs)
        if not isinstance(one, ask_names.Answer) or one.about == "Pasted answer":
            return ""
        said = f"Sources: {links(one.sources)}" if one.sources else (
            "<b>It named no source, so these names may be made up.</b>")
        return said + (f"<br>Google Search: {links(one.searches)}" if one.searches else "")

    # ---- the sites

    def search(self):
        title, author = self.title.text().strip(), self.author.text().strip()
        if not title or not self.sources:
            return
        self.stopped.set()
        self.stopped = stopped = threading.Event()
        self.number += 1
        number, sources = self.number, self.sources
        # What a model said or the user pasted stays.
        kept = [one for one in self.lists if isinstance(one, ask_names.Answer)]
        journal.say(f"Looking for the printed book {title} {author} on "
                    + ", ".join(source.name for source in sources))
        self._fill(kept)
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
        others = [one for one in self.lists if isinstance(one, ask_names.Answer)]
        self._fill(others + sorted(found, key=lambda one: len(one.names) != self.count))
        if self.work.busy or others:
            return              # what is said about those matters more
        self.status.setText(problems or (
            f"Your book has {self.count or 'no'} chapters. Names are filled in from the first chapter on."
            if found else f"{' and '.join(source.name for source in self.sources)} has no table of contents of this book, "
                          "as of most books. A model that searches the web may find one."))

    def _fill(self, lists):
        self.lists = lists
        self.editions.clear()
        for one in lists:
            self.editions.addItem(QListWidgetItem(self._about(one)))
        self.editions.setCurrentRow(0 if lists else -1)
        self._show(0)

    def _show(self, row):
        one = self.lists[row] if 0 <= row < len(self.lists) else None
        self.names.setPlainText("\n".join(one.names) if one else "")
        self.origin.setText(self._origin(one) if one else "")
        self.origin.setVisible(bool(self.origin.text()))
        self.box.button(OkCancel.Ok).setEnabled(bool(one))

    def chosen(self):
        return self.lists[self.editions.currentRow()]

    def done(self, result):
        self.stopped.set()
        self.work.stop()
        super().done(result)
