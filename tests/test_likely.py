"""Chapters of a book whose reader says no numbers: which places look like one, and the list in which the user chooses."""

import pytest
from PySide6.QtCore import Qt

from converter.audio.engine import Book
from converter.audio.listening import CLIP, WITH_TITLE, Place, Spot, Words, find, names_at, place_of, usual_weight
from converter.audio.pauses import Pause
from converter.window.chapter_editor import ChapterEditor
from converter.window.likely_dialog import NAME, TICK, LikelyDialog, LikelyList, MissingDialog
from test_app import wait, window  # noqa: F401
from test_engine import TOOLS

TITLES = ["The Harbour", "A letter from home", "Rain", "The long way back", "What Anna saw", "Under the bridge"]


class Said(str):
    """A text with the time of every word, as from speech recognition."""

    def __new__(cls, words):
        text = super().__new__(cls, " ".join(word for *_, word in words))
        text.words = words
        return text


class Reader:
    """A book of made-up length. Its chapters have a title, a pause of 3 seconds before them and one of 1.5 after the title.
    In between are pauses in the middle of a chapter."""

    def __init__(self, titles=TITLES, after=1.5, deaf=(), middle=1.4, opening="Published by a made-up company", long=600):
        self.pauses, self.texts, self.asked, self.deaf = [], {}, [], set(deaf)
        self.texts[0], now = opening, 20.0
        if after:
            self.pauses.append(Pause(0.4 * len(opening.split()), 0.4 * len(opening.split()) + after))
        for title in titles:
            start = now + 3
            self.pauses.append(Pause(now, start))
            self.texts[start] = title
            spoken = 0.4 * len(title.split())
            if after:
                self.pauses.append(Pause(start + spoken, start + spoken + after))
            for part in range(1, 5):
                self.pauses.append(Pause(start + part * long / 5, start + part * long / 5 + middle))
            now = start + long
        self.duration, self.after = now, after

    def hear(self, spots, progress):
        self.asked += spots
        return [self._said(spot) for spot in spots]

    def _said(self, spot):
        start = next((start for start in self.texts if spot.listen - 0.1 <= start < spot.listen + 1), None)
        if start is None:
            text, at = "he put down the lamp and went to the door of the house", 0.4
            return Said([(at + 0.4 * n, at + 0.4 * n + 0.3, word) for n, word in enumerate(text.split())])
        title = self.texts[start]
        if title in self.deaf and spot.length == CLIP:
            return ""
        at = start - spot.listen
        words = [(at + 0.4 * n, at + 0.4 * n + 0.3, word) for n, word in enumerate(title.split())]
        later = at + 0.4 * len(words) + self.after
        return Said(words + [(later + 0.4 * n, later + 0.4 * n + 0.3, word) for n, word in enumerate("It was still dark when she woke up".split())])

    def find(self):
        return find(self.pauses, self.duration, self.hear)


def book(reader, tmp_path):
    return Book(tmp_path / "a.m4b", duration=reader.duration)


def shown(reader, tmp_path):
    return LikelyList(book(reader, tmp_path), reader.find().places, TOOLS)


def names(some):
    return [name for _, name in some.chapters()]


def test_titles_that_end_in_a_silence(window, tmp_path):  # noqa: F811
    reader = Reader()
    result = reader.find()
    assert not result.chapters and result.note == "No numbers were heard. 6 places look like chapters."
    likely = LikelyList(book(reader, tmp_path), result.places, TOOLS)
    assert names(likely) == ["Opening", *TITLES]
    assert all(place.sure for place in result.places if place.name in TITLES)
    # There are more places than those, without a tick.
    assert likely.table.rowCount() > len(TITLES) and not likely.problem


def test_titles_without_a_silence_after_them(window, tmp_path):  # noqa: F811
    likely = shown(Reader(after=0), tmp_path)
    assert len(likely.rows()) == 6 and not any(likely.places[row].sure for row in likely.rows())
    assert "It was" in " ".join(names(likely)) and len(likely.doubtful()) == 6


def test_the_credits_get_no_tick(window, tmp_path):  # noqa: F811
    reader = Reader([*TITLES, "This concludes The Harbour"])
    likely = shown(reader, tmp_path)
    credits = [row for row, place in enumerate(likely.places) if place.credits]
    assert len(credits) == 2 and not set(credits) & set(likely.rows()) and len(likely.rows()) == 6


def test_a_place_where_nothing_was_heard_is_listened_to_again(window, tmp_path):  # noqa: F811
    reader = Reader(deaf={"Rain"})
    places = reader.find().places
    assert [spot.length for spot in reader.asked].count(WITH_TITLE) == 1
    assert "Rain" in [place.name for place in places]


def test_a_book_with_numbers_gets_no_list():
    result = Reader([f"Chapter {n}." for n in range(1, 7)]).find()
    assert len(result.chapters) >= 6 and not result.places


