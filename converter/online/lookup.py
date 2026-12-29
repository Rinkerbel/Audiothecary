"""Finds books online. The sites it can ask are in the folder "sources", one file for each.

This file has what they share: the requests with their limits, the ways to look for a book, and
which result fits best. Source describes what the file of a site must have.
"""

import hashlib
import html
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from math import isfinite
from pathlib import Path
from statistics import median

from converter import journal
from converter.audio import durations
from converter.audio.engine import VERSION, chapter_problem

TIMEOUT, TRIES, LONGEST_WAIT = 10, 3, 30    # seconds, times, seconds
# Says honestly who asks, so that a site can tell the app from others and knows where to complain.
AGENT = f"Audiothecary/{VERSION} (+https://github.com/Rinkerbel/Audiothecary)"
# In a file name only what looks like B0099RKI5W counts. In a tag it can also be a number.
# What a source can use of the app. It goes up when a source could need something new.
INTERFACE = 2

ASIN = re.compile(r"(?<![A-Z0-9])B(?=[A-Z]*\d)[A-Z0-9]{9}(?![A-Z0-9])")
ASIN_IN_TAG = re.compile(r"B[A-Z0-9]{9}|\d{9}[\dX]")
ISBN = re.compile(r"97[89]\d{10}|\d{9}[\dX]")
VOLUME = re.compile(r"(?i)[\s,:(-]*\b(?:vol(?:ume)?|book|part)\b\.?\s*(\d+(?:\.\d+)?)\)?"
                    r"|\s*#(\d+(?:\.\d+)?)")
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
# Where Linux distributions keep the certificates. A packed app may only know those of the
# distribution it was made on.
CERTIFICATES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt",
                "/etc/ssl/ca-bundle.pem", "/etc/ssl/cert.pem")


# What a source can tell about a book. Anything else is left out.
VALUES = ("title", "author", "narrator", "series", "part", "GENRE", "DATE", "PUBLISHER", "LANGUAGE",
          "ASIN", "ISBN", "DESCRIPTION", "SUBTITLE", "COPYRIGHT")
MOST_RESULTS, LONGEST_TEXT, MOST_CHAPTERS = 100, 20_000, 5_000
MOST_RECORDINGS = 3     # of one site that are asked for their chapters


class LookupFailed(Exception):
    """The message can be shown to the user."""


class NeedsPerson(LookupFailed):
    """The site wants to see that a person is there, at this address."""

    def __init__(self, message, address):
        super().__init__(message)
        self.address = address


class Stopped(Exception):
    pass


@dataclass(frozen=True)
class Wanted:
    """What is known about the book. An empty text or 0 is not known."""
    title: str = ""
    author: str = ""
    narrator: str = ""
    series: str = ""
    part: str = ""
    asin: str = ""
    isbn: str = ""
    minutes: int = 0


@dataclass(frozen=True)
class Search:
    by: str             # what it looks for, such as "title and author"
    text: str
    exact: str = ""     # "asin" or "isbn" if only that very book will do
    region: str = ""    # where this ASIN comes from, if the book says so
    book: Wanted = field(default=Wanted(), compare=False)


@dataclass
class Found:
    """A book that a source knows."""
    key: str = ""               # what the source needs to find it again, such as an ASIN
    region: str = ""
    address: str = ""           # of the page about it
    minutes: int = 0
    abridged: bool = False
    cover: str = ""             # the address of the picture
    thumbnail: str = ""         # of a small one, if there is one
    values: dict = field(default_factory=dict)      # one of VALUES: its text
    edition: str = ""           # what tells it apart from other editions of the same book, in a few words
    # Only of the app itself, for results of several sites. See combine.py.
    choices: dict = field(default_factory=dict)     # one of VALUES: (text, site) pairs, the best one first
    parts: list = field(default_factory=list)       # (site, Found) pairs


@dataclass
class ChapterList:
    starts: list                # in seconds
    names: list
    intro: float = 0            # seconds before the book that the user's file may not have
    accurate: bool = True
    outro: float = 0            # the same, for the end
    length: float = 0           # of everything, if it is known


@dataclass(frozen=True)
class Option:
    """Something that the user can set for a source, such as a key of their own."""
    name: str
    label: str
    secret: bool = False        # shown as dots
    help: str = ""              # one line below it
    address: str = ""           # an https page where the user can get it


@dataclass
class NameList:
    """The chapter names of one edition of a book, printed or read aloud."""
    about: str                  # which edition it is
    names: list
    starts: list = field(default_factory=list)      # in seconds, if it is an audiobook that has them
    site: str = ""              # only of the app itself: where it is from
    other_times: bool = False   # the same: whether it has times, but of another recording


