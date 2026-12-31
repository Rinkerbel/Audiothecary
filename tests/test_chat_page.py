"""Tests for reading the answer of a chatbot from its page, with made-up pages on this computer."""

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from PySide6.QtCore import Signal
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QWindow
from PySide6.QtWidgets import QApplication

from converter.books import settings
from converter.online import ask_names, chat_page
from converter.online.chat_page import Watch, answer_in
from converter.window import chat_asker, check_window, driven, names_online, thinking
from converter.window.names_online import NamesOnline
from converter.window.widgets import OkCancel
from test_app import wait, window  # noqa: F401
from test_lookup import make_book

LIST = "Prologue\nChapter 1: The Lamp\nChapter 2: The Sea\nEpilogue"


def page(**given):
    return {"host": "a.org", "asked": True, "after": "", "field": True, "typed": False, "code": [], "pre": [], "copied": "", "asks": "", "busy": True, "rated": False} | given


def test_the_ways_to_find_an_answer():
    assert answer_in(page(code=["x = 1", LIST], pre=["Text\nCopy\n" + LIST])) == ("code", LIST)
    assert answer_in(page(pre=[LIST])) == ("pre", LIST)
    assert answer_in(page(copied=f"```\n{LIST}\n```", after="Prologue"))[0] == "copy"
    assert answer_in(page(copied=ask_names.for_browser("The Lamp", ""))) is None        # that is the question
    assert answer_in(page(after="Chapter 1: A\nChapter 2: B\nChapter 3: C\nSources")) == (
        "text", "Chapter 1: A\nChapter 2: B\nChapter 3: C")
    assert answer_in(page(after="Bot said\nNot found\nNo shop has it.\nSources")) == ("text", "Not found\nNo shop has it.")
    # The reason can stand below the block.
    assert answer_in(page(code=["Not found"], after="Not found\nNo shop has it.")) == ("text", "Not found\nNo shop has it.")
    assert answer_in(page(code=["Not found"])) == ("code", "Not found")
    assert answer_in(page(after="I cannot help with that.")) is None


def seen(watch, now, **given):
    return watch.see(json.dumps(page(**given)), now)


def test_waiting_until_an_answer_is_complete():
    watch = Watch(0)
    assert watch.see(None, 1) is None and seen(watch, 2, after="Searching") is None
    assert seen(watch, 3, code=["Prologue\nOne"]) is None and seen(watch, 5, code=[LIST]) is None
    assert seen(watch, 10, code=[LIST]) is None and seen(watch, 11, code=[LIST]) == ("code", LIST)
    watch = Watch(0)                                                # it is done as soon as nothing changes any more
    assert seen(watch, 3, code=[LIST], busy=False) is None and seen(watch, 4, code=[LIST], busy=False, after="x") is None
    assert seen(watch, 5, code=[LIST], busy=False, after="x") is None
    assert seen(watch, 6, code=[LIST], busy=False, after="x") == ("code", LIST)
    watch = Watch(0)                                                # the page asks what the user thinks of it
    assert seen(watch, 3, code=[LIST], busy=False, rated=True) is None
    assert seen(watch, 4, code=[LIST], busy=False, rated=True) == ("code", LIST)
    watch = Watch(0)                                                # one that takes its answer back
    seen(watch, 3, code=[LIST])
    assert seen(watch, 5, after="I cannot help") is None and seen(watch, 9, after="I cannot help") is None
    assert seen(watch, 13, after="I cannot help") == "copy"
    assert seen(watch, 14, after="I cannot help", copied="I cannot help") == ("other", "I cannot help")


def test_when_the_user_sees_the_page():
    watch = Watch(0)
    assert seen(watch, 2, after="Prove you are human") == "show" and seen(watch, 3, after="Prove you are human") is None
    watch = Watch(0)
    assert watch.see(None, 24) is None and watch.see(None, 25) == "show" and watch.see(None, 26) is None
    watch = Watch(0)
    for now in range(1, 60):                                        # it is still writing
        assert seen(watch, now, after="word " * now) is None
    watch = Watch(0, shown=True)
    assert [seen(watch, now, after="Odd") for now in (1, 12, 20, 22, 32, 50, 60)] == [
        None, "copy", None, "copy", "copy", ("lost", "Odd"), None]
    watch = Watch(0, shown=True)                                    # the user can take as long as it needs
    assert seen(watch, 90, after="confirm this prompt was made by a human") is None