def test_a_book_that_begins_with_its_first_title(window, tmp_path):  # noqa: F811
    likely = shown(Reader(TITLES[1:], opening="The Harbour"), tmp_path)
    assert names(likely) == TITLES and likely.chapters()[0][0] == 0


def test_the_slider_leaves_own_ticks_alone(window, tmp_path):  # noqa: F811
    likely = shown(Reader(), tmp_path)
    usual = likely.rows()
    other = next(row for row in range(len(likely.places)) if row not in usual and likely.places[row].weight)
    likely.table.item(other, TICK).setCheckState(Qt.Checked)
    likely.table.item(usual[2], TICK).setCheckState(Qt.Unchecked)
    likely.slider.setValue(0)
    assert likely.rows() == [other]
    likely.slider.setValue(likely.slider.maximum())
    likely.only.setChecked(True)
    assert likely.table.isRowHidden(usual[2]) and not likely.table.isRowHidden(other)
    assert len(likely.rows()) == sum(bool(place.weight) for place in likely.places) - 1 and usual[2] not in likely.rows()


def test_a_name_can_be_changed(window, tmp_path):  # noqa: F811
    likely = shown(Reader(after=0), tmp_path)
    row = likely.rows()[1]
    before = len(likely.doubtful())
    likely.table.item(row, NAME).setText("A letter from home")
    likely.table.item(row, TICK).setCheckState(Qt.Unchecked)
    likely.table.item(row, TICK).setCheckState(Qt.Checked)
    assert "A letter from home" in names(likely) and len(likely.doubtful()) == before - 1


def test_a_dialog_for_one_of_several_books(window, tmp_path):  # noqa: F811
    reader = Reader()
    dialog = LikelyDialog(book(reader, tmp_path), reader.find().places, TOOLS)
    assert dialog.use.isEnabled()
    dialog.list.slider.setValue(0)
    assert not dialog.use.isEnabled() and "two" in dialog.use.toolTip()
    dialog.reject()


def test_playing_a_place(window, tmp_path, monkeypatch):  # noqa: F811
    likely = shown(Reader(), tmp_path)
    asked = []
    monkeypatch.setattr(likely.work, "start", lambda job, then: asked.append(likely.playing))
    assert not likely.play.isEnabled()
    likely.table.selectRow(2)
    likely.play.click()
    assert asked == [2] and (likely.play.text(), likely.play.kind) == ("Stop", "stop")
    likely.play.click()
    assert likely.playing is None and (likely.play.text(), likely.play.kind) == ("Play", "play")


@pytest.mark.parametrize("pauses, least", [([], 0), ([3, 3.1, 2.9, 3, 3, 0.9, 1, 1], 2.7)])
def test_the_usual_pause(pauses, least):
    assert usual_weight([Place(n + 1, pause, "", "") for n, pause in enumerate(pauses)], 3600) == pytest.approx(least)


# ---------------------------------------------------------------- the first words in an e-book

OPENINGS = ["The rain had not stopped for nine days when Anna saw the ship come in at last",
            "Nobody in the village spoke of the letter, although all of them had read it twice",
            "Before the sun was up, Tom had walked as far as the old bridge and back",
            "Winter came early that year and the river froze from one side to the other"]


def test_a_reader_who_announces_nothing():
    """The chapters are known by how they begin in the e-book, also if a word is misheard."""
    texts = [text.replace("village", "villa").replace("Tom", "Tim") for text in OPENINGS]
    reader = Reader(texts, after=0)
    names = ["The Ship", "The Letter", "The Bridge", "The River"]
    result = find(reader.pauses, reader.duration, reader.hear, names=names, openings=OPENINGS)
    assert [name for _, name in result.chapters if name != "Opening"] == names and not result.doubtful
    assert not find(reader.pauses, reader.duration, reader.hear, names=names).chapters


def test_other_sentences_are_not_the_first_ones():
    reader = Reader(["he went home and then he saw the river and the bridge"] * 4, after=0)
    assert not find(reader.pauses, reader.duration, reader.hear, names=["A", "B", "C", "D"], openings=OPENINGS).chapters


# ---------------------------------------------------------------- only the names

def test_names_at_the_starts_that_the_book_has():
    reader = Reader(["Chapter 1. The Harbour", "Chapter 2. The Storm", "Chapter 3. Rain"])
    starts = [start for start in reader.texts if start]
    old = [(start, f"Track {n:02}") for n, start in enumerate(starts, 1)]
    result = names_at(reader.pauses, reader.duration, old, reader.hear)
    assert result.chapters == list(zip(starts, ["Chapter 1: The Harbour", "Chapter 2: The Storm", "Chapter 3: Rain"]))


