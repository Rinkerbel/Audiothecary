"""Which title of a list belongs to which chapter."""

import pytest

from converter.audio.chapter_compare import settled, with_own_number
from converter.audio.listening import Result
from converter.audio.title_match import from_the_first, match
from converter.online.ask_names import Answer
from converter.window.chapter_editor import ChapterEditor
from converter.window.names_online import NamesOnline
from test_lookup import make_book
from test_app import window  # noqa: F401

LIST = ["Prologue", "Chapter 1: Is This the Way?", "Chapter 2: The Worn-Out Lamp", "Chapter 3: A Handbook of Knots",
        "Chapter 4: Harbour", "Chapter 5: Friends", "Extra Chapter: The Mother of the Lamp Family"]
START, END = ["Intro - Opening Credits", "Epigraph"], ["Outro - Ending Credits"]
OWN = [*START, *LIST, *END]


@pytest.mark.parametrize("names", [
    LIST,
    [f"Chapter {n}: {name.rpartition(': ')[2]}" for n, name in enumerate(LIST, 1)],         # the prologue is Chapter 1
    [name.replace("Worn-Out", "Wornout").replace("Handbook", "Hand Book") for name in LIST]])
def test_a_list_without_the_credits(names):
    found = match(names, OWN)
    assert found.recognised and found.titles == [*START, *names, *END] and not found.left


def test_a_list_without_numbers():
    """What the chapters have more than the list stays, because their titles would only get worse."""
    names = [name.rpartition(": ")[2] for name in LIST]
    assert match(names, OWN).titles == OWN and match(["Chapter 4", *LIST[5:]], OWN).titles == OWN
    names[3] = "A Handbook of Knotts"
    assert match(names, OWN).titles[5] == "Chapter 3: A Handbook of Knotts"


def test_a_list_with_more():
    """What the recording lacks is left over, and nothing after it moves."""
    found = match(["Map", *LIST[:4], "Interlude", *LIST[4:], "Afterword"], OWN)
    assert found.titles == OWN and [found.names[place] for place in found.left] == ["Map", "Interlude", "Afterword"]
    shown = [found.names[place] if row is None else OWN[row] for row, place in found.lines]
    assert shown == [*START, "Map", *LIST[:4], "Interlude", *LIST[4:], "Afterword", *END]


@pytest.mark.parametrize("own", [[f"Track {n:02}" for n in range(1, 8)], [f"{n:03}" for n in range(1, 8)], [""] * 7,
                                 [f"Chapter {n}" for n in range(1, 8)]])
def test_chapters_without_titles(own):
    """Then there is nothing to go by, so the first title is for the first chapter. The credits keep their name if the list has
    none, because the others are as many then."""
    assert match(LIST, own).titles == LIST
    assert match(LIST, ["Opening Credits", *own, "End Credits"]).titles == ["Opening Credits", *LIST, "End Credits"]
    assert match(["Opening Credits", *LIST, "End Credits"], own).titles == LIST
    assert match(LIST[:3], own[:5]).titles[:3] == (LIST[:3] if not own[0].startswith("Chapter") else [*LIST[1:3], "Chapter 3"])


def test_numbers_that_are_right():
    """The list has all of them, so its prologue is something that the book lacks."""
    own = ["Opening Credits", *[f"Chapter {n}" for n in range(1, 6)], "End Credits"]
    assert match(LIST, own).titles == ["Opening Credits", *LIST[1:6], "End Credits"]
    assert match(LIST, ["Proloog", "Hoofdstuk 1: De weg", "Hoofdstuk 2: De lamp"]).titles == LIST[:3]
    assert match(["Part 1, Chapter 1: A", "Part 1, Chapter 2: B", "Part 2, Chapter 1: C"],
                 ["Intro", "Chapter 1", "Chapter 2", "Chapter 1"]).places == {1: 0, 2: 1, 3: 2}


