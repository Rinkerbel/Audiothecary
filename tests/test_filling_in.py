"""Tags from file names and side files, suggestions, another volume, and the check of all books."""

import json
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRect, QSettings, Qt
from PySide6.QtGui import QFontMetrics, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLabel

from converter.audio.engine import Book
from converter.books import checks, fill, library, name_parser, naming, settings, side_files, suggestions
from converter.window import app, check_dialog, fill_dialog, folding_list, look
from converter.window.check_dialog import CheckDialog
from converter.window.dialogs import TagEditor
from converter.window.fill_dialog import FIELDS, LABELS, FillDialog
from converter.window.table import Row
from converter.window.widgets import PADDING, wrap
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
    ("Wandering Lantern_ Harbour Nights, Vol. 26 [ABC]", "Some na Writer",
     {"series": "Wandering Lantern: Harbour Nights", "part": "26", "title": "Wandering Lantern: Harbour Nights, Vol. 26",
      "author": "Some na Writer"}),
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
    pattern = "{author}/{series}/{part} - {title}"
    assert name_parser.with_pattern(book, pattern) == {
        "author": "Some One", "series": "Tales", "part": "1", "title": "The Tale"}
    assert name_parser.with_pattern(book, "{skip} - {title}") == {"title": "The Tale"}
    assert name_parser.with_pattern(book, "{title} ({year})") == {}
    assert name_parser.modern("{series} {part:0} - {Part:2}") == "{series} {part} - {part}"
    with pytest.raises(ValueError, match="{part:x} is not known"):
        name_parser.check("{part:x} - {title}", [book])
    for wrong in ("{tittle}", "{title}{author}", "{title}%author%", "nothing", "{skip}"):
        with pytest.raises(ValueError):
            name_parser.compile_pattern(wrong)


def lanterns(count=4):
    return [named(f"Lantern_ Nights, Vol. {n} [ABC]", "Some Writer") for n in range(1, count + 1)]


def test_patterns_that_fit():
    books = [*lanterns(), named("Other Tale", "Some Writer")]
    found = name_parser.fitting(books)
    assert found[0][:2] == ("{author}/{title}", 5)
    assert found[1] == ("{author}/{series}, Vol. {part} [{skip}]", 4, {
        "author": "Some Writer", "series": "Lantern: Nights", "part": "1"})
    assert all(fits for _, fits, _ in found) and "{title} - {author}" not in [pattern for pattern, *_ in found]
    assert name_parser.fitting(books, ["{skip}/{title}", "{broken}"])[0][0] == "{skip}/{title}"
    assert name_parser.shown(books[4]) == "Some Writer/Other Tale"
    assert name_parser.shown(books[4], "{author}/{series}/{title}") == "books/Some Writer/Other Tale"


def test_a_pattern_from_a_file_name(window):
    books = [*lanterns(), named("Other Tale", "Some Writer")]
    dialog = FillDialog(books, window)
    dialog.table.selectRow(1)
    assert dialog.path.text().endswith("Some Writer/Lantern_ Nights, Vol. 2 [ABC]")
    for text, name in (("Some Writer", "author"), ("Lantern_ Nights", "series"), ("2 ", "part"), ("ABC", "skip")):
        dialog.path.setSelection(dialog.path.text().index(text), len(text))
        dialog.put(name)
        dialog.refresh()
    assert dialog.pattern.text() == "{author}/{series}, Vol. {part} [{skip}]"
    dialog.refresh()
    assert "fits 4 of 5" in dialog.about.text() and len(dialog.chosen()) == 12
    assert [dialog.table.horizontalHeaderItem(n).text() for n in range(dialog.table.columnCount())] == [
        "File name", "Title", "Author", "Narrator", "Series", "Part", "Genre", "Release date", "Publisher", "ASIN", "ISBN"]
    dialog.headings.sectionClicked.emit(4)
    assert {offer.name for offer in dialog.chosen()} == {"author", "part"}
    dialog.headings.sectionClicked.emit(4)
    dialog.accept()
    fill.apply(dialog.chosen())
    assert [book.part for book in books] == ["1", "2", "3", "4", ""] and books[3].series == "Lantern: Nights"
    # It is offered first the next time.
    again = FillDialog(lanterns(), window)
    again._fill_menu()
    menu = again.fitting.menu()
    assert [menu.table.item(1, column).text() for column in range(3)] == [
        "{author}/{series}, Vol. {part} [{skip}]", "4 of 4", "Author: Some Writer, Series: Lantern: Nights, Part: 1"]
    assert not again.pattern.text()
    assert menu.sizeHint().width() < sum(menu.table.sizeHintForColumn(column) for column in range(3)) + 60
    menu.take(1)
    assert again.pattern.text() == "{author}/{series}, Vol. {part} [{skip}]"
    menu.take(0)
    assert not again.pattern.text()


@pytest.mark.parametrize("pattern, chosen, name, wanted", [
    ("", "Tales 1", "title", "A Writer - {title}"),
    ("{author} - Tales 1", "Tales", "series", "{author} - {series} 1"),
    ("{author} - {title}", "Tales", "series", "{author} - {series} 1"),         # it takes the place of the title
    ("{title} - Tales 1", "Tales 1", "title", "A Writer - {title}"),            # another title, so it moves
    ("{author} - Tales 1", "Writer", "author", "A {author} - Tales 1"),
    ("", "Some", "author", "{author} Folder/{skip}/{skip}"),
    ("{author} Folder/{skip}/{skip}", " Tales 1", "title", "{author} Folder/{skip}/A Writer - {title}"),
    ("{title} by {author}", "A Writer", "author", "{author} - Tales 1"),        # a pattern for other names
    ("", "Deep/A Writer", "author", "{author} - Tales 1"),                      # a field is in one level
    ("{author} - {title}", " ", "series", "{author} - {title}")])
