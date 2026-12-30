"""The window of the audiobook converter. The converting itself is in engine.py."""

import copy
import ctypes.wintypes
import json
import logging
import os
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QEvent, QFile, QSettings, QSocketNotifier, QStandardPaths, Qt, QTimer, QTranslator, QUrl
from PySide6.QtGui import (
    QDesktopServices, QFontDatabase, QIcon, QKeySequence, QPalette, QShortcut,
)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QButtonGroup, QMainWindow, QMenu, QPushButton, QSpinBox, QSplitter, QStackedWidget, QToolButton,
    QVBoxLayout, QWidget,
)

from converter import FRESH, NEWEST, NOTE, ROOT, journal
from converter.audio import chapter_words, durations, engine, joining, untimed
from converter.audio.joining import JoinStore
from converter.books import (
    book_list, checks, clean_up, copying, data_folder, fill, kept_heard, kept_pauses, naming, phone, renaming, settings,
    suggestions, transcripts,
)
from converter.books.book_list import ListStore
from converter.books.edits import EditStore
from converter.books.history import History
from converter.books import library, together
from converter.books.library import Known, Library, Record, offers, still_out, was_taken_out, write
from converter.books.made import MadeStore, TaggedStore
from converter.books.pictures import COVERS, Pictures
from converter.books.sizes import change_text, size_text
from converter.books.written import WrittenStore
from converter.online import combine, lookup, source_files
from converter.window import check_window, cover_menu, desktop_entry, garbage, listen_dialog, theme, widgets
from converter.window.book_info import BookInfo, PathValue, Value
from converter.window.check_dialog import LISTEN, ONLINE, SNAP, CheckDialog
from converter.window.covers import Covers
from converter.window.covers_dialog import CoversDialog
from converter.window.cover_menu import CoverMenu
from converter.window.dialogs import ColumnsDialog, EncoderDialog, TagEditor
from converter.window.fill_dialog import FillDialog
from converter.window.first_start import FirstStart
from converter.window.join_dialog import JoinDialog
from converter.window.listen_books import listen_to_books
from converter.window.look import Thumbs, change_icon, give_icon
from converter.window.lookup_dialog import LookupDialog, Online, can_look_up
from converter.window.places import PlacesButton
from converter.window.prepare_dialog import PrepareDialog
from converter.window.progress import BottomLine
from converter.window.remembered import RememberedBooks
from converter.window.rename_dialog import RenameDialog
from converter.window.rounded import Rounded
from converter.window.series_view import SeriesView
from converter.window.snap_dialog import SnapDialog
from converter.window.source_dialog import OptionsDialog, SourcesButton, SourcesDialog, news, open_sources
from converter.window.table import CHANGED, CONVERTED, COPIED, FINISHED, MISSING, BookModel, BookTable, Row, clock
from converter.window.table import UPDATED as TAGS_UPDATED
from converter.window.taskbar import RunProgress
from converter.window.theme import ThemeButton, follow
from converter.window.undo_buttons import UndoButtons
from converter.window.widgets import MessageBox, Notice, Splitter
from converter.window.work import Message, Soon, Work, ahead, deliver

NAME = "Audiothecary"
TITLE = f"{NAME}, {'fresh start' if FRESH else 'newest'} ({NEWEST})" if NEWEST else NAME
# What came out of updating the tags of a book. Nothing for those that were not looked at.
UPDATED, SAME, OTHER, FAILED, ONLY_NAME, NEW_COPY = "updated", "same", "other length", "failed", "only its name", "new copy"
UPDATED_TOGETHER = 4        # files at the same time. More is hardly quicker
# Why a book cannot be converted, for one and for several of them.
GONE, THERE, ITSELF, ORIGINAL = "gone", "there", "itself", "original"
WHY_NOT = {
    THERE: ("the converted file exists already. Tick Allow overwriting to convert it again.",
            "their converted files exist already. Tick Allow overwriting to convert them again."),
    ITSELF: ("it is converted already. Tick Allow overwriting to convert it again.",
             "they are converted already. Tick Allow overwriting to convert them again."),
    ORIGINAL: ("the new file would replace an original. Choose another output folder.",
               "the new files would replace originals. Choose another output folder."),
    GONE: ("its files were not found.", "their files were not found.")}
UPLOADED = "This folder is in OneDrive, so the books can be uploaded."
# Whether it is known that a file came from there. If Windows or another program copied it first, nobody can tell.
PHONE = {True: "phone or media device", False: "phone, media device or another program"}
FILL, USE_EDITS = "Fill in", "Use those edits"       # what the button of an offer says
ICON = ROOT / "converter" / "icon.ico"


def open_store(app_folder=engine.APP_DIR, old=None):
    """The saved settings, whose folder has everything else that the app saves. Also lines for the log.

    The first versions kept them in the settings folder of the user, so they are copied from there. That
    folder still has the first name of the app.
    """
    if folder := data_folder.chosen():
        file = folder / "settings.ini"
        return QSettings(str(file), QSettings.IniFormat), [f"Settings: {file}"]
    old = old or QSettings(QSettings.IniFormat, QSettings.UserScope, "VoiceConverter",
                           "VoiceConverter")
    before = Path(old.fileName())
    folder, said = data_folder.find(app_folder, before.parent)
    if folder == before.parent:
        return old, said
    file = folder / "settings.ini"
    try:
        if not file.exists() and before.exists():
            covers = [*before.parent.glob("cover-*"), *before.parent.glob(f"{COVERS}/cover-*")]
            for path in [before.parent / "edits.json", *covers]:
                target = folder / path.relative_to(before.parent)
                if path.exists() and not target.exists():
                    target.parent.mkdir(exist_ok=True)
                    shutil.copyfile(path, target)
            shutil.copyfile(before, file)       # last, because it marks the copy as complete
            said.append(f"Copied your settings from {before.parent}")
    except OSError as error:
        said.append(f"Your settings in {before.parent} could not be copied: {error}")
    return QSettings(str(file), QSettings.IniFormat), [*said, f"Settings: {file}"]


def open_log(folder):
    """The log file, next to the settings. At about 1 MB it starts again and keeps the one before."""
    handler = RotatingFileHandler(Path(folder) / "converter.log", maxBytes=1_000_000, backupCount=1,
                                  encoding="utf-8", delay=True)
    handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%Y-%m-%d %H:%M:%S"))
    return handler


class Signals:
    """Carries news from the worker threads to the window."""

    def __init__(self, window):
        self.book_read = Message(window)
        self.read_failed = Message(window)
        self.reading_done = Message(window)
        self.progress = Message(window)
        self.stage = Message(window)
        self.finished = Message(window)
        self.replaced = Message(window)
        self.renamed = Message(window)
        self.all_done = Message(window)
        self.log = Message(window)
        self.sources_checked = Message(window)
        self.list_loaded = Message(window)
        self.files_checked = Message(window)
        self.remarks = Message(window)
        self.adding = Message(window)    # see Window._added_news


@dataclass
class Adding:
    """Everything that is being added now, also if it was dropped at several times."""
    stop: threading.Event = field(default_factory=threading.Event)
    began: float = field(default_factory=time.monotonic)
    searching: int = 0          # how many drops are still looked through
    found: int = 0
    done: int = 0
    name: str = ""
    shown: bool = False
    queue: copying.State | None = None

    def text(self):
        if self.queue:
            return self.queue.text()
        if self.searching and self.done == self.found or not self.found:
            return f"Looking for audiobooks… {self.found} found"
        return f"Reading {min(self.done + 1, self.found)} of {self.found}: {self.name}"


class _NoWheel(QComboBox):
    """So that scrolling by accident never chooses to replace the originals."""

    def wheelEvent(self, event):
        event.ignore()


