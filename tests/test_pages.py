"""The pages of the tag editor for several books, and tables without a frame around a cell."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QStyle, QStyleOptionViewItem

import dialogs
from chapter_editor import ChapterEditor
from dialogs import ColumnsDialog, FieldsDialog, TagEditor
from fields import default_columns, default_fields
from join_dialog import JoinDialog
from lookup_dialog import Choice
from test_app import window     # noqa: F401  (a fixture)
from test_lookup_dialog import make_book

ALT_LEFT, ALT_RIGHT = (Qt.Key_Left, Qt.AltModifier), (Qt.Key_Right, Qt.AltModifier)


def three():
    books = [make_book(title=title, author="A B", part=str(n + 5), series="S")
             for n, title in enumerate(["One", "Two", "Three"])]
    for book in books:
        book.duration = 3600
        book.chapters = [(0, "a"), (600, "b")]
        book.file_chapters = list(book.chapters)
        book.file_tags = {name: list(values) for name, values in book.tags.items()}
    return books


@pytest.fixture
def editor(window):
    editor = TagEditor(three(), window)
    editor.show()
    editor.activateWindow()
    QApplication.processEvents()
    yield editor
    editor.touched.clear()
    editor.reject()


def put(editor, name, text):
    editor._type(editor.fields[name], text)


def values(editor, name):
    return [book.get(name) for book in editor.originals]


def test_places(editor):
    assert editor.heading.full == "All 3 books at once" and editor.chapters is None
    assert not editor.back.isEnabled() and editor.next.isEnabled()
    assert editor.fields["title"].placeholderText() == "<different values>"
    seen = []
    while editor.next.isEnabled():
        editor.next.click()
        seen.append((editor.heading.full, editor.fields["title"].text(), editor.tabs.tabText(1)))
    assert seen == [(f"Book {n} of 3: {title}", title, "Chapters (2)")
                    for n, title in enumerate(["One", "Two", "Three"], 1)]
    for _ in range(3):
        editor.back.click()
    assert editor.page == 0 and not editor.back.isEnabled() and editor.chapters is None
    assert not editor.touched
    editor.go_to(-1)
    editor.go_to(4)
    assert editor.page == 0


def test_a_single_book_has_no_pages(window):
    editor = TagEditor(three()[:1], window)
    editor.show()
    assert not (editor.back.isVisible() or editor.next.isVisible() or editor.heading.isVisible())
    assert editor.tabs.count() == 2
    QTest.keyClick(editor, *ALT_RIGHT)
    editor.go_to(1)
    assert editor.page == 0 and editor.chapters
    editor.reject()


def test_all_and_then_one_and_all_again(editor):
    put(editor, "GENRE", "Fantasy")
    put(editor, "PUBLISHER", "P")
    editor.go_to(2)
    assert editor.fields["GENRE"].text() == "Fantasy"
    put(editor, "GENRE", "Comedy")
    editor.go_to(0)
    assert editor.fields["GENRE"].placeholderText() == "<different values>"
    assert editor.fields["PUBLISHER"].text() == "P"
    put(editor, "author", "C D")
    assert values(editor, "GENRE") == ["", "", ""]          # nothing is saved yet
    editor.accept()
    assert values(editor, "GENRE") == ["Fantasy", "Comedy", "Fantasy"]
    assert values(editor, "author") == ["C D"] * 3 and values(editor, "PUBLISHER") == ["P"] * 3
    assert values(editor, "title") == ["One", "Two", "Three"]


def test_other_tags(editor):
    editor.go_to(1)
    editor._add_row("mood", "calm")
    editor.go_to(2)
    assert "MOOD" not in [editor.others.item(r, 0).text() for r in range(editor.others.rowCount())]
    editor.go_to(1)
    row = [editor.others.item(r, 0).text() for r in range(editor.others.rowCount())].index("MOOD")
    editor.others.selectRow(row)
    editor.remove_tags()
    editor.go_to(3)
    editor._add_row("mood", "wild")
    editor.accept()
    assert values(editor, "MOOD") == ["", "", "wild"]


def test_discarding(editor, monkeypatch):
    before = [vars(book).copy() for book in editor.originals]
    asked, answers = [], [QMessageBox.Cancel, QMessageBox.Discard]
    monkeypatch.setattr(QMessageBox, "question", lambda *args: (asked.append(1), answers.pop(0))[1])
    put(editor, "GENRE", "Only here")
    editor.go_to(1)
    editor.chapters.set_names(["x"])
    QTest.keyClick(editor, Qt.Key_Escape)
    assert editor.isVisible() and len(asked) == 1
    editor.close()
    assert not editor.isVisible() and len(asked) == 2
    assert [vars(book) for book in editor.originals] == before


def test_changes_on_the_page_in_sight_are_not_asked_about(editor, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args: pytest.fail("asked"))
    editor.go_to(1)
    editor.go_to(2)
    put(editor, "GENRE", "x")
    editor.reject()
    assert not editor.isVisible()


def test_what_cannot_be_saved_keeps_the_page(editor, monkeypatch):
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: said.append(args[2]))
    editor.go_to(1)
    editor._add_row("a=b", "x")
    editor.next.click()
    assert editor.page == 1 and "A=B" in said[0]
    editor.others.selectRow(editor.others.rowCount() - 1)
    editor.remove_tags()
    monkeypatch.setattr(ChapterEditor, "problem", lambda self: "Wrong times")
    editor.next.click()
    assert editor.page == 1 and said[1] == "Wrong times" and editor.tabs.currentIndex() == 1


def test_chapters_of_two_books(editor):
    editor.go_to(1)
    editor.tabs.setCurrentIndex(1)
    editor.chapters.set_names(["first"])
    editor.next.click()
    assert editor.tabs.currentIndex() == 1 and editor.chapters.chapters == [(0, "a"), (600, "b")]
    editor.chapters.table.selectRow(1)
    editor.chapters.remove()
    editor.go_to(0)
    editor.go_to(1)
    assert editor.tabs.currentIndex() == 1 and editor.chapters.chapters == [(0, "first"), (600, "b")]
    assert "chapters" in editor.note.text()
    editor.accept()
    assert [book.chapters for book in editor.originals] == [
        [(0, "first"), (600, "b")], [(0, "a")], [(0, "a"), (600, "b")]]


def test_lookup_for_the_book_of_the_page(editor, monkeypatch):
    asked = []

    class Dialog:
        chosen = {0: Choice({"LANGUAGE": "English"}, b"cover", ["1", "2"])}

        def __init__(self, books, *_):
            asked.append([book.title for book in books])

        def exec(self):
            return True
    monkeypatch.setattr(dialogs, "LookupDialog", Dialog)
    monkeypatch.setattr(dialogs, "can_look_up", lambda *_: True)
    editor.go_to(2)
    editor.look_up()
    assert asked == [["Two"]] and editor.fields["LANGUAGE"].text() == "English"
    editor.go_to(3)
    assert "cover" not in editor.note.text()
    editor.go_to(2)
    assert "cover and chapters" in editor.note.text()
    editor.go_to(0)
    Dialog.chosen = {2: Choice({"LANGUAGE": "German"}, None)}
    editor.look_up()
    assert asked[1] == ["One", "Two", "Three"]
    editor.go_to(3)
    assert editor.fields["LANGUAGE"].text() == "German"
    editor.accept()
    assert values(editor, "LANGUAGE") == ["", "English", "German"]
    assert [book.new_cover for book in editor.originals] == [None, b"cover", None]
    assert [book.has_cover for book in editor.originals][1]
    assert editor.originals[1].chapter_names == ["1", "2"]


def test_part_numbers_in_a_row_by_keyboard(editor):
    editor.go_to(1)
    editor.fields["part"].setFocus()
    editor.fields["part"].selectAll()
    for number in ("21", "22", "23"):
        QTest.keyClicks(QApplication.focusWidget(), number)
        QTest.keyClick(QApplication.focusWidget(), *ALT_RIGHT)
    assert editor.page == 3 and editor.fields["part"].hasFocus()
    QTest.keyClick(QApplication.focusWidget(), *ALT_LEFT)
    assert editor.page == 2 and editor.fields["part"].text() == "22"
    editor.accept()
    assert values(editor, "part") == ["21", "22", "23"]


def test_a_click_leaves_the_cursor_and_the_place(editor):
    editor.resize(700, 420)
    editor.go_to(1)
    QApplication.processEvents()
    editor.fields["ISBN"].setFocus()
    bar = editor.scroll.verticalScrollBar()
    bar.setValue(bar.maximum())
    place, sizes = bar.value(), editor.splitter.sizes()
    assert place > 0
    QTest.mouseClick(editor.next, Qt.LeftButton)
    QApplication.processEvents()
    assert editor.page == 2 and editor.fields["ISBN"].hasFocus()
    assert abs(editor.scroll.verticalScrollBar().value() - place) <= 2
    assert editor.splitter.sizes() == sizes


def test_other_fields_on_a_page(editor):
    editor.go_to(1)
    put(editor, "GENRE", "x")
    editor.set_shown([field for field in default_fields() if field.name != "ASIN"])
    assert editor.fields["GENRE"].text() == "x" and "ASIN" not in editor.fields
    editor.go_to(2)
    assert "ASIN" not in editor.fields and editor.fields["GENRE"].text() == ""


def test_only_the_page_in_sight_is_built(window, monkeypatch):
    books = [make_book(title=str(n)) for n in range(200)]
    editor = TagEditor(books, window)
    built = []
    monkeypatch.setattr(dialogs, "ChapterEditor", lambda book: built.append(book) or ChapterEditor(book))
    editor.go_to(1)
    editor.go_to(2)
    assert len(built) == 2 and editor.tabs.count() == 2
    editor.reject()


def test_no_frame_around_a_cell(editor, window):
    editor.go_to(1)
    editor._add_row("mood", "calm")
    book = editor.originals[0]
    tables = [editor.others, editor.chapters.table, FieldsDialog(default_fields(), window).table,
              ColumnsDialog(default_columns(), window).table, JoinDialog([book, book], parent=window).table]
    for table in tables:
        option = QStyleOptionViewItem()
        option.state = QStyle.State_HasFocus | QStyle.State_Selected
        table.itemDelegate().initStyleOption(option, table.model().index(0, 1))
        assert not option.state & QStyle.State_HasFocus and option.state & QStyle.State_Selected
