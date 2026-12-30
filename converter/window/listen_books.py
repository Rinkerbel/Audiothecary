"""The window that finds the chapters of several books by listening, one book after another."""

import threading
from contextlib import contextmanager

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem

from converter import journal
from converter.audio import listening, speech
from converter.audio.listening import Result
from converter.books import kept_heard, settings, transcripts
from converter.window import look, widgets
from converter.window.ears_books import EarsBooks
from converter.window.heard_books import Found, HeardBooks
from converter.window.listen_dialog import ABOUT, NOT_BETWEEN, ListenDialog, NotKnown, OwnEars
from converter.window.many_books import title_of
from converter.window.widgets import CutTips, Splitter, WholeRows, line_up, wrap
from converter.window.work import Message, Work

SIGN, BOOK, NOW, FOUND, REMARK = range(5)
BOOKS_HEIGHT = "Window/height_of_books_while_listening"
MOST_OF_BOOKS = 200         # pixels of the list of books while it listens, until the user changes it
MOST_AT_FIRST = 6           # books that the list has room for before it listens
SIZES = {False: "listen_to_books_start", True: "listen_to_books"}       # what is kept: before, and while it listens
WIDTH = 720
A_MOMENT = 200              # milliseconds after the last change of a setting


def _has_chapters(book):
    return len(book.chapters) > 1


def listen_to_books(books, tools, parent=None):
    """Listens to them and shows what was heard. Gives (book, Result) for those whose chapters the user wants."""
    listening_to = ListenToBooks(books, tools, parent)
    while listening_to.exec():
        found = listening_to.found
        if listening_to.by_ear:
            heard_before = bool(found.results)
            by_ear([row for row in range(len(books)) if not found.is_done(row)], found, tools, parent)
            if not heard_before:        # the user heard all of them, so there is nothing to look at
                return found.taken()
        heard = HeardBooks(found, tools, listening_to.said, parent)
        if heard.exec():
            return heard.taken()
        if not heard.goes_on:
            break
        listening_to.go_on()
    return []


def by_ear(rows, found, tools, parent=None):
    """The user goes through these books, and found gets what came of it."""
    window = EarsBooks([found.books[row] for row in rows], tools, parent)
    window.exec()
    for place, editor in window.heard.items():
        found.put(rows[place], Result(list(editor.chapters), dict(editor.doubtful), []))
        found.look(rows[place], editor)


class _Books(QTableWidget):
    """As high as its books, up to a few of them."""

    def sizeHint(self):
        rows = min(self.rowCount(), MOST_AT_FIRST)
        return QSize(super().sizeHint().width(), self.height_of(rows))

    def minimumSizeHint(self):
        return QSize(super().minimumSizeHint().width(), self.height_of(min(self.rowCount(), 3)))

    def height_of(self, rows):
        return self.horizontalHeader().sizeHint().height() + 2 * self.frameWidth() + sum(map(self.rowHeight, range(rows)))


