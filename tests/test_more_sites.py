"""RanobeDB, AudioSilo, Hardcover and Open Library, their settings, and several sites as one.

The answers of the first two and of Open Library are shortened real ones. Those of Hardcover follow its documentation.
"""

import re
import threading
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit

from converter.books.fields import default_fields
from converter.books import settings
from converter.online import combine, lookup, source_files
from converter.online.ask_names import Answer
from converter.online.combine import Several, same_edition
from converter.online.lookup import ChapterList, Found, LookupFailed, NameList, Search, Source
from converter.window import app
from converter.window.batch_dialog import BatchDialog, RulesTable
from converter.window.chapter_editor import ChapterEditor
from converter.window.dialogs import TagEditor
from converter.window.lookup_dialog import FROM, NEW, OLD, TICK, Choice, LookupDialog, Online
from converter.window.names_lists import PARTS
from converter.window.names_online import NamesOnline
from converter.window.source_dialog import OptionsDialog, SourcesDialog
from sources import audiosilo, hardcover, openlibrary, ranobedb
from test_app import wait, window  # noqa: F401  (a fixture)
from test_engine import cover, m4b  # noqa: F401
from test_lookup import make_book

RELEASE = {"id": 18221, "format": "audio", "lang": "en", "title": "Overlord, Vol. 1: The Undead King", "romaji": None,
           "isbn13": "9781975337490", "release_date_parsed": "2021-09-14", "duration": None,
           "image": {"filename": "32dZdjBbklrmdmTI.jpg"}}
RANOBE = {"books": [{"id": 9177}], "publishers": [
    {"name": "Yen Audio", "publisher_type": "imprint"}, {"name": "Yen Press", "publisher_type": "publisher"}]}
BOOK = {"description": "For twelve years", "id": 9177, "image": {"filename": "32dZdjBbklrmdmTI.jpg"}, "editions": [
    {"title": "Original edition", "lang": None, "staff": [
        {"role_type": "author", "name": "丸山くがね", "romaji": "Maruyama Kugane"},
        {"role_type": "artist", "name": "so-bin", "romaji": None}]},
    {"title": "Yen Press's translation", "lang": "en", "staff": [
        {"role_type": "translator", "name": "Emily Balistrieri", "romaji": None},
        {"role_type": "narrator", "name": "Chris Guerrero", "romaji": None}]}],
    "series": {"title": "Overlord", "tags": [{"name": "action", "ttype": "genre"}, {"name": "isekai", "ttype": "tag"}]}}
MARTIAN = {"id": "the-martian", "title": "The Martian", "authors": [{"name": "Andy Weir"}], "language": "en",
           "genres": ["hard-science-fiction"], "series": [{"name": "The Martian", "position": "1"}], "recordings": [
               {"id": "r-c-bray-2020", "narrators": [{"name": "R.C. Bray"}], "abridgement": "unabridged",
                "language": "en", "runtime_min": 653, "release_date": "2013-03-22", "publisher": "Podium Publishing",
                "asin": [{"region": "us", "asin": "B00B5HZGUG"}], "isbn": [],
                "cover_url": "https://m.media-amazon.com/images/I/91UTHpZNztL.jpg"},
               {"id": "wil-wheaton-2020", "narrators": [{"name": "Wil Wheaton"}], "runtime_min": 659,
                "asin": [{"region": "de", "asin": "B082BGDBHB"}, {"region": "us", "asin": "B082BHJMFF"}]}]}
CHAPTERS = {"chapters": [{"title": "Opening Credits", "start_ms": 0, "length_ms": 30514},
                         {"title": "Chapter 1", "start_ms": 30514, "length_ms": 1337},
                         {"title": "End Credits", "start_ms": 39516260, "length_ms": 52778}]}


class Answers:
    """Stands in for lookup.Web, with an answer for every address."""

    def __init__(self, **answers):
        self.answers, self.asked, self.headers = answers, [], []

    def json(self, address, **query):
        self.asked.append((address, query))
        return next((answer for end, answer in self.answers.items() if address.endswith(end.replace("__", "/"))), None)

    def post(self, address, data, headers=None):
        self.asked.append((address, data))
        self.headers.append(headers)
        return next(answer for start, answer in self.answers.items() if f"query {start}(" in data["query"])


def test_ranobedb():
    web = Answers(releases={"releases": [RELEASE]}, **{"release__18221": {"release": {**RELEASE, "image": None, **RANOBE}},
                                                       "book__9177": {"book": BOOK}})
    found, = ranobedb.source.search(Search("title", "Overlord"), "", web)
    assert web.asked[0][1]["rf"] == "audio"
    assert found.values == {"title": RELEASE["title"], "DATE": "2021-09-14", "LANGUAGE": "English",
                            "ISBN": "9781975337490"}
    full = lookup._checked(ranobedb.source, ranobedb.source.details(found, web))
    assert full.values == {**found.values, "author": "Kugane Maruyama", "narrator": "Chris Guerrero",
                           "series": "Overlord", "part": "1", "GENRE": "Action", "PUBLISHER": "Yen Audio",
                           "DESCRIPTION": "For twelve years"}
    assert full.cover == "https://images.ranobedb.org/32dZdjBbklrmdmTI.jpg"
    assert lookup.browser_address(ranobedb.source, full) == "https://ranobedb.org/release/18221"


def test_audiosilo():
    web = Answers(search={"results": [{"kind": "work", "id": "the-martian"}]},
                  **{"works__the-martian": MARTIAN, "wil-wheaton-2020__chapters": CHAPTERS,
                     "r-c-bray-2020__chapters": {"chapters": []}})
    bray, wheaton = audiosilo.source.search(Search("title", "The Martian"), "", web)
    assert bray.values == {"title": "The Martian", "author": "Andy Weir", "narrator": "R.C. Bray", "series": "The Martian",
                           "part": "1", "GENRE": "Hard Science Fiction", "DATE": "2013-03-22",
                           "PUBLISHER": "Podium Publishing", "LANGUAGE": "English", "ASIN": "B00B5HZGUG"}
    assert bray.minutes == 653 and bray.cover and wheaton.values["ASIN"] == "B082BHJMFF" and not wheaton.cover
    assert audiosilo.source.chapters(bray, web) is None
    chapters = audiosilo.source.chapters(wheaton, web)
    assert chapters.starts == [0, 30.514, 39516.26] and chapters.length == pytest.approx(39569.038)
    assert audiosilo.source.chapters(Found("../x"), web) is None


