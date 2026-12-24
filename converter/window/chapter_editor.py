"""The chapters of one book: their names and when they start."""

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMenu,
    QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from converter.audio import chapter_fit, chapter_import, pauses
from converter.audio.chapter_import import seconds as read_time
from converter.audio.chapter_names import in_voice
from converter.audio.engine import EXTENSIONS, chapter_problem, read_book
from converter.audio.listening import ESTIMATED
from converter.audio.player import Player
from converter.window import widgets
from converter.window.compare_dialog import CompareDialog
from converter.window.listen_dialog import ListenDialog
from converter.window.names_dialog import ChangeNames
from converter.window.names_online import NamesOnline
from converter.window.table import clock
from converter.window.widgets import OkCancel, Ticks, WholeRows, line_up, warning_icon, wrap
from converter.window.work import Work

START, LENGTH, NAME, LOCK = range(4)
LISTEN, LEAD_IN = 20, 3     # seconds that are played
NEARBY = 20                 # seconds in which a pause is looked for
UNCLEAR = "There was no clear pause here."
SHORTEST = 0.001


def time_text(seconds):
    """1:02:03.450"""
    ms = round(seconds * 1000)
    return f"{ms // 3_600_000}:{ms // 60_000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


class NamesDialog(QDialog):
    """All names as one text, to paste a list or to copy it."""

    def __init__(self, names, parent=None, count=None, about=""):
        super().__init__(parent)
        self.setWindowTitle("Names of the chapters")
        self.count = len(names) if count is None else count
        self.edit = QPlainTextEdit("\n".join(names), lineWrapMode=QPlainTextEdit.NoWrap)
        self.edit.selectAll()       # so that pasting replaces everything
        self.edit.textChanged.connect(self._show_count)
        self.note = QLabel(wordWrap=True)
        box = OkCancel(self)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("One name on every line, in the order of the chapters:"))
        layout.addWidget(self.edit, 1)
        if about:
            layout.addWidget(QLabel(about, wordWrap=True))
        layout.addWidget(self.note)
        layout.addWidget(box)
        self.resize(460, 480)
        self._show_count()

    def names(self):
        """Without empty lines at the end, which often come along when a list is copied."""
        return [" ".join(line.split()) for line in self.edit.toPlainText().rstrip().split("\n")]

    def _show_count(self):
        names = len(self.names()) if self.edit.toPlainText().strip() else 0
        text = f"{names} names for {self.count} chapters."
        if names < self.count:
            text += " The other chapters keep their names."
        elif names > self.count:
            text += " The names that are left over are not used."
        self.note.setText(text)


