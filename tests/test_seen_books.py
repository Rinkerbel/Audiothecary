"""What the app knows of books that it only read, and offering it for a copy that has less."""

import re
import shutil
import sqlite3
import time
from itertools import product
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from converter.audio import engine
from converter.audio.engine import read_book, save_tags
from converter.books import library
from converter.books.library import CHAPTERS, COVER, Known, Library, Record, offers
from converter.window import app, metadata_dialog
from converter.window.metadata_dialog import OTHERS, MetadataDialog
from converter.window.remembered import RememberedBooks
from converter.window.widgets import MessageBox
from test_app import change_originals, drop, wait, window  # noqa: F401  (fixture)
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
    change_originals(window)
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
        change_originals(window)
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
    change_originals(window)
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
    assert len(known.known()) <= 1 + 4 and max(one.count for one in known.known()) == 9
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
    known.see([seen(make(tmp_path, "b", title="Book"))])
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


def offered(dialog, row=0):
    source = dialog.sources[row]
    return [source.itemText(n) for n in range(source.count()) if source.itemText(n)]


def test_only_likely_books_in_the_list_of_a_row(window, tmp_path):  # noqa: F811
    """The same recording once, other versions, and a few volumes of the series."""
    def one(folder, stem, how=library.SEEN, **more):
        return Known.of(Record.of(make(tmp_path / folder, stem, **more)), how)
    series = {"series": "Sword of Truth", "author": "Terry Goodkind"}
    known = [one("a", "x", chapters=9, **FULL), one("b", "x", chapters=9, **FULL), one("c", "x", title=RULE, author="Terry Goodkind"),
             one("d", "other", length=39000, chapters=30, **FULL),
             *(one("e", f"v{n}", length=20000 + n, title=f"Volume {n}", part=str(n), **series) for n in range(2, 9)),
             *(one("f", f"{n}", length=36000 + n, title=f"Tale {n}") for n in range(300))]
    dialog = MetadataDialog([make(tmp_path / "new", "x", title=RULE)], known, TOOLS)
    names = [text.split(" · ")[0] for text in offered(dialog)]
    assert names == ["Nothing", RULE, RULE, "Volume 2", "Volume 3", "Volume 4", OTHERS]
    source = dialog.sources[0]
    tip = source.itemData(1, Qt.ToolTipRole)
    assert tip.count("x.m4b") == 3
    assert source.currentData() in known[:2]
    dialog.reject()
    dialog = MetadataDialog([make(tmp_path, "new", title="Else")], known[-9:], TOOLS)
    assert offered(dialog) == ["Nothing", OTHERS]       # about the same length alone says nothing
    dialog.reject()


@pytest.fixture
def remembered(known, tmp_path):
    """(Library, all Known, the place of one in the list)."""
    books = [make(tmp_path, f"{n}", length=5000 + 9 * n, chapters=n, title=f"Tale {n}", author="Ann", narrator=f"Reader {n}",
                  series="Tales", part=str(n)) for n in range(12)]
    known.see([seen(book) for book in books[2:]])
    known.flush()
    known.put([Record.of(books[0]), Record.of(books[1])])
    listed = Known.of(Record.of(books[0]), library.LISTED)
    return known, library.sources([listed], known.known()), listed.record.place


def shown(dialog, column=0):
    return [dialog.shown.index(row, column).data() for row in range(dialog.shown.rowCount())]


def test_searching_and_sorting(window, remembered):  # noqa: F811
    known, every, place = remembered
    dialog = RememberedBooks(every, known, [place])
    dialog.show()
    QApplication.setActiveWindow(dialog)
    assert dialog.focusWidget() is dialog.search and len(shown(dialog)) == 12
    assert dialog.about.text().startswith("12 books, ")
    for text, count in (("tale 11", 1), ("READER 3", 1), ("tales ann", 12), ("5.m4b", 1), ("nobody", 0)):
        dialog.search.setText(text)
        assert len(shown(dialog)) == count, text
    dialog.search.clear()
    dialog.table.sortByColumn(2, Qt.AscendingOrder)
    assert shown(dialog) == [f"Tale {n}" for n in range(12)]        # not 1, 10, 11, 2
    dialog.table.sortByColumn(4, Qt.DescendingOrder)
    assert shown(dialog)[0] == "Tale 11"
    assert sorted(set(shown(dialog, 5))) == ["Edited", "In the list", "Only added"]
    dialog.reject()


