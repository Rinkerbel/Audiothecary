"""The button that puts placeholders such as {author} into a line."""

import os

from PySide6.QtWidgets import QMenu, QPushButton

from converter.books import naming
from converter.window.widgets import wrap


class PlacesButton(QPushButton):
    def __init__(self, line, folders=False):
        """With folders, one at the end of the line begins a new folder."""
        super().__init__("Insert")
        self.line, self.folders = line, folders
        menu = QMenu(self)
        for name, label in naming.PLACES.items():
            if name == "part":
                self._add_parts(menu.addMenu(label))
            else:
                self._add(menu, label, name)
        self.setMenu(menu)
        self.setAutoDefault(False)
        self.setToolTip(wrap(("Puts a tag of each book in the folder. " if folders else "Puts a tag of each book in the name. ") +
                             "A part gets zeros in front of it, so that part 2 comes before part 10. A number says how "
                             f"many: {naming.PARTS}."))

    def _add(self, menu, label, name):
        menu.addAction(f"{label}\t{{{name}}}", lambda: self.insert(name))

    def _add_parts(self, menu):
        """A part can have zeros in front of it."""
        self._add(menu, "As long as the series needs", "part")
        for zeros in range(3):
            self._add(menu, "0" * zeros + "1", f"part:{zeros}")

    def insert(self, name):
        text, place = self.line.text(), self.line.cursorPosition()
        starts = self.folders and place == len(text) and text[-1:].isalnum()
        self.line.insert((os.sep if starts else "") + f"{{{name}}}")
        self.line.textEdited.emit(self.line.text())
        self.line.setFocus()
