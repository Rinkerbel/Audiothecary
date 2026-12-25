"""Tags from file names and side files, suggestions, another volume, and the check of all books."""

import json
from pathlib import Path

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialogButtonBox

from converter.audio.engine import Book
from converter.books import checks, fill, name_parser, side_files, suggestions
from converter.window import app, look
from converter.window.check_dialog import CheckDialog
from converter.window.dialogs import TagEditor
from converter.window.fill_dialog import LABELS, FillDialog
from converter.window.table import Row
from converter.window.widgets import wrap
from test_app import drop, wait, window     # noqa: F401  (a fixture)
from test_engine import TOOLS, cover, m4b      # noqa: F401  (fixtures)
from test_lookup_dialog import make_book


def named(name, folders=""):
    return Book(Path("/books") / folders / f"{name}.m4b", Path(folders))


# ---------------------------------------------------------------- file names

@pytest.mark.parametrize("name, folders, wanted", [
    ("Terry Goodkind - Sword of Truth 01 - Wizard's First Rule", "",
     {"author": "Terry Goodkind", "series": "Sword of Truth", "part": "1", "title": "Wizard's First Rule"}),
    ("A Writer - [Tales 02] - One (Unabridged)", "",
     {"author": "A Writer", "series": "Tales", "part": "2", "title": "One"}),
    ("A Writer - Tales - 2.5 - One", "", {"author": "A Writer", "series": "Tales", "part": "2.5", "title": "One"}),
    ("Andy Weir - The Martian [B00B5HZGUG] {R. C. Bray}", "",
     {"author": "Andy Weir", "title": "The Martian", "ASIN": "B00B5HZGUG", "narrator": "R. C. Bray"}),
    ("The Martian by Andy Weir, read by R. C. Bray", "",
     {"author": "Andy Weir", "title": "The Martian", "narrator": "R. C. Bray"}),
    ("audio", "Brandon Sanderson/Mistborn/Vol 1 - 2006 - The Final Empire {Michael Kramer}",
     {"author": "Brandon Sanderson", "series": "Mistborn", "part": "1", "DATE": "2006",
      "title": "The Final Empire", "narrator": "Michael Kramer"}),
    ("01 The Final Empire", "Brandon Sanderson/Mistborn",
     {"author": "Brandon Sanderson", "series": "Mistborn", "part": "1", "title": "The Final Empire"}),
    ("Overlord, Vol. 1_ The Undead King", "",
     {"series": "Overlord", "part": "1", "title": "Overlord, Vol. 1: The Undead King"}),
    ("The Final Empire (Mistborn, Book 1)", "", {"series": "Mistborn", "part": "1", "title": "The Final Empire"}),
    ("The_Final_Empire_(Unabridged)", "", {"title": "The Final Empire"}),
    ("Warbreaker", "Audiobooks", {"title": "Warbreaker"}),
    # Numbers that are the title.
    ("1984", "", {"title": "1984"}), ("11 22 63", "", {"title": "11 22 63"}),
    ("George Orwell - 1984", "", {"author": "George Orwell", "title": "1984"}), ("Dr. No", "", {"title": "Dr. No"}),
])
def test_guessing(name, folders, wanted):
    assert name_parser.guess(named(name, folders)) == wanted


def test_known_authors_decide_the_order():
    book = named("Catch-22 - Joseph Heller")
    assert name_parser.guess(book, ["Joseph Heller"]) == {"author": "Joseph Heller", "title": "Catch-22"}


def test_patterns():
    book = named("01 - The Tale", "Some One/Tales")
    pattern = "%author%/%series%/%part% - %title%"
    assert name_parser.with_pattern(book, pattern) == {
        "author": "Some One", "series": "Tales", "part": "1", "title": "The Tale"}
    assert name_parser.with_pattern(book, "%skip% - %title%") == {"title": "The Tale"}
    assert name_parser.with_pattern(book, "%title% (%year%)") == {}
    for wrong in ("%tittle%", "%title%%author%", "%title% %title%", "nothing", "%skip%"):
        with pytest.raises(ValueError):
            name_parser.compile_pattern(wrong)


# ---------------------------------------------------------------- side files

ABS = {"title": "The Tale", "subtitle": None, "authors": ["A Writer", "B Writer"], "narrators": ["R Eader"],
       "series": ["Tales #2"], "genres": ["Fantasy", "Epic"], "publishedYear": "2019", "description": "<p>Once &amp; then</p>",
       "chapters": [{"id": 0, "start": 0, "end": 60, "title": "One"}, {"id": 1, "start": 60, "end": 90, "title": "Two"},
                    {"id": 2, "start": 90, "end": 200, "title": "Three"}]}
