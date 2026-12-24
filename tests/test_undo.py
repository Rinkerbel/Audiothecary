"""Ctrl+Z and Ctrl+Y in the main window."""

import json
import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QBuffer, QObject, Qt, Signal
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from test_app import cell, drop, finish, wait, window  # noqa: F401  (window is a fixture)
from test_engine import TOOLS, cover, digest, m4b  # noqa: F401  (fixtures)
from converter.audio import engine
from converter.audio.engine import read_book, read_cover
from converter.audio.listening import Result
from converter.books import history
from converter.window import app
from converter.window.dialogs import TagEditor
from converter.window.join_dialog import JoinDialog
from converter.window.lookup_dialog import Choice


def said(window):  # noqa: F811
    """What stands beside the arrows."""
    return window.arrows.said.text()


def png(size):
    image, buffer = QImage(size, size, QImage.Format_RGB32), QBuffer()
    image.fill(size)
    buffer.open(QBuffer.WriteOnly)
    assert image.save(buffer, "PNG")
    return buffer.data().data()


@pytest.fixture
def three(window, m4b, tmp_path):  # noqa: F811
    """Three books in the list, by name, without edits."""
    for name in "abc":
        shutil.copy(m4b, tmp_path / f"{name}.m4b")
    drop(window, *(tmp_path / f"{name}.m4b" for name in "abc"))
    return [next(row for row in window.rows if row.book.path.stem == name) for name in "abc"]


def press(window, keys):  # noqa: F811
    key = {"Z": Qt.Key_Z, "Y": Qt.Key_Y}[keys[-1]]
    window.table.setFocus()
    window.activateWindow()
    QTest.keyClick(window.table, key, Qt.ControlModifier | (Qt.ShiftModifier if "Shift" in keys else Qt.NoModifier))


def test_a_cell_and_back(window, three):  # noqa: F811
    old = three[0].book.author
    place = window.rows.index(three[0])
    window.table.sorter.setData(cell(window, "Author", window.table.ordered_rows().index(three[0])), "Ann")
    assert window.rows[place].book.author == "Ann" and three[0].book.is_edited()
    press(window, "Z")
    assert three[0].book.author == old and not three[0].book.is_edited()
    assert said(window).startswith("Undone: author of 1 book: ") and window.table.selected_rows() == [three[0]]
    assert not window.edits.edits       # also for the next start
    press(window, "Y")
    assert three[0].book.author == "Ann" and said(window).startswith("Redone: author of 1 book: ")
    press(window, "Z")
    press(window, "Shift+Z")
    assert three[0].book.author == "Ann" and window.edits.edits
    press(window, "Z")
    press(window, "Z")
    assert not window.rows and said(window) == "Undone: adding 3 books: Spice and Wolf, Vol. 1 and 2 more"
    press(window, "Z")
    assert said(window) == "Nothing to undo"
    press(window, "Y")
    assert len(window.rows) == 3 and not window.left.text()


def test_many_books_are_one_step(window, three, cover, monkeypatch):  # noqa: F811
    window.table.selectAll()
    before = [history.State.of(row.book) for row in three]
    covers = [read_cover(row.book, TOOLS) for row in three]
    window.set_cover(png(20))
    monkeypatch.setattr(TagEditor, "exec", lambda editor: (
        editor.fields["narrator"].setText("Bob"), editor.fields["GENRE"].setText("Fantasy"), editor.accept()))
    window.edit_tags()
    assert {row.book.narrator for row in three} == {"Bob"}
    window.swap_author_and_narrator()
    heard = Result([(0, "One"), (3, "Two")], {3: "Why"}, [])
    for row in three:
        row.book.take_heard(heard)
    window._edited(three)
    window.discard_edits()
    assert [history.State.of(row.book) for row in three] == before
    texts = []
    for _ in range(5):
        window.undo()
        texts.append(said(window).split(": ")[1])
    assert texts[1:] == ["chapters of 3 books", "author and narrator of 3 books", "narrator and genre of 3 books",
                         "cover of 3 books"]
    assert [history.State.of(row.book) for row in three] == before and texts[0] == "changes of 3 books"
    assert [read_cover(row.book, TOOLS) for row in three] == covers and all(row.book.has_cover for row in three)
    for _ in range(4):
        window.undo(redo=True)
    assert three[1].book.chapters == heard.chapters and three[1].book.doubts == {3: "Why"}
    assert three[1].book.author == "Bob" and three[1].book.new_cover == png(20)
    window.undo()
    window.set_cover(b"")
    assert not window.history.undone        # another edit ends what can be redone