class Window(QMainWindow):
    outside = None              # see _show_outside. Events can come before it is made.

    def __init__(self, store):
        super().__init__()
        self.setWindowTitle(TITLE)
        self.setAcceptDrops(True)
        self.store = settings.store = store
        note = settings.update(store)
        widgets.load = lambda name, usual: store.value(name, usual, int)
        widgets.save = store.setValue
        folder = Path(store.fileName()).parent
        self.sources = folder / "sources"
        lookup.Kept.folder, check_window.folder = folder / "lookup-cache", folder / "check-window"
        listen_dialog.folder, transcripts.folder = folder / "speech", folder / "transcripts"
        kept_pauses.folder, kept_heard.folder = folder / "pauses", folder / "heard"
        self.words_wrong = chapter_words.load(folder / "chapter words.json")
        pictures = Pictures(folder)         # one for both, because each knows what it uses
        self.edits, self.made, self.library = EditStore(folder, pictures), MadeStore(folder), Library(folder, pictures)
        self.tagged = TaggedStore(folder)
        self.written = WrittenStore(folder)
        self.offered, self.refused = [], set()      # see _look_in_library
        self.newly_read, self.just_seen, self.looking = [], [], Soon(self)
        self.arrived = []           # books that were read and are not in the list yet, see _book_read
        self.arriving = QTimer(self, singleShot=True, timeout=self._show_arrived)
        self.library_work = ThreadPoolExecutor(1)
        # What the window asks of the disk, each kind by itself.
        self.targets, self.starting, self.fetching = Soon(self), Soon(self), Soon(self)
        self.counting, self.remembered = Soon(self), None       # see _digits
        self.naming, self.renaming = Soon(self), False      # see _names_back
        self.renames, self.own_files, self.copying, self.new_places, self.rename_batch = {}, set(), {}, {}, None      # of the job, see _start_with
        self.places = {}            # row: engine.Place, as of the last look
        self.adding = None          # see Adding
        self.phone_jobs, self.phone_asking, self.phone_threads = [], False, []      # see _bring_over
        self.copies, self.copy_told, self.copied_to = copying.Queue(self._copies_changed), 0, None
        self.copy_reader = ThreadPoolExecutor(1)
        self.checking_copies = Soon(self)       # whether a folder can be used for copies
        if not store.contains("Adding/phone_folders"):      # everything in it counts as a copy, see _copy_of
            store.setValue("Adding/phone_folders", store.value("Adding/phone_folder", "", str))
        self.no_direct = False      # whether Windows has to copy files from the phone
        self.refreshing = False     # whether the answer about the targets came at once
        self.adding_soon = QTimer(self, singleShot=True, interval=500)      # shorter work is not shown at all
        self.adding_soon.timeout.connect(self._show_adding_now)
        self.loading_soon = QTimer(self, singleShot=True, interval=500)
        self.loading_soon.timeout.connect(self._say_loading)
        self.loading_said = ""
        self.exporting, self.taking = Work(self), Work(self)
        self.joins, self.list = JoinStore(folder), ListStore(folder)
        self.volumes = suggestions.Volumes(folder)
        self.look_again, self.remark_check = QTimer(self, singleShot=True, interval=700), 0
        self.remarks_shown = 0      # the number of the check whose remarks the list has
        self.look_again.timeout.connect(self._look_for_remarks)
        self.changing_view = False
        self.restoring, self.checking, self.checked = False, False, time.monotonic()
        self.unchecked, self.output_away, self.left_out = False, False, 0
        self.check_wanted = False
        self.saving = QTimer(self, singleShot=True, interval=1000)
        self.saving.timeout.connect(self._save_list)
        self.log_file = journal.Writer(open_log(folder))
        self.fields = settings.load_fields(self.store)
        self.model = BookModel()
        self.model.set_columns(settings.load_columns(self.store))
        self.model.edited.connect(lambda row: self._edited([row]))
        self.history, self.batch, self.just_added = History(self.model.rows, self._stepped), None, []
        for keys, redo in (("Ctrl+Z", False), ("Ctrl+Y", True), ("Ctrl+Shift+Z", True)):
            QShortcut(QKeySequence(keys), self, lambda redo=redo: self.undo(redo))
        for changed in (self.model.rowsInserted, self.model.modelReset):
            changed.connect(lambda *_: self.saving.start())
        for changed in (self.model.rowsRemoved, self.model.modelReset):
            changed.connect(self._forget_parts)
        self.job, self.tools = [], None
        self.updating, self.not_converted, self.no_edits, self.outcome = False, 0, 0, {}
        self.old_covers = {}        # row: what was in a file that is written again, see History
        self.grown = 0
        self.reading, self.running = 0, False
        self.stop, self.closing = threading.Event(), threading.Event()
        self.settings, _ = settings.load_encoders(self.store)

        self.signals = Signals(self)
        self.signals.book_read.connect(self._book_read)
        self.signals.read_failed.connect(self._read_failed)
        self.signals.reading_done.connect(self._reading_done)
        self.signals.progress.connect(self._heard_progress)
        # Every part of a book tells how far it is, twice a second. All of that together is enough a few times a second.
        self.looked_at = set()      # books of the job whose tags were compared or written
        self.heard, self.telling = {}, QTimer(self, singleShot=True, interval=150, timeout=self._tell_progress)
        self.signals.finished.connect(self._finished)
        self.signals.stage.connect(self._show_stage)
        self.signals.replaced.connect(self._replaced)
        self.signals.renamed.connect(self._renamed)
        self.signals.all_done.connect(self._all_done)
        self.signals.log.connect(self._log)
        self.signals.adding.connect(self._added_news)
        self.signals.sources_checked.connect(self._sources_checked)
        self.signals.list_loaded.connect(self._list_loaded)
        self.signals.files_checked.connect(self._files_checked)
        self.signals.remarks.connect(self._show_remarks)

        self.covers = Covers(lambda book: engine.read_cover(book, self.tools), self)
        self.covers.ready.connect(lambda _, image, about: self.info.show_cover(image, about))
        # Only the debug log says that it does not work, because nothing is lost by it.
        self.outside = RunProgress(self, TITLE, lambda text: self.debugging.is_set() and self._log(text))
        self._build()
        self._log(f"{NAME} {engine.VERSION}" + (f" newest ({NEWEST})" if NEWEST else ""))
        if note:
            self._log(note)
        if self.words_wrong:
            self._log(self.words_wrong)
        if moved := self.edits.moved:
            self._log(f"Moved {moved} cover{'' if moved == 1 else 's'} to {self.edits.covers}")
        lookup.log = self.signals.log.emit      # it is used from other threads
        journal.write = lambda text, debug, log=self.signals.log, on=self.debugging: (
            log.emit(text) if on.is_set() or not debug else None)
        self.output_said, self.saying_output = self.output.text(), QTimer(self, singleShot=True, interval=1500)
        self.saying_output.timeout.connect(self._say_output)
        self.source_states, self.source_remark, self.source_check = [], "", 0
        self.sources_window = None
        places = self._load_sources()
        self.lookup = Online(places, self.store.value("Lookup/source", "", str),
                             self.store.value("Lookup/store", "us", str),
                             lambda book: engine.read_cover(book, self.tools),
                             self.store.value("Lookup/browser", "", str), self.sources,
                             self._load_sources, set(self.store.value("Lookup/left_out", "", str).split("|")) - {""},
                             self._stored_texts(self._stored("rules")), self._stored_taste())
        self._find_ffmpeg()
        self._refresh()
        self._show_details()
        follow(self, color_boxes)       # when the theme changes

    @property
    def rows(self):
        return self.model.rows

    # ---- layout

    def _build(self):
        self.warning = QLabel()
        self.warning.setWordWrap(True)
        self.warning.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.check_again = QPushButton("Check again")
        self.check_again.clicked.connect(self._find_ffmpeg)
        self.warning_bar = QWidget()
        bar = QHBoxLayout(self.warning_bar)
        bar.addWidget(self.warning, 1)
        bar.addWidget(self.check_again)

        self.add_files = QPushButton("Add files…")
        self.add_folder = QPushButton("Add folder…")
        self.clear = QPushButton("Clear list")
        self.add_files.clicked.connect(self._choose_files)
        self.add_folder.clicked.connect(self._choose_folder)
        self.clear.clicked.connect(self._clear)
        self.check = QPushButton("Check all books…")
        self.check.clicked.connect(lambda: self.check_books())
        self.prepare_button = QPushButton("Prepare all books…")
        self.prepare_button.setToolTip(widgets.wrap("File names, online lookup, covers and chapters in one go"))
        self.prepare_button.clicked.connect(lambda: self.prepare())
        self.many = QPushButton()
        self.many.setMenu(QMenu(self.many))
        self.many.menu().aboutToShow.connect(self._fill_many_menu)
        for button, name in ((self.add_files, "add file"), (self.add_folder, "add folder"), (self.clear, "clear"),
                             (self.check, "check"), (self.prepare_button, "prepare"), (self.many, "tag")):
            give_icon(button, name)
        self.count = widgets.ShortLabel()
        self.as_table, self.as_series = QToolButton(), QToolButton()
        self.views = QButtonGroup(self)
        for button, name, about in ((self.as_table, "table", "Table"), (self.as_series, "series", "In groups")):
            button.setCheckable(True)
            button.setAutoRaise(True)
            button.setToolTip(widgets.wrap(about))
            button.setAccessibleName(about)
            give_icon(button, name)
            self.views.addButton(button)
        self.as_table.setChecked(True)
        self.series_options = QToolButton()
        self.series_options.setAutoRaise(True)
        self.series_options.setToolTip(widgets.wrap("Groups, order and details"))
        self.series_options.setAccessibleName("Groups, order and details")
        give_icon(self.series_options, "settings")
        self.series_options.hide()
        top = QHBoxLayout()
        for button in (self.add_files, self.add_folder, self.clear, self.prepare_button, self.many, self.check):
            top.addWidget(button)
        top.addStretch()
        top.addWidget(self.count)
        top.addSpacing(10)
        top.addWidget(self.series_options)
        top.addWidget(self.as_table)
        top.addWidget(self.as_series)

        self.known_before = Notice(FILL)
        self.known_before.clicked.connect(self._take_known)
        self.known_before.close_button.clicked.connect(self._refuse_known)
        self.change_copies = QPushButton("Change folder…")
        self.change_copies.clicked.connect(self._change_copies)
        self.only_copies = Notice("Open folder", self.change_copies)
        self.only_copies.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.only_copies.folder)))
        self.table = BookTable(self.model)
        if layout := settings.load_layout(self.store):
            self.table.restore_layout(layout)
        self.table.customize.connect(self.customize_columns)
        self.thumbs = Thumbs(lambda book: engine.read_cover(book, self.tools), self,
                             Path(self.store.fileName()).parent / "small-covers")
        self.table.show_covers(self.thumbs)
        self.series = SeriesView(self.table)
        self.thumbs.ready.connect(self.series.viewport().update)
        self.series.opened.connect(self.edit_tags)
        self.series.restore(settings.load_series_view(self.store))
        self.series.changed.connect(lambda: settings.save_series_view(self.store, self.series.state()))
        self.series_options.clicked.connect(lambda: widgets.open_menu(
            self.series.menu(), self.series_options.mapToGlobal(self.series_options.rect().bottomLeft())))
        self.table.selectionModel().selectionChanged.connect(self._selection_changed)
        self.table.doubleClicked.connect(lambda _: self.edit_tags())
        for view in (self.table, self.series):
            view.setContextMenuPolicy(Qt.CustomContextMenu)
            view.customContextMenuRequested.connect(
                lambda point, view=view: widgets.open_menu(self._book_menu(), view.viewport().mapToGlobal(point)))
            QShortcut(QKeySequence.Delete, view, self._remove_selected, context=Qt.WidgetShortcut)
        self.lists = QStackedWidget()
        self.lists.addWidget(self.table)
        self.lists.addWidget(self.series)

        self.info = BookInfo()
        self.info.about_copy = self._about_copy
        self.cover = self.info.cover
        self.cover_menu = CoverMenu(self.cover, lambda: self.table.selected_rows() and self._cover_menu())
        self.swap = QPushButton("Swap author and narrator")
        self.swap.clicked.connect(self.swap_author_and_narrator)
        self.info.description.edit.connect(lambda: self.edit_tags("DESCRIPTION"))
        self.info.extra.addWidget(self.swap, 0, Qt.AlignLeft)
        self.books = Splitter(Qt.Vertical, childrenCollapsible=False)
        self.books.addWidget(self.lists)
        self.books.addWidget(self.info)
        self.books.setStretchFactor(0, 1)
        self.lists.setMinimumSize(300, 110)

        self.output = QLineEdit()
        self.output.setPlaceholderText("Choose where the converted books go")
        folder = self.store.value("Conversion/output_folder", "", str)
        self.output.setText(str(Path(folder)) if folder else self._usual_output())
        self.output.textEdited.connect(self._remember_output)
        self.output.textChanged.connect(self._refresh)
        self.output.textChanged.connect(lambda: self.saying_output.start())
        self.browse, self.open_output = QPushButton("Select…"), QPushButton("Open")
        self.insert_place = PlacesButton(self.output, folders=True)
        self.browse.clicked.connect(self._choose_output)
        self.open_output.clicked.connect(self._open_output)
        give_icon(self.open_output, "folder")
        self.place = _NoWheel()
        for text, where in (("Output folder", engine.FOLDER), ("Next to the originals", engine.NEXT_TO),
                            ("Replace the originals", engine.REPLACE)):
            self.place.addItem(text, where)
        self.place.setAccessibleName("Save to")
        if self.store.value("Conversion/next_to_originals", False, bool):
            self.save_to(engine.NEXT_TO)
        self.place.currentIndexChanged.connect(self._place_changed)
        self.about_place = QLabel()     # instead of the folder, for the other two
        self.about_place.setForegroundRole(QPalette.PlaceholderText)
        saving = QHBoxLayout()
        saving.addWidget(self.place)
        saving.addWidget(self.output, 1)
        saving.addWidget(self.insert_place)
        saving.addWidget(self.browse)
        saving.addWidget(self.open_output)
        saving.addWidget(self.about_place, 1)
        self.result = PathValue()       # where the selected book goes
        self.result.setAccessibleName("Result")
        self.keep_folders = QCheckBox("Keep folder structure")
        self.keep_folders.setChecked(self.store.value("Conversion/keep_folders", False, bool))
        self.keep_folders.toggled.connect(
            lambda on: self.store.setValue("Conversion/keep_folders", on))
        self.keep_folders.toggled.connect(self._refresh)
        self.summary = Value()
        self.encoder_button = QPushButton("Encoder settings…")
        self.encoder_button.clicked.connect(self._edit_settings)
        give_icon(self.encoder_button, "settings")

        self.replace = QCheckBox("Allow overwriting")
        self.replace.toggled.connect(self._refresh)
        self.replace.setToolTip(widgets.wrap("Converts books again that are already converted. "
                                             "Otherwise they are skipped."))
        cores = engine.processors()
        self.processes = QSpinBox(minimum=1, maximum=cores,
                                  value=self.store.value("Conversion/processes", cores, int))
        self.processes.valueChanged.connect(
            lambda n: self.store.setValue("Conversion/processes", n))
        self.split = QCheckBox("Split books")
        self.split.setChecked(self.store.value("Conversion/split_books", True, bool))
        self.split.toggled.connect(
            lambda on: self.store.setValue("Conversion/split_books", on))
        self.split.setToolTip(widgets.wrap("Encodes several parts of a book at the same time, which "
                                           "is faster."))
        self.remove_done = QCheckBox("Remove finished books from the list")
        self.remove_done.setChecked(self.store.value("Conversion/remove_done", False, bool))
        self.remove_done.toggled.connect(
            lambda on: self.store.setValue("Conversion/remove_done", on))
        self.also_rename = QCheckBox("Rename files")
        self.also_rename.setChecked(self.store.value("Names/rename", False, bool))
        self.also_rename.toggled.connect(lambda on: self.store.setValue("Names/rename", on))
        self.also_rename.setToolTip(widgets.wrap("Gives files a name from their tags. This is for new files, and with Update files also for "
                                                 "those that are there already. Originals only get other names with "
                                                 "Replace the originals, and you see those first."))
        self.names = _NoWheel(editable=True)
        self.names.setAccessibleName("Pattern for the names of the files")
        self.names.addItems(naming.FILE_NAMES)
        self.names.setCurrentText(self.store.value("Names/pattern", "", str) or naming.FILE_NAMES[0])
        self.names.setMinimumContentsLength(20)
        self.names.setMaximumWidth(460)
        self.names.lineEdit().editingFinished.connect(self._say_names)
        self.names_said = self.names.currentText()
        self.insert_name = PlacesButton(self.names.lineEdit())
        for widget in (self.names, self.insert_name):
            policy = widget.sizePolicy()
            policy.setRetainSizeWhenHidden(True)        # so that nothing below it moves
            widget.setSizePolicy(policy)
            if not self.also_rename.isChecked():
                widget.hide()
            self.also_rename.toggled.connect(widget.setVisible)
        self.names.editTextChanged.connect(self._names_changed)
        self.also_rename.toggled.connect(self._refresh)
        naming_line = QHBoxLayout()
        naming_line.addWidget(self.also_rename)
        naming_line.addWidget(self.names, 1)
        naming_line.addWidget(self.insert_name)
        naming_line.addStretch()
        for box in (self.keep_folders, self.replace, self.split, self.remove_done, self.also_rename):
            box.toggled.connect(lambda on, box=box: journal.say(f"{box.text()}: {'on' if on else 'off'}"))
        self.processes.valueChanged.connect(lambda n: journal.say(f"At once: {n}", True))
        options = QHBoxLayout()
        for box in (self.keep_folders, self.replace, self.remove_done):
            options.addWidget(box)
            options.addSpacing(20)
        options.addStretch()
        self.processes_label = QLabel()
        self.split.toggled.connect(self._name_processes)
        self._name_processes(self.split.isChecked())
        encoder = QHBoxLayout()
        encoder.addWidget(self.summary, 1)
        encoder.addWidget(self.split)
        encoder.addSpacing(20)
        encoder.addWidget(self.processes_label)
        encoder.addWidget(self.processes)
        encoder.addSpacing(20)
        encoder.addWidget(self.encoder_button)

        # For everything together. Each book has its own bar in the list. Without work, there is none.
        self.left = BottomLine()
        self.total, self.total_percent, self.cancel_adding = self.left.bar, self.left.percent, self.left.cancel
        self.cancel_adding.setToolTip(widgets.wrap("Books that were read already stay in the list."))
        self.cancel_adding.clicked.connect(self._cancel_adding)
        self.cancel_adding.hide()
        self.start_button = QPushButton("Convert all")
        self.start_button.clicked.connect(self._start_or_stop)
        self.selected_button = QPushButton("Convert selected")
        self.selected_button.clicked.connect(self.convert_selected)
        self.update_button = QPushButton("Update files")
        self.update_button.clicked.connect(lambda: self.update_tags())
        for button, name in ((self.start_button, "start"), (self.selected_button, "start"),
                             (self.update_button, "tag")):
            give_icon(button, name)
        self.puzzle = SourcesButton()
        self.puzzle.clicked.connect(lambda: self.show_sources())
        self.theme = ThemeButton(self.store)

        self.log_button = QToolButton(text="Log", checkable=True, autoRaise=True)
        self.log_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.log_button.setArrowType(Qt.RightArrow)
        self.log_button.toggled.connect(self._show_log)
        self.log = widgets.LogView(readOnly=True, maximumBlockCount=5000)
        self.log.setLineWrapMode(widgets.LogView.NoWrap)
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.log.setMinimumHeight(60)
        self.debug, self.debugging = QCheckBox("Debug log"), threading.Event()
        self.debug.toggled.connect(self._switch_debugging)
        self.debug.setChecked(self.store.value("Log/detailed", False, bool))
        self.remembered_books = QPushButton("Remembered books…")
        self.remembered_books.setToolTip(widgets.wrap("Everything that the app knows of books that you added before, to search in it or to "
                                              "forget some of it"))
        self.remembered_books.clicked.connect(self.show_remembered)
        self.log_open = QPushButton("Open log file")
        self.log_open.clicked.connect(self._open_log_file)
        self.log_panel = QWidget()
        below = QHBoxLayout()
        below.addWidget(self.debug)
        below.addStretch()
        below.addWidget(self.remembered_books)
        below.addWidget(self.log_open)
        panel = QVBoxLayout(self.log_panel)
        panel.addWidget(self.log, 1)
        panel.addLayout(below)
        self.log_panel.hide()

        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        # First the folder, then the name, and then what both of them give.
        result = QHBoxLayout()
        result.addWidget(self.result)
        for row, (text, line) in enumerate((
                ("Save to:", saving), ("", options), ("", naming_line), ("Result:", result), ("Encoder:", encoder))):
            grid.addWidget(QLabel(text), row, 0)
            grid.addLayout(line, row, 1)
        buttons = QHBoxLayout()
        for widget in (self.log_button, self.theme, self.puzzle):
            buttons.addWidget(widget)
        self.arrows = UndoButtons(self.history.list, up=True)
        self.arrows.asked.connect(self.undo)
        buttons.addWidget(self.arrows, 1)
        # All of one size, and with room for the number of books, so that nothing moves.
        widest = QPushButton("Convert selected (999)").sizeHint().width() + 8
        for button in (self.update_button, self.selected_button, self.start_button):
            button.setFixedWidth(widest)
            buttons.addWidget(button)

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.addWidget(self.warning_bar)
        layout.addLayout(top)
        layout.addWidget(self.known_before)
        layout.addWidget(self.only_copies)
        layout.addWidget(self.books, 1)
        layout.addLayout(grid)
        layout.addWidget(self.left)
        layout.addLayout(buttons)
        self._show_place()          # not before these parts are in the window, or they would be windows for a moment
        # The line above the log can be dragged.
        self.splitter = QSplitter(Qt.Vertical, childrenCollapsible=False)
        self.splitter.addWidget(body)
        self.splitter.addWidget(self.log_panel)
        self.splitter.setStretchFactor(0, 1)
        self.setCentralWidget(self.splitter)
        self.start_maximized = settings.restore_place(self)
        self.info_height = self.store.value("Window/book_height", 250, int)
        self.books.setSizes([max(200, self.height() - self.info_height - 200), self.info_height])
        self.info.collapsed.connect(self._collapsed)
        if self.store.value("Window/book_collapsed", False, bool):
            self.info.collapse(True)
        self.info_width = self.store.value("Window/book_width", 320, int)
        self.views.buttonToggled.connect(lambda button, on: on and self.show_series(button is self.as_series))
        if self.store.value("Window/view", "table", str) == "series":
            self.as_series.setChecked(True)
        self.log_height = max(100, self.store.value("Window/log_height", 220, int))

    def show_series(self, on):
        """Show the books in groups by series, with the details beside them, or as the table."""
        if on == (self.lists.currentWidget() is self.series):
            return
        self.store.setValue("Window/view", "series" if on else "table")
        if on:
            self.info_height = self.info.open_height if self.info.is_collapsed else self.info.height()
            self.info_closed = self.info.is_collapsed
            if self.info_closed:
                self.changing_view = True       # it is only open while this view is shown
                self.info.collapse(False)
                self.changing_view = False
        else:
            self.info_width = self.info.width()
        focused = self.lists.currentWidget().hasFocus()
        self.lists.setCurrentIndex(int(on))
        self.series_options.setVisible(on)
        self.info.stand(on)
        self.books.setOrientation(Qt.Horizontal if on else Qt.Vertical)
        QApplication.sendPostedEvents(None, QEvent.LayoutRequest)
        # sizes() still has those of the other direction here.
        whole = (self.books.width() if on else self.books.height()) - self.books.handleWidth()
        info = self.info_width if on else self.info_height
        self.books.setSizes([max(1, whole - info), info])
        if on:
            self.info.splitter.setSizes([700, 300])
        elif self.info_closed:
            self.info.collapse(True)
        if focused:
            self.lists.currentWidget().setFocus()
        rows = self.table.selected_rows()
        if rows and not (on and self.series.is_folded(rows[0])):
            self.show_row(rows[0])
            self.table.select_rows(rows)        # show_row leaves only the first one

    def show_row(self, row):
        """Select a book and scroll to it, in the view that is shown."""
        self.table.show_row(row)
        if self.lists.currentWidget() is self.series:
            self.series.show_row(row)

    def ordered_rows(self):
        """All books in the order of the view that is shown."""
        return (self.series if self.as_series.isChecked() else self.table).ordered_rows()

    def _collapsed(self, on):
        """The list gets the height of the details, and gives it back when they are shown again."""
        if self.changing_view:
            return
        whole = sum(self.books.sizes())
        if on:
            if self.isVisible():
                self.info_height = self.info.open_height
            info = self.info.maximumHeight()
        else:
            info = self.info_height
        # The splitter still has to hear about the other limits of the section.
        QApplication.sendPostedEvents(None, QEvent.LayoutRequest)
        self.books.setSizes([whole - info, info])
        self.books.handle(1).setEnabled(not on)
        self.store.setValue("Window/book_collapsed", on)

    # ---- settings and ffmpeg

    def _edit_settings(self):
        rows = self.table.selected_rows() or self.rows

        def size(chosen):
            if not rows:
                return ""
            old = sum(row.book.size for row in rows)
            new = sum(self._estimate(row, chosen) for row in rows)
            which = ("the whole list" if len(rows) == len(self.rows) and len(rows) > 1 else
                     "the selected book" if len(rows) == 1 else f"{len(rows)} selected books")
            return f"{size_text(old)} to about {size_text(new)} for {which}"

        dialog = EncoderDialog(self.settings, self, size, settings.load_encoders(self.store)[1])
        if dialog.exec():
            self.settings = dialog.settings()
            settings.save_encoders(self.store, self.settings, dialog.opus(), dialog.aac())
            journal.say(f"Encoder: {self.settings.summary()}")
            self._show_place()
            self._refresh()

    def _find_ffmpeg(self):
        try:
            self.tools = engine.find_tools()
            self.warning_bar.hide()
            self._log(f"Using ffmpeg {self.tools.version}: {self.tools.ffmpeg}")
        except (engine.ConversionError, OSError) as error:
            self.tools = None
            self.warning.setText(f"{error} CONTRIBUTING.md says how to get it.")
            self.warning_bar.show()
        self._refresh()

    # ---- adding and removing books

    def dragEnterEvent(self, event):
        """Windows only says here what kinds of data there are, without looking at a file."""
        what = event.mimeData()
        if not self.tools or self.running:
            return
        if what.hasUrls():
            event.acceptProposedAction()
        elif what.hasFormat(phone.FORMAT) or what.hasFormat(phone.VIRTUAL):
            self._take_copy(event)

    @staticmethod
    def _take_copy(event):
        """Never as moving, because then the program that it came from may remove its files."""
        event.setDropAction(Qt.CopyAction)
        event.accept()

    def dropEvent(self, event):
        # Before the urls, because Windows could copy whole files to make those.
        what = event.mimeData()
        ids = bytes(what.data(phone.FORMAT)) if sys.platform == "win32" and what.hasFormat(phone.FORMAT) else b""
        if ids and not self.no_direct and phone.is_away(ids):
            self._take_copy(event)
            QTimer.singleShot(0, self, lambda: self._from_phone(ids))       # the other program does not wait for it
            return
        if not any(url.isLocalFile() for url in what.urls()) and what.hasFormat(phone.VIRTUAL):
            self._take_copy(event)
            QTimer.singleShot(0, self, lambda: MessageBox.information(
                self, NAME, "Windows gives no direct access to these files. Copy them to this computer first."))
            return
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        event.acceptProposedAction()
        self.add_paths(paths)

    # ---- from a phone, or from the folder for temporary files

    def _from_phone(self, ids):
        self._bring_over(copying.Drop(lambda go_on: phone.look(ids, go_on), phone.count(ids), lambda: phone.names(ids), True,
                                      phone.connected))

    def _bring_over(self, drop):
        """Copies books to the folder for that, which is asked for once, and adds each of them when its copy is there."""
        self._begin_adding()
        self.copies.expect(drop, drop.count)
        self.phone_jobs.append(drop)
        stop, say = self.adding.stop, self.signals.adding.emit

        def go_on():
            if stop.is_set() or self.closing.is_set():
                raise engine.Cancelled()

        def kept(group, entry, path):
            if path:
                say("kept", (drop, path))
            self._then_read(self._read_copied, drop, group, entry, path)

        def copy_all():
            try:
                drop.run(self.copies, go_on, kept)
            except Exception as error:      # Windows can answer anything
                journal.say(traceback.format_exc(), True)
                drop.problems.append(str(error) or type(error).__name__)
            self._then_read(say, "copied", drop)        # after the last book
        self.phone_threads = [thread for thread in self.phone_threads if thread.is_alive()]
        self.phone_threads.append(threading.Thread(target=copy_all, daemon=True))
        self.phone_threads[-1].start()
        saved, places = self.store.value("Adding/phone_folder", "", str), self._usual_places()

        def work():
            there = bool(saved) and Path(saved).is_dir()
            self.signals.adding.emit("phone_folder", (saved if there else "", "" if there else phone.proposal(places)))
        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _usual_places():
        """Where the folder for copied books can be, the best one first."""
        return [QStandardPaths.writableLocation(place) for place in (
            QStandardPaths.DesktopLocation, QStandardPaths.DocumentsLocation, QStandardPaths.HomeLocation)]

    def _phone_folder_known(self, folder, place):
        if self.phone_asking:
            return              # the answer counts for this one too
        if not folder and self.phone_jobs:
            self.phone_asking = True
            folder = self._ask_phone_folder(str(Path(place) / "Copied books"), all(drop.direct for drop in self.phone_jobs))
            if folder:
                self._use_for_copies(folder)
                return
            self.phone_asking = False
        self._copy_waiting(folder)

    def _use_for_copies(self, folder):
        """From now on. Copies from before stay where they are."""
        folder = str(Path(folder))

        def then(problem, error):
            nonlocal folder
            self.phone_asking = False
            if problem := problem or str(error or ""):
                MessageBox.warning(self, NAME, f"{problem}\n\nNothing was changed. Please choose another folder.")
                folder = ""
            else:
                self.store.setValue("Adding/phone_folder", folder)
                journal.say(f"Copied books go to {folder}")
                if not self.phone_jobs:
                    self.left.setText(f"New copies go to {folder}. Those from before stay where they are.")
            self._copy_waiting(folder)
        self.checking_copies.ask(lambda: phone.why_not(folder), then)

    def _copies_folder(self):
        folder = self.store.value("Adding/phone_folder", "", str)
        return str(Path(folder)) if folder else ""

    def _change_copies(self):
        folder = QFileDialog.getExistingDirectory(self, "Where should copied books go?", self._copies_folder())
        if not folder or str(Path(folder)) == self._copies_folder():
            return
        if phone.is_synchronized(folder) and MessageBox.question(
                self, NAME, f"{UPLOADED} Use it anyway?", MessageBox.Yes | MessageBox.No, MessageBox.No) != MessageBox.Yes:
            return
        self._use_for_copies(folder)

    def _copy_waiting(self, folder):
        """The books that waited for a folder."""
        drops, self.phone_jobs = self.phone_jobs, []
        for drop in drops:
            drop.folder = str(Path(folder)) if folder else ""
            if folder:
                journal.say(f"Copying to {drop.folder}")
            drop.known.set()

    def _note(self, name, *paths):
        """Adds paths to a list in the settings."""
        there = self.store.value(name, "", str).split("|")
        self.store.setValue(name, "|".join(dict.fromkeys(filter(None, [*there, *map(str, paths)]))))

    def _ask_phone_folder(self, usual, direct):
        box = MessageBox(MessageBox.Question, NAME, ("The app cannot change files on a phone or media device. " if direct else
                         f"These files come from a {PHONE[False]}, and the app cannot change them there. ")
                         + "It works on a copy on this computer.\n\n"
                         f"Copy them to {usual}?" + (f" {UPLOADED}" if phone.is_synchronized(usual) else "")
                         + "\n\nLater ones go to the same folder. You can change this later, after adding books from there.",
                         MessageBox.Cancel, self)
        here, other = box.addButton("Copy", MessageBox.AcceptRole), box.addButton("Another folder…", MessageBox.ActionRole)
        box.setDefaultButton(here)
        box.exec()
        if box.clickedButton() is other:
            folder = QFileDialog.getExistingDirectory(self, "Where to copy the files to")
            # It asks again, because the question also says what that means.
            return self._ask_phone_folder(str(Path(folder)), direct) if folder and phone.is_synchronized(folder) else folder
        return usual if box.clickedButton() is here else ""

    def _copies_changed(self, progress):
        """From any thread."""
        now = time.monotonic()
        if not progress or now - self.copy_told > 0.1:
            self.copy_told = now
            self.signals.adding.emit("copying", None)

    def _then_read(self, job, *about):
        """One after the other, while the next file is copied already."""
        try:
            self.copy_reader.submit(job, *about)
        except RuntimeError:
            pass                # the window was closed

    def _read_copied(self, drop, group, entry, path):
        """In a thread. The files of a folder that could be one book wait for each other."""
        say, tools = self.signals.adding.emit, self.tools.until(self.closing)
        group.looked += 1
        last = group.looked == len(group.entries)
        if path:
            group.paths.append(path)
        if drop.moves:
            if last and not group.broken:
                self._read_moved(drop.moves[group.same], group.paths, tools)
            return
        if path and path.suffix.lower() in engine.EXTENSIONS:
            say("found", 1)
            say("file", path.name)
            try:
                book = engine.read_book(path, tools)
                if self.joins.waits(book):
                    group.read.append(book)
                else:
                    self.signals.book_read.emit(book)
            except engine.Cancelled:
                return
            except Exception as error:
                group.broken = True
                self.signals.read_failed.emit(path.name, str(error))
            finally:
                say("read", None)
        if group.broken and group.read:
            self.copies.skip(*group.entries)        # as in Drop, which can be further already
        elif last:
            for book in self.joins.arrange(group.read):
                self.signals.book_read.emit(book)

    def _kept(self, drop, path):
        """This copy is complete."""
        self._note("Adding/copies", path)
        self.copied_to = drop.folder, drop.direct and (not self.copied_to or self.copied_to[1])
        if drop.direct:
            self._note("Adding/direct_copies", path)
        journal.say(f"Copied {path}")
        output = self.output.text().strip()
        if not output or phone.looks_temporary(output):
            if output:
                self._log(f"The output folder {output} was in the folder for temporary files, so another one is used now. "
                          "Books that were converted there can disappear.")
            self.output.setText(self._usual_output())
        drop.kept = True

    def _phone_copied(self, drop):
        """Nothing more comes from this drop."""
        if drop.problems:
            more = [f"and {len(drop.problems) - 3} more"] if len(drop.problems) > 3 else []
            problem = "\n".join(drop.problems[:3] + more)
            if drop.direct and phone.GONE in problem and not drop.kept:
                self.no_direct = True
                problem += "\n\nYou can drop it again. Windows then copies it first, and the app uses that copy."
            journal.say(f"Not everything could be copied: {problem}")
            MessageBox.warning(self, NAME, f"Not everything could be copied, so it was left out.\n\n{problem}")
        stopped = bool(self.adding) and self.adding.stop.is_set()
        if drop.known.is_set() and not drop.folder:
            journal.say("The files were not copied to this computer, because no folder was chosen")
            self.left.setText("Nothing was copied to this computer.")
        self._reading_done(drop.saw or bool(drop.problems) or stopped)

    def _held(self, found, gone):
        """Temporary files that were dropped, see phone.hold()."""
        if gone:
            self._read_failed(journal.listed(gone, 3), "It was in the folder for temporary files, and is gone already. Copy it "
                                                       "to this computer yourself, and add it from there.")
        if found:
            self._bring_over(copying.Drop(lambda _: found))

    def _move_books(self, held):
        """Books in the list that are temporary files, from before the app copied those. held has them with their Found."""
        numbers = {id(one): number for number, (_, found) in enumerate(held) for one in found}
        self._bring_over(copying.Drop(lambda _: [one for _, found in held for one in found],
                                      same=lambda one: numbers[id(one)], moves=[book for book, _ in held]))

    def _read_moved(self, book, paths, tools):
        files = book.files or [book]
        try:
            new = [engine.read_book(path, tools, file.subfolder) for path, file in zip(paths, files)]
            self.signals.adding.emit("moved", (book, joining.join(new, book.chapters_from) if book.files else new[0]))
        except engine.Cancelled:
            pass
        except Exception as error:
            self.signals.read_failed.emit(book.path.name, str(error))

    def _book_moved(self, old, new):
        """Everything that is known about it goes along."""
        self._show_arrived()
        places = dict(zip(old.originals, new.originals))
        row = next((row for row in self.rows if row.book.originals == old.originals), None)
        target, copied = self.made.target(old), self.tagged.target(old)
        self.edits.move(old, new)
        self._remember_joins(self.joins.move, places)
        self._in_library(lambda: self.library.move(places))
        if target:
            self.made.remember(new, target)
        if copied:
            self.tagged.remember(new, copied)
        self.just_seen += self._saw([new])      # with its edits
        journal.say(f"{old.path} is now {new.path}")
        if row:
            row.use(new)
            self.history.settled(row)
            self._mark(row, [])
        self.thumbs.forget()
        self.covers.forget()
        self.saving.start()
        self._refresh()
        self._show_details()

    @staticmethod
    def _only_copies(folder, direct):
        return (("The app cannot change files on the phone or media device." if direct else
                 f"These files came from a {PHONE[False]}, and the app cannot change them there.")
                + f" You work on copies in {folder}. Copy them back when you are done.")

    def _copy_of(self, book):
        """(folder, whether it is from a phone or media device for sure) of a book that was copied from there, or nothing."""
        def noted(name):
            return list(filter(None, self.store.value(name, "", str).split("|")))

        def is_in(name):
            return path in map(os.path.normcase, noted(name))
        path = os.path.normcase(book.originals[0])
        # Before each copy was remembered, all books in the folder for them were copies.
        folder = next((folder for folder in noted("Adding/phone_folders") if phone.is_in(path, folder)), None)
        if not folder and is_in("Adding/copies"):
            folder = next((one for one in [self._copies_folder()] if one and phone.is_in(path, one)), book.originals[0].parent)
        return folder and (str(Path(folder)), is_in("Adding/direct_copies"))

    def _about_copy(self, book):
        """What the details say at File, and its tooltip."""
        found = self._copy_of(book)
        return found and (f"Copy from a {PHONE[found[1]]}", self._only_copies(*found))

    def _choose_files(self):
        pattern = " ".join("*" + e for e in sorted(engine.EXTENSIONS))
        paths, _ = QFileDialog.getOpenFileNames(self, "Add audiobooks", "",
                                                f"Audiobooks ({pattern})")
        self.add_paths(paths)

    def _choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Add a folder of audiobooks")
        self.add_paths([folder] if folder else [])

    def add_paths(self, paths, kept=False):
        """Nothing here asks the disk, because the files can be on a slow drive. kept says that they are in a folder that
        stays."""
        if not paths or not self.tools:
            return
        if not self.output.text().strip():
            self.output.setText(self._usual_output())
        self._begin_adding()
        self.adding.searching += 1
        journal.say(f"Reading {journal.listed(paths, 5)}", True)
        output, known, tools, stop = self.output.text().strip(), self._originals(), self.tools, self.adding.stop
        held = threading.Event()

        def work():
            rest, say = paths, self.signals.adding.emit
            try:
                if not kept:
                    rest, found, gone = phone.hold(paths)
                    if found or gone:
                        say("held", (found, gone))
            except Exception as error:
                rest = []
                self.signals.read_failed.emit(Path(paths[0]).name, str(error))
            finally:
                held.set()
            if rest:
                self._read(rest, output, known, tools, stop)
            else:
                say("searched", None)
                self.signals.reading_done.emit(1)
        threading.Thread(target=work, daemon=True).start()
        if not kept and any(map(phone.looks_temporary, paths)):
            held.wait(0.08)     # the other program can delete them as soon as the drop has ended

    def _begin_adding(self):
        """Until _reading_done, which is called once for each of these."""
        if not self.reading:
            self.batch = object()       # what is added until everything is read is one step
        if not self.adding:
            self.adding = Adding()
            self.adding_soon.start()
        elif self.adding.stop.is_set():
            self.adding.stop = threading.Event()        # what is stopped has the one before
        self.reading += 1
        self._refresh()

    def _added_news(self, kind, value):
        """What the threads that read files say."""
        adding = self.adding
        if not adding:
            return
        if kind == "copying":
            pass                # _show_adding asks the queue
        elif kind == "kept":
            self._kept(*value)
        elif kind == "moved":
            self._book_moved(*value)
        elif kind == "phone_folder":
            self._phone_folder_known(*value)
        elif kind == "held":
            self._held(*value)
        elif kind == "copied":
            self._phone_copied(value)
        elif kind == "found":
            adding.found += value
        elif kind == "searched":
            adding.searching -= 1
        elif kind == "file":
            adding.name = value
        elif kind == "read":
            adding.done += 1
        self._show_adding()

    def _show_adding_now(self):
        if self.adding and self.reading:
            self.adding.shown = True
            self._show_adding()
            self._refresh(look=False)

    def _show_adding(self):
        if self.adding and self.adding.shown and not self.adding.stop.is_set():
            state = self.adding.queue = self.copies.state()
            self.left.setText(self.adding.text(), state.everything() if state else "")
            if state:               # of this file, because a sum would go back at every drop
                self.left.show_parts([(state.entry.done, state.entry.size or 1 << 60)], bool(state.entry.size))
            else:                   # the text has the numbers already
                self.left.show_parts([(self.adding.done, self.adding.found or 1)], False)
            self.cancel_adding.show()

    def _cancel_adding(self):
        state = self.copies.state()
        if self.adding and state and state.waiting:
            menu = QMenu(self)
            menu.addAction("Skip this one", lambda: self.copies.skip(state.entry))
            menu.addAction("Stop all", self._stop_adding)
            widgets.open_menu(menu, self.cancel_adding.mapToGlobal(self.cancel_adding.rect().bottomLeft()))
        else:
            self._stop_adding()

    def _stop_adding(self):
        if self.adding:
            self.adding.stop.set()
            self.cancel_adding.hide()
            self.left.setText("Stopping…")

    def _adding_ended(self):
        """All drops were read. Says what came of it, and gives the line back."""
        adding, self.adding = self.adding, None
        self.adding_soon.stop()
        if not adding:
            return
        took = f"{time.monotonic() - adding.began:.1f} s"
        if self.just_added:
            journal.say(f"Added {journal.books(len(self.just_added))}: "
                        + journal.listed([book.title or book.path.stem for book in self.just_added]) + f", in {took}")
        else:
            journal.say(f"Added nothing. Looked at {adding.found} audiobook{'' if adding.found == 1 else 's'} in {took}")
        if adding.stop.is_set():
            self.left.setText(f"Cancelled. {journal.books(len(self.just_added)).capitalize()} "
                              f"{'was' if len(self.just_added) == 1 else 'were'} added.")
            journal.say("Adding was cancelled")
        elif adding.shown:
            self.left.setText("")
        self.cancel_adding.hide()
        if adding.shown:
            self.left.show_parts([])

    def _originals(self):
        return {engine.real(path) for row in self.rows for path in row.book.originals}

    def _read(self, paths, output, known, tools, stop):
        """In a thread of its own. Every step in here can take long on a slow drive."""
        found, folder, waiting, counted, one_by_one = 0, None, [], 0, threading.Lock()
        say, tools = self.signals.adding.emit, tools.until(stop)

        def show():
            """The files of a folder that could be one book are shown once all of them are known."""
            for book in self.joins.arrange(waiting):
                self.signals.book_read.emit(book)
            waiting.clear()

        def tell(count):
            nonlocal counted
            if count > counted:
                say("found", count - counted)
                counted = count
            tools.go_on()

        def read(entry):
            """The book, the seconds and what took most of them. None if it is in the list already."""
            path, subfolder = entry
            tools.go_on()
            began, took = time.monotonic(), {}
            place = engine.real(path)
            with one_by_one:
                if place in known:
                    return None
                known.add(place)
            took["its place"] = time.monotonic() - began
            book = engine.read_book(path, tools, subfolder, took)
            return book, time.monotonic() - began, max(took, key=took.get)
        books, searched = [], False
        try:
            books = engine.find_books(paths, naming.OutputFolder(output).root, tell,
                                      lambda path: self.made.is_beside(path) or self.tagged.is_of(path))
            say("searched", None)
            searched = True
            # Most of the time goes into starting ffprobe, so several files at once are a lot faster.
            for (path, _), reading in zip(books, ahead(read, books, min(4, engine.processors()))):
                if path.parent != folder:
                    show()
                    folder = path.parent
                if self.closing.is_set():
                    return
                tools.go_on()
                say("file", path.name)
                found += 1
                try:
                    if not (answer := reading.result()):
                        continue
                except engine.Cancelled:
                    raise
                except Exception as error:
                    self.signals.read_failed.emit(path.name, str(error))
                    continue
                finally:
                    say("read", None)
                book, seconds, longest = answer
                journal.say(f"Read {path.name} in {seconds:.2f} s, most of it for {longest}", True)
                if self.joins.waits(book):
                    waiting.append(book)
                else:
                    self.signals.book_read.emit(book)
            show()
        except engine.Cancelled:
            found = max(found, 1)       # a part of a book in several files is not shown as if it were all of it
        except Exception as error:      # such as a drive that was taken out
            self.signals.read_failed.emit(Path(paths[0]).name, str(error))
            found = max(found, 1)
        if not searched:
            say("searched", None)
        self.signals.reading_done.emit(found)

    def _book_read(self, book):
        """The first one is shown at once, and the next ones in groups. Showing a book looks at the whole list, so with
        hundreds of them the window would stand still."""
        self.arrived.append(book)
        if not self.arriving.isActive():
            self._show_arrived()

    def _show_arrived(self):
        books, self.arrived = self.arrived, []
        if not books:
            return
        began, known, was_empty = time.monotonic(), self._originals(), not self.rows
        rows = []
        for book in books:
            # Two quick drops of the same folder are read at the same time.
            places = {engine.real(path) for path in book.originals}
            if not known & places:
                known |= places
                rows.append(Row(book))
        if rows:
            books = [row.book for row in rows]
            self.just_seen += self._saw(books)
            for row in rows:
                self.model.add(row)
                self.history.added(row, self.batch)     # it takes the place of the last row
            self.newly_read += books
            self.just_added += books
            self._refresh()
            if was_empty:
                self.table.selectRow(0)
        # A long list takes longer to show, and the window needs most of the time for itself.
        self.arriving.start(max(200, round(5000 * (time.monotonic() - began))))

    def _read_failed(self, name, error):
        journal.say(f"{name} could not be read: {error}")
        MessageBox.warning(self, NAME, f"{name} could not be read, so it was left out.\n\n{error}")

    # ---- the list of the last time, and files that are gone

    def restore_list(self):
        """Show the books of the last time at once, and then look whether their files are there."""
        self.restoring = self.unchecked = True
        self.loading_soon.start()
        self.reading += 1
        self._refresh()

        def work():
            books, bad = self.list.load()
            held = [(book, found) for book in books if (found := phone.hold_book(book))] if self.tools else []
            if not self.closing.is_set():
                self.signals.list_loaded.emit(books, bad, held)
        threading.Thread(target=work, daemon=True).start()

    def _list_loaded(self, books, bad, held=()):
        known = self._originals()
        books = [book for book in books if not known & {engine.real(path) for path in book.originals}]
        self._remember_seen(self._saw(books))
        rows = list(map(Row, books))
        self._keep_in_library(books, new_only=True)
        self.restoring = False
        self.model.add(*rows)
        self.saving.start()
        self.reading -= 1
        if not held and phone.looks_temporary(self.output.text().strip() or "."):
            self._log(f"The output folder {self.output.text()} was in the folder for temporary files, so another one is used now")
            self.output.setText(self._usual_output())
        if bad:
            self._log("A part of the last list of books could not be read." if books
                      else "The last list of books could not be read.")
        self._refresh()
        if rows and not self.table.selected_rows():
            self.table.selectRow(0)
        if self.rows:
            self.check_files(True)
        else:
            self.unchecked = False
            self.thumbs.tidy([])
        self._say_loading()
        self._clean_up()
        if held:
            self._move_books(held)

    def _clean_up(self):
        """Now that the books in the list are known."""
        folder, tools, targets = Path(self.store.fileName()).parent, self.tools, dict(self.made.targets)
        listed = {EditStore.key(row.book) for row in self.rows}
        self._in_library(lambda: clean_up.run(
            folder, self.edits, self.library, targets, listed,
            lambda path: engine.read_cover(engine.read_book(Path(path), tools), tools) if tools else None, self.closing.is_set))

    def _say_loading(self):
        """At the start, if it takes long."""
        if self.loading_soon.isActive() and self.unchecked:
            return
        self.loading_soon.stop()
        text = "Loading the list…" if self.restoring else "Looking whether the books are still there…" if self.unchecked else ""
        if text and not self.left.text() or self.loading_said and self.left.text() == self.loading_said:
            self.left.setText(text)
            self.loading_said = text

    def _save_list(self):
        self.saving.stop()
        if self.restoring:
            return              # the list is not there yet
        try:
            self.list.save([row.book for row in self.rows])
        except OSError as error:
            self._log(f"books.json could not be written: {error}")

    def check_files(self, first=False):
        """Look in the background which books are gone or back again.

        The first time, books whose files have changed since the last start are also read again.
        """
        self.check_wanted = self.checking       # it may have passed the file that is gone now
        if self.checking or self.restoring or self.running or not self.rows:
            return
        rows, tools = [(row, row.book, row.status) for row in self.rows], self.tools
        self.checking = True
        output = self.output.text().strip()
        if first:
            self.reading += 1
            self._refresh()

        def work():
            found, drives = [], {}
            for row, book, status in rows:
                if self.closing.is_set():
                    return
                gone, changed = book_list.look(book, drives)
                new = None
                if changed and not gone and tools and (first or status == MISSING):
                    try:
                        new = book_list.read_again(book, tools)
                    except Exception as error:
                        self.signals.log.emit(f"{book.path.name} could not be read again: {error}")
                found.append((row, book, gone, new))
            away = bool(output) and not book_list.is_connected(Path(output), drives)
            if not self.closing.is_set():
                self.signals.files_checked.emit((first, found, away))
        threading.Thread(target=work, daemon=True).start()

    def _files_checked(self, result):
        if QApplication.activeModalWidget():
            # It may be about one of these books.
            QTimer.singleShot(300, self, lambda: self._files_checked(result))
            return
        first, found, away = result
        self.checking, self.checked = False, time.monotonic()
        self.reading -= first
        rows, different = set(self.rows), away != self.output_away
        self.output_away = away
        self.unchecked = self.unchecked and not first
        self._say_loading()
        for row, book, gone, new in found:
            if row not in rows or row.book is not book or self.running:
                continue        # it was removed, or is something else now
            if new:
                self.edits.apply(new)
                row.use(new)
                different = True
                self.saving.start()
            different |= self._mark(row, gone)
        if different:
            self.thumbs.forget()
            self.covers.forget()        # one that could not be read is there again
        if different or first:
            self._refresh()
            self._show_details()
        if first:
            self.thumbs.tidy(row.book for row in self.rows)
        if self.check_wanted:
            self.check_files()
        if first and not self.reading and self.adding:
            self._all_read()        # what was added in the meantime

    @staticmethod
    def _about_missing(book, gone):
        """What to say about a book whose files are gone."""
        files, names = book.originals, "\n".join(map(str, gone[:10]))
        if len(files) == 1:
            return f"This file is not there any more:\n{names}"
        more = f"\nand {len(gone) - 10} more" if len(gone) > 10 else ""
        return f"{len(gone)} of the {len(files)} files are not there any more:\n{names}{more}"

    def _mark(self, row, gone):
        """Show whether files of a book are gone. Says whether that is news."""
        before = row.status, row.detail
        if gone and row.status != MISSING:
            journal.say(f"Files are missing: {journal.listed(gone, 5)}")
        if gone:
            row.status, row.detail = MISSING, self._about_missing(row.book, gone)
        elif row.status == MISSING:
            row.status, row.detail = "Ready", ""
            if row.saved:
                row.status = CHANGED if row.has_unsaved_edits() else row.settled
        return before != (row.status, row.detail)

    def event(self, event):
        if event.type() == QEvent.WindowActivate and self.outside and not self.running:
            self.outside.clear()        # the red bar of a book that failed was seen
        # Another program had the focus, and may have moved files. Or a drive is connected again.
        if event.type() == QEvent.WindowActivate and time.monotonic() - self.checked > 3:
            self.check_files()
        return super().event(event)

    def _remove_missing(self):
        if not self.running:
            self._take_out([row for row in self.rows if row.status == MISSING])

    def _reading_done(self, found):
        self._show_arrived()
        self.reading -= 1
        self.check_files()      # one that was missing may be among them
        if not self.reading:
            self._all_read()
        if not found:
            self.left.setText("There were no audiobooks in what you added. Folders named Converted are left out, and "
                              "copies that the app made of books that are still there.")

    def _all_read(self):
        self._adding_ended()
        self.just_added = []
        self._refresh()             # the converted files are looked at now, if that was slow before
        self.arrows.refresh()
        seen, self.just_seen = self.just_seen, []
        self._remember_seen(seen)
        self._look_in_library()
        if self.copied_to:
            self.only_copies.folder, direct = self.copied_to
            self.only_copies.tell(self._only_copies(*self.copied_to))
            self.copied_to = None

    def _remove_selected(self):
        if not self.running:
            self._take_out(self.table.selected_rows())

    def _clear(self):
        self._take_out(list(self.rows))

    def _take_out(self, rows):
        self.history.removed(rows)
        self.model.remove(rows)
        self._selection_changed()
        self._refresh()

    # ---- editing

    def _stepped(self, step, how):
        """Every step of the history, so everything that can be undone is in the log."""
        if not how:             # undo() still has to bring books back, and does this after it
            self.arrows.refresh()
        if step.batch and not how:
            return              # it is said when all of them are read
        said = str(step) if not step.why or how else f"{step.why}, {step}"
        said = f"{how}: {said}" if how else said[:1].upper() + said[1:]
        journal.say(f"{said}: {journal.listed(step.names())}")
        if self.debugging.is_set():
            for line in step.details(how == "Undone"):
                journal.say("  " + line, True)

    def _edited(self, rows, why=""):
        """Every edit of books ends up here, so this is also where it can be undone from. why is what the user did."""
        self.history.edited(rows, why)
        self._keep_in_library([row.book for row in rows])
        self.look_again.start()
        try:
            self.edits.remember([row.book for row in rows])
        except OSError as error:
            self.left.setText(f"The changes could not be saved for the next start. {error}")
            journal.say(f"The changes could not be saved: {error}")
        for row in rows:
            self._settle(row)
        self.model.refresh()
        self._selection_changed()

    def _settle(self, row):
        """Bring the status of a book in line with its edits. One that is in work, failed or is missing keeps its status."""
        if row.status not in ("Ready", CONVERTED, CHANGED, *FINISHED):
            return
        converted, edited, place = self._is_converted(row), self._has_new_edits(row), self.places.get(row)
        itself = self._is_itself(row)
        if not converted and not row.copied:
            if row.status not in FINISHED or edited:
                row.status, row.detail = "Ready", ""
        elif edited:
            row.status = CHANGED
            row.detail = f"Update files writes them into the {'file' if itself else 'converted book' if converted else 'copy'}."
        elif row.status not in FINISHED:
            row.status = row.settled
            row.detail = (f"Not converted. The copy is {row.copied}" if not converted else
                          str(place.target) if not itself else f"This file is {self.settings.name} already."
                          if self._where() == engine.REPLACE else "This app converted this file already.")

    def undo(self, redo=False, count=1):
        """Some steps back, or forth again. Nothing in a file changes."""
        if self.running or self.renaming or self.reading and self.restoring:
            return
        said, touched, rows, look, names = [], [], [], False, []
        while len(said) < count and (step := self.history.go(redo)):
            said.append(step.about())
            rows = [row for row, *_ in step.changed or step.renames]
            names += step.renames if redo else [
                (row, [(new, old) for old, new in moves], own) for row, moves, own in step.renames]
            out, into = step.moves(redo)
            if out:
                self.model.remove(out)
            if into:
                there = self._originals()       # one may have been added again in the meantime
                back = [(place, row) for place, row in into
                        if not there & {engine.real(path) for path in row.book.originals}]
                self.model.restore(back)
                rows, look = [row for _, row in back], True
            if step.joins:
                moved = [row for _, row in (*step.removed, *step.added)]
                self._remember_joins(self.joins.put, [path for row in moved for path in row.book.originals],
                                     step.joins[redo])
            touched += rows
        self.arrows.told(redo, said)
        self.arrows.refresh()
        if not said:
            return
        there = set(self.rows)
        rows = [row for row in rows if row in there]
        self.table.show_row(rows[0]) if len(rows) == 1 else self.table.select_rows(rows)
        self._edited(list(dict.fromkeys(touched)))
        self._refresh()
        if names:
            self._names_back(names)
        if look:
            self.check_files()

    # ---- several files as one book

    def join_books(self):
        """Make one book of the selected ones, or change the order in a book of several files."""
        rows = self._editable_rows()
        old = rows[0].book if len(rows) == 1 else None
        files = old.files if old else [
            file for row in rows for file in row.book.files or [row.book]]
        if len(files) < 2:
            return
        dialog = JoinDialog(files if old else joining.in_order(files),
                            old.chapters_from if old else "", self)
        if old:
            dialog.setWindowTitle("Order of the files")
        if not dialog.exec():
            return
        chosen, chapters_from = dialog.files, dialog.chapters_from

        def then(book, problem):
            if problem:
                raise problem
            if book is old or self.running or not set(rows) <= set(self.rows):
                return
            text = "order of the files" if old else f"joining {len(files)} files"
            self._exchange(rows, [book], text, lambda: self._remember_joins(self.joins.join, book))
        # It also looks for a picture next to the files.
        self.fetching.ask(lambda: joining.change(old, chosen, chapters_from) if old
                          else joining.join(chosen, chapters_from), then)

    def separate_books(self):
        rows = [row for row in self._editable_rows() if row.book.files]
        files = []
        for row in rows:
            for file in row.book.files:
                file.undo_edits()
                self.edits.apply(file)
                files.append(file)
        if files:
            self._exchange(rows, files, f"separating {journal.books(len(rows))}", lambda: [
                self._remember_joins(self.joins.separate, row.book) for row in rows])

    def _remember_joins(self, what, *about):
        try:
            what(*about)
        except OSError as error:
            self._log(f"joined.json could not be written: {error}")

    def _exchange(self, rows, books, text, remember):
        """Other rows for the same files. text is what the step is called, and remember() tells JoinStore."""
        paths = [path for row in rows for path in row.book.originals]
        before, joins = self.history.places(rows), self.joins.about(paths)
        remember()
        self.model.remove(rows)
        new = [Row(book) for book in books]
        for row in new:
            self.model.add(row)
        self.history.exchanged(before, new, text, (joins, self.joins.about(paths)))
        self.table.select_rows(new)
        self._edited(new)
        self._refresh()
        self.check_files()

    def _editable_rows(self):
        return [] if self.running else [
            row for row in self.table.selected_rows() if row.status != MISSING]

    def edit_tags(self, start=""):
        rows = self._editable_rows()
        if rows:
            editor, by_book = self._editor(rows, start)
            editor.exec()
            self.model.refresh()        # a search for chapters can be stopped or finished without an edit
            self.look_again.start()
            if len(rows) == 1 and (last := by_book[id(editor.books[0])]) is not rows[0]:
                self.show_row(last)
            self._remember_lookup()

    def _editor(self, rows, start="", why="Edit window"):
        """The tag editor, and the rows by the ids of their books."""
        # In the order that the list has now. Saving a book may give it another place.
        order = [row for row in self.ordered_rows() if row.status != MISSING]
        by_book = {id(row.book): row for row in order}
        editor = TagEditor([row.book for row in rows], self, self.fields, self.lookup,
                           start, [row.book for row in order], self.tools, self.volumes.all(),
                           [row.book for row in self.rows])
        editor.fields_changed.connect(self.set_fields)
        editor.saved.connect(lambda books: self._edited([by_book[id(b)] for b in books], why))
        return editor, by_book

    def look_up_books(self):
        """The online lookup for several books at once, without the tag editor around it."""
        rows = self._editable_rows()
        if not rows:
            return
        editor, _ = self._editor(rows, why="Online lookup")
        editor.look_up()
        if editor.online:
            editor.accept()
        editor.deleteLater()
        self._remember_lookup()

    def shrink_covers(self):
        """The covers of the selected books, all with the same settings."""
        rows = self._editable_rows()
        dialog = CoversDialog([row.book for row in rows], self.tools, self) if rows else None
        if dialog and dialog.exec():
            taken = dialog.taken()
            for number, found in taken.items():
                rows[number].book.set_cover(found.data)
            self._edited([rows[number] for number in taken], "Shrunk or converted")

    def snap_chapters(self):
        """The chapters of the selected books, each to a pause. For one book that is in the tag editor, where one sees and
        hears what moved."""
        rows = self._editable_rows()
        if len(rows) == 1:
            self.edit_tags("snap")
            return
        dialog = SnapDialog([row.book for row in rows], self.tools, self) if rows else None
        if dialog and dialog.exec():
            self._edited([rows[number] for number in dialog.apply()], "Snapped to pauses")

    def many_rows(self):
        """What the button for many books is about: the selected ones, or all if there are not several of them."""
        rows = [row for row in self.table.selected_rows() if row.status != MISSING]
        return rows if len(rows) > 1 else [row for row in self.ordered_rows() if row.status != MISSING]

    def _fill_many_menu(self):
        """In the order in which one goes through a new series."""
        menu, tools = self.many.menu(), bool(self.tools)
        menu.clear()
        for text, action, ready in (
                ("Fill in from files…", self.fill_in, True), ("Look up online…", self.look_up_books, True),
                ("Edit books…", self.edit_tags, True), ("Convert or shrink covers…", self.shrink_covers, tools),
                ("Find chapters by listening…", self.find_chapters, tools),
                ("Snap chapters to pauses…", self.snap_chapters, tools)):
            menu.addAction(text, lambda action=action: self._for_many(action)).setEnabled(ready)

    def _for_many(self, action):
        self.table.select_rows(self.many_rows())
        action()

    def prepare_selected(self):
        """Only the selected books, also if it is one. The button takes the whole list then."""
        self.prepare(self._editable_rows())

    def check_selected(self):
        self.check_books([row.book for row in self._editable_rows()])

    def prepare(self, rows=None):
        """All steps for a new series in one go, and then what still needs a look."""
        rows = [] if self.running else self.many_rows() if rows is None else rows
        if not rows:
            return
        self.lookup.sources = self.lookup.sources or self.lookup.load()
        dialog = PrepareDialog([row.book for row in rows], self.fields, self.lookup, self.tools, self, self._known_names())
        prepared = dialog.exec()
        self._remember_lookup()
        if prepared:
            self._edited([rows[number] for number in dialog.apply()], "Prepared")
            self.check_books([row.book for row in rows], dialog.remarks, dialog.said)

    def _known_names(self):
        """The authors and the series of all books that the library remembers and of those in the list, to tell them apart
        in the name of a file."""
        try:
            people, series = self.library.names()
        except (OSError, sqlite3.Error, ValueError) as error:
            self._log(f"The library of metadata could not be read: {error}")
            people, series = set(), set()
        listed = [row.book for row in self.rows]
        people |= {book.author for book in listed if book.author}
        series |= {book.series for book in listed if book.series}
        return people - series, series - people

    def fill_in(self):
        """Tags from the names of the files and from what other programs put next to them."""
        rows = self._editable_rows()
        if not rows:
            return
        dialog = FillDialog([row.book for row in rows], self, tools=self.tools, look_up=self._look_up_one_cover,
                            known=self._known_names())
        if dialog.exec():
            chosen = dialog.chosen()
            failed = fill.apply(chosen)
            books = {id(offer.book) for offer in chosen}
            self._edited([row for row in rows if id(row.book) in books], "Filled in from files")
            if failed:
                MessageBox.warning(self, NAME, "\n".join(failed))

    def find_chapters(self):
        """Chapters from what is said, for one book in the tag editor and for several in a window of their own."""
        rows = self._editable_rows()
        if len(rows) == 1:
            self.edit_tags("listen")
            return
        if not rows:
            return
        if taken := {id(book): result for book, result in listen_to_books([row.book for row in rows], self.tools, self)}:
            for row in rows:
                if id(row.book) in taken:
                    row.book.take_heard(taken[id(row.book)])
            self._edited([row for row in rows if id(row.book) in taken], "Found by listening")
        else:
            self.model.refresh()        # what was stopped shows how many chapters there are so far
            self.look_again.start()

    def check_books(self, only=None, more=(), said=""):
        """What may need attention before converting. Every remark opens the window where it can be solved."""
        rows = [row for row in self.ordered_rows() if row.status != MISSING]
        saved = self._stored_checks()
        dialog = CheckDialog([row.book for row in rows], saved.get("kinds"), saved.get("hidden", ()), self,
                             more, said, only)
        by_book = {id(row.book): row for row in rows}

        def edit(books, field):
            if len(books) == 1:
                self.show_row(by_book[id(books[0])])
            else:
                self.table.select_rows([by_book[id(book)] for book in books])
            solve = {"cover": self.choose_cover, ONLINE: self.look_up_books, SNAP: self.snap_chapters,
                     LISTEN: self.find_chapters}.get(field)
            solve() if solve else self.edit_tags(field)
        dialog.edit.connect(edit)
        dialog.fixed.connect(lambda books: self._edited([by_book[id(book)] for book in books], "Fixed by the check"))
        dialog.changed.connect(lambda: self.store.setValue("Check/state", json.dumps(
            {"kinds": sorted(dialog.kinds), "known": sorted(checks.KINDS), "hidden": sorted(dialog.hidden)},
            ensure_ascii=False)))
        dialog.exec()
        self.look_again.start()

    def _look_for_remarks(self):
        """The warning signs in the list. In the background, because a long list takes seconds."""
        if self.running or self.reading or self.closing.is_set():
            return
        rows, saved = [row for row in self.rows if row.status != MISSING], self._stored_checks()
        self.remark_check += 1
        number, books = self.remark_check, [row.book for row in rows]

        def work():
            try:
                found = checks.check(books, saved.get("kinds"))
            except Exception as error:      # a book that changes in the meantime. Then it looks again anyway
                self.signals.log.emit(f"The books could not be checked: {error}")
                return
            if not self.closing.is_set():
                self.signals.remarks.emit(number, found)
        threading.Thread(target=work, daemon=True).start()

    def _show_remarks(self, number, found):
        if number == self.remark_check:
            self.remarks_shown = number
            self._take_remarks(found)

    def _take_remarks(self, found):
        hidden, remarks = {tuple(entry) for entry in self._stored_checks().get("hidden", ())}, {}
        for book, remark in found:
            if CheckDialog.entry(book, remark) not in hidden:
                remarks.setdefault(id(book), []).append(remark.text)
        before = [row.remarks for row in self.rows]
        for row in self.rows:
            row.remarks = tuple(remarks.get(id(row.book), ()))
        if before != [row.remarks for row in self.rows]:
            self.table.sort_by_remarks()
        self.table.viewport().update()
        self.series.viewport().update()

    def _stored_checks(self):
        try:
            found = json.loads(self.store.value("Check/state", "{}", str))
            hidden = [entry for entry in found.get("hidden", []) if len(entry) == 3]
            kinds = found.get("kinds")
            if kinds is not None:       # those that a newer version of the app added are on, as for everybody
                known = found.get("known", checks.FIRST_KINDS)
                kinds = [*kinds, *(set(checks.KINDS) - checks.USUALLY_OFF - {*known})]
            return {"kinds": kinds, "hidden": hidden}
        except (ValueError, TypeError, AttributeError):
            return {}

    # ---- newer files of the lookup sources

    def _stored(self, name):
        try:
            found = json.loads(self.store.value(f"Lookup/{name}", "{}", str))
            return found if isinstance(found, dict) else {}
        except ValueError:
            return {}

    @staticmethod
    def _stored_texts(found):
        """Only what is a text, because the user can change settings.ini."""
        return {name: text for name, text in found.items() if isinstance(text, str)} if isinstance(found, dict) else {}

    def _stored_taste(self):
        found = self._stored("taste")
        site = found.get("site")
        return combine.Taste(site if isinstance(site, str) else "", self._stored_texts(found.get("fields")))

    def _load_sources(self):
        source_files.forget()
        self.source_problems, known = {}, self._stored("known_files")
        self.newer_sources = source_files.newer(self.sources, source_files.included(), known, self._log)
        self.store.setValue("Lookup/known_files", json.dumps(known))
        found = source_files.load(self.sources, self._log, self.source_problems, self.newer_sources, self._off_sources())
        for source in found.values():
            source.set_to = {option.name: self.store.value(self._option_key(source, option.name), "", str)
                             for option in source.options}
            journal.hide(source.set_to[option.name] for option in source.options if option.secret)
        return found

    def _off_sources(self):
        """The names of the files of those that the user turned off."""
        return set(self.store.value("Lookup/off", "", str).split("|")) - {""}

    def _turn_source(self, state, on):
        off = self._off_sources() - {state.file} if on else self._off_sources() | {state.file}
        self.store.setValue("Lookup/off", "|".join(sorted(off)))
        journal.say(f"The plugin {state.name or state.file} was turned {'on' if on else 'off'}")
        self.lookup.sources = self._load_sources()
        state.off, problem = not on, self.source_problems.get(state.file)
        if problem:
            state.broken, state.status = True, f"Cannot be loaded: {problem}"
        self.puzzle.show_states(self.source_states)
        self.sources_window.show_states(self.source_states, self.source_remark)
        self.sources_window.focus(state)

    @staticmethod
    def _option_key(source, name):
        return "SourceOptions/" + re.sub(r"\W+", "_", f"{source.name} {name}")

    def _set_options(self, state):
        """The settings of a source, such as a key, and where its updates come from. The log never has a key."""
        source = None if state.broken else self.lookup.sources.get(state.name)
        dialog = OptionsDialog(source, self.sources_window, state)
        if not dialog.exec():
            return
        if source and source.options:
            journal.say(f"The settings of the plugin {source.name} were changed")
            journal.hide(dialog.values()[option.name] for option in source.options if option.secret)
            for name, text in dialog.values().items():
                key = self._option_key(source, name)
                self.store.setValue(key, text) if text else self.store.remove(key)
                source.set_to[name] = text
        addresses = self._stored_texts(self._stored("update_addresses"))
        before, now = addresses.pop(state.file, ""), dialog.address()
        if now:
            addresses[state.file] = now
        if now != before:
            self.store.setValue("Lookup/update_addresses", json.dumps(addresses))
            journal.say(f"Updates of the plugin {state.name or state.file} now come from "
                        f"{journal.address(now) if now else 'the usual address'}")
        self._check_sources_again()

    def check_sources(self, online=True):
        """Look at the files and for newer ones, in the background. Nothing changes without a yes."""
        known, problems = self._stored("known_files"), dict(self.source_problems)
        self.source_check += 1
        number, newer, off = self.source_check, self.newer_sources, self._off_sources()
        addresses = self._stored_texts(self._stored("update_addresses"))

        def debug(text):
            if self.debugging.is_set():
                self.signals.log.emit(text)

        def work():
            found = source_files.check(self.sources, known, problems, online, debug, newer, addresses, off)
            if not self.closing.is_set():
                self.signals.sources_checked.emit(number, found)

        threading.Thread(target=work, daemon=True).start()

    def _sources_checked(self, number, found):
        if number != self.source_check:
            return          # a later one is on its way
        self.source_states, self.source_remark, known = found
        self.store.setValue("Lookup/known_files", json.dumps(known))
        self.puzzle.show_states(self.source_states)
        if self.sources_window:
            self.sources_window.show_states(self.source_states, self.source_remark)
            return
        refused = self._stored("refused_files")
        if (any(refused.get(offer.file) != offer.version for offer in news(self.source_states))
                and not self.running and not QApplication.activeModalWidget()):
            self.show_sources(asking=True)

    def show_sources(self, asking=False):
        window = self.sources_window = SourcesDialog(self, asking, lambda: self.lookup.sources)
        window.asks_options.connect(self._set_options)
        window.turned.connect(self._turn_source)
        window.show_states(self.source_states, self.source_remark)
        window.again.clicked.connect(self._check_sources_again)
        window.update_button.clicked.connect(lambda: self._use_sources(window.chosen()))
        window.open_folder.clicked.connect(lambda: open_sources(self.sources, window))
        window.finished.connect(self._sources_closed)
        window.open()

    def _check_sources_again(self):
        self.sources_window.show_checking()
        self.lookup.sources = self._load_sources()
        self.check_sources()

    def _sources_closed(self):
        self._refuse_sources()
        self.sources_window.deleteLater()
        self.sources_window = None

    def _refuse_sources(self):
        """Do not ask again about what the user saw and did not take."""
        self.store.setValue("Lookup/refused_files", json.dumps(
            {**self._stored("refused_files"),
             **{offer.file: offer.version for offer in news(self.source_states)}}))

    def _use_sources(self, chosen):
        known, failed = self._stored("known_files"), []
        for offer in chosen:
            try:
                source_files.install(self.sources, offer, known)
            except (OSError, ValueError) as error:
                failed.append(f"{offer.name}: {error}")
                self._log(f"Version {offer.version} of the lookup source {offer.name} does not work, so "
                          f"nothing was changed: {error}")
            else:
                self._log(f"Added the lookup source {offer.name}" if offer.old is None else
                          f"Updated the lookup source {offer.name} to version {offer.version}")
        self.store.setValue("Lookup/known_files", json.dumps(known))
        self._refuse_sources()
        self.sources_window.took_some()
        self._check_sources_again()
        if failed:
            MessageBox.warning(self.sources_window, "Lookup sources", "These do not work, so nothing "
                                "was changed for them:\n\n" + "\n".join(failed))

    def _remember_lookup(self):
        self.store.setValue("Lookup/source", self.lookup.source)
        self.store.setValue("Lookup/store", self.lookup.region)
        self.store.setValue("Lookup/left_out", "|".join(sorted(self.lookup.left_out)))
        self.store.setValue("Lookup/rules", json.dumps(self.lookup.rules))
        self.store.setValue("Lookup/taste", json.dumps(vars(self.lookup.taste)))

    def look_up_cover(self):
        rows = self._editable_rows()
        if rows and can_look_up(self.lookup, self):
            around = None
            if len(rows) == 1:          # from a single one, the lookup can go on to the others in the list
                one, rows = rows[0], [row for row in self.ordered_rows() if row.status != MISSING]
                around = [row.book for row in rows], rows.index(one)
            dialog = LookupDialog([row.book for row in rows], self.fields, self.lookup, self, True, around=around)

            def use(number, choice):
                rows[number].book.set_cover(choice.cover)
                self._edited([rows[number]], "Online lookup")
            dialog.taken.connect(use)
            with self.history.together():
                dialog.exec()
            self._remember_lookup()

    def _look_up_one_cover(self, book, parent, then):
        """For a window that has a book which is not as in the list. then(data) gets the cover."""
        if can_look_up(self.lookup, parent):
            dialog = LookupDialog([book], self.fields, self.lookup, parent, True)
            dialog.taken.connect(lambda _, choice: then(choice.cover))
            dialog.exec()
            self._remember_lookup()

    def set_fields(self, fields):
        self.fields = fields
        settings.save_fields(self.store, fields)

    def customize_columns(self):
        dialog = ColumnsDialog(self.table.ordered_columns(), self)
        if dialog.exec():
            self.set_columns(dialog.fields)

    def set_columns(self, columns):
        self.table.set_columns(columns)
        self._save_columns()

    def _save_columns(self):
        settings.save_columns(self.store, self.table.ordered_columns(), self.table.layout_state())

    def swap_author_and_narrator(self):
        rows = [row for row in self._editable_rows() if row.book.can_swap()]
        for row in rows:
            row.book.swap_author_and_narrator()
        self._edited(rows, "Swapped")

    # ---- metadata apart from the files

    def _keep_in_library(self, books, new_only=False):
        """Remembers books that were edited, and forgets those whose edits were undone. In the background, because of
        their covers. A cover that was not changed is read from the file only once."""
        # The tags can change again before the background gets to them.
        kept = [(copy.copy(book), Record.of(book)) for book in books if book.is_edited()]
        # Others are only on the list again, or their edits were written into the file, and stay known.
        undone = [] if new_only else [str(book.originals[0]) for book in books
                                      if not book.is_edited() and self.edits.knows(book)]
        library, tools = self.library, self.tools
        if not new_only:
            library.expect([record for _, record in kept], undone)

        def work():
            library.flush()
            known, ready = library.places(), []
            if gone := [place for place in undone if place in known]:
                library.forget(gone)
            for book, record in kept:
                there = record.place in known
                if self.closing.is_set():
                    break
                if new_only and there:
                    continue
                if book.new_cover is not None or not there and tools:
                    try:
                        record.cover = engine.read_cover(book, tools) or b""
                    except (engine.ConversionError, OSError):
                        pass
                ready.append(record)
                # Writing takes about as long for many as for one, but their covers are in memory until then.
                if len(ready) == 50:
                    library.put(ready)
                    ready = []
            if ready:
                library.put(ready)
        if kept or undone:
            self._in_library(work)

    def _in_library(self, work):
        """One after the other, so that an older state never replaces a newer one."""
        def safely():
            try:
                work()
            except Exception as error:      # the edits themselves are kept elsewhere
                if not self.closing.is_set():
                    self.signals.log.emit(f"The library of metadata could not be written: {error}")
        self.library_work.submit(safely)

    def _saw(self, books):
        """(Record, …) for Library.see(), of books that were just read. Brings back their edits too."""
        seen = []
        for book in books:
            record = Record.of(book)
            self.edits.apply(book)
            seen.append((record, book.file_has_cover, book.size, book.is_edited()))
        return seen

    def _remember_seen(self, seen):
        self.library.see(seen)
        self._in_library(self.library.flush)

    def _note_taken_out(self, book, size):
        """This book was written into a file of this size. What the user took out on purpose is not offered for it."""
        try:
            before = self.library.taken_out().get(book.size, ())
            if names := was_taken_out(book) | still_out(before, book):
                self.library.take_out(size, names)
        except Exception as error:
            self._log(f"The library of metadata could not be written: {error}")

    def _look_in_library(self):
        """Whether books that were just added are known already: edited or read before, or also in the list with more
        metadata, maybe as another version. This only offers it."""
        if self.looking.busy:
            return              # they are next
        books, self.newly_read = [book for book in self.newly_read if not book.is_edited()
                                  and str(book.originals[0]) not in self.refused], []
        # Edits can go on while thousands of books are compared.
        listed = [replace(row.book, tags=dict(row.book.tags)) for row in self.rows if row.status != MISSING]
        say = (lambda text: journal.say(text, True)) if self.debugging.is_set() else None

        def then(found, problem):
            if problem:
                self._log(f"The library of metadata could not be read: {problem}")
            elif found:
                self._show_offers(found, len(books))
            if self.newly_read:
                self._look_in_library()
        if books:
            self.looking.ask(lambda: offers(books, listed, self.library, say), then)

    def _show_offers(self, found, new):
        there = {id(row.book) for row in self.rows}
        found = [offer for offer in found if id(offer.book) in there and not offer.book.is_edited()]
        if not found:
            return              # an offer from before stays
        if not self.known_before.isHidden():
            found = [offer for offer in self.offered if id(offer.book) in there and not offer.book.is_edited()
                     and all(offer.book is not new.book for new in found)] + found
        self.offered = found
        text = self._about_offers(found, new)
        journal.say(text)
        self.known_before.action.setText(USE_EDITS if self._are_edits(found) else FILL)
        self.known_before.tell(text)

    @staticmethod
    def _are_edits(found):
        """Whether all of them were edited before. Only then does what they get replace what they have."""
        return all(offer.is_edit for offer in found)

    @staticmethod
    def _about_offers(found, new):
        count, one = len(found), found[0]
        versions = [offer for offer in found if offer.how == library.VERSION]

        def what(some, number=0):
            has = [f"{number} chapters" if number and name == "chapters" else name
                   for name in ("chapters", "cover", "title", "series", "author", "narrator")
                   if any(name in offer.gets for offer in some)]
            return " and ".join(filter(None, [", ".join(has[:-1]), *has[-1:]]))
        if versions:
            if count == 1:
                return (f"{'The app knows' if one.known.how == library.SEEN else 'You have'} another version of "
                        f"{one.title} with {what(versions)}.")
            return (f"You have other versions of {count} of the new books, with {what(versions)}." if len(versions) == count
                    else f"{count} of the new books are known already, {len(versions)} of them as another version.")
        if any(offer.how == library.MAYBE for offer in found):
            return (f"This may be the same recording as {one.title}." if count == 1 else
                    f"{count} of the new books may be the same recordings as others that the app knows.")
        if count == 1 and one.copies:
            return f"The app knows this recording of {one.title} with {what(found, one.count)}."
        if count == 1 and one.known.record.place == str(one.book.originals[0]):
            return f"The file of {one.title} had more before: {what(found, one.count)}."
        if count == 1 and one.known.how == library.SEEN:
            return f"The app knows this recording of {one.title} with {what(found, one.count)}."
        if not Window._are_edits(found):
            return (f"{one.title} is known already, with more metadata than the new file has." if count == 1 else
                    f"{count} of the new books are known already, with more metadata than their files have.")
        if count == new == 1:
            other = what(found)
            return ("You edited this book before in another place. " + (
                f"Its {other} {'is' if other in ('title', 'cover', 'author', 'narrator') else 'are'} different there."
                if other else "Some of its tags are different there."))
        return (f"You edited {one.title} before in another place." if count == 1 else
                f"You edited {count} of the new books before in another place.")

    def _refuse_known(self):
        """Closed, so these books are not offered again until the next start."""
        self.refused |= {str(offer.book.originals[0]) for offer in self.offered}
        self.offered = []

    def _take_known(self):
        """The books get what they lack, or what was edited before. The covers can still be in the files, so this is done in
        the background."""
        if self.running or self.taking.busy:
            return
        self.known_before.hide()
        there = {id(row.book) for row in self.rows}
        found = [offer for offer in self.offered if id(offer.book) in there]
        self._refuse_known()
        if not found:
            return
        listed = {str(row.book.originals[0]): copy.copy(row.book) for row in self.rows if row.status != MISSING}
        edits, complete, all_tools = self._are_edits(found), self.library.complete, self.tools

        def job(stopped, _):
            tools = all_tools and all_tools.until(stopped)
            return [together.gather(offer, complete, listed, tools, edits) for offer in found]

        def then(got, problem):
            if problem:
                self._log(f"The library of metadata could not be read: {problem}")
                self.left.setText(f"Nothing could be filled in. {problem}")
                return
            rows = {id(row.book): row for row in self.rows}
            taken = [one for one in got if id(one.book) in rows and together.put(one)]
            for one in taken:
                journal.say(f"Metadata of {one.book.title or one.book.path.stem}: {one.told()}")
            if taken:
                self._edited([rows[id(one.book)] for one in taken], "Used edits" if edits else "Filled in what is known")
            apart = max((one.seconds for one in taken), default=0)
            self.left.setText(
                (f"Filled in {journal.books(len(taken))}. You can undo it." if taken else "There was nothing to fill in.")
                + (" Some chapters are from a recording of another length, so check them with Snap chapters to pauses."
                   if apart > library.SAME_LENGTH else ""))
        self.left.setText("Filling in what is known…")
        self.taking.start(job, then)

    def show_remembered(self):
        """All books that the app knows, to search in them and to forget some."""
        self.fetching.ask(self.library.known, self._show_remembered)

    def _show_remembered(self, known, problem):
        if problem:
            self._log(f"The library of metadata could not be read: {problem}")
        known = library.without_parts(known or [], [(row.book.originals, row.book.duration) for row in self.rows if row.book.files],
                                      self.joins.groups())
        known = library.sources([Known.of(Record.of(row.book, row.book.new_cover), library.LISTED, row.book.has_cover)
                                 for row in self.rows], known)
        RememberedBooks(known, self.library, [str(row.book.originals[0]) for row in self.rows], self).exec()

    def export_metadata(self):
        books = [copy.copy(row.book) for row in self._editable_rows()]
        if not books or self.exporting.busy:
            return
        name = (books[0].title or books[0].path.stem) if len(books) == 1 else f"{len(books)} books"
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
        path, _ = QFileDialog.getSaveFileName(self, "Export metadata", str(books[0].originals[0].parent / f"{name}.json"),
                                              "Metadata (*.json)")
        if not path:
            return

        def job(stopped, _):
            tools = self.tools.until(stopped)
            for book, record in zip(books, records):
                record.cover = engine.read_cover(book, tools) or b""
            write(path, records)

        def then(_, problem):
            journal.say(f"The metadata could not be exported: {problem}" if problem else
                        f"Exported the metadata of {journal.books(len(books))} to {path}")
            self.left.setText(f"The metadata could not be exported. {problem}" if problem else
                              f"The metadata is in {path}")
        records = list(map(Record.of, books))
        self.left.setText("Exporting the metadata…")
        self.exporting.start(job, then)

    def discard_edits(self):
        rows = self._editable_rows()
        for row in rows:
            row.book.undo_edits()
        self._edited(rows, "Discarded all edits")

    def choose_cover(self):
        if rows := self._editable_rows():
            cover_menu.choose_cover(self, self.fetching, rows[0].book.path.parent, lambda data: self.set_cover(data, "Chosen", rows))

    def compress_cover(self):
        rows = self._editable_rows()
        if len(rows) == 1:
            book = copy.copy(rows[0].book)
            cover_menu.convert_cover(self, self.fetching, lambda: engine.read_cover(book, self.tools),
                                     lambda data: self.set_cover(data, "Shrunk or converted", rows))

    def set_cover(self, data, why="", rows=None):
        there = set(self.rows)
        rows = self._editable_rows() if rows is None else [row for row in rows if row in there and not self.running]
        for row in rows:
            row.book.set_cover(data)
        self._edited(rows, why or ("Chosen" if data else "Removed"))

    def save_cover(self):
        book = self.table.selected_rows()[0].book
        cover_menu.save_cover(self, self.fetching, lambda: engine.read_cover(book, self.tools), book)

    # ---- menus

    def _cover_menu(self):
        rows = self.table.selected_rows()
        one, several = len(rows) == 1 and rows[0].book.has_cover and (
            rows[0].status != MISSING or bool(rows[0].book.new_cover)), len(rows) > 1
        return cover_menu.cover_menu(
            self, self.choose_cover, self.look_up_cover, (self.shrink_covers if several else self.compress_cover) if self.tools
            or not several else None, self.save_cover, lambda: self.set_cover(b""), bool(self._editable_rows()),
            any(row.book.has_cover for row in rows), one, several)

    def _book_menu(self):
        """Every entry is always there, at the same place. Those that do not apply or have to wait are grey."""
        rows, menu = self.table.selected_rows(), QMenu(self)
        there = [row for row in rows if row.status != MISSING]
        one, joined = len(rows) == 1, any(row.book.files for row in rows)
        free = not self.running

        def add(text, action, applies, ready=free):
            menu.addAction(text, action).setEnabled(bool(applies and ready))

        add("Convert", self.convert_selected, not self._why_no_convert(rows))
        add("Update files", self.update_tags, rows and not self._why_no_update(rows))
        menu.addSeparator()
        add("Edit books…" if len(rows) > 1 else "Edit book…", lambda: self.edit_tags(), there)
        add("Prepare…", self.prepare_selected, there, free and bool(self.tools))
        add("Check…", self.check_selected, there)
        add("Fill in from files…", self.fill_in, there)
        add("Look up online…", self.look_up_books, there)
        # One cover opens in the window where one sees it, and several get the same settings.
        add("Convert or shrink covers…" if len(rows) > 1 else "Convert or shrink cover…",
            self.shrink_covers if len(rows) > 1 else self.compress_cover, any(row.book.has_cover for row in there),
            free and bool(self.tools))
        add("Find chapters by listening…", self.find_chapters, there, free and bool(self.tools))
        add("Snap chapters to pauses…", self.snap_chapters, any(len(row.book.chapters) > 1 for row in there),
            free and bool(self.tools))
        add("Export metadata…", self.export_metadata, there, free and bool(self.tools))
        add("Swap author and narrator", self.swap_author_and_narrator, any(row.book.can_swap() for row in there))
        add("Discard all edits", self.discard_edits, any(row.book.is_edited() for row in there))
        menu.addSeparator()
        # Files that are missing cannot be put in order.
        add("Join into one book…", self.join_books, len(rows) > 1 and there == rows)
        add("Order of the files…", self.join_books, one and joined and there)
        add("Separate again", self.separate_books, joined and there == rows)
        menu.addSeparator()
        add("Show in Explorer" if sys.platform == "win32" else "Show in folder",
            lambda: self._reveal(rows[0].book.originals[0]), one and there, True)
        place = self.places.get(rows[0]) if one and not self.output_away else None
        converted = place and place.size and not place.is_original
        add("Show converted file" if converted or not (place and place.copy) else "Show copy with the new tags",
            lambda: self._reveal(place.target if converted else place.copy), converted or place and place.copy, True)
        menu.addSeparator()
        add("Remove from list\tDel", self._remove_selected, rows)
        add("Remove missing books", self._remove_missing, any(row.status == MISSING for row in self.rows))
        return menu

    @staticmethod
    def _reveal(path):
        if sys.platform == "win32":
            subprocess.Popen(f'explorer /select,"{path}"')
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    # ---- showing things

    def _work(self, row):
        """Seconds of audio to convert for this book."""
        return row.book.duration

    def _estimate(self, row, chosen):
        """The size that this book would get with these settings."""
        return chosen.estimate(self._work(row), row.book.cover_size, row.book.sample_rate, row.book.channels)

    def _refresh(self, _=None, look=True):
        self.look_again.start()
        self.summary.show_text(self.settings.summary())
        if not self.running and look:
            self.refreshing = True
            self._look_at_targets()
            self.refreshing = False
        for row in self.rows:
            row.estimate = self._estimate(row, self.settings)
        self.model.refresh()
        text = f"{len(self.rows)} book{'' if len(self.rows) == 1 else 's'}"
        if self.rows:
            size, new = sum(row.book.size for row in self.rows), sum(row.new_size or row.estimate for row in self.rows)
            about = "" if all(row.new_size for row in self.rows) else "about "
            text += (f", {clock(sum(r.book.duration for r in self.rows))}, "
                     f"{size_text(size)} to {about}{size_text(new)} ({change_text(size, new)})")
        self.count.setText(text)

        for widget in (self.add_files, self.add_folder):
            widget.setEnabled(not self.running and self.tools is not None)
        self.clear.setEnabled(not self.running and bool(self.rows))
        self.check.setEnabled(not self.running and bool(self.rows))
        for widget in (self.encoder_button, self.replace, self.split, self.processes, self.place,
                       self.output, self.browse, self.insert_place, self.change_copies, self.also_rename, self.names,
                       self.insert_name):
            widget.setEnabled(not self.running)
        made_of_tags = naming.has_places(self.output.text())
        self.keep_folders.setEnabled(not self.running and self._where() == engine.FOLDER and not made_of_tags)
        self.keep_folders.setToolTip(widgets.wrap("The placeholders in the output folder already say which folders are made."
                                                  if made_of_tags else ""))
        self._show_result()
        change_icon(self.start_button, "stop" if self.running else "start")
        self.thumbs.pause(self.running and self._where() == engine.REPLACE)
        self._count_books()
        self.model.lock(self.running)
        if self.arrows.locked != self.running:
            self.arrows.refresh(self.running)

    def _why_no_update(self, rows, changed=None):
        """Why the tags of these books cannot be updated now, or an empty text. changed is what _to_update gives for them."""
        if self.running:
            return "Wait until the books are finished."
        if not self._is_ready():
            return "There are no books yet." if not self.reading else "Wait until all files are read."
        if self._to_update(rows) if changed is None else changed:
            return ""
        one = len(rows) == 1
        why = f"There is nothing to update: {'this book has' if one else 'these books have'} no new edits."
        if left := self._edited_in_vain(rows):
            why = ("There is nothing to update: tags can only be written into single .m4b, .m4a, .mp4 and .opus files. "
                   f"Convert {'this book' if one else 'the edited books' if len(left) > 1 else 'the edited book'} first.")
        return why

    @staticmethod
    def _has_own_edits(row):
        """Whether there are edits that can be written into the file of the book itself, or a copy of it."""
        return engine.can_hold_tags(row.book) and row.book.is_edited()

    def _has_converted_file(self, row, place=None):
        """Whether there is a converted file beside the one of the book itself."""
        place = place or self.places.get(row)
        return self._where() != engine.REPLACE and bool(place and place.size and not place.is_original)

    def _is_itself(self, row, place=None):
        """Whether the file of the book is a converted one, so that it gets the tags. If the app made it, that does not depend
        on where new files go now: one part of a library can have been replaced, and another part not."""
        if self._where() == engine.REPLACE:
            return engine.is_converted(row.book, self.settings)
        place = place or self.places.get(row)
        return self._is_made_here(row) and not self._has_converted_file(row, place) and not (place and place.copy)

    @staticmethod
    def _is_made_here(row):
        return row.book.made_here and engine.can_hold_tags(row.book)

    def _is_converted(self, row, place=None):
        return self._has_converted_file(row, place) or self._is_itself(row, place)

    def _has_new_edits(self, row, place=None):
        """Whether there are edits that the file does not have that Update files would write to."""
        own = self._where() == engine.REPLACE or self._is_itself(row, place)
        return row.book.is_edited() if own else row.has_unsaved_edits()

    def _can_update(self, row, place=None):
        """Whether Update files has a file for the tags of this book."""
        return row.status != MISSING and (engine.can_hold_tags(row.book) or self._where() != engine.REPLACE
                                          and self._is_converted(row, place))

    def _edited_in_vain(self, rows):
        """Edited books that have no file that can have the tags."""
        return [row for row in rows if row.status != MISSING and self._has_new_edits(row) and not self._can_update(row)]

    def _to_update(self, rows):
        """Those of these books that Update files changes something for."""
        renaming_too = self.also_rename.isChecked() and not naming.problem(self._pattern())
        digits = self._digits() if renaming_too else None

        def gets_name(row):
            item = self._file_to_rename(row, self.places.get(row))
            if not item:
                return False
            new = naming.file_name(self._pattern(), row.book, item.path.parent, item.keeps + item.path.suffix, digits)
            stem = item.path.stem.removesuffix(item.keeps)
            # A number is there because another file has the name.
            return bool(new) and stem != new and not re.fullmatch(rf"{re.escape(new)} \(\d+\)", stem)
        return [row for row in rows if self._can_update(row) and (self._has_new_edits(row) or renaming_too and gets_name(row))]

    def _file_to_rename(self, row, place):
        """The file whose name Update files can change, as a renaming.Item, or None."""
        if row.status == MISSING:
            return None
        if self._where() == engine.REPLACE or self._is_itself(row, place):
            return renaming.Item(row.book, row.book.path) if engine.can_hold_tags(row.book) else None
        if self._has_converted_file(row, place):
            return self._converted_item(row, place)
        if place and place.copy:
            return renaming.Item(row.book, place.copy, engine.BESIDE if self._where() == engine.NEXT_TO else "")
        return None

    @staticmethod
    def _converted_item(row, place):
        match = re.search(r" \((?:Audiothecary|Opus|AAC)\)$", place.target.stem)
        beside = match and place.target.parent == row.book.originals[0].parent
        return renaming.Item(row.book, place.target, match[0] if beside else "")

    def _why_not(self, row, place=None):
        """Why this book is not converted, as a key of WHY_NOT, or an empty text."""
        place = place or self.places.get(row)
        if row.status == MISSING:
            return GONE
        if not self.replace.isChecked() and self._is_converted(row, place):
            return ITSELF if self._is_itself(row, place) else THERE
        return ORIGINAL if place and place.is_original and self._where() != engine.REPLACE else ""

    def _why_no_convert(self, rows):
        """Why none of these books can be converted now, or an empty text."""
        if self.running:
            return "Wait until the books are finished."
        if not self._is_ready():
            return "There are no books yet." if not self.reading else "Wait until all files are read."
        if not rows:
            return "Select books in the list first."
        reasons = [self._why_not(row) for row in rows]
        if not all(reasons):
            return ""
        if len(set(reasons)) > 1:
            return self._about_left_out(reasons)
        why = WHY_NOT[reasons[0]][len(reasons) > 1]
        return why[0].upper() + why[1:]

    @staticmethod
    def _about_left_out(reasons):
        """A sentence for every reason, with how many books it is about."""
        return "\n".join(f"{count} book{' is' if count == 1 else 's are'} left out, because {texts[count > 1]}"
                         for why, texts in WHY_NOT.items() if (count := reasons.count(why)))

    def _where(self):
        """Where the converted books go."""
        return self.place.currentData()

    def save_to(self, where):
        self.place.setCurrentIndex(self.place.findData(where))

    def _place_changed(self):
        # Replacing the originals has to be chosen again after every start.
        if self._where() != engine.REPLACE:
            self.store.setValue("Conversion/next_to_originals", self._where() == engine.NEXT_TO)
        journal.say(f"Save to: {self.place.currentText()}")
        self._show_place()
        self._refresh()

    def _show_place(self):
        """Only the output folder needs a path. For the others, a few words say what happens."""
        in_folder = self._where() == engine.FOLDER
        for widget in (self.output, self.insert_place, self.browse, self.open_output):
            widget.setVisible(in_folder)
        self.about_place.setVisible(not in_folder)
        self.about_place.setText(f"The new files get{engine.BESIDE} in their names."
                                 if self._where() == engine.NEXT_TO else
                                 "The originals go to the recycle bin. Update files changes them.")
        self._show_result()

    def _pattern(self):
        """The pattern for the names of files, or an empty text if they are not named from tags."""
        return self.names.currentText().strip() if self.also_rename.isChecked() else ""

    def _forget_parts(self, *_):
        self.remembered = None

    def _digits(self):
        """How many digits a part gets in a name. All books of its series count, in the list and in the library."""
        texts = self._pattern(), self.output.text() if self._where() == engine.FOLDER else ""
        if not any("{part}" in text.casefold() for text in texts):
            return naming.Digits()
        if self.remembered is None:
            self.remembered, late = [], False

            def look():
                books = [(one.record.place, one.record.as_book()) for one in self.library.known()]
                return [(place, book.series, book.part, book.title) for place, book in books if book.series]

            def then(found, problem):
                self.remembered = found or []
                if late:
                    self._refresh()
            self.counting.ask(look, then)
            late = True
        listed = {str(path) for row in self.rows for path in row.book.originals}
        return naming.Digits([*((row.book.series, row.book.part, row.book.title) for row in self.rows if row.book.series),
                              *(known for place, *known in self.remembered if place not in listed)])

    def _names_changed(self, text):
        self.store.setValue("Names/pattern", text.strip())
        self._refresh()

    def _say_names(self):
        if self.names.currentText() != self.names_said:
            self.names_said = self.names.currentText()
            journal.say(f"Names of files: {self.names_said}")

    def _show_result(self):
        """Where the selected book goes, with its folder and its name."""
        text, pattern, where = self.output.text().strip(), self._pattern(), self._where()
        in_folder = where == engine.FOLDER
        if in_folder and not Path(text).expanduser().is_absolute():
            return self.result.say("Choose an output folder.")
        if in_folder and (problem := naming.about_unknown(text)):
            return self.result.say(problem)
        if self.also_rename.isChecked() and (problem := naming.problem(pattern)):
            return self.result.say(problem)
        selected = self.table.selected_rows()
        row = next(iter([*selected[:1], *self.rows[:1]]), None)
        book = row.book if row else engine.Book(Path.home() / "The Glass Harbour.m4b", tags={
            "ALBUM": ["The Glass Harbour"], "ARTIST": ["Ann Example"], "COMPOSER": ["Bob Example"], "SERIES": ["Harbour"],
            "SERIES-PART": ["1"], "DATE": ["2020"], "GENRE": ["Fantasy"], "PUBLISHER": ["Example House"]})
        note = "" if selected else "(first book in the list)" if row else "(made-up book)"
        ending = f".{self.settings.container}"
        if where == engine.REPLACE and engine.is_converted(book, self.settings) and not self.replace.isChecked():
            ending = book.path.suffix       # only its tags can change
        if row and where != engine.REPLACE and self._is_itself(row) and not self.replace.isChecked():
            name = pattern and naming.file_name(pattern, book, book.path.parent, book.path.suffix, self._digits())
            return self.result.show_path(book.path.with_name(name + book.path.suffix) if name else book.path, note)
        extra = engine.BESIDE if where == engine.NEXT_TO else ""
        digits = self._digits()
        output, place = naming.OutputFolder(text, digits), self.places.get(row)
        folder = output.root if in_folder else book.path.parent
        if row and row.there and place and place.target:       # it is converted already, and stays in its folder
            folder, usual = place.target.parent, place.target.name
        else:
            usual = book.path.stem + extra + ending
            if in_folder and output.levels:
                name = pattern and naming.file_name(pattern, book, folder, extra + ending, digits)
                folder = output.of(book, name + ending if name else usual)
            elif in_folder and self.keep_folders.isChecked():
                folder /= book.subfolder
        name = pattern and naming.file_name(pattern, book, folder, extra + ending, digits)
        self.result.show_path(folder / (name + extra + ending if name else usual), note)

    def _made_with(self, target):
        return target, asdict(self.settings)

    def _look_at_targets(self):
        """Bring every row in line with the file that it would be converted to now."""
        if self.unchecked or self.output_away:
            return              # looking could take long, for example on a network drive
        if self.reading and self.targets.slow:
            return              # once, when all of them are read
        self.targets.ask(self._ask_targets(), self._show_targets)

    def _ask_targets(self, again=None, copies="known"):
        """A question for Soon. Gives {row: engine.Place}. With "all" copies, also where a new copy would go."""
        rows, plan = self._plan(again)
        books, originals = [row.book for row in rows], self._originals()
        if not rows or self._where() == engine.REPLACE or copies == "known" and not self.tagged.targets:
            return lambda: dict(zip(rows, engine.look_at_targets(books, originals, plan)))
        return lambda: dict(zip(rows, engine.look_at_targets(books, originals, plan, lambda: plan(copying=copies), self.tagged)))

    def _show_targets(self, places, problem):
        if problem or self.running or self.renaming or self.unchecked or self.output_away:
            return              # after renaming, it looks again
        late, self.places = not self.refreshing, places
        said = [(row.status, row.detail) for row in self.table.selected_rows()]
        for row in self.rows:
            place = places.get(row)
            if late and not place and row.status != MISSING and places:
                continue        # it was added in the meantime
            target = place and place.target
            if row.status == MISSING and target is None:
                row.there = False
                continue
            in_place = self._is_itself(row, place)
            size = row.book.size if in_place else place.size if place and not place.is_original else 0
            row.there = bool(size) and not in_place
            copied = place.copy if place and not row.there else None
            if row.copied != copied:
                if not row.made:
                    row.saved = None
                    if row.status in (COPIED, CHANGED):
                        row.status, row.detail = "Ready", ""
                row.copied = copied
            if row.made and row.made[0] != target:
                row.made = row.saved = None
                if row.status != MISSING:
                    row.status, row.detail = "Ready", ""
            if row.there and row.saved is None and (written := self.written.of(row.book, target)):
                row.made, row.saved = row.made or (target, None), written
            if copied and row.saved is None:
                row.saved = self.written.of(row.book, copied)
            self._settle(row)
            # A file that will be replaced only tells the new size if it was made the same way.
            same = not self.replace.isChecked() or row.made == self._made_with(target)
            row.new_size = size if same else 0
        if late:
            self._refresh(look=False)
        if late or said != [(row.status, row.detail) for row in self.table.selected_rows()]:
            self._show_details()
        self._show_result()

    def _selection_changed(self):
        self._show_details()
        self._show_result()
        self._count_books()

    def _count_books(self):
        """What the buttons can do now, and for how many books."""
        def show(button, text, count, why, about=""):
            button.setText(f"{text} ({count})" if count > 1 and not why else text)
            button.setEnabled(not why)
            button.setToolTip(widgets.wrap(why or about) if self._is_ready() else "")

        rows = self.table.selected_rows()
        there = sum(row.status != MISSING for row in rows)
        self.many.setText(f"Change {there} books" if there > 1 else "Change all books")
        self.many.setEnabled(not self.running and any(row.status != MISSING for row in self.rows))
        self.prepare_button.setText(f"Prepare {there} books…" if there > 1 else "Prepare all books…")
        self.prepare_button.setEnabled(self.many.isEnabled())
        show(self.selected_button, "Convert selected", sum(not self._why_not(row) for row in rows),
             self._why_no_convert(rows))
        updated = rows or self.rows
        changed = self._to_update(updated) if self._is_ready() else []
        show(self.update_button, "Update files", len(changed), "" if changed else self._why_no_update(updated, changed),
             self._about_update())
        if self.running:
            self.start_button.setText("Stop")
            self.start_button.setEnabled(not self.stop.is_set())
            self.start_button.setToolTip("")
        else:
            show(self.start_button, "Convert all", sum(not self._why_not(row) for row in self.rows),
                 self._why_no_convert(self.rows))

    def _about_update(self):
        """What Update files does with what is chosen under Save to, as a tooltip."""
        if self._where() == engine.REPLACE:
            return ("Writes the tags into the original files themselves, and gives them new names with Rename files. Left out are "
                    "books without edits, and files other than .m4b, .m4a, .mp4 and .opus.")
        where = "next to the original" if self._where() == engine.NEXT_TO else "in the output folder"
        return ("Writes the tags into the converted books, wherever they are, and gives them new names with Rename files. "
                f"For books that are not converted, you choose between a copy {where} and the original file. Left out are books without edits, and "
                "files other than .m4b, .m4a, .mp4 and .opus that are not converted.")

    def _is_ready(self):
        return bool(not self.running and not self.renaming and self.rows and self.tools and not self.reading)

    def _show_log(self, on):
        self.log_button.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        # When it opens, the window gets higher for it. When it closes, the window only gives that
        # back, so the list has the height again that it had before, also if the line was dragged.
        if on:
            before, wanted = self.height(), self.log_height + self.splitter.handleWidth()
            self.log_panel.show()
            if not self.isMaximized():
                room = self.screen().availableGeometry().bottom() - self.frameGeometry().bottom()
                self.resize(self.width(), before + max(0, min(wanted, room)))
            self.grown = self.height() - before
            whole = sum(self.splitter.sizes())
            self.splitter.setSizes([whole - self.log_height, self.log_height])
        else:
            self.log_height = self.log_panel.height()
            self.log_panel.hide()
            if not self.isMaximized():
                # Without the log, the window may be lower than it could be with it.
                QApplication.sendPostedEvents(None, QEvent.LayoutRequest)
                self.layout().activate()
                self.resize(self.width(), self.height() - self.grown)
            self.grown = 0

    def _switch_debugging(self, on):
        self.store.setValue("Log/detailed", on)
        self.debugging.set() if on else self.debugging.clear()
        if on:
            engine.log_running()

    def _log(self, text):
        # Not even in the message of an error that a source or a service sent.
        text = journal.clean(text)
        now = time.strftime("%H:%M:%S  ")
        self.log.appendPlainText("\n".join(now + line for line in text.splitlines()))
        for line in text.splitlines():
            self.log_file.write(line)

    def _name_processes(self, split):
        self.processes_label.setText("Processes at once:" if split else "Books at once:")

    def _open_log_file(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.log_file.baseFilename))

    def _show_details(self):
        selected = self.table.selected_rows()
        swapped = [row for row in selected if row.book.looks_swapped()]
        self.swap.setVisible(bool(swapped) and len(swapped) == len(selected))
        self.swap.setEnabled(not self.running)
        self.info.show_rows(selected, self.covers.find(
            selected[0].book if len(selected) == 1 else None))

    # ---- output folder

    @staticmethod
    def _documents():
        return QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)

    def _usual_output(self):
        """Where books go as long as nobody chose a folder. It is not saved, so that it can still change."""
        folder = Path(self._documents(), NAME)
        # Placeholders would take the place of the folder structure that somebody wants to keep.
        keep = self.store.value("Conversion/keep_folders", False, bool)
        return str(folder if keep else folder / "{author}" / "{series}")

    def _choose_output(self):
        now = naming.OutputFolder(self.output.text())
        folder = QFileDialog.getExistingDirectory(self, "Where should the converted books go?",
                                                  str(now.root) if self.output.text() else "")
        if folder:
            self.output.setText(str(Path(folder, *now.levels)))
            self._remember_output()

    def _remember_output(self):
        # With / between folders, because \\ would be written twice in the file.
        text = self.output.text().strip()
        self.store.setValue("Conversion/output_folder", Path(text).as_posix() if text else "")

    def _say_output(self):
        """Once it was typed."""
        if self.output.text() != self.output_said:
            self.output_said = self.output.text()
            journal.say(f"Output folder: {self.output_said or 'none'}")

    def _open_output(self):
        folder = naming.OutputFolder(self.output.text().strip()).root

        def then(there, _):
            if there:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
            else:
                self.left.setText("The output folder does not exist yet. It is made when you start.")
        if self.output.text().strip():
            self.fetching.ask(folder.is_dir, then)
        else:
            then(False, None)

    # ---- converting

    def _plan(self, again=None):
        """(rows, a function that gives where each of them goes). It asks the disk, so it is for another thread.

        Always planned for the whole list, so that names stay the same.

        again says whether books are encoded again that are converted already.
        """
        again = self.replace.isChecked() if again is None else again
        digits = self._digits()
        place = naming.OutputFolder(self.output.text().strip(), digits)
        output = place.root
        if self._where() == engine.FOLDER and not output.is_absolute():
            return [], list
        # Next to a file that is gone, there is nothing to find.
        rows = [row for row in self.rows
                if row.status != MISSING or self._where() == engine.FOLDER]
        about = ([row.book for row in rows], output, self.settings, self._where(), self.keep_folders.isChecked(),
                 self.made, again, place.of if place.levels else None, self.tagged)
        stay = self.output.text().strip() == self._usual_output()
        pattern = self._pattern()
        name_of = (lambda *given: naming.file_name(pattern, *given, digits)) if pattern and not naming.problem(pattern) else None
        return rows, lambda copying=None: engine.plan_targets(*about, copying, name_of, stay)

    def convert_selected(self):
        if not self.running:
            self._start(self.table.selected_rows())

    def update_tags(self):
        """Write the tags of the selected books, or of all, without encoding anything."""
        rows = self.table.selected_rows() or self.ordered_rows()
        if not self._why_no_update(rows):
            self._start(rows, update=True)

    def _start_or_stop(self):
        if self.running:
            self.stop.set()
            self.left.setText("Stopping…")
            self._refresh()
            return
        self._start(self.ordered_rows())

    def _start(self, rows, update=False):
        """With update, only tags are written."""
        if self.starting.busy:
            return
        if self.also_rename.isChecked() and (wrong := naming.problem(self._pattern())):
            self.left.setText(f"The names of the files do not work like this. {wrong}")
            self.names.setFocus()
            return
        wrong = naming.about_unknown(self.output.text()) if self._where() == engine.FOLDER else ""
        if ":" in wrong:            # such as {part:x}, which no folder can be called
            self.left.setText(f"The output folder does not work like this. {wrong}")
            self.output.setFocus()
            return
        choices = self._choices()
        ask = self._ask_targets(False, "all") if update else self._ask_targets()
        # The remarks of the list can be older than the newest edit.
        late = not update and (self.look_again.isActive() or self.remarks_shown != self.remark_check)
        books = [row.book for row in self.rows if row.status != MISSING] if late else []
        kinds = self._stored_checks().get("kinds")

        def look():
            places, found = ask(), None
            if late:
                try:
                    found = checks.check(books, kinds)
                except Exception as error:      # a book that changes in the meantime
                    self.signals.log.emit(f"The books could not be checked: {error}")
            return places, found

        def then(answer, problem):
            if problem:
                self.left.setText(f"The files could not be looked at. {problem}")
                return
            if not self._is_ready():
                return
            if self._choices() != choices:
                self._start(rows, update)       # something else was chosen while the drive was slow
                return
            places, found = answer
            if found is not None:
                self._take_remarks(found)
            there = set(self.rows)
            still = [row for row in rows if row in there]
            if update and places and (into := self._ask_where_to_write(still, places)) is None:
                self.left.setText("")
                return
            self.into_files = into if update and places else set()
            if self.also_rename.isChecked():
                self._find_names(still, places, update)
            else:
                self._start_with(still, places, update)
        self.starting.ask(look, then)
        if self.starting.busy:
            self.left.setText("Looking at the files…")

    def _ask_where_to_write(self, rows, places):
        """Books that are not converted can get a copy with the new tags, or have them written into their own file. Gives those
        of the second kind, or None if nothing should be done."""
        if self._where() == engine.REPLACE:
            return set()
        new = [row for row in rows if row.status != MISSING and self._has_own_edits(row) and (place := places.get(row))
               and not place.copy and not self._is_converted(row, place)]
        if not new:
            return set()
        one, where = len(new) == 1, "next to the original" if self._where() == engine.NEXT_TO else "in the output folder"
        name = f"“{new[0].book.title or new[0].book.path.name}” is" if one else f"{len(new)} edited books are"
        text = (f"{name} not converted yet. Where should the new tags go?\n\n"
                f"{'A copy' if one else 'Copies'} {where if one else where.replace('original', 'originals')} "
                f"{'leaves the original as it is' if one else 'leave the originals as they are'}. Of the old tags in an original, "
                "the app keeps no copy. Save to stays as it is.")
        answer = MessageBox.choose(self, NAME, "\n\n".join(filter(None, [text, self._say_in_vain(rows)])),
                                   ["Make a copy" if one else "Make copies", f"Write into the original{'' if one else 's'}"])
        return None if answer is None else set(new) if answer else set()

    def _say_in_vain(self, rows):
        """About edited books that Update files cannot do anything for."""
        if not (left := self._edited_in_vain(rows)):
            return ""
        return (f"{len(left)} edited book{' is' if len(left) == 1 else 's are'} left out, because tags can only be written into "
                f"single .m4b, .m4a, .mp4 and .opus files. Convert {'it' if len(left) == 1 else 'them'} instead.")

    def _find_names(self, rows, places, update):
        """Files that are there already get their names from the tags once they are written. Originals are shown first."""
        items, replacing = {}, self._where() == engine.REPLACE
        for row in rows:
            place = places.get(row)
            if row in self.into_files:
                continue        # originals keep their names, unless they are to be replaced
            if update:
                if item := self._file_to_rename(row, place):
                    items[row] = item
            elif place and not self._why_not(row, place):
                if replacing:
                    items[row] = renaming.Item(row.book, place.target, replaced=tuple(p.name for p in row.book.originals))
                elif self._has_converted_file(row, place):
                    items[row] = self._converted_item(row, place)
        if not items:
            self._start_with(rows, places, update)
            return
        choices, pattern, items_ = self._choices(), self._pattern(), list(items.values())
        digits = self._digits()

        def look():
            names = renaming.look(items_)
            return names, renaming.plan(items_, pattern, names, digits)

        def then(found, problem):
            if problem:
                self.left.setText(f"The files could not be looked at. {problem}")
                return
            if not self._is_ready() or self._choices() != choices:
                self.left.setText("The list has changed, so start again.")
                return
            names, plan = found
            if replacing and any(one.moves or one.why for one in plan):
                dialog = RenameDialog(items_, names, pattern, self, converting=not update, digits=digits)
                if not dialog.exec():
                    self.left.setText("")
                    return
                self.names.setCurrentText(dialog.text())
                plan = dialog.plan
            self._start_with(rows, places, update, dict(zip(items, plan)))
        self.starting.ask(look, then)

    def _choices(self):
        return (self.settings, self.output.text(), self._where(), self.keep_folders.isChecked(), self.replace.isChecked(),
                self._pattern(), [row.status == MISSING for row in self.rows], [id(row.book) for row in self.rows])

    def _start_with(self, rows, places, update, renames=None):
        """places has what is where the books would go, and renames a renaming.Rename for files that also get a name."""
        replacing = self._where() == engine.REPLACE and not update
        if self._where() != engine.REPLACE and not places and any(row.status != MISSING for row in rows):
            MessageBox.information(self, NAME, "Choose an output folder first.")
            return
        self.job, self.left_out, self.updating, self.looked_at = [], 0, update, set()
        self.not_converted = self.no_edits = 0
        # copying has the books whose tags go into a copy, and whether there is one already.
        self.outcome, self.renames, self.own_files, self.copying, self.new_places = {}, renames or {}, set(), {}, {}
        self.rename_batch = object()
        if update:
            self._plan_update(rows, places)
            shown = any(one.moves or one.why for one in self.renames.values())      # the window with the names said it
            # Files that the app made can always be written, as in the output folder.
            self.originals_to_write = [row for row in self.own_files - self.into_files if not self._is_made_here(row)]
            vain = self._where() == engine.REPLACE and self.job and self._edited_in_vain(rows)
            if (self.originals_to_write and not shown or vain) and not self._may_change():
                self.job = []
                self._refresh()
                return
        else:
            left = self._plan_converting(rows, places)
            if self.job and not self._may_convert(left):
                self.job = []
                self._refresh()
                return
            for row in left.get(ORIGINAL, ()):
                row.status, row.detail = "Not converted", "The output would replace an original. Choose another output folder."
        for row, _, _ in self.job:
            if update:
                self.outcome[row] = row.status
            row.status, row.detail = "Waiting", ""
            row.seconds, row.started, row.parts, row.share = 0, 0, None, 0
        self.model.refresh()
        self._show_details()
        if not self.job:
            self.left.setText(self._say_updated() if update else
                              "Nothing to do. " + self._about_left_out([why for why, them in left.items() for _ in them]))
            return

        self.running, self.started = True, time.monotonic()
        self.stop.clear()
        self._show_progress()
        self.left.setText("Starting…")
        self._refresh()
        threading.Thread(target=self._convert_all, daemon=True,
                         args=(list(self.job), self.settings, self.tools,
                               self.processes.value(), self.split.isChecked(),
                               replacing, update)).start()

    def _plan_update(self, rows, places):
        """Fills the job for Update files, with what is needed for each book."""
        self.updating_rows = rows
        for row in rows:
            if row.status == MISSING:
                self.left_out += 1
                continue
            place, name = places.get(row), self.renames.get(row)
            if not self._can_update(row, place):
                if self._has_new_edits(row):
                    self.not_converted += 1
                else:
                    self.no_edits += 1
                continue
            if not self._has_new_edits(row) and not (name and (name.moves or name.why)):
                self.no_edits += 1
                continue
            if self._where() == engine.REPLACE or row in self.into_files or self._is_itself(row, place):
                target = row.book.path
                self.own_files.add(row)
            elif self._is_converted(row, place):
                target = place.target
            else:
                target = place.copy_to
                self.copying[row] = bool(place.copy)
            self.job.append((row, target, True))

    def _plan_converting(self, rows, places):
        """Fills the job, and gives the books that are left out, by the reason."""
        left = {}
        for row in rows:
            place = places.get(row)
            if why := self._why_not(row, place):
                left.setdefault(why, []).append(row)
            else:
                self.job.append((row, place.target, False))
        self.left_out = len(left.get(GONE, ()))
        return left

    def _open_remarks(self):
        """The books that are about to be converted and that Check books has something to say about."""
        return [row for row, _, _ in self.job if row.remarks]

    def _may_convert(self, left, most=5):
        """Asks before originals are replaced, some books are left out, or remarks are open."""
        remarks, replacing = self._open_remarks(), self._where() == engine.REPLACE
        if not remarks and not left and not replacing:
            return True
        count, reasons = len(self.job), [why for why, them in left.items() for _ in them]
        total = count + len(reasons)
        text = [self._about_replacing() if replacing else
                f"Convert {count} of {total} books?" if left else "Convert this book?" if count == 1 else
                f"Convert {count} books?"]
        if replacing and (again := sum(self._is_itself(row) for row, _, _ in self.job)):
            which = "It is" if count == 1 else "All of them are" if again == count else f"{again} of them {'is' if again == 1 else 'are'}"
            text.append(f"{which} converted already. The sound gets a little worse each time, because there is no better source any more.")
        if left:
            text.append(self._about_left_out(reasons))
        if remarks:
            which = ("This book has" if count == 1 else f"{len(remarks)} of the books to convert {'has' if len(remarks) == 1 else 'have'}")
            lines = [f"{row.book.title or row.book.path.name}: {row.remarks[0]}"
                     + (f" And {len(row.remarks) - 1} more." if len(row.remarks) > 1 else "") for row in remarks[:most]]
            if len(remarks) > most:
                lines.append(f"And {len(remarks) - most} more books.")
            text.append("\n".join([f"{which} open remarks:", *lines]))
        answer = MessageBox.choose(self, NAME, "\n\n".join(text), [
            "Replace" if replacing else "Convert", *(["Check books…"] if remarks else [])], None if replacing else 0)
        if answer == 1:
            books = [row.book for row in remarks]
            QTimer.singleShot(0, self, lambda: self.check_books(books))
        return answer == 0

    def _say_left_out(self):
        return "" if not self.left_out else (
            f" {self.left_out} book{' was' if self.left_out == 1 else 's were'} left out, because "
            f"{'its' if self.left_out == 1 else 'their'} files were not found.")

    def _about_replacing(self):
        files = sum(len(row.book.originals) for row, _, _ in self.job)
        count = "1 original" if len(self.job) == 1 else f"{len(self.job)} originals"
        if files > len(self.job):
            count = (f"the {files} files of " + ("1 book" if len(self.job) == 1
                                                 else f"{len(self.job)} books"))
        return (f"Replace {count} with the converted files? "
                f"The {'original goes' if files == 1 else 'originals go'} to the recycle bin.")

    def _may_change(self):
        """Update files is about to write into originals."""
        count, converted = len(self.originals_to_write), len(self.job)
        text = (f"Write the tags into {'1 original file' if count == 1 else f'{count} original files'}? "
                "The app keeps no copy of the old tags." if count else
                f"Write the tags into {'1 converted book' if converted == 1 else f'{converted} converted books'}?")
        answer = MessageBox.question(
            self, NAME, "\n\n".join(filter(None, [text, self._say_in_vain(self.updating_rows)])),
            MessageBox.Yes | MessageBox.No, MessageBox.No)
        return answer == MessageBox.Yes

    @staticmethod
    def _trash(path):
        done = QFile.moveToTrash(str(path))
        return done[0] if isinstance(done, tuple) else done

    def _say_renamed(self):
        """The files that were there already and got another name, or could not get it."""
        text, job = "", {row for row, _, _ in self.job}
        if renamed := len(self.new_places):
            text += f" Renamed {renamed} file{'' if renamed == 1 else 's'}."
        if kept := sum(bool(one.why) for row, one in self.renames.items() if row in job and row in self.outcome):
            text += f" {kept} could not be renamed. Select {'it' if kept == 1 else 'one'} to see why."
        return text

    def _say_updated(self):
        """What came out of updating the tags."""
        def books(count, one, more):
            return f" {count} {one if count == 1 else more}" if count else ""

        ends = [self.outcome.get(row) for row, _, _ in self.job]
        good, bad = ends.count(UPDATED), ends.count(FAILED)
        gone = sum(row.status == MISSING for row, _, _ in self.job)
        new = ends.count(NEW_COPY)
        text = f"Updated {good} book{'' if good == 1 else 's'}." if good or not new else ""
        if new:
            text += (f" Made {'a copy' if new == 1 else f'{new} copies'} with the new tags. "
                     f"The original{' was' if new == 1 else 's were'} not changed.")
            text = text.strip()
        text += books(ends.count(SAME), "was already up to date.", "were already up to date.")
        text += books(self.no_edits, "has no edits.", "have no edits.")
        text += books(self.not_converted, "has to be converted first.", "have to be converted first.")
        text += books(ends.count(OTHER), "was left alone, because its converted file has another length.",
                      "were left alone, because their converted files have another length.")
        text += books(bad, "failed. Select it to see why.", "failed. Select one to see why.")
        text += self._say_renamed()
        if self.stop.is_set() and self.job:
            left = len(self.job) - good - new - bad - gone - ends.count(SAME) - ends.count(OTHER) - ends.count(ONLY_NAME)
            text = "Stopped. " + text + books(left, "was not looked at.", "were not looked at.")
        return text + self._say_left_out()

    def _convert_all(self, job, settings, tools, processes, split, replacing, update=False):
        def work(number, row, target, only_tags):
            name = row.book.title or row.book.path.stem

            def log(text):
                self.signals.log.emit("\n".join(f"{name}: {t}" for t in text.splitlines()))

            if update:
                stage = lambda _: self.signals.stage.emit(row, engine.UPDATING)
            else:
                turns[number].wait()
                stage = lambda text: self.signals.stage.emit(row, text)
            def rename(path):
                """The path that the file has then, and what to say about it."""
                change = self.renames.get(row)
                if not change:
                    return path, ""
                if change.moves:
                    try:
                        done = renaming.carry_out(change.moves)
                    except OSError as error:
                        change.why, change.moves = renaming.why_not(error), []
                    else:
                        for old, new in done:
                            log(f"Renamed {old} to {new.name}")
                        engine.real(done[0][1])         # looked up here, because the drive can be slow
                        if row.made:
                            row.made = done[0][1], row.made[1]
                        self.signals.renamed.emit(row, done, replacing or row in self.own_files)
                        return done[0][1], f" It was called {path.name}."
                if change.why:
                    log(f"Not renamed: {change.why}")
                return path, f" It was not renamed. {change.why}" if change.why else ""

            began = time.monotonic()
            place = engine.unfinished(target) if replacing else target
            before = self.outcome.pop(row, "")
            try:
                if self.stop.is_set():
                    raise engine.Cancelled()
                if gone := book_list.look(row.book)[0]:
                    about = self._about_missing(row.book, gone)
                    log(about)
                    self.signals.finished.emit(row, MISSING, about)
                    return
                own = update and row in self.own_files
                if replacing or own and row.book.is_edited():
                    covers[row] = self.history.cover_in_file(row, tools)
                same_file = row.made and row.made[0] == target
                # Not for what follows once a finished file is in its place.
                can_stop = tools.until(self.stop, log)
                if own:
                    subfolder, edited, about = row.book.subfolder, row.book.is_edited(), "There were no edits."
                    if edited:
                        log("Writing the tags into the file itself")
                        stage(engine.WRITING)
                        engine.save_tags(row.book, can_stop)
                    new, renamed = rename(target)
                    if edited:
                        self.signals.replaced.emit(row, engine.read_book(new, tools, subfolder))
                        about = f"The tags were written into {new}{'.' if renamed else ''}"
                    self.outcome[row] = UPDATED if edited else SAME if new == target else ONLY_NAME
                    self.signals.finished.emit(row, TAGS_UPDATED if edited or new != target else before, about + renamed)
                    return
                if row in self.copying:
                    there = self.copying[row]
                    if there:
                        stage(engine.CHECKING)
                    if there and not engine.copy_problems(row.book, target, can_stop):
                        self.outcome[row], about = SAME, "The tags were already up to date."
                    else:
                        log("Writing the tags into " + ("the copy" if there else "a copy of the original"))
                        stage(engine.UPDATING)
                        try:
                            engine.copy_with_tags(row.book, target, can_stop, there)
                        except engine.OtherLength as error:
                            log(f"The tags were not updated, because the {error}")
                            self.outcome[row] = OTHER
                            self.signals.finished.emit(row, before, "The copy has another sound, so it was left alone.")
                            return
                        self.outcome[row], about = UPDATED if there else NEW_COPY, "The original was not changed."
                    new, renamed = rename(target)
                    self.copying[row] = new.stat().st_size
                    log(f"The copy with the tags is {new}")
                    self.signals.finished.emit(row, COPIED, f"{about} The copy with the tags is {new}{'.' if renamed else ''}"
                                                            f"{renamed}")
                    return
                if update:
                    stage(engine.CHECKING)
                    try:
                        same_times = self.written.same_times(row.book, target)
                        needed = engine.needs_update(row.book, target, can_stop, same_times, parts_pool)
                    except engine.OtherLength as error:
                        log(f"The tags were not updated, because the {error}")
                        self.outcome[row] = OTHER
                        self.signals.finished.emit(
                            row, CONVERTED if before in FINISHED else before,
                            "The converted file has another length, so it was left alone.")
                        return
                    if (took := time.monotonic() - began) > 2:
                        log(f"Compared with the converted file in {engine.time_text(took)}")
                    if not needed:
                        self.outcome[row] = SAME
                        row.new_size = target.stat().st_size
                        row.made = row.made if same_file else (target, None)
                        new, renamed = rename(target)
                        self.signals.finished.emit(row, "Done" if new == target else TAGS_UPDATED,
                                                   f"The tags were already up to date.{renamed}")
                        return
                if only_tags:
                    log("Updating the tags and the cover")
                    stage(engine.UPDATING)
                    engine.update_tags(row.book, target, can_stop, same_times, parts_pool)
                else:
                    length = row.book.duration
                    engine.convert(row.book, place, settings, tools,
                                   lambda parts: self.signals.progress.emit(row, parts),
                                   self.stop, engine.count_parts(length, processes) if split else 1,
                                   parts_pool, log, turns[number + 1].set,
                                   self.debugging.is_set, stage, row.copied == target, kept_pauses.load(row.book) or ())
                    if row.copied and row.copied != target:
                        log(f"The copy that only has the tags is still there: {row.copied}")
                cover_size = row.book.cover_size
                if replacing:
                    stage(engine.REPLACING)
                    originals = row.book.originals
                    engine.replace_original(originals, place, target, self._trash)
                    log("Moved the original to the recycle bin" if len(originals) == 1
                        else f"Moved {len(originals)} files to the recycle bin")
                    self.signals.replaced.emit(
                        row, engine.read_book(target, tools, row.book.subfolder))
                row.new_size = target.stat().st_size
                if not (only_tags and same_file):
                    row.made = target, None if only_tags else asdict(settings)
                took, facts = max(time.monotonic() - began, 0.1), size_text(row.new_size)
                if not only_tags:
                    rate = (row.new_size - cover_size) / 125 / max(length, 1)
                    facts += f", {rate:.1f} kbps, {length / took:.0f}x speed"
                log(f"Done in {engine.time_text(took)}: {facts}, saved as {target}")
                self.outcome[row] = UPDATED
                new, renamed = rename(target)
                self.signals.finished.emit(
                    row, TAGS_UPDATED if update else "Done", f"All tags, chapters and the cover were checked. "
                                 f"Saved as {new}{'.' if renamed else ''}{renamed}")
            except engine.Cancelled:
                log("Stopped")
                self.signals.finished.emit(row, before if update else "Stopped", "")
            except Exception as error:
                known = isinstance(error, (engine.ConversionError, OSError))
                log(f"Failed: {error if known else traceback.format_exc()}")
                self.outcome[row] = FAILED
                self.signals.finished.emit(row, "Failed", str(error))
            finally:
                turns[number + 1].set()

        # All encoding goes through one queue, so there are never more processes than asked for. Each
        # book waits for its turn to join it, so they are converted in the order of the list.
        covers = self.old_covers
        turns = [threading.Event() for _ in range(len(job) + 1)]
        turns[0].set()
        # Every file is by itself: no two books have the same one.
        at_once = UPDATED_TOGETHER if update else processes
        with ThreadPoolExecutor(processes) as parts_pool:
            with ThreadPoolExecutor(at_once) as books_pool:
                for number, item in enumerate(job):
                    books_pool.submit(work, number, *item)
        self.signals.all_done.emit()

    def nativeEvent(self, kind, message):
        if self.outside and kind == b"windows_generic_MSG" and ctypes.wintypes.MSG.from_address(
                int(message)).message == self.outside.created:
            self.outside.again()
        return False, 0

    def _show_outside(self):
        """The same share as All books, on the taskbar and in the title."""
        # Updating tags is often done at once.
        if self.running and not (self.updating and time.monotonic() - self.started < 1):
            self.outside.show(self.total.share(), any(row.status == "Failed" for row, _, _ in self.job))

    def _show_progress(self):
        if self.updating:
            done = len(self.looked_at)
            self.left.show_parts([(done, len(self.job))])
            if done:
                self.left.setText(f"{done} of {len(self.job)} books looked at.")
            self._show_outside()
            return
        work = [(row, self._work(row)) for row, _, only_tags in self.job if not only_tags]
        everything = sum(seconds for _, seconds in work)
        self.left.show_parts([(sum(row.seconds for row, _ in work), everything)])
        self._show_outside()

    def _show_stage(self, row, stage):
        if row.status not in (*FINISHED, "Failed", "Stopped"):
            self.heard.pop(row, None)       # this is newer
            row.status, row.detail = stage, ""
            self.model.refresh(row)
            if self.table.selected_rows() == [row]:
                self.info.show_status(row)
            self._show_progress()

    def _heard_progress(self, row, parts):
        self.heard[row] = parts
        if not self.telling.isActive():
            self.telling.start()

    def _tell_progress(self):
        heard, self.heard = self.heard, {}
        for row, parts in heard.items():
            self._progress(row, parts)

    def _progress(self, row, parts):
        if row.status in ("Done", "Failed", "Stopped"):
            return
        work, now = max(self._work(row), 1), time.monotonic()
        row.started = row.started or now
        row.parts, row.seconds = parts, min(sum(done for done, _ in parts), work)
        row.share = row.seconds / work
        row.status = f"Converting, {row.share:.0%}"
        if row.seconds and now - row.started > 1:
            speed = row.seconds / (now - row.started)
            row.status += f", {speed:.0f}x"
            finished = sum(part >= total for part, total in parts)
            row.detail = (f"{clock(row.seconds)} of {clock(work)}, {finished} of {len(parts)} parts "
                          f"finished, about {durations.length((work - row.seconds) / speed)} left")
        self.model.refresh(row)
        if self.table.selected_rows() == [row]:
            self.info.show_status(row)
        everything = sum(self._work(r) for r, _, tags in self.job if not tags) or 1
        done = sum(r.seconds for r, _, tags in self.job if not tags)
        self._show_progress()
        elapsed = now - self.started
        if done and elapsed > 2 and not self.stop.is_set():
            speed = done / elapsed
            finished = sum(r.status in ("Done", "Failed") for r, _, _ in self.job)
            self.left.setText(f"{finished} of {len(self.job)} books finished. {clock(done)} of "
                              f"{clock(everything)} converted in {durations.length(elapsed)}, about "
                              f"{durations.length((everything - done) / speed)} left, {speed:.0f}x speed")

    def _replaced(self, row, book):
        """The original is gone. From now on, this row is about the converted book."""
        if copy_of := self._copy_of(row.book):      # it can have another name now
            self._note("Adding/copies", book.path)
            if copy_of[1]:
                self._note("Adding/direct_copies", book.path)
        transcripts.written(row.book, book)         # the sound is the same, also if it was encoded again
        kept_pauses.written(row.book, book)
        if len(book.chapters) == len(row.book.chapters):        # their times can be a little rounded in the file
            doubts = row.book.doubts
            book.unsure = {new: doubts[old] for (old, _), (new, _) in zip(row.book.chapters, book.chapters) if old in doubts}
            book.lost = row.book.lost
            locks = row.book.locks
            book.lock({new for (old, _), (new, _) in zip(row.book.chapters, book.chapters) if old in locks})
            book.untimed = untimed.after_change(row.book.untimed, row.book.chapters, book.chapters)
        self._note_taken_out(row.book, book.size)
        self._remember_seen([(Record.of(book), book.file_has_cover, book.size, False)])
        self.edits.forget(row.book)
        if book.doubts or book.not_heard or book.locks or book.untimed:
            self.edits.remember([book])
        self.covers.forget()
        if row.book.files:
            self._remember_joins(self.joins.forget, row.book)
        written = row.book.new_cover
        self.thumbs.same(row.book, book)
        row.use(book)
        self.history.settled(row)
        self.history.rewritten(row, self.old_covers.pop(row, None), written)
        self.saving.start()

    def _renamed(self, row, moves, own):
        """A file got its name from tags. If it is not the book's own, it is the converted one."""
        self.new_places[row] = moves[0][1]
        if row in self.copying:
            self._remember_copy(row, moves[0][0])
        self._follow_name(row, moves, own)
        self.history.renamed(row, moves, own, self.rename_batch)
        self.arrows.refresh()

    def _follow_name(self, row, moves, own):
        """Everything that is remembered about the file goes along."""
        (old_path, new_path), old = moves[0], row.book
        key = EditStore.key(old)
        if own:
            new = copy.copy(old)
            new.path = new_path
            if copy_of := self._copy_of(old):
                self._note("Adding/copies", new_path)
                if copy_of[1]:
                    self._note("Adding/direct_copies", new_path)
            self.history.settled(row)
            self.edits.move(old, new)
            transcripts.move(old, new)
            kept_pauses.move(old, new)
            self._move_hidden_remarks(old, new)
            self._remember_joins(self.joins.move, {old_path: new_path})
            self._in_library(lambda: self.library.move({old_path: new_path}))
            row.use(new)
            self.thumbs.same(old, new)
            self.covers.forget()
        try:
            if not own and not self.tagged.is_of(old_path):
                self.made.remember(old, old_path)       # it may be from before the app remembered this
            self.made.move(old_path, new_path)
            self.tagged.move(old_path, new_path)
            if row.copied == old_path:
                row.copied = new_path
            self.written.move(key, EditStore.key(row.book), old_path, new_path)
        except OSError as error:
            self._log(f"The new name could not be remembered: {error}")
        self.saving.start()
        self.model.refresh(row)

    def _move_hidden_remarks(self, old, new):
        """What was hidden in Check books stays hidden."""
        saved = self._stored_checks()
        if any(entry[0] == old.key for entry in saved.get("hidden", ())):
            saved["hidden"] = [[new.key, *entry[1:]] if entry[0] == old.key else entry for entry in saved["hidden"]]
            self.store.setValue("Check/state", json.dumps(saved, ensure_ascii=False))

    def _names_back(self, steps):
        """Undo or redo renames. steps has (row, moves, whether it is the book's own file)."""
        self.renaming = True
        self._refresh(look=False)

        def work():
            found = []
            for row, moves, own in steps:
                try:
                    done, problem = renaming.carry_out(moves), ""
                    engine.real(done[0][1])
                except OSError as error:
                    done, problem = [], renaming.why_not(error)
                found.append((row, moves, done, own, problem))
            return found

        def then(found, problem):
            self.renaming, bad = False, [str(problem)] if problem else []
            for row, moves, done, own, wrong in found or ():
                if wrong:
                    bad.append(wrong)
                    journal.say(f"{moves[0][0]} could not be renamed: {wrong}")
                    continue
                for old, new in done:
                    journal.say(f"Renamed {old} to {new.name}")
                self._follow_name(row, done, own)
                if row.made and row.made[0] == done[0][0]:
                    row.made = done[0][1], row.made[1]
            self._refresh()
            self._show_details()
            if bad:
                self.left.setText(f"{len(bad)} file{'' if len(bad) == 1 else 's'} could not be renamed. {bad[0]}")
        self.naming.ask(work, then)

    def _finished(self, row, status, detail):
        target = self.new_places.get(row) or next((target for one, target, _ in self.job if one is row), None)
        own = self.updating and row in self.own_files       # the tags are in the file of the book itself
        if status in FINISHED and not own and (self.updating or self._where() == engine.REPLACE) and (copy_of := self._copy_of(row.book)):
            detail += (" The app cannot change files on the phone or media device." if copy_of[1] else
                       f" The app cannot change the file where it came from, a {PHONE[False]}.")
            detail += " Copy this one back when you are done."
        self.heard.pop(row, None)
        self.looked_at.add(row)
        row.status, row.detail = status, detail
        if status in (*FINISHED, "Failed", MISSING) or self.updating:
            row.seconds, row.parts = self._work(row), None
            self._show_progress()
        if status in FINISHED and own:
            row.saved = row.made = None
        elif status == COPIED:
            row.saved, row.made, row.there, row.copied = row.edits(), None, False, target
            self._remember_copy(row, target)
            self._note_taken_out(row.book, self.copying.get(row, 0))
        elif status in FINISHED:
            row.saved = row.edits()
            if target and row.copied == target:
                self.tagged.forget(target)      # it is the converted book now
            row.copied = None
            if target and target != row.book.path:
                self._remember_made(row, target)
                self._note_taken_out(row.book, row.new_size)
        self.model.refresh(row)
        if row in self.table.selected_rows():
            self._show_details()

    def _remember_copy(self, row, target):
        try:
            self.volumes.remember(row.book)
            self.made.forget(target)
            self.tagged.remember(row.book, target)
            if self._pattern():
                self.tagged.give_name(target)
            self.written.remember(row.book, target)
        except OSError as error:
            self._log(f"What was copied could not be remembered: {error}")

    def _remember_made(self, row, target):
        try:
            self.volumes.remember(row.book)
        except OSError as error:
            self._log(f"series.json could not be written: {error}")
        try:
            self.made.remember(row.book, target)
            if self._pattern():
                self.made.give_name(target)
        except OSError as error:
            self._log(f"converted.json could not be written: {error}")
        try:
            self.written.remember(row.book, target)
        except OSError as error:
            self._log(f"written.json could not be written: {error}")

    def _all_done(self):
        self.running = False
        self.outside.finish(any(row.status == "Failed" for row, _, _ in self.job))
        if not self.isActiveWindow() and not self.stop.is_set():
            QApplication.alert(self, 1000)
        if self.closing.is_set():
            self.close()
            QApplication.quit()     # Qt only does it by itself when a window closes that can be seen
            return
        good = sum(r.status == "Done" for r, _, _ in self.job)
        bad = sum(r.status == "Failed" for r, _, _ in self.job)
        gone = sum(r.status == MISSING for r, _, _ in self.job)
        self.left_out += gone
        if self.updating:
            self.left.setText(self._say_updated())
            self.left.show_parts([])
            self._refresh()
            return
        text = f"{good} of {len(self.job)} books converted and checked."
        seconds = time.monotonic() - self.started
        audio = sum(r.seconds for r, _, tags in self.job if not tags)
        if audio and good:
            text = text[:-1] + f" in {durations.length(seconds)}, {audio / max(seconds, 0.1):.0f}x speed."
        if bad:
            text += f" {bad} failed. Select one to see why."
        if self.stop.is_set():
            left = len(self.job) - good - bad - gone
            text = (f"Stopped. {good} of {len(self.job)} books are finished"
                    + (f", {bad} failed" if bad else "")
                    + (f" and {left} not. " + ("Convert all converts all books again, because Allow overwriting is on."
                                              if self.replace.isChecked() else "Convert all starts those from the beginning.")
                       if left else "."))
            self.left.show_parts([])
        text += self._say_renamed() + self._say_left_out()
        done = [row for row, _, _ in self.job if row.status == "Done"]
        if self.remove_done.isChecked() and done:
            names = [row.book.title or row.book.path.stem for row in done]
            more = f" and {len(names) - 3} more" if len(names) > 3 else ""
            text += f" Removed from the list: {', '.join(names[:3])}{more}."
            self.history.removed(done)
            self.model.remove(done)
            self._show_details()
        self.left.setText(text)
        self._refresh()

    def closeEvent(self, event):
        if self.running and not self.closing.is_set():
            answer = MessageBox.question(self, NAME, "Books are still being converted. Stop and close? Finished books are kept.",
                                         MessageBox.Yes | MessageBox.No, MessageBox.No)
            if answer != MessageBox.Yes:
                event.ignore()
                return
        self._save_list()
        self._say_output()
        deliver()
        self.log_file.flush()
        self.closing.set()
        self.copy_reader.shutdown(wait=False, cancel_futures=True)
        for thread in self.phone_threads:
            thread.join(3)          # it removes its unfinished copy
        try:
            self.library.finish()
        except Exception as error:
            journal.say(f"The library of metadata could not be written: {error}")
        self._save_columns()
        settings.save_place(self)
        standing = self.info.standing
        self.store.setValue("Window/book_height", self.info_height if self.info.is_collapsed or standing
                            else self.info.height())
        self.store.setValue("Window/book_width", self.info.width() if standing else self.info_width)
        self.store.setValue("Window/log_height", self.log_panel.height()
                            if self.log_button.isChecked() else self.log_height)
        if self.running:
            # Close once ffmpeg has stopped and the unfinished files are gone.
            self.stop.set()
            self.hide()
            event.ignore()


