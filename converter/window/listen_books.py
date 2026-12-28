"""The window that finds the chapters of several books by listening, one book after another."""

import threading
from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QLabel, QTableWidget, QTableWidgetItem

from converter import journal
from converter.audio import listening, speech
from converter.audio.chapter_compare import differences, settled
from converter.books import kept_heard, settings, transcripts
from converter.window import widgets
from converter.window.likely_dialog import LikelyDialog
from converter.window.listen_dialog import ABOUT, NOT_BETWEEN, ListenDialog
from converter.window.snap_dialog import SnapReview, Snapped
from converter.window.table import clock
from converter.window.widgets import CutTips, Splitter, Ticks, TicksAll, WholeRows, line_up, wrap

TICK, BOOK, NOW, FOUND, REMARK = range(5)
BOOKS_HEIGHT = "Window/height_of_books_while_listening"
MOST_OF_BOOKS = 170         # pixels of the list of books while it listens, until the user changes it


def _has_chapters(book):
    return len(book.chapters) > 1


class ListenToBooks(ListenDialog):
    """After exec(), taken() has (book, Result) for those that were ticked."""

    listened = Signal(int, object)
    HAS_LIST = True
    FOR_ONE = False
    STOPPED = ("Stopped. The books that were done are kept until you close this window. What was heard is still there the "
               "next time, so that goes quickly then.")

    def __init__(self, books, tools, parent=None):
        self.books, self.results, self.known, self.heard_of = books, {}, {}, {}
        self.left = {}              # row: the differences that are still to look at, for books that were looked at before
        self.stopped_in = set()     # the row of the book in which it was stopped, which it goes on with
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
        self.table = QTableWidget(len(books), 5)
        self.table.setHorizontalHeaderLabels(["", "Book", "Chapters now", "Found", "Remark"])
        line_up(self.table)
        for column, width in ((TICK, 34), (BOOK, 230), (NOW, 95), (FOUND, 90)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(REMARK, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        self.table.setItemDelegateForColumn(TICK, Ticks(self.table))
        self.table.itemChanged.connect(self._refresh)
        CutTips(self.table)
        self.all = TicksAll(self.table, TICK)
        self.all.ticked.connect(self._refresh)
        for row in range(len(books)):
            self._fill_waiting(row)
        self.table.itemSelectionChanged.connect(self._refresh)
        self.table.doubleClicked.connect(lambda _: self.compare())
        self.places = []            # (row of the book, start, name, why it is not sure)
        self.about_unsure = QLabel("Places to look at. Double-click one to hear it in the chapter editor.", wordWrap=True)
        self.unsure = QTableWidget(0, 4)
        self.unsure.setHorizontalHeaderLabels(["Book", "Start", "Chapter", "Remark"])
        line_up(self.unsure, 1)
        for column, width in ((0, 180), (1, 75), (2, 190)):
            self.unsure.setColumnWidth(column, width)
        self.unsure.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.unsure.verticalHeader().hide()
        self.unsure.setWordWrap(False)
        self.unsure.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.unsure.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.unsure.setItemDelegate(WholeRows(self.unsure))
        self.unsure.doubleClicked.connect(lambda index: self.look_at(*self.places[index.row()][:2]))
        CutTips(self.unsure)
        self.compare_button = self._button("Look at it…", self.compare)
        self.use = self._button("Use the ticked chapters", self.accept)
        layout = self.layout()
        self.parts = Splitter(Qt.Vertical, childrenCollapsible=False)
        for number, part in enumerate((self.table, self.live)):         # the live view gets what a larger window has more
            self.parts.addWidget(part)
            self.parts.setStretchFactor(number, number)
        self.parts.splitterMoved.connect(lambda *_: widgets.save(BOOKS_HEIGHT, self.table.height()))
        self.live.setVisible(False)
        for part, share in ((self.parts, 1), (self.about_unsure, 0), (self.unsure, 1)):
            layout.insertWidget(layout.indexOf(self.heard), part, share)
        bottom = layout.itemAt(layout.count() - 1).layout()
        bottom.insertWidget(0, self.compare_button)
        bottom.insertWidget(2, self.use)
        self.resize(820, 680)
        settings.keep_size(self, "listen_to_books")
        self._refresh()

    def _show_unsure(self):
        """The places to look at in the books that are selected, or in all of them."""
        rows = sorted({index.row() for index in self.table.selectedIndexes()} & self.results.keys()) or sorted(self.results)
        self.places = [(row, start, name, self.results[row].doubtful[start]) for row in rows
                       for start, name in self.results[row].chapters if start in self.results[row].doubtful]
        self.unsure.setRowCount(len(self.places))
        for number, (row, start, name, why) in enumerate(self.places):
            for column, text in enumerate((self._name_of(row), clock(start), name, why)):
                item = QTableWidgetItem(" ".join(text.split()))
                item.setToolTip(wrap(text))
                if column == 1:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.unsure.setItem(number, column, item)
        shown = bool(self.places) and not self.work.busy
        self.unsure.setVisible(shown)
        self.about_unsure.setVisible(shown)

    def look_at(self, row, start=None):
        """The chapter editor with what was found, beside the chapters that the book has now. It begins at this start, or at the
        first place to look at. With OK it is used."""
        book, result = self.books[row], self.results[row]
        was, gone = self.left.get(row) or (differences(book.chapters, result.chapters, book.doubts) if _has_chapters(book) else ({}, None))
        dialog = SnapReview(book, Snapped(result.chapters, result.doubtful, set(result.right)), self.tools, self, "chapters found by listening", start,
                            was, gone)
        if dialog.exec():
            editor = dialog.editor
            self.results[row] = replace(result, chapters=list(editor.chapters), doubtful=dict(editor.doubtful), right=sorted(editor.locked))
            self.left[row] = dict(editor.was), editor.gone
            self.table.item(row, FOUND).setText(str(len(editor.chapters)))
            self.table.item(row, TICK).setCheckState(Qt.Checked if editor.chapters and editor.chapters != book.chapters else Qt.Unchecked)
            self._refresh()

    def _fill(self, row, found="", remark="", ticked=None):
        book = self.books[row]
        tick = QTableWidgetItem()
        tick.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        if ticked is not None:
            tick.setFlags(tick.flags() | Qt.ItemIsUserCheckable)
            tick.setCheckState(Qt.Checked if ticked else Qt.Unchecked)
        self.table.blockSignals(True)
        self.table.setItem(row, TICK, tick)
        for column, text in ((BOOK, book.title or book.path.name), (NOW, str(len(book.chapters) or "None")),
                             (FOUND, found), (REMARK, remark)):
            item = QTableWidgetItem(" ".join(text.split()))
            item.setToolTip(wrap(text))
            self.table.setItem(row, column, item)
        self.table.blockSignals(False)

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
                for row, book in enumerate(self.books) if row not in self.results or row in self.stopped_in]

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
        was_live = not self.live.isHidden()
        super()._refresh()
        if not hasattr(self, "use"):        # while the window is made
            return
        if not self.live.isHidden() and not was_live:
            self.layout().activate()
            self._divide()
        self.about.setVisible(not self.results)
        self._show_unsure()
        self.all.look()
        choosing = bool(self.results) and not self.work.busy
        self.table.setColumnHidden(TICK, not choosing)
        self.all.setVisible(choosing)
        self.use.setVisible(choosing)
        self.use.setEnabled(bool(self.taken()))
        likely = self._likely()
        self.compare_button.setText("Look at it…" if likely is None else "Look at the places…")
        self.compare_button.setVisible(bool(self.results))
        self.compare_button.setEnabled(likely is not None or self._found_row() is not None)
        self.go.setVisible(self.go.isVisibleTo(self) and len(self.results.keys() - self.stopped_in) < len(self.books))
        if self.results and self.go.text() == "Start":
            self.go.setText("Go on with the others")

    # ---- listening

    def start(self):
        if self.work.busy:          # a second click, before the button is off
            return
        if self._needed():
            self.manage_models()
            return
        if not (task := self._task()):
            return
        checks = self.checks
        to_do = [(row, book) for row, book in enumerate(self.books) if row not in self.results or row in self.stopped_in]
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
            self._refresh()
            found = sum(bool(result.chapters) for result in self.results.values())
            journal.say(f"Listening failed: {problem}" if problem else
                        f"Chapters were heard in {found} of {journal.books(len(self.books))}")
            self._tell(str(problem) if problem else f"Chapters were heard in {found} of {len(self.books)} books. " +
                       ("Books where nothing changed are not ticked." if checks else
                        "Books that had chapters already are not ticked."))
        self._say_start(task, [book for _, book in to_do], checks)
        self._begin(job, then)

    def _show_so_far(self, task, ended, names, openings):
        """After Stop: also the chapters of the book that it was busy with, but without a tick."""
        row = self.row
        if row in self.results and row not in self.stopped_in or self.checks and _has_chapters(self.books[row]):
            return
        book, memory = self.books[row], self.heard_of.setdefault(row, {})

        def job(*_):
            ended.wait(10)          # it still keeps the last pieces that it heard
            answer = task.so_far(book, self.known.get(row), memory)
            transcripts.keep(book, memory, answer[0] or ())
            return answer

        def then(answer, problem):
            if answer and answer[1] and answer[1].chapters:
                self._show_book(row, (answer[0], replace(answer[1], note=f"Stopped. {answer[1].note}"), None))
                self.stopped_in.add(row)
                self.table.item(row, TICK).setCheckState(Qt.Unchecked)
                self.table.item(row, FOUND).setText(f"{len(answer[1].chapters)} so far")
                self.table.item(row, REMARK).setText(f"Stopped halfway. {self.table.item(row, REMARK).text()}")
            else:
                self._fill_waiting(row)
            self._refresh()
        self.looking_back.start(job, then)

    def _name_of(self, row):
        return self.books[row].title or self.books[row].path.name

    def _show_book(self, row, answer):
        self.known[row], result, problem = answer
        journal.say(f"  {self.books[row].title or self.books[row].path.stem}: "
                    + (str(problem) if problem else f"{len(result.chapters)} chapters"), not problem)
        self.stopped_in.discard(row)
        if problem:
            self._fill_waiting(row, str(problem))
            return
        self.left.pop(row, None)
        if result.chapters:
            result = settled(result, self.books[row].chapters, self.books[row].locks)
        self.results[row] = result
        if result.chapters:
            unsure = [name for start, name in result.chapters if start in result.doubtful]
            checked, now = bool(self.checks) and _has_chapters(self.books[row]), list(self.books[row].chapters)
            remark = result.note if checked else result.note.partition(". ")[2]
            if unsure:
                more = f" and {len(unsure) - 6} more" if len(unsure) > 6 else ""
                remark = f"Not sure about {', '.join(unsure[:6])}{more}. {remark}".strip()
            self._fill(row, str(len(result.chapters)), remark,
                       result.chapters != now if checked else len(now) < 2)
        else:
            self._fill(row, "None", result.note + (" Click Look at the places." if result.places else ""))
        self.table.scrollToItem(self.table.item(row, BOOK))

    def _likely(self):
        """The row of the one selected book in which no numbers were heard, but that has places to look at, or None."""
        rows = [index.row() for index in self.table.selectionModel().selectedRows()]
        good = len(rows) == 1 and rows[0] in self.results and self.results[rows[0]].places
        return rows[0] if good else None

    def look_at_places(self, row):
        """The user chooses which of them are chapters. The places stay, so that the choice can be made again."""
        book, result = self.books[row], self.results[row]
        dialog = LikelyDialog(book, result.places, self.tools, self)
        if dialog.exec():
            chapters = dialog.list.chapters()
            self.left.pop(row, None)
            self.results[row] = replace(result, chapters=chapters, doubtful=dialog.list.doubtful(),
                                        note=f"{len(chapters)} chapters were chosen by their pauses.")
            self._fill(row, str(len(chapters)), "Chosen by their pauses, without numbers.", True)
            self._refresh()

    def _found_row(self):
        """The row of the one selected book that has new chapters, or None."""
        rows = [index.row() for index in self.table.selectionModel().selectedRows()]
        return rows[0] if len(rows) == 1 and rows[0] in self.results and self.results[rows[0]].chapters else None

    def compare(self):
        """What was found in the selected book."""
        if (row := self._likely()) is not None:
            self.look_at_places(row)
        elif (row := self._found_row()) is not None:
            self.look_at(row)

    def taken(self):
        return [(self.books[row], result) for row, result in sorted(self.results.items())
                if result.chapters and self.table.item(row, TICK).checkState() == Qt.Checked]
