"""The window with what was heard in several books."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from converter.audio import counts
from converter.audio.engine import Book
from converter.audio.listening import Result
from converter.window import heard_books, listen_books
from converter.window.heard_books import FOUND, NAME, NOW, REMARK, TICK, Found, HeardBooks
from converter.window.listen_books import listen_to_books
from converter.window.snap_dialog import SnapReview
from test_app import window  # noqa: F401
from test_engine import TOOLS

LATER = 3.2


def chapters(count, by=0):
    return [(100 * n + (by if n == 1 else 0), f"Chapter {n + 1}") for n in range(count)]


@pytest.fixture
def heard(window, tmp_path):  # noqa: F811
    """A book without chapters, one with chapters of which one moved, is new or is gone, one that is right and one that cannot be read."""
    books = [Book(tmp_path / f"{name}.wav", duration=1000) for name in "abcd"]
    books[1].chapters, books[2].chapters = [*chapters(4), (500, "The end of it")], chapters(3)
    found = Found(books)
    found.put(0, Result(chapters(5), {200: "Not sure.", 300: "Not sure either."}, [6], "5 chapters were found. Not heard: 6."))
    found.put(1, Result([*chapters(4, LATER), (700, "Chapter 5")], {}, [], "5 chapters were found."))
    found.put(2, Result(chapters(3), {}, [], "3 chapters are right.", right=[0, 100, 200]), checked=True)
    found.fail(3, "It cannot be read.")
    dialog = HeardBooks(found, TOOLS, "All were heard.")
    dialog.show()
    yield dialog
    dialog.close()


def lines(dialog, row):
    """(name, before, found, remark) of what is directly below a book."""
    book = dialog.tree.topLevelItem(row)
    return [tuple(book.child(n).text(column) for column in (NAME, NOW, FOUND, REMARK)) for n in range(book.childCount())]


def editor(dialog, monkeypatch, change=lambda editor: None, answer=True):
    """Instead of the chapter editor that the user sees. Gives a list of the places at which it opens."""
    opened = []

    def run(review):
        opened.append(review.editor.place)
        change(review.editor)
        return answer
    monkeypatch.setattr(SnapReview, "exec", run)
    return opened


def test_chapters_to_look_at_are_on_top(heard):
    assert [line[0] for line in lines(heard, 0)] == ["Chapter 3", "Chapter 4", "Three chapters without a remark"]
    one = lines(heard, 1)
    assert [(line[0], line[3]) for line in one] == [
        ("Chapter 2", "3.2 s later."), ("The end of it", "It was there before, but was not found."), ("Chapter 5", "New."),
        ("Three chapters without a remark", "")]
    assert one[0][1:3] == ("0:01:40", "0:01:43") and not one[1][2] and not one[2][1]
    tree = heard.tree
    assert [tree.topLevelItem(row).isExpanded() for row in range(4)] == [True, True, False, False]
    assert heard._rest(2).isExpanded() and not heard._rest(0).isExpanded()
    assert tree.topLevelItem(0).text(REMARK) == "Two to look at. Not heard: 6."
    assert tree.topLevelItem(2).text(REMARK) == "3 chapters are right." and tree.topLevelItem(3).text(REMARK) == "It cannot be read."
    assert "All were heard. Five chapters need a look." in heard.about.text()


def test_a_look_updates_the_remarks(heard, monkeypatch):
    assert heard.tree.currentItem().text(NAME) == "Chapter 3"
    opened = editor(heard, monkeypatch, lambda editor: editor.review.right_button.click())
    heard.look_button.click()
    assert opened == [200] and [line[0] for line in lines(heard, 0)] == ["Chapter 4", "Four chapters without a remark"]
    assert heard.tree.currentItem().text(NAME) == "Chapter 4"           # the next one
    assert heard.tree.topLevelItem(0).text(REMARK) == "One to look at. Not heard: 6."
    heard.tree.itemDoubleClicked.emit(heard.tree.currentItem(), NAME)
    assert opened == [200, 300] and [line[0] for line in lines(heard, 0)] == ["Five chapters without a remark"]
    assert heard.tree.topLevelItem(0).isExpanded() and heard.tree.topLevelItem(0).text(REMARK).startswith("Nothing is left to look at.")
    assert heard.found.results[0].right == [200, 300]


def test_a_line_opens_its_own_chapter(heard, monkeypatch):
    opened = editor(heard, monkeypatch, answer=False)
    rest = heard._rest(0)
    book = heard.tree.topLevelItem(1)
    for item in (rest.child(2), book.child(1), book.child(2), book):
        heard.tree.itemDoubleClicked.emit(item, REMARK)
    assert opened[0] == 400 and opened[1] == pytest.approx(500, abs=5) and opened[2] == 700 and len(opened) == 4
    heard.tree.itemDoubleClicked.emit(heard.tree.topLevelItem(3), NAME)
    assert len(opened) == 4 and not heard.found.looked
    QTest.keyClick(heard.tree, Qt.Key_Return)
    assert len(opened) == 5


def test_ticks(heard):
    assert [book for book, _ in heard.taken()] == [heard.found.books[0]] and heard.all.checkState() == Qt.PartiallyChecked
    assert not heard.tree.topLevelItem(3).flags() & Qt.ItemIsUserCheckable
    heard.all.click()
    assert len(heard.taken()) == 3 and heard.all.checkState() == Qt.Checked
    heard.all.click()
    assert not heard.taken() and not heard.use.isEnabled()
    heard.tree.topLevelItem(1).setCheckState(TICK, Qt.Checked)
    assert heard.use.isEnabled() and [book for book, _ in heard.taken()] == [heard.found.books[1]]
    heard._select(1, 700)
    QTest.keyClick(heard.tree, Qt.Key_Space)        # on a chapter, it is about its book
    assert not heard.taken()


def test_a_missing_chapter_that_was_added_is_not_missing(heard):
    result = heard.found.results[0]
    heard.found.look(0, SimpleNamespace(chapters=[*result.chapters, (600, "Chapter 6")], doubtful={}, locked={0}, was={}, gone=None))
    assert not heard.found.results[0].missing and heard.found.remark(0) == "Nothing is left to look at."


def test_places_without_numbers(window, tmp_path, monkeypatch):  # noqa: F811
    book = Book(tmp_path / "a.wav", duration=1000)
    found = Found([book])
    found.put(0, Result([], {}, [], "No chapters were heard.", places=["a place"]))
    dialog = HeardBooks(found, TOOLS)
    assert dialog.look_button.text() == "Look at the places…" and not dialog.use.isEnabled()

    class Likely:
        def __init__(self, *_):
            self.list = SimpleNamespace(chapters=lambda: chapters(3), doubtful=lambda: {100: "Only a pause."})

        def exec(self):
            return True
    monkeypatch.setattr(heard_books, "LikelyDialog", Likely)
    dialog.look_button.click()
    assert len(dialog.taken()) == 1 and [line[0] for line in lines(dialog, 0)] == ["Chapter 2", "Two chapters without a remark"]
    assert dialog.look_button.text() == "Look at it…"       # now a chapter is selected, and not the book
    dialog.close()


def test_going_on_with_the_others(window, tmp_path, monkeypatch):  # noqa: F811
    books, rounds = [Book(tmp_path / f"{name}.wav", duration=1000) for name in "ab"], []

    def listen(dialog):
        rounds.append([book for book, *_ in dialog._to_do()])
        dialog.found.put(len(rounds) - 1, Result(chapters(3), {}, [], "3 chapters were found."))
        return True

    def show(heard):
        if len(rounds) == 1:
            assert not heard.go_on_button.isHidden() and heard.tree.topLevelItem(1).text(REMARK) == "Not heard yet."
            heard.tree.topLevelItem(0).setCheckState(TICK, Qt.Unchecked)
            heard.go_on_button.click()
            return False
        assert heard.go_on_button.isHidden()
        return True
    monkeypatch.setattr(listen_books.ListenToBooks, "exec", listen)
    monkeypatch.setattr(HeardBooks, "exec", show)
    taken = listen_to_books(books, TOOLS, window)
    assert rounds == [books, books[1:]] and [book for book, _ in taken] == books[1:]       # the tick that was taken away stays away


def test_a_stopped_book_goes_on_unless_somebody_looked_at_it(window, tmp_path):  # noqa: F811
    found = Found([Book(tmp_path / "a.wav", duration=1000)])
    found.put(0, Result(chapters(3), {}, [], "3 chapters were found."), stopped=True)
    assert not found.taken() and not found.is_done(0) and found.remark(0).startswith("Stopped halfway.")
    found.look(0, SimpleNamespace(chapters=chapters(3), doubtful={}, locked=set(), was={}, gone=None))
    assert found.is_done(0) and found.taken()


@pytest.mark.parametrize("count, text", [(0, "No chapters"), (1, "One chapter"), (13, "Thirteen chapters"), (40, "Forty chapters"),
                                         (49, "Forty-nine chapters"), (120, "120 chapters")])
def test_counts_do_not_look_like_the_number_of_a_chapter(count, text):
    assert counts.chapters(count) == text
