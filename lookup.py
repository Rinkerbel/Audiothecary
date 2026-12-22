"""Finds a book on Audnexus (https://audnex.us), which knows the audiobooks of Audible's stores."""

import html
import json
import os
import re
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from statistics import median

ADDRESS = "https://api.audnex.us"
COVERS = "https://m.media-amazon.com/"
REGIONS = {"us": "United States", "uk": "United Kingdom", "ca": "Canada", "au": "Australia",
           "de": "Germany", "fr": "France", "es": "Spain", "it": "Italy", "in": "India",
           "jp": "Japan"}
TIMEOUT, TRIES, LONGEST_WAIT = 10, 3, 30    # seconds, times, seconds
# In a file name only what looks like B0099RKI5W counts. In a tag it can also be a number.
ASIN = re.compile(r"(?<![A-Z0-9])B(?=[A-Z]*\d)[A-Z0-9]{9}(?![A-Z0-9])")
ASIN_IN_TAG = re.compile(r"B[A-Z0-9]{9}|\d{9}[\dX]")
ISBN = re.compile(r"97[89]\d{10}|\d{9}[\dX]")
VOLUME = re.compile(r"(?i)[\s,:(-]*\b(?:vol(?:ume)?|book|part)\b\.?\s*(\d+(?:\.\d+)?)\)?"
                    r"|\s*#(\d+(?:\.\d+)?)")
# Where Linux distributions keep the certificates. A packed app may only know those of the
# distribution it was made on.
CERTIFICATES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt",
                "/etc/ssl/ca-bundle.pem", "/etc/ssl/cert.pem")


class LookupFailed(Exception):
    """The message can be shown to the user."""


class Stopped(Exception):
    pass


@dataclass
class Found:
    asin: str
    region: str
    minutes: int = 0
    abridged: bool = False
    cover: str = ""
    values: dict = field(default_factory=dict)      # tag or field: text


@dataclass(frozen=True)
class Search:
    by: str             # what it looks for, such as "title and author"
    text: str
    exact: str = ""     # "asin" or "isbn" if only that very book will do


def _security():
    context = ssl.create_default_context()
    if os.name != "nt" and not context.get_ca_certs():
        for path in CERTIFICATES:
            if os.path.exists(path):
                context.load_verify_locations(path)
                break
    return context


_answers = {}       # address: what came back, until the app is closed


def _download(address, stopped, limit):
    if address not in _answers:
        _answers[address] = _download_now(address, stopped, limit)
    return _answers[address]


