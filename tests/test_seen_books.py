"""What the app knows of books that it only read, and offering it for a copy that has less."""

import shutil
import sqlite3
import time
from itertools import product

import pytest

from converter.audio import engine
from converter.audio.engine import read_book, save_tags
from converter.books import library
from converter.books.library import CHAPTERS, COVER, Known, Library, Record, offers
from converter.window import app
from converter.window.metadata_dialog import OTHERS, BookPicker, MetadataDialog
from test_app import drop, wait, window  # noqa: F401  (fixture)
from test_engine import TOOLS, cover, m4b  # noqa: F401  (fixture)
from test_same_book import FULL, RULE, make

NEW = [(0, "The Map"), (20, "The Boundary"), (40, "The Box")]


def seen(book, mine=False):
    return Record.of(book), book.has_cover, book.size, mine


@pytest.fixture
def known(tmp_path):
    return Library(tmp_path / "data")


@pytest.fixture
def files(m4b, tmp_path):  # noqa: F811
    """(the same recording with one chapter, another folder with an identical copy)."""
    bare, copy = tmp_path / "in" / "SoT 01 - Wizards First Rule.m4b", tmp_path / "phone" / "SoT 01 - Wizards First Rule.m4b"
    for path in (bare, copy):
        path.parent.mkdir()
    shutil.copy(m4b, bare)
    book = read_book(bare, TOOLS)
    book.set_chapters([(0, "Chapter 1")])
    save_tags(book, TOOLS)
    shutil.copy(bare, copy)
    return bare, copy


def with_chapters(path):
    book = read_book(path, TOOLS)
    book.set_chapters(NEW)
    save_tags(book, TOOLS)


@pytest.fixture
def restart(window):  # noqa: F811
    """Closes the window and opens another one with the same data."""
    windows = []

    def restart():
        (windows or [window])[-1].close()
        windows.append(app.Window(window.store))
        windows[-1].restore_list()
        wait(lambda: not windows[-1].reading)
        return windows[-1]
    yield restart
    for one in windows:
        one.closing.set()
        one.deleteLater()


def notice(window):  # noqa: F811
    return "" if window.known_before.isHidden() else window.known_before.text.text()


def takes_chapters(window, copy, monkeypatch):  # noqa: F811
    def exec_(dialog):
        wait(lambda: not dialog.looking.busy)
        return True
    monkeypatch.setattr(MetadataDialog, "exec", exec_)
    assert notice(window), "nothing was offered"
    window.known_before.action.click()
    [row] = [row for row in window.rows if row.book.path == copy]
    assert row.book.chapters == NEW


def test_a_book_that_was_only_added(window, files, monkeypatch):  # noqa: F811
    """Nothing was edited in this session: with chapters, removed, and then a copy without them."""
    bare, copy = files
    with_chapters(bare)
    drop(window, bare)
    window._clear()
    drop(window, copy)
    assert "The app knows this recording of" in notice(window) and "with 3 chapters." in notice(window)
    takes_chapters(window, copy, monkeypatch)


def test_from_the_conversion_on(window, m4b, tmp_path, restart, monkeypatch):  # noqa: F811
    """Converted, moved, added again, chapters written into it, and then the untouched copy of the player."""
    drop(window, m4b)
    window.rows[0].book.set_chapters([(0, "Chapter 1")])
    window._edited(window.rows)
    window.start_button.click()
    wait(lambda: not window.running)
    made = m4b.parent / "Converted" / m4b.name
    copy, moved = tmp_path / "phone" / m4b.name, tmp_path / "moved" / m4b.name
    for path in (copy, moved):
        path.parent.mkdir()
    shutil.copy(made, copy)
    shutil.move(made, moved)
    window = restart()
    window._clear()
    drop(window, moved)
    window.rows[0].book.set_chapters(NEW)
    window._edited(window.rows)
    window.update_tags()
    wait(lambda: not window.running)
    window = restart()
    drop(window, copy)
    takes_chapters(window, copy, monkeypatch)


@pytest.mark.parametrize("written, removed, again, undone", list(product((True, False), repeat=4)))
def test_every_way(window, files, restart, monkeypatch, written, removed, again, undone):  # noqa: F811
    moved, copy = files
    drop(window, moved)
    window.rows[0].book.set_chapters(NEW)
    window._edited(window.rows)
    if written:
        window.update_tags()
        wait(lambda: not window.running)
        assert read_book(moved, TOOLS).chapters == NEW and not window.rows[0].book.is_edited()
    if removed or undone:
        window._clear()
    if undone:
        window.undo()
    if again:
        window = restart()
    drop(window, copy)
    takes_chapters(window, copy, monkeypatch)


def test_the_same_path(window, files):  # noqa: F811
    bare, copy = files
    with_chapters(bare)
    drop(window, bare)
    window._clear()
    shutil.copy(copy, bare)
    drop(window, bare)
    assert "had more before: 3 chapters." in notice(window)


def test_what_was_taken_out_on_purpose(window, files):  # noqa: F811
    bare, _ = files
    with_chapters(bare)
    drop(window, bare)
    window.rows[0].book.set_chapters([])
    window._edited(window.rows)
    window.update_tags()
    wait(lambda: not window.running)
    assert len(read_book(bare, TOOLS).chapters) < 2
    window._clear()
    drop(window, bare)
    assert not notice(window)


def test_discarded_edits_are_not_offered(window, files):  # noqa: F811
    bare, copy = files
    drop(window, bare)
    window.rows[0].book.set_chapters(NEW)
    window._edited(window.rows)
    window.table.selectAll()
    window.discard_edits()
    window._clear()
    drop(window, copy)
    assert not notice(window)


# ---------------------------------------------------------------- the library itself

