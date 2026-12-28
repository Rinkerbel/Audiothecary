"""What was heard is kept, and chapters that start before or after a jingle."""

import pytest
from PySide6.QtCore import Qt

from converter.audio import listening, speech
from converter.audio.engine import Book, Cancelled
from converter.audio.listening import Spot
from converter.audio.pauses import Pause
from converter.books import checks, kept_heard, kept_pauses
from converter.window import listen_dialog
from converter.window.check_dialog import CheckDialog
from converter.window.listen_dialog import _Task
from test_app import cell, drop, window  # noqa: F401
from test_engine import TOOLS, cover, m4b  # noqa: F401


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
    name, language, together, used_card, model_of = "made up", "", 2, None, None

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


def test_music_that_ends_the_chapter_before_stays_there():
    """It fades out, then nothing is heard for 4 seconds, and then the chapter begins."""
    assert not listening.at_jingle([119.75], [Pause(100, 120)], [Pause(100, 100.3), Pause(116, 120)], True)
    # The same, but with a jingle of its own after the silence.
    assert listening.at_jingle([119.75], [Pause(100, 120)], [Pause(108, 112), Pause(119, 120)], True) == {119.75: 111.75}


def test_sounds_after_the_start_are_no_jingle_before_it():
    assert not listening.at_jingle([101], [Pause(100, 130)], [Pause(110, 125), Pause(129, 130)], True)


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
    assert "Nine start after their jingle" in result.note
    monkeypatch.setattr(speech, "voiceless", lambda *_: None)
    _, result, _ = listen(folder, Engine(), monkeypatch, "before")
    assert "needs a model" in result.note and len(result.chapters) == 10


# ---------------------------------------------------------------- the language of the book

class Guessing(speech.Local):
    """Takes every fourth piece for another language, as long as nobody says which one it is."""
    asked = []

    def __init__(self, language="", clear=True):
        self.language, self.card, self.used_card, self.clear = language, None, None, clear
        self.name = f"made up {language}"

    def hear(self, book, spots, tools, progress=lambda share: None):
        said = []
        for number, spot in enumerate(spots):
            self.asked.append((self.language, spot))
            heard = speech.Heard(f"Kapitel {round(spot.mark / 300) + 1}. Es war dunkel.")
            if not self.language:
                heard.language = ("nl" if number % 4 == 0 else "de") if self.clear else ("nl", "de", "da")[number % 3]
            said.append(heard)
        return said


def listen_guessing(folder, monkeypatch, clear=True, check=()):
    found = [Pause(n * 300 - 3, n * 300) for n in range(1, 20)]
    monkeypatch.setattr(listen_dialog.pauses, "everywhere", lambda *_: found)
    monkeypatch.setattr(_Task, "_engine", lambda self, book, model, language="": Guessing(language, clear))
    monkeypatch.setattr(Guessing, "asked", [])
    task = _Task(speech.Shelf(folder / "speech"), None, None, None, "", (), "", "pace")
    memory = {}
    _, result, problem = task.listen(Book(folder / "a.m4b", duration=6000, size=5), None, memory, TOOLS, lambda *_: None, check=check)
    assert problem is None
    return result, memory


def test_the_language_is_worked_out_once(folder, monkeypatch, window):  # noqa: F811
    result, memory = listen_guessing(folder, monkeypatch)
    assert memory["language"] == "de" and "The language seems to be German." in result.note and len(result.chapters) == 20
    guessed = [spot for language, spot in Guessing.asked if not language]
    assert len(guessed) == listen_dialog.FOR_LANGUAGE and "made up " not in memory
    again = [spot for language, spot in Guessing.asked if language and spot in guessed]
    assert len(again) == 3                          # only what it took for another language
    listen_guessing(folder, monkeypatch)
    assert not Guessing.asked                       # it is kept, with all that was heard


def test_an_unclear_language_stays_open(folder, monkeypatch, window):  # noqa: F811
    result, memory = listen_guessing(folder, monkeypatch, clear=False)
    assert memory["language"] == "" and "language" not in result.note
    assert len({spot for _, spot in Guessing.asked}) == len(Guessing.asked) and not any(language for language, _ in Guessing.asked)


def test_the_language_while_checking(folder, monkeypatch, window):  # noqa: F811
    chapters = [(n * 300 - 0.25, f"Kapitel {n + 1}") for n in range(1, 8)]
    result, memory = listen_guessing(folder, monkeypatch, check=chapters)
    assert memory["language"] == "de" and not result.doubtful


