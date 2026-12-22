"""The window of the audiobook converter. The converting itself is in engine.py."""

import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QProgressBar, QPushButton, QSlider, QSpinBox, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

import engine
from engine import BANDWIDTHS, FRAME_LENGTHS, OpusSettings

NAME = "Voice Audiobook Converter"
COLUMNS = ["Title", "Author", "Series", "Part", "Chapters", "Length", "Size", "New size", "Status"]
STATUS = len(COLUMNS) - 1


def clock(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes // 60}:{minutes % 60:02}:{seconds:02}"


def megabytes(size):
    return f"{size / 1e6:.0f} MB" if size >= 1e7 else f"{size / 1e6:.1f} MB"


# ---------------------------------------------------------------- Opus settings

class OpusDialog(QDialog):
    """The same options as fre:ac's Opus window, as far as ffmpeg has them."""

    def __init__(self, settings, has_dtx, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Opus settings")

        self.application = QComboBox()
        self.application.addItem("Audio (what fre:ac uses)", "audio")
        self.application.addItem("Speech (favors clear words at low bitrates)", "voip")
        self.bandwidth = QComboBox()
        for label, value in BANDWIDTHS:
            self.bandwidth.addItem(label, value)
        self.bandwidth.setToolTip("The highest sound frequency that is kept. Auto suits most books.")
        self.container = QComboBox()
        self.container.addItem(".m4b (narrator and genre searchable in Voice)", "m4b")
        self.container.addItem(".opus (fallback if .m4b does not play)", "opus")
        basic = QGroupBox("Basic settings")
        form = QFormLayout(basic)
        form.addRow("Encoder mode:", self.application)
        form.addRow("Bandwidth:", self.bandwidth)
        form.addRow("File type:", self.container)

        self.vbr = QCheckBox("Enable variable bitrate encoding")
        self.constrained = QCheckBox("Constrain bitrate to target value")
        self.vbr.toggled.connect(self.constrained.setEnabled)
        variable = QGroupBox("Variable bitrate")
        box = QVBoxLayout(variable)
        box.addWidget(self.vbr)
        box.addWidget(self.constrained)

        self.bitrate, self.bitrate_box = QSlider(Qt.Horizontal), QSpinBox()
        for control in (self.bitrate, self.bitrate_box):
            control.setRange(6, 256)
        self.bitrate_box.setSuffix(" kbps")
        self.bitrate.valueChanged.connect(self.bitrate_box.setValue)
        self.bitrate_box.valueChanged.connect(self.bitrate.setValue)
        self.complexity, complexity_label = self._slider(0, 10, str)
        self.phase = QCheckBox("Disable intensity stereo phase inversion")
        self.phase.setToolTip("Only useful if stereo books sound hollow on a mono speaker.")
        quality = QGroupBox("Quality")
        grid = QGridLayout(quality)
        self._row(grid, 0, "Bitrate:", self.bitrate, self.bitrate_box)
        self._row(grid, 1, "Complexity:", self.complexity, complexity_label)
        grid.addWidget(self.phase, 2, 0, 1, 3)

        self.frame, frame_label = self._slider(
            0, len(FRAME_LENGTHS) - 1, lambda i: f"{FRAME_LENGTHS[i]:g} ms")
        self.loss, loss_label = self._slider(0, 100, lambda v: f"{v}%")
        self.dtx = QCheckBox("Enable discontinuous transmission")
        self.dtx.setEnabled(has_dtx)
        self.dtx.setToolTip("Meant for phone calls. It can make background sound cut in and out."
                            if has_dtx else "Your ffmpeg is too old for this option.")
        stream = QGroupBox("Stream")
        grid = QGridLayout(stream)
        self._row(grid, 0, "Frame length:", self.frame, frame_label)
        self._row(grid, 1, "Expected packet loss:", self.loss, loss_label)
        grid.addWidget(self.dtx, 2, 0, 1, 3)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel
                                   | QDialogButtonBox.RestoreDefaults)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.RestoreDefaults).clicked.connect(
            lambda: self.show_settings(OpusSettings()))

        layout = QVBoxLayout(self)
        for widget in (basic, variable, quality, stream, buttons):
            layout.addWidget(widget)
        self.setMinimumWidth(460)
        self.show_settings(settings)

    @staticmethod
    def _slider(low, high, text):
        slider, label = QSlider(Qt.Horizontal), QLabel()
        slider.setRange(low, high)
        slider.valueChanged.connect(lambda value: label.setText(text(value)))
        label.setText(text(low))
        return slider, label

    @staticmethod
    def _row(grid, row, text, slider, value):
        grid.addWidget(QLabel(text), row, 0)
        grid.addWidget(slider, row, 1)
        grid.addWidget(value, row, 2)
        value.setMinimumWidth(80)

    def show_settings(self, s):
        self.application.setCurrentIndex(max(0, self.application.findData(s.application)))
        self.bandwidth.setCurrentIndex(max(0, self.bandwidth.findData(s.bandwidth)))
        self.container.setCurrentIndex(max(0, self.container.findData(s.container)))
        self.vbr.setChecked(s.vbr != "off")
        self.constrained.setChecked(s.vbr == "constrained")
        self.constrained.setEnabled(s.vbr != "off")
        self.bitrate.setValue(s.bitrate)
        self.complexity.setValue(s.complexity)
        self.phase.setChecked(s.disable_phase_inversion)
        self.frame.setValue(FRAME_LENGTHS.index(s.frame_length)
                            if s.frame_length in FRAME_LENGTHS else FRAME_LENGTHS.index(20))
        self.loss.setValue(s.packet_loss)
        self.dtx.setChecked(s.dtx and self.dtx.isEnabled())

    def settings(self):
        vbr = "off"
        if self.vbr.isChecked():
            vbr = "constrained" if self.constrained.isChecked() else "on"
        return OpusSettings(
            container=self.container.currentData(), application=self.application.currentData(),
            bandwidth=self.bandwidth.currentData(), bitrate=self.bitrate.value(), vbr=vbr,
            complexity=self.complexity.value(), frame_length=FRAME_LENGTHS[self.frame.value()],
            packet_loss=self.loss.value(), dtx=self.dtx.isChecked(),
            disable_phase_inversion=self.phase.isChecked())


