"""Suggests what is known already while a tag is typed."""

import re

from PySide6.QtCore import QStringListModel, Qt
from PySide6.QtWidgets import QCompleter

from converter.audio.engine import SEPARATOR


class Suggest(QCompleter):
    """Nothing changes until a suggestion is chosen. After a separator, the next value gets its own."""

    LAST = re.compile(rf"(.*(?:;|{re.escape(SEPARATOR)})\s*)?(.*)", re.DOTALL)     # what is before it, and the last value

    def __init__(self, edit, values, several=False):
        super().__init__(edit)
        self.edit, self.several = edit, several
        self.setModel(QStringListModel(values, self))
        self.setCaseSensitivity(Qt.CaseInsensitive)
        self.setFilterMode(Qt.MatchContains)
        self.setMaxVisibleItems(8)
        edit.setCompleter(self)

    def splitPath(self, path):
        return [self.LAST.fullmatch(path)[2].strip()] if self.several else [path]

    def pathFromIndex(self, index):
        chosen = index.data(Qt.DisplayRole)
        return (self.LAST.fullmatch(self.edit.text())[1] or "") + chosen if self.several else chosen
