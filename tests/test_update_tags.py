"""The button Update files: only tags, only for converted books, and it says what it did."""

import json
import shutil
import subprocess
import threading
import time

import pytest
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from converter.audio import engine
from converter.audio.engine import OpusSettings, convert, read_book
from converter.books.edits import EditStore
from converter.books.written import WrittenStore
from converter.window.table import Row
from test_app import change_originals, drop, window  # noqa: F401  (fixture)
from test_app import wait
from test_engine import TOOLS, cover, digest, make_source  # noqa: F401  (fixture)


@pytest.fixture
def books(tmp_path):
    """Three books, of which two are converted: one by an older version and one just now."""
    folder = tmp_path / "in"
    folder.mkdir()
    source = make_source(folder, "a.flac", [6], "flac", extra=["-metadata", "album=Tale", "-metadata", "artist=A B"])
    for name in "bc":
        shutil.copy(source, folder / f"{name}.flac")
    old = pytest.MonkeyPatch()
    old.setattr(engine, "_derived", lambda tags: {})
    convert(read_book(source, TOOLS), folder / "Converted" / "a.m4b", OpusSettings(), TOOLS)
    old.undo()
    convert(read_book(folder / "b.flac", TOOLS), folder / "Converted" / "b.m4b", OpusSettings(), TOOLS)
    return folder


def run(window):  # noqa: F811
    """For all books, because none is selected."""
    window.table.clearSelection()
    assert window.update_button.isEnabled()
    window.update_button.click()
    wait(lambda: not window.running)
    return window.left.text()


def by_name(window):  # noqa: F811
    return {row.book.path.stem: row for row in window.rows}


@pytest.fixture
def no_encoding(monkeypatch):
    monkeypatch.setattr(engine, "_encode", None)
    monkeypatch.setattr(engine, "_encode_in_parts", None)


def edit(window, *names, title="Other"):  # noqa: F811
    rows = [by_name(window)[name] for name in names]
    for row in rows:
        row.book.set("title", title)
    window._edited(rows)


def test_converted_books_with_edits(window, books, no_encoding):  # noqa: F811
    before = {path: digest(path) for path in books.glob("*.flac")}
    drop(window, books)
    window.settings.bitrate = 96            # the encoder settings do not matter
    edit(window, "a", "c")
    assert window.update_button.text() == "Update files (1)"
    assert run(window) == ("Updated 1 book. 1 has no edits. 1 has to be converted first.")
    assert MP4(books / "Converted" / "a.m4b").tags["\xa9nam"] == ["Other"]
    assert sorted(p.name for p in (books / "Converted").iterdir()) == ["a.m4b", "b.m4b"]
    assert [by_name(window)[name].status for name in "abc"] == ["Updated", "Already converted", "Ready"]
    assert not window.update_button.isEnabled()
    assert {path: digest(path) for path in books.glob("*.flac")} == before
    # An edit is taken over, also when books that are converted already would be encoded again.
    window.replace.setChecked(True)
    edit(window, "b")
    window.table.selectRow(window.table.ordered_rows().index(by_name(window)["b"]))
    assert window.update_button.isEnabled() and window.update_button.text() == "Update files (1)"
    window.update_button.click()
    wait(lambda: not window.running)
    assert window.left.text() == "Updated 1 book."
    assert read_book(books / "Converted" / "b.m4b", TOOLS).title == "Other"


def test_nothing_to_update(window, books):  # noqa: F811
    assert not window.update_button.isEnabled() and not window.update_button.toolTip()
    drop(window, books / "c.flac")
    window.output.setText(str(books / "Converted"))
    window._refresh()
    assert not window.update_button.isEnabled() and "nothing to update" in window.update_button.toolTip()


def test_another_length_is_left_alone(window, books, no_encoding, tmp_path):  # noqa: F811
    longer = make_source(tmp_path, "long.flac", [15], "flac")
    shutil.copy(longer, books / "b.flac")
    before = digest(books / "Converted" / "b.m4b")
    drop(window, books)
    window.remove_done.setChecked(True)     # that is about converting
    edit(window, "a", "b")
    assert run(window) == ("Updated 1 book. 1 has no edits. 1 was left alone, because its "
                           "converted file has another length.")
    assert digest(books / "Converted" / "b.m4b") == before and len(window.rows) == 3
    assert by_name(window)["b"].status == "Tags changed"


