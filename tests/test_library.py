"""Metadata apart from the files: from one book to another, in a file, and what the app remembers."""

import json
import shutil

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog

from converter.audio.engine import Book, read_book
from converter.books import library
from converter.books.library import CHAPTERS, COVER, OTHER, PEOPLE, SERIES, TITLE, Library, Record
from converter.window.metadata_dialog import FIRST, KINDS, MetadataDialog
from test_app import drop, wait, window  # noqa: F401  (fixture)
from test_engine import TOOLS, cover, m4b  # noqa: F401  (fixture)

JPEG = b"\xff\xd8\xff" + b"x" * 5000


def book(place, title="Tale", duration=1000, chapters=(), **tags):
    made = Book(place, duration=duration, tags={"ALBUM": [title], "ARTIST": ["A B"]}, chapters=list(chapters))
    made.file_tags = {name: list(values) for name, values in made.tags.items()}
    for name, text in tags.items():
        made.set(name, text)
    return made


@pytest.fixture
def edited(tmp_path):
    found = book(tmp_path / "a.m4b", chapters=[(0, "One"), (500, "Two")], series="Set", part="2", GENRE="Fantasy",
                 narrator="C D")
    return found


def test_only_the_chosen_kinds(edited, tmp_path):
    record, other = Record.of(edited, JPEG), book(tmp_path / "b.m4b", narrator="Somebody", PUBLISHER="Own")
    changes = library.differences(record, other)
    assert list(changes) == [PEOPLE, SERIES, OTHER, CHAPTERS, COVER] and changes[PEOPLE] == [("narrator", "Somebody", "C D")]
    library.take(record, other, [CHAPTERS, SERIES])
    assert other.chapters == edited.chapters and (other.series, other.part) == ("Set", "2")
    assert other.narrator == "Somebody" and not other.genre and not other.has_cover
    library.take(record, other, library.KINDS)
    assert other.narrator == "C D" and other.genre == "Fantasy" and other.new_cover == JPEG
    assert other.get("PUBLISHER") == "Own" and not library.differences(record, other)


def test_the_same_recording(edited, tmp_path):
    record = Record.of(edited)
    assert record.fits(book(tmp_path / "x.m4b", "tale!")) and record.fits(book(tmp_path / "a.opus", "Other"))
    assert not record.fits(book(tmp_path / "x.m4b", "Other")) and not record.fits(book(tmp_path / "x.m4b", duration=1010))
    edited.set("title", "New name")
    assert Record.of(edited).fits(book(tmp_path / "x.m4b", "Tale"))      # what it was called before


def test_a_file_and_back(edited, tmp_path):
    record = Record.of(edited, JPEG)
    library.write(tmp_path / "m.json", [record])
    [again] = library.read(tmp_path / "m.json")
    assert again == record and len(list(tmp_path.iterdir())) == 1


@pytest.mark.parametrize("change", [
    {"tags": {"ALBUM": "Tale"}}, {"chapters": [[1]]}, {"chapters": [["a", "b"]]}, {"duration": "1"}, {"lost": []},
    {"cover": "?"}, {"title": None}, {"names": 5}])
def test_a_broken_file(edited, tmp_path, change):
    path = tmp_path / "m.json"
    library.write(path, [Record.of(edited)])
    data = json.loads(path.read_text("utf-8"))
    data["books"][0] |= change
    path.write_text(json.dumps(data), "utf-8")
    with pytest.raises(library.CannotRead):
        library.read(path)
    for text in ("[]", "{}", "no", '{"kind": "audiobook metadata"}'):
        path.write_text(text)
        with pytest.raises(library.CannotRead):
            library.read(path)


def test_the_library_remembers(edited, tmp_path):
    known, copy = Library(tmp_path / "data"), book(tmp_path / "player" / "a.m4b")
    assert not known.all() and not known.like(copy)
    known.put([Record.of(edited, JPEG)])
    known.put([Record.of(edited)])          # without a look at the cover
    [found] = Library(tmp_path / "data").like(copy)
    assert found.cover == JPEG and found.as_book().chapters == edited.chapters
    assert not known.like(edited)           # that is the book itself
    library.take(found, copy, library.KINDS)
    assert not known.like(copy)             # nothing would change
    known.forget([str(edited.path)])
    assert not known.all()


