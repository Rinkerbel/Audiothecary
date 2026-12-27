"""What Convert, Convert all and Update files do with books that they cannot or need not do anything for."""

import shutil

import pytest
from PySide6.QtWidgets import QMessageBox

from conftest import real_questions
from converter.audio import engine
from converter.audio.engine import FOLDER, NEXT_TO, REPLACE, OpusSettings, convert, read_book
from converter.books import checks
from converter.books.sizes import change_text
from converter.window import app, look
from test_app import drop, finish, wait, window  # noqa: F401  (fixture)
from test_engine import TOOLS, digest, make_source


@pytest.fixture
def asked(monkeypatch):
    """The questions that were asked. Its answers are given in turn, and after those the first choice."""
    class Asked(list):
        answers = []

    seen = Asked()
    seen.answers = []

    def choose(parent, title, text, choices, default=0):
        seen.append((text, choices))
        return seen.answers.pop(0) if seen.answers else 0
    monkeypatch.setattr(app.MessageBox, "choose", choose)
    for name, real in real_questions.items():
        monkeypatch.setattr(app.Window, name, real)
    return seen


@pytest.fixture
def books(tmp_path, window):  # noqa: F811
    """a.m4b and b.flac are not converted, c.m4b and d.flac are."""
    folder = tmp_path / "in"
    folder.mkdir()
    make_source(folder, "a.m4b", [5], "aac", extra=["-metadata", "album=Tale A", "-metadata", "artist=A B"])
    make_source(folder, "b.flac", [5], "flac", extra=["-metadata", "album=Tale B", "-metadata", "artist=A B"])
    shutil.copy(folder / "a.m4b", folder / "c.m4b")
    shutil.copy(folder / "b.flac", folder / "d.flac")
    for name in ("c.m4b", "d.flac"):
        convert(read_book(folder / name, TOOLS), folder / "Converted" / f"{name[0]}.m4b", OpusSettings(), TOOLS)
    window._stored_checks = lambda: {"kinds": ["title"]}
    drop(window, folder)
    return {row.book.path.stem: row for row in window.rows}


def edit(window, *rows, **tags):  # noqa: F811
    for row in rows:
        for name, text in tags.items():
            row.book.set(name, text)
    window._edited(list(rows))


def press(window, button):  # noqa: F811
    button.click()
    wait(lambda: not window.starting.busy)
    return finish(window)


def menu(window):  # noqa: F811
    return {one.text(): one.isEnabled() for one in window._book_menu().actions()}


def buttons(window, *rows):  # noqa: F811
    """The texts of the buttons, or nothing for a grey one."""
    window.table.clearSelection()
    window.table.select_rows(list(rows))
    found = [button.text() if button.isEnabled() else "" for button in (window.selected_button, window.update_button)]
    assert [menu(window)["Convert"], menu(window)["Update files"]] == [bool(text) for text in found]
    return found


@pytest.mark.parametrize("where", [FOLDER, REPLACE])
@pytest.mark.parametrize("again", [False, True])
def test_what_the_buttons_offer(window, books, where, again):  # noqa: F811
    """Not converted or converted, a file that can hold tags or not, edited or not, one or all of them."""
    window.save_to(where)
    window.replace.setChecked(again)
    a, b, c, d = (books[name] for name in "abcd")
    fresh = again or where == REPLACE       # then none of the originals is Opus, so all of them can be converted
    for row in (a, b, c, d):
        can = row in (a, b) or fresh
        assert buttons(window, row) == ["Convert selected" if can else "", ""]
        if not can:
            assert "exists already" in window.selected_button.toolTip() and "Allow overwriting" in window.selected_button.toolTip()
    edit(window, a, b, c, d, narrator="N")
    writable = {id(row) for row in ((a, c) if where == REPLACE else (a, c, d))}
    for row in (a, b, c, d):
        can = row in (a, b) or fresh
        assert buttons(window, row) == ["Convert selected" if can else "", "Update files" if id(row) in writable else ""]
    assert buttons(window, a, b, c, d) == [f"Convert selected ({4 if fresh else 2})", f"Update files ({len(writable)})"]
    window.table.clearSelection()
    assert window.start_button.text() == f"Convert all ({4 if fresh else 2})"
    assert buttons(window, b)[1] == "" and "Convert this book first" in window.update_button.toolTip()


