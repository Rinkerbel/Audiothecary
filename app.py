"""The window of the audiobook converter. The converting itself is in engine.py."""

import ctypes.wintypes
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QEvent, QFile, QObject, QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QDesktopServices, QFontDatabase, QIcon, QImage, QKeySequence, QShortcut,
)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMenu, QMessageBox, QPushButton, QSpinBox, QSplitter,
    QToolButton, QVBoxLayout, QWidget,
)

import book_list
import engine
import check_window
import data_folder
import joining
import lookup
import settings
import source_files
import theme
from book_info import BookInfo
from book_list import ListStore
from covers import Covers
from dialogs import ColumnsDialog, CoverDialog, OpusDialog, TagEditor
from edits import COVERS, EditStore
from join_dialog import JoinDialog
from joining import JoinStore
from made import MadeStore
import widgets
from lookup_dialog import LookupDialog, Online, can_look_up
from theme import ThemeButton, follow
from source_dialog import SourcesButton, SourcesDialog, news, open_sources
from progress import ProgressBar
from sizes import size_text
from table import MISSING, BookModel, BookTable, Row, clock
from taskbar import RunProgress
from widgets import Splitter

NAME = "Voice Audiobook Converter"
# What came out of updating the tags of a book. Nothing for those that were not looked at.
UPDATED, SAME, OTHER, FAILED = "updated", "same", "other length", "failed"
TAGS_UPDATED = "Tags updated"       # in the file of the book itself
ICON = Path(__file__).resolve().parent / "icon.ico"


def open_store(app_folder=engine.APP_DIR, old=None):
    """The saved settings, whose folder has everything else that the app saves. Also lines for the log.

    The first versions kept them in the settings folder of the user, so they are copied from there.
    """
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


class Signals(QObject):
    """Carries news from the worker threads to the window."""
    book_read = Signal(object)
    read_failed = Signal(str, str)
    reading_done = Signal(int)
    progress = Signal(object, object)
    stage = Signal(object, str)
    finished = Signal(object, str, str)
    replaced = Signal(object, object)
    all_done = Signal()
    log = Signal(str)
    sources_checked = Signal(int, object)
    list_loaded = Signal(object, int)
    files_checked = Signal(object)