OPF = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/"
 xmlns:opf="http://www.idpf.org/2007/opf"><metadata>
<dc:title>The Tale</dc:title><dc:creator opf:role="aut">A Writer</dc:creator>
<dc:creator opf:role="nrt">R Eader</dc:creator><dc:identifier opf:scheme="ISBN">9780441013593</dc:identifier>
<dc:identifier opf:scheme="calibre">12</dc:identifier><dc:date>2019-03-04T00:00:00+00:00</dc:date>
<dc:subject>Fantasy</dc:subject><dc:description>&lt;b&gt;Once&lt;/b&gt;</dc:description>
<meta name="calibre:series" content="Tales"/><meta name="calibre:series_index" content="2.0"/>
</metadata></package>"""


@pytest.fixture
def book(tmp_path):
    path = tmp_path / "tale.m4b"
    path.write_bytes(b"")
    return Book(path, duration=300)


def found(book):
    return {name: text for name, (text, _) in side_files.read(book).values.items()}


def test_metadata_json(book):
    file = book.path.parent / "metadata.json"
    file.write_text(json.dumps(ABS), encoding="utf-8")
    side = side_files.read(book)
    assert found(book) == {"title": "The Tale", "author": "A Writer, B Writer", "narrator": "R Eader", "series": "Tales",
                           "part": "2", "GENRE": "Fantasy\\\\Epic", "DATE": "2019", "DESCRIPTION": "Once & then"}
    assert [name for _, name in side.chapters] == ["One", "Two", "Three"]
    file.write_text(json.dumps({"metadata": {"title": "Old", "authors": [{"name": "A"}],
                                             "series": [{"name": "S", "sequence": "3"}]}}), encoding="utf-8")
    assert found(book) == {"title": "Old", "author": "A", "series": "S", "part": "3"}


def test_opf_and_texts(book):
    folder = book.path.parent
    (folder / "book.opf").write_text(OPF, encoding="utf-8")
    (folder / "reader.txt").write_text("Another Reader\n")
    (folder / "Cover.JPG").write_bytes(b"x")
    side = side_files.read(book)
    assert found(book) == {"title": "The Tale", "author": "A Writer", "narrator": "Another Reader",
                           "ISBN": "9780441013593", "DATE": "2019-03-04", "GENRE": "Fantasy", "DESCRIPTION": "Once",
                           "series": "Tales", "part": "2"}
    assert side.cover.name == "Cover.JPG"


def test_files_of_a_folder_with_several_books(book):
    folder = book.path.parent
    (folder / "other.m4b").write_bytes(b"")
    (folder / "metadata.json").write_text(json.dumps(ABS))
    (folder / "cover.jpg").write_bytes(b"x")
    assert not found(book) and not side_files.read(book).cover
    (folder / "tale.json").write_text(json.dumps({"title": "Mine"}))
    (folder / "tale.jpg").write_bytes(b"x")
    assert found(book) == {"title": "Mine"} and side_files.read(book).cover.name == "tale.jpg"


@pytest.mark.parametrize("text", ["{", "[1]", '{"series": 5, "authors": 3}', '{"chapters": 4}'])
def test_broken_files(book, text):
    (book.path.parent / "metadata.json").write_text(text)
    (book.path.parent / "metadata.opf").write_text("<package")
    assert side_files.read(book).problems


def test_offers(book):
    folder = book.path.parent
    (folder / "metadata.json").write_text(json.dumps(ABS))
    (folder / "cover.jpg").write_bytes(b"picture")
    book.set("author", "Someone Else")
    offers = {offer.name: offer for offer in fill.offers([book])}
    assert not offers["author"].fills and offers["title"].fills
    assert offers["title"].new == "The Tale" and offers["title"].source == "metadata.json"
    assert not fill.apply([offer for offer in offers.values() if offer.fills])
    assert (book.title, book.author, book.series, book.part) == ("The Tale", "Someone Else", "Tales", "2")
    assert book.new_cover == b"picture" and len(book.chapters) == 3
    assert [offer.name for offer in fill.offers([book])] == ["author"]


def test_the_window_for_filling_in(window, book):
    (book.path.parent / "metadata.json").write_text(json.dumps(ABS))
    book.set("author", "Someone Else")
    dialog = FillDialog([book], window)
    assert "author" not in {offer.name for offer in dialog.chosen()} and len(dialog.chosen()) > 5
    dialog.tick(lambda offer: False)
    assert not dialog.chosen() and not dialog.box.button(QDialogButtonBox.Ok).isEnabled()
    dialog.pattern.setEditText("%nothing%")
    assert not dialog.offers and "%nothing% is not known" in dialog.about.text()
    dialog.reject()


def test_fill_in_from_the_list(window, m4b, monkeypatch):
    (m4b.parent / "reader.txt").write_text("The Reader")
    drop(window, m4b)
    window.rows[0].book.set("narrator", "")
    window.table.selectRow(0)
    monkeypatch.setattr(FillDialog, "exec", lambda self: True)
    window.fill_in()
    assert window.rows[0].book.narrator == "The Reader"


# ---------------------------------------------------------------- suggestions

def volume(number, **more):
    return make_book(title=f"Tale {number}", author="A Writer", narrator="R Eader", series="Tales", part=str(number),
                     **more)


def test_values():
    books = [make_book(author="B"), make_book(author="A"), make_book(author="A")]
    assert suggestions.values("author", books) == ["A", "B"]
    books[0].set("GENRE", "Weird\\\\fantasy")
    genres = suggestions.values("GENRE", books)
    assert genres[:2] == ["fantasy", "Weird"] and "Horror" in genres and "Fantasy" not in genres
    assert all(genre and genre == genre.strip() for genre in suggestions.GENRES)


def before(book, *others, remembered=()):
    found = suggestions.previous(book, [suggestions.described(other) for other in others if other.series], remembered)
    return found and found["part"]


def test_the_volume_before(tmp_path):
    many = [volume(n) for n in range(1, 31)]
    assert before(many[14], *many[:14], *many[15:]) == "14" and before(many[0], *many[1:]) is None
    new = make_book(title="Tales, Vol. 7", author="", narrator="")
    assert before(new, volume(1), volume(3), volume(9), make_book(title="Else", series="Different", part="1")) == "3"
    found = suggestions.continued(suggestions.described(volume(3)), {"title": new.title, "author": "Mine"})
    assert found["part"] == "7" and found["series"] == "Tales" and "author" not in found
    # Without a number it is a new one, so what comes before it is the last one.
    assert before(make_book(title="New", series="tales"), *many) == "30"
    assert before(make_book(title="New", series="Tales"), volume("1-3"), volume(2)) == "1-3"
    assert before(volume(5), volume("1-3"), volume("4.5"), volume("")) == "4.5"
    # The same author or the same first words are not enough.
    assert before(make_book(title="A new tale", author="A Writer"), *many) is None
    assert before(make_book(title="Tale 31", author="A Writer"), *many) is None
    inside = make_book(title="Thing")
    inside.path = tmp_path / "Tales" / "thing.m4b"
    assert before(inside, *many) == "30"
    store = suggestions.Volumes(tmp_path)
    store.remember(volume(4))
    store.remember(volume(2))
    store.remember(make_book(title="Alone"))
    assert [v["part"] for v in suggestions.Volumes(tmp_path).all()] == ["4"]
    assert before(volume(5), volume(3), remembered=store.all()) == "4"
    assert before(volume(4), volume(3), remembered=store.all()) == "3"
    store.file.write_text("[]")
    assert not suggestions.Volumes(tmp_path).all()


def test_no_number_twice():
    others = [suggestions.described(volume(n)) for n in (1, 2, 3)]
    assert suggestions.continued(others[1], {"title": "New"}, others).get("part") is None
    assert suggestions.continued(others[2], {"title": "New"}, others)["part"] == "4"
    assert "part" not in suggestions.continued(suggestions.described(volume("1-3")), {"title": "New"}, others)
    assert "part" not in suggestions.continued(others[2], {"title": "New", "series": "Other"}, others)


def test_the_tag_editor_continues_a_series(window):
    new = make_book(title="A new tale", author="A Writer", narrator="")
    editor = TagEditor([new], window, in_list=[new, volume(1), volume(2)])
    assert not editor.previous.isEnabled() and "No earlier volume" in editor.previous.toolTip()
    editor._type(editor.fields["PUBLISHER"], "Typed")
    editor._type(editor.fields["series"], "Tales")
    assert editor.looking.isActive()
    editor.looking.timeout.emit()
    assert editor.previous.toolTip() == wrap("Fills the empty fields from Tales 2: Tale 2")
    assert editor.previous.menu() is None
    editor.previous.click()
    shown = {name: editor._text(edit) for name, edit in editor.fields.items()}
    assert (shown["series"], shown["part"], shown["narrator"]) == ("Tales", "3", "R Eader")
    assert shown["PUBLISHER"] == "Typed" and shown["title"] == "A new tale" and not new.series
    editor.undo()
    assert not editor._text(editor.fields["part"]) and editor._text(editor.fields["series"]) == "Tales"
    editor.undo(redo=True)
    editor.tabs.setCurrentIndex(1)
    assert editor.previous.isHidden()
    editor.accept()
    assert new.part == "3"


def test_several_books_keep_what_differs(window):
    books = [make_book(title="A tale", series="Tales", narrator=name) for name in ("N One", "N Two")]
    editor = TagEditor(books, window, in_list=[*books, volume(2)])
    editor.previous.click()
    editor.accept()
    assert [book.narrator for book in books] == ["N One", "N Two"]
    assert [(book.author, book.part) for book in books] == [("A Writer", "")] * 2
    books = [volume(2), volume(3)]
    editor = TagEditor(books, window, in_list=[volume(1), *books, make_book(title="Tale 2.5", series="Tales", part="2.5")])
    assert not editor.previous.isEnabled()      # it is not the same one for both
    editor.reject()


def test_suggestions_while_typing(window):
    book = make_book(title="T", author="")
    editor = TagEditor([book], window, in_list=[book, volume(1)])
    editor.show()
    edit = editor.fields["GENRE"]
    edit.setFocus()
    QTest.keyClicks(edit, "Horror\\\\urb")
    completer = edit.completer()
    assert completer.completionCount() == 1 and completer.currentCompletion() == "Horror\\\\Urban Fantasy"
    assert edit.text() == "Horror\\\\urb"
    author = editor.fields["author"].completer()
    author.setCompletionPrefix("writ")
    assert author.currentCompletion() == "A Writer"
    completer.popup().hide()
    editor.reject()


# ---------------------------------------------------------------- the check

def good(**tags):
    book = make_book(**{"title": "Some Tale", "author": "A Writer", "narrator": "R Eader", **tags})
    book.has_cover, book.file_cover_size, book.duration = True, 200_000, 7200
    book.chapters = [(0, "The start"), (1800, "The middle"), (3600, "The end")]
    return book


def remarks(*books, kinds=None):
    return [(remark.kind, remark.field) for _, remark in checks.check(list(books), kinds)]


def test_a_good_book_has_no_remarks():
    assert not remarks(good())
    assert remarks(good(), kinds=checks.KINDS) == [("genre", "GENRE"), ("description", "DESCRIPTION")]


def test_remarks_about_one_book():
    book = good(title="The Tale (Unabridged)", author="Unknown", narrator="", series="Tales")
    book.has_cover, book.chapters = False, []
    assert remarks(book) == [("title", "title"), ("author", "author"), ("narrator", "narrator"), ("cover", "cover"),
                             ("series", "part"), ("chapters", "chapters")]
    book = good()
    book.chapters = [(0, "Chapter 1"), (2, "2"), (600, "Track 003")]
    assert remarks(book, kinds=["chapters", "names"]) == [("chapters", "chapters"), ("names", "chapters")]


def test_remarks_about_a_series():
    books = [good(title=f"Tale {part}", series="Tales", part=part) for part in ("1", "2", "2", "5")]
    books[2].set("title", "Another")
    found = [(book.title, remark.text) for book, remark in checks.check(books)]
    assert found == [("Another", "“Tale 2” is part 2 of Tales too."),
                     ("Tale 5", "Parts 3 and 4 of Tales are not in the list.")]


def test_spellings():
    names = ["J. R. R. Tolkien", "J. R. R. Tolkien", "J.R.R. Tolkien", "Tolkien, J. R. R.", "Christopher Tolkien",
             "Robert Jordan", "Robert Gordon"]
    books = [good(title=f"Book {'abcdefg'[n]}", author=name) for n, name in enumerate(names)]
    found = [book.author for book, remark in checks.check(books, ["spelling"])]
    assert found == ["J.R.R. Tolkien", "Tolkien, J. R. R."]


def test_books_that_are_there_twice():
    one, two = good(), good()
    assert remarks(one, two) == [("double", "title")]
    two.duration = 3700     # another edition, such as an abridged one
    assert not remarks(one, two)


def test_many_books_are_checked_quickly():
    import time
    books = [good(title=f"Tale {n}", author=f"Author {chr(97 + n % 26) * 5} {n}", series=f"S{n // 5}", part=str(n % 5 + 1))
             for n in range(1500)]
    start = time.monotonic()
    checks.check(books, checks.KINDS)
    assert time.monotonic() - start < 5


def test_the_window_for_the_check(window):
    book = good(narrator="")
    dialog = CheckDialog([book], None, (), window)
    opened = []
    dialog.edit.connect(lambda book, field: opened.append(field))
    assert len(dialog.found) == 1
    dialog.open_book()
    assert opened == ["narrator"]
    dialog.hide_selected()
    assert not dialog.found and "1 hidden" in dialog.count.text()
    again = CheckDialog([book], dialog.kinds, [list(entry) for entry in dialog.hidden], window)
    assert not again.found
    again.show_hidden()
    assert len(again.found) == 1
    again.choose("narrator", False)
    assert not again.found


def test_the_check_opens_the_right_field(window, m4b, monkeypatch):
    drop(window, m4b)
    window.rows[0].book.set("narrator", "")
    opened = []
    monkeypatch.setattr(app.TagEditor, "exec", lambda self: opened.append(self.focusWidget() is self.fields["narrator"]))

    def run(self):
        row = next(n for n, (_, remark) in enumerate(self.found) if remark.field == "narrator")
        self.table.selectRow(row)
        self.open_book()
        self.hide_selected()
    monkeypatch.setattr(CheckDialog, "exec", run)
    window.check_books()
    assert opened == [True] and window._stored_checks()["hidden"]


def names(title, author, narrator, series=""):
    return good(title=title, author=author, narrator=narrator, series=series, part="1" if series else "")


def swapped(*books):
    return [book.title for book, _ in checks.check(list(books), ["swapped"])]


def test_swapped_names_are_seen_from_the_other_books():
    right = [names(title, "J. Tolkien", "Rob Inglis") for title in ("One", "Two")]
    wrong = names("Three", "Rob Inglis", "J. Tolkien")
    assert swapped(*right, wrong) == ["Three"]
    # In a series, also if the narrator is new.
    assert swapped(names("One", "A Writer", "R One", "S"), names("Two", "A Writer", "R Two", "S"),
                   names("Three", "R Three", "A Writer", "S")) == ["Three"]
    # A writer who reads a book of someone else, or their own.
    assert not swapped(names("One", "Neil Gaiman", "Lenny Henry"), names("Two", "Neil Gaiman", "Neil Gaiman"),
                       names("Three", "Someone New", "Neil Gaiman"))
    told = names("Told", "R Eader", "A Writer")
    told.set("COMMENT", "Read by R Eader")
    assert swapped(told) == ["Told"]


def test_swapping_from_the_check(window, m4b, monkeypatch):
    drop(window, m4b)
    book = window.rows[0].book
    book.set("author", "R Eader")
    book.set("narrator", "A Writer")
    book.set("COMMENT", "Read by R Eader")

    def run(self):
        self.table.selectRow(next(n for n, (_, remark) in enumerate(self.found) if remark.kind == "swapped"))
        self.swap_names.click()
        assert not any(remark.kind == "swapped" for _, remark in self.found) and self.swap_names.isHidden()
    monkeypatch.setattr(CheckDialog, "exec", run)
    window.check_books()
    assert (book.author, book.narrator) == ("A Writer", "R Eader")


# ---------------------------------------------------------------- the warning signs in the list

def test_signs_in_the_list(window, tmp_path):  # noqa: F811
    good = Book(tmp_path / "a.m4b", duration=600, has_cover=True, file_cover_size=90_000,
                tags={"TITLE": ["A"], "ARTIST": ["X"], "COMPOSER": ["Y"]})
    bad = Book(tmp_path / "b.m4b", duration=600)
    window.model.add(Row(good), Row(bad))
    window._refresh()
    wait(lambda: window.rows[1].remarks, 20)
    first, second = window.rows
    assert "It has no cover." in second.remarks and "It has no cover." not in first.remarks
    assert look.needs_attention(second) and "It has no title." in look.status_tip(second)
    window.store.setValue("Check/state", json.dumps({"kinds": ["title"], "hidden": []}))
    window._look_for_remarks()
    wait(lambda: second.remarks == ("It has no title.",), 20)
    second.status, second.detail = "Failed", "Broken"
    assert not look.needs_attention(second) and look.status_tip(second) == "Broken"


def test_everything_that_can_be_filled_in_has_a_name():
    assert not {*fill.ORDER, fill.COVER, fill.CHAPTERS} - set(LABELS)
