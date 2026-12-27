"""Joining several files in the real window."""

import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from converter.audio import engine
from converter.window import app
from converter.window.join_dialog import JoinDialog
from test_app import cell, drop, finish, wait, window     # noqa: F401  (a fixture)
from test_engine import TOOLS, digest, ffmpeg


def split_book(folder, count=3, tracks=True, album="Some Tale", **tags):
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for n in range(1, count + 1):
        path = folder / f"Tale {n}.mp3"
        values = {"album": album, "artist": "A B", "title": f"Chapter {n}", **tags}
        if tracks:
            values["track"] = f"{n}/{count}"
        ffmpeg("-f", "lavfi", "-i", "sine=300:d=2", *[x for k, v in values.items()
                                                      for x in ("-metadata", f"{k}={v}")], path)
        files.append(path)
    return files


@pytest.fixture
def answer(monkeypatch):
    """Answers the window for joining without showing it."""
    seen = []

    def set_up(act=lambda dialog: None, good=True):
        def run(dialog):
            seen.append(dialog)
            act(dialog)
            dialog.accept() if good else dialog.reject()
            return good
        monkeypatch.setattr(JoinDialog, "exec", run)
        return seen
    return set_up


def names(window):
    return sorted([path.name for path in row.book.originals] for row in window.rows)


def again(window):
    """What a new start with the same files gives."""
    folder = window.edits.folder
    window.model.remove(list(window.rows))
    window.joins, window.edits = app.JoinStore(folder), app.EditStore(folder)


def test_a_split_book_is_one_row(window, tmp_path):
    files = split_book(tmp_path / "in" / "Tale", 11)
    series = split_book(tmp_path / "in" / "Series", 2, tracks=False)
    drop(window, tmp_path / "in")
    assert len(window.rows) == 3
    row = next(row for row in window.rows if row.book.files)
    assert row.book.originals == [files[0].with_name(f"Tale {n}.mp3") for n in range(1, 12)]
    assert row.book.title == "Some Tale" and len(row.book.chapters) == 11
    window.table.select_rows([row])
    at = window.table.selectionModel().selectedRows()[0].row()
    assert cell(window, "Status", at).data() == "Ready, 11 files"
    assert "11 files in" in window.info.text() and "MP3, " in window.info.text()
    drop(window, files[4], *series)     # they are there already
    assert len(window.rows) == 3


def test_parts_in_the_folder_of_a_volume_are_one_row(window, tmp_path):
    """Without a track in the tags, only the folders tell a volume in parts from a series."""
    for volume, name in enumerate(("Its Start", "Its End"), 1):
        for path in split_book(tmp_path / "in" / "Some Tales" / f"ST 0{volume} - {name}", 2, tracks=False, album=name):
            path.rename(path.with_name(path.name.replace("Tale", name)))
    split_book(tmp_path / "in" / "Tale", 2, tracks=False)
    drop(window, tmp_path / "in")
    assert names(window) == [["Its End 1.mp3", "Its End 2.mp3"], ["Its Start 1.mp3", "Its Start 2.mp3"], ["Tale 1.mp3"],
                             ["Tale 2.mp3"]]


def test_convert_a_joined_book(window, tmp_path):
    files = split_book(tmp_path / "in")
    before = [digest(path) for path in files]
    drop(window, tmp_path / "in")
    [row] = window.rows
    window.start_button.click()
    assert finish(window) == ["Done"]
    target = tmp_path / "in" / "Converted" / "Some Tale.m4b"
    book = engine.read_book(target, TOOLS)
    assert (book.title, book.author, book.chapter_names) == (
        "Some Tale", "A B", ["Chapter 1", "Chapter 2", "Chapter 3"])
    assert abs(book.duration - 6) < 0.2 and [digest(path) for path in files] == before
    # Then only the tags, and after another start it knows its file and its edits.
    row.book.set("title", "Better")
    window._edited([row])
    assert row.status == "Tags changed"
    window.update_button.click()
    assert finish(window) == ["Updated"] and engine.read_book(target, TOOLS).title == "Better"
    again(window)
    drop(window, tmp_path / "in")
    [row] = window.rows
    assert row.book.title == "Better" and row.status == "Already converted"


def test_replace_a_joined_book(window, tmp_path, monkeypatch):
    files, asked, gone = split_book(tmp_path / "in"), [], tmp_path / "bin"
    gone.mkdir()
    monkeypatch.setattr(app.MessageBox, "choose", lambda *a: asked.append(a[2]) or 0)
    monkeypatch.setattr(window, "_trash", lambda path: bool(shutil.move(path, gone)))
    drop(window, tmp_path / "in")
    [row] = window.rows
    window.joins.join(row.book)
    window.save_to(engine.REPLACE)
    window.start_button.click()
    assert finish(window) == ["Done"] and "the 3 files of 1 book" in asked[0]
    assert [path.name for path in (tmp_path / "in").iterdir()] == ["Some Tale.m4b"]
    assert sorted(path.name for path in gone.iterdir()) == [path.name for path in files]
    assert not row.book.files and row.book.codec == "opus" and window.joins.joined == []


