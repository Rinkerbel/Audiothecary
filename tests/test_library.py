"""Metadata apart from the files: from one book to another, in a file, and what the app remembers."""

import json
import shutil
import threading
import time

import pytest
from mutagen.mp4 import MP4
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QPushButton

from converter.audio.engine import Book, read_book, read_cover
from converter.books import library
from converter.books.library import CHAPTERS, COVER, OTHER, PEOPLE, SERIES, TITLE, Known, Library, Record
from converter.window.metadata_dialog import FIRST, KINDS, MetadataDialog
from converter.window.widgets import wrap
from test_app import change_originals, drop, wait, window  # noqa: F401  (fixture)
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


def like(known, book):
    return [offer.title for offer in library.offers([book], [], known)]


def test_the_library_remembers(edited, tmp_path):
    known, copy = Library(tmp_path / "data"), book(tmp_path / "player" / "a.m4b")
    assert not known.all() and not like(known, copy)
    known.put([Record.of(edited, JPEG)])
    known.put([Record.of(edited)])          # without a look at the cover
    [found] = Library(tmp_path / "data").all()
    assert like(known, copy) and found.cover == JPEG and found.as_book().chapters == edited.chapters
    edited.has_cover = True
    assert not like(known, edited)           # that is the book itself
    library.take(found, copy, library.KINDS)
    assert not like(known, copy)             # nothing would change
    known.forget([str(edited.path)])
    assert not known.all()


def ticks(dialog, row=0):
    return [kind for column, kind in enumerate(KINDS, FIRST) if dialog.table.item(row, column).checkState() == Qt.Checked]


def test_window_ticks(window, edited, tmp_path):  # noqa: F811
    books = [book(tmp_path / f"{n}.m4b", duration=length) for n, length in ((1, 1000), (2, 1000), (3, 1200))]
    dialog = MetadataDialog(books, [Known.of(Record.of(edited), library.EDITED)], TOOLS)
    assert ticks(dialog) == ticks(dialog, 1) == [PEOPLE, SERIES, CHAPTERS, OTHER]
    assert ticks(dialog, 2) == [SERIES, OTHER]      # another recording has other times, and maybe another narrator
    dialog.table.horizontalHeader().sectionClicked.emit(FIRST + KINDS.index(SERIES))
    assert ticks(dialog) == [PEOPLE, CHAPTERS, OTHER]
    dialog.table.selectRow(0)
    dialog.table.item(1, FIRST + KINDS.index(OTHER)).setCheckState(Qt.Unchecked)
    assert OTHER in ticks(dialog) and OTHER not in ticks(dialog, 1)
    dialog.table.selectAll()
    dialog.table.item(0, FIRST + KINDS.index(PEOPLE)).setCheckState(Qt.Unchecked)
    assert [kinds for _, _, kinds in dialog.chosen()] == [[CHAPTERS, OTHER], [CHAPTERS], [OTHER]]
    buttons = {button.text(): button for button in dialog.findChildren(QPushButton)}
    buttons["All"].click()
    assert ticks(dialog) == [PEOPLE, SERIES, CHAPTERS, OTHER] and ticks(dialog, 2) == [PEOPLE, SERIES, CHAPTERS, OTHER]
    buttons["None"].click()
    assert not dialog.chosen()
    buttons["Suggested"].click()
    assert ticks(dialog, 1) == [PEOPLE, SERIES, CHAPTERS, OTHER] and ticks(dialog, 2) == [SERIES, OTHER]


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
    change_originals(window)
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


# ---------------------------------------------------------------- what is offered for books that were just added

def named(path, length=2000, **tags):
    """A long book with these tags, and none of its own."""
    found = book(path, duration=length)
    found.tags = {}
    for name, text in tags.items():
        found.set(name, text)
    found.file_tags = {name: list(values) for name, values in found.tags.items()}
    found.chapters = []
    return found


def test_what_is_offered(edited, tmp_path):
    known = Library(tmp_path / "data")
    whole = named(tmp_path / "whole.m4b", title="Tale", author="Ann", narrator="Bob", series="Tales")
    whole.chapters = [(0, "One"), (900, "Two")]
    bare = named(tmp_path / "bare.m4b", title="Tale", author="Ann")
    [offer] = library.offers([bare], [whole, bare], known)
    assert (offer.book, offer.title, offer.how, offer.known.how) == (bare, "Tale", library.SAME, library.LISTED)
    # Nothing that it lacks, although some of it is different.
    same = named(tmp_path / "same.m4b", title="Tale", author="Someone", narrator="Else", series="Other")
    same.chapters = [(0, "1"), (800, "2")]
    assert not library.offers([same], [whole, same], known)
    assert not library.offers([whole], [bare, whole], known)
    longer = named(tmp_path / "longer.m4b", length=2003, title="Tale")
    [offer] = library.offers([longer], [whole], known)
    assert offer.gets and offer.how == library.VERSION         # maybe another reading of it
    # Without a title and an author, only the length can say it, and it has to be the same.
    unknown = named(tmp_path / "x1.m4b", length=2000.4)
    [offer] = library.offers([unknown], [whole], known)
    assert offer.how == library.MAYBE and offer.title == "Tale"
    for other in (named(tmp_path / "x2.m4b", length=2000.7), named(tmp_path / "x3.m4b", length=2000.4, title="Else"),
                  named(tmp_path / "x4.m4b", length=2000.4, author="Eve")):
        assert not library.offers([other], [whole], known)
    short = named(tmp_path / "short.m4b", length=1700, title="Short", author="Ann")
    assert not library.offers([named(tmp_path / "x5.m4b", length=1700)], [short], known)
    known.put([Record.of(whole)])
    [offer] = library.offers([unknown], [], known)
    assert offer.how == library.MAYBE and offer.known.how == library.EDITED


