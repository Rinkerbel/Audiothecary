"""The chapters of one book: their names and when they start."""

import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

from PySide6.QtCore import QEvent, QItemSelectionModel, Qt, QTimer, Signal
from PySide6.QtGui import QActionGroup, QIcon, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QApplication, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QMenu,
    QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from converter.audio import chapter_fit, chapter_import, chapter_names, durations, ears, pauses, speech, transcript
from converter.audio import untimed as waiting_titles
from converter.audio.chapter_compare import (
    SAME, Was, compare, difference, differences, settled, summary, with_own_number, with_own_numbers,
)
from converter.audio.chapter_import import seconds as read_time
from converter.audio.engine import EXTENSIONS, OPENING_NAME, audio_language, chapter_problem, from_the_start, processors, read_book
from converter.audio.listening import ESTIMATED, FEWEST, SHORT_PAUSE, Spot
from converter.books import checks, kept_heard, kept_pauses, transcripts
from converter.window import listen_dialog, look, widgets
from converter.window.chapter_player import LEAD, BookBar, ChapterLabel, CloseUp, RoundButton, ToolButton, exact
from converter.window.ears_bar import EarsBar
from converter.window.likely_dialog import MissingDialog
from converter.window.listen_dialog import ListenDialog
from converter.window.names_dialog import ChangeNames
from converter.window.names_online import NamesOnline
from converter.window.progress import ProgressBar
from converter.window.review_bar import Choices, ReviewBar
from converter.window.sound import Sound
from converter.window.table import clock
from converter.window.transcript_bar import BEFORE, HERE, MORE, TranscriptBar
from converter.window.transcript_view import AHEAD, AT_ONCE, BACK, arrange
from converter.window.verified import VerifiedAll, VerifiedTicks
from converter.window.widgets import CutTips, Handle, OkCancel, OneLine, WholeRows, line_up, warning_icon, wrap
from converter.window.work import Work

START, LENGTH, NAME, LOCK, DIFFERENCE = range(5)
INPUT = {QEvent.MouseButtonPress, QEvent.MouseButtonDblClick, QEvent.KeyPress, QEvent.Shortcut, QEvent.ContextMenu, QEvent.Drop}
LONG_ENOUGH = 2         # seconds that reading the book must still take before the editor looks busy
JUMP, STEP, TINY = 10, 1, 0.1       # seconds, of the round buttons, of the arrow keys, and of , and .
FURTHEST = 600              # seconds in which the keys look for another pause
WORDS_HEIGHT = "Window/height_of_transcript"
FIT = "Snap all to pauses"
AGAIN = "again"             # what is busy if no button is
LISTEN = "Find by listening…"
ABOUT_LISTENING = "Finds chapters that the reader announces, with speech recognition"
NO_MODEL = "Choose a speech model first, in Find by listening"
ROOM = 25                   # seconds around what is transcribed in which its pauses are needed
PIECE = transcript.LONGEST
UNCLEAR = "There was no clear pause here."
SHORTEST = 0.001
NO_TIME = "No time yet"


time_text = exact       # 1:02:03.450


def seconds_text(seconds):
    return f"{seconds:.1f} seconds" if seconds < 10 else f"{seconds:.0f} seconds" if seconds < 100 else clock(seconds)


class NamesDialog(QDialog):
    """All names as one text, to change them there, to paste a list or to copy it."""

    def __init__(self, names, parent=None, count=None, about=""):
        super().__init__(parent)
        self.setWindowTitle("Chapter titles as text")
        self.count = len(names) if count is None else count
        self.edit = QPlainTextEdit("\n".join(names), lineWrapMode=QPlainTextEdit.NoWrap)
        self.edit.textChanged.connect(self._show_count)
        self.note = QLabel(wordWrap=True)
        box = OkCancel(self)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("One title on every line, in the order of the chapters:"))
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
        text = f"{names} titles for {self.count} chapters." if self.count else f"{names} titles."
        if names < self.count:
            text += " The other chapters keep their titles."
        elif names > self.count:
            over = names - self.count
            text += f" {over} {'does' if over == 1 else 'do'} not have a time yet."
        self.note.setText(text)


class Note(OneLine):
    """What just happened. While it says nothing, there is a hint in its place."""

    def __init__(self, hint):
        super().__init__()
        self.hint = hint
        self.hide()

    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))
        self.hint.setVisible(not text)


class _Words(NamedTuple):
    """The words of a stretch before a step."""
    start: float
    end: float
    runs: list
    pieces: tuple | None = None     # for kept_heard.swap(), if the step was about those too


def about_snap(count, verified, moved, little, unclear, far, whole):
    """What the line at the bottom says after all chapters were snapped. verified has the rows of those chapters, and far those that
    moved a lot. moved, little and unclear say how many moved, moved less than SAME, and have no clear pause."""
    def are(number, one, more):
        return f"{number} {one if number == 1 else more}"
    if verified >= set(range(1, count)):        # the first one never moves
        return "Nothing moved, because all chapters are verified."
    if moved:
        say = [f"{are(moved, 'chapter', 'chapters')} moved to a pause."]
        if not whole and not verified - {0} and count >= chapter_fit.FEWEST:
            say = [f"The times do not seem to be of this recording, so each chapter went to a pause nearby. {moved} moved."]
        if little:
            say.append(f"{are(little, 'other', 'others')} moved less than half a second.")
    elif little:
        say = [f"{are(little, 'chapter', 'chapters')} moved less than half a second."]
    else:
        say = ["Nothing moved." if unclear else "Nothing moved, because the chapters start at a pause already."]
    if unclear:
        say.append(f"The pause at {unclear} of them is not clear." if whole else f"{unclear} had no pause nearby and stayed.")
    if verified:
        say.append(f"{are(len(verified), 'verified chapter', 'verified chapters')} stayed.")
    if far:
        rows = [str(row + 1) for row in far]
        some = rows[0] if len(rows) == 1 else f"{', '.join(rows[:-1][:9])} and {rows[-1] if len(rows) <= 10 else 'others'}"
        say.append(f"Chapter{'' if len(rows) == 1 else 's'} {some} moved a lot, unlike the chapters around {'it' if len(rows) == 1 else 'them'}.")
    return " ".join(say)


class ChapterTable(QTableWidget):
    """A click on the name of the chapter that is selected already edits it. A double click edits every field."""

    def __init__(self):
        super().__init__(0, 5)
        self.setEditTriggers(self.editTriggers() | QAbstractItemView.SelectedClicked)
        self.several = False

    def mousePressEvent(self, event):
        self.several = len(self.selectionModel().selectedRows()) > 1
        super().mousePressEvent(event)

    def edit(self, index, *how):
        # A click on a lock comes here too, and must get through to it.
        if how and how[0] == QAbstractItemView.SelectedClicked and index.column() != LOCK:
            if index.column() == NAME and not self.several and self.state() != QAbstractItemView.EditingState:
                # Once the click is over, because the table would forget again that something is edited.
                QTimer.singleShot(0, self, lambda: self.editItem(self.currentItem()))
            return False
        return super().edit(index, *how)


