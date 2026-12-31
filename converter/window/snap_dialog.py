"""The window that moves the chapters of many books to the pauses in their sound."""

import copy
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QVBoxLayout

from converter import journal
from converter.audio import chapter_fit, durations, untimed
from converter.audio.chapter_compare import SAME
from converter.audio.engine import ConversionError
from converter.books import kept_pauses, settings
from converter.window.chapter_editor import ChapterEditor
from converter.window.many_books import TICK, ManyBooks, title_of
from converter.window.undo_buttons import ChapterSteps, step_keys
from converter.window.widgets import OkCancel

MOVED = 0.05            # seconds. Less is no difference. Up to SAME nobody hears it, so those are not counted
UNCLEAR = "There is no clear pause."


@dataclass
class Snapped:
    chapters: list
    doubts: dict        # start: why, for those to listen to
    locked: set | None = None       # the starts of those that are locked, or None for those that were locked before
    untimed: list | None = None     # the titles without a time, or None if they stay in their places


def snapped(book, found):
    """(Snapped, how many moved, the farthest move, what to look at, whether it is fine without looking)."""
    starts = [start for start, _ in book.chapters]
    locks = book.locks
    result = chapter_fit.snap(starts, found, book.duration, {row: start for row, start in enumerate(starts) if start in locks})
    moves = [new - old for old, new in zip(starts, result.starts)]
    doubts = {new: why for old, new in zip(starts, result.starts)
              if (why := chapter_fit.without_these(book.doubts.get(old, "")))}
    doubts |= {start: f"{doubts.get(start, '')} {UNCLEAR}".strip()
               for start, unsure in zip(result.starts, result.doubtful) if unsure}
    for row in result.far:
        start = result.starts[row]
        doubts[start] = f"{doubts.get(start, '')} {chapter_fit.about_move(moves[row])}".strip()
    remarks = []
    if result.far:
        first = result.far[0]
        remarks.append(f"{len(result.far)} moved a lot, such as “{book.chapters[first][1] or first + 1}” by "
                       f"{durations.length(abs(moves[first]))}." if len(result.far) > 1 else
                       f"“{book.chapters[first][1] or first + 1}” moved {durations.length(abs(moves[first]))}.")
    if not result.fits and len(starts) >= chapter_fit.FEWEST and not locks - {0}:
        remarks.append("The times do not seem to be of this recording.")
    if unclear := sum(result.doubtful):
        remarks.append(f"{unclear} {'has' if unclear == 1 else 'have'} no clear pause.")
    farthest = max(map(abs, moves), default=0)
    good = not result.far and (result.fits or farthest <= chapter_fit.FAR)
    return (Snapped(list(zip(result.starts, book.chapter_names)), doubts), sum(abs(move) > SAME for move in moves), farthest,
            " ".join(remarks), good)


class SnapReview(QDialog):
    """The chapter editor for one of the books, with the old starts beside the new ones. It begins at the chapter with the
    start at, which can be one of gone, or at the first one to look at. was and gone are from
    chapter_compare.differences(), for chapters that were not only moved."""

    def __init__(self, book, found, tools, parent=None, what="snap all to pauses", at=None, was=None, gone=None):
        super().__init__(parent)
        self.setWindowTitle(f"Chapters of {title_of(book)}")
        self.editor = ChapterEditor(copy.copy(book), tools)
        self.arrows = ChapterSteps(self.editor)
        starts, new = ([start for start, _ in chapters] for chapters in (book.chapters, found.chapters))
        if was is None:
            was = self.editor.moved_from(starts, new) if len(starts) == len(new) else {}
        self.editor.show_chapters(found.chapters, doubtful=found.doubts, what=what, was=was, gone=gone, locked=found.locked,
                                  untimed=found.untimed)
        if at in new:
            self.editor._go_to_chapter(new.index(at))
        elif at in (gone or {}):
            self.editor._go_to_missed(at)
        else:
            self.editor._go_to_place()
        step_keys(self, self.arrows.go)
        bottom = QHBoxLayout()
        bottom.addWidget(self.arrows, 1)
        bottom.addWidget(OkCancel(self))
        layout = QVBoxLayout(self)
        layout.addWidget(self.editor, 1)
        layout.addLayout(bottom)
        self.resize(800, 780)
        settings.keep_size(self, "snap_review")

    def accept(self):
        self.editor.finish()
        if problem := self.editor.problem():
            self.editor.note.setText(problem)
            return
        super().accept()

    def done(self, result):
        self.editor.stop()
        super().done(result)


