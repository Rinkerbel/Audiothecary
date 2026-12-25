"""The window that makes the covers of many books smaller."""

import copy
from dataclasses import dataclass

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import QLabel, QVBoxLayout

from converter import journal
from converter.audio import engine
from converter.books import settings
from converter.books.sizes import size_text
from converter.window.cover_options import CoverOptions, can_stay, convert
from converter.window.many_books import BOOK, ManyBooks
from converter.window.widgets import Picture, picture_info

USUAL = 1500            # pixels, until somebody chooses another size
WORTH = 0.9             # a new cover is only ticked if it has less than this share of the old bytes
LITTLE = 100_000        # bytes. Saving a picture once more makes it a little worse, so less is not worth that
SMALL = 500             # pixels. Less than that looks blurred on a phone
SIDE = 40               # of the pictures in the list


@dataclass
class Found:
    small: QImage
    was: int            # bytes
    data: bytes         # the new cover, or empty if it stays as it is
    fits: bool          # whether audiobook files can hold the old one, so that nothing has to change

    @property
    def worth_it(self):
        return not self.fits or len(self.data) < WORTH * self.was and self.was - len(self.data) > LITTLE


def about(width, height):
    """What may need attention, which making it smaller does not solve."""
    remarks = []
    if abs(width - height) > 0.02 * max(width, height):
        remarks.append("It is not square.")
    if max(width, height) < SMALL:
        remarks.append("It is small, so it may look blurred.")
    return " ".join(remarks)


class CoversDialog(ManyBooks):
    """taken() has a Found for every ticked book. Nothing is changed here."""

    def __init__(self, books, tools, parent=None):
        super().__init__(books, ["Now", "New", "Remark"], (260, 190, 190),
                         f"Convert or shrink the covers of {journal.books(len(books))}", parent)
        self.tools, self.asked = tools, {}
        self.table.setIconSize(QSize(SIDE, SIDE))
        self.table.verticalHeader().setDefaultSectionSize(SIDE + 6)
        self.table.itemSelectionChanged.connect(self._preview)
        self.options = CoverOptions(show_before=False, show_after=False, usual=USUAL)
        self.options.pause.timeout.connect(self.go)     # it waits until the slider rests
        self.options.setMinimumWidth(250)
        self.picture = Picture()
        self.picture.setFixedSize(250, 250)
        hint = QLabel("1500 pixels are sharp on a phone. Publishers deliver covers for Audible with 2400 × 2400.",
                      wordWrap=True)
        hint.setMaximumWidth(260)
        side = QVBoxLayout()
        for widget in (self.picture, self.options, hint):
            side.addWidget(widget)
        side.addStretch()
        self.body.addLayout(side)
        self.resize(1080, 600)
        settings.keep_size(self, "covers")
        self.go()

    def go(self):
        books = [copy.copy(book) for book in self.books]
        kind, quality, longest = self.options.choice()
        for row in range(len(books)):
            self.show_row(row)

        def job(stopped, progress, tell):
            tools = self.tools.until(stopped)
            for row, book in enumerate(books):
                try:
                    old = engine.read_cover(book, tools)
                except engine.Cancelled:
                    raise
                except Exception as error:      # a broken file must not keep the others from being read
                    old = error
                image = QImage.fromData(old) if isinstance(old, bytes) else QImage()
                if image.isNull():
                    tell(row, "It has no cover." if old is None else f"The cover could not be read. "
                                                                    f"{old if isinstance(old, Exception) else ''}")
                else:
                    new = convert(old, kind, quality, longest)
                    small = image.scaled(QSize(2 * SIDE, 2 * SIDE), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    tell(row, (Found(small, len(old), b"" if new == old else new, can_stay(old)), picture_info(old),
                               picture_info(new), about(image.width(), image.height())))
                progress((row + 1) / len(books))

        def then(problem):
            if problem:
                self.note.setText(f"The covers could not be read. {problem}")
            self._preview()
        self.start(job, then)

    def found_one(self, row, found):
        if isinstance(found, str):
            del self.results[row]
            self.show_row(row, "", "", found)
            return
        self.results[row], before, after, remark = found
        found = self.results[row]
        self.show_row(row, before, after if found.data else "Stays as it is", remark,
                      tick=found.worth_it if found.data else None)
        self.table.item(row, BOOK).setIcon(QIcon(QPixmap.fromImage(found.small)))
        if self.selected() == row:
            self._preview()

    def _preview(self):
        found = self.results.get(self.selected())
        self.picture.show_picture(found and (found.data or found.small), None)

    def ticked(self):
        super().ticked()
        chosen = self.taken().values()
        was, new = sum(found.was for found in chosen), sum(len(found.data) for found in chosen)
        self.note.setText(f"{journal.books(len(chosen))} {'gets' if len(chosen) == 1 else 'get'} another cover: "
                          f"{size_text(was)} {'becomes' if len(chosen) == 1 else 'become'} {size_text(new)}." if chosen else
                          "" if self.work.busy else "No cover would get clearly smaller with this.")