class Source:
    """A site that knows books. A file in "sources" has a class like this and source = ThatClass().

    It works like a function: it gets plain values, asks its site and gives back plain values. The
    app checks those and does everything else.

    web is what asks the site: web.json(address, **query), web.page(address, **query) and
    web.post(address, data, headers). They give None if there is nothing at that address.
    """

    name = ""                   # as shown in the list of sources
    version = 1                 # goes up with every change of the file
    needs = 1                   # the INTERFACE of the app that the file needs
    update_url = ""             # the https address where the newest version of the file is
    about = ""                  # what the site has, in one short sentence
    icon = ""                   # the https address of a small picture of the site, such as its favicon
    hosts = ()                  # the only places it may ask, such as "https://api.audnex.us"
    gives = ()                  # which of VALUES it can have, and "cover". Nothing here means that nobody knows
    regions = {}                # code: name, if the user can choose between several stores
    per_minute = 60             # the most requests in a minute
    pause = 1.0                 # the seconds between two requests
    exact = ("isbn",)           # the numbers it can look for: "asin", "isbn"
    by_people = True            # whether an author or narrator in the search text helps
    searching = ""              # what else to say during a search, for example why it takes long
    has_details = False         # whether details() adds something
    has_chapters = False        # whether there is chapters()
    reads_saved = False         # whether details() is enough for a page that the user saved
    pages = ()                  # hosts of page_of(), if they are not in hosts
    options = ()                # of Option, for the settings of this source. Needs INTERFACE 2
    finds_books = True          # False if it only has names()
    has_names = False           # whether there is names()
    secret = ""                 # what in an answer is not kept on disk, as a pattern

    def __init__(self):
        self.set_to = {}        # what the user chose for the options, which the app puts here

    def option(self, name):
        """What the user chose for an option, or an empty text."""
        return str(getattr(self, "set_to", {}).get(name, "")).strip()

    def can_give(self, name):
        """Whether this site ever has this: one of VALUES, "cover" or "chapters"."""
        return self.has_chapters if name == "chapters" else not self.gives or name in self.gives

    def is_ready(self):
        """Whether it can be asked. Not without a key that it needs, for example."""
        return True

    def names(self, title, author, web):
        """A list of NameList for a book on paper, the best one first."""
        return []

    def search(self, way, region, web):
        """A list of Found for a Search. The app sorts them and checks an ISBN."""
        raise NotImplementedError

    def page_of(self, found):
        """The address of the page about this book, for the browser of the user."""
        return found.address

    def is_page(self, page):
        """Whether this HTML is a page of a book. Only asked for pages from a window that the user
        opened to pass a check, to know when the page is there."""
        return True

    def details(self, found, web):
        """The same book with all that is known. Only asked for the book that is looked at."""
        return found

    def chapters(self, found, web):
        """A ChapterList, or None."""


# ---------------------------------------------------------------- asking a site

def _security():
    context = ssl.create_default_context()
    if os.name != "nt" and not context.get_ca_certs():
        for path in CERTIFICATES:
            if os.path.exists(path):
                context.load_verify_locations(path)
                break
    return context


class _Pace:
    """Spreads the requests to one site, however many windows ask for something."""

    def __init__(self, per_minute, pause):
        self.lock, self.times, self.pause = threading.Lock(), deque(maxlen=per_minute), pause

    def wait(self, stopped):
        with self.lock:
            turn = time.monotonic()
            if self.times:
                turn = max(turn, self.times[-1] + self.pause)
            if len(self.times) == self.times.maxlen:
                turn = max(turn, self.times[0] + 60)
            self.times.append(turn)
        if stopped.wait(max(0, turn - time.monotonic())):
            raise Stopped()


_paces = {}                             # name of a source: its _Pace
_answers = {}                           # what came back, until the app is closed
# name of a source: a function that reads a page in a window where the user passed a check. It gets
# the address and an Event that says when to stop.
readers = {}
_pictures = threading.Semaphore(4)      # that many at the same time


class Kept:
    """Answers on disk, so that they are there after the next start too."""

    folder = None                       # nothing is kept without one
    DAYS, DAYS_FOR_NOTHING, MOST = 7, 1, 100_000_000
    lock = threading.Lock()

    @classmethod
    def _file(cls, address, body, ending=".answer"):
        return cls.folder / (hashlib.sha256(address.encode() + b"\0" + (body or b"")).hexdigest()
                             + ending)

    @classmethod
    def files(cls):
        try:
            return [p for p in cls.folder.iterdir() if p.suffix in (".answer", ".nothing")]
        except (AttributeError, OSError):
            return []

    @classmethod
    def get(cls, address, body):
        """(whether it is there, the answer)"""
        if cls.folder:
            for ending, days in ((".answer", cls.DAYS), (".nothing", cls.DAYS_FOR_NOTHING)):
                file = cls._file(address, body, ending)
                try:
                    if 0 <= time.time() - file.stat().st_mtime < days * 86400:
                        return True, file.read_bytes() if ending == ".answer" else None
                except OSError:
                    pass
        return False, None

    @classmethod
    def put(cls, address, body, answer):
        if not cls.folder:
            return
        file = cls._file(address, body, ".nothing" if answer is None else ".answer")
        try:
            with cls.lock:
                cls.folder.mkdir(parents=True, exist_ok=True)
                temporary = file.with_suffix(f".{threading.get_ident()}.tmp")
                temporary.write_bytes(answer or b"")
                os.replace(temporary, file)
                other = cls._file(address, body, ".answer" if answer is None else ".nothing")
                other.unlink(missing_ok=True)
                cls._make_room()
        except OSError:
            pass    # it is only asked for again

    @classmethod
    def _make_room(cls):
        files = sorted(((p.stat(), p) for p in cls.files()), key=lambda f: -f[0].st_mtime)
        total = 0
        for facts, path in files:
            total += facts.st_size
            if total > cls.MOST or time.time() - facts.st_mtime > cls.DAYS * 86400:
                path.unlink(missing_ok=True)

    @classmethod
    def forget_tomorrow(cls, address, body):
        """For a search that found nothing."""
        if cls.folder:
            when = time.time() - (cls.DAYS - cls.DAYS_FOR_NOTHING) * 86400
            try:
                os.utime(cls._file(address, body), (when, when))
            except OSError:
                pass

    @classmethod
    def size(cls):
        return sum(p.stat().st_size for p in cls.files())

    @classmethod
    def clear(cls):
        _answers.clear()
        for path in cls.files():
            path.unlink(missing_ok=True)


