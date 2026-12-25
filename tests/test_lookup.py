"""Tests for the online lookup. They talk to a server on this computer, not to the real sites."""

import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))

from converter.audio.engine import Book
from converter.online import lookup, source_files
from converter.online.lookup import LookupFailed, Search
from sources import audnexus, sevenseas, yenpress

AUDNEXUS = audnexus.source
DEFAULTS = [AUDNEXUS, yenpress.source, sevenseas.source]

HOBBIT = {
    "asin": "B0099RKI5W", "title": "The Hobbit", "isbn": "9781470337582", "language": "english",
    "authors": [{"name": "J.R.R. Tolkien"}, {"name": "Some One - translator"},
                {"name": "A — Other"}],
    "narrators": [{"name": "Rob Inglis"}, {"name": "Second Reader"}], "runtimeLengthMin": 664,
    "publisherName": "Recorded Books", "releaseDate": "2012-10-09T00:00:00.000Z",
    "genres": [{"name": "Fantasy", "type": "genre"}, {"name": "Epic", "type": "tag"}],
    "seriesPrimary": {"name": "The Lord of the Rings", "position": "0.5"},
    "summary": "<p>One &amp; <b>two</b></p><p>Three<br />four</p>", "formatType": "unabridged",
    "image": "https://m.media-amazon.com/images/I/1.jpg"}
SHORT = {**HOBBIT, "asin": "B000000001", "runtimeLengthMin": 222, "isbn": "9780000000002",
         "narrators": [{"name": "Cast"}], "formatType": "abridged", "seriesPrimary": None}


