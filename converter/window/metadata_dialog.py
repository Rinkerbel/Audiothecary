"""The window that copies metadata from one book to another, whichever file it belongs to."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from converter.audio import engine
from converter.books import library, settings
from converter.window.remembered import RememberedBooks
from converter.window.table import clock
from converter.window.widgets import MessageBox, OkCancel, Ticks, WholeRows, line_up, wrap
from converter.window.work import Work

BOOK, SOURCE, FIRST = range(3)
KINDS = list(library.KINDS)
NOTHING, OTHERS = "Nothing", "Another book…"
MISSING = {library.TITLE: "title", library.PEOPLE: "author or narrator", library.SERIES: "series",
           library.CHAPTERS: "chapters", library.COVER: "cover", library.OTHER: "other tags"}


def _folder_name(place):
    """The folders for copies say nothing about a book, and the first one was even called "From phone"."""
    name = Path(place).parent.name
    return "Copied" if name in ("From phone", "Copied books") else name


def _why_not(record, book, kind, looking=False):
    """Why there is nothing to tick."""
    if kind == library.COVER and record.cover is None:
        return "Looking for the cover…" if looking else "The cover is not known"
    if not library.has(record, kind):
        return f"The source has no {MISSING[kind]}"
    if kind == library.CHAPTERS and library.chapters_do_not_fit(record, book):
        late = sum(start >= book.duration for start, _ in record.chapters)
        return (f"{late} of the {len(record.chapters)} chapters would be after the end of this book" if late else
                "The chapters do not fit the length of this book")
    return "Already the same"


def _apart(record, book):
    """Such as "14 seconds" or "3 minutes", for two lengths."""
    seconds = round(abs(record.duration - book.duration))
    count, unit = (seconds, "second") if seconds < 100 else (round(seconds / 60), "minute")
    return f"{count} {unit}{'' if count == 1 else 's'}"


def _shown(text, most=150):
    text = " ".join(text.split())
    return text if len(text) <= most else text[:most] + "…"


def _name(known):
    record = known.record
    return " · ".join(filter(None, (record.title, clock(record.duration), f"{known.count} chapters" * (known.count > 1),
                                    _folder_name(record.place))))


def _places(known, others=()):
    """All files that it is known from."""
    files = [known.record.place, *(place for place, _ in known.copies)]
    for other in others:
        files += [other.record.place, *(place for place, _ in other.copies)]
    files = list(dict.fromkeys(files))
    return "\n".join(files[:8]) + (f"\nand {len(files) - 8} more" if len(files) > 8 else "")


class MetadataDialog(QDialog):
    """known are the books that something can be copied from, as Known. chosen() has (book, Record, kinds) after exec().

    covers has {place: book} of those whose cover nobody read yet. That happens when one of them is chosen. of is the
    Library that they are from, and listed has the places of the books in the list.
    """

    def __init__(self, books, known, tools, parent=None, covers=None, of=None, listed=()):
        super().__init__(parent)
        self.setWindowTitle("Copy metadata")
        self.books, self.known, self.tools, self.of = books, list(known), tools, of
        self.listed = set(listed)
        self.whole, self.looked, self.before, self.filling = {}, set(), {}, True
        self._sort()
        self.work, self.sources = Work(self), []
        self.covers, self.looking = covers or {}, Work(self)
        about = QLabel("Choose for every book which one to copy from, and tick what it should get. A click on a "
                       "heading ticks the whole column. With several rows selected, a tick counts for all of them.",
                       wordWrap=True)
        self.table = QTableWidget(len(books), FIRST + len(KINDS))
        self.table.setHorizontalHeaderLabels(["Book", "Copy from", *library.KINDS.values()])
        line_up(self.table)
        header = self.table.horizontalHeader()
        self.table.setColumnWidth(BOOK, 220)
        header.setSectionResizeMode(SOURCE, QHeaderView.Stretch)
        for column in range(FIRST, FIRST + len(KINDS)):
            self.table.setColumnWidth(column, header.fontMetrics().horizontalAdvance(
                self.table.horizontalHeaderItem(column).text()) + 26)
        header.sectionClicked.connect(self._switch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        for column in range(FIRST, FIRST + len(KINDS)):
            self.table.setItemDelegateForColumn(column, Ticks(self.table))
        self.note = QLabel(wordWrap=True)
        self.add = QPushButton("From a file…")
        self.add.setAutoDefault(False)
        self.add.setToolTip(wrap("Metadata that was exported, or another audiobook"))
        self.add.clicked.connect(self.choose_file)
        self.remembered = QPushButton("Remembered books…")
        self.remembered.setAutoDefault(False)
        self.remembered.setToolTip(wrap("Everything that the app remembers, to search in it or to forget some of it"))
        self.remembered.clicked.connect(lambda: self._open_remembered())
        self.remembered.setVisible(bool(of))
        self.warning = QLabel(wordWrap=True)        # about chapters of another recording
        self.warning.hide()
        self.box = OkCancel(self)
        bottom = QHBoxLayout()
        bottom.addWidget(self.add)
        bottom.addWidget(self.remembered)
        bottom.addWidget(self.note, 1)
        bottom.addWidget(self.box)
        layout = QVBoxLayout(self)
        layout.addWidget(about)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.warning)
        layout.addLayout(bottom)
        for row, book in enumerate(books):
            item = QTableWidgetItem(book.title or book.path.name)
            item.setToolTip(wrap(str(book.originals[0])))
            self.table.setItem(row, BOOK, item)
            source = QComboBox()
            source.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            source.activated.connect(lambda _, row=row: self._activated(row))
            self.sources.append(source)
            self.table.setCellWidget(row, SOURCE, source)
            self._fill(row)
        self.filling = False
        self.table.itemChanged.connect(self._ticked)
        self.resize(1000, 460)
        settings.keep_size(self, "metadata")
        self._count()

    def _sort(self):
        self.shelf = library.Shelf(self.known)

    def _fill(self, row, chosen=None):
        """What is likely for one book: the same recording, other versions of the book, and a few volumes of its series.
        Everything else is in the window behind the last line."""
        book, source = self.books[row], self.sources[row]
        how, like = self.shelf.like(book)
        like = [one for one, _ in like]
        if how == library.SAME:
            like += [one for one, _ in self.shelf.versions(book) if one not in like]
        like = library.grouped(like)
        there = {id(one) for head, others in like for one in (head, *others)}
        files = [one for one in self.known if one.how == library.FILE and id(one) not in there]
        # A book without tags does not say its series, but the same one with tags does.
        near = self.shelf.volumes(book) or (self.shelf.volumes(like[0][0].record.as_book()) if like else [])
        volumes = [one for one in near if id(one) not in there and one not in files]
        if chosen and all(chosen is not one for one in (*(head for head, _ in like), *files, *volumes)):
            files.insert(0, chosen)
        source.clear()
        source.addItem(NOTHING, None)
        for some in (like, [(one, ()) for one in files], [(one, ()) for one in volumes]):
            if some and source.count() > 1:
                source.insertSeparator(source.count())
            for one, others in some:
                source.addItem(_name(one), one)
                source.setItemData(source.count() - 1, wrap(_places(one, others)), Qt.ToolTipRole)
        source.insertSeparator(source.count())
        source.addItem(OTHERS, OTHERS)
        useful = next((one for one, _ in like if one.gives(book)
                       or library.differences(self._whole(one).record, book)), None)
        chosen = chosen or useful
        source.setCurrentIndex(next((n for n in range(source.count()) if chosen and source.itemData(n) is chosen), 0))
        self._show(row)

    def _activated(self, row):
        if self.sources[row].currentData() != OTHERS:
            self._show(row)
            return
        picked = self._open_remembered(self.books[row])
        if picked or self.sources[row].currentData() == OTHERS:
            self._fill(row, picked or self.before.get(row))

    def _open_remembered(self, book=None):
        """To choose one for a book, or only to look at them. Those that were forgotten there are gone here too."""
        window = RememberedBooks(self.known, self.of, self.listed, self, book)
        picked = window.chosen() if window.exec() and book else None
        if gone := {id(one) for one in window.forgotten}:
            self.known = [one for one in self.known if id(one) not in gone]
            self._sort()
            self.filling = True
            for row in range(len(self.books)):
                before = self.before.get(row)
                self.before[row] = None if before and id(before) in gone else before
                ticks = self._ticks(row)
                self._fill(row, self.before[row])
                if before and self.sources[row].currentData() is before:
                    self._tick(row, ticks)
            self.filling = False
            self._count()
        return picked

    def _ticks(self, row):
        """{column: state} of what can be ticked there."""
        items = {column: self.table.item(row, column) for column in range(FIRST, FIRST + len(KINDS))}
        return {column: item.checkState() for column, item in items.items() if item and item.flags() & Qt.ItemIsUserCheckable}

    def _tick(self, row, ticks):
        for column, state in ticks.items():
            self._set([row], column, state)

    def _whole(self, one):
        """With everything that is known about it, which is only read for those that are looked at."""
        if id(one) not in self.whole:
            self.whole[id(one)] = self.of.complete(one) if self.of else one
        return self.whole[id(one)]

    def _record(self, row):
        """What is chosen for a book, or None."""
        one = self.sources[row].currentData()
        return self._whole(one).record if isinstance(one, library.Known) else None

    def _can_look(self, row):
        """Whether the cover of what is chosen there still has to be read."""
        one = self.sources[row].currentData()
        return (isinstance(one, library.Known) and id(one) not in self.looked and self._whole(one).record.cover is None
                and (one.record.place in self.covers or one.how == library.SEEN and one.cover))

    def _show(self, row):
        book, record = self.books[row], self._record(row)
        self.before[row] = self.sources[row].currentData() if record else None
        changes, good = library.advised(record, book) if record else ({}, ())
        if looking := self._can_look(row):
            self._look_for_covers()
        self.table.blockSignals(True)
        for column, kind in enumerate(KINDS, FIRST):
            item = QTableWidgetItem()
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            if kind in changes:
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if kind in good else Qt.Unchecked)
                tip = "\n".join(f"{name.capitalize()}: {_shown(now) or 'nothing'} → {_shown(new)}"
                                for name, now, new in changes[kind][:12])
                if kind == library.CHAPTERS and kind not in good:
                    tip += f"\nThe lengths differ by {_apart(record, book)}, so the times are probably wrong."
                item.setToolTip(wrap(tip))
            elif record:
                item.setToolTip(wrap(_why_not(record, book, kind, looking)))
            self.table.setItem(row, column, item)
        self.table.blockSignals(False)
        self._count()

    def _look_for_covers(self):
        """In the background, those of the books that are chosen now."""
        if self.looking.busy:
            return
        wanted = {id(one): one for row, source in enumerate(self.sources) if self._can_look(row)
                  and (one := source.currentData())}
        if not wanted:
            return
        self.looked |= set(wanted)

        def read(one, tools):
            if book := self.covers.get(one.record.place):
                return engine.read_cover(book, tools)
            for place, size in [(one.record.place, one.size), *one.copies]:
                path = Path(place)      # only read before, so it can be gone or another file by now
                if path.is_file() and path.stat().st_size == size:
                    if found := engine.read_cover(engine.read_book(path, tools), tools):
                        return found
            return None

        def job(stopped, _):
            tools, found = self.tools.until(stopped), {}
            for number, one in wanted.items():
                try:
                    found[number] = read(one, tools)
                except Exception:       # the file can be anything by now
                    found[number] = None
            return found

        def then(found, _):
            for number, one in wanted.items():
                self._whole(one).record.cover = (found or {}).get(number)
            for row, source in enumerate(self.sources):
                if id(source.currentData()) in wanted:
                    ticks = self._ticks(row)        # what the user changed in the meantime
                    self._show(row)
                    self._tick(row, ticks)
            self._look_for_covers()
        self.looking.start(job, then)

    # ---- ticks

    def _set(self, rows, column, state):
        self.table.blockSignals(True)
        for row in rows:
            item = self.table.item(row, column)
            if item.flags() & Qt.ItemIsUserCheckable:
                item.setCheckState(state)
        self.table.blockSignals(False)
        self._count()

    def _ticked(self, item):
        rows = {index.row() for index in self.table.selectionModel().selectedRows()}
        if item.column() >= FIRST:
            self._set(rows if item.row() in rows else {item.row()}, item.column(), item.checkState())

    def _switch(self, column):
        """All of this column, or none if all are ticked."""
        if column >= FIRST:
            items = [self.table.item(row, column) for row in range(len(self.books))]
            on = any(item.flags() & Qt.ItemIsUserCheckable and item.checkState() != Qt.Checked for item in items)
            self._set(range(len(self.books)), column, Qt.Checked if on else Qt.Unchecked)

    def chosen(self):
        found = []
        for row, book in enumerate(self.books):
            kinds = [kind for column, kind in enumerate(KINDS, FIRST)
                     if (item := self.table.item(row, column)) and item.flags() & Qt.ItemIsUserCheckable
                     and item.checkState() == Qt.Checked]
            if kinds:
                found.append((book, self._record(row), kinds))
        return found

    def _warn(self):
        """What to know about chapters of a recording that is a little longer or shorter."""
        lines, column = [], FIRST + KINDS.index(library.CHAPTERS)
        for row, book in enumerate(self.books[:len(self.sources)]):
            record, item = self._record(row), self.table.item(row, column)
            if not record or not item or len(record.chapters) < 2:
                continue
            name = f"{book.title or book.path.stem}: " if len(self.books) > 1 else ""
            if library.chapters_do_not_fit(record, book):
                lines.append(f"{name}{_why_not(record, book, library.CHAPTERS)}, so they cannot be copied.")
            elif item.checkState() == Qt.Checked and abs(record.duration - book.duration) > library.SAME_LENGTH:
                lines.append(f"{name}The lengths differ by {_apart(record, book)}, so check the chapters with "
                             "Snap all to pauses afterwards.")
            elif item.flags() & Qt.ItemIsUserCheckable and library.apart(record, book) > library.CLOSE:
                lines.append(f"{name}The lengths differ by {_apart(record, book)}, so the chapters are not ticked.")
        more = [f"And {len(lines) - 3} more books like that."] if len(lines) > 4 else []
        self.warning.setText("\n".join(lines[:3] + more if more else lines))
        self.warning.setVisible(bool(lines))

    def _count(self):
        if self.filling:
            return          # once is enough, when all of them are there
        self._warn()
        count = len(self.chosen())
        self.box.button(self.box.StandardButton.Ok).setEnabled(bool(count))
        self.note.setText(f"{count} book{' gets' if count == 1 else 's get'} new metadata." if count else
                          "Nothing is ticked.")

    # ---- a file

    def choose_file(self):
        kinds = " ".join("*" + kind for kind in [".json", *sorted(engine.EXTENSIONS)])
        path, _ = QFileDialog.getOpenFileName(self, "Metadata from a file", "", f"Metadata and audiobooks ({kinds})")
        if path:
            self.read_file(Path(path))

    def read_file(self, path):
        def job(stopped, _):
            if path.suffix.lower() not in engine.EXTENSIONS:
                return library.read(path)
            tools = self.tools.until(stopped)
            book = engine.read_book(path, tools)
            return [library.Record.of(book, engine.read_cover(book, tools) or b"")]

        def then(records, problem):
            self.add.setEnabled(True)
            if problem:
                self._count()
                MessageBox.warning(self, "Metadata", str(problem))
                return
            new = [library.Known.of(record, library.FILE) for record in records]
            self.known = new + self.known       # also one of the same file, because it can have other tags now
            self._sort()
            alone = new[0] if len(new) == len(self.books) == 1 else None
            self.filling = True
            for row, book in enumerate(self.books):
                self._fill(row, next((one for one in new if one.record.fits(book)), alone) or self.before.get(row))
            self.filling = False
            self._count()
        self.add.setEnabled(False)
        self.note.setText(f"Reading {path.name}…")
        self.work.start(job, then)

    def done(self, result):
        self.work.stop()
        self.looking.stop()
        super().done(result)