def test_what_is_between_two_that_are_known():
    names = ["Prologue", "The Lamp", "The Sea", "Epilogue"]
    assert match(names, ["Intro", "Prologue", "Track 3", "Track 4", "Epilogue"]).titles == ["Intro", *names]
    # As many as there are, but this chapter has a title, and nothing says that it is another one for the same.
    assert match(["Prologue", "The Mill", "Epilogue"], ["Intro", "Prologue", "The Hill", "Epilogue"]).places == {1: 0, 3: 2}
    # Not as many, so nobody can tell which one it is.
    assert match(names, ["Intro", "Prologue", "Track 3", "Epilogue"]).places == {1: 0, 3: 3}


def test_nothing_to_go_by():
    assert match(["A", "B", "C"], ["x", "y"]).titles == ["A", "B"] and match(["A", "B"], ["x", "y", "z"]).titles == ["A", "B", "z"]
    assert match(["A", "B"], ["Opening"]).titles == ["A"] and match(LIST, []).titles == []
    # Nearly all titles are other ones and there are as many, so it is the same book with other titles.
    assert match(["A", "B", "C", "Epilogue"], ["x", "y", "z", "Epilogue"]).titles == ["A", "B", "C", "Epilogue"]


def test_a_long_book():
    """Thousands of chapters may not keep the window waiting."""
    names = [f"Chapter {n}: The {n} Lamps of House {n % 7}" for n in range(1, 2001)]
    assert match(names, ["Intro", *names]).places == {n + 1: n for n in range(2000)}
    assert len(match(names, [f"Some other thing with number {n}" for n in range(1900)]).places) == 1900


@pytest.mark.parametrize("own, name, becomes", [
    ("Chapter One", "Chapter 1", "Chapter One"), ("Chapter 1", "CHAPTER I.", "Chapter 1"), ("Chapter 01", "Chapter 1", "Chapter 01"),
    ("Chapter Three", "Chapter 3: The Storm", "Chapter Three: The Storm"), ("Chapter III - Storm", "3. The Storm", "Chapter III - The Storm"),
    ("Chapter Three: Storm", "Chapter 3", "Chapter Three"), ("3. Storm", "Chapter 3: The Storm", "3. The Storm"),
    ("Part One, Chapter Two", "Part 1: Chapter 2: Rain", "Part One, Chapter Two: Rain"),
    ("Hoofdstuk 1", "Chapter 1", "Hoofdstuk 1"), ("Hoofdstuk 1", "Chapter 1: Rain", "Chapter 1: Rain"),
    ("Chapter Four", "Chapter 5", "Chapter 5"), ("Chapter Four", "Chapter 4.5", "Chapter 4.5"), ("Track 1", "Chapter 1", "Chapter 1"),
    ("Chapter One", "Prologue", "Prologue"), ("Chapter One", "Chapter one of my life", "Chapter one of my life"), ("", "Chapter 1", "Chapter 1")])
def test_the_number_stays_as_the_book_writes_it(own, name, becomes):
    assert with_own_number(own, name) == becomes


def test_other_numbers_are_no_change(window, monkeypatch):
    """Not in the window, not in the editor, and not after listening for the titles of a list."""
    own = ["Opening Credits", "Prologue", "Chapter One", "Chapter Two", "Chapter Three", "Epilogue", "End Credits"]
    names = ["Prologue", "Chapter 1", "Chapter 2: The Mill", "Chapter 3", "Epilogue", "Afterword"]
    assert match(names, own).titles == [*own[:3], "Chapter Two: The Mill", *own[4:]]
    assert match(["Chapter 1", "Chapter 2", "Chapter 3"], ["Chapter One", "Chapter Two", "Chapter Three"]).titles == own[2:5]
    chapters, numbers = [(60 * row, name) for row, name in enumerate(own)], ["Opening Credits", "Prologue", "Chapter 1", "Chapter 2", "Chapter 3",
                                                                              "Epilogue", "End Credits"]
    theirs = [(60 * row, name) for row, name in enumerate(numbers)]
    assert settled(Result(theirs, {}, []), chapters, keeps_names=False).chapters == chapters
    editor = ChapterEditor(make_book(title="The Lamp"), None, [])
    editor.show_chapters(chapters)
    editor.show_new([(start + 5 * (start == 120), name) for start, name in theirs], "")
    assert [name for _, name in editor.chapters] == own and [one.name for one in editor.was.values()] == [None]
    editor.show_chapters(chapters, was={})
    editor.set_names(numbers, from_list=True)
    assert editor.chapters == chapters and not editor.was
    # But the user can write them in another way.
    editor.set_names(numbers)
    assert [name for _, name in editor.chapters] == numbers and not editor.was
    editor.show_chapters(chapters, was={})
    monkeypatch.setattr("converter.window.chapter_editor.NamesDialog.exec",
                        lambda self: self.edit.setPlainText("\n".join([*numbers, "Afterword"])) or True)
    editor.ask_names()
    assert [name for _, name in editor.chapters] == numbers


