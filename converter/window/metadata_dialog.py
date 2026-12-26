"""The window that copies metadata from one book to another, whichever file it belongs to."""

from pathlib import Path

from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMenu, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from converter.audio import durations, engine
from converter.books import library, settings
from converter.books.together import MANY_COVERS, OWN, Together, is_more
from converter.window import look, widgets
from converter.window.remembered import FROM, RememberedBooks
from converter.window.table import clock
from converter.window.widgets import MessageBox, OkCancel, Ticks, WholeRows, line_up, wrap
from converter.window.work import Work

BOOK, SOURCE, FIRST = range(3)
KINDS = list(library.KINDS)
NOTHING, OTHERS = "Nothing", "Another book…"
SEVERAL = Qt.UserRole + 1       # on a tick, if what is known disagrees there
MISSING = {library.TITLE: "title", library.PEOPLE: "author or narrator", library.SERIES: "series",
           library.CHAPTERS: "chapters", library.COVER: "cover", library.OTHER: "other tags"}


def _folder_name(place):
    return library.told_apart([place])[0]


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
    """Such as "14 s" or "3 min", for two lengths."""
    return durations.length(abs(record.duration - book.duration), 100)


def _shown(text, most=150):
    text = " ".join(text.split())
    return text if len(text) <= most else text[:most] + "…"


def _where(known):
    """Such as "Audible, edited", for one of several sources."""
    return ", ".join(filter(None, (_folder_name(known.record.place), FROM[known.how].lower())))


def _name(known, folder=""):
    if isinstance(known, Together):
        return f"All that is known ({len(known.ones)} copies)"
    record = known.record
    return " · ".join(filter(None, (record.title, clock(record.duration), f"{known.count} chapters" * (known.count > 1),
                                    folder)))


def _names(ones):
    """For the list of sources. Only those that look the same say where they are from."""
    names = list(map(_name, ones))
    for name in {name for name in names if names.count(name) > 1}:
        same = [number for number, other in enumerate(names) if other == name]
        for number, folder in zip(same, library.told_apart([ones[number].record.place for number in same])):
            names[number] = _name(ones[number], folder)
    return names


def _places(known, others=()):
    """All files that it is known from."""
    files = [known.record.place, *(place for place, _ in known.copies)]
    for other in others:
        files += [other.record.place, *(place for place, _ in other.copies)]
    files = list(dict.fromkeys(files))
    return "\n".join(files[:8]) + (f"\nand {len(files) - 8} more" if len(files) > 8 else "")