def test_stopped_and_failed(window, books, monkeypatch):  # noqa: F811
    drop(window, books)
    edit(window, "a", "b")
    before, real = digest(books / "Converted" / "a.m4b"), engine.needs_update

    def stopping(*args):
        window.stop.set()
        raise engine.Cancelled()
    monkeypatch.setattr(engine, "needs_update", stopping)
    assert run(window) == ("Stopped. Updated 0 books. 1 has no edits. 2 were not looked at.")
    assert [by_name(window)[name].status for name in "ab"] == ["Tags changed"] * 2
    monkeypatch.setattr(engine, "needs_update", real)

    def broken(*args):
        raise engine.ConversionError("no room")
    monkeypatch.setattr(engine, "_write_tags", broken)
    assert "2 failed. Select one to see why." in run(window)
    assert digest(books / "Converted" / "a.m4b") == before
    assert sorted(p.name for p in (books / "Converted").iterdir()) == ["a.m4b", "b.m4b"]


def test_wrong_length_of_an_mp3(tmp_path):
    """Its length was a guess, and the converted file has the real one."""
    source = make_source(tmp_path, "a.mp3", [20], "libmp3lame", extra=["-ar", "44100"])
    book = read_book(source, TOOLS)
    target = convert(book, tmp_path / "x.m4b", OpusSettings(), TOOLS)
    book.duration = 40
    assert not engine.needs_update(book, target, TOOLS)
    book.set("title", "New")
    assert engine.needs_update(book, target, TOOLS)
    engine.update_tags(book, target, TOOLS)
    assert read_book(target, TOOLS).title == "New"


def test_it_fits_on_a_small_screen(window, books):  # noqa: F811
    drop(window, books)
    # On a busy computer, the details of the book can come a little later, and they make the window higher.
    sizes = []
    window.update_button.hide()
    while len(sizes) < 5 or len(set(sizes[-5:])) > 1:
        QTest.qWait(30)
        sizes.append(window.minimumSizeHint().toTuple())
    before = window.minimumSizeHint()
    window.update_button.show()
    QApplication.processEvents()
    assert window.minimumSizeHint().height() <= before.height() + 6
    assert window.minimumSizeHint().width() == before.width()
    assert window.update_button.geometry().right() < window.start_button.geometry().left()


# ---------------------------------------------------------------- into the file itself

def sound(path):
    """The time, size and content of every packet of the sound."""
    said = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a", "-c", "copy", "-f", "framemd5",
                           "-"], capture_output=True, check=True, text=True).stdout
    return [line.split(",")[1:6] for line in said.splitlines() if not line.startswith("#")]


@pytest.fixture(params=["a.m4b", "o.m4b", "a.m4a", "o.opus"])
def own(request, tmp_path, cover):  # noqa: F811
    """A finished book, with AAC or Opus, a cover, two genres and a tag that nobody knows."""
    codec = "aac" if request.param.startswith("a") else "libopus"
    folder = tmp_path / "own"
    folder.mkdir()
    path = make_source(folder, request.param, [5, 5], codec, extra=[
        "-metadata", "album=Tale", "-metadata", "artist=A B", "-metadata", "genre=X",
        *(["-f", "mp4"] if request.param == "o.m4b" else [])])
    (folder / "meta.txt").unlink()
    file = MP4(path) if path.suffix != ".opus" else OggOpus(path)
    engine._put_cover(file, cover, path.suffix != ".opus")
    if path.suffix != ".opus":
        file["\xa9gen"], file["----:com.other:Odd"], file["xyzw"] = ["X", "Y"], [b"\1\2\3"], ["strange"]
    else:
        file["GENRE"], file["ODD"] = ["X", "Y"], ["strange"]
    file.save()
    return path