class _OnlyThere(urllib.request.HTTPRedirectHandler):
    """Does not let a site send us to another one."""

    def __init__(self, web):
        self.web = web

    def redirect_request(self, request, file, code, message, headers, address):
        self.web.check(address)
        return super().redirect_request(request, file, code, message, headers, address)


class Web:
    """What a source uses to ask its site."""

    def __init__(self, source, stopped=None, fresh=False):
        """fresh asks the site again, also for what is still known."""
        self.source, self.stopped, self.fresh = source, stopped or threading.Event(), fresh
        self.asked = []         # address and body

    def check(self, address):
        parts = urllib.parse.urlsplit(address)
        if f"{parts.scheme}://{parts.netloc}" not in self.source.hosts:
            raise LookupFailed(f"{self.source.name} may not ask {parts.netloc or address}.")

    def json(self, address, **query):
        return self._read_json(self.data(self._with(address, query)))

    def post(self, address, data, headers=None):
        """Send data as JSON and read the JSON that comes back."""
        return self._read_json(self.data(address, json.dumps(data).encode(),
                                         {"Content-Type": "application/json", **(headers or {})}))

    def know(self, value, address, **query):
        """Keep a whole record from a search, as if json() had asked for it at this address."""
        key, answer = (self._with(address, query), None), json.dumps(value).encode()
        if self.fresh or key not in _answers and not Kept.get(*key)[0]:
            _answers[key] = answer
            Kept.put(*key, answer)

    def page(self, address, keep=True, **query):
        """The HTML of a page. With keep=False it is not kept on disk."""
        data = self.data(self._with(address, query), keep=keep)
        return None if data is None else data.decode("utf-8", errors="replace")

    @staticmethod
    def _with(address, query):
        return address + ("?" + urllib.parse.urlencode(query) if query else "")

    def _read_json(self, data):
        try:
            return None if data is None else json.loads(data)
        except ValueError:
            raise LookupFailed(f"{self.source.name} sent an answer that cannot be read.") from None

    def data(self, address, body=None, headers=None, picture=False, keep=True):
        """What is at this address, or None if there is nothing."""
        self.check(address)
        self.asked.append((address, body))
        if not self.fresh and (address, body) not in _answers:
            there, answer = Kept.get(address, body)
            if there:
                _answers[address, body] = answer
        if self.fresh or (address, body) not in _answers:
            if picture:
                with _pictures:
                    answer = self._ask(address, body, headers or {}, None, 20_000_000)
            else:
                pace = _paces.setdefault(
                    self.source.name, _Pace(self.source.per_minute, self.source.pause))
                answer = self._ask(address, body, headers or {}, pace, 5_000_000)
            _answers[address, body] = answer
            if self.source.secret and answer and not picture:
                answer = re.sub(self.source.secret.encode(), b"", answer)
            if keep:
                Kept.put(address, body, answer)
        return _answers[address, body]

    def _ask(self, address, body, headers, pace, limit):
        name, opener = self.source.name, urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=_security()), _OnlyThere(self))
        reader = readers.get(name) if pace and not body else None
        if reader:
            pace.wait(self.stopped)
            return reader(address, self.stopped, self.source.is_page)
        for attempt in range(1, TRIES + 1):
            if pace:
                pace.wait(self.stopped)
            if self.stopped.is_set():
                raise Stopped()
            wait, began = attempt, time.monotonic()
            asked_for = journal.address(address)
            try:
                request = urllib.request.Request(
                    address, body, {"User-Agent": AGENT, **headers})
                with opener.open(request, timeout=TIMEOUT) as answer:
                    if answer.status == 202:        # a page that wants to see a person
                        raise NeedsPerson(f"{name} wants to see that you are a person.", address)
                    data = answer.read(limit + 1)
                journal.say(f"{name}: {asked_for} gave {len(data)} bytes in {time.monotonic() - began:.1f} s", True)
                if len(data) > limit:
                    raise LookupFailed("The answer was too large.")
                return data
            except urllib.error.HTTPError as error:
                error.close()
                journal.say(f"{name}: {asked_for} gave error {error.code} in {time.monotonic() - began:.1f} s", True)
                if error.code == 404:
                    return None
                if error.code == 429:
                    problem = f"{name} gets too many requests at the moment. Try again in a minute."
                    asked = error.headers.get("Retry-After", "")
                    wait = int(asked) if asked.isdigit() else 5
                    if wait > LONGEST_WAIT:
                        raise LookupFailed(problem) from None
                elif error.code == 401:
                    raise LookupFailed(f"{name} did not accept your key. Look at the settings of {name} "
                                       "under Plugins.") from None
                elif error.code == 403 and "Authorization" in headers:
                    raise LookupFailed(f"{name} does not allow this with your key. It may need other "
                                       "permissions.") from None
                elif error.code == 403 or error.headers.get("cf-mitigated"):
                    raise NeedsPerson(f"{name} does not let the app read this at the moment "
                                      f"(error {error.code}).", address) from None
                elif error.code >= 500:
                    problem = f"{name} has a problem at the moment (error {error.code})."
                else:
                    raise LookupFailed(
                        f"{name} did not accept the search (error {error.code}).") from None
            except OSError as error:
                reason = getattr(error, "reason", error)
                journal.say(f"{name}: {asked_for} did not answer: {reason}", True)
                if isinstance(reason, ssl.SSLCertVerificationError):
                    raise LookupFailed("The secure connection could not be checked. "
                                       + reason.verify_message) from None
                problem = (f"{name} did not answer in time. Try again later."
                           if isinstance(reason, TimeoutError) else
                           f"{name} cannot be reached. Check the internet connection.")
            if attempt < TRIES and self.stopped.wait(wait):
                raise Stopped()
        raise LookupFailed(problem)


