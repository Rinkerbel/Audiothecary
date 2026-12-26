"""Update files never writes into an original, unless the originals are to be replaced. Others get a copy with the tags."""

import shutil
from collections import namedtuple

import pytest
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from PySide6.QtCore import QSettings

from converter.audio import engine
from converter.audio.engine import FOLDER, NEXT_TO, REPLACE, read_book, read_cover
from converter.window import app
from test_app import drop, finish, wait, window  # noqa: F401
from test_engine import TOOLS, cover, digest, make_source  # noqa: F401
from test_update_tags import bold, own, sound  # noqa: F401


def facts(folder, *without):  # noqa: F811
    """Everything that must not change: what is in the files, and their dates."""
    return {path.name: (digest(path), path.stat().st_mtime_ns) for path in folder.iterdir() if path.is_file()
            and path.name not in without}


def edit(window, row, **tags):  # noqa: F811
    for name, text in tags.items():
        row.book.set(name, text)
    window._edited([row])


def update(window):  # noqa: F811
    window.table.clearSelection()
    window.update_button.click()
    finish(window)
    return window.left.text()


def convert(window):  # noqa: F811
    window.table.clearSelection()
    window.start_button.click()
    finish(window)
    return window.left.text()


def start_again(window, where=FOLDER):  # noqa: F811
    window.library_work.submit(lambda: None).result(10)
    again = app.Window(QSettings(window.store.fileName(), QSettings.IniFormat))
    again.tools = TOOLS
    again.save_to(where)
    return again


def end(window):  # noqa: F811
    window.closing.set()
    window.close()


@pytest.fixture
def folder(tmp_path):
    """A finished book, one that has to be converted first, and files beside them."""
    made = tmp_path / "in"
    made.mkdir()
    make_source(made, "a.m4b", [5, 5], "aac", extra=["-metadata", "album=Tale", "-metadata", "artist=A B"])
    make_source(made, "b.flac", [5], "flac", extra=["-metadata", "album=Other"])
    (made / "a.cue").write_text('FILE "a.m4b" MP4\n')
    return made


def row_of(window, name="a.m4b"):  # noqa: F811
    return next(row for row in window.rows if row.book.path.name == name)


@pytest.mark.parametrize("change", ["tags", "chapters", "no chapters", "cover", "no cover", "nothing"])
def test_a_copy_of_every_kind(own, cover, tmp_path, change):  # noqa: F811
    before, book, target = facts(own.parent), read_book(own, TOOLS), tmp_path / "out" / "new" / own.name
    if change == "tags":
        for name, text in {"title": "New", "narrator": "N", "series": "S", "part": "2", "GENRE": "A; B", "DATE": "2020-03-04",
                           "DESCRIPTION": "One\r\nTwo\n\nThree  ", "LANGUAGE": "German", "PUBLISHER": "P", "MOOD": "calm"}.items():
            book.set(name, text)
    elif change == "chapters":
        book.set_chapters([(0, "One"), (3, "Two é"), (6, "")])
    elif change == "no chapters":
        book.set_chapters([])
    elif change != "nothing":
        book.set_cover(cover + b"x" if change == "cover" else b"")
    assert bool(engine.copy_problems(book, own, TOOLS)) == (change != "nothing")
    engine.copy_with_tags(book, target, TOOLS)
    found = read_book(target, TOOLS)
    assert facts(own.parent) == before and sound(target) == sound(own) and [target] == list(target.parent.iterdir())
    assert not engine.copy_problems(book, target, TOOLS) and not found.made_here
    assert found.title == book.title and read_cover(found, TOOLS) == read_cover(book, TOOLS)
    if change == "tags":
        assert (found.narrator, found.series, found.part, found.get("MOOD")) == ("N", "S", "2", "calm")
        book.set("narrator", "")            # an older copy gets what is there now
        with pytest.raises(engine.ConversionError, match="already another file"):
            engine.copy_with_tags(book, target, TOOLS)
        engine.copy_with_tags(book, target, TOOLS, own=True)
        assert not read_book(target, TOOLS).narrator and facts(own.parent) == before


