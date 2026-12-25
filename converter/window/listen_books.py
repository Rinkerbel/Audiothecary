"""The window that finds the chapters of several books by listening, one book after another."""

from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem

from converter import journal
from converter.audio import listening, speech
from converter.books import settings, transcripts
from converter.window.compare_dialog import CompareDialog
from converter.window.likely_dialog import LikelyDialog
from converter.window.listen_dialog import ListenDialog
from converter.window.widgets import CutTips, Ticks, WholeRows, line_up, wrap

TICK, BOOK, NOW, FOUND, REMARK = range(5)


def _has_chapters(book):
    return len(book.chapters) > 1


class ListenToBooks(ListenDialog):
    """After exec(), taken() has (book, Result) for those that were ticked."""

    listened = Signal(int, object)
    HAS_LIST = True
    STOPPED = ("Stopped. The books that were done are kept until you close this window. What was heard is still there the "
               "next time, so that goes quickly then.")

    def __init__(self, books, tools, parent=None):
        self.books, self.results, self.known, self.heard_of = books, {}, {}, {}
        super().__init__(books[0], tools, parent=parent)
        self.setWindowTitle(f"Find the chapters of {len(books)} books by listening")
        self.listened.connect(self._show_book)
        self.what.setItemText(0, "Find the chapters of all books")
        self.what.setItemText(1, "Check the books that have chapters, find those of the others")
        self.what.setItemText(2, "Keep the starts of the books that have chapters, and only listen for the names")
        self.language.insertItem(0, "That of each book", None)
        self.language.setCurrentIndex(0)
        self.table = QTableWidget(len(books), 5)
        self.table.setHorizontalHeaderLabels(["", "Book", "Chapters now", "Found", "Remark"])
        line_up(self.table)
        for column, width in ((TICK, 34), (BOOK, 230), (NOW, 95), (FOUND, 70)):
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
        for row in range(len(books)):
            self._fill(row)
        self.table.itemSelectionChanged.connect(self._refresh)
        self.table.doubleClicked.connect(lambda _: self.compare())
        self.compare_button = self._button("Compare…", self.compare)
        self.use = self._button("Use the ticked chapters", self.accept)
        layout = self.layout()
        layout.insertWidget(layout.indexOf(self.heard), self.table, 1)
        bottom = layout.itemAt(layout.count() - 1).layout()
        bottom.insertWidget(0, self.compare_button)
        bottom.insertWidget(2, self.use)
        self.resize(820, 680)
        settings.keep_size(self, "listen_to_books")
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

    # ---- what it takes

    def _books(self):
        return self.books

    def _length(self):
        return sum(book.duration for book in self.books)

    def _to_read(self):
        return sum(book.duration for row, book in enumerate(self.books) if self.known.get(row) is None)

    @property
    def can_check(self):
        return any(map(_has_chapters, self.books))

    @property
    def finds(self):
        return not self.checks or not all(map(_has_chapters, self.books))

    def _show_more(self):
        super()._show_more()
        for part in (self.names, self.about_names):     # every book has its own
            self.form.setRowVisible(part, False)

    def _places(self):
        few, most = zip(*((len(book.chapters), 5 * len(book.chapters)) if self.checks and _has_chapters(book)
                          else listening.expected(book.duration) for book in self.books))
        return sum(few), sum(most)

    def _refresh(self):
        super()._refresh()
        if not hasattr(self, "use"):        # while the window is made
            return
        self.about.setVisible(not self.results)
        self.use.setVisible(bool(self.results) and not self.work.busy)
        self.use.setEnabled(bool(self.taken()))
        likely = self._likely()
        self.compare_button.setText("Compare…" if likely is None else "Look at the places…")
        self.compare_button.setVisible(bool(self.results))
        self.compare_button.setEnabled(likely is not None or self._comparable() is not None)
        self.go.setVisible(self.go.isVisibleTo(self) and len(self.results) < len(self.books))
        if self.results and self.go.text() == "Start":
            self.go.setText("Go on with the others")

    # ---- listening

    def start(self):
        if self._needed():
            self.manage_models()
            return
        if not (task := self._task()):
            return
        checks = self.checks
        to_do = [(row, book) for row, book in enumerate(self.books) if row not in self.results]

        def job(stopped, _):
            tell, tools = self._teller(stopped), self.tools.until(stopped)
            for row, book in to_do:
                self.row, task.tell_heard = row, self._hearer(stopped, row)
                def about(text, share, row=row):
                    tell(f"Book {row + 1} of {len(self.books)}. {text}", share)
                try:
                    answer = task.listen(book, self.known.get(row), self.heard_of.setdefault(row, {}), tools, about,
                                         check=book.chapters if checks and _has_chapters(book) else ())
                except (speech.ConversionError, OSError) as error:      # a file that cannot be read
                    answer = None, None, error
                if not stopped.is_set():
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

    def _name_of(self, row):
        return self.books[row].title or self.books[row].path.name

    def _show_book(self, row, answer):
        self.known[row], result, problem = answer
        journal.say(f"  {self.books[row].title or self.books[row].path.stem}: "
                    + (str(problem) if problem else f"{len(result.chapters)} chapters"), not problem)
        transcripts.keep(self.books[row], self.heard_of.get(row, {}), self.known[row] or ())
        if problem:
            self._fill(row, "", str(problem))
            return
        self.results[row] = result
        if result.chapters:
            unsure = [name for start, name in result.chapters if start in result.doubtful]
            checked, now = bool(result.right), list(self.books[row].chapters)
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
            self.results[row] = replace(result, chapters=chapters, doubtful=dialog.list.doubtful(),
                                        note=f"{len(chapters)} chapters were chosen by their pauses.")
            self._fill(row, str(len(chapters)), "Chosen by their pauses, without numbers.", True)
            self._refresh()

    def _comparable(self):
        """The row of the one selected book that has something to compare, or None."""
        rows = [index.row() for index in self.table.selectionModel().selectedRows()]
        good = len(rows) == 1 and rows[0] in self.results and self.results[rows[0]].chapters
        return rows[0] if good and self.books[rows[0]].chapters else None

    def compare(self):
        """Shows the old and the new chapters of one book. The answer is its tick."""
        if (row := self._likely()) is not None:
            self.look_at_places(row)
            return
        if (row := self._comparable()) is None:
            return
        book, result = self.books[row], self.results[row]
        dialog = CompareDialog(book, book.chapters, result.chapters, result.doubtful, self.tools, self)
        dialog.exec()
        if dialog.answered:
            if dialog.result() and dialog.is_edited:
                self.results[row] = result.with_chapters(dialog.chapters(), dialog.doubtful())
                self.table.item(row, FOUND).setText(str(len(dialog.chapters())))
            self.table.item(row, TICK).setCheckState(Qt.Checked if dialog.result() else Qt.Unchecked)

    def taken(self):
        return [(self.books[row], result) for row, result in sorted(self.results.items())
                if result.chapters and self.table.item(row, TICK).checkState() == Qt.Checked]
