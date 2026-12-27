"""Undo and redo in the tag editor, for its fields and its chapters together."""

import pytest
from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton

from test_app import window     # noqa: F401  (a fixture)
from test_lookup_dialog import make_book
from converter.books.history import State
from converter.window import dialogs
from converter.window.dialogs import DIFFERENT, TagEditor
from converter.window.lookup_dialog import Choice


def three():
    books = [make_book(title=title, author="A B", part=str(n + 5), series="S", MOOD="calm")
             for n, title in enumerate(["One", "Two", "Three"])]
    for book in books:
        book.duration = 3600
        book.chapters = [(0, "a"), (600, "b")]
        book.file_chapters = list(book.chapters)
        book.file_tags = {name: list(values) for name, values in book.tags.items()}
    return books


def show(editor):
    editor.show()
    editor.activateWindow()
    QApplication.processEvents()
    return editor


@pytest.fixture
def editor(window):  # noqa: F811
    books = three()
    editor = show(TagEditor(books[:1], window, in_list=books))
    yield editor
    editor.reject()


@pytest.fixture
def several(window):  # noqa: F811
    editor = show(TagEditor(three(), window))
    yield editor
    editor.reject()


def back(editor):
    QTest.keyClick(QApplication.focusWidget() or editor, Qt.Key_Z, Qt.ControlModifier)


def again(editor, key=Qt.Key_Y, modifiers=Qt.ControlModifier):
    QTest.keyClick(QApplication.focusWidget() or editor, key, modifiers)


def write(editor, name, text):
    editor.fields[name].setFocus()
    editor.fields[name].selectAll()
    QTest.keyClicks(editor.fields[name], text)


def others(editor):
    return {name: text for name, text, _ in editor._rows()}


def nothing_changed(editor):
    return not editor.changes() and not editor._is_changed() and not editor.done_steps


