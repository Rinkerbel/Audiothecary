"""Asks a model that searches the web for the chapter names of a book, or prepares that question for the browser.

A model can make names up. So every answer comes with the pages that it was made from, as the service itself gives them
and not as the model writes them, and nothing is used before the user has seen it.
"""

import html
import json
import re
import urllib.parse
from dataclasses import dataclass, field, replace

from converter.audio.engine import Cancelled
from converter.audio.speech import SERVICES, Cloud, Service, SpeechFailed
from converter.online.lookup import MOST_CHAPTERS, LookupFailed, NameList

LONGEST_NAME = 300


@dataclass(frozen=True)
class Searcher:
    """A service whose models can search the web. If it can listen too, the key is the same."""
    key: str                # of the Service
    models: tuple           # the usual one first
    cost: str


# From the documentation of December 2026. Models that cannot search are not here.
SEARCHERS = [
    Searcher("gemini", ("gemini-3.8-flash", "gemini-3.5-flash-lite"),
             "Google only lets accounts with billing search with these models. 5,000 searches a month are free, and "
             "1,000 more cost $14. The text usually costs about a cent."),
    Searcher("openai", ("gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol"),
             "Every search costs a cent, and the text a little. One question can need several searches."),
    Searcher("anthropic", ("claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6"),
             "Every search costs a cent, at most 5 for a question, and the text comes on top."),
    Searcher("groq", ("openai/gpt-oss-120b", "openai/gpt-oss-20b"),
             "A search costs about half a cent. Groq may not say which pages were used, so check these names well."),
    Searcher("openrouter", ("google/gemini-3.8-flash", "google/gemini-3.5-flash-lite"),
             "It has the models of nearly every company, and you can type the name of any of them. A search costs a little "
             "less than a cent, and the text depends on the model.")]
ANTHROPIC = Service("anthropic", "Claude", "https://api.anthropic.com/v1", "", {}, "https://platform.claude.com/settings/keys")

# Pages where the user can ask it without a key. Only the first one gets the question with the address.
PLACES = {"Google": "https://www.google.com/search?udm=50", "ChatGPT": "https://chatgpt.com/",
          "Gemini": "https://gemini.google.com/app", "Claude": "https://claude.ai/new",
          "Perplexity": "https://www.perplexity.ai/"}


@dataclass
class Answer(NameList):
    """The names that a model gave."""
    sources: list = field(default_factory=list)     # (title, address) of the pages that it used
    searches: list = field(default_factory=list)    # (text, address) at Google, which wants them to be shown


def service_of(searcher):
    return next(service for service in (*SERVICES, ANTHROPIC) if service.key == searcher.key)


def question(title, author):
    """What both a model and the search in the browser are asked."""
    return (f"Find the table of contents of the book “{title}”{f' by {author}' if author else ''} on the web. List the names "
            "of all chapters in the right order, exactly as they are printed, with a prologue, interludes, an epilogue and an "
            "afterword if the book has them. If you cannot find the list for exactly this book and volume, say so. "
            "Never make a name up.")


def for_browser(title, author):
    return question(title, author) + " Write one name on each line."


def browser_address(place, title, author):
    """The page to open. The one of Google is its search with AI, which works without an account."""
    asked = "&" + urllib.parse.urlencode({"q": for_browser(title, author)}) if place == "Google" else ""
    return PLACES[place] + asked