def test_hundreds_of_books(tmp_path):
    known = Library(tmp_path / "data")
    many = [named(tmp_path / f"{n}.m4b", length=2000 + 7 * n, title=f"Tale {n}", author="Ann", narrator="Bob")
            for n in range(500)]
    known.put([Record.of(one, JPEG * 20) for one in many])
    new = [named(tmp_path / "new" / f"{n}.m4b", length=2000 + 7 * n, title=f"Tale {n}") for n in range(500)]
    began = time.monotonic()
    assert len(library.offers(new, [*many, *new], known)) == 500
    assert time.monotonic() - began < 12        # less than a second, but not on a busy computer


def test_new_names_while_it_is_read(tmp_path):
    known, stop, problems = Library(tmp_path / "data"), threading.Event(), []
    known.see([(Record.of(named(tmp_path / f"{n} 0.m4b", title=f"Tale {n}", author="Ann")), False, 1000 + n, False)
               for n in range(30)])
    known.flush()

    def look():
        while not stop.is_set():
            try:
                known.loaded.clear()        # as after the start
                assert len([one for one in known.known() if one.how == library.SEEN]) == 30
            except Exception as error:
                problems.append(repr(error))
                return

    thread = threading.Thread(target=look)
    thread.start()
    for turn in range(60):
        known.move({tmp_path / f"{n} {turn}.m4b": tmp_path / f"{n} {turn + 1}.m4b" for n in range(30)})
    stop.set()
    thread.join()
    assert not problems


def test_the_notice(window, m4b, tmp_path, monkeypatch):  # noqa: F811
    shutil.copy(m4b, tmp_path / "one.m4b")
    bare = tmp_path / "in" / "bare.m4b"
    bare.parent.mkdir()
    shutil.copy(m4b, bare)
    sound = MP4(bare)
    sound.tags.clear()
    sound["\xa9alb"] = [read_book(m4b, TOOLS).title]
    sound.save()
    drop(window, tmp_path / "one.m4b")
    drop(window, bare)
    [full] = [row for row in window.rows if row.book.path.stem == "one"]
    notice = window.known_before
    assert not notice.isHidden() and "is known already, with more metadata" in notice.text.text()
    seen = []

    def exec_(dialog):
        wait(lambda: not dialog.looking.busy)
        seen.append([kind for _, _, kinds in dialog.chosen() for kind in kinds])
        return True
    monkeypatch.setattr(MetadataDialog, "exec", exec_)
    notice.action.click()
    [row] = [row for row in window.rows if row is not full]
    assert row.book.author == full.book.author and COVER in seen[0]
    assert read_cover(row.book, TOOLS) == read_cover(full.book, TOOLS) and not full.book.is_edited()
    # Closed means that it is not asked again.
    window.undo()
    window.table.select_rows([row])
    window._remove_selected()
    window.refused.clear()
    drop(window, bare)
    assert not notice.isHidden()
    notice.close_button.click()
    window.undo()
    drop(window, bare)
    assert notice.isHidden()


def test_why_there_is_nothing_to_tick(window, tmp_path):  # noqa: F811
    source = named(tmp_path / "a.m4b", title="Tale", author="Ann")
    target = named(tmp_path / "b.m4b", title="Tale")
    dialog = MetadataDialog([target], [Known.of(Record.of(source, b""))], TOOLS)
    tips = [dialog.table.item(0, FIRST + n).toolTip() for n in range(len(KINDS))]
    assert dialog.windowTitle() == "Copy metadata" and wrap("Already the same") == tips[KINDS.index(TITLE)]
    assert tips[KINDS.index(SERIES)] == wrap("The source has no series")
    assert tips[KINDS.index(CHAPTERS)] == wrap("The source has no chapters")
    assert tips[KINDS.index(COVER)] == wrap("The source has no cover")
    assert tips[KINDS.index(OTHER)] == wrap("The source has no other tags")
    dialog.reject()


def test_two_threads_begin_a_new_library(tmp_path):
    """The first books are written while the app looks whether it knows them."""
    for number in range(30):
        store, start, failed = library.Library(tmp_path / str(number)), threading.Barrier(8), []

        def work():
            start.wait()
            try:
                store._open().close()
            except Exception as error:
                failed.append(error)
        threads = [threading.Thread(target=work) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert not failed