def test_forgetting(window, remembered, monkeypatch):  # noqa: F811
    known, every, place = remembered
    dialog = RememberedBooks(every, known, [place])
    dialog.show()
    dialog.search.setText("tale 3")
    dialog.table.selectRow(0)
    dialog.activateWindow()
    dialog.table.setFocus()
    wait(dialog.table.hasFocus)
    QTest.keyClick(dialog.table, Qt.Key_Delete)
    assert not shown(dialog) and "1 book will be forgotten" in dialog.note.text()
    dialog.back.click()
    assert shown(dialog) == ["Tale 3"] and dialog.note.isHidden() and len(known.known()) == 12
    dialog.table.selectRow(0)
    dialog.forget.click()
    asked = []
    monkeypatch.setattr(MessageBox, "question", lambda *given: asked.append(given[2]) or MessageBox.Yes)
    dialog.search.setText("tale 4")
    dialog.forget_all.click()
    assert "Forget 10 books, and 1 of them was edited?" in asked[0]
    dialog.back.click()
    dialog.search.clear()
    dialog.table.sortByColumn(2, Qt.AscendingOrder)
    dialog.table.selectRow(0)
    assert shown(dialog)[0] == "Tale 0" and not dialog.forget.isEnabled()       # it is in the list
    dialog.table.selectRow(1)
    dialog.forget.click()
    dialog.reject()
    left = {one.record.title for one in Library(known.file.parent).known()}
    assert left == {f"Tale {n}" for n in range(12)} - {"Tale 1", "Tale 3"} and len(dialog.forgotten) == 2


def test_another_book(window, remembered, tmp_path, monkeypatch):  # noqa: F811
    known, every, place = remembered
    dialog = MetadataDialog([make(tmp_path, "new", title="Else")], every, TOOLS, of=known, listed=[place])
    source, wanted = dialog.sources[0], next(one for one in every if one.record.title == "Tale 7")

    def choose(picker):
        picker.search.setText("tale 7")
        picker.table.selectRow(0)
        return True
    monkeypatch.setattr(RememberedBooks, "exec", choose)
    source.setCurrentIndex(source.findData(OTHERS))
    dialog._activated(0)
    assert source.currentData() is wanted and len(dialog.chosen()) == 1
    monkeypatch.setattr(RememberedBooks, "exec", lambda _: False)
    source.setCurrentIndex(source.findData(OTHERS))
    dialog._activated(0)
    assert source.currentData() is wanted

    def forget(picker):
        choose(picker)
        picker.forget.click()
        picker.reject()
        return False
    monkeypatch.setattr(RememberedBooks, "exec", forget)
    dialog.remembered.click()
    assert source.currentData() is None and wanted not in dialog.known and not dialog.chosen()
    dialog.reject()


def test_files_that_were_joined(known, tmp_path):
    """They are left out, but only if the whole book is known, and forgetting it forgets them."""
    parts = [make(tmp_path, f"{n}", length=1000 + n, title=f"Tale, part {n}", author="Ann") for n in (1, 2, 3)]
    whole = make(tmp_path, "1", length=3006, title="Tale", author="Ann")
    known.see([seen(book) for book in [*parts, make(tmp_path, "4", length=50, title="Else")]])
    known.flush()
    files = [str(book.path) for book in parts]

    def titles(listed=(), joined=()):
        return {one.record.title for one in library.without_parts(known.known(), listed, joined)}
    every = {"Tale, part 1", "Tale, part 2", "Tale, part 3", "Else"}
    assert titles() == every and titles(joined=[files]) == every
    assert titles(listed=[(files, 3006)]) == {"Else"}
    known.put([Record.of(whole)])
    assert titles(joined=[files]) == titles(listed=[(files, 3006)], joined=[files]) == {"Tale", "Else"}
    assert titles() == every | {"Tale"}         # after separating them again
    [one] = [one for one in library.without_parts(known.known(), (), [files]) if one.record.title == "Tale"]
    known.drop([one])
    assert titles() == {"Else"}