class Window(QMainWindow):
    outside = None              # see _show_outside. Events can come before it is made.

    def __init__(self, store):
        super().__init__()
        self.setWindowTitle(NAME)
        self.setAcceptDrops(True)
        self.store = settings.store = store
        note = settings.update(store)
        widgets.load = lambda name, usual: store.value(name, usual, int)
        widgets.save = store.setValue
        folder = Path(store.fileName()).parent
        self.sources = folder / "sources"
        lookup.Kept.folder, check_window.folder = folder / "lookup-cache", folder / "check-window"
        self.edits, self.made = EditStore(folder), MadeStore(folder)
        self.joins, self.list = JoinStore(folder), ListStore(folder)
        self.restoring, self.checking, self.checked = False, False, time.monotonic()
        self.unchecked, self.output_away, self.left_out = False, False, 0
        self.check_wanted = False
        self.saving = QTimer(self, singleShot=True, interval=1000)
        self.saving.timeout.connect(self._save_list)
        self.log_file = open_log(folder)
        self.fields = settings.load_fields(self.store)
        self.model = BookModel()
        self.model.set_columns(settings.load_columns(self.store))
        self.model.edited.connect(lambda row: self._edited([row]))
        for changed in (self.model.rowsInserted, self.model.modelReset):
            changed.connect(lambda *_: self.saving.start())
        self.job, self.tools = [], None
        self.updating, self.not_converted, self.no_edits, self.outcome = False, 0, 0, {}
        self.was_stopped, self.grown = False, 0
        self.reading, self.running = 0, False
        self.stop, self.closing = threading.Event(), threading.Event()
        self.settings = settings.load_opus(self.store)

        self.signals = Signals()
        self.signals.book_read.connect(self._book_read)
        self.signals.read_failed.connect(self._read_failed)
        self.signals.reading_done.connect(self._reading_done)
        self.signals.progress.connect(self._progress)
        self.signals.finished.connect(self._finished)
        self.signals.stage.connect(self._show_stage)
        self.signals.replaced.connect(self._replaced)
        self.signals.all_done.connect(self._all_done)
        self.signals.log.connect(self._log)
        self.signals.sources_checked.connect(self._sources_checked)
        self.signals.list_loaded.connect(self._list_loaded)
        self.signals.files_checked.connect(self._files_checked)

        self.covers = Covers(lambda book: engine.read_cover(book, self.tools), self)
        self.covers.ready.connect(lambda _, image, about: self.info.show_cover(image, about))
        # Only the debug log says that it does not work, because nothing is lost by it.
        self.outside = RunProgress(self, NAME, lambda text: self.debugging.is_set() and self._log(text))
        self._build()
        self._log(f"{NAME} {engine.VERSION}")
        if note:
            self._log(note)
        if moved := self.edits.moved:
            self._log(f"Moved {moved} cover{'' if moved == 1 else 's'} to {self.edits.covers}")
        lookup.log = self.signals.log.emit      # it is used from other threads
        self.source_states, self.source_remark, self.source_check = [], "", 0
        self.sources_window = None
        places = self._load_sources()
        self.lookup = Online(places, self.store.value("Lookup/source", next(iter(places), ""), str),
                             self.store.value("Lookup/store", "us", str),
                             lambda book: engine.read_cover(book, self.tools),
                             self.store.value("Lookup/browser", "", str), self.sources,
                             self._load_sources)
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
        self.count = QLabel()
        top = QHBoxLayout()
        for button in (self.add_files, self.add_folder, self.clear):
            top.addWidget(button)
        top.addStretch()
        top.addWidget(self.count)

        self.table = BookTable(self.model)
        if layout := settings.load_layout(self.store):
            self.table.restore_layout(layout)
        self.table.customize.connect(self.customize_columns)
        self.table.selectionModel().selectionChanged.connect(self._selection_changed)
        self.table.doubleClicked.connect(lambda _: self.edit_tags())
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(
            lambda point: self._book_menu().exec(self.table.viewport().mapToGlobal(point)))
        QShortcut(QKeySequence.Delete, self.table, self._remove_selected,
                  context=Qt.WidgetShortcut)

        self.info = BookInfo()
        self.cover = self.info.cover
        self.cover.clicked.connect(self.choose_cover)
        self.cover.setContextMenuPolicy(Qt.CustomContextMenu)
        self.cover.customContextMenuRequested.connect(
            lambda point: self._cover_menu().exec(self.cover.mapToGlobal(point)))
        self.swap = QPushButton("Swap author and narrator")
        self.swap.clicked.connect(self.swap_author_and_narrator)
        self.info.description.edit.connect(lambda: self.edit_tags("DESCRIPTION"))
        self.info.extra.addWidget(self.swap, 0, Qt.AlignLeft)
        self.books = Splitter(Qt.Vertical, childrenCollapsible=False)
        self.books.addWidget(self.table)
        self.books.addWidget(self.info)
        self.books.setStretchFactor(0, 1)
        self.table.setMinimumHeight(110)

        self.output = QLineEdit()
        self.output.setPlaceholderText("Choose where the converted books go")
        folder = self.store.value("Conversion/output_folder", "", str)
        self.output.setText(str(Path(folder)) if folder else "")
        self.output.textEdited.connect(self._remember_output)
        self.output.textChanged.connect(self._refresh)
        self.browse, self.open_output = QPushButton("Select…"), QPushButton("Open")
        self.browse.clicked.connect(self._choose_output)
        self.open_output.clicked.connect(self._open_output)
        self.keep_folders = QCheckBox("Keep folder structure")
        self.keep_folders.setToolTip("Makes the same folders in the output folder. Otherwise all "
                                     "books go straight into it.")
        self.beside = QCheckBox("Save next to the originals")
        self.beside.setToolTip("Their names end with (Opus), so that they are easy to tell apart.")
        self.in_place = QCheckBox("Replace the originals")
        self.in_place.setToolTip(
            "<p>Every original goes to the recycle bin, but only after its new file is complete and "
            "was checked. This has to be ticked again after every start of the app.</p>")
        for box, name in ((self.keep_folders, "keep_folders"), (self.beside, "next_to_originals")):
            box.setChecked(self.store.value(f"Conversion/{name}", False, bool))
            box.toggled.connect(lambda on, n=name: self.store.setValue(f"Conversion/{n}", on))
        places = QHBoxLayout()
        for box in (self.keep_folders, self.beside, self.in_place):
            box.toggled.connect(self._refresh)
            places.addWidget(box)
            places.addSpacing(20)
        places.addStretch()
        self.summary = QLabel()
        self.opus_button = QPushButton("Opus settings…")
        self.opus_button.clicked.connect(self._edit_settings)

        self.clip = QCheckBox("Only convert the first")
        self.clip_minutes = QSpinBox(minimum=1, maximum=60, value=3)
        self.clip.toggled.connect(self.clip_minutes.setEnabled)
        self.clip.toggled.connect(self._refresh)
        self.clip_minutes.valueChanged.connect(self._refresh)
        self.clip_minutes.setEnabled(False)
        self.replace = QCheckBox("Replace books that are already converted")
        self.replace.toggled.connect(self._refresh)
        self.replace.setToolTip("A book counts as converted when the output folder has a file with "
                                "its name. Without this, such books are skipped.")
        cores = engine.processors()
        self.processes = QSpinBox(minimum=1, maximum=cores,
                                  value=self.store.value("Conversion/processes", cores, int))
        self.processes.valueChanged.connect(
            lambda n: self.store.setValue("Conversion/processes", n))
        self.split = QCheckBox("Split books")
        self.split.setChecked(self.store.value("Conversion/split_books", True, bool))
        self.split.toggled.connect(
            lambda on: self.store.setValue("Conversion/split_books", on))
        self.split.setToolTip("<p>Encodes several parts of a book at the same time and joins them "
                              "at quiet moments, so that one book can use all processes.</p>")
        self.remove_done = QCheckBox("Remove books from the list when they are done")
        self.remove_done.setChecked(self.store.value("Conversion/remove_done", False, bool))
        self.remove_done.toggled.connect(
            lambda on: self.store.setValue("Conversion/remove_done", on))
        self.remove_done.setToolTip("When everything is converted. Books that failed or were "
                                    "stopped stay. No files are removed.")
        options = QHBoxLayout()
        options.addWidget(self.clip)
        options.addWidget(self.clip_minutes)
        options.addWidget(QLabel("minutes"))
        options.addSpacing(20)
        options.addWidget(self.replace)
        options.addStretch()
        options.addWidget(self.split)
        options.addSpacing(20)
        self.processes_label = QLabel()
        for widget in (self.processes_label, self.processes):
            widget.setToolTip("How many parts, or whole books without Split books, are encoded at "
                              f"the same time. Recommended for this computer: {cores}.")
        self.split.toggled.connect(self._name_processes)
        self._name_processes(self.split.isChecked())
        options.addWidget(self.processes_label)
        options.addWidget(self.processes)

        # One for everything and one for the book that is being converted, with its parts.
        self.total, self.current = ProgressBar(), ProgressBar()
        self.total_percent, self.current_percent = QLabel(), QLabel()
        bars = []
        for bar, percent in ((self.total, self.total_percent),
                             (self.current, self.current_percent)):
            percent.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            percent.setFixedWidth(percent.fontMetrics().horizontalAdvance("100%") + 4)
            line = QHBoxLayout()
            line.addWidget(bar, 1)
            line.addWidget(percent)
            bars.append(line)
        self.left = QLabel()
        self.start_button = QPushButton("Convert all")
        self.start_button.setDefault(True)
        self.start_button.clicked.connect(self._start_or_stop)
        self.selected_button = QPushButton("Convert selected")
        self.selected_button.clicked.connect(self.convert_selected)
        self.update_button = QPushButton("Update tags")
        self.update_button.clicked.connect(lambda: self.update_tags())

        self.log_button = QToolButton(text="Log", checkable=True, autoRaise=True)
        self.log_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.log_button.setArrowType(Qt.RightArrow)
        self.log_button.toggled.connect(self._show_log)
        self.log = widgets.LogView(readOnly=True, maximumBlockCount=5000)
        self.log.setLineWrapMode(widgets.LogView.NoWrap)
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.log.setMinimumHeight(60)
        self.debug, self.debugging = QCheckBox("Debug log"), threading.Event()
        self.debug.setToolTip("Also logs the ffmpeg commands and output, for finding problems. It "
                              "can be switched on while books are converted.")
        self.debug.toggled.connect(self._switch_debugging)
        self.debug.setChecked(self.store.value("Log/detailed", False, bool))
        self.log_open = QPushButton("Open log file")
        self.log_open.clicked.connect(self._open_log_file)
        self.log_panel = QWidget()
        below = QHBoxLayout()
        below.addWidget(self.debug)
        below.addStretch()
        below.addWidget(self.log_open)
        panel = QVBoxLayout(self.log_panel)
        panel.addWidget(self.log, 1)
        panel.addLayout(below)
        self.log_panel.hide()

        grid = QGridLayout()
        grid.addWidget(QLabel("Output folder:"), 0, 0)
        grid.addWidget(self.output, 0, 1)
        grid.addWidget(self.browse, 0, 2)
        grid.addWidget(self.open_output, 0, 3)
        grid.addLayout(places, 1, 1, 1, 3)
        grid.addWidget(QLabel("Encoder:"), 2, 0)
        grid.addWidget(self.summary, 2, 1)
        grid.addWidget(self.opus_button, 2, 2, 1, 2)
        grid.addLayout(options, 3, 0, 1, 4)
        grid.addWidget(self.remove_done, 4, 0, 1, 2)
        grid.addWidget(self.update_button, 4, 2, 1, 2)
        grid.addWidget(QLabel("All books:"), 5, 0)
        grid.addLayout(bars[0], 5, 1)
        grid.addWidget(self.start_button, 5, 2, 1, 2)
        grid.addWidget(QLabel("This book:"), 6, 0)
        grid.addLayout(bars[1], 6, 1)
        grid.addWidget(self.selected_button, 6, 2, 1, 2)
        grid.addWidget(self.left, 7, 0, 1, 4)
        grid.addWidget(self.log_button, 8, 0)
        self.puzzle = SourcesButton()
        self.puzzle.clicked.connect(lambda: self.show_sources())
        corner = QHBoxLayout()
        corner.addStretch()
        self.theme = ThemeButton(self.store)
        corner.addWidget(self.theme)
        corner.addWidget(self.puzzle)
        grid.addLayout(corner, 8, 2, 1, 2)

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.addWidget(self.warning_bar)
        layout.addLayout(top)
        layout.addWidget(self.books, 1)
        layout.addLayout(grid)
        # The line above the log can be dragged.
        self.splitter = QSplitter(Qt.Vertical, childrenCollapsible=False)
        self.splitter.addWidget(body)
        self.splitter.addWidget(self.log_panel)
        self.splitter.setStretchFactor(0, 1)
        self.setCentralWidget(self.splitter)
        self.start_maximized = settings.restore_place(self)
        self.info_height = self.store.value("Window/book_height", 250, int)
        self.books.setSizes([max(200, self.height() - self.info_height - 230), self.info_height])
        self.info.splitter.setSizes(settings.numbers("book_dividers", 2) or [640, 360])
        self.info.collapsed.connect(self._collapsed)
        if self.store.value("Window/book_collapsed", False, bool):
            self.info.collapse(True)
        self.log_height = max(100, self.store.value("Window/log_height", 220, int))

    def _collapsed(self, on):
        """The list gets the height of the details, and gives it back when they are shown again."""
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
            new = sum(chosen.estimate(self._work(row), row.book.cover_size) for row in rows)
            which = ("the whole list" if len(rows) == len(self.rows) and len(rows) > 1 else
                     "the selected book" if len(rows) == 1 else f"{len(rows)} selected books")
            return f"{size_text(old)} to about {size_text(new)} for {which}"

        dialog = OpusDialog(self.settings, self, size)
        if dialog.exec():
            self.settings = dialog.settings()
            settings.save_opus(self.store, self.settings)
            self._refresh()

    def _find_ffmpeg(self):
        try:
            self.tools = engine.find_tools()
            self.warning_bar.hide()
            self._log(f"Using ffmpeg {self.tools.version}: {self.tools.ffmpeg}")
        except (engine.ConversionError, OSError) as error:
            self.tools = None
            self.warning.setText(f"{error} BUILDING.md says how to get it.")
            self.warning_bar.show()
        self._refresh()

    # ---- adding and removing books

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and self.tools and not self.running:
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        event.acceptProposedAction()
        self.add_paths(paths)

    def _choose_files(self):
        pattern = " ".join("*" + e for e in sorted(engine.EXTENSIONS))
        paths, _ = QFileDialog.getOpenFileNames(self, "Add audiobooks", "",
                                                f"Audiobooks ({pattern})")
        self.add_paths(paths)

    def _choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Add a folder of audiobooks")
        self.add_paths([folder] if folder else [])

    def add_paths(self, paths):
        if not paths or not self.tools:
            return
        first = Path(paths[0])
        if not self.output.text().strip():
            folder = first if first.is_dir() else first.parent
            self.output.setText(str(folder / engine.OUTPUT_FOLDER))
        known = self._originals()
        self.reading += 1
        self._refresh()
        threading.Thread(target=self._read, daemon=True,
                         args=(paths, self.output.text().strip(), known, self.tools)).start()

    def _originals(self):
        return {engine.real(path) for row in self.rows for path in row.book.originals}

    def _read(self, paths, output, known, tools):
        found, folder, waiting = 0, None, []

        def show():
            """The files of a folder that could be one book are shown once all of them are known."""
            for book in self.joins.arrange(waiting):
                self.signals.book_read.emit(book)
            waiting.clear()
        for path, subfolder in engine.find_books(paths, output):
            if path.parent != folder:
                show()
                folder = path.parent
            if self.closing.is_set():
                return
            found += 1
            if engine.real(path) in known:
                continue
            known.add(engine.real(path))
            try:
                book = engine.read_book(path, tools, subfolder)
            except Exception as error:
                self.signals.read_failed.emit(path.name, str(error))
                continue
            if self.joins.waits(book):
                waiting.append(book)
            else:
                self.signals.book_read.emit(book)
        show()
        self.signals.reading_done.emit(found)

    def _book_read(self, book):
        # Two quick drops of the same folder are read at the same time.
        if self._originals() & {engine.real(path) for path in book.originals}:
            return
        self.edits.apply(book)
        self.model.add(Row(book))
        self._refresh()
        if len(self.rows) == 1:
            self.table.selectRow(0)

    def _read_failed(self, name, error):
        QMessageBox.warning(self, NAME, f"{name} could not be read, so it was left out.\n\n{error}")

    # ---- the list of the last time, and files that are gone

    def restore_list(self):
        """Show the books of the last time at once, and then look whether their files are there."""
        self.restoring = self.unchecked = True
        self.reading += 1
        self._refresh()

        def work():
            books, bad = self.list.load()
            if not self.closing.is_set():
                self.signals.list_loaded.emit(books, bad)
        threading.Thread(target=work, daemon=True).start()

    def _list_loaded(self, books, bad):
        known = self._originals()
        rows = [Row(book) for book in books
                if not known & {engine.real(path) for path in book.originals}]
        for row in rows:
            self.edits.apply(row.book)
        self.restoring = False
        self.model.add(*rows)
        self.saving.start()
        self.reading -= 1
        if rows and not self.output.text().strip():
            # As when the first book was added.
            book = rows[0].book
            folder = book.path.parents[min(len(book.subfolder.parts), len(book.path.parents) - 1)]
            self.output.setText(str(folder / engine.OUTPUT_FOLDER))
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
        for row, book, gone, new in found:
            if row not in rows or row.book is not book or self.running:
                continue        # it was removed, or is something else now
            if new:
                self.edits.apply(new)
                row.book, different = new, True
                self.saving.start()
            different |= self._mark(row, gone)
        if different:
            self.covers.forget()        # one that could not be read is there again
        if different or first:
            self._refresh()
            self._show_details()
        if self.check_wanted:
            self.check_files()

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
        if gone:
            row.status, row.detail = MISSING, self._about_missing(row.book, gone)
        elif row.status == MISSING:
            row.status, row.detail = "Ready", ""
            if row.saved:
                row.status = "Tags changed" if row.has_unsaved_edits() else "Done"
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
            self.model.remove([row for row in self.rows if row.status == MISSING])
            self._selection_changed()
            self._refresh()

    def _reading_done(self, found):
        self.reading -= 1
        self._refresh()
        self.check_files()      # one that was missing may be among them
        if not found:
            self.left.setText("There were no audiobooks in what you added. Folders named Converted "
                              "are left out.")

    def _remove_selected(self):
        if not self.running:
            self.model.remove(self.table.selected_rows())
            self._selection_changed()
            self._refresh()

    def _clear(self):
        self.model.remove(list(self.rows))
        self._selection_changed()
        self._refresh()

    # ---- editing

    def _edited(self, rows):
        try:
            self.edits.remember([row.book for row in rows])
        except OSError as error:
            self.left.setText(f"The changes could not be saved for the next start. {error}")
        for row in rows:
            if row.status == "Done" and row.has_unsaved_edits():
                row.status = "Tags changed"
                row.detail = "Update tags writes them into the converted book. The audio stays as it is."
            elif row.status == TAGS_UPDATED and row.book.is_edited():
                row.status, row.detail = "Ready", ""
            elif row.status == "Tags changed" and not row.has_unsaved_edits():
                row.status, row.detail = "Done", ""
        self.model.refresh()
        self._selection_changed()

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
        if not dialog.exec():
            return
        book = (joining.change(old, dialog.files, dialog.chapters_from) if old
                else joining.join(dialog.files, dialog.chapters_from))
        if book is old:
            return
        self._remember_joins(self.joins.join, book)
        self._exchange(rows, [book])

    def separate_books(self):
        rows = [row for row in self._editable_rows() if row.book.files]
        files = []
        for row in rows:
            self._remember_joins(self.joins.separate, row.book)
            for file in row.book.files:
                file.undo_edits()
                self.edits.apply(file)
                files.append(file)
        self._exchange(rows, files)

    def _remember_joins(self, what, book):
        try:
            what(book)
        except OSError as error:
            self._log(f"joined.json could not be written: {error}")

    def _exchange(self, rows, books):
        """Other rows for the same files."""
        self.model.remove(rows)
        new = [Row(book) for book in books]
        for row in new:
            self.model.add(row)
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
            # In the order that the list has now. Saving a book may give it another place.
            order = [row for row in self.table.ordered_rows() if row.status != MISSING]
            by_book = {id(row.book): row for row in order}
            editor = TagEditor([row.book for row in rows], self, self.fields, self.lookup,
                               start, [row.book for row in order])
            editor.fields_changed.connect(self.set_fields)
            editor.saved.connect(lambda books: self._edited([by_book[id(b)] for b in books]))
            editor.exec()
            if len(rows) == 1 and (last := by_book[id(editor.books[0])]) is not rows[0]:
                self.table.show_row(last)
            self._remember_lookup()

    # ---- newer files of the lookup sources

    def _stored(self, name):
        try:
            found = json.loads(self.store.value(f"Lookup/{name}", "{}", str))
            return found if isinstance(found, dict) else {}
        except ValueError:
            return {}

    def _load_sources(self):
        source_files.forget()
        self.source_problems = {}
        return source_files.load(self.sources, self._log, self.source_problems)

    def check_sources(self, online=True):
        """Look at the files and for newer ones, in the background. Nothing changes without a yes."""
        known, problems = self._stored("known_files"), dict(self.source_problems)
        self.source_check += 1
        number = self.source_check

        def debug(text):
            if self.debugging.is_set():
                self.signals.log.emit(text)

        def work():
            found = source_files.check(self.sources, known, problems, online, debug)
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
        window = self.sources_window = SourcesDialog(self, asking)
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
        self._check_sources_again()
        if failed:
            QMessageBox.warning(self.sources_window, "Lookup sources", "These do not work, so nothing "
                                "was changed for them:\n\n" + "\n".join(failed))

    def _remember_lookup(self):
        self.store.setValue("Lookup/source", self.lookup.source)
        self.store.setValue("Lookup/store", self.lookup.region)

    def look_up_cover(self):
        rows = self._editable_rows()
        if rows and can_look_up(self.lookup, self):
            dialog = LookupDialog([row.book for row in rows], self.fields, self.lookup, self, True)

            def use(number, choice):
                rows[number].book.set_cover(choice.cover)
                self._edited([rows[number]])
            dialog.taken.connect(use)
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
        self._edited(rows)

    def undo_edits(self):
        rows = self._editable_rows()
        for row in rows:
            row.book.undo_edits()
        self._edited(rows)

    def choose_cover(self):
        if not self._editable_rows():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose a cover", str(self._editable_rows()[0].book.path.parent),
            "Pictures (*.jpg *.jpeg *.png *.webp *.bmp *.gif)")
        if path:
            self._offer_cover(Path(path).read_bytes())

    def compress_cover(self):
        rows = self._editable_rows()
        data = engine.read_cover(rows[0].book, self.tools) if len(rows) == 1 else None
        if data:
            self._offer_cover(data)

    def _offer_cover(self, data):
        if QImage.fromData(data).isNull():
            QMessageBox.warning(self, NAME, "This picture could not be read.")
            return
        dialog = CoverDialog(data, self)
        if dialog.exec():
            self.set_cover(dialog.data)

    def set_cover(self, data):
        rows = self._editable_rows()
        for row in rows:
            row.book.set_cover(data)
        self._edited(rows)

    def save_cover(self):
        book = self.table.selected_rows()[0].book
        data = engine.read_cover(book, self.tools)
        ending = ".png" if data.startswith(b"\x89PNG") else ".jpg"
        path, _ = QFileDialog.getSaveFileName(self, "Save the cover", book.path.stem + ending)
        if path:
            Path(path).write_bytes(data)

    # ---- menus

    def _cover_menu(self):
        rows, menu = self.table.selected_rows(), QMenu(self)
        free = bool(self._editable_rows())
        one = len(rows) == 1 and rows[0].book.has_cover and (
            rows[0].status != MISSING or bool(rows[0].book.new_cover))
        menu.addAction("Choose another cover…", self.choose_cover).setEnabled(free)
        menu.addAction("Look up cover online…", self.look_up_cover).setEnabled(free)
        menu.addAction("Convert or shrink this cover…", self.compress_cover).setEnabled(
            free and one)
        menu.addAction("Save this cover as…", self.save_cover).setEnabled(one)
        menu.addAction("Remove cover", lambda: self.set_cover(b"")).setEnabled(
            free and any(row.book.has_cover for row in rows))
        return menu

    def _book_menu(self):
        rows, menu = self.table.selected_rows(), QMenu(self)
        free, here = bool(self._editable_rows()), all(row.status != MISSING for row in rows)
        one = len(rows) == 1
        menu.addAction("Edit tags…", lambda: self.edit_tags()).setEnabled(free)
        menu.addAction("Swap author and narrator", self.swap_author_and_narrator).setEnabled(
            free and any(row.book.can_swap() for row in rows))
        menu.addAction("Choose cover…", self.choose_cover).setEnabled(free)
        menu.addAction("Undo all edits", self.undo_edits).setEnabled(
            free and any(row.book.is_edited() for row in rows))
        if len(rows) > 1:
            menu.addAction("Join into one book…", self.join_books).setEnabled(free and here)
        elif one and rows[0].book.files:
            menu.addAction("Order of the files…", self.join_books).setEnabled(free)
        if any(row.book.files for row in rows):
            menu.addAction("Separate again", self.separate_books).setEnabled(free)
        menu.addSeparator()
        menu.addAction("Convert selected", self.convert_selected).setEnabled(
            free and self.start_button.isEnabled())
        menu.addAction("Update tags", self.update_tags).setEnabled(
            free and self._why_no_update(rows) == "")
        menu.addSeparator()
        menu.addAction("Show in Explorer" if sys.platform == "win32" else "Show in folder",
                       lambda: self._reveal(rows[0].book.originals[0])).setEnabled(
            one and here)
        target = self._targets().get(rows[0]) if one and not self.output_away else None
        menu.addAction("Show converted file", lambda: self._reveal(target)).setEnabled(
            bool(target and target.exists()))
        menu.addSeparator()
        menu.addAction("Remove from list\tDel", self._remove_selected).setEnabled(
            bool(rows) and not self.running)
        menu.addAction("Remove missing books", self._remove_missing).setEnabled(
            not self.running and any(row.status == MISSING for row in self.rows))
        return menu

    @staticmethod
    def _reveal(path):
        if sys.platform == "win32":
            subprocess.Popen(f'explorer /select,"{path}"')
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    # ---- showing things

    def _limit(self):
        return self.clip_minutes.value() if self.clip.isChecked() else 0

    def _work(self, row):
        """Seconds of audio to convert for this book."""
        limit = self._limit() * 60
        return min(row.book.duration, limit) if limit else row.book.duration

    def _refresh(self):
        self.summary.setText(self.settings.summary())
        if not self.running:
            self._look_at_targets()
        size = new = 0
        for row in self.rows:
            row.estimate = self.settings.estimate(self._work(row), row.book.cover_size)
            size, new = size + row.book.size, new + (row.new_size or row.estimate)
        self.model.refresh()
        text = f"{len(self.rows)} book{'' if len(self.rows) == 1 else 's'}"
        if self.rows:
            text += (f", {clock(sum(r.book.duration for r in self.rows))}, "
                     f"{size_text(size)} to about {size_text(new)}")
        self.count.setText("Reading files…   " + text if self.reading else text)

        for widget in (self.add_files, self.add_folder):
            widget.setEnabled(not self.running and self.tools is not None)
        self.clear.setEnabled(not self.running and bool(self.rows))
        for widget in (self.opus_button, self.replace, self.split, self.processes):
            widget.setEnabled(not self.running)
        for widget in (self.output, self.browse, self.keep_folders):
            widget.setEnabled(not self.running and self._where() == engine.FOLDER)
        self.open_output.setEnabled(self._where() == engine.FOLDER)
        self.beside.setEnabled(not self.running and not self.in_place.isChecked())
        # The first few minutes of a book must never take the place of the whole.
        self.in_place.setEnabled(not self.running and not self.clip.isChecked())
        self.clip.setEnabled(not self.running and not self.in_place.isChecked())
        self.clip_minutes.setEnabled(not self.running and self.clip.isChecked())
        self.start_button.setText("Stop" if self.running else "Convert all")
        self.start_button.setEnabled(self.running and not self.stop.is_set() or self._is_ready())
        self._count_selected()
        self.model.lock(self.running)

    def _why_no_update(self, rows):
        """Why the tags of these books cannot be updated now, or an empty text."""
        if self.running:
            return "Wait until the books are finished."
        if not self._is_ready():
            return "There are no books yet." if not self.reading else "Wait until all files are read."
        if not any(row.status != MISSING and (row.there or self._has_own_edits(row)) for row in rows):
            return ("There is nothing to update: no book has a converted file, and no .m4b, .m4a, .mp4 or "
                    ".opus file was edited.")
        return ""

    @staticmethod
    def _has_own_edits(row):
        """Whether there are edits that can be written into the file of the book itself."""
        return engine.can_hold_tags(row.book) and row.book.is_edited()

    def _where(self):
        """Where the converted books go."""
        if self.in_place.isChecked():
            return engine.REPLACE
        return engine.NEXT_TO if self.beside.isChecked() else engine.FOLDER

    def _made_with(self, target):
        return target, asdict(self.settings), self._limit()

    def _look_at_targets(self):
        """Bring every row in line with the file that it would be converted to now."""
        if self.unchecked or self.output_away:
            return              # looking could take long, for example on a network drive
        targets = self._targets()
        originals = self._originals()
        for row in self.rows:
            target = targets.get(row)
            if row.status == MISSING and target is None:
                row.there = False
                continue
            in_place = self._where() == engine.REPLACE and engine.is_converted(row.book)
            size = (target.stat().st_size if target and target.is_file()
                    and (in_place or target.resolve() not in originals) else 0)
            row.there = bool(size) and not in_place
            if row.made and row.made[0] != target:
                # For example after a test with only the first minutes.
                row.made = row.saved = None
                if row.status != MISSING:
                    row.status, row.detail = "Ready", ""
            if row.status in ("Ready", "Already converted"):
                row.status = "Already converted" if size else "Ready"
                row.detail = ("" if not size else "This file is Opus already." if in_place
                              else f"Already there: {target}")
            # A file that will be replaced only tells the new size if it was made the same way.
            same = not self.replace.isChecked() or row.made == self._made_with(target)
            row.new_size = size if same else 0

    def _selection_changed(self):
        self._show_details()
        self._count_selected()

    def _count_selected(self):
        rows = self.table.selected_rows()
        count = len(rows)
        self.selected_button.setText(f"Convert selected ({count})" if count else "Convert selected")
        self.selected_button.setEnabled(self._is_ready() and count > 0)
        why = self._why_no_update(rows or self.rows)
        self.update_button.setText(f"Update tags ({count})" if count else "Update tags")
        self.update_button.setEnabled(not why)
        self.update_button.setToolTip(widgets.wrap(why or (
            "Writes the tags into the converted book, or into the file itself if it was not converted. The "
            "sound is not changed. It is for the selected books, or for all if none is selected. Ctrl+A "
            "selects all.")))

    def _is_ready(self):
        return bool(not self.running and self.rows and self.tools and not self.reading)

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
        now = time.strftime("%H:%M:%S  ")
        self.log.appendPlainText("\n".join(now + line for line in text.splitlines()))
        for line in text.splitlines():
            self.log_file.handle(logging.makeLogRecord({"msg": line}))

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

    def _choose_output(self):
        folder = QFileDialog.getExistingDirectory(self, "Where should the converted books go?",
                                                  self.output.text())
        if folder:
            self.output.setText(str(Path(folder)))
            self._remember_output()

    def _remember_output(self):
        # With / between folders, because \\ would be written twice in the file.
        text = self.output.text().strip()
        self.store.setValue("Conversion/output_folder", Path(text).as_posix() if text else "")

    def _open_output(self):
        folder = Path(self.output.text().strip())
        if self.output.text().strip() and folder.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        else:
            self.left.setText("The output folder does not exist yet. It is made when you start.")

    # ---- converting

    def _targets(self, again=None):
        """Where each book goes. Always planned for the whole list, so that names stay the same.

        again says whether books are encoded again that are Opus already.
        """
        again = self.replace.isChecked() if again is None else again
        output = Path(self.output.text().strip()).expanduser()
        if self._where() == engine.FOLDER and not output.is_absolute():
            return {}
        # Next to a file that is gone, there is nothing to find.
        rows = [row for row in self.rows
                if row.status != MISSING or self._where() == engine.FOLDER]
        return dict(zip(rows, engine.plan_targets(
            [row.book for row in rows], output, self.settings, self._limit(), self._where(),
            self.keep_folders.isChecked(), self.made, again)))

    def convert_selected(self):
        if not self.running:
            self._start(self.table.selected_rows(), True)

    def update_tags(self):
        """Write the tags of the selected books, or of all, without encoding anything."""
        rows = self.table.selected_rows() or self.table.ordered_rows()
        if not self._why_no_update(rows):
            self._start(rows, update=True)

    def _start_or_stop(self):
        if self.running:
            self.stop.set()
            self.left.setText("Stopping…")
            self._refresh()
            return
        self._start(self.table.ordered_rows())

    def _start(self, rows, chosen=False, update=False):
        """chosen says that the user selected just these books. With update, only tags are written."""
        targets = self._targets(again=False if update else None)
        replacing = self._where() == engine.REPLACE and not update
        if not update and not targets and any(row.status != MISSING for row in rows):
            QMessageBox.information(self, NAME, "Choose an output folder first.")
            return
        minutes = self._limit()
        originals = self._originals()
        self.job, self.left_out, self.updating = [], 0, update
        self.not_converted = self.no_edits = 0
        self.outcome = {}
        for row in rows:
            target = targets.get(row)
            if update and row.status != MISSING:
                if not (target and target.is_file() and target.resolve() not in originals):
                    # There is no converted file, so it is about the file of the book itself.
                    target = row.book.path if self._has_own_edits(row) else None
                if target:
                    self.outcome[row] = row.status
                    row.seconds, row.started, row.parts, row.share = 0, 0, None, 0
                    row.status, row.detail = "Waiting", ""
                    self.job.append((row, target, True))
                elif engine.can_hold_tags(row.book):
                    self.no_edits += 1
                else:
                    self.not_converted += 1
                continue
            finished = (row.status == "Done" and row.made == self._made_with(target)
                        and not row.has_unsaved_edits() and target.exists())
            if finished and (replacing or self.was_stopped and not chosen):
                continue        # nothing would change, so go on with the others
            if row.status == MISSING:
                self.left_out += 1
                continue
            row.seconds, row.started, row.detail, row.parts, row.share = 0, 0, "", None, 0
            if not replacing and target.resolve() in originals:
                row.status = "Not converted"
                row.detail = "The output would replace an original. Choose another output folder."
                continue
            # An original that will be replaced is there too, but is not converted yet.
            there = target.exists() and (not replacing or engine.is_converted(row.book))
            if there and not self.replace.isChecked() and not row.has_unsaved_edits():
                row.status, row.detail = "Already converted", f"Already there: {target}"
            else:
                row.status = "Waiting"
                only_tags = there and not self.replace.isChecked()
                self.job.append((row, target, only_tags))
        self.model.refresh()
        self._show_details()
 
        if not self.job and update:
            self.left.setText(self._say_updated())
            return
        if not self.job:
            self.left.setText("Nothing to do." + self._say_left_out() if self.left_out else
                              "Nothing to do. These books are already converted.")
            return
        if replacing and not self._may_replace():
            for row, _, _ in self.job:
                row.status = "Tags changed" if row.saved and row.has_unsaved_edits() else "Ready"
            self.job = []
            self._refresh()
            return

        self.running, self.started = True, time.monotonic()
        if not update:
            self.was_stopped = False
        self.stop.clear()
        self._show_progress()
        self.left.setText("Starting…")
        self._refresh()
        threading.Thread(target=self._convert_all, daemon=True,
                         args=(list(self.job), self.settings, minutes, self.tools,
                               self.processes.value(), self.split.isChecked(),
                               replacing, update)).start()

    def _say_left_out(self):
        return "" if not self.left_out else (
            f" {self.left_out} book{' was' if self.left_out == 1 else 's were'} left out, because "
            f"{'its' if self.left_out == 1 else 'their'} files were not found.")

    def _may_replace(self):
        files = sum(len(row.book.originals) for row, _, _ in self.job)
        count = "1 original" if len(self.job) == 1 else f"{len(self.job)} originals"
        if files > len(self.job):
            count = (f"the {files} files of " + ("1 book" if len(self.job) == 1
                                                 else f"{len(self.job)} books"))
        answer = QMessageBox.question(
            self, NAME, f"Replace {count} with the converted files?\n\nEach original goes to the "
                        "recycle bin once its new file is complete and was checked.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return answer == QMessageBox.Yes

    @staticmethod
    def _trash(path):
        done = QFile.moveToTrash(str(path))
        return done[0] if isinstance(done, tuple) else done

    def _say_updated(self):
        """What came out of updating the tags."""
        def books(count, one, more):
            return f" {count} {one if count == 1 else more}" if count else ""

        ends = [self.outcome.get(row) for row, _, _ in self.job]
        good, bad = ends.count(UPDATED), ends.count(FAILED)
        gone = sum(row.status == MISSING for row, _, _ in self.job)
        text = f"Updated {good} book{'' if good == 1 else 's'}."
        text += books(ends.count(SAME), "was already up to date.", "were already up to date.")
        text += books(self.no_edits, "has no edits.", "have no edits.")
        text += books(self.not_converted, "has not been converted yet.", "have not been converted yet.")
        text += books(ends.count(OTHER), "was left alone, because its converted file has another length.",
                      "were left alone, because their converted files have another length.")
        text += books(bad, "failed. Select it to see why.", "failed. Select one to see why.")
        if self.stop.is_set() and self.job:
            left = len(self.job) - good - bad - gone - ends.count(SAME) - ends.count(OTHER)
            text = "Stopped. " + text + books(left, "was not looked at.", "were not looked at.")
        return text + self._say_left_out()

    def _convert_all(self, job, settings, minutes, tools, processes, split, replacing, update=False):
        def work(number, row, target, only_tags):
            name = row.book.title or row.book.path.stem

            def log(text):
                self.signals.log.emit("\n".join(f"{name}: {t}" for t in text.splitlines()))

            turns[number].wait()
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
                stage = lambda text: self.signals.stage.emit(row, text)
                same_file = row.made and row.made[0] == target
                # Not for what follows once a finished file is in its place.
                can_stop = tools.until(self.stop, log)
                if update and target == row.book.path:
                    log("Writing the tags into the file itself")
                    stage(engine.WRITING)
                    engine.save_tags(row.book, can_stop)
                    self.outcome[row] = UPDATED
                    self.signals.replaced.emit(row, engine.read_book(target, tools, row.book.subfolder))
                    self.signals.finished.emit(row, TAGS_UPDATED, f"The tags were written into {target}")
                    return
                if update:
                    stage(engine.CHECKING)
                    try:
                        needed = engine.needs_update(row.book, target, can_stop, minutes)
                    except engine.OtherLength as error:
                        log(f"The tags were not updated, because the {error}")
                        self.outcome[row] = OTHER
                        self.signals.finished.emit(
                            row, "Already converted" if before == "Done" else before,
                            "The converted file has another length, so it was left alone.")
                        return
                    if not needed:
                        self.outcome[row] = SAME
                        row.new_size = target.stat().st_size
                        row.made = row.made if same_file else (target, None, minutes)
                        self.signals.finished.emit(row, "Done", "The tags were already up to date.")
                        return
                if only_tags:
                    log("Updating the tags and the cover")
                    stage(engine.WRITING)
                    try:
                        if replacing:
                            engine.copy_file(row.book.path, place, can_stop)
                        engine.update_tags(row.book, place, can_stop, minutes)
                    except BaseException:
                        if replacing:
                            place.unlink(missing_ok=True)       # the original is still there
                        raise
                else:
                    length = min(row.book.duration, minutes * 60 or row.book.duration)
                    engine.convert(row.book, place, settings, tools, minutes,
                                   lambda parts: self.signals.progress.emit(row, parts),
                                   self.stop, engine.count_parts(length, processes) if split else 1,
                                   parts_pool, log, turns[number + 1].set,
                                   self.debugging.is_set, stage)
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
                    row.made = target, None if only_tags else asdict(settings), minutes
                took, facts = max(time.monotonic() - began, 0.1), size_text(row.new_size)
                if not only_tags:
                    rate = (row.new_size - cover_size) / 125 / max(length, 1)
                    facts += f", {rate:.1f} kbps, {length / took:.0f}x speed"
                log(f"Done in {took:.1f} s: {facts}, saved as {target}")
                self.outcome[row] = UPDATED
                self.signals.finished.emit(
                    row, "Done", f"All tags, chapters and the cover were checked. "
                                 f"Saved as {target}")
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
        turns = [threading.Event() for _ in range(len(job) + 1)]
        turns[0].set()
        with ThreadPoolExecutor(processes) as parts_pool:
            with ThreadPoolExecutor(processes) as books_pool:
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
            done = sum(row.status not in ("Waiting", *engine.STAGES) for row, _, _ in self.job)
            self.total.show_parts([(done, len(self.job))])
            self.current.show_parts([])
            self.total_percent.setText(f"{self.total.share():.0%}")
            self.current_percent.clear()
            if done:
                self.left.setText(f"{done} of {len(self.job)} books looked at.")
            self._show_outside()
            return
        work = [(row, self._work(row)) for row, _, only_tags in self.job if not only_tags]
        everything = sum(seconds for _, seconds in work)
        self.total.show_parts([(sum(row.seconds for row, _ in work), everything)])
        # The first one that is being encoded, or else one that is about to be ready.
        running = [row for row, _ in work if row.running]
        row = next((r for r in running if r.status not in engine.STAGES), (running or [None])[0])
        name = row.book.title or row.book.path.stem if row else ""
        if row and row.status in engine.STAGES:
            name += f" – {row.status}"
        self.current.show_parts(row.parts or [(0, 1)] if row else [], name)
        self.current.setToolTip(widgets.wrap(row.detail if row else ""))
        for bar, label in ((self.total, self.total_percent), (self.current, self.current_percent)):
            label.setText(f"{bar.share():.0%}" if bar.parts else "")
        self._show_outside()

    def _show_stage(self, row, stage):
        if row.status not in ("Done", "Failed", "Stopped"):
            row.status, row.detail = stage, ""
            self.model.refresh(row)
            if self.table.selected_rows() == [row]:
                self.info.show_status(row)
            self._show_progress()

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
                          f"finished, {clock((work - row.seconds) / speed)} left")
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
                              f"{clock(everything)} converted in {clock(elapsed)}, about "
                              f"{clock((everything - done) / speed)} left, {speed:.0f}x speed")

    def _replaced(self, row, book):
        """The original is gone. From now on, this row is about the converted book."""
        self.edits.forget(row.book)
        self.covers.forget()
        if row.book.files:
            self._remember_joins(self.joins.forget, row.book)
        row.book = book
        self.saving.start()

    def _finished(self, row, status, detail):
        row.status, row.detail = status, detail
        if status in ("Done", "Failed", MISSING) or self.updating:
            row.seconds, row.parts = self._work(row), None
            self._show_progress()
        if status == "Done":
            row.saved = row.edits()
            target = next(target for r, target, _ in self.job if r is row)
            if target and target != row.book.path and not self._limit():
                self._remember_made(row, target)
        self.model.refresh(row)
        if row in self.table.selected_rows():
            self._show_details()

    def _remember_made(self, row, target):
        try:
            self.made.remember(row.book, target)
        except OSError as error:
            self._log(f"converted.json could not be written: {error}")

    def _all_done(self):
        self.running = False
        self.outside.finish(any(row.status == "Failed" for row, _, _ in self.job))
        if not self.isActiveWindow() and not self.stop.is_set():
            QApplication.alert(self, 1000)
        if self.closing.is_set():
            self.close()
            return
        good = sum(r.status == "Done" for r, _, _ in self.job)
        bad = sum(r.status == "Failed" for r, _, _ in self.job)
        gone = sum(r.status == MISSING for r, _, _ in self.job)
        self.left_out += gone
        if self.updating:
            self.left.setText(self._say_updated())
            for bar, label in ((self.total, self.total_percent), (self.current, self.current_percent)):
                bar.show_parts([])
                label.clear()
            self._refresh()
            return
        text = f"{good} of {len(self.job)} books converted and checked."
        seconds = time.monotonic() - self.started
        audio = sum(r.seconds for r, _, tags in self.job if not tags)
        if audio and good:
            text = text[:-1] + f" in {clock(seconds)}, {audio / max(seconds, 0.1):.0f}x speed."
        if bad:
            text += f" {bad} failed. Select one to see why."
        self.was_stopped = self.stop.is_set()
        if self.was_stopped:
            left = len(self.job) - good - bad - gone
            text = (f"Stopped. {good} of {len(self.job)} books are finished"
                    + (f", {bad} failed" if bad else "")
                    + (f" and {left} not. Convert all starts those from the beginning."
                       if left else "."))
            for bar, label in ((self.total, self.total_percent),
                               (self.current, self.current_percent)):
                bar.show_parts([])
                label.clear()
        text += self._say_left_out()
        done = [row for row, _, _ in self.job if row.status == "Done"]
        if self.remove_done.isChecked() and done:
            names = [row.book.title or row.book.path.stem for row in done]
            more = f" and {len(names) - 3} more" if len(names) > 3 else ""
            text += f" Removed from the list: {', '.join(names[:3])}{more}."
            self._log("Removed from the list: " + ", ".join(names))
            self.model.remove(done)
            self._show_details()
        self.left.setText(text)
        self._refresh()

    def closeEvent(self, event):
        if self.running and not self.closing.is_set():
            answer = QMessageBox.question(self, NAME, "Books are still being converted. Stop and "
                                                      "close? Finished books are kept.")
            if answer != QMessageBox.Yes:
                event.ignore()
                return
        self._save_list()
        self.closing.set()
        self._save_columns()
        settings.save_place(self)
        self.store.setValue("Window/book_height", self.info_height if self.info.is_collapsed
                            else self.info.height())
        if not self.info.is_collapsed:
            self.store.setValue("Window/book_dividers", self.info.splitter.sizes())
        self.store.setValue("Window/log_height", self.log_panel.height()
                            if self.log_button.isChecked() else self.log_height)
        if self.running:
            # Close once ffmpeg has stopped and the unfinished files are gone.
            self.stop.set()
            self.hide()
            event.ignore()


def color_boxes():
    """On Windows, Qt fills boxes in blue also when they are not ticked."""
    if QApplication.palette("QCheckBox") != QApplication.palette():
        QApplication.setPalette(QApplication.palette(), "QCheckBox")


def use_style(app, name="auto"):
    app.setStyle("Fusion")
    theme.use(name)
    color_boxes()


def main():
    if sys.platform == "win32":
        import ctypes
        # Otherwise the taskbar shows the icon of Python.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VoiceConverter")
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(ICON)))
    app.setApplicationName(NAME)
    store, notes = open_store()
    use_style(app, store.value("Window/theme", "auto", str))
    window = Window(store)
    for note in notes:
        window._log(note)

    def crashed(kind, error, trace):
        text = "".join(traceback.format_exception(kind, error, trace))
        window.signals.log.emit("Something went wrong in the app itself:\n" + text)

    sys.excepthook = crashed
    threading.excepthook = lambda args: crashed(args.exc_type, args.exc_value, args.exc_traceback)
    window.showMaximized() if window.start_maximized else window.show()
    window.check_sources(window.store.value("Lookup/update_sources", True, bool))
    window.restore_list()
    if len(sys.argv) > 1:
        window.add_paths(sys.argv[1:])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