def test_hardcover():
    source = hardcover.Hardcover()
    way = Search("title", "The Martian")
    with pytest.raises(LookupFailed, match="own key"):
        source.search(way, "", Answers())
    source.set_to = {"key": "Bearer made-up"}
    document = {"id": "427", "slug": "the-martian", "title": "The Martian", "author_names": ["Andy Weir"],
                "audio_seconds": 39180, "genres": ["Science Fiction"], "isbns": ["9780553418026"],
                "featured_series": {"position": 1.0, "series": {"name": "The Martian"}},
                "image": {"url": "https://assets.hardcover.app/a.jpg"}}
    podium = {"id": 1, "book_id": 427, "title": "The Martian", "audio_seconds": 39180, "asin": "B00B5HZGUG",
              "isbn_13": "9780553418026", "publisher": {"name": "Podium"}, "language": {"language": "English"},
              "release_date": "2013-03-22", "edition_format": "Audible Audio", "contributions": [
                  {"contribution": None, "author": {"name": "Andy Weir"}},
                  {"contribution": "Narrator", "author": {"name": "R.C. Bray"}}]}
    editions = [podium, {**podium, "id": 2}, {"id": 3, "book_id": 427, "audio_seconds": 39600, "asin": "B2", "contributions": []}]
    other = {"id": 5, "title": "The Martian Chronicles", "release_date": "1950"}
    web = Answers(Search={"data": {"search": {"results": {"hits": [{"document": document}, {"document": other}]}}}},
                  Editions={"data": {"editions": editions}})
    results = [lookup._checked(source, found) for found in source.search(way, "", web)]
    assert web.headers[0] == {"Authorization": "Bearer made-up"} and "made-up" not in str(web.asked)
    assert web.asked[1][1]["variables"] == {"books": [427, 5]}
    bray, second = results              # the same edition twice is one, and a book without an audiobook is left out
    assert (bray.minutes, bray.values["part"], bray.values["series"]) == (653, "1", "The Martian")
    assert (bray.values["narrator"], bray.values["ASIN"], bray.values["author"]) == ("R.C. Bray", "B00B5HZGUG", "Andy Weir")
    assert bray.edition == "Audible Audio, Podium, 2013" and bray.cover == second.cover == document["image"]["url"]
    assert (second.minutes, second.values["ASIN"]) == (660, "B2") and "ISBN" not in second.values and not second.edition
    found, = source.search(Search("ISBN", "9780553418026", "isbn"), "", web)
    assert found.values["ASIN"] == "B00B5HZGUG"
    with pytest.raises(LookupFailed, match="not allowed"):
        source.search(way, "", Answers(Search={"errors": [{"message": "not allowed"}]}))


def edition(*names, **more):
    return {"title": "The Hobbit", "publishers": ["Mariner"], "table_of_contents": [
        name if isinstance(name, dict) else {"label": "", "title": name, "pagenum": "3"} for name in names], **more}


def test_open_library():
    web = Answers(**{"search.json": {"docs": [{"key": "/works/OL27482W", "title": "The Hobbit", "edition_count": 4}]},
                     "editions.json": {"entries": [
                         edition("Chapter 1", "II", "3"), edition("List of Illustrations", "An Unexpected Party", "Roast Mutton", "A Short Rest"),
                         edition("An Unexpected Party", "Roast Mutton", "A Short Rest"), edition("Only one"), {"title": "None"},
                         edition(*({"label": f"Chapter {n}", "title": "", "pagenum": f"00:{n:02}:05.000"} for n in range(1, 4)))]}})
    lists = lookup.book_names(type("Mine", (openlibrary.OpenLibrary,), {"names": lambda self, t, a, w: openlibrary.OpenLibrary.names(self, t, a, web)})(),
                              "The Hobbit", "Tolkien")
    assert [one.names[0] for one in lists] == ["An Unexpected Party", "Chapter 1", "Chapter 1"]
    assert lists[0].about == "The Hobbit, Mariner" and [bool(one.starts) for one in lists] == [False, False, True]
    named = openlibrary._name({"label": "Chapter 1", "title": "Bran (I)"})
    assert named == "Chapter 1: Bran (I)" and openlibrary._name({"label": "I", "title": "A Party"}) == "A Party"


# ---------------------------------------------------------------- settings

def test_the_settings_of_a_source(window, tmp_path):
    folder = window.sources
    folder.mkdir(exist_ok=True)
    source_files_folder = source_files.Path(hardcover.__file__).parent
    (folder / "hardcover.py").write_bytes((source_files_folder / "hardcover.py").read_bytes())
    window.lookup.sources = window._load_sources()
    source = window.lookup.sources["Hardcover"]
    dialog = OptionsDialog(source, window)
    edit = dialog.edits["key"]
    assert edit.echoMode() == QLineEdit.Password and edit.text() == ""
    edit.setText(" made-up ")
    assert dialog.values() == {"key": "made-up"}
    window.store.setValue(window._option_key(source, "key"), "made-up")
    assert window._load_sources()["Hardcover"].option("key") == "made-up"
    assert "made-up" not in window.log.toPlainText()

    asked = []
    states = [source_files.State("hardcover.py", "Hardcover", 1), source_files.State("x.py", "X", 1)]
    sources = SourcesDialog(window, sources=lambda: {"Hardcover": source, "X": Source()})
    sources.asks_options.connect(asked.append)
    sources.show_states(states)
    assert ["settings" in card.status.text() for card in sources.cards] == [True, False]
    sources.cards[0].options.click()
    assert asked == [states[0]]