def test_the_language_that_whisper_writes():
    def heard(language, text="Something was said"):
        one = speech.Heard(text)
        one.language = language
        return one
    assert speech.spoken_language([heard("en")] * 3 + [heard("nl")] * 2) == "en"
    assert speech.spoken_language([heard("en")] * 2) == speech.spoken_language([]) == ""
    assert speech.spoken_language([heard("en", "Hm.")] * 9) == ""


# ---------------------------------------------------------------- the end of the book

def test_a_missed_last_chapter_long_before_the_end():
    """The last chapter begins 25 minutes before the end, after a pause that is shorter than those in the text."""
    chapters = [Pause(n * 1800 - 2, n * 1800) for n in range(1, 6)]
    others = [Pause(at, at + 1.5) for at in range(500, 9000, 97) if at % 1800 > 100]
    last = Pause(10500 - 0.8, 10500)
    pauses = sorted([*chapters, *others, last], key=lambda pause: pause.start)
    names = {pause.mark: f"Chapter {number}." for number, pause in enumerate([*chapters, last], 2)}

    def hear(spots, progress):
        return [names.get(spot.mark, "Chapter 1." if not spot.mark else "He went out, and it was dark.") for spot in spots]
    result = listening.find(pauses, 12000, hear)
    assert [name for _, name in result.chapters] == [f"Chapter {n}" for n in range(1, 8)]


# ---------------------------------------------------------------- stopped halfway

def test_the_chapters_until_it_was_stopped(folder, monkeypatch, window):  # noqa: F811
    memory = {}
    found = [Pause(n * 300 - 3.12345, n * 300 + 0.00123) for n in range(1, 10)]
    monkeypatch.setattr(listen_dialog.pauses, "everywhere", lambda *_: found)
    engine = Engine(dies_after=6)
    monkeypatch.setattr(_Task, "_engine", lambda *_: engine)
    task = _Task(speech.Shelf(folder / "speech"), None, None, None, "", (), "same", "pace")
    assert task.so_far(a_book(folder), None, memory) == (None, None, None)
    with pytest.raises(KeyboardInterrupt):
        task.listen(a_book(folder), None, memory, TOOLS, lambda *_: None)
    asked = len(engine.asked)
    _, result, _ = task.so_far(a_book(folder), None, memory)
    assert 3 < len(result.chapters) <= asked + 1 and len(engine.asked) == asked and all(text for _, text in result.heard)


def test_what_was_heard_of_a_portion_that_is_stopped(folder):
    class Stops:
        name, together, unfinished = "stops", 40, {}

        def hear(self, book, spots, tools, progress):
            self.unfinished = {spots[0]: speech.Heard.of("Chapter 1", [(0, 0.1, "Chapter"), (0.3, 0.4, "1")]), spots[1]: speech.Heard("no times")}
            raise Cancelled
    memory, kept = {}, []
    with pytest.raises(Cancelled):
        speech.Remembering(Stops(), memory, lambda: kept.append(1)).hear(None, [Spot(0, 0), Spot(9, 9), Spot(20, 20)], TOOLS)
    assert list(memory["stops"]) == [Spot(0, 0)] and kept == [1]


def test_a_search_that_is_not_finished_is_remembered(folder, monkeypatch, window):  # noqa: F811
    book = a_book(folder)
    assert kept_heard.stopped(book) is None
    with pytest.raises(KeyboardInterrupt):
        listen(folder, Engine(dies_after=6), monkeypatch)
    kept_heard._searches.clear()        # the app starts again
    assert kept_heard.stopped(book).found is None and "not finished" in str(kept_heard.stopped(book))
    kept_heard.counted(book, 6)
    kept_heard._searches.clear()
    assert kept_heard.stopped(book).found == 6 and "It found 6 chapters" in str(kept_heard.stopped(book))
    assert kept_heard.stopped(a_book(folder, size=6)) is None
    listen(folder, Engine(), monkeypatch)
    kept_heard._searches.clear()
    assert kept_heard.stopped(book) is None


def test_a_search_that_fails_says_how_many_chapters_it_has(folder, monkeypatch, window):  # noqa: F811
    class Fails(Engine):
        def hear(self, *given):
            if len(self.asked) >= 6:
                raise speech.SpeechFailed("The limit is reached.")
            return super().hear(*given)
    _, result, problem = listen(folder, Fails(), monkeypatch)
    assert result is None and "limit" in str(problem) and kept_heard.stopped(a_book(folder)).found > 3