def color_boxes():
    """On Windows, Qt fills boxes and round buttons in blue also when they are not ticked."""
    for kind in ("QCheckBox", "QRadioButton"):
        if QApplication.palette(kind) != QApplication.palette():
            QApplication.setPalette(QApplication.palette(), kind)


class _QtTexts(QTranslator):
    """Qt starts every word of its own texts with a capital, and the app only the first."""
    OURS = {"Select All": "Select all", "Restore Defaults": "Restore defaults"}

    def isEmpty(self):
        return False

    def translate(self, context, text, about=None, number=-1):
        return self.OURS.get(text)


def use_style(app, name="auto"):
    app.setStyle(Rounded())
    app.installTranslator(_QtTexts(app))
    theme.use(name)
    color_boxes()


def close_at_signal(window):
    """On Linux, the start menu closes the app with this signal. That goes through closeEvent like the button of the window, so
    the list is saved, and nothing ends while books are being converted. Not the usual signal to end a program, because the
    desktop sends that when it shuts down, and then a question would only be in the way."""
    ours, theirs = socket.socketpair()
    theirs.setblocking(False)
    signal.signal(signal.SIGUSR1, lambda *_: None)
    signal.set_wakeup_fd(theirs.fileno())           # Python itself only notices a signal at its next line of code
    window.signal_end = theirs
    listener = QSocketNotifier(ours.fileno(), QSocketNotifier.Read, window)
    listener.activated.connect(lambda: signal.SIGUSR1 in ours.recv(100) and window.close())