class _Asked(Cloud):
    """A service that is asked once. Trying again could cost again, so that is up to the user."""
    TRIES = 1

    def __init__(self, searcher, key, model):
        super().__init__(replace(service_of(searcher), patience=180), key, model=model or searcher.models[0])

    def _signed(self):
        if self.service.key == "anthropic":
            return {"x-api-key": self.key, "anthropic-version": "2026-10-21"}
        return super()._signed()

    def send(self, text, tools):
        kind = self.service.key
        if kind == "gemini":
            name = urllib.parse.quote(self.model.removeprefix("models/"))
            address = f"{self.base}/models/{name}:generateContent"
            body = {"contents": [{"role": "user", "parts": [{"text": text}]}], "tools": [{"google_search": {}}]}
        elif kind == "openai":
            address = f"{self.base}/responses"
            body = {"model": self.model, "input": text, "tools": [{"type": "web_search"}], "store": False,
                    "include": ["web_search_call.action.sources"]}
        elif kind == "anthropic":
            address = f"{self.base}/messages"
            body = {"model": self.model, "max_tokens": 16000, "messages": [{"role": "user", "content": text}],
                    "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 5}]}
        else:
            address = f"{self.base}/chat/completions"
            body = {"model": self.model, "messages": [{"role": "user", "content": text}]}
            body |= ({"tools": [{"type": "browser_search"}], "tool_choice": "required"} if kind == "groq" else
                     {"plugins": [{"id": "web", "engine": "exa"}]})
        return self._send(address, json.dumps(body).encode(), "application/json", tools)


class _Until:
    """What Cloud needs to know when to stop."""

    def __init__(self, stopped):
        self.stopped = stopped

    def go_on(self):
        if self.stopped.is_set():
            raise Cancelled()


def ask(searcher, key, model, title, author, stopped):
    """An Answer. Raises LookupFailed with a text for the user."""
    text = question(title, author) + (
        " Always search the web first, and only use what you find there. Answer with nothing but JSON like this: "
        '{"edition": "publisher and year", "chapters": ["first name", "second name"]}. '
        "If you did not find the list, chapters is empty.")
    asked = _Asked(searcher, key, model)
    try:
        found = asked.send(text, _Until(stopped))
    except SpeechFailed as error:
        said = str(error).partition(": what was heard")[0]
        if searcher.key == "gemini" and "limit" in said:
            said = said.removesuffix(".") + ". A free account cannot search with the newer models."
        raise LookupFailed(said) from None
    said, sources, searches = _read(searcher.key, found)
    edition, names = _names_in(said)
    if not names:
        raise LookupFailed(f"{asked.model} did not find the chapters of this book.")
    return Answer(", ".join(filter(None, [asked.model, edition])), names, sources=sources, searches=searches)


# ---------------------------------------------------------------- reading an answer

def _dicts(value):
    return [one for one in value if isinstance(one, dict)] if isinstance(value, list) else []


def _dict(value):
    return value if isinstance(value, dict) else {}


def _read(kind, found):
    """(text, sources, searches) of what a service sent."""
    found, text, pages, searches = _dict(found), "", [], []
    if kind == "gemini":
        first = next(iter(_dicts(found.get("candidates"))), {})
        text = "".join(str(part.get("text") or "") for part in _dicts(_dict(first.get("content")).get("parts"))
                       if not part.get("thought"))
        about = _dict(first.get("groundingMetadata"))
        pages = [_dict(chunk.get("web")) for chunk in _dicts(about.get("groundingChunks"))]
        shown = str(_dict(about.get("searchEntryPoint")).get("renderedContent") or "")
        searches = [(html.unescape(re.sub(r"<[^>]+>", "", words)).strip(), html.unescape(address)) for address, words in
                    re.findall(r'(?s)<a\b[^>]*href="(https://[^"]+)"[^>]*>(.*?)</a>', shown)]
        searches = [(words, address) for words, address in searches if words]
    elif kind == "openai":
        more = []
        for part in _dicts(found.get("output")):
            more += _dicts(_dict(part.get("action")).get("sources"))
            for piece in _dicts(part.get("content")):
                text += str(piece.get("text") or "")
                pages += _dicts(piece.get("annotations"))
        pages += more           # the ones that it names itself come first
    elif kind == "anthropic":
        more = []
        for part in _dicts(found.get("content")):
            if part.get("type") == "text":
                text += str(part.get("text") or "")
                pages += _dicts(part.get("citations"))
            elif part.get("type") == "web_search_tool_result":
                more += _dicts(part.get("content"))
        pages += more
    else:
        message = _dict(next(iter(_dicts(found.get("choices"))), {}).get("message"))
        text = str(message.get("content") or "")
        pages = [_dict(note.get("url_citation")) for note in _dicts(message.get("annotations"))]
        for tool in _dicts(message.get("executed_tools")):          # of Groq
            pages += _dicts(_dict(tool.get("search_results")).get("results"))
    sources = {}
    for page in pages:
        address = str(page.get("uri") or page.get("url") or "")
        if address.startswith("https://") or address.startswith("http://"):
            title = " ".join(str(page.get("title") or "").split())[:100]
            sources[address] = sources.get(address) or title or urllib.parse.urlsplit(address).netloc
    return text, [(title, address) for address, title in sources.items()][:12], searches[:5]


def _clean(names):
    names = [" ".join(name.split())[:LONGEST_NAME] for name in names if isinstance(name, str)]
    return [name for name in names if name][:MOST_CHAPTERS]


def _names_in(text):
    """(edition, names) of the JSON in an answer. Nothing if there is none, because other text can be an excuse."""
    start, end = text.find("{"), text.rfind("}")
    try:
        found = _dict(json.loads(text[start:end + 1]))
    except ValueError:
        return "", []
    chapters = found.get("chapters")
    edition = " ".join(str(found.get("edition") or "").split())[:200]
    return edition, _clean(chapters) if isinstance(chapters, list) else []


def names_in_text(text):
    """The names in something that was copied from a page: one on every line, or those of a list if there is one."""
    lines = [" ".join(re.sub(r"\*\*|__|`", "", line).split()) for line in text.splitlines()]
    numbered = [re.fullmatch(r"(\d+)[.)] (.+)", line) for line in lines]
    bullets = [re.fullmatch(r"[-*•–] ?(.+)", line) for line in lines]
    numbers = [int(match[1]) for match in numbered if match]
    if len(numbers) > 1 and numbers == list(range(numbers[0], numbers[0] + len(numbers))):
        return _clean([match[2] for match in numbered if match])
    if sum(map(bool, bullets)) > 1:
        return _clean([match[1] for match in bullets if match])
    return _clean(lines)
