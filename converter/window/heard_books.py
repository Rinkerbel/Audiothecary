"""What was heard in several books, and the window that shows it: which chapters to look at, and which books get theirs."""

import re
from dataclasses import replace

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QDialog, QHBoxLayout, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from converter.audio import counts
from converter.audio.chapter_compare import difference, differences, settled
from converter.audio.listening import usual_words
from converter.books import kept_heard, settings
from converter.window import look
from converter.window.likely_dialog import LikelyDialog
from converter.window.many_books import title_of
from converter.window.snap_dialog import SnapReview, Snapped
from converter.window.table import clock
from converter.window.widgets import AllBox, CutTips, LinedHeader, Ticks, wrap

TICK, NAME, NOW, FOUND, REMARK = range(5)
ROW, START = Qt.UserRole, Qt.UserRole + 1       # what a line is about: a book, and there a chapter or the ones without a remark
REST = "rest"
MANY = 20           # chapters to look at. A book with more is closed at first, so that the other books are not far below it


class Found:
    """What was heard in these books, by their place in the list, and what the user made of it."""

    def __init__(self, books):
        self.books, self.results = books, {}
        self.problems = {}          # why a book could not be heard
        self.compared = {}          # what is different from the chapters that the book has, as from differences(), and still to look at
        self.ticked = set()
        self.looked = set()         # those that the user looked at
        self.stopped = set()        # those in which it was stopped, so that not everything was heard
        self.checked = set()        # those where it only listened at the chapters that there are

    def put(self, row, result, checked=False, stopped=False):
        book, now = self.books[row], list(self.books[row].chapters)
        if result.chapters:
            result = settled(result, now, book.locks)
        self.problems.pop(row, None)
        for rows, is_one in ((self.checked, checked), (self.stopped, stopped), (self.looked, False)):
            rows.add(row) if is_one else rows.discard(row)
        self._keep(row, result, bool(result.chapters) and not stopped and (result.chapters != now if checked else len(now) < 2))

    def fail(self, row, problem):
        self.problems[row] = str(problem)

    def _keep(self, row, result, tick):
        book = self.books[row]
        self.results[row] = result
        self.compared[row] = differences(book.chapters, result.chapters, book.doubts) if len(book.chapters) > 1 else ({}, None)
        self.ticked.add(row) if tick else self.ticked.discard(row)

    def choose(self, row, chapters, doubtful):
        """The user chose which of the places of a book are chapters. The places stay, so that the choice can be made again."""
        self.looked.discard(row)
        self._keep(row, replace(self.results[row], chapters=chapters, doubtful=doubtful,
                                note=f"{counts.chapters(len(chapters))} were chosen. They were chosen by their pauses, without numbers."), True)

    def look(self, row, editor):
        """What the user made of them in the chapter editor."""
        result, chapters = self.results[row], list(editor.chapters)
        missing, note = result.missing, result.note
        if missing:
            there = {head.number for _, name in chapters if (head := usual_words().heading(name + "."))}
            if len(left := [number for number in missing if number not in there]) < len(missing):
                missing = left
                told = f" Not heard: {', '.join(map(str, left[:12]))}{' and more' if len(left) > 12 else ''}." if left else ""
                note = re.sub(r" ?Not heard: .*?\.", told, note, count=1)
        self.results[row] = replace(result, chapters=chapters, doubtful=dict(editor.doubtful), right=sorted(editor.locked),
                                    missing=missing, note=note)
        self.compared[row] = dict(editor.was), editor.gone
        self.looked.add(row)
        self.ticked.add(row) if chapters and chapters != self.books[row].chapters else self.ticked.discard(row)

    def before(self, row, start):
        """Where a chapter that was found started until now, or None if it is new."""
        if self.compared[row][1] is None:
            return None
        was = self.compared[row][0].get(start)
        return was.start if was else start

    def to_look(self, row):
        """{start: why} of the chapters that the chapter editor asks about, also of those before that were not found."""
        if row not in self.results:
            return {}
        result, (was, gone) = self.results[row], self.compared[row]
        found = {}
        for start, _ in result.chapters:
            changed = difference(start, was.get(start))
            if changed or start in result.doubtful:
                found[start] = " ".join(filter(None, [f"{changed[0].upper()}{changed[1:]}." if changed else "", result.doubtful.get(start, "")]))
        return dict(sorted({**{start: "It was there before, but was not found." for start in gone or ()}, **found}.items()))

    def remark(self, row):
        if row not in self.results:
            return self.problems.get(row, "")
        result, left = self.results[row], len(self.to_look(row))
        if not result.chapters:
            return ("Double-click to choose the chapters yourself. " if result.places else "") + result.note
        # How many there are is in the list already. After a look, the other numbers are no longer right either.
        note = result.not_heard if row in self.looked else result.note if row in self.checked else result.note.partition(". ")[2]
        about = f"{counts.spelled_first(left)} to look at." if left else "Nothing is left to look at." if row in self.looked else ""
        return " ".join(filter(None, ["Stopped halfway." if row in self.stopped else "", about, note]))

    def is_done(self, row):
        """Going on in a book that the user looked at would undo that, so it is left alone."""
        return row in self.results and (row not in self.stopped or row in self.looked)

    def taken(self):
        return [(self.books[row], result) for row, result in sorted(self.results.items()) if result.chapters and row in self.ticked]


