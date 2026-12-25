"""The box that names files from tags, for new files, copies, those that are there already and replaced originals."""

import shutil

import pytest
from PySide6.QtCore import QSettings

from converter.audio import engine
from converter.audio.engine import FOLDER, NEXT_TO, REPLACE, read_book
from converter.books.library import Record
from converter.window import app
from converter.window.rename_dialog import RenameDialog
from test_app import drop, finish, wait, window  # noqa: F401
from test_engine import TOOLS, digest, make_source  # noqa: F401
from test_tagged_copies import convert, edit, end, start_again, update


@pytest.fixture
def folder(tmp_path):
    made = tmp_path / "in"
    made.mkdir()
    for name, title in (("a", "Tale"), ("b", "Other")):
        make_source(made, f"{name}.m4b", [5, 5], "aac", extra=["-metadata", f"album={title}", "-metadata", "artist=A B"])
    return made


@pytest.fixture
def named(window, folder, tmp_path):  # noqa: F811
    """The window with both books, and names from titles."""
    drop(window, folder)
    window.output.setText(str(tmp_path / "out"))
    window.also_rename.setChecked(True)
    window.names.setCurrentText("{title}")
    return window


@pytest.fixture
def asked(monkeypatch):
    """The windows with new names that were shown. All are accepted."""
    seen = []
    monkeypatch.setattr(RenameDialog, "exec", lambda dialog: seen.append(dialog) or True)
    return seen


def names(folder):  # noqa: F811
    return sorted(path.name for path in folder.iterdir() if path.is_file() and path.name != "meta.txt") if folder.exists() else []


def row_of(window, name):  # noqa: F811
    return next(row for row in window.rows if row.book.path.stem == name)


def test_the_box_and_its_example(window, folder, tmp_path):  # noqa: F811
    window.show()
    drop(window, folder / "a.m4b")
    assert window.also_rename.text() == "Rename files" and not window.also_rename.isChecked()
    assert window.names.isHidden() and window.insert_name.isHidden()
    assert window.result.full.endswith("a.m4b") or "Choose" in window.result.full
    height = window.minimumSizeHint().height()
    window.also_rename.setChecked(True)
    assert not (window.names.isHidden() or window.insert_name.isHidden())
    assert window.minimumSizeHint().height() == height      # nothing moves
    window.names.setCurrentText("{author} - {title}")
    window.output.setText(str(tmp_path / "out" / "{author}"))
    window._refresh()
    assert window.result.toolTip().endswith(str(tmp_path / "out" / "A B" / "A B - Tale.m4b")) or \
        str(tmp_path / "out" / "A B" / "A B - Tale.m4b") in window.result.full
    edit(window, window.rows[0], title="Newer")
    window._refresh()
    assert "A B - Newer.m4b" in window.result.full
    folder_part, name, _ = window.result.parts()
    assert name == "A B - Newer.m4b" and not folder_part.endswith(name)
    window.save_to(REPLACE)
    assert window.result.full == str(folder / "A B - Newer.m4b")
    window.save_to(NEXT_TO)
    assert "A B - Newer (Audiothecary).m4b" in window.result.full
    window.names.setCurrentText("{wrong}")
    assert "{wrong}" in window.result.full
    window.start_button.click()
    assert not window.running and not window.starting.busy and "names of the files" in window.left.text()
    window.names.setCurrentText("{title}")
    again = app.Window(QSettings(window.store.fileName(), QSettings.IniFormat))
    assert again.also_rename.isChecked() and again.names.currentText() == "{title}"
    end(again)


def test_an_old_setting_is_taken_over(window):  # noqa: F811
    window.store.setValue("Names/rename", True)
    window.store.setValue("Names/pattern", "{part} - {title}")
    again = app.Window(QSettings(window.store.fileName(), QSettings.IniFormat))
    assert again.also_rename.isChecked() and again.names.currentText() == "{part} - {title}"
    end(again)