def test_cards_of_the_sources(window, cover, monkeypatch):  # noqa: F811
    """They have the picture of the site, or a letter, and fill the width of the window."""
    asked = []

    def answer(address):
        asked.append(address)
        if "gone" in address:
            raise OSError("away")
        return cover if isinstance(cover, bytes) else cover.read_bytes()
    monkeypatch.setattr(lookup, "site_icon", answer)
    states = [source_files.State(f"{n}.py", n, 1, about="Has books.", icon=f"https://{n}.test/icon.png")
              for n in ("here", "gone", "third")]
    dialog = SourcesDialog(window)
    dialog.show_states(states)
    dialog.show_states(states)                          # they are asked for once
    wait(lambda: not dialog.cards[0].picture.picture.isNull() and not dialog.cards[2].picture.picture.isNull())
    assert dialog.cards[1].picture.picture.isNull() and len(asked) == 3
    assert dialog.cards[0].about.text() == "Has books."

    def places():
        return [dialog.grid.getItemPosition(dialog.grid.indexOf(card))[:2] for card in dialog.cards]
    dialog.show()
    dialog.resize(1000, 500)
    assert places() == [(0, 0), (0, 1), (0, 2)]
    dialog.resize(640, 500)
    assert places() == [(0, 0), (0, 1), (1, 0)] and not dialog.grab().isNull()
    dialog.reject()


def test_only_a_picture_from_an_https_address():
    assert lookup.site_icon("") is None and lookup.site_icon("http://x.test/icon.png") is None
    assert lookup.site_icon("file:///c:/icon.png") is None


# ---------------------------------------------------------------- several sites

class Site(Source):
    hosts = ("https://x.test",)

    def __init__(self, name, *results, wait=0, problem=None, chapters=None):
        super().__init__()
        self.name, self.results, self.wait, self.problem, self.theirs = name, results, wait, problem, chapters
        self.has_chapters = chapters is not None

    def search(self, way, region, web):
        if self.problem:
            raise self.problem
        web.stopped.wait(self.wait)
        return [Found(f"{self.name}{n}", minutes=minutes, values=dict(values))
                for n, (minutes, values) in enumerate(self.results)]

    def chapters(self, found, web):
        return self.theirs


TALE = {"title": "The Tale", "author": "A Writer", "narrator": "R Eader"}


def book():
    made = make_book(title="The Tale", author="A Writer", narrator="R Eader")
    made.duration = 600 * 60
    return made


def test_results_of_several_sites_become_one():
    one = Site("One", (600, {**TALE, "DATE": "2013", "PUBLISHER": "Pod", "DESCRIPTION": "Short"}),
               (300, {**TALE, "narrator": "Someone Else"}))
    two = Site("Two", (601, {**TALE, "title": "The Tale!", "DATE": "2013-03-22", "PUBLISHER": "Other", "series": "Tales",
                             "DESCRIPTION": "A longer text"}))
    three = Site("Three", (0, {"title": "The Tale", "PUBLISHER": "Other"}))
    source = Several([one, two, three])
    way, results = lookup.find(source, book(), "")
    assert way and len(results) == 2 and [site for site, _ in results[0].parts][0:1] == ["One"]
    best = results[0]
    assert best.values["DATE"] == "2013-03-22" and best.values["series"] == "Tales" and best.minutes == 600
    assert best.values["DESCRIPTION"] == "A longer text"
    assert best.values["PUBLISHER"] == "Other"          # two of three say so
    assert best.choices["PUBLISHER"][0][0] == "Other" and ("Pod", "One") in best.choices["PUBLISHER"]
    assert lookup.details(source, best, None, book()).values == best.values


def test_other_recordings_stay_apart():
    a = Found(minutes=600, values=dict(TALE))
    for minutes, more in ((600, {"narrator": "Someone Else"}), (500, {}), (600, {"title": "Another Thing"}),
                          (600, {"title": "The Tale, Vol. 2", "part": "2"})):
        ours = Found(minutes=600, values={**TALE, "part": "1"}) if "part" in more else a
        assert not same_edition(ours, Found(minutes=minutes, values={**TALE, **more}))
    assert same_edition(a, Found(minutes=0, values={"title": "Tale"}))
    assert same_edition(Found(values={"title": "X", "ASIN": "B1"}), Found(values={"title": "Y", "ASIN": "B1"}))


def test_a_site_that_fails_or_is_slow(monkeypatch):
    monkeypatch.setattr(combine, "PATIENCE", 0.3)
    good, bad = Site("Good", (600, TALE)), Site("Bad", problem=LookupFailed("Bad is broken."))
    slow = Site("Slow", (600, TALE), wait=30)
    source = Several([good, bad, slow])
    start = time.monotonic()
    _, results = lookup.find(source, book(), "")
    assert len(results) == 1 and time.monotonic() - start < 5
    assert source.problems == {"Bad": "Bad is broken.", "Slow": "Slow takes too long."}
    with pytest.raises(LookupFailed, match="No site answered"):
        lookup.find(Several([bad]), book(), "")
    stopped = threading.Event()
    stopped.set()
    with pytest.raises(lookup.Stopped):
        lookup.find(Several([slow]), book(), "", stopped)


class Shop(Site):
    """Finds a book by the number in exact, or by the words in knows."""

    def __init__(self, name, exact, knows, *results):
        super().__init__(name, *results)
        self.exact, self.knows, self.asked = exact, knows, []

    def search(self, way, region, web):
        self.asked.append(way.text)
        return super().search(way, region, web) if way.exact or way.text == self.knows else []


def test_a_number_of_one_site_finds_the_book_on_another():
    one = Site("One", (600, {**TALE, "ASIN": "B000000001"}))
    two = Shop("Two", ("asin",), "", (600, {**TALE, "title": "Another name", "ASIN": "B000000001"}))
    source = Several([one, two])
    _, results = lookup.find(source, book(), "")
    assert [site for site, _ in results[0].parts] == ["One", "Two"] and two.asked[-1] == "B000000001"
    assert source.said == {"One": (1, "title and author"), "Two": (1, "ASIN")}
    # What is not certain is not asked further.
    two.asked.clear()
    lookup.find(source, make_book(title="The Tall Tail", author="Nobody"), "")
    assert "B000000001" not in two.asked


