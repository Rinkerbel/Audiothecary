"""The window that looks online for chapter names: at the sites that have them, with a model that searches the web, or in the
browser."""

import html
import threading
from types import SimpleNamespace

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton, QRadioButton, QStackedWidget,
    QVBoxLayout, QWidget,
)

from converter import journal
from converter.audio import listening, title_match
from converter.audio.engine import chapter_problem, from_the_start
from converter.books import settings
from converter.online import ask_names, lookup
from converter.window.chatbot_list import ChatbotList
from converter.window.listen_dialog import _save, _saved
from converter.window.names_lists import FoundLists, TitlesTable
from converter.window.series_view import small_font
from converter.window.sites_button import SitesButton
from converter.window.widgets import OkCancel, OneLine, Splitter, wrap
from converter.window.work import Message, Work

PASTED = "Pasted answer"
IN_ORDER = "#in-order"      # the link that switches between the two ways to fill a list in


class _Sites:
    """The sites with chapters, as the button to choose them wants it. One of them is enough here."""
    fewest = 1

    def __init__(self, sources, left_out):
        self.possible = {source.name: source for source in sources}
        self.leave_out(left_out)

    def leave_out(self, names):
        self.sources = {name: source for name, source in self.possible.items() if name not in names} or self.possible


class NamesOnline(QDialog):
    """chosen() is the lookup.NameList that was picked. Only the sites are asked without a click."""

    def __init__(self, book, sources, parent=None, region="", now=None, can_listen=False):
        """now has the titles of the chapters, if the user changed those of the book. If it closes with listens, the user wants
        to find the titles of chosen() by listening."""
        super().__init__(parent)
        self.setWindowTitle("Look online for chapter titles")
        now = [name for _, name in book.chapters] if now is None else now
        self.now, self.count, self.region = now, len(now), region
        self.in_order = False       # whether the list is filled in from the first chapter on, because the user wants that
        self.choice = SimpleNamespace(left_out=set(_saved("names_left_out").split("|")) - {""})
        self.sites = _Sites(sources, self.choice.left_out)
        self.waiting, self.said, self.picked = [], {}, None     # sites, what each one had, and the list that the user wants
        self.kept_match = None, None
        self.lists, self.number, self.stopped = [], 0, threading.Event()
        self.answers = Message(self)
        self.answers.connect(self._answered)
        self.book = book
        self.title, self.author = QLineEdit(lookup._simple(book.title)), QLineEdit(book.author)
        self.title.setPlaceholderText("Title")
        self.author.setPlaceholderText("Author")
        self.go = QPushButton("Search")
        self.go.clicked.connect(self._search_or_stop)
        self.which = SitesButton(self.choice, self._other_sites)
        self.which.setToolTip(wrap("Which sites to search for chapters"))
        self.progress, self.about_sites = QProgressBar(textVisible=False), OneLine()
        self.progress.setRange(0, 0)
        self.progress.setFixedHeight(4)
        self.progress.setAccessibleName("Searching")
        policy = self.progress.sizePolicy()
        policy.setRetainSizeWhenHidden(True)        # nothing moves when the search ends
        self.progress.setSizePolicy(policy)
        search = QHBoxLayout()
        search.addWidget(self.title, 2)
        search.addWidget(self.author, 1)
        search.addWidget(self.which)
        search.addWidget(self.go)
        for edit in (self.title, self.author):
            edit.returnPressed.connect(self.search)
        top = QVBoxLayout(spacing=3)
        top.addLayout(search)
        top.addWidget(self.progress)
        self.editions, self.names = FoundLists(), TitlesTable(now)
        self.can_listen, self.listens = can_listen, False
        self.listen = QPushButton("Find these by listening…")
        self.listen.setToolTip(wrap("Listens where in the book the reader says these titles, so that every one of them gets a chapter"))
        self.listen.clicked.connect(self._find_by_listening)
        self.origin = QLabel(wordWrap=True, textFormat=Qt.RichText, textInteractionFlags=Qt.TextBrowserInteraction)
        self.origin.linkActivated.connect(self._follow_link)
        right = QWidget()
        inside = QVBoxLayout(right)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.addWidget(self.names, 1)
        below = QHBoxLayout()
        below.addWidget(self.origin, 1)
        below.addWidget(self.listen, 0, Qt.AlignTop)
        inside.addLayout(below)
        self.editions.currentRowChanged.connect(self._pick)
        halves = Splitter(Qt.Horizontal, childrenCollapsible=False)
        halves.addWidget(self.editions)
        halves.addWidget(right)
        halves.setSizes([360, 520])
        self.box = OkCancel(self)
        asking = self._make_asking()
        for button in (self.go, self.listen, self.ask, self.get_key, self.browser, self.paste, *self.box.buttons()):
            button.setAutoDefault(False)
        bottom = QHBoxLayout()
        bottom.addWidget(self.about_sites, 1)
        bottom.addWidget(self.box)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(halves, 1)
        layout.addWidget(asking)
        layout.addLayout(bottom)
        self._other_service()       # shows and hides buttons, which are windows of their own until they are in a layout
        self.which.show_source(self.sites)
        self.which.setVisible(len(self.sites.possible) > 1)
        self.go.setVisible(bool(self.sites.possible))
        self.progress.hide()
        self.resize(900, 640)
        settings.keep_size(self, "names_online_3", halves=halves)
        self._show(-1)
        self._say_sites()
        if self.title.text():
            self.search()

    # ---- a model that searches the web, or the browser

    def _make_asking(self):
        """The box to ask a chatbot, with one of the two ways at a time."""
        self.work, self.told = Work(self), {}       # told is what happened last, for each way
        self.with_key, self.in_browser = QRadioButton("With your own key"), QRadioButton("In the browser")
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
        self.get_key = QPushButton("Get a key…")
        self.get_key.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(ask_names.service_of(self.searcher).keys)))
        self.ask = QPushButton("Ask")
        self.ask.clicked.connect(self.ask_model)
        self.place = ChatbotList(ask_names.PLACES)
        self.place.setAccessibleName("Where to ask")
        self.place.choose(_saved("names_place"))
        self.browser = QPushButton("Ask in the browser")
        self.browser.setToolTip(wrap("The question is copied too, so that you can paste it if the page opens without it"))
        self.browser.clicked.connect(self.ask_in_browser)
        self.paste = QPushButton("Paste the answer")
        self.paste.setToolTip(wrap("Takes the list of titles that you copied, with a title on every line"))
        self.paste.clicked.connect(self.paste_answer)
        self.ways = QStackedWidget()
        for things in ((self.place, self.browser, self.paste), (self.where, self.model, self.key, self.get_key, self.ask)):
            page = QWidget()
            line = QHBoxLayout(page)
            line.setContentsMargins(0, 0, 0, 0)
            for thing in things:
                line.addWidget(thing, 1 if thing is self.key else 0)
            if self.key not in things:
                line.addStretch()
            self.ways.addWidget(page)
        self.status = QLabel(wordWrap=True, openExternalLinks=True, textFormat=Qt.RichText,
                             textInteractionFlags=Qt.TextBrowserInteraction)
        self.status.setFont(small_font(self.status.font()))
        self.status.setForegroundRole(QPalette.PlaceholderText)
        heading = QLabel("Not in the list? Ask a chatbot")
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        choice = QHBoxLayout(spacing=16)
        for thing in (heading, self.in_browser, self.with_key):
            choice.addWidget(thing)
        choice.addStretch()
        box = QFrame()
        box.setFrameShape(QFrame.StyledPanel)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)
        layout.addLayout(choice)
        layout.addWidget(self.ways)
        layout.addWidget(self.status)
        # Somebody with a key most likely wants to use it.
        way = _saved("names_way") or ("key" if any(_saved(key + "_key") for key in keys) else "browser")
        (self.with_key if way == "key" else self.in_browser).setChecked(True)
        self.with_key.toggled.connect(self._other_way)
        self.place.currentIndexChanged.connect(self._other_place)
        self.where.currentIndexChanged.connect(self._other_service)
        self.key.textChanged.connect(self._can_ask)
        self.title.textChanged.connect(self._can_ask)
        for edit in (self.title, self.author):      # a long one does not fit in an address
            edit.textChanged.connect(self._show_way)
        return box

    def _other_way(self):
        _save("names_way", "key" if self.with_key.isChecked() else "browser")
        self._show_way()

    def _other_place(self):
        self.told.pop("browser", None)
        self._show_way()

    def _tell(self, way, text):
        self.told[way] = text
        self._show_way()

    def _show_way(self):
        """The fields of the way that is chosen, with what happened there or else how it works."""
        way = "key" if self.with_key.isChecked() else "browser"
        self.ways.setCurrentIndex(way == "key")
        if way == "key":
            usual = self.searcher.about
        else:
            place = self.place.currentData()
            _, asked = ask_names.browser_address(place, *self._typed())
            usual = (f"This copies the question and opens {place.name}. Paste it there, copy" if not asked else
                     f"This opens {place.name} with the question. Copy" if place.sends else
                     f"This opens {place.name} with the question filled in. Send it, copy")
            usual += " the list that you get, and then press Paste the answer."
            if place.account:
                usual += f" You have to be signed in to {place.name}."
        text = html.escape(self.told.get(way) or usual)
        if way == "key":
            text += f' <a href="{html.escape(self.searcher.page)}">See models</a>'
        self.status.setText(text)

    @property
    def searcher(self):
        return self.where.currentData()

    def _other_service(self):
        one = self.searcher
        self.model.clear()
        self.model.addItems(one.models)
        self.model.setCurrentText(_saved(one.key + "_names_model") or one.models[0])
        self.key.setText(_saved(one.key + "_key"))
        if not self.work.busy:
            self.told.pop("key", None)
        self._show_way()
        self._can_ask()

    def _typed(self):
        return self.title.text().strip(), self.author.text().strip()

    def _can_ask(self):
        self.get_key.setVisible(not self.key.text().strip())
        self.ask.setText("Stop" if self.work.busy else "Ask")
        self.ask.setEnabled(self.work.busy or bool(self.key.text().strip() and self.title.text().strip()))
        self.browser.setEnabled(bool(self.title.text().strip()))

    def ask_model(self):
        if self.work.busy:
            self.work.stop()
            self._tell("key", "Stopped.")
            self._can_ask()
            return
        one, key, model = self.searcher, self.key.text().strip(), self.model.currentText().strip()
        title, author = self._typed()
        journal.hide([key])
        _save("names_with", one.key)
        _save(one.key + "_key", key)
        _save(one.key + "_names_model", model if model != one.models[0] else "")
        name = ask_names.service_of(one).name
        journal.say(f"Asking {name} for the chapters of {title} {author}")

        def then(answer, problem):
            if problem:
                said = str(problem) if isinstance(problem, lookup.LookupFailed) else (
                    f"{name} does not work: {type(problem).__name__}: {problem}")
                journal.say(said)
                self._tell("key", said)
            else:
                journal.say(f"{name} gave {len(answer.names)} titles, with {len(answer.sources)} sources")
                self._add(answer)
                self._tell("key", "Compare these titles with a source before you use them, because a model can be wrong.")
            self._can_ask()
        self._tell("key", f"{name} searches the web. This can take a minute.")
        self.work.start(lambda stopped, _: ask_names.ask(one, key, model, title, author, stopped), then)
        self._can_ask()

    def ask_in_browser(self):
        title, author = self._typed()
        place = self.place.currentData()
        address, asked = ask_names.browser_address(place, title, author)
        _save("names_place", place.name if place != ask_names.PLACES[0] else "")
        QGuiApplication.clipboard().setText(ask_names.for_browser(title, author))
        QDesktopServices.openUrl(QUrl(address))
        self._tell("browser", ("The question is copied, so paste it there. " if not asked else
                               "" if place.sends else "Send the question there. ")
                            + "Copy the list of titles in the browser, and then press Paste the answer.")

    def paste_answer(self):
        text = QGuiApplication.clipboard().text()
        asked = ask_names.question(*self._typed()).split()     # by word, because a page can change the empty lines
        names = [] if text.split()[:len(asked)] == asked else ask_names.names_in_text(text)
        if not names:
            self._tell("browser", "This answer says that the chapters were not found." if ask_names.says_nothing(text) else
                                "There is no list of titles on the clipboard. Copy it in the browser first.")
            return
        self._add(ask_names.Answer(PASTED, names))
        self._tell("browser", "Look at these titles before you use them."
                            if self.count else "")

    def _add(self, answer):
        """Put an answer on top of the list and show it."""
        self.picked, self.in_order = answer, False
        self._fill([answer, *self.lists])

    @staticmethod
    def _origin(one):
        """Where the names of a model come from, with links."""
        def links(pairs):
            return ", ".join(f'<a href="{html.escape(address)}">{html.escape(text)}</a>' for text, address in pairs)
        if not isinstance(one, ask_names.Answer) or one.about == PASTED:
            return ""
        said = f"Sources: {links(one.sources)}" if one.sources else (
            "<b>It named no source, so these titles may be made up.</b>")
        return said + (f"<br>Google Search: {links(one.searches)}" if one.searches else "")

    # ---- the sites

    def _search_or_stop(self):
        if self.waiting:
            self._stop()
            self._say_sites("Stopped.")
        else:
            self.search()

    def _stop(self):
        self.stopped.set()
        self.number += 1        # what still arrives is of no use
        self.waiting = []

    def _other_sites(self):
        self.which.use()
        _save("names_left_out", "|".join(sorted(self.choice.left_out)))
        self.search()

    def search(self):
        (title, author), sources = self._typed(), list(self.sites.sources.values())
        if not title or not sources:
            return
        self._stop()
        self.stopped = stopped = threading.Event()
        number, book, region = self.number, self.book, self.region
        self.waiting, self.said = [source.name for source in sources], {}
        journal.say(f"Looking for chapter titles of {title} {author} on {', '.join(self.waiting)}")
        # What a model said or the user pasted stays.
        self._fill([one for one in self.lists if isinstance(one, ask_names.Answer)])
        self._say_sites()

        def work(source):
            found, problem = [], ""
            try:
                if source.has_names:
                    found += lookup.book_names(source, title, author, stopped)
                if source.has_chapters:
                    found += lookup.recording_names(source, title, author, book, region, stopped)
            except lookup.Stopped:
                return
            except Exception as error:
                problem = (str(error) if isinstance(error, lookup.LookupFailed)
                           else f"{source.name} does not work: {type(error).__name__}: {error}")
            self.answers.emit(number, source.name, found, problem)
        for source in sources:
            threading.Thread(target=work, args=(source,), daemon=True).start()

    def _answered(self, number, site, found, problem):
        if number != self.number:
            return
        self.waiting.remove(site)
        self.said[site] = problem
        journal.say("  " + (problem or f"{site}: {f'{len(found)} found' if found else 'nothing'}"), not problem)
        answers = [one for one in self.lists if isinstance(one, ask_names.Answer)]
        lists = [one for one in self.lists if not isinstance(one, ask_names.Answer)] + found
        # A list as long as the book most likely is the right one, and names say more than numbers.
        lists.sort(key=lambda one: (len(one.names) != self.count, all(map(lookup._is_generic, one.names))))
        self._fill(answers + lists)
        self._say_sites()

    def _say_sites(self, text=""):
        """What is searched now, and what the sites had."""
        self.progress.setVisible(bool(self.waiting))
        self.go.setText("Stop" if self.waiting else "Search")
        said = [f"Searching {', '.join(self.waiting)}…"] if self.waiting else [text] if text else []
        said += [problem if problem.endswith(".") else problem + "." for problem in self.said.values() if problem]
        found = {one.site for one in self.lists}
        if nothing := [site for site, problem in self.said.items() if not problem and site not in found]:
            said.append(f"Nothing at {' and '.join(filter(None, (', '.join(nothing[:-1]), nothing[-1])))}.")
        if not self.waiting:
            said.append(f"Your book has {self.count or 'no'} chapter{'' if self.count == 1 else 's'}.")
        self.about_sites.setText(" ".join(said))

    def _fill(self, lists):
        """What the user picked stays selected when more is found."""
        self.lists = lists
        row = next((row for row, one in enumerate(lists) if one is self.picked), 0)
        self.editions.blockSignals(True)
        self.editions.clear()
        for one in lists:
            self.editions.add(one, len(one.names) == self.count or bool(self.with_times(one)), bool(self._timed(one)))
        self.editions.setCurrentRow(row if lists else -1)
        self.editions.blockSignals(False)
        self._show(row)

    def _pick(self, row):
        self.picked = self.lists[row] if 0 <= row < len(self.lists) else None
        self.in_order = False
        self._show(row)

    def _show(self, row):
        one = self.lists[row] if 0 <= row < len(self.lists) else None
        self.names.show_titles(self._lines(one), [start for start, _ in self.with_times(one)] if one else [])
        self.origin.setText("<br>".join(filter(None, [self._left_out(one), self._origin(one)])) if one else "")
        self.origin.setVisible(bool(self.origin.text()))
        self.listen.setVisible(bool(one and self.can_listen and not self.with_times(one) and self.matched(one).left
                                    and len(self.to_hear(one)) >= listening.FEWEST))
        self.box.button(OkCancel.Ok).setEnabled(bool(one))

    def matched(self, one):
        """The title_match.Matched of a list, as the table shows it."""
        return title_match.from_the_first(one.names, self.now) if self.in_order else self._best_match(one)

    def _best_match(self, one):
        """Kept, because the window needs it several times and it takes a moment for a very long book."""
        if self.kept_match[0] is not one:
            self.kept_match = one, title_match.match(one.names, self.now)
        return self.kept_match[1]

    def _lines(self, one):
        """What the table shows of a list."""
        if not one:
            return [(row, name, "") for row, name in enumerate(self.now, 1)]
        if chapters := self.with_times(one):        # it can have an opening that is not in the list
            now = [*self.now, *[""] * len(chapters)]
            return [(row, before, name) for row, (before, (_, name)) in enumerate(zip(now, chapters), 1)]
        if not self.now:            # the first one becomes a chapter
            return [("" if row else 1, "", name) for row, name in enumerate(one.names)]
        matched = self.matched(one)
        titles = matched.titles
        return [("", "", one.names[place]) if row is None else (row + 1, self.now[row], titles[row]) for row, place in matched.lines]

    def _follow_link(self, address):
        if address == IN_ORDER:
            self.in_order = not self.in_order
            self._show(self.editions.currentRow())
        else:
            QDesktopServices.openUrl(QUrl(address))

    def with_times(self, one):
        """The chapters of a list that brings its own times, or nothing if only its titles can be used. A single chapter is
        the whole book, so nothing is lost if others take its place. More of them may have been put right by the user."""
        return self._timed(one) if self.count < 2 else []

    def _timed(self, one):
        """The chapters of a list whose own times fit this recording, or nothing."""
        if len(one.names) < 2 or len(one.starts) != len(one.names):
            return []
        chapters = from_the_start(list(zip(one.starts, one.names)))
        return [] if chapter_problem(chapters, self.book.duration) else chapters

    def _left_out(self, one):
        """What OK does with a list if that is not just one title for each chapter, and why."""
        if self.with_times(one):
            return ""
        if not self.count:
            return ("Your book has no chapters, and these titles have no times that fit it. The first one starts with the book, and the "
                    "others get into the list without a time.")
        matched = self.matched(one)
        said, stay, early = [], self.count - len(matched.places), len(matched.early)
        waiting = len(matched.left) - early
        if matched.recognised:
            if stay:
                said.append("1 chapter keeps its title, because it is not in this list." if stay == 1 else
                            f"{stay} chapters keep their titles, because they are not in this list.")
            if waiting:
                said.append("1 title has no chapter, so it gets into the list without a time." if waiting == 1 else
                            f"{waiting} titles have no chapter, so they get into the list without a time.")
        elif waiting:
            said.append(f"{len(one.names)} titles for {self.count} chapter{'' if self.count == 1 else 's'}. Those that are left over get "
                        "into the list without a time.")
        if early:
            said.append(f"{early} title{' is' if early == 1 else 's are'} not used, because nothing can come before your first chapter.")
        if self._timed(one):
            said.append("Its times are not used, because your book has chapters already.")
        # Only if it makes a difference.
        if self._best_match(one).places != title_match.from_the_first(one.names, self.now).places:
            said.append(f'<a href="{IN_ORDER}">' + ("Match them to your chapters" if self.in_order else
                                                   "Fill them in from the first chapter on") + "</a>")
        return " ".join(said)

    @staticmethod
    def to_hear(one):
        return [name for name in one.names if name.strip()]

    def called(self, one):
        """What the listening window calls this list."""
        count = len(self.to_hear(one))
        if one.about == PASTED:
            return f"{count} titles that you pasted"
        return f"{count} titles from {one.site or one.about.partition(', ')[0]}"

    def _find_by_listening(self):
        self.listens = True
        self.accept()

    def chosen(self):
        return self.lists[self.editions.currentRow()]

    def done(self, result):
        self.stopped.set()
        self.work.stop()
        super().done(result)