@pytest.fixture
def server(monkeypatch):
    """answers is a list of (code, headers, body), and asked the requests that came in."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            waiting = running.answers[0][2] if running.answers else None
            if self.path.split("?")[0].endswith("/chapters") and not isinstance(waiting, dict):
                # The test is not about chapters, and this answer is for the next question.
                self.send_error(404)
                return
            if self.path.split("?")[0].endswith("/media") and "source_url" not in str(waiting):
                self.send_response(200)         # nor is it about the covers of Seven Seas
                self.end_headers()
                self.wfile.write(b"[]")
                return
            running.asked.append((urlsplit(self.path).path, parse_qs(urlsplit(self.path).query),
                                  dict(self.headers)))
            code, headers, body = running.answers.pop(0)
            self.send_response(code)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

        def do_POST(self):
            running.sent.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.do_GET()

        def log_message(self, *_):
            pass

    running = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    running.asked, running.answers, running.sent = [], [], []
    monkeypatch.setattr(lookup, "_answers", {})
    threading.Thread(target=running.serve_forever, daemon=True).start()
    monkeypatch.setattr(lookup, "_paces", {})
    running.address = f"http://127.0.0.1:{running.server_port}"
    monkeypatch.setattr(audnexus, "ADDRESS", running.address)
    for module in (yenpress, sevenseas):
        monkeypatch.setattr(module, "SITE", running.address)
    monkeypatch.setattr(yenpress, "SEARCH", running.address)
    for source in DEFAULTS:
        monkeypatch.setattr(source, "hosts", (running.address,), raising=False)
        monkeypatch.setattr(source, "pause", 0, raising=False)
    yield running
    running.shutdown()
    running.server_close()


def make_book(name="x.m4b", duration=664 * 60, **tags):
    book = Book(Path(name), duration=duration)
    for tag, text in tags.items():
        book.set(tag, text)
    return book


def with_chapters(starts, names):
    book = make_book(title="The Hobbit", author="J.R.R. Tolkien")
    book.file_chapters = list(zip(starts, names))
    book.set_chapters(book.file_chapters)
    return book


def audnexus_chapters(starts, names, **more):
    return {"brandIntroDurationMs": 3970, "isAccurate": True, **more, "chapters": [
        {"startOffsetMs": int(s * 1000), "title": n} for s, n in zip(starts, names)]}


@pytest.mark.parametrize("theirs, ours, more, offered, suggested, note", [
    ([0, 60, 120], ["Chapter 1", "002", "Track 3"], {}, True, True, ""),
    ([0, 64, 124], ["", "Chapter Two", "III"], {}, True, True, ""),             # Audible's intro
    ([0, 60, 120], ["Chapter 1", "A name", "3"], {}, True, False, ""),
    ([0, 60, 120], ["1", "2", "3"], {"isAccurate": False}, True, False, "inaccurate"),
    ([0, 60, 130], ["1", "2", "3"], {}, False, False, "other times"),
    ([0, 90, 150], ["1", "2", "3"], {}, False, False, "other times"),
    ([0, 60, 120], ["Prologue", "The Road", "End"], {}, False, False, "already"),
    ([0, 60, 120], ["1", "2"], {}, False, False, "3 chapters, and this book has 2")])
def test_chapter_names(server, theirs, ours, more, offered, suggested, note):
    names = ["Prologue", "The Road", "End"]
    server.answers = [(200, {}, audnexus_chapters(theirs, names, **more))]
    found = result(664, title="The Hobbit", author="J.R.R. Tolkien")
    chapters = lookup.chapters(AUDNEXUS, found, with_chapters([0, 60, 120], ours))
    assert chapters.names == (names if offered else [])
    assert chapters.suggested == suggested and note in chapters.note
    assert bool(note) == bool(chapters.note)
    assert server.asked[0][:2] == ("/books/x/chapters", {"region": ["us"]})


def test_numbered_chapters_are_not_offered(server):
    server.answers = [(200, {}, audnexus_chapters([0, 60], ["Opening Credits", "Chapter 1"])),
                      (404, {}, {})]
    book = with_chapters([0, 60], ["a", "b"])
    assert "numbered" in lookup.chapters(AUDNEXUS, result(), book).note
    other = lookup.Found("y", "us")
    assert "no chapters for this" in lookup.chapters(AUDNEXUS, other, book).note
    assert "book has no chapters" in lookup.chapters(AUDNEXUS, result(), make_book(title="x")).note


def test_generic_names():
    generic = ["", "1", "001", "Chapter 12", "Track_03", "Chapter Twenty-One", "Kapitel 4", "IV.",
               "Capítulo 7", "第3章", "chapter nineteen"]
    real = ["Prologue", "Chapter 1: The Road", "Mild", "One Day", "The 13th", "Part of the World"]
    assert [n for n in generic if not lookup._is_generic(n)] == []
    assert [n for n in real if lookup._is_generic(n)] == []


def ways(name="x.m4b", **tags):
    return [(w.by, w.text) for w in lookup.searches(make_book(name, **tags), AUDNEXUS)]


def test_ways_to_search():
    assert ways(ASIN="B0099RKI5W", ISBN="978-1-4703-3758-2", title="The Hobbit (Unabridged)",
                author="J.R.R. Tolkien, Other", narrator="Rob Inglis", series="Rings",
                part="0.5") == [
        ("ASIN", "B0099RKI5W"), ("ISBN", "9781470337582"),
        ("title and author", "The Hobbit J.R.R. Tolkien"),
        ("title and series", "The Hobbit Rings 0.5"),
        ("title and narrator", "The Hobbit Rob Inglis"), ("title", "The Hobbit")]


def test_shorter_title_comes_last():
    assert ways(title="Some Tale, Vol. 2: The Return", author="A B", series="Some Tale",
                part="2")[-4:] == [
        ("title without volume, and author", "Some Tale : The Return A B"),
        ("title without volume", "Some Tale : The Return"),
        ("shorter title and author", "Some Tale A B"), ("shorter title", "Some Tale")]


def test_ways_without_tags():
    assert ways("The_Hobbit [B0099RKI5W] {Rob Inglis}.m4b") == [
        ("ASIN", "B0099RKI5W"), ("file name", "The Hobbit")]
    assert ways("The Hobbit [B0099RKI5W]/01 - J.R.R. Tolkien - The Hobbit.m4b") == [
        ("ASIN", "B0099RKI5W"), ("file name", "J.R.R. Tolkien The Hobbit")]
    assert ways("Track 1.m4b", series="Rings", part="2", author="A B")[0] == (
        "series and part", "Rings 2 A B")
    # Ordinary words of ten letters and plain numbers in a file name are no ASIN.
    assert ways("Background 1705009050.m4b") == [("file name", "Background 1705009050")]
    assert ways(ASIN="1705009050")[0] == ("ASIN", "1705009050")


def test_values(server):
    server.answers = [(200, {}, HOBBIT)]
    [found] = lookup.search(AUDNEXUS, Search("ASIN", "B0099RKI5W", "asin"), "uk")
    assert server.asked[0][:2] == ("/books/B0099RKI5W", {"region": ["uk"]})
    assert found.values == {
        "title": "The Hobbit", "author": "J.R.R. Tolkien", "narrator": "Rob Inglis, Second Reader",
        "series": "The Lord of the Rings", "part": "0.5",
        "GENRE": "Fantasy; Epic", "DATE": "2012-10-09",
        "PUBLISHER": "Recorded Books", "LANGUAGE": "English", "ASIN": "B0099RKI5W",
        "DESCRIPTION": "One & two\nThree\nfour", "ISBN": "9781470337582"}
    assert (found.minutes, found.abridged, found.region) == (664, False, "uk")


def test_next_way_if_nothing_is_found(server):
    server.answers = [*[(404, {}, {})] * 10, (200, {}, [SHORT]), (200, {}, [SHORT, HOBBIT])]
    book = make_book(ASIN="B0099RKI5W", ISBN="9781470337582", title="The Hobbit", author="Tolkien",
                     AUDIBLE_LOCALE="de")
    way, results = lookup.find(AUDNEXUS, book, "us")
    assert way.by == "title and author"
    regions = [query["region"][0] for _, query, _ in server.asked[:10]]
    assert regions[:3] == ["de", "us", "uk"] and set(regions) == set(AUDNEXUS.regions)
    assert [r.key for r in results] == ["B0099RKI5W", "B000000001"]     # the length fits better
    assert server.asked[-1][1] == {"q": ["The Hobbit Tolkien"], "region": ["us"]}


def test_nothing_personal_is_sent(server):
    server.answers = [(200, {}, [])]
    book = make_book(r"C:\Users\Somebody\x.m4b")
    lookup.search(AUDNEXUS, Search("text", "The Hobbit"), "us", book)
    path, query, headers = server.asked[0]
    assert set(query) == {"q", "region"} and headers["User-Agent"] == "Mozilla/5.0"
    assert "Somebody" not in str(server.asked)


def test_waits_when_asked_to(server, monkeypatch):
    server.answers = [(429, {"Retry-After": "1"}, {}), (200, {}, HOBBIT)]
    assert lookup.search(AUDNEXUS, Search("ASIN", "B0099RKI5W", "asin"), "us")
    server.answers = [(429, {"Retry-After": "600"}, {})]
    with pytest.raises(LookupFailed, match="too many requests"):
        lookup.search(AUDNEXUS, Search("text", "x"), "us")
    assert len(server.asked) == 3


@pytest.mark.parametrize("answer, message", [
    ((503, {}, {}), "error 503"), ((400, {}, {}), "error 400"),
    ((403, {}, {}), "does not let the app"), ((202, {}, b"captcha"), "you are a person"),
    ((200, {}, b"<html>"), "cannot be read")])
def test_problems(server, monkeypatch, answer, message):
    monkeypatch.setattr(lookup, "TRIES", 1)
    server.answers = [answer]
    with pytest.raises(LookupFailed, match=message):
        lookup.search(AUDNEXUS, Search("text", "x"), "us")


def test_offline(monkeypatch):
    monkeypatch.setattr(lookup, "TRIES", 1)
    monkeypatch.setattr(audnexus, "ADDRESS", "http://127.0.0.1:9")
    monkeypatch.setattr(AUDNEXUS, "hosts", ["http://127.0.0.1:9"], raising=False)
    with pytest.raises(LookupFailed, match="internet connection"):
        lookup.search(AUDNEXUS, Search("text", "x"), "us")


def test_stop(server):
    stopped = threading.Event()
    stopped.set()
    with pytest.raises(lookup.Stopped):
        lookup.search(AUDNEXUS, Search("text", "x"), "us", stopped=stopped)
    assert not server.asked


def test_timeout(server, monkeypatch):
    monkeypatch.setattr(lookup, "TRIES", 1)
    monkeypatch.setattr(lookup, "TIMEOUT", 0.2)
    silent = socket.create_server(("127.0.0.1", 0))
    address = f"http://127.0.0.1:{silent.getsockname()[1]}"
    monkeypatch.setattr(audnexus, "ADDRESS", address)
    monkeypatch.setattr(AUDNEXUS, "hosts", [address], raising=False)
    with pytest.raises(LookupFailed, match="in time"):
        lookup.search(AUDNEXUS, Search("text", "x"), "us")
    silent.close()


def test_answers_are_kept(server):
    server.answers = [(200, {}, [HOBBIT])]
    for _ in range(2):
        assert len(lookup.search(AUDNEXUS, Search("text", "The Hobbit"), "us")) == 1
    assert len(server.asked) == 1


def test_typed_text():
    assert lookup.typed(" b0099rki5w ", AUDNEXUS) == Search("ASIN", "B0099RKI5W", "asin")
    assert lookup.typed("978-1-4703-3758-2", AUDNEXUS) == Search("ISBN", "9781470337582", "isbn")
    assert lookup.typed("The Hobbit", AUDNEXUS).exact == ""


def result(minutes=0, **values):
    return lookup.Found("x", "us", minutes=minutes, values=values)


def test_score():
    book = make_book(title="Hobbit", author="J. R. R. Tolkien", narrator="Rob Inglis",
                     series="Rings", part="1")
    good = result(660, title="The Hobbit", author="J.R.R. Tolkien", narrator="Rob Inglis",
                  part="1")
    assert lookup.score(good, book) == 1
    swapped = make_book(title="The Hobbit", author="Rob Inglis", narrator="J.R.R. Tolkien")
    assert lookup.score(good, swapped) == 1
    # Another volume is clearly worse, even if all else is the same. The title can have the number.
    assert lookup.score(result(660, **{**good.values, "part": "2"}), book) < 0.6
    tale = make_book(title="Some Tale, Vol. 2", author="A B", duration=0)
    assert lookup.score(result(title="Some Tale, Vol. 2", author="A B"), tale) > 0.95
    assert lookup.score(result(title="Some Tale, Vol. 3", author="A B"), tale) < 0.6
    # Up to five percent is the same length, twenty percent is another edition.
    lengths = [lookup.score(result(m, title="Hobbit"), make_book(title="Hobbit", duration=6000))
               for m in (100, 105, 112, 125)]
    assert lengths[0] == lengths[1] == 1 > lengths[2] > lengths[3]


def test_clear_match():
    book = make_book(title="The Hobbit", author="J.R.R. Tolkien")
    good = result(664, title="The Hobbit", author="J.R.R. Tolkien")
    other = result(222, title="The Hobbit", author="J.R.R. Tolkien")
    assert lookup.is_clear([good, other], book) and lookup.is_clear([good], book)
    assert not lookup.is_clear([good, good], book) and not lookup.is_clear([], book)
    assert not lookup.is_clear([result(title="Something else")], book)


def test_only_its_own_site(server):
    with pytest.raises(LookupFailed, match="may not ask example.test"):
        lookup.download_cover(AUDNEXUS, lookup.Found(cover="http://example.test/1.jpg"))
    server.answers = [(302, {"Location": "http://example.test/"}, {})]
    with pytest.raises(LookupFailed, match="may not ask example.test"):
        lookup.search(AUDNEXUS, Search("text", "x"), "us")
    assert lookup.download_cover(AUDNEXUS, lookup.Found()) is None


def test_requests_are_spread(monkeypatch):
    now, waited = [1000.0], []

    class Clock:
        @staticmethod
        def monotonic():
            return now[0]

    class Stopped:
        def wait(self, seconds):
            waited.append(round(seconds, 1))
            now[0] += seconds

    monkeypatch.setattr(lookup, "time", Clock)
    pace = lookup._Pace(3, 1)
    for _ in range(5):
        pace.wait(Stopped())
    assert waited == [0, 1, 1, 58, 1]


YEN_PAGE = """<a href="/genres?genre=horror" class="filter-item">Horror</a>
<p class="paragraph">Author: <span>Isuna &amp; Co</span></p><p>Read by: <span>J. Tatum</span></p>
<p>Author: <span>Isuna &amp; Co</span></p><p>Translated by: <span>Nobody</span></p>
<a href="/genres?category=x&genre=comedy" class="white-label">Comedy</a>
<a href="/genres?category=x&genre=drama" class="white-label"> Drama </a>
<img src="PICTURES/imgs/978.jpg?w=100&amp;s=a"><img data-src="PICTURES/imgs/978.jpg?w=408&amp;s=b">
<div><span class="type">Series</span> <p class="info">Spice and Wolf (audio)</p></div>
<div><span class="type">Release Date</span> <p class="info">Mar 15, 2022</p></div>
<div><span class="type">Imprint</span> <p class="info">Yen Audio</p></div>"""


def test_yen_press(server):
    source, key = yenpress.source, "search-" + "a1" * 12
    book = {name: {"raw": text} for name, text in {
        "title": "Spice and Wolf, Vol. 1", "isbn": "978", "url": "/titles/978-x", "image": "",
        "description": "One\nline.\n\nTwo."}.items()}
    server.answers = [(200, {}, f'<x key="{key}">'.encode()), (200, {}, {"results": [book]}),
                      (200, {}, YEN_PAGE.replace("PICTURES", yenpress.PICTURES).encode())]
    [found] = lookup.search(source, Search("title", "Spice"), "")
    assert server.asked[1][2]["Authorization"] == "Bearer " + key
    assert server.sent[0]["query"] == "Spice" and "books-audio" in str(server.sent[0]["filters"])
    found = lookup.details(source, found)
    assert server.asked[2][0] == "/titles/978-x"
    assert found.values == {
        "title": "Spice and Wolf, Vol. 1", "part": "1", "ISBN": "978",
        "DESCRIPTION": "One line.\n\nTwo.", "author": "Isuna & Co", "narrator": "J. Tatum",
        "series": "Spice and Wolf", "GENRE": "Comedy; Drama", "DATE": "2022-03-15",
        "PUBLISHER": "Yen Audio"}
    assert found.cover.endswith("w=408&s=b")
    assert "no chapter names" in lookup.chapters(source, found, make_book()).note


def test_yen_press_without_its_key(server):
    server.answers = [(200, {}, b"<html>")]
    with pytest.raises(LookupFailed, match="has changed"):
        lookup.search(yenpress.source, Search("title", "Spice"), "")


SEVEN_PAGE = """<div id="volume-cover"> <img src="https://x.test/c.jpg" title="x"></div>
<div id="volume-meta"> <b>Series: </b><span><a href="/s/">Some Tale (Light Novel)</a></span>
<span class="creator"><a href="/a">Hitoma I.</a></span><span class="creator"><a>Artist</a></span>
<p><b>Release Date:</b> December 3, 2026</p><p><b>Length:</b> 4 hrs 4 mins</p>
<p><strong>Narrated by:</strong> A. Reader<br /> <strong>Produced by:</strong> JM</p>
<div id="single-book-retailers"><a href="https://www.audible.com/pd/Some-Tale/B0HMW1YZFJ">"""


def catalogue(server, *names):
    """The answer of Seven Seas with the list of its audiobooks."""
    return 200, {}, [{"id": number, "link": f"{server.address}/audio_books/{number}/", "title": {"rendered": name},
                      "content": {"rendered": f"<p>About {name}</p>"}} for number, name in enumerate(names)]


def test_seven_seas(server):
    source = sevenseas.source
    pictures = [{"post": 0, "source_url": f"{server.address}/x/{name}"} for name in (
        "retailer-kobo.jpg", "some_tale_ab_12.jpg", "some_tale_ab_13_450x450.jpg")]
    server.answers = [catalogue(server, "Some Tale (Audiobook) Vol. 13"), (200, {}, pictures + [None]),
                      (200, {}, SEVEN_PAGE.encode())]
    [found] = lookup.search(source, Search("title", "Some Tale, Vol. 13"), "")
    assert server.asked[0][1] == {"per_page": ["100"], "page": ["1"], "orderby": ["title"],
                                  "order": ["asc"], "_fields": ["id,link,title,content"]}
    assert server.asked[1][1]["parent"] == ["0"]
    assert found.cover.endswith("/x/some_tale_ab_13_450x450.jpg")       # already in the list of results
    found = lookup.details(source, found)
    assert (found.minutes, found.cover) == (244, "https://x.test/c.jpg")
    assert found.values == {
        "title": "Some Tale Vol. 13", "part": "13", "author": "Hitoma I.",
        "narrator": "A. Reader", "series": "Some Tale", "DATE": "2026-12-03",
        "PUBLISHER": "Seven Seas Entertainment", "ASIN": "B0HMW1YZFJ",
        "DESCRIPTION": "About Some Tale (Audiobook) Vol. 13"}


def test_the_list_of_seven_seas(server):
    """Spelling, zeros and the order of the words do not matter, and the right volume is on top."""
    names = [f"Some Tale: {kind} Return (Audiobook) Vol. {n}" for kind in ("Redundant", "Jobless")
             for n in range(60, 0, -1)]
    names += [f"Other Book {n}" for n in range(79)] + ["86 (Audiobook) Vol. 1"]
    server.answers = [catalogue(server, *names[:100]), catalogue(server, *names[100:]),
                      (400, {}, {})]         # there is nothing after exactly 200

    def first(title, **tags):
        way, results = lookup.find(sevenseas.source, make_book(title=title, **tags), "")
        return results[0].values["title"] if results else None
    assert first("Some Tale: Jobless Return, Vol. 01", part="01", series="Some Tale") == (
        "Some Tale: Jobless Return Vol. 1")
    assert len(server.asked) == 3
    assert first("Some Tale: Jobless Return, Vol. 10") == "Some Tale: Jobless Return Vol. 10"
    assert first("Some Tale: Redundant Return 2", part="2") == "Some Tale: Redundant Return Vol. 2"
    assert first("Some Tale - Jobles Return", part="7") == "Some Tale: Jobless Return Vol. 7"
    assert first("86, Vol. 1") == "86 Vol. 1"
    # What somebody typed, also if it is only a part.
    typed = lookup.search(sevenseas.source, lookup.typed("jobl", sevenseas.source), "", make_book())
    assert len(typed) == 60 and all("Jobless" in result.values["title"] for result in typed)
    assert len(server.asked) == 3           # the list is kept


def test_seven_seas_without_the_list(server, monkeypatch):
    monkeypatch.setattr(lookup, "TRIES", 1)
    book = make_book(title="New Tale: Return, Vol. 01")
    server.answers = [catalogue(server, "Other Book"), catalogue(server),
                      catalogue(server, "New Tale: Return (Audiobook) Vol. 1")]
    way, [found] = lookup.find(sevenseas.source, book, "")
    assert found.values["title"] == "New Tale: Return Vol. 1"
    assert [asked[1].get("search") for asked in server.asked] == [
        None, ["New Tale Return Vol. 1"], ["New Tale Return"]]
    words = lambda text: list(sevenseas.source._words(Search("", text)))
    assert words("I, Robot: Tale 010 Vol. 1.5") == ["Robot Tale 10 Vol. 1.5", "Robot Tale 010"]


NEWER_PAGE = """<link rel="canonical" href="{0}/audio_books/x/"><h2 class="topper">Book<span
id="colon">:</span> Some Tale (Audiobook) Vol. 1</h2><div id="volume-cover"> <img
 src="Some%20Tale_files/cover-site.jpg" title="x"><br></div><div id="volume-meta"> <b>Series: </b><span><a