def test_merging_chapters_in_the_window(window):
    def book(n, *names):
        title = ["Prologue", "The Road", "Home"][n - 1]
        return engine.Book(Path(f"C:/x/{n}.mp3"), duration=600, tags={"TITLE": [title]},
                           file_tags={"TITLE": [title]}, chapters=[
                               (i * 60, name) for i, name in enumerate(names)])
    dialog = JoinDialog([book(1), book(2)], parent=window)
    merge = dialog.chapters.findData("files")
    assert dialog.chapters.itemText(merge) == "Merge the chapters of the files"
    assert not dialog.chapters.model().item(merge).isEnabled()
    assert "no chapters of their own" in dialog.chapters.itemData(merge, Qt.ToolTipRole)
    assert "no chapters of their own" in dialog.about.text() and not dialog.about.isHidden()
    assert dialog.chapters.currentData() == "each" and dialog.result.text() == "The book gets: 2 chapters"
    dialog.chapters.setCurrentIndex(dialog.chapters.findData("none"))
    assert dialog.result.text() == "The book gets: no chapters"

    dialog = JoinDialog([book(1, "A", "B"), book(2, "B", "C"), book(3)], parent=window)
    assert dialog.chapters.model().item(merge).isEnabled() and dialog.chapters.currentData() == "files"
    assert dialog.about.text().startswith("2 of the 3 files have chapters of their own.")
    assert dialog.result.text() == "The book gets: 4 chapters, 1 of them goes on in the next file"
    dialog.move(1)          # another order, in which nothing goes on
    assert dialog.result.text() == "The book gets: 5 chapters"
    dialog.chapters.setCurrentIndex(dialog.chapters.findData("each"))
    assert dialog.result.text() == "The book gets: 3 chapters"
    dialog = JoinDialog([book(1, "A"), book(2, "B")], parent=window)
    assert dialog.about.isHidden()


def test_join_and_separate(window, tmp_path, answer):
    split_book(tmp_path / "in", tracks=False)
    drop(window, tmp_path / "in")
    assert len(window.rows) == 3
    window.table.selectAll()
    answer(good=False)
    window.join_books()
    assert len(window.rows) == 3
    for row in window.rows:
        row.book.set("GENRE", "Fantasy")

    def act(dialog):
        assert not dialog.by_track.isEnabled() and dialog.chapters.count() == 3
        assert not dialog.up.isEnabled() and dialog.down.isEnabled()
        dialog.move(1)
        assert dialog._rows() == [1] and dialog.up.isEnabled()
        dialog.move(1)
        assert not dialog.down.isEnabled()
        dialog.chapters.setCurrentIndex(dialog.chapters.findData("none"))
    answer(act)
    assert "Join into one book…" in [a.text() for a in window._book_menu().actions()]
    window.join_books()
    assert names(window) == [["Tale 2.mp3", "Tale 3.mp3", "Tale 1.mp3"]]
    assert window.table.selected_rows() == window.rows and window.rows[0].book.chapters == []
    assert window.rows[0].book.genre == "Fantasy"

    # Another order keeps the edits, and the same order is no change.
    menu = [a.text() for a in window._book_menu().actions()]
    assert "Order of the files…" in menu and "Separate again" in menu
    window.rows[0].book.set("title", "Better")
    window._edited(window.rows)
    row = window.rows[0]
    answer()
    window.join_books()
    assert window.rows == [row]
    answer(lambda dialog: (dialog.order("name"), dialog.chapters.setCurrentIndex(0)))
    window.join_books()
    again(window)
    drop(window, tmp_path / "in")
    assert names(window) == [["Tale 1.mp3", "Tale 2.mp3", "Tale 3.mp3"]]
    assert window.rows[0].book.title == "Better" and len(window.rows[0].book.chapters) == 3

    window.table.selectAll()
    window.separate_books()
    assert len(window.rows) == 3 and len(window.table.selected_rows()) == 3
    assert {row.book.tag("TITLE") for row in window.rows} == {"Chapter 1", "Chapter 2", "Chapter 3"}
    again(window)
    drop(window, tmp_path / "in")
    assert len(window.rows) == 3


def test_separated_files_stay_apart(window, tmp_path):
    split_book(tmp_path / "in")
    drop(window, tmp_path / "in")
    window.table.selectAll()
    window.separate_books()
    again(window)
    drop(window, tmp_path / "in")
    assert len(window.rows) == 3 and not any(row.book.files for row in window.rows)


def test_join_a_joined_book_with_a_file(window, tmp_path, answer):
    split_book(tmp_path / "in" / "CD1", 2)
    split_book(tmp_path / "in" / "CD2", 1)
    drop(window, tmp_path / "in")
    assert len(window.rows) == 2
    window.table.selectAll()
    seen = answer()
    window.join_books()
    assert names(window) == [["Tale 1.mp3", "Tale 2.mp3", "Tale 1.mp3"]]
    assert [seen[0].table.item(i, 0).text() for i in range(3)] == [
        "CD1/Tale 1.mp3", "CD1/Tale 2.mp3", "CD2/Tale 1.mp3"]


def test_buttons_are_blocked_while_converting(window, tmp_path):
    split_book(tmp_path / "in", 2)
    drop(window, tmp_path / "in")
    window.table.selectAll()
    window.running = True
    actions = {action.text(): action for action in window._book_menu().actions()}
    assert not actions["Order of the files…"].isEnabled()
    window.separate_books()
    assert len(window.rows) == 1
    window.running = False