def test_a_name_that_is_not_heard_stays():
    reader = Reader(["The Harbour", "and so it went on for days", "Rain"], after=1.5)
    starts = [start for start in reader.texts if start]
    reader.pauses = [pause for pause in reader.pauses if not starts[1] < pause.start < starts[1] + 10]
    result = names_at(reader.pauses, reader.duration, list(zip(starts, ["Track 1", "Track 2", "Track 3"])), reader.hear)
    assert [name for _, name in result.chapters] == ["The Harbour", "Track 2", "Rain"] and list(result.doubtful) == [starts[1]]
    result = names_at(reader.pauses, reader.duration, list(zip(starts, ["The Harbour", "The Storm", "Rain"])), reader.hear)
    assert not result.chapters and "No other titles" in result.note


def test_a_title_that_only_a_short_piece_has():
    """The model leaves out some titles in the long piece, and gives the sentence after it."""
    reader = Reader(["The Harbour", "A letter from home", "The very long way back to the old harbour town"])
    starts, whole = [start for start in reader.texts if start], reader.hear

    def hear(spots, progress):
        return ["If there are no boats, I will have to make them. The day" if spot.length == WITH_TITLE and spot.mark in starts[:2] else said
                for spot, said in zip(spots, whole(spots, progress))]
    result = names_at(reader.pauses, reader.duration, [(start, "Track 1") for start in starts], hear)
    assert [name for _, name in result.chapters] == ["The Harbour", "A letter from home",
                                                     "The very long way back to the old harbour town"] and not result.doubtful


def test_a_short_sentence_is_better_than_a_track_number():
    result = names_at([], 5000, [(100, "Track 1"), (900, "Track 2")], lambda spots, _: ["I want ink. The day was" for _ in spots])
    assert [name for _, name in result.chapters] == ["I want ink"] * 2 and list(result.doubtful) == [100, 900]


# ---------------------------------------------------------------- a missing chapter

class Listener:
    name, language, together = "made up", "", 8

    def __init__(self, reader):
        self.reader, self.asked = reader, []

    def hear(self, book, spots, tools, progress=lambda share: None):
        self.asked += spots
        return self.reader.hear(spots, progress)


def test_a_missing_chapter_from_what_was_heard(window, tmp_path, monkeypatch):  # noqa: F811
    reader = Reader([f"Chapter {n}." for n in range(1, 5)])
    starts = [start for start in reader.texts if start]
    some = book(reader, tmp_path)
    some.chapters = [(0, "Opening"), (starts[0], "Chapter 1"), (starts[1], "Chapter 2"), (starts[3], "Chapter 4")]
    editor = ChapterEditor(some, TOOLS)
    editor.pauses = reader.pauses
    heard = {"made up": {Spot(starts[2] - 0.4, starts[2]): reader.hear([Spot(starts[2] - 0.4, starts[2])], None)[0]}}
    editor.transcript.add_heard(heard, reader.pauses)
    listener = Listener(reader)
    monkeypatch.setattr("converter.window.chapter_editor.listen_dialog.saved_engine", lambda _: (listener, "Made up"))
    seen = []

    def use(dialog):
        seen.append([place.name for place in dialog.list.places])
        assert not dialog.use.isEnabled() and dialog.list.table.currentRow() == 0
        dialog.listen()
        wait(lambda: not dialog.work.busy, 20)
        seen.append([place.name for place in dialog.list.places])
        row = seen[-1].index("Chapter 3")
        assert dialog.list.table.currentRow() == row and dialog.more.parent() is dialog.list
        dialog.list.table.item(row, TICK).setCheckState(Qt.Checked)
        assert dialog.use.text() == "Add 1 chapter"
        return True
    monkeypatch.setattr(MissingDialog, "exec", use)
    editor.look_inside(2)
    assert seen[0][0] == "Chapter 3" and len(seen[0]) < 3 and len(seen[1]) > 5
    assert all(starts[1] < spot.mark < starts[3] for spot in listener.asked)
    assert [name for _, name in editor.chapters] == ["Opening", "Chapter 1", "Chapter 2", "Chapter 3", "Chapter 4"]
    editor.go_back()
    assert len(editor.chapters) == 4
    editor.stop()


def test_a_missing_chapter_without_a_model(window, tmp_path):  # noqa: F811
    reader = Reader()
    dialog = MissingDialog(book(reader, tmp_path), (0, "One"), 900, reader.pauses, lambda *_: None, None, TOOLS, None)
    assert not dialog.more.isEnabled() and "model" in dialog.more.toolTip() and not dialog.use.isEnabled()
    dialog.reject()


@pytest.mark.parametrize("heard, name, credits", [
    ("I love you, Yellow River Culture. The day was", "I love you, Yellow River Culture", False),
    ("Afterword. Thank you very much for", "Afterword", False), ("This concludes the book by", "End credits", True),
    ("Then he went down to the river and saw a boat that", "Then he went down to the", False)])
def test_the_name_of_a_place(heard, name, credits):
    place = place_of(900, 3, heard, Words(), 1000)
    assert (place.name, place.credits) == (name, credits)
