"""The window that looks up many books by itself, and offers those where one result clearly fits."""

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QProgressBar, QPushButton, QSplitter,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from converter import journal
from converter.audio.engine import SEPARATOR
from converter.books.fields import as_shown
from converter.books import settings
from converter.online import combine, lookup
from converter.window.widgets import CutTips, OkCancel, Ticks, WholeRows, line_up, picture_info, wrap

TICK, BOOK, RESULT, MATCH, FILLS = range(5)
SITES = 4           # the first column of a site in the table with the changes
NEVER, EMPTY, ALWAYS = "never", "empty", "always"       # when something that was found is used
RULES = {NEVER: "Never", EMPTY: "If empty", ALWAYS: "Always"}
COVER, CHAPTERS = "cover", "chapters"       # these have rules too
LABELS = {COVER: "Cover", CHAPTERS: "Chapter names"}
AT_ONCE = 3         # so many books are looked up at the same time


class _Signals(QObject):
    done = Signal(int, object)
    finished = Signal()
    covered = Signal(int, object)
    all_covered = Signal()


@dataclass
class Answer:
    """What was found for one book."""
    result: lookup.Found
    clear: bool
    chapters: dict = field(default_factory=dict)        # name of a site: its lookup.Chapters


@dataclass
class Offer:
    """What would be used for one book, by the rules as they are now."""
    values: dict = field(default_factory=dict)      # name of a field: text
    sites: dict = field(default_factory=dict)       # name of a field: where it is from
    pictured: lookup.Found | None = None            # the result with the cover to use
    chapters: lookup.Chapters | None = None

    def __bool__(self):
        return bool(self.values or self.pictured or self.chapters)


def look(source, book, region, stopped):
    """An Answer for this book, or None if nothing was found."""
    result, clear = combine.clear_match(source, book, region, stopped)
    if not result:
        return None
    answer = Answer(result, clear)
    # Of every site, so that another one can be chosen without asking again.
    for site, one, found in ([(site, source.sources[site], theirs) for site, theirs in result.parts]
                             or [("", source, result)]):
        if one.has_chapters:
            try:
                answer.chapters[site] = lookup.chapters(one, found, book, stopped)
            except lookup.LookupFailed:
                pass
    return answer


def offered(answer, book, names, rules, taste):
    """The Offer that the rules make of an Answer. names are those of the fields."""
    offer = Offer()
    for name in names:
        (text, site), old, rule = taste.value(answer.result, name), book.get(name), rules.get(name, EMPTY)
        same = text == old or name == "GENRE" and text == "; ".join(old.split(SEPARATOR))
        if text and not same and (rule == ALWAYS or rule == EMPTY and not old.strip()):
            offer.values[name], offer.sites[name] = text, site
    rule, pictured = rules.get(COVER, EMPTY), taste.cover(answer.result)
    if pictured.cover and (rule == ALWAYS or rule == EMPTY and not book.has_cover):
        offer.pictured = pictured
        offer.sites[COVER] = next((site for site, theirs in pictured.parts if theirs.cover == pictured.cover), "")
    rule, there = rules.get(CHAPTERS, EMPTY), {site: c for site, c in answer.chapters.items() if c.names}
    site = taste.site_of(CHAPTERS, there) or next(iter(there), None)
    # Times that are only estimates need somebody to look at them.
    if site is not None and (rule == EMPTY and there[site].suggested
                             or rule == ALWAYS and not there[site].exact_starts):
        offer.chapters, offer.sites[CHAPTERS] = there[site], site
    return offer


def about_rules(rules, fields):
    """What gets lost by them, in a sentence."""
    labels = {**{field.name: field.label for field in fields}, **LABELS}
    overwrites = [label for name, label in labels.items() if rules.get(name, EMPTY) == ALWAYS]
    return f"Replaces what is there: {journal.listed(overwrites, 5)}." if overwrites else "Only empty fields are filled."


class _QuietBox(QComboBox):
    """The wheel scrolls the table that it is in and changes nothing."""

    def wheelEvent(self, event):
        event.ignore()


