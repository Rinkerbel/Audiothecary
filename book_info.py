"""The part of the main window about the selected book."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QSizePolicy,
    QSplitter, QVBoxLayout, QWidget,
)

from table import clock, megabytes
from widgets import Picture, picture_info

CODECS = {"aac": "AAC", "mp3": "MP3", "opus": "Opus", "flac": "FLAC", "vorbis": "Vorbis",
          "alac": "ALAC", "eac3": "E-AC-3", "ac3": "AC-3"}
DIFFERENT = "different values"


class Cover(Picture):
    clicked = Signal()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setFixedWidth(max(120, min(self.height(), 360)))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()


class Value(QLineEdit):
    """Text on one line that can be selected, and read in the tooltip if it does not fit."""

    def __init__(self):
        super().__init__(readOnly=True, frame=False)
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFocusPolicy(Qt.ClickFocus)
        palette = self.palette()
        palette.setColor(QPalette.Base, Qt.transparent)
        self.setPalette(palette)
        self.setTextMargins(-2, 0, 0, 0)

    def show_text(self, text):
        self.setText(" ".join(text.split()))
        self.setCursorPosition(0)
        self.setToolTip(text)


def audio_facts(book):
    """The codec with its profile and bitrate, and the sound that comes out."""
    codec = CODECS.get(book.codec, book.codec)
    if book.codec == "aac" and book.profile:
        codec += " " + book.profile
    kbps = f"{book.bitrate / 1000:.0f} kbps" if book.bitrate else ""
    rate = f"{book.sample_rate / 1000:g} kHz" if book.sample_rate else ""
    layout = book.channel_layout or (f"{book.channels} channels" if book.channels else "")
    return ", ".join(filter(None, [codec, kbps])), ", ".join(filter(None, [rate, layout]))


def chapters_text(count, seconds):
    if not count:
        return "none"
    return f"{count}, about {clock(seconds / count)} each" if count > 1 else "1"


class BookInfo(QGroupBox):
    TAGS = ["Series", "Genre", "Released", "Publisher", "Language"]
    FILE = ["Audio", "Sound", "Length", "Chapters", "Size", "Cover"]

    def __init__(self):
        super().__init__("Selected book")
        self.cover = Cover()
        self.cover.setCursor(Qt.PointingHandCursor)
        self.cover.setToolTip("Click to choose another cover. Right-click for more.")
        self.title, self.author, self.narrator = Value(), Value(), Value()
        font = self.title.font()
        font.setPointSizeF(font.pointSizeF() * 1.45)
        font.setBold(True)
        self.title.setFont(font)
        font = self.author.font()
        font.setPointSizeF(font.pointSizeF() * 1.1)
        self.author.setFont(font)
        self.values = {name: Value() for name in [*self.TAGS, *self.FILE, "File"]}
        self.captions = {}
        self.notes = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.notes.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.description = QPlainTextEdit(readOnly=True)
        self.description.setFrameShape(QFrame.NoFrame)
        self.description.setPlaceholderText("No description")

        groups = QHBoxLayout()
        for names, stretch in ((self.TAGS, 1), (self.FILE, 1)):
            groups.addLayout(self._grid(names), stretch)
        groups.setSpacing(20)
        self.facts = QWidget()
        middle = QVBoxLayout(self.facts)
        middle.setContentsMargins(6, 0, 6, 0)
        middle.setSpacing(2)
        for widget in (self.title, self.author, self.narrator):
            middle.addWidget(widget)
        middle.addSpacing(6)
        middle.addLayout(groups)
        middle.addLayout(self._grid(["File"]))
        middle.addWidget(self.notes)
        self.extra = QHBoxLayout()      # for a button about this book
        middle.addLayout(self.extra)
        middle.addStretch()
        self.splitter = QSplitter(Qt.Horizontal, childrenCollapsible=False)
        self.splitter.addWidget(self.facts)
        self.splitter.addWidget(self.description)
        self.splitter.setSizes([640, 360])
        self.splitter.setStretchFactor(0, 2)
        self.splitter.setStretchFactor(1, 1)
        self.facts.setMinimumWidth(320)
        self.description.setMinimumWidth(140)
        layout = QHBoxLayout(self)
        layout.addWidget(self.cover)
        layout.addWidget(self.splitter, 1)

    def _grid(self, names):
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(1)
        grid.setColumnStretch(1, 1)
        for row, name in enumerate(names):
            caption = QLabel(name)
            caption.setForegroundRole(QPalette.PlaceholderText)
            caption.setMinimumWidth(62)
            self.captions[name] = caption
            grid.addWidget(caption, row, 0)
            grid.addWidget(self.values[name], row, 1)
        grid.setRowStretch(len(names), 1)
        return grid

    def text(self):
        """All that is shown."""
        fields = [self.title, self.author, self.narrator, *self.values.values()]
        return "\n".join([f.text() for f in fields]
                         + [self.notes.text(), self.description.toPlainText()])

    def _show(self, title, author="", narrator="", description="", notes=(), **values):
        self.title.show_text(title)
        self.author.show_text(author)
        self.narrator.show_text(narrator)
        for name, field in self.values.items():
            field.show_text(values.get(name, ""))
            self.captions[name].setVisible(bool(values))
        self.notes.setText("\n".join(notes))
        self.notes.setVisible(bool(notes))
        self.description.setPlainText(description)
        self.description.setVisible(bool(values))

    def show_rows(self, rows, cover=None):
        """cover is the picture of the book if there is just one."""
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
        series = shared(f"{b.series}, part {b.part}" if b.series and b.part else b.series
                        for b in books)
        if series == DIFFERENT and tag("series") != DIFFERENT:
            series = tag("series")
        seconds, count = sum(b.duration for b in books), sum(len(b.chapters) for b in books)
        size = sum(row.book.size for row in rows)
        new = sum(row.new_size or row.estimate for row in rows)
        known = all(row.new_size for row in rows)
        values = {
            "Series": series, "Genre": tag("GENRE"), "Released": tag("DATE"),
            "Publisher": tag("PUBLISHER"), "Language": tag("LANGUAGE"),
            "Audio": shared(audio_facts(b)[0] for b in books),
            "Sound": shared(audio_facts(b)[1] for b in books),
            "Length": clock(seconds) + (" in total" if len(books) > 1 else ""),
            "Chapters": chapters_text(count, seconds),
            "Size": f"{megabytes(size)} → {'' if known else 'about '}{megabytes(new)}"}
        description = shared((b.get("DESCRIPTION") for b in books), "")
        if len(rows) > 1:
            covers = sum(b.has_cover for b in books)
            author, narrator = tag("author"), tag("narrator")
            self._show(f"{len(rows)} books selected",
                       "by " + ("different authors" if author == DIFFERENT else author),
                       "Read by " + ("different people" if narrator == DIFFERENT else narrator),
                       "" if description == DIFFERENT else description,
                       ["Right-click them to edit all their tags at once."],
                       **values, Cover=f"{covers} of {len(books)} books have one",
                       File=shared((str(b.path.parent) for b in books), ""))
            self.cover.show_picture(None, "Click to set one cover for all")
            return

        row, book = rows[0], books[0]
        notes = []
        if book.missing():
            notes.append("This book has no " + ", ".join(book.missing()) + ".")
        if book.added:
            notes.append("Filled in for Voice from other tags: " + ", ".join(
                f"{name} = {found[0]}" for name, found in book.added.items()))
        if book.looks_swapped():
            notes.append("The author and narrator look swapped. Voice would show the narrator as "
                         "the author.")
        if row.detail or row.status != "Ready":
            notes.append(f"Status: {row.detail or row.status}")
        values["Size"] = f"{book.path.suffix.lstrip('.').upper()}, {values['Size']}"
        self._show(book.title or book.path.stem, f"by {book.author or 'unknown author'}",
                   f"Read by {book.narrator or 'unknown narrator'}", description, notes, **values,
                   Cover=picture_info(cover) or "none", File=str(book.path))
        self.cover.show_picture(cover)
