"""Reads covers in the background, so that the list of books never waits for one."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QImage

from converter.window.widgets import picture_info

MOST_KEPT, LARGEST, WAIT = 50, 720, 50      # previews, pixels on each side, milliseconds


class Covers(QObject):
    """Gives small previews. Only the book that was asked for last gets an answer."""

    ready = Signal(object, object, str)     # the book, a QImage or None, what is known about it
    _read = Signal(object, object, object, str)

    def __init__(self, read, parent=None):
        super().__init__(parent)
        self.read = read                    # gives the bytes of the cover of a book, or None
        self.kept, self.wanted = OrderedDict(), None
        self.pool = ThreadPoolExecutor(1, thread_name_prefix="cover")
        self.timer = QTimer(self, singleShot=True, interval=WAIT)
        self.timer.timeout.connect(self._start)
        self._read.connect(self._done)

    @staticmethod
    def _key(book):
        return book.key, book.size, book.has_cover, book.new_cover and hash(book.new_cover)

    def find(self, book):
        """(preview, text about it) if it is known, or else None, and then ready follows."""
        self.wanted = book
        self.timer.stop()
        if book is None or not book.has_cover:
            return None, ""
        if known := self.kept.get(self._key(book)):
            self.kept.move_to_end(self._key(book))
            return known
        self.timer.start()
        return None

    def forget(self):
        self.kept.clear()

    def _start(self):
        if self.wanted is not None:
            self.pool.submit(self._work, self.wanted, self._key(self.wanted))

    def _work(self, book, key):
        if book is not self.wanted:         # another one was selected while this one waited
            return
        image, about = None, ""
        try:
            data = self.read(book)
            image, about = QImage.fromData(data or b""), picture_info(data)
            if max(image.width(), image.height()) > LARGEST:
                image = image.scaled(QSize(LARGEST, LARGEST), Qt.KeepAspectRatio,
                                     Qt.SmoothTransformation)
        except Exception:
            pass                            # only the preview; converting reports real problems
        try:
            self._read.emit(book, key, image, about)
        except RuntimeError:
            pass                            # the window is gone

    def _done(self, book, key, image, about):
        self.kept[key] = image, about
        while len(self.kept) > MOST_KEPT:
            self.kept.popitem(last=False)
        if book is self.wanted and key == self._key(book):
            self.ready.emit(book, image, about)
