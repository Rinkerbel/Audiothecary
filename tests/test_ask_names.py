"""Asking a model for chapter names. The services are a server on this computer, and all answers are made up."""

import json
import threading
import urllib.parse

import pytest
from PySide6.QtGui import QGuiApplication

from converter.audio import speech
from converter.books import settings
from converter.online import ask_names
from converter.online.lookup import LookupFailed
from converter.window import names_online
from converter.window.names_lists import PARTS
from converter.window.names_online import NamesOnline
from converter.window.widgets import OkCancel
from test_app import wait, window  # noqa: F401
from test_listening import site  # noqa: F401
from test_lookup import make_book

LIST = json.dumps({"edition": "Harbour Press, 2024", "chapters": ["Prologue", " Chapter 1:  The Lamp ", "", 3, "Epilogue"]})
NAMES = ["Prologue", "Chapter 1: The Lamp", "Epilogue"]
PAGE = "https://x.test/book"
GEMINI = {"candidates": [{"content": {"parts": [{"text": "Hm {", "thought": True}, {"text": f"```json\n{LIST}\n```"}]},
                          "groundingMetadata": {
                              "groundingChunks": [{"web": {"uri": PAGE, "title": "x.test"}}, {"web": {"uri": "javascript:x"}}],
                              "searchEntryPoint": {"renderedContent": '<style>a{}</style><a class="chip" '
                                                   'href="https://www.google.com/search?q=a&amp;b=1">the lamp</a>'}}}]}
OPENAI = {"output": [{"type": "web_search_call", "action": {"type": "search", "sources": [{"url": "https://y.test/"}]}},
                     {"type": "message", "content": [{"type": "output_text", "text": LIST, "annotations": [
                         {"type": "url_citation", "url": PAGE, "title": "The  book"}]}]}]}
ROUTER = {"choices": [{"message": {"content": LIST, "annotations": [
    {"type": "url_citation", "url_citation": {"url": PAGE, "title": "The book"}}]}}]}

CLAUDE = {"content": [{"type": "text", "text": "I will search. "}, {"type": "server_tool_use", "input": {"query": "x"}},
                      {"type": "web_search_tool_result", "content": [{"url": "https://y.test/", "title": "Other"}]},
                      {"type": "web_search_tool_result", "content": {"error_code": "max_uses_exceeded"}},
                      {"type": "text", "text": LIST[:30]},
                      {"type": "text", "text": LIST[30:], "citations": [{"url": PAGE, "title": "The book"}]}]}
GROQ = {"choices": [{"message": {"content": LIST, "executed_tools": [
    {"search_results": {"results": [{"title": "The book", "url": PAGE}]}}, {"search_results": None}]}}]}


@pytest.fixture
def services(site, monkeypatch):  # noqa: F811
    """All of them are the server on this computer."""
    monkeypatch.setattr(ask_names, "SERVICES", [speech.replace(one, base=site.service.base) for one in speech.SERVICES])
    for name in ("ANTHROPIC", "GROK"):
        monkeypatch.setattr(ask_names, name, speech.replace(getattr(ask_names, name), base=site.service.base))
    return site


def ask(which, title="The Lamp, Vol. 2"):
    searcher = next(one for one in ask_names.SEARCHERS if one.key == which)
    return ask_names.ask(searcher, "made-up", "", title, "Mara Ellison", threading.Event())


@pytest.mark.parametrize("which, content, path, sources", [
    ("gemini", GEMINI, "/v1/models/gemini-3.8-flash:generateContent", [("x.test", PAGE)]),
    ("openai", OPENAI, "/v1/responses", [("The book", PAGE), ("y.test", "https://y.test/")]),
    ("grok", {"output": [*OPENAI["output"][:1], {"content": [{"text": LIST, "annotations": [{"url": PAGE, "title": "1"}]}]}]},
     "/v1/responses", [("x.test", PAGE), ("y.test", "https://y.test/")]),
    ("deepseek", OPENAI, "/v1/responses", [("The book", PAGE), ("y.test", "https://y.test/")]),
    ("anthropic", CLAUDE, "/v1/messages", [("The book", PAGE), ("Other", "https://y.test/")]),
    ("groq", GROQ, "/v1/chat/completions", [("The book", PAGE)]),
    ("openrouter", ROUTER, "/v1/chat/completions", [("The book", PAGE)])])