class ChapterEditor(QWidget):
    """Chapters that are locked or doubtful are remembered by their start, so it does not matter if others
    are added or removed."""
    changed = Signal()

    def __init__(self, book, tools=None, sources=()):
        super().__init__()
        self.book, self.tools, self.sources, self.player = book, tools, list(sources), Player()
        self.duration = book.duration
        self.original, self.before = list(book.file_chapters), list(book.chapters)
        self.chapters = list(book.chapters)
        self.locked, self.doubtful, self.lost = set(), book.doubts, book.lost     # doubtful is start: why
        self.exact = {}             # start: the one that the site has, for estimated times
        self.past, self.future = [], []
        self.pauses = None          # of the whole book, once they were needed
        self.heard = {}             # what speech recognition made of its pieces
        self.work = Work(self)
        self.work.share.connect(self._show_share)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Start", "Length", "Name", "Lock"])
        self.table.horizontalHeader().setSectionResizeMode(NAME, QHeaderView.Stretch)
        self.table.horizontalHeaderItem(LOCK).setToolTip(wrap("Fit to recording leaves locked chapters alone"))
        line_up(self.table, START, LENGTH)
        for column, width in ((START, 125), (LENGTH, 70), (LOCK, 45)):
            self.table.setColumnWidth(column, width)
        self.table.verticalHeader().setDefaultAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        self.table.setItemDelegateForColumn(LOCK, Ticks(self.table))
        self.table.itemChanged.connect(self._edited)
        self.table.itemSelectionChanged.connect(self._refresh)
        self.add_button = self._button("Add", self.add)
        self.remove_button = self._button(
            "Remove", self.remove, "The selected chapters become a part of the one before.")
        self.number_button = self._button("Number all", self.number)
        self.change_button = self._button("Change names…", self.change_names)
        self.names_button = self._button("Paste names…", self.ask_names)
        self.file_button = self._button("From a file…", self.ask_file)
        self.file_button.setToolTip(wrap("Names from an e-book (EPUB) or a list, or chapters from a cue sheet, "
                                         "CSV, JSON or another copy of this book"))
        self.fit_button = self._button("Fit to recording", self.fit)
        self.listen_button = self._button("Find by listening…", self.find_by_listening,
                                          "Finds chapters that the reader announces")
        self.step_back = self._button("Undo", self.go_back)
        self.step_on = self._button("Redo", self.go_on)
        self.undo_button = self._button("Undo all", self.undo)
        for key, button in ((QKeySequence.Undo, self.step_back), (QKeySequence.Redo, self.step_on)):
            QShortcut(key, self, activated=button.click, context=Qt.WidgetWithChildrenShortcut)
        side = QVBoxLayout()
        for buttons in ((self.add_button, self.remove_button),
                        (self.change_button, self.number_button, self.names_button, self.file_button),
                        (self.fit_button, self.listen_button), (self.step_back, self.step_on, self.undo_button)):
            for button in buttons:
                side.addWidget(button)
            side.addSpacing(10)
        side.addStretch()

        self.play_button = self._button("Play", self.play)
        self.lead_button = self._button(
            "Play up to it", self.play_before, f"The {LEAD_IN} seconds before the chapter. They should end "
                                               "in silence, not inside a word.")
        self.nudges = [self._button(text, lambda by=by: self.nudge(by))
                       for text, by in (("−1 s", -1), ("−0.1 s", -0.1), ("+0.1 s", 0.1), ("+1 s", 1))]
        self.pause_before = self._button("‹ Pause", lambda: self.snap(-1))
        self.snap_button = self._button("Snap to pause", self.snap)
        self.pause_after = self._button("Pause ›", lambda: self.snap(1))
        listen = QHBoxLayout()
        for button in (self.play_button, self.lead_button):
            listen.addWidget(button)
        listen.addStretch()
        for button in self.nudges:
            button.setMaximumWidth(button.fontMetrics().horizontalAdvance("−0.1 s") + 24)
            listen.addWidget(button)
        listen.addStretch()
        for button in (self.pause_before, self.snap_button, self.pause_after):
            listen.addWidget(button)
        self.note = QLabel(wordWrap=True)
        middle = QHBoxLayout()
        middle.addWidget(self.table, 1)
        middle.addLayout(side)
        layout = QVBoxLayout(self)
        layout.addLayout(middle, 1)
        layout.addLayout(listen)
        layout.addWidget(self.note)
        self.watch = QTimer(self, interval=100, timeout=self._watch)
        self.setAcceptDrops(True)
        self._draw(say=" ".join(filter(None, (
            book.not_heard, "Listen to the chapters with a warning sign." if self.doubtful else ""))))

    @staticmethod
    def _button(text, action, tip=""):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.setToolTip(wrap(tip))
        button.clicked.connect(lambda: action())
        return button

    @property
    def is_changed(self):
        return (self.chapters != self.before or self.doubtful != self.book.doubts
                or self.lost != self.book.lost)

    # ---- showing

    def show_chapters(self, chapters, selected=None, say="", locked=None, doubtful=None):
        """Other chapters. Undo brings the ones before back."""
        chapters = list(chapters)
        locked = self.locked if locked is None else set(locked)
        doubtful = self.doubtful if doubtful is None else dict(doubtful)
        if chapters != self.chapters or locked != self.locked:
            self.past.append((self.chapters, self.locked, self.doubtful))
            self.future.clear()
        starts = {start for start, _ in chapters}
        self.chapters, self.locked, self.doubtful = chapters, locked & starts, {
            start: why for start, why in doubtful.items() if start in starts}
        self._draw(selected, say)

    def show_found(self, chapters, exact=None):
        """Chapters from a site. exact has its own times, if those in chapters are only estimates."""
        self.exact = {start: theirs for (start, _), theirs in zip(chapters, exact or [])}
        self.show_chapters(chapters, locked=(), doubtful={})

    def _draw(self, selected=None, say=""):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.chapters))
        for row, (start, name) in enumerate(self.chapters):
            end = self.chapters[row + 1][0] if row + 1 < len(self.chapters) else self.duration
            shown = in_voice(name, row + 1, len(self.chapters))
            for column, text in ((START, time_text(start)), (NAME, name),
                                 (LENGTH, clock(end - start) if end > start else ""),
                                 (LOCK, "")):
                item = self.table.item(row, column)
                if item is None:
                    item = QTableWidgetItem()
                    self.table.setItem(row, column, item)
                item.setText(text)
                flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
                if column == NAME or column == START and row:
                    flags |= Qt.ItemIsEditable
                tip = ""
                if column == LOCK:
                    if row:
                        flags |= Qt.ItemIsUserCheckable
                    else:           # a tick that cannot be changed
                        flags &= ~Qt.ItemIsEnabled
                        tip = "The first chapter always starts at the beginning of the book"
                    item.setCheckState(Qt.Checked if start in self.locked or not row else Qt.Unchecked)
                item.setFlags(flags)
                if column == START:
                    unsure = start in self.doubtful
                    item.setIcon(warning_icon(self.palette().color(QPalette.Text)) if unsure else QIcon())
                    tip = (f"{self.doubtful[start]} Listen to it, and lock it if it is right." if unsure else
                           "The first chapter always starts with the book" if row == 0 else "")
                elif column == NAME and shown != name and len(self.chapters) > 1:
                    tip = f"Voice shows: {f'{row + 1}  {shown}'.rstrip()}"
                item.setToolTip(wrap(tip))
                if column in (START, LENGTH):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.table.blockSignals(False)
        if selected is not None and self.chapters:
            self.table.selectRow(min(selected, len(self.chapters) - 1))
        self.note.setText(say or ("" if self.chapters else "This book has no chapters."))
        self._refresh()
        self.changed.emit()

    def _row(self):
        """The chapter that the buttons below the list are about, or -1."""
        rows = {index.row() for index in self.table.selectedIndexes()}
        return rows.pop() if len(rows) == 1 else -1

    def _refresh(self):
        some, row, busy = bool(self.chapters), self._row(), self.work.busy
        sound = self.tools is not None and not busy
        fitting = busy and self.fit_button.text() == "Stop"
        self.table.setEnabled(not fitting)
        self.add_button.setEnabled(not busy)
        self.remove_button.setEnabled(bool(self.table.selectedIndexes()) and not busy)
        for button in (self.number_button, self.names_button, self.change_button):
            button.setEnabled(some and not busy)
        self.file_button.setEnabled(not busy)
        self.fit_button.setEnabled(fitting or sound and len(self.chapters) > 1)
        self.listen_button.setEnabled(sound and not busy)
        self.undo_button.setEnabled(self.chapters != self.original and not busy)
        self.step_back.setEnabled(bool(self.past) and not busy)
        self.step_on.setEnabled(bool(self.future) and not busy)
        playing = self.watch.isActive()
        self.play_button.setText("Stop playing" if playing else "Play")
        self.play_button.setEnabled(playing or sound and row >= 0)
        self.lead_button.setEnabled(sound and row > 0)
        for button in self.nudges:
            button.setEnabled(row > 0 and not busy)
        for button in (self.pause_before, self.snap_button, self.pause_after):
            button.setEnabled(sound and row > 0)

    # ---- changing one chapter

    def _between(self, row):
        """Where this chapter can start."""
        return self.chapters[row - 1][0], (self.chapters[row + 1][0] if row + 1 < len(self.chapters)
                                           else self.duration or float("inf"))

    def _with_start(self, row, new, say=""):
        low, high = self._between(row)
        if not low + SHORTEST <= new <= high - SHORTEST:
            problem = f"This chapter must start after {time_text(low)}"
            problem += f" and before {time_text(high)}." if high != float("inf") else "."
            self._draw(say=problem)
            return
        old, name = self.chapters[row]
        new = round(new, 3)
        locked = self.locked - {old} | {new} if old in self.locked else self.locked
        chapters = [*self.chapters[:row], (new, name), *self.chapters[row + 1:]]
        self.show_chapters(chapters, say=say, locked=locked, doubtful=self._without(old))

    def _without(self, start):
        return {other: why for other, why in self.doubtful.items() if other != start}

    def _edited(self, item):
        row, text = item.row(), item.text()
        start, name = self.chapters[row]
        if item.column() == LOCK:
            locked = self.locked ^ {start}
            self.show_chapters(self.chapters, locked=locked, doubtful=self._without(start))
        elif item.column() == NAME:
            name = " ".join(text.split())
            self.show_chapters([*self.chapters[:row], (start, name), *self.chapters[row + 1:]])
        elif item.column() == START and text != time_text(start):
            new = read_time(text)
            if new is None:
                self._draw(say=f"“{text}” is not a time. Write it like 1:02:03 or 62:03.5.")
            else:
                self._with_start(row, new)
        else:
            self._draw()

    def nudge(self, by):
        row = self._row()
        if row > 0:
            self._with_start(row, self.chapters[row][0] + by)

    def problem(self):
        """Why these chapters cannot be used, for a file that had strange ones."""
        same = [start for start, _ in self.chapters] == [start for start, _ in self.original]
        return "" if same else chapter_problem(self.chapters, self.duration)

    def apply(self, book):
        if self.is_changed:
            book.chapters = list(self.chapters)
            book.unsure, book.lost = dict(self.doubtful), self.lost

    def finish(self):
        """Take over a cell that is still being typed in."""
        self.setFocus()

    def add(self):
        self.finish()
        row = self.table.currentRow()
        if not self.chapters:
            self.show_chapters([(0, "Chapter 1")], 0)
            row = -1
        else:
            row = row if row >= 0 else len(self.chapters) - 1
            start = self.chapters[row][0]
            last = row + 1 == len(self.chapters)
            end = self.chapters[row + 1][0] if not last else self.duration or start + 120
            middle = round((start + end) / 2, 3)
            if not start + SHORTEST <= middle <= end - SHORTEST:
                self.note.setText("This chapter is too short for another one.")
                return
            self.show_chapters([*self.chapters[:row + 1], (middle, "New chapter"),
                                *self.chapters[row + 1:]], row + 1)
        item = self.table.item(row + 1, NAME if row < 0 else START)
        self.table.setCurrentItem(item)
        self.table.scrollToItem(item)
        self.table.editItem(item)

    def remove(self):
        self.finish()
        gone = {index.row() for index in self.table.selectedIndexes()}
        kept = [chapter for row, chapter in enumerate(self.chapters) if row not in gone]
        if kept and 0 in gone:      # there is none before it, so the next one gets its time
            kept[0] = self.chapters[0][0], kept[0][1]
        self.show_chapters(kept, max(0, min(gone, default=0) - 1))

    # ---- names

    def number(self):
        self.finish()
        self.set_names([f"Chapter {number}" for number in range(1, len(self.chapters) + 1)])

    def set_names(self, names):
        """New names for the first chapters, or for all."""
        names = [*names, *(name for _, name in self.chapters[len(names):])]
        self.show_chapters([(start, name) for (start, _), name in zip(self.chapters, names)])

    def ask_names(self, names=None, about=""):
        self.finish()
        mine = [name for _, name in self.chapters]
        dialog = NamesDialog(mine if names is None else names, self, len(mine), about)
        if dialog.exec():
            self.set_names(dialog.names())

    def change_names(self):
        self.finish()
        rows = {index.row() for index in self.table.selectedIndexes()}
        dialog = ChangeNames([name for _, name in self.chapters], rows if len(rows) > 1 else None, self)
        if dialog.exec():
            self.set_names(dialog.names())

    def ask_file(self):
        self.finish()
        near = chapter_import.beside(self.book.originals)
        online = [source for source in self.sources if source.has_names]
        if not near and not online:
            self.choose_file()
            return
        menu = QMenu(self)
        for file in near[:12]:
            menu.addAction(file.name.replace("&", "&&"), lambda f=file: self.read_file(f))
        if near:
            menu.addSeparator()
        menu.addAction("Choose a file…", self.choose_file)
        if online:
            menu.addAction("Look for the printed book…", lambda: self.look_for_names(online))
        widgets.open_menu(menu, self.file_button.mapToGlobal(self.file_button.rect().bottomLeft()))

    def choose_file(self):
        kinds = " ".join("*" + kind for kind in [*chapter_import.KINDS, *sorted(EXTENSIONS)])
        path, _ = QFileDialog.getOpenFileName(self, "Chapters from a file", str(self.book.originals[0].parent),
                                              f"Files with chapters ({kinds})")
        if path:
            self.read_file(Path(path))

    def _from_audio(self, path):
        """The chapters of another copy of this book."""
        def then(other):
            if len(other.chapters) < 2:
                self._draw(say=f"{path.name} has no chapters.")
            elif problem := chapter_problem(other.chapters, self.duration):
                self._draw(say=f"The chapters in {path.name} do not fit this book. {problem}")
            else:
                say = f"{len(other.chapters)} chapters from {path.name}."
                if self.duration and abs(other.duration - self.duration) > 2:
                    say += (f" That file is {clock(abs(other.duration - self.duration))} "
                            f"{'longer' if other.duration > self.duration else 'shorter'}, so listen to a few, or use "
                            "Fit to recording.")
                self.show_chapters(other.chapters, locked=(), doubtful={}, say=say)
        self._begin(lambda tools, _: read_book(path, tools), then)

    def read_file(self, path):
        if path.suffix.lower() in EXTENSIONS:
            self._from_audio(path)
            return
        try:
            found = chapter_import.read(path)
        except chapter_import.CannotRead as error:
            self.note.setText(str(error))
            return
        if found.starts:
            chapters = list(zip(found.starts, found.names))
            if chapters[0][0] > 0:
                chapters[0] = (0, chapters[0][1])
            if problem := chapter_problem(chapters, self.duration):
                self.note.setText(f"The chapters in {path.name} do not fit this book. {problem}")
                return
            self.show_chapters(chapters, locked=(), doubtful={},
                               say=f"{len(chapters)} chapters with their times from {path.name}.")
        elif not self.chapters:
            self.note.setText(f"{path.name} only has names, and this book has no chapters that could get them.")
        else:
            about = "Remove the lines that are not read aloud in the audiobook."
            if found.left_out:
                about += " Already left out: " + ", ".join(found.left_out[:8]) + "."
            self.ask_names(found.names, about)

    def look_for_names(self, sources):
        """The names that a printed book has. The recording may leave some out, so they can be changed."""
        dialog = NamesOnline(self.book, sources, self)
        if not dialog.exec():
            return
        found = dialog.chosen()
        if self.chapters:
            self.ask_names(found.names, "Remove the lines that are not read aloud in the audiobook.")
        elif found.starts and not chapter_problem(chapters := list(zip([0, *found.starts[1:]], found.names)),
                                                  self.duration):
            self.show_chapters(chapters, locked=(), doubtful={}, say=f"{len(chapters)} chapters of {found.about}.")
        else:
            self.note.setText("These are only names, and this book has no chapters that could get them.")

    def _dropped(self, event):
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        return paths[0] if len(paths) == 1 and paths[0].suffix.lower() in {*chapter_import.KINDS, *EXTENSIONS} else None

    def dragEnterEvent(self, event):
        if self._dropped(event) and not self.work.busy:
            event.acceptProposedAction()

    def dropEvent(self, event):
        if path := self._dropped(event):
            event.acceptProposedAction()
            self.finish()
            self.read_file(path)

    # ---- undo

    def undo(self):
        self.finish()
        self.show_chapters(self.original)

    def _step(self, source, target):
        self.finish()
        if source:
            target.append((self.chapters, self.locked, self.doubtful))
            self.chapters, self.locked, self.doubtful = source.pop()
            self._draw(self.table.currentRow() if self.table.currentRow() >= 0 else None)

    def go_back(self):
        self._step(self.past, self.future)

    def go_on(self):
        self._step(self.future, self.past)

    # ---- listening

    def _begin(self, job, then):
        """Run job(tools, progress) in the background, with tools that stop with it."""
        self.stop_playing()

        def answer(result, problem):
            self.fit_button.setText("Fit to recording")
            self._refresh()
            if problem:
                self.note.setText(f"The sound could not be read. {problem}")
            else:
                then(result)
        self.work.start(lambda stopped, progress: job(self.tools.until(stopped), progress), answer)
        self._refresh()

    def play(self):
        if self.watch.isActive():
            self.stop_playing()
            return
        row = self._row()
        if row >= 0:
            start = self.chapters[row][0]
            self._play(start, start + LISTEN)

    def play_before(self):
        row = self._row()
        if row > 0:
            start = self.chapters[row][0]
            self._play(max(0, start - LEAD_IN), start)

    def _play(self, start, end):
        end = min(end, self.duration) if self.duration else end

        def then(content):
            try:
                self.player.play(content, end - start)
            except OSError as error:
                self.note.setText(f"The sound could not be played. {error}")
                return
            self.watch.start()
            self._refresh()
        self._begin(lambda tools, _: pauses.clip(self.book, start, end, tools), then)

    def _watch(self):
        if not self.player.playing():
            self.stop_playing()

    def stop_playing(self):
        self.watch.stop()
        self.player.stop()
        self._refresh()

    def stop(self):
        """The window closes, or shows another book."""
        self.work.stop()
        self.watch.stop()
        self.player.stop()

    # ---- pauses

    def snap(self, way=0):
        """Move the chapter to the most likely pause nearby, or to the next one in a direction."""
        row = self._row()
        if row <= 0:
            return
        before, place = self.chapters, self.chapters[row][0]

        def then(found):
            if self.chapters is not before:     # changed while it was listening
                return
            low, high = self._between(row)
            found = [p for p in found if low + 1 <= p.mark <= high - 1 and abs(p.mark - place) <= NEARBY]
            if way:
                found = [p for p in found if (p.mark - place) * way > 0.05]
            if not found:
                where = {-1: "before this place", 0: "nearby", 1: "after this place"}[way]
                self.note.setText(f"There is no pause {where}.")
                return
            # Between chapters there is a long pause, so a longer one can be a little further away.
            best = min(found, key=lambda p: abs(p.mark - place)) if way else max(
                found, key=lambda p: p.length / (1 + abs(p.mark - place) / 5))
            self._with_start(row, best.mark, f"A pause of {best.length:.1f} seconds, "
                                             f"{abs(best.mark - place):.1f} seconds "
                                             f"{'later' if best.mark > place else 'earlier'}.")
        if self.pauses is not None:
            then(self.pauses)
        else:
            self._begin(lambda tools, _: pauses.around(self.book, place, tools, NEARBY), then)

    def _show_share(self, number, share):
        if number == self.work.number and self.work.busy:
            self.note.setText(f"Listening for pauses in the whole book: {share:.0%}")

    def fit(self):
        """Move all chapters that are not locked to the pauses that fit best."""
        if self.work.busy:
            self.work.stop()
            self.fit_button.setText("Fit to recording")
            self._draw(say="Stopped. Nothing was changed.")
            return
        self.finish()
        if len(self.chapters) < chapter_fit.FEWEST:
            self.note.setText(f"This needs at least {chapter_fit.FEWEST} chapters to tell whether they belong to "
                              "this recording. Use Snap to pause for each one.")
            return
        starts = [start for start, _ in self.chapters]
        locked = {row: start for row, start in enumerate(starts) if start in self.locked}
        others = [[self.exact[start] for start in starts]] if all(s in self.exact for s in starts) else []
        known = self.pauses

        def job(tools, progress):
            found = pauses.everywhere(self.book, tools, progress) if known is None else known
            return found, chapter_fit.fit(starts, found, self.duration, locked, others)

        def then(answer):
            self.pauses, result = answer
            if not result.fits:
                self._draw(say="These chapters do not match the pauses in this recording, so nothing was changed. "
                               "They are probably from another reading of the book.")
                return
            moved = sum(abs(new - old) > 0.05 for new, old in zip(result.starts, starts))
            unclear = {start for start, unsure in zip(result.starts, result.doubtful) if unsure}
            # What listening was not sure about stays, except for the time, which is a better one now.
            doubtful = {new: why for new, old in zip(result.starts, starts)
                        if (why := self.doubtful.get(old, "").replace(ESTIMATED, "").replace(UNCLEAR, "").strip())}
            doubtful |= {start: f"{doubtful.get(start, '')} {UNCLEAR}".strip() for start in unclear}
            now_locked = {result.starts[row] for row in locked}
            self.exact = {result.starts[row]: self.exact[start] for row, start in enumerate(starts)
                          if start in self.exact}
            say = f"{moved} chapters were moved to a pause."
            if unclear:
                say += (f" {len(unclear)} {'has' if len(unclear) == 1 else 'have'} a warning sign, because the "
                        "pause there is not clear. Listen to those.")
            self.show_chapters([(new, name) for new, (_, name) in zip(result.starts, self.chapters)],
                               say=say, locked=now_locked, doubtful=doubtful)
        self.fit_button.setText("Stop")
        self._begin(job, then)

    def find_by_listening(self):
        self.finish()
        self.stop_playing()
        dialog = ListenDialog(self.book, self.tools, self.pauses, self.heard, self, self.chapters)
        found = dialog.exec()
        self.pauses = dialog.pauses
        if found:
            result = dialog.result_
            if len(self.chapters) > 1 and result.chapters != self.chapters and not CompareDialog(
                    self.book, self.chapters, result.chapters, result.doubtful, self.tools, self).exec():
                self._draw(say="The old chapters were kept.")
                return
            self.lost = result.not_heard, len(result.chapters) + len(result.missing)
            say = result.note
            if result.doubtful:
                say += " Listen to those with a warning sign."
            if result.right:
                say += " The right ones are locked now, so Fit to recording leaves them alone."
            self.show_chapters(result.chapters, say=say, locked=result.right, doubtful=result.doubtful)