def test_joined_in_the_list(window, m4b, tmp_path, monkeypatch):  # noqa: F811
    folder = tmp_path / "tale"
    folder.mkdir()
    paths = [folder / f"{n}.m4b" for n in (1, 2)]
    for path in paths:
        shutil.copy(m4b, path)
    drop(window, *paths)
    window.table.select_rows(window.rows)
    monkeypatch.setattr(app.JoinDialog, "exec", lambda self: self.accept() or True)
    window.join_books()
    wait(lambda: len(window.rows) == 1)
    shown = []
    monkeypatch.setattr(MetadataDialog, "exec", lambda self: shown.extend(self.known) and False)
    window.table.select_rows(window.rows)
    window.take_metadata()
    wait(lambda: shown)
    assert [one.how for one in shown] == [library.LISTED]


# ---------------------------------------------------------------- what is stored

def count(known, table="seen"):
    base = sqlite3.connect(known.file)
    [(found,)] = base.execute(f"select count(*) from {table}")
    base.close()
    return found


def test_only_what_says_something_is_stored(known, tmp_path):
    known.see([seen(make(tmp_path, "Some file")), seen(make(tmp_path, "Some file 2", title="some file 2", chapters=1))])
    assert not known.known()
    known.flush()
    assert count(known) == 0
    known.see([seen(make(tmp_path, "x", title="A real title")), seen(make(tmp_path, "y", length=99, author="Ann"))])
    known.flush()
    assert count(known) == 2


@pytest.mark.parametrize("richest_first", [True, False])
def test_a_copy_only_notes_its_place(known, tmp_path, richest_first):
    rich, poor = make(tmp_path / "a", "x", chapters=30, **FULL), make(tmp_path / "b", "x", title=RULE)
    same, other = make(tmp_path / "c", "x", chapters=30, **FULL), make(tmp_path / "d", "x", chapters=7, **FULL)
    for book in [rich, poor, same] if richest_first else [poor, same, rich]:
        known.see([seen(book)])
        known.flush()
    [one] = known.known()
    assert one.count == 30 and {one.record.place, *(place for place, _ in one.copies)} == {
        str(book.path) for book in (rich, poor, same)}
    known.see([seen(other)])            # other chapters
    known.flush()
    assert count(known) == 2 and count(known, "copies") == 2
    known.drop([one])
    assert count(known) == 1 and count(known, "copies") == 0


def test_the_cleanup_happens_once(tmp_path):
    known = Library(tmp_path / "data")
    known.put([Record.of(make(tmp_path, "edited", title="edited"))])
    base = sqlite3.connect(known.file)
    base.execute("drop table seen")             # as the version before this made it
    base.execute("create table seen (place text, digest text, data text, cover int, count int, size int, seen real, "
                 "primary key (place, digest))")
    for number in range(400):
        record = Record.of(make(tmp_path / str(number), "x", chapters=30, **FULL) if number % 2 else make(tmp_path, f"n{number}"))
        base.execute("insert into seen values (?, ?, ?, 0, ?, 5, ?)", (record.place, str(number), library.json.dumps(
            library.asdict(record)), len(record.chapters), record.when))
    base.commit()
    base.close()
    before, known = known.size(), Library(tmp_path / "data")
    known.see([seen(make(tmp_path, "new", length=99, title="Something"))])
    known.flush()
    assert count(known) == 2 and count(known, "copies") == 199 and count(known, "books") == 1
    assert known.size() < before / 2 and len(known.known()) == 3


def test_many_known_books_share_one_notice(window, tmp_path, monkeypatch):  # noqa: F811
    """60 books in several drops, read one by one, and 40 of them are known."""
    name = lambda n: f"Tale number {n:02}"
    window.library.see([seen(make(tmp_path / "before", f"{n}", length=20000 + 100 * n, chapters=9, title=name(n), author="Ann",
                                  series="Tales", part=str(n), narrator="Bob")) for n in range(40)])
    books = [make(tmp_path / "new", f"{n}", length=20000 + 100 * n, title=name(n)) for n in range(60)]
    notice, shown, texts = window.known_before, [], []
    usual = notice.setVisible
    monkeypatch.setattr(notice, "show", lambda: (shown.append(notice.isHidden()), usual(True)))
    for start in range(0, 60, 15):
        window._begin_adding()
        for book in books[start:start + 15]:
            window._book_read(book)
            QApplication.processEvents()
            assert not start or not notice.isHidden()       # it does not come and go
        window._reading_done(15)
        wait(lambda: not window.looking.busy and len(window.offered) == min(40, start + 15))
        texts.append(notice.text.text())
    assert shown.count(True) == 1 and len(window.offered) == 40
    counts = [int(re.search(r"\d+", text)[0]) for text in texts]
    assert counts == [15, 30, 40, 40], texts
    window.only_copies.tell("These are copies. " * 30)
    window.resize(900, 800)
    QApplication.processEvents()
    line = notice.fontMetrics().height()
    assert notice.height() + window.only_copies.height() < 2 * 2.6 * line
    asked = []
    monkeypatch.setattr(MetadataDialog, "exec", lambda dialog: asked.append(dialog) or False)
    notice.action.click()
    wait(lambda: asked)
    [dialog] = asked
    chosen = dialog.chosen()
    assert len(dialog.books) == len(chosen) == 40 and notice.isHidden()
    assert all({*kinds} >= {library.CHAPTERS, library.PEOPLE, library.SERIES} for _, _, kinds in chosen)