def test_marking_a_part_of_a_name(pattern, chosen, name, wanted):
    text = "Some Folder/Deep/A Writer - Tales 1"
    start = text.index(chosen)
    assert name_parser.mark(text, pattern, start, start + len(chosen), name) == wanted


@pytest.mark.parametrize("name, pattern, wanted", [
    ("Tales/TALES 02 - The Tale", "{series}/{series} {part} - {title}", {"series": "Tales", "part": "2", "title": "The Tale"}),
    ("02 - Tales 2", "{part} - {series} {part}", {"part": "2", "series": "Tales"}),
    ("02 - Tales 3", "{part} - {series} {part}", {}),
    ("Tales - Other 1", "{series} - {series} {part}", {}),
    ("A B - C - A B", "{series} - {title} - {series}", {"series": "A B", "title": "C"}),
    ("A - B - C - A - B", "{series} - {title} - {series}", {"series": "A - B", "title": "C"}),      # another split agrees
    ("Tale {Cliff Kirk}", "{title} {{narrator}}", {"title": "Tale", "narrator": "Cliff Kirk"}),
    ("Tale {Cliff Kirk}", "{title} {narrator}", {"title": "Tale", "narrator": "Cliff Kirk"}),
    ("{Cliff Kirk} - Tale", "{narrator} - {title}", {"title": "Tale", "narrator": "Cliff Kirk"}),
    ("A Writer - [Tale]", "{author} - {title}", {"author": "A Writer", "title": "[Tale]"})])
def test_a_field_more_than_once_and_brackets(name, pattern, wanted):
    assert name_parser.with_pattern(named(name), pattern) == wanted


def test_values_that_clash_are_shown(window):
    books = [named("Tales/Tales 1"), named("Tales/Tells 2")]
    dialog = FillDialog(books, window, pattern="{series}/{series} {part}")
    assert "fits 1 of 2" in dialog.about.text() and "two values" in dialog.about.text()
    assert cell(dialog, 1, "series").text() == "“Tales” or “Tells”" and {offer.book for offer in dialog.chosen()} == {books[0]}
    dialog.reject()


@pytest.mark.parametrize("selected", ["Cliff Kirk", "{Cliff Kirk}"])
def test_a_name_in_curly_brackets_can_be_selected(window, selected):
    books = [named("Tales 1 {Cliff Kirk}"), named("Tales 2 {Ann Lee}")]
    dialog = FillDialog(books, window)
    for text, name in (("Tales", "series"), ("1", "part"), (selected, "narrator")):
        dialog.path.setSelection(dialog.path.text().rindex(text), len(text))
        dialog.put(name)
        dialog.refresh()
    fill.apply(dialog.chosen())
    assert [(book.series, book.part, book.narrator) for book in books] == [
        ("Tales", "1", "Cliff Kirk"), ("Tales", "2", "Ann Lee")]


def cell(dialog, row, name):
    return dialog.table.item(row, fill_dialog.FIRST + fill_dialog.FIELDS.index(name))


def test_selecting_with_the_mouse_and_the_keyboard(window):
    dialog = FillDialog(lanterns(), window)
    dialog.show()
    path = dialog.path

    def middle(text):
        start = path.text().index(text)
        return path.rects(start, start + len(text))[0].center().toPoint()
    QTest.mouseDClick(path, Qt.LeftButton, pos=middle("Some Writer"))       # a folder, as one part
    assert path.selectedText() == "Some Writer"
    first, last = path.rects(*(path.text().index("Nights") + n for n in (0, 6)))[0], middle("Vol")
    QTest.mousePress(path, Qt.LeftButton, pos=first.topLeft().toPoint() + QPoint(1, 5))
    QTest.mouseMove(path, first.center().toPoint())
    QTest.mouseMove(path, QPoint(round(first.right()) - 1, last.y()))
    QTest.mouseRelease(path, Qt.LeftButton, pos=QPoint(round(first.right()) - 1, last.y()))
    assert path.selectedText() == "Nights"
    # The space beside the sign between two folders is no part of the text, so it has no color either.
    end = path.text().index("Some Writer") + len("Some Writer")
    for place in (end, end + 1):
        path.setSelection(end - 4, place - end + 4)
        right, y = path.rects(end - 4, place)[0].right(), middle("Some Writer").y()
        shot, chosen = path.grab().toImage(), path.palette().color(QPalette.Active, QPalette.Highlight)
        near = [shot.pixelColor(round(right) + more, y - 8) for more in (-2, 2)]
        assert near[0] == chosen and near[1] != chosen
    QTest.keyClick(path, Qt.Key_Home)
    QTest.keyClick(path, Qt.Key_Right, Qt.ShiftModifier)
    assert path.selectedText() == path.text()[0]
    dialog.table.selectRow(2)
    assert "Vol. 3" in path.text() and not path.hasSelectedText()
    dialog.reject()


def test_a_long_path_fits_in_a_small_window(window):
    """All of it can be reached, on several lines."""
    books = [named("The Harbour Lanterns 01 - Low Water (Unabridged) {Josef Lind}", "Books from the old computer/Maren Holt/Lanterns")]
    dialog = FillDialog(books, window)
    dialog.resize(760, 640)
    dialog.show()
    path, text = dialog.path, dialog.path.text()
    path.resize(300, path.heightForWidth(300))
    rects = path.rects(0, len(text))
    assert len(rects) > 1 and all(rect.right() <= 301 and rect.bottom() <= path.height() for rect in rects)
    dialog.reject()