def site_icon(address):
    """The picture that a source has as its icon, or None. It is asked for without any other data."""
    parts, place = urllib.parse.urlsplit(address), Source()
    if parts.scheme != "https" or not parts.hostname:
        return None
    place.name, place.hosts = parts.hostname, (f"{parts.scheme}://{parts.netloc}",)
    return Web(place).data(address, picture=True)


def download_cover(source, found, stopped=None, small=False):
    if found.parts:
        return source.download_cover(found, stopped, small)
    address = (found.thumbnail or found.cover) if small else found.cover
    return Web(source, stopped).data(address, picture=True) if address else None


# ---------------------------------------------------------------- checking what a source says

log = print         # the app puts its own log here
_told = set()


def _tell(source, text):
    if (source.name, text) not in _told:
        _told.add((source.name, text))
        log(f"Lookup source {source.name}: {text}")


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def _checked(source, found):
    """A copy with only what is known and has the right type, or None."""
    if not isinstance(found, Found) or not isinstance(found.values, dict):
        _tell(source, "left out a result that is not a Found with a dict of values")
        return None
    values, texts = {}, {}
    for name, value in found.values.items():
        text = str(value) if _is_number(value) else value
        if name not in VALUES:
            _tell(source, f"left out the unknown field {str(name)[:50]!r}")
        elif not isinstance(text, str):
            _tell(source, f"left out {name}, because it is no text")
        elif len(text) > LONGEST_TEXT:
            _tell(source, f"left out {name}, because it is too long")
        elif text.strip():
            values[name] = text.replace("\0", "").strip()
    for name in ("key", "region", "address", "cover", "thumbnail", "edition"):
        text = getattr(found, name)
        if not isinstance(text, str) or len(text) > LONGEST_TEXT:
            _tell(source, f"left out {name}, because it is no text or too long")
            text = ""
        texts[name] = text
    minutes = found.minutes
    if not _is_number(minutes) or not 0 <= minutes < 100_000:
        _tell(source, "left out minutes, because it is no usable number")
        minutes = 0
    return Found(**texts, minutes=round(minutes), abridged=found.abridged is True, values=values)


def _checked_chapters(source, theirs):
    if theirs is None:
        return None
    if (not isinstance(theirs, ChapterList) or not isinstance(theirs.starts, (list, tuple))
            or not isinstance(theirs.names, (list, tuple)) or not all(map(_is_number, (theirs.intro, theirs.outro, theirs.length)))
            or len(theirs.starts) != len(theirs.names) or len(theirs.names) > MOST_CHAPTERS
            or not all(map(_is_number, theirs.starts))
            or not all(isinstance(n, str) and len(n) <= 1000 for n in theirs.names)):
        raise LookupFailed(f"{source.name} sent chapters that cannot be used.")
    return theirs


# ---------------------------------------------------------------- help for reading an answer

def plain(text):
    """The text without its HTML."""
    text = re.sub(r"(?i)<br\s*/?>|</p>|</li>", "\n", text or "")
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def one_line(text):
    return " ".join(plain(text).split())


def between(page, start, end):
    """The part of a page after start and before end, or an empty text."""
    _, there, rest = (page or "").partition(start)
    inside, closed, _ = rest.partition(end)
    return inside if there and closed else ""


def iso_date(text):
    """2022-03-15 for "Mar 15, 2022" or "March 15, 2022"."""
    match = re.search(r"([A-Za-z]{3})[a-z]*\.? (\d{1,2}), (\d{4})", text)
    if not match or match[1].lower() not in MONTHS:
        return ""
    return f"{match[3]}-{MONTHS.index(match[1].lower()) + 1:02}-{int(match[2]):02}"