def welcome(window):
    """The first start has a welcome page above the window."""
    first = FirstStart(window.store, NAME, window.tools, window)

    def ended():
        for line in first.said:
            window._log(line)
        # Only now, because it asks nothing while another window is open.
        window.check_sources(window.store.value("Lookup/update_sources", True, bool))
    first.finished.connect(ended)
    first.open()
    return first


def main():
    if sys.platform == "win32":
        import ctypes
        # Otherwise the taskbar shows the icon of Python.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Audiothecary")
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(ICON)))
    app.setApplicationName(NAME)
    problem = desktop_entry.add(ICON) if sys.platform == "linux" else ""
    garbage.start(app)
    # Only one thread of Python runs at a time. While one works in the background, the window has to ask for its turn many times
    # for every picture, and usually waits 5 ms or more each time. Then everything that moves stutters. Not less than 1 ms:
    # Windows takes that as no wait at all, and with a dozen threads that keep asking, all of them stand still for seconds.
    sys.setswitchinterval(0.001)
    try:
        store, notes = open_store()
    except OSError as error:
        MessageBox.critical(None, NAME, f"The data folder cannot be used. {error}")
        sys.exit(1)
    use_style(app, store.value("Window/theme", "auto", str))
    if not data_folder.take(Path(store.fileName()).parent):
        MessageBox.information(None, NAME, "The app is open already, with the same list of books. Close it first, then "
                                           "start this one again.")
        sys.exit()
    new = data_folder.is_new(store.fileName())      # the window saves settings at once
    window = Window(store)
    for note in filter(None, [*notes, problem]):
        window._log(note)
    if NOTE:
        window._log(NOTE)
        window.left.setText(NOTE)

    def crashed(kind, error, trace):
        text = "".join(traceback.format_exception(kind, error, trace))
        window.signals.log.emit("Something went wrong in the app itself:\n" + text)

    sys.excepthook = crashed
    threading.excepthook = lambda args: crashed(args.exc_type, args.exc_value, args.exc_traceback)
    if sys.platform != "win32":
        close_at_signal(window)
    window.showMaximized() if window.start_maximized else window.show()
    if new:
        welcome(window)
    else:
        window.check_sources(window.store.value("Lookup/update_sources", True, bool))
    window.restore_list()
    if len(sys.argv) > 1:
        window.add_paths(sys.argv[1:])
    sys.exit(app.exec())