def ticks(dialog, row=0):
    return [kind for column, kind in enumerate(KINDS, FIRST) if dialog.table.item(row, column).checkState() == Qt.Checked]


def test_window_ticks(window, edited, tmp_path):  # noqa: F811
    books = [book(tmp_path / f"{n}.m4b", duration=length) for n, length in ((1, 1000), (2, 1000), (3, 1200))]
    dialog = MetadataDialog(books, [Record.of(edited)], TOOLS)
    assert ticks(dialog) == ticks(dialog, 1) == [PEOPLE, SERIES, CHAPTERS, OTHER] and not ticks(dialog, 2)
    dialog.sources[2].setCurrentIndex(dialog.sources[2].count() - 1)
    dialog._show(2)
    assert ticks(dialog, 2) == [PEOPLE, SERIES, OTHER]      # another recording has other times
    dialog.table.horizontalHeader().sectionClicked.emit(FIRST + KINDS.index(SERIES))
    assert ticks(dialog) == [PEOPLE, CHAPTERS, OTHER]
    dialog.table.selectRow(0)
    dialog.table.item(1, FIRST + KINDS.index(OTHER)).setCheckState(Qt.Unchecked)
    assert OTHER in ticks(dialog) and OTHER not in ticks(dialog, 1)
    dialog.table.selectAll()
    dialog.table.item(0, FIRST + KINDS.index(PEOPLE)).setCheckState(Qt.Unchecked)
    assert [kinds for _, _, kinds in dialog.chosen()] == [[CHAPTERS, OTHER], [CHAPTERS], [OTHER]]


def test_from_another_audiobook(window, m4b, tmp_path):  # noqa: F811
    target = book(tmp_path / "x.m4b", "Something", duration=read_book(m4b, TOOLS).duration)
    dialog = MetadataDialog([target], [], TOOLS)
    assert not dialog.chosen()
    dialog.read_file(m4b)
    wait(lambda: not dialog.work.busy)
    [(_, record, kinds)] = dialog.chosen()
    assert {TITLE, COVER, CHAPTERS} <= set(kinds) and record.cover


def test_offer_for_a_copy(window, m4b, tmp_path, monkeypatch):  # noqa: F811
    """From the first edit to the tags in the file on the player."""
    (tmp_path / "player").mkdir()
    copy, original = shutil.copy(m4b, tmp_path / "player" / m4b.name), m4b.read_bytes()
    drop(window, m4b)
    assert window.known_before.isHidden()
    window.rows[0].book.set_chapters([(0, "New"), (50, "Chapters")])
    window._edited(window.rows)
    wait(lambda: window.library.all())
    window._clear()
    drop(window, copy)
    assert not window.known_before.isHidden() and "this book" in window.known_before.text.text()
    monkeypatch.setattr(MetadataDialog, "exec", lambda dialog: True)
    window.known_before.action.click()
    assert window.rows[0].book.chapter_names == ["New", "Chapters"] and window.known_before.isHidden()
    window.update_tags()
    wait(lambda: not window.running)
    assert read_book(copy, TOOLS).chapter_names == ["New", "Chapters"] and m4b.read_bytes() == original


def test_edits_that_were_undone_are_forgotten(window, m4b):  # noqa: F811
    drop(window, m4b)
    window.rows[0].book.set("title", "Else")
    window._edited(window.rows)
    wait(lambda: window.library.all())
    window.undo()
    wait(lambda: not window.library.all())


def test_export(window, m4b, tmp_path, monkeypatch):  # noqa: F811
    drop(window, m4b)
    window.table.selectAll()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(tmp_path / "out.json"), ""))
    window.export_metadata()
    wait(lambda: not window.exporting.busy)
    [record] = library.read(tmp_path / "out.json")
    assert record.title == window.rows[0].book.title and record.cover.startswith(b"\xff\xd8")