@pytest.mark.parametrize("chapters", [False, True])
def test_edits_go_into_the_file_itself(window, own, cover, chapters, no_encoding):  # noqa: F811
    before, size = sound(own), own.stat().st_size
    drop(window, own)
    change_originals(window)
    row = window.rows[0]
    assert not window.update_button.isEnabled()
    row.book.set("title", "New")
    if chapters:
        row.book.set_chapters([(0, "One"), (3, "Two"), (6, "Three")])
    window._edited([row])
    assert window.update_button.isEnabled() and window.edits.edits
    assert run(window) == "Updated 1 book."
    assert (row.status, row.book.title, row.book.is_edited()) == ("Updated", "New", False)
    assert not window.edits.edits and list(own.parent.iterdir()) == [own]
    assert (row.book.size, row.book.modified) == (own.stat().st_size, own.stat().st_mtime_ns) and size
    found = read_book(own, TOOLS)
    assert engine.read_cover(found, TOOLS) == cover and sound(own) == before
    assert found.tags["GENRE"] == ["X", "Y"] and found.author == "A B"
    assert found.chapter_names == (["One", "Two", "Three"] if chapters else ["Chapter 1 – é狼", "Chapter 2 – é狼"])
    if own.suffix == ".opus":
        file = OggOpus(own)
        assert file["ODD"] == ["strange"] and file["ALBUMARTIST"] == ["A B"]
    else:
        file = MP4(own)
        assert file["----:com.other:Odd"] == [b"\1\2\3"] and file["xyzw"] == ["strange"]
        assert file["aART"] == ["A B"] and file["stik"] == [2] and file["\xa9nam"] == ["New"]
        assert file.get("\xa9too") != [engine.MAKER]
    # Once more: what followed from the author before still does, and the new cover is there.
    row.book.set("author", "C D")
    row.book.set("GENRE", "Z; Y")
    row.book.set_cover(cover + b"x")
    window._edited([row])
    # One that is Opus already does not have to be converted, so only its file lacks the edits.
    assert row.status == ("Tags changed" if own.name.startswith("o") else "Ready")
    assert run(window) == "Updated 1 book."
    file = MP4(own) if own.suffix != ".opus" else OggOpus(own)
    assert file["aART" if own.suffix != ".opus" else "ALBUMARTIST"] == ["C D"]
    assert engine.read_cover(read_book(own, TOOLS), TOOLS) == cover + b"x" and sound(own) == before


def test_both_kinds_and_a_file_that_cannot_be_written(window, books, no_encoding, monkeypatch):  # noqa: F811
    alone = make_source(books, "own.m4b", [5], "aac")
    source = make_source(books, "z.m4b", [5], "aac")
    shutil.copy(books / "Converted" / "b.m4b", books / "Converted" / "z.m4b")
    monkeypatch.setattr(engine, "_other_length", lambda *args: "")
    before = digest(source)
    drop(window, books)
    rows = by_name(window)
    for name in ("own", "z", "c"):
        rows[name].book.set("title", "New " + name)
    assert "1 has to be converted first" in run(window)
    assert digest(source) == before                 # it has a converted file, which was updated
    assert read_book(books / "Converted" / "z.m4b", TOOLS).title == "New z"
    assert rows["own"].status == "Tags copied" and read_book(alone, TOOLS).title != "New own"
    change_originals(window)
    window.table.select_rows([rows["own"]])
    alone.chmod(0o444)
    window.update_button.click()
    wait(lambda: not window.running)
    if rows["own"].status == "Failed":              # root on Linux may write everything
        assert "could not be written" in rows["own"].detail and rows["own"].book.is_edited()
    alone.chmod(0o644)
    window.update_button.click()
    wait(lambda: not window.running)
    assert rows["own"].status == "Updated" and read_book(alone, TOOLS).title == "New own"


# ---------------------------------------------------------------- several at the same time

@pytest.fixture
def many(tmp_path, window):  # noqa: F811
    """Six finished books, all edited."""
    folder = tmp_path / "many"
    folder.mkdir()
    first = make_source(folder, "0.m4b", [5], "aac", extra=["-metadata", "album=Tale", "-metadata", "artist=A B"])
    (folder / "meta.txt").unlink()
    for number in range(1, 6):
        shutil.copy(first, folder / f"{number}.m4b")
    drop(window, folder)
    change_originals(window)
    for number, row in enumerate(window.rows):
        row.book.set("title", f"New {number}")
    window._edited(window.rows)
    return folder