def test_another_model_goes_on(folder, monkeypatch, window):  # noqa: F811
    """With what the first one heard. Once the search is finished, a new one hears everything itself."""
    found = [Pause(n * 300 - 3.12345, n * 300 + 0.00123) for n in range(1, 10)]
    monkeypatch.setattr(listen_dialog.pauses, "everywhere", lambda *_: found)
    monkeypatch.setattr(_Task, "_engine", lambda task, *_: task.model)
    book, known = a_book(folder), []

    def search(engine, goes_on=True):
        task = _Task(speech.Shelf(folder / "speech"), engine, None, None, "", (), "", "pace")
        task.goes_on, task.tell_known = goes_on, lambda spot, _: known.append(spot)
        return task, lambda memory: task.listen(book, None, memory, TOOLS, lambda *_: None)

    def model(name, dies_after=None):
        engine = type(name, (Engine,), {"name": name, "__str__": lambda self: name})(dies_after)
        return engine
    first, second, third = model("first", 4), model("second", 4), model("third")
    with pytest.raises(KeyboardInterrupt):
        search(first)[1]({})
    memory = {}
    task, go = search(second)
    with pytest.raises(KeyboardInterrupt):
        go(memory)
    assert known == first.asked and not set(first.asked) & set(second.asked)
    assert set(memory["second"]) == set(second.asked)       # what the first one heard is not taken for its own
    assert len(task.so_far(book, None, memory)[1].chapters) >= 7
    assert kept_heard.stopped(book).model == "second" and kept_heard.stopped(book).engines == ("first", "second")
    _, result, _ = search(third)[1]({})
    assert len(result.chapters) == 10 and not set(third.asked) & {*first.asked, *second.asked}
    again = model("second")
    search(again)[1]({})
    assert set(first.asked) <= set(again.asked) and not set(second.asked) & set(again.asked)


def test_another_model_can_also_begin_again(folder, monkeypatch, window):  # noqa: F811
    assert kept_heard.begins(a_book(folder), "small", "small en") == ()
    kept_heard.counted(a_book(folder), 5)
    assert kept_heard.begins(a_book(folder), "large", "large en") == ("small en",)
    assert kept_heard.stopped(a_book(folder)).found == 5
    assert kept_heard.begins(a_book(folder), "small", "small en", goes_on=False) == ()
    assert kept_heard.begins(a_book(folder), "small", "small de") == ()      # it took the book for another language


def test_the_list_shows_what_a_stopped_search_found(window, m4b):  # noqa: F811
    drop(window, m4b)
    row, usual = window.rows[0], cell(window, "Chapters").data()
    kept_heard.begins(row.book, "Whisper Small", "small en")
    kept_heard.counted(row.book, 12)
    window.model.refresh()
    assert cell(window, "Chapters").data() == usual         # the chapters that it has count
    assert "It found 12 chapters" in cell(window, "Chapters").data(Qt.ToolTipRole)
    row.book.chapters = []
    window.model.refresh()
    assert cell(window, "Chapters").data() == "12 so far"
    kept_heard.finished(row.book)
    window.model.refresh()
    assert cell(window, "Chapters").data() == "None"


def test_check_books_says_what_is_not_finished(window, m4b, monkeypatch):  # noqa: F811
    drop(window, m4b)
    book, opened = window.rows[0].book, []
    book.chapters, book.duration = [], 9000
    kept_heard.begins(book, "Whisper Small", "small en")
    kept_heard.counted(book, 12)
    (remark,) = [remark for _, remark in checks.check([book]) if remark.kind == "chapters"]
    assert remark.text == "The search with Whisper Small was not finished. It found 12 chapters until then."
    monkeypatch.setattr(window, "find_chapters", lambda: opened.append(window._editable_rows()))

    def use(dialog):
        dialog.table.selectRow([one for _, one in dialog.found].index(remark))
        assert dialog.open.text() == "Go on listening…"
        dialog.open_books()
        dialog.table.selectRow([one for _, one in dialog.found].index(remark))
        dialog.mark_as_fixed()
        assert remark not in [one for _, one in dialog.found]
    monkeypatch.setattr(CheckDialog, "exec", use)
    window.check_books()
    assert opened == [[window.rows[0]]] and kept_heard.stopped(book) is None and cell(window, "Chapters").data() == "None"
    assert any("has no chapters" in one.text for _, one in checks.check([book]))
