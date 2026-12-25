"""Prepare, names and folders from tags, Update files, converting and undo, one after the other."""

import json
import shutil

import pytest

from converter.audio import engine, pauses
from converter.audio.engine import read_book
from converter.audio.pauses import Pause
from converter.audio.transcript import Transcript
from converter.books import kept_pauses, transcripts
from converter.online import combine, lookup
from converter.window import prepare_dialog
from converter.window.check_dialog import CheckDialog
from converter.window.prepare_dialog import PrepareDialog
from test_app import change_originals, drop, finish, wait, window  # noqa: F401
from test_engine import TOOLS, cover, digest, m4b  # noqa: F401
from test_many_books import picture
from test_more_sites import Site
from test_prepare import start
from test_renaming import names, pattern, settle  # noqa: F401


class Shop(Site):
    def search(self, way, region, web):
        return [lookup.Found(part, minutes=0, cover="https://x.test/a.jpg", values={
                    "title": f"The Tale {part}", "author": "A Writer", "narrator": "R Eader", "series": "Tales", "part": part})
                for part in "12" if f"tale {part}" in str(way).casefold()]


@pytest.fixture
def two(window, m4b, tmp_path, monkeypatch, pattern):  # noqa: F811
    """Two books of which only the names of the files say something, and Prepare that needs no window."""
    folder = tmp_path / "in"
    folder.mkdir()
    for part in "12":
        path = folder / f"A Writer - The Tale {part}.m4b"
        shutil.copy(m4b, path)
        (folder / f"A Writer - The Tale {part}.cue").write_text(f'FILE "{path.name}" MP4\n')
    monkeypatch.setattr(transcripts, "folder", tmp_path / "heard")
    monkeypatch.setattr(kept_pauses, "folder", tmp_path / "pauses")
    drop(window, folder)
    rows = sorted(window.rows, key=lambda row: row.book.path.name)
    for row in rows:
        for name in list(row.book.tags):
            row.book.tags.pop(name)
        row.book.set_cover(b"")
        row.book.set("title", row.book.path.stem.split(" - ")[1])
        transcripts.save(row.book, Transcript.from_list([(0, 5, [(1, row.book.title)])]))
    window._edited(rows)
    monkeypatch.setattr(lookup, "download_cover", lambda *_: picture(600, 600, "JPEG"))
    monkeypatch.setattr(pauses, "everywhere", lambda book, tools, progress: [Pause(1, 1.5)])
    monkeypatch.setattr(PrepareDialog, "exec", start)
    monkeypatch.setattr(CheckDialog, "exec", lambda self: None)
    window.lookup.sources, window.lookup.source = {"Shop": Shop("Shop")}, "Shop"
    window.lookup.rules, window.lookup.taste = {}, combine.Taste()
    window.also_rename.setChecked(True)
    pattern["pattern"] = "{series} {part} - {title}"
    return rows


def tags(book):
    """Without the title that a player looks for under another name, if it is the same. It is there once tags are written."""
    return {name: values for name, values in book.tags.items() if name != "TITLE" or values != book.tags.get("ALBUM")}


def state(rows):
    return [(row.book.path.name, tags(row.book), list(row.book.chapters), row.book.new_cover) for row in rows]


def prepare(window):  # noqa: F811
    window.table.selectAll()
    window.prepare_button.click()


def update(window):  # noqa: F811
    window.table.selectAll()
    window.update_button.click()
    finish(window)
    settle(window)
    assert "failed" not in window.left.text() and "could not" not in window.left.text(), [row.detail for row in window.rows]


NEW = ["Tales 01 - The Tale 1.m4b", "Tales 02 - The Tale 2.m4b"]
OLD = ["A Writer - The Tale 1.m4b", "A Writer - The Tale 2.m4b"]


def books(folder):  # noqa: F811
    return [name for name in names(folder) if name.endswith(".m4b")]