def test_the_status_follows_the_edits(window, books):  # noqa: F811
    c = books["c"]
    assert c.status == "Already converted"
    edit(window, c, narrator="N")
    assert c.status == "Tags changed" and "converted book" in c.detail
    window._refresh()
    assert c.status == "Tags changed"
    window.undo()
    assert c.status == "Already converted" and c.detail.endswith("c.m4b")
    edit(window, c, narrator="N")
    window.save_to(NEXT_TO)         # there is no converted file there
    assert c.status == "Ready"
    window.save_to(FOLDER)
    assert c.status == "Tags changed"
    window.table.clearSelection()
    assert press(window, window.update_button).count("Updated") == 1 and c.status == "Updated"


def test_converting_always_converts(window, books, asked):  # noqa: F811
    c = books["c"]
    edit(window, c, narrator="N")
    window.replace.setChecked(True)
    window.table.select_rows([c])
    assert "Done" in press(window, window.selected_button) and "x speed" in window.left.text()
    assert "Updating the tags" not in window.log.toPlainText() and not asked
    assert read_book(window.places[c].target, TOOLS).narrator == "N"


def test_some_are_left_out(window, books, asked):  # noqa: F811
    asked.answers = [None]
    before = [row.status for row in window.rows]
    window.table.selectAll()
    press(window, window.selected_button)
    text, choices = asked[0]
    assert text == ("Convert 2 of 4 books?\n\n2 books are left out, because their converted files exist already. "
                    "Tick Allow overwriting to convert them again.") and choices == ["Convert"]
    assert [row.status for row in window.rows] == before
    press(window, window.start_button)
    assert len(asked) == 2 and [books[name].status for name in "abcd"] == ["Done", "Done", *["Already converted"] * 2]
    assert not window.start_button.isEnabled()


def test_open_remarks(window, books, asked, monkeypatch):  # noqa: F811
    opened, a = [], books["a"]
    monkeypatch.setattr(window, "check_books", lambda only: opened.append(only))
    edit(window, a, title="")
    window.table.select_rows([a])
    asked.answers = [1]
    press(window, window.selected_button)       # at once, so before the list has the remark
    assert asked[0] == ("Convert this book?\n\nThis book has open remarks:\na.m4b: It has no title.", ["Convert", "Check books…"])
    wait(lambda: opened)
    assert opened == [[a.book]] and a.status == "Ready"
    edit(window, a, title="Fine")
    press(window, window.selected_button)
    assert len(asked) == 1 and a.status == "Done"
    # A converted book keeps its warning.
    edit(window, a, title="")
    a.remarks = ("It has no title.",)
    assert look.needs_attention(a) and look.status_tip(a).startswith("It has no title.\nUpdate files")
    a.status = "Already converted"
    assert look.needs_attention(a)


@pytest.mark.parametrize("answer", [None, 0, 1])
def test_where_the_tags_go(window, books, asked, answer, tmp_path):  # noqa: F811
    a, b, c = (books[name] for name in "abc")
    edit(window, a, b, c, narrator="N")
    before = {row: digest(row.book.path) for row in (a, b, c)}
    asked.answers = [answer]
    window.table.clearSelection()
    press(window, window.update_button)
    text, choices = asked[0]
    assert text.startswith("“Tale A” is not converted yet. Where should the new tags go?") and "1 edited book is left out" in text
    assert choices == ["Make a copy", "Write into the original"] and len(asked) == 1
    changed = [row for row in (a, b, c) if digest(row.book.path) != before[row]]
    if answer is None:
        assert not changed and [a.status, c.status] == ["Ready", "Tags changed"]
        return
    assert c.status == "Updated" and changed == ([a] if answer else [])
    assert a.status == ("Updated" if answer else "Tags copied") and b.status == "Ready"
    assert read_book(a.book.path if answer else a.copied, TOOLS).narrator == "N"
    assert (tmp_path / "in" / "Converted" / "a.m4b").exists() != bool(answer)
    if not answer:              # the copy is there now, so this is clear
        edit(window, a, narrator="M")
        press(window, window.update_button)
        assert len(asked) == 1 and read_book(a.copied, TOOLS).narrator == "M"


