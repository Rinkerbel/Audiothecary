"""Tests for the window in which the user passes a check, with a made-up site on this computer."""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PySide6.QtWidgets import QApplication

from converter.online.lookup import NeedsPerson
from converter.window import check_window
from test_app import wait

CHECK_PAGE = b"""<title>Check</title><button onclick="document.cookie='passed=1;max-age=999';
location.reload()">I am a person</button>"""


@pytest.fixture
def site():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            passed = "passed=1" in (self.headers.get("Cookie") or "")
            data = self.path.startswith("/data")
            self.send_response(200 if passed else 202)
            self.send_header("Content-Type", "application/json" if passed and data else "text/html")
            self.end_headers()
            self.wfile.write(CHECK_PAGE if not passed else b'{"a": 1}' if data
                             else b"<h1>The book page</h1>")

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def is_page(page):
    return "The book page" in page


def test_only_the_wanted_page_counts():
    def seen(address="https://a.org/x", kind="text/html", text="", html="<h1>The book page</h1>"):
        page = json.dumps({"address": address, "type": kind, "text": text, "html": html})
        return check_window.content(page, "https://a.org/x", is_page)

    assert seen() == b"<h1>The book page</h1>"
    assert seen(html="<p>Loading</p>") is None and seen(address="https://b.org/x") is None
    assert seen(html="<title>Captcha</title>The book page") is None
    assert seen(kind="application/json", text='{"a": 1}') == b'{"a": 1}'
    assert check_window.content(None, "https://a.org/x", is_page) is None


def test_passing_a_check(site, tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    if QApplication.platformName() == "offscreen":
        pytest.skip("needs a real window")
    monkeypatch.setattr(check_window, "folder", tmp_path / "profile")
    reader = check_window.make_reader()
    if reader is None:
        pytest.skip("no window for this on this computer")
    answers = []

    def read(path):
        try:
            answers.append(reader.read(site + path, threading.Event(), is_page))
        except NeedsPerson as problem:
            answers.append(str(problem))

    def click(script="document.querySelector('button').click()"):
        """The part of the user. The app itself never does this."""
        if sys.platform == "win32":
            reader.view.runJavaScript(script, lambda _: None)
        else:
            # The browser answers before it has the page.
            ready = {"expression": "!!document.querySelector('button')"}
            wait(lambda: reader._call("Runtime.evaluate", 5, **ready)["result"].get("value"), 20)
            reader._call("Runtime.evaluate", 5, expression=script)

    try:
        threading.Thread(target=read, args=("/book",), daemon=True).start()
        if sys.platform == "win32":
            wait(lambda: reader.window and reader.window.isVisible(), 20)
        else:
            wait(lambda: answers or reader.session, 40)
            if answers:
                pytest.skip(f"no installed browser can be used: {answers}")
        assert not answers
        click()
        wait(lambda: answers, 20)
        assert b"The book page" in answers.pop()
        threading.Thread(target=read, args=("/data",), daemon=True).start()
        wait(lambda: answers, 20)       # the check was passed already
        assert json.loads(answers.pop()) == {"a": 1}
    finally:
        reader.close()
    clearing = check_window.clear()
    wait(lambda: not clearing.is_alive(), 20)
    assert not check_window.folder.exists()