def filled(values):
    """The values as text, without the empty ones."""
    return {name: str(value).strip() for name, value in values.items()
            if value not in (None, "") and str(value).strip()}


# ---------------------------------------------------------------- names of chapters

_NUMBER = (r"(?:\d+|[ivxl]+|(?:twenty|thirty|forty|fifty)?[\s-]?(?:one|two|three|four|five|six|"
           r"seven|eight|nine)|ten|eleven|twelve|(?:thir|four|fif|six|seven|eigh|nine)teen|"
           r"twenty|thirty|forty|fifty)")
_GENERIC = re.compile(
    r"(?:(?:chapter|track|part|section|kapitel|teil|chapitre|partie|piste|cap[ií]tulo|capitolo|"
    rf"parte|第)?[\s_#.-]*{_NUMBER}[\s.:]*章?)?", re.IGNORECASE)
_CREDITS = re.compile(r"(?:opening|end|closing) credits|intro|outro", re.IGNORECASE)
SAME_START = 4      # seconds that a chapter may be away from where it should be
OTHER_EDITION = 0.1     # of the length. With a larger difference, it is probably not the same recording


@dataclass
class Chapters:
    names: list = field(default_factory=list)   # empty if there is nothing to offer
    starts: list = field(default_factory=list)  # only if the times are new too
    note: str = ""                              # why there is nothing, or what to look out for
    suggested: bool = False
    exact_starts: list = field(default_factory=list)    # as the site has them, if starts are estimates


def _is_generic(name):
    return bool(_GENERIC.fullmatch(name.strip()))


def _clock(seconds):
    minutes, seconds = divmod(round(seconds), 60)
    return f"{minutes // 60}:{minutes % 60:02}:{seconds:02}"


def _with_times(theirs, book, sure, name):
    """All their chapters instead of those of the book. If it is not as long as theirs, the times are
    estimates, and nothing is offered if it is probably another edition."""
    if not theirs.length or not book.duration:
        return None
    # What they have more than the book, with what would have to be left out at the start for that.
    ways = [(0, 0), (theirs.intro, theirs.intro), (theirs.outro, 0),
            (theirs.intro + theirs.outro, theirs.intro)]
    more = theirs.length - book.duration
    usual, shift = min(ways, key=lambda way: abs(more - way[0]))
    exact, stretch = abs(more - usual) <= SAME_START, 1
    if not exact:
        if abs(more) > OTHER_EDITION * theirs.length:
            return Chapters(note=f"Not offered: the book of {name} lasts {_clock(theirs.length)} and yours "
                                 f"{_clock(book.duration)}, so it is probably another edition.")
        # Nobody knows where the difference is, so it is spread over the whole book.
        stretch = book.duration / (theirs.length - usual)
    starts = [round(max(0, start - shift) * stretch, 3) for start in theirs.starts]
    if starts[0] > theirs.intro + SAME_START:
        return None
    starts[0] = 0
    if chapter_problem([(start, "") for start in starts], book.duration):
        return None
    note = (f"These take the place of the {len(book.chapters)} chapters of this book, with other times."
            if book.chapters else "This book has no chapters, so these bring their times.")
    if not theirs.accurate:
        note += " They may be inaccurate."
    if not exact:
        note += (f" Your book is {durations.length(abs(more), 3600)} {'shorter' if more > 0 else 'longer'} than the one of "
                 f"{name}, so these times are estimates. Snap all to pauses in the Chapters tab of the tag "
                 "editor moves them to the pauses.")
    return Chapters([" ".join(title.split()) or f"Chapter {number}"
                     for number, title in enumerate(theirs.names, 1)], starts, note,
                    sure and theirs.accurate and exact and not book.chapters,
                    [] if exact else [0, *(max(0, start - shift) for start in theirs.starts[1:])])


def chapters(source, found, book, stopped=None):
    """The names a source has for the chapters of this book, if they clearly belong to them.

    If it has other chapters than the book, they come with their times.
    """
    if found.parts:
        return source.chapters_of(found, book, stopped)
    if not source.has_chapters:
        return Chapters(note=f"{source.name} has no chapter titles.")
    theirs = _checked_chapters(source, source.chapters(found, Web(source, stopped)))
    if not theirs or not theirs.names:
        return Chapters(note=f"{source.name} has no chapters for this book.")
    sure = score(found, book) >= 0.8
    if len(theirs.names) != len(book.chapters):
        why = (f"{source.name} has {len(theirs.names)} chapters, and this book has {len(book.chapters)}."
               if book.chapters else f"this book has no chapters, and those of {source.name} do not fit.")
        return _with_times(theirs, book, sure, source.name) or Chapters(note=f"Not offered: {why}")
    # Without Audible's spoken intro, everything after the first chapter is a few seconds earlier.
    away = [their - start for their, (start, _) in zip(theirs.starts, book.chapters)]
    shift, most = median(away[1:]) if len(away) > 1 else 0, theirs.intro + SAME_START
    if (abs(shift) > most or abs(away[0]) > most
            or any(abs(seconds - shift) > SAME_START for seconds in away[1:])):
        return _with_times(theirs, book, sure, source.name) or Chapters(
            note=f"Not offered: the chapters of {source.name} start at other times.")
    names = [" ".join(name.split()) for name in theirs.names]
    if all(_is_generic(name) or _CREDITS.fullmatch(name) for name in names):
        return Chapters(note=f"Not offered: {source.name} only has numbered chapters too.")
    if names == book.chapter_names:
        return Chapters(note=f"The chapters already have the names that {source.name} has.")
    note = "" if theirs.accurate else f"{source.name} says that these may be inaccurate."
    return Chapters(names, note=note, suggested=theirs.accurate and sure
                    and all(map(_is_generic, book.chapter_names)))


