"""Finding another version of a book that has more metadata, and what is copied from it."""

import time
from dataclasses import replace

import pytest
from PySide6.QtCore import Qt

from converter.audio.engine import Book
from converter.books import library
from converter.books.library import CHAPTERS, COVER, OTHER, PEOPLE, SERIES, TITLE, Known, Library, Record
from converter.books.same_book import Facts, difference
from converter.window.metadata_dialog import FIRST, KINDS, MetadataDialog
from converter.window.table import Row
from test_app import window  # noqa: F401  (fixture)
from test_engine import TOOLS

RULE = "Wizard's First Rule"
FULL = {"title": RULE, "author": "Terry Goodkind", "series": "Sword of Truth", "part": "1", "narrator": "Sam T Reader"}


def make(folder, stem, length=36000, chapters=0, **tags):
    book = Book(folder / f"{stem}.m4b", duration=length)
    for name, text in tags.items():
        book.set(name, text)
    book.file_tags = {name: list(values) for name, values in book.tags.items()}
    book.chapters = [(n * 1000, f"Chapter {n + 1}") for n in range(chapters)]
    book.file_chapters = list(book.chapters)
    return book


@pytest.fixture
def nothing(tmp_path):
    return Library(tmp_path / "data")


def why(folder, one, other):
    """Both ways have to say the same."""
    facts = [Facts(make(folder, stem, **tags)) for stem, tags in (one, other)]
    assert bool(difference(*facts)) == bool(difference(*facts[::-1]))
    return difference(*facts)


@pytest.mark.parametrize("stem, tags", [
    ("Sword of Truth 01 - Wizard's First Rule (Unabridged)", {}),
    ("x", {"title": "Sword of Truth 01 - Wizard's First Rule (Unabridged)"}),
    ("x", {"title": "Wizard’s First Rule: Sword of Truth, Book 1", "author": "Goodkind, Terry"}),
    ("x", {"title": "Wizards First Rule (Sword of Truth, Book 1)", "author": "T. Goodkind"}),
    ("Terry Goodkind - Wizard's First Rule", {}), ("01 - Wizard's First Rule", {}), ("01 Wizards First Rule", {}),
    ("Terry Goodkind - Sword of Truth 1 - Wizard's First Rule [Sam T Reader] 64kbps", {}),
    ("Sword_of_Truth_01_-_Wizards_First_Rule", {}),
    ("x", {"title": "Sword of Truth, Book 1", "series": "The Sword of Truth", "part": "01"}),
    ("x", {"title": RULE, "narrator": "Somebody Else"})])
def test_the_same_book(tmp_path, stem, tags):
    assert not why(tmp_path, ("a", FULL), (stem, tags))


@pytest.mark.parametrize("stem, tags", [
    ("Sword of Truth 02 - Stone of Tears", {}), ("Sword of Truth 2", {}), ("Sword of Truth Box Set 1-3", {}),
    ("x", {"title": "Stone of Tears", "series": "Sword of Truth", "part": "2", "author": "Terry Goodkind"}),
    ("x", {"title": RULE, "series": "Sword of Truth", "part": "1-3"}), ("x", {"title": RULE, "author": "Terry Brooks"}),
    ("Sword of Truth", {}), ("Another Book", {"author": "Terry Goodkind"})])
def test_another_book(tmp_path, stem, tags):
    assert why(tmp_path, ("a", FULL), (stem, tags))


@pytest.mark.parametrize("one, other, same", [
    ("Spice and Wolf, Vol. 2", "Spice and Wolf Vol 02", True), ("Spice and Wolf, Vol. 1", "Spice and Wolf, Vol. 2", False),
    ("Sword of Truth 01 - The Rule", "The Rule (Unabridged)", True), ("Dune (Part 1)", "Dune (Part 2)", False),
    ("Dune", "Dune (Part 2)", False), ("Dune", "Dune 2", False), ("Dune", "Dune Messiah", False), ("1984", "1984", True),
    ("Track 1", "Track 1", False), ("Tales 1", "Tales 1-5", False)])
def test_books_without_tags(tmp_path, one, other, same):
    assert (not why(tmp_path, (one, {}), (other, {}))) == same


def test_initials(tmp_path):
    names = ("J.R.R. Tolkien", "John Ronald Reuel Tolkien", "Tolkien, J. R. R.", "")
    for name in names:
        assert not why(tmp_path, ("a", {"title": "The Hobbit", "author": names[0]}), ("b", {"title": "The Hobbit", "author": name}))


def test_the_offer(tmp_path, nothing):
    full = make(tmp_path, "full", chapters=30, **FULL)
    full.has_cover = True
    new = make(tmp_path, "Sword of Truth 01 - Wizard's First Rule (Unabridged)", length=36400, chapters=1)
    [offer] = library.offers([new], [new, full], nothing)
    assert (offer.title, offer.how, offer.gets) == (RULE, library.VERSION, ["chapters", "cover", "title", "series", "author"])
    # The same recording goes before another version, and then the closest length.
    close = replace(make(tmp_path, "close", length=36300, chapters=5, **FULL | {"title": "Wizards First Rule"}))
    assert library.offers([new], [new, full, close], nothing)[0].title == "Wizards First Rule"
    same = make(tmp_path / "other", new.path.stem, length=36401, author="Ann")
    [offer] = library.offers([new], [new, full, close, same], nothing)
    assert offer.how == library.SAME and offer.gets == ["author"]
    # Nothing is lacking, or only a narrator of another length.
    whole = make(tmp_path, "whole", length=30000, chapters=25, **FULL)
    whole.has_cover = True
    assert not library.offers([whole], [full], nothing)
    whole.set("narrator", "")
    assert not library.offers([whole], [full], nothing)
    # One that was edited before.
    nothing.put([Record.of(full, b"\xff\xd8\xff")])
    [offer] = library.offers([new], [new], nothing)
    assert offer.known.how == library.EDITED and "cover" in offer.gets


