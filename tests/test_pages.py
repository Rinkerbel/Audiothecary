"""Going through the books in the tag editor, and tables without a frame around a cell."""

import shutil

import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionViewItem

from converter.audio import engine
from converter.books.edits import EditStore
from converter.books.fields import default_columns, default_fields
from converter.window import app, dialogs, widgets
from converter.window.chapter_editor import ChapterEditor
from converter.window.dialogs import ColumnsDialog, FieldsDialog, TagEditor
from converter.window.join_dialog import JoinDialog
from converter.window.lookup_dialog import Choice
from converter.window.table import MISSING
from test_app import drop, window     # noqa: F401  (a fixture)
from test_engine import TOOLS, cover, m4b      # noqa: F401  (fixtures)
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
    books = three()
    editor = TagEditor(books[:1], window, in_list=books)
    editor.news = []
    editor.saved.connect(lambda books: editor.news.append([book.title for book in books]))
    editor.show()
    editor.activateWindow()
    QApplication.processEvents()
    yield editor
    editor.reject()


def put(editor, name, text):
    editor._type(editor.fields[name], text)


def values(editor, name):
    return [book.get(name) for book in editor.in_list]


def test_places(editor):
    assert not editor.back.isEnabled() and editor.next.isEnabled()
    seen = [(editor.heading.full, editor.fields["title"].text(), editor.tabs.tabText(1))]
    while editor.next.isEnabled():
        editor.next.click()
        seen.append((editor.heading.full, editor.fields["title"].text(), editor.tabs.tabText(1)))
    assert seen == [(f"Book {n} of 3: {title}", title, "Chapters (2)")
                    for n, title in enumerate(["One", "Two", "Three"], 1)]
    assert editor.windowTitle() == "Edit book: Three"
    editor.back.click()
    editor.go_to(-1)
    editor.go_to(3)
    assert editor.at == 1 and editor.back.isEnabled()
    assert not editor.news and not any(book.is_edited() for book in editor.in_list)


def test_the_only_book(window):
    editor = TagEditor(three()[:1], window)
    editor.show()
    assert editor.back.isVisible() and not editor.back.isEnabled() and not editor.next.isEnabled()
    assert editor.heading.full == "Book 1 of 1: One"
    editor.reject()


def test_several_at_once_have_no_pages(window):
    books = three()
    editor = TagEditor(books[:2], window, in_list=books)
    editor.show()
    assert not (editor.back.isVisible() or editor.next.isVisible() or editor.heading.isVisible())
    assert editor.tabs.count() == 1 and editor.windowTitle() == "Edit 2 books"
    put(editor, "GENRE", "x")
    QTest.keyClick(editor, *ALT_RIGHT)
    editor.go_to(1)
    assert editor.books == books[:2] and not books[0].is_edited()
    editor.accept()
    assert [book.genre for book in books] == ["x", "x", ""]


def test_next_saves_and_cancel_keeps_that(editor):
    put(editor, "GENRE", "Fantasy")
    editor._add_row("mood", "calm")
    editor.next.click()
    assert editor.news == [["One"]] and values(editor, "GENRE") == ["Fantasy", "", ""]
    assert values(editor, "MOOD") == ["calm", "", ""]
    editor.chapters.set_names(["first"])
    editor.back.click()
    assert editor.news == [["One"], ["Two"]]
    assert [book.chapters[0][1] for book in editor.in_list] == ["a", "first", "a"]
    put(editor, "GENRE", "Comedy")
    editor.online = {0: Choice({}, b"cover")}
    QTest.keyClick(editor, Qt.Key_Escape)
    assert not editor.isVisible() and len(editor.news) == 2
    assert values(editor, "GENRE") == ["Fantasy", "", ""] and editor.in_list[0].new_cover is None