@pytest.mark.parametrize("name, folders, pattern, wanted", [
    ("02 - The Tale {Cliff Kirk}", "Ann Lee/Tales", "",
     {"author": "Ann Lee", "series": "Tales", "part": "02", "title": "The Tale", "narrator": "Cliff Kirk"}),
    ("Tales 1 (2011)", "", "", {"title": "Tales 1", "DATE": "2011"}),
    ("Tales/TALES 02 - The Tale", "", "{series}/{series} {part} - {title}", {"series": "TALES", "part": "02", "title": "The Tale"}),
    ("The Tale", "", "{author} - {title}", {})])
def test_where_a_value_was_read(name, folders, pattern, wanted):
    book = named(name, folders)
    text = name_parser.shown(book, pattern, 3)
    values = name_parser.with_pattern(book, pattern) if pattern else name_parser.guess(book)
    spans = name_parser.spans(text, pattern, values)
    found = {field: text[start:end] for start, end, field in spans}
    assert {field: found.get(field) for field in wanted} == wanted and bool(found) == bool(wanted)
    assert all(one[1] <= other[0] for one, other in zip(spans, spans[1:]))


def test_choosing_a_part_replaces_what_is_there(window):
    books = lanterns(1)
    for book in books:
        book.set("author", "Old")
        book.set("series", "Old")
    dialog = FillDialog(books, window)
    text = "Lantern_ Nights"
    dialog.path.setSelection(dialog.path.text().index(text), len(text))
    dialog.put("series")
    dialog.refresh()
    assert [offer.new for offer in dialog.chosen() if offer.name == "series"] == ["Lantern: Nights"]
    dialog.pattern.clear()
    dialog.refresh()
    assert not {"series", "author"} & {offer.name for offer in dialog.chosen()}
    dialog.reject()


def test_old_and_new_values(window):
    books = lanterns(3)
    books[0].set("series", "Lanterns")
    books[1].set("part", "2")
    dialog = FillDialog(books, window)
    series, part = cell(dialog, 0, "series"), cell(dialog, 1, "part")
    assert series.text() == "Lanterns" and not series.font().bold()         # it has one, so it stays
    assert part.text() == "2" and not part.font().bold()
    assert cell(dialog, 0, "part").font().bold() and cell(dialog, 0, "ASIN").text() == "–"
    dialog.replace.setChecked(True)
    series = cell(dialog, 0, "series")
    assert series.text() == "Lantern: Nights" and series.font().bold() and series.data(fill_dialog.OLD) == "Lanterns"
    dialog.table.item(0, 0).setCheckState(Qt.Unchecked)
    assert cell(dialog, 0, "series").text() == "Lanterns" and cell(dialog, 0, "part").text() == "–"
    assert "2 of 3 books change" in dialog.note.text() and dialog.headings.some
    dialog.headings.sectionClicked.emit(0)
    assert len({id(offer.book) for offer in dialog.chosen()}) == 3
    dialog.headings.sectionClicked.emit(0)
    assert not dialog.chosen() and not dialog.box.button(QDialogButtonBox.Ok).isEnabled()
    dialog.reject()


def test_the_columns_can_be_dragged(window):
    dialog = FillDialog(lanterns(), window)
    dialog.show()
    headings = dialog.headings
    edge, before = headings.sectionViewportPosition(1) + headings.sectionSize(1) - 1, headings.sectionSize(1)
    QTest.mousePress(headings.viewport(), Qt.LeftButton, pos=QPoint(edge, 8))
    QTest.mouseMove(headings.viewport(), QPoint(edge + 40, 8))
    QTest.mouseRelease(headings.viewport(), Qt.LeftButton, pos=QPoint(edge + 40, 8))
    assert headings.sectionSize(1) == before + 40 and not dialog.off
    for column in (0, 1):
        dialog.table.setColumnWidth(column, 5)
        rect = QRect(0, 0, headings.sectionSize(column), headings.height())
        assert rect.contains(headings.box(rect, column))        # the box is always there
    dialog.reject()


def test_a_column_gets_as_wide_as_the_old_value(window):
    books = lanterns(1)
    books[0].set("series", "A much longer name of a series than the one in the name of the file")
    dialog = FillDialog(books, window)
    dialog.replace.setChecked(True)
    column = fill_dialog.FIRST + fill_dialog.FIELDS.index("series")
    dialog.table.resizeColumnToContents(column)
    old = dialog.table.item(0, column).data(fill_dialog.OLD)
    small = dialog.table.itemDelegate()._small(dialog.table.font())
    assert dialog.table.columnWidth(column) >= QFontMetrics(small).horizontalAdvance(old) + 2 * PADDING
    dialog.reject()


def test_names_that_begin_the_same():
    start = FillDialog._same_start
    names = [f"Maren Holt - The Harbour Lanterns 0{n} - Tale {n}.m4b" for n in (1, 2)]
    assert names[0][start(names):] == "01 - Tale 1.m4b"
    assert start(names[:1]) == start(["Tale 1", "Tale 2"]) == start(["One", "Two"]) == 0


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