def test_every_service(services, which, content, path, sources):
    services.answers = [(200, {}, content)]
    answer = ask(which)
    assert answer.names == NAMES and "Harbour Press, 2024" in answer.about and answer.sources == sources
    assert services.paths == [path] and len(services.asked) == 1
    headers, body = services.asked[0]
    assert "made-up" in (headers["x-goog-api-key"] or headers["x-api-key"] or headers["Authorization"]) and b"made-up" not in body
    asked = json.loads(body)
    assert "The Lamp, Vol. 2" in str(asked) and "Mara Ellison" in str(asked)
    assert "search" in str(asked.get("tools")) or asked["plugins"][0]["id"] == "web"
    assert answer.searches == ([("the lamp", "https://www.google.com/search?q=a&b=1")] if which == "gemini" else [])


@pytest.mark.parametrize("content, text", [
    ({"candidates": [{"content": {"parts": [{"text": "I am sorry, there is no such list."}]}}]}, "did not find"),
    ({"candidates": [{"content": {"parts": [{"text": '{"chapters": [], "why": "No  shop\\nlists them."}'}]}}]}, "No shop lists them."),
    ({"candidates": "odd"}, "did not find"), ([1], "did not find")])
def test_nothing_was_found(services, content, text):
    services.answers = [(200, {}, content)]
    answer = ask("gemini")
    assert not answer.names and text in answer.reason and answer.site == "Google Gemini"


@pytest.mark.parametrize("code, content, text", [
    (429, {}, "free account cannot search"), (503, {}, "has a problem"), (401, {}, "did not accept your key")])
def test_it_does_not_work(services, code, content, text):
    """It is asked only once, because every time can cost money."""
    services.answers = [(code, {}, content)]
    with pytest.raises(LookupFailed, match=text) as problem:
        ask("gemini")
    assert "heard" not in str(problem.value) and len(services.asked) == 1


@pytest.mark.parametrize("text, names", [
    ("Prologue\n\n Chapter  1 \nEpilogue\n", ["Prologue", "Chapter 1", "Epilogue"]),
    ("Here is the list:\n1. **Prologue**\n2. The Lamp\n3) Epilogue\nIs there more?", ["Prologue", "The Lamp", "Epilogue"]),
    ("The chapters:\n* Prologue\n- The Lamp", ["Prologue", "The Lamp"]),
    ("Sure:\n```text\nPrologue\nThe Lamp\n```\nDo you want the appendix?", ["Prologue", "The Lamp"]),
    ("Not found.", []), ("“Not found”", []), ("```\nNot found\n```", []),
    ("**Not found**\n\nThe shops only show the first page.\nThe best page is https://x.test/", []),
    ("Not found. The preview has no contents.", []), ("Not found because no shop lists them.", []),
    ("```\nNot found\n```\nNo shop lists them.", []), ("```\nNot found\nNo shop lists them.\n```", []),
    ("Not Found in Any Book\nThe Lamp", ["Not Found in Any Book", "The Lamp"]),
    ("Prologue\nThe Lamp\n``` [^1^] [^2^]\n", ["Prologue", "The Lamp"]),
    ("Prologue\n1. The Lamp\n2. The Sea\nEpilogue", ["Prologue", "1. The Lamp", "2. The Sea", "Epilogue"]),
    ("Chapter 1: The Lamp\n...\nChapter 9: The Sea", ["Chapter 1: The Lamp", "Chapter 9: The Sea"]),
    ("1984. A year\nAnother", ["1984. A year", "Another"]), ("  \n", [])])
def test_a_copied_list(text, names):
    assert ask_names.names_in_text(text) == names


@pytest.mark.parametrize("text, reason", [
    ("Not found", ""), ("**Not found**\n\nThe shops only\nshow a page.[^1^]", "The shops only show a page."),
    ("```\nNot found\n```\nNo shop lists them.", "No shop lists them."), ("Not found. No contents.", "No contents.")])
def test_why_nothing_was_found(text, reason):
    answer = ask_names.from_browser(ask_names.PLACES[0], text)
    assert not answer.names and answer.reason == reason


def test_the_question():
    asked = ask_names.for_browser("The Lamp", "Mara Ellison")
    assert 'book "The Lamp" by Mara Ellison.\n' in asked and "narrator" not in asked
    assert "only have numbers" in asked and "Chapter 3: The Storm" in asked and "afterword" in asked and "only the list" in asked and "is enough" in asked
    assert asked.count(ask_names.NOTHING) == 1 and "sentences why" in asked and "why" not in ask_names.question("The Lamp", "")
    assert ask_names.NOTHING not in ask_names.question("The Lamp", "")
    assert 'book "The Lamp".\n' in ask_names.question("The Lamp", "")