@pytest.mark.parametrize("where", [FOLDER, NEXT_TO])
def test_new_files_and_later_tags(named, folder, tmp_path, asked, where):
    named.save_to(where)
    out, tail = (tmp_path / "out", "") if where == FOLDER else (folder, " (Audiothecary)")
    sources = {name: digest(folder / name) for name in ("a.m4b", "b.m4b")}
    row = row_of(named, "a")
    convert(named)
    assert {f"Tale{tail}.m4b", f"Other{tail}.m4b"} <= set(names(out)) and len(named.places) == 2
    assert named.places[row].target == out / f"Tale{tail}.m4b" and row.there
    # With other tags, it is still the same file, and Update files gives it the new name.
    edit(named, row, title="Second")
    assert row.there and named.places[row].target == out / f"Tale{tail}.m4b"
    assert update(named) == "Updated 1 book. 1 was already up to date. Renamed 1 file."
    assert named.places[row].target == out / f"Second{tail}.m4b" and row.there
    assert f"Tale{tail}.m4b" not in names(out)
    named.undo()
    wait(lambda: not named.renaming)
    assert f"Tale{tail}.m4b" in names(out) and f"Second{tail}.m4b" not in names(out)
    named.undo(redo=True)
    wait(lambda: not named.renaming)
    # Converted once more after another change, the file of the old name does not stay.
    edit(named, row, title="Third")
    named.replace.setChecked(True)
    before = len(names(out))
    convert(named)
    assert f"Third{tail}.m4b" in names(out) and f"Second{tail}.m4b" not in names(out) and len(names(out)) == before
    assert named.places[row].target == out / f"Third{tail}.m4b" and read_book(named.places[row].target, TOOLS).title == "Third"
    assert not asked and {name: digest(folder / name) for name in sources} == sources
    # At the next start, the folder has no double books.
    named._save_list()
    again = start_again(named, where)
    if where == FOLDER:
        again.output.setText(str(out))
    drop(again, folder)
    again._refresh()
    assert sorted(one.book.path.name for one in again.rows) == ["a.m4b", "b.m4b"] and all(one.there for one in again.rows)
    end(again)


def test_a_book_converted_under_an_earlier_name(named, folder, tmp_path):
    out, row = tmp_path / "out", row_of(named, "a")
    named.also_rename.setChecked(False)
    convert(named)
    assert names(out) == ["a.m4b", "b.m4b"]
    named.also_rename.setChecked(True)
    assert row.there and "already converted" in convert(named) and names(out) == ["a.m4b", "b.m4b"]
    update(named)
    assert names(out) == ["Other.m4b", "Tale.m4b"]
    named.also_rename.setChecked(False)         # and back: it stays the same file
    named._refresh()
    assert row.there and named.places[row].target == out / "Tale.m4b"


def test_copies_get_names_too(named, folder, tmp_path, asked):
    out, row = tmp_path / "out", row_of(named, "a")
    before = {path.name: (digest(path), path.stat().st_mtime_ns) for path in folder.iterdir()}
    edit(named, row, title="First")
    update(named)
    assert names(out) == ["First.m4b"] and row.copied == out / "First.m4b"
    edit(named, row, title="Second")
    assert "Renamed 1 file." in update(named) and names(out) == ["Second.m4b"] and row.copied == out / "Second.m4b"
    named.undo()
    wait(lambda: not named.renaming)
    assert names(out) == ["First.m4b"] and row.copied == out / "First.m4b"
    named.undo(redo=True)
    wait(lambda: not named.renaming)
    convert(named)          # the same name, so it takes the place of the copy
    assert names(out) == ["Other.m4b", "Second.m4b"] and row.there and not named.tagged.targets
    assert read_book(out / "Second.m4b", TOOLS).codec == "opus" and not asked
    assert {path.name: (digest(path), path.stat().st_mtime_ns) for path in folder.iterdir()} == before