def test_what_was_exported(book, tmp_path):
    """Next to the book, or in the folder around it for several books. Only what is about this one."""
    book.duration = 1000
    whole = Book(Path("D:/old/tale.m4b"), duration=1001, chapters=[(0, "One"), (400, "Two"), (800, "Three")])
    for name, text in {"title": "The Tale", "author": "Ann", "series": "Tales", "part": "2", "GENRE": "Fantasy", "MOOD": "x"}.items():
        whole.set(name, text)
    other = Book(Path("D:/old/other.m4b"), duration=1000, tags={"ALBUM": ["Other"]})
    folder = book.path.parent
    for place in (folder / "The Tale.json", folder.parent / "2 books.json"):
        library.write(place, [library.Record.of(other), library.Record.of(whole, b"\xff\xd8picture")])
        assert found(book) == {"title": "The Tale", "author": "Ann", "series": "Tales", "part": "2", "GENRE": "Fantasy"}
        offers = {offer.name: offer for offer in fill.offers([book])}
        assert offers["title"].source == place.name and len(offers[fill.CHAPTERS].value) == 3
        place.unlink()
    assert not fill.apply(list(offers.values())) and book.new_cover == b"\xff\xd8picture" and book.chapters == whole.chapters
    library.write(folder / "x.json", [library.Record.of(other)])
    assert not found(book) and not side_files.read(book).problems
    (folder / "x.json").write_text('{"kind": "audiobook metadata", "version": 1, "books": [5]}')
    assert "x.json could not be read" in side_files.read(book).problems[0]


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
    # What has no column is below the list, with the names of the files.
    details = dialog.details
    assert details.text.toPlainText() == "Once & then" and details.box.text() == "Also from metadata.json"
    assert details.chapters.text() == "3" and "series" in details.about.text()
    details.box.click()
    assert not {"DESCRIPTION", fill.CHAPTERS} & {offer.name for offer in dialog.chosen()} and dialog.chosen()
    assert not details.text.toPlainText()
    dialog.table.item(0, 0).setCheckState(Qt.Unchecked)
    assert not dialog.chosen() and not dialog.box.button(QDialogButtonBox.Ok).isEnabled()
    dialog.pattern.setText("{nothing}")
    dialog.refresh()
    assert not dialog.offers and "{nothing} is not known" in dialog.about.text()
    dialog.reject()


def test_a_cell_is_edited(window, book):
    """What somebody types counts more than the names of the files, and stays when those are read in another way."""
    (book.path.parent / "metadata.json").write_text(json.dumps({"title": "Other", "part": "2", "genres": ["One", "Two"]}))
    book.set("title", "Mine")
    book.set("author", "Ann")
    dialog = FillDialog([book], window)
    dialog.show()
    dialog.replace.setChecked(True)

    def edit(name, text):
        dialog.table.setCurrentItem(cell(dialog, 0, name))
        dialog.table.editItem(cell(dialog, 0, name))
        field = dialog.table.indexWidget(dialog.table.currentIndex())
        before = field.text()
        field.selectAll()
        QTest.keyClicks(field, text) if text else QTest.keyClick(field, Qt.Key_Delete)
        QTest.keyClick(field, Qt.Key_Return)
        return before

    def chosen():
        return {offer.name: offer.new for offer in dialog.chosen()}
    assert chosen()["title"] == "Other" and edit("title", "Mine") == "Other"
    assert "title" not in chosen() and cell(dialog, 0, "title").text() == "Mine" and not cell(dialog, 0, "title").font().bold()
    assert edit("narrator", "Bob") == "" and chosen()["narrator"] == "Bob" and cell(dialog, 0, "narrator").font().bold()
    assert edit("author", "") == "Ann" and chosen()["author"] == "" and cell(dialog, 0, "author").text() == "–"
    assert edit("GENRE", "Three") == r"One\\Two" and chosen()["GENRE"] == "Three"
    dialog.pattern.setText("{title}")
    dialog.refresh()
    assert "title" not in chosen() and chosen()["narrator"] == "Bob"
    dialog.switch(1 + FIELDS.index("narrator"))
    assert "narrator" not in chosen() and not cell(dialog, 0, "narrator").flags() & Qt.ItemIsEditable
    fill.apply(dialog.chosen())
    assert (book.title, book.author, book.narrator, book.genre) == ("Mine", "", "", "Three")
    dialog.reject()


