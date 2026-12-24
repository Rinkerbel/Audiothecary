"""Ctrl+Z and Ctrl+Y in the main window."""

import shutil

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
from converter.window.lookup_dialog import Choice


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
    assert window.left.text() == "Undone: author of 1 book." and window.table.selected_rows() == [three[0]]
    assert not window.edits.edits       # also for the next start
    press(window, "Y")
    assert three[0].book.author == "Ann" and window.left.text() == "Redone: author of 1 book."
    press(window, "Z")
    press(window, "Shift+Z")
    assert three[0].book.author == "Ann" and window.edits.edits
    press(window, "Z")
    press(window, "Z")
    assert window.left.text() == "There is nothing to undo."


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
    said = []
    for _ in range(5):
        window.undo()
        said.append(window.left.text())
    assert said[1:] == ["Undone: chapters of 3 books.", "Undone: author and narrator of 3 books.",
                        "Undone: narrator and genre of 3 books.", "Undone: cover of 3 books."]
    assert [history.State.of(row.book) for row in three] == before and said[0] == "Undone: changes of 3 books."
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
    [undo] = [a for a in window._book_menu().actions() if a.text().startswith("Undo")]
    assert undo.text() == "Undo removing 2 books\tCtrl+Z"
    undo.trigger()
    assert window.rows == [order[0], order[2]] and window.left.text() == "Undone: removing 2 books."
    window.undo()
    assert window.rows == order and window.table.selected_rows() == [order[1]]
    window.undo(redo=True)
    assert window.rows == [order[0], order[2]]
    # Added again by hand, so it would be there twice.
    drop(window, order[1].book.path)
    window.undo()
    assert len(window.rows) == 3 and order[1] not in window.rows
    wait(lambda: not window.checking)


def test_the_menu_only_has_it_if_there_is_something(window, three):  # noqa: F811
    def entries():
        return [(a.text(), a.isEnabled()) for a in window._book_menu().actions() if "Ctrl+" in a.text()]
    assert entries() == []
    three[0].book.set("series", "Tales")
    window._edited([three[0]])
    assert entries() == [("Undo series of 1 book\tCtrl+Z", True)]
    window.undo()
    assert entries() == [("Redo series of 1 book\tCtrl+Y", True)]
    window.running = True
    window.undo(redo=True)
    assert not three[0].book.series == "Tales" and entries() == [("Redo series of 1 book\tCtrl+Y", False)]
    window.running = False


def test_text_fields_keep_their_own(window, three):  # noqa: F811
    window.show()
    three[0].book.set("title", "Better")
    window._edited([three[0]])
    window.output.setFocus()
    before = window.output.text()
    QTest.keyClicks(window.output, "x")
    QTest.keyClick(window.output, Qt.Key_Z, Qt.ControlModifier)
    assert window.output.text() == before and three[0].book.title == "Better"


def test_books_that_become_another_one(window, three, monkeypatch):  # noqa: F811
    window.table.selectAll()
    window.set_cover(b"")
    a, b, c = three
    a.book.set("title", "Better")
    window._edited([a])
    new = app.joining.join([a.book, b.book], "none")
    window._exchange([a, b], [new])
    window.undo()
    assert window.left.text() == "Undone: cover of 1 book." and c.book.new_cover is None
    window.undo()
    assert window.left.text() == "There is nothing to undo."


def test_only_a_hundred_steps(window, three):  # noqa: F811
    for number in range(history.MOST + 5):
        three[0].book.set("title", f"Title {number}")
        window._edited([three[0]])
    for _ in range(history.MOST):
        window.undo()
    assert three[0].book.title == "Title 4"
    window.undo()
    assert window.left.text() == "There is nothing to undo." and three[0].book.title == "Title 4"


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
    assert len(window.history.done) == 1 and all(row.book.new_cover for row in three)
    window.undo()
    assert not any(row.book.new_cover for row in three)
