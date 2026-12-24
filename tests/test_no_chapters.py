"""A book whose chapters were all removed, or that has other ones, stays so everywhere."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from converter.audio import engine, joining
from converter.audio.engine import OpusSettings, convert, read_book, update_tags
from converter.books.edits import EditStore
from converter.window import app
from converter.window.book_info import chapters_text
from converter.window.dialogs import TagEditor
from test_app import drop, wait, window  # noqa: F401  (fixture)
from test_engine import TOOLS, make_source
from test_pages import three as edited_books


@pytest.fixture
def three(tmp_path):
    """Three short files with two chapters each."""
    folder = tmp_path / "in"
    folder.mkdir()
    for number in (1, 2, 3):
        make_source(folder, f"{number:02}.m4b", [3, 3], "aac")
    (folder / "meta.txt").unlink()
    return folder


def files(folder):
    return [read_book(path, TOOLS) for path in sorted(folder.glob("*.m4b"))]


@pytest.mark.parametrize("source, before", [("none", 0), ("each", 3), ("files", 6)])
@pytest.mark.parametrize("change", ["remove all", "add", "add, remove all", "add, remove one"])
def test_edits_of_a_joined_book(three, tmp_path, source, before, change):
    book, store = joining.join(files(three), source), EditStore(tmp_path)
    assert len(book.chapters) == before
    for step in change.split(", "):
        now = book.chapters
        book.set_chapters([] if step == "remove all" else now[:-1] if step == "remove one"
                          else [*now, (17, "New")])
        store.remember([book])
    again = joining.join(files(three), source)
    EditStore(tmp_path).apply(again)
    assert again.chapters == book.chapters and again.is_edited() == book.is_edited()


@pytest.mark.parametrize("ending, codec", [("m4b", "aac"), ("opus", "libopus")])
def test_a_file_without_its_chapters(tmp_path, ending, codec):
    path, store = make_source(tmp_path, f"a.{ending}", [3, 3], codec), EditStore(tmp_path)
    book = read_book(path, TOOLS)
    assert len(book.chapters) == 2
    book.set_chapters([])
    store.remember([book])
    book = read_book(path, TOOLS)
    EditStore(tmp_path).apply(book)
    assert book.chapters == [] and chapters_text([book])[0] in ("", "none", "0")
    for kind in ("m4b", "opus"):
        settings = OpusSettings(container=kind)
        with ThreadPoolExecutor(2) as pool:
            for parts in (1, 2):
                target = convert(book, tmp_path / f"{parts}.{kind}", settings, TOOLS, parts=parts, pool=pool)
                assert read_book(target, TOOLS).chapters == []
        # Also when the converted file had some.
        target = convert(read_book(path, TOOLS), tmp_path / f"x.{kind}", settings, TOOLS)
        assert len(read_book(target, TOOLS).chapters) == 2 and engine.needs_update(book, target, TOOLS)
        update_tags(book, target, TOOLS)
        assert read_book(target, TOOLS).chapters == [] and not engine.needs_update(book, target, TOOLS)
    engine.save_tags(book, TOOLS)               # and in the file itself
    assert read_book(path, TOOLS).chapters == []


def test_chapters_edited_before_joining(three):
    one, two, last = files(three)
    two.set_chapters([*two.chapters, (5, "New")])
    last.set_chapters(last.chapters[:1])
    book = joining.join([one, two, last], "files")
    assert [round(start) for start, _ in book.chapters] == [0, 3, 6, 9, 11, 12]
    assert book.is_edited() and len(book.file_chapters) == 6
    for file in (one, two, last):
        file.set_chapters([])
    assert joining.join([one, two, last], "files").chapters == []
    assert len(joining.join([one, two, last], "each").chapters) == 3


def test_after_a_restart(window, three):  # noqa: F811
    drop(window, three)
    if len(window.rows) > 1:
        window.table.selectAll()
        window.model.remove(window.rows[1:])
    row = window.rows[0]
    assert row.book.chapters
    row.book.set_chapters([])
    window._edited([row])
    window._save_list()
    stored = json.loads((window.edits.folder / "edits.json").read_text(encoding="utf-8"))
    assert [edit["new_chapters"] for edit in stored.values()] == [[]]
    again = app.Window(window.store)
    again.restore_list()
    wait(lambda: again.rows and not again.restoring)
    assert again.rows[0].book.chapters == [] and again.rows[0].book.is_edited()
    again.closing.set()
    again.deleteLater()


def test_back_and_next(window):  # noqa: F811
    books = edited_books()
    editor = TagEditor(books[:1], window, in_list=books)
    editor.show()
    editor.chapters.show_chapters([])
    editor.next.click()
    assert editor.at == 1 and books[0].chapters == [] and len(books[1].chapters) == 2
    editor.back.click()
    assert editor.chapters.chapters == [] and editor.tabs.tabText(1) == "Chapters (0)"
    editor.reject()
    assert books[0].chapters == [] and books[0].is_edited()