def test_what_goes_first(window, book, monkeypatch, tmp_path):
    """The file name or the files next to a book, and nothing of those while their box is off."""
    monkeypatch.setattr(settings, "store", QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    (book.path.parent / "metadata.json").write_text(json.dumps(
        {"title": "Tales, Vol. 2", "narrators": ["R Eader", "S Peaker"], "publisher": "Quay", "description": "New"}))
    for name, text in {"title": "Tales, Vol. 2", "narrator": "R Eader; S Peaker"}.items():
        book.set(name, text)
    dialog = FillDialog([book], window)
    dialog.show()
    dialog.replace.setChecked(True)
    first = dialog.details.first

    def chosen():
        return {offer.name: offer.new for offer in dialog.chosen()}
    assert chosen() == {"PUBLISHER": "Quay", "DESCRIPTION": "New"}       # the same readers with another sign are no change
    assert first.isVisible() and first.currentText() == "metadata.json before the file name"
    assert "Not used: tale" in cell(dialog, 0, "title").toolTip()
    first.setCurrentIndex(1)
    first.activated.emit(1)
    assert chosen() == {"title": "tale", "PUBLISHER": "Quay", "DESCRIPTION": "New"}
    assert "Not used: Tales, Vol. 2" in cell(dialog, 0, "title").toolTip()
    dialog.reject()
    dialog = FillDialog([book], window)
    dialog.show()
    assert dialog.details.first.currentIndex() == 1         # it is remembered
    dialog.details.first.setCurrentIndex(0)
    dialog.details.first.activated.emit(0)
    dialog.replace.setChecked(True)
    dialog.details.box.click()
    assert chosen() == {"title": "tale"} and not dialog.details.first.isVisible() and not dialog.details.about.text()
    dialog.reject()


def test_the_line_beside_the_files_is_shortened(window, book):
    (book.path.parent / "metadata.json").write_text(json.dumps(ABS))
    dialog = FillDialog([book], window)
    dialog.show()
    about = dialog.details.about
    dialog.resize(dialog.minimumSizeHint().width(), 600)
    QApplication.processEvents()
    assert QLabel.text(about).endswith("…") and about.text().endswith("from there too.") and about.toolTip()
    dialog.resize(2000, 600)
    QApplication.processEvents()
    assert QLabel.text(about) == about.text() and not about.toolTip()
    dialog.reject()


def test_what_is_below_the_list_is_edited(window, book):
    """The language, subtitle and description, also of a book with nothing next to it. Typing is one step to undo."""
    dialog = FillDialog([book], window)
    dialog.show()
    details = dialog.details
    assert details.isVisible() and details.cover.isVisible()
    dialog.switch(1 + FIELDS.index("title"))         # its name is one
    assert not dialog.chosen()
    QTest.keyClicks(details.fields["LANGUAGE"], "Old Dutch ")
    details.text.setPlainText("A tale.\n\nOf two parts.")
    chosen = {offer.name: offer.new for offer in dialog.chosen()}
    assert chosen == {"LANGUAGE": "Old Dutch", "DESCRIPTION": "A tale.\n\nOf two parts."}
    assert details.fields["LANGUAGE"].text() == "Old Dutch " and details.fields["LANGUAGE"].font().bold()
    dialog.undo()
    assert [offer.name for offer in dialog.chosen()] == ["LANGUAGE"] and not details.text.toPlainText()
    dialog.undo()
    assert not dialog.chosen() and not details.fields["LANGUAGE"].text()
    dialog.undo(redo=True)
    details.box.click()         # that box is only about the files next to the book
    assert len(dialog.chosen()) == 1 and not details.fields["LANGUAGE"].isReadOnly()
    dialog.table.item(0, 0).setCheckState(Qt.Unchecked)
    assert not dialog.chosen()
    details.text.setPlainText("Another.")       # which ticks the book again
    assert len(dialog.chosen()) == 2 and dialog.table.item(0, 0).checkState() == Qt.Checked
    dialog.undo()
    assert not dialog.chosen() and dialog.table.item(0, 0).checkState() == Qt.Unchecked
    dialog.undo(redo=True)
    assert len(dialog.chosen()) == 2 and dialog.table.item(0, 0).checkState() == Qt.Checked
    dialog.undo()
    dialog.table.item(0, 0).setCheckState(Qt.Checked)
    fill.apply(dialog.chosen())
    assert book.get("LANGUAGE") == "Old Dutch"
    dialog.reject()


def test_the_cover_can_be_changed(window, m4b, monkeypatch):
    """With the menu of the list. Nothing changes before OK."""
    drop(window, m4b)
    book, asked = window.rows[0].book, []

    def look_up(as_filled, parent, then):
        asked.append(as_filled.title)
        then(b"\x89PNGnew")
    dialog = FillDialog([book], window, tools=window.tools, look_up=look_up)
    dialog.show()
    picture = dialog.details.cover
    wait(lambda: not picture.picture.isNull())
    dialog._type(0, "title", "Typed")

    def menu():
        return {action.text(): action for action in dialog._cover_menu().actions()}
    assert list(menu()) == [action.text() for action in window._cover_menu().actions()]
    assert all(action.isEnabled() for action in menu().values())
    dialog.details.box.click()
    dialog.table.item(0, 0).setCheckState(Qt.Unchecked)
    assert all(action.isEnabled() for action in menu().values())
    menu()["Remove cover"].trigger()
    assert picture.picture.isNull() and not menu()["Remove cover"].isEnabled() and book.has_cover
    menu()["Look up cover online…"].trigger()
    assert asked == ["Typed"] and book.new_cover is None and book.title != "Typed"
    [offer] = [offer for offer in dialog.chosen() if offer.name == fill.COVER]
    dialog.undo()
    fill.apply(dialog.chosen())
    assert not book.has_cover and offer.value.read_bytes() == b"\x89PNGnew"
    dialog.reject()


def test_a_click_chooses_a_cell_and_the_next_one_edits_it(window, book):
    dialog = FillDialog([book], window)
    dialog.show()
    dialog.activateWindow()
    table = dialog.table

    def click(name, how=QTest.mouseClick):
        how(table.viewport(), Qt.LeftButton, Qt.NoModifier, table.visualItemRect(cell(dialog, 0, name)).center())

    def edited():
        return table.state() == table.State.EditingState
    click("author")
    assert not edited() and not table.click_wait.isActive() and table.currentColumn() == 1 + FIELDS.index("author")
    click("author")
    wait(edited)
    QTest.keyClick(table.indexWidget(table.currentIndex()), Qt.Key_Escape)
    click("narrator", QTest.mouseDClick)
    assert edited()
    dialog.reject()


def test_the_chosen_part_counts_more_than_a_file(window, book):
    (book.path.parent / "metadata.json").write_text(json.dumps({"title": "Other"}))
    dialog = FillDialog([book], window)
    assert cell(dialog, 0, "title").text() == "Other"
    dialog.path.setSelection(dialog.path.text().rindex("tale"), 4)
    dialog.put("title")
    dialog.refresh()
    assert [(offer.new, offer.source) for offer in dialog.chosen() if offer.name == "title"] == [("tale", fill.FILE_NAME)]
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
    books[1].set("GENRE", "Weird; Isekai")
    genres = suggestions.values("GENRE", books)
    assert genres[:3] == ["Weird", "fantasy", "Isekai"] and not any(";" in genre for genre in genres)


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
    edit.clear()
    QTest.keyClicks(edit, "Horror; Drama; urb")
    assert completer.completionCount() == 1 and completer.currentCompletion() == "Horror; Drama; Urban Fantasy"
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


def saga(*parts, **tags):
    """Volumes of one series that have everything."""
    name = "Wandering Lantern: Harbour Nights"
    return [good(**{"title": f"{name}, Vol. {part}", "series": name, "part": str(part), "GENRE": "Fantasy", "PUBLISHER": "P Ublisher",
                    "LANGUAGE": "English", "ASIN": f"B0{part:08}", **tags}) for part in parts]


def fixes(*books, kinds=None):
    return [(book, *change) for book, remark in checks.check(list(books), kinds) for change in remark.fix]


def test_a_whole_series_without_remarks():
    assert not remarks(*saga(*range(1, 9)))


def test_typing_errors_in_a_series():
    books = saga(*range(1, 9))
    right = [book.title for book in books]
    books[2].set("title", "Wandering Lantren: Harbour Nights, Vol. 3")
    books[3].set("title", "Wandering Lantern: Harbour Nights 4")
    books[4].set("series", "Wandering Lantern: Harbor Nights")
    books[5].set("series", "Wandering Lantern")
    books[6].set("series", "")
    books[6].set("part", "")
    assert [entry[1:] for entry in fixes(*books)] == [
        ("title", right[2]), ("title", right[3]), ("series", books[0].series), ("series", books[0].series),
        ("series", books[0].series), ("part", "7")]
    assert len(checks.fix(checks.check(books))) == 5
    assert not remarks(*books) and [book.title for book in books] == right


def test_other_series_are_no_typing_errors():
    books = saga(1, 2, 3) + [good(title=f"Wandering Lantern: Mountain Days, Vol. {n}", series="Wandering Lantern: Mountain Days",
                                  part=str(n)) for n in (1, 2, 3)]
    books += [good(title=f"Wandering Lantern {n}", series="Wandering Lantern", part=str(n)) for n in (1, 2)]
    books += [good(title=f"Some Name {n}", series=name, part=str(n)) for n, name in enumerate(("Part Two", "Part Tow"), 1)]
    assert [remark.text for _, remark in checks.check(books)] == [
        "The series is “Part Tow”, but “Part Two” in another book by the same author."]
    # A name that goes on can be another series, so nothing is changed without asking.
    later = [good(title=f"Tale {n}", series=name, part=str(n)) for n, name in enumerate(("Lantern", "Lantern", "Lantern: Later"))]
    assert remarks(*later) == [("spelling", "series")] and not fixes(*later)
    later[2].set("series", "The Lantern Series")
    assert fixes(*later) == [(later[2], "series", "Lantern")]
    own = saga(1, 2, 3, 4)
    own[3].set("title", "The Last Harbour")       # a title of its own
    assert not remarks(*own)


def test_the_part_and_the_title():
    books = saga(1, 2, 3)
    books[2].set("part", "13")
    assert fixes(*books) == [(books[2], "part", "3")]


def test_what_only_the_others_of_a_series_have():
    books = saga(*range(1, 7))
    for name in ("PUBLISHER", "ASIN", "narrator"):
        books[1].set(name, "")
    books[2].set("LANGUAGE", "Dutch")
    found = checks.check(books)
    assert [(book, remark.kind, remark.field, remark.fix) for book, remark in found] == [
        (books[1], "missing", "narrator", (("narrator", "R Eader"),)),
        (books[1], "missing", "PUBLISHER", (("PUBLISHER", "P Ublisher"),)), (books[1], "missing", "ASIN", ()),
        (books[2], "differs", "LANGUAGE", (("LANGUAGE", "English"),))]
    assert found[2][1].text == f"It has no ASIN, but all 5 other books of {books[0].series} have one."
    # Another narrator from some volume on is usual, and a field that only some have is no remark.
    others = saga(*range(1, 7))
    others[5].set("narrator", "Somebody New")
    for book in others[2:]:
        book.set("PUBLISHER", "")
    assert not remarks(*others)
    genres = saga(1, 2, 3, 4, 5, 6, GENRE="Fantasy\\\\Isekai")
    genres[1].set("GENRE", "Isekai\\\\Fantasy")
    assert not remarks(*genres)


def test_fixing_several_books_at_once(window):
    books = saga(*range(1, 8))
    for book in books[:3]:
        book.set("PUBLISHER", "")
    books[4].has_cover = False
    window.model.add(*map(Row, books))
    window.history.edited(window.rows)
    dialog = CheckDialog(books, None, (), window)
    changed, opened = [], []
    dialog.fixed.connect(lambda which: (changed.append(which), window._edited(
        [row for row in window.rows if row.book in which], "Fixed by the check")))
    dialog.edit.connect(lambda which, field: opened.append((which, field)))
    assert [remark.kind for _, remark in dialog.found] == ["missing", "missing", "missing", "cover"]
    assert dialog.lines[0].text(2) == "Publisher: P Ublisher"
    dialog.select_fixes()
    assert dialog.fix.text() == "Fix (3)"
    dialog.open_books()
    assert opened == [(books[:3], "PUBLISHER")]
    dialog.select_fixes()
    dialog.fix.click()
    assert changed == [books[:3]] and len(dialog.found) == 1 and not dialog.choose_fixes.isEnabled()
    window.undo()       # one step for all
    assert [book.get("PUBLISHER") for book in books[:4]] == ["", "", "", "P Ublisher"]


def test_the_check_has_a_header_for_every_book_or_kind_of_remark(window, monkeypatch):
    books = saga(*range(1, 8))
    for book in books[:3]:
        book.set("PUBLISHER", "")
        book.has_cover = False
    dialog = CheckDialog(books, None, (), window)
    assert dialog.order.currentText() == "By what to do"
    dialog.order.setCurrentIndex(1)
    opened, tree = [], dialog.list
    dialog.edit.connect(lambda which, field: opened.append((which, field)))
    dialog.show()

    def headers():
        found = [tree.topLevelItem(n) for n in range(tree.topLevelItemCount())]
        return [(item.text(0), item.data(0, folding_list.MORE), item.isExpanded()) for item in found]
    assert headers() == [(book.title, "2 remarks", True) for book in books[:3]]
    assert tree.isColumnHidden(1) and dialog.lines[0].text(0) == dialog.found[0][1].text
    # A header stands for what is below it, and stays closed when the list is made again.
    tree.topLevelItem(1).setExpanded(False)
    dialog.select([2])
    assert tree.topLevelItem(1).isSelected() and dialog._selected() == dialog.found[2:4]
    tree.itemDoubleClicked.emit(tree.topLevelItem(1), 0)
    assert opened == [([books[1]], "")] and [there for _, _, there in headers()] == [True, False, True]
    dialog.select_fixes()
    assert dialog.fix.text() == "Fix (3)" and tree.topLevelItem(1).isExpanded()
    # In the other order, what the app can fix comes first. A double click on such a header only opens or closes it.
    dialog.order.setCurrentIndex(0)
    assert headers() == [("Can be fixed for you", "3 remarks", True), ("Missing data", "3 remarks", True)] and not tree.isColumnHidden(1)
    tree.itemDoubleClicked.emit(tree.topLevelItem(1), 0)
    assert len(opened) == 1 and not tree.topLevelItem(1).isExpanded()
    tree.topLevelItem(1).setExpanded(True)
    dialog.select([4])
    tree.itemDoubleClicked.emit(dialog.lines[4], 0)
    assert opened[1:] == [([books[1]], "cover")]
    monkeypatch.setattr(check_dialog, "MANY", 2)
    dialog.closed.clear()
    dialog.refresh()
    assert not any(there for _, _, there in headers())


def test_ignored_remarks_are_at_the_bottom(window):
    books = saga(*range(1, 8))
    for number, book in enumerate(books):
        book.path = Path(f"{number}.m4b")
    for book in books[:3]:
        book.set("PUBLISHER", "")
        book.has_cover = False
    dialog = CheckDialog(books, None, (), window)
    dialog.order.setCurrentIndex(1)
    tree = dialog.list
    gone = dialog.found[:3]
    dialog.select([0, 1, 2])
    dialog.ignore.click()
    last = tree.topLevelItem(tree.topLevelItemCount() - 1)
    assert dialog.ignored == gone and not [entry for entry in dialog.found if entry in gone] and "3 ignored" in dialog.count.text()
    assert last.text(0) == "Ignored" and not last.isExpanded()
    assert [last.child(n).text(0) for n in range(last.childCount())] == [book.title for book in books[:2]]
    # Opening everything leaves it closed. Selecting all with a fix leaves the ignored ones alone.
    tree.fold_button.click()
    tree.fold_button.click()
    assert tree.topLevelItem(0).isExpanded() and not last.isExpanded()
    dialog.select_fixes()
    assert not [entry for entry in dialog._selected() if entry in gone]
    tree.clearSelection()
    last.setSelected(True)
    assert dialog._selected() == gone and dialog.ignore.text() == "Stop ignoring"
    dialog.ignore.click()
    assert not dialog.hidden and len(dialog.found) == 6 and tree.topLevelItem(tree.topLevelItemCount() - 1).text(0) != "Ignored"


def test_what_there_is_to_do(window):
    book = good(narrator="")
    book.chapters = [(0, "One"), (1, "Two"), (60, "Three")]
    found = {remark.text: checks.to_do(remark) for _, remark in checks.check([book])}
    assert found["It has no narrator."] == checks.FILL_IN
    assert next(where for text, where in found.items() if "shorter than" in text) == checks.LOOK
    assert checks.to_do(checks.Remark("lookup", "Nothing was found.", "online")) == checks.GO_ON
    assert checks.to_do(checks.Remark("chapters", "Not finished.", "listen")) == checks.GO_ON
    assert checks.to_do(checks.Remark("gaps", "Part 3 is not in the list.", "part")) == checks.FIND


def test_menus_with_checkboxes_stay_open(window):
    dialog = CheckDialog([good()], None, (), window)
    dialog.show()
    for menu in (dialog.what.menu(), window.table.column_menu(),
                 next(action.menu() for action in window.series.menu().actions() if action.text() == "Show for each book")):
        action = next(action for action in menu.actions() if action.isCheckable() and action.isEnabled())
        was = action.isChecked()
        menu.popup(window.mapToGlobal(window.rect().center()))
        QTest.mouseClick(menu, Qt.LeftButton, Qt.NoModifier, menu.actionGeometry(action).center())
        assert menu.isVisible() and action.isChecked() != was
        menu.setActiveAction(action)
        QTest.keyClick(menu, Qt.Key_Space)
        assert menu.isVisible() and action.isChecked() == was
        menu.close()


def test_new_kinds_are_on_for_old_settings(window):
    window.store.setValue("Check/state", json.dumps({"kinds": ["title"], "hidden": []}))
    assert set(window._stored_checks()["kinds"]) == {"title", "style", "missing", "differs"}
    window.store.setValue("Check/state", json.dumps({"kinds": ["title"], "known": list(checks.KINDS), "hidden": []}))
    assert window._stored_checks()["kinds"] == ["title"]


def test_many_books_are_checked_quickly():
    import time
    books = [good(title=f"Tale {n}", author=f"Author {chr(97 + n % 26) * 5} {n}", series=f"S{n // 5}", part=str(n % 5 + 1))
             for n in range(1500)]
    start = time.monotonic()
    checks.check(books, checks.KINDS)
    assert time.monotonic() - start < 20        # about a second, but not on a busy computer


def test_the_window_for_the_check(window):
    book = good(narrator="")
    dialog = CheckDialog([book], None, (), window)
    opened = []
    dialog.edit.connect(lambda books, field: opened.append(field))
    assert len(dialog.found) == 1
    dialog.open_books()
    assert opened == ["narrator"]
    dialog.ignore_selected()
    assert not dialog.found and "1 ignored" in dialog.count.text()
    again = CheckDialog([book], dialog.kinds, [list(entry) for entry in dialog.hidden], window)
    assert not again.found
    again.select([0])
    assert again.ignore.text() == "Stop ignoring"
    again.ignore.click()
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
        self.select([row])
        self.open_books()
        self.ignore_selected()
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


@pytest.mark.parametrize("years", ["", "2006 ", "2006; 2010 ", "2006, 2010 ", "2006-2010 ", "2006 and 2010 by "])
def test_swapped_names_are_seen_from_the_copyright(years):
    line = f"\xa9{years}A Writer; English translation by Some Press (P)2022 Some Audio"
    wrong, right = names("Wrong", "R Eader, S Peaker", "A Writer"), names("Right", "A Writer", "R Eader, S Peaker")
    for book in (wrong, right):
        book.set("COPYRIGHT", line)
    assert swapped(wrong) == ["Wrong"] and not swapped(right)


def test_swapping_from_the_check(window, m4b, monkeypatch):
    drop(window, m4b)
    book = window.rows[0].book
    book.set("author", "R Eader")
    book.set("narrator", "A Writer")
    book.set("COMMENT", "Read by R Eader")

    def run(self):
        self.select([next(n for n, (_, remark) in enumerate(self.found) if remark.kind == "swapped")])
        self.fix.click()
        assert not any(remark.kind == "swapped" for _, remark in self.found)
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
    window.store.setValue("Check/state", json.dumps({"kinds": ["title"], "known": list(checks.KINDS), "hidden": []}))
    window._look_for_remarks()
    wait(lambda: second.remarks == ("It has no title.",), 20)
    second.status, second.detail = "Failed", "Broken"
    assert not look.needs_attention(second) and look.status_tip(second) == "Broken"


def test_everything_that_can_be_filled_in_has_a_name():
    assert not {*fill.ORDER, fill.COVER, fill.CHAPTERS} - set(LABELS)


def test_patterns_of_older_versions():
    book = named("01 - The Tale", "Some One/Tales")
    old, new = "%Author%/%series%/%part% - %title%", "{author}/{series}/{part} - {title}"
    assert name_parser.modern(old) == new and name_parser.modern("100% {title} 5%") == "100% {title} 5%"
    assert name_parser.with_pattern(book, old) == name_parser.with_pattern(book, new) != {}
    assert name_parser.with_pattern(book, "{author}/%series%/{skip} - %title%")["title"] == "The Tale"


def test_saved_patterns_have_the_new_form(tmp_path):
    from PySide6.QtCore import QSettings
    store = QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat)
    store.setValue("Fill/patterns", json.dumps(["%title% [%skip%]", "{title} [{skip}]", 5, "%author% - %title%"]))
    assert settings.load_patterns(store) == ["{title} [{skip}]", "{author} - {title}"]
    settings.save_pattern(store, "%author% - %title%")
    assert settings.load_patterns(store) == ["{author} - {title}", "{title} [{skip}]"]