def test_a_typed_number_finds_the_book_on_sites_without_numbers():
    shop = Shop("Shop", ("asin",), "", (600, {**TALE, "ASIN": "B000000001"}))
    words = Shop("Words", (), "The Tale A Writer", (600, TALE), (300, {**TALE, "narrator": "Someone Else"}))
    source, unknown = Several([shop, words]), make_book(title="track 01")
    results = lookup.search(source, lookup.typed("B000000001", source), "", unknown)
    assert len(results) == 1 and {site for site, _ in results[0].parts} == {"Shop", "Words"}
    assert words.asked == ["The Tale A Writer"]


def test_sources_that_are_not_ready_are_left_out():
    assert not Several([hardcover.Hardcover(), openlibrary.source]).sources


def test_chapters_come_from_the_first_site_that_has_them():
    mine = book()
    mine.chapters = [(0, "1"), (1000, "2"), (2000, "3")]
    named = ChapterList([0, 1000, 2000], ["Start", "Middle", "End"], length=36000)
    source = Several([Site("None", (600, TALE)), Site("Named", (600, TALE), chapters=named)])
    found = lookup.find(source, mine, "")[1][0]
    chapters = lookup.chapters(source, found, mine)
    assert chapters.names == ["Start", "Middle", "End"] and chapters.note.startswith("From Named.")


def test_the_window_offers_the_values_of_all_sites(window):
    sites = [Site("One", (600, {**TALE, "PUBLISHER": "Pod"})), Site("Two", (600, {**TALE, "PUBLISHER": "Other"}))]
    mine = book()
    dialog = LookupDialog([mine], default_fields(), Online(sources={s.name: s for s in sites}, source="Several sites"), window)
    wait(lambda: dialog.values.rowCount() > 0)
    assert dialog.place.itemText(0) == "Several sites" and not dialog.values.isColumnHidden(FROM)
    row = next(r for r in range(dialog.values.rowCount()) if dialog._field(r).name == "PUBLISHER")
    choices = dialog.values.item(row, FROM).data(256)
    assert [dialog.values.cellWidget(r, FROM).text() for r in range(dialog.values.rowCount())] == ["One ▾"] * 4
    dialog._choose_other(row, "Other", "Two", choices)
    assert dialog.ticked()["PUBLISHER"] == "Other" and dialog.values.cellWidget(row, FROM).text() == "Two ▾"
    dialog.place.setCurrentIndex(1)
    wait(lambda: dialog.values.rowCount() > 0 and not dialog.waiting)
    assert dialog.values.isColumnHidden(FROM) and dialog.values.item(row, NEW).text()
    dialog.reject()


def series(count=3):
    books = []
    for number in range(1, count + 1):
        books.append(make_book(f"{number}.m4b", 600 * 60, title=f"The Tale, Vol. {number}", author="A Writer", narrator="R Eader"))
    return books


class Volumes(Site):
    """Knows every volume, with values of its own."""

    def search(self, way, region, web):
        number = lookup.volume(way.text)
        return [Found(f"{self.name}{number}", minutes=600, cover=f"https://x.test/{self.name}.jpg", values={
            **TALE, "title": f"The Tale, Vol. {number}", "part": number, "PUBLISHER": f"{self.name} House", "series": self.name})]


def looking(window, books, *sites, **more):
    online = Online(sources={s.name: s for s in sites}, source="Several sites")
    dialog = LookupDialog(books, default_fields(), online, window, **more)
    dialog.show()
    ready(dialog)
    return dialog


def ready(dialog):
    wait(lambda: not dialog.searching and dialog.values.rowCount() > 0 and not dialog.waiting)


def found_in(dialog, name):
    row = next(r for r in range(dialog.values.rowCount()) if dialog._field(r).name == name)
    return row, dialog.values.item(row, NEW).text(), dialog.values.cellWidget(row, FROM).text()


@pytest.fixture
def no_pictures(monkeypatch):
    asked = []
    monkeypatch.setattr(lookup, "download_cover",
                        lambda source, found, stopped=None, small=False: asked.append(found.cover) if not small else None)
    return asked


def test_the_chosen_site_is_remembered_for_the_next_book(window, no_pictures):
    dialog = looking(window, series(), Volumes("One"), Volumes("Two"))
    assert dialog.found.isColumnHidden(7) is False and dialog.found.item(0, 7).text() == "One, Two"
    assert "One: 1 by title and author, Two: 1 by title" in dialog.status.text()
    row, text, site = found_in(dialog, "PUBLISHER")
    assert (text, site) == ("One House", "One ▾")
    dialog._choose_other(row, "Two House", "Two", dialog.values.item(row, FROM).data(256))
    dialog.go_to(1)
    ready(dialog)
    assert found_in(dialog, "PUBLISHER")[1:] == ("Two House", "Two ▾") and found_in(dialog, "series")[1] == "One"
    # Another one for this book only, which is still there after going back and forth.
    row = found_in(dialog, "series")[0]
    dialog._choose_other(row, "Two", "Two", dialog.values.item(row, FROM).data(256))
    dialog.go_to(0)
    ready(dialog)
    assert found_in(dialog, "series")[1:] == ("One", "One ▾")       # as it was left
    dialog.go_to(1)
    ready(dialog)
    assert found_in(dialog, "series")[1:] == ("Two", "Two ▾")
    assert dialog.forget.text() == "Forget 2 other choices"
    dialog.forget.click()
    assert found_in(dialog, "PUBLISHER")[1] == "One House" and not dialog.online.taste.fields
    # Everything from one site, also the cover.
    dialog.prefer.setCurrentIndex(dialog.prefer.findData("Two"))
    dialog._prefer("Two")
    assert found_in(dialog, "PUBLISHER")[1] == "Two House" and found_in(dialog, "series")[1] == "Two"
    assert dialog.cover_from.currentData() == "Two"
    wait(lambda: no_pictures and no_pictures[-1] == "https://x.test/Two.jpg")
    dialog.go_to(2)
    ready(dialog)
    assert found_in(dialog, "PUBLISHER")[1] == "Two House" and dialog.prefer.currentData() == "Two"
    dialog.reject()


