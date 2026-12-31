"""The window that looks online for chapter names: at the sites that have them, with a model that searches the web, or in the
browser."""

import html
import sys
import threading
import urllib.parse
from types import SimpleNamespace

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton, QRadioButton, QStackedWidget,
    QVBoxLayout, QWidget,
)

from converter import journal
from converter.audio import listening, title_match
from converter.audio.engine import VERSION, chapter_problem, from_the_start
from converter.books import settings
from converter.online import ask_names, lookup
from converter.window import look
from converter.window.chat_asker import make_asker, possible, tidy
from converter.window.listen_dialog import _save, _saved
from converter.window.names_lists import FoundLists, TitlesTable
from converter.window.series_view import small_font
from converter.window.sites_button import SitesButton
from converter.window.theme import follow
from converter.window.thinking import SIDE, GlowingBox, Thinking
from converter.window.widgets import MessageBox, OkCancel, OneLine, Splitter, wrap
from converter.window.work import Message, Work

SEARCHING = "Audiothecary is searching the web…"
REPORT = "https://github.com/Rinkerbel/Audiothecary/issues/new?"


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

    def __init__(self, book, sources, parent=None, region="", chapters=None, can_listen=False):
        """chapters are those of the book, if the user changed them. If it closes with listens, the user wants
        to find the titles of chosen() by listening."""
        super().__init__(parent)
        self.setWindowTitle("Look online for chapter titles")
        chapters = book.chapters if chapters is None else chapters
        self.starts, self.now = [start for start, _ in chapters], [name for _, name in chapters]
        self.count, self.region = len(chapters), region
        self.choice = SimpleNamespace(left_out=set(_saved("names_left_out").split("|")) - {""})
        self.sites = _Sites(sources, self.choice.left_out)
        self.asked = None       # the chatbot that was opened last
        self.browser_wanted = settings.store.value("Lookup/browser", "", str) if settings.store else ""
        self.reads, self.asker = possible(self.browser_wanted), None        # the asker is made when it is needed
        if self.reads:
            tidy()
        self.pastes = False     # whether there can be an answer to paste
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
        self.editions, self.names = FoundLists(), TitlesTable(self.now)
        self.can_listen, self.listens = can_listen, False
        self.listen = QPushButton("Find times by listening…")
        self.listen.setToolTip(wrap("Each title that the reader says gets a chapter there"))
        self.listen.clicked.connect(self._find_by_listening)
        self.origin = QLabel(wordWrap=True, textFormat=Qt.RichText, textInteractionFlags=Qt.TextBrowserInteraction,
                             openExternalLinks=True)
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
        for button in (self.go, self.listen, self.ask, self.get_key, self.browser, self.by_hand, self.paste, *self.box.buttons()):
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
        self.work, self.told, self.link = Work(self), {}, ""        # told is what happened last, for each way
        self.ended = {}         # whether that was a search that found something or nothing
        self.with_key, self.in_browser = QRadioButton("With your own key"), QRadioButton("Without a key")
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
        self.place = QComboBox()
        for one in ask_names.PLACES:
            self.place.addItem(one.name, one)
        self.place.setAccessibleName("Where to ask")
        self.place.setCurrentText(_saved("names_place"))        # one that is gone changes nothing
        self.browser = QPushButton("Ask")
        self.browser.clicked.connect(self.ask_in_page)
        self.by_hand = QPushButton("Open in browser")
        self.by_hand.setToolTip(wrap("Your own browser, where you can be signed in. The question is copied too, in case the page opens without it."))
        self.by_hand.clicked.connect(self.ask_in_browser)
        self.paste = QPushButton("Paste the answer")
        self.paste.clicked.connect(self.paste_answer)
        self.ways = QStackedWidget()
        for things in ((self.place, self.browser, self.by_hand, self.paste), (self.where, self.model, self.key, self.get_key, self.ask)):
            page = QWidget()
            line = QHBoxLayout(page)
            line.setContentsMargins(0, 0, 0, 0)
            for thing in things:
                line.addWidget(thing, 1 if thing is self.key else 0)
            if self.key not in things:
                line.addStretch()
            self.ways.addWidget(page)
        self.status = QLabel(wordWrap=True, textFormat=Qt.RichText, textInteractionFlags=Qt.TextBrowserInteraction)
        self.status.linkActivated.connect(self._follow)
        self.status.setFont(small_font(self.status.font()))
        self.status.setForegroundRole(QPalette.PlaceholderText)
        self.thinking = Thinking(self.status.font())
        self.risk, self.risk_sign, self.risk_text = QWidget(), QLabel(), QLabel(wordWrap=True)
        self.risk_text.setFont(self.status.font())
        line = QHBoxLayout(self.risk)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(5)
        line.addWidget(self.risk_sign, 0, Qt.AlignTop)
        line.addWidget(self.risk_text, 1)
        follow(self.risk, self._color_risk)
        texts = QVBoxLayout(spacing=3)
        texts.addWidget(self.status)
        texts.addWidget(self.risk)
        texts.addStretch()
        area = QWidget()
        said = QHBoxLayout(area)
        said.setContentsMargins(0, 0, 0, 0)
        said.addWidget(self.thinking, 0, Qt.AlignTop)
        said.addLayout(texts, 1)
        # Room for two lines and the warning, so that nothing moves when there is less to say.
        area.setMinimumHeight(max(SIDE, 3 * self.status.fontMetrics().lineSpacing() + 6))
        heading = QLabel("Not in the list? Ask a chatbot")
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        choice = QHBoxLayout(spacing=16)
        for thing in (heading, self.in_browser, self.with_key):
            choice.addWidget(thing)
        choice.addStretch()
        self.glowing = box = GlowingBox()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)
        layout.addLayout(choice)
        layout.addWidget(self.ways)
        layout.addWidget(area)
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

    def _tell(self, way, text, link="", found=None):
        """link is what stands behind the text of the browser, as HTML. found is whether a search found something, once it is over."""
        self.told[way], self.link = text, link
        if found and self.thinking.found is None and self.thinking.isVisibleTo(self):
            self.glowing.flash()
        self.ended[way] = found
        self._show_way()

    def _follow(self, link):
        if link == "show":
            self.asker.show()
        else:
            QDesktopServices.openUrl(QUrl(link))

    def _show_way(self):
        """The fields of the way that is chosen, with what happened there or else how it works."""
        way = "key" if self.with_key.isChecked() else "browser"
        self.ways.setCurrentIndex(way == "key")
        if way == "key":
            usual = self.searcher.about
        else:
            place, busy = self.place.currentData(), bool(self.asker and self.asker.busy)
            usual = (f"This asks {place.name} and reads the list that it finds." if self.reads else
                     f"This opens {place.name} in your browser. Copy the list that you get, and then press Paste the answer.")
            terms = (f' By asking, you agree to <a href="{html.escape(place.terms)}">the terms of {html.escape(place.name)}</a>.'
                     if self.reads else "")
            self.browser.setText("Stop" if busy else "Ask")
            self.browser.setVisible(self.reads)
            self.browser.setEnabled(bool(self.title.text().strip()))
            self.by_hand.setEnabled(not busy and bool(self.title.text().strip()))
            # Only somebody who has the answer somewhere else needs it.
            self.paste.setVisible(not self.reads or self.pastes)
            self.place.setEnabled(not busy)
            if self.reads and place.allows:
                self.risk_text.setText(self._risk_of(place))
        text = self.told.get(way) or usual
        searches = text.endswith("…")
        self.risk.setVisible(way == "browser" and self.reads and bool(place.allows) and not searches)
        self.glowing.glow(searches)
        if searches:
            self.thinking.say(text)
        elif self.told.get(way) and self.ended.get(way) is not None:
            self.thinking.end(self.ended[way])
        else:
            self.thinking.hide()
        marked = self.thinking.isVisibleTo(self)
        text = "" if searches else html.escape(text)
        if way == "key":
            text += "" if searches else f' <a href="{html.escape(self.searcher.page)}">See models</a>'
        else:
            text += self.link if self.told.get(way) else terms
        self.status.setText(text)
        self.status.setVisible(bool(text))
        self.status.setMinimumHeight(SIDE if marked and self.risk.isHidden() else 0)     # it stands beside what moves
        self.status.setAlignment(Qt.AlignLeft | (Qt.AlignVCenter if marked else Qt.AlignTop))

    def _color_risk(self):
        red, colors = look.tone(self.palette(), "bad"), self.palette()
        colors.setColor(QPalette.WindowText, red)
        self.risk_text.setPalette(colors)
        side = self.risk_text.fontMetrics().height()
        self.risk_sign.setPixmap(look.icon("attention", red).pixmap(side, side))

    @staticmethod
    def _risk_of(place):
        return f"{place.name} {'does' if place.allows == 'do not' else 'may'} not allow apps to read its answers, and can block you for it."

    def _accepts_risk(self, place):
        """Asks once for every site whether the user wants this. After that, only the red line says it."""
        known = set(_saved("names_risks").split("|")) - {""}
        if not place.allows or place.name in known:
            return True
        chosen = MessageBox.choose(
            self, f"Ask {place.name}?", f"{self._risk_of(place)}\n\nThe app opens the page, sends one question and reads the "
            "answer, without an account. The site could still see that as misuse, and then refuse your computer or your "
            "connection for a while. In your own browser, you ask it yourself, and that is allowed.",
            ["Ask anyway", "Open in browser"])
        if chosen == 0:
            _save("names_risks", "|".join(sorted(known | {place.name})))
        elif chosen == 1:
            self.ask_in_browser()
        return chosen == 0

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
                self._tell("key", said, found=False)
            else:
                journal.say(f"{name} gave {len(answer.names)} titles, with {len(answer.sources)} sources")
                self._add(answer)
                self._tell("key", f"{self._found(name, answer)} Compare them with a source before you use them, because a model can be wrong."
                           if answer.names else answer.reason, found=bool(answer.names))
            self._can_ask()
        self._tell("key", SEARCHING)
        self.work.start(lambda stopped, _: ask_names.ask(one, key, model, title, author, stopped), then)
        self._can_ask()

    def _start_asking(self):
        """(place, address, whether the question is in it) for what is chosen."""
        place = self.asked = self.place.currentData()
        _save("names_place", place.name if place != ask_names.PLACES[0] else "")
        return place, *ask_names.browser_address(place, *self._typed())

    def ask_in_page(self):
        """The app opens the page, asks the question and reads the answer."""
        if self.asker and self.asker.busy:
            self.asker.stop()
            self._tell("browser", "Stopped.")
            return
        if not self._accepts_risk(self.place.currentData()):
            return
        if self.asker is None and (asker := make_asker(self, self.browser_wanted)):
            self.asker = asker
            asker.told.connect(self._read)
        if not self.asker:
            self._read("failed", "")
            return
        title, author = self._typed()
        place, address, asked = self._start_asking()
        journal.say(f"Asking {place.name} for the chapters of {title} {author}")
        self.asker.ask(place, address, "" if asked else ask_names.for_browser(title, author))
        self._tell("browser", SEARCHING, '<a href="show">Show the page</a>')

    def ask_in_browser(self):
        """For somebody who copies the answer. Their own browser can be signed in."""
        place, address, asked = self._start_asking()
        self.pastes = True
        QGuiApplication.clipboard().setText(ask_names.for_browser(*self._typed()))
        QDesktopServices.openUrl(QUrl(address))
        self._tell("browser", ("The question is copied, so paste it there. " if not asked else
                               "" if place.sends else "Send the question there. ")
                            + "Copy the list of titles in the browser, and then press Paste the answer.")

    def _read(self, what, value):
        """What the page of the chatbot gave that was asked last."""
        name = self.asked.name
        if what in ("answer", "other"):
            answer = ask_names.from_browser(self.asked, value, pasted=False) if what == "answer" else None
            self._add(answer or ask_names.without_list(self.asked, value))
            self._tell_result(self.lists[0])
        elif what == "shown":
            self._tell("browser", f"{name} is open in a window of its own. If it asks for something, do that there. The app does "
                                  "the rest.")
        elif what == "lost":
            if value:
                self._add(ask_names.without_list(self.asked, value))
            about = urllib.parse.urlencode({
                "title": f"The answer of {name} cannot be read",
                "body": f"Audiothecary {VERSION} on {'Windows' if sys.platform == 'win32' else 'Linux'}\n\nWhat the page shows: "})
            self.pastes = True
            self._tell("browser", f"Couldn't read the answer from {name}. Copy it and press Paste the answer.",
                       f' <a href="{html.escape(REPORT + about)}">Report this</a>', found=False)
        elif what == "closed":
            self._tell("browser", f"The window of {name} was closed before there was an answer.", found=False)
        else:                       # no browser can be read, so do it by hand
            self.reads = False
            self.ask_in_browser()

    @staticmethod
    def _found(name, answer):
        return f"{name} found {len(answer.names)} title{'' if len(answer.names) == 1 else 's'}."

    def _tell_result(self, answer, searched=True):
        name = answer.site
        self._tell("browser", f"{name} gave no list of titles this time. It can help to ask again." if answer.about == ask_names.NO_LIST else
                              f"{name} did not find the chapters." if not answer.names else
                              self._found(name, answer) + (" Look at them before you use them." if self.count else ""),
                   found=bool(answer.names) if searched else None)

    def paste_answer(self):
        text = QGuiApplication.clipboard().text()
        asked = ask_names.question(*self._typed()).split()     # by word, because a page can change the empty lines
        # The page does not say where it is from, so that is the one that was asked last.
        answer = None if text.split()[:len(asked)] == asked else ask_names.from_browser(
            self.asked or self.place.currentData(), text)
        if not answer:
            self._tell("browser", "There is no list of titles on the clipboard. Copy it in the browser first.")
            return
        if self.asker:
            self.asker.stop()
        self._add(answer)
        self._tell_result(answer, searched=False)

    def _add(self, answer):
        """Put an answer on top of the list and show it. One without titles does not take the place of a list that has them."""
        if answer.names or not (self.picked and self.picked.names):
            self.picked = answer
        # Only the last time that a chatbot found nothing says something.
        self._fill([answer, *(one for one in self.lists if one.names or one.site != answer.site)])

    @staticmethod
    def _origin(one):
        """Where the names of a model come from, with links."""
        def links(pairs):
            return ", ".join(f'<a href="{html.escape(address)}">{html.escape(text)}</a>' for text, address in pairs)
        if not isinstance(one, ask_names.Answer):
            return ""
        if not one.names:
            return html.escape(one.reason or f"{one.site} did not say why.")
        if one.unknown:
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
        """What is searched now, and what the sites had. What the book gets is said below the titles."""
        self.progress.setVisible(bool(self.waiting))
        self.go.setText("Stop" if self.waiting else "Search")
        said = [f"Searching {', '.join(self.waiting)}…"] if self.waiting else [text] if text else []
        said += [problem if problem.endswith(".") else problem + "." for problem in self.said.values() if problem]
        found = {one.site for one in self.lists}
        if nothing := [site for site, problem in self.said.items() if not problem and site not in found]:
            said.append(f"Nothing at {' and '.join(filter(None, (', '.join(nothing[:-1]), nothing[-1])))}.")
        self.about_sites.setText(" ".join(said))

    def _fill(self, lists):
        """What the user picked stays selected when more is found."""
        self.lists = lists
        row = next((row for row, one in enumerate(lists) if one is self.picked), 0)
        self.editions.blockSignals(True)
        self.editions.clear()
        for one in lists:
            fits = ("It has as many chapters as your book" if one.names and len(one.names) == self.count else
                    "Its times fit your book" if self.with_times(one) else "")
            self.editions.add(one, fits, bool(self.with_times(one)))
        self.editions.setCurrentRow(row if lists else -1)
        self.editions.blockSignals(False)
        self._show(row)

    def _pick(self, row):
        self.picked = self.lists[row] if 0 <= row < len(self.lists) else None
        self._show(row)

    def _show(self, row):
        one = self.lists[row] if 0 <= row < len(self.lists) else None
        self.names.show_titles(self._lines(one), bool(one and self.with_times(one)))
        self.origin.setText("<br>".join(filter(None, [self._summary(one), self._origin(one)])) if one else "")
        self.origin.setVisible(bool(self.origin.text()))
        self.listen.setVisible(bool(one and self.can_listen and not self.with_times(one) and self.matched(one).left
                                    and len(self.to_hear(one)) >= listening.FEWEST))
        self.box.button(OkCancel.Ok).setEnabled(bool(one and one.names))

    def matched(self, one):
        """The title_match.Matched of a list. Kept, because the window needs it several times and it takes a moment for a very long book."""
        if self.kept_match[0] is not one:
            self.kept_match = one, title_match.match(one.names, self.now)
        return self.kept_match[1]

    def _lines(self, one):
        """What the table shows of a list."""
        if not one:
            return [(row, start, name, "") for row, (start, name) in enumerate(zip(self.starts, self.now), 1)]
        if chapters := self.with_times(one):        # it can have an opening that is not in the list
            now = [*self.now, *[""] * len(chapters)]
            return [(row, start, before, name) for row, (before, (start, name)) in enumerate(zip(now, chapters), 1)]
        if not self.now:            # the first one becomes a chapter
            return [("" if row else 1, None if row else 0, "", name) for row, name in enumerate(one.names)]
        matched = self.matched(one)
        titles = matched.titles
        return [("", None, "", one.names[place]) if row is None else (row + 1, self.starts[row], self.now[row], titles[row])
                for row, place in matched.lines]

    def with_times(self, one):
        """The chapters of a list that brings its own times, or nothing if only its titles can be used. A single chapter is
        the whole book, so nothing is lost if others take its place. More of them may have been put right by the user."""
        if self.count > 1 or len(one.names) < 2 or len(one.starts) != len(one.names):
            return []
        chapters = from_the_start(list(zip(one.starts, one.names)))
        return [] if chapter_problem(chapters, self.book.duration) else chapters

    def _summary(self, one):
        """What OK does, always counted in the same way."""
        if not one.names:
            return ""
        rows = [(before, title, row > self.count) for row, _, before, title in self._lines(one) if row]
        early = 0 if self.with_times(one) or not self.now else len(self.matched(one).early)
        new = sum(added for *_, added in rows)
        same = sum(before == title for before, title, added in rows if not added)
        counts = ((new, "new chapter", "new chapters"), (len(rows) - new - same, "title changes", "titles change"),
                  (same, "stays the same", "stay the same"),
                  (len(self._lines(one)) - len(rows) - early, "title without a time", "titles without a time"))
        said = [", ".join(f"{count} {one_of if count == 1 else several}" for count, one_of, several in counts if count)]
        if early:
            said.append(f"{early} title{' is' if early == 1 else 's are'} not used, because nothing can come before your first chapter.")
        if self.with_times(one) or not self.now:
            return said[0]
        return "<br>".join(said)      # one thing on each line, so that it can be read at a glance

    @staticmethod
    def to_hear(one):
        return [name for name in one.names if name.strip()]

    def called(self, one):
        """What the listening window calls this list."""
        count = len(self.to_hear(one))
        return f"{count} titles from {one.site or one.about.partition(', ')[0]}"

    def _find_by_listening(self):
        self.listens = True
        self.accept()

    def chosen(self):
        return self.lists[self.editions.currentRow()]

    def done(self, result):
        self.stopped.set()
        self.work.stop()
        if self.asker:
            self.asker.close()
        super().done(result)
