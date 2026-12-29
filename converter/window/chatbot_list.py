"""The list of chatbots to ask in the browser, with those that need an account at the bottom."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QComboBox, QStyle

from converter.window.widgets import WholeRows

NOTE = Qt.UserRole + 1      # what is different about this one
SPACE = 12


class _Notes(WholeRows):
    """Writes the note of a line in grey at the right."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        # A heading is not enabled, and the colour for that is hard to read.
        option.palette.setColor(QPalette.Disabled, QPalette.Text, option.palette.color(QPalette.PlaceholderText))

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(max(size.height(), option.fontMetrics.height() + 8))
        if note := index.data(NOTE):
            size.setWidth(size.width() + 2 * SPACE + option.fontMetrics.horizontalAdvance(note))
        return size

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if note := index.data(NOTE):
            chosen = option.state & QStyle.State_Selected
            painter.save()
            painter.setFont(option.font)
            painter.setPen(option.palette.color(QPalette.HighlightedText if chosen else QPalette.PlaceholderText))
            painter.drawText(option.rect.adjusted(0, 0, -SPACE, 0), Qt.AlignRight | Qt.AlignVCenter, note)
            painter.restore()


class ChatbotList(QComboBox):
    def __init__(self, places):
        super().__init__()
        for heading, account in (("Without signing in", False), ("Sign-in needed", True)):
            self.addItem(heading)
            item = self.model().item(self.count() - 1)
            item.setFlags(Qt.NoItemFlags)
            font = item.font()
            font.setBold(True)
            item.setFont(font)
            for place in places:
                if place.account == account:
                    self.addItem(place.name, place)
                    self.setItemData(self.count() - 1, "" if place.asked else "paste the question", NOTE)
        self.setItemDelegate(_Notes(self))
        self.setMaxVisibleItems(self.count())
        self.choose("")

    def choose(self, name):
        """The one with this name, or else the first one, because a heading cannot be chosen."""
        row = self.findText(name, Qt.MatchExactly) if name else -1
        self.setCurrentIndex(row if row >= 0 and self.itemData(row) else 1)

    def showPopup(self):
        view = self.view()
        view.setMinimumWidth(view.sizeHintForColumn(0) + 2 * SPACE)     # else a note can end up on top of the name
        super().showPopup()