def test_the_asin_of_audible_counts():
    amazon, audible = Site("Shop", (600, {**TALE, "ASIN": "B000AMAZON"})), Site("Store", (600, {**TALE, "ASIN": "B0000SOUND"}))
    audible.exact = ("asin",)
    found, = lookup.find(Several([amazon, audible]), book(), "")[1]
    assert found.values["ASIN"] == "B0000SOUND" and ("B000AMAZON", "Shop") in found.choices["ASIN"]


def test_a_long_text_in_its_row(window, no_pictures, monkeypatch):
    long = {**TALE, "DESCRIPTION": "Quite a long text. " * 60}
    mine, points = book(), []
    mine.set("DESCRIPTION", "The text that the book has now. " * 60)
    dialog = looking(window, [mine], Site("One", (600, long)), Site("Two", (600, long)))
    row = found_in(dialog, "DESCRIPTION")[0]
    button, text = dialog.values.cellWidget(row, FROM), dialog.values.cellWidget(row, OLD)
    monkeypatch.setattr("converter.window.widgets.open_menu", lambda menu, point: points.append(point))
    button.click()
    # The menu opens at the button, not below the whole text.
    assert points == [button.mapToGlobal(button.rect().bottomLeft())] and button.height() < dialog.values.rowHeight(row) / 2
    # The text of the cell below is not seen, also not beside the scroll bar.
    before = dialog.values.viewport().grab(text.geometry()).toImage()
    dialog.values.item(row, OLD).setText("")
    assert text.verticalScrollBar().isVisible() and dialog.values.viewport().grab(text.geometry()).toImage() == before
    dialog.reject()


def test_going_on_from_a_single_book(window, no_pictures):
    books = series()
    dialog = looking(window, books[1:2], Volumes("One"), Volumes("Two"), around=(books, 1))
    assert dialog.heading.text().startswith("Book 2 of 3: The Tale, Vol. 2") and dialog.at_once.isHidden()
    assert dialog.back.isEnabled() and dialog.next.isEnabled() and dialog.finish.isEnabled()
    dialog.next.click()
    ready(dialog)
    assert dialog.at == 2 and not dialog.next.isEnabled() and dialog.finish.isEnabled()
    dialog.back.click()
    dialog.back.click()
    ready(dialog)
    dialog.finish.click()                  # this is all
    assert dialog.result() and sorted(dialog.chosen) == [0, 1]


def test_other_books_from_the_tag_editor(window, monkeypatch):
    books, saved = series(), []
    editor = TagEditor([books[1]], window, in_list=books, lookup=Online(sources={"One": Site("One")}))
    editor.saved.connect(lambda those: saved.extend(those))

    def run(self):
        self.chosen = {1: Choice({"PUBLISHER": "Mine"}), 2: Choice({"PUBLISHER": "Next"})}
        return True
    monkeypatch.setattr(LookupDialog, "exec", run)
    monkeypatch.setattr(LookupDialog, "_start", lambda *_: None)
    editor.look_up()
    assert saved == [books[2]] and books[2].get("PUBLISHER") == "Next" and not books[1].get("PUBLISHER")
    assert editor.fields["PUBLISHER"].text() == "Mine" and "1 book besides this one" in editor.note.text()
    editor.reject()


@pytest.mark.parametrize("own, chosen", [
    ([(0, "1"), (1000, "2"), (2000, "3")], (["1", "Middle", "3"], None)),
    ([], (["Middle", "End"], [0, 2000]))])
def test_only_some_of_the_chapters(window, no_pictures, own, chosen):
    """Those of a book keep their names without a tick. For a book without chapters, they are left out."""
    mine = book()
    mine.set_chapters(own)
    named = ChapterList([0, 1000, 2000], ["Start", "Middle", "End"], length=36000)
    dialog = looking(window, [mine], Site("One", (600, TALE), chapters=named), Site("Two", (600, TALE)))
    assert dialog.names_table.rowCount() == 3 and dialog.chapters.isChecked()
    dialog.all_names.click()
    assert not dialog.chapters.isChecked()
    dialog.names_table.item(1, TICK).setCheckState(Qt.Checked)
    if not own:
        dialog.names_table.item(2, TICK).setCheckState(Qt.Checked)
    assert dialog.chapters.isChecked() and dialog.all_names.checkState() == Qt.PartiallyChecked
    dialog.finish.click()
    assert (dialog.chosen[0].chapters, dialog.chosen[0].starts) == chosen
    dialog.chosen[0].use_chapters(mine)
    assert mine.chapter_names == chosen[0]


def test_all_books(window):
    clear, unclear, nothing = book(), make_book(title="The Tall Tail", author="Nobody"), make_book(title="")
    clear.set("narrator", "")
    nothing.path = nothing.path.with_name(".m4b")
    site = Site("One", (600, {**TALE, "PUBLISHER": "Pod"}))
    dialog = BatchDialog([clear, unclear], default_fields(), site, "", window)
    wait(lambda: not dialog.stop_button.isEnabled())
    taken = dialog.taken()
    assert list(taken) == [0] and taken[0][0] == {"narrator": "R Eader", "PUBLISHER": "Pod"}
    assert dialog.bar.value() == 2 and not dialog.bar.isVisibleTo(dialog)
    dialog.reject()


def test_all_books_from_the_lookup(window, monkeypatch):
    books = [book(), book()]
    site = Site("One", (600, {**TALE, "PUBLISHER": "Pod"}))
    dialog = LookupDialog(books, default_fields(), Online(sources={"One": site}, source="One"), window)

    def run(self):
        wait(lambda: not self.stop_button.isEnabled())
        return True
    monkeypatch.setattr(BatchDialog, "exec", run)
    dialog.at_once.click()
    assert [choice.values for choice in dialog.chosen.values()] == [{"PUBLISHER": "Pod"}] * 2 and dialog.result()


def batch(window, books, *sites, **more):
    dialog = BatchDialog(books, default_fields(), Several(sites), "", window, **more)
    wait(lambda: not dialog.running)
    return dialog


