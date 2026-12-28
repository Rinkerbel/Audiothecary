"""The window that finds the chapters of several books by listening, one book after another."""

import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem

from converter import journal
from converter.audio import listening, speech
from converter.books import kept_heard, settings, transcripts
from converter.window import widgets
from converter.window.heard_books import Found, HeardBooks
from converter.window.listen_dialog import ABOUT, NOT_BETWEEN, ListenDialog
from converter.window.many_books import title_of
from converter.window.widgets import CutTips, Splitter, WholeRows, line_up, wrap

BOOK, NOW, FOUND, REMARK = range(4)
BOOKS_HEIGHT = "Window/height_of_books_while_listening"
MOST_OF_BOOKS = 170         # pixels of the list of books while it listens, until the user changes it


def _has_chapters(book):
    return len(book.chapters) > 1


def listen_to_books(books, tools, parent=None):
    """Listens to them and shows what was heard. Gives (book, Result) for those whose chapters the user wants."""
    listening_to = ListenToBooks(books, tools, parent)
    while listening_to.exec():
        heard = HeardBooks(listening_to.found, tools, listening_to.said, parent)
        if heard.exec():
            return heard.taken()
        if not heard.goes_on:
            break
        listening_to.go_on()
    return []


class ListenToBooks(ListenDialog):
    """After exec(), found has what was heard, and said a line about how it went. It can be opened again for the others."""

    listened = Signal(int, object)
    HAS_LIST = True
    FOR_ONE = False
    STOPPED = "Stopped. What was heard is still there the next time, so that goes quickly then."

    def __init__(self, books, tools, parent=None):
        self.books, self.found, self.known, self.heard_of = books, Found(books), {}, {}
        self.said = ""
        self.stopping = False       # whether it still puts together what was found until it was stopped
        super().__init__(books[0], tools, parent=parent)
        self.setWindowTitle(f"Find the chapters of {len(books)} books by listening")
        self.listened.connect(self._show_book)
        for place, (text, about) in enumerate((
                ("Search all books for chapters",
                 "Listens after the long pauses of every whole book. Chapters can move, be added or go away. Books that have chapters "
                 "already only get the new ones if you tick them."),
                ("Check the chapters where they are now, search books without any",
                 f"Only listens at the start of each chapter, and up to {listening.NEAR} seconds around it. Chapters can move, but titles stay, "
                 "and none are added or go away. Books without chapters are searched as a whole."),
                ("Only listen for the titles, search books without chapters",
                 "Only listens at the start of each chapter, and writes down the title that the reader says. No chapter moves. Books "
                 "without chapters are searched as a whole."))):
            self.what.setItemText(place, text)
            self.what.setItemData(place, about, ABOUT)
        self.about_what.show_choice()
        self.language.insertItem(0, "That of each book", None)
        self.language.setCurrentIndex(0)
        self.table = QTableWidget(len(books), 4)
        self.table.setHorizontalHeaderLabels(["Book", "Chapters now", "Found", "Remark"])
        line_up(self.table)
        for column, width in ((BOOK, 264), (NOW, 95), (FOUND, 90)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(REMARK, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        CutTips(self.table)
        for row in range(len(books)):
            self._fill_waiting(row)
        layout = self.layout()
        self.parts = Splitter(Qt.Vertical, childrenCollapsible=False)
        for number, part in enumerate((self.table, self.live)):         # the live view gets what a larger window has more
            self.parts.addWidget(part)
            self.parts.setStretchFactor(number, number)
        self.parts.splitterMoved.connect(lambda *_: widgets.save(BOOKS_HEIGHT, self.table.height()))
        self.live.setVisible(False)
        layout.insertWidget(layout.indexOf(self.heard), self.parts, 1)
        self.resize(820, 680)
        settings.keep_size(self, "listen_to_books")
        self._refresh()

    def _fill(self, row, found="", remark=""):
        book = self.books[row]
        for column, text in ((BOOK, title_of(book)), (NOW, str(len(book.chapters) or "None")), (FOUND, found), (REMARK, remark)):
            item = QTableWidgetItem(" ".join(text.split()))
            item.setToolTip(wrap(text))
            self.table.setItem(row, column, item)

    def _fill_waiting(self, row, remark=""):
        """A book without a result, of which an earlier search can have found something."""
        stopped = kept_heard.stopped(self.books[row])
        self._fill(row, f"{stopped.found} so far" if stopped and stopped.found else "", remark)

    # ---- what it takes

    def _books(self):
        return self.books

    def _length(self):
        return sum(book.duration for book in self.books)

    def _to_do(self):
        """Without the books that are done, for when it goes on after a stop."""
        return [(book, self.known.get(row) is not None, bool(self.checks) and _has_chapters(book))
                for row, book in enumerate(self.books) if not self.found.is_done(row)]

    def _chapters_of(self, book):
        return book.chapters

    def _about_locks(self):
        if not any(book.locks for book in self.books):
            return ""
        return "Verified chapters stay as they are." + (
            NOT_BETWEEN if any(self._locked_of(book).length for book, _, check in self._to_do() if not check) else "")

    def _locked_of(self, book):
        return listening.Locked.of(book.chapters, book.locks)

    @property
    def can_check(self):
        return any(map(_has_chapters, self.books))

    @property
    def finds(self):
        return not self.checks or not all(map(_has_chapters, self.books))

    def _show_more(self):
        super()._show_more()
        for part in (self.names, self.about_names):     # every book has its own
            self.form.show_row(part, False)

    def _divide(self):
        """While it listens, the list is as high as its books, or as the user made it."""
        lines = self.table.horizontalHeader().height() + 2 * self.table.frameWidth() + self.table.verticalHeader().length()
        high = int(widgets.load(BOOKS_HEIGHT, 0)) or min(lines, MOST_OF_BOOKS)
        self.parts.setSizes([high, max(1, self.parts.height() - high - self.parts.handleWidth())])

    def _refresh(self):
        if self.stopping:           # it closes in a moment, so it should not show something else before that
            return
        was_live = not self.live.isHidden()
        super()._refresh()
        if not hasattr(self, "parts"):      # while the window is made
            return
        if not self.live.isHidden() and not was_live:
            self.layout().activate()
            self._divide()
        if self.found.results and self.go.text() == "Start":
            self.go.setText("Go on with the others")

    # ---- listening

    def go_on(self):
        """Before it is opened again."""
        self.note.setText("")
        self._refresh()

    def start(self):
        if self.work.busy:          # a second click, before the button is off
            return
        if self._needed():
            self.manage_models()
            return
        if not (task := self._task()):
            return
        checks = self.checks
        to_do = [(row, book) for row, book in enumerate(self.books) if not self.found.is_done(row)]
        ended = threading.Event()
        self.half_way = lambda: self._show_so_far(task, ended, (), ())

        def job(stopped, progress):
            try:
                listen(stopped)
            finally:
                ended.set()

        def listen(stopped):
            tell, tools = self._teller(stopped), self.tools.until(stopped)
            for row, book in to_do:
                self.row, task.tell_asked = row, self._planner(stopped, row)
                task.tell_heard, task.tell_known = self._hearer(stopped, row), self._hearer(stopped, row, True)
                def about(text, share, row=row):
                    tell(f"Book {row + 1} of {len(self.books)}. {text}", share)
                try:
                    answer = task.listen(book, self.known.get(row), self.heard_of.setdefault(row, {}), tools, about,
                                         check=book.chapters if checks and _has_chapters(book) else (),
                                         locked=self._locked_of(book))
                except (speech.ConversionError, OSError) as error:      # a file that cannot be read
                    answer = None, None, error
                if not stopped.is_set():
                    transcripts.keep(book, self.heard_of[row], answer[0] or ())     # takes a moment for a long book
                    self.listened.emit(row, answer)
                if isinstance(answer[2], speech.SpeechFailed):
                    raise answer[2]     # such as a wrong key, so the others would fail as well

        def then(_, problem):
            task.keep_pace()
            self._fill_local(self.local_model.currentData().key)
            self._end(str(problem) if problem else "")
            journal.say(f"Listening failed: {problem}" if problem else self.said or "No book could be heard")
        self._say_start(task, [book for _, book in to_do], checks)
        self._begin(job, then)

    def _show_so_far(self, task, ended, names, openings):
        """After Stop: also the chapters of the book that it was busy with, but without a tick."""
        row = self.row
        if self.found.is_done(row) or self.checks and _has_chapters(self.books[row]):
            self._end(self.STOPPED)
            return
        book, memory = self.books[row], self.heard_of.setdefault(row, {})

        def job(*_):
            ended.wait(10)          # it still keeps the last pieces that it heard
            answer = task.so_far(book, self.known.get(row), memory)
            transcripts.keep(book, memory, answer[0] or ())
            return answer

        def then(answer, problem):
            if answer and answer[1] and answer[1].chapters:
                self._show_book(row, answer, True)
            else:
                self._fill_waiting(row)
            self._end(self.STOPPED)
        self.looking_back.start(job, then)

    def _end(self, said):
        """What was heard has a window of its own. If there is nothing to show there, this one stays."""
        self.stopping = False
        self.cancel.setEnabled(True)
        if not self.found.results:
            self.note.setText(said)
            self._refresh()
            return
        heard = sum(bool(result.chapters) for result in self.found.results.values())
        not_ticked = any(result.chapters and _has_chapters(self.books[row]) and row not in self.found.ticked
                         for row, result in self.found.results.items())
        self.said = " ".join(filter(None, [
            said, f"Chapters were heard in {heard} of {len(self.books)} books.",
            not_ticked and ("Books where nothing changed are not ticked." if self.checks else "Books that had chapters already are not ticked.")]))
        self.accept()

    def reject(self):
        if self.stopping:
            return
        if self.work.busy and not self.asking:
            self.stopping = True
            self.cancel.setEnabled(False)
            self.live.end()
        super().reject()

    def _name_of(self, row):
        return title_of(self.books[row])

    def _show_book(self, row, answer, stopped=False):
        self.known[row], result, problem = answer
        journal.say(f"  {self.books[row].title or self.books[row].path.stem}: "
                    + (str(problem) if problem else f"{len(result.chapters)} chapters"), not problem)
        if problem:
            self.found.fail(row, problem)
            self._fill_waiting(row, str(problem))
            return
        self.found.put(row, result, bool(self.checks) and _has_chapters(self.books[row]), stopped)
        self._fill(row, str(len(self.found.results[row].chapters) or "None") + (" so far" if stopped else ""), self.found.remark(row))
        self.table.scrollToItem(self.table.item(row, BOOK))