def test_several_at_once(window, many, monkeypatch):  # noqa: F811
    real, lock, now, most, paths, seen = engine.save_tags, threading.Lock(), [], [], [], []

    def slow(book, tools):
        with lock:
            assert book.path not in now
            now.append(book.path)
            most.append(len(now))
            paths.append(book.path)
        time.sleep(0.15)
        try:
            if book.path.stem == "2":
                raise engine.ConversionError("This one is broken.")
            real(book, tools)
        finally:
            with lock:
                now.remove(book.path)
    monkeypatch.setattr(engine, "save_tags", slow)
    window.signals.stage.connect(lambda row, stage: seen.append((stage, row.status)))
    assert run(window) == "Updated 5 books. 1 failed. Select it to see why."
    assert max(most) == 4 and len(paths) == len(set(paths)) == 6
    assert {stage for stage, _ in seen} == {engine.UPDATING} and not any("%" in status for _, status in seen)
    assert [row.status for row in window.rows] == ["Updated", "Updated", "Failed", "Updated", "Updated", "Updated"]
    assert [read_book(row.book.path, TOOLS).title for row in window.rows] == [
        "Tale" if n == 2 else f"New {n}" for n in range(6)]
    assert window.rows[2].book.title == "New 2" and window.rows[2].book.is_edited()
    window.undo()       # every book by itself, also with several at the same time
    assert all(row.book.title == "Tale" for row in window.rows)


def test_stopping_several_at_once(window, many, monkeypatch):  # noqa: F811
    real = engine.save_tags

    def stopping(book, tools):
        if book.path.stem == "0":
            real(book, tools)
            window.stop.set()
            return
        window.stop.wait(10)
        tools.go_on()
    monkeypatch.setattr(engine, "save_tags", stopping)
    assert run(window) == "Stopped. Updated 1 book. 5 were not looked at."
    assert [row.status for row in window.rows] == ["Updated"] + ["Ready"] * 5
    assert [read_book(row.book.path, TOOLS).title for row in window.rows] == ["New 0"] + ["Tale"] * 5
    assert sorted(path.name for path in many.iterdir()) == [f"{n}.m4b" for n in range(6)]