class _Lines(Ticks):
    """Lines that are a little higher than their text, without a frame around the current cell."""

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(option.fontMetrics.height() + 10)
        return size


class _Tree(QTreeWidget):
    """Looks like the library with its collapsible headers. Enter and space are for the window."""

    entered, spaced = Signal(), Signal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.entered.emit()
        elif event.key() == Qt.Key_Space:
            self.spaced.emit()
        else:
            super().keyPressEvent(event)

    def drawRow(self, painter, option, index):
        palette = self.palette()
        if not index.parent().isValid():
            painter.fillRect(option.rect, look.faint(palette, 0.06))
        super().drawRow(painter, option, index)
        painter.fillRect(option.rect.left(), option.rect.bottom(), self.viewport().width(), 1, look.faint(palette, 0.1))

    def drawBranches(self, painter, rect, index):
        if self.model().hasChildren(index):
            side = 14
            look.paint_icon(painter, "open" if self.isExpanded(index) else "closed",
                            QRectF(rect.right() - self.indentation() + (self.indentation() - side) / 2 + 1, rect.center().y() - side / 2 + 1, side, side),
                            look.faint(self.palette(), 0.68))


class HeardBooks(QDialog):
    """found has what the user made of it, also after it is closed. If goes_on is True then, the user wants the books that were not
    heard yet. said is a line about how the listening went."""

    def __init__(self, found, tools, said="", parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Chapters heard in {len(found.books)} books")
        self.found, self.tools, self.said, self.goes_on = found, tools, said, False
        self.about = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.tree = _Tree(columnCount=5, uniformRowHeights=True, expandsOnDoubleClick=False, allColumnsShowFocus=True)
        self.tree.setAccessibleName("What was heard")
        self.tree.setHeader(LinedHeader(self.tree))
        self.tree.setHeaderLabels(["", "Book", "Chapters now", "Found", "Remark"])
        self.tree.setTreePosition(NAME)
        self.tree.header().setStretchLastSection(True)
        self.tree.header().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        for column in (NOW, FOUND):
            self.tree.headerItem().setTextAlignment(column, Qt.AlignRight | Qt.AlignVCenter)
        self.tree.header().setMinimumSectionSize(20)
        for column, width in ((TICK, 24), (NAME, 300), (NOW, 100), (FOUND, 80)):
            self.tree.setColumnWidth(column, width)
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tree.setItemDelegate(_Lines(self.tree))
        CutTips(self.tree)
        self.all = AllBox(self.tree, TICK)
        self.all.clicked.connect(self._tick_all)
        self.look_button = self._button("Look at it…", self.look_at_selected)
        self.go_on_button = self._button("Go on with the others…", self.go_on)
        self.use = self._button("Use the ticked books", self.accept)
        self.cancel = self._button("Cancel", self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.look_button)
        bottom.addStretch()
        for button in (self.go_on_button, self.use, self.cancel):
            bottom.addWidget(button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.about)
        layout.addWidget(self.tree, 1)
        layout.addLayout(bottom)
        for row in range(len(found.books)):
            self.tree.addTopLevelItem(QTreeWidgetItem())
            self._show_book(row)
            left = len(found.to_look(row))
            self.tree.topLevelItem(row).setExpanded(0 < left <= MANY)
            if (rest := self._rest(row)) and not left:
                rest.setExpanded(True)      # opening the book then shows its chapters, and not only a line about them
        self.tree.itemChanged.connect(self._ticked)
        self.tree.itemSelectionChanged.connect(self._refresh)
        self.tree.itemDoubleClicked.connect(lambda item, column: self.look_at(*self._about(item)))
        self.tree.entered.connect(self.look_at_selected)
        self.tree.spaced.connect(self._tick_selected)
        first = next((row for row in range(len(found.books)) if found.to_look(row)), 0)
        self._select(first, next(iter(found.to_look(first)), None))
        self.resize(940, 640)
        settings.keep_size(self, "heard_books")
        self._refresh()

    @staticmethod
    def _button(text, action):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.clicked.connect(lambda: action())
        return button

    # ---- the lines

    @staticmethod
    def _about(item):
        """(row of the book, start of the chapter or None) of a line."""
        start = item.data(NAME, START)
        return item.data(NAME, ROW), None if start == REST else start

    def _rest(self, row):
        """The line with the chapters that need no look below it, or None."""
        book = self.tree.topLevelItem(row)
        last = book.child(book.childCount() - 1) if book.childCount() else None
        return last if last and last.data(NAME, START) == REST else None

    def _fill(self, item, row, start, texts, weak=False):
        item.setData(NAME, ROW, row)
        item.setData(NAME, START, start)
        for column, text in enumerate(texts, NAME):
            item.setText(column, " ".join(text.split()))
            item.setToolTip(column, wrap(text))
            if weak:
                item.setForeground(column, look.faint(self.palette(), 0.6))
        for column in (NOW, FOUND):
            item.setTextAlignment(column, Qt.AlignRight | Qt.AlignVCenter)

    def _show_book(self, row):
        """The book and its chapters: first those to look at, then the others below a line that can be closed."""
        found, book, item = self.found, self.found.books[row], self.tree.topLevelItem(row)
        result, places = found.results.get(row), found.to_look(row)
        was_open = bool((rest := self._rest(row)) and rest.isExpanded())
        self.tree.blockSignals(True)
        item.takeChildren()
        count = str(len(result.chapters) or "None") if result else ""
        if row in found.stopped:
            count = f"{count} so far"
        remark = found.remark(row)
        if not result and not remark:
            remark = "Not finished yet." if kept_heard.stopped(book) else "Not heard yet."
        self._fill(item, row, None, (title_of(book), str(len(book.chapters) or "None"), count, remark))
        font = self.tree.font()
        font.setBold(True)
        item.setFont(NAME, font)
        item.setForeground(REMARK, look.tone(self.palette(), "bad") if row in found.problems and not result else self.palette().text())
        item.setFlags(item.flags() & ~Qt.ItemIsUserCheckable)       # Qt gives it to every line
        if result and result.chapters:
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(TICK, Qt.Checked if row in found.ticked else Qt.Unchecked)
            names, gone = dict(result.chapters), found.compared[row][1] or {}
            sign = look.icon("attention", look.tone(self.palette(), "odd"))
            for start, why in places.items():
                is_gone, line = start not in names, QTreeWidgetItem(item)
                before = start if is_gone else found.before(row, start)
                self._fill(line, row, start, ((gone[start][0] if is_gone else names[start]) or "No title",
                                              "" if before is None else clock(before), "" if is_gone else clock(start), why))
                line.setIcon(NAME, sign)
            if others := [chapter for chapter in result.chapters if chapter[0] not in places]:
                rest = QTreeWidgetItem(item)
                self._fill(rest, row, REST, (f"{counts.chapters(len(others))} without a remark",), True)
                for start, name in others:
                    before = found.before(row, start)
                    self._fill(QTreeWidgetItem(rest), row, start,
                               (name or "No title", "" if before is None else clock(before), clock(start), ""), True)
                rest.setExpanded(was_open)
        self.tree.blockSignals(False)

    def _select(self, row, start=None):
        """The line of a chapter, or if it is not among those to look at, of its book."""
        book = self.tree.topLevelItem(row)
        item = next((book.child(n) for n in range(book.childCount()) if start is not None and book.child(n).data(NAME, START) == start), book)
        self.tree.setCurrentItem(item)
        self.tree.scrollToItem(item)

    # ---- ticks and buttons

    def _ticked(self, item, column):
        if column == TICK and item.parent() is None:
            row = item.data(NAME, ROW)
            (self.found.ticked.add if item.checkState(TICK) == Qt.Checked else self.found.ticked.discard)(row)
            self._refresh()

    def _tick_all(self):
        can = {row for row, result in self.found.results.items() if result.chapters}
        self.found.ticked = set() if self.all.all_ticked else can
        self.tree.blockSignals(True)
        for row in can:
            self.tree.topLevelItem(row).setCheckState(TICK, Qt.Checked if row in self.found.ticked else Qt.Unchecked)
        self.tree.blockSignals(False)
        self.tree.viewport().update()
        self._refresh()

    def _refresh(self):
        found, books = self.found, range(len(self.found.books))
        left = sum(len(found.to_look(row)) for row in books)
        self.about.setText(" ".join(filter(None, [
            self.said, f"{counts.chapters(left)} {'needs' if left == 1 else 'need'} a look. Double-click one to hear it in the chapter editor." if left else
            "Nothing is left to look at." if found.looked else ""])))
        self.all.show_state(len(found.taken()), sum(bool(result.chapters) for result in found.results.values()))
        self.use.setEnabled(bool(found.taken()))
        self.go_on_button.setVisible(not all(map(found.is_done, books)))
        item = self.tree.currentItem()
        self.look_button.setEnabled(bool(item) and self._can_look(self._about(item)[0]))
        self.look_button.setText("Look at the places…" if item and self._has_places(*self._about(item)) else "Look at it…")

    def go_on(self):
        self.goes_on = True
        self.reject()

    def taken(self):
        return self.found.taken()

    def _tick_selected(self):
        """The book that is selected, or the one of the chapter that is."""
        if item := self.tree.currentItem():
            row = self._about(item)[0]
            if (book := self.tree.topLevelItem(row)).flags() & Qt.ItemIsUserCheckable:
                book.setCheckState(TICK, Qt.Unchecked if row in self.found.ticked else Qt.Checked)

    # ---- looking at them

    def _can_look(self, row):
        return row in self.found.results and bool(self.found.results[row].chapters or self.found.results[row].places)

    def _has_places(self, row, start):
        """Whether the user can choose the chapters of this book by their pauses, because no numbers were heard."""
        return start is None and self._can_look(row) and bool(self.found.results[row].places)

    def look_at_selected(self):
        if item := self.tree.currentItem():
            self.look_at(*self._about(item))

    def look_at(self, row, start=None):
        """The chapter editor with what was found, beside the chapters that the book has now. It begins at this start, or at the
        first place to look at."""
        if not self._can_look(row):
            return
        book, result, places = self.found.books[row], self.found.results[row], list(self.found.to_look(row))
        if self._has_places(row, start):
            dialog = LikelyDialog(book, result.places, self.tools, self)
            if not dialog.exec():
                return
            self.found.choose(row, dialog.list.chapters(), dialog.list.doubtful())
        else:
            dialog = SnapReview(book, Snapped(result.chapters, result.doubtful, set(result.right)), self.tools, self,
                                "chapters found by listening", start, *self.found.compared[row])
            if not dialog.exec():
                return
            self.found.look(row, dialog.editor)
        self._show_book(row)
        left = self.found.to_look(row)
        # The same one if it still needs a look, and otherwise the next.
        after = [place for place in [*places[places.index(start):], *places] if place in left] if start in places else list(left)
        self._select(row, next(iter(after), None))
        self._refresh()