def test_what_cannot_be_saved_keeps_the_page(editor, monkeypatch):
    said = []
    monkeypatch.setattr(widgets.MessageBox, "warning", lambda *args: said.append(args[2]))
    editor._add_row("a=b", "x")
    editor.next.click()
    assert editor.at == 0 and "A=B" in said[0] and not editor.news
    editor.others.selectRow(editor.others.rowCount() - 1)
    editor.remove_tags()
    monkeypatch.setattr(ChapterEditor, "problem", lambda self: "Wrong times")
    editor.next.click()
    assert editor.at == 0 and said[1] == "Wrong times" and editor.tabs.currentIndex() == 1


def test_chapters_of_two_books(editor):
    editor.tabs.setCurrentIndex(1)
    editor.chapters.set_names(["first"])
    editor.next.click()
    assert editor.tabs.currentIndex() == 1 and editor.chapters.chapters == [(0, "a"), (600, "b")]
    editor.chapters.table.selectRow(1)
    editor.chapters.remove()
    editor.back.click()
    assert editor.tabs.currentIndex() == 1 and editor.chapters.chapters == [(0, "first"), (600, "b")]
    editor.accept()
    assert [book.chapters for book in editor.in_list] == [
        [(0, "first"), (600, "b")], [(0, "a")], [(0, "a"), (600, "b")]]


def test_lookup_for_the_book_in_sight(editor, monkeypatch):
    asked = []

    class Dialog:
        def __init__(self, books, *_, around):
            asked.append([book.title for book in books])
            assert [book.title for book in around[0]] == ["One", "Two", "Three"]
            self.chosen = {around[1]: Choice({"LANGUAGE": "English"}, b"cover", ["1", "2"])}

        def exec(self):
            return True
    monkeypatch.setattr(dialogs, "LookupDialog", Dialog)
    monkeypatch.setattr(dialogs, "can_look_up", lambda *_: True)
    editor.go_to(1)
    editor.look_up()
    assert asked == [["Two"]] and editor.fields["LANGUAGE"].text() == "English"
    assert "cover and chapters" in editor.note.text() and editor.in_list[1].new_cover is None
    editor.go_to(2)
    assert not editor.note.text() and editor.note.isHidden()
    assert values(editor, "LANGUAGE") == ["", "English", ""]
    assert [book.new_cover for book in editor.in_list] == [None, b"cover", None]
    assert editor.in_list[1].has_cover and editor.in_list[1].chapter_names == ["1", "2"]


