"""Asking a model for chapter names. The services are a server on this computer, and all answers are made up."""

import json
import threading

import pytest
from PySide6.QtGui import QGuiApplication

from converter.audio import speech
from converter.books import settings
from converter.online import ask_names
from converter.online.lookup import LookupFailed
from converter.window import names_online
from converter.window.names_online import NamesOnline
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
    monkeypatch.setattr(ask_names, "ANTHROPIC", speech.replace(ask_names.ANTHROPIC, base=site.service.base))
    return site


def ask(which, title="The Lamp, Vol. 2"):
    searcher = next(one for one in ask_names.SEARCHERS if one.key == which)
    return ask_names.ask(searcher, "made-up", "", ask_names.Wanted(title, "Mara Ellison"), threading.Event())


@pytest.mark.parametrize("which, content, path, sources", [
    ("gemini", GEMINI, "/v1/models/gemini-3.8-flash:generateContent", [("x.test", PAGE)]),
    ("openai", OPENAI, "/v1/responses", [("The book", PAGE), ("y.test", "https://y.test/")]),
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


@pytest.mark.parametrize("code, content, text", [
    (200, {"candidates": [{"content": {"parts": [{"text": "I am sorry, there is no such list."}]}}]}, "did not find"),
    (200, {"candidates": [{"content": {"parts": [{"text": '{"chapters": []}'}]}}]}, "did not find"),
    (200, {"candidates": "odd"}, "did not find"), (200, [1], "did not find"),
    (429, {}, "free account cannot search"), (503, {}, "has a problem"), (401, {}, "did not accept your key")])
def test_no_answer(services, code, content, text):
    """It is asked only once, because every time can cost money."""
    services.answers = [(code, {}, content)]
    with pytest.raises(LookupFailed, match=text) as problem:
        ask("gemini")
    assert "heard" not in str(problem.value) and len(services.asked) == 1


@pytest.mark.parametrize("text, names", [
    ("Prologue\n\n Chapter  1 \nEpilogue\n", ["Prologue", "Chapter 1", "Epilogue"]),
    ("Here is the list:\n1. **Prologue**\n2. The Lamp\n3) Epilogue\nIs there more?", ["Prologue", "The Lamp", "Epilogue"]),
    ("The chapters:\n* Prologue\n- The Lamp", ["Prologue", "The Lamp"]),
    ("Sure:\n```text\nPrologue\nThe Lamp\n```\nDo you want the appendix?", ["Prologue", "The Lamp"]), ("Not found.", []),
    ("1984. A year\nAnother", ["1984. A year", "Another"]), ("  \n", [])])
def test_a_copied_list(text, names):
    assert ask_names.names_in_text(text) == names


def test_the_question():
    """Tags can be the wrong way round, so a model must not stop at the people."""
    asked = ask_names.for_browser(ask_names.Wanted("The Lamp", "Tom Reader", "Mara Ellison", "Lights", "2"))
    assert "Tom Reader as the author and Mara Ellison as the narrator" in asked and "wrong way round" in asked
    assert "part 2 of the series “Lights”" in asked and "appendix" in asked and "nothing but the list" in asked
    alone = ask_names.question(ask_names.Wanted("The Lamp"))
    assert "audiobook names" not in alone and "series" not in alone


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
    dialog.see_models.click()
    assert opened == [dialog.searcher.page] and "gemini-4-hydrogen" in dialog.searcher.models
    assert not dialog.ask.isEnabled() and dialog.get_key.isVisibleTo(dialog)
    dialog.reject()


def test_in_the_browser(window, monkeypatch):  # noqa: F811
    opened = []
    monkeypatch.setattr(names_online.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    dialog = NamesOnline(make_book(title="The Lamp & the Sea", author="Mara Ellison"), [], window)
    dialog.browser.click()
    assert opened[0].startswith("https://www.google.com/search?udm=50&q=") and "%26" in opened[0]
    dialog.place.setCurrentText("ChatGPT")
    dialog.browser.click()
    assert opened[1] == "https://chatgpt.com/" and "paste it there" in dialog.status.text()
    dialog.paste.click()
    assert not dialog.lists and "no list" in dialog.status.text()   # that is still the question
    QGuiApplication.clipboard().setText("1. Prologue\n2. The Lamp")
    dialog.paste.click()
    assert dialog.chosen().names == ["Prologue", "The Lamp"] and not dialog.origin.isVisibleTo(dialog)
    dialog.reject()
