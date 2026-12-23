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
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from lookup import NeedsPerson, Stopped

CHECK = re.compile(r"captcha|challenge-platform|not a robot|verify (?:that )?you"
                   r"|are you (?:a )?human", re.IGNORECASE)
SCRIPT = ("JSON.stringify({address: location.href, type: document.contentType, "
          "text: (document.querySelector('pre') || document.body || {}).textContent || '', "
          "html: document.documentElement.outerHTML})")
FAILED = "The page could not be opened in a window. You can save it with your browser instead."
CLOSED = "The window was closed before the page was there. You can also open a saved page."
folder = None       # where the window keeps its cookies


def clear():
    """Delete the cookies. The browser of a window that was just closed holds them for a moment."""
    def work(place=folder):
        for _ in range(40):
            shutil.rmtree(place, ignore_errors=True)
            if not place.exists():
                return
            time.sleep(0.25)

    if folder:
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

    wanted = Signal(object)

    def __init__(self, view_class, parent=None):
        super().__init__(parent)
        self.view_class, self.window, self.job = view_class, None, None
        self.one = threading.Lock()         # one page at a time
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self._look)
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


class LinuxReader:
    """Uses an installed Chrome, Chromium, Edge or Brave with a folder of its own.

    The browser tells sites that a program controls it. That is left as it is.
    """

    BROWSERS = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                "microsoft-edge", "microsoft-edge-stable", "brave-browser", "vivaldi"]

    def __init__(self, browsers, log=print):
        self.browsers, self.log, self.process, self.session = list(browsers), log, None, None
        self.one, self.number, self.rest = threading.Lock(), 0, b""
        self.talking = threading.RLock()        # one question at a time goes through the pipe

    def read(self, address, stopped, is_page=lambda page: True):
        with self.one:
            try:
                if self.process is None or self.process.poll() is not None:
                    self._start_any(address)
                else:
                    self._call("Page.navigate", 10, url=address)
                started = time.monotonic()
                while time.monotonic() - started < 600:
                    if stopped.wait(1):
                        raise Stopped()
                    if self.process.poll() is not None:
                        raise NeedsPerson(CLOSED, address)
                    answer = self._call("Runtime.evaluate", 10, expression=SCRIPT,
                                        returnByValue=True)
                    page = answer.get("result", {}).get("value")
                    if page and (data := content(page, address, is_page)) is not None:
                        self.close()        # its folder keeps the cookies for the next page
                        return data
            except (OSError, ValueError):
                self.close()
                raise NeedsPerson(FAILED, address) from None
        raise NeedsPerson("The page took too long.", address)

    @classmethod
    def installed(cls, wanted=""):
        """The browsers that can be used, the best one first."""
        if wanted:
            return list(filter(None, [shutil.which(wanted)]))
        try:
            usual = subprocess.run(["xdg-settings", "get", "default-web-browser"], timeout=5,
                                   capture_output=True, text=True).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            usual = ""
        usual = usual.removesuffix(".desktop")
        names = [usual] if usual in cls.BROWSERS else []
        return list(dict.fromkeys(filter(None, map(shutil.which, names + cls.BROWSERS))))

    def _start_any(self, address):
        while self.browsers:
            try:
                self._start(address, self.browsers[0])
                self.log(f"The window for the check uses {self.browsers[0]}")
                return
            except (OSError, ValueError) as error:
                self.log(f"{self.browsers[0]} cannot be used for the check: {error}")
                self.close()
                self.browsers.pop(0)
        raise OSError("no browser")

    def _start(self, address, browser):
        commands, self.write = os.pipe()
        self.answers, replies = os.pipe()

        def give():
            # The browser reads from 3 and writes to 4. Move them away first, they may be in the way.
            first, second = os.dup(commands), os.dup(replies)
            high = max(first, second, 5) + 1
            os.dup2(first, high)
            os.dup2(second, high + 1)
            os.dup2(high, 3)
            os.dup2(high + 1, 4)

        self.rest = b""
        self.process = subprocess.Popen(
            [browser, f"--user-data-dir={folder}", "--remote-debugging-pipe",
             "--no-first-run", "--no-default-browser-check", f"--app={address}"],
            preexec_fn=give, close_fds=False, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(commands)
        os.close(replies)
        self.session = None
        for _ in range(50):
            pages = [t for t in self._call("Target.getTargets", 8)["targetInfos"]
                     if t["type"] == "page"]
            if pages:
                self.session = self._call("Target.attachToTarget", 8, flatten=True,
                                          targetId=pages[0]["targetId"])["sessionId"]
                return
            time.sleep(0.1)
        raise OSError("no page")

    def _call(self, method, seconds, **params):
        with self.talking:
            return self._ask(method, seconds, params)

    def _ask(self, method, seconds, params):
        import select
        self.number += 1
        message = {"id": self.number, "method": method, "params": params}
        if self.session:
            message["sessionId"] = self.session
        os.write(self.write, json.dumps(message).encode() + b"\0")
        end = time.monotonic() + seconds
        while True:
            while b"\0" in self.rest:
                line, _, self.rest = self.rest.partition(b"\0")
                answer = json.loads(line)
                if answer.get("id") == self.number:
                    if "error" in answer:
                        raise ValueError(answer["error"])
                    return answer["result"]
            left = end - time.monotonic()
            if left <= 0 or not select.select([self.answers], [], [], left)[0]:
                raise OSError("no answer")
            more = os.read(self.answers, 65536)
            if not more:
                raise OSError("closed")
            self.rest += more

    def close(self):
        if self.process is None:
            return
        try:
            self.session = None
            self._call("Browser.close", 3)
            self.process.wait(5)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            self.process.terminate()
        for pipe in (self.write, self.answers):
            os.close(pipe)
        self.process = None


def make_reader(parent=None, browser="", log=print):
    if folder is None:
        return None
    if sys.platform == "win32":
        try:
            from PySide6.QtWebView import QtWebView, QWebView
        except ImportError:
            return None
        os.environ["WEBVIEW2_USER_DATA_FOLDER"] = str(Path(folder))
        QtWebView.initialize()
        return WindowsReader(QWebView, parent)
    browsers = LinuxReader.installed(browser)
    return LinuxReader(browsers, log) if browsers else None