class _Choices(Ticks):
    """Ticks with a small arrow at the right where there are several values. A click on it calls asked(row, column)."""

    def __init__(self, table, asked):
        super().__init__(table)
        self.asked = asked

    @staticmethod
    def _arrow(rect):
        return QRectF(rect.right() - 19, rect.center().y() - 7, 15, 15)

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if index.data(SEVERAL):
            look.paint_icon(painter, "open", self._arrow(option.rect), look.tone(self.parent().palette(), "odd"), 2.4)

    def editorEvent(self, event, model, option, index):
        clicks = QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick
        if (index.data(SEVERAL) and event.type() in clicks
                and event.position().x() >= self._arrow(option.rect).left() - 2):
            if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
                self.asked(index.row(), index.column())
            return True
        return super().editorEvent(event, model, option, index)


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
        self.good = {}          # {row: the kinds that make sense}
        self.together = {}      # {row: (Together, the entries as they are in known)}
        self._sort()
        self.work, self.sources = Work(self), []
        self.covers, self.looking = covers or {}, Work(self)
        about = QLabel("Choose for every book which one to copy from, and tick what it should get. A click on a "
                       "heading ticks the whole column. With several rows selected, a tick counts for all of them. A small "
                       "arrow says that there are several values, and a click on it lets you choose.",
                       wordWrap=True)
        self.table = QTableWidget(len(books), FIRST + len(KINDS))
        self.table.setHorizontalHeaderLabels(["Book", "Copy from", *library.KINDS.values()])
        line_up(self.table)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(BOOK, QHeaderView.Stretch)
        self.table.setColumnWidth(SOURCE, 400)      # the drop-down list is as wide as this
        for column in range(FIRST, FIRST + len(KINDS)):
            self.table.setColumnWidth(column, header.fontMetrics().horizontalAdvance(
                self.table.horizontalHeaderItem(column).text()) + 30)
        header.sectionClicked.connect(self._switch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        for column in range(FIRST, FIRST + len(KINDS)):
            self.table.setItemDelegateForColumn(column, _Choices(self.table, self._ask_which))
        self.note = QLabel(wordWrap=True)
        self.add = QPushButton("From a file…")
        self.add.setAutoDefault(False)
        self.add.setToolTip(wrap("Metadata that was exported, or another audiobook"))
        self.add.clicked.connect(self.choose_file)
        self.remembered = QPushButton("Remembered books…")
        self.remembered.setAutoDefault(False)
        self.remembered.setToolTip(wrap("Everything that the app remembers, to search in it or to forget some of it"))
        self.remembered.clicked.connect(lambda: self._open_remembered())
        if not of:
            self.remembered.hide()
        self.warning = QLabel(wordWrap=True)        # about chapters of another recording
        self.warning.hide()
        self.box = OkCancel(self)
        bottom = QHBoxLayout()
        for text, tip, which in (("Suggested", "Tick what makes sense for each book", lambda row, kind: kind in self.good[row]),
                                 ("All", "Tick everything that a book can get", lambda row, kind: True),
                                 ("None", "Clear every tick", lambda row, kind: False)):
            button = QPushButton(text)
            button.setAutoDefault(False)
            button.setToolTip(wrap(tip))
            button.clicked.connect(lambda _=False, which=which: self.tick(which))
            bottom.addWidget(button)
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
        whole = self._put_together(row, list(like) if how == library.SAME else [])
        if isinstance(chosen, Together):
            chosen = whole
        if how == library.SAME:
            like += [one for one, _ in self.shelf.versions(book) if one not in like]
        like = library.grouped(like)
        there = {id(one) for head, others in like for one in (head, *others)}
        files = [one for one in self.known if one.how == library.FILE and id(one) not in there]
        # A book without tags does not say its series, but the same one with tags does.
        near = self.shelf.volumes(book) or (self.shelf.volumes(like[0][0].record.as_book()) if like else [])
        volumes = [one for one in near if id(one) not in there and one not in files]
        if chosen and all(chosen is not one for one in (whole, *(head for head, _ in like), *files, *volumes)):
            files.insert(0, chosen)
        source.clear()
        source.addItem(NOTHING, None)
        if whole:
            source.addItem(_name(whole), whole)
            source.setItemData(1, wrap("The best of everything that is known about this recording:\n"
                                       + _places(whole.ones[0], whole.ones[1:])), Qt.ToolTipRole)
        names = iter(_names([*(one for one, _ in like), *files, *volumes]))
        for some in (like, [(one, ()) for one in files], [(one, ()) for one in volumes]):
            if some and source.count() > 1:
                source.insertSeparator(source.count())
            for one, others in some:
                source.addItem(next(names), one)
                source.setItemData(source.count() - 1, wrap(_places(one, others)), Qt.ToolTipRole)
        source.insertSeparator(source.count())
        source.addItem(OTHERS, OTHERS)
        useful = next((one for one, _ in like if one.gives(book)
                       or library.differences(self._whole(one).record, book)), None)
        if not chosen and whole and is_more(whole, self._whole(useful) if useful else None, book):
            chosen = whole
        chosen = chosen or useful
        source.setCurrentIndex(next((n for n in range(source.count()) if chosen and source.itemData(n) is chosen), 0))
        self._show(row)

    def _put_together(self, row, ones):
        """A Together of all that is known about the recording of a book, if that is more than one of them alone."""
        before = self.together.pop(row, None)
        if len(ones) < 2:
            return None
        whole = Together.made([self._whole(one) for one in ones], self.books[row], before and before[0].picks)
        if not whole.is_useful:
            return None
        self.together[row] = whole, ones
        return whole

    def _entries(self, row):
        """Those of known that what is chosen is from."""
        one = self.sources[row].currentData()
        if isinstance(one, Together):
            return [entry for entry in sorted(self.together[row][1], key=lambda entry: one.ones.index(self._whole(entry)))
                    if entry.cover][:MANY_COVERS]
        return [one] if isinstance(one, library.Known) else []

    def _ask_which(self, row, column):
        """A menu with the values of this kind that disagree, and where each is from."""
        kind, one, book = KINDS[column - FIRST], self.sources[row].currentData(), self.books[row]
        several, menu = one.disagreements(kind), QMenu(self)
        for name, choices in several.items():
            into = menu if len(several) == 1 else menu.addMenu(name.capitalize())
            pick = one.picks.get(name)
            own = self._own(book, name, choices[0])
            for choice in choices:
                action = into.addAction(f"{self._told(name, choice)}  ({_where(choice.one)})",
                                        lambda name=name, key=choice.key: self._pick(row, column, name, key))
                action.setCheckable(True)
                action.setChecked(choice.key == pick or pick != OWN and choice is self._now(one, name))
                if name == library.COVER:
                    picture = QPixmap()
                    picture.loadFromData(choice.one.record.cover)
                    action.setIcon(QIcon(picture))
            if own:
                into.addSeparator()
                action = into.addAction("Keep what the book has: " + _shown(own, 60).replace("&", "&&"),
                                        lambda name=name: self._pick(row, column, name, OWN))
                action.setCheckable(True)
                action.setChecked(pick == OWN)
        rect = self.table.visualItemRect(self.table.item(row, column))
        widgets.open_menu(menu, self.table.viewport().mapToGlobal(rect.bottomLeft()))

    @staticmethod
    def _own(book, name, choice):
        """What the book has there itself."""
        if name == library.COVER:
            return f"{book.cover_size // 1000} kB" if book.has_cover else ""
        if name == library.CHAPTERS:
            return f"{len(book.chapters)} chapters" if book.chapters else ""
        return ", part ".join(filter(None, map(book.get, choice.values)))

    @staticmethod
    def _now(one, name):
        """The Choice that counts, without what the user kept of the book."""
        choices = one.choices[name]
        return next((choice for choice in choices if choice.key == one.picks.get(name)), choices[0])

    @staticmethod
    def _told(name, choice):
        record = choice.one.record
        if name == library.CHAPTERS:
            first, last = (_shown(record.chapters[at][1], 30).replace("&", "&&") for at in (0, -1))
            return f"{len(record.chapters)} chapters, from “{first}” to “{last}”"
        if name == library.COVER:
            return f"{len(record.cover) // 1000} kB"
        return _shown(", part ".join(choice.values.values()), 60).replace("&", "&&")

    def _pick(self, row, column, name, key):
        self.sources[row].currentData().pick(name, key)
        ticks = self._ticks(row)
        ticks.pop(column, None)
        self._show(row)
        self._tick(row, ticks)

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
        if isinstance(one, Together):
            return one
        if id(one) not in self.whole:
            self.whole[id(one)] = self.of.complete(one) if self.of else one
        return self.whole[id(one)]

    def _record(self, row):
        """What is chosen for a book, or None."""
        one = self.sources[row].currentData()
        return self._whole(one).record if isinstance(one, library.Known) else None

    def _can_look(self, row):
        """Those entries of what is chosen there whose cover still has to be read."""
        return [one for one in self._entries(row) if id(one) not in self.looked and self._whole(one).record.cover is None
                and (one.record.place in self.covers or one.how == library.SEEN and one.cover)]

    def _show(self, row):
        book, record = self.books[row], self._record(row)
        self.before[row] = self.sources[row].currentData() if record else None
        changes, good = library.advised(record, book) if record else ({}, ())
        self.good[row] = good
        if looking := self._can_look(row):
            self._look_for_covers()
        self.table.blockSignals(True)
        chosen = self.sources[row].currentData()
        whole = chosen if isinstance(chosen, Together) else None
        for column, kind in enumerate(KINDS, FIRST):
            item = QTableWidgetItem()
            several = whole.disagreements(kind) if whole else {}
            item.setData(SEVERAL, bool(several))
            more = "\nSeveral values are known. Click the arrow to choose." if several else ""
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            if kind in changes:
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if kind in good else Qt.Unchecked)
                tip = "\n".join(f"{name.capitalize()}: {_shown(now) or 'nothing'} → {_shown(new)}"
                                + (f" (from {_where(record.sources[name])})" if whole else "")
                                for name, now, new in changes[kind][:12])
                if kind == library.CHAPTERS and kind not in good:
                    tip += f"\nThe lengths differ by {_apart(record, book)}, so the times are probably wrong."
                item.setToolTip(wrap(tip + more))
            elif record:
                own = whole and any(whole.picks.get(name) == OWN for name in several)
                item.setToolTip(wrap(("The book keeps what it has" if own else _why_not(record, book, kind, looking)) + more))
            self.table.setItem(row, column, item)
        self.table.blockSignals(False)
        self._count()

    def _look_for_covers(self):
        """In the background, those of the books that are chosen now."""
        if self.looking.busy:
            return
        wanted = {id(one): one for row in range(len(self.sources)) for one in self._can_look(row)}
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
                self._whole(one).cover = bool(self._whole(one).record.cover)
            for whole, entries in self.together.values():
                if any(id(entry) in wanted for entry in entries):
                    whole.refresh()
            for row in range(len(self.sources)):
                if any(id(entry) in wanted for entry in self._entries(row)):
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

    def tick(self, which):
        """which(row, kind) says whether it is ticked."""
        self.table.blockSignals(True)
        for row in range(len(self.books)):
            for column in self._ticks(row):
                on = which(row, KINDS[column - FIRST])
                self.table.item(row, column).setCheckState(Qt.Checked if on else Qt.Unchecked)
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