def test_in_the_window(window):
    """The table shows what each chapter gets."""
    dialog = NamesOnline(make_book(title="The Lamp"), [], window, chapters=[(60 * row, name) for row, name in enumerate(OWN)])
    dialog._add(Answer("Pasted answer", ["Map", *LIST]))
    assert dialog.names.titles() == [*START, "Map", *LIST, *END]
    assert [dialog.names.item(row, 0).text() for row in range(4)] == ["1", "2", "", "3"]
    assert [dialog.names.item(row, 1).text() for row in range(4)] == ["0:00:00.000", "0:01:00.000", "\u2014", "0:02:00.000"]
    assert [dialog.names.item(row, 3).font().bold() for row in range(4)] == [False, False, True, False]
    assert "stay the same" in dialog.origin.text() and "1 title without a time" in dialog.origin.text()
    dialog._add(Answer("Pasted answer", LIST))
    dialog.now = LIST[1:]
    dialog._add(Answer("Pasted answer", list(LIST)))        # its prologue is before the first chapter of the book
    assert "1 title is not used" in dialog.origin.text() and "without a time" not in dialog.origin.text()
    dialog.reject()


def test_in_the_editor(window, monkeypatch):
    """OK does what the table shows, without another question."""
    asked = []
    monkeypatch.setattr(NamesOnline, "exec", lambda self: self._add(Answer("Pasted answer", names)) or True)
    monkeypatch.setattr("converter.window.chapter_editor.NamesDialog.exec", lambda self: asked.append(self) or take(self))

    def after(*own):
        editor = ChapterEditor(make_book(title="The Lamp"), None, [])
        editor.show_chapters([(60 * row, name) for row, name in enumerate(own)])
        editor.look_for_names()
        return editor

    def titles(editor):
        return [name for _, name in editor.chapters], [name for _, name in editor.untimed]
    names, take = [name + "!" for name in LIST], None
    assert titles(after(*OWN)) == ([*START, *names, *END], []) and after(*OWN).note.text() == "Filled in 7 titles."
    names, own = ["Map", *LIST], ["Opening Credits", "Track 2", "Track 3", "End Credits"]
    assert titles(after(*OWN)) == (OWN, ["Map"]) and after(*OWN).note.text() == "The chapters already had these titles."
    editor = after(*own)
    assert titles(editor) == (["Opening Credits", "Map", *LIST[:1], "End Credits"], LIST[1:]) and not asked

    # A line that the user takes out as text moves the others, and one that is new has no time yet.
    editor.show_chapters([(60 * row, name) for row, name in enumerate(names[:3])], untimed=[(120, name) for name in names[3:]])

    def take(dialog):
        dialog.edit.setPlainText("\n".join(changed))
        return True
    changed = names[1:]
    editor.ask_names()
    assert titles(editor) == (names[1:4], names[4:])
    changed = [*names[1:], "Afterword"]
    editor.ask_names()
    assert titles(editor) == (names[1:4], [*names[4:], "Afterword"])