# ---------------------------------------------------------------- how to look for a book

def _simple(text):
    """A title or file name without what only gets in the way of a search."""
    text = re.sub(r"\[[^\]]*\]|\{[^}]*\}|\((?:un)?abridged\)", " ", text, flags=re.IGNORECASE)
    return re.sub(r"[\s_]+", " ", text).strip(" -.,")


def _without_volume(title):
    return _simple(VOLUME.sub(" ", title)) or title


def _short(title):
    """The title without a subtitle and the number of the volume."""
    return _simple(VOLUME.sub(" ", title.split(":")[0])) or title


def _subtitle(title):
    return _simple(VOLUME.sub(" ", title.partition(":")[2]))


def _title(book):
    """The title, or what the file name says after the author."""
    return _simple(book.title) or _file_name(book).rpartition(" - ")[2]


def _file_name(book):
    return re.sub(r"^\d+\s*[-.]\s*", "", _simple(book.path.stem))


def _people(text):
    return [name.strip() for name in re.split(r"[;,&]|\\\\| and ", text) if name.strip()]


def volume(title):
    """The number in "Some Tale, Vol. 2", or an empty text."""
    match = VOLUME.search(title)
    return (match[1] or match[2]) if match else ""


def numbers(book):
    """(ASINs, ISBN) that the book has in its tags or its name."""
    tags = [book.tag(name).strip().upper() for name in ("ASIN", "AUDIBLE_ASIN", "CDEK")]
    asins = [tag for tag in tags if ASIN_IN_TAG.fullmatch(tag)]
    asins += ASIN.findall(book.path.stem.upper()) + ASIN.findall(book.path.parent.name.upper())
    isbn = re.sub(r"[\s-]", "", book.tag("ISBN")).upper()
    return asins, isbn if ISBN.fullmatch(isbn) else ""


def searches(book, source):
    """All ways to look for this book that its tags allow, the most certain one first."""
    ways, author = [], _people(book.author)[:1] if source.by_people else []
    asins, isbn = numbers(book)
    if asins and "asin" in source.exact:
        ways.append(Search("ASIN", asins[0], "asin",
                           book.tag("AUDIBLE_LOCALE").strip().lower()))
    if isbn and "isbn" in source.exact:
        ways.append(Search("ISBN", isbn, "isbn"))
    if title := _simple(book.title):
        narrator = _people(book.narrator)[:1] if source.by_people else []
        words = title.casefold().split()
        series = [t for t, there in ((book.series, book.series.casefold() in title.casefold()),
                                     (book.part, not book.series or book.part in words))
                  if t and not there]
        short, bare = _short(title), _without_volume(title)
        for by, first, more in (
                ("title and author", title, author), ("title and series", title, series),
                ("title and narrator", title, narrator), ("title", title, [""]),
                ("title without volume, and author", bare, author),
                ("title without volume", bare, [""]),
                ("shorter title and author", short, author), ("shorter title", short, [""])):
            if more:
                ways.append(Search(by, " ".join([first, *more]).strip()))
    else:
        if book.series:
            ways.append(Search("series and part", " ".join(
                filter(None, [book.series, book.part, *author]))))
        name = _file_name(book)
        ways.append(Search("file name", name.replace(" - ", " ")))
    seen = {""}
    return [w for w in ways if not (w.text.casefold() in seen or seen.add(w.text.casefold()))]


# ---------------------------------------------------------------- which result fits best

def _alike(one, other, between=" "):
    one, other = (between.join(re.findall(r"\w+", re.sub(r"^(?:the|an?) ", "", text.casefold())))
                  for text in (one, other))
    return SequenceMatcher(None, one, other).ratio() if one and other else 0


def _same_people(ours, theirs):
    """How many of our names are among theirs. "J. R. R." is the same as "J.R.R."."""
    ours, theirs = _people(ours), _people(theirs)
    if not ours or not theirs:
        return 0
    return sum(max(_alike(o, t, "") for t in theirs) for o in ours) / len(ours)


def length_difference(found, book):
    """By how much the result is longer than the book: 0.1 is ten percent. None if not known."""
    if found.minutes and book.duration:
        return found.minutes * 60 / book.duration - 1
    return None