def test_in_the_real_window(window, m4b, monkeypatch, tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    for name in "abcd":
        shutil.copyfile(m4b, folder / f"{name}.m4b")
    drop(window, folder)
    for row, title in zip(window.rows, ("D", "C", "B", "A")):
        row.book.set("title", title)
    window._edited(window.rows)
    window.rows[1].status = MISSING
    window.table.sortByColumn(0, Qt.AscendingOrder)
    window.table.select_rows([window.rows[3]])

    def edit(editor):
        assert [book.title for book in editor.in_list] == ["A", "B", "D"]
        put(editor, "title", "Z")               # sorts it to the end
        editor.next.click()
        assert window.rows[3].book.title == "Z" and editor.fields["title"].text() == "B"
        assert "Z" in window.edits.file.read_text(encoding="utf-8")
        editor.next.click()
        assert editor.fields["title"].text() == "D" and not editor.next.isEnabled()
        put(editor, "title", "Not saved")
        editor.close()
        return False
    monkeypatch.setattr(TagEditor, "exec", edit)
    window.edit_tags()
    assert window.table.selected_rows() == [window.rows[0]] and window.rows[0].book.title == "D"
    store = EditStore(window.edits.folder)
    again = engine.read_book(folder / "d.m4b", TOOLS)
    store.apply(again)
    assert again.title == "Z"


def test_cancel_keeps_the_covers_that_were_chosen(window, m4b, monkeypatch):
    shutil.copyfile(m4b, m4b.with_name("b.m4b"))
    drop(window, m4b.parent)
    window.table.selectAll()
    first, second = window.table.selected_rows()

    class Look(QObject):
        taken = Signal(int, object)

        def __init__(self, *_, **more):
            super().__init__()

        def exec(self):
            self.taken.emit(0, Choice({}, b"new"))
            return False                        # as with Cancel
    monkeypatch.setattr(app, "LookupDialog", Look)
    monkeypatch.setattr(app, "can_look_up", lambda *_: True)
    window.look_up_cover()
    assert first.book.new_cover == b"new" and second.book.new_cover is None


def test_part_numbers_in_a_row_by_keyboard(editor):
    editor.fields["part"].setFocus()
    editor.fields["part"].selectAll()
    for number in ("21", "22", "23"):
        QTest.keyClicks(QApplication.focusWidget(), number)
        QTest.keyClick(QApplication.focusWidget(), *ALT_RIGHT)
    assert editor.at == 2 and editor.fields["part"].hasFocus()
    QTest.keyClick(QApplication.focusWidget(), *ALT_LEFT)
    assert editor.at == 1 and editor.fields["part"].text() == "22"
    editor.accept()
    assert values(editor, "part") == ["21", "22", "23"]


def test_arrows_in_the_chapters(editor, monkeypatch):
    went = []
    monkeypatch.setattr(ChapterEditor, "to_pause", lambda _, way: went.append(way))
    editor.go_to(1)
    editor.tabs.setCurrentIndex(1)
    for key in (Qt.Key_Right, Qt.Key_Left):
        QTest.keyClick(editor.chapters.table, key, Qt.ControlModifier)
    assert went == [1, -1] and editor.at == 1
    # In a name, they go from word to word.
    table = editor.chapters.table
    table.editItem(table.item(1, 2))
    QTest.keyClicks(QApplication.focusWidget(), "two words")
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Left, Qt.ControlModifier)
    assert went == [1, -1] and QApplication.focusWidget().cursorPosition() == 4
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Escape)
    QTest.keyClick(editor.chapters.table, *ALT_RIGHT)
    assert went == [1, -1] and editor.at == 2 and editor.tabs.currentIndex() == 1


def test_a_click_leaves_the_cursor_and_the_place(editor):
    editor.resize(700, 420)
    QApplication.processEvents()
    editor.fields["ISBN"].setFocus()
    bar = editor.scroll.verticalScrollBar()
    bar.setValue(bar.maximum())
    place, sizes = bar.value(), editor.splitter.sizes()
    assert place > 0
    QTest.mouseClick(editor.next, Qt.LeftButton)
    QApplication.processEvents()
    assert editor.at == 1 and editor.fields["ISBN"].hasFocus()
    assert abs(editor.scroll.verticalScrollBar().value() - place) <= 2
    assert editor.splitter.sizes() == sizes


def test_other_fields_on_a_page(editor):
    put(editor, "GENRE", "x")
    editor.set_shown([field for field in default_fields() if field.name != "ASIN"])
    assert editor.fields["GENRE"].text() == "x" and "ASIN" not in editor.fields
    editor.go_to(1)
    assert "ASIN" not in editor.fields and editor.fields["GENRE"].text() == ""


def test_only_the_page_in_sight_is_built(window, monkeypatch):
    books = [make_book(title=str(n)) for n in range(200)]
    editor = TagEditor(books[:1], window, in_list=books)
    built = []
    monkeypatch.setattr(dialogs, "ChapterEditor", lambda book, *more: built.append(book) or ChapterEditor(book))
    editor.go_to(1)
    editor.go_to(2)
    assert len(built) == 2 and editor.tabs.count() == 2
    editor.reject()


def test_no_frame_around_a_cell(editor, window):
    editor._add_row("mood", "calm")
    book = editor.in_list[0]
    tables = [editor.others, editor.chapters.table, FieldsDialog(default_fields(), window).table,
              ColumnsDialog(default_columns(), window).table, JoinDialog([book, book], parent=window).table]
    for table in tables:
        option = QStyleOptionViewItem()
        option.state = QStyle.State_HasFocus | QStyle.State_Selected
        table.itemDelegate().initStyleOption(option, table.model().index(0, 1))
        assert not option.state & QStyle.State_HasFocus and option.state & QStyle.State_Selected