# ---------------------------------------------------------------- the covers of edited books

def edited_book(folder, name, picture):
    record = Record.of(make(folder, name, title=f"Tale {name}", author="Ann"), picture)
    return record


def picture(number, size=300_000):
    return b"\xff\xd8" + bytes([number]) * size


def covers_of(known):
    return {record.title: record.cover for record in known.all()}


def files_of(known):
    return len(list(known.pictures.folder.glob("*")))


def test_every_cover_is_stored_once_and_as_it_was(known, tmp_path):
    known.put([edited_book(tmp_path, f"{n}", picture(n % 2)) for n in range(20)] + [edited_book(tmp_path, "none", b"")])
    assert files_of(known) == 2 and known.size() < 900_000 and known.file.stat().st_size < 100_000
    assert covers_of(known) == {f"Tale {n}": picture(n % 2) for n in range(20)} | {"Tale none": b""}
    assert known.parts()[:2] == (2 * 300_002, 2) and 0 < known.parts()[2] < known.size()
    assert {one.record.title for one in known.known() if not one.cover} == {"Tale none"}
    one = next(one for one in known.known() if one.record.title == "Tale 3")
    assert known.complete(one).record.cover == picture(1)
    known.put([edited_book(tmp_path, "3", None)])           # nobody looked, so the one from before stays
    assert covers_of(known)["Tale 3"] == picture(1)
    old = str(make(tmp_path, "3").path)
    known.move({old: old + "x"})
    assert covers_of(known)["Tale 3"] == picture(1)
    known.put([edited_book(tmp_path, f"{n}", picture(7)) for n in range(1, 20, 2) if n != 3])
    assert files_of(known) == 3
    known.forget([old + "x"])
    assert files_of(known) == 2 and count(known, "cover_of") == 19
    known.drop([one for one in known.known() if one.record.title != "Tale none"])
    assert files_of(known) == 0
    wait(lambda: known.size() < 100_000, 10)


def test_forgetting_gives_space_back(known, tmp_path):
    known.put([edited_book(tmp_path, f"{n}", picture(n, 1_000_000)) for n in range(12)])
    before = known.size()
    known.forget([str(make(tmp_path, "0").path)])
    assert known.size() < before - 900_000
    known.forget([str(make(tmp_path, f"{n}").path) for n in range(1, 11)])
    assert known.size() < before / 5 and covers_of(known) == {"Tale 11": picture(11, 1_000_000)}


@pytest.mark.parametrize("fails", [False, True])
def test_covers_of_an_older_version_are_put_together(tmp_path, monkeypatch, fails):
    known = Library(tmp_path / "data")
    known.put([edited_book(tmp_path, f"{n}", None) for n in range(30)])
    base = sqlite3.connect(known.file)          # as it was
    base.execute("drop table covers")
    base.execute("drop table cover_of")
    for n in range(30):
        base.execute("update books set cover = ? where place = ?", (picture(n % 3) if n else b"", str(make(tmp_path, f"{n}").path)))
    base.execute("pragma user_version = 1")
    base.commit()
    base.close()
    before, wanted = known.size(), {f"Tale {n}": picture(n % 3) if n else b"" for n in range(30)}
    known = Library(tmp_path / "data")
    assert covers_of(known) == wanted           # also before that
    if fails:
        real, done = known.pictures.put, []

        def broken(cover):
            done.append(cover)
            if len(done) == 10:
                raise OSError("the disk is full")
            return real(cover)
        monkeypatch.setattr(known.pictures, "put", broken)
    known.flush()
    assert covers_of(known) == wanted
    if fails:       # the others are read where they were, and the next start goes on
        known = Library(tmp_path / "data")
        known.flush()
    assert covers_of(known) == wanted and files_of(known) == known.parts()[1] == 3 and known.file.stat().st_size < before / 50
    # What a version before this writes afterwards counts too.
    base = sqlite3.connect(known.file)
    base.execute("insert into books values (?, 1, ?, ?) on conflict (place) do update set cover = coalesce(excluded.cover, cover)",
                 (str(make(tmp_path, "5").path), "{}", picture(9)))
    base.commit()
    base.close()
    assert covers_of(known)["Tale 5"] == picture(9)
    known = Library(tmp_path / "data")
    known.flush()
    assert covers_of(known)["Tale 5"] == picture(9) and known.parts()[1] == 4


