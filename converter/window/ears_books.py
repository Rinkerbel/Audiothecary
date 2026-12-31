"""The window that finds the chapters of several books with your own ears, one book after another."""

import copy

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QVBoxLayout

from converter.audio.engine import ConversionError
from converter.books import kept_pauses, settings
from converter.window.chapter_editor import ChapterEditor
from converter.window.many_books import title_of
from converter.window.undo_buttons import ChapterSteps, step_keys
from converter.window.widgets import wrap
from converter.window.work import Work

LOOKS = 1000        # milliseconds between two looks whether the pauses of this book are known


class EarsBooks(QDialog):
    """heard has {place in books: the ChapterEditor} of those that the user went through, also after Cancel, which only
    leaves out the book that is shown."""

    def __init__(self, books, tools, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Find the chapters of {len(books)} books with your own ears" if len(books) > 1 else
                            "Find the chapters of a book with your own ears")
        self.books, self.tools, self.heard, self.editors, self.at = list(books), tools, {}, {}, 0
        self.name = QLabel(textFormat=Qt.PlainText)
        font = self.name.font()
        font.setBold(True)
        self.name.setFont(font)
        self.pages, self.arrows = QStackedWidget(), QStackedWidget()        # each editor, and its buttons for undo
        self.back = self._button("Previous book", lambda: self.go_to(self.at - 1))
        self.skip = self._button("Skip book", self.skip_book, "Goes on without using anything for this book")
        self.next = self._button("Next book", lambda: self.use(True), "Uses these chapters and goes on to the next book")
        self.finish = self._button("Finish", lambda: self.use(False), "Uses these chapters and closes this window")
        cancel = self._button("Cancel", self.reject, "Closes this window. Only what you did in this book is not used.")
        bottom = QHBoxLayout()
        bottom.addWidget(self.arrows, 1)
        for button in (self.back, self.skip, self.next, self.finish, cancel):
            bottom.addWidget(button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.name)
        layout.addWidget(self.pages, 1)
        layout.addLayout(bottom)
        step_keys(self, lambda redo: self.arrows.currentWidget().go(redo))
        # Finding the pauses takes minutes for a long book, so it does that for the next ones while the user listens.
        self.reading, self.reads = Work(self), None
        self.looks = QTimer(self, interval=LOOKS, timeout=self._read_ahead)
        self.looks.start()
        self.resize(800, 820)
        settings.keep_size(self, "ears_books")
        self.go_to(0)

    @staticmethod
    def _button(text, action, tip=""):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.setToolTip(wrap(tip))
        button.clicked.connect(lambda: action())
        return button

    @property
    def editor(self):
        return self.editors[self.at]

    def go_to(self, place):
        self._leave()
        self.at, book = place, self.books[place]
        if self.reads == place:         # the editor does it now, and shows how far it is
            self.reading.stop()
            self.reads = None
            self.looks.start()
        if place not in self.editors:
            self.editors[place] = ChapterEditor(copy.copy(book), self.tools)
            self.pages.addWidget(self.editor)
            self.arrows.addWidget(ChapterSteps(self.editor))
        self.pages.setCurrentWidget(self.editor)
        self.arrows.setCurrentIndex(self.pages.currentIndex())
        self.name.setText(f"Book {place + 1} of {len(self.books)}: {title_of(book)}")
        more = place < len(self.books) - 1
        self.back.setEnabled(place > 0)
        self.skip.setEnabled(more)
        self.next.setEnabled(more)
        self.editor.listen_yourself()

    def _leave(self):
        if editor := self.editors.get(self.at):
            editor.finish()
            editor.end_round()
            editor.stop()

    def use(self, go_on):
        editor, book = self.editor, self.books[self.at]
        editor.finish()
        if problem := editor.problem():
            editor.note.setText(problem)
            return
        # The first pause already adds an opening to a book without chapters. That alone is nothing to use.
        if len(editor.chapters) > 1 and editor.chapters != book.chapters:
            self.heard[self.at] = editor
        else:
            self.heard.pop(self.at, None)
        self.go_to(self.at + 1) if go_on else self.accept()

    def skip_book(self):
        self.heard.pop(self.at, None)
        self.go_to(self.at + 1)

    def _read_ahead(self):
        if self.editor.pauses is None or self.reading.busy:
            return
        self.looks.stop()
        rows = range(self.at + 1, len(self.books))

        def job(stopped, _):
            tools = self.tools.until(stopped)
            for row in rows:
                tools.go_on()
                self.reads = row
                try:
                    kept_pauses.of(self.books[self.reads], tools)
                except (ConversionError, OSError):      # the editor says it when it comes to that book
                    pass
            self.reads = None
        self.reading.start(job, lambda *_: None)

    def done(self, result):
        self.looks.stop()
        self.reading.stop()
        self._leave()
        super().done(result)