def test_one_chapter_is_like_none(tmp_path, nothing):
    full = make(tmp_path, "full", chapters=30, title=RULE)
    new = make(tmp_path, "new", chapters=1, title=RULE)
    [offer] = library.offers([new], [full, new], nothing)
    assert offer.how == library.SAME
    new.chapters = [(n * 1300, f"Name {n}") for n in range(25)]
    assert not library.offers([new], [full, new], nothing)
    new.chapters = new.chapters[:3]           # clearly fewer
    assert library.offers([new], [full, new], nothing)


def test_why_there_is_no_offer(tmp_path, nothing):
    full = make(tmp_path, "full", chapters=30, **FULL)
    said = []
    second = make(tmp_path, "Sword of Truth 02 - Wizard's Tears", length=36014)
    assert not library.offers([second], [full, second, make(tmp_path, "Other")], nothing, said.append)
    [line] = said
    assert "Wizard's Tears" in line and RULE in line and "14.0 s shorter" in line and "the parts are" in line
    said.clear()
    assert not library.offers([second], [], nothing, said.append) and "no other book is known" in said[0]


def test_five_hundred(tmp_path, nothing):
    many = [make(tmp_path, f"{n}", length=20000 + 9 * n, chapters=20, title=f"Tale {n}", author=f"Ann Writer {n % 9}",
                 series=f"Tales {n % 25}", part=str(n)) for n in range(500)]
    nothing.put([Record.of(book) for book in many])
    new = [make(tmp_path / "new", f"Else {n}", length=9000 + n, author=f"Ann Writer {n % 9}", series=f"Tales {n % 25}")
           for n in range(500)]
    began = time.monotonic()
    said = []
    assert not library.offers(new, new, nothing, said.append) and len(said) == 500
    assert time.monotonic() - began < 8         # usually much less, but other tests run at the same time


def ticked(dialog, row=0):
    items = [(kind, dialog.table.item(row, column)) for column, kind in enumerate(KINDS, FIRST)]
    return {kind for kind, item in items if item.checkState() == Qt.Checked}


@pytest.mark.parametrize("length, narrator, chapters", [(36001, True, True), (36014, True, True), (39000, False, False),
                                                        (25000, False, False)])
def test_what_is_ticked(window, tmp_path, length, narrator, chapters):  # noqa: F811
    full = make(tmp_path, "full", chapters=30, **FULL, SUBTITLE="A tale", GENRE="Fantasy", PUBLISHER="House")
    new = make(tmp_path, "new", length=length, title="Wizards First Rule", PUBLISHER="Mine")
    dialog = MetadataDialog([new], [Known.of(Record.of(make(tmp_path, "b", title="Else"))), Known.of(Record.of(full, b"\xff\xd8\xff"))], TOOLS)
    assert dialog.sources[0].currentData().record.title == RULE
    assert ticked(dialog) == {TITLE, PEOPLE, SERIES, COVER, OTHER} | ({CHAPTERS} if chapters else set())
    warning, item = dialog.warning.text(), dialog.table.item(0, FIRST + KINDS.index(CHAPTERS))
    if length == 36001:
        assert not warning
    elif length == 36014:
        assert warning == ("The lengths differ by 14 seconds, so check the chapters with Snap all to pauses "
                           "afterwards.")
        item.setCheckState(Qt.Unchecked)
        assert dialog.warning.isHidden()
    elif length == 39000:
        assert warning == "The lengths differ by 50 minutes, so the chapters are not ticked."
    else:
        assert not item.flags() & Qt.ItemIsUserCheckable
        assert "5 of the 30 chapters would be after the end of this book" in item.toolTip() + warning
    [(book, record, kinds)] = dialog.chosen()
    library.take(record, book, kinds)
    same = length == 36001
    assert (book.title, book.get("SUBTITLE")) == (RULE if same else "Wizards First Rule", "A tale")
    assert (book.author, bool(book.narrator), book.genre) == ("Terry Goodkind", narrator, "Fantasy")
    assert book.get("PUBLISHER") == ("House" if same else "Mine")
    dialog.reject()


def test_the_notice(window, tmp_path):  # noqa: F811
    full = make(tmp_path, "full", chapters=30, **FULL)
    full.has_cover = True
    new = make(tmp_path, "new", length=39000, chapters=1, title="Wizards First Rule", author="T. Goodkind",
               series="Sword of Truth", narrator="N")
    second = make(tmp_path, "Sword of Truth 1 - Wizards First Rule", length=30000)

    def say(*books):
        window.known_before.hide()
        window.newly_read = list(books)
        window._look_in_library()
        return window.known_before.text.text() if not window.known_before.isHidden() else ""
    for book in (full, new, second):
        window.model.add(Row(book))
    assert say(new) == "You have another version of Wizard's First Rule with chapters and cover."
    text = say(new, second)
    assert text == ("You have other versions of 2 of the new books, with chapters, cover, title, series and author.")
    window._refuse_known()
    assert not say(new, second)


