"""Tags from the names of files and folders without a pattern, for the many ways in which books are named."""

import importlib.util
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from converter.audio.engine import Book
from converter.books import fill, name_parser
from converter.books.library import Library, Record
from converter.window.fill_dialog import FillDialog
from test_app import window     # noqa: F401  (a fixture)

ROOT = Path(__file__).resolve().parents[1]


def _tool():
    spec = importlib.util.spec_from_file_location("measure_names", ROOT / "tools" / "measure_names.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


measure_names = _tool()


def named(name, folders=""):
    return Book(Path("/books") / folders / f"{name}.m4b", Path(folders))


@pytest.mark.parametrize("name, wanted, well", measure_names.written(), ids=lambda value: value if isinstance(value, str) else "")
def test_a_name_from_the_list(name, wanted, well):
    read = measure_names.read(name)
    results = measure_names.judge(wanted, read)
    if well:
        assert set(results.values()) == {"right"}, read
    else:
        # Not read well yet. Something wrong in it is known and stays in the list, until this says that the ! can go.
        assert set(results.values()) != {"right"}, "this name is read well now: take the ! in front of it away"


def test_every_way_of_naming_with_every_made_up_book():
    cases = measure_names.made()
    counts, lines = measure_names.measure(cases)
    wrong = sorted({name for result, name, *_ in lines if result == "wrong"})
    assert counts["names", "wrong"] <= len(cases) / 100, wrong
    assert counts["names", "right"] >= 0.95 * len(cases)


def test_a_writer_that_another_book_is_sure_of():
    books = [named("Low Water", "Maren Holt/The Harbour Lanterns"), named("Salt Line - Maren Holt"),
             named("Before the Gate - Zorath")]
    assert name_parser.guess(books[1]) == {"title": "Salt Line", "author": "Maren Holt"}
    alone = name_parser.guess(named("Salt Line - Wren Marsh"))
    read = name_parser.guess_all([*books, named("Wren Marsh - The Tide Ledger", "Wren Marsh"), named("Salt Line - Wren Marsh")])
    assert read[1] == {"title": "Salt Line", "author": "Maren Holt"}
    assert read[2] == {"title": "Before the Gate"}      # one word can be a series as well, so it is left out
    assert read[4] == {"title": "Salt Line", "author": "Wren Marsh"} == alone
    assert name_parser.guess(named("Salt Line - Zorath"), ["Zorath"]) == {"title": "Salt Line", "author": "Zorath"}


def test_a_part_that_several_names_have_is_not_the_title():
    books = [named(f"{title} - Stormglass") for title in ("Low Water", "The Tide Ledger", "Salt Line")]
    assert name_parser.guess(books[0]) == {"title": "Low Water"}
    assert [found["title"] for found in name_parser.guess_all(books)] == ["Low Water", "The Tide Ledger", "Salt Line"]
    # The same book twice, once with the title in front and once behind, says nothing about which part is the title.
    twice = [named("Zorath - Before the Gate"), named("Before the Gate - Zorath", "other")]
    assert name_parser.guess_all(twice) == [name_parser.guess(book) for book in twice]


def test_numbers_in_front_of_several_names_are_their_parts():
    books = [named(name, "Stories") for name in ("1 Low Water", "2 The Tide Ledger", "12 Rules of Salt")]
    assert name_parser.guess(books[2]) == {"title": "12 Rules of Salt"}
    assert name_parser.guess_all(books) == [
        {"part": "1", "title": "Low Water", "series": "Stories"}, {"part": "2", "title": "The Tide Ledger", "series": "Stories"},
        {"part": "12", "title": "Rules of Salt", "series": "Stories"}]
    assert name_parser.guess_all(books[2:]) == [{"title": "12 Rules of Salt"}]


def test_two_parts_that_both_could_be_a_person_go_by_the_other_names():
    def read(*names):
        return name_parser.guess_all([named(name) for name in names])
    # Alone, nothing says which of the two wrote the other, so it stays one title.
    assert read("Edwin Marlow - Josef Lind") == [{"title": "Edwin Marlow - Josef Lind"}]
    assert read("Thaw by Zorath") == [{"title": "Thaw by Zorath"}]
    behind = read("Sister Hazel - Anna Holt", "Edwin Marlow - Josef Lind", "Low Water - Peter Lind", "Thaw - Zorath")
    assert behind[1] == {"author": "Josef Lind", "title": "Edwin Marlow"}
    assert behind[3] == {"author": "Zorath", "title": "Thaw"}
    in_front = read("Anna Holt - Sister Hazel", "Josef Lind - Edwin Marlow", "Peter Lind - Low Water", "Zorath - Thaw")
    assert in_front[1] == {"author": "Josef Lind", "title": "Edwin Marlow"}
    assert in_front[3] == {"author": "Zorath", "title": "Thaw"}
    # One name each way says nothing.
    assert read("Anna Holt - Sister Hazel", "Low Water - Peter Lind", "Edwin Marlow - Josef Lind")[2] == {
        "title": "Edwin Marlow - Josef Lind"}
    assert read("Sister Hazel by Anna Holt", "Low Water by Peter Lind", "Thaw by Zorath")[2] == {"author": "Zorath", "title": "Thaw"}
    with_number = read("The Tide Ledger, Volume 2 - Wren Marsh", "Low Water - Anna Holt", "Salt Line - Peter Lind")
    assert with_number[0] == {"series": "The Tide Ledger", "part": "2", "author": "Wren Marsh", "title": "The Tide Ledger, Volume 2"}


def test_a_series_without_a_number_needs_other_books_that_have_it():
    assert name_parser.guess(named("Anna Holt - Tidewater - Nine Bells")) == {"author": "Anna Holt", "title": "Tidewater - Nine Bells"}
    read = name_parser.guess_all([named("Anna Holt - Tidewater - Nine Bells"), named("Anna Holt - Tidewater - Salt Line")])
    assert read == [{"author": "Anna Holt", "series": "Tidewater", "title": "Nine Bells"},
                    {"author": "Anna Holt", "series": "Tidewater", "title": "Salt Line"}]


def test_the_window_reads_the_books_together(window):
    books = [named(name, "Stories") for name in ("1 Low Water", "2 The Tide Ledger", "12 Rules of Salt")]
    assert fill.guessed(books)[id(books[2])]["part"] == "12"
    offers = fill.offers(books, read=fill.guessed(books))
    assert offers == fill.offers(books)
    dialog = FillDialog(books, window)
    assert dialog.guessed[id(books[2])] == {"part": "12", "title": "Rules of Salt", "series": "Stories"}
    dialog.reject()


def test_a_double_click_takes_a_whole_part_that_was_not_read(window):
    dialog = FillDialog([named("Before the Gate - Zorath", "Old Shelf Seven")], window)
    dialog.show()
    path = dialog.path

    def middle(text):
        start = path.text().index(text)
        return path.rects(start, start + len(text))[0].center().toPoint()
    QTest.mouseDClick(path, Qt.LeftButton, pos=middle("Gate"))       # read as the title, so all of it
    assert path.selectedText() == "Before the Gate"
    QTest.mouseDClick(path, Qt.LeftButton, pos=middle("Zorath"))
    assert path.selectedText() == "Zorath"
    QTest.mouseDClick(path, Qt.LeftButton, pos=middle("Shelf"))      # not read as anything: the whole folder
    assert path.selectedText() == "Old Shelf Seven"
    dialog.reject()


# ---------------------------------------------------------------- names that are known

PEOPLE, SERIES = ["Zorath", "Maren Holt", "J. R. Halloway"], ["Harbour Lanterns", "Room", "Salt Road", "Jack Stone"]


@pytest.mark.parametrize("name, folders, wanted", [
    ("Zorath - Before the Gate", "", {"author": "Zorath", "title": "Before the Gate"}),
    ("Before the Gate - Zorath", "", {"author": "Zorath", "title": "Before the Gate"}),
    ("Holt, Maren - Low Water", "", {"author": "Holt, Maren", "title": "Low Water"}),
    ("Low Water - J.R. Halloway", "", {"author": "J.R. Halloway", "title": "Low Water"}),
    # A series that looks like a person, or like nothing.
    ("Jack Stone - Low Water", "", {"series": "Jack Stone", "title": "Low Water"}),
    ("Low Water - Harbour Lanterns", "", {"series": "Harbour Lanterns", "title": "Low Water"}),
    ("The Harbour Lanterns - Low Water - Maren Holt", "",
     {"series": "The Harbour Lanterns", "title": "Low Water", "author": "Maren Holt"}),
    ("Low Water (Harbour Lanterns)", "", {"series": "Harbour Lanterns", "title": "Low Water"}),
    ("Low Water", "Harbour Lanterns", {"series": "Harbour Lanterns", "title": "Low Water"}),
    ("Room 9", "Sam Ortega", {"author": "Sam Ortega", "series": "Room", "part": "9", "title": "Room 9"}),
    # Its first book is called the same, so alone or with only who wrote it, it is the title.
    ("Salt Road", "", {"title": "Salt Road"}),
    ("Maren Holt - Salt Road", "", {"author": "Maren Holt", "title": "Salt Road"}),
    ("Salt Road - A Novel", "", {"title": "Salt Road - A Novel"}),
    ("Maren Holt - Salt Road 2 - Low Water", "", {"author": "Maren Holt", "series": "Salt Road", "part": "2", "title": "Low Water"}),
    # One slip in a long name, and never a digit.
    ("Low Water - Maren Hotl", "", {"author": "Maren Hotl", "title": "Low Water"}),
    ("Harbor Lanterns - Low Water", "", {"series": "Harbor Lanterns", "title": "Low Water"}),
    ("Zorat - Before the Gate", "", {"title": "Before the Gate"}),
])
def test_names_that_are_known(name, folders, wanted):
    book = named(name, folders)
    assert name_parser.guess(book, PEOPLE, SERIES) == wanted
    assert name_parser.guess_all([book], PEOPLE, SERIES) == [wanted]


def test_one_slip():
    slip = name_parser._one_slip
    for one, other in [("maren holt", "maren hotl"), ("maren holt", "marn holt"), ("maren holt", "maron holt")]:
        assert slip(one, other) and slip(other, one)
    for one, other in [("tales 2", "tales 3"), ("tales", "tales 2"), ("maren holt", "maren holt"), ("maren holt", "moran holt")]:
        assert not slip(one, other) and not slip(other, one)


def test_the_library_says_who_wrote_books_and_what_their_series_are(tmp_path):
    def record(place, author, **tags):
        book = Book(tmp_path / place, duration=1000, tags={"ALBUM": ["Tale"], "ARTIST": [author]})
        for name, text in tags.items():
            book.set(name, text)
        return Record.of(book)
    known = Library(tmp_path / "data")
    assert known.names() == (set(), set())
    known.put([record("a.m4b", "Maren Holt", series="Harbour Lanterns", part="1")])
    known.see([(record("b.m4b", "Zorath & Wren Marsh"), False, 10, False), (record("c.m4b", "Jack Stone", series="Room"), False, 10, False),
               (record("d.m4b", "Someone", series="Jack Stone"), False, 10, False)])
    people, series = known.names()         # also before it is written
    assert people == {"Maren Holt", "Zorath & Wren Marsh", "Zorath", "Wren Marsh", "Someone"}
    assert series == {"Harbour Lanterns", "Room"}       # Jack Stone is both, so it says nothing
    known.flush()
    assert Library(tmp_path / "data").names() == (people, series)


def test_the_window_asks_the_library(window, tmp_path):
    seen = Book(tmp_path / "seen.m4b", duration=1000, tags={"ALBUM": ["Low Water"], "ARTIST": ["Zorath"]})
    seen.set("series", "Harbour Lanterns")
    window.library.see([(Record.of(seen), False, 10, False)])
    people, series = window._known_names()
    assert (people, series) == ({"Zorath"}, {"Harbour Lanterns"})
    books = [named("Zorath - Before the Gate"), named("Harbour Lanterns - Salt Line")]
    dialog = FillDialog(books, window, known=(people, series))
    assert dialog.guessed[id(books[0])] == {"author": "Zorath", "title": "Before the Gate"}
    assert dialog.guessed[id(books[1])] == {"series": "Harbour Lanterns", "title": "Salt Line"}
    dialog.reject()
    assert [offer.fills for offer in fill.offers(books, known=(people, series))] == [
        offer.fills for offer in fill.offers(books, read=fill.guessed(books, (people, series)))]


def test_a_writer_in_brackets_above_what_was_dropped(window):
    book = Book(Path("/books/(Kugo Tanemura)/Salt Road/Volume 03 {Josef Lind}/Salt Road, Vol. 03 [GRP].m4b"),
                Path("Volume 03 {Josef Lind}"))
    wanted = {"author": "Kugo Tanemura", "series": "Salt Road", "part": "3", "narrator": "Josef Lind", "title": "Salt Road, Vol. 03"}
    assert name_parser.guess(book) == wanted
    dialog = FillDialog([book], window)         # the window shows less of the path than was read
    dialog.show()
    assert dialog.guessed[id(book)] == wanted and "Volume 03" in dialog.path.text()
    dialog.reject()
