"""The list of chatbots to ask in the browser, with a note at those that need more work."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QComboBox, QStyle

from converter.window.widgets import WholeRows

NOTE = Qt.UserRole + 1      # what is different about this one
SPACE = 12


class _Notes(WholeRows):
    """Writes the note of a line in grey at the right."""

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
        for row, place in enumerate(places):
            self.addItem(place.name, place)
            self.setItemData(row, "" if place.asked else "paste the question", NOTE)
        self.setItemDelegate(_Notes(self))

    def choose(self, name):
        """The one with this name, or else the first one."""
        self.setCurrentIndex(max(self.findText(name, Qt.MatchExactly), 0))

    def showPopup(self):
        view = self.view()
        view.setMinimumWidth(view.sizeHintForColumn(0) + 2 * SPACE)     # else a note can end up on top of the name
        super().showPopup()