def choose(box, data):
    box.setCurrentIndex(box.findData(data))
    box.activated.emit(box.currentIndex())


def test_rules_for_all_books(window, no_pictures, cover):  # noqa: F811
    books, rules, taste = series(), {}, combine.Taste()
    books[1].set("PUBLISHER", "Mine")
    dialog = batch(window, books, Volumes("One"), Volumes("Two"), rules=rules, taste=taste)
    table, row_of = dialog.rules_table, lambda name: dialog.rules_table.names.index(name)
    publisher = lambda: [offer.values.get("PUBLISHER") for _, offer in sorted(dialog.offers.items())]
    assert publisher() == ["One House", None, "One House"] and "Only empty" in dialog.note.text()
    # Nothing is asked again for another choice.
    choose(table.when[row_of("PUBLISHER")], "always")
    assert publisher() == ["One House"] * 3 and "Replaces what is there: Publisher." == dialog.note.text()
    assert table.when[0].currentIndex() == -1           # not the same for all
    choose(table.where[row_of("PUBLISHER")], "Two")
    assert publisher() == ["Two House"] * 3 and taste.fields == {"PUBLISHER": "Two"}
    dialog.table.selectRow(1)
    lines = [[dialog.changes.item(row, column).text() for column in range(4)] for row in range(dialog.changes.rowCount())]
    assert [dialog.changes.horizontalHeaderItem(column).text() for column in (4, 5)] == ["One", "Two"]
    said = {dialog.changes.item(row, 0).text(): [dialog.changes.item(row, column) for column in (4, 5)]
            for row in range(dialog.changes.rowCount())}
    assert [item.text() for item in said["Publisher"]] == ["One House", "Two House"]
    assert [item.font().bold() for item in said["Publisher"]] == [False, True] and "10 h" in said["Match"][0].text()
    assert ["Publisher", "Mine", "Two House", "Two"] in lines and ["Cover", "", "New cover", "One"] in lines
    # A tick that the user took away stays away.
    dialog.table.item(0, 0).setCheckState(Qt.Unchecked)
    choose(table.when[row_of("PUBLISHER")], "never")
    assert publisher() == [None] * 3 and list(dialog.taken()) == [1, 2]
    choose(table.when[0], "never")
    assert not dialog.taken() and not dialog.box.button(dialog.box.StandardButton.Ok).isEnabled()
    choose(table.when[row_of("cover")], "empty")
    choose(table.where[0], "Two")
    assert taste.fields == {"PUBLISHER": "Two"} and taste.site == "Two" and rules["PUBLISHER"] == "never"
    # Only the covers that are used are loaded, and only at the end.
    before = len(no_pictures)
    dialog.accept()
    wait(lambda: dialog.result())
    assert no_pictures[before:] == ["https://x.test/Two.jpg"] * 2
    dialog._use_usual()
    assert not rules and not taste.site


def test_all_fields_from_one_site_leaves_the_others_alone(window, no_pictures):
    taste = combine.Taste("", {"PUBLISHER": "Two"})
    dialog = batch(window, series(), Volumes("One"), Volumes("Two"), taste=taste)
    choose(dialog.rules_table.where[0], "One")
    assert taste == combine.Taste("One", {"PUBLISHER": "Two"})
    assert dialog.rules_table.where[dialog.rules_table.names.index("PUBLISHER")].currentText() == "Two"
    dialog.reject()


def test_only_sites_that_have_a_field(window):
    """A list only has the sites that say they can fill it. One that does not say anything can have everything."""
    some, other = Site("Some", chapters=[]), Site("Other")
    some.gives = ("title", "cover")
    table = RulesTable(default_fields(), {}, combine.Taste(), {"Some": some, "Other": other})
    offered = lambda name: [box.itemText(n) for box in [table.where[table.names.index(name)]] for n in range(1, box.count())]
    assert offered(None) == offered("title") == offered("cover") == ["Some", "Other"]
    assert offered("author") == ["Other"] and offered("chapters") == ["Some"]
    other.gives = ("title",)
    table = RulesTable(default_fields(), {}, combine.Taste(), {"Some": some, "Other": other})
    box = table.where[table.names.index("author")]
    assert box.currentText() == "No site has it" and not box.isEnabled()


def test_the_sources_say_what_they_have(own_modules):  # noqa: F811
    """Everything that a source fills in is also in its list."""
    folder = source_files.Path(hardcover.__file__).parent
    source_files.forget()
    sources = {name: source for name, source in source_files.load(folder).items() if source.finds_books}
    assert len(sources) == 4
    for path in folder.glob("*.py"):
        text = path.read_text("utf-8")
        if source := sources.get(source_files.about(text.encode()).name):
            filled = {name for name in lookup.VALUES if re.search(rf'"{name}": ', text)}
            assert set(source.gives) == filled | {"cover"}, path.name


def test_covers_and_chapters_of_all_books(window, monkeypatch, cover):  # noqa: F811
    monkeypatch.setattr(lookup, "download_cover", lambda *_: cover if isinstance(cover, bytes) else cover.read_bytes())
    books = series(2)
    books[0].set_chapters([(0, "1"), (1000, "2")])
    books[1].set_chapters([(0, "Real"), (1000, "Names")])
    named = lambda *names: ChapterList([0, 1000], list(names), length=36000)
    one, two = Volumes("One", chapters=named("A", "B")), Volumes("Two", chapters=named("C", "D"))
    dialog = batch(window, books, one, two)
    names = lambda: [offer.chapters and offer.chapters.names for _, offer in sorted(dialog.offers.items())]
    assert names() == [["A", "B"], None]        # only instead of numbers
    choose(dialog.rules_table.where[-1], "Two")
    choose(dialog.rules_table.when[-1], "always")
    assert names() == [["C", "D"]] * 2
    dialog.accept()
    wait(lambda: dialog.result())
    assert [bool(cover) for _, cover, _ in dialog.taken().values()] == [True, True]


class Paper(Source):
    name, hosts, finds_books, has_names = "Paper", ("https://x.test",), False, True

    def names(self, title, author, web):
        return [NameList("Long", ["a", "b", "c"]), NameList("Right", ["One", "Two"]), "wrong"]