def test_prepare_and_the_files_themselves(window, two):  # noqa: F811
    change_originals(window)
    folder, before, on_disk = two[0].book.path.parent, state(two), names(two[0].book.path.parent)
    texts = [(folder / name).read_text() for name in on_disk if name.endswith(".cue")]
    steps = len(window.history.done)
    prepare(window)
    assert [row.book.narrator for row in two] == ["R Eader"] * 2 and two[0].book.new_cover
    prepared = state(two)
    window.store.setValue("Check/state", json.dumps({"hidden": [[two[0].book.key, "x", "Hidden"], ["other", "x", "y"]]}))
    size = two[0].book.size
    update(window)
    assert books(folder) == NEW and [row.status for row in two] == ["Updated"] * 2
    assert not any(row.book.is_edited() for row in two) and two[0].book.size != size
    assert read_book(folder / NEW[1], TOOLS).narrator == "R Eader"
    assert (folder / "Tales 01 - The Tale 1.cue").read_text() == f'FILE "{NEW[0]}" MP4\n'
    # What was heard and found in the sound is still known, under the new name and with the new size.
    for row in two:
        assert transcripts.load(row.book).runs and kept_pauses.load(row.book) == [Pause(1, 1.5)]
    assert json.loads(window.store.value("Check/state"))["hidden"] == [[two[0].book.key, "x", "Hidden"], ["other", "x", "y"]]
    window.library.flush()
    assert {OLD[0], NEW[0]} & {known.record.place.replace("\\", "/").rsplit("/", 1)[1]
                               for known in window.library.known()} == {NEW[0]}

    assert len(window.history.done) == steps + 2
    window.undo()                   # first the names
    settle(window)
    assert names(folder) == on_disk and [entry[1] for entry in state(two)] == [entry[1] for entry in prepared]
    window.undo()                   # and then what Prepare did
    assert [entry[:3] for entry in state(two)] == [entry[:3] for entry in before]
    assert [(folder / name).read_text() for name in on_disk if name.endswith(".cue")] == texts
    assert all(transcripts.load(row.book).runs and kept_pauses.load(row.book) for row in two)
    window.undo(redo=True, count=2)
    settle(window)
    assert books(folder) == NEW and [entry[:3] for entry in state(two)] == [
        (name, *entry[1:3]) for name, entry in zip(NEW, prepared)]
    window.undo(count=2)
    settle(window)
    assert names(folder) == on_disk

    # The files still have what was written. Update files writes the first tags again.
    window.also_rename.setChecked(False)
    update(window)
    assert [tags(read_book(folder / name, TOOLS)) for name in OLD] == [entry[1] for entry in before]
    assert names(folder) == on_disk


def test_prepare_and_converted_files_in_folders_from_tags(window, two):  # noqa: F811
    folder, original = two[0].book.path.parent, [digest(row.book.path) for row in two]
    out = folder.parent / "out"
    window.output.setText(str(out / "{author}" / "{series}"))
    prepare(window)
    before = state(two)
    window.also_rename.setChecked(False)
    window.table.selectAll()
    window.selected_button.click()
    finish(window)
    window.also_rename.setChecked(True)
    where = out / "A Writer" / "Tales"
    assert books(where) == OLD and [row.status for row in two] == ["Done"] * 2
    two[0].book.set("series", "Stories")
    window._edited([two[0]])
    update(window)
    assert books(where) == ["Stories 01 - The Tale 1.m4b", NEW[1]]          # still in the folder where it was
    assert [digest(row.book.path) for row in two] == original and books(folder) == OLD
    assert all(row.there for row in two)
    window.undo(count=2)
    settle(window)
    assert books(where) == OLD and state(two) == before and [row.status for row in two] == ["Tags changed", "Updated"]
    update(window)
    assert books(where) == NEW and read_book(where / NEW[0], TOOLS).series == "Tales"
    # It is still the same converted book, so there is nothing to convert.
    window.table.selectAll()
    window.selected_button.click()
    wait(lambda: not window.starting.busy and not window.running, 20)
    assert books(where) == NEW and "already converted" in window.left.text()


def test_converting_after_a_new_name(window, two):  # noqa: F811
    folder = two[0].book.path.parent
    out = folder.parent / "out"
    prepare(window)
    change_originals(window)
    update(window)
    window.save_to(engine.FOLDER)
    window.output.setText(str(out / "{series}"))
    window.table.selectAll()
    window.selected_button.click()
    finish(window)
    assert books(out / "Tales") == NEW == books(folder)
    assert read_book(out / "Tales" / NEW[0], TOOLS).narrator == "R Eader"
    # Taking the names of the originals back does not lose the converted books.
    window.undo()
    settle(window)
    assert books(folder) == OLD and books(out / "Tales") == NEW and [row.status for row in two] == ["Done"] * 2
    window.output.setText(str(out / "{author}"))        # and neither does another folder
    window.output.setText(str(out / "{series}"))
    assert all(row.there and window.places[row].target.name == name for row, name in zip(two, NEW))


@pytest.mark.parametrize("beside", [False, True])
def test_prepare_and_update_tags_leave_the_originals_alone(window, two, tmp_path, beside):  # noqa: F811
    folder = two[0].book.path.parent
    before = {path: (digest(path), path.stat().st_mtime_ns) for path in folder.iterdir()}
    window.save_to(engine.NEXT_TO if beside else engine.FOLDER)
    window.output.setText(str(tmp_path / "out"))
    window.names.setCurrentText("{series} {part} - {title}")
    prepare(window)
    assert {path: (digest(path), path.stat().st_mtime_ns) for path in folder.iterdir()} == before
    update(window)
    assert [row.status for row in two] == ["Tags copied"] * 2
    assert [read_book(row.copied, TOOLS).series for row in two] == ["Tales"] * 2
    assert {path: (digest(path), path.stat().st_mtime_ns) for path in before} == before
    assert [transcripts.load(row.book).runs[0].words[0][1] for row in two] == ["The Tale 1", "The Tale 2"]