def facts(found, book):
    """What both sides know, as (name, how well it fits from 0 to 1, weight)."""
    value = {name: found.values.get(name, "") for name in ("title", "author", "narrator", "part")}
    title, parts = _title(book), []         # (points, weight)
    if title and value["title"]:
        # Without the subtitles it is a little less certain, and more so if both have different ones.
        ours, theirs = _subtitle(title), _subtitle(value["title"])
        sure = 0.6 + 0.3 * (_alike(ours, theirs) if ours and theirs else 1)
        parts.append((max(_alike(title, value["title"]),
                          sure * _alike(_short(title), _short(value["title"]))), 3, "title"))
    # Some files have the author and the narrator the wrong way round.
    people = [[(_same_people(ours, value[name]), weight, name) for ours, name, weight in
               ((one, "author", 2), (other, "narrator", 1.5)) if ours and value[name]]
              for one, other in ((book.author, book.narrator), (book.narrator, book.author))]
    if people[0]:
        parts += max(people, key=lambda pairs: sum(p * w for p, w, _ in pairs))
    difference = length_difference(found, book)
    if difference is not None:
        parts.append((min(1, max(0, (0.2 - abs(difference)) / 0.15)), 2, "length"))
    ours, theirs = book.part or volume(title), value["part"] or volume(value["title"])
    if ours and theirs:
        parts.append((float(ours.lstrip("0") == theirs.lstrip("0")), 1.5, "volume"))
    return [(name, points, weight) for points, weight, name in parts]


def score(found, book):
    """How well a result fits, from 0 to 1. With little to compare it cannot be sure."""
    known = facts(found, book)
    weight = sum(weight for _, _, weight in known)
    if not weight:
        return 0
    total = sum(points * weight for _, points, weight in known) / weight
    if any(name == "volume" and not points for name, points, _ in known):
        total *= 0.6
    return total * (0.7 + 0.3 * min(1, weight / 5))


def explain_score(found, book):
    known = facts(found, book)
    lines = [f"{name.capitalize()}: {points:.0%}" for name, points, _ in known]
    unknown = [name for name in ("title", "author", "narrator", "length", "volume")
               if name not in {name for name, _, _ in known}]
    if unknown:
        lines.append("Not compared, because one side does not know it: " + ", ".join(unknown))
    if any(name == "volume" and not points for name, points, _ in known):
        lines.append("Another volume counts against the result.")
    if sum(weight for _, _, weight in known) < 5:
        lines.append("There is little to compare, so this is less certain.")
    return "\n".join(lines)


def is_clear(results, book):
    """Whether the first result is much more likely than the others."""
    points = [score(result, book) for result in results[:2]]
    return bool(points) and points[0] >= 0.8 and (len(points) == 1 or points[0] - points[1] >= 0.1)


# ---------------------------------------------------------------- searching

def _wanted(book):
    isbn = re.sub(r"[\s-]", "", book.tag("ISBN")).upper()
    return Wanted(book.title, book.author, book.narrator, book.series, book.part,
                  book.tag("ASIN").strip(), isbn, round(book.duration / 60))


def search(source, way, region, book=None, stopped=None, fresh=False):
    """The books that one search finds, the best one first."""
    if hasattr(source, "ask"):
        return source.ask(book, region, stopped, fresh, way)[1]
    web = Web(source, stopped, fresh)
    results = source.search(replace(way, book=_wanted(book)) if book else way, region, web)
    if not isinstance(results, (list, tuple)):
        raise LookupFailed(f"{source.name} sent results that cannot be used.")
    results = [r for r in (_checked(source, result) for result in results[:1000]) if r]
    if way.exact == "isbn":
        results = [r for r in results if r.values.get("ISBN") == way.text]
    if not results:
        for asked in web.asked:
            Kept.forget_tomorrow(*asked)
    if book:
        results.sort(key=lambda r: score(r, book), reverse=True)
    return results[:MOST_RESULTS]


def find(source, book, region, stopped=None, fresh=False, start=0):
    """Try every way from the one with the number start until one finds something.

    Returns it with the results.
    """
    if hasattr(source, "ask"):
        return source.ask(book, region, stopped, fresh)
    for way in searches(book, source)[start:]:
        if results := search(source, way, region, book, stopped, fresh):
            return way, results
    return None, []


def book_names(source, title, author, stopped=None):
    """The checked NameLists of a source for a book on paper."""
    found = source.names(title, author, Web(source, stopped))
    if not isinstance(found, (list, tuple)):
        raise LookupFailed(f"{source.name} sent chapters that cannot be used.")
    good = []
    for one in found[:MOST_RESULTS]:
        if (isinstance(one, NameList) and isinstance(one.about, str) and isinstance(one.names, (list, tuple))
                and 0 < len(one.names) <= MOST_CHAPTERS
                and all(isinstance(name, str) and len(name) <= 1000 for name in one.names)):
            timed = (isinstance(one.starts, (list, tuple)) and len(one.starts) == len(one.names)
                     and all(map(_is_number, one.starts)))
            good.append(NameList(one_line(one.about)[:300], [" ".join(name.split()) for name in one.names],
                                 list(one.starts) if timed else [], source.name))
    return good


