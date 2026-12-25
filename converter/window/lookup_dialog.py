"""The window that finds a book online and shows what could be used of it."""

import sys
import threading
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QKeySequence, QPalette, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame,
    QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPlainTextEdit,
    QPushButton, QSizePolicy, QSplitter, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QTabWidget, QToolButton,
    QVBoxLayout, QWidget, QWidgetAction,
)

from converter import journal
from converter.audio import chapter_fit
from converter.audio.engine import SEPARATOR
from converter.books import settings
from converter.books.fields import Field
from converter.books.sizes import size_text
from converter.online import combine, lookup
from converter.window import check_window, widgets
from converter.window.batch_dialog import BatchDialog
from converter.window.cover_options import CoverOptions
from converter.window.source_dialog import open_sources
from converter.window.table import clock, natural
from converter.window.theme import follow
from converter.window.widgets import (
    CutTips, MessageBox, NumberBox, Picture, Ticks, WholeRows, line_up, picture_info, warning_icon, wrap)

RESULT_COLUMNS = ["Title", "Author", "Narrator", "Series", "Length", "Language", "Match", "From"]
MATCH, SITES = 6, 7      # the last columns of the results
THUMBNAIL, LARGE_THUMBNAIL = 56, 110
PATIENCE = 90       # seconds, then a source has no answer
TICK, NAME, OLD, NEW, FROM = range(5)     # columns of the comparison
START, OLD_NAME, NEW_NAME = range(1, 4)     # and of the chapters, after TICK
SITE = Qt.UserRole + 1      # in the column From: the site whose value is shown
REMOVES = "(removes this tag)"
# Offered as well, if the tag editor has no field for them.
MORE_FIELDS = [Field("Subtitle", "SUBTITLE"), Field("ASIN", "ASIN"), Field("ISBN", "ISBN"),
               Field("Copyright", "COPYRIGHT")]


@dataclass
class Choice:
    """What to use for one book."""
    values: dict = field(default_factory=dict)      # tag or field: text
    cover: bytes | None = None                      # None: it stays as it is
    chapters: list | None = None                    # all names, or None
    starts: list | None = None                      # their times, if those are new too
    exact_starts: list | None = None                # those of the site, if starts are only estimates

    def use_chapters(self, book):
        if self.starts:
            book.set_chapters(list(zip(self.starts, self.chapters)))
            book.unsure = chapter_fit.unchecked(book.chapters)
        elif self.chapters:
            book.set_chapter_names(self.chapters)


@dataclass
class Online:
    """What the lookup can ask, and what was chosen last. The window changes source and region."""
    sources: dict = field(default_factory=dict)     # name: Source
    source: str = ""
    region: str = "us"
    read_cover: Callable = lambda book: None        # gives the picture of a book
    browser: str = ""       # for the window for checks on Linux, a name or a path
    folder: Path | None = None                      # where the files of the sources are
    load: Callable = dict                           # reads them again
    left_out: set = field(default_factory=set)      # the sites that are not asked together with others
    rules: dict = field(default_factory=dict)       # when Look up all books uses a field, see batch_dialog
    taste: combine.Taste = field(default_factory=combine.Taste)     # which of those the user wants what from


def can_look_up(online, parent):
    """Whether there is a site to ask. Tells the user if not."""
    online.sources = online.sources or online.load()
    if not any(source.finds_books for source in online.sources.values()):
        box = MessageBox(MessageBox.Information, "Online lookup",
                          "There are no sites to look books up at yet.", MessageBox.Close, parent)
        box.setInformativeText("Put the files of the lookup sources that you want in the folder "
                               "“sources”, and open the lookup again.")
        opened = box.addButton("Open sources folder", MessageBox.ActionRole)
        opened.setEnabled(online.folder is not None)
        box.exec()
        if box.clickedButton() is opened:
            open_sources(online.folder, parent)
    return any(source.finds_books for source in online.sources.values())


def places(online):
    """What can be asked, by its name. Several sites together come first."""
    sources = {name: source for name, source in online.sources.items() if source.finds_books}
    together = combine.Several(sources.values(), online.left_out)
    return {together.name: together, **sources} if len(together.possible) >= combine.FEWEST else sources


def all_fields(fields):
    """Those of the tag editor, and what the lookup can fill in as well."""
    names = {field.name for field in fields}
    return [*fields, *(field for field in MORE_FIELDS if field.name not in names)]


@dataclass
class View:
    """What was found and chosen for a book in one place, for when the user comes back to it."""
    text: str
    status: str
    results: list
    clear: bool
    row: int                        # in results
    failed: bool
    values: dict                    # tag or field: (text, whether it is ticked, the site it is from)
    cover: bool
    names: lookup.Chapters | None   # with what the user typed
    chapters: set                   # the numbers of those that are ticked
    own: bool                       # whether the user typed the text of the search


class _Answers(QObject):
    ready = Signal(int, object, object)     # number of the job, result, exception


def _hours(minutes):
    return f"{minutes // 60}:{minutes % 60:02}"


def _table(columns):
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(columns)
    line_up(table)
    table.verticalHeader().hide()
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setWordWrap(False)
    CutTips(table)
    return table


def _cell(text, tooltip=""):
    item = QTableWidgetItem(" ".join(text.split()))
    item.setToolTip(wrap(tooltip))
    return item