href="{0}/series/x/">Some Tale (Light Novel)</a></span><p><b>Story &amp; Art by:</b> <span
class="creator"><a href="{0}/c/">An Author</a></span></p><p><b>Release Date:</b> September 28, 2023</p>
<p><b>Length:</b> 7 hrs 18 min</p><p><b>Narrated by</b>: Some Reader<br> <b>Produced by</b>: A Studio</p>
<p style="text-align: center">▪ ▪ ▪ ▪</p><p><strong>First of all.</strong></p><p> </p><p>Then more.</p>
<audio src="Some%20Tale_files/9781470337582_some-sample_tY6k.mp3"></audio><a
href="{0}/uploads/9781470337581_x.mp3">x</a></div><div id="single-book-retailers"><a
href="https://www.amazon.com/Other/dp/B000000001/"><img src="a.png" alt="Kindle"></a> <a
href="https://www.amazon.com/Some-Tale/dp/B0CJWVFVHX/" target="_new"><img src="r.png" alt="Audible"></a></div>"""


def test_newer_pages_of_seven_seas(server, tmp_path):
    path, folder = tmp_path / "Some Tale.htm", tmp_path / "Some Tale_files"
    page = NEWER_PAGE.replace("{0}", server.address)
    path.write_text(page, encoding="utf-8")
    folder.mkdir()
    (folder / "cover-site.jpg").write_bytes(b"picture")
    found = lookup.saved_page(sevenseas.source, path.read_bytes(), path)
    assert found.values == {
        "title": "Some Tale Vol. 1", "part": "1", "author": "An Author", "narrator": "Some Reader",
        "series": "Some Tale", "DATE": "2023-09-28", "PUBLISHER": "Seven Seas Entertainment",
        "DESCRIPTION": "First of all.\n\nThen more."}      # the link of Audible goes to Amazon
    assert found.minutes == 438 and lookup.download_cover(sevenseas.source, found) == b"picture"
    assert server.asked == []
    # Only a picture that belongs to the page.
    (tmp_path / "secret.jpg").write_bytes(b"other")
    (folder / "text.txt").write_bytes(b"other")
    for name in ("missing_files/cover.jpg", "Some%20Tale_files/../secret.jpg", "secret.jpg",
                 "../secret.jpg", "Some%20Tale_files/text.txt", "/secret.jpg", "C:/secret.jpg"):
        data = page.replace("Some%20Tale_files/cover-site.jpg", name).encode()
        assert lookup.saved_page(sevenseas.source, data, path).cover == ""
    assert lookup.saved_page(sevenseas.source, path.read_bytes()).cover == ""


FACTS_OF_SEVEN = """<div id="volume-meta"> <b>Series: </b><a href="/s/">Some Tale (Light Novel)</a><p><b>Story & Art by:</b> <span
class="creator"><a>A</a></span></p><div style="display:none;">artist? NULL</div> </br><p><b>Release Date:</b> May 1, 2024</p>
<p><b>Length:</b> 3 hrs 56 mins</p><p><b>Narrated by</b>: R<br /> <b>Produced by</b>: JM</p>"""
SQUARES = '<p style="text-align: center;">&#9642; &#9642; &#9642;</p>'
LISTED = "Come back!\n\nIt has:\n\n\u2022 32 stories\n\u2022 A gallery\n\nEnjoy."


@pytest.mark.parametrize("html, text", [
    # Only the last paragraph is marked as one of the editor of the site, and the list is no paragraph at all.
    ("<p>Come back!</p><p>It <em>has</em>:</p><ul><li>32 stories</li><li>A gallery</li></ul>"
     '<p class="wp-block-paragraph">Enjoy.</p><p class="wp-block-paragraph"></p>', LISTED),
    ('<p class="wp-block-paragraph">Come\nback!</p>\n<p class="wp-block-paragraph">It has:</p>\n\n<ul class="wp-block-list">\n'
     '<li>32 stories</li>\n\n<li>A gallery</li>\n</ul><p>Enjoy.</p>', LISTED),
    # No paragraphs at all.
    ("\n\n<strong>UNREST</strong>\n\n \n\nThe dust has settled&#8217;s end.\n", "UNREST\n\nThe dust has settled\u2019s end."),
    (" <strong>UNREST</strong> The dust.", "UNREST The dust."),
    ("<h5>Head</h5><div>Never</div>", "Head"), ("", "")])
def test_descriptions_of_seven_seas(html, text):
    end = ' <audio><a href="x.mp3">x.mp3</a></audio><div style="clear: both;"></div>'
    for squares in (SQUARES, ""):
        assert sevenseas._description(FACTS_OF_SEVEN + squares + html + end) == text
    if "<div>" not in html:
        assert sevenseas._text(html) == text        # as the list of all books has it


@pytest.mark.parametrize("address, asin", [
    ("https://www.audible.com/pd/Some-Tale-Audiobook/B0DP3CQC6N", "B0DP3CQC6N"),
    ("https://www.audible.com/pd/A-Tale-Audiobook/B0F393V818?qid=1744304257", "B0F393V818"),
    ("https://www.audible.com/pd/B0CNQ9C66F/?source_code=AUDFPWS0223189MWT-BK-ACX0-375391&ref=x", "B0CNQ9C66F"),
    ("\nhttps://www.audible.com/pd/B0D9HTQYQ9/?source_code=x", "B0D9HTQYQ9"),
    ("https://www.amazon.com/Some-Tale-Light/dp/B0CJWVFVHH/", None), ("", None)])
def test_only_the_asin_of_audible(address, asin):
    """Amazon has another one for the same book, which Audible and most other sites do not know."""
    page = f'<a href="{address}" target="_blank"><img src="a.png" alt="Audible" /></a>'
    found = sevenseas.AUDIBLE.search(page)
    assert (found and found[1]) == asin


def test_a_different_subtitle_costs_more():
    book = make_book(title="Some Tale: Jobless Return, Vol. 1", duration=0)
    at = lambda title: lookup.score(result(title=title), book)
    assert at("Some Tale: Jobless Return Vol. 1") > at("Some Tale, Vol. 1") > (
        at("Some Tale: Redundant Return Vol. 1"))


def test_ways_depend_on_the_source():
    book = make_book(ASIN="B0099RKI5W", ISBN="9781470337582", title="The Hobbit", author="Tolkien")
    ways = lambda source: [w.by for w in lookup.searches(book, source)]
    assert ways(AUDNEXUS)[:3] == ["ASIN", "ISBN", "title and author"]
    assert ways(yenpress.source) == ["ISBN", "title"] and ways(sevenseas.source) == ["title"]
    assert lookup.typed("B0099RKI5W", yenpress.source).by == "your text"


def test_own_sources(tmp_path, own_modules):
    good = ("from lookup import Source\nclass A(Source):\n    name = {!r}\n    hosts = {}\n"
            "source = A()")
    for file, text in {"mine": good.format("Mine", ["https://x.test"]),
                       "broken": "x = 1\n1 / 0", "nothing": "", "spelling": "def (",
                       "host": good.format("Host", repr("https://x.test"))}.items():
        (tmp_path / f"{file}.py").write_text(text)
    log = []
    assert list(source_files.load(tmp_path, log.append)) == ["Mine"]
    log = "\n".join(log)
    assert "broken.py cannot be loaded: ZeroDivisionError" in log
    for part in ("nothing.py cannot", "spelling.py cannot", "host.py cannot", "source Mine, version 1"):
        assert part in log
    assert source_files.load(tmp_path / "missing") == {}


class Strange(lookup.Source):
    name = "Strange"
    hosts = ["https://x.test"]
    has_details = has_chapters = True

    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def search(self, way, region, web):
        self.asked.append(way)
        return self.answer

    def details(self, found, web):
        return self.answer

    def chapters(self, found, web):
        return self.answer


def test_answers_are_checked(monkeypatch):
    log = []
    monkeypatch.setattr(lookup, "log", log.append)
    monkeypatch.setattr(lookup, "_told", set())
    good = lookup.Found("k", minutes=60.4, abridged="yes", cover=5, values={
        "title": " A ", "part": 2, "GENRE": ["x"], "DESCRIPTION": "x" * 30_000, "PATH": "C:/x",
        "author": None})
    source = Strange([good, "text", good, lookup.Found(minutes="long")])
    book = make_book("secret.m4b", title="T", ISBN="978-1-4703-3758-2", series="S", part="2")
    results = lookup.search(source, Search("title", "T"), "", book)
    assert results[0] == lookup.Found("k", minutes=60, values={"title": "A", "part": "2"})
    assert len(results) == 3 and results[2].minutes == 0
    assert source.asked[0].book == lookup.Wanted("T", series="S", part="2", isbn="9781470337582",
                                                 minutes=664)
    text = "\n".join(log)
    for part in ("unknown field 'PATH'", "GENRE, because it is no text", "too long", "cover",
                 "minutes", "not a Found"):
        assert part in text
    assert text.count("PATH") == 1
    assert lookup.details(Strange("text"), results[0]) == results[0]


def test_unusable_answers():
    with pytest.raises(LookupFailed, match="cannot be used"):
        lookup.search(Strange("text"), Search("title", "T"), "")
    book = with_chapters([0, 60], ["1", "2"])
    for answer in ("text", lookup.ChapterList([0], ["a", "b"]), lookup.ChapterList([0, 1], [1, 2]),
                   lookup.ChapterList([0, float("nan")], ["a", "b"])):
        with pytest.raises(LookupFailed, match="chapters that cannot be used"):
            lookup.chapters(Strange(answer), result(), book)


def test_readme_example_works(tmp_path, own_modules):
    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    code = readme.partition("```python\n")[2].partition("```")[0]
    (tmp_path / "example.py").write_text(code, encoding="utf-8")
    log = []
    assert list(source_files.load(tmp_path, log.append)) == ["Example"], log


def test_answers_stay_on_disk(server, tmp_path, monkeypatch):
    kept = lookup.Kept
    monkeypatch.setattr(kept, "folder", tmp_path / "cache")
    server.answers = [(200, {}, {"a": 1}), (404, {}, {}), (200, {}, {"a": 2}), (200, {}, {"b": 1})]
    web, address = lookup.Web(audnexus.source), server.address

    def after_a_new_start(path, web=web):
        lookup._answers.clear()
        return web.json(address + path)

    assert after_a_new_start("/a") == after_a_new_start("/a") == {"a": 1}
    assert after_a_new_start("/none") is None and after_a_new_start("/none") is None
    assert len(server.asked) == 2
    assert after_a_new_start("/a", lookup.Web(audnexus.source, fresh=True)) == {"a": 2}
    assert after_a_new_start("/a") == {"a": 2} and len(server.asked) == 3
    for path in kept.files():               # two days later only what was found is still there
        os.utime(path, (time.time() - 2 * 86400,) * 2)
    assert after_a_new_start("/a") == {"a": 2} and len(server.asked) == 3
    assert after_a_new_start("/none") == {"b": 1}
    monkeypatch.setattr(kept, "MOST", 8)    # the oldest one has to go
    kept._make_room()
    assert len(kept.files()) == 1 and kept.size() == 8
    kept.clear()
    assert not kept.files() and not lookup._answers


def test_problems_and_keys_are_not_kept(server, tmp_path, monkeypatch):
    monkeypatch.setattr(lookup.Kept, "folder", tmp_path / "cache")
    server.answers = [(202, {}, b"captcha"), (200, {}, b"<p>search-abcdefghij0123456789xyz</p>")]
    with pytest.raises(lookup.NeedsPerson) as problem:
        lookup.Web(sevenseas.source).page(server.address + "/x")
    assert problem.value.address == server.address + "/x" and not lookup.Kept.files()
    lookup.Web(yenpress.source).page(server.address + "/y")
    assert [b"search-" in p.read_bytes() for p in lookup.Kept.files()] == [False]


def test_page_from_a_window(server, monkeypatch):
    """After a check, everything of that source comes through the window, and nothing else does."""
    seen = []

    def reader(address, stopped, is_page):
        seen.append((address, is_page('<div id="volume-meta">'), is_page("<p>Are you there?</p>")))
        return b"<p>read</p>"

    monkeypatch.setitem(lookup.readers, "Seven Seas", reader)
    assert lookup.Web(sevenseas.source).page(server.address + "/x") == "<p>read</p>"
    assert seen == [(server.address + "/x", True, False)] and not server.asked


def test_little_to_compare_is_not_certain():
    title_only = make_book(title="The Hobbit", duration=0)
    sure = make_book(title="The Hobbit", author="J. R. R. Tolkien")
    found = result(664, title="The Hobbit", author="J. R. R. Tolkien")
    assert lookup.score(found, sure) == 1 and 0.8 < lookup.score(found, title_only) < 0.95
    text = lookup.explain_score(found, title_only)
    assert "Title: 100%" in text and "little to compare" in text and "author" in text


def test_a_book_from_a_search_is_known_already(server):
    """Another search or its ASIN gives the same book without asking for it again."""
    server.answers = [(200, {}, [HOBBIT]), (200, {}, audnexus_chapters([0, 60], ["One", "Two"])),
                      (200, {}, [SHORT, HOBBIT])]
    book = with_chapters([0, 60], ["Chapter 1", "Chapter 2"])

    def by(words, exact=""):
        return lookup.search(AUDNEXUS, Search("x", words, exact), "us")

    first = by("hobbit")[0]
    lookup.chapters(AUDNEXUS, first, book)
    asked = len(server.asked)
    assert by(HOBBIT["asin"], "asin") == [first] and len(server.asked) == asked
    again = next(r for r in by("tolkien") if r.key == first.key)
    lookup.chapters(AUDNEXUS, again, book)
    assert len(server.asked) == asked + 1       # only the new search


def test_details_are_kept_by_address(server):
    server.answers = [(200, {}, b'<div id="volume-meta"><p><b>Length:</b> 2 hrs</p></div>'
                       b'<div id="single-book-retailers">')]
    found = lookup.Found(key="x", address=server.address + "/books/x/", values={"title": "X"})
    assert lookup.details(sevenseas.source, found).minutes == 120
    assert lookup.details(sevenseas.source, found).minutes == 120 and len(server.asked) == 1


def test_page_for_the_browser():
    page = lookup.browser_address
    assert page(AUDNEXUS, lookup.Found("B0099RKI5W", "uk")) == (
        "https://api.audnex.us/books/B0099RKI5W?region=uk")
    assert page(AUDNEXUS, lookup.Found("../x", "uk")) == ""
    good = "https://yenpress.com/titles/1"
    assert page(yenpress.source, lookup.Found(address=good)) == good
    for bad in ("http://yenpress.com/x", "https://yenpress.com.evil.org/x", "file:///c:/x", ""):
        assert page(yenpress.source, lookup.Found(address=bad)) == ""