def recording_names(source, title, author, book, region="", stopped=None):
    """The NameLists of the audiobooks that a source has under this title. Those of another volume are left out.

    With the title and author of the book itself, it is looked for in every way that its tags allow.
    """
    place, minutes = region if region in source.regions else next(iter(source.regions), ""), round(book.duration / 60)
    way, results = None, []
    if (title, author) == (_simple(book.title), book.author):
        way, results = find(source, book, place, stopped)
    else:
        for words in dict.fromkeys([" ".join([title, *(_people(author)[:1] if source.by_people else [])]), title]):
            way = Search("title and author", words, book=Wanted(title, author, minutes=minutes))
            if results := search(source, way, place, None, stopped):
                break

    def fits(found):
        theirs = found.values.get("title", "")
        ours, other = volume(title), found.values.get("part") or volume(theirs)
        if ours and other and ours.lstrip("0") != other.lstrip("0"):
            return 0
        return max(_alike(title, theirs), 0.9 * _alike(_short(title), _short(theirs)))
    if not (way and way.exact):
        results = [found for found in results if fits(found) >= 0.6]
    results.sort(key=lambda found: (-round(fits(found), 1), abs(found.minutes - minutes)))
    good = []
    for found in results[:MOST_RECORDINGS]:
        theirs = _checked_chapters(source, source.chapters(found, Web(source, stopped)))
        if not theirs or not theirs.names:
            continue
        names = [" ".join(name.split()) or f"Chapter {number}" for number, name in enumerate(theirs.names, 1)]
        if any(one.names == names for one in good):
            continue
        reader, length = found.values.get("narrator"), durations.length(found.minutes * 60)
        about = ", ".join(filter(None, [found.values.get("title"), reader and f"read by {reader}", length]))
        # Times are only of use for the same recording, and then without the intro that the file may not have.
        timed = _with_times(theirs, book, True, source.name)
        starts = timed.starts if timed and not timed.exact_starts else []
        good.append(NameList(one_line(about)[:300], names, starts, source.name, bool(theirs.starts) and not starts))
    return good


def details(source, found, stopped=None, book=None):
    if found.parts:
        return source.details_of(found, book, stopped)
    if not source.has_details:
        return found
    return _checked(source, source.details(found, Web(source, stopped))) or found


def browser_address(source, found):
    """The page about this book, or nothing. Only a page of the site itself is ever opened."""
    if found.parts:
        return source.address_of(found)
    address = source.page_of(found)
    if not isinstance(address, str) or not address.startswith("https://"):
        return ""
    places = {urllib.parse.urlsplit(host).netloc for host in (*source.hosts, *source.pages)}
    return address if urllib.parse.urlsplit(address).netloc in places else ""


PICTURES = (".jpg", ".jpeg", ".png", ".webp", ".gif")


def _saved_cover(path, name):
    """The picture that a browser saved next to a page, or None. Nothing outside its folder is read."""
    try:
        folder = path.parent.resolve()
        file = (folder / urllib.parse.unquote(name)).resolve()
        inside = file.relative_to(folder)
        if (len(inside.parts) < 2 or file.suffix.lower() not in PICTURES or not file.is_file()
                or file.stat().st_size > 20_000_000):
            return None
        return file.read_bytes()
    except (OSError, ValueError):
        return None


def saved_page(source, data, path=None):
    """The book on a page that the user saved with a browser, with the picture that is next to it."""
    page = data.decode("utf-8", errors="replace")
    if not source.reads_saved:
        raise LookupFailed(f"{source.name} cannot read saved pages.")
    # Chrome and Edge write where a page is from. Firefox does not, but most pages say it too.
    links = [link for link in re.findall(r"<link\b[^>]*>", page, re.IGNORECASE)
             if re.search(r"""\brel\s*=\s*["']?canonical\b""", link, re.IGNORECASE)]
    address = re.search(r"saved from url=\(\d+\)(\S+)", page) or re.search(
        r"""\bhref\s*=\s*["']?([^"'\s>]+)""", links[0] if links else "", re.IGNORECASE)
    if not address:
        raise LookupFailed(f"This is not a page that can be read for {source.name}.")
    address = html.unescape(address[1])
    Web(source).check(address)
    _answers[address, None] = data
    found = details(source, Found(address, address=address))
    if not found.values.get("title"):
        raise LookupFailed("There is no book on this page.")
    if found.cover and not re.match(r"https?:", found.cover):
        picture = _saved_cover(Path(path), found.cover) if path else None
        cover = urllib.parse.urljoin(address, found.cover)
        if picture:
            _answers[cover, None] = picture
        found = replace(found, cover=cover if picture else "", thumbnail="")
    return found


def typed(text, source):
    """The search for what somebody typed: an ASIN, an ISBN or any words."""
    text = text.strip()
    if ASIN.fullmatch(text.upper()) and "asin" in source.exact:
        return Search("ASIN", text.upper(), "asin")
    isbn = re.sub(r"[\s-]", "", text).upper()
    if ISBN.fullmatch(isbn) and "isbn" in source.exact:
        return Search("ISBN", isbn, "isbn")
    return Search("your text", text)