class _AllBox(QCheckBox):
    """The checkbox in the header of the first column. It lies on the header, so it never sorts."""

    def __init__(self, table):
        super().__init__(table.horizontalHeader())
        self.header = table.horizontalHeader()
        self.setFocusPolicy(Qt.StrongFocus)
        self.header.sectionResized.connect(self.place)
        self.header.geometriesChanged.connect(self.place)
        follow(self, self._color)
        self.show_state(0, 0)

    def _color(self):
        usual, palette = QApplication.palette(), QPalette()
        text, back = usual.color(QPalette.Text), usual.color(QPalette.Base)
        if text.lightness() > back.lightness():         # as in Ticks
            palette.setColor(QPalette.Base, back.lighter(170))
            palette.setColor(QPalette.Window, QColor("#c0c0c0"))
        self.setPalette(palette)

    def place(self):
        size = self.sizeHint()
        self.move(self.header.sectionViewportPosition(TICK)
                  + (self.header.sectionSize(TICK) - size.width()) // 2,
                  (self.header.height() - size.height()) // 2)
        self.resize(size)

    def show_state(self, ticked, possible):
        """How many rows are ticked, and how many can be."""
        self.setEnabled(possible > 0)
        self.setTristate(0 < ticked < possible)
        self.setCheckState(Qt.Unchecked if not ticked else
                           Qt.Checked if ticked >= possible else Qt.PartiallyChecked)
        self.all_ticked = 0 < possible <= ticked
        self.setAccessibleName("Deselect all" if self.all_ticked else "Select all")


class _Editor(QStyledItemDelegate):
    """Edits a whole text, of which the cell only shows one line. It calls edited(row, text)."""

    def __init__(self, table, edited, kind=lambda row: "text"):
        super().__init__(table)
        self.edited, self.kind = edited, kind

    def createEditor(self, parent, option, index):
        text, kind = index.data(Qt.UserRole), self.kind(index.row())
        if kind == "long" or "\n" in text:
            return QPlainTextEdit(text, parent)
        return NumberBox(text, parent) if kind == "number" else QLineEdit(text, parent)

    def updateEditorGeometry(self, editor, option, index):
        place = option.rect
        if isinstance(editor, QPlainTextEdit) and not isinstance(editor, _Text):
            inside = editor.parent().rect()
            place.setHeight(min(max(150, place.height()), inside.height()))
            place.moveBottom(min(place.bottom(), inside.bottom()))
        editor.setGeometry(place)

    def setEditorData(self, editor, index):
        pass        # createEditor did that, and a second time would undo what was typed

    def setModelData(self, editor, model, index):
        text = (editor.toPlainText() if isinstance(editor, QPlainTextEdit) else
                editor.lineEdit().text() if isinstance(editor, NumberBox) else editor.text())
        if text.strip() != index.data(Qt.UserRole):
            self.edited(index.row(), text.strip())


class _Text(QPlainTextEdit):
    """A long text in a cell, which can be scrolled there. It is only edited if edited is given."""

    def __init__(self, text, edited=None):
        super().__init__(text, readOnly=edited is None, tabChangesFocus=True)
        self.setAcceptDrops(False)      # a saved page is for the whole window
        self.setToolTip(wrap(text))
        if edited:
            self.setPlaceholderText(REMOVES)
            self.textChanged.connect(lambda: edited(self.toPlainText().strip()))
        else:
            self.setFrameShape(QFrame.NoFrame)
            self.viewport().setCursor(Qt.ArrowCursor)

    def set_color(self, color):
        palette = QPalette()
        palette.setColor(QPalette.Text, color)
        self.setPalette(palette)


class LookupDialog(QDialog):
    """Goes through the books one by one. The result is in self.chosen, and nothing else changes.

    chosen has a Choice for the number of every book for which something was used. With
    covers_only, there is nothing else to choose.

    With around, a book and the others in the list as (all of them, the number of that book), it starts with that one
    and the user can go on to the others. The numbers in chosen are then those of that list.
    """

    taken = Signal(int, object)     # the number of a book and its Choice

    def __init__(self, books, fields, online=None, parent=None, covers_only=False, around=None):
        super().__init__(parent)
        self.online = online or Online()
        self.fields = all_fields(fields)
        self.in_list = around is not None and len(around[0]) > 1
        first = around[1] if self.in_list else 0
        self.books, self.names, self.ways = around[0] if self.in_list else books, lookup.Chapters(), []
        self.at, self.chosen, self.searching, self.searched = -1, {}, False, ""
        self.nothing = set()    # (place, text) of the searches that found nothing
        # The results are always in the order of their match. order says which one is in each row.
        self.results, self.order, self.icons = [], [], {}
        self.sorting = -1, Qt.AscendingOrder        # the column, and which way
        self.jobs, self.number = {}, 0      # number: (what to do with the answer, its Event)
        self.waiting, self.covers_only = False, covers_only
        self.views, self.here, self.restoring, self.last = {}, None, None, None
        self.reader, self.again, self.clear, self.way = None, None, False, None
        self.answers = _Answers()
        self.answers.ready.connect(self._answered)

        self.heading, self.status = QLabel(), QLabel(wordWrap=True)
        self.heading.setTextFormat(Qt.PlainText)
        self.status.setTextFormat(Qt.PlainText)
        self.warning, self.failed, self.summary = QLabel(), False, ""
        self.warning.setAccessibleName("Failed")
        self.text = QLineEdit()
        self.text.setPlaceholderText("Words, an ASIN or an ISBN")
        self.text.returnPressed.connect(self._enter)
        self.tip = QLabel("This book has no ASIN or ISBN. If you know one, search for it first. Most books are then found "
                          "with more certainty, also on the other sites.", wordWrap=True)
        self.place, self.region = QComboBox(), QComboBox()
        self.sources = places(self.online)      # new ones are for the next window
        for name, source in self.sources.items():
            self.place.addItem(name)
            self.place.setItemData(self.place.count() - 1, wrap(source.about), Qt.ToolTipRole)
        self.place.setCurrentIndex(max(0, self.place.findText(self.online.source)))
        self.place.currentIndexChanged.connect(self._other_source)
        self.region.activated.connect(lambda _: self._other_region())
        self.which = QPushButton()
        self.which.setAutoDefault(False)
        self.which.setMenu(QMenu(self.which))
        self.which.menu().aboutToHide.connect(self._other_sites)
        self.go = QPushButton("Search")
        self.go.clicked.connect(self.search)
        line = QHBoxLayout()
        line.addWidget(self.text, 1)
        line.addWidget(self.place)
        line.addWidget(self.which)
        line.addWidget(self.region)
        line.addWidget(self.go)
        self.more = QToolButton(text="More", popupMode=QToolButton.InstantPopup)
        self.menu = QMenu(self)
        self.menu.aboutToShow.connect(self._fill_menu)
        self.more.setMenu(self.menu)
        line.addWidget(self.more)
        self.person = QWidget()         # only shown if a site wants to see a person
        help_line = QHBoxLayout(self.person)
        help_line.setContentsMargins(0, 0, 0, 0)
        for text, tip, action in (
                ("Open the page here…", "Pass the check in a small window. The app then reads the "
                 "page from it.", self._open_check),
                ("Open in browser", "",
                 lambda: webbrowser.open(self.person_address)),
                ("Open saved page…", "A page that you saved with your browser. You can also drop "
                 "it on this window.", self._choose_page),
                ("Try again", "", lambda: self.again())):
            button = QPushButton(text, toolTip=wrap(tip))
            button.setAutoDefault(False)
            button.clicked.connect(lambda _, a=action: a())
            help_line.addWidget(button)
            if action == self._choose_page:
                self.saved_button = button
        help_line.addStretch()
        self.person.hide()
        self.setAcceptDrops(True)

        self.found = _table(RESULT_COLUMNS)
        self.found.setItemDelegate(WholeRows(self.found))
        side = LARGE_THUMBNAIL if covers_only else THUMBNAIL
        self.found.setIconSize(QSize(side, side))
        self.found.setContextMenuPolicy(Qt.CustomContextMenu)
        self.found.customContextMenuRequested.connect(self._show_result_menu)
        self.found.verticalHeader().setDefaultSectionSize(side + 4)
        for column, width in enumerate((270, 140, 140, 150, 110, 70, 80)):
            self.found.setColumnWidth(column, width)
        header = self.found.horizontalHeader()
        header.setStretchLastSection(True)
        header.setSectionsClickable(True)
        header.setHighlightSections(False)
        header.setSortIndicatorClearable(True)      # the third click goes back to the best match first
        header.setSortIndicator(-1, Qt.AscendingOrder)
        header.setSortIndicatorShown(True)
        header.sortIndicatorChanged.connect(self._sort)
        self.found.itemSelectionChanged.connect(self._compare)

        self.values = _table(["", "Field", "Current", "Found", "From"])
        self.values.setSelectionMode(QAbstractItemView.NoSelection)
        self.values.setEditTriggers(QAbstractItemView.DoubleClicked
                                    | QAbstractItemView.EditKeyPressed)
        self.values.setItemDelegateForColumn(
            NEW, _Editor(self.values, self._edit_value, self._kind))
        self.values.setItemDelegateForColumn(TICK, Ticks(self.values))
        self.all = _AllBox(self.values)
        self.all.clicked.connect(self._tick_all)
        self.values.horizontalHeaderItem(NEW).setToolTip(wrap("Double-click a value to change it"))
        self.values.setWordWrap(True)
        self.values.horizontalHeader().setMinimumSectionSize(28)
        self.values.setColumnWidth(TICK, 28)
        self.values.setColumnWidth(NAME, 110)
        for column in (OLD, NEW):
            self.values.horizontalHeader().setSectionResizeMode(column, QHeaderView.Stretch)
        self.values.setColumnWidth(FROM, 130)
        self.values.itemChanged.connect(self._ticks_changed)
        # Which site everything is from, if there are several.
        self.prefer, self.forget = QComboBox(), QPushButton()
        self.prefer.activated.connect(lambda _: self._prefer(self.prefer.currentData()))
        self.forget.setAutoDefault(False)
        self.forget.setToolTip(wrap("The next books then get these from the site on the left again"))
        self.forget.clicked.connect(lambda: self._prefer(self.online.taste.site))
        tags = QWidget()
        inside = QVBoxLayout(tags)
        inside.setContentsMargins(0, 0, 0, 0)
        self.preferring = QWidget()
        above = QHBoxLayout(self.preferring)
        above.setContentsMargins(6, 4, 6, 0)
        above.addWidget(QLabel("Take everything from:"))
        above.addWidget(self.prefer)
        above.addWidget(self.forget)
        above.addStretch()
        inside.addWidget(self.preferring)
        inside.addWidget(self.values, 1)
        self.names_table = _table(["", "Start", "Current", "Found"])
        self.names_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.names_table.setEditTriggers(self.values.editTriggers())
        self.names_table.setItemDelegateForColumn(TICK, Ticks(self.names_table))
        self.names_table.setItemDelegateForColumn(NEW_NAME, _Editor(self.names_table, self._edit_name))
        self.names_table.horizontalHeaderItem(NEW_NAME).setToolTip(wrap("Double-click a name to change it"))
        self.names_table.horizontalHeader().setMinimumSectionSize(28)
        self.names_table.setColumnWidth(TICK, 28)
        self.names_table.setColumnWidth(START, 80)
        for column in (OLD_NAME, NEW_NAME):
            self.names_table.horizontalHeader().setSectionResizeMode(column, QHeaderView.Stretch)
        self.names_table.itemChanged.connect(lambda item: item.column() == TICK and self._names_ticked())
        self.all_names = _AllBox(self.names_table)
        self.all_names.clicked.connect(lambda: self._tick_names(not self.all_names.all_ticked))
        self.names_note = QLabel(wordWrap=True)
        self.names_from = QComboBox()
        self.names_from.activated.connect(lambda _: self._other_names())
        self.naming = QWidget()
        above = QHBoxLayout(self.naming)
        above.setContentsMargins(6, 4, 6, 0)
        above.addWidget(QLabel("From:"))
        above.addWidget(self.names_from)
        above.addStretch()
        page = QWidget()
        inside = QVBoxLayout(page)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.addWidget(self.naming)
        inside.addWidget(self.names_table, 1)
        inside.addWidget(self.names_note)
        self.tabs = QTabWidget()
        self.tabs.addTab(tags, "Tags")
        self.tabs.addTab(page, "Chapter names")
        self.now, self.new = Picture(), Picture()
        self.cover = QCheckBox("Replace the cover")
        self.cover.toggled.connect(self._ticks_changed)
        self.options = CoverOptions(show_before=False)
        self.options.touched.connect(lambda: self.cover.setChecked(True))
        self.options.changed.connect(lambda: self.new.show_picture(self.options.data))
        self.chapters = QCheckBox("Replace the chapter names")
        self.chapters.clicked.connect(lambda on: self._tick_names(on))
        self.cover_from = QComboBox()
        self.cover_from.activated.connect(lambda _: self._other_cover())
        panel = QWidget()
        covers = QGridLayout(panel)
        covers.setContentsMargins(4, 0, 0, 0)
        self.now_info, self.new_info = QLabel(), QLabel()
        for column, (caption, picture, info) in enumerate((
                ("Current", self.now, self.now_info), ("Found", self.new, self.new_info))):
            picture.setMinimumSize(130, 110)
            info.setAlignment(Qt.AlignCenter)
            covers.addWidget(QLabel(caption, alignment=Qt.AlignCenter), 0, column)
            covers.addWidget(picture, 1, column)
            covers.addWidget(info, 2, column)
            covers.setColumnStretch(column, 1)
        covers.setRowStretch(1, 1)
        covers.addWidget(self.cover_from, 3, 1)
        covers.addWidget(self.cover, 4, 0, 1, 2)
        covers.addWidget(self.options, 5, 0, 1, 2)
        covers.addWidget(self.chapters, 6, 0, 1, 2)
        self.sides = QSplitter(Qt.Horizontal, childrenCollapsible=False)
        self.sides.addWidget(self.tabs)
        self.sides.addWidget(panel)
        self.sides.setStretchFactor(0, 1)
        self.sides.setSizes([660, 400])
        self.dividers = QSplitter(Qt.Vertical, childrenCollapsible=False)
        self.dividers.addWidget(self.found)
        self.dividers.addWidget(self.sides)
        self.dividers.setStretchFactor(0, 1)
        self.dividers.setStretchFactor(1, 1)
        self.dividers.setSizes([330, 400])
        self.found.setMinimumHeight(90)
        self.tabs.setMinimumSize(300, 110)
        if covers_only:
            for widget in (self.tabs, self.chapters, self.cover):
                widget.hide()
            self.found.setColumnHidden(5, True)     # the language

        several = len(books) > 1 and not self.in_list
        self.use = QPushButton("Use and go to next" if several else
                               "Use this cover" if covers_only else "Use ticked values")
        self.back = QPushButton("Back")
        self.back.clicked.connect(lambda: self.go_to(self.at - 1))
        self.use.clicked.connect(lambda: self.take_over(not self.in_list))
        self.skip, self.finish = QPushButton("Skip"), QPushButton("Finish")
        self.skip.clicked.connect(self.skip_book)
        self.finish.clicked.connect(self.accept)
        self.next, self.use_next = QPushButton("Next"), QPushButton("Use and go to next")
        self.next.clicked.connect(lambda: self.go_to(self.at + 1))
        self.use_next.clicked.connect(lambda: self.take_over(True))
        there = ((self.back, several or self.in_list), (self.finish, several or self.in_list), (self.skip, several),
                 (self.next, self.in_list), (self.use_next, self.in_list))
        for button, needed in there:
            if not needed:
                button.hide()
        for button, key in (self.back, "Alt+Left"), (self.next, "Alt+Right"):
            if self.in_list:
                button.setToolTip(wrap(key))
                QShortcut(QKeySequence(key), self, activated=button.click)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        if several or self.in_list:
            cancel.setToolTip(wrap("Changes nothing for this book. The covers of the books before it "
                                   "are saved." if covers_only else "Leaves out all of these books"))
        bottom = QHBoxLayout()
        self.at_once = QPushButton("Look up all books…")
        self.at_once.setToolTip(wrap("Looks up all books that are left in one go, and ticks those with one clear match"))
        self.at_once.clicked.connect(self.take_all)
        self.at_once.setAutoDefault(False)
        if covers_only or not several:
            self.at_once.hide()
        bottom.addWidget(QLabel("Your files do not change until you save and convert."), 1)
        bottom.addWidget(self.at_once)
        for button in (self.back, self.next, self.use_next, self.use, self.skip, self.finish, cancel):
            bottom.addWidget(button)
        for button in (self.go, self.back, self.next, self.use_next, self.use, self.skip, self.finish, cancel):
            button.setAutoDefault(False)

        layout = QVBoxLayout(self)
        layout.addWidget(self.heading)
        layout.addLayout(line)
        self._list_sites()          # not before these parts are in the window, or they would be windows for a moment
        self._list_regions()
        said = QHBoxLayout()
        said.addWidget(self.warning, 0, Qt.AlignTop)
        said.addWidget(self.status, 1)
        layout.addWidget(self.tip)
        layout.addLayout(said)
        layout.addWidget(self.person)
        layout.addWidget(self.dividers, 1)
        layout.addLayout(bottom)
        self.setWindowTitle("Look up covers online" if covers_only else "Look up online")
        self.resize(1100, 860)
        settings.keep_size(self, "cover_lookup" if covers_only else "lookup",
                           dividers=self.dividers, sides=self.sides)
        self.go_to(first)
        follow(self, self._color)

    # ---- work that waits for the internet

    def _start(self, job, then):
        """Run job(stopped) in a thread and then(result, exception) here, unless it was stopped."""
        self.number += 1
        number, stopped, ready = self.number, threading.Event(), self.answers.ready
        self.jobs[number] = then, stopped

        def work():
            result = problem = None
            try:
                result = job(stopped)
            except Exception as error:
                problem = error
            if not stopped.is_set():
                try:
                    ready.emit(number, result, problem)
                except RuntimeError:
                    pass        # the window is gone

        threading.Thread(target=work, daemon=True).start()
        # With a window for a check, a person has to do something first.
        patience = 600 if self.source.name in lookup.readers else PATIENCE
        QTimer.singleShot(int(patience * 1000), self, lambda: self._give_up(number))

    def _answered(self, number, result, problem):
        if number in self.jobs:
            then, _ = self.jobs.pop(number)
            then(result, problem)

    def _give_up(self, number):
        if number in self.jobs:
            self.jobs[number][1].set()
            self._answered(number, None, lookup.LookupFailed(
                f"{self.source.name} takes too long. Try again later."))

    def _stop(self):
        for _, stopped in self.jobs.values():
            stopped.set()
        self.jobs.clear()
        self._set_searching(False)

    def _set_searching(self, on):
        self.searching = on
        self.go.setText("Stop" if on else "Search")

    def done(self, result):
        self._stop()
        self._close_reader()
        super().done(result)

    def _explain(self, problem):
        """What to tell the user. The log gets the details of what nobody expected."""
        if isinstance(problem, lookup.LookupFailed):
            return str(problem)
        sys.excepthook(type(problem), problem, problem.__traceback__)
        return (f"{self.source.name} does not work: {type(problem).__name__}: {problem}. "
                "The log has more.")

    # ---- where to search

    @property
    def source(self):
        return self.sources[self.place.currentText()]

    def _list_regions(self):
        self.region.clear()
        for code, name in self.source.regions.items():
            self.region.addItem(name, code)
        self.region.setCurrentIndex(max(0, self.region.findData(self.online.region)))
        self.region.setVisible(bool(self.source.regions))

    def _list_sites(self):
        """The boxes for the sites to ask together. The menu stays open until all are chosen."""
        menu, several = self.which.menu(), hasattr(self.source, "possible")
        menu.clear()
        self.boxes = {}
        for name in self.source.possible if several else ():
            box = self.boxes[name] = QCheckBox(name)
            box.setContentsMargins(8, 2, 8, 2)
            box.setChecked(name in self.source.sources)
            box.toggled.connect(self._keep_enough)
            action = QWidgetAction(menu)
            action.setDefaultWidget(box)
            menu.addAction(action)
        self.which.setVisible(several)
        self._keep_enough()
        self._list_preferred()

    def _is_several(self):
        return hasattr(self.source, "possible")

    def _list_preferred(self):
        """The sites that everything can be taken from, and how many fields have another one."""
        several, taste = self._is_several(), self.online.taste
        self.found.setColumnHidden(SITES, not several)
        self.preferring.setVisible(several)
        self.prefer.clear()
        self.prefer.addItem("What fits best", "")
        for name in self.source.sources if several else ():
            self.prefer.addItem(name, name)
        self.prefer.setCurrentIndex(max(0, self.prefer.findData(taste.site)))
        count = len(taste.fields)
        self.forget.setText(f"Forget {count} other choice{'s' if count > 1 else ''}")
        self.forget.setVisible(count > 0)

    def _prefer(self, site):
        """Take everything that this site has from there, now and for the next books."""
        taste, result = self.online.taste, self.selected()
        taste.site = site
        taste.fields.clear()
        self._list_preferred()
        if not result or not result.parts:
            return
        self.values.blockSignals(True)
        for row in range(self.values.rowCount()):
            text, chosen = taste.value(result, self._field(row).name)
            if chosen != self.values.item(row, FROM).data(SITE):
                ticked = self.values.item(row, TICK).checkState() == Qt.Checked
                self._put_text(row, text, ticked or not self.values.item(row, OLD).data(Qt.DisplayRole))
                self._show_site(row, self.values.item(row, FROM).data(Qt.UserRole), chosen)
        self.values.blockSignals(False)
        self._ticks_changed()
        if not self.waiting:
            was, now = self.cover_from.currentData(), self.online.taste.cover(result)
            self._list_covers(result)
            if self.cover_from.currentData() != was:
                self._load_cover(now)
            was = self.names_from.currentData()
            self._list_names(result)
            if self.names_from.currentData() != was:
                self._load_names(result)

    def _keep_enough(self, *_):
        """Fewer than two are no combination, so the last ones cannot be left out."""
        chosen = [box for box in self.boxes.values() if box.isChecked()]
        for box in self.boxes.values():
            box.setEnabled(not box.isChecked() or len(chosen) > combine.FEWEST)
        self.which.setText(f"{len(chosen)} of {len(self.boxes)}")

    def _other_sites(self):
        """The menu was closed. Another choice starts a new search."""
        chosen = {name for name, box in self.boxes.items() if box.isChecked()}
        if not chosen or chosen == set(self.source.sources):
            return
        text = self._typed()
        self._leave()
        # A source that is not there now, such as one without its key, stays as it was.
        self.online.left_out = (self.online.left_out - set(self.boxes)) | (set(self.boxes) - chosen)
        self.source.leave_out(self.online.left_out)
        self._list_regions()
        self._arrive(text)

    def _place(self):
        """What the results belong to: the book, the sites and the store."""
        return (self.at, self.source.name, *getattr(self.source, "sources", ()), self.region.currentData() or "")

    def _other_region(self):
        text = self._typed()
        self._leave()
        self.online.region = self.region.currentData()
        self._arrive(text)

    def _other_source(self):
        text = self._typed()
        self._leave()
        self._close_reader()
        self.online.source = self.source.name
        self._list_sites()
        self._list_regions()
        self._arrive(text)

    # ---- coming back to what was shown before

    def _leave(self):
        """Remember what is shown for this book and place."""
        if self.here and self.results and not self.searching:
            values = {self._field(row).name: (self.values.item(row, NEW).data(Qt.UserRole),
                                              self.values.item(row, TICK).checkState() == Qt.Checked,
                                              self.values.item(row, FROM).data(SITE))
                      for row in range(self.values.rowCount())}
            self.views[self.here] = View(
                self.text.text(), self.status.text(), self.results, self.clear,
                max(0, self.chosen_result()), self.failed, values, self.cover.isChecked(),
                None if self.waiting else self.names, self._ticked_names(),
                self.text.isModified())
        self._stop()

    def _arrive(self, text=""):
        """Show this book in this place, as it was left or with a new search."""
        self._read_current()
        self.here = self._place()
        self.ways = lookup.searches(self.book, self.source)
        self.tip.setVisible(not any(lookup.numbers(self.book)))
        self.person.hide()
        if view := self.views.get(self.here):
            self.text.setText(view.text)
            self.text.setModified(view.own)
            self.summary = view.status
            self._say(view.status, view.failed)
            self.last = self.here, view.text.strip()
            self.restoring = view
            self._show(view.results, view.clear, view.row)
            return
        self.text.setText(text or (self.ways[0].text if self.ways else ""))
        self.text.setModified(bool(text))
        self._show([])
        if self.text.text():
            self._search()
        else:
            self._say("This book has no tags to search with. Type a title.")

    # ---- a site that wants to see a person

    def _say(self, text, failed=False):
        """Show how it goes. A failure looks different."""
        self.failed = failed
        self.status.setText(text)
        color = QColor()
        if failed:
            dark = self.palette().color(QPalette.Window).lightness() < 128
            color = QColor("#ff9e80" if dark else "#b3261e")
            self.warning.setPixmap(warning_icon(color).pixmap(18, 18))
        self.status.setStyleSheet(f"color: {color.name()}" if failed else "")
        self.warning.setVisible(failed)

    def _report(self, problem, again, what):
        """Tell what failed, why, and what the user can do."""
        text = f"{what} {self._explain(problem)}"
        journal.say(text)
        if isinstance(problem, lookup.NeedsPerson):
            saved = self.source.reads_saved
            text += (" Pass the check in a small window" + (", or open a saved page" if saved else "")
                     + ", with the buttons below.")
            self.saved_button.setVisible(saved)
        self._say(text, True)
        if isinstance(problem, lookup.NeedsPerson):
            self.again, self.person_address = again, problem.address
            self._close_reader()        # it only opens after a click
            self.person.show()

    def _open_check(self):
        self._close_reader()
        self.reader = check_window.make_reader(self, self.online.browser, lookup.log)
        if self.reader is None:
            self._say("There is no window for this on this computer." + (
                " Open the page in your browser, save it, and open the saved page here."
                if self.source.reads_saved else ""), True)
            return
        lookup.readers[self.source.name] = self.reader.read
        self.reader_of = self.source.name
        self.person.hide()
        self.again()

    def _close_reader(self):
        if self.reader:
            lookup.readers.pop(self.reader_of, None)
            self.reader.close()
            self.reader = None

    def _choose_page(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open a saved page", "",
                                              "Web pages (*.html *.htm)")
        if path:
            self.open_page(path)

    def open_page(self, path):
        try:
            found = lookup.saved_page(self.source, Path(path).read_bytes(), path)
        except (lookup.LookupFailed, OSError) as error:
            self._say(f"The saved page could not be read. {error}", True)
            return
        self._stop()
        self.person.hide()
        self._say(f"Read from the saved page {Path(path).name}"
                  + ("" if found.cover else ". The cover is not in the saved page."))
        self._show([found], lookup.is_clear([found], self.book))

    @staticmethod
    def _page_in(event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        return paths[0] if paths and paths[0].lower().endswith((".html", ".htm")) else ""

    def dragEnterEvent(self, event):
        if self._page_in(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        event.acceptProposedAction()
        self.open_page(self._page_in(event))

    def _fill_menu(self):
        self.menu.clear()
        if self.source.reads_saved:
            self.menu.addAction("Open a saved page…", self._choose_page)
        self.menu.addAction(f"Clear lookup cache ({size_text(lookup.Kept.size())})",
                            self.clear_cache)

    def clear_cache(self):
        """Also signs out of the window for checks."""
        self._close_reader()
        lookup.Kept.clear()
        check_window.clear()

    # ---- one book after the other

    @property
    def book(self):
        return self.books[self.at]

    def next_book(self):
        if self.at + 1 == len(self.books):
            self.accept()
        else:
            self.go_to(self.at + 1)

    def skip_book(self):
        self.chosen.pop(self.at, None)
        self.next_book()

    def go_to(self, number):
        self._leave()
        self.at = number
        book = self.book
        place = f"Book {self.at + 1} of {len(self.books)}: " if len(self.books) > 1 else ""
        length = f", {_hours(round(book.duration / 60))}" if book.duration else ""
        self.heading.setText(f"{place}{book.title or book.path.name}{length}")
        self.finish.setEnabled(bool(self.chosen))
        self.back.setEnabled(self.at > 0)
        self.next.setEnabled(self.at + 1 < len(self.books))
        self._picture(self.now, self.now_info, None)
        self.current_cover = False      # whether it was read
        self._arrive()

    def _enter(self):
        """Like the button, but other words than those that are searched now start a new search."""
        if self.searching and self.text.text().strip() not in ("", self.searched):
            self._stop()
        self.search()

    def search(self):
        """The button. The same words once more ask the site again instead of the cache."""
        if self.searching:
            self._stop()
            self._say("Stopped.")
        elif self.text.text().strip():
            self.here = self._place()
            self._search(self.last == (self.here, self.text.text().strip()))

    def _search(self, fresh=False):
        self._stop()
        text, region, book = self.text.text().strip(), self.region.currentData() or "", self.book
        source, self.restoring, self.searched = self.source, None, text
        self.views.pop(self.here, None)
        self.person.hide()
        self._show([])
        self._read_current()        # stopping the search before this one stopped that too
        self._set_searching(True)
        self._say(f"Searching {source.name}… {source.searching}".strip())
        way = self._way()
        if way is not None:
            job = lambda stopped: lookup.find(source, book, region, stopped, fresh, way)
        else:
            way = lookup.typed(text, source)
            # The one of the app knows more, such as the region of an ASIN.
            way = next((w for w in self.ways if (w.text, w.exact) == (way.text, way.exact)), way)
            fresh = fresh or (self.here, way.text) in self.nothing     # not the empty answer once more
            job = lambda stopped: (way, lookup.search(source, way, region, book, stopped, fresh))
        here = self.here
        journal.say(f"Looking online for {journal.short(text)} on {self._asked()}")
        self._start(job, lambda answer, problem: self._searched(answer, problem, here, text))

    def _asked(self):
        """The names of the sites that are asked now."""
        return ", ".join(getattr(self.source, "sources", None) or [self.source.name])

    def _way(self):
        """Which of the ways to look for this book the text is, or None if the user typed it.

        What somebody typed is searched as it is, and nothing else, also if the app tried it before.
        """
        if self.text.isModified():
            return None
        text = self.text.text().strip()
        return next((n for n, way in enumerate(self.ways) if way.text == text), None)

    def _typed(self):
        """What the user typed, or nothing if it is one of the ways of the app to look for the book."""
        return "" if self._way() is not None else self.text.text().strip()

    def _searched(self, answer, problem, here, text):
        self._set_searching(False)
        for site, why in (getattr(self.source, "problems", None) or {}).items() if not problem else ():
            journal.say(f"The search on {site} failed: {why}")
        if problem:
            self._report(problem, self._search, f"The search on {self.source.name} failed.")
            return
        way, results = answer
        tried = [w.text for w in self.ways]
        if not results:
            empty = [way.text] if way else tried[tried.index(text):]
        else:
            empty = tried[tried.index(text):tried.index(way.text)] if {text, way.text} <= set(tried) else []
        self.nothing.update((here, words) for words in empty)
        nothing = ""
        first = next((w for w in self.ways if w.text == text), None)
        if way and way.text != text and first:
            # The first way found nothing and another one did, so now that is in the field.
            nothing = f"Nothing for {first.by + ' ' if first.exact else ''}{text}. "
            if self.text.text().strip() == text:
                self.text.setText(way.text)
            text = way.text
        self.last = here, text
        if not results:
            what = f" for {way.by} {way.text}" if way and way.exact else ""
            journal.say(f"Nothing was found on {self.source.name}")
            self._say(f"Nothing was found{what} on {self.source.name}. Try other words or another place.")
            return
        count = "1 book" if len(results) == 1 else f"{len(results)} books"
        journal.say(f"Found {count} on {self.source.name} by {way.by}: {way.text}")
        for site, number in self._per_site(results).items():
            journal.say(f"  {site}: {number}", True)
        self.summary = f"{nothing}Found {count} by {way.by}: {way.text}"
        if said := getattr(self.source, "said", None):
            # Every site looks in its own way, so one can have found a book by its ASIN and another by its title.
            self.summary = f"{nothing}Found {count}. " + ", ".join(
                f"{site}: {number} by {by}" if number else f"{site}: nothing" for site, (number, by) in said.items())
        if problems := getattr(self.source, "problems", None):
            self.summary += "\n" + " ".join(problems.values())
        self._say(self.summary)
        self._show(results, lookup.is_clear(results, self.book))

    @staticmethod
    def _per_site(results):
        """How many of the results every site knows, if several were asked."""
        found = {}
        for site in (site for result in results for site, _ in result.parts):
            found[site] = found.get(site, 0) + 1
        return found

    def _in_order(self):
        """Which result comes in which row. What has nothing in that column is always last."""
        column, way = self.sorting
        everything = range(len(self.results))
        if column < 0:
            return list(everything)
        value = lambda name: lambda result: result.values.get(name, "")
        text = [value("title"), value("author"), value("narrator"),
                lambda r: " ".join(filter(None, [r.values.get("series"), r.values.get("part")])),
                None, value("LANGUAGE"), None, self._sites_of][column]
        if text:
            keys = {i: natural(text(self.results[i])) for i in everything if text(self.results[i])}
        elif column == 4:
            keys = {i: self.results[i].minutes for i in everything if self.results[i].minutes}
        else:
            keys = {i: lookup.score(self.results[i], self.book) for i in everything}
        return (sorted(keys, key=keys.get, reverse=way == Qt.DescendingOrder)
                + [i for i in everything if i not in keys])

    @staticmethod
    def _sites_of(result):
        return ", ".join(site for site, _ in result.parts)

    def _sort(self, column, way):
        """After a click on a header. Nothing is asked from the site again."""
        self.sorting, chosen = (column, way), self.chosen_result()
        self.order = self._in_order()
        self.found.blockSignals(True)
        for number in range(len(self.results)):
            self._show_result(number)
            self.found.item(self.order.index(number), 0).setIcon(self.icons.get(number, QIcon()))
        if chosen >= 0:
            self._select(chosen)
        self.found.blockSignals(False)

    def _select(self, number):
        row = self.order.index(number)
        self.found.selectRow(row)
        self.found.scrollToItem(self.found.item(row, 0))

    def _show(self, results, clear=False, row=0):
        """row is the number of the result to select."""
        self.results, self.clear, source = results, clear, self.source
        self.order, self.icons = self._in_order(), {}
        self.found.blockSignals(True)
        self.found.clearSelection()
        self.found.setRowCount(len(results))
        self.found.blockSignals(False)
        for number in range(len(results)):
            for column in range(len(RESULT_COLUMNS)):
                self.found.setItem(number, column, QTableWidgetItem())
        for number, result in enumerate(results):
            self._show_result(number)
            self._start(lambda stopped, r=result: lookup.download_cover(source, r, stopped, True),
                        lambda data, _, r=number: self._thumbnail(r, data))
        if results:
            self._select(row)
        else:
            self._compare()

    def _show_result_menu(self, point):
        row = self.found.rowAt(point.y())
        if row >= 0:
            widgets.open_menu(self._result_menu(self.order[row]), self.found.viewport().mapToGlobal(point))

    def _result_menu(self, number):
        address, menu = lookup.browser_address(self.source, self.results[number]), QMenu(self)
        menu.addAction("Open in browser", lambda: webbrowser.open(address)).setEnabled(bool(address))
        menu.addAction("Copy link", lambda: QGuiApplication.clipboard().setText(address)
                       ).setEnabled(bool(address))
        return menu

    def _show_result(self, number):
        result, best = self.results[number], self.clear and number == 0
        row = self.order.index(number)
        value = lambda name: result.values.get(name, "")
        length = _hours(result.minutes) if result.minutes else ""
        if length and self.book.duration:
            more = result.minutes - round(self.book.duration / 60)
            length += f" ({more:+} min)" if more else " (same)"
        texts = [value("title") + (" (abridged)" if result.abridged else "")
                 + (f" [{result.edition}]" if result.edition else ""), value("author"),
                 value("narrator"), f"{value('series')} {value('part')}", length,
                 value("LANGUAGE"),
                 "Best match" if best else f"{lookup.score(result, self.book):.0%}", self._sites_of(result)]
        for column, text in enumerate(texts):
            item = self.found.item(row, column)
            item.setText(" ".join(text.split()))
            item.setToolTip(wrap(lookup.explain_score(result, self.book)
                                 if column == MATCH else text))
            font = item.font()
            font.setBold(best)
            item.setFont(font)

    def _thumbnail(self, number, data):
        picture = QPixmap()
        if data and picture.loadFromData(data):
            self.icons[number] = QIcon(picture)
            self.found.item(self.order.index(number), 0).setIcon(self.icons[number])

    @staticmethod
    def _picture(picture, info, data, about=""):
        """about is shown below the picture as long as there is none."""
        picture.show_picture(data)
        info.setText(picture_info(data) or about)

    def _read_current(self):
        def show(data, _):
            self.current_cover = True
            self._picture(self.now, self.now_info, data)

        if not self.current_cover:
            book = self.book
            self._start(lambda stopped: self.online.read_cover(book), show)

    def _show_found_cover(self, data):
        self._picture(self.new, self.new_info, data)
        if data and not self.new.picture.isNull():
            self.options.show_original(data)
            self.options.setEnabled(True)

    # ---- comparing

    def chosen_result(self):
        """The number of the result that is selected, or -1."""
        rows = self.found.selectionModel().selectedRows()
        return self.order[rows[0].row()] if rows and self.results else -1

    def selected(self):
        number = self.chosen_result()
        return self.results[number] if number >= 0 else None

    def _compare(self):
        result, source = self.selected(), self.source
        if self.restoring and result and self.chosen_result() != self.restoring.row:
            self.restoring = None
        self._show_values(None)
        book = self.book
        self.options.setEnabled(False)
        self.options.show_original(None)
        self._picture(self.new, self.new_info, None)
        self.cover.setChecked(False)
        self.cover.setEnabled(False)
        self._show_names(lookup.Chapters())
        self._list_covers(result)
        self._list_names(result)
        if not result:
            return
        # Whoever is quick would miss what is still on its way, so wait for it.
        self.waiting = True
        if not source.has_details:
            self._show_details(result)
            return
        self.names_note.setText("")

        def details(detailed, problem):
            if result is not self.selected():
                return
            number = self.chosen_result()
            if problem:
                self._report(problem, self._compare,
                             f"The details from {source.name} could not be read.")
            else:
                if self.failed:         # with the result that was selected before
                    self.person.hide()
                    self._say(self.summary)
                self.results[number] = detailed
                self._show_result(number)
            self._show_details(self.results[number])

        self._start(lambda stopped: lookup.details(source, result, stopped, book), details)

    def _show_details(self, result):
        source, book = self.source, self.book
        self._show_values(result)
        view = self.restoring
        if view:
            self.values.blockSignals(True)
            for row in range(self.values.rowCount()):
                if self._field(row).name in view.values:
                    text, ticked, site = view.values[self._field(row).name]
                    self._put_text(row, text, ticked)
                    self._show_site(row, self.values.item(row, FROM).data(Qt.UserRole), site)
            self.values.blockSignals(False)
        self._show_names(lookup.Chapters(note="Looking for the names of the chapters…"))
        self.cover.setEnabled(bool(result.cover))
        self.cover.setChecked(bool(result.cover) and (self.covers_only or bool(view and view.cover)))
        self.waiting = True
        self._ticks_changed()
        self._list_covers(result)
        self._list_names(result)
        self._load_cover(self.online.taste.cover(result))
        if self.covers_only:
            self._show_names(lookup.Chapters())
            return
        if view and view.names:
            self._show_names(view.names, view.chapters)
            self.restoring = None
            return
        self._load_names(result)

    def _load_cover(self, result):
        """The cover of this result, which can be the one of a site that the user prefers."""
        source, self.pictured = self.source, result
        self._show_found_cover(None)
        self._picture(self.new, self.new_info, None, "Loading…" if result.cover else "")
        # The whole picture, because its size and type are shown.
        self._start(lambda stopped: lookup.download_cover(source, result, stopped),
                    lambda data, _: result is self.pictured and self._show_found_cover(data))

    def _load_names(self, result):
        source, book, wanted = self.source, self.book, self.online.taste.chapters(result)
        self.named = wanted

        def show(names, problem):
            if result is self.selected() and wanted is self.named:
                self._show_names(names or lookup.Chapters(
                    note=f"The chapter names could not be read. {self._explain(problem)}"))
        self._show_names(lookup.Chapters(note="Looking for the names of the chapters…"))
        self.waiting = True
        self._ticks_changed()
        self._start(lambda stopped: lookup.chapters(source, wanted, book, stopped), show)

    @staticmethod
    def _list(box, sites, chosen, more=()):
        """Fill a list with sites. With only one, there is nothing to choose."""
        box.clear()
        for site in sites:
            box.addItem(site, site)
        box.setCurrentIndex(max(0, box.findData(chosen)))
        for thing in (box, *more):
            thing.setVisible(len(sites) > 1)

    def _list_covers(self, result):
        sites = [site for site, theirs in result.parts if theirs.cover] if result else []
        shown = next((site for site, theirs in result.parts if theirs.cover == result.cover), "") if sites else ""
        self._list(self.cover_from, sites, self.online.taste.site_of("cover", sites) or shown)

    def _list_names(self, result):
        sites = [site for site, _ in result.parts if self.source.sources[site].has_chapters] if result else []
        self._list(self.names_from, sites, self.online.taste.site_of("chapters", sites), (self.naming,))

    def _other_cover(self):
        self.online.taste.choose("cover", self.cover_from.currentData())
        self._list_preferred()
        self._load_cover(self.online.taste.cover(self.selected()))
        self.cover.setChecked(True)

    def _other_names(self):
        self.online.taste.choose("chapters", self.names_from.currentData())
        self._list_preferred()
        self._load_names(self.selected())

    def _field(self, row):
        return self.values.item(row, NAME).data(Qt.UserRole)

    def _is_long(self, row, text=""):
        return self._field(row).kind == "long" or "\n" in text

    def _show_values(self, result):
        self.values.blockSignals(True)
        self.values.setRowCount(0)
        self.values.setColumnHidden(FROM, not (result and result.parts))
        for shown in self.fields if result else []:
            (new, site), old = self.online.taste.value(result, shown.name), self.book.get(shown.name)
            if not new:
                continue
            row = self.values.rowCount()
            self.values.insertRow(row)
            for column, text in enumerate(("", shown.label, old, "")):
                item = _cell(text, text)
                item.setFlags(Qt.ItemIsEnabled)
                self.values.setItem(row, column, item)
            self.values.item(row, NAME).setData(Qt.UserRole, shown)
            self.values.item(row, NEW).setFlags(Qt.ItemIsEnabled | Qt.ItemIsEditable)
            self._set_value(row, new, not old)
            self._show_site(row, result.choices.get(shown.name, []), site)
            if self._is_long(row, new + old):
                # Both can be read as a whole there, and the found text is also edited there.
                self.values.setCellWidget(row, OLD, _Text(old))
                self.values.setCellWidget(row, NEW, _Text(
                    new, lambda text, r=row: self._edit_value(r, text)))
                self._set_value(row, new, not old)
                self.values.setRowHeight(row, widgets.text_height(self._field(row).tag,
                                                                  self.values.fontMetrics()))
                self.values.item(row, NAME).setTextAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.values.blockSignals(False)

    def _show_site(self, row, choices, site):
        """Which site the value comes from. The button is always there, and its menu has every site of this result."""
        item, result = _cell(""), self.selected()
        item.setFlags(Qt.ItemIsEnabled)
        item.setData(Qt.UserRole, choices)
        item.setData(SITE, site)
        self.values.setItem(row, FROM, item)
        if not result or not result.parts:
            return
        button = self.values.cellWidget(row, FROM)
        if not button:
            button = QToolButton(autoRaise=True, toolButtonStyle=Qt.ToolButtonTextOnly)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.setFocusPolicy(Qt.TabFocus)
            button.setMaximumHeight(self.values.verticalHeader().defaultSectionSize())
            button.clicked.connect(lambda: self._offer_others(row))
            self.values.setCellWidget(row, FROM, button)
        button.setText(f"{site or 'Choose'} \u25be")
        others = {value for value, _ in choices} - {self.values.item(row, NEW).data(Qt.UserRole)}
        button.setToolTip(wrap(f"Others have something else for {self._field(row).label}" if others else ""))
        button.setAccessibleName(f"{self._field(row).label} from {site}")

    def _offer_others(self, row):
        """What every site of this result has for this field."""
        choices, menu = self.values.item(row, FROM).data(Qt.UserRole) or [], QMenu(self)
        said, shown = {site: value for value, site in choices}, self.values.item(row, FROM).data(SITE)
        for site, _ in self.selected().parts:
            short = journal.short(said.get(site, ""), 90)
            action = menu.addAction(f"{site}: {short or 'has nothing'}".replace("&", "&&"),
                                    lambda s=site: self._choose_other(row, said[s], s, choices))
            action.setEnabled(site in said)
            action.setCheckable(True)
            action.setChecked(site == shown)
        below = self.values.visualItemRect(self.values.item(row, FROM)).bottomLeft()
        widgets.open_menu(menu, self.values.viewport().mapToGlobal(below))

    def _choose_other(self, row, value, site, choices):
        """Also remembers it for the next books."""
        self.online.taste.choose(self._field(row).name, site)
        self._list_preferred()
        self.values.blockSignals(True)
        self._put_text(row, value, True)
        self._show_site(row, choices, site)
        self.values.blockSignals(False)
        self._ticks_changed()

    def _put_text(self, row, text, ticked):
        """Like _set_value, also where a long text can be edited."""
        if cell := self.values.cellWidget(row, NEW):
            cell.blockSignals(True)
            cell.setPlainText(text)
            cell.blockSignals(False)
        self._set_value(row, text, ticked)

    def _set_value(self, row, text, ticked):
        """Show a found value. It can only be ticked if it would change something."""
        old = self.book.get(self._field(row).name)
        tick, new = self.values.item(row, TICK), self.values.item(row, NEW)
        new.setData(Qt.UserRole, text)
        shown = text if self._is_long(row, text) else " ".join(text.split())
        new.setText(shown or (REMOVES if old else ""))
        new.setToolTip(wrap(text or new.text()))
        font = new.font()
        font.setItalic(not text)
        new.setFont(font)
        differs = text != old
        if self._field(row).name == "GENRE":
            # Separate values are the same as one with ; between them.
            differs = "; ".join(old.split(SEPARATOR)) != text != old
        tick.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable if differs else Qt.NoItemFlags)
        tick.setCheckState(Qt.Checked if differs and ticked else Qt.Unchecked)
        self._color_row(row)
        if cell := self.values.cellWidget(row, NEW):
            cell.setToolTip(new.toolTip())

    def _color_row(self, row):
        """What would not change anything is dim."""
        differs = self.values.item(row, NEW).data(Qt.UserRole) != self.book.get(self._field(row).name)
        color = self.palette().color(QPalette.Active if differs else QPalette.Disabled,
                                     QPalette.Text)
        for column in (NAME, OLD, NEW):
            self.values.item(row, column).setForeground(color)
            if cell := self.values.cellWidget(row, column):
                cell.set_color(color)

    def _color(self):
        """The theme has changed."""
        self._say(self.status.text(), self.failed)
        self.values.blockSignals(True)
        for row in range(self.values.rowCount()):
            self._color_row(row)
        self.values.blockSignals(False)

    def _kind(self, row):
        return self._field(row).kind

    def _edit_value(self, row, text):
        self.values.blockSignals(True)
        self._set_value(row, text, True)
        self.values.blockSignals(False)
        self._ticks_changed()

    def _edit_name(self, row, text):
        if text:        # a chapter always has a name
            self.names.names[row] = text
            self._set_name(row, text, True)

    def _set_name(self, row, text, ticked):
        """Show a found name. Only what would change something can be ticked."""
        item = _cell(text, text)
        item.setData(Qt.UserRole, text)
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsEditable)
        self.names_table.setItem(row, NEW_NAME, item)
        differs, tick = bool(self.names.starts) or text != self.book.chapters[row][1], QTableWidgetItem()
        tick.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable if differs else Qt.NoItemFlags)
        tick.setCheckState(Qt.Checked if differs and ticked else Qt.Unchecked)
        self.names_table.setItem(row, TICK, tick)

    def _show_names(self, names, ticked=None):
        """ticked has the numbers of the chapters to tick, or it is None for what is suggested."""
        self.names, self.waiting = names, False
        note = names.note
        if names.starts:
            note += " A chapter without a tick is left out, and the one before it goes on until the next one."
        self.names_note.setText(note)
        self.names_note.setVisible(bool(note))
        tab = "Chapter names" if self.book.chapters else "Chapters"
        self.tabs.setTabText(1, f"{tab} ({len(names.names)})" if names.names else tab)
        self.names_table.blockSignals(True)
        self.names_table.setRowCount(len(names.names))
        for row, new in enumerate(names.names):
            if names.starts:
                start, old = names.starts[row], "" if self.book.chapters else "none"
            else:
                start, old = self.book.chapters[row]
            for column, text in ((START, clock(start)), (OLD_NAME, old)):
                item = _cell(text, text)
                item.setFlags(Qt.ItemIsEnabled)
                self.names_table.setItem(row, column, item)
            self._set_name(row, new, names.suggested if ticked is None else row in ticked)
        self.names_table.blockSignals(False)
        self.chapters.setText("Add these chapters" if not self.book.chapters else
                              "Replace the chapters and their times" if names.starts
                              else "Replace the chapter names")
        self._names_ticked()

    def _tickable_names(self):
        return [row for row in range(self.names_table.rowCount())
                if self.names_table.item(row, TICK).flags() & Qt.ItemIsUserCheckable]

    def _ticked_names(self):
        return {row for row in range(self.names_table.rowCount())
                if self.names_table.item(row, TICK).checkState() == Qt.Checked}

    def _tick_names(self, on):
        self.names_table.blockSignals(True)
        for row in self._tickable_names():
            self.names_table.item(row, TICK).setCheckState(Qt.Checked if on else Qt.Unchecked)
        self.names_table.blockSignals(False)
        self.names_table.viewport().update()
        self._names_ticked()

    def _names_ticked(self):
        """The boxes for all chapters show whether there are ticks."""
        ticked, possible = len(self._ticked_names()), len(self._tickable_names())
        self.all_names.show_state(ticked, possible)
        self.chapters.setEnabled(possible > 0)
        self.chapters.setChecked(ticked > 0)
        self.tabs.setTabToolTip(1, wrap(f"{ticked} of {possible} are ticked" if possible else ""))
        self._ticks_changed()

    def _use_names(self, choice):
        """Put the ticked chapters into a Choice."""
        ticked, names = sorted(self._ticked_names()), self.names
        if not ticked:
            return
        if not names.starts:
            choice.chapters = [name if row in ticked else old
                               for row, (name, (_, old)) in enumerate(zip(names.names, self.book.chapters))]
            return
        choice.chapters = [names.names[row] for row in ticked]
        # Whatever is the first one now has to begin where the book does.
        choice.starts = [0, *(names.starts[row] for row in ticked[1:])]
        if names.exact_starts:
            choice.exact_starts = [0, *(names.exact_starts[row] for row in ticked[1:])]

    def _tickable(self):
        """The rows that the box in the header is about. An emptied value removes something, so that
        is only ever ticked on its own."""
        return [row for row in range(self.values.rowCount())
                if self.values.item(row, TICK).flags() & Qt.ItemIsUserCheckable
                and self.values.item(row, NEW).data(Qt.UserRole)]

    def _tick_all(self):
        on = not self.all.all_ticked
        rows = self._tickable() if on else range(self.values.rowCount())
        self.values.blockSignals(True)
        for row in rows:
            self.values.item(row, TICK).setCheckState(Qt.Checked if on else Qt.Unchecked)
        self.values.blockSignals(False)
        self.values.viewport().update()
        self._ticks_changed()

    def ticked(self):
        if self.covers_only:
            return {}
        return {self._field(row).name:
                self.values.item(row, NEW).data(Qt.UserRole)
                for row in range(self.values.rowCount())
                if self.values.item(row, TICK).checkState() == Qt.Checked}

    def _ticks_changed(self):
        rows = self._tickable()
        self.all.show_state(sum(self.values.item(row, TICK).checkState() == Qt.Checked
                                for row in rows), len(rows))
        for button in (self.use, self.use_next):
            button.setEnabled(bool(self.selected() and not self.waiting and (
                self.ticked() or self.cover.isChecked() or self.chapters.isChecked())))

    def take_all(self):
        """Look up the books that are left without asking for each of them."""
        self._stop()
        left = [number for number in range(len(self.books)) if number not in self.chosen]
        if not left:
            return
        dialog = BatchDialog([self.books[number] for number in left], self.fields, self.source,
                             self.region.currentData() or "", self, self.online.rules, self.online.taste)
        used = dialog.exec()
        self._list_preferred()
        if not used:
            return
        for row, (values, cover, names) in dialog.taken().items():
            choice = Choice(values, cover)
            if names:
                choice.chapters, choice.starts = names.names, names.starts or None
                choice.exact_starts = names.exact_starts or None
            self._say_used(left[row], choice)
            self.chosen[left[row]] = choice
            self.taken.emit(left[row], choice)
        self.accept()

    def _say_used(self, number, choice):
        labels = {field.name: field.label for field in self.fields}
        what = [labels.get(name, name) for name in choice.values]
        what += ["cover"] * bool(choice.cover) + ["chapters"] * bool(choice.chapters)
        book = self.books[number]
        journal.say(f"Used from {self.source.name} for {book.title or book.path.stem}: {', '.join(what)}")

    def take_over(self, go_on=True):
        """Use what is ticked and go to the next book. After the last one, or with go_on=False, that was all."""
        self.setFocus()     # finishes a cell that is still being typed in
        choice, result, source = Choice(self.ticked()), self.selected(), self.source
        self._use_names(choice)

        def finish():
            if self.cover.isChecked():
                choice.cover = self.options.result()
            self._say_used(self.at, choice)
            self.chosen[self.at] = choice
            self.taken.emit(self.at, choice)
            self.next_book() if go_on else self.accept()

        if not self.cover.isChecked() or self.options.original:
            finish()
            return

        def with_cover(data, problem):
            if picture_info(data):
                self.options.show_original(data)
                finish()
            else:
                self._say("The cover could not be downloaded."
                          + (f" {self._explain(problem)}" if problem else ""), True)
                self._ticks_changed()

        for button in (self.use, self.use_next):
            button.setEnabled(False)
        self._say("Getting the cover…")
        self._start(lambda stopped: lookup.download_cover(source, self.online.taste.cover(result), stopped), with_cover)
