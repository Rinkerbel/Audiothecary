"""A window for sites that want to see that a person is there.

The user passes the check in it, and the app reads the page that is then shown. Nothing here clicks,
types, solves or hides anything. The cookies stay in the folder of that window and are not used
anywhere else.

make_reader() gives an object with close() and read(address, stopped, is_page), which is called from
another thread and waits for the page. It gives None where there is no such window.
"""

import json
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from converter.online.lookup import NeedsPerson, Stopped
from converter.window import driven
from converter.window.work import Message

CHECK = re.compile(r"captcha|challenge-platform|not a robot|verify (?:that )?you"
                   r"|are you (?:a )?human", re.IGNORECASE)
SCRIPT = ("JSON.stringify({address: location.href, type: document.contentType, "
          "text: (document.querySelector('pre') || document.body || {}).textContent || '', "
          "html: document.documentElement.outerHTML})")
FAILED = "The page could not be opened in a window."
CLOSED = "The window was closed before the page was there."
folder = None       # where the window keeps its cookies


def use_folder(place=None):
    """The next web view of Windows keeps its things there, or in the usual folder."""
    os.environ["WEBVIEW2_USER_DATA_FOLDER"] = str(Path(place or folder))


def clear(place=None):
    """Delete the cookies, or another folder of a browser. One that was just closed holds its files for a moment."""
    place = place or folder

    def work():
        for _ in range(40):
            shutil.rmtree(place, ignore_errors=True)
            if not place.exists():
                return
            time.sleep(0.25)

    if place:
        thread = threading.Thread(target=work)
        thread.start()
        return thread


def content(page, address, is_page):
    """The bytes of a page that was read with SCRIPT, or None if it is not the wanted one yet."""
    try:
        page = json.loads(page)
        if urlsplit(page["address"]).netloc != urlsplit(address).netloc:
            return None
        if "json" in page["type"]:
            json.loads(page["text"])
            return page["text"].encode()
        # A page of a book can mention a captcha too, in the form for its newsletter.
        there = is_page(page["html"]) and not CHECK.search(page["html"][:3000])
        return page["html"].encode() if there else None
    except (KeyError, TypeError, ValueError):
        return None


class _Job:
    def __init__(self, address, is_page):
        self.address, self.is_page = address, is_page
        self.done, self.answer = threading.Event(), None

    def finish(self, answer):
        self.answer = answer
        self.done.set()


class WindowsReader(QObject):
    """Uses the web view that comes with Windows, through Qt."""

    def __init__(self, view_class, parent=None):
        super().__init__(parent)
        self.view_class, self.window, self.job = view_class, None, None
        self.one = threading.Lock()         # one page at a time
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self._look)
        self.wanted = Message(self)
        self.wanted.connect(self._open)

    def read(self, address, stopped, is_page=lambda page: True):
        with self.one:
            job = _Job(address, is_page)
            self.wanted.emit(job)
            while not job.done.wait(0.1):
                if stopped.is_set():
                    raise Stopped()
        if job.answer is None:
            raise NeedsPerson(CLOSED, address)
        return job.answer

    def _open(self, job):
        self.job = job
        if self.window is None:
            self._build()
        self.view.setUrl(job.address)
        self.timer.start()
        # Most pages come at once after the check was passed, and then nobody needs the window.
        QTimer.singleShot(2500, lambda: self.job is job and self.window.show())

    def _build(self):
        self.window = QDialog(self.parent(), Qt.Window)
        self.window.setWindowTitle("Confirm that you are a person")
        use_folder()
        self.view = self.view_class()
        self.view.loadingChanged.connect(lambda _: self._look())
        area = QWidget.createWindowContainer(self.view, self.window)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.window.reject)
        line = QHBoxLayout()
        line.addWidget(QLabel("The site asks for this. The window closes when the page is there."),
                       1)
        line.addWidget(cancel)
        layout = QVBoxLayout(self.window)
        layout.addWidget(area, 1)
        layout.addLayout(line)
        self.window.rejected.connect(lambda: self._finish(None))
        self.window.resize(820, 640)

    def _look(self):
        job = self.job
        if job:
            self.view.runJavaScript(SCRIPT, lambda page: self._seen(job, page))

    def _seen(self, job, page):
        answer = content(page, job.address, job.is_page)
        if answer is not None and job is self.job:
            self._finish(answer)
            self.window.hide()

    def _finish(self, answer):
        job, self.job = self.job, None
        self.timer.stop()
        if job:
            job.finish(answer)

    def close(self):
        self._finish(None)
        if self.window:
            self.window.hide()
            # In this order, because otherwise the app crashes at its end or the browser goes on.
            self.view.destroy()
            self.view.deleteLater()
            self.window.deleteLater()
            self.window = self.view = None


class BrowserReader:
    """Uses an installed browser with a folder of its own."""

    def __init__(self, browsers, log=print):
        self.browsers, self.log, self.browser = list(browsers), log, None
        self.one = threading.Lock()

    def read(self, address, stopped, is_page=lambda page: True):
        with self.one:
            try:
                if self.browser is None or not self.browser.is_open():
                    self._start_any(address)
                else:
                    self.browser.go_to(address)
                started = time.monotonic()
                while time.monotonic() - started < 600:
                    if stopped.wait(1):
                        raise Stopped()
                    if not self.browser.is_open():
                        raise NeedsPerson(CLOSED, address)
                    page = self.browser.run(SCRIPT)
                    if page and (data := content(page, address, is_page)) is not None:
                        self.close()        # its folder keeps the cookies for the next page
                        return data
            except (OSError, ValueError):
                self.close()
                raise NeedsPerson(FAILED, address) from None
        raise NeedsPerson("The page took too long.", address)

    def _start_any(self, address):
        self.close()
        self.browser = driven.start_any(self.browsers, folder, address, False, self.log)

    def close(self):
        if self.browser:
            self.browser.close()
            self.browser = None


def has_web_view():
    """Whether Windows has its web view. Qt says nothing if it is missing, and then shows an empty window. This is how
    Microsoft says to look for it."""
    if sys.platform != "win32":
        return False
    if os.environ.get("WEBVIEW2_BROWSER_EXECUTABLE_FOLDER"):
        return True
    import winreg
    name = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for root, place in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node"), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE"),
                        (winreg.HKEY_CURRENT_USER, "Software")):
        try:
            with winreg.OpenKey(root, f"{place}\\{name}") as key:
                if winreg.QueryValueEx(key, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            continue
    return False


def web_view():
    """The class for a web view of Windows, or None without one."""
    if not has_web_view():
        return None
    try:
        from PySide6.QtWebView import QtWebView, QWebView
    except ImportError:
        return None
    use_folder()
    QtWebView.initialize()
    return QWebView


def make_reader(parent=None, browser="", log=print):
    if folder is None:
        return None
    if view := web_view():
        return WindowsReader(view, parent)
    browsers = driven.installed(browser)
    return BrowserReader(browsers, log) if browsers else None
