"""What can be done with a cover: the menu, and choosing, converting and saving one. The list of books and Fill in from files
both use it, and each says what happens with the result."""

import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu

from converter import journal
from converter.window import widgets
from converter.window.dialogs import CoverDialog
from converter.window.widgets import MessageBox

TITLE = "Cover"


class CoverMenu:
    """Opens the menu that make() gives on a click on a picture, with either button."""

    def __init__(self, picture, make):
        self.picture, self.make, self.closed = picture, make, 0
        picture.setContextMenuPolicy(Qt.CustomContextMenu)
        for asked in (picture.clicked, picture.customContextMenuRequested):
            asked.connect(self.open)

    def open(self, point):
        # The second click of a double click only closes the menu.
        soon = time.monotonic() - self.closed < QApplication.doubleClickInterval() / 1000
        if not soon and (menu := self.make()):
            widgets.open_menu(menu, self.picture.mapToGlobal(point))
            self.closed = time.monotonic()


def cover_menu(parent, choose, look_up, convert, save, remove, free, there, one, several=False):
    """free says whether the cover can be changed, there whether any book has one, and one whether that is a single book whose
    cover can be read. look_up and convert are None where that is not possible."""
    menu = QMenu(parent)
    menu.addAction("Choose another cover…", choose).setEnabled(free)
    menu.addAction("Look up cover online…", look_up or (lambda: None)).setEnabled(bool(free and look_up))
    menu.addAction("Convert or shrink these covers…" if several else "Convert or shrink this cover…",
                   convert or (lambda: None)).setEnabled(bool(free and convert and (there if several else one)))
    menu.addAction("Save this cover as…", save).setEnabled(one)
    menu.addAction("Remove cover", remove).setEnabled(free and there)
    return menu


def choose_cover(parent, soon, folder, then):
    """then(data) gets the picture that the user chose and maybe made smaller."""
    path, _ = QFileDialog.getOpenFileName(parent, "Choose a cover", str(folder),
                                          "Pictures (*.jpg *.jpeg *.png *.webp *.bmp *.gif)")
    if path:
        convert_cover(parent, soon, Path(path).read_bytes, then)


def convert_cover(parent, soon, read, then):
    """The same for the picture that read() gives, which can be on a slow drive."""
    def done(data, problem):
        if problem or data and QImage.fromData(data).isNull():
            MessageBox.warning(parent, TITLE, f"This picture could not be read.\n\n{problem or ''}".strip())
        elif data:
            dialog = CoverDialog(data, parent)
            if dialog.exec():
                then(dialog.data)
    soon.ask(read, done)


def save_cover(parent, soon, read, book):
    def done(data, problem):
        if problem or not data:
            MessageBox.warning(parent, TITLE, f"The cover could not be read.\n\n{problem or ''}")
            return
        ending = ".png" if data.startswith(b"\x89PNG") else ".jpg"
        path, _ = QFileDialog.getSaveFileName(parent, "Save the cover", book.path.stem + ending)
        if path:
            soon.ask(lambda: Path(path).write_bytes(data), lambda _, wrong: journal.say(
                f"The cover could not be saved: {wrong}" if wrong else
                f"Saved the cover of {book.title or book.path.stem} as {path}"))
    soon.ask(read, done)