def write(path, **tags):
    """Put tags into a file as another program would. A value of None removes the tag."""
    file = OggOpus(path) if path.suffix == ".opus" else MP4(path)
    for name, value in tags.items():
        key = name if path.suffix == ".opus" else {"ALBUMARTIST": "aART", "ALBUMSORT": "soal"}[name]
        file.pop(key, None)
        if value:
            file[key] = [value]
    file.save()


@pytest.mark.parametrize("there", [None, "A B", "C D"])
@pytest.mark.parametrize("edits", [
    {"GENRE": "Z"}, {"series": "S", "part": "2"}, {"author": "E F", "series": "S", "part": "2"}, {"author": "E F"},
    {"ALBUMARTIST": "G H", "series": "S", "part": "2"}, {"ALBUMARTIST": "", "series": "S", "part": "2"}])
def test_an_album_artist_from_another_program(own, tmp_path, there, edits):  # noqa: F811
    write(own, ALBUMARTIST=there)
    before, book, target = facts(own.parent), read_book(own, TOOLS), tmp_path / "out" / own.name
    for name, text in edits.items():
        book.set(name, text)
    engine.copy_with_tags(book, target, TOOLS)
    assert not engine.copy_problems(book, target, TOOLS) and facts(own.parent) == before
    wanted = edits.get("ALBUMARTIST") or (there if there == "C D" and "ALBUMARTIST" not in edits else book.author)
    file = OggOpus(target) if own.suffix == ".opus" else MP4(target)
    assert file["ALBUMARTIST" if own.suffix == ".opus" else "aART"] == [wanted]
    # The check looks at what is in the file, so it sees any other album artist, and one that the book had and is gone.
    write(target, ALBUMARTIST="Somebody")
    assert engine.copy_problems(book, target, TOOLS) == ["tags differ (ALBUMARTIST)"]
    write(target, ALBUMARTIST=None)
    assert engine.copy_problems(book, target, TOOLS) == ["tags differ (ALBUMARTIST)"] * ("ALBUMARTIST" in book.tags)


def test_nothing_is_left_if_it_does_not_work(own, tmp_path, monkeypatch):  # noqa: F811
    before, book, out = facts(own.parent), read_book(own, TOOLS), tmp_path / "out"
    book.set("title", "New")
    usage = namedtuple("usage", "total used free")
    with monkeypatch.context() as change:
        change.setattr(engine.shutil, "disk_usage", lambda _: usage(10, 9, 1))
        with pytest.raises(engine.ConversionError, match="not enough room"):
            engine.copy_with_tags(book, out / own.name, TOOLS)

    def full(*_):
        raise OSError(engine.errno.ENOSPC, "No space left on device")
    with monkeypatch.context() as change:
        change.setattr(engine, "copy_file", full)
        with pytest.raises(engine.ConversionError, match="The drive is full"):
            engine.copy_with_tags(book, out / own.name, TOOLS)
    with monkeypatch.context() as change:
        change.setattr(engine, "save_tags", lambda *_: None)
        with pytest.raises(engine.ConversionError, match="did not match"):
            engine.copy_with_tags(book, out / own.name, TOOLS)
    with pytest.raises(engine.ConversionError, match="replace the original"):
        engine.copy_with_tags(book, own, TOOLS, own=True)
    assert not list(out.iterdir()) and facts(own.parent) == before