def test_typing(editor):
    title, author = editor.fields["title"], editor.fields["author"]
    write(editor, "title", "Better")
    assert len(editor.done_steps) == 1 and editor.arrows.arrows[False].isEnabled()
    write(editor, "author", "Ann")
    write(editor, "title", "Best")
    assert [step.what for step in editor.done_steps] == ["title", "author", "title"]
    form = editor.scroll.widget()
    editor.fields["ISBN"].setFocus()
    back(editor)            # the key arrives in another field
    assert title.text() == "Better" and title.hasFocus() and editor.arrows.said.text() == "Undone: title: Best"
    back(editor)
    assert author.text() == "A B" and author.hasFocus()
    back(editor)
    assert title.text() == "One" and nothing_changed(editor)
    back(editor)
    assert editor.arrows.said.text() == "Nothing to undo" and title.text() == "One"
    again(editor)
    again(editor, Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
    assert (title.text(), author.text()) == ("Better", "Ann")
    assert editor.scroll.widget() is form and editor.fields["title"] is title       # nothing was built again
    write(editor, "ISBN", "1")
    assert not editor.undone_steps
    editor.accept()
    assert editor.in_list[0].title == "Better"


def test_a_pause_begins_a_new_step(editor, monkeypatch):
    now = [0]
    monkeypatch.setattr(dialogs.time, "monotonic", lambda: now[0])
    edit = editor.fields["title"]
    edit.setFocus()
    edit.end(False)
    QTest.keyClicks(edit, " a")
    now[0] = 1
    QTest.keyClicks(edit, "b")
    now[0] = 4
    QTest.keyClicks(edit, "c")
    assert len(editor.done_steps) == 2
    back(editor)
    assert edit.text() == "One ab"
    # Typed and taken away again is no step at all.
    QTest.keyClicks(edit, "x")
    QTest.keyClick(edit, Qt.Key_Backspace)
    assert len(editor.done_steps) == 1


def test_long_text_numbers_and_dates(editor):
    long, part, date = editor.fields["DESCRIPTION"], editor.fields["part"], editor.fields["DATE"]
    long.setFocus()
    QTest.keyClicks(long, "Some text")
    part.setFocus()
    QTest.keyClick(part, Qt.Key_Up)
    assert part.text() == "6"
    button = next(b for b in editor.findChildren(dialogs.DateButton) if b.edit is date)
    button.pick(QDate(2024, 3, 5))
    assert date.text() == "2024-03-05" and len(editor.done_steps) == 3
    back(editor)
    assert date.text() == "" and date.hasFocus()
    back(editor)
    assert part.text() == "5"
    back(editor)
    assert long.toPlainText() == "" and nothing_changed(editor)


def test_clear_for_several_books(several):
    title, author = several.fields["title"], several.fields["author"]
    assert title.placeholderText() == DIFFERENT
    several._clear(title)
    assert several._steps(False) == ["title removed"]
    assert title.placeholderText() == "(will be removed)" and dict(several.changes())["title"] == ""
    several._clear(author)
    back(several)
    back(several)
    assert title.placeholderText() == DIFFERENT and author.text() == "A B" and nothing_changed(several)
    assert several.arrows.isVisible()       # there is only one page, but still a place for them
    again(several)
    assert title.placeholderText() == "(will be removed)"
    several.accept()
    assert [book.title for book in several.books] == ["", "", ""]


def test_other_tags(editor):
    before = editor._rows()
    editor.add_tag()
    cell = editor.others.findChild(QLineEdit)
    QTest.keyClicks(cell, "genre2")
    QTest.keyClick(cell, Qt.Key_Return)
    row = editor.others.rowCount() - 1
    editor.others.item(row, 1).setText("fast")
    editor.others.selectRow([name for name, _, _ in editor._rows()].index("MOOD"))
    editor.remove_tags()
    assert "MOOD" not in others(editor) and ("MOOD", "") in editor.changes()
    assert [step.what for step in editor.done_steps] == ["added a tag", "new tag: fast", "tag GENRE2: fast", "removed tag MOOD"]
    back(editor)
    assert others(editor)["MOOD"] == "calm" and others(editor)["genre2"] == "fast"
    for _ in range(3):
        back(editor)
    assert editor._rows() == before and nothing_changed(editor)
    for _ in range(4):
        again(editor)
    editor.accept()
    assert "MOOD" not in editor.in_list[0].tags and editor.in_list[0].tags["GENRE2"] == ["fast"]


def test_a_cell_that_is_being_typed_in(editor):
    row = [name for name, _, _ in editor._rows()].index("MOOD")
    editor.others.setCurrentCell(row, 1)
    editor.others.editItem(editor.others.item(row, 1))
    cell = editor.others.findChild(QLineEdit)
    cell.selectAll()
    QTest.keyClicks(cell, "wild")
    QTest.keyClick(cell, Qt.Key_Z, Qt.ControlModifier)
    assert others(editor)["MOOD"] == "calm" and nothing_changed(editor)
    editor.undo(redo=True)
    assert others(editor)["MOOD"] == "wild"


def test_the_lookup_is_one_step(editor):
    before = State.of(editor.in_list[0])
    write(editor, "author", "Ann")
    editor.use_found({0: Choice({"LANGUAGE": "English", "MOOD": "wild", "part": "9"}, b"cover", ["A", "B"], [0, 50])})
    assert editor.chapters.chapters == [(0, "A"), (50, "B")] and editor.online and len(editor.done_steps) == 2
    assert "cover" in editor.note.text()
    editor.undo()
    assert editor.chapters.chapters == [(0, "a"), (600, "b")] and not editor.online and not editor.note.text()
    assert not editor.fields["LANGUAGE"].text() and others(editor)["MOOD"] == "calm" and editor.fields["author"].text() == "Ann"
    editor.undo(redo=True)
    assert editor.chapters.chapters == [(0, "A"), (50, "B")] and editor.online[0].cover == b"cover"
    editor.undo(count=2)
    assert nothing_changed(editor)
    editor.accept()
    assert State.of(editor.in_list[0]) == before


def test_tags_and_chapters_in_their_order(editor):
    write(editor, "title", "Better")
    editor.tabs.setCurrentIndex(1)
    editor.chapters.set_names(["first"])
    editor.tabs.setCurrentIndex(0)
    write(editor, "author", "Ann")
    editor.tabs.setCurrentIndex(1)
    editor.chapters.table.selectRow(1)
    editor.chapters.remove()
    assert len(editor.done_steps) == 4
    editor.undo()
    assert len(editor.chapters.chapters) == 2 and editor.tabs.currentIndex() == 1
    editor.undo()
    assert editor.tabs.currentIndex() == 0 and editor.fields["author"].text() == "A B"
    assert editor.chapters.chapters[0][1] == "first"
    editor.undo()
    assert editor.tabs.currentIndex() == 1 and editor.chapters.chapters[0][1] == "a"
    editor.undo()
    assert nothing_changed(editor) and editor.chapters.chapters == [(0, "a"), (600, "b")]
    editor.undo(redo=True, count=4)
    assert editor.chapters.chapters == [(0, "first")] and editor.fields["title"].text() == "Better"


def test_steps_of_chapters_have_their_names(editor):
    editor.tabs.setCurrentIndex(1)
    editor.chapters.table.item(1, 0).setText("0:11:00")
    editor.chapters.table.item(1, 2).setText("Better")
    assert editor._steps(False) == ["title of chapter 2", "start of chapter 2"]


def test_undo_all_chapters_is_a_step(editor):
    editor.chapters.set_names(["first"])
    editor.chapters.undo()
    assert editor.chapters.chapters[0][1] == "a"
    editor.undo()
    assert editor.chapters.chapters[0][1] == "first"
    editor.undo()
    assert nothing_changed(editor)


def test_other_fields_keep_the_steps(editor):
    write(editor, "ISBN", "123")
    write(editor, "title", "Better")
    editor.set_shown([field for field in editor.shown if field.name != "ISBN"])
    assert others(editor)["ISBN"] == "123" and len(editor.done_steps) == 2
    editor.undo()
    assert editor.fields["title"].text() == "One" and others(editor)["ISBN"] == "123"
    editor.undo()
    assert "ISBN" not in others(editor) and nothing_changed(editor)
    editor.undo(redo=True)
    assert others(editor)["ISBN"] == "123"
    editor.accept()
    assert editor.in_list[0].get("ISBN") == "123"


def test_another_book_has_its_own_steps(editor):
    write(editor, "title", "Better")
    editor.next.click()
    assert not editor.arrows.arrows[False].isEnabled()
    back(editor)
    assert editor.in_list[0].title == "Better" and editor.at == 1 and editor.arrows.said.text() == "Nothing to undo"


def test_steps_stay_for_when_a_book_is_shown_again(editor):
    book, title, cover = editor.books[0], editor.books[0].title, b"picture"
    write(editor, "title", "Better")
    editor.use_found({0: Choice({"author": "Somebody"}, cover)})
    editor.chapters.show_chapters([(0, "New")], what="chapters")
    write(editor, "title", "Best")
    editor.undo()
    editor.next.click()
    assert not editor.done_steps and (book.title, book.author, book.new_cover) == ("Better", "Somebody", cover)
    editor.back.click()
    assert editor.books[0] is book and not editor._is_changed() and not editor.note.isVisibleTo(editor)
    assert [step.what for step in editor.done_steps] == ["title", "values from the online lookup", "chapters"]
    editor.undo(redo=True)
    assert editor.fields["title"].text() == "Best" and editor._is_changed()
    editor.undo(count=4)
    assert editor.fields["title"].text() == title and not editor.done_steps and editor._is_changed()
    editor.next.click()
    assert (book.title, book.new_cover) == (title, None) and book.chapters == book.file_chapters
    assert not book.is_edited()
    editor.back.click()
    assert not editor._is_changed()
    editor.undo(redo=True, count=9)
    editor.accept()
    assert (book.title, book.new_cover, book.chapters) == ("Best", cover, [(0, "New")])


def test_no_steps_if_something_else_changed_the_book(editor):
    book = editor.books[0]
    write(editor, "title", "Better")
    editor.next.click()
    book.set("title", "Other")
    editor.back.click()
    assert editor.fields["title"].text() == "Other" and not editor.done_steps and not editor._is_changed()


def test_saved_books_are_steps_of_the_list(window, editor):  # noqa: F811
    assert window.arrows is not editor.arrows
    write(editor, "title", "Better")
    editor.next.click()
    write(editor, "title", "Second")
    editor.accept()
    assert [book.title for book in editor.in_list] == ["Better", "Second", "Three"]


def test_buttons_of_the_tags_page(editor):
    customize = next(b for b in editor.findChildren(QPushButton) if b.text().startswith("Customize"))
    places = [button.mapTo(editor, button.rect().topLeft()) for button in (editor.back, editor.next)]
    assert editor.previous.isVisible() and customize.isVisible()
    assert editor.arrows.geometry().right() < editor.tabs.width()
    assert editor.arrows.x() > editor.tabs.tabBar().geometry().right()
    editor.tabs.setCurrentIndex(1)
    QApplication.processEvents()
    assert not editor.previous.isVisible() and not customize.isVisible()
    assert [button.mapTo(editor, button.rect().topLeft()) for button in (editor.back, editor.next)] == places


def test_keys_of_the_player_stay_on_its_page(editor, monkeypatch):
    """Such as the space bar and the comma, which are also text."""
    editor.tabs.setCurrentIndex(1)
    editor.tabs.setCurrentIndex(0)
    used = []
    for name in ("play", "jump", "step"):
        monkeypatch.setattr(editor.chapters, name, lambda *_, name=name: used.append(name), raising=False)
    title = editor.fields["title"]
    write(editor, "title", "One, two. <3>")
    QTest.keyClick(title, Qt.Key_Left)
    QTest.keyClicks(title, " ")
    editor.others.editItem(editor.others.item(0, 1))
    cell = editor.others.findChild(QLineEdit)
    cell.selectAll()
    QTest.keyClicks(cell, "a, b. c")
    assert title.text() == "One, two. <3 >" and cell.text() == "a, b. c" and not used
    QTest.keyClick(cell, Qt.Key_Return)
    editor.tabs.setCurrentIndex(1)
    editor.chapters.table.setCurrentCell(1, 2)
    editor.chapters.table.editItem(editor.chapters.table.item(1, 2))
    cell = editor.chapters.table.findChild(QLineEdit)
    cell.selectAll()
    QTest.keyClicks(cell, "b, c. d")
    assert cell.text() == "b, c. d" and not used


def test_delete_removes_the_marked_tags(several):
    table = several.others
    names = [name for name, *_ in several._rows()]
    several._put_row("X", "1", True)
    several.before["X"] = "1"
    several._start_over()
    table.setFocus()
    table.selectAll()
    QTest.keyClick(table, Qt.Key_Delete)
    assert not several._rows() and [step.what for step in several.done_steps] == [f"removed {len(names) + 1} tags"]
    back(several)
    assert [name for name, *_ in several._rows()] == [*names, "X"]
    # While a value is typed, the key only takes a letter away.
    table.setCurrentCell(0, 1)
    table.editItem(table.item(0, 1))
    QApplication.processEvents()
    cell = QApplication.focusWidget()
    assert isinstance(cell, QLineEdit)
    cell.setCursorPosition(0)
    cell.deselect()
    QTest.keyClick(cell, Qt.Key_Delete)
    assert cell.text() == "alm" and table.rowCount() == len(names) + 1


def test_fields_say_their_tag(editor, several):
    for one in (editor, several):
        form = one.scroll.widget().layout().itemAt(0).layout()
        tips = {}
        for name, edit in one.fields.items():
            assert "Saved as" in edit.toolTip()
            tips[name] = edit.toolTip()
        captions = [form.itemAt(row, form.ItemRole.LabelRole).widget().toolTip() for row in range(form.rowCount())]
        assert captions == list(tips.values())
        assert "Saved as ALBUM, in .m4b files as \xa9alb" in tips["title"]
        assert "comma" in tips["author"] and "ARTIST" in tips["author"] and "\xa9ART" in tips["author"]
        assert "Saved as SERIES-PART<" in tips["part"] and "\xa9day" in tips["DATE"]


def test_adding_a_genre_to_several_books(window):       # noqa: F811
    books = three()
    for book, genre in zip(books, ["Fantasy; Isekai", "horror", ""]):
        book.set("GENRE", genre)
    before = [{name: values for name, values in book.tags.items() if name != "GENRE"} for book in books]
    editor = show(TagEditor(books, window))
    write(editor, dialogs.ADD_GENRE, "Horror; LitRPG")
    assert len(editor.done_steps) == 1 and editor.fields["GENRE"].text() == ""
    editor.undo()
    assert nothing_changed(editor)
    editor.undo(True)
    editor.set_shown([field for field in editor.shown if field.name != "ISBN"])
    assert editor.fields[dialogs.ADD_GENRE].text() == "Horror; LitRPG"
    editor.accept()
    assert [book.genres for book in books] == [
        ["Fantasy", "Isekai", "Horror", "LitRPG"], ["horror", "LitRPG"], ["Horror", "LitRPG"]]
    assert [{name: values for name, values in book.tags.items() if name != "GENRE"} for book in books] == before


def test_the_field_to_add_a_genre_is_only_there_when_they_differ(window):       # noqa: F811
    books = three()
    for book in books:
        book.set("GENRE", "Fantasy")
    editor = show(TagEditor(books, window))
    assert dialogs.ADD_GENRE not in editor.fields
    editor.reject()
    books[0].set("GENRE", "Horror")
    editor = show(TagEditor(books, window))
    write(editor, dialogs.ADD_GENRE, "War")
    editor.set_shown([field for field in editor.shown if field.name != "GENRE"])
    assert not editor.changes()
    editor.reject()
