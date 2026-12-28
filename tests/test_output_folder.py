"""Where books go as long as nobody chose a folder."""

import shutil

import pytest

from conftest import real_output
from converter.audio import engine
from converter.window import app
from test_app import drop, wait, window  # noqa: F401  (fixtures)
from test_engine import TOOLS, make_source


@pytest.fixture(autouse=True)
def the_real_one(monkeypatch, usual_output):
    monkeypatch.setattr(app.Window, "_usual_output", real_output)


def book(folder, name, **tags):
    folder.mkdir(exist_ok=True)
    extra = [text for tag, value in tags.items() for text in ("-metadata", f"{tag}={value}")]
    return make_source(folder, name, [5], "flac", extra=extra)


def convert(window):  # noqa: F811
    window.start_button.click()
    wait(lambda: not window.running and not window.starting.busy)


def test_each_book_goes_to_its_own_author_and_series(tmp_path, window):  # noqa: F811
    book(tmp_path / "one", "a.flac", album="Tale", artist="Ann B", series="Saga")
    book(tmp_path / "two", "b.flac", album="Other", artist="Bob C")
    book(tmp_path / "two", "c.flac", album="Third")
    documents = tmp_path / "Documents" / "Audiothecary"
    assert window.output.text() == str(documents / "{author}" / "{series}")
    drop(window, tmp_path / "one")
    drop(window, tmp_path / "two")
    convert(window)
    assert [row.status for row in window.rows] == ["Done"] * 3
    # What a book does not have is left out, so there is no folder for books without an author or a series.
    assert sorted(path.relative_to(documents).as_posix() for path in documents.rglob("*.m4b")) == [
        "Ann B/Saga/a.m4b", "Bob C/b.m4b", "c.m4b"]
    assert not window.store.value("Conversion/output_folder", "", str)


def test_a_chosen_folder_stays(tmp_path, window):  # noqa: F811
    window.output.setText(str(tmp_path / "Mine"))
    window._remember_output()
    again = app.Window(window.store)
    try:
        assert again.output.text() == str(tmp_path / "Mine")
        book(tmp_path / "one", "a.flac", album="Tale")
        drop(again, tmp_path / "one")
        assert again.output.text() == str(tmp_path / "Mine")
    finally:
        again.closing.set()
        again.deleteLater()


def test_an_empty_line_gets_the_usual_one_again(tmp_path, window):  # noqa: F811
    usual = window.output.text()
    window.output.setText("")
    book(tmp_path / "one", "a.flac", album="Tale")
    drop(window, tmp_path / "one")
    assert window.output.text() == usual


def test_with_the_folder_structure(tmp_path, window):  # noqa: F811
    window.store.setValue("Conversion/keep_folders", True)
    assert window._usual_output() == str(tmp_path / "Documents" / "Audiothecary")


def test_books_that_were_converted_beside_them_before(tmp_path, window):  # noqa: F811
    """They are not converted once more, but only while no other folder is chosen."""
    folder = tmp_path / "one"
    source = book(folder, "a.flac", album="Tale", artist="Ann B")
    shutil.copy(source, folder / "b.flac")
    old = folder / "Converted" / "a.m4b"
    one = engine.read_book(source, TOOLS)
    engine.convert(one, old, window.settings, TOOLS)
    window.made.remember(one, old)
    drop(window, folder)
    wait(lambda: not window.targets.busy and window.places)
    assert {row.book.path.name: row.there for row in window.rows} == {"a.flac": True, "b.flac": False}
    window._may_convert = lambda *_: True     # it would ask about the book that is left out
    before = old.stat().st_mtime_ns
    convert(window)
    assert old.stat().st_mtime_ns == before
    assert [path.name for path in (tmp_path / "Documents").rglob("*.m4b")] == ["b.m4b"]
    window.output.setText(str(tmp_path / "Mine"))
    wait(lambda: not window.targets.busy and not window.rows[0].there)
