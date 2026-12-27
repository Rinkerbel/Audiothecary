"""Update files with new names for the files, and folders from tags, in the window."""

import json
import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from converter.audio import engine
from converter.audio.engine import read_book
from converter.audio.transcript import Transcript
from converter.books import renaming, transcripts
from converter.books.edits import EditStore
from converter.window import app
from converter.window.rename_dialog import NEW, NOTE, RenameDialog
from test_app import change_originals, drop, finish, wait, window  # noqa: F401
from test_engine import TOOLS, cover, digest, m4b  # noqa: F401



@pytest.fixture
def folder(tmp_path, m4b):  # noqa: F811
    """Two finished books, one with files of its name."""
    made = tmp_path / "in"
    made.mkdir()
    for name in "ab":
        shutil.copy(m4b, made / f"{name}.m4b")
    for name in ("a.cue", "a.jpg", "cover.png"):
        (made / name).write_bytes(name.encode())
    return made


@pytest.fixture
def pattern(monkeypatch):
    """What is chosen in the window with the new names. None cancels it."""
    chosen = {"pattern": "{title}", "seen": []}

    def answer(dialog):
        chosen["seen"].append(dialog)
        if chosen["pattern"] is None:
            return False
        dialog.pattern.setCurrentText(chosen["pattern"])
        return True
    monkeypatch.setattr(RenameDialog, "exec", answer)
    return chosen


def names(folder):  # noqa: F811
    return sorted(path.name for path in folder.iterdir())


def edit(window, row, **tags):  # noqa: F811
    for name, text in tags.items():
        row.book.set(name, text)
    window._edited([row])


def update(window):  # noqa: F811
    window.update_button.click()
    finish(window)
    return window.left.text()


def settle(window):  # noqa: F811
    wait(lambda: not window.renaming, 10)
    window.library_work.submit(lambda: None).result(10)


def add(window, folder):  # noqa: F811
    drop(window, folder)
    change_originals(window)
    window.also_rename.setChecked(True)
    window.table.selectAll()
    return sorted(window.rows, key=lambda row: row.book.path.name)


def test_off_by_default(window, folder, pattern):  # noqa: F811
    assert not window.also_rename.isChecked()
    drop(window, folder)
    change_originals(window)
    window.table.selectAll()
    edit(window, window.rows[0], title="New")
    assert update(window) == "Updated 1 book. 1 has no edits." and not pattern["seen"]
    assert names(folder) == ["a.cue", "a.jpg", "a.m4b", "b.m4b", "cover.png"]


def test_the_file_itself_and_back(window, folder, pattern):  # noqa: F811
    one, two = add(window, folder)
    old, untouched = one.book.path, digest(folder / "b.m4b")
    edit(window, one, title="New")
    edit(window, two, title="Other", author="Ann")
    window.table.select_rows([one])
    assert update(window) == "Updated 1 book. Renamed 1 file."
    assert names(folder) == ["New.cue", "New.jpg", "New.m4b", "b.m4b", "cover.png"] and digest(folder / "b.m4b") == untouched
    assert one.status == "Updated" and one.book.path == folder / "New.m4b" and one.detail.endswith("It was called a.m4b.")
    assert read_book(one.book.path, TOOLS).title == "New" and not one.book.is_edited()
    assert f"Renamed {old} to New.m4b" in window.log.toPlainText()
    written = digest(folder / "New.m4b")

    window._save_list()                 # the list of the next start
    assert {book.path.name for book in window.list.load()[0]} == {"New.m4b", "b.m4b"}
    window.undo()                       # the name comes first, and then the edits before it
    settle(window)
    assert names(folder) == ["a.cue", "a.jpg", "a.m4b", "b.m4b", "cover.png"] and one.book.path == old
    assert digest(old) == written and window.arrows.said.text() == "Undone: renamed a.m4b to New.m4b"
    window.undo(redo=True)
    settle(window)
    assert one.book.path == folder / "New.m4b" and (folder / "New.cue").read_bytes() == b"a.cue"
    # Edits after it are remembered under the new name, and all at once goes back too.
    edit(window, one, author="Bob")
    assert json.loads(window.edits.file.read_text(encoding="utf-8"))[EditStore.key(one.book)]["set"]["ARTIST"] == ["Bob"]
    window.undo(count=2)
    settle(window)
    assert one.book.path == old and one.book.author != "Bob" and EditStore.key(two.book) in window.edits.edits