# ---------------------------------------------------------------- book list

class BookTable(QTableWidget):
    def __init__(self):
        super().__init__(0, len(COLUMNS))
        self.setHorizontalHeaderLabels(COLUMNS)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().hide()
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for column, width in enumerate([0, 150, 150, 45, 70, 75, 75, 80, 190]):
            if column:
                self.setColumnWidth(column, width)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.rowCount():
            painter = QPainter(self.viewport())
            painter.setPen(self.palette().placeholderText().color())
            painter.drawText(self.viewport().rect(), Qt.AlignCenter,
                             "Drop audiobooks or folders here\n\n"
                             "m4b, m4a, mp3, opus, ogg, flac and mka. Every file becomes one book.")


@dataclass
class Row:
    book: engine.Book
    status: str = "Ready"
    detail: str = ""
    seconds: float = 0      # converted so far


class Signals(QObject):
    """Carries news from the worker threads to the window."""
    book_read = Signal(object)
    read_failed = Signal(str, str)
    reading_done = Signal(int)
    progress = Signal(object, float)
    finished = Signal(object, str, str)
    all_done = Signal()


class Window(QMainWindow):
    def __init__(self, store=None):
        super().__init__()
        self.setWindowTitle(NAME)
        self.resize(1120, 720)
        self.setAcceptDrops(True)
        self.store = store or QSettings(QSettings.IniFormat, QSettings.UserScope,
                                        "VoiceConverter", "VoiceConverter")
        self.rows, self.job, self.tools = [], [], None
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

        self._build()
        self._find_ffmpeg()
        self._refresh()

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

        self.table = BookTable()
        self.table.itemSelectionChanged.connect(self._show_details)

        self.cover = QLabel(alignment=Qt.AlignCenter)
        self.cover.setFixedSize(150, 150)
        self.details = QLabel(alignment=Qt.AlignTop | Qt.AlignLeft)
        self.details.setTextFormat(Qt.PlainText)
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        info = QGroupBox("Selected book")
        row = QHBoxLayout(info)
        row.addWidget(self.cover)
        row.addWidget(self.details, 1)
        info.setFixedHeight(190)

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
        cores = os.cpu_count() or 2
        self.parallel = QSpinBox(minimum=1, maximum=max(1, cores),
                                 value=self.store.value("parallel", max(1, min(4, cores // 2)), int))
        self.parallel.valueChanged.connect(lambda n: self.store.setValue("parallel", n))
        options = QHBoxLayout()
        options.addWidget(self.clip)
        options.addWidget(self.clip_minutes)
        options.addSpacing(20)
        options.addWidget(self.replace)
        options.addStretch()
        options.addWidget(QLabel("Books at once:"))
        options.addWidget(self.parallel)

        self.total = QProgressBar(maximum=1000)
        self.left = QLabel()
        self.start_button = QPushButton("Start converting")
        self.start_button.setDefault(True)
        self.start_button.clicked.connect(self._start_or_stop)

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
        grid.addWidget(self.left, 4, 0, 1, 4)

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
            return OpusSettings(**json.loads(self.store.value("opus", "{}", str)))
        except (TypeError, ValueError):
            return OpusSettings()

    def _edit_settings(self):
        dialog = OpusDialog(self.settings, bool(self.tools and self.tools.has_dtx), self)
        if dialog.exec():
            self.settings = dialog.settings()
            self.store.setValue("opus", json.dumps(asdict(self.settings)))
            self._refresh()

    def _find_ffmpeg(self):
        try:
            self.tools = engine.find_tools()
            self.warning_bar.hide()
        except (engine.ConversionError, OSError) as error:
            self.tools = None
            how = ("In PowerShell, run: winget install Gyan.FFmpeg   Then start this app again."
                   if sys.platform == "win32" else
                   "Install it with your package manager, for example: sudo apt install ffmpeg")
            self.warning.setText(f"{error} {how}")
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
        self.rows.append(Row(book))
        index = self.table.rowCount()
        self.table.insertRow(index)
        texts = [book.title or book.path.stem, book.author, book.series, book.part,
                 str(len(book.chapters)), clock(book.duration), megabytes(book.size), "", ""]
        for column, text in enumerate(texts):
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            if 3 <= column <= 7:
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(index, column, item)
        self._show_status(index)
        self._refresh()
        if index == 0:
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
        for index in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            del self.rows[index]
            self.table.removeRow(index)
        self._show_details()
        self._refresh()

    def _clear(self):
        self.rows.clear()
        self.table.setRowCount(0)
        self._show_details()
        self._refresh()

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
        for index, row in enumerate(self.rows):
            estimate = self._work(row) * self.settings.bitrate * 125
            size, new = size + row.book.size, new + estimate
            if not row.status.startswith("Done"):
                self.table.item(index, 7).setText("~" + megabytes(estimate))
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
                       self.parallel):
            widget.setEnabled(not self.running)
        self.clip_minutes.setEnabled(not self.running and self.clip.isChecked())
        self.start_button.setText("Stop" if self.running else "Start converting")
        self.start_button.setEnabled(self.running and not self.stop.is_set() or bool(
            not self.running and self.rows and self.tools and not self.reading))

    def _show_status(self, index):
        row = self.rows[index]
        item = self.table.item(index, STATUS)
        item.setText(row.status)
        item.setToolTip(row.detail or row.status)

    def _show_details(self):
        selected = sorted({i.row() for i in self.table.selectedIndexes()})
        if len(selected) != 1:
            self.cover.clear()
            self.details.setText(f"{len(selected)} books selected" if selected else "")
            return
        row = self.rows[selected[0]]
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
            lines.append("The original has no " + ", ".join(book.missing()) + ".")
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

    def _start_or_stop(self):
        if self.running:
            self.stop.set()
            self.left.setText("Stopping…")
            self._refresh()
            return
        output = Path(self.output.text().strip()).expanduser()
        if not output.is_absolute():
            QMessageBox.information(self, NAME, "Choose an output folder first.")
            return
        minutes = self._limit()
        targets = engine.plan_targets([row.book for row in self.rows], output, self.settings,
                                      minutes)
        originals = {row.book.path.resolve() for row in self.rows}
        self.job = []
        for index, (row, target) in enumerate(zip(self.rows, targets)):
            row.seconds, row.detail = 0, ""
            if target.resolve() in originals:
                row.status = "Not converted"
                row.detail = "The output would replace an original. Choose another output folder."
            elif target.exists() and not self.replace.isChecked():
                row.status, row.detail = "Already converted", f"Already there: {target}"
            else:
                row.status = "Waiting"
                self.job.append((row, target))
            self._show_status(index)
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
                               self.parallel.value())).start()

    def _convert_all(self, job, settings, minutes, tools, parallel):
        def work(row, target):
            if self.stop.is_set():
                self.signals.finished.emit(row, "Stopped", "")
                return
            self.signals.progress.emit(row, 0)
            try:
                engine.convert(row.book, target, settings, tools, minutes,
                               lambda seconds: self.signals.progress.emit(row, seconds), self.stop)
                size = megabytes(target.stat().st_size)
                self.signals.finished.emit(
                    row, f"Done, {size}", f"Done. All tags, chapters and the cover were checked. "
                                          f"Saved as {target}")
            except engine.Cancelled:
                self.signals.finished.emit(row, "Stopped", "")
            except Exception as error:
                self.signals.finished.emit(row, "Failed", str(error))

        with ThreadPoolExecutor(parallel) as pool:
            for row, target in job:
                pool.submit(work, row, target)
        self.signals.all_done.emit()

    def _progress(self, row, seconds):
        work = max(self._work(row), 1)
        row.seconds = min(seconds, work)
        row.status = f"Converting, {row.seconds / work:.0%}"
        self._show_status(self.rows.index(row))
        everything = sum(self._work(r) for r, _ in self.job) or 1
        done = sum(r.seconds for r, _ in self.job)
        self.total.setValue(int(1000 * done / everything))
        elapsed = time.monotonic() - self.started
        if done and elapsed > 2 and not self.stop.is_set():
            speed = done / elapsed
            finished = sum(r.status.startswith(("Done", "Failed")) for r, _ in self.job)
            self.left.setText(f"{finished} of {len(self.job)} books finished, about "
                              f"{clock((everything - done) / speed)} left, {speed:.0f}x speed")

    def _finished(self, row, status, detail):
        row.status, row.detail = status, detail
        index = self.rows.index(row)
        if status.startswith("Done"):
            row.seconds = self._work(row)
            row.status, size = status.split(", ")
            self.table.item(index, 7).setText(size)
        elif status == "Failed":
            row.seconds = self._work(row)
        self._show_status(index)
        self._show_details()

    def _all_done(self):
        self.running = False
        if self.closing.is_set():
            self.close()
            return
        good = sum(r.status == "Done" for r, _ in self.job)
        bad = sum(r.status == "Failed" for r, _ in self.job)
        text = f"{good} of {len(self.job)} books converted and checked."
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
        if self.running:
            # Close once ffmpeg has stopped and the unfinished files are gone.
            self.stop.set()
            self.hide()
            event.ignore()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(NAME)
    app.setStyle("Fusion")  # follows the light or dark setting of the system
    window = Window()
    window.show()
    if len(sys.argv) > 1:
        window.add_paths(sys.argv[1:])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
