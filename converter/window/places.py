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
                label = "Part, such as 01, or 001 in a long series"
            menu.addAction(f"{label}\t{{{name}}}", lambda name=name: self.insert(name))
            for form, about in naming.PARTS.items() if name == "part" else ():
                menu.addAction(f"{about}\t{{{form}}}", lambda form=form: self.insert(form))
        self.setMenu(menu)
        self.setAutoDefault(False)
        self.setToolTip(wrap(("Puts a tag of each book in the folder. " if folders else "Puts a tag of each book in the name. ") +
                             "A part gets zeros in front of it, so that part 2 comes before part 10. {part:0} gives it without "
                             "them, and {part:000} always with three digits."))

    def insert(self, name):
        text, place = self.line.text(), self.line.cursorPosition()
        starts = self.folders and place == len(text) and text[-1:].isalnum()
        self.line.insert((os.sep if starts else "") + f"{{{name}}}")
        self.line.textEdited.emit(self.line.text())
        self.line.setFocus()