def test_a_question_that_has_to_be_sent():
    watch = Watch(0, sends=False)
    assert seen(watch, 1, asked=False, typed=True) is None and seen(watch, 3, asked=False, typed=True) == "send"
    assert seen(watch, 9, asked=False, typed=True) is None
    assert seen(Watch(0), 9, asked=False, typed=True) is None
    watch = Watch(0)                                                # each question of the site is answered once
    assert seen(watch, 1, asks="terms") == "press" and seen(watch, 2, asks="terms") is None
    assert seen(watch, 3, asks="cookies") == "press"


def test_a_question_that_has_to_be_typed():
    watch = Watch(0, fills=True)
    assert seen(watch, 3, asked=False, field=False) is None and seen(watch, 4, asked=False) == "fill"
    assert seen(watch, 5, asked=False, typed=True) is None and seen(watch, 6, asked=False, typed=True) == "send"
    assert seen(watch, 8, asked=False) is None                      # only once


class View(QWindow):
    """Like that of Qt, which only looks at the folder when it begins to load."""
    loadingChanged = Signal(object)

    def setUrl(self, address):
        self.address = address

    def begin(self):
        self.folder = Path(os.environ["WEBVIEW2_USER_DATA_FOLDER"])
        (self.folder / "EBWebView").mkdir(parents=True)
        self.loadingChanged.emit(None)

    def runJavaScript(self, script, then):
        pass


