"""Asks a model that searches the web for the chapter names of a book, or prepares that question for the browser.

A model can make names up. So every answer comes with the pages that it was made from, as the service itself gives them
and not as the model writes them, and nothing is used before the user has seen it.
"""

import html
import json
import re
import urllib.parse
from dataclasses import dataclass, field, replace

from converter.audio.chapter_names import same_numbers
from converter.audio.engine import Cancelled
from converter.audio.speech import SERVICES, Cloud, Service, SpeechFailed
from converter.online.lookup import MOST_CHAPTERS, LookupFailed, NameList

LONGEST_NAME = 300
NOTHING = "Not found"      # what a chatbot is told to say if there is no list
NO_LIST = "No list"
QUESTION_END = "if there is one."      # an answer on a page is behind this
BLOCK = r"(?ms)^\s*```[^\n`]*\n(.*?)^\s*```"


@dataclass(frozen=True)
class Searcher:
    """A service whose models can search the web. If it can listen too, the key is the same."""
    key: str                # of the Service
    models: tuple           # the usual one first
    page: str               # where the service lists its models
    about: str              # which of them can search


# From the documentation of December 2026. Models that cannot search are not here.
SEARCHERS = [
    Searcher("gemini", ("gemini-3.8-flash", "gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon", "gemini-3.5-flash-lite"),
             "https://aistudio.google.com/docs/models",
             "All models in the list can search, but Google only allows it for accounts with billing."),
    Searcher("openai", ("gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.3-astra"),
             "https://developers.openai.com/api/docs/models", "All models in the list can search."),
    Searcher("anthropic", ("claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6", "claude-fable-5-2"),
             "https://platform.claude.com/docs/en/models/overview", "All models of Claude can search."),
    Searcher("grok", ("grok-4.7", "grok-4.3"),
             "https://docs.x.ai/developers/models", "All models in the list can search."),
    Searcher("deepseek", ("deepseek-flash",),
             "https://api-docs.deepseek.com/quick_start/pricing/", "Only the model in the list can search."),
    Searcher("groq", ("openai/gpt-oss-120b", "openai/gpt-oss-20b"),
             "https://console.groq.com/docs/browser-search", "Only the models in the list can search."),
    Searcher("openrouter", ("google/gemini-3.8-flash", "google/gemini-3.5-flash-lite"),
             "https://openrouter.ai/models", "Every model there can search, so you can type the name of any of them.")]
ANTHROPIC = Service("anthropic", "Claude", "https://api.anthropic.com/v1", "", {}, "https://platform.claude.com/settings/keys")
# Its maker stands there too, because there is also a service called Groq.
GROK = Service("grok", "Grok (xAI)", "https://api.grok.com/v1", "", {}, "https://console.x.ai/team/default/api-keys")


@dataclass(frozen=True)
class Place:
    """A chatbot that somebody can ask in the browser, without a key."""
    name: str
    page: str
    asked: str = ""         # the address that the question goes behind. Without it, the user has to paste the question
    sends: bool = True      # whether it starts on a question from the address by itself
    terms: str = ""         # the page with its terms
    allows: str = ""        # what the user has to know about that, if those terms are against it


# All of these search the web, and answer without an account. Tried in December 2026 with the whole
# question. The ones that copied the titles best come first, and the first one starts by itself. The terms of some are against
# reading the answer automatically, so the window says that before somebody asks. Those of Microsoft are about Copilot, and do
# not say whether that includes the one of Bing.
PLACES = [
    Place("Lumo", "https://lumo.proton.me/guest", "https://lumo.proton.me/guest?q=", terms="https://proton.me/lumo/terms"),
    Place("Duck.ai", "https://duck.ai/chat", "https://duck.ai/chat?q=", sends=False,
          terms="https://duckduckgo.com/duckai/privacy-terms", allows="do not"),
    Place("Bing", "https://www.bing.com/copilotsearch", "https://www.bing.com/copilotsearch?q=",
          terms="https://www.microsoft.com/microsoft-copilot/for-individuals/termsofuse", allows="may not"),
    Place("ChatGPT", "https://chatgpt.com/", "https://chatgpt.com/?q=",
          terms="https://openai.com/policies/terms-of-use/", allows="do not"),
    # Brave often checks that a person is there, and then the user gets to see its page.
    Place("Brave", "https://search.brave.com/ask", "https://search.brave.com/ask?q=",
          terms="https://brave.com/terms-of-use/"),
    Place("Google", "https://www.google.com/search?udm=50", "https://www.google.com/search?udm=50&q=",
          terms="https://policies.google.com/terms", allows="may not"),
    # It answers without an account, but sometimes refuses to give a list.
    Place("Gemini", "https://gemini.google.com/app", terms="https://policies.google.com/terms", allows="may not")]