def test_after_a_restart(known, tmp_path):
    full = make(tmp_path, "full", chapters=45, **FULL)
    full.has_cover = True
    known.see([seen(full)])
    copy = make(tmp_path / "phone", "full", chapters=1, **FULL)
    assert offers([copy], [copy], known)[0].gets == ["chapters", "cover"]       # before it is written
    known.flush()
    [offer] = offers([copy], [copy], Library(tmp_path / "data"))
    assert offer.how == library.SAME and offer.known.how == library.SEEN and offer.known.count == 45
    whole = Library(tmp_path / "data").complete(offer.known)
    assert len(whole.record.chapters) == 45 and whole.record.how == library.SEEN and not offer.known.record.chapters


def test_a_poorer_file_does_not_replace_what_was_edited(known, tmp_path):
    rich = make(tmp_path, "a", chapters=30, title=RULE)
    known.put([Record.of(rich, b"x")])
    poor = make(tmp_path, "a", title=RULE)
    known.see([seen(poor)])
    known.flush()
    poor.set("author", "Somebody")
    known.put([Record.of(poor)])
    copy = make(tmp_path / "b", "a", title=RULE)
    assert "chapters" in offers([copy], [copy], known)[0].gets
    known.forget([str(rich.path)])
    assert offers([copy], [copy], known)[0].gets == ["chapters", "cover"]


def test_how_many_are_kept(known, tmp_path, monkeypatch):
    monkeypatch.setattr(library, "MOST_SEEN", 20)
    known.put([Record.of(make(tmp_path, "edited", title="Edited"))])
    richest = make(tmp_path, "x", chapters=9, title="X")
    known.see([seen(richest)])
    known.flush()
    for number in range(5):
        known.see([seen(make(tmp_path, "x", title=f"X {number}"))])
        known.flush()
    assert len(known.known()) == 1 + 4 and max(one.count for one in known.known()) == 9
    known.see([seen(make(tmp_path, f"{n}", title=f"T {n}")) for n in range(30)])
    known.flush()
    assert sorted(one.how for one in known.known()) == ["edited"] + ["seen"] * 20


def test_a_library_of_an_older_version(tmp_path):
    folder = tmp_path / "data"
    folder.mkdir()
    base = sqlite3.connect(folder / "library.db")
    base.execute("create table books (place text primary key, duration real, data text, cover blob)")
    base.commit()
    base.close()
    known = Library(folder)
    assert known.known() == [] and known.taken_out() == {}
    known.put([Record.of(make(tmp_path, "a", title="A"))])
    known.see([seen(make(tmp_path, "b", title="B"))])
    known.flush()
    assert len(known.known()) == 2 and len(known.all()) == 1


def test_thousands(known, tmp_path):
    began = time.monotonic()
    many = [make(tmp_path, f"{n}", length=9000 + 7 * n, chapters=40, title=f"Tale {n}", author=f"Ann {n % 99}")
            for n in range(5000)]
    made = time.monotonic()
    known.see([seen(book) for book in many])
    told = time.monotonic()
    known.flush()
    new = [make(tmp_path / "new", f"{n}", length=9000 + 7 * n, title=f"Tale {n}") for n in range(500)]
    again = Library(tmp_path / "data")
    ready = time.monotonic()
    assert len(offers(new, new, again)) == 500
    first = time.monotonic()
    offers(new[:1], new, again)
    print(f"made {made - began:.2f}, told {told - made:.2f}, written {ready - told:.2f}, first {first - ready:.2f}, "
          f"again {time.monotonic() - first:.2f}")
    assert time.monotonic() - made < 25


# ---------------------------------------------------------------- the window

def test_the_cover_of_a_book_that_was_only_read(window, m4b, tmp_path):  # noqa: F811
    book = read_book(m4b, TOOLS)
    assert book.has_cover
    window.library.see([seen(book)])
    target = make(tmp_path, "x", length=book.duration, title=book.title)

    def ticked():
        dialog = MetadataDialog([target], window.library.known(), TOOLS, of=window.library)
        wait(lambda: not dialog.looking.busy)
        kinds, tip = [kind for *_, kinds in dialog.chosen() for kind in kinds], dialog.table.item(0, 6).toolTip()
        dialog.reject()
        return kinds, tip
    assert {COVER, CHAPTERS} <= set(ticked()[0])
    m4b.write_bytes(b"another file")
    kinds, tip = ticked()
    assert COVER not in kinds and CHAPTERS in kinds and "The cover is not known" in tip


def test_many_books_to_choose_from(window, tmp_path, monkeypatch):  # noqa: F811
    known = [Known.of(Record.of(make(tmp_path, f"{n}", length=5000 + n, title=f"Tale {n}")), library.SEEN) for n in range(300)]
    known.append(Known.of(Record.of(make(tmp_path, "list", length=90, title="In the list")), library.LISTED))
    dialog = MetadataDialog([make(tmp_path, "new", title="Else")], known, TOOLS)
    source = dialog.sources[0]
    assert source.count() < 20 and source.itemData(1).record.title == "In the list"
    picker = BookPicker(known)
    picker.search.setText("tale 25")
    assert sum(not picker.list.item(row).isHidden() for row in range(picker.list.count())) == 13
    picker.list.setCurrentRow(25)
    monkeypatch.setattr(BookPicker, "exec", lambda _: True)
    monkeypatch.setattr(BookPicker, "chosen", lambda _: known[25])
    source.setCurrentIndex(source.findData(OTHERS))
    dialog._activated(0)
    assert source.currentData() is known[25]
    monkeypatch.setattr(BookPicker, "exec", lambda _: False)
    source.setCurrentIndex(source.findData(OTHERS))
    dialog._activated(0)
    assert source.currentData() is known[25]
    dialog.reject()