class RulesTable(QTableWidget):
    """For every field, when it is used and from which site. The first row is for all of them.

    It changes rules (name of a field: one of RULES) and taste itself. sites is {name: Source}, and empty if there is
    nothing to choose.
    """

    changed = Signal()

    def __init__(self, fields, rules, taste, sites):
        super().__init__(len(fields) + 3, 3 if sites else 2)
        self.names = [None, *(f.name for f in fields), COVER, CHAPTERS]
        self.rules, self.taste, self.sites = rules, taste, sites
        self.setHorizontalHeaderLabels(["Field", "Use it", "From"][:self.columnCount()])
        line_up(self)
        self.verticalHeader().hide()
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setFocusPolicy(Qt.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setColumnWidth(0, 105)
        self.setColumnWidth(1, 125)
        self.horizontalHeader().setStretchLastSection(True)
        self.when, self.where = [], []
        for row, label in enumerate(["All fields", *(f.label for f in fields), LABELS[COVER], LABELS[CHAPTERS]]):
            name, item = self.names[row], QTableWidgetItem(label)
            item.setFlags(Qt.ItemIsEnabled)
            if name is None:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.setItem(row, 0, item)
            when = _QuietBox()
            for rule, text in RULES.items():
                # Every book with chapters has names for them, so empty means something else there.
                when.addItem("If only numbers" if (name, rule) == (CHAPTERS, EMPTY) else text, rule)
            when.setPlaceholderText("Different")
            when.setAccessibleName(f"When to use {label}")
            when.activated.connect(lambda _, row=row: self._set_rule(row))
            self.when.append(when)
            self.setCellWidget(row, 1, when)
            if sites:
                where = _QuietBox()
                where.addItem("As for all" if name else "What fits best", "")
                there = [site for site, source in sites.items() if not name or source.can_give(name)]
                for site in there:
                    where.addItem(site, site)
                if not there:
                    where.setItemText(0, "No site has it")
                    where.setEnabled(False)
                where.setAccessibleName(f"Where to take {label} from")
                where.activated.connect(lambda _, row=row: self._set_site(row))
                self.where.append(where)
                self.setCellWidget(row, 2, where)
        self.show_rules()

    def show_rules(self):
        used = [self.rules.get(name, EMPTY) for name in self.names[1:]]
        for name, when in zip(self.names, self.when):
            rule = self.rules.get(name, EMPTY) if name else used[0] if len(set(used)) == 1 else None
            when.setCurrentIndex(when.findData(rule) if rule else -1)
        for name, where in zip(self.names, self.where):
            own = self.taste.fields.get(name, "")
            if own in self.sites and where.findData(own) < 0:       # it was chosen anyway, so that must be seen
                where.addItem(own, own)
                where.setEnabled(True)
            where.setCurrentIndex(max(0, where.findData(self.taste.fields.get(name, "") if name else self.taste.site)))

    def _set_rule(self, row):
        rule = self.when[row].currentData()
        for name in self.names[1:] if row == 0 else [self.names[row]]:
            self.rules[name] = rule
        self.show_rules()
        self.changed.emit()

    def _set_site(self, row):
        site, name = self.where[row].currentData(), self.names[row]
        if name is None:
            self.taste.site = site          # a field with a site of its own keeps that
        elif site:
            self.taste.fields[name] = site
        else:
            self.taste.fields.pop(name, None)
        self.show_rules()
        self.changed.emit()


class BatchDialog(QDialog):
    """taken() has the place of a book and what to use, as (values, cover, chapters) of the ticked ones.

    What is used depends on rules and taste, which the user can change at any time, also after the search. Without
    rules only empty fields are filled, so nothing gets lost without the user asking for it.
    """

    def __init__(self, books, fields, source, region="", parent=None, rules=None, taste=None):
        super().__init__(parent)
        self.setWindowTitle("Look up all books")
        self.books, self.fields, self.source, self.region = books, {f.name: f for f in fields}, source, region
        self.rules, self.taste = {} if rules is None else rules, taste or combine.Taste()
        # By row: what was found, what would be used of it, and the ticks that the user set.
        self.answers, self.offers, self.by_hand = {}, {}, {}
        self.covers, self.failed = {}, {}       # (row, address): picture, and name of a site: why it did not answer
        self.stopped, self.count, self.running, self.covering = threading.Event(), 0, True, False
        self.signals = _Signals()
        self.signals.done.connect(self._show)
        self.signals.finished.connect(self._finished)
        self.signals.covered.connect(self._covered)
        self.signals.all_covered.connect(self._all_covered)
        self.status = QLabel(f"Searching {source.name}…", wordWrap=True)
        self.bar = QProgressBar(maximum=len(books), textVisible=False)
        self.bar.setAccessibleName("Progress")
        self.table = QTableWidget(len(books), 5)
        self.table.setHorizontalHeaderLabels(["", "Book", "Found", "Match", "Fills in"])
        line_up(self.table)
        for column, width in ((TICK, 34), (BOOK, 200), (RESULT, 220), (MATCH, 60)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(FILLS, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setItemDelegate(WholeRows(self.table))
        self.table.setItemDelegateForColumn(TICK, Ticks(self.table))
        CutTips(self.table)
        for row, book in enumerate(books):
            self._fill(row, book.title or book.path.name, "", "", "")
        # What would change in the selected book, and what every site says about it.
        self.sites = list(getattr(source, "sources", None) or [source.name])
        self.changes = QTableWidget(0, SITES + len(self.sites))
        self.changes.setHorizontalHeaderLabels(["Field", "Current", "New", "From", *self.sites])
        line_up(self.changes)
        self.changes.verticalHeader().hide()
        self.changes.setWordWrap(False)
        self.changes.setSelectionMode(QAbstractItemView.NoSelection)
        self.changes.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.changes.setColumnWidth(0, 105)
        self.changes.setColumnWidth(3, 95)
        for column in (1, 2, *range(SITES, self.changes.columnCount())):
            self.changes.setColumnWidth(column, 150)
        self.changes.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.changes.setColumnHidden(3, not hasattr(source, "possible"))
        CutTips(self.changes)
        self.rules_table = RulesTable(fields, self.rules, self.taste, getattr(source, "sources", {}))
        self.rules_table.changed.connect(self._again)
        self.usual = QPushButton("Only fill what is empty")
        self.usual.setAutoDefault(False)
        self.usual.setToolTip(wrap("Sets all fields back to “If empty” and to what fits best"))
        self.usual.clicked.connect(self._use_usual)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setAutoDefault(False)
        self.stop_button.clicked.connect(self.stop)
        self.box = OkCancel(self)
        left = QWidget()
        inside = QVBoxLayout(left)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.addWidget(self.rules_table, 1)
        inside.addWidget(self.usual, 0, Qt.AlignLeft)
        self.right = QSplitter(Qt.Vertical, childrenCollapsible=False)
        self.right.addWidget(self.table)
        self.right.addWidget(self.changes)
        self.right.setSizes([270, 340])
        self.sides = QSplitter(Qt.Horizontal, childrenCollapsible=False)
        self.sides.addWidget(left)
        self.sides.addWidget(self.right)
        self.sides.setStretchFactor(1, 1)
        self.sides.setSizes([390 if self.rules_table.sites else 260, 960])
        self.note = QLabel()
        bottom = QHBoxLayout()
        bottom.addWidget(self.note, 1)
        bottom.addWidget(self.stop_button)
        bottom.addWidget(self.box)
        layout = QVBoxLayout(self)
        layout.addWidget(self.status)
        layout.addWidget(self.bar)
        layout.addWidget(self.sides, 1)
        layout.addLayout(bottom)
        self.resize(1360, 740)
        settings.keep_size(self, "all_matches_3", right=self.right, sides=self.sides)
        self.table.itemChanged.connect(self._ticked)
        self.table.itemSelectionChanged.connect(self._preview)
        self.table.selectRow(0)
        self._again()
        journal.say(f"Looking online for {journal.books(len(books))} on {source.name}")
        self.worker = threading.Thread(target=self._work, daemon=True)
        self.worker.start()

    def _fill(self, row, *texts):
        tick = QTableWidgetItem()
        tick.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        self.table.setItem(row, TICK, tick)
        for column, text in enumerate(texts, BOOK):
            item = QTableWidgetItem(" ".join(text.split()))
            item.setToolTip(wrap(text))
            self.table.setItem(row, column, item)

    # ---- in the thread

    def _work(self):
        def one(number):
            if self.stopped.is_set():
                return
            try:
                answer = self._look(self.books[number])
            except lookup.Stopped:
                return
            except Exception as error:
                answer = str(error) if isinstance(error, lookup.LookupFailed) else f"{type(error).__name__}: {error}"
            if not self.stopped.is_set():
                self._tell(self.signals.done, number, answer)

        one(0)          # alone, because it gets lists that all of them need
        with ThreadPoolExecutor(AT_ONCE) as pool:
            list(pool.map(one, range(1, len(self.books))))
        self._tell(self.signals.finished)

    @staticmethod
    def _tell(signal, *what):
        try:
            signal.emit(*what)
        except RuntimeError:
            pass        # the window is gone

    def _look(self, book):
        """An Answer, or None."""
        answer = look(self.source, book, self.region, self.stopped)
        self.failed.update(getattr(self.source, "problems", None) or {})
        return answer

    # ---- the rules

    def _offer(self, row):
        """What the rules make of the answer for this book."""
        return offered(self.answers[row], self.books[row], self.fields, self.rules, self.taste)

    def _use_usual(self):
        self.rules.clear()
        self.taste.site = ""
        self.taste.fields.clear()
        self.rules_table.show_rules()
        self._again()

    def _again(self):
        """The rules have changed."""
        for row in self.answers:
            self._show_offer(row)
        self.note.setText(about_rules(self.rules, self.fields.values()))
        self._ticked()
        self._preview()

    # ---- in the window

    def _show(self, row, answer):
        self.count += 1
        if not self.covering:
            self.status.setText(f"Searching {self.source.name}… {self.count} of {len(self.books)}")
            self.bar.setValue(self.count)
        name = self.books[row].title or self.books[row].path.name
        if answer is None or isinstance(answer, str):
            journal.say(f"  {name}: {answer or 'nothing was found'}", not answer)
            self.table.blockSignals(True)
            self._fill(row, name, answer or "Nothing was found", "", "")
            self.table.blockSignals(False)
        else:
            self.answers[row] = answer
            self._show_offer(row)
        self._ticked()
        if row == self.table.currentRow():
            self._preview()

    def _show_offer(self, row):
        answer, book = self.answers[row], self.books[row]
        offer, result = self._offer(row), answer.result
        self.offers[row] = offer
        fills = [self.fields[name].label for name in offer.values]
        fills += [LABELS[COVER]] * bool(offer.pictured) + [LABELS[CHAPTERS]] * bool(offer.chapters)
        about = ", ".join(filter(None, [result.values.get("title"), result.values.get("author"),
                                        result.values.get("narrator")]))
        self.table.blockSignals(True)
        self._fill(row, book.title or book.path.name, about, f"{lookup.score(result, book):.0%}",
                   ", ".join(fills) or "Nothing new")
        if offer:
            tick = self.table.item(row, TICK)
            tick.setFlags(tick.flags() | Qt.ItemIsUserCheckable)
            tick.setCheckState(Qt.Checked if self.by_hand.get(row, answer.clear) else Qt.Unchecked)
        self.table.blockSignals(False)

    def _preview(self):
        """What would change in the selected book, beside what every site has for it."""
        row = self.table.currentRow()
        offer, answer, lines = self.offers.get(row), self.answers.get(row), []
        if answer:
            book, result = self.books[row], answer.result
            theirs = dict(result.parts) or {self.source.name: result}
            chapters = {site or self.source.name: found for site, found in answer.chapters.items()}

            def add(name, label, old, new, said):
                """said has what every site has. Without anything new or found there is no line."""
                if new or any(said.values()):
                    there = [said.get(site, "") for site in self.sites]
                    lines.append((name, [label, old, new, offer.sites.get(name, ""), *there]))
            add("", "Match", "", "", {site: self._about(found, book) for site, found in theirs.items()})
            for name, field_ in self.fields.items():
                add(name, field_.label, book.get(name), offer.values.get(name, ""),
                    {site: found.values.get(name, "") for site, found in theirs.items()})
            add(COVER, LABELS[COVER], "Has one" if book.has_cover else "", "New cover" if offer.pictured else "",
                {site: "Has one" if found.cover else "" for site, found in theirs.items()})
            add(CHAPTERS, LABELS[CHAPTERS], ", ".join(book.chapter_names),
                ", ".join(offer.chapters.names) if offer.chapters else "",
                {site: ", ".join(found.names) for site, found in chapters.items()})
        self.changes.setRowCount(len(lines))
        for number, (name, line) in enumerate(lines):
            for column, text in enumerate(line):
                text = as_shown(name, text) if column in (1, 2) or column >= SITES else text
                item = QTableWidgetItem(" ".join(text.split()))
                item.setToolTip(wrap(text))
                item.setFlags(Qt.ItemIsEnabled)
                # What is used is bold, also in the column of its site.
                if text and (column == 2 or column >= SITES and line[2] and self.sites[column - SITES]
                             == (line[3] or self.source.name)):
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                elif not name:
                    item.setForeground(self.palette().color(QPalette.PlaceholderText))
                self.changes.setItem(number, column, item)

    @staticmethod
    def _about(found, book):
        """How well the result of one site fits, its length and which edition it is."""
        hours = f"{found.minutes // 60} h {found.minutes % 60:02} min" if found.minutes else ""
        return ", ".join(filter(None, [f"{lookup.score(found, book):.0%}", hours, found.edition]))

    def _finished(self):
        self.running = False
        self.stop_button.setEnabled(False)
        clear = sum(answer.clear for answer in self.answers.values())
        said = (f"{'Stopped. ' if self.stopped.is_set() else ''}{clear} of {journal.books(len(self.books))} "
                f"{'has' if len(self.books) == 1 else 'have'} a clear match")
        journal.say(f"{said} on {self.source.name}")
        text = f"{said}. Tick others only if the title and the narrator are right."
        if self.failed:
            text += "\nNot every site answered each time. " + " ".join(dict.fromkeys(self.failed.values()))
        if not self.covering:
            self.status.setText(text)
            self.bar.hide()

    def _ticked(self, item=None):
        if item is not None and item.column() == TICK:
            self.by_hand[item.row()] = item.checkState() == Qt.Checked
        self.box.button(OkCancel.Ok).setEnabled(bool(self._rows()) and not self.covering)

    def _rows(self):
        return [row for row in sorted(self.offers)
                if self.offers[row] and self.table.item(row, TICK).checkState() == Qt.Checked]

    def taken(self):
        taken = {}
        for row in self._rows():
            offer = self.offers[row]
            cover = self.covers.get((row, offer.pictured.cover)) if offer.pictured else None
            if offer.values or cover or offer.chapters:
                taken[row] = offer.values, cover, offer.chapters
        return taken

    # ---- the end

    def accept(self):
        """The covers are only loaded now, because until now another site could still be chosen for them."""
        wanted = [(row, self.offers[row].pictured) for row in self._rows()]
        wanted = [(row, found) for row, found in wanted if found and (row, found.cover) not in self.covers]
        if not wanted:
            super().accept()
            return
        self.stopped.set()          # what was not found by now is not waited for
        self.covering, self.gone = True, threading.Event()
        self.to_cover = len(wanted)
        for thing in (self.sides, self.stop_button, self.box.button(OkCancel.Ok)):
            thing.setEnabled(False)
        self.status.setText(f"Getting covers… 0 of {len(wanted)}")
        self.bar.setRange(0, len(wanted))
        self.bar.setValue(0)
        self.bar.show()

        def load():
            def one(pair):
                row, found = pair
                data = None
                if not self.gone.is_set():
                    try:
                        data = lookup.download_cover(self.source, found, self.gone)
                    except Exception as error:
                        journal.say(f"The cover for {self.books[row].title} could not be loaded: {error}")
                    self._tell(self.signals.covered, row, (found.cover, data if picture_info(data) else None))
            with ThreadPoolExecutor(AT_ONCE) as pool:
                list(pool.map(one, wanted))
            if not self.gone.is_set():
                self._tell(self.signals.all_covered)
        threading.Thread(target=load, daemon=True).start()

    def _covered(self, row, found):
        address, data = found
        self.covers[row, address] = data
        self.bar.setValue(self.bar.value() + 1)
        self.status.setText(f"Getting covers… {len(self.covers)} of {self.to_cover}")

    def _all_covered(self):
        missing = [self.books[row].title for (row, _), data in self.covers.items() if not data]
        if missing:
            journal.say(f"No cover could be loaded for {journal.listed(missing)}")
        super().accept()

    def stop(self):
        self.stopped.set()
        self.stop_button.setEnabled(False)

    def done(self, result):
        self.stopped.set()
        if self.covering:
            self.gone.set()
        super().done(result)