@pytest.mark.parametrize("where", [FOLDER, NEXT_TO, REPLACE])
def test_originals_stay_as_they_are(window, folder, where, monkeypatch):  # noqa: F811
    before = facts(folder)
    drop(window, folder)
    window.save_to(where)
    a, b = row_of(window), row_of(window, "b.flac")
    for row in (a, b):
        edit(window, row, title="New", narrator="N")
    a.book.set_chapters([(0, "One"), (4, "Two")])
    window._edited([a])
    asked = []
    monkeypatch.setattr(app.MessageBox, "question", lambda *args: asked.append(args[2]) or app.MessageBox.No)
    if where == REPLACE:        # it says what will happen, and a no changes nothing
        assert "original files themselves" in window.update_button.toolTip()
        window.update_button.click()
        wait(lambda: asked and not window.starting.busy)
        assert "1 original file?" in asked[0] and not window.running and facts(folder) == before
        assert [row.status for row in (a, b)] == ["Ready"] * 2
        window._may_change = lambda: True
        assert update(window) == "Updated 1 book. 1 has to be converted first."
        assert read_book(folder / "a.m4b", TOOLS).title == "New"
        assert facts(folder, "a.m4b") == {name: one for name, one in before.items() if name != "a.m4b"}
        assert (a.status, a.copied, a.book.is_edited()) == ("Updated", None, False)
        return
    assert "Originals stay as they are" in window.update_button.toolTip() and "copy" in window.update_button.toolTip()
    assert update(window) == ("Made a copy with the new tags. The original was not changed. 1 has to be converted first.")
    target = folder / "Converted" / "a.m4b" if where == FOLDER else folder / "a (Audiothecary).m4b"
    beside = target.name if where == NEXT_TO else ""
    assert facts(folder, beside) == before and not asked
    copy = read_book(target, TOOLS)
    assert (copy.title, copy.narrator, copy.chapter_names) == ("New", "N", ["One", "Two"])
    assert (a.status, a.copied, a.there, a.saved) == ("Tags copied", target, False, a.edits())
    assert a.book.is_edited() and not bold(window, a) and b.status == "Ready" and bold(window, b)
    # Undo changes no file, and Update files brings the copy to what the list has.
    window.undo()
    assert a.status == "Tags changed" and "copy" in a.detail and facts(folder, beside) == before
    window.undo()
    window.undo()
    assert not a.book.is_edited()
    assert "Updated 1 book." in update(window) and read_book(target, TOOLS).title == "Tale"
    assert "1 was already up to date." in update(window) and a.status == "Tags copied"
    assert facts(folder, beside) == before


@pytest.mark.parametrize("where, container", [(FOLDER, "m4b"), (NEXT_TO, "m4b"), (FOLDER, "opus")])
def test_converting_after_a_copy(window, folder, where, container):  # noqa: F811
    window.settings.container = container
    before = facts(folder)
    drop(window, folder / "a.m4b")
    window.save_to(where)
    row = row_of(window)
    edit(window, row, title="New")
    update(window)
    copy = row.copied
    # A copy is no converted book, so it is converted without "Allow overwriting".
    assert not row.there and window.places[row].size == 0
    assert "1 of 1 books converted" in convert(window) and row.status == "Done"
    made = window.places[row].target
    assert read_book(made, TOOLS).codec == "opus" and read_book(made, TOOLS).title == "New"
    assert row.there and row.copied is None and facts(folder, copy.name if where == NEXT_TO else "") == before
    if container == "m4b":
        assert made == copy and not window.tagged.targets
    else:           # the other file stays, and Update files is about the converted book from now on
        assert made != copy and read_book(copy, TOOLS).codec == "aac"
        edit(window, row, title="Newer")
        update(window)
        assert read_book(made, TOOLS).title == "Newer" and read_book(copy, TOOLS).title == "New"
    # Without the converted book, there can be a copy again.
    made.unlink()
    window._refresh()
    assert not row.there
    edit(window, row, title="Newest")
    update(window)
    assert row.status == "Tags copied" and read_book(row.copied, TOOLS).title == "Newest" and row.copied == copy
    assert facts(folder, copy.name if where == NEXT_TO else "") == before


@pytest.mark.parametrize("where", [FOLDER, NEXT_TO])
def test_at_the_next_start(window, folder, where):  # noqa: F811
    drop(window, folder / "a.m4b")
    window.save_to(where)
    edit(window, row_of(window), title="New")
    update(window)
    target = row_of(window).copied
    window._save_list()
    again = start_again(window, where)
    drop(again, folder)
    drop(again, target.parent)              # no double books
    drop(again, folder)
    assert sorted(row.book.path.name for row in again.rows) == ["a.m4b", "b.flac"]
    row = row_of(again)
    assert (row.status, row.copied) == ("Tags copied", target) and not bold(again, row)
    edit(again, row, narrator="Bob")
    assert row.status == "Tags changed" and bold(again, row) == ["Narrator"]
    assert "Updated 1 book." in update(again) and read_book(target, TOOLS).narrator == "Bob"
    # Gone, and then with other content: both are no reason to replace anything.
    target.unlink()
    again._refresh()
    assert row.status == "Ready" and row.copied is None and "Title" in bold(again, row)
    end(again)
    # Without its original, it is an ordinary book.
    update(window) if row_of(window).book.is_edited() else None
    (folder / "a.m4b").rename(folder / "elsewhere")
    if target.exists():
        last = start_again(window, where)
        drop(last, target.parent)
        assert target in [row.book.path for row in last.rows]
        end(last)