def test_what_is_remembered_follows(window, folder, pattern, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(transcripts, "folder", tmp_path / "heard")
    one, two = add(window, folder)
    heard = Transcript()
    heard = Transcript.from_list([(0, 5, [(1, "word")])])
    transcripts.save(one.book, heard)
    window._note("Adding/copies", one.book.path)
    edit(window, one, title="New")
    window.library.flush()
    update(window)
    settle(window)
    window.library.flush()
    places = {Path(known.record.place).name for known in window.library.known()}
    assert "New.m4b" in places and "a.m4b" not in places
    assert transcripts.load(one.book).as_list() == heard.as_list()
    assert str(folder / "New.m4b") in window.store.value("Adding/copies", "", str).split("|")


def test_only_the_name(window, folder, pattern):  # noqa: F811
    """Without edits, nothing is written, but the file still gets its name."""
    one, two = add(window, folder)
    pattern["pattern"] = "{series} {part} - {title}"
    before, title = digest(folder / "a.m4b"), one.book.title
    window.table.select_rows([one])
    assert window.update_button.isEnabled() and update(window) == "Updated 0 books. Renamed 1 file."
    assert digest(one.book.path) == before and title in one.book.path.stem and one.book.path.stem.startswith(one.book.series)
    assert not window.update_button.isEnabled()         # it has that name now


def test_names_that_clash(window, folder, pattern):  # noqa: F811
    one, two = add(window, folder)
    (folder / "taken.M4B").write_bytes(b"somebody's")
    edit(window, one, title="Taken")
    edit(window, two, title="Fine")
    assert update(window) == ("Updated 2 books. Renamed 1 file. 1 could not be renamed. Select it to see why."), two.detail
    assert names(folder) == ["Fine.m4b", "a.cue", "a.jpg", "a.m4b", "cover.png", "taken.M4B"]
    assert (folder / "taken.M4B").read_bytes() == b"somebody's"
    assert read_book(one.book.path, TOOLS).title == "Taken" and "already a file called Taken.m4b" in one.detail
    edit(window, one, title="Same")
    edit(window, two, title="SAME")
    assert "Renamed" not in update(window) and names(folder)[0] == "Fine.m4b"
    assert "Another book would also be called" in two.detail


def test_a_file_that_cannot_be_renamed(window, folder, pattern, monkeypatch):  # noqa: F811
    one, two = add(window, folder)
    edit(window, one, title="New")
    window.table.select_rows([one])
    real = renaming._give_name

    def held(old, new):
        if old.suffix == ".jpg":
            raise PermissionError("It is open in another program")
        real(old, new)
    monkeypatch.setattr(renaming, "_give_name", held)
    assert "1 could not be renamed. Select it to see why." in update(window)
    assert names(folder) == ["a.cue", "a.jpg", "a.m4b", "b.m4b", "cover.png"] and one.book.path == folder / "a.m4b"
    assert read_book(one.book.path, TOOLS).title == "New" 
    assert "open in another program" in one.detail, one.detail
    # Undoing a name that cannot be given back says so, and the list keeps the file that is there.
    monkeypatch.setattr(renaming, "_give_name", real)
    edit(window, one, title="Newer")
    window.table.select_rows([one])
    update(window)
    (folder / "a.m4b").write_bytes(b"somebody's")
    window.undo()
    settle(window)
    assert "could not be renamed" in window.left.text() and one.book.path == folder / "Newer.m4b"
    assert (folder / "a.m4b").read_bytes() == b"somebody's" and (folder / "Newer.cue").exists()


def test_a_book_that_fails_keeps_its_name(window, folder, pattern, monkeypatch):  # noqa: F811
    one, two = add(window, folder)
    edit(window, one, title="New")
    window.table.select_rows([one])
    monkeypatch.setattr(engine, "save_tags", lambda *_: (_ for _ in ()).throw(engine.ConversionError("no room")))
    assert "1 failed" in update(window) and one.book.path == folder / "a.m4b" and (folder / "a.m4b").exists()
    pattern["pattern"] = None
    window.update_button.click()
    assert not window.running and names(folder) == ["a.cue", "a.jpg", "a.m4b", "b.m4b", "cover.png"]


@pytest.mark.parametrize("beside", [False, True])
def test_the_converted_file(window, folder, pattern, beside):  # noqa: F811
    """It gets the name, and the original keeps its own."""
    one, two = add(window, folder)
    out = folder if beside else folder / "Converted"
    window.save_to(engine.NEXT_TO if beside else engine.FOLDER)
    window.also_rename.setChecked(False)        # it was converted before the names came from the tags
    window.table.select_rows([one])
    window.selected_button.click()
    finish(window)
    window.also_rename.setChecked(True)
    window.names.setCurrentText("{title}")
    ending = " (Audiothecary)" if beside else ""
    original = digest(folder / "a.m4b")
    window.made.targets.clear()         # as if another computer had converted it
    window.made.originals.clear()
    edit(window, one, title="New")
    assert "Updated 1 book." in update(window) and "Renamed 1 file." in window.left.text()
    new = out / f"New{ending}.m4b"
    assert read_book(new, TOOLS).title == "New" and digest(folder / "a.m4b") == original and (folder / "a.cue").exists()
    assert one.status == "Updated" and one.there and window.places[one].target == new and not (out / f"a{ending}.m4b").exists()
    # The app still knows it, also at the next start and when the folder is added again.
    again = app.Window(QSettings(window.store.fileName(), QSettings.IniFormat))
    again.tools = TOOLS
    if beside:
        again.save_to(engine.NEXT_TO)
    drop(again, folder)
    assert sorted(row.book.path.name for row in again.rows) == ["a.m4b", "b.m4b"]
    assert [row.status for row in again.rows if row.book.path.name == "a.m4b"] == ["Already converted"]
    again.closing.set()
    again.close()
    window.undo()
    settle(window)
    assert (out / f"a{ending}.m4b").exists() and not new.exists() and window.places[one].target == out / f"a{ending}.m4b"
    assert one.book.path == folder / "a.m4b" and one.there


def test_a_book_of_several_files_keeps_their_names(window, folder, pattern):  # noqa: F811
    one, two = add(window, folder)
    window.table.selectAll()
    window._exchange([one, two], [app.joining.join([one.book, two.book])], "joining 2 files", lambda: ())
    row, = window.rows
    edit(window, row, title="New")
    window.table.select_rows([row])
    assert not window.update_button.isEnabled() and names(folder)[2:4] == ["a.m4b", "b.m4b"]


def test_the_preview(window, folder):  # noqa: F811
    drop(window, folder)
    books = [row.book for row in window.rows]
    items = [renaming.Item(book, book.path) for book in books]
    books[0].set("title", "New")
    dialog = RenameDialog(items, renaming.look(items), "")
    assert dialog.text() == "{series} {part} - {title}"
    dialog.pattern.setCurrentText("{title}")
    assert dialog.table.item(0, NEW).text() == "New.m4b" and "2 files" in dialog.table.item(0, NOTE).text()
    assert "a.cue \u2192 New.cue" in dialog.table.item(0, NOTE).toolTip()
    books[1].set("title", "new")
    dialog.refresh()
    assert dialog.note.text() == "0 of 2 files get a new name. 2 cannot be renamed and only get their tags."
    assert [dialog.table.item(0, column).text() for column in (NEW, NOTE)] == ["New.m4b", "Two books would get it"]
    dialog.pattern.setCurrentText("{titel}")
    assert dialog.note.text() == "{titel} is not known." and not dialog.box.button(app.widgets.OkCancel.Ok).isEnabled()
    dialog.pattern.setCurrentText("")
    dialog.findChild(app.PlacesButton).insert("title")
    assert dialog.text() == "{title}"
    assert names(folder) == ["a.cue", "a.jpg", "a.m4b", "b.m4b", "cover.png"]
    dialog.close()


# ---------------------------------------------------------------- folders from tags

def test_the_output_folder(window, folder):  # noqa: F811
    assert window.result.full == "Choose an output folder." or window.result.note == "(made-up book)"
    window.output.setText(str(folder / "Converted"))
    window.insert_place.insert("author")
    assert window.output.text() == str(folder / "Converted" / "{author}")
    assert "Ann Example" in window.result.full and window.result.isVisible() and not window.keep_folders.isEnabled()
    drop(window, folder)
    row = window.rows[0]
    edit(window, row, author="..")
    window.insert_place.insert("title")     # right behind the other one, in the same folder
    assert window.output.text().endswith("{author}{title}")
    window.output.setText(str(folder / "Converted" / "{author}" / "{series}"))
    window.table.select_rows([row])
    where = folder / "Converted" / row.book.series
    assert window.result.full == str(where / 'a.m4b') and window.places[row].target == where / "a.m4b"
    window.start_button.click()
    finish(window)
    assert (where / "a.m4b").is_file() and row.status == "Done"
    edit(window, row, series="Changed")     # the finished book stays where it is
    assert row.status == "Tags changed" and window.places[row].target == where / "a.m4b"
    update(window)
    assert read_book(where / "a.m4b", TOOLS).series == "Changed" and row.status == "Updated"
    window.output.setText(str(folder / "Converted" / "{autor}" / "{title}"))
    assert window.result.full.startswith("{autor} is not known.")
    window.save_to(engine.NEXT_TO)
    assert window.result.full.endswith("a (Audiothecary).m4b") and not window.insert_place.isVisible()
    window.table.clearSelection()
    assert window.result.note == "(first book in the list)"


def test_ready_made_folders(window, folder):  # noqa: F811
    """They take the place of the tags that are there, and the folder that was chosen stays."""
    choices = {action.text().split("\t")[0]: action for action in window.insert_place.menu().actions()}
    choices["A folder for each series"].trigger()
    assert window.output.text() == str(Path("{author}", "{series}")) and window.result.full == "Choose an output folder."
    window.output.setText(str(folder / "Converted" / "{title}"))
    choices["A folder for each book"].trigger()
    assert window.output.text() == str(folder / "Converted" / "{author}" / "{series}" / "{part} - {title}")
    assert window.store.value("Conversion/output_folder") == Path(window.output.text()).as_posix()
    drop(window, folder)
    row = window.rows[0]
    window.table.select_rows([row])
    edit(window, row, author="Ann Example", series="Harbour", part="2", title="The Lamp")
    assert window.result.full == str(folder / "Converted" / "Ann Example" / "Harbour" / "02 - The Lamp" / "a.m4b")
    edit(window, row, series="", part="")
    assert window.result.full == str(folder / "Converted" / "Ann Example" / "The Lamp" / "a.m4b")
    assert "A folder for each book" not in [action.text().split("\t")[0] for action in window.insert_name.menu().actions()]


def test_the_result_is_where_it_goes(window, folder):  # noqa: F811
    drop(window, folder)
    row = window.rows[0]
    window.table.select_rows([row])
    window.output.setText(str(folder / "Converted"))
    window.names.setCurrentText("{author} - {title}")
    for keep, rename in ((False, False), (True, False), (True, True), (False, True)):
        window.keep_folders.setChecked(keep)
        window.also_rename.setChecked(rename)
        assert window.result.full == str(window.places[row].target), (keep, rename)
    window.result.setFixedWidth(150)
    before, name, note = window.result.parts()
    assert window.result.fontMetrics().horizontalAdvance(before + name + note) <= 150
    assert name and window.result.toolTip()
