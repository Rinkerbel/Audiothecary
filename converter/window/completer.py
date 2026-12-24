"""Suggests what is known already while a tag is typed."""

from PySide6.QtCore import QStringListModel, Qt
from PySide6.QtWidgets import QCompleter

from converter.audio.engine import SEPARATOR


class Suggest(QCompleter):
    """Nothing changes until a suggestion is chosen. After a separator, the next value gets its own."""

    def __init__(self, edit, values, several=False):
        super().__init__(edit)
        self.edit, self.several = edit, several
        self.setModel(QStringListModel(values, self))
        self.setCaseSensitivity(Qt.CaseInsensitive)
        self.setFilterMode(Qt.MatchContains)
        self.setMaxVisibleItems(8)
        edit.setCompleter(self)

    def splitPath(self, path):
        return [path.rpartition(SEPARATOR)[2].strip()] if self.several else [path]

    def pathFromIndex(self, index):
        chosen = index.data(Qt.DisplayRole)
        before, there, _ = self.edit.text().rpartition(SEPARATOR) if self.several else ("", "", "")
        return before + there + chosen
