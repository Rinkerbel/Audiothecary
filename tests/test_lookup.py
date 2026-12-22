"""Tests for the online lookup. They talk to a small server on this computer, never to Audnexus."""

import json
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))

import lookup
from engine import Book
from lookup import LookupFailed, Search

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
            running.asked.append((urlsplit(self.path).path, parse_qs(urlsplit(self.path).query),
                                  dict(self.headers)))
            code, headers, body = running.answers.pop(0)
            self.send_response(code)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

        def log_message(self, *_):
            pass

    running = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    running.asked, running.answers = [], []
    monkeypatch.setattr(lookup, "_answers", {})
    threading.Thread(target=running.serve_forever, daemon=True).start()
    monkeypatch.setattr(lookup, "ADDRESS", f"http://127.0.0.1:{running.server_port}")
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
    book.set_chapter_names(names)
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
    chapters = lookup.chapters(found, with_chapters([0, 60, 120], ours))
    assert chapters.names == (names if offered else [])
    assert chapters.suggested == suggested and note in chapters.note
    assert bool(note) == bool(chapters.note)
    assert server.asked[0][:2] == ("/books/x/chapters", {"region": ["us"]})


def test_numbered_chapters_are_not_offered(server):
    server.answers = [(200, {}, audnexus_chapters([0, 60], ["Opening Credits", "Chapter 1"])),
                      (404, {}, {})]
    book = with_chapters([0, 60], ["a", "b"])
    assert "numbered" in lookup.chapters(result(), book).note
    other = lookup.Found("y", "us")
    assert "no chapters for this" in lookup.chapters(other, book).note
    assert "has no chapters" in lookup.chapters(result(), make_book(title="x")).note


def test_generic_names():
    generic = ["", "1", "001", "Chapter 12", "Track_03", "Chapter Twenty-One", "Kapitel 4", "IV.",
               "Capítulo 7", "第3章", "chapter nineteen"]
    real = ["Prologue", "Chapter 1: The Road", "Mild", "One Day", "The 13th", "Part of the World"]
    assert [n for n in generic if not lookup._is_generic(n)] == []
    assert [n for n in real if lookup._is_generic(n)] == []


def ways(name="x.m4b", **tags):
    return [(w.by, w.text) for w in lookup.searches(make_book(name, **tags))]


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
                part="2")[-2:] == [("shorter title and author", "Some Tale A B"),
                                   ("shorter title", "Some Tale")]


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
    [found] = lookup.search(Search("ASIN", "B0099RKI5W", "asin"), "uk")
    assert server.asked[0][:2] == ("/books/B0099RKI5W", {"region": ["uk"]})
    assert found.values == {
        "title": "The Hobbit", "author": "J.R.R. Tolkien", "narrator": "Rob Inglis, Second Reader",
        "series": "The Lord of the Rings", "part": "0.5",
        "GENRE": "Fantasy, Epic", "DATE": "2012-10-09",
        "PUBLISHER": "Recorded Books", "LANGUAGE": "English", "ASIN": "B0099RKI5W",
        "DESCRIPTION": "One & two\nThree\nfour", "ISBN": "9781470337582"}
    assert (found.minutes, found.abridged, found.region) == (664, False, "uk")


def test_next_way_if_nothing_is_found(server):
    server.answers = [*[(404, {}, {})] * 10, (200, {}, [SHORT]), (200, {}, [SHORT, HOBBIT])]
    book = make_book(ASIN="B0099RKI5W", ISBN="9781470337582", title="The Hobbit", author="Tolkien",
                     AUDIBLE_LOCALE="de")
    way, results = lookup.find(book, "us")
    assert way.by == "title and author"
    regions = [query["region"][0] for _, query, _ in server.asked[:10]]
    assert regions[:3] == ["de", "us", "uk"] and set(regions) == set(lookup.REGIONS)
    assert [r.asin for r in results] == ["B0099RKI5W", "B000000001"]     # the length fits better
    assert server.asked[-1][1] == {"q": ["The Hobbit Tolkien"], "region": ["us"]}


def test_nothing_personal_is_sent(server):
    server.answers = [(200, {}, [])]
    lookup.search(Search("text", "The Hobbit"), "us", make_book(r"C:\Users\Somebody\x.m4b"))
    path, query, headers = server.asked[0]
    assert set(query) == {"q", "region"} and headers["User-Agent"] == "Mozilla/5.0"
    assert "Somebody" not in str(server.asked)


def test_waits_when_asked_to(server, monkeypatch):
    server.answers = [(429, {"Retry-After": "1"}, {}), (200, {}, HOBBIT)]
    assert lookup.search(Search("ASIN", "B0099RKI5W", "asin"), "us")
    server.answers = [(429, {"Retry-After": "600"}, {})]
    with pytest.raises(LookupFailed, match="too many requests"):
        lookup.search(Search("text", "x"), "us")
    assert len(server.asked) == 3


@pytest.mark.parametrize("answer, message", [
    ((503, {}, {}), "error 503"), ((400, {}, {}), "error 400"),
    ((200, {}, b"<html>"), "cannot be read")])
def test_problems(server, monkeypatch, answer, message):
    monkeypatch.setattr(lookup, "TRIES", 1)
    server.answers = [answer]
    with pytest.raises(LookupFailed, match=message):
        lookup.search(Search("text", "x"), "us")


def test_offline(monkeypatch):
    monkeypatch.setattr(lookup, "TRIES", 1)
    monkeypatch.setattr(lookup, "ADDRESS", "http://127.0.0.1:9")
    with pytest.raises(LookupFailed, match="internet connection"):
        lookup.search(Search("text", "x"), "us")


def test_stop(server):
    stopped = threading.Event()
    stopped.set()
    with pytest.raises(lookup.Stopped):
        lookup.search(Search("text", "x"), "us", stopped=stopped)
    assert not server.asked


def test_timeout(server, monkeypatch):
    monkeypatch.setattr(lookup, "TRIES", 1)
    monkeypatch.setattr(lookup, "TIMEOUT", 0.2)
    silent = socket.create_server(("127.0.0.1", 0))
    monkeypatch.setattr(lookup, "ADDRESS", f"http://127.0.0.1:{silent.getsockname()[1]}")
    with pytest.raises(LookupFailed, match="in time"):
        lookup.search(Search("text", "x"), "us")
    silent.close()


def test_answers_are_kept(server):
    server.answers = [(200, {}, [HOBBIT])]
    for _ in range(2):
        assert len(lookup.search(Search("text", "The Hobbit"), "us")) == 1
    assert len(server.asked) == 1


def test_typed_text():
    assert lookup.typed(" b0099rki5w ") == Search("ASIN", "B0099RKI5W", "asin")
    assert lookup.typed("978-1-4703-3758-2") == Search("ISBN", "9781470337582", "isbn")
    assert lookup.typed("The Hobbit").exact == ""


def result(minutes=0, **values):
    return lookup.Found("x", "us", minutes, values=values)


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


def test_covers_only_from_amazon():
    assert lookup.download_cover(lookup.Found("x", "us", cover="http://example.test/1.jpg")) is None