def test_a_name_that_is_taken(named, folder, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    make_source(out, "Tale.m4b", [2], "aac")            # another book
    held = digest(out / "Tale.m4b")
    a, b = row_of(named, "a"), row_of(named, "b")
    edit(named, b, title="Tale")
    convert(named)
    assert names(out) == ["Tale (2).m4b", "Tale (3).m4b", "Tale.m4b"] and digest(out / "Tale.m4b") == held
    # The number stays, also when the tags are written again.
    edit(named, a, narrator="N")
    assert "renamed" not in update(named).casefold() and named.places[a].target == out / "Tale (2).m4b"
    # One that is there already keeps its name if the new one is taken, and that is said.
    edit(named, a, title="Third")
    (out / "Third.m4b").write_bytes(b"somebody's")
    assert "1 could not be renamed" in update(named) and "already a file called Third.m4b" in a.detail
    assert named.places[a].target == out / "Tale (2).m4b" and (out / "Third.m4b").read_bytes() == b"somebody's"
    named.replace.setChecked(True)
    edit(named, a, title="Third", narrator="M")
    text = convert(named)
    assert "could not be renamed" in text and (out / "Third.m4b").read_bytes() == b"somebody's"
    assert read_book(out / "Tale (2).m4b", TOOLS).narrator == "M"


def test_originals_that_are_replaced(named, folder, asked, monkeypatch, tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    monkeypatch.setattr(app.Window, "_trash", staticmethod(lambda path: bool(shutil.move(path, bin_ / path.name))))
    monkeypatch.setattr(app.MessageBox, "question", lambda *_: app.MessageBox.Yes)
    monkeypatch.setattr(app.MessageBox, "warning", lambda *_: app.MessageBox.Yes)
    (folder / "a.jpg").write_bytes(b"picture")
    named.save_to(REPLACE)
    row = row_of(named, "a")
    original = digest(folder / "a.m4b")
    convert(named)
    assert len(asked) == 1 and names(folder) == ["Other.m4b", "Tale.jpg", "Tale.m4b"], [r.detail for r in named.rows]
    assert row.book.path == folder / "Tale.m4b" and row.book.codec == "opus" and digest(bin_ / "a.m4b") == original
    assert "It was called a.m4b" in row.detail and "Renamed 2 files." in named.left.text()
    # Cancelled, nothing happens.
    monkeypatch.setattr(RenameDialog, "exec", lambda _: False)
    edit(named, row, title="No")
    named.update_button.click()
    wait(lambda: not named.starting.busy)
    assert not named.running and names(folder) == ["Other.m4b", "Tale.jpg", "Tale.m4b"]


def test_originals_with_the_right_names_are_not_asked_about(named, folder, asked, monkeypatch):
    said = []
    monkeypatch.setattr(app.MessageBox, "question", lambda *args: said.append(args[2]) or app.MessageBox.Yes)
    named.save_to(REPLACE)
    update(named)
    assert len(asked) == 1 and names(folder) == ["Other.m4b", "Tale.m4b"] and not said
    edit(named, row_of(named, "Tale"), narrator="N")
    update(named)
    assert len(asked) == 1 and said and read_book(folder / "Tale.m4b", TOOLS).narrator == "N"


def test_joined_books_and_folders_from_tags(named, folder, tmp_path, asked):
    out = tmp_path / "out"
    named.output.setText(str(out / "{author}"))
    one, two = row_of(named, "a"), row_of(named, "b")
    named._exchange([one, two], [app.joining.join([one.book, two.book])], "joining 2 files", lambda: ())
    row, = named.rows
    edit(named, row, title="Whole")
    convert(named)
    assert names(out / "A B") == ["Whole.m4b"] and named.places[row].target == out / "A B" / "Whole.m4b"
    assert read_book(out / "A B" / "Whole.m4b", TOOLS).duration == pytest.approx(20, abs=1)
    edit(named, row, title="All")
    update(named)
    assert names(out / "A B") == ["All.m4b"] and row.there
    # Another author does not move it.
    edit(named, row, author="C D")
    update(named)
    assert named.places[row].target == out / "A B" / "All.m4b" and row.there


def test_a_book_without_a_title_keeps_its_name(named, folder, tmp_path):
    for row in named.rows:
        edit(named, row, title="")
    convert(named)
    assert names(tmp_path / "out") == ["a.m4b", "b.m4b"]


def test_show_converted_file(named, tmp_path, monkeypatch):
    shown, row = [], row_of(named, "a")
    monkeypatch.setattr(named, "_reveal", shown.append)

    def reveal(text):
        named.table.select_rows([row])
        actions = [one for one in named._book_menu().actions() if one.text() == text]
        assert actions and actions[0].isEnabled()
        actions[0].trigger()
        return shown[-1]
    edit(named, row, title="New")
    update(named)
    assert reveal("Show copy with the new tags") == tmp_path / "out" / "New.m4b"
    convert(named)
    edit(named, row, title="Newer")
    update(named)
    assert reveal("Show converted file") == tmp_path / "out" / "Newer.m4b"


def test_zeros_for_the_whole_series(window, folder, tmp_path):  # noqa: F811
    """What the list and the library have decides together."""
    window.show()
    drop(window, folder / "a.m4b")
    window.also_rename.setChecked(True)
    window.names.setCurrentText("{series} {part} - {title}")
    window.output.setText(str(tmp_path / "out"))
    row = window.rows[0]
    window.table.select_rows([row])
    edit(window, row, series="Saga", part="2")
    assert window.result.name == "Saga 02 - Tale.m4b"
    edit(window, row, part="100")
    assert window.result.name == "Saga 100 - Tale.m4b"
    edit(window, row, part="2")             # its own older state in the library does not count
    window.library_work.submit(int).result()
    window._forget_parts()
    window._refresh()
    wait(lambda: not window.counting.busy)
    assert window.result.name == "Saga 02 - Tale.m4b"
    other = engine.Book(tmp_path / "gone.m4b", duration=5000)
    for name, text in (("title", "Late"), ("series", "saga"), ("part", "101")):
        other.set(name, text)
    window.library.put([Record.of(other, b"")])
    window._forget_parts()
    window._refresh()
    wait(lambda: not window.counting.busy)
    assert window.result.name == "Saga 002 - Tale.m4b"
    window.names.setCurrentText("{part:0} - {title}")
    assert window.result.name == "2 - Tale.m4b"
    window.names.setCurrentText("{part:x} - {title}")
    assert window.result.full.startswith("{part:x} is not known. The number of zeros")
    window.names.setCurrentText("{title}")
    window.output.setText(str(tmp_path / "out" / "{part:x}"))
    window.start_button.click()
    assert not window.running and "output folder does not work" in window.left.text()
