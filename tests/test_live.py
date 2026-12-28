"""What the window for listening shows while it works."""

import threading

from converter.audio import listening, speech
from converter.window import live, progress
from converter.window.live import Live
from test_app import wait, window  # noqa: F401
from test_listening import choose, fake, listener, needs_scripts  # noqa: F401


def lines(shown):
    return shown.text.toPlainText().splitlines()


def test_the_numbers_are_measured(window, monkeypatch):  # noqa: F811
    now = [100.0]
    monkeypatch.setattr(live.time, "monotonic", lambda: now[0])
    shown = Live()
    assert "Not known" in str(shown.facts()[0]) and "Measuring" in str(shown.facts()[1]) and lines(shown) == []
    shown.read(3600, 6)
    assert [fact.value for fact in shown.facts()][1:3] == ["600 times", "1 h"]
    now[0] += 50                    # was for something else
    shown.new_step()
    for mark, text in ((0, "Chapter 1. The Hill"), (60, "Then he"), (120, ""), (200, " Chapter 2.\n")):
        now[0] += 0.5
        shown.said(0, "", mark, text, 8, shown.begins_chapter(0, mark, text))
    shown._show()
    _, speed, sound, chapters = shown.facts()
    assert (speed.value, sound.value, sound.more) == ("16 times", "32 s", "in 4 places, 8 words")
    assert chapters.value == "2"
    assert [line.split("  ")[1] for line in lines(shown)] == ["Chapter 1. The Hill", "Then he", "(nothing)", "Chapter 2."]
    shown.end()
    assert not shown.timer.isActive()


def test_the_time_for_everything(window):  # noqa: F811
    class Forecast:
        books, seconds = 3, 1700

        def left(self):
            return self.seconds
    shown, forecast = Live(), Forecast()
    shown.begin(forecast=forecast)
    fact = shown.facts()[0]
    assert (fact.value, fact.more) == ("About 30 min", "for 3 books") and "Done around" in fact.detail
    forecast.seconds = 10
    assert shown.facts()[0].value == "About 30 min"         # it does not jump all the time
    shown.end()
    assert [progress.counted(seconds) for seconds in (0.4, 3, 41, 60, 72, 250, 5700)] == [
        "Almost done", "About 3 s", "About 41 s", "About 1 min", "About 1 min 10 s", "About 4 min 10 s", "About 1 h 35 min"]


def test_the_last_minute_is_counted_down(window, monkeypatch):  # noqa: F811
    now = [100.0]
    monkeypatch.setattr(live.time, "monotonic", lambda: now[0])

    class Forecast:
        books, asked = 1, 0

        def left(self):
            self.asked += 1
            return 150 - now[0] + self.asked % 2 * 3         # it is never quite sure
    shown, seen = Live(), []
    shown.begin(forecast=Forecast())
    for _ in range(45):
        seen.append(int(shown.facts()[0].value.split()[1]))
        now[0] += 1
    shown.end()
    assert all(0 <= one - two <= 2 for one, two in zip(seen, seen[1:])) and len(set(seen)) > 35


def test_the_line_about_the_step_has_no_time_of_its_own(listener, monkeypatch):  # noqa: F811
    now = [100.0]
    monkeypatch.setattr(live.time, "monotonic", lambda: now[0])
    listener.asking, listener.stage_name = False, ""
    monkeypatch.setattr(type(listener.work), "busy", True)
    step = "Looking for the end of the last chapter"
    for share in (0, 0.2, 0.4):
        listener._show_stage(step, share)
        now[0] += 20
    monkeypatch.undo()
    assert listener.note.text() == f"{step}…" and listener.bar.value() == 400


def test_a_very_different_guess_counts_at_once():
    count = progress.Countdown()
    assert count.left(0) is None
    count.tell(50, 0)
    assert count.left(10) == 40
    count.tell(44, 10)
    assert count.left(10) == 41
    count.tell(300, 10)
    assert count.left(10) == 300 and count.left(999) == 0


def test_every_book_has_its_own_chapters(window):  # noqa: F811
    shown = Live()
    for row, name in enumerate(("One", "Two")):
        for number in (1, 2, 3):
            shown.said(row, name, number * 100, f"Chapter {number}.", 8, shown.begins_chapter(row, number * 100, f"Chapter {number}."))
    shown._show()
    assert shown.facts()[3].value == "3" and [lines(shown)[0], lines(shown)[4]] == ["One", "Two"]
    shown.end()


def test_it_counts_the_chapters_like_the_search():
    so_far = listening.SoFar(names=["The Hill", "The Boy", "The Mill"])
    assert [so_far.add(mark, text) for mark, text in ((0, "The Hill. It was"), (90, "And then"), (200, "The Boy. He"),
                                                      (300, "The Mill. A"))] == [True, False, True, True]
    assert so_far.count() == 3


def test_the_window_shows_it_while_it_listens(listener, monkeypatch):  # noqa: F811
    go_on = threading.Event()

    def hear(self, book, spots, tools, progress):
        for spot in spots:
            self.tell_heard(spot, "Chapter 1. The Hill" if not spot.mark else "Then he")
        go_on.wait(20)
        return ["Then he"] * len(spots)
    monkeypatch.setattr(speech.Cloud, "hear", hear)
    choose(listener, "groq")
    listener.key.setText("made-up")
    assert listener.live.isHidden()
    listener.start()
    assert not listener.live.isHidden() and listener.settings.isHidden()
    wait(lambda: listener.live.places)
    listener.live._show()
    assert any("Chapter 1. The Hill" in line for line in lines(listener.live))
    go_on.set()
    wait(lambda: not listener.work.busy)
    assert listener.live.isHidden() and not listener.live.timer.isActive()


@needs_scripts
def test_every_piece_is_told_once(tmp_path, fake):  # noqa: F811
    from test_listening import TOOLS, recording
    book, told = recording(tmp_path / "a.wav", [20, 2, 20]), []
    engine = speech.Local(fake, speech.MODELS[0])
    engine.tell_heard = lambda spot, text: told.append((spot, text.strip()))
    spots = [listening.Spot(at, at) for at in (0, 10, 22)]
    said = engine.hear(book, spots, TOOLS)
    assert told == [(spot, text.strip()) for spot, text in zip(spots, said)]


def test_a_long_list_of_names_does_not_take_long():
    """While the chapters of a book are checked, every piece is compared with all of its names."""
    names = [f"Chapter {number}: The Very Long and Winding Road to the Old Harbour Town" for number in range(1, 80)]
    compared, real = [], listening.SequenceMatcher.ratio
    try:
        listening.SequenceMatcher.ratio = lambda self: compared.append(1) or real(self)
        found = listening.Names(names)
        assert found.find("The old man went to the river and saw a boat. He went home, and it was late in the day") is None
        assert found.find("Chapter 7. The very long and winding road to the old harbour town. He").number == 7
    finally:
        listening.SequenceMatcher.ratio = real
    assert len(compared) < 500


def test_what_was_heard_before_only_counts_as_chapters(window):  # noqa: F811
    shown = Live()
    shown.begin()
    for number in range(1, 5):
        text = f"Chapter {number}."
        shown.said(0, "", number * 100, text, 8, shown.begins_chapter(0, number * 100, text), before=number < 4)
    shown._show()
    assert shown.facts()[3].value == "4" and shown.places == 1 and shown.sound == 8 and len(lines(shown)) == 1
    shown.end()