def test_names_of_the_printed_book(window, monkeypatch):
    mine = book()
    mine.chapters = [(0, "1"), (1000, "2")]
    dialog = NamesOnline(mine, [Paper()], window)
    wait(lambda: dialog.lists)
    assert dialog.chosen().about == "Right" and "2 chapters from Paper: Right" in dialog.editions.item(0).text()
    dialog.reject()
    editor = ChapterEditor(mine, None, [Paper(), Site("One")])

    def run(self):
        wait(lambda: self.lists)
        return True
    monkeypatch.setattr(NamesOnline, "exec", run)
    monkeypatch.setattr("converter.window.chapter_editor.NamesDialog.exec", lambda self: True)
    assert "Paper" in editor.online_button.toolTip()
    editor.online_button.click()
    assert [name for _, name in editor.chapters] == ["One", "Two"]


def test_what_ok_does_with_the_list(window, monkeypatch):
    """A list with times brings its chapters if there is nothing to lose. OK never does nothing without saying why."""
    class Timed(Paper):
        starts = [0, 1000, 2000]

        def names(self, title, author, web):
            return [NameList("Three", ["One", "Two", "Three"], self.starts)]
    ok, about = [], []

    def run(self):
        wait(lambda: self.lists)
        ok.append(self.box.button(self.box.StandardButton.Ok).isEnabled())
        about.append(self.origin.text())
        return ok[-1]
    monkeypatch.setattr(NamesOnline, "exec", run)
    monkeypatch.setattr("converter.window.chapter_editor.NamesDialog.exec", lambda self: True)

    def after(site, *names):
        editor = ChapterEditor(book(), None, [site])
        # Not those of the book itself, because the user can have changed them before looking online.
        editor.show_chapters([(500 * row, name) for row, name in enumerate(names)])
        editor.online_button.click()
        return editor
    for names in ((), ("Whole book",)):
        editor = after(Timed(), *names)
        assert editor.chapters == [(0, "One"), (1000, "Two"), (2000, "Three")] and ok[-1] and not about[-1]
    editor = after(Timed(), "1", "2")
    assert editor.chapters == [(0, "One"), (500, "Two")] and "1 title has no chapter" in about[-1]
    assert editor.note.text() == "Filled in 2 titles." and editor.untimed == [(500, "Three")]
    assert after(Timed(), "One", "Two", "Three").note.text() == "The chapters already had these titles."
    Timed.starts = []
    editor = after(Timed(), "Whole book")
    assert editor.chapters == [(0, "One")] and "without a time" in about[-1] and editor.untimed == [(0, "Two"), (0, "Three")]
    editor = after(Timed())
    assert editor.chapters == [(0, "One")] and ok[-1] and "has no times" in about[-1] and len(editor.untimed) == 2


def test_names_of_a_recording(window, monkeypatch):
    """Those of the audiobook sites are there too, and the user can choose which sites to ask."""
    monkeypatch.setattr(settings, "store", window.store)
    mine, theirs = book(), lookup.ChapterList([0, 1000], ["The Lamp", ""], length=600 * 60)
    mine.chapters = [(0, "1"), (1000, "2")]
    audio = Site("Audio", (600, TALE), (600, {**TALE, "title": "Another Thing"}), chapters=theirs)
    slow = Site("Slow", (600, TALE), wait=30, chapters=theirs)
    dialog = NamesOnline(mine, [Paper(), audio, slow], window)
    wait(lambda: len(dialog.said) == 2)
    assert "Searching Slow…" in dialog.about_sites.text() and dialog.go.text() == "Stop" and dialog.progress.isVisibleTo(dialog)
    assert dialog.which.text() == "3 of 3" and "Nothing" not in dialog.about_sites.text()
    found = next(one for one in dialog.lists if one.site == "Audio")
    assert found.names == ["The Lamp", "Chapter 2"] and found.about == "The Tale, read by R Eader, 10 h"
    assert found.starts == [0, 1000] and not found.other_times
    other = lookup.recording_names(Site("Audio", (500, TALE), chapters=lookup.ChapterList([0, 1000], ["One", "Two"], length=500 * 60)),
                                   mine.title, mine.author, mine)
    assert [(one.starts, one.other_times) for one in other] == [([], True)]
    dialog.go.click()
    assert dialog.about_sites.text().startswith("Stopped.") and not dialog.progress.isVisibleTo(dialog)
    dialog.which.boxes["Slow"].setChecked(False)
    dialog.which.boxes["Paper"].setChecked(False)
    assert not dialog.which.boxes["Audio"].isEnabled()
    dialog.which.finish()
    wait(lambda: not dialog.waiting)
    assert [one.site for one in dialog.lists] == ["Audio"] and list(dialog.said) == ["Audio"]
    dialog.reject()
    again = NamesOnline(mine, [Paper(), audio, slow], window)
    assert list(again.sites.sources) == ["Audio"]
    again.title.setText("Another Thing")        # what is typed counts, and not the tags
    again.search()
    wait(lambda: not again.waiting and again.lists)
    assert [one.about.partition(",")[0] for one in again.lists] == ["Another Thing"]
    again.reject()