def test_the_window(window, services, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "store", window.store)
    window.store.setValue("Speech/openai_key", "made-up-too")       # the one for listening
    services.answers = [(200, {}, OPENAI)]
    dialog = NamesOnline(make_book(title="The Lamp", author="Mara Ellison"), [], window)
    assert dialog.searcher.key == "openai" and dialog.key.text() == "made-up-too" and not services.asked
    dialog.ask.click()
    wait(lambda: dialog.lists)
    assert dialog.chosen().names == NAMES and PAGE in dialog.origin.text() and "Compare" in dialog.status.text()
    assert window.store.value("Speech/names_with") == "openai" and "made-up-too" not in window.log.toPlainText()
    services.answers = [(200, {}, {"output": [{"content": [{"text": LIST}]}]})]
    dialog.ask.click()
    wait(lambda: len(dialog.lists) == 2)
    assert "made up" in dialog.origin.text()                        # no source
    services.answers = [(500, {}, {})]
    dialog.ask.click()
    wait(lambda: "has a problem" in dialog.status.text())
    assert len(dialog.lists) == 2 and dialog.ask.isEnabled()
    opened = []
    monkeypatch.setattr(names_online.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    dialog.where.setCurrentIndex(0)
    assert dialog.searcher.page in dialog.status.text() and "gemini-4-hydrogen" in dialog.searcher.models
    dialog.in_browser.setChecked(True)
    assert not dialog.key.isVisibleTo(dialog) and dialog.paste.isVisibleTo(dialog)
    dialog.with_key.setChecked(True)
    assert not dialog.ask.isEnabled() and dialog.get_key.isVisibleTo(dialog)
    dialog.reject()


@pytest.mark.parametrize("place", ask_names.PLACES, ids=lambda place: place.name)
def test_the_question_in_an_address(place):
    address, asked = ask_names.browser_address(place, "The Lamp & the Sea", "Mara Ellison")
    assert asked == bool(place.asked)
    if asked:
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(address).query)
        assert query["q"] == [ask_names.for_browser("The Lamp & the Sea", "Mara Ellison")]
    assert ask_names.browser_address(place, "The Lamp " * 60, "") == (place.page, False)     # too long to open


def test_the_list_of_chatbots(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "store", window.store)
    window.store.setValue("Speech/names_place", "Gone")
    dialog = NamesOnline(make_book(title="The Lamp"), [], window)
    choices = dialog.place
    assert choices.currentData() == ask_names.PLACES[0] and ask_names.PLACES[0].sends
    assert "opens Lumo in your browser" in dialog.status.text() and not dialog.browser.isVisibleTo(dialog)
    assert not dialog.risk.isVisibleTo(dialog)                      # nobody blocks somebody who asks by hand
    dialog.title.setText("")
    assert not dialog.by_hand.isEnabled()
    dialog.reject()


def test_in_the_browser(window, monkeypatch):  # noqa: F811
    opened = []
    monkeypatch.setattr(names_online.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    dialog = NamesOnline(make_book(title="The Lamp & the Sea", author="Mara Ellison"), [], window, chapters=[(0, "1"), (500, "2")])
    dialog.by_hand.click()
    assert opened[0].startswith("https://lumo.proton.me/guest?q=") and "%26" in opened[0]
    dialog.place.setCurrentText("Gemini")
    dialog.by_hand.click()
    assert opened[1] == "https://gemini.google.com/app" and "paste it there" in dialog.status.text()
    dialog.paste.click()
    assert not dialog.lists and "no list" in dialog.status.text()   # that is still the question
    QGuiApplication.clipboard().setText(QGuiApplication.clipboard().text().replace("\n\n", "\n"))
    dialog.paste.click()
    assert not dialog.lists                                         # also when it was copied from a page
    QGuiApplication.clipboard().setText("Not found\nNo shop lists the chapters.")
    dialog.paste.click()
    assert dialog.lists[0].site == "Gemini" and "did not find" in dialog.status.text()
    assert dialog.editions.item(0).data(PARTS) == ("Gemini", "No shop lists the chapters.", "Not found", "")
    assert "No shop" in dialog.origin.text() and not dialog.box.button(OkCancel.Ok).isEnabled()
    QGuiApplication.clipboard().setText("1. Prologue\n2. The Lamp")
    dialog.paste.click()
    assert dialog.chosen().names == ["Prologue", "The Lamp"] and "made up" not in dialog.origin.text()
    assert [one.site for one in dialog.lists] == ["Gemini"]         # it has an answer now
    dialog.place.setCurrentText("Bing")
    dialog.by_hand.click()
    dialog.place.setCurrentText("Brave")
    QGuiApplication.clipboard().setText("Not found")
    dialog.paste.click()
    assert [one.site for one in dialog.lists] == ["Bing", "Gemini"]     # the one that was opened
    assert dialog.chosen().names and dialog.box.button(OkCancel.Ok).isEnabled()
    dialog.reject()
