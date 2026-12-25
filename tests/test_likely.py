"""Chapters of a book whose reader says no numbers: which places look like one, and the list in which the user chooses."""

import pytest
from PySide6.QtCore import Qt

from converter.audio.engine import Book
from converter.audio.listening import CLIP, Place, WITH_TITLE, find, usual_weight
from converter.audio.pauses import Pause
from converter.window.likely_dialog import NAME, TICK, LikelyDialog, LikelyList
from test_app import window  # noqa: F401
from test_engine import TOOLS

TITLES = ["The Harbour", "A letter from home", "Rain", "The long way back", "What Anna saw", "Under the bridge"]


class Said(str):
    """A text with the time of every word, as from speech recognition."""

    def __new__(cls, words):
        text = super().__new__(cls, " ".join(word for _, word in words))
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
            return Said([(at + 0.4 * n, word) for n, word in enumerate(text.split())])
        title = self.texts[start]
        if title in self.deaf and spot.length == CLIP:
            return ""
        at = start - spot.listen
        words = [(at + 0.4 * n, word) for n, word in enumerate(title.split())]
        later = at + 0.4 * len(words) + self.after
        return Said(words + [(later + 0.4 * n, word) for n, word in enumerate("It was still dark when she woke up".split())])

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
    assert asked == [2] and likely.play.text() == "Stop"
    likely.play.click()
    assert likely.playing is None and likely.play.text() == "Play"


@pytest.mark.parametrize("pauses, least", [([], 0), ([3, 3.1, 2.9, 3, 3, 0.9, 1, 1], 2.4)])
def test_the_usual_pause(pauses, least):
    assert usual_weight([Place(n + 1, pause, "", "") for n, pause in enumerate(pauses)], 3600) == pytest.approx(least)