LONGEST_ADDRESS = 2000      # Windows does not open one of more than about 2080 characters


@dataclass
class Answer(NameList):
    """The names that a model gave, or no names and why there are none."""
    sources: list = field(default_factory=list)     # (title, address) of the pages that it used
    searches: list = field(default_factory=list)    # (text, address) at Google, which wants them to be shown
    unknown: bool = False   # whether nobody knows the sources
    reason: str = ""


def service_of(searcher):
    return next(service for service in (*SERVICES, ANTHROPIC, GROK) if service.key == searcher.key)


def question(title, author):
    """What both a model and the search in the browser are asked. Without a word about numbers, some models refuse if a
    book has no other names. Without a word about what is good enough, some find the list but say that they did not,
    because they cannot prove that it is complete. The number of a chapter helps to find the chapter of the book that it belongs
    to. The quotes are straight, because others take three times as much room in an address."""
    return (f'Search the web for the table of contents of the book "{title}"{f" by {author}" if author else ""}.\n\n'
            "Where to look: book previews, online stores, the publisher, library catalogues, fan wikis, reviews and "
            'audiobook pages. If one search gives nothing, try others, such as the title with "table of contents" or '
            '"chapter list". Any edition of this book in the same language is fine: paper, e-book or audiobook. It does '
            "have to be this volume, not another one or the whole series.\n\n"
            "What to list: all chapters in the right order, and every other part with a name of its own, such as a "
            "prologue, interludes, side stories, an epilogue or an afterword, but not the title page, imprint or colophon. "
            "Copy the names as the source gives them. You "
            "may combine sources. If the book numbers its chapters, start those names with the number, such as "
            '"Chapter 3: The Storm". If they only have numbers, list "Chapter 1", "Chapter 2" and so on, up to the last '
            "one.\n\n"
            "When it is good enough: one source that lists the chapters of this volume is enough. You do not have to see "
            "the printed book or prove that the list is complete. If you are not sure whether a small part is missing, give "
            "the list anyway and do not mention it. Only use names and numbers that you found in a source, never ones you "
            "made up.\n\n")


def for_browser(title, author):
    """The question for a chatbot. Somebody reads its answer, so it may say why there is no list."""
    return question(title, author) + (
        "How to answer: only the list, in one code block, with one name on each line. No introduction, numbering of your "
        "own, remarks, sources or questions.\n\n"
        "Only if you have tried several different searches and no source lists the chapters of this volume, answer "
        f'"{NOTHING}" on the first line instead of a list. Below it, say in one or two sentences why, and name the best '
        f"source you did find, {QUESTION_END}")


def browser_address(place, title, author):
    """The page to open, and whether the question is in its address."""
    address = place.asked and place.asked + urllib.parse.quote_plus(for_browser(title, author))
    fits = 0 < len(address) <= LONGEST_ADDRESS
    return (address if fits else place.page), fits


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
        elif kind in ("openai", "grok", "deepseek"):
            address = f"{self.base}/responses"
            body = {"model": self.model, "input": text,
                    "tools": [{"type": "deepseek_web_search" if kind == "deepseek" else "web_search"}]}
            if kind != "deepseek":
                body["store"] = False
            if kind == "openai":
                body["include"] = ["web_search_call.action.sources"]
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
    """An Answer, without names if it found none. Raises LookupFailed with a text for the user if it does not work."""
    text = question(title, author) + (
        "How to answer: always search the web first. Answer with nothing but JSON like this: "
        '{"edition": "publisher and year", "chapters": ["first name", "second name"]}. '
        "Only leave chapters empty if you have tried several different searches and no source lists the chapters of this "
        'volume. Then add "why" with the reason in one or two sentences.')
    asked = _Asked(searcher, key, model)
    try:
        found = asked.send(text, _Until(stopped))
    except SpeechFailed as error:
        said = str(error).partition(": what was heard")[0]
        if searcher.key == "gemini" and "limit" in said:
            said = said.removesuffix(".") + ". A free account cannot search with the newer models."
        raise LookupFailed(said) from None
    said, sources, searches = _read(searcher.key, found)
    edition, names, why = _names_in(said)
    name = service_of(searcher).name
    if not names:
        return Answer(asked.model, [], site=name, sources=sources, searches=searches,
                      reason=why or f"{asked.model} did not find the chapters of this book.")
    return Answer(", ".join(filter(None, [asked.model, edition])), same_numbers(names), site=name, sources=sources, searches=searches)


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
    elif kind in ("openai", "grok", "deepseek"):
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
            title = "" if title.isdecimal() else title      # Grok only gives the number of the source
            sources[address] = sources.get(address) or title or urllib.parse.urlsplit(address).netloc
    return text, [(title, address) for address, title in sources.items()][:12], searches[:5]


