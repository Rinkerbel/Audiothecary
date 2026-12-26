"""The part of the main window about the selected book."""

import math
import re

from PySide6.QtCore import QEvent, QMimeData, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPalette, QPixmap, QTextLayout, QTextOption
from PySide6.QtWidgets import (
    QApplication, QBoxLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMenu, QSizePolicy,
    QSplitter, QSplitterHandle, QTextBrowser, QTextEdit, QToolButton, QVBoxLayout, QWidget,
)

from converter.audio import durations
from converter.books.fields import as_shown
from converter.books.sizes import size_text
from converter.window import widgets
from converter.window.look import ChapterStrip, icon_label
from converter.window.table import RED, ROW_COLORS, clock, joined_from
from converter.window.theme import follow
from converter.window.widgets import Picture, blurred, sheets_icon, warning_icon, wrap

CODECS = {"aac": "AAC", "mp3": "MP3", "opus": "Opus", "flac": "FLAC", "vorbis": "Vorbis",
          "alac": "ALAC", "eac3": "E-AC-3", "ac3": "AC-3"}
DIFFERENT = "different values"


class Cover(Picture):
    clicked = Signal(QPoint)
    least = 120         # pixels
    lowest, highest = 60, 240       # above the details, so that a low window has room for those
    EDGE = 7            # pixels of the blurred background above and below the cover

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def stand(self, on):
        """Above the details, the cover has their width, and not beside them their height."""
        self.standing, self.scaled = on, None
        self.setMinimumSize(0, self.lowest if on else 0)
        self.setMaximumSize(16777215, self.highest if on else 16777215)
        self.fit()

    standing = False

    def fit(self):
        if self.standing:
            return
        self.setFixedWidth(max(self.least, min(self.height(), 360)))

    def paintEvent(self, event):
        """Above the details, a blurred copy of the cover fills the room beside it."""
        if not self.standing or self.picture.isNull():
            super().paintEvent(event)
            return
        if self.scaled is None:
            self.scaled = self._on_blurred()
        QPainter(self).drawPixmap(0, 0, self.scaled)

    def _on_blurred(self):
        ratio = self.devicePixelRatioF()
        whole, edge, sharp = self.size() * ratio, round(self.EDGE * ratio), self.ROUND * ratio
        result = QPixmap(whole)
        result.fill(Qt.transparent)
        painter = QPainter(result)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(blurred(self.picture, whole)))
        painter.drawRoundedRect(result.rect(), sharp, sharp)
        cover = self.picture.scaled(whole - QSize(2 * edge, 2 * edge), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        place = QRectF(cover.rect())
        place.moveCenter(QRectF(result.rect()).center())
        painter.setBrush(QColor(0, 0, 0, 14))       # one over the other, these are a soft shadow
        for step in range(1, 8):
            out = step * ratio * 0.6
            painter.drawRoundedRect(place.adjusted(-out, -out, out, out), sharp + out, sharp + out)
        painter.translate(place.topLeft())
        painter.setBrush(QBrush(cover))
        painter.drawRoundedRect(cover.rect(), sharp * 0.7, sharp * 0.7)
        painter.end()
        result.setDevicePixelRatio(ratio)
        return result

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(event.position().toPoint())


class Value(QLineEdit):
    """Text on one line that can be selected. If it does not fit, it is shortened until clicked."""

    def __init__(self, shorten=Qt.ElideRight):
        super().__init__(readOnly=True, frame=False)
        self.full, self.shorten, self.tip = "", shorten, ("", "")
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFocusPolicy(Qt.ClickFocus)
        palette = QPalette()
        palette.setColor(QPalette.Base, Qt.transparent)
        self.setPalette(palette)
        self.setTextMargins(-2, 0, 0, 0)

    def needed(self):
        """How wide it has to be to show all of the text."""
        return self.fontMetrics().horizontalAdvance(self.full) + 6

    def show_text(self, text, tooltip=""):
        self.full = " ".join(text.split())
        self.tip = tooltip, text
        self._fit()

    def _fit(self):
        shown = self.fontMetrics().elidedText(self.full, self.shorten, self.width() - 4)
        # What can be read as a whole anyway needs no tooltip.
        tip = self.tip[0] or (self.tip[1] if shown != self.full else "")
        self.setToolTip(wrap(tip) if tip else "")
        if not self.hasFocus():
            self.setText(shown)
            self.setCursorPosition(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def focusInEvent(self, event):
        self.setText(self.full)
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if event.reason() != Qt.PopupFocusReason:       # its menu can still copy the text
            self._fit()


class PathValue(Value):
    """Where a file goes. The folder is weaker than the name and is shortened first, and behind them can be a few words."""

    def __init__(self):
        super().__init__(Qt.ElideMiddle)
        self.name = self.note = ""

    def show_path(self, path, note=""):
        self.name, self.note = path.name, note
        self.show_text(str(path))
        self.update()

    def say(self, text):
        """Something else than a path."""
        self.name = self.note = ""
        self.show_text(text)
        self.update()

    def _fit(self):
        super()._fit()
        if self.name:
            self.setToolTip(wrap(self.full))

    def parts(self):
        """The folder, the name and the note as they fit."""
        metrics, room = self.fontMetrics(), self.width() - 4
        name = metrics.elidedText(self.name, Qt.ElideMiddle, room)
        room -= metrics.horizontalAdvance(name)
        note = f"   {self.note}" if self.note else ""
        if metrics.horizontalAdvance(note) > room / 3:
            note = ""
        folder = metrics.elidedText(self.full[:-len(self.name)], Qt.ElideMiddle, room - metrics.horizontalAdvance(note))
        return folder, name, note

    def paintEvent(self, event):
        if self.hasFocus() or not self.name:
            super().paintEvent(event)
            return
        painter, left = QPainter(self), 0
        weak, strong = self.palette().placeholderText().color(), self.palette().color(QPalette.Active, QPalette.Text)
        for text, color in zip(self.parts(), (weak, strong, weak)):
            painter.setPen(color)
            painter.drawText(self.rect().adjusted(left, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter | Qt.TextSingleLine, text)
            left += painter.fontMetrics().horizontalAdvance(text)


class Description(QTextBrowser):
    """Plain text to read. It looks like the section around it, and is edited in the tag editor."""

    edit = Signal()

    def __init__(self):
        super().__init__(openLinks=False)
        self.setFrameShape(QFrame.NoFrame)
        self.setMinimumWidth(140)
        self.setToolTip(wrap("Double-click to edit"))
        self.viewport().setAutoFillBackground(False)
        self.viewport().setCursor(Qt.ArrowCursor)
        palette = QPalette()
        palette.setColor(QPalette.Base, Qt.transparent)
        self.setPalette(palette)
        self.document().setDocumentMargin(2)

    def height_for(self, width):
        """How high all of the text is at this width. Room for the scroll bar is left out, because Qt only takes it away
        once the text fits beside it."""
        copy = self.document().clone(self)
        copy.setTextWidth(width - self.verticalScrollBar().sizeHint().width())
        height = math.ceil(copy.size().height())
        copy.deleteLater()
        return height

    def width_for(self, height, least, most):
        """The least width between these two at which the text needs no scroll bar, or most if there is none."""
        if self.height_for(least) <= height:
            return least
        if self.height_for(most) > height:
            return most
        while most - least > 4:
            middle = (least + most) // 2
            least, most = (middle, most) if self.height_for(middle) > height else (least, middle)
        return most

    def mouseDoubleClickEvent(self, event):
        self.edit.emit()

    def contextMenuEvent(self, event):
        widgets.open_menu(self.menu(), event.globalPos())

    def menu(self):
        menu = QMenu(self)
        menu.addAction("Edit book…", self.edit.emit)
        menu.addSeparator()
        menu.addAction("Copy", self.copy).setEnabled(self.textCursor().hasSelection())
        menu.addAction("Select all", self.selectAll)
        return menu


class Lines(QTextEdit):
    """Text that can be selected, as high as it needs to be. Unlike in a QLabel, a long path is broken off."""

    MOST = 5        # lines, more are scrolled to

    def __init__(self):
        super().__init__(readOnly=True, acceptRichText=False)
        self.setFrameShape(QFrame.NoFrame)
        self.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(40)
        self.viewport().setAutoFillBackground(False)
        self.document().setDocumentMargin(0)
        self.setPalette(self.clear_palette())
        self.setText("")

    @staticmethod
    def clear_palette():
        palette = QPalette()
        palette.setColor(QPalette.Base, Qt.transparent)
        return palette

    def text(self):
        return self.toPlainText()

    def setText(self, text):
        if text != self.text():         # a selection stays while nothing changes
            self.setPlainText(text)
        self._fit()

    def _fit(self):
        line = self.fontMetrics().lineSpacing()
        needed = math.ceil(self.document().size().height())
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarAsNeeded if needed > self.MOST * line else Qt.ScrollBarAlwaysOff)
        self.setFixedHeight(max(line, min(needed, self.MOST * line)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.FontChange:
            self._fit()


class TwoLines(Lines):
    """Always two lines high, so that nothing around it moves. A longer text is shortened, and its tooltip has all of it."""

    MOST = 2

    def __init__(self):
        self.full = ""
        super().__init__()
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def text(self):
        return self.full

    def setText(self, text):
        self.full = text
        self._fit()

    def _fit(self):
        self.setFixedHeight(self.MOST * self.fontMetrics().lineSpacing())
        shown = self._shortened(self.viewport().width())
        if shown != self.toPlainText():     # a selection stays while nothing changes
            self.setPlainText(shown)
        self.setToolTip("" if shown.replace("\n", " ").split() == self.full.split() else wrap(self.full))

    def _shortened(self, width):
        text, option = " ".join(self.full.split()), QTextOption()
        option.setWrapMode(self.wordWrapMode())
        layout = QTextLayout(text, self.font())
        layout.setTextOption(option)
        layout.beginLayout()
        ends = []
        while len(ends) < self.MOST + 1 and (line := layout.createLine()).isValid():
            line.setLineWidth(width)
            ends.append(line.textStart() + line.textLength())
        layout.endLayout()
        if len(ends) <= self.MOST:
            return text
        rest = text[ends[0]:]
        # Of a path, its end says the most.
        how = Qt.ElideMiddle if re.search(r"[\\/]", rest) else Qt.ElideRight
        return f"{text[:ends[0]].rstrip()}\n{self.fontMetrics().elidedText(rest, how, width - 2)}"

    def createMimeDataFromSelection(self):
        """All of it is copied if all that is shown is selected."""
        cursor = self.textCursor()
        if cursor.selectionEnd() - cursor.selectionStart() < len(self.toPlainText()):
            return super().createMimeDataFromSelection()
        data = QMimeData()
        data.setText(self.full)
        return data


class Handle(QSplitterHandle):
    """Beside the list, it gives the description more room, or the cover. Without room for that, it does nothing.

    A double click gives up what was chosen, and then the text says again how much room it gets.
    """

    def __init__(self, orientation, parent, info):
        super().__init__(orientation, parent)
        self.info, self.begin = info, None

    def enterEvent(self, event):
        self.look()
        super().enterEvent(event)

    def look(self):
        if self.info.standing:
            self.setCursor(Qt.SplitVCursor if any(self.info.cover_room()) else Qt.ArrowCursor)
        else:
            self.setCursor(Qt.SplitHCursor)
        self.update()

    def paintEvent(self, event):
        if not self.info.standing or any(self.info.cover_room()):
            super().paintEvent(event)

    def mousePressEvent(self, event):
        if not self.info.standing:
            super().mousePressEvent(event)
        elif event.button() == Qt.LeftButton:
            less, more = self.info.cover_room()
            high = self.info.cover.height()
            self.begin = event.globalPosition().y(), high, high - less, high + more

    def mouseMoveEvent(self, event):
        if not self.info.standing:
            super().mouseMoveEvent(event)
        elif self.begin and self.begin[2] < self.begin[3]:
            y, high, least, most = self.begin
            self.info.size_cover(round(min(max(high + event.globalPosition().y() - y, least), most)))

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.begin = None
            self.info.fit_again()

    def mouseReleaseEvent(self, event):
        if not self.info.standing:
            super().mouseReleaseEvent(event)
            if self.info.share:
                widgets.save("Window/description_share", self.info.share)
        elif self.begin:
            self.begin = None
            self.look()
            if self.info.cover_height:
                widgets.save("Window/cover_height", self.info.cover_height)


class Divided(QSplitter):
    def __init__(self, info):
        self.info = info
        super().__init__(Qt.Horizontal, childrenCollapsible=False)

    def event(self, event):
        done = super().event(event)
        if event.type() in (QEvent.Resize, QEvent.LayoutRequest):
            self.info.fit_description()
        return done

    def createHandle(self):
        return Handle(self.orientation(), self, self.info)


def audio_facts(book):
    """The codec with its profile and bitrate, and the sound that comes out."""
    codec = CODECS.get(book.codec, book.codec)
    if book.codec == "aac" and book.profile:        # AAC-LC is the usual kind, HE-AAC and xHE-AAC are others
        codec = book.profile if "AAC" in book.profile else f"{codec}-{book.profile}"
    kbps = f"{book.bitrate / 1000:.0f} kbps" if book.bitrate else ""
    rate = f"{book.sample_rate / 1000:g} kHz" if book.sample_rate else ""
    layout = book.channel_layout or (f"{book.channels} channels" if book.channels else "")
    return ", ".join(filter(None, [codec, kbps])), ", ".join(filter(None, [rate, layout]))


def lengths(book):
    """How long every chapter is, in seconds."""
    starts = [start for start, _ in book.chapters]
    return [max(0, end - start) for start, end in zip(starts, [*starts[1:], book.duration])]


def chapters_text(books):
    """How many chapters there are and how long a usual one is. Also what to say about that."""
    all_lengths = [length for book in books for length in lengths(book)]
    count = len(all_lengths)
    if not count:
        return "none", ""
    if count < 3 or not sum(all_lengths):
        return str(count), ""
    # Such as an opening or the credits, which say nothing about the real chapters.
    limit = sum(all_lengths) / count / 4
    usual = [length for length in all_lengths if length >= limit]
    minutes = round(sum(usual) / len(usual) / 60)
    text = ("under 1 min" if not minutes else f"about {durations.minutes(minutes)}")
    short = count - len(usual)
    note = f"Without {short} very short {'one' if short == 1 else 'ones'}" if short else ""
    return f"{count}, {text} each", note


class BookInfo(QGroupBox):
    TAGS = ["Series", "Genre", "Released", "Publisher", "Language"]
    FILE = ["Audio", "Sound", "Length", "Chapters", "Size", "Cover"]

    collapsed = Signal(bool)

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Selected book")
        self.tint, self.is_collapsed, self.has_values = None, False, False
        self.cover = Cover()
        self.cover.setCursor(Qt.PointingHandCursor)
        self.title, self.author, self.narrator = Value(), Value(), Value()
        self.people = Value()       # both of them on one line, when the details are collapsed
        self.people.hide()
        self.problem = QLabel()     # then it is the only sign that something is wrong
        self.problem.hide()
        self.joined = QLabel()      # and this the only one that it has several files
        self.joined.hide()
        self.arrow = QToolButton(autoRaise=True)
        self.arrow.setArrowType(Qt.DownArrow)
        self._name_arrow("Collapse the book details")
        self.arrow.clicked.connect(lambda: self.collapse(not self.is_collapsed))
        font = self.title.font()
        font.setPointSizeF(font.pointSizeF() * 1.45)
        font.setBold(True)
        self.title.setFont(font)
        font = self.author.font()
        font.setPointSizeF(font.pointSizeF() * 1.1)
        self.author.setFont(font)
        self.values = {name: Value() for name in [*self.TAGS, *self.FILE]}
        self.values["File"] = Value(Qt.ElideMiddle)
        self.captions = {}
        self.notes, self.status = Lines(), TwoLines()
        self.description = Description()
        self.strip, self.standing = ChapterStrip(), False
        self.strip.hide()

        self.groups = groups = QHBoxLayout()
        for names, stretch in ((self.TAGS, 1), (self.FILE, 1)):
            groups.addLayout(self._grid(names), stretch)
        groups.setSpacing(20)
        self.facts = QWidget()
        middle = QVBoxLayout(self.facts)
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(2)
        middle.addLayout(groups)
        below = self._grid(["File"])
        self.captions["Status"] = self._caption("Status")
        below.addWidget(self.captions["Status"], 1, 0, Qt.AlignTop)
        below.addWidget(self.status, 1, 1)
        below.setRowStretch(1, 0)
        middle.addLayout(below)
        middle.addWidget(self.notes)
        self.extra = QHBoxLayout()      # for a button about this book
        middle.addLayout(self.extra)
        self.middle = middle
        middle.addStretch(1)        # all the room that is left goes here
        self.cover_height = 0       # what somebody chose beside the list, or 0
        self.share = widgets.load("Window/description_share", 0)    # thousandths of the width below the list, in the same way
        self.fitting, self.cover_soon = False, QTimer(self, singleShot=True, interval=0, timeout=self._fit_cover)
        self.splitter = Divided(self)
        self.splitter.setHandleWidth(25)    # room on both sides, which can be dragged as well
        self.splitter.addWidget(self.facts)
        self.splitter.addWidget(self.description)
        self.splitter.splitterMoved.connect(self._moved)        # only by hand
        self.facts.setMinimumWidth(320)
        # The title has the whole width, and the description starts next to the details.
        self.right = right = QVBoxLayout()
        right.setContentsMargins(6, 0, 0, 0)
        right.setSpacing(2)
        top = QHBoxLayout()
        top.addWidget(self.title, 1)
        top.addWidget(self.joined)
        top.addWidget(self.problem)
        top.addWidget(self.arrow, 0, Qt.AlignTop)
        right.addLayout(top)
        right.addWidget(self.people)
        self.names, self.name_icons = QVBoxLayout(), []
        self.names.setSpacing(2)
        for value, name in ((self.author, "author"), (self.narrator, "narrator")):
            sign, line = icon_label(name, name.capitalize()), QHBoxLayout()
            line.setSpacing(6)
            line.addWidget(sign)
            line.addWidget(value, 1)
            self.names.addLayout(line)
            self.name_icons.append(sign)
        right.addLayout(self.names)
        self.splitter.setContentsMargins(0, 6, 0, 0)
        right.addWidget(self.splitter, 1)
        right.addWidget(self.strip)
        self.across = layout = QHBoxLayout(self)
        layout.addWidget(self.cover)
        layout.addLayout(right, 1)
        follow(self.status, self._color_status)
        follow(self.joined, lambda: self.joined.setPixmap(sheets_icon(
            self.palette().color(QPalette.PlaceholderText)).pixmap(18, 18)))

    about_copy = staticmethod(lambda book: None)     # (text, tooltip) for a copy of a file from elsewhere
    NOT_STANDING = ("Sound", "Cover", "File")       # there is less room, and these are looked at least

    def stand(self, on):
        """Beside the list instead of below it, with everything in one column."""
        self.standing = on
        down = QBoxLayout.TopToBottom if on else QBoxLayout.LeftToRight
        for layout in (self.across, self.groups):
            layout.setDirection(down)
        self.groups.setSpacing(1 if on else 20)
        self.splitter.setOrientation(Qt.Vertical if on else Qt.Horizontal)
        self.splitter.setHandleWidth(9 if on else 25)
        self.facts.setMinimumWidth(0 if on else 320)
        self.description.setMinimumHeight(42 if on else 0)      # two lines
        # Right below the details, or as wide as those and the description together.
        (self.right if on else self.middle).removeWidget(self.strip)
        if on:
            self.middle.insertWidget(self.middle.count() - 1, self.strip)
        else:
            self.right.addWidget(self.strip)
        self.cover.stand(on)
        self.size_cover(widgets.load("Window/cover_height", 0) if on else 0)
        self._size_facts()
        self.arrow.setVisible(not on)
        self._show_names()

    def size_cover(self, height):
        """Beside the list, a cover of this height if there is room, and the description gets the rest. With 0, the text says
        how high the cover is, see _fit_cover."""
        self.cover_height = height
        if self.standing:
            self.cover.setMaximumHeight(min(max(height, Cover.lowest), Cover.highest) if height else Cover.highest)
        self.across.setStretch(0, 1000 if self.standing else 0)
        self.across.setStretch(1, 1)
        self.fit_description()

    LEAST_SHARE, MOST_COVER, LEAST_COVER = 1 / 3, 1 / 2, 120

    def _moved(self, *_):
        if not self.standing:
            facts, text = self.splitter.sizes()
            self.share = round(1000 * text / max(1, facts + text))

    def fit_again(self):
        if self.standing:
            self.size_cover(0)
            widgets.save("Window/cover_height", 0)
        else:
            self.share = 0
            widgets.save("Window/description_share", 0)
            self.fit_description()

    def fit_description(self):
        """A long description gets more room, unless somebody chose how much it has. Below the list, it can be so wide that
        the other texts just fit, but for the file and the status, which can be endless. Beside the list, the cover gets
        smaller for it."""
        if self.fitting or self.is_collapsed or self.description.isHidden():
            return
        self.fitting = True
        if self.standing:
            self.cover_soon.start()
        else:
            room = sum(self.splitter.sizes())
            least = round(room * self.share / 1000 if self.share else room * self.LEAST_SHARE)
            most = least if self.share else max(least, room - self._needed_by_facts())
            wide = self.description.width_for(self.description.height(), least, most) if most > least else least
            if room and self.splitter.sizes()[1] != wide:
                self.splitter.setSizes([room - wide, wide])
        self.fitting = False

    def _fit_cover(self):
        """Once everything has its place, because until then one of the two can already have a new height and the other not yet.

        The cover and the description share what the details leave. The text gets what it needs, and at most half of
        that as long as the cover would get very small otherwise."""
        if not self.standing or self.cover_height or self.is_collapsed or self.description.isHidden():
            return
        both = self.cover.height() + self.description.height()
        needed = self.description.height_for(self.description.width())
        high = min(max(both - needed, round(both * self.MOST_COVER), self.LEAST_COVER), Cover.highest)
        if self.cover.maximumHeight() != high:
            self.cover.setMaximumHeight(high)

    def _needed_by_facts(self):
        """How wide the details are when no text in the two columns is cut off."""
        def wide(names):
            shown = [name for name in names if self.captions[name].isVisibleTo(self)]
            return max((self.captions[name].sizeHint().width() + 8 + self.values[name].needed() for name in shown), default=0)
        # Both columns are as wide as each other.
        return max(self.facts.minimumWidth(), self.facts.minimumSizeHint().width(),
                   2 * max(wide(self.TAGS), wide(self.FILE)) + self.groups.spacing())

    def cover_room(self):
        """How many pixels lower and higher the cover can be, for the description below the handle."""
        if self.description.isHidden():
            return 0, 0
        high = self.cover.height()
        return max(0, high - Cover.lowest), max(0, min(Cover.highest - high,
                                                       self.description.height() - self.description.minimumHeight()))

    def _size_facts(self):
        """Beside the list, the description gets all the room below the details, so that nothing stays empty between them."""
        policy = self.facts.sizePolicy()
        policy.setVerticalPolicy(QSizePolicy.Maximum if self.standing and not self.description.isHidden()
                                 else QSizePolicy.Preferred)
        self.facts.setSizePolicy(policy)

    def _show_names(self):
        """The captions and values that there is room for."""
        for name, field in self.values.items():
            shown = not (self.standing and name in self.NOT_STANDING)
            field.setVisible(shown)
            self.captions[name].setVisible(shown and self.has_values)

    def collapse(self, on):
        """Only show a small cover, the title and one line with the author and narrator."""
        if on and not self.is_collapsed:
            self.open_height = self.height()
        self.is_collapsed = on
        self.arrow.setArrowType(Qt.RightArrow if on else Qt.DownArrow)
        self._name_arrow("Show the book details" if on else "Collapse the book details")
        for widget in (self.author, self.narrator, self.splitter):
            widget.setVisible(not on)
        for sign, value in zip(self.name_icons, (self.author, self.narrator)):
            sign.setVisible(bool(value.full) and not on)
        self._show_strip()
        self.people.setVisible(on)
        self._show_problem()
        self._show_joined()
        self.cover.least = 40 if on else Cover.least
        if on:
            self.cover.setFixedWidth(40)        # it grows with the height that the text needs
        self.setMaximumHeight(16777215)
        self.layout().activate()
        if on:
            self.setMaximumHeight(self.minimumSizeHint().height())
        self.cover.fit()
        self.collapsed.emit(on)
        self.fit_description()

    def _show_strip(self, chapters=None):
        """chapters are their lengths and names."""
        if chapters is not None:
            self.strip.show_chapters(*chapters)
        self.strip.setVisible(bool(self.strip.lengths) and not self.is_collapsed)

    def _name_arrow(self, text):
        self.arrow.setToolTip(wrap(text))
        self.arrow.setAccessibleName(text)      # for screen readers

    def _show_problem(self, text=None):
        if text is not None:
            self.problem.setToolTip(wrap(text) if text else "")
            dark = self.palette().color(QPalette.Window).lightness() < 128
            icon = warning_icon(QColor("#ff9e80" if dark else "#b3261e"))
            self.problem.setPixmap(icon.pixmap(18, 18) if text else QPixmap())
        self.problem.setVisible(self.is_collapsed and bool(self.problem.toolTip()))

    def _show_joined(self, text=None):
        if text is not None:
            self.joined.setToolTip(wrap(text))
        self.joined.setVisible(self.is_collapsed and bool(self.joined.toolTip()))

    @staticmethod
    def _caption(name):
        caption = QLabel(name)
        caption.setForegroundRole(QPalette.PlaceholderText)
        caption.setMinimumWidth(62)
        return caption

    def show_status(self, row):
        """In the colours of the list."""
        self.status.setText(" ".join(filter(None, [
            row.status, "" if row.running else row.detail and "– " + row.detail])))
        self.tint = ROW_COLORS.get(row.status)
        self._color_status()
        failed = [self.status.text()] if self.tint == RED else []
        self._show_problem("\n\n".join(failed + self.warnings))

    def _color_status(self):
        palette, dark = self.status.clear_palette(), QApplication.palette().color(QPalette.Window).lightness() < 128
        tint = self.tint
        if tint:
            color = QColor.fromHsv(tint.hue(), 130 if dark else 220, 225 if dark else 130)
            palette.setColor(QPalette.Text, color)
        self.status.setPalette(palette)

    def _grid(self, names):
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(1)
        grid.setColumnStretch(1, 1)
        for row, name in enumerate(names):
            self.captions[name] = self._caption(name)
            grid.addWidget(self.captions[name], row, 0)
            grid.addWidget(self.values[name], row, 1)
        grid.setRowStretch(len(names), 1)
        return grid

    def text(self):
        """All that is shown."""
        fields = [self.title, self.author, self.narrator, *self.values.values()]
        return "\n".join([f.full for f in fields] + [self.status.text(), self.notes.text(),
                                                     self.description.toPlainText()])

    def _show(self, title, author="", narrator="", description="", notes=(), tooltips=None,
              **values):
        self.title.show_text(title)
        both = [author and "by " + author, narrator and "read by " + narrator]
        self.author.show_text(both[0])
        self.narrator.show_text(both[1])
        self.people.show_text(", ".join(filter(None, both)))
        for sign, text in zip(self.name_icons, (author, narrator)):
            sign.setVisible(bool(text) and not self.is_collapsed)
        self._show_strip(([], []))
        self.has_values = bool(values)
        self.warnings = []
        self._show_problem("")
        self._show_joined("")
        for name, field in self.values.items():
            field.show_text(values.get(name, ""), (tooltips or {}).get(name, ""))
        self._show_names()
        self.captions["Status"].hide()
        self.status.hide()
        self.notes.setText("\n".join(notes))
        self.notes.setVisible(bool(notes))
        self.description.setPlainText(description)
        self.description.setVisible(bool(description))
        self._size_facts()
        if self.standing and not self.cover_height and not description:
            self.size_cover(0)
        self.fit_description()

    def show_cover(self, image, about):
        self.cover.show_picture(image)
        self.values["Cover"].show_text(about or "none")

    def show_rows(self, rows, cover=None):
        """cover is a preview of the picture and what is known about it, or None if it comes later."""
        if not rows:
            self._show("")
            self.title.setPlaceholderText("Select a book to see its details")
            self.cover.show_picture(None, "")
            return
        books = [row.book for row in rows]

        def shared(texts, missing="none"):
            texts = set(texts)
            return DIFFERENT if len(texts) > 1 else texts.pop() or missing

        tag = lambda name: shared(book.get(name) for book in books)
        series = shared(f"{b.series or 'none'}, part {b.part}" if b.part else b.series for b in books)
        if series == DIFFERENT and tag("series") != DIFFERENT:
            series = tag("series")
        seconds = sum(b.duration for b in books)
        chapters, about_chapters = chapters_text(books)
        tooltips = {"Chapters": about_chapters}
        size = sum(row.book.size for row in rows)
        new = sum(row.new_size or row.estimate for row in rows)
        known = all(row.new_size for row in rows)
        values = {
            "Series": series, "Genre": as_shown("GENRE", tag("GENRE")), "Released": tag("DATE"),
            "Publisher": tag("PUBLISHER"), "Language": tag("LANGUAGE"),
            "Audio": shared(audio_facts(b)[0] for b in books),
            "Sound": shared(audio_facts(b)[1] for b in books),
            "Length": clock(seconds) + (" in total" if len(books) > 1 else ""),
            "Chapters": chapters,
            "Size": f"{size_text(size)} → {'' if known else 'about '}{size_text(new)}"}
        description = shared((b.get("DESCRIPTION") for b in books), "")
        if len(rows) > 1:
            covers = sum(b.has_cover for b in books)
            author, narrator = (shared((b.get(name) for b in books), f"unknown {name}") for name in ("author", "narrator"))
            self._show(f"{len(rows)} books selected",
                       "different authors" if author == DIFFERENT else author,
                       "different people" if narrator == DIFFERENT else narrator,
                       "" if description == DIFFERENT else description,
                       ["Right-click them to edit all their tags at once."],
                       tooltips, **values, Cover=f"{covers} of {len(books)} books have one",
                       File=shared((str(b.path.parent) for b in books), ""))
            self.cover.show_picture(None, "Click to set one cover for all")
            return

        row, book = rows[0], books[0]
        notes, warnings = [], []
        if book.added:
            notes.append("Filled in from other tags: " + ", ".join(
                f"{name} = {found[0]}" for name, found in book.added.items()))
        if book.part and not book.series:
            warnings.append("Many players only show a part together with a series.")
        if book.looks_swapped():
            warnings.append("The author and narrator look swapped. Players would show the narrator as "
                         "the author.")
        kinds = {path.suffix.lstrip(".").upper() for path in book.originals}
        values["Size"] = f"{' and '.join(sorted(kinds))}, {values['Size']}"
        file = str(book.path)
        if book.files:
            file = f"Joined from {len(book.files)} files in {book.path.parent}"
            tooltips = {**tooltips, "File": "\n".join(str(path) for path in book.originals)}
        if about := self.about_copy(book):
            tooltips = {**tooltips, "File": f"{about[1]}\n\n{tooltips.get('File', file)}"}
            file = f"{about[0]}: {file}"
        self._show(book.title or book.path.stem, book.author or "unknown author",
                   book.narrator or "unknown narrator", description, notes + warnings, tooltips,
                   **values,
                   Cover=(cover[1] or "none") if cover else "", File=file)
        self.cover.show_picture(*((cover[0],) if cover else (None, None)))
        self.warnings = warnings
        self._show_strip((lengths(book), [name for _, name in book.chapters]))
        self._show_joined(joined_from(book) if book.files else "")
        self.show_status(row)
        self.captions["Status"].show()
        self.status.show()