def test_every_question_has_an_empty_folder(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(check_window, "folder", tmp_path)
    monkeypatch.setenv("WEBVIEW2_USER_DATA_FOLDER", str(tmp_path))
    asker, folders = chat_asker.ViewAsker(View), []
    for _ in range(2):
        asker.ask(ask_names.PLACES[0], "https://a.test/")
        asker.view.begin()
        folders.append(asker.view.folder)
        assert os.environ["WEBVIEW2_USER_DATA_FOLDER"] == str(tmp_path)         # for the other window
        asker.stop()
    assert folders[0] != folders[1] and all(one.parent == tmp_path for one in folders)
    wait(lambda: not any(tmp_path.iterdir()))
    asker.ask(ask_names.PLACES[0], "https://a.test/")
    asker.stop()                                                    # before it began to load
    assert os.environ["WEBVIEW2_USER_DATA_FOLDER"] == str(tmp_path)


def test_the_programs_of_browsers():
    assert driven.program_in(r'"C:\A b\chrome.exe" --x') == r"C:\A b\chrome.exe"
    assert driven.program_in(r"C:\A b\librewolf.exe -url") == r"C:\A b\librewolf.exe" and driven.program_in("") == ""
    assert driven._kind(r"C:\scoop\librewolf\librewolf.exe") is driven.Firefox
    assert driven._kind("/usr/bin/google-chrome-stable") is driven.Chromium and driven._kind(r"C:\iexplore.exe") is None


def test_firefox_comes_after_the_others(monkeypatch):
    monkeypatch.setattr(driven, "WINDOWS", True)
    monkeypatch.setattr(driven, "_on_windows", lambda: ["x/librewolf.exe", "x/msedge.exe", "x/other.exe"])
    assert [program for _, program in driven.installed()] == ["x/msedge.exe", "x/librewolf.exe"]


class Asker:
    """Stands in for the browser."""

    def __init__(self):
        self.told, self.busy, self.asked = self, False, []

    def connect(self, wanted):
        self.tell = wanted

    def ask(self, place, address, question=""):
        self.busy, self.question = True, question
        self.asked.append((place.name, address))

    def answer(self, what, value=""):
        self.busy = what in ("shown", "lost")
        self.tell(what, value)

    def show(self):
        self.answer("shown")

    def stop(self):
        self.busy = False

    close = stop


@pytest.fixture
def dialog(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "store", window.store)
    monkeypatch.setattr(names_online, "possible", lambda *_: True)
    asker = Asker()
    monkeypatch.setattr(names_online, "make_asker", lambda *_: asker)
    opened = []
    monkeypatch.setattr(names_online.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    dialog = NamesOnline(make_book(title="The Lamp"), [], window, chapters=[(at * 100, str(at + 1)) for at in range(4)])
    dialog.fake, dialog.opened = asker, opened
    yield dialog
    dialog.reject()


def test_the_window_reads_the_answer(dialog):
    assert dialog.browser.text() == "Ask" and "the terms of Lumo" in dialog.status.text()
    dialog.browser.click()
    assert dialog.fake.asked[0][0] == "Lumo" and not dialog.opened and dialog.browser.text() == "Stop"
    assert dialog.glowing.wanted and dialog.thinking.isVisibleTo(dialog) and "is searching" in dialog.thinking.text
    dialog._follow("show")
    assert not dialog.thinking.isVisibleTo(dialog) and not dialog.glowing.wanted
    assert "window of its own" in dialog.status.text()
    dialog.fake.answer("answer", LIST)
    assert dialog.chosen().names == LIST.split("\n") and dialog.chosen().site == "Lumo"
    assert dialog.browser.text() == "Ask" and dialog.box.button(OkCancel.Ok).isEnabled()
    assert f"Lumo found {len(dialog.chosen().names)} titles." in dialog.status.text() and dialog.thinking.found is True
    dialog.browser.click()
    assert dialog.thinking.found is None
    dialog.browser.click()
    assert not dialog.thinking.isVisibleTo(dialog)
    assert not dialog.fake.busy and "Stopped" in dialog.status.text()


@pytest.mark.parametrize("found", [True, False])
def test_what_moves_is_painted(dialog, found):
    """An error while painting does not stop a test, so the pictures have to be different."""
    def picture():
        return dialog.glowing.grab().toImage()
    before = picture()
    dialog.browser.click()
    dialog.glowing.strength.jump(1)
    moving = picture()
    dialog.fake.answer("answer" if found else "other", LIST if found else "I cannot help.")
    dialog.glowing.strength.jump(0)
    dialog.thinking.ended = dialog.glowing.flashed = time.monotonic() - 0.6
    ending = picture()
    dialog.thinking.ended = dialog.glowing.flashed = 0
    assert before != moving != ending != picture() != before


@pytest.mark.parametrize("dark", [False, True])
def test_all_that_flies_around_is_painted(dialog, dark):
    pictures = []
    for now in range(0, 60, 3):
        pictures.append(QImage(48, 48, QImage.Format_ARGB32))
        pictures[-1].fill(0)
        painter = QPainter(pictures[-1])
        thinking.draw(painter, now, dark)
        painter.end()
    assert all(one != other for one, other in zip(pictures, pictures[1:]))


def test_answers_without_a_list(dialog):
    dialog.browser.click()
    dialog.fake.answer("other", "I cannot **help** with that book.")
    assert dialog.lists[0].reason == "I cannot help with that book." and "no list" in dialog.status.text()
    assert "I cannot help" in dialog.origin.text() and not dialog.box.button(OkCancel.Ok).isEnabled()
    assert dialog.thinking.isVisibleTo(dialog) and dialog.thinking.found is False
    dialog.with_key.setChecked(True)
    assert not dialog.thinking.isVisibleTo(dialog)                  # it belongs to the other way
    dialog.in_browser.setChecked(True)
    assert dialog.thinking.found is False and dialog.thinking.isVisibleTo(dialog)
    dialog.browser.click()
    dialog.fake.answer("lost", "Something " * 100)
    assert len(dialog.lists) == 1 and len(dialog.lists[0].reason) <= ask_names.LONGEST_NAME + 1
    assert "Paste the answer" in dialog.status.text() and "Report this" in dialog.status.text()
    assert "The+Lamp" not in dialog.status.text()                   # which book it was is not in the report
    dialog.browser.click()
    dialog.fake.answer("answer", "Not found\nNo shop has it.")
    assert dialog.lists[0].reason == "No shop has it."


def test_without_a_browser_that_can_be_read(dialog):
    dialog.browser.click()
    dialog.fake.answer("failed", "no browser")
    assert dialog.opened[0].startswith("https://lumo") and not dialog.browser.isVisibleTo(dialog)
    assert dialog.paste.isVisibleTo(dialog)


def test_sites_that_can_block_somebody(dialog, monkeypatch):
    questions, clicked = [], [None, 1, 0]
    monkeypatch.setattr(names_online.MessageBox, "choose", lambda *said: (questions.append(said[2]), clicked.pop(0))[1])
    assert not dialog.risk.isVisibleTo(dialog)
    dialog.place.setCurrentText("ChatGPT")
    assert dialog.risk.isVisibleTo(dialog) and "does not allow apps" in dialog.risk_text.text()
    dialog.browser.click()
    assert "does not allow apps" in questions[0] and not dialog.fake.asked and not dialog.opened
    dialog.browser.click()
    assert dialog.opened[0].startswith("https://chatgpt") and not dialog.fake.asked and dialog.paste.isVisibleTo(dialog)
    dialog.browser.click()
    assert dialog.fake.asked[0][0] == "ChatGPT" and len(questions) == 3
    dialog.fake.answer("answer", LIST)
    dialog.browser.click()                                          # it is asked only once for each site
    assert len(questions) == 3 and len(dialog.fake.asked) == 2
    dialog.fake.answer("answer", LIST)
    assert dialog.risk.isVisibleTo(dialog)


def test_one_without_the_question_in_its_address(dialog, monkeypatch):
    monkeypatch.setattr(names_online.MessageBox, "choose", lambda *_: 0)
    dialog.place.setCurrentText("Gemini")
    dialog.browser.click()
    assert dialog.fake.asked == [("Gemini", "https://gemini.google.com/app")] and "The Lamp" in dialog.fake.question
    assert dialog.thinking.isVisibleTo(dialog)
    dialog.fake.answer("answer", LIST)
    dialog.by_hand.click()
    assert dialog.opened == ["https://gemini.google.com/app"] and "paste it there" in dialog.status.text()


def test_the_page_only_shows_if_a_site_wants_to_see_a_person(dialog, monkeypatch):
    monkeypatch.setattr(names_online.MessageBox, "choose", lambda *_: 0)
    dialog.title.setText("The Lamp " * 60)                          # too long for an address, so it is typed on the page
    for name in ("Google", "Brave"):
        dialog.place.setCurrentText(name)
        dialog.browser.click()
        assert dialog.fake.asked[-1][0] == name and "The Lamp" in dialog.fake.question
        assert dialog.thinking.isVisibleTo(dialog)
        dialog.fake.show()
        assert not dialog.thinking.isVisibleTo(dialog) and "asks for something" in dialog.status.text()
        dialog.fake.answer("answer", LIST)


# A site that asks about cookies and its terms first, and does nothing if the wrong button is pressed.
PAGE = """<title>Chat</title><div id=form><div id=field contenteditable=true></div><div contenteditable=true style="position:absolute;left:-9999px"></div><button disabled><img alt="Start generating" width=20 height=20></button></div><p id=question></p><div id=answer></div>
<div role=dialog id=one><p>We use cookies</p><button id=all>Alles accepteren</button><button id=no>Alles afwijzen</button></div>
<div role=dialog id=two><p>Read our Terms of Service first</p><button id=later>Later</button><button id=yes>I agree</button></div><script>
const asked = new URLSearchParams(location.search).get('q'), send = form.querySelector('button');
field.oninput = () => { send.disabled = false; };           // not if a program only changes the text
send.onclick = () => { question.textContent = field.innerText; form.remove(); go(); };
let pressed = '';
const go = () => { if (question.textContent && pressed.length === 5) setTimeout(() => {
  answer.innerHTML = '<p>Here</p><button aria-label="Copy">c</button>';
  answer.querySelector('button').onclick = () => navigator.clipboard.writeText(%s); }, 500); };
if (asked) { question.textContent = asked; form.remove(); }
for (const button of document.querySelectorAll('[role=dialog] button')) button.onclick = () => { pressed += button.id; button.parentElement.remove(); go(); };</script>"""


@pytest.mark.parametrize("typed", [False, True], ids=["address", "typed"])
@pytest.mark.parametrize("kind", [driven.Chromium, driven.Firefox], ids=["chromium", "firefox"])
def test_reading_a_page_without_a_window(kind, typed, tmp_path, monkeypatch):
    """In an installed browser, with the copy button of the page."""
    QApplication.instance() or QApplication([])
    browsers = [one for one in driven.installed() if one[0] is kind]
    if not browsers:
        pytest.skip("no such browser on this computer")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write((PAGE % json.dumps(f"```\n{LIST}\n```")).encode())

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(check_window, "folder", tmp_path / "profile")
    monkeypatch.setattr(chat_page, "STILL", 2)
    monkeypatch.setattr(chat_page, "PATIENCE", 90)      # a browser can start slowly while other tests run
    asker, told = chat_asker.BrowserAsker(browsers), []
    asker.told.connect(lambda *values: told.append(values))
    address = f"http://127.0.0.1:{server.server_port}/"
    place = ask_names.Place("Test", address, address + "?q=")
    try:
        asker.ask(place, address if typed else ask_names.browser_address(place, "The Lamp", "")[0],
                  ask_names.for_browser("The Lamp", "") if typed else "")
        wait(lambda: told, 100)
        if told[0][0] == "failed":
            pytest.skip("that browser cannot be used here")
        assert told == [("answer", f"```\n{LIST}\n```")]
    finally:
        thread = asker.thread
        asker.close()
        thread.join(20)
        server.shutdown()
    wait(lambda: not list((tmp_path / "profile").glob("*")))        # nothing stays for the next question
