"""RanobeDB, AudioSilo, Hardcover and Open Library, their settings, and several sites as one.

The answers of the first two and of Open Library are shortened real ones. Those of Hardcover follow its documentation.
"""

import threading
import time

import pytest
from PySide6.QtWidgets import QLineEdit, QPushButton

from converter.books.fields import default_fields
from converter.online import combine, lookup, source_files
from converter.online.combine import Several, same_edition
from converter.online.lookup import ChapterList, Found, LookupFailed, NameList, Search, Source
from converter.window import app
from converter.window.batch_dialog import BatchDialog
from converter.window.chapter_editor import ChapterEditor
from converter.window.lookup_dialog import FROM, NEW, LookupDialog, Online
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
                           "series": "Overlord", "part": "1", "GENRE": "Action", "PUBLISHER": "Yen Press",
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
    editions = [{"audio_seconds": 39600, "asin": "B2", "contributions": []},
                {"audio_seconds": 39180, "asin": "B00B5HZGUG", "publisher": {"name": "Podium"}, "language": {"language": "English"},
                 "contributions": [{"contribution": None, "author": {"name": "Andy Weir"}},
                                   {"contribution": "Narrator", "author": {"name": "R.C. Bray"}}]}]
    web = Answers(Search={"data": {"search": {"results": {"hits": [{"document": document}]}}}},
                  Editions={"data": {"editions": editions}})
    found, = source.search(way, "", web)
    assert web.headers == [{"Authorization": "Bearer made-up"}] and "made-up" not in str(web.asked)
    assert (found.minutes, found.values["part"], found.values["series"]) == (653, "1", "The Martian")
    full = lookup._checked(source, source.details(found, web))
    assert (full.values["narrator"], full.values["ASIN"], full.values["author"]) == ("R.C. Bray", "B00B5HZGUG", "Andy Weir")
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
    buttons = sources.table.findChildren(QPushButton)
    assert len(buttons) == 1
    buttons[0].click()
    assert asked == [source]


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
    assert dialog.values.item(row, FROM).text() == "One ▾"
    dialog._choose_other(row, "Other", "Two", choices)
    assert dialog.ticked()["PUBLISHER"] == "Other" and dialog.values.item(row, FROM).text() == "Two ▾"
    dialog.place.setCurrentIndex(1)
    wait(lambda: dialog.values.rowCount() > 0 and not dialog.waiting)
    assert dialog.values.isColumnHidden(FROM) and dialog.values.item(row, NEW).text()
    dialog.reject()


def test_all_clear_matches(window):
    clear, unclear, nothing = book(), make_book(title="The Tall Tail", author="Nobody"), make_book(title="")
    clear.set("narrator", "")
    nothing.path = nothing.path.with_name(".m4b")
    site = Site("One", (600, {**TALE, "PUBLISHER": "Pod"}))
    dialog = BatchDialog([clear, unclear], default_fields(), site, "", window)
    wait(lambda: not dialog.stop_button.isEnabled())
    taken = dialog.taken()
    assert list(taken) == [0] and taken[0][0] == {"narrator": "R Eader", "PUBLISHER": "Pod"}
    dialog.reject()


def test_all_clear_matches_from_the_lookup(window, monkeypatch):
    books = [book(), book()]
    site = Site("One", (600, {**TALE, "PUBLISHER": "Pod"}))
    dialog = LookupDialog(books, default_fields(), Online(sources={"One": site}, source="One"), window)

    def run(self):
        wait(lambda: not self.stop_button.isEnabled())
        return True
    monkeypatch.setattr(BatchDialog, "exec", run)
    dialog.at_once.click()
    assert [choice.values for choice in dialog.chosen.values()] == [{"PUBLISHER": "Pod"}] * 2 and dialog.result()


class Paper(Source):
    name, hosts, finds_books, has_names = "Paper", ("https://x.test",), False, True

    def names(self, title, author, web):
        return [NameList("Long", ["a", "b", "c"]), NameList("Right", ["One", "Two"]), "wrong"]


def test_names_of_the_printed_book(window, monkeypatch):
    mine = book()
    mine.chapters = [(0, "1"), (1000, "2")]
    dialog = NamesOnline(mine, [Paper()], window)
    wait(lambda: dialog.lists)
    assert dialog.chosen().about == "Right" and "2 chapters: Right" in dialog.editions.item(0).text()
    dialog.reject()
    editor = ChapterEditor(mine, None, [Paper(), Site("One")])

    def run(self):
        wait(lambda: self.lists)
        return True
    monkeypatch.setattr(NamesOnline, "exec", run)
    monkeypatch.setattr("converter.window.chapter_editor.NamesDialog.exec", lambda self: True)
    editor.look_for_names([Paper()])
    assert [name for _, name in editor.chapters] == ["One", "Two"]


def test_choosing_the_sites_to_combine(window):
    sites = [Site(name, (600, {**TALE, "PUBLISHER": name})) for name in ("One", "Two", "Three")]
    online = Online(sources={s.name: s for s in sites}, source="Several sites", left_out={"Three", "Gone"})
    dialog = LookupDialog([book()], default_fields(), online, window)
    dialog.show()
    wait(lambda: dialog.results and not dialog.searching)
    assert dialog.which.text() == "2 of 3" and [site for site, _ in dialog.results[0].parts] == ["One", "Two"]
    assert not dialog.boxes["One"].isEnabled()          # two are needed
    dialog.boxes["Three"].setChecked(True)
    dialog.boxes["One"].setChecked(False)
    dialog._other_sites()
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
    assert set(Several([Site("One"), Site("Two")], {"One", "Two"}).sources) == {"One", "Two"}