def test_removed_books_come_back(window, three):  # noqa: F811
    order = list(window.rows)
    three[1].book.set("title", "Better")
    window._edited([three[1]])
    window.table.select_rows([order[1]])
    window._remove_selected()
    window.clear.click()
    assert not window.rows
    undo = window.arrows.arrows[False]
    assert "Undo removing 2 books: " in undo.toolTip() and "(Ctrl+Z)" in undo.toolTip()
    undo.click()
    assert window.rows == [order[0], order[2]] and said(window).startswith("Undone: removing 2 books")
    window.undo()
    assert window.rows == order and window.table.selected_rows() == [order[1]]
    window.undo(redo=True)
    assert window.rows == [order[0], order[2]]
    drop(window, order[1].book.path)        # added again by hand, which is a step too
    assert len(window.rows) == 3 and order[1] not in window.rows
    window.undo(count=2)
    assert window.rows == order and said(window) == "Undone: 2 actions"
    wait(lambda: not window.checking)


def test_the_arrows(window, three):  # noqa: F811
    arrows = window.arrows
    undo, redo = arrows.arrows[False], arrows.arrows[True]
    assert undo.isEnabled() and not redo.isEnabled() and not redo.toolTip()     # the books were added
    for text in ("One", "Two", "Three"):
        three[0].book.set("series", text)
        window._edited([three[0]])
    width = arrows.width(), window.start_button.x()
    arrows.open(False)
    steps = arrows.list
    assert [steps.item(n).text()[:19] for n in range(steps.count())] == ["Series of 1 book: S"] * 3 + ["Adding 3 books: Spi"]
    assert [steps.item(n).isSelected() for n in range(4)] == [True, False, False, False]
    QTest.mouseMove(steps.viewport(), steps.visualItemRect(steps.item(2)).center())
    steps.mark(2)
    assert [steps.item(n).isSelected() for n in range(4)] == [True, True, False, False]
    QTest.mouseClick(steps.viewport(), Qt.LeftButton, pos=steps.visualItemRect(steps.item(1)).center())
    assert three[0].book.series == "One" and said(window) == "Undone: 2 actions" and redo.isEnabled()
    assert (arrows.width(), window.start_button.x()) == width
    arrows.open(True)
    QTest.keyClick(arrows.list, Qt.Key_Down)
    QTest.keyClick(arrows.list, Qt.Key_Return)
    assert three[0].book.series == "Three" and not redo.isEnabled()
    window.running = True
    window._refresh()
    assert not undo.isEnabled()
    window.undo()
    assert three[0].book.series == "Three"
    window.running = False
    window._refresh()
    assert undo.isEnabled()


def test_the_text_goes_away(window, three):  # noqa: F811
    window.undo()
    label = window.arrows.said
    assert label.text() and label.wait.isActive()
    label.wait.timeout.emit()
    wait(lambda: not label.text())


def test_text_fields_keep_their_own(window, three):  # noqa: F811
    window.show()
    three[0].book.set("title", "Better")
    window._edited([three[0]])
    window.output.setFocus()
    before = window.output.text()
    QTest.keyClicks(window.output, "x")
    QTest.keyClick(window.output, Qt.Key_Z, Qt.ControlModifier)
    assert window.output.text() == before and three[0].book.title == "Better"


def joined(window):  # noqa: F811
    return {name: [sorted(Path(file).name for file in (entry["files"] if name == "joined" else entry)) for entry in entries]
            for name, entries in json.loads(window.joins.file.read_text("utf-8")).items()}


def test_joining_and_separating(window, three, monkeypatch):  # noqa: F811
    a, b, c = three
    a.book.set("title", "Better")
    window._edited([a])
    order = list(window.rows)
    monkeypatch.setattr(JoinDialog, "exec", lambda dialog: dialog.accept() or True)
    window.table.select_rows([a, b])
    window.join_books()
    [book] = [row for row in window.rows if row.book.files]
    book.book.set("title", "Both")
    window._edited([book])
    assert joined(window) == {"joined": [["a.m4b", "b.m4b"]], "apart": []}
    window.undo()
    window.undo()
    assert window.rows == order and said(window).startswith("Undone: joining 2 files: ")
    assert a.book.title == "Better" and not a.book.files and joined(window) == {"joined": [], "apart": []}
    window.undo()
    assert not a.book.is_edited()
    window.undo(redo=True, count=3)
    assert book in window.rows and len(window.rows) == 2 and book.book.title == "Both"
    assert joined(window) == {"joined": [["a.m4b", "b.m4b"]], "apart": []}

    window.table.select_rows([book])
    window.separate_books()
    assert len(window.rows) == 3 and joined(window) == {"joined": [], "apart": [["a.m4b", "b.m4b"]]}
    apart = {row.book.path.stem: row for row in window.rows}
    assert apart["a"].book.title == "Better"        # its own edits are there again
    window.undo()
    assert book in window.rows and book.book.title == "Both" and said(window).startswith("Undone: separating 1 book")
    assert joined(window) == {"joined": [["a.m4b", "b.m4b"]], "apart": []}
    window.undo(redo=True)
    assert set(window.rows) == {*apart.values()} and joined(window) == {"joined": [], "apart": [["a.m4b", "b.m4b"]]}
    while window.history.next():
        window.undo()
    assert not window.rows
    window.undo(redo=True)
    assert window.rows == order and not any(row.book.is_edited() for row in order)
    wait(lambda: not window.checking)


