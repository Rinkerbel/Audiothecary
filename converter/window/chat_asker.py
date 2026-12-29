"""Opens the page of a chatbot where nobody sees it, and tells what it answered. See chat_page.py for how the answer is found.

make_asker() gives an Asker, or None where there is nothing that the app can read a page with.
"""

import queue
import threading
import time
import uuid

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout, QWidget

from converter import journal
from converter.online import chat_page
from converter.window import check_window, driven
from converter.window.work import Message

SCRIPTS = {"send": chat_page.SEND, "copy": chat_page.COPY, "press": chat_page.ANSWER}


class Asker(QObject):
    """told gives ("answer", text), ("other", an answer without a list), ("lost", what is on the page), ("shown", ""), ("closed", "") or ("failed", why)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.told = Message(self)
        self.watch = self.place = self.address = None
        self.number = 0             # what still arrives of an earlier page is of no use
        self.timer = QTimer(self, interval=500)
        self.timer.timeout.connect(self._look)

    @property
    def busy(self):
        return self.watch is not None

    def ask(self, place, address, question=""):
        """question is only needed if it is not in the address. Then it is typed on the page."""
        self.stop()
        self.place, self.address, self.question = place, address, question
        self._watch(False)
        self._open(True)
        self.timer.start()

    def _watch(self, shown):
        self.watch = chat_page.Watch(time.monotonic(), self.place.sends, shown, bool(self.question))

    def show(self):
        """For somebody who wants to see the page, or has to do something there."""
        if self.watch and self.watch.shown is None:
            self.watch.show(time.monotonic())
            self._show_it()

    def _show_it(self):
        self._reveal()
        self.told.emit("shown", "")

    def _look(self):
        number = self.number
        self._run(chat_page.LOOK, lambda page: number == self.number and self._seen(page))

    def _seen(self, page):
        what = self.watch and self.watch.see(page, time.monotonic())
        if what == "fill" or what in SCRIPTS:
            number = self.number
            self._run(SCRIPTS.get(what) or chat_page.fill(self.question),
                      lambda done: number == self.number and what in ("fill", "send") and not done and self.show())
        elif what == "show":
            self._show_it()
        elif what and what[0] == "lost":
            journal.say(f"The answer of {self.place.name} could not be read")
            self.told.emit(*what)
        elif what:
            journal.say(f"Read the answer of {self.place.name} from its page ({what[0]})", True)
            self._finish("other" if what[0] == "other" else "answer", what[1])

    def _finish(self, what, value=""):
        self.stop()
        self.told.emit(what, value)

    def stop(self):
        self.timer.stop()
        self.number += 1
        if self.watch:
            self.watch = None
            self._end()

    def close(self):
        self.stop()


def tidy():
    """Delete what is left if the app ended in the middle of a question. A new one can be of an app that runs beside this one."""
    if check_window.folder is not None:
        for old in check_window.folder.glob("question-*"):
            if time.time() - old.stat().st_mtime > 3600:
                check_window.clear(old)


def _new_folder():
    """An empty one for a question. Every question begins without anything of the one before, as in a private window, and
    leaves nothing behind. The private windows of the browsers themselves do not do that in all of them."""
    return check_window.folder / f"question-{uuid.uuid4().hex[:8]}"


class ViewAsker(Asker):
    """Uses the web view that comes with Windows."""

    def __init__(self, view_class, parent=None):
        super().__init__(parent)
        self.view_class, self.window = view_class, None

    def _open(self, hidden):
        self.window = QDialog(self.parent(), Qt.Window)
        self.window.setWindowTitle(self.place.name)
        self.folder = _new_folder()
        check_window.use_folder(self.folder)
        self.view = self.view_class()
        # The view only looks at the folder shortly before it begins to load. After that, the other window has its own again,
        # which keeps its cookies.
        self.view.loadingChanged.connect(lambda _: check_window.use_folder())
        layout = QVBoxLayout(self.window)
        layout.addWidget(QWidget.createWindowContainer(self.view, self.window), 1)
        layout.addWidget(QLabel("The app reads the answer by itself, and then closes this window.", wordWrap=True))
        self.window.rejected.connect(self._closed)
        self.window.resize(*driven.SIZE)
        # ChatGPT waits with the question for as long as its page is not shown. So this is a window next to the screens.
        self.window.setAttribute(Qt.WA_ShowWithoutActivating)
        self.window.setWindowFlag(Qt.Tool)
        area = QGuiApplication.primaryScreen().virtualGeometry()
        self.window.move(area.right() + 200, area.top())
        self.view.setUrl(self.address)
        self.window.show()
        if not hidden:
            self._reveal()

    def _reveal(self):
        area = QGuiApplication.primaryScreen().availableGeometry()
        if self.parent():
            area = self.parent().screen().availableGeometry()
        self.window.resize(min(driven.SIZE[0], area.width() - 40), min(driven.SIZE[1], area.height() - 60))
        place = self.window.frameGeometry()
        place.moveCenter(area.center())
        self.window.move(place.topLeft())
        self.window.raise_()
        self.window.activateWindow()

    def _closed(self):
        if self.watch:
            self._finish("closed")

    def _run(self, script, then):
        self.view.runJavaScript(script, then)

    def _end(self):
        # In this order, because otherwise the app crashes at its end or the browser goes on.
        window, self.window = self.window, None
        window.hide()
        self.view.destroy()
        self.view.deleteLater()
        window.deleteLater()
        self.view = None
        check_window.use_folder()       # it can end before it began to load
        check_window.clear(self.folder)


class BrowserAsker(Asker):
    """Uses an installed browser, first without a window. One that is started so cannot show itself, so then it starts again
    with a window, and the question is asked once more."""

    def __init__(self, browsers, parent=None):
        super().__init__(parent)
        self.browsers, self.browser, self.folder, self.looking = list(browsers), None, None, False
        self.jobs, self.thread = queue.Queue(), None
        self.back = Message(self)
        self.back.connect(lambda then, *values: then(*values))

    def _do(self, job):
        """Everything that waits for the browser is done by one thread, one after the other."""
        self.jobs.put(job)
        if self.thread is None:
            self.thread = threading.Thread(target=self._work, daemon=True)
            self.thread.start()

    def _work(self):
        while job := self.jobs.get():
            job()

    def _open(self, hidden):
        number, address, self.looking = self.number, self.address, False

        def job():
            self._quit()
            if number != self.number:
                return
            try:
                self.folder = _new_folder()
                self.browser = driven.start_any(self.browsers, self.folder, address, hidden, journal.say)
            except OSError as error:
                self.back.emit(self._failed, number, str(error))
        self._do(job)

    def _failed(self, number, why):
        if number == self.number:
            self._finish("failed", why)

    def _reveal(self):
        self._watch(True)
        self._open(False)

    def _run(self, script, then):
        if self.looking:
            return
        self.looking, number = True, self.number

        def job():
            found, there = None, True
            if number == self.number and self.browser:
                there = self.browser.is_open()
                try:
                    found = self.browser.run(script) if there else None
                except (OSError, ValueError):
                    there = self.browser.is_open()
            self.back.emit(self._ran, number, then, found, there)
        self._do(job)

    def _ran(self, number, then, found, there):
        self.looking = False
        if number != self.number:
            return
        if there:
            then(found)
        else:
            self._finish("closed")

    def _quit(self):
        if self.browser:
            self.browser.close()
            self.browser = None
        if self.folder:
            check_window.clear(self.folder)
            self.folder = None

    def _end(self):
        self.looking = False
        self._do(self._quit)

    def close(self):
        super().close()
        if self.thread:
            self.jobs.put(None)
            # Otherwise the browser would go on without a window if the app ends right now.
            threading.Thread(target=self.thread.join, args=(15,)).start()
            self.thread = None


def possible(browser=""):
    """Whether make_asker() gives one. This is quick, so a window can ask while it opens."""
    return check_window.folder is not None and (check_window.has_web_view() or driven.any_installed(browser))


def make_asker(parent=None, browser=""):
    if check_window.folder is None:
        return None
    if view := check_window.web_view():
        return ViewAsker(view, parent)
    browsers = driven.installed(browser)
    return BrowserAsker(browsers, parent) if browsers else None