def _clean(names):
    names = [" ".join(name.split())[:LONGEST_NAME] for name in names if isinstance(name, str)]
    return [name for name in names if name][:MOST_CHAPTERS]


def _names_in(text):
    """(edition, names, why there are none) of the JSON in an answer. Nothing if there is no JSON, because other text can be an
    excuse."""
    start, end = text.find("{"), text.rfind("}")
    try:
        found = _dict(json.loads(text[start:end + 1]))
    except ValueError:
        return "", [], ""
    chapters = found.get("chapters")
    edition = " ".join(str(found.get("edition") or "").split())[:200]
    why = " ".join(str(found.get("why") or "").split())[:LONGEST_NAME * 2]
    return edition, _clean(chapters) if isinstance(chapters, list) else [], why


def says_nothing(text):
    """If an answer says that there is no list, also with the reason after it. A title such as "Not Found in Any Book"
    is no such answer."""
    block = re.search(BLOCK, text)
    return bool(re.match(rf"(?i)\W*{NOTHING}(?:[^\w\n]*(?:\n|$)|[*_”\"']*(?:[.,:;(]| [-–—(]| because\b))",
                         block[1] if block else text))


def why_nothing(text):
    """What an answer says after "Not found", on one line."""
    text = re.sub(r"(?m)^\s*```.*$|\*\*|\[\^\d+\^?\]", " ", text)
    return " ".join(re.sub(rf"(?i)^\W*{NOTHING}[^\w(\[]*", "", text).split())[:LONGEST_NAME * 2]


def from_browser(place, text, pasted=True):
    """The Answer in what the page of a chatbot had, or None if it is no answer."""
    names = names_in_text(text)
    if names or says_nothing(text):
        return Answer("Pasted answer" if pasted else "Read from its page", same_numbers(names), site=place.name, unknown=True,
                      reason="" if names else why_nothing(text))
    return None


def without_list(place, text):
    """The Answer for one that has neither a list nor says that there is none. The user sees how it begins."""
    text = " ".join(re.sub(r"(?m)^\s*```.*$|\*\*|\[\^\d+\^?\]", " ", text).split())
    begins = text if len(text) <= LONGEST_NAME else text[:LONGEST_NAME].rpartition(" ")[0] + "…"
    return Answer(NO_LIST, [], site=place.name, unknown=True, reason=begins)


def names_in_text(text):
    """The names in something that was copied from a page: one on every line, or those of a list if there is one."""
    if says_nothing(text):
        return []
    block = re.search(BLOCK, text)
    if block:
        text = block[1]
    # The numbers of sources, such as [^1^], are on a line of their own at Bing.
    lines = [" ".join(re.sub(r"\*\*|__|`|\[\^\d+\^?\]", "", line).split()) for line in text.splitlines()]
    lines = [line for line in lines if line not in ("...", "…")]        # Google sometimes leaves out the middle of a list
    numbered = [re.fullmatch(r"(\d+)[.)] (.+)", line) for line in lines]
    bullets = [re.fullmatch(r"[-*•–] ?(.+)", line) for line in lines]
    numbers = [int(match[1]) for match in numbered if match]
    if len(numbers) > 1 and numbers == list(range(numbers[0], numbers[0] + len(numbers))):
        # Only the numbered lines, unless those between or around them look like parts of the book, such as a prologue.
        others = [line for line, match in zip(lines, numbered) if line and not match]
        parts = [line for line in others if block or not re.search(r"[.:?!…]$", line)]
        if parts:
            return _clean([line for line, match in zip(lines, numbered) if match or line in parts])
        return _clean([match[2] for match in numbered if match])
    if sum(map(bool, bullets)) > 1:
        return _clean([match[1] for match in bullets if match])
    return _clean(lines)