def test_a_joined_book_whose_files_are_gone(window, three):  # noqa: F811
    a, b, c = three
    c.book.set("title", "Else")
    window._edited([c])
    new = app.joining.join([a.book, b.book], "none")
    window._exchange([a, b], [new], "joining 2 files", lambda: None)
    [row] = [row for row in window.rows if row.book is new]
    row.book.set("title", "Both")
    window._edited([row])
    window.history.settled(row)         # as after replacing the originals
    window.undo()
    assert said(window).startswith("Undone: title of 1 book: ") and row in window.rows
    window.undo()
    assert not c.book.is_edited() and a not in window.rows and row in window.rows


def test_only_a_hundred_steps(window, three):  # noqa: F811
    for number in range(history.MOST + 5):
        three[0].book.set("title", f"Title {number}")
        window._edited([three[0]])
    for _ in range(history.MOST):
        window.undo()
    assert three[0].book.title == "Title 4"
    window.undo()
    assert said(window) == "Nothing to undo" and three[0].book.title == "Title 4"


def test_after_the_file_itself_got_the_tags(window, three):  # noqa: F811
    """The file keeps what was written, and the list says that this is different now."""
    row = three[0]
    old, first = row.book.title, read_cover(row.book, TOOLS)
    window.table.select_rows([row])
    window.set_cover(png(20))
    row.book.set("title", "Better")
    window._edited([row])
    window.update_tags()
    finish(window)
    assert row.status == app.TAGS_UPDATED and not row.book.is_edited()
    written = digest(row.book.path)
    window.undo()
    assert row.book.title == old and row.book.is_edited() and row.status == "Ready"
    assert row.book.chapters == row.book.file_chapters and window.update_button.isEnabled()
    window.undo()
    assert read_cover(row.book, TOOLS) == first and digest(row.book.path) == written
    window.update_tags()
    finish(window)
    again = read_book(row.book.path, TOOLS)
    assert again.title == old and read_cover(again, TOOLS) == first
    window.undo(redo=True)
    window.undo(redo=True)
    assert row.book.title == "Better" and read_cover(row.book, TOOLS) == png(20)


def test_after_converting(window, three):  # noqa: F811
    row = three[0]
    row.book.set("title", "Better")
    window._edited([row])
    window.start_button.click()
    finish(window)
    assert row.status == "Done"
    window.undo()
    assert row.status == "Tags changed"
    window.undo(redo=True)
    assert row.status == "Done"


def test_a_replaced_original(window, three, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app.MessageBox, "question", lambda *_: app.MessageBox.Yes)
    monkeypatch.setattr(window, "_trash", lambda path: path.unlink() or True)
    row = three[0]
    first = read_cover(row.book, TOOLS)
    window.table.select_rows([row])
    window.set_cover(b"")
    window.save_to(engine.REPLACE)
    window.convert_selected()
    finish(window)
    assert row.status == "Done" and not row.book.has_cover
    window.undo()
    assert read_cover(row.book, TOOLS) == first and row.status == "Tags changed"


def test_covers_from_the_lookup_are_one_step(window, three, monkeypatch):  # noqa: F811
    class Found(QObject):
        taken = Signal(int, object)

        def exec(self):
            for number in range(3):
                self.taken.emit(number, Choice(cover=png(10 + number)))

    window.table.selectAll()
    monkeypatch.setattr(app, "can_look_up", lambda *_: True)
    monkeypatch.setattr(app, "LookupDialog", lambda *_: Found())
    window.look_up_cover()
    assert len(window.history.done) == 2 and all(row.book.new_cover for row in three)
    window.undo()
    assert not any(row.book.new_cover for row in three)