class ChapterEditor(QWidget):
    """Chapters that are locked or doubtful are remembered by their start, so it does not matter if others
    are added or removed. Titles without a time are in the list too, each in its place, see untimed.py. What is called a row
    is the number of a chapter, so a row of the list is only the same as long as there are none of those.

    stepped: something was changed that go_back() takes back, with what it was. logged: a line for the log, and whether
    it is only for the debug log.
    """
    changed = Signal()
    stepped = Signal(str)
    logged = Signal(str, bool)

    def __init__(self, book, tools=None, sources=(), region=""):
        super().__init__()
        self.book, self.tools, self.sources, self.sound = book, tools, list(sources), Sound(self)
        self.region = region        # of the lookup, for sites that have one
        self.duration = book.duration
        self.original, self.before = list(book.file_chapters), list(book.chapters)
        self.chapters, self.untimed = list(book.chapters), list(book.untimed)
        self.lines = []             # what each row of the list is: the number of a chapter, or ~n for a title without a time
        # locked are those whose start and title are right. The window calls them verified. doubtful is start: why.
        self.locked, self.doubtful, self.lost = book.locks, book.doubts, book.lost
        self.shows_odd = False      # whether those with odd times also need a look, see show_odd
        self.exact = {}             # start: the one that the site has, for estimated times
        self.was = {}               # start: Was, for chapters that were snapped or that are different from those before
        self.gone = None            # {start: (name, why it was doubtful)} of those before that were not found. None if nothing
        #                             was compared
        self.comparing = None       # the start of the chapter that the review bar is about
        self.missed = None          # or that of one that is gone
        self.round = None           # the ears.Round while somebody goes through the pauses
        self.past, self.future = [], []     # what _state gives, or a _Words
        self.pauses = None          # of the whole book, once they were needed
        self.near = pauses.Nearby(book.duration)        # and until then, those of the parts that were looked at
        self.heard = {}             # what speech recognition made of its pieces
        self.work = Work(self)
        self.work.share.connect(self._show_share)
        self.looking, self.hearing = Work(self), Work(self)     # for the pauses in the close-up, and for more words
        self.seeking = Work(self)       # for the pause that a key goes to
        self.checking = Work(self)      # whether chapters from somewhere else fit this recording
        self.checking.share.connect(self._show_checked)
        self.hearing.share.connect(self._heard_so_far)
        self.hearing_clock = QTimer(self, interval=100, timeout=self._show_heard)
        self.hearing_since, self.hearing_name, self.hearing_sound, self.hearing_share = 0, "", 1, 0
        self.transcript = transcripts.load(book)
        self.place = 0              # what the player is at, in seconds
        self.looked_for = None      # the part whose pauses are looked for
        self.held = None            # (row, time) of the chapter that is being dragged
        self.stretch, self.unknown, self.drawn = None, 0, None    # what the transcript shows, see _show_words
        self.following = False      # whether the list itself selects a chapter, and not the user
        self.table = ChapterTable()
        self.table.setHorizontalHeaderLabels(["Start", "Length", "Title", "", "Difference"])
        self.table.setColumnHidden(DIFFERENCE, True)
        self.table.horizontalHeader().setSectionResizeMode(NAME, QHeaderView.Stretch)
        self.table.horizontalHeaderItem(LOCK).setData(Qt.AccessibleTextRole, "Verified")
        self.table.horizontalHeaderItem(LOCK).setToolTip(wrap("Verified: tick a chapter whose start and title are right. "
                                                         f"{FIT} and Find by listening then leave it as it is."))
        line_up(self.table, START, LENGTH)
        CutTips(self.table)
        self.table.horizontalHeader().moveSection(DIFFERENCE, LOCK)
        for column, width in ((START, 125), (LENGTH, 70), (LOCK, 34), (DIFFERENCE, 150)):
            self.table.setColumnWidth(column, width)
        self.table.verticalHeader().setDefaultAlignment(Qt.AlignCenter)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setItemDelegate(WholeRows(self.table))
        self.table.setItemDelegateForColumn(LOCK, VerifiedTicks(self.table))
        self.all_box = VerifiedAll(self.table, LOCK)
        self.all_box.clicked.connect(self.lock_all)
        self.table.itemChanged.connect(self._edited)
        self.table.itemSelectionChanged.connect(self._chose)
        self.change_button = self._button("Change titles…", self.change_names,
                                          "Numbers, finds and replaces, and more, for all chapters or the selected ones")
        self.numbers_button = self._button("Number format", lambda: None,
                                           "How the chapter numbers are written, in all titles or in the selected ones")
        self.numbers_button.setMenu(QMenu(self.numbers_button))
        self.number_formats = QActionGroup(self)        # only one of them can be marked
        self.numbers_button.menu().aboutToShow.connect(self._fill_numbers_menu)
        self.names_button = self._button("Edit as text…", self.ask_names,
                                         "All titles in one text, with a line for each chapter. You can paste a list there too.")
        self.file_button = self._button("From a file…", self.choose_file,
                                        "Titles from an e-book (EPUB) or a list, or chapters from a cue sheet, "
                                        "CSV, JSON or another copy of this book")
        self.name_sites = [source for source in self.sources if (source.has_names or source.has_chapters) and source.is_ready()]
        where = ", ".join([*(source.name for source in self.name_sites), "a model that searches the web"])
        self.online_button = self._button("Find titles online…", self.look_for_names,
                                          f"With {where}, or a chatbot in your browser. A book without chapters can get their times too.")
        self.fit_button = self._button(
            FIT, self.fit, "Moves every chapter that is not verified to a pause. For when the times come from a site or "
                           "from another copy of the book, and are a little off.")
        self.listen_button = self._button(LISTEN, self.find_by_listening, ABOUT_LISTENING)
        self.undo_button = self._button("Undo all", self.undo, "Back to the chapters that the file has")
        side = QVBoxLayout()
        for buttons in ((self.change_button, self.numbers_button, self.names_button), (self.file_button, self.online_button),
                        (self.fit_button, self.listen_button)):
            for button in buttons:
                side.addWidget(button)
            side.addSpacing(10)
        side.addWidget(self.undo_button)
        side.addStretch()

        self._make_player()
        middle = QHBoxLayout()
        middle.addWidget(self.table, 1)
        middle.addLayout(side)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(7, 7, 7, 7)       # the page of the tab has some room too
        layout.addLayout(middle, 1)
        layout.addLayout(self.player)
        self.sound.moved.connect(self._moved)
        self.sound.ended.connect(self._ended)
        self._make_keys()
        self.setAcceptDrops(True)
        self._know(kept_pauses.load(book))
        self._draw(book.not_heard)
        self._compare()

    def _make_player(self):
        """What is below the list: the player, the tools for the selected chapter, and the words."""
        self.time, self.time_in_book = QLabel(), QLabel()
        self.time_in_book.setForegroundRole(QPalette.PlaceholderText)
        times = QVBoxLayout()
        times.setSpacing(0)
        for label in (self.time, self.time_in_book):
            times.addWidget(label)
        self.play_button = RoundButton("play", "Play", self.play)
        self.to_start = RoundButton("previous", "Start of the chapter", self.previous)
        self.to_next = RoundButton("next", "Next chapter", self.next)
        self.back = RoundButton("back", f"{JUMP} seconds back", lambda: self.jump(-JUMP))
        self.on = RoundButton("on", f"{JUMP} seconds on", lambda: self.jump(JUMP))
        controls = QGridLayout()        # the round buttons stay in the middle
        controls.setColumnStretch(0, 1)
        controls.setColumnStretch(2, 1)
        controls.addLayout(times, 0, 0)
        middle = QHBoxLayout()
        middle.setSpacing(8)
        for button in (self.to_start, self.back, self.play_button, self.on, self.to_next):
            middle.addWidget(button)
        controls.addLayout(middle, 0, 1)

        self.about_chapter = ChapterLabel()
        self.pause_before = ToolButton("pause before", "Start at the pause before", lambda: self.snap(-1))
        self.nudges = [ToolButton("", "", lambda by=by: self.nudge(by), text)
                       for text, by in (("−1 s", -1), ("−0.1 s", -0.1), ("+0.1 s", 0.1), ("+1 s", 1))]
        self.pause_after = ToolButton("pause after", "Start at the pause after", lambda: self.snap(1))
        self.snap_button = ToolButton("snap", "Snap the start to the best pause nearby", self.snap)
        self.here_button = ToolButton("start here", "Start this chapter where the player is", self.start_here)
        self.add_button = ToolButton("new chapter", "New chapter where the player is", self.add)
        self.remove_button = ToolButton("bin", "Delete this chapter. It becomes a part of the one before.", self.remove)
        tools = QHBoxLayout()
        tools.setSpacing(2)
        tools.addWidget(self.about_chapter, 1)
        for buttons in ((self.pause_before, *self.nudges, self.pause_after), (self.snap_button, self.here_button),
                        (self.add_button, self.remove_button)):
            tools.addSpacing(10)
            for button in buttons:
                tools.addWidget(button)

        self.bar, self.close_up = BookBar(), CloseUp()
        self.close_up.duration, self.close_up.clock = self.duration, lambda: self.sound.place
        for line in (self.bar, self.close_up):
            line.sought.connect(self.go_to)
        self.close_up.flag_clicked.connect(self.open_chapter)
        self.close_up.flag_dragged.connect(self._drag)
        self.close_up.flag_moved.connect(self._drop)
        self.close_up.flag_menu.connect(self._chapter_menu)
        self.close_up.turned.connect(self._look_for_pauses)
        self.close_up.old_clicked.connect(self._go_to_old)
        self.close_up.gone_clicked.connect(self._go_to_missed)
        self.review = ReviewBar()
        for signal, action in (
                (self.review.right, self.is_right), (self.review.put_back, self.put_back),
                (self.review.old_name, self.use_old_name),
                (self.review.other_start, self.other_start), (self.review.change_title, self.change_title),
                (self.review.delete, self.delete_checked), (self.review.next_one, self.next_to_check),
                (self.review.all_right, self.all_are_right), (self.review.all_back, self.put_all_back),
                (self.review.listen, self.find_by_listening)):
            signal.connect(action)
        self.ears = EarsBar()
        for signal, action in (
                (self.ears.named, self.chapter_heard), (self.ears.skipped, self.skip_pause), (self.ears.again, self._play_pause),
                (self.ears.before, self.pause_back), (self.ears.played, self.play), (self.ears.stopped, self.end_round),
                (self.ears.shortest_changed, self._other_pauses)):
            signal.connect(action)

        self.words, handle = TranscriptBar(), Handle()
        self.words.clock = lambda: self.sound.place
        self._set_words_height(int(widgets.load(WORDS_HEIGHT, self.words.height())))
        handle.moved.connect(lambda by: self._set_words_height(self.words.height() - by))
        handle.released.connect(lambda: widgets.save(WORDS_HEIGHT, self.words.height()))
        self.words.sought.connect(self.go_to)
        self.words.returned.connect(self._return_to_player)
        self.words.opened.connect(self.open_chapter)
        self.words.named.connect(self._name_from_words)
        self.words.divided.connect(lambda text, time: self.divide(self._start_before(time), text))
        self.words.wanted.connect(self.transcribe)
        self.words.tag_dragged.connect(self._drag_tag)
        self.words.tag_dropped.connect(lambda: self.held and self._drop(*self.held))
        self.words.tag_menu.connect(self._chapter_menu)
        self.words.word_menu.connect(self._word_menu)
        self.words.pill_menu.connect(self._pill_menu)
        self.about_words = QLabel()
        self.about_words.setForegroundRole(QPalette.PlaceholderText)
        self.note = Note(self.about_words)
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addWidget(handle)
        words.addWidget(self.words)
        self.player = QVBoxLayout()
        self.player.setSpacing(6)
        self.player.addLayout(controls)
        self.player.addLayout(tools)
        self.player.addWidget(self.bar)
        self.player.addWidget(self.close_up)
        self.player.addWidget(self.review)
        self.player.addWidget(self.ears)
        self.player.addLayout(words)
        self.reading = ProgressBar(12)          # while the whole book is read
        self.reading.setFixedWidth(160)
        self.reading.hide()
        self.quiet, self.began = False, 0       # see _keep_quiet
        self.wait_shown = QTimer(self, singleShot=True, interval=1000)
        self.wait_shown.timeout.connect(lambda: self._looks_busy or not self.work.busy or self.setCursor(Qt.BusyCursor))
        line = QHBoxLayout()
        line.setSpacing(10)
        line.addWidget(self.reading)
        line.addWidget(self.about_words, 1)
        line.addWidget(self.note, 1)
        self.player.addLayout(line)

    def _set_words_height(self, high):
        self.words.setFixedHeight(min(900, max(self.words.height_for(self.words.LEAST), high)))

    def _make_keys(self):
        """For the player. They work on the whole page, but a field in which somebody types keeps its keys."""
        for key, action in (("Space", self._space), ("Left", lambda: self.jump(-STEP)), ("Right", lambda: self.jump(STEP)),
                            (",", lambda: self.step(-TINY)), (".", lambda: self.step(TINY)),
                            (QKeySequence.Copy, self._copy), ("Ctrl+Left", lambda: self.to_pause(-1)), ("Ctrl+Right", lambda: self.to_pause(1))):
            QShortcut(QKeySequence(key), self, activated=action, context=Qt.WindowShortcut)

    def _space(self):
        """Presses the button that was reached with Tab, or plays."""
        focus = QApplication.focusWidget()
        if isinstance(focus, QAbstractButton):
            focus.animateClick()
        else:
            self.play()

    def step(self, by):
        """Goes a tiny bit further, to look for the exact place."""
        self.stop_playing()
        self.go_to(self.place + by)

    def to_pause(self, way):
        """The player goes to the end of the pause before this place, or of the one after it."""
        if self.tools is None or self.seeking.busy:
            return
        place, near, tools = self.place, self.near.copy(), self.tools
        # While it plays, it has gone on a little since the last time.
        least = 1 if self.sound.playing and way < 0 else 0.05

        def find(until):
            marks = [pause.mark for pause in near.pauses() if (pause.mark - place) * way > least]
            best = min(marks, key=lambda mark: abs(mark - place), default=None)
            return best if best is not None and abs(best - place) <= until else None

        def job(stopped, _):
            for far in range(30, FURTHEST + 1, 30):
                while (part := near.missing(*sorted((place, max(0, place + way * far))))) is not None:
                    near.add(part, near.listen(self.book, part, tools.until(stopped)))
                if (found := find(far)) is not None:
                    return found

        def then(found, problem):
            self.near.parts |= near.parts
            if problem:
                self._failed(f"The sound could not be read. {problem}")
            elif found is not None:
                self.go_to(found)
        if near.missing(*sorted((place, max(0, place + way * 30)))) is None and (found := find(30)) is not None:
            self.go_to(found)
        else:
            self.seeking.start(job, then)

    @staticmethod
    def _button(text, action, tip=""):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.setFocusPolicy(Qt.TabFocus)      # after a click, the keys still belong to the player
        button.setToolTip(wrap(tip))
        button.clicked.connect(lambda: action())
        return button

    @property
    def is_changed(self):
        return (self.chapters != self.before or self.doubtful != self.book.doubts or self.locked != self.book.locks
                or self.lost != self.book.lost or self.untimed != self.book.untimed)

    # ---- showing

    @property
    def _state(self):
        """What a step of undo is about."""
        return self.chapters, self.locked, self.doubtful, self.was, self.gone, self.lost, self.untimed

    def show_chapters(self, chapters, say="", locked=None, doubtful=None, what="chapters", was=None, gone=None, step=False,
                      untimed=None):
        """Other chapters. Undo brings the ones before back, with step also if only a warning went away. what says what is
        changed. was and gone belong together, so without was, both stay. Without untimed, those titles stay in their places."""
        chapters = list(chapters)
        untimed = (waiting_titles.after_change(self.untimed, self.chapters, chapters) if untimed is None else
                   waiting_titles.tidy(untimed, chapters))
        chapters, untimed = waiting_titles.with_first(chapters, untimed)
        locked = self.locked if locked is None else set(locked)
        doubtful = self.doubtful if doubtful is None else dict(doubtful)
        was, gone = (self.was, self.gone) if was is None else (was, gone)
        if stepped := step or chapters != self.chapters or locked != self.locked or untimed != self.untimed:
            self.past.append(self._state)
            self.future.clear()
        starts, before = {start for start, _ in chapters}, self.chapters
        self.chapters, self.untimed, self.locked = chapters, untimed, locked & starts
        self.doubtful = {start: why for start, why in doubtful.items() if start in starts}
        self.was, self.gone = {start: old for start, old in was.items() if start in starts}, gone
        self._stay_at_start(before)
        self._draw(say)
        if stepped:
            self.logged.emit(f"Changed {what}: {len(chapters)} chapters", False)
            self.stepped.emit(what)

    def show_found(self, chapters, exact=None):
        """Chapters from a site. exact has its own times, if those in chapters are only estimates."""
        self.exact = {start: theirs for (start, _), theirs in zip(chapters, exact or [])}
        self.show_new(chapters, "", "chapters from a site")

    def show_new(self, chapters, say, what="chapters from a file"):
        """Chapters from somewhere else. They have a warning sign until they turn out to start at a pause. What is different from
        before is only shown, because the user chose them."""
        before, was = self.chapters, {}
        chapters = with_own_numbers(before, chapters) if len(before) > 1 else chapters
        if len(before) > 1 and chapters != before:
            was = {start: old._replace(chosen=True) for start, old in differences(before, chapters, self.doubtful)[0].items()}
            say = f"{say} Compared with before: {summary(compare(before, chapters))}".strip()
        self.show_chapters(chapters, locked=(), doubtful=chapter_fit.unchecked(chapters), say=say, what=what, was=was, untimed=())
        self._compare()

    def _compare(self):
        """Whether those that came from somewhere else start at a pause. Only the sound around them is read for that."""
        starts = [start for start, _ in self.chapters]
        if self.tools is None or chapter_fit.UNCHECKED not in self.doubtful.values():
            return
        near, before = self.near.copy(), self.note.text()

        def job(stopped, progress):
            tools = self.tools.until(stopped)
            parts = {part for start in starts[1:] for place in (start - chapter_fit.AROUND, start + chapter_fit.AROUND)
                     if (part := near.missing(max(0, place), max(0, place))) is not None}
            with ThreadPoolExecutor(max(1, processors() // 2)) as pool:
                work = {pool.submit(near.listen, self.book, part, tools): part for part in parts}
                for count, done in enumerate(as_completed(work), 1):
                    near.add(work[done], done.result())
                    progress(count / len(work))
            return chapter_fit.compared(starts, near.pauses())

        def then(off, problem):
            self._show_bar(None)
            if problem:
                self._failed(f"The chapters could not be compared with the recording. {problem}")
                return
            self.near.parts |= near.parts
            waiting = [start for start, why in self.doubtful.items() if why == chapter_fit.UNCHECKED]
            kept = {start: why for start, why in self.doubtful.items() if start not in waiting}
            self.doubtful = kept | {start: off[start] for start in waiting if start in off}
            wrong = sum(start in off for start in waiting)
            if not wrong:
                say = "All chapters start at a pause."
            elif chapter_fit.ALL_ARE_OFF in off.values():
                say = f"All chapters seem to be a few seconds too early or too late. {FIT} can put that right."
            elif chapter_fit.MOST_ARE_OFF in off.values():
                say = f"Most chapters do not start at a pause, so they do not fit this recording yet. Try {FIT}."
            else:
                say = f"{wrong} chapter{' does' if wrong == 1 else 's do'} not start at a pause."
            self.logged.emit(f"Compared {len(waiting)} chapters with the recording: {wrong} not at a pause", True)
            self._draw(f"{before} {say}".strip() if waiting and not self.work.busy else self.note.text())
        self.checking.start(job, then)

    def _show_checked(self, number, share):
        if number == self.checking.number and self.checking.busy and not self.work.busy:
            self._show_bar(share)

    def _show_bar(self, share):
        """In the line at the bottom. None hides it."""
        if share is not None:
            self.reading.show_parts([(share, 1)])
        self.reading.setVisible(share is not None)

    def _draw(self, say=""):
        before, self.lines = self.lines, waiting_titles.lines(self.chapters, self.untimed)
        others, waiting = self.lines != before, set(self._to_check())
        # Those that moved too little to hear have nothing in it, and neither do those that are gone.
        self.table.setColumnHidden(DIFFERENCE, not any(map(self._difference, range(len(self.chapters)))))
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.lines))
        for line, row in enumerate(self.lines):
            # The numbers are those of the chapters, as in the file and in what the window says.
            self.table.setVerticalHeaderItem(line, QTableWidgetItem(str(row + 1) if row >= 0 else ""))
            if row < 0:
                self._draw_untimed(line, self.untimed[~row][1])
                continue
            start, name = self.chapters[row]
            end = self.chapters[row + 1][0] if row + 1 < len(self.chapters) else self.duration
            for column, text in ((START, time_text(start)), (NAME, name),
                                 (LENGTH, clock(end - start) if end > start else ""),
                                 (LOCK, ""), (DIFFERENCE, self._difference(row))):
                item = self._cell(line, column, text)
                item.setData(Qt.ForegroundRole, None)
                flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
                if column in (NAME, START):
                    flags |= Qt.ItemIsEditable
                tip = ""
                if column == LOCK:
                    flags |= Qt.ItemIsUserCheckable
                    item.setCheckState(Qt.Checked if start in self.locked else Qt.Unchecked)
                item.setFlags(flags)
                if column == START:
                    item.setIcon(warning_icon(self.palette().color(QPalette.Text)) if row in waiting else QIcon())
                    tip = (f"{self._about(row, self._moved_rows())} Listen to it, and then choose below the close-up." if row in waiting else
                           "" if row else f"If it starts later than the book, “{OPENING_NAME}” comes before it")
                elif column == DIFFERENCE:
                    tip = text
                item.setToolTip(wrap(tip))
                if column in (START, LENGTH):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.table.blockSignals(False)
        self._keep_up(others)
        self.note.setText(say or ("" if self.lines else "This book has no chapters."))
        self._refresh()
        self.changed.emit()

    def _cell(self, line, column, text):
        item = self.table.item(line, column)
        if item is None:
            item = QTableWidgetItem()
            self.table.setItem(line, column, item)
        item.setText(text)
        return item

    def _draw_untimed(self, line, title):
        for column in range(self.table.columnCount()):
            item = self._cell(line, column, {START: NO_TIME, NAME: title}.get(column, ""))
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | (Qt.ItemIsEditable if column in (START, NAME) else Qt.NoItemFlags))
            item.setIcon(QIcon())
            item.setToolTip("")
            item.setData(Qt.CheckStateRole, None)
            item.setForeground(self.palette().color(QPalette.PlaceholderText))
            if column == START:
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

    def _chosen(self):
        """What is selected in the list, as in lines."""
        return {self.lines[index.row()] for index in self.table.selectedIndexes()}

    def _row(self):
        """The chapter that the buttons below the list are about, or -1."""
        rows = self._chosen()
        return max(rows.pop(), -1) if len(rows) == 1 else -1

    def _waits(self):
        """The number of the title without a time that they are about, or -1."""
        rows = self._chosen()
        return ~rows.pop() if len(rows) == 1 and min(rows) < 0 else -1

    def _refresh(self):
        some, row, busy = bool(self.chapters), self._row(), self._looks_busy
        sound = self.tools is not None and not busy
        fitting = busy and self.fit_button.text() == "Stop"
        waits = self._waits()
        self.about_chapter.show_chapter(*(self.chapters[row] if row >= 0 else (None, self.untimed[waits][1] if waits >= 0 else "")))
        self.table.setEnabled(not fitting)
        self.add_button.setEnabled(not busy)
        self.remove_button.setEnabled(bool(self.table.selectedIndexes()) and not busy)
        self.change_button.setEnabled(some and not busy)
        self.numbers_button.setEnabled(bool(self.lines) and not busy)
        for button in (self.names_button, self.file_button, self.online_button):
            button.setEnabled(not busy)
        self.fit_button.setEnabled(fitting or sound and len(self.chapters) > 1)
        self.listen_button.setEnabled(sound and not busy)
        stopped = kept_heard.stopped(self.book)
        self.listen_button.setText("Go on listening…" if stopped else LISTEN)
        self.listen_button.setIcon(look.icon("attention", look.tone(self.palette(), "odd")) if stopped else QIcon())
        self.listen_button.setToolTip(wrap(f"{stopped} It goes on from there, also with another model." if stopped else ABOUT_LISTENING))
        self.all_box.show_state(len(self.locked), len(self.chapters), busy)
        self.all_box.setToolTip(wrap(
            f"No chapter is verified then, so {FIT} and Find by listening can change all of them again" if some and self._all_locked else
            f"The starts and titles of all chapters are right. {FIT} and Find by listening then leave them as they are."
            + (" That also accepts everything with a warning sign." if self._places_to_check() else "")))
        self.undo_button.setEnabled((self.chapters != self.original or bool(self.untimed)) and not busy)
        for button, by in zip(self.nudges, (-1, -1, 1, 1)):
            button.setEnabled((row > 0 or row == 0 and by > 0) and not busy)
        for button in (self.pause_before, self.snap_button):
            button.setEnabled(sound and row > 0)
        self.pause_after.setEnabled(sound and row >= 0)
        self._show_player()

    # ---- changing one chapter

    def _between(self, row):
        """Where this chapter can start."""
        return self.chapters[row - 1][0] if row else 0, (self.chapters[row + 1][0] if row + 1 < len(self.chapters)
                                           else self.duration or float("inf"))

    def _with_start(self, row, new, say="", back=False):
        """back is for its old start. If nothing else is different then, that one is right. If the first chapter starts later, what
        comes before it becomes an opening, and that goes away again if the chapter goes back, unless it got another title."""
        low, high = self._between(row)
        opening = 0, OPENING_NAME
        joins = row == 1 and self.chapters[0] == opening and new <= SHORTEST
        if joins:
            low, new = -1, 0
        elif row == 0 and new <= SHORTEST:      # it is there already
            self._draw()
            return
        if not low + SHORTEST <= new <= high - SHORTEST:
            problem = f"This chapter must start after {time_text(low)}"
            problem += f" and before {time_text(high)}." if high != float("inf") else "."
            self._draw(problem)
            return
        old, name = self.chapters[row]
        new, mine = new if new == self.was.get(old, Was(None)).start else round(new, 3), row == self._shown
        locked = self.locked - {old} | {new} if old in self.locked else self.locked
        before = [] if joins else self.chapters[:row] if row else [opening]
        chapters, was = [*before, (new, name), *self.chapters[row + 1:]], dict(self.was)
        doubtful = self._without(old)
        if joins:
            was.pop(0, None)
            doubtful.pop(0, None)
        first = was.pop(old, None)
        if first and first.chosen and first.start == old:       # only its title is from a list
            first = first._replace(start=new)
        if first and self._differs(first, new):
            was[new] = first
        elif back:
            locked = locked | {new}
        if self.comparing == old:
            self.comparing = new
        self.show_chapters(chapters, say=say, locked=locked, doubtful=doubtful, what=f"start of chapter {row + 1}", was=was,
                           gone=self.gone, untimed=[(new if start == old else start, title) for start, title in self.untimed])
        row = len(before)
        # The player goes along, to hear the new start. But if it plays somewhere else, it goes on there.
        first, after = self._bounds(row)
        if not self.sound.playing or mine and not first <= self.place < after:
            self._visit(new)
        self.logged.emit(f"Chapter {row + 1} starts at {time_text(new)} instead of {time_text(old)}", True)

    def _without(self, start):
        return {other: why for other, why in self.doubtful.items() if other != start}

    def _edited(self, item):
        row, text = self.lines[item.row()], item.text()
        if row < 0:
            self._edited_untimed(~row, item.column(), " ".join(text.split()))
            return
        start, name = self.chapters[row]
        if item.column() == LOCK:
            if start in self.locked:
                self.show_chapters(self.chapters, locked=self.locked - {start}, what=f"tick of chapter {row + 1}")
            else:
                self._accept(row, f"tick of chapter {row + 1}")
        elif item.column() == NAME:
            name = " ".join(text.split())
            self._rename(row, name)
        elif item.column() == START and text != time_text(start):
            new = read_time(text)
            if new is None:
                self._draw(f"“{text}” is not a time. Write it like 1:02:03 or 62:03.5.")
            else:
                self._with_start(row, new)
        else:
            self._draw()

    def _edited_untimed(self, n, column, text):
        if column == NAME and text:
            self.show_chapters(self.chapters, what="title without a time",
                               untimed=[*self.untimed[:n], (self.untimed[n][0], text), *self.untimed[n + 1:]])
        elif column == NAME or text in ("", NO_TIME):
            self._draw()
        elif (new := read_time(text)) is None:
            self._draw(f"“{text}” is not a time. Write it like 1:02:03 or 62:03.5.")
        else:
            self._give_time(n, new)

    def _give_time(self, n, start):
        """The title gets a time, so it is a chapter from now on."""
        low, high = waiting_titles.stretch(self.untimed, n, self.chapters, self.duration)
        if not low <= start <= high:
            self._draw(f"This chapter must start after {time_text(low)}" +
                       (f" and before {time_text(high)}." if high != float("inf") else "."))
            return
        title, before = self.untimed[n][1], self.chapters
        chapters, left = waiting_titles.with_time(self.untimed, n, start, self.chapters)
        self.show_chapters(chapters, what=f"start of {title}", untimed=left)
        row = max(row for row, chapter in enumerate(self.chapters) if chapter not in before)     # it can come with an opening
        if self.sound.playing:
            self._select(row)
        else:
            self._visit(self.chapters[row][0])

    def _rename(self, row, name, back=False):
        """back is as in _with_start."""
        start, was, locked = self.chapters[row][0], dict(self.was), self.locked
        if (first := was.get(start)) and first.name == name:        # it has its old name again
            was[start] = first._replace(name=None)
            if not self._differs(was[start], start):
                del was[start]
                if back and start not in self.doubtful:
                    locked = locked | {start}
        self.show_chapters([*self.chapters[:row], (start, name), *self.chapters[row + 1:]],
                           what=f"title of chapter {row + 1}", was=was, gone=self.gone, locked=locked)

    def nudge(self, by):
        row = self._row()
        if row >= 0:
            self._with_start(row, self.chapters[row][0] + by)

    def problem(self):
        """Why these chapters cannot be used, for a file that had strange ones."""
        same = [start for start, _ in self.chapters] == [start for start, _ in self.original]
        return "" if same else chapter_problem(self.chapters, self.duration)

    def apply(self, book):
        if self.is_changed:
            book.chapters, book.untimed = list(self.chapters), list(self.untimed)
            book.unsure, book.lost = dict(self.doubtful), self.lost
            book.lock(self.locked)

    def kept(self):
        """What is worth keeping for when this book is shown again: the steps, and what was found out about the sound."""
        return {name: getattr(self, name) for name in (
            "chapters", "untimed", "locked", "past", "future", "near", "pauses", "heard", "exact", "was", "gone")}

    def bring_back(self, kept):
        """What kept() gave, if nothing else changed the book since then."""
        self.near, self.pauses, self.heard = kept["near"], kept["pauses"], kept["heard"]
        if fits := (self.chapters, self.untimed) == (kept["chapters"], kept["untimed"]):
            self.past, self.future, self.exact = kept["past"], kept["future"], kept["exact"]
            self.locked, self.was, self.gone = kept["locked"], kept["was"], kept["gone"]
        self._draw(self.note.text())
        return fits

    def finish(self):
        """Take over a cell that is still being typed in."""
        self.setFocus()

    def add(self):
        """A new chapter where the player is, or in the middle of the selected one if that starts right there."""
        self.finish()
        if not self.chapters:
            self.show_chapters([(0, "Chapter 1")], what="new chapter")
            self._edit_cell(0, NAME)
            return
        now = max(0, sum(start <= self.place for start, _ in self.chapters) - 1)
        start, end = self._bounds(now)
        if not start + 1 < self.place < (end or float("inf")) - 1:
            now = next((row for row in self._chosen() if row >= 0), len(self.chapters) - 1)
            start, end = self._bounds(now)
            end = end if end > start else start + 120
            place = round((start + end) / 2, 3)
        else:
            place = round(self.place, 3)
        if self.divide(place, "New chapter"):
            self._edit_cell(now + 1, START)

    def _edit_cell(self, row, column):
        item = self.table.item(self.lines.index(row), column)
        self.table.setCurrentItem(item)
        self.table.scrollToItem(item)
        self.table.editItem(item)

    def divide(self, place, name):
        """A new chapter that starts at a place. Says whether there is room for it."""
        self.finish()
        row = sum(start <= place for start, _ in self.chapters)
        start, end = self._bounds(row - 1)
        if not start + SHORTEST <= place <= (end or float("inf")) - SHORTEST:
            self.note.setText("This chapter is too short for another one.")
            return False
        self.show_chapters([*self.chapters[:row], (round(place, 3), name), *self.chapters[row:]], what="new chapter")
        if self.sound.playing:
            self.table.scrollTo(self.table.model().index(self.lines.index(row), 0))
        else:
            self._visit(self.chapters[row][0])
        return True

    def remove(self, rows=None):
        """The selected chapters and titles, or the chapters in rows. What is in them goes to the one before."""
        self.finish()
        gone = self._chosen() if rows is None else set(rows)
        kept = [chapter for row, chapter in enumerate(self.chapters) if row not in gone]
        if kept and 0 in gone:      # there is none before it, so the next one gets its time
            kept[0] = self.chapters[0][0], kept[0][1]
        before, left = self.chapters, [one for n, one in enumerate(self.untimed) if ~n not in gone]
        self.show_chapters(kept, what="deleted chapter" + "s" * (len(gone) > 1), untimed=waiting_titles.after_change(left, before, kept))

    # ---- a chapter that is dragged, in the close-up or in the transcript

    def _start_before(self, word, after=None):
        """Where a chapter starts that begins with the word at this time: in the pause before it, or else just before it.
        after is when the word before that is said."""
        found = [pause for pause in self.near.pauses()
                 if pause.end <= word + 0.3 and pause.end >= (word - 2 if after is None else after)]
        best = max(found, key=lambda pause: pause.end, default=None)
        return best.mark if best and best.end >= word - 2 else max(0, word - 0.05)

    def _drag(self, row, time):
        self.held = row, time
        self._show_words()

    def _drag_tag(self, row, after, before):
        """It was dragged between two words, of which one can be None."""
        time = after + 1 if before is None else self._start_before(before, after)
        low, high = self._between(row)
        self._drag(row, min(max(time, low + SHORTEST), high - SHORTEST))
        self.close_up.hold(*self.held)

    def _drop(self, row, time):
        self.held = None
        self.close_up.hold(None, 0)
        if 0 <= row < len(self.chapters) and not self.work.busy:
            if time < SAME and (row == 0 or row == 1 and self.chapters[0] == (0, OPENING_NAME)):
                time = 0        # nobody can drop it on the exact start of the book
            self._with_start(row, time)
        self._show_words()

    def _chapter_menu(self, row, point):
        menu = QMenu(self)
        delete = menu.addAction("Delete this chapter", lambda: self.remove([row]))
        delete.setEnabled(not self.work.busy)
        begin, end = self._bounds(row)
        look = menu.addAction("Look for a missing chapter in it…", lambda: self.look_inside(row))
        look.setEnabled(not self.work.busy and self.tools is not None and end is not None and end - begin > 2 * SHORTEST)
        widgets.open_menu(menu, point)

    def look_inside(self, row):
        """A chapter that was not found is a part of the one before it. The pauses of the book say where it can begin."""
        self.finish()
        if self.pauses is not None:
            self._look_inside(row)
            return

        def then(found):
            self._know(found)
            self._look_inside(row)
        self._begin(lambda tools, progress: kept_pauses.of(self.book, tools, progress), then)

    def _look_inside(self, row):
        self.stop_playing()
        begin, end = self._bounds(row)

        def known(start, until):
            """What was heard right after a pause. Less than two seconds of it say nothing."""
            runs = [run for run in self.transcript.taken(start, until) if run.start <= start + 0.5 and run.end >= start + 2]
            return [word for run in runs for word in run.words] if runs else None

        def heard(memory):
            if self.transcript.add_heard(memory, self.pauses):
                transcripts.save(self.book, self.transcript)
        dialog = MissingDialog(self.book, self.chapters[row], end, self.pauses, known, listen_dialog.saved_engine(self.book),
                               self.tools, heard, self)
        if dialog.exec() and (new := dialog.chosen()):
            self.show_chapters(sorted([*self.chapters, *((round(start, 3), name) for start, name in new)]), what="new chapter")
            self._visit(new[0][0])
        self._show_words()

    def _copy(self):
        """The selected words, or else the names of the selected chapters."""
        chosen, titles = self._chosen(), waiting_titles.titles(self.chapters, self.untimed)
        names = [title for row, title in zip(self.lines, titles) if row in chosen]
        if text := self.words.chosen_text(whole=True) or "\n".join(names):
            QApplication.clipboard().setText(text)

    def _word_menu(self, point):
        menu = widgets.DirectMenu(self)
        if self.words.chosen:
            copy = menu.addAction("Copy", self._copy)
            copy.setShortcut(QKeySequence(QKeySequence.Copy))
            menu.addSeparator()
        if self.hearing.busy:
            menu.addAction("Stop transcribing", self._stop_hearing)
        elif stretch := self.words.stretch():
            start, end = self._around(*stretch)
            one = self.words.chosen and self.words.chosen[0] == self.words.chosen[1]
            what = ("what is in view" if not self.words.chosen else f"“{self.words.chosen_text()}”" if one else
                    "the selection").replace("&", "&&")
            self._add_models(menu, f"Transcribe {what} again" + ("" if one else f" (about {durations.length(end - start)})"),
                             lambda engine, name: self.transcribe_again(start, end, engine, name))
        clear = menu.addAction("Clear the transcript of this book", self.clear_words)
        clear.setEnabled(bool(self.transcript.runs) and not self.hearing.busy)
        widgets.open_menu(menu, point)

    def _pill_menu(self, kind, at, text, point):
        """The right button on a small button with this text."""
        if self.hearing.busy:
            self._word_menu(point)
            return
        menu = widgets.DirectMenu(self)
        self._add_models(menu, text, lambda engine, name: self.transcribe(kind, at, (engine, name)))
        widgets.open_menu(menu, point)

    def _add_models(self, menu, text, use):
        """An entry that calls use(engine, name) with the usual model, and beside it are the others. The one that is clicked
        is the usual one from then on."""
        engines = listen_dialog.ready_engines(self.book)
        usual = listen_dialog.engine_for_words(self.book)
        usual = next((name for _, name in engines if usual and name == usual[1]), engines[0][1] if engines else "")
        engines_by_name = {name: engine for engine, name in engines}

        def take(name):
            widgets.save(listen_dialog.FOR_WORDS, name)
            use(engines_by_name[name], name)
        entry = menu.addAction(text, lambda: take(usual))
        entry.setEnabled(self.tools is not None and bool(engines))
        if not engines:
            menu.addAction(NO_MODEL).setEnabled(False)
        elif len(engines) > 1:
            others = QMenu(menu)
            one = QActionGroup(others)
            for name in engines_by_name:
                choice = others.addAction(name.replace("&", "&&"), lambda name=name: take(name))
                choice.setCheckable(True)
                choice.setChecked(name == usual)
                one.addAction(choice)
            entry.setMenu(others)

    # ---- names

    def set_names(self, names, from_list=False):
        """New names for the first chapters, or for all. from_list is whether the list shows what they were."""
        names = [*names, *(name for _, name in self.chapters[len(names):])]
        if from_list:
            names = [with_own_number(own, name) for (_, own), name in zip(self.chapters, names)]
        self.show_chapters([(start, name) for (start, _), name in zip(self.chapters, names)], what="titles of chapters",
                           was=self._was_called(names) if from_list else None, gone=self.gone)

    def _was_called(self, names):
        """What was is once the chapters get these names from a list."""
        was = dict(self.was)
        for (start, old), new in zip(self.chapters, names):
            first = was.pop(start, Was(start, chosen=True))
            if first.start is not None and new != old:
                old = old if first.name is None else first.name
                first = first._replace(name=old if old != new else None)
            if self._differs(first, start):
                was[start] = first
        return was

    def ask_names(self, names=None, about=""):
        self.finish()
        mine = waiting_titles.titles(self.chapters, self.untimed)
        dialog = NamesDialog(mine if names is None else names, self, len(self.chapters), about)
        if dialog.exec():
            self.set_titles(dialog.names(), names is not None)

    def _take(self, matched):
        chapters, left = waiting_titles.taken_over(matched, self.chapters)
        self._set_titles(chapters, left or self.untimed, True)

    def set_titles(self, names, tell=False):
        """A list with all titles in order, also for chapters that have no time yet. tell is as in _set_titles()."""
        before, count = self.chapters, len(self.chapters)
        if len(names) < count:
            chapters, left = [*zip([start for start, _ in before], names), *before[len(names):]], self.untimed
        elif len(names) == len(self.lines):
            chapters = [(before[row][0], name) for row, name in zip(self.lines, names) if row >= 0]
            left = [(self.untimed[~row][0], name) for row, name in zip(self.lines, names) if row < 0 and name]
        else:
            matched = waiting_titles.lined_up(names, before)
            if not tell:
                if not matched.has_all:     # a line was taken out or renamed, so the others move
                    matched = waiting_titles.lined_up(names, before, in_order=True)
                matched = replace(matched, better={})       # what the user typed stays as it is
            chapters, left = waiting_titles.taken_over(matched, before)
        if tell:
            chapters = with_own_numbers(before, chapters)
        self._set_titles(chapters, left, tell)

    def _set_titles(self, chapters, untimed, tell):
        """With tell, they are from a list. Then the list shows what they were, and the line at the bottom says what became of it,
        because that is not to be seen if the titles are the same."""
        changed = sum(old != new for old, new in zip(self.chapters, chapters))
        say = ("" if not tell or not self.chapters else f"Filled in {changed} title{'' if changed == 1 else 's'}." if changed else
               "The chapters already had these titles.")
        self.show_chapters(chapters, say=say, what="titles of chapters", untimed=untimed, gone=self.gone,
                           was=self._was_called([name for _, name in chapters]) if tell else None)

    def change_names(self):
        self.finish()
        rows = {row for row in self._chosen() if row >= 0}
        dialog = ChangeNames([name for _, name in self.chapters], rows if len(rows) > 1 else None, self)
        if dialog.exec():
            self.set_names(dialog.names())

    @property
    def _language(self):
        return speech.language_of(audio_language(self.book))

    def _fill_numbers_menu(self):
        """The ways to write a number. The one that the titles have now is marked."""
        menu, lines = self.numbers_button.menu(), self._numbered_lines()
        menu.clear()
        now = chapter_names.number_style(waiting_titles.titles(self.chapters, self.untimed), self._language, lines)
        if now is None:
            menu.addAction("These titles have no chapter numbers" if lines else "No title has a chapter number").setEnabled(False)
            return
        for style in chapter_names.NUMBERS:
            action = menu.addAction(style, lambda style=style: self.write_numbers(style))
            action.setCheckable(True)
            action.setChecked(style == now)
            self.number_formats.addAction(action)

    def _numbered_lines(self):
        """The lines of the list that this is about if several are selected, or None for all."""
        chosen = self._chosen()
        return {place for place, row in enumerate(self.lines) if row in chosen} if len(chosen) > 1 else None

    def write_numbers(self, style):
        """The numbers of the chapters in one of chapter_names.NUMBERS, also in titles that have no time yet."""
        self.finish()
        before = waiting_titles.titles(self.chapters, self.untimed)
        names = chapter_names.write_numbers(before, style, self._language, self._numbered_lines())
        by_row = dict(zip(self.lines, names))
        chapters = [(start, by_row[row]) for row, (start, _) in enumerate(self.chapters)]
        # One that has its old title again is not different any more.
        was = {start: old._replace(name=None) if old.name == name else old
               for start, name in chapters if (old := self.was.get(start))}
        changed = sum(old != new for old, new in zip(before, names))
        self.show_chapters(chapters, say=f"Changed the number in {changed} title{'' if changed == 1 else 's'}." if changed else
                           "No title changed.", what="chapter numbers", gone=self.gone,
                           was={start: old for start, old in was.items() if self._differs(old, start)},
                           untimed=[(start, by_row[~n]) for n, (start, _) in enumerate(self.untimed)])

    def choose_file(self):
        """Begins in the folder of the book, with the most likely file there."""
        self.finish()
        kinds = " ".join("*" + kind for kind in [*chapter_import.KINDS, *sorted(EXTENSIONS)])
        near = chapter_import.beside(self.book.originals)
        path, _ = QFileDialog.getOpenFileName(self, "Chapters from a file", str(near[0] if near else
                                              self.book.originals[0].parent), f"Files with chapters ({kinds})")
        if path:
            self.read_file(Path(path))

    def _from_audio(self, path):
        """The chapters of another copy of this book."""
        def then(other):
            if len(other.chapters) < 2:
                self._draw(f"{path.name} has no chapters.")
            elif problem := chapter_problem(other.chapters, self.duration):
                self._draw(f"The chapters in {path.name} do not fit this book. {problem}")
            else:
                say = f"{len(other.chapters)} chapters from {path.name}."
                if self.duration and abs(other.duration - self.duration) > 2:
                    say += (f" That file is {clock(abs(other.duration - self.duration))} "
                            f"{'longer' if other.duration > self.duration else 'shorter'}, so the "
                            "times can be off.")
                self.show_new(other.chapters, say)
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
            chapters = from_the_start(list(zip(found.starts, found.names)))
            if problem := chapter_problem(chapters, self.duration):
                self.note.setText(f"The chapters in {path.name} do not fit this book. {problem}")
                return
            self.show_new(chapters, f"{len(chapters)} chapters with their times from {path.name}.")
        else:
            about = "Remove the lines that are not read aloud in the audiobook."
            if found.left_out:
                about += " Already left out: " + ", ".join(found.left_out[:8]) + "."
            self.ask_names(found.names, about)

    def look_for_names(self):
        """The names that a printed book or another recording has, from a site or a model. The window shows what each chapter gets."""
        self.finish()
        dialog = NamesOnline(self.book, self.name_sites, self, self.region, self.chapters,
                             can_listen=self.tools is not None)
        if not dialog.exec():
            return
        found = dialog.chosen()
        if dialog.listens:
            self._listen((dialog.called(found), dialog.to_hear(found)))
            return
        if chapters := dialog.with_times(found):
            self.show_new(chapters, f"{len(chapters)} chapters of {found.about}.", "chapters from a site")
        else:
            self._take(dialog.matched(found))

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
        self.show_chapters(self.original, what="undo all", untimed=())

    def _step(self, source, target):
        self.finish()
        if source and isinstance(source[-1], _Words):
            target.append(self._put_words(*source.pop()))
        elif source:
            target.append(self._state)
            before = self.chapters
            self.chapters, self.locked, self.doubtful, self.was, self.gone, self.lost, self.untimed = source.pop()
            self._stay_at_start(before)
            self._draw()
            self._compare()         # if that was not done yet when this was undone

    def go_back(self):
        self._step(self.past, self.future)

    def go_on(self):
        self._step(self.future, self.past)

    # ---- listening

    def _begin(self, job, then):
        """Run job(tools, progress) in the background, with tools that stop with it."""
        def answer(result, problem):
            self._end_quiet()
            self.reading.hide()
            self.fit_button.setText(FIT)
            self._refresh()
            if problem:
                self._failed(f"The sound could not be read. {problem}")
            else:
                then(result)
        self.work.start(lambda stopped, progress: job(self.tools.until(stopped), progress), answer)
        self._refresh()

    @property
    def _looks_busy(self):
        return self.work.busy and not self.quiet

    def _keep_quiet(self):
        """Until the work is done, everything looks as it can be used, although it cannot. This often takes a moment only, and
        would be a flash of gray otherwise. The pointer says it after a while."""
        self.quiet, self.began = True, time.monotonic()
        self.wait_shown.start()
        QApplication.instance().installEventFilter(self)

    def _end_quiet(self):
        if self.quiet:
            self.quiet = False
            self.wait_shown.stop()
            self.unsetCursor()
            QApplication.instance().removeEventFilter(self)

    def eventFilter(self, watched, event):
        """While it is quiet, only the button that stops the work can be used."""
        if self.quiet and event.type() in INPUT:
            if not self.work.busy:          # the window was closed, or shows another book
                self._end_quiet()
            elif watched is not self.fit_button and (watched is self or isinstance(watched, (QWidget, QShortcut)) and self._has(watched)):
                return True
        return super().eventFilter(watched, event)

    def _has(self, thing):
        while thing is not None and thing is not self:
            thing = thing.parent()
        return thing is self

    def _failed(self, text):
        self.note.setText(text)
        self.logged.emit(text, False)

    @property
    def _shown(self):
        """The row of the chapter where the player is, or -1 without chapters."""
        return max(sum(start <= self.place + 0.001 for start, _ in self.chapters) - 1, 0 if self.chapters else -1)

    def _bounds(self, row):
        """Where a chapter starts and ends, or the book if there is none."""
        if row < 0:
            return 0, self.duration
        after = self.chapters[row + 1][0] if row + 1 < len(self.chapters) else self.duration
        return self.chapters[row][0], max(after, self.chapters[row][0])

    def _select(self, row):
        """Select a chapter for the user, or ~n for a title without a time. The player stays where it is."""
        line = self.lines.index(row)
        self.following = True
        # Not selectRow, which adds the row to the others while Ctrl or Shift is down.
        self.table.setCurrentCell(line, 0, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        self.following = False
        self.table.scrollTo(self.table.model().index(line, 0))      # also if it was selected already

    def _chose(self):
        """Another chapter was selected. If it is playing, it goes on there. There is always one that is selected."""
        if not self.following and self.chapters and not self.table.selectedIndexes():
            self._select(self._shown)
            return
        row = self._row()
        if not self.following:
            self.comparing = self.missed = None
        if not self.following and row >= 0:
            self.go_to(self.chapters[row][0], show_start=True)
        elif not self.following and self._waits() >= 0:
            self._go_to_stretch(self._waits())
        self._refresh()

    def _go_to_stretch(self, n):
        """To the chapter before a title without a time, unless the player is somewhere where that can start already."""
        if self.chapters and not self._in_stretch(n):
            self.go_to(self.untimed[n][0], show_start=True)

    def _in_stretch(self, n):
        return bool(self.chapters) and self.chapters[self._shown][0] == self.untimed[n][0]

    def _show_player(self):
        """Everything in the player that depends on the chapters and on what is selected."""
        row, playing = self._shown, self.sound.playing
        ready = self.tools is not None
        self.play_button.change(*("pause", "Pause") if playing else ("play", "Play"))
        for part in (self.play_button, self.back, self.on, self.bar, self.close_up):
            part.setEnabled(ready)
        self.to_start.setEnabled(ready and bool(self.chapters))
        self.to_next.setEnabled(ready and 0 <= row < len(self.chapters) - 1)
        self.close_up.show_chapters(self.chapters, row, not self._looks_busy,
                                    [*self._moved_rows().items()], [(start, name) for start, (name, _) in (self.gone or {}).items()])
        self._show_place()

    def _show_place(self, start=None):
        """Where the player is. With the start of a chapter, the close-up turns to that."""
        first, after = self._bounds(self._shown)
        early = first - self.place
        self.time.setText(f"<b>{early:.0f} s</b> before the start" if early >= 0.5 else
                          f"<b>{clock(max(0, -early))}</b> of {clock(after - first)}")
        # Both go on at the same moment, also if the chapter does not start at a whole second.
        in_book = int(first) + int(max(0, -early)) if early <= 0 else self.place
        whole, share = "", ""
        if self.duration:
            whole, share = f" of {clock(self.duration)}", f"  ·  {min(1, self.place / self.duration):.0%}"
        self.time_in_book.setText(f"{clock(in_book)}{whole} in the book{share}")
        here, waits = self._nearest, self._waits()
        self.here_button.setEnabled(self.tools is not None and (
            self._can_start(waits) if waits >= 0 else here > 0 or here == 0 and self.place > SHORTEST) and not self._looks_busy)
        self.here_button.setToolTip(wrap(
            f"Start “{self.untimed[waits][1]}” where the player is" if waits >= 0 else
            f"Start “{self.chapters[here][1] or f'Chapter {here + 1}'}” where the player is" if here >= 0 else ""))
        self.bar.show_place(self.chapters, self._shown, self.duration, self.place)
        self.close_up.turn_to(self.place, start, self.sound.playing)
        self._look_for_pauses()
        self._show_words()
        self.words.show_place(self.place, self.sound.playing)
        self._show_review()

    def _look_for_pauses(self):
        """Those in the close-up, and then those around it, so that they are there before it moves. One part after the
        other, because each takes a moment."""
        view = self.close_up
        view.show_pauses(self.near.spans(), self.near.pauses())
        if self.tools is None:
            return
        needed = self.near.missing(view.begin, view.end)
        if self.looking.busy and (needed is None or self.looked_for == needed):
            return
        part = needed if needed is not None else self.near.missing(view.begin - view.span, view.end + view.span)
        if part is None:
            return
        self.looked_for, tools, near = part, self.tools, self.near

        def then(found, problem):
            near.add(part, found or [])
            self.logged.emit(f"No pauses from {near.PART * part} s on: {problem}" if problem else
                             f"{len(found)} pauses from {near.PART * part} s on", True)
            self._look_for_pauses()
        self.looking.start(lambda stopped, _: near.listen(self.book, part, tools.until(stopped)), then)

    def _know(self, found):
        """The pauses of the whole book."""
        if found is not None and found is not self.pauses:
            self.pauses = found
            self.near.all(found)
            self.logged.emit(f"{len(found)} pauses in the whole book", True)

    # ---- finding chapters with your own ears

    def listen_yourself(self):
        """Goes through the longer pauses with the user, who says where a chapter starts."""
        if self.pauses is None:
            def then(found):
                self._know(found)
                self.listen_yourself()
            self._begin(lambda tools, progress: kept_pauses.of(self.book, tools, progress), then)
            return
        self.round = ears.Round(self.pauses, self.duration, kept_pauses.skipped(self.book))
        if not self.round.pauses:
            self.round = None
            self._draw("This book has no pauses to go through.")
            return
        if not self.chapters:
            self.show_chapters([(0, "Opening")], what="new chapter")
        self.ears.show_shortest(self.round.shortest, SHORT_PAUSE, max(pause.length for pause in self.round.pauses))
        self._next_pause()

    def _next_pause(self):
        if self.round.go_on(self.chapters):
            self._play_pause()
        else:
            self.end_round("That was the last pause. With a lower number at “Pauses from”, it also stops at shorter ones. "
                           "Choose Find by listening… again for that." if self.round.shortest > SHORT_PAUSE else
                           "That was the last pause.")

    def _play_pause(self):
        """What comes after the pause. It plays on until somebody decides."""
        self.go_to(self.round.at.mark, show_start=True)
        if not self.sound.playing and self.tools is not None:
            self._play(self.round.at.mark)
        self._show_round()

    def _show_round(self):
        going = self.round
        if not going or not going.at:
            return
        places, left, row = going.places, len(going.left(self.chapters)), going.row_at(self.chapters)
        number = sum(pause.mark <= going.at.mark for pause in places)
        self.ears.show_place(
            going.at.mark, f"Pause {number} of {len(places)}, at {clock(going.at.mark)}, {going.at.length:.1f} seconds long. "
            f"{left} left.", self._usual_name(going.at.mark), None if row is None else self.chapters[row][1],
            number <= 1, not self._looks_busy)

    def _next_untimed(self, place):
        """The number of the first title without a time that can be the chapter there, or -1."""
        before = max((start for start, _ in self.chapters if start <= place), default=0)
        return next((n for n, (start, _) in enumerate(self.untimed) if start == before), -1)

    def _usual_name(self, place):
        n = self._next_untimed(place)
        return self.untimed[n][1] if n >= 0 else ears.next_name(self.chapters, place)

    def chapter_heard(self, typed):
        going = self.round
        place, row = going.at.mark, going.row_at(self.chapters)
        name = ears.full_name(typed, ears.next_name(self.chapters, place)) or self._usual_name(place)
        going.keep()
        if row is not None:
            if name != self.chapters[row][1]:
                self._rename(row, name)
        elif name == self.chapters[0][1] and self._shown == 0:
            self._with_start(0, place)          # it had to start with the book until its place was known
        else:
            self.show_chapters(sorted([*self.chapters, (round(place, 3), name)]), what="new chapter")
        self._next_pause()

    def skip_pause(self):
        going = self.round
        if (row := going.row_at(self.chapters)) is not None:
            self.remove([row])
        going.skip()
        self._next_pause()

    def pause_back(self):
        if self.round.go_back():
            self._play_pause()

    def _other_pauses(self, shortest):
        self.round.shortest = shortest
        if self.round.at not in self.round.places:
            self._next_pause()
        else:
            self._show_round()

    def end_round(self, say=""):
        if self.round is None:
            return
        kept_pauses.skip(self.book, self.round.skipped)
        self.round = None
        self.ears.end()
        self.stop_playing()
        self.setFocus()
        self._draw(say)

    # ---- chapters to look at

    @staticmethod
    def _differs(was, start):
        """Whether anything is left that a chapter was before."""
        return was.start is None or was.name is not None or abs(was.start - start) > 0.001

    def _moved_rows(self):
        """row: the old start, for those that moved so far that it can be heard."""
        return {row: self.was[start].start for row, (start, _) in enumerate(self.chapters)
                if start in self.was and self.was[start].start is not None and abs(start - self.was[start].start) > SAME}

    def _different_rows(self):
        """Those that moved, are new or have another name, unless the user chose that."""
        moved = self._moved_rows()
        return [row for row, (start, _) in enumerate(self.chapters) if (was := self.was.get(start)) and not was.chosen and (
            row in moved or was.start is None or was.name is not None)]

    def _difference(self, row):
        """What is different about a chapter, for the list."""
        start = self.chapters[row][0]
        return difference(start, self.was.get(start))

    def show_odd(self):
        """Go to what Check books has remarks about: chapters that nobody is sure about, and those with odd times."""
        self.shows_odd = True
        self._draw(self.note.text())
        self._go_to_place()

    @property
    def _doubts(self):
        """start: why, of all that need a look. The odd ones are not kept with the book, because their times say it again."""
        if not self.shows_odd:
            return self.doubtful
        return checks.odd_chapters(self.chapters, self.duration, self.locked).why(self.chapters) | self.doubtful

    @property
    def _not_heard(self):
        """Which chapters are missing, as in the book."""
        text, count = self.lost
        return text if self.shows_odd and len(self.chapters) < count else ""

    def _to_check(self):
        """The rows of those with a warning sign, or if there are none, of those that moved. After two lists were compared, of all
        that are different or have a warning sign."""
        doubts = self._doubts
        doubtful, different = [row for row, (start, _) in enumerate(self.chapters) if start in doubts], self._different_rows()
        return sorted({*doubtful, *different}) if self.gone is not None else doubtful or different

    def _places_to_check(self):
        """[(start, row)] of these and of those that are gone, which have no row but -1."""
        return sorted([*((self.chapters[row][0], row) for row in self._to_check()), *((start, -1) for start in self.gone or ())])

    def _stops(self):
        """These and the titles without a time, which come after the chapter that they follow. Their row is as in lines, but counted on
        from the chapters, so that all of them are in order."""
        return sorted([*self._places_to_check(), *((start, len(self.chapters) + n) for n, (start, _) in enumerate(self.untimed))])

    def _checked_place(self):
        """(start, row) of what the review bar is about, or None."""
        if self.missed is not None:
            if self.missed in (self.gone or {}) and abs(self.place - self.missed) <= LEAD:
                return self.missed, -1
            self.missed = None
        row = self._checked_row()
        return (self.chapters[row][0], row) if row >= 0 else None

    def _checked_row(self):
        """The row that the review bar is about, or -1. It stays the same one between its old and its new start, although
        the chapter before it is selected there."""
        if self.missed is not None:
            return -1
        moved, different, doubts = self._moved_rows(), self._different_rows(), self._doubts

        def counts(row):
            return row >= 0 and (row in different or self.chapters[row][0] in doubts)
        row = next((row for row, (start, _) in enumerate(self.chapters) if start == self.comparing), -1)
        if counts(row):
            places = self.chapters[row][0], moved.get(row, self.chapters[row][0])
            if min(places) - LEAD <= self.place <= max(places) + LEAD:
                return row
        row = self._row()
        self.comparing = self.chapters[row][0] if counts(row) else None
        return row if counts(row) else -1

    def _about(self, row, moved):
        """What there is to know about a chapter that the review bar is about."""
        start, name = self.chapters[row]
        why, was = self._doubts.get(start, ""), self.was.get(start)
        about = f"“{name or f'Chapter {row + 1}'}”"
        said = [f"was called “{was.name}”" if was.name else "had no title"] if was and was.name is not None else []
        if was and was.start is None:
            said = ["is new"]
        elif row in moved and why.startswith("This moved ") and not said:
            return f"{about} {why.removeprefix('This ')}"
        elif row in moved and "This moved " not in why:
            by = start - moved[row]
            said.append(f"moved {seconds_text(abs(by))} {'later' if by > 0 else 'earlier'}")
        return f"{about} {' and '.join(said)}. {why}".strip() if said else f"{about}: {why}"

    def _show_review(self):
        if self.round:
            self.review.show_chapter("", Choices())
            self._show_round()
            return
        at, moved, waiting, ready = self._checked_place(), self._moved_rows(), self._places_to_check(), not self._looks_busy
        if (waits := self._waits()) >= 0:
            self._show_waiting(waits, ready)
            return
        text, choices, row, at_old, tips = "", Choices(), at[1] if at else -1, False, {}
        others, all_back = len([place for place in waiting if place != at]), bool(self.gone or self._different_rows())
        if row >= 0:
            text, was = self._about(row, moved), self.was.get(at[0])
            at_old = row in moved and abs(self.place - moved[row]) < abs(self.place - at[0])
            choices = (Choices("Keep it", "Leave it out") if was and was.start is None else
                       Choices("It is right", "Old start", "Old title", True) if row in moved and was.name is not None else
                       Choices("It is right", "Put it back" if row in moved else "", "Use the old title" if was and was.name is not None else "",
                               row in moved, row not in moved and not (was and was.name is not None)))
            tips = self._tips(row, moved, at_old)
        elif at:
            text = f"“{self.gone[at[0]][0] or 'A chapter without a title'}” started here before, but was not found."
            choices = Choices("Leave it out", "Put it back")
            tips = {"right": f"There is no chapter at {time_text(at[0])} from now on",
                    "back": f"Makes a chapter at {time_text(at[0])} again, as a verified one"}
        elif waiting:
            one = len(waiting) == 1
            text = (f"{len(waiting)} {'place is' if one else 'places are'} different from the chapters before, or not sure."
                    if self.gone is not None else
                    f"{len(waiting)} chapter{' needs' if one else 's need'} a look." if self._doubts else
                    f"{len(waiting)} chapter{'' if one else 's'} moved. The close-up shows where "
                    f"{'it' if one else 'they'} started before.")
        elif self.untimed:
            count = len(self.untimed)
            text = f"{count} title{' has' if count == 1 else 's have'} no time yet."
        elif self._not_heard:
            text, choices = self._not_heard, Choices("It is right")
            tips = {"right": "Nothing is missing, so Check books no longer says it"}
        elif self.shows_odd and len(self.chapters) < 2 and self.duration > checks.LONG_BOOK:
            text = f"This book is {clock(self.duration)} long and has {'one chapter' if self.chapters else 'no chapters'}."
        others += len(self.untimed)
        self.review.show_chapter(text, choices, at_old, others, all_back, ready, tips | self._tips_for_all(waiting, at),
                                 bool(waiting or self._not_heard) or not self.untimed, "" if at or waiting else self._about_finding())

    def _show_waiting(self, n, ready):
        """The review bar for a title without a time."""
        title, (start, high) = self.untimed[n][1], waiting_titles.between(self.untimed, n, self.chapters, self.duration)
        text = f"“{title}” has no time yet."
        if self.chapters and high:
            text += f" It is somewhere between {clock(start)} and {clock(high)}."
        can = self.tools is not None and self._can_start(n)
        tips = {"right": f"Makes it a chapter that starts at {time_text(self.place)}, where the player is" if can else
                         "Go to where it starts first, for instance by playing the book",
                "back": "Takes this title out of the list. Nothing else changes.",
                "next": "Goes to the next one, and leaves this one for later"}
        self.review.show_chapter(text, Choices("Starts here", "Leave it out", ready=can), False, len(self._stops()) - 1, False, ready,
                                 tips, False, self._about_finding())

    def _about_finding(self):
        """What the button says that listens for the titles without a time, or nothing if it cannot."""
        if not self.untimed or self.tools is None or not self._listed()[1]:
            return ""
        return "Find it by listening…" if len(self.untimed) == 1 else f"Find all {len(self.untimed)} by listening…"

    def _tips(self, row, moved, at_old):
        """What each button does to a chapter that the review bar is about."""
        start, name = self.chapters[row]
        was, now = self.was.get(start), f"“{name}”" if name else "no title"
        new = bool(was) and was.start is None
        renamed = bool(was) and was.name is not None
        tips = {"right": f"Keeps this new chapter at {time_text(start)}, with {now}, and marks it as verified" if new else
                         f"Keeps the start {time_text(start)} and {now}, takes the warning sign away and marks the chapter as verified",
                "back": "Deletes this new chapter. What is in it goes to the one before.",
                "change": "Lets you type another title in the list",
                "delete": "Deletes this chapter. What is in it goes to the one before."}
        if row in moved:
            tips["back"] = f"Starts it at {time_text(moved[row])} again" + (f", and keeps {now}" if renamed else " and marks it as verified")
            tips["start"] = (f"Moves the player to {time_text(start if at_old else moved[row])}, where the chapter starts now, "
                             if at_old else f"Moves the player to {time_text(moved[row])}, where the chapter started before, ") + (
                             "so that you can hear the difference. The chapter does not change.")
        if renamed:
            tips["name"] = (f"Calls it “{was.name}” again" if was.name else "Takes its title away again") + (
                f", and keeps the start {time_text(start)}" if row in moved else "")
        return tips

    def _tips_for_all(self, waiting, at):
        """The same for the buttons that are about all that are left."""
        rows, others = [row for _, row in waiting if row >= 0], set(self._different_rows())
        moved = others & self._moved_rows().keys()
        was = {row: self.was[self.chapters[row][0]] for row in rows if row in others}
        counts = ((sum(row in moved for row in rows), "moved"), (sum(one.name is not None for one in was.values()), "with another title"),
                  (sum(one.start is None for one in was.values()), "new"), (len(self.gone or ()), "not found"))
        different = ", ".join(f"{count} {what}" for count, what in counts if count)
        signs = sum(row not in moved and (row not in was or was[row].start is not None and was[row].name is None) for row in rows)
        left = ", ".join(filter(None, [different, f"{signs} not sure" if signs else ""]))
        later = [place for place in waiting if place != at]
        after = next((place for place in later if at and place > at), later[0] if later else None)
        named = after and (self.chapters[after[1]][1] if after[1] >= 0 else self.gone[after[0]][0])
        return {"next": f"Goes to {f'“{named}”' if named else 'the next one'} at {time_text(after[0])}, and leaves this one for later" if after else "",
                "all_right": f"Accepts everything that is left ({left}) and marks those chapters as verified",
                "all_back": f"Undoes everything that is left ({different}). What you accepted stays."}

    def _go_to_old(self, row):
        """Its flag stays the one that this is about, although the player can be in the chapter before now."""
        if row in (moved := self._moved_rows()):
            self.comparing, self.missed = self.chapters[row][0], None
            self.go_to(moved[row], show_start=not self.close_up.shows(moved[row]))

    def _go_to_missed(self, start):
        """The place where a chapter started that was not found."""
        if start in (self.gone or {}):
            self.comparing, self.missed = None, start
            self.go_to(start, show_start=not self.close_up.shows(start))

    def other_start(self):
        row = self._checked_row()
        if row not in (moved := self._moved_rows()):
            return
        if abs(self.place - moved[row]) < abs(self.place - self.chapters[row][0]):
            self._visit(self.chapters[row][0])
        else:
            self._go_to_old(row)

    def next_to_check(self):
        """The next one below, or the first one again after the last."""
        now = self._now_waiting() or self._checked_place() or ((self.chapters[self._shown][0], self._shown) if self.chapters else (-1, -1))
        self._go_to_place(now)

    def _now_waiting(self):
        """What _stops() has for the title without a time that is selected."""
        waits = self._waits()
        return (self.untimed[waits][0], len(self.chapters) + waits) if waits >= 0 else None

    def _go_to_place(self, after=(-1, -1)):
        """To the next one to check after this (start, row)."""
        places = [place for place in self._stops() if place != after]
        if not places:
            return
        start, row = next((place for place in places if place > after), places[0])
        if row < 0:
            self._go_to_missed(start)
        elif row >= len(self.chapters):
            self.comparing = self.missed = None
            self._select(~(row - len(self.chapters)))
            self._go_to_stretch(row - len(self.chapters))
            self._refresh()
        else:
            self._go_to_chapter(row)

    def is_right(self):
        if (waits := self._waits()) >= 0:
            self._give_time(waits, self.place)
            return
        if not (at := self._checked_place()):
            if self._not_heard and not self._places_to_check():
                self.show_chapters(self.chapters, step=True, what="chapters that were not heard")
                self.lost = "", 0
                self._show_review()
            return
        start, row = at
        if row < 0:
            gone = {other: old for other, old in self.gone.items() if other != start}
            self.show_chapters(self.chapters, step=True, was=self.was, gone=gone, what="chapter that was not found")
        else:
            self._accept(row, f"warning of chapter {row + 1}")
        self._go_to_place(at)

    def _accept(self, row, what):
        """This chapter is right as it is now, so it is locked, which the window calls verified."""
        start = self.chapters[row][0]
        self.show_chapters(self.chapters, doubtful=self._without(start), locked=self.locked | {start}, step=True, what=what,
                           was={other: old for other, old in self.was.items() if other != start}, gone=self.gone)

    def change_title(self):
        if (row := self._checked_row()) >= 0:
            self._edit_cell(row, NAME)

    def delete_checked(self):
        if (at := self._checked_place()) and at[1] >= 0:
            self.remove([at[1]])
            self._go_to_place()

    @property
    def _all_locked(self):
        return self.locked >= {start for start, _ in self.chapters}

    def lock_all(self):
        """Or none, if they are. A locked chapter is right, so nothing is left to look at."""
        self.finish()
        if self._all_locked:
            self.show_chapters(self.chapters, locked=(), what="ticks of all chapters")
        else:
            self._accept_all({start for start, _ in self.chapters}, "ticks of all chapters")

    def put_back(self):
        if now := self._now_waiting():
            self.remove()
            if self.untimed:
                self._go_to_place((now[0], now[1] - 1))
            return
        if not (at := self._checked_place()):
            return
        start, row = at
        moved = self._moved_rows()
        if row < 0:
            name, why = self.gone[start]
            chapters = sorted([*self.chapters, (start, name)])
            if problem := chapter_problem(chapters, self.duration):
                self._draw(f"It cannot go back anymore. {problem}")
                return
            self.show_chapters(chapters, what="chapter that was not found", was=self.was,
                               gone={other: old for other, old in self.gone.items() if other != start},
                               doubtful=self.doubtful | ({start: why} if why else {}), locked=self.locked | (set() if why else {start}))
        elif self.was.get(start, Was(0)).start is None:
            self.remove([row])
        elif row in moved:
            old = moved[row]
            if start in self.exact:
                self.exact[old] = self.exact[start]
            self._with_start(row, old, back=True)

    def use_old_name(self):
        row = self._checked_row()
        if row >= 0 and (was := self.was.get(self.chapters[row][0])) and was.name is not None:
            self._rename(row, was.name, back=True)

    def all_are_right(self):
        self._accept_all({self.chapters[row][0] for row in self._to_check()}, "warnings of all chapters")

    def _accept_all(self, starts, what):
        self.show_chapters(self.chapters, doubtful={}, was={}, locked=self.locked | starts, step=True, what=what)

    def put_all_back(self):
        """Also those that moved so little that they have no old flag, but not what the user chose."""
        before, chosen = ({start: was for start, was in self.was.items() if was.chosen == one} for one in (False, True))
        back = {start: was.start for start, was in before.items() if was.start is not None}
        self.exact |= {old: self.exact[start] for start, old in back.items() if start in self.exact}
        doubtful, compared = {start: why for start, why in self.doubtful.items() if start not in before}, self.gone is not None
        chapters = [(start, name) for start, (name, _) in (self.gone or {}).items()]
        for start, name in self.chapters:
            was = before.get(start, Was(start))
            if was.start is not None:
                chapters.append((was.start, name if was.name is None else was.name))
        chapters.sort()
        if problem := chapter_problem(chapters, self.duration):
            self._draw(f"They cannot go back anymore. {problem}")
            return
        whys = {was.start: was.why for was in before.values()} | {start: why for start, (_, why) in (self.gone or {}).items()}
        self.show_chapters(chapters, locked={back.get(start, start) for start in self.locked},
                           what="snap all to pauses" if self.gone is None else "all differences",
                           doubtful=doubtful | {start: why for start, why in whys.items() if why}, was=chosen)
        if compared:
            self.lost = self.book.lost

    # ---- playing

    def go_to(self, place, show_start=False):
        """Goes on from there if it is playing."""
        self.words.away = self.close_up.away = False
        self.place = min(max(0, place), max(0, self.duration - 0.1)) if self.duration else max(0, place)
        if self.sound.playing:
            self.sound.play(self.book, self.tools, self.place)
        self._keep_up()
        self._show_place(self.place if show_start else None)

    def _visit(self, start):
        """Goes to the start of a chapter. The close-up only turns if that is not well in view."""
        self.go_to(start, show_start=not self.close_up.shows(start))

    def _stay_at_start(self, before):
        """If the player was at the start of a chapter that moved, it is at the new one. before are the old chapters."""
        if len(before) == len(self.chapters) and not self.sound.playing:
            row = next((row for row, (start, _) in enumerate(before) if abs(start - self.place) < 0.001), None)
            if row is not None and self.chapters[row][0] != self.place:
                self.place, self.close_up.away = self.chapters[row][0], False

    def jump(self, by):
        self.go_to(self.place + by)

    def previous(self):
        """The start of this chapter, or from there the chapter before."""
        row = self._shown
        if row > 0 and self.place - self.chapters[row][0] < 2:
            row -= 1
        self._go_to_chapter(row)

    def next(self):
        self._go_to_chapter(self._shown + 1)

    def _go_to_chapter(self, row):
        if 0 <= row < len(self.chapters):
            self.comparing = self.missed = None
            self.go_to(self.chapters[row][0], show_start=True)
            self._select(row)

    def open_chapter(self, row):
        """Its flag or tag was clicked, so what is shown stays where it is if its start is in view."""
        if 0 <= row < len(self.chapters):
            self.comparing = self.missed = None
            self.go_to(self.chapters[row][0])
            self._select(row)

    def play(self):
        if self.sound.playing:
            self.stop_playing()
        elif self.tools is not None:
            self._play(self.place)

    def _play(self, start):
        self.note.setText("")
        self.place = start
        self.sound.play(self.book, self.tools, start)
        self._show_player()

    def _moved(self, place):
        self.place = place
        self._keep_up()
        self._show_place()

    def _keep_up(self, always=False):
        """The chapter where the player is is always the one that is selected, unless something is being typed in the list, or
        somebody selected several there."""
        rows, now, waits = self._chosen(), self._shown, self._waits()
        if now < 0 or self.held or self.table.state() == QAbstractItemView.EditingState or len(rows) > 1 and not always:
            return
        if rows != {now} and not (waits >= 0 and not always and self._in_stretch(waits)):
            self._select(now)

    def _ended(self, problem):
        if problem:
            self._failed(f"The sound could not be played. {problem}")
        self._show_player()

    def stop_playing(self):
        if self.sound.playing:
            self.place = self.sound.stop()
            self._show_player()

    def stop(self):
        """The window closes, or shows another book."""
        if self.round:
            kept_pauses.skip(self.book, self.round.skipped)
        self.hearing_clock.stop()
        for work in (self.work, self.looking, self.hearing, self.seeking, self.checking):
            work.stop()
        self.sound.stop()

    @property
    def _nearest(self):
        """The row of the chapter that starts nearest to the player. A little before the start of one, that is the next."""
        row = self._shown
        if 0 <= row < len(self.chapters) - 1:
            ahead = self.chapters[row + 1][0] - self.place
            if ahead <= LEAD and (row == 0 or ahead < self.place - self.chapters[row][0]):
                return row + 1
        return row

    def _can_start(self, n):
        """Whether this title without a time can start where the player is."""
        low, high = waiting_titles.stretch(self.untimed, n, self.chapters, self.duration)
        return low <= self.place <= high

    def start_here(self):
        row = self._nearest
        if (waits := self._waits()) >= 0:
            self._give_time(waits, self.place)
        elif row >= 0:
            self._with_start(row, self.place)

    # ---- words

    def _show_words(self):
        """The words around the player with the chapters between them, and the buttons for more words. What is shown only
        changes once the player gets near its edge, so that the text does not run away below the mouse."""
        first, last = self.stretch or (0, -1)
        if not (first <= 0 or self.place > first + BACK / 4) or not self.place < last - AHEAD / 4 and not (
                self.duration and first <= self.place <= self.duration <= last):
            old, (first, last) = self.stretch, (self.place - BACK, self.place + AHEAD)
            if old and self.words.away:         # what somebody reads is not taken away
                first, last = min(first, old[0]), max(last, old[1])
            self.stretch = first, last
        # While it plays where nothing is known, the buttons stay where they are for a while.
        if not self.sound.playing or not 0 <= self.place - self.unknown < AT_ONCE / 2:
            self.unknown = self.place
        row, chapters = self._shown, list(self.chapters)
        if self.held:
            row = self.held[0]
            chapters[row] = self.held[1], chapters[row][1]
        runs, busy, ready = self.transcript.runs, self.words.busy, self.tools is not None
        now = self.stretch, self.unknown, row, chapters, [(run.start, run.end, len(run.words)) for run in runs], busy, ready
        if now != self.drawn:
            self.drawn = now
            self.words.show_items(arrange(runs, chapters, row, self.unknown, self.duration, first, last, busy, ready))
        self.words.show_name(self.chapters[self._shown][1] if self.chapters and not self._looks_busy else None)
        if not self.hearing.busy:
            self.about_words.setText("Select words to use them as a title" if self.words.words else
                                     "Nothing was transcribed around here yet")

    def _return_to_player(self):
        self.words.away = False
        self.words.choose(None)
        self._show_words()
        self.words.follow()

    def _stretch(self, kind, at, known):
        """(start, end) of what a button asks for: about half a minute, to a longer pause if there is one. If what is known
        ends in the middle of a sentence, that sentence is listened to again as a whole."""
        before = max((run.end for run in self.transcript.runs if run.end <= at + 0.01), default=0)
        after = min((run.start for run in self.transcript.runs if run.start >= at - 0.01), default=self.duration or at + 999)
        way = -1 if kind == BEFORE else 1
        limit, place = before if kind == BEFORE else after, at + way * AT_ONCE
        if (limit - place) * way <= 5:          # not so little left over that another click would be needed for it
            place = limit
        else:
            marks = [((pause.start + pause.end) / 2, pause.length) for pause in known]
            near = [mark for mark in marks if abs(mark[0] - place) <= 5]
            near = [mark for mark in near if mark[1] >= transcript.LONG] or near
            place = min(near, key=lambda mark: abs(mark[0] - place))[0] if near else place
        # Each side goes on to a longer pause, also if that is a little inside what is known already.
        near_end, far_end = transcript.sentence_edge(at, -way, known), transcript.sentence_edge(place, way, known)
        return (far_end, near_end) if kind == BEFORE else (near_end, far_end)

    @staticmethod
    def _pieces(start, end, known):
        """Whisper takes 30 seconds at a time, so a longer stretch is divided, in a pause if there is one."""
        if end - start <= PIECE:
            return [Spot(start, start, end - start)]
        if end - start > 2 * PIECE - 2 * transcript.OVERLAP:
            marks = [((pause.start + pause.end) / 2, pause.length) for pause in known]
            marks = [mark for mark in marks if start + PIECE / 2 <= mark[0] <= start + PIECE]
            cut = max((mark for mark, length in marks if length >= transcript.LONG), default=max(marks, default=(None,))[0])
            until, since = (start + PIECE, start + PIECE - transcript.OVERLAP) if cut is None else (cut, cut)
            return [Spot(start, start, until - start), *ChapterEditor._pieces(since, end, known)]
        middle = (start + end) / 2
        marks = [((pause.start + pause.end) / 2, pause.length) for pause in known if pause.start > start and pause.end < end]
        # Rather in a longer pause than in the very middle, because that is between two sentences.
        cut = max(((min(length, 2) - abs(mark - middle) / 10, mark) for mark, length in marks
                   if end - PIECE <= mark <= start + PIECE), default=(0, None))[1]
        half = transcript.OVERLAP / 2
        one, two = (middle + half, middle - half) if cut is None else (cut, cut)
        return [Spot(start, start, one - start), Spot(two, two, end - two)]

    def transcribe(self, kind, at, found=None):
        """Half a minute more: BEFORE or after (MORE) what is known at a place, or from there (HERE). While it is
        busy, it stops. found is an (engine, its name), if not the usual one."""
        if self.hearing.busy:
            self._stop_hearing()
            return
        if not (found := found or listen_dialog.engine_for_words(self.book)):
            self.note.setText(f"{NO_MODEL}. If it is not there yet, download it there with Manage….")
            return
        if kind == HERE:            # the player can be a bit further than when the button was drawn
            at = self.unknown = self.place

        asked = []

        def stretch(known):
            asked[:] = self._stretch(kind, at, known)
            return asked

        def then(known, said):
            start, end = asked
            heard = transcript.Transcript()
            self._add_words(heard, known, said)
            for side, limit in ((0, at if kind != BEFORE else None), (1, at if kind == BEFORE else None)):
                # Words that were known stay if nothing is heard there now.
                if limit is not None and not any(run.words for run in heard.taken(*sorted((asked[side], limit)))):
                    asked[side] = limit
            # It begins and ends between two sentences, which the words tell better than the pauses.
            # Not if the times of the words are a guess.
            words = [word for run in heard.runs for word in run.words if not any(one.guessed for one in heard.runs)]
            cuts = set()
            for side in (0, 1):
                far, place = (side == 0) == (kind == BEFORE), asked[side]
                if not words or place <= 0 or place >= (self.duration or float("inf")) - 0.1 or any(
                        run.start - 0.05 <= place <= run.end + 0.05 for run in self.transcript.runs) or not far and (
                        kind != HERE or transcript.in_pause(place, [one for one in known if one.length >= transcript.LONG])):
                    continue
                cut = transcript.between_sentences(words, heard.runs[-1].end, place, known)
                if cut is not None and (abs(cut - at) > AT_ONCE / 4 if far else cut <= at + 0.05):
                    asked[side] = cut
                    cuts.add(cut)
            start, end = asked
            new = heard.taken(start, end)
            most = self.duration or float("inf")
            if (len(new) == 1 and new[0].start < start + 0.01 and new[0].end > end - 0.01
                    and all(place <= 0 or place >= most or place in cuts or transcript.in_pause(place, known) for place in asked)):
                self.transcript.put(start, end, new)        # what was known around it stays exactly as it was
            else:
                for run in heard.runs:
                    self.transcript.join(run)
            transcripts.save(self.book, self.transcript)
        self._hear(*found, (at - AT_ONCE, at + AT_ONCE), stretch, then)
        self.words.show_busy((kind, at))
        self._show_words()

    def _around(self, first, last):
        """(start, end) of the words that begin at these times."""
        run = self.transcript.at(last)
        after = min((time for time, _ in run.words if time > last), default=run.end) if run else last + 1
        return first, after

    def transcribe_again(self, start, end, engine, name):
        """The words from start to end once more, with another model for example. The old ones stay until it is done, and
        those around it stay as they are."""
        if self.hearing.busy:
            return
        def stretch(known):
            """Whole sentences, because a single word is hard to hear by itself."""
            return transcript.sentence_edge(start, -1, known), transcript.sentence_edge(end, 1, known)

        def then(known, said):
            heard = transcript.Transcript()
            self._add_words(heard, known, said)
            old = self.transcript.at(start) or transcript.Run(start, end)
            if old.end < end:           # there is a gap in it that is filled now
                old = transcript.Run(old.start, max([end, *(run.end for run in self.transcript.between(start, end))]),
                                     [word for run in self.transcript.between(old.start, end) for word in run.words])
            words = [word for time, word in old.words if start <= time < end]
            new = transcript.replaced(old, [word for run in heard.runs for word in run.words], start, end,
                                      any(run.guessed for run in heard.runs))
            if not new.words and len(words) <= 2:
                # Rather one that is wrong than one that is lost, such as the half of a word that is written as one now.
                self.note.setText(f"{name} hears nothing else there, so “{' '.join(words)}” stayed.")
                return
            self._change_words(new.start, new.end, [new], "transcribed again")
        self._hear(engine, name, (start, end), stretch, then, sure=True)
        self.words.show_busy((AGAIN, -1))
        self._show_words()

    def clear_words(self):
        """All words of the book. Undo brings them back. What finding chapters by listening kept goes with them, because that would
        otherwise fill the transcript again without listening."""
        if self.transcript.runs and not self.hearing.busy:
            self._change_words(0, float("inf"), [], "transcript cleared", ({}, None))
            self.logged.emit("Cleared the transcript", False)

    def _change_words(self, start, end, runs, what, pieces=None):
        """Other words, as a step that can be undone. The chapters stay as they are."""
        self.finish()
        self.past.append(self._put_words(start, end, runs, pieces))
        self.future.clear()
        self.stepped.emit(what)

    def _put_words(self, start, end, runs, pieces=None):
        """Gives what was there."""
        before = _Words(start, end, self.transcript.taken(start, end), pieces and kept_heard.swap(self.book, self.heard, pieces))
        if pieces:
            self.heard = pieces[0]
            self._refresh()         # the button says whether a search was stopped
        self.transcript.put(start, end, runs)
        transcripts.save(self.book, self.transcript)
        self.words.choose(None)
        self.drawn = None
        self._show_place()
        return before

    paces = {}          # (name of a model, whether it was more than one piece): seconds that it took for a second of sound, the last time

    def _heard_so_far(self, number, share):
        if number == self.hearing.number:
            self.hearing_share = share

    def _show_heard(self):
        """How far it is, in the line at the bottom. Half a minute goes to the model as a whole, so in between this goes by how
        long it took the last time. If it takes longer, the bar goes on more and more slowly."""
        guess = (time.monotonic() - self.hearing_since) / (self.paces.get((self.hearing_name, self.hearing_sound > PIECE), 0.15) * self.hearing_sound + 0.01)
        guess = guess if guess < 0.8 else 1 - 0.2 * math.exp((0.8 - guess) / 0.2)
        share = min(0.99, max(guess, self.hearing_share))
        self.about_words.setText(f"Transcribing with {self.hearing_name}: {share:.0%}")
        if not self.work.busy:
            self._show_bar(share)

    def _heard_all(self):
        self.hearing_clock.stop()
        self.words.show_busy(None)
        if not self.work.busy and not self.checking.busy:
            self._show_bar(None)

    def _stop_hearing(self):
        self.hearing.stop()
        self._heard_all()
        self._show_words()

    def _add_words(self, to, known, said):
        for spot, text in said:
            end = spot.listen + spot.length
            to.add(spot.listen, end, text, known, last=end >= self.duration - 0.1)
            self.logged.emit(f"Transcribed {time_text(spot.listen)} to {time_text(end)}: {len(text.split())} words"
                             f"{'' if getattr(text, 'words', None) else ' without times'}", True)

    def _hear(self, engine, name, around, stretch, take, sure=False):
        """Transcribes a stretch, which stretch gives once the pauses around it are known, with enough before and after it.
        take gets those pauses and [(Spot, text)]. sure says that somebody speaks there, however shortly."""
        near, tools = self.near.copy(), self.tools

        def job(stopped, progress):
            own = tools.until(stopped)
            while (part := near.missing(around[0] - ROOM, around[1] + ROOM)) is not None:
                near.add(part, near.listen(self.book, part, own))
            known = near.pauses()
            start, end = stretch(known)
            # Whisper makes up words if there is only silence.
            if not sure and transcript.sound_in(start, end, known) < transcript.LEAST:
                return known, [(Spot(start, start, end - start), "")]
            spots = self._pieces(*transcript.with_context(start, end, known, self.duration), known)
            spoken = [spot for spot in spots
                      if transcript.sound_in(spot.listen, spot.listen + spot.length, known) >= transcript.LEAST]
            texts = engine.hear(self.book, spoken, own, progress) if spoken else []
            texts = dict(zip(spoken, transcript.filled(
                [(text, spot.listen, spot.listen + spot.length) for spot, text in zip(spoken, texts)], known,
                lambda parts: engine.hear(self.book, [Spot(start, start, end - start) for start, end in parts], own))))
            return known, [(spot, texts.get(spot, "")) for spot in spots]

        def then(answer, problem):
            took = time.monotonic() - self.hearing_since
            self._heard_all()
            if problem:
                self._failed(f"It could not be transcribed. {problem}")
            else:
                known, said = answer
                self.paces[name, self.hearing_sound > PIECE] = took / self.hearing_sound
                self.near.parts |= near.parts
                take(known, said)
            self._show_place()
            if not problem and not any(text.strip() for _, text in said):
                self.about_words.setText("Nobody speaks there")
        self.note.setText("")
        self.hearing.start(job, then)
        self.hearing_since, self.hearing_name, self.hearing_share = time.monotonic(), name, 0
        self.hearing_sound = max(transcript.ENOUGH, around[1] - around[0])        # about
        self.hearing_clock.start()
        self._show_heard()
        self.logged.emit(f"Transcribing around {time_text(sum(around) / 2)} with {name}", True)

    def _name_from_words(self, text, adding):
        if self.round:
            self.ears.name.setText(f"{self.ears.name.text()} {text}".strip() if adding else text)
            self.ears.name.setFocus()
            return
        row = self._shown
        if row >= 0:
            name = self.chapters[row][1]
            name = f"{name}{' ' if name.endswith((':', '-', '–')) else ': '}{text}" if adding and name else text
            self.finish()
            self._rename(row, name)

    # ---- pauses

    def snap(self, way=0):
        """Move the chapter to the most likely pause nearby, or to the next one in a direction."""
        row = self._row()
        if row < 0 or row == 0 and way <= 0:
            return
        before, place = self.chapters, self.chapters[row][0]

        def then(found):
            if self.chapters is not before:     # changed while it was listening
                return
            best = chapter_fit.near(place, chapter_fit.before_sound(found, self.duration), *self._between(row), way)
            if not best:
                where = {-1: "before this place", 0: "nearby", 1: "after this place"}[way]
                self.note.setText(f"There is no pause {where}.")
                return
            self._with_start(row, best.mark, f"A pause of {best.length:.1f} seconds, "
                                             f"{abs(best.mark - place):.1f} seconds "
                                             f"{'later' if best.mark > place else 'earlier'}.")
        if self.pauses is not None:
            then(self.pauses)
        else:
            near = self.near.copy()

            def job(tools, _):
                while (part := near.missing(place - chapter_fit.NEARBY, place + chapter_fit.NEARBY)) is not None:
                    near.add(part, near.listen(self.book, part, tools))
                return near

            def listened(near):
                self.near.parts |= near.parts
                then(near.pauses())
            self._begin(job, listened)

    def _show_share(self, number, share):
        if number == self.work.number and self.work.busy:
            if self.quiet:
                gone = time.monotonic() - self.began
                if gone < 0.3 or gone * (1 - share) < LONG_ENOUGH * share:
                    return              # it is done soon
                self._end_quiet()
                self.fit_button.setText("Stop")
                self._refresh()
            self.reading.show_parts([(share, 1)])
            self.reading.show()
            self.note.setText(f"Listening for pauses in the whole book: {share:.0%}")

    def fit(self):
        """Move all chapters that are not locked to the pauses that fit best."""
        if self.work.busy:
            self.work.stop()
            self._end_quiet()
            self.reading.hide()
            self.fit_button.setText(FIT)
            self._draw("Stopped. Nothing was changed.")
            return
        self.finish()
        starts = [start for start, _ in self.chapters]
        locked = {row: start for row, start in enumerate(starts) if start in self.locked}
        if set(locked) >= set(range(1, len(starts))):
            self._draw(about_snap(len(starts), set(locked), 0, 0, 0, [], True))
            return
        others = [[self.exact[start] for start in starts]] if all(s in self.exact for s in starts) else []
        known = self.pauses

        def job(tools, progress):
            found = kept_pauses.of(self.book, tools, progress) if known is None else known
            return found, chapter_fit.snap(starts, found, self.duration, locked, others)

        def then(answer):
            found, result = answer
            self._know(found)
            whole = result.fits
            self.logged.emit("The chapters match the pauses of the book as a whole" if whole else
                             "The chapters do not match as a whole, so each went to a pause nearby", True)
            moves = [abs(new - old) for new, old in zip(result.starts, starts)]
            moved, little = sum(by > SAME for by in moves), sum(0.05 < by <= SAME for by in moves)
            unclear = {start for start, unsure in zip(result.starts, result.doubtful) if unsure}
            # What listening was not sure about stays, except for the time, which is a better one now.
            doubtful = {new: why for new, old in zip(result.starts, starts)
                        if (why := chapter_fit.without_these(self.doubtful.get(old, "").replace(ESTIMATED, "").replace(
                            UNCLEAR, "")))}
            doubtful |= {start: f"{doubtful.get(start, '')} {UNCLEAR}".strip() for start in unclear}
            for row in result.far:
                start, why = result.starts[row], chapter_fit.about_move(result.starts[row] - starts[row])
                doubtful[start] = f"{doubtful.get(start, '')} {why}".strip()
            now_locked = {result.starts[row] for row in locked}
            self.exact = {result.starts[row]: self.exact[start] for row, start in enumerate(starts)
                          if start in self.exact}
            say = about_snap(len(starts), set(locked), moved, little, len(unclear), result.far, whole)
            self.show_chapters([(new, name) for new, (_, name) in zip(result.starts, self.chapters)],
                               say=say, locked=now_locked, doubtful=doubtful, what="snap all to pauses",
                               was=self.moved_from(starts, result.starts), gone=self.gone)
            self._go_to_place()
        self.stop_playing()
        self._keep_quiet()
        self._begin(job, then)

    def moved_from(self, starts, new):
        """What was is after chapters went from these starts to the new ones. If they moved before, the first start counts, but not if
        that was before the user chose others."""
        def first(old, start):
            was = self.was.get(old)
            return was if was and not (was.chosen and old != start) else Was(old, self.doubtful.get(old, ""))
        return {start: was for old, start in zip(starts, new) if self._differs(was := first(old, start), start)}

    def find_by_listening(self):
        self._listen(self._listed())

    def _listed(self):
        """All titles for ListenDialog if some have no time yet, so that it looks for those."""
        titles = [title for title in waiting_titles.titles(self.chapters, self.untimed) if title.strip()]
        if not self.untimed or len(titles) < FEWEST:
            return "", ()
        return f"{len(titles)} titles in the list, also the {len(self.untimed)} without a time", titles

    def _listen(self, listed=("", ())):
        """listed is as for ListenDialog."""
        self.finish()
        self.end_round()
        self.stop_playing()
        dialog = ListenDialog(self.book, self.tools, self.pauses, self.heard, self, self.chapters, self.locked, listed, self.untimed)
        found = dialog.exec()
        self._know(dialog.pauses)
        if found and dialog.by_ear:
            self.listen_yourself()
            return
        if self.transcript.add_heard(self.heard, self.pauses or ()):
            transcripts.save(self.book, self.transcript)
        self._show_player()
        if found:
            before = self.chapters
            result = settled(dialog.result_, before, self.locked, dialog.keeps_names)
            was, gone = {}, None
            if len(before) > 1 and result.chapters != before:
                was, gone = differences(before, result.chapters, self.doubtful)
            asked = bool(listed[1]) and list(dialog.titles) == list(listed[1])
            left = waiting_titles.not_heard(
                listed[1] if asked else waiting_titles.titles(before, self.untimed), self.untimed, result.chapters, asked,
                [name for name, _ in (gone or {}).values()]) if result.chapters else self.untimed
            say = result.note
            if new := len(set(result.right) - self.locked):
                say += f" {new} {'is' if new == 1 else 'are'} verified now."
            if gone is not None:
                say += f" Compared with before: {summary(compare(before, result.chapters))}"
            self.show_chapters(result.chapters, say=say, locked=result.right, doubtful=result.doubtful,
                               what="chapters found by listening", was=was, gone=gone, untimed=left)
            # Those that have a title are in the list instead.
            self.lost = (result.not_heard, len(result.chapters) + len(result.missing)) if result.not_heard and not left else ("", 0)
            self._go_to_place()
