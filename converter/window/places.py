"""The button that puts placeholders such as {author} into a line."""

import os
from pathlib import Path

from PySide6.QtWidgets import QMenu, QPushButton

from converter.books import naming
from converter.window.widgets import wrap


class PlacesButton(QPushButton):
    def __init__(self, line, folders=False):
        """With folders, one at the end of the line begins a new folder, and there are ready-made ones."""
        super().__init__("Insert")
        self.line, self.folders = line, folders
        menu = QMenu(self)
        if folders:
            for label, levels in naming.FOLDERS.items():
                menu.addAction(f"{label}\t{levels.replace('/', os.sep)}", lambda levels=levels: self.use(levels))
            menu.addSeparator()
        for name, label in naming.PLACES.items():
            menu.addAction(f"{label}\t{{{name}}}", lambda name=name: self.insert(name))
            if name == "part":
                menu.addAction(f"    {naming.PARTS}").setEnabled(False)
        self.setMenu(menu)
        self.setAutoDefault(False)
        self.setToolTip(wrap(("Puts a tag of each book in the folder. Audiobookshelf "
                              "needs a folder for each book. " if folders else "Puts a tag of each book in the name. ") +
                             "A part gets zeros in front of it, so that part 2 comes before part 10. A number says how "
                             f"many: {naming.PARTS}."))

    def use(self, levels):
        """Put these folders in the place of those that are made of tags now. The one that the user chose stays."""
        self.line.setText(str(Path(naming.OutputFolder(self.line.text().strip()).root, levels)))
        self.line.textEdited.emit(self.line.text())
        self.line.setFocus()

    def insert(self, name):
        text, place = self.line.text(), self.line.cursorPosition()
        starts = self.folders and place == len(text) and text[-1:].isalnum()
        self.line.insert((os.sep if starts else "") + f"{{{name}}}")
        self.line.textEdited.emit(self.line.text())
        self.line.setFocus()