def test_what_each_chapter_gets(window):
    """The titles are beside those of now, and a list that fits is easy to tell from the others."""
    class Two(Paper):
        def names(self, title, author, web):
            return [NameList("Long", ["One", "Two", "Three"]), NameList("Short", ["One"])]

    class Empty(Paper):
        name = "Empty"

        def names(self, title, author, web):
            return []
    dialog = NamesOnline(book(), [Two(), Empty()], window, now=["1", "2"])
    wait(lambda: not dialog.waiting)
    assert dialog.about_sites.text() == "Nothing at Empty."
    rows = {dialog.lists[row].about: row for row in range(2)}
    dialog.editions.setCurrentRow(rows["Long"])
    assert dialog.names.titles() == ["One", "Two", "Three"] and dialog.names.item(2, 1).text() == ""
    dialog.editions.setCurrentRow(rows["Short"])
    assert dialog.names.titles() == ["One", "2"]                    # the second one keeps its own
    assert not any(dialog.editions.item(row).data(PARTS)[3] for row in range(2))
    dialog._add(NameList("Timed", ["One", "Two"], [0, 1000], "Paper"))      # the times are shown, but not used
    assert dialog.editions.item(0).data(PARTS) == ("Paper", "Timed", "2 chapters with times", "It has as many chapters as your book")
    assert "Your chapters keep their times" in dialog.origin.text() and not dialog.with_times(dialog.lists[0])
    assert dialog.names.isColumnHidden(3)
    empty = NamesOnline(book(), [], window, now=[])
    empty._add(NameList("Timed", ["One", "Two"], [0, 1000], "Paper"))
    assert empty.editions.item(0).data(PARTS)[2:] == ("2 chapters with times", "Its times fit your book") and not empty.origin.text()
    assert not empty.names.isColumnHidden(3)
    assert [empty.names.item(row, 3).text() for row in range(2)] == ["0:00:00.000", "0:16:40.000"]
    empty._add(Answer("Pasted answer", ["One", "Two"]))
    assert empty.editions.item(0).data(PARTS)[2:] == ("2 chapters", "")
    assert empty.names.isColumnHidden(3)
    assert "because this list has no times" in empty.origin.text()
    empty._add(NameList("Other", ["One", "Two"], site="Paper", other_times=True))
    assert "the times of this list do not fit it" in empty.origin.text()
    empty._fill(empty.lists[1:])
    empty.editions.resize(500, 200)
    tip = [empty.editions.tips.text(empty.editions.model().index(row, 0)) for row in range(2)]
    assert tip == ["", "Its times fit your book"]               # not what can be read already
    empty.editions.resize(150, 200)
    empty.editions.doItemsLayout()
    assert empty.editions.tips.text(empty.editions.model().index(1, 0)).startswith("Paper, Timed")
    empty.reject()
    dialog._add(Answer("Pasted answer", ["One", "Two"]))
    assert dialog.editions.item(0).data(PARTS) == ("Pasted answer", "", "2 chapters", "It has as many chapters as your book")
    dialog.reject()


def test_titles_to_find_by_listening(window, monkeypatch):
    """Only offered if OK would leave titles out, and the listening window then has the list."""
    class Two(Paper):
        def names(self, title, author, web):
            return [NameList("Long", ["One", "", "Two", "Three"]), NameList("Short", ["One", "Two"])]
    shown, given = {}, []

    def run(self):
        wait(lambda: self.lists)
        for row in (1, 0) if self.lists[0].about == "Long" else (0, 1):
            self.editions.setCurrentRow(row)
            shown[self.chosen().about] = self.listen.isVisibleTo(self)
        if shown["Long"]:
            self.listen.click()
        return self.result()
    monkeypatch.setattr(NamesOnline, "exec", run)

    class Listens:
        by_ear, pauses = False, None

        def __init__(self, *args):
            given.append(args[-2])

        def exec(self):
            return False
    monkeypatch.setattr("converter.window.chapter_editor.ListenDialog", Listens)
    editor = ChapterEditor(book(), object(), [Two()])
    editor.show_chapters([(0, "1"), (500, "2")])
    editor.look_for_names()
    assert shown == {"Long": True, "Short": False} and given == [("3 titles from Paper", ["One", "Two", "Three"])]
    assert [name for _, name in editor.chapters] == ["1", "2"]
    ChapterEditor(book(), None, [Two()]).look_for_names()       # nothing can listen
    assert not shown["Long"] and len(given) == 1


def test_open_library_with_less_words():
    asked = []

    class Web:
        def json(self, address, **query):
            asked.append((query.get("title"), query.get("author")))
            if address.endswith("editions.json"):
                return {"entries": [edition("One", "Two", "Three")]}
            return {"docs": [{"key": "/works/OL1W", "author_name": ["Tolkien"]}] if "author" not in query else []}
    lists = openlibrary.source.names("The Hobbit: A Tale", "R Eader, B", Web())
    assert asked[:3] == [("The Hobbit: A Tale", "R Eader"), ("The Hobbit", "R Eader"), ("The Hobbit: A Tale", None)]
    assert lists[0].about == "The Hobbit, by Tolkien, Mariner"


def test_choosing_the_sites_to_combine(window):
    sites = [Site(name, (600, {**TALE, "PUBLISHER": name})) for name in ("One", "Two", "Three")]
    online = Online(sources={s.name: s for s in sites}, source="Several sites", left_out={"Three", "Gone"})
    dialog = LookupDialog([book()], default_fields(), online, window)
    dialog.show()
    wait(lambda: dialog.results and not dialog.searching)
    assert dialog.which.text() == "2 of 3" and [site for site, _ in dialog.results[0].parts] == ["One", "Two"]
    assert not dialog.which.boxes["One"].isEnabled()          # two are needed
    dialog.which.boxes["Three"].setChecked(True)
    dialog.which.boxes["One"].setChecked(False)
    dialog.which.menu().aboutToHide.emit()
    wait(lambda: dialog.results and not dialog.searching)
    assert [site for site, _ in dialog.results[0].parts] == ["Two", "Three"]
    assert online.left_out == {"One", "Gone"}
    dialog.place.setCurrentIndex(1)
    assert not dialog.which.isVisible()
    dialog.reject()


def test_the_chosen_sites_are_remembered(window):
    window.lookup.left_out = {"Two", "One"}
    window._remember_lookup()
    assert window.store.value("Lookup/left_out") == "One|Two"
    window.lookup.rules["GENRE"] = "never"
    window.lookup.taste = combine.Taste("One", {"cover": "Two"})
    window._remember_lookup()
    again = app.Window(window.store)
    assert again.lookup.rules == {"GENRE": "never"} and again.lookup.taste == window.lookup.taste
    window.store.setValue("Lookup/taste", '{"site": 3, "fields": [1]}')
    assert window._stored_taste() == combine.Taste()
    again.deleteLater()
    assert set(Several([Site("One"), Site("Two")], {"One", "Two"}).sources) == {"One", "Two"}