@pytest.mark.parametrize("name, pattern, wanted", [
    ("The Tale {Porter}", "{title} {Porter}", {"title": "The Tale"}),          # not a field, but it is in the name
    ("The Tale {Ray Porter}", "{title} {{narrator}}", {"title": "The Tale", "narrator": "Ray Porter"}),
    ("100% Tale", "100% {title}", {"title": "Tale"}), ("50%off% Tale", "50%off% {title}", {"title": "Tale"}),
    ("5%Tale", "5%{title}", {"title": "Tale"}), ("A {b} (2012)", "{title} (%year%)", {"title": "A {b}", "DATE": "2012"})])
def test_braces_and_percent_signs_in_names(name, pattern, wanted):
    book = named(name)
    name_parser.check(pattern, [named("Other"), book])
    assert name_parser.with_pattern(book, pattern) == wanted


def test_an_unknown_field_is_told():
    for wrong in ("{title} {tittle}", "{title} %tittle%"):
        with pytest.raises(ValueError, match="tittle. is not known"):
            fill.offers([named("The Tale")], wrong)


def test_names_and_tags_go_both_ways():
    """What a pattern writes, the same pattern reads again."""
    book = named("x")
    for name, value in {"title": "The Tale", "author": "Some One", "series": "Tales", "part": "2", "narrator": "Ray Porter",
                        "DATE": "2012", "ASIN": "B012345678"}.items():
        book.set(name, value)
    for pattern in [*naming.FILE_NAMES, "{series} {part} - {series} - {title} {{narrator}}", "{title} {{narrator}} ({series} {part})", "{author} - {series}, Vol. {part} - {title} ({year}) [{asin}] {{narrator}}"]:
        made = named(naming.file_name(pattern, book, "x"))
        read = name_parser.with_pattern(made, pattern)
        assert read and all(book.get(name) == value or name == "DATE" for name, value in read.items()), pattern
    assert set(naming.PLACES) | {"skip"} == set(name_parser.PLACES)