@pytest.mark.parametrize("where", [FOLDER, NEXT_TO])
def test_a_book_that_was_replaced_stays_converted(window, books, asked, where, tmp_path, monkeypatch):  # noqa: F811
    """One part of the library replaced its originals, and another part goes somewhere else."""
    monkeypatch.setattr(window, "_trash", lambda path: path.unlink() or True)
    a, c = books["a"], books["c"]
    window.save_to(REPLACE)
    window.table.select_rows([a])
    press(window, window.selected_button)
    assert a.status == "Done" and a.book.made_here and "converted already" not in asked[0][0]
    window.save_to(where)
    assert a.status == "Already converted" and buttons(window, a) == ["", ""]
    assert "converted already" in window.selected_button.toolTip() and window.result.full == str(a.book.path)
    edit(window, a, title="New")
    assert a.status == "Tags changed" and buttons(window, a) == ["", "Update files"]
    files = sorted(tmp_path.rglob("*.m4b"))
    window.also_rename.setChecked(True)
    window.names.setCurrentText("{title}")
    press(window, window.update_button)
    assert len(asked) == 1 and a.status == "Updated" and a.book.path == tmp_path / "in" / "New.m4b"
    assert read_book(a.book.path, TOOLS).title == "New" and len(sorted(tmp_path.rglob("*.m4b"))) == len(files)
    # Converted again, there is a new file where the others go, and this one stays.
    window.also_rename.setChecked(False)
    window.replace.setChecked(True)
    held = digest(a.book.path)
    window.table.select_rows([a])
    press(window, window.selected_button)
    assert a.status == "Done" and window.places[a].target.exists() and digest(a.book.path) == held
    # In place of itself, it loses a little.
    window.save_to(REPLACE)
    press(window, window.selected_button)
    assert "It is converted already. The sound" in asked[-1][0]


def test_writing_into_the_originals_says_what_is_left_out(window, books, monkeypatch):  # noqa: F811
    said = []
    monkeypatch.setattr(app.MessageBox, "question", lambda *given: said.append(given[2]) or QMessageBox.No)
    window.save_to(REPLACE)
    edit(window, books["a"], books["b"], narrator="N")
    window.table.clearSelection()
    press(window, window.update_button)
    assert "1 original file?" in said[0] and "1 edited book is left out" in said[0] and "Convert it instead" in said[0]
    window.table.select_rows([books["a"], books["c"]])          # c has no edits, which needs no warning
    press(window, window.update_button)
    assert "left out" not in said[1]


def test_the_sizes(window, books):  # noqa: F811
    a, b, c, d = (books[name] for name in "abcd")
    assert "to about" in window.count.text() and window.count.text().endswith(")")
    window.model.remove([a, b])
    window._refresh()
    size, new = (sum(getattr(row, name) if name == "new_size" else row.book.size for row in (c, d)) for name in ("size", "new_size"))
    assert " to " in window.count.text() and "about" not in window.count.text()
    assert window.count.text().endswith(f"({change_text(size, new)})")
    assert [change_text(100, new) for new in (27, 100, 150, 0.1)] == ["73% smaller", "same size", "50% larger", "99% smaller"]
    assert change_text(1000, 996) == "less than 1% smaller"


def test_swapped_names_are_one_remark(tmp_path):
    def book(number, author="Terry Good", narrator="Nick Sull"):
        return engine.Book(tmp_path / f"{number}.m4b", tags={
            "ALBUM": [f"Book {number}"], "ARTIST": [author], "COMPOSER": [narrator], "SERIES": ["Sword"], "SERIES-PART": [str(number)]})
    books = [book(1, "Nick Sull", "Terry Good"), *map(book, range(2, 8))]
    found = [remark for one, remark in checks.check(books, {"swapped", "differs", "spelling"}) if one is books[0]]
    assert [remark.kind for remark in found] == ["swapped"]
    # Without that check, the other one says it.
    assert [remark.kind for one, remark in checks.check(books, {"differs"}) if one is books[0]] == ["differs"]