class ListenToBooks(ListenDialog):
    """After exec(), found has what was heard, and said a line about how it went. It can be opened again for the others."""

    listened = Signal(int, object)
    HAS_LIST = True
    FOR_ONE = False
    ABOUT_EARS = f"{OwnEars.about} The books come one after the other."
    STOPPED = "Stopped. What was heard is still there the next time, so that goes quickly then."

    def __init__(self, books, tools, parent=None):
        self.books, self.found, self.known, self.heard_of = books, Found(books), {}, {}
        self.said = ""
        self.stopping = False       # whether it still puts together what was found until it was stopped
        self.working, self.step = None, ""      # the row of the book that it listens to, and what it does there
        self.stopped_at = None      # the row of the book that it was busy with when it was stopped
        self.shown = {}             # what the list says about each book
        self.ready = {}             # {row: (answer, memory)} of books of which everything was heard before
        self.chosen = None          # the settings that this is for
        self.large = False          # whether it has the size for listening
        super().__init__(books[0], tools, parent=parent)
        self.setWindowTitle(f"Find the chapters of {len(books)} books by listening")
        self.listened.connect(self._show_book)
        self.known_before = Message(self)       # the event that stops the look at it, which book, and (answer, memory)
        self.known_before.connect(self._is_known)
        self.ahead = Work(self)
        self.soon = QTimer(self, singleShot=True, interval=A_MOMENT, timeout=self._look_ahead)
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
        self.table = _Books(len(books), 5)
        self.table.setHorizontalHeaderLabels(["", "Book", "Chapters now", "Found", "Remark"])
        line_up(self.table)
        self.table.horizontalHeader().setMinimumSectionSize(20)
        for column, width in ((SIGN, 28), (BOOK, 250), (NOW, 95), (FOUND, 80)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(REMARK, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        CutTips(self.table)
        self._show_rows()
        layout = self.layout()
        self.parts = Splitter(Qt.Vertical, childrenCollapsible=False)
        for number, part in enumerate((self.table, self.live)):         # the live view gets what a larger window has more
            self.parts.addWidget(part)
            self.parts.setStretchFactor(number, number)
        self.parts.splitterMoved.connect(lambda *_: widgets.save(BOOKS_HEIGHT, self.table.height()))
        self.live.setVisible(False)
        layout.insertWidget(layout.indexOf(self.heard), self.parts, 1)
        self.has_size = settings.restore_size(self, SIZES[False])
        self.finished.connect(lambda: settings.save_size(self, SIZES[self.large]))
        self._refresh()

    # ---- the list

    def _state(self, row):
        """The name of its icon, or an empty text for one that nothing happened to yet."""
        busy = self.stopping or self.work.busy and not self.asking
        if busy and row == self.working:
            return "start"
        if self.found.is_done(row) or row in self.ready:
            return "good"
        if row in self.found.problems:
            return "bad"
        if busy:
            return "waiting"
        # Nothing is kept of a book whose pauses were still being read, or whose chapters were only checked.
        return "stopped" if row == self.stopped_at or row in self.found.stopped or kept_heard.stopped(self.books[row]) else ""

    def _texts(self, row, state):
        """(what was found, remark) of a book."""
        if state == "start":
            return "", self.step
        if row in self.ready:
            _, result, _ = self.ready[row][0]
            return str(len(result.chapters) or "None"), "Heard before"
        if result := self.found.results.get(row):
            return str(len(result.chapters) or "None") + (" so far" if row in self.found.stopped else ""), self.found.remark(row)
        stopped = kept_heard.stopped(self.books[row])       # an earlier search can have found something
        return f"{stopped.found} so far" if stopped and stopped.found else "", self.found.remark(row)

    def _show_rows(self):
        """Only those that changed, because this happens with every step."""
        for row, book in enumerate(self.books):
            state = self._state(row)
            texts = "", title_of(book), str(len(book.chapters) or "None"), *self._texts(row, state)
            before = self.shown.get(row)
            if before == (state, texts):
                continue
            self.shown[row] = state, texts
            if before and before[0] == state:
                for column in (FOUND, REMARK):
                    self._write(self.table.item(row, column), texts[column])
                continue
            palette, works = self.palette(), state == "start"
            color = {"good": look.tone(palette, "good"), "bad": look.tone(palette, "bad"), "start": look.working(palette)}.get(
                state, look.faint(palette, 0.5))
            tint = look.working(palette)
            tint.setAlphaF(0.14)
            for column, text in enumerate(texts):
                item = QTableWidgetItem()
                self._write(item, text)
                if works:
                    font = self.table.font()
                    font.setBold(column != REMARK)
                    item.setFont(font)
                    item.setBackground(QBrush(tint))
                self.table.setItem(row, column, item)
            if state:
                self.table.item(row, SIGN).setIcon(look.icon(state, color))
                self.table.item(row, SIGN).setData(Qt.AccessibleTextRole, {
                    "good": "Done", "bad": "Could not be heard", "start": "Listening now", "waiting": "Waiting", "stopped": "Stopped"}[state])
            if works:
                self.table.scrollToItem(self.table.item(row, BOOK))

    @staticmethod
    def _write(item, text):
        item.setText(" ".join(text.split()))
        item.setToolTip(wrap(text))

    def _show_step(self, text, row, share=0):
        """In the list, so that it is clear which book this is about."""
        self.working, self.step = row, f"{text}, {share:.0%}" if text else ""
        self._show_rows()

    # ---- what was heard before

    def _settings_of_now(self):
        """What decides whether a book was heard before, and what comes of it."""
        return (self.listener, self.address.text(), self.language.currentData(), self.words.text(), getattr(self.way, "key", self.way),
                self.jingle.currentData(), self.checks, self.take_over.isChecked())

    def _look_ahead(self):
        """Works out the chapters of the books of which everything was heard before, so that they are there before it starts."""
        rows = [row for row in range(len(self.books)) if not self.found.is_done(row)]
        if self.work.busy or self.by_ear or not rows or self._needed():
            return
        try:
            task = self._new_task(None if self.is_local else self._cloud())
        except speech.SpeechFailed:         # the address is not complete yet
            return
        task.only_known, checks = True, self.checks
        # Copies, because the listening can begin while this still goes on.
        memories = {row: {name: dict(kept) if isinstance(kept, dict) else kept for name, kept in self.heard_of.get(row, {}).items()}
                    for row in rows}

        def job(stopped, _):
            tools = self.tools.until(stopped)
            for row in rows:
                tools.go_on()
                book = self.books[row]
                try:
                    answer = task.listen(book, self.known.get(row), memories[row], tools, lambda *_: None,
                                         check=book.chapters if checks and _has_chapters(book) else (), locked=self._locked_of(book),
                                         own=book.chapters)
                except NotKnown:
                    continue
                if answer[1]:
                    self.known_before.emit(stopped, row, (answer, memories[row]))
        self.ahead.start(job, lambda *_: self._refresh())

    def _is_known(self, stopped, row, found):
        if not stopped.is_set():
            self.ready[row] = found
            self._show_rows()

    # ---- what it takes

    def _books(self):
        return self.books

    def _length(self):
        return sum(book.duration for book in self.books)

    def _to_do(self):
        """Without the books that are done, for when it goes on after a stop, and those that were heard before."""
        return [(book, self.known.get(row) is not None, bool(self.checks) and _has_chapters(book))
                for row, book in enumerate(self.books) if not self.found.is_done(row) and row not in self.ready]

    def _chapters_of(self, book):
        return book.chapters

    def _about_locks(self):
        if not any(book.locks for book in self.books):
            return ""
        return "Verified chapters stay as they are." + (
            NOT_BETWEEN if any(self._locked_of(book).length for book, _, check in self._to_do() if not check) else "")

    def _locked_of(self, book):
        return listening.Locked.of(book.chapters, book.locks, book.untimed)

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
        high = int(widgets.load(BOOKS_HEIGHT, 0)) or min(self.table.height_of(len(self.books)), MOST_OF_BOOKS)
        self.parts.setSizes([high, max(1, self.parts.height() - high - self.parts.handleWidth())])

    def _refresh(self):
        if self.stopping:           # it closes in a moment, so it should not show something else before that
            return
        with self._same_list():
            super()._refresh()
        if not hasattr(self, "parts"):      # while the window is made
            return
        if not self.work.busy and self.chosen != (now := self._settings_of_now()):
            self.ahead.stop()
            self.chosen, self.ready = now, {}
            self.soon.start()
        self._show_rows()
        self._change_size(not self.live.isHidden())
        if self.found.results and not self.by_ear and not self._needed():
            self.go.setText("Listen to the rest")

    @contextmanager
    def _same_list(self):
        """Until it listens, the window grows and shrinks with its settings, and the list stays as high as it is."""
        if self.large or not self.isVisible() or self.isMaximized():
            yield
            return
        high = self.table.height()
        yield
        if self.live.isHidden():
            widgets.settle(self)
            self.resize(self.width(), self.height() + high - self.table.height())

    def _switch_more(self):
        with self._same_list():
            super()._switch_more()

    def _change_size(self, large):
        """Before it starts there is little to show, and while it listens a lot, so each of them has a size of its own."""
        if large == self.large:
            return
        if self.isVisible():
            settings.save_size(self, SIZES[self.large])
        self.large = large
        widgets.settle(self)        # the smallest size that it can have is another one now
        if not self.isMaximized():
            middle = self.geometry().center()
            if not settings.restore_size(self, SIZES[large]):
                self.resize(self.ROOM if large else self._usual_size())
            if self.isVisible():
                widgets.keep_on_screen(self, middle)
        if large:
            self.layout().activate()
            self._divide()
        if self.isVisible():
            self.repaint()          # as in _one_size

    def _usual_size(self):
        """As high as its settings and its books."""
        layout = self.layout()
        return QSize(WIDTH, max(layout.totalHeightForWidth(WIDTH), layout.totalSizeHint().height()))

    def setVisible(self, visible):
        if visible and not self.isVisible() and not self.has_size:
            self.has_size = True
            widgets.settle(self)
            self.resize(self._usual_size())
        super().setVisible(visible)

    # ---- listening

    def go_on(self):
        """Before it is opened again."""
        self.note.setText("")
        self.chosen = None          # more was heard since it looked for that
        self._refresh()

    def start(self):
        if self.work.busy:          # a second click, before the button is off
            return
        if self.by_ear:
            self._keep()
            self.accept()
            return
        if self._needed():
            self.manage_models()
            return
        if not (task := self._task()):
            return
        checks = self.checks
        self.soon.stop()
        self.ahead.stop()
        for row, (answer, memory) in list(self.ready.items()):
            self.heard_of[row] = memory
            if not checks or not _has_chapters(self.books[row]):
                kept_heard.finished(self.books[row])
            self._show_book(row, answer)
        self.ready, self.stopped_at = {}, None
        self.note.setText("")
        to_do = [(row, book) for row, book in enumerate(self.books) if not self.found.is_done(row)]
        if not to_do:               # at once, without another look in between
            self._end("")
            journal.say(f"Everything was heard before. {self.said}")
            return
        ended = threading.Event()
        self.half_way = lambda: self._show_so_far(task, ended, (), ())

        def job(stopped, progress):
            try:
                listen(stopped)
            finally:
                ended.set()

        def listen(stopped):
            tools = self.tools.until(stopped)
            for row, book in to_do:
                self.row, task.tell_asked = row, self._planner(stopped, row)
                task.tell_heard, task.tell_known = self._hearer(task, stopped, row), self._hearer(task, stopped, row, True)
                try:
                    answer = task.listen(book, self.known.get(row), self.heard_of.setdefault(row, {}), tools, self._teller(stopped, row),
                                         check=book.chapters if checks and _has_chapters(book) else (),
                                         locked=self._locked_of(book), own=book.chapters)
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
        self._begin(job, then, checked={row: book.chapters for row, book in to_do if checks and _has_chapters(book)})

    def _show_so_far(self, task, ended, names, openings):
        """After Stop: also the chapters of the book that it was busy with, but without a tick."""
        row = self.stopped_at = self.row
        if self.found.is_done(row) or self.checks and _has_chapters(self.books[row]):
            self._end(self.STOPPED)
            return
        book, memory = self.books[row], self.heard_of.setdefault(row, {})

        def job(*_):
            ended.wait(10)          # it still keeps the last pieces that it heard
            answer = task.so_far(book, self.known.get(row), memory, own=book.chapters)
            transcripts.keep(book, memory, answer[0] or ())
            return answer

        def then(answer, problem):
            if answer and answer[1] and answer[1].chapters:
                self._show_book(row, answer, True)
            self._end(self.STOPPED)
        self.looking_back.start(job, then)

    def _end(self, said):
        """What was heard has a window of its own. If there is nothing to show there, this one stays."""
        self.stopping, self.working = False, None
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
        else:
            self.found.put(row, result, bool(self.checks) and _has_chapters(self.books[row]), stopped)
        self.ready.pop(row, None)
        if row == self.working:
            self.working = None         # until the next one says something
        self._show_rows()

    def done(self, result):
        self.soon.stop()
        self.ahead.stop()
        super().done(result)