def test_files_of_somebody_else(window, folder, tmp_path):  # noqa: F811
    out = tmp_path / "out"
    out.mkdir()
    (out / "a.m4b").write_bytes(b"somebody's")
    drop(window, folder / "a.m4b")
    window.output.setText(str(out))
    row = row_of(window)
    edit(window, row, title="New")
    window._refresh()
    update(window)
    assert (out / "a.m4b").read_bytes() == b"somebody's"
    # What the app made and somebody replaced is not replaced again.
    window.output.setText(str(tmp_path / "other"))
    update(window)
    assert row.status == "Tags copied" and row.copied == tmp_path / "other" / "a.m4b"
    make_source(tmp_path / "other", "a.m4b", [2], "aac")
    held = digest(row.copied)
    edit(window, row, title="Newer")
    assert "left alone" in update(window) and digest(tmp_path / "other" / "a.m4b") == held
    # The folder of the original itself.
    window.output.setText(str(folder))
    before = facts(folder)
    window._refresh()
    assert "1 failed" in update(window) and "Choose another output folder" in row.detail and facts(folder) == before


def test_two_with_the_same_name_and_folders_from_tags(window, folder, tmp_path):  # noqa: F811
    other = tmp_path / "in" / "more"
    other.mkdir()
    shutil.copy(folder / "a.m4b", other / "a.m4b")
    out = tmp_path / "out"
    drop(window, folder / "a.m4b", other / "a.m4b")
    window.output.setText(str(out / "{author}"))
    for number, row in enumerate(window.rows):
        edit(window, row, title=f"New {number}")
    assert update(window) == "Made 2 copies with the new tags. The originals were not changed."
    where = [row.copied for row in window.rows]
    assert where == [out / "A B" / "a.m4b", out / "A B" / "a (2).m4b"]
    assert [read_book(path, TOOLS).title for path in where] == ["New 0", "New 1"]
    # Another author later leaves the copy where it is.
    edit(window, window.rows[0], author="C D")
    update(window)
    assert [row.copied for row in window.rows] == where and read_book(where[0], TOOLS).author == "C D"
    convert(window)
    # The converted book of that one goes to the new folder, and its copy is not deleted. The other one replaces its copy.
    assert [read_book(path, TOOLS).codec for path in where] == ["aac", "opus"]
    assert window.places[window.rows[0]].target == out / "C D" / "a.m4b" and window.rows[0].there


def test_a_book_without_an_output_folder(window, folder, monkeypatch):  # noqa: F811
    said = []
    monkeypatch.setattr(app.MessageBox, "information", lambda *args: said.append(args[2]))
    drop(window, folder / "a.m4b")
    edit(window, row_of(window), title="New")
    window.output.setText("")
    window.update_button.click()
    wait(lambda: said)
    assert said == ["Choose an output folder first."] and not window.running and row_of(window).status == "Ready"


def test_the_details_follow_the_place(window, folder, monkeypatch):  # noqa: F811
    shown = []
    drop(window, folder / "a.m4b")
    row = row_of(window)
    edit(window, row, title="New")
    update(window)
    window.table.select_rows([row])
    monkeypatch.setattr(window.info, "show_rows", lambda rows, *_: shown.append([one.status for one in rows]))
    window.save_to(REPLACE)
    assert row.status == "Ready" and shown[-1] == ["Ready"]
    window.save_to(FOLDER)
    assert row.status == "Tags copied" and shown[-1] == ["Tags copied"]