def test_the_library_of_the_version_before(tmp_path):
    """It had each cover once, but in the database, with the empty space of those that were replaced."""
    folder = tmp_path / "data"
    known = Library(folder)
    known.put([edited_book(tmp_path, f"{n}", None) for n in range(20)])
    base = sqlite3.connect(known.file)
    for size in (900_000, 100_000):
        base.execute("delete from covers")
        base.execute("delete from cover_of")
        for n in range(20):
            digest = library.hashlib.sha256(picture(n % 7, size)).hexdigest()
            base.execute("insert or ignore into covers values (?, ?)", (digest, picture(n % 7, size)))
            base.execute("insert into cover_of values (?, ?)", (str(make(tmp_path, f"{n}").path), digest))
        base.commit()
    base.close()
    assert known.file.stat().st_size > 6_000_000
    known, wanted = Library(folder), {f"Tale {n}": picture(n % 7, 100_000) for n in range(20)}
    assert covers_of(known) == wanted
    known.flush()
    assert covers_of(known) == wanted and known.file.stat().st_size < 100_000 and files_of(known) == 7


def test_replacing_covers_does_not_grow(known, tmp_path):
    for number in range(1, 6):
        known.put([edited_book(tmp_path, f"{n}", picture(10 * number + n)) for n in range(5)])
        assert files_of(known) == 5 and known.size() < 5 * 300_002 + 100_000


def test_a_picture_that_is_gone_or_broken(known, tmp_path):
    known.put([edited_book(tmp_path, "a", picture(1)), edited_book(tmp_path, "b", picture(2))])
    one, two = known.pictures.folder.iterdir()
    one.unlink()
    two.write_bytes(b"half")
    known.known(), known.parts()
    assert None in covers_of(known).values()
    known.put([edited_book(tmp_path, "a", picture(1)), edited_book(tmp_path, "b", picture(2))])
    assert covers_of(known) == {"Tale a": picture(1), "Tale b": picture(2)}


# ---------------------------------------------------------------- where a book is from

def test_the_folder_only_tells_books_apart(known, tmp_path):
    assert library.told_apart(["C:/a/x/1.m4b", "C:/a/y/1.m4b"]) == ["x", "y"]
    assert library.told_apart(["C:/a/x/1.m4b", "C:/b/x/1.m4b"]) == [str(Path("a/x")), str(Path("b/x"))]
    assert library.told_apart(["C:/a/1.m4b", "C:/a/2.m4b"]) == ["1.m4b", "2.m4b"]
    assert library.told_apart(["C:/Copied books/1.m4b"] * 2) == ["Copied"] * 2 and library.told_apart([]) == []
    books = [make(tmp_path / folder, "x", length=length, title=title, author="Ann") for folder, length, title in (
        ("one", 5000, "Tale"), ("two", 6000, "Tale"), ("three", 7000, "Other"))]
    known.put([Record.of(book, b"") for book in books])
    window = RememberedBooks(known.known(), known, ())
    column = 5
    assert sorted(row[0][column] for row in window.model.rows) == ["Edited", "Edited, one", "Edited, two"]
    assert all(str(tmp_path) in window.model.data(window.model.index(row, 0), Qt.ToolTipRole) for row in range(3))
    assert window.space.text().startswith("Space: ") and "chapters and tags" in window.space.text()
    window.close()
    one, two, three = known.known()
    names = metadata_dialog._names([one, two, three])
    assert not any(folder in name for name in names for folder in ("one", "two", "three"))       # their lengths differ
    two.record.duration = one.record.duration
    assert [name.split(" · ")[-1] for name in metadata_dialog._names([one, two])] == ["one", "two"]
