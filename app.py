"""The window of the audiobook converter. The converting itself is in engine.py."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontDatabase, QIcon, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSpinBox,
    QToolButton, QVBoxLayout, QWidget,
)

import engine
from dialogs import CoverDialog, OpusDialog, TagEditor
from edits import EditStore
from engine import OpusSettings
from table import BookModel, BookTable, Row, clock, megabytes

NAME = "Voice Audiobook Converter"
ICON = Path(__file__).resolve().parent / "icon.ico"


def open_store(folder=engine.APP_DIR, old=None):
    """The saved settings, which sit next to the app, and a line for the log.

    Older versions kept them in the settings folder of the user. The first start copies them from
    there. That folder is still used where the app may not write next to itself.
    """
    old = old or QSettings(QSettings.IniFormat, QSettings.UserScope, "VoiceConverter",
                           "VoiceConverter")
    before, file = Path(old.fileName()), Path(folder) / "settings.ini"
    try:
        tempfile.TemporaryFile(dir=folder).close()
        if file.exists():
            with open(file, "r+b"):
                pass
        elif before.exists():
            for path in [before.parent / "edits.json", *before.parent.glob("cover-*")]:
                if path.exists() and not (Path(folder) / path.name).exists():
                    shutil.copyfile(path, Path(folder) / path.name)
            shutil.copyfile(before, file)       # last, because it marks the copy as complete
            return (QSettings(str(file), QSettings.IniFormat),
                    f"Copied your settings from {before.parent} to {folder}")
    except OSError as error:
        return old, (f"The settings cannot be saved next to the app, so they are in "
                     f"{before.parent}. {error}")
    return QSettings(str(file), QSettings.IniFormat), f"Settings: {file}"


class CoverLabel(QLabel):
    clicked = Signal()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()


class Signals(QObject):
    """Carries news from the worker threads to the window."""
    book_read = Signal(object)
    read_failed = Signal(str, str)
    reading_done = Signal(int)
    progress = Signal(object, float)
    finished = Signal(object, str, str)
    all_done = Signal()
    log = Signal(str)


class Window(QMainWindow):
    def __init__(self, store):
        super().__init__()
        self.setWindowTitle(NAME)
        self.resize(1200, 760)
        self.setAcceptDrops(True)
        self.store = store
        self.edits = EditStore(Path(self.store.fileName()).parent)
        self.model = BookModel()
        self.model.edited.connect(lambda row: self._edited([row]))
        self.job, self.tools = [], None
        self.reading, self.running = 0, False
        self.stop, self.closing = threading.Event(), threading.Event()
        self.settings = self._load_settings()

        self.signals = Signals()
        self.signals.book_read.connect(self._book_read)
        self.signals.read_failed.connect(self._read_failed)
        self.signals.reading_done.connect(self._reading_done)
        self.signals.progress.connect(self._progress)
        self.signals.finished.connect(self._finished)
        self.signals.all_done.connect(self._all_done)
        self.signals.log.connect(self._log)

        self._build()
        self._find_ffmpeg()
        self._refresh()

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
        self.remove = QPushButton("Remove selected")
        self.clear = QPushButton("Clear list")
        self.add_files.clicked.connect(self._choose_files)
        self.add_folder.clicked.connect(self._choose_folder)
        self.remove.clicked.connect(self._remove_selected)
        self.clear.clicked.connect(self._clear)
        self.count = QLabel()
        top = QHBoxLayout()
        for button in (self.add_files, self.add_folder, self.remove, self.clear):
            top.addWidget(button)
        top.addStretch()
        top.addWidget(self.count)

        self.table = BookTable(self.model)
        try:
            self.table.restore_layout(json.loads(self.store.value("columns", "", str)))
        except (KeyError, TypeError, ValueError):
            pass    # nothing saved yet
        self.table.selectionModel().selectionChanged.connect(self._selection_changed)
        self.table.doubleClicked.connect(lambda _: self.edit_tags())
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(
            lambda point: self._book_menu().exec(self.table.viewport().mapToGlobal(point)))
        QShortcut(QKeySequence.Delete, self.table, self._remove_selected,
                  context=Qt.WidgetShortcut)

        self.cover = CoverLabel(alignment=Qt.AlignCenter)
        self.cover.setFixedSize(150, 150)
        self.cover.setCursor(Qt.PointingHandCursor)
        self.cover.setToolTip("Click to choose another cover. Right-click for more.")
        self.cover.clicked.connect(self.choose_cover)
        self.cover.setContextMenuPolicy(Qt.CustomContextMenu)
        self.cover.customContextMenuRequested.connect(
            lambda point: self._cover_menu().exec(self.cover.mapToGlobal(point)))
        self.swap = QPushButton("Swap author and narrator")
        self.swap.clicked.connect(self.swap_author_and_narrator)
        self.details = QLabel(alignment=Qt.AlignTop | Qt.AlignLeft)
        self.details.setTextFormat(Qt.PlainText)
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        info = QGroupBox("Selected book")
        row = QHBoxLayout(info)
        row.addWidget(self.cover)
        text = QVBoxLayout()
        text.addWidget(self.details, 1)
        text.addWidget(self.swap, 0, Qt.AlignLeft)
        row.addLayout(text, 1)
        info.setFixedHeight(210)

        self.output = QLineEdit(self.store.value("output", "", str))
        self.output.setPlaceholderText("Choose where the converted books go")
        self.output.textEdited.connect(lambda text: self.store.setValue("output", text.strip()))
        self.browse, self.open_output = QPushButton("Select…"), QPushButton("Open")
        self.browse.clicked.connect(self._choose_output)
        self.open_output.clicked.connect(self._open_output)
        self.summary = QLabel()
        self.opus_button = QPushButton("Opus settings…")
        self.opus_button.clicked.connect(self._edit_settings)

        self.clip = QCheckBox("Only convert the first")
        self.clip_minutes = QSpinBox(minimum=1, maximum=60, value=3, suffix=" minutes, as a test")
        self.clip.toggled.connect(self.clip_minutes.setEnabled)
        self.clip.toggled.connect(self._refresh)
        self.clip_minutes.valueChanged.connect(self._refresh)
        self.clip_minutes.setEnabled(False)
        self.replace = QCheckBox("Replace books that are already converted")
        self.replace.setToolTip("A book counts as converted when the output folder has a file with "
                                "its name. Without this, such books are skipped.")
        cores = os.cpu_count() or 2
        self.processes = QSpinBox(minimum=1, maximum=cores,
                                  value=self.store.value("processes", max(1, cores // 2), int))
        self.processes.valueChanged.connect(lambda n: self.store.setValue("processes", n))
        self.split = QCheckBox("Split books")
        self.split.setChecked(self.store.value("split", True, bool))
        self.split.toggled.connect(lambda on: self.store.setValue("split", on))
        self.split.setToolTip("<p>Encodes several parts of a book at the same time and joins them, "
                              "so that one book can use all processes. The cuts are made at quiet "
                              "moments.</p><p>MP3 and Ogg Vorbis books are always done in one "
                              "piece.</p>")
        options = QHBoxLayout()
        options.addWidget(self.clip)
        options.addWidget(self.clip_minutes)
        options.addSpacing(20)
        options.addWidget(self.replace)
        options.addStretch()
        options.addWidget(self.split)
        options.addSpacing(20)
        processes = QLabel("Processes at once:")
        for widget in (processes, self.processes):
            widget.setToolTip("How many copies of ffmpeg run at the same time")
        options.addWidget(processes)
        options.addWidget(self.processes)

        self.total = QProgressBar(maximum=1000)
        self.left = QLabel()
        self.start_button = QPushButton("Convert all")
        self.start_button.setDefault(True)
        self.start_button.clicked.connect(self._start_or_stop)
        self.selected_button = QPushButton("Convert selected")
        self.selected_button.clicked.connect(self.convert_selected)

        self.log_button = QToolButton(text="Log", checkable=True, autoRaise=True)
        self.log_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.log_button.setArrowType(Qt.RightArrow)
        self.log_button.toggled.connect(self._show_log)
        self.log = QPlainTextEdit(readOnly=True, maximumBlockCount=5000)
        self.log.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.log.setFixedHeight(170)
        self.log.hide()

        grid = QGridLayout()
        grid.addWidget(QLabel("Output folder:"), 0, 0)
        grid.addWidget(self.output, 0, 1)
        grid.addWidget(self.browse, 0, 2)
        grid.addWidget(self.open_output, 0, 3)
        grid.addWidget(QLabel("Encoder:"), 1, 0)
        grid.addWidget(self.summary, 1, 1)
        grid.addWidget(self.opus_button, 1, 2, 1, 2)
        grid.addLayout(options, 2, 0, 1, 4)
        grid.addWidget(self.total, 3, 0, 1, 2)
        grid.addWidget(self.start_button, 3, 2, 1, 2)
        grid.addWidget(self.left, 4, 0, 1, 2)
        grid.addWidget(self.selected_button, 4, 2, 1, 2)
        grid.addWidget(self.log_button, 5, 0)
        grid.addWidget(self.log, 6, 0, 1, 4)

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.addWidget(self.warning_bar)
        layout.addLayout(top)
        layout.addWidget(self.table, 1)
        layout.addWidget(info)
        layout.addLayout(grid)
        self.setCentralWidget(body)

    # ---- settings and ffmpeg

    def _load_settings(self):
        try:
            return OpusSettings.from_saved(json.loads(self.store.value("opus", "{}", str)))
        except (TypeError, ValueError):
            return OpusSettings()

    def _edit_settings(self):
        dialog = OpusDialog(self.settings, self)
        if dialog.exec():
            self.settings = dialog.settings()
            self.store.setValue("opus", json.dumps(asdict(self.settings)))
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
        known = {row.book.path.resolve() for row in self.rows}
        self.reading += 1
        self._refresh()
        threading.Thread(target=self._read, daemon=True,
                         args=(paths, self.output.text().strip(), known, self.tools)).start()

    def _read(self, paths, output, known, tools):
        found = 0
        for path, subfolder in engine.find_books(paths, output):
            if self.closing.is_set():
                return
            found += 1
            if path.resolve() in known:
                continue
            known.add(path.resolve())
            try:
                self.signals.book_read.emit(engine.read_book(path, tools, subfolder))
            except Exception as error:
                self.signals.read_failed.emit(path.name, str(error))
        self.signals.reading_done.emit(found)

    def _book_read(self, book):
        # Two quick drops of the same folder are read at the same time.
        if any(row.book.path.resolve() == book.path.resolve() for row in self.rows):
            return
        self.edits.apply(book)
        self.model.add(Row(book))
        self._refresh()
        if len(self.rows) == 1:
            self.table.selectRow(0)

    def _read_failed(self, name, error):
        QMessageBox.warning(self, NAME, f"{name} could not be read, so it was left out.\n\n{error}")

    def _reading_done(self, found):
        self.reading -= 1
        self._refresh()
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
                row.detail = "Convert again to update the tags. The audio stays as it is."
            elif row.status == "Tags changed" and not row.has_unsaved_edits():
                row.status, row.detail = "Done", ""
        self.model.refresh()
        self._show_details()

    def _editable_rows(self):
        return [] if self.running else self.table.selected_rows()

    def edit_tags(self):
        rows = self._editable_rows()
        if rows and TagEditor([row.book for row in rows], self).exec():
            self._edited(rows)

    def swap_author_and_narrator(self):
        rows = self._editable_rows()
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
        dialog = CoverDialog(data, self.store.value("cover_compress", True, bool),
                             self.store.value("cover_quality", 90, int), self)
        if dialog.exec():
            if dialog.usable:
                self.store.setValue("cover_compress", dialog.compress.isChecked())
            self.store.setValue("cover_quality", dialog.quality.value())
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
        free = bool(rows) and not self.running
        one = len(rows) == 1 and rows[0].book.has_cover
        menu.addAction("Choose another cover…", self.choose_cover).setEnabled(free)
        menu.addAction("Compress this cover…", self.compress_cover).setEnabled(free and one)
        menu.addAction("Save this cover as…", self.save_cover).setEnabled(one)
        menu.addAction("Remove cover", lambda: self.set_cover(b"")).setEnabled(
            free and any(row.book.has_cover for row in rows))
        return menu

    def _book_menu(self):
        rows, menu = self.table.selected_rows(), QMenu(self)
        free = bool(rows) and not self.running
        one = len(rows) == 1
        menu.addAction("Edit tags…", self.edit_tags).setEnabled(free)
        menu.addAction("Swap author and narrator", self.swap_author_and_narrator).setEnabled(free)
        menu.addAction("Choose cover…", self.choose_cover).setEnabled(free)
        menu.addAction("Undo all edits", self.undo_edits).setEnabled(
            free and any(row.book.is_edited() for row in rows))
        menu.addSeparator()
        menu.addAction("Convert selected", self.convert_selected).setEnabled(
            free and self.start_button.isEnabled())
        menu.addSeparator()
        menu.addAction("Show in Explorer" if sys.platform == "win32" else "Show in folder",
                       lambda: self._reveal(rows[0].book.path)).setEnabled(one)
        target = self._targets().get(rows[0]) if one else None
        menu.addAction("Show converted file", lambda: self._reveal(target)).setEnabled(
            bool(target and target.exists()))
        menu.addSeparator()
        menu.addAction("Remove from list\tDel", self._remove_selected).setEnabled(free)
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
        size = new = 0
        for row in self.rows:
            row.estimate = self.settings.estimate(self._work(row), row.book.cover_size)
            size, new = size + row.book.size, new + (row.new_size or row.estimate)
        self.model.refresh()
        text = f"{len(self.rows)} book{'' if len(self.rows) == 1 else 's'}"
        if self.rows:
            text += (f", {clock(sum(r.book.duration for r in self.rows))}, "
                     f"{megabytes(size)} to about {megabytes(new)}")
        self.count.setText("Reading files…   " + text if self.reading else text)

        for widget in (self.add_files, self.add_folder):
            widget.setEnabled(not self.running and self.tools is not None)
        for widget in (self.remove, self.clear):
            widget.setEnabled(not self.running and bool(self.rows))
        for widget in (self.output, self.browse, self.opus_button, self.clip, self.replace,
                       self.split, self.processes):
            widget.setEnabled(not self.running)
        self.clip_minutes.setEnabled(not self.running and self.clip.isChecked())
        ready = bool(not self.running and self.rows and self.tools and not self.reading)
        self.start_button.setText("Stop" if self.running else "Convert all")
        self.start_button.setEnabled(self.running and not self.stop.is_set() or ready)
        count = len(self.table.selected_rows())
        self.selected_button.setText(f"Convert selected ({count})" if count else "Convert selected")
        self.selected_button.setEnabled(ready and count > 0)
        self.model.locked = self.running

    def _selection_changed(self):
        self._show_details()
        self._refresh()

    def _show_log(self, on):
        self.log_button.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.log.setVisible(on)
        if not self.isMaximized():      # leave the list as tall as it was
            self.resize(self.width(), self.height() + (180 if on else -180))

    def _log(self, text):
        now = time.strftime("%H:%M:%S  ")
        self.log.appendPlainText("\n".join(now + line for line in text.splitlines()))

    def _show_details(self):
        selected = self.table.selected_rows()
        swapped = [row for row in selected if row.book.looks_swapped()]
        self.swap.setVisible(bool(swapped) and len(swapped) == len(selected))
        self.swap.setEnabled(not self.running)
        if len(selected) != 1:
            self.cover.clear()
            if selected:
                self.cover.setText("Click to set\none cover for all")
            self.details.setText(f"{len(selected)} books selected. Double-click or right-click them "
                                 "to edit all their tags at once." if selected else "")
            return
        row = selected[0]
        book = row.book
        series = f"{book.series}, part {book.part}" if book.series and book.part else book.series
        kbps = f" {book.bitrate // 1000} kbps" if book.bitrate else ""
        lines = [
            f"Title: {book.title or '(none)'}      Author: {book.author or '(none)'}",
            f"Series: {series or '(none)'}      Narrator: {book.narrator or '(none)'}"
            f"      Genre: {book.genre or '(none)'}",
            f"Audio: {book.codec}{kbps}, {len(book.chapters)} chapters, {len(book.tags)} tags",
            f"File: {book.path}",
        ]
        if book.missing():
            lines.append("This book has no " + ", ".join(book.missing()) + ".")
        if book.added:
            lines.append("Filled in for Voice from other tags: " + ", ".join(
                f"{name} = {values[0]}" for name, values in book.added.items()))
        if swapped:
            lines.append("The author and narrator look swapped. Voice would show the narrator as "
                         "the author.")
        lines.append(f"Status: {row.detail or row.status}")
        self.details.setText("\n".join(lines))

        picture = QPixmap()
        try:
            picture.loadFromData(engine.read_cover(book, self.tools) or b"")
        except Exception:
            pass  # only the preview; converting reports real problems
        if picture.isNull():
            self.cover.setText("No cover")
        else:
            self.cover.setPixmap(picture.scaled(self.cover.size(), Qt.KeepAspectRatio,
                                                Qt.SmoothTransformation))

    # ---- output folder

    def _choose_output(self):
        folder = QFileDialog.getExistingDirectory(self, "Where should the converted books go?",
                                                  self.output.text())
        if folder:
            self.output.setText(str(Path(folder)))
            self.store.setValue("output", self.output.text())

    def _open_output(self):
        folder = Path(self.output.text().strip())
        if self.output.text().strip() and folder.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        else:
            self.left.setText("The output folder does not exist yet. It is made when you start.")

    # ---- converting

    def _targets(self):
        """Where each book goes. Always planned for the whole list, so that names stay the same."""
        output = Path(self.output.text().strip()).expanduser()
        if not output.is_absolute():
            return {}
        return dict(zip(self.rows, engine.plan_targets([row.book for row in self.rows], output,
                                                       self.settings, self._limit())))

    def convert_selected(self):
        if not self.running:
            self._start(self.table.selected_rows())

    def _start_or_stop(self):
        if self.running:
            self.stop.set()
            self.left.setText("Stopping…")
            self._refresh()
            return
        self._start(self.table.ordered_rows())

    def _start(self, rows):
        targets = self._targets()
        if not targets:
            QMessageBox.information(self, NAME, "Choose an output folder first.")
            return
        minutes = self._limit()
        originals = {row.book.path.resolve() for row in self.rows}
        self.job = []
        for row in rows:
            target = targets[row]
            row.seconds, row.started, row.detail = 0, 0, ""
            if target.resolve() in originals:
                row.status = "Not converted"
                row.detail = "The output would replace an original. Choose another output folder."
            elif target.exists() and not self.replace.isChecked() and not row.has_unsaved_edits():
                row.status, row.detail = "Already converted", f"Already there: {target}"
            else:
                row.status = "Waiting"
                only_tags = target.exists() and not self.replace.isChecked()
                self.job.append((row, target, only_tags))
        self.model.refresh()
        self._show_details()
        if not self.job:
            self.left.setText("Nothing to do. These books are already in the output folder.")
            return

        self.running, self.started = True, time.monotonic()
        self.stop.clear()
        self.total.setValue(0)
        self.left.setText("Starting…")
        self._refresh()
        threading.Thread(target=self._convert_all, daemon=True,
                         args=(list(self.job), self.settings, minutes, self.tools,
                               self.processes.value(), self.split.isChecked())).start()

    def _convert_all(self, job, settings, minutes, tools, processes, split):
        def work(number, row, target, only_tags):
            name = row.book.title or row.book.path.stem

            def log(text):
                self.signals.log.emit("\n".join(f"{name}: {t}" for t in text.splitlines()))

            turns[number].wait()
            try:
                if self.stop.is_set():
                    raise engine.Cancelled()
                if only_tags:
                    log("Updating the tags and the cover")
                    engine.update_tags(row.book, target, tools, minutes)
                else:
                    length = min(row.book.duration, minutes * 60 or row.book.duration)
                    engine.convert(row.book, target, settings, tools, minutes,
                                   lambda seconds: self.signals.progress.emit(row, seconds),
                                   self.stop, engine.count_parts(length, processes) if split else 1,
                                   parts_pool, log, turns[number + 1].set)
                row.new_size = target.stat().st_size
                log(f"Done, {megabytes(row.new_size)}: {target}")
                self.signals.finished.emit(
                    row, "Done", f"All tags, chapters and the cover were checked. "
                                 f"Saved as {target}")
            except engine.Cancelled:
                log("Stopped")
                self.signals.finished.emit(row, "Stopped", "")
            except Exception as error:
                log(f"Failed: {error}")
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

    def _progress(self, row, seconds):
        work, now = max(self._work(row), 1), time.monotonic()
        row.started = row.started or now
        row.seconds = min(seconds, work)
        row.status = f"Converting, {row.seconds / work:.0%}"
        if row.seconds and now - row.started > 1:
            row.status += f", {row.seconds / (now - row.started):.0f}x"
        self.model.refresh(row)
        everything = sum(self._work(r) for r, _, tags in self.job if not tags) or 1
        done = sum(r.seconds for r, _, tags in self.job if not tags)
        self.total.setValue(int(1000 * min(1, done / everything)))
        elapsed = now - self.started
        if done and elapsed > 2 and not self.stop.is_set():
            speed = done / elapsed
            finished = sum(r.status in ("Done", "Failed") for r, _, _ in self.job)
            self.left.setText(f"{finished} of {len(self.job)} books finished. {clock(done)} of "
                              f"{clock(everything)} converted in {clock(elapsed)}, about "
                              f"{clock((everything - done) / speed)} left, {speed:.0f}x speed")

    def _finished(self, row, status, detail):
        row.status, row.detail = status, detail
        if status in ("Done", "Failed"):
            row.seconds = self._work(row)
        if status == "Done":
            row.saved = row.edits()
        self.model.refresh(row)
        if row in self.table.selected_rows():
            self._show_details()

    def _all_done(self):
        self.running = False
        if self.closing.is_set():
            self.close()
            return
        good = sum(r.status == "Done" for r, _, _ in self.job)
        bad = sum(r.status == "Failed" for r, _, _ in self.job)
        text = f"{good} of {len(self.job)} books converted and checked."
        seconds = time.monotonic() - self.started
        audio = sum(r.seconds for r, _, tags in self.job if not tags)
        if audio and good:
            text = text[:-1] + f" in {clock(seconds)}, {audio / max(seconds, 0.1):.0f}x speed."
        if bad:
            text += f" {bad} failed. Select one to see why."
        if self.stop.is_set():
            text = "Stopped. " + text
        else:
            self.total.setValue(1000)
        self.left.setText(text)
        self._refresh()

    def closeEvent(self, event):
        if self.running and not self.closing.is_set():
            answer = QMessageBox.question(self, NAME, "Books are still being converted. Stop and "
                                                      "close? Finished books are kept.")
            if answer != QMessageBox.Yes:
                event.ignore()
                return
        self.closing.set()
        self.store.setValue("columns", json.dumps(self.table.layout_state()))
        if self.running:
            # Close once ffmpeg has stopped and the unfinished files are gone.
            self.stop.set()
            self.hide()
            event.ignore()


def use_style(app):
    app.setStyle("Fusion")  # follows the light or dark setting of the system
    # On Windows, Qt fills boxes in blue also when they are not ticked.
    app.setPalette(app.palette(), "QCheckBox")


def main():
    if sys.platform == "win32":
        import ctypes
        # Otherwise the taskbar shows the icon of Python.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VoiceConverter")
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(ICON)))
    app.setApplicationName(NAME)
    use_style(app)
    store, note = open_store()
    window = Window(store)
    window._log(note)
    window.show()
    if len(sys.argv) > 1:
        window.add_paths(sys.argv[1:])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
