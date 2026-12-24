"""The window that finds the chapters of several books by listening, one book after another."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem

from converter.audio import listening, speech
from converter.books import settings
from converter.window.listen_dialog import ListenDialog
from converter.window.table import clock
from converter.window.widgets import CutTips, Ticks, WholeRows, line_up, wrap

TICK, BOOK, NOW, FOUND, REMARK = range(5)


def _has_chapters(book):
    return len(book.chapters) > 1


class ListenToBooks(ListenDialog):
    """After exec(), taken() has (book, chapters) for the results that were ticked."""

    listened = Signal(int, object)
    STOPPED = "Stopped. The books that were done are kept until you close this window."
    READS = "Before that, the app reads every book once to find its pauses."

    def __init__(self, books, tools, parent=None):
        self.books, self.results, self.known, self.heard_of = books, {}, {}, {}
        super().__init__(books[0], tools, parent=parent)
        self.setWindowTitle(f"Find the chapters of {len(books)} books by listening")
        self.listened.connect(self._show_book)
        self.what.setItemText(0, "Find the chapters of all books")
        self.what.setItemText(1, "Check the books that have chapters, find those of the others")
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
        self.use = self._button("Use the ticked chapters", self.accept)
        layout = self.layout()
        layout.insertWidget(layout.indexOf(self.heard), self.table, 1)
        layout.itemAt(layout.count() - 1).layout().insertWidget(1, self.use)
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

    def _what(self):
        return f"These {len(self.books)} books of {clock(sum(book.duration for book in self.books))} together have"

    @property
    def can_check(self):
        return any(map(_has_chapters, self.books))

    @property
    def finds(self):
        return not self.checks or not all(map(_has_chapters, self.books))

    def _places(self):
        few, most = zip(*((len(book.chapters), 5 * len(book.chapters)) if self.checks and _has_chapters(book)
                          else listening.expected(book.duration) for book in self.books))
        return sum(few), sum(most)

    def _refresh(self):
        super()._refresh()
        if not hasattr(self, "use"):        # while the window is made
            return
        self.form.setRowVisible(self.names, False)
        self.about.setVisible(not self.results)
        self.use.setVisible(bool(self.results) and not self.work.busy)
        self.use.setEnabled(bool(self.taken()))
        self.go.setVisible(self.go.isVisibleTo(self) and len(self.results) < len(self.books))
        if self.results and self.go.text() == "Start":
            self.go.setText("Go on with the others")

    # ---- listening

    def start(self):
        if not (task := self._task()):
            return
        checks = self.checks
        to_do = [(row, book) for row, book in enumerate(self.books) if row not in self.results]

        def job(stopped, _):
            tell, tools = self._teller(stopped), self.tools.until(stopped)
            task.prepare(stopped.is_set, tell)
            for row, book in to_do:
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
            self._tell(str(problem) if problem else f"Chapters were heard in {found} of {len(self.books)} books. " +
                       ("Books where nothing changed are not ticked." if checks else
                        "Books that had chapters already are not ticked."))
        self._begin(job, then)

    def _show_book(self, row, answer):
        self.known[row], result, problem = answer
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
            self._fill(row, "None", result.note)
        self.table.scrollToItem(self.table.item(row, BOOK))

    def taken(self):
        return [(self.books[row], result.chapters) for row, result in sorted(self.results.items())
                if result.chapters and self.table.item(row, TICK).checkState() == Qt.Checked]