def test_the_drive_gets_full_while_several_are_written(window, many, monkeypatch, tmp_path):  # noqa: F811
    """There was room for each of them before they began."""
    out, together, real = tmp_path / "out", threading.Barrier(4, timeout=20), engine.copy_file
    window.save_to(engine.FOLDER)
    window.output.setText(str(out))

    def copy(source, target, tools):
        if source.stem in "0123":
            together.wait()
        real(source, target, tools)
        if source.stem in "13":
            raise OSError(engine.errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(engine, "copy_file", copy)
    assert "2 failed" in run(window)
    assert [row.status for row in window.rows] == ["Tags copied", "Failed"] * 2 + ["Tags copied"] * 2
    assert all("drive is full" in window.rows[number].detail for number in (1, 3))
    assert sorted(path.name for path in out.iterdir()) == ["0.m4b", "2.m4b", "4.m4b", "5.m4b"]


# ---------------------------------------------------------------- what is bold

def bold(window, row):  # noqa: F811
    return [column.label for column, cell in zip(window.model.columns, window.model._cells(row)) if cell.changed]


def test_only_what_is_not_in_the_converted_file_is_bold(window, books, no_encoding, tmp_path):  # noqa: F811
    drop(window, books / "a.flac", books / "b.flac")
    window.output.setText(str(books / "Converted"))
    window._refresh()
    row, other = by_name(window)["b"], by_name(window)["a"]
    before = digest(row.book.path)

    def edit(name, text):
        row.book.set(name, text)
        window._edited([row])
    edit("title", "New")
    edit("GENRE", "Sea")
    assert bold(window, row) == ["Title", "Genre"]
    run(window)
    assert row.status == "Updated" and not bold(window, row) and row.book.is_edited()
    assert digest(row.book.path) == before          # the original stays the source
    edit("author", "Somebody")
    assert bold(window, row) == ["Author"] and row.status == "Tags changed"
    window.undo()
    assert not bold(window, row) and row.status == "Already converted"
    window.undo()           # the genre that the converted file has is not in the book any more
    assert bold(window, row) == ["Genre"] and row.status == "Tags changed"
    window.undo(redo=True)
    assert not bold(window, row)
    # After the next start, it is still known what was written.
    row.made = row.saved = None
    row.status = "Ready"
    window.written = WrittenStore(window.written.file.parent)
    window._refresh()
    assert row.status == "Already converted" and not bold(window, row) and not row.has_unsaved_edits()
    edit("author", "Somebody")
    assert bold(window, row) == ["Author"]
    # In another folder there is no such file.
    window.output.setText(str(tmp_path / "elsewhere"))
    window._refresh()
    assert bold(window, row) == ["Title", "Author", "Genre"] and not bold(window, other)


def test_what_was_written_is_remembered(tmp_path):
    book = engine.Book(tmp_path / "a.m4b", size=5, tags={"ALBUM": ["T"], "MOOD": ["calm"]}, chapters=[(0, "One")],
                       file_tags={"ALBUM": ["T"], "MOOD": ["calm"]})
    store, target = WrittenStore(tmp_path), tmp_path / "x" / "a.m4b"
    store.remember(book, target)
    assert not store.books and not store.file.exists()      # nothing was edited
    book.set("title", "New")
    book.set("MOOD", "")
    book.set_cover(b"picture")
    book.set_chapters([(0, "Two")])
    store.remember(book, target)
    again = WrittenStore(tmp_path)
    assert again.of(book, target) == Row(book).edits() and again.of(book, tmp_path / "b.m4b") is None
    book.set_chapters([(0, "Three")])
    book.set_cover(b"")
    tags, cover, chapters = again.of(book, target)
    assert tags == book.tags and cover != b"" and chapters != book.chapters
    store.remember(book, target)
    assert WrittenStore(tmp_path).of(book, target) == Row(book).edits()
    book.undo_edits()
    store.remember(book, target)
    assert WrittenStore(tmp_path).books == {}
    for damaged in ("[1", "[1, 2]", json.dumps({EditStore.key(book): {"size": 5}}), json.dumps({EditStore.key(book): 3})):
        store.file.write_text(damaged)
        assert WrittenStore(tmp_path).of(book, target) is None


def test_when_the_times_of_the_chapters_are_known(books, tmp_path):
    book, target = read_book(books / "a.flac", TOOLS), books / "Converted" / "a.m4b"
    book.file_chapters = [(0, "One"), (3, "Two")]
    book.chapters = list(book.file_chapters)
    store = WrittenStore(tmp_path / "data")
    assert store.same_times(book, target)       # converted without edits
    book.set_chapters([(0, "One"), (2.5, "Two")])
    assert not store.same_times(book, target)
    store.remember(book, target)
    book.set_chapter_names(["1", "2"])
    assert WrittenStore(tmp_path / "data").same_times(book, target)
    assert not store.same_times(book, books / "other.m4b")
    # Back to those of the file, but the converted one still has the others.
    book.chapters = list(book.file_chapters)
    assert not store.same_times(book, target)
    # An older version did not write the times.
    book.set_chapters([(0, "One"), (2.5, "Two")])
    del store.books[EditStore.key(book)]["times"]
    assert store.same_times(book, target)
    book.set_chapter_names(["1", "2"])
    assert not store.same_times(book, target)


def test_books_without_changes_do_not_look_busy(window, books, no_encoding, monkeypatch):  # noqa: F811
    drop(window, books)
    rows, real = by_name(window), engine.needs_update
    edit(window, "a")
    before, go_on = rows["b"].status, threading.Event()

    def slowly(*args, **more):
        go_on.wait(10)
        return real(*args, **more)
    monkeypatch.setattr(engine, "needs_update", slowly)
    window.table.clearSelection()
    window.update_button.click()
    wait(lambda: rows["a"].status == engine.UPDATING)
    seen = rows["b"].status, len(window.looked_at)
    go_on.set()
    wait(lambda: not window.running)
    assert seen == (before, 0) and before == "Already converted"
    assert [rows[name].status for name in "ab"] == ["Updated", before] and len(window.looked_at) == 1
    assert window.left.text() == "Updated 1 book. 2 have no edits."
