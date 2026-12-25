"""What was heard is kept, and chapters that start before or after a jingle."""

import pytest

from converter.audio import listening, speech
from converter.audio.engine import Book
from converter.audio.listening import Spot
from converter.audio.pauses import Pause
from converter.books import kept_heard, kept_pauses
from converter.window import listen_dialog
from converter.window.listen_dialog import _Task
from test_app import window  # noqa: F401
from test_engine import TOOLS


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(kept_heard, "folder", tmp_path / "heard")
    monkeypatch.setattr(kept_pauses, "folder", tmp_path / "pauses")
    return tmp_path


def a_book(folder, size=5):
    return Book(folder / "a.m4b", duration=3000, size=size)


def test_what_was_heard_comes_back(folder):
    memory = {"small": {Spot(1.23, 1.5, 15): speech.Heard.of("Chapter 1", [(0.1, 0.4, "Chapter"), (0.5, 0.6, "1")]),
                        Spot(9, 9): speech.Heard("")}, "voiceless": [Pause(3, 7.5)]}
    kept_heard.save(a_book(folder), memory)
    again = {"small": {Spot(9, 9): "newer"}}
    kept_heard.load(a_book(folder), again)
    assert again["small"] == {**memory["small"], Spot(9, 9): "newer"} and again["voiceless"] == [Pause(3, 7.5)]
    assert again["small"][Spot(1.23, 1.5, 15)].words == [(0.1, 0.4, "Chapter"), (0.5, 0.6, "1")]
    other = {}
    kept_heard.load(a_book(folder, size=6), other)
    assert not other


def test_a_broken_file_is_no_problem(folder):
    kept_heard.save(a_book(folder), {"small": {}})
    for file in (folder / "heard").glob("*.json"):
        file.write_text('{"version": 1, "size": 5, "duration": 3000, "heard": {"small": [[1]]}}', encoding="utf-8")
    memory = {}
    kept_heard.load(a_book(folder), memory)
    assert memory == {}


class Engine:
    """Stops after some pieces, as if the computer went off."""
    name, language, together, used_card = "made up", "", 2, None

    def __init__(self, dies_after=None):
        self.asked, self.dies_after = [], dies_after

    def hear(self, book, spots, tools, progress=lambda share: None):
        if self.dies_after is not None and len(self.asked) >= self.dies_after:
            raise KeyboardInterrupt
        self.asked += spots
        return [f"Chapter {round(spot.mark / 300) + 1}. It was dark. And" for spot in spots]


def listen(folder, engine, monkeypatch, jingle=""):
    found = [Pause(n * 300 - 3.12345, n * 300 + 0.00123) for n in range(1, 10)]
    monkeypatch.setattr(listen_dialog.pauses, "everywhere", lambda *_: found)
    monkeypatch.setattr(_Task, "_engine", lambda *_: engine)
    task = _Task(speech.Shelf(folder / "speech"), None, None, None, "", (), "", "pace")
    task.jingle = jingle
    return task.listen(a_book(folder), None, {}, TOOLS, lambda *_: None)


def test_it_goes_on_where_it_stopped(folder, monkeypatch, window):  # noqa: F811
    whole = Engine()
    _, result, _ = listen(folder, whole, monkeypatch)
    for file in (folder / "heard").glob("*"):
        file.unlink()
    (kept,) = (folder / "pauses").glob("*.json")
    kept.unlink()
    first, second = Engine(dies_after=6), Engine()
    with pytest.raises(KeyboardInterrupt):
        listen(folder, first, monkeypatch)
    _, again, _ = listen(folder, second, monkeypatch)
    assert again.chapters == result.chapters and len(again.chapters) == 10
    assert len(first.asked) == 6 and not set(first.asked) & set(second.asked)
    assert len(first.asked) + len(second.asked) == len(whole.asked)


# ---------------------------------------------------------------- a jingle

# Silence, music from 100.8 to 108, silence, and speech at 109. Then speech until 300, music without silence, speech at 306.
VOICELESS = [Pause(100, 109), Pause(300, 306), Pause(500, 503)]
PAUSES = [Pause(100, 100.8), Pause(108, 109), Pause(500, 503)]


@pytest.mark.parametrize("before, new", [(True, {108.75: 100.55, 306: 300}), (False, {100.6: 108.75, 300.2: 305.75})])
def test_before_or_after_the_jingle(before, new):
    starts = [0, *new, 502.75]
    assert listening.at_jingle(starts, VOICELESS, PAUSES, before) == new


def test_a_start_on_the_right_side_stays():
    assert not listening.at_jingle([100.55, 300.1], VOICELESS, PAUSES, True)
    assert not listening.at_jingle([108.75, 305.75, 502.75], VOICELESS, PAUSES, False)


def test_only_the_parts_around_the_chapters_are_read():
    assert listening.around_starts([100, 1000, 1100], 1130) == [(40, 160), (940, 1130)]


def test_the_choice_moves_all_chapters(folder, monkeypatch, window):  # noqa: F811
    asked = []

    def voiceless(book, shelf, tools, progress, parts):
        asked.append(parts)
        return [Pause(n * 300 - 3.12, n * 300 + 8) for n in range(1, 10)]
    monkeypatch.setattr(speech, "voiceless", voiceless)
    _, result, _ = listen(folder, Engine(), monkeypatch, "after")
    assert [start for start, _ in result.chapters][1:] == [n * 300 + 7.75 for n in range(1, 10)] and len(asked) == 1
    assert "9 start after their jingle" in result.note
    monkeypatch.setattr(speech, "voiceless", lambda *_: None)
    _, result, _ = listen(folder, Engine(), monkeypatch, "before")
    assert "needs a model" in result.note and len(result.chapters) == 10
