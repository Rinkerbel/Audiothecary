"""The window that moves the chapters of many books to the pauses in their sound."""

import copy
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

from converter import journal
from converter.audio import chapter_fit
from converter.audio.engine import ConversionError
from converter.books import kept_pauses, settings
from converter.window.compare_dialog import CompareDialog
from converter.window.many_books import TICK, ManyBooks, title_of

MOVED = 0.05            # seconds. Less is no difference
UNCLEAR = "There is no clear pause."


@dataclass
class Snapped:
    chapters: list
    doubts: dict        # start: why, for those to listen to


def snapped(book, found):
    """(Snapped, how many moved, the farthest move, what to look at, whether it is fine without looking)."""
    starts = [start for start, _ in book.chapters]
    result = chapter_fit.snap(starts, found, book.duration)
    moves = [new - old for old, new in zip(starts, result.starts)]
    doubts = {new: why for old, new in zip(starts, result.starts)
              if (why := chapter_fit.without_these(book.doubts.get(old, "")))}
    doubts |= {start: f"{doubts.get(start, '')} {UNCLEAR}".strip()
               for start, unsure in zip(result.starts, result.doubtful) if unsure}
    remarks = []
    if result.far:
        first = result.far[0]
        remarks.append(f"{len(result.far)} moved a lot, such as “{book.chapters[first][1] or first + 1}” by "
                       f"{abs(moves[first]):.0f} seconds." if len(result.far) > 1 else
                       f"“{book.chapters[first][1] or first + 1}” moved {abs(moves[first]):.0f} seconds.")
    if not result.fits and len(starts) >= chapter_fit.FEWEST:
        remarks.append("The chapters do not match this recording as a whole.")
    if unclear := sum(result.doubtful):
        remarks.append(f"{unclear} {'has' if unclear == 1 else 'have'} no clear pause.")
    farthest = max(map(abs, moves), default=0)
    good = not result.far and (result.fits or farthest <= chapter_fit.FAR)
    return (Snapped(list(zip(result.starts, book.chapter_names)), doubts), sum(abs(move) > MOVED for move in moves), farthest,
            " ".join(remarks), good)


class SnapDialog(ManyBooks):
    """taken() has a Snapped for every ticked book. Nothing is changed here."""

    def __init__(self, books, tools, parent=None):
        super().__init__(books, ["Chapters", "Moved", "Farthest", "Remark"], (300, 80, 70, 90),
                         f"Snap the chapters of {journal.books(len(books))} to pauses", parent)
        self.tools = tools
        self.compare_button = QPushButton("Compare…")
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
        self.show_row(row, count, str(moved) if moved else "None", f"{farthest:.1f} s" if moved else "", remark,
                      tick=good if moved else None)
        self._can_compare()

    def ticked(self):
        super().ticked()
        if self.work.busy:
            self.note.setText(f"Listening for pauses. {len(self.results)} of {journal.books(self.count)} done.")
            return
        chosen = self.taken()
        self.note.setText(f"{'' if self.complete else 'Stopped. '}The chapters of {journal.books(len(chosen))} move. Books with "
                          "a big move are not ticked, so compare those first.")

    def _can_compare(self):
        self.compare_button.setEnabled(self.selected() in self.results)

    def compare(self):
        """The old and the new chapters of one book. The answer is its tick."""
        if (row := self.selected()) not in self.results or not self.table.item(row, TICK).flags() & Qt.ItemIsUserCheckable:
            return
        book, found = self.books[row], self.results[row]
        dialog = CompareDialog(book, book.chapters, found.chapters, found.doubts, self.tools, self)
        dialog.exec()
        if dialog.answered:
            if dialog.result() and dialog.is_edited:
                self.results[row] = Snapped(dialog.chapters(), dialog.doubtful())
            self.table.item(row, TICK).setCheckState(Qt.Checked if dialog.result() else Qt.Unchecked)

    def apply(self):
        """Gives the rows of the books that got their new chapters."""
        for row, found in self.taken().items():
            self.books[row].set_chapters(found.chapters)
            self.books[row].unsure = dict(found.doubts)
            journal.say(f"  {title_of(self.books[row])}: chapters snapped to pauses", True)
        return list(self.taken())