def _download_now(address, stopped, limit):
    """What is at this address, or None if there is nothing."""
    for attempt in range(1, TRIES + 1):
        if stopped.is_set():
            raise Stopped()
        wait = attempt
        try:
            request = urllib.request.Request(address, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(request, timeout=TIMEOUT, context=_security()) as answer:
                data = answer.read(limit + 1)
            if len(data) > limit:
                raise LookupFailed("The answer was too large.")
            return data
        except urllib.error.HTTPError as error:
            error.close()
            if error.code == 404:
                return None
            if error.code == 429:
                problem = "Audnexus gets too many requests at the moment. Try again in a minute."
                asked = error.headers.get("Retry-After", "")
                wait = int(asked) if asked.isdigit() else 5
                if wait > LONGEST_WAIT:
                    raise LookupFailed(problem) from None
            elif error.code >= 500:
                problem = f"Audnexus has a problem at the moment (error {error.code})."
            else:
                raise LookupFailed(
                    f"Audnexus did not accept the search (error {error.code}).") from None
        except OSError as error:
            reason = getattr(error, "reason", error)
            if isinstance(reason, ssl.SSLCertVerificationError):
                raise LookupFailed("The secure connection could not be checked. "
                                   + reason.verify_message) from None
            problem = ("Audnexus did not answer in time. Try again later."
                       if isinstance(reason, TimeoutError) else
                       "Audnexus cannot be reached. Check the internet connection.")
        if attempt < TRIES and stopped.wait(wait):
            raise Stopped()
    raise LookupFailed(problem)


def _ask(path, stopped, **query):
    data = _download(f"{ADDRESS}{path}?{urllib.parse.urlencode(query)}", stopped, 5_000_000)
    try:
        return None if data is None else json.loads(data)
    except ValueError:
        raise LookupFailed("Audnexus sent an answer that cannot be read.") from None


def download_cover(found, stopped=None, size=None):
    """The picture, or a small one that fits in a square of this size."""
    if not found.cover.startswith(COVERS):
        return None
    start, dot, kind = found.cover.rpartition(".")
    address = f"{start}._SL{size}_{dot}{kind}" if size else found.cover
    return _download(address, stopped or threading.Event(), 20_000_000)


# ---------------------------------------------------------------- what an answer says

def _plain(text):
    """The summary without its HTML."""
    text = re.sub(r"(?i)<br\s*/?>|</p>|</li>", "\n", text or "")
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _names(people):
    """Names in one text, without translators and others, listed like "Name - translator"."""
    names = [str(person.get("name") or "").strip() for person in people or []]
    main = [name for name in names if name and not re.search(r"\s[-–—]\s", name)]
    return ", ".join(dict.fromkeys(main))


def _found(data, region):
    series = data.get("seriesPrimary") or {}
    # The genres first, then the finer ones, which are called tags.
    genres = sorted(data.get("genres") or [], key=lambda g: g.get("type") != "genre")
    genres = dict.fromkeys(g["name"] for g in genres if g.get("name"))
    values = {
        "title": data.get("title"), "author": _names(data.get("authors")),
        "narrator": _names(data.get("narrators")), "series": series.get("name"),
        "part": series.get("position"), "GENRE": ", ".join(genres),
        "DATE": (data.get("releaseDate") or "")[:10], "PUBLISHER": data.get("publisherName"),
        "LANGUAGE": (data.get("language") or "").title(), "ASIN": data.get("asin"),
        "DESCRIPTION": _plain(data.get("summary") or data.get("description")),
        "SUBTITLE": data.get("subtitle"), "ISBN": data.get("isbn"),
        "COPYRIGHT": data.get("copyright")}
    return Found(data.get("asin") or "", region, int(data.get("runtimeLengthMin") or 0),
                 data.get("formatType") == "abridged", data.get("image") or "",
                 {name: str(value).strip() for name, value in values.items() if value})


# ---------------------------------------------------------------- names of chapters

_NUMBER = (r"(?:\d+|[ivxl]+|(?:twenty|thirty|forty|fifty)?[\s-]?(?:one|two|three|four|five|six|"
           r"seven|eight|nine)|ten|eleven|twelve|(?:thir|four|fif|six|seven|eigh|nine)teen|twenty|thirty|"
           r"forty|fifty)")
_GENERIC = re.compile(
    r"(?:(?:chapter|track|part|section|kapitel|teil|chapitre|partie|piste|cap[ií]tulo|capitolo|"
    rf"parte|第)?[\s_#.-]*{_NUMBER}[\s.:]*章?)?", re.IGNORECASE)
_CREDITS = re.compile(r"(?:opening|end|closing) credits|intro|outro", re.IGNORECASE)
SAME_START = 4      # seconds that a chapter may be away from where it should be


@dataclass
class Chapters:
    names: list = field(default_factory=list)   # empty if there is nothing to offer
    note: str = ""                              # why there is nothing, or what to look out for
    suggested: bool = False


def _is_generic(name):
    return bool(_GENERIC.fullmatch(name.strip()))


def chapters(found, book, stopped=None):
    """The names Audnexus has for the chapters of this book, if they clearly belong to them."""
    if not book.chapters:
        return Chapters(note="This book has no chapters.")
    data = _ask(f"/books/{found.asin}/chapters", stopped or threading.Event(), region=found.region)
    theirs = (data or {}).get("chapters") or []
    if not theirs:
        return Chapters(note="Audnexus has no chapters for this book.")
    if len(theirs) != len(book.chapters):
        return Chapters(note=f"Not offered: Audnexus has {len(theirs)} chapters, and this book has "
                             f"{len(book.chapters)}.")
    # Without Audible's spoken intro, everything after the first chapter is a few seconds earlier.
    away = [(their.get("startOffsetMs") or 0) / 1000 - start
            for their, (start, _) in zip(theirs, book.chapters)]
    intro = (data.get("brandIntroDurationMs") or 0) / 1000
    shift = median(away[1:]) if len(away) > 1 else 0
    if (abs(shift) > intro + SAME_START or abs(away[0]) > intro + SAME_START
            or any(abs(seconds - shift) > SAME_START for seconds in away[1:])):
        return Chapters(note="Not offered: the chapters of Audnexus start at other times.")
    names = [" ".join(str(their.get("title") or "").split()) for their in theirs]
    if all(_is_generic(name) or _CREDITS.fullmatch(name) for name in names):
        return Chapters(note="Not offered: Audnexus only has numbered chapters too.")
    if names == book.chapter_names:
        return Chapters(note="The chapters already have the names that Audnexus has.")
    accurate = data.get("isAccurate") is not False
    note = "" if accurate else "Audnexus says that these chapters may be inaccurate."
    return Chapters(names, note, accurate and all(map(_is_generic, book.chapter_names))
                    and score(found, book) >= 0.8)


# ---------------------------------------------------------------- how to look for a book

def _simple(text):
    """A title or file name without what only gets in the way of a search."""
    text = re.sub(r"\[[^\]]*\]|\{[^}]*\}|\((?:un)?abridged\)", " ", text, flags=re.IGNORECASE)
    return re.sub(r"[\s_]+", " ", text).strip(" -.,")


def _short(title):
    """The title without a subtitle and the number of the volume."""
    return _simple(VOLUME.sub(" ", title.split(":")[0])) or title


def _title(book):
    """The title, or what the file name says after the author."""
    return _simple(book.title) or _file_name(book).rpartition(" - ")[2]


def _file_name(book):
    return re.sub(r"^\d+\s*[-.]\s*", "", _simple(book.path.stem))


def _people(text):
    return [name.strip() for name in re.split(r"[;,&]|\\\\| and ", text) if name.strip()]


def _volume(title):
    match = VOLUME.search(title)
    return (match[1] or match[2]) if match else ""


def searches(book):
    """All ways to look for this book that its tags allow, the most certain one first."""
    ways = []
    tags = [book.tag(name).strip().upper() for name in ("ASIN", "AUDIBLE_ASIN", "CDEK")]
    asins = [tag for tag in tags if ASIN_IN_TAG.fullmatch(tag)]
    asins += ASIN.findall(book.path.stem.upper()) + ASIN.findall(book.path.parent.name.upper())
    if asins:
        ways.append(Search("ASIN", asins[0], "asin"))
    isbn = re.sub(r"[\s-]", "", book.tag("ISBN")).upper()
    if ISBN.fullmatch(isbn):
        ways.append(Search("ISBN", isbn, "isbn"))
    if title := _simple(book.title):
        author, narrator = (_people(names)[:1] for names in (book.author, book.narrator))
        words = title.casefold().split()
        series = [t for t, there in ((book.series, book.series.casefold() in title.casefold()),
                                     (book.part, book.part in words)) if t and not there]
        short = _short(title)
        for by, first, more in (
                ("title and author", title, author), ("title and series", title, series),
                ("title and narrator", title, narrator), ("title", title, [""]),
                ("shorter title and author", short, author), ("shorter title", short, [""])):
            if more:
                ways.append(Search(by, " ".join([first, *more]).strip()))
    else:
        if book.series:
            ways.append(Search("series and part", " ".join(
                [book.series, book.part, *_people(book.author)[:1]]).replace("  ", " ")))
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


def score(found, book):
    """How well a result fits, from 0 to 1. Only what both sides know counts."""
    value = {name: found.values.get(name, "") for name in ("title", "author", "narrator", "part")}
    title, parts = _title(book), []         # (points, weight)
    if title and value["title"]:
        parts.append((max(_alike(title, value["title"]),
                          0.9 * _alike(_short(title), _short(value["title"]))), 3))
    # Some files have the author and the narrator the wrong way round.
    people = [[(_same_people(ours, value[name]), weight) for ours, name, weight in
               ((one, "author", 2), (other, "narrator", 1.5)) if ours and value[name]]
              for one, other in ((book.author, book.narrator), (book.narrator, book.author))]
    if people[0]:
        parts += max(people, key=lambda pairs: sum(p * w for p, w in pairs))
    difference = length_difference(found, book)
    if difference is not None:
        parts.append((min(1, max(0, (0.2 - abs(difference)) / 0.15)), 2))
    ours, theirs = book.part or _volume(title), value["part"] or _volume(value["title"])
    other_volume = False
    if ours and theirs:
        other_volume = ours.lstrip("0") != theirs.lstrip("0")
        parts.append((not other_volume, 1.5))
    weight = sum(weight for _, weight in parts)
    total = sum(points * weight for points, weight in parts) / weight if weight else 0
    return total * (0.6 if other_volume else 1)


def is_clear(results, book):
    """Whether the first result is much more likely than the others."""
    points = [score(result, book) for result in results[:2]]
    return bool(points) and points[0] >= 0.8 and (len(points) == 1 or points[0] - points[1] >= 0.1)


# ---------------------------------------------------------------- searching

def search(way, region, book=None, stopped=None):
    """The books that one search finds, the best one first."""
    stopped = stopped or threading.Event()
    if way.exact == "asin":
        # Every store has its own numbers, so look in the others too.
        first = [book.tag("AUDIBLE_LOCALE").strip().lower()] if book else []
        for place in dict.fromkeys([*first, region, *REGIONS]):
            if place in REGIONS and (data := _ask(f"/books/{way.text}", stopped, region=place)):
                return [_found(data, place)]
        return []
    data = _ask("/books/search", stopped, q=way.text, region=region) or []
    results = [_found(item, region) for item in data if isinstance(item, dict)]
    if way.exact == "isbn":
        results = [r for r in results if r.values.get("ISBN") == way.text]
    return sorted(results, key=lambda r: score(r, book), reverse=True) if book else results


def find(book, region, stopped=None):
    """Try every way until one finds something. Returns it with the results."""
    for way in searches(book):
        if results := search(way, region, book, stopped):
            return way, results
    return None, []


def typed(text):
    """The search for what somebody typed: an ASIN, an ISBN or any words."""
    text = text.strip()
    if ASIN.fullmatch(text.upper()):
        return Search("ASIN", text.upper(), "asin")
    if ISBN.fullmatch(isbn := re.sub(r"[\s-]", "", text).upper()):
        return Search("ISBN", isbn, "isbn")
    return Search("your text", text)
