"""Which title of a list belongs to which chapter."""

import pytest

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


def test_in_the_window(window):
    """The table shows what each chapter gets, and the user can have it filled in from the first chapter instead."""
    dialog = NamesOnline(make_book(title="The Lamp"), [], window, now=OWN)
    dialog._add(Answer("Pasted answer", ["Map", *LIST]))
    assert dialog.names.titles() == [*START, "Map", *LIST, *END]
    assert [dialog.names.item(row, 0).text() for row in range(4)] == ["1", "2", "", "3"]
    assert "3 chapters keep their titles" in dialog.origin.text() and "1 title has no chapter" in dialog.origin.text()
    dialog._follow_link("#in-order")
    assert dialog.names.titles() == ["Map", *LIST, *OWN[8:]] and "Match them" in dialog.origin.text()
    dialog._follow_link("#in-order")
    assert dialog.names.titles()[:3] == [*START, "Map"]
    dialog.in_order = False
    dialog._add(Answer("Pasted answer", LIST))
    dialog.now = LIST[1:]
    dialog._add(Answer("Pasted answer", list(LIST)))        # its prologue is before the first chapter of the book
    assert "1 title is not used" in dialog.origin.text() and "without a time" not in dialog.origin.text()
    dialog.reject()


def test_in_the_editor(window, monkeypatch):
    """OK does what the table shows, and what the user changes in the list after that is lined up again."""
    offered = []
    monkeypatch.setattr(NamesOnline, "exec", lambda self: self._add(Answer("Pasted answer", names)) or first(self) or True)
    monkeypatch.setattr("converter.window.chapter_editor.NamesDialog.exec", lambda self: offered.append(self.names()) or take(self))

    def after(*own):
        editor = ChapterEditor(make_book(title="The Lamp"), None, [])
        editor.show_chapters([(60 * row, name) for row, name in enumerate(own)])
        editor.look_for_names()
        return [name for _, name in editor.chapters], [name for _, name in editor.untimed], editor.note.text()

    def without(*gone):
        return lambda dialog: dialog.edit.setPlainText("\n".join(name for name in dialog.names() if name not in gone)) or True
    names, take, first = [name + "!" for name in LIST], without(), lambda dialog: None
    assert after(*OWN) == ([*START, *names, *END], [], "Filled in 7 titles.")
    names = ["Map", *LIST]
    assert after(*OWN) == (OWN, ["Map"], "The chapters already had these titles.") and offered[-1] == [*START, "Map", *LIST, *END]
    take = without("Map")
    assert after(*OWN) == (OWN, [], "The chapters already had these titles.")
    # Nothing to go by and too many. The credits are not one of those that move when the user takes lines out.
    names, own, take = LIST, ["Opening Credits", "Track 2", "Track 3", "End Credits"], without()
    assert after(*own) == (["Opening Credits", *LIST[:2], "End Credits"], LIST[2:], "Filled in 2 titles.")
    take = without(LIST[0], *LIST[3:])
    assert after(*own)[:2] == (["Opening Credits", *LIST[1:3], "End Credits"], [])
    # From the first chapter on, because the user wants that, also with a line less.
    first, take = lambda dialog: dialog._follow_link("#in-order"), without(LIST[0])
    assert after(*own)[:2] == (LIST[1:5], LIST[5:])