class SnapDialog(ManyBooks):
    """taken() has a Snapped for every ticked book. Nothing is changed here."""

    def __init__(self, books, tools, parent=None):
        super().__init__(books, ["Chapters", "Moved", "Farthest", "Remark"], (300, 80, 70, 90),
                         f"Snap the chapters of {journal.books(len(books))} to pauses", parent)
        self.tools = tools
        self.compare_button = QPushButton("Look at it…")
        self.compare_button.setAutoDefault(False)
        self.compare_button.clicked.connect(self.compare)
        self.bottom.insertWidget(0, self.compare_button)
        self.table.itemSelectionChanged.connect(self._can_compare)
        self.table.doubleClicked.connect(lambda _: self.compare())
        self.resize(940, 560)
        settings.keep_size(self, "snap_books")
        self.go()

    def go(self):
        books = [copy.copy(book) for book in self.books]
        to_do = [row for row, book in enumerate(books) if len(book.chapters) > 1]
        for row, book in enumerate(books):
            self.show_row(row, str(len(book.chapters)) if len(book.chapters) > 1 else "None", "", "",
                          "" if len(book.chapters) > 1 else "There is nothing to snap.")
        total = sum(books[row].duration for row in to_do) or 1

        def job(stopped, progress, tell):
            tools, before = self.tools.until(stopped), 0
            for row in to_do:
                book = books[row]
                try:
                    found = kept_pauses.of(book, tools, lambda share: progress((before + share * book.duration) / total))
                    tell(row, snapped(book, found))
                except (ConversionError, OSError) as error:
                    tell(row, f"It could not be read. {error}")
                before += book.duration
                progress(before / total)

        def then(problem):
            if problem:
                journal.say(f"Snapping failed: {problem}")
                self.note.setText(str(problem))
        self.count = len(to_do)
        self.start(job, then)

    def found_one(self, row, found):
        count = str(len(self.books[row].chapters))
        if isinstance(found, str):
            del self.results[row]
            self.show_row(row, count, "", "", found)
            return
        self.results[row], moved, farthest, remark, good = found
        some = farthest > MOVED
        self.show_row(row, count, str(moved) if moved else "Only a little" if some else "None", f"{farthest:.1f} s" if some else "",
                      remark, tick=good if some else None)
        self._can_compare()

    def ticked(self):
        super().ticked()
        if self.work.busy:
            self.note.setText(f"Listening for pauses. {len(self.results)} of {journal.books(self.count)} done.")
            return
        chosen = self.taken()
        self.note.setText(f"{'' if self.complete else 'Stopped. '}The chapters of {journal.books(len(chosen))} move. Books with "
                          "a big move are not ticked, so look at those first.")

    def _can_compare(self):
        self.compare_button.setEnabled(self.selected() in self.results)

    def compare(self):
        """The old and the new chapters of one book. With OK it gets a tick."""
        if (row := self.selected()) not in self.results or not self.table.item(row, TICK).flags() & Qt.ItemIsUserCheckable:
            return
        book, found = self.books[row], self.results[row]
        dialog = SnapReview(book, found, self.tools, self)
        if dialog.exec():
            self.results[row] = Snapped(list(dialog.editor.chapters), dict(dialog.editor.doubtful), set(dialog.editor.locked),
                                        list(dialog.editor.untimed))
            self.table.item(row, TICK).setCheckState(Qt.Checked)

    def apply(self):
        """Gives the rows of the books that got their new chapters."""
        for row, found in self.taken().items():
            book, left = self.books[row], found.untimed
            if left is None:
                left = untimed.after_change(book.untimed, book.chapters, found.chapters)
            book.set_chapters(found.chapters)
            book.untimed = left
            book.unsure = dict(found.doubts)
            if found.locked is not None:
                book.lock(found.locked)
            journal.say(f"  {title_of(book)}: chapters snapped to pauses", True)
        return list(self.taken())
