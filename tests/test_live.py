"""What the window for listening shows while it works."""

import re
import threading
import time
from dataclasses import replace

import pytest

from PySide6.QtWidgets import QApplication

from converter.audio import listening, room, speech
from converter.audio.pauses import Pause
from converter.books import kept_heard
from converter.window import live, progress
from converter.window.listen_books import ListenToBooks
from converter.window.listen_dialog import ListenDialog
from converter.window.live import Live
from converter.window.scan_bar import ScanBar
from test_app import wait, window  # noqa: F401
from test_listening import TOOLS, choose, fake, listener, needs_scripts  # noqa: F401


def lines(shown):
    return shown.text.toPlainText().splitlines()


def named(shown, name):
    return next(fact for fact in shown.facts() if fact.name == name)


def listed(shown):
    return [" ".join(shown.list.item(row, column).text() for column in (0, 1)).strip() for row in range(shown.list.rowCount())]


def hear(shown, *pieces, book=0):
    for mark, text in pieces:
        shown.said(book, "", mark, text, 8, shown.begins_chapter(book, mark, text))
    shown._show()


def test_the_numbers_are_measured(window, monkeypatch):  # noqa: F811
    now = [100.0]
    monkeypatch.setattr(live.time, "monotonic", lambda: now[0])
    shown = Live()
    assert "Not known" in str(shown.facts()[0]) and lines(shown) == []
    shown.sweep(0, 0.5)
    shown._show()
    assert [fact.name for fact in shown.facts()] == ["Time left", "Processor"]      # nothing about a model that does nothing yet
    shown.plan(0, [0, 60])
    shown._show()
    assert "Measuring" in named(shown, "Speed").value and shown.tiles.count == 6
    now[0] += 50                    # was for something else
    shown.plan(0, [0, 60, 120, 200])
    for mark, text in ((0, "Chapter 1. The Hill"), (60, "Then he"), (120, ""), (200, " Chapter 2.\n")):
        now[0] += 0.5
        shown.said(0, "", mark, text, 8, shown.begins_chapter(0, mark, text))
    shown._show()
    sound, words = named(shown, "Sound"), named(shown, "Words")
    assert (named(shown, "Speed").value, sound.value, sound.detail) == ("16 times", "32 s", "Heard in 4 places")
    assert (words.value, words.detail) == ("8", "About 4 every second") and named(shown, "Chapters").value == "2"
    assert [line.split("  ")[1] for line in lines(shown)] == ["Chapter 1. The Hill", "Then he", "(nothing)", "Chapter 2."]
    shown.end()
    assert not shown.timer.isActive()


def test_the_time_for_everything(window):  # noqa: F811
    class Forecast:
        books, seconds, turns = 3, 1700, 0

        def left(self):
            return self.seconds
    shown, forecast = Live(), Forecast()
    shown.begin(forecast=forecast)
    fact = shown.facts()[0]
    assert fact.value == "About 28 min 20 s" and fact.detail.startswith("3 books, done around")
    assert "estimate" in fact.tip
    forecast.seconds = 10
    assert shown.facts()[0].value.startswith("About 28 min")      # it does not jump all the time
    shown.end()
    assert [progress.counted(seconds) for seconds in (0.4, 3, 41, 60, 72, 250, 5700)] == [
        "Almost done", "About 3 s", "About 41 s", "About 1 min", "About 1 min 12 s", "About 4 min 10 s", "About 1 h 35 min"]
    assert progress.counted(5707) == "About 1 h 35 min 7 s"


def test_every_second_is_counted_down(window, monkeypatch):  # noqa: F811
    now = [100.0]
    monkeypatch.setattr(live.time, "monotonic", lambda: now[0])

    class Forecast:
        books, asked, turns = 1, 0, 0

        def left(self):
            self.asked += 1
            return 150 - now[0] + self.asked % 2 * 3         # it is never quite sure
    shown, seen = Live(), []
    shown.begin(forecast=Forecast())
    for _ in range(45):
        minutes, seconds = re.fullmatch(r"About (?:(\d+) min ?)?(?:(\d+) s)?", shown.facts()[0].value).groups()
        seen.append(60 * int(minutes or 0) + int(seconds or 0))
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


def seconds_shown(guesses):
    """What a Countdown says every second, with a guess every two seconds."""
    count, shown = progress.Countdown(), []
    for number, guess in enumerate(guesses):
        count.tell(guess, 2 * number)
        shown += [count.left(2 * number), count.left(2 * number + 1)]
    return shown


def test_the_time_left_counts_from_the_first_guess():
    count = progress.Countdown()
    assert count.left(0) is None
    count.tell(50, 0)
    assert count.left(10) == 40 and count.left(999) == 0


@pytest.mark.parametrize("wrong", [10, 1500])
def test_a_short_peak_in_the_guesses_is_not_seen(wrong):
    guesses = [300 - 2 * number for number in range(40)]
    guesses[15:17] = wrong, wrong
    assert seconds_shown(guesses) == pytest.approx([300 - second for second in range(80)])


@pytest.mark.parametrize("before, after", [(60, 240), (600, 1500), (1500, 600), (3600, 7200)])
def test_a_guess_that_stays_different_is_reached_without_a_jump(before, after):
    shown = seconds_shown([before - 2 * number for number in range(10)] + [after - 2 * number for number in range(75)])
    steps = [new - old + 1 for old, new in zip(shown, shown[1:])]       # 0 if it only counts down
    way = after - before + 20
    assert all(-0.01 <= step / way <= 0.13 for step in steps)
    moves = [abs(step) for step in steps[19:]]         # slowly at first and at the end, and quickest in between
    quickest = moves.index(max(moves))
    assert quickest > 5 and moves[0] < 0.3 * max(moves) and moves[-1] < 0.3 * max(moves)
    assert shown[-1] == pytest.approx(after - 149, rel=0.05)


@pytest.mark.parametrize("before, after", [(5, 400), (5, 40), (300, 10)])
def test_other_work_is_shown_right_away(before, after):
    count = progress.Countdown()
    for number in range(5):
        count.tell(before, 2 * number)
    count.tell(after, 10, 1)
    assert count.left(12) == pytest.approx(after - 2, abs=5)
    for number in range(1, 5):
        count.tell(after - 2 * number, 10 + 2 * number, 1)
        assert count.left(11 + 2 * number) == pytest.approx(after - 1 - 2 * number, abs=3)


def test_every_book_has_its_own_chapters(window):  # noqa: F811
    shown = Live()
    for row, name in enumerate(("One", "Two")):
        for number in (1, 2, 3):
            shown.said(row, name, number * 100, f"Chapter {number}.", 8, shown.begins_chapter(row, number * 100, f"Chapter {number}."))
    shown._show()
    assert named(shown, "Chapters").value == "3" and [lines(shown)[0], lines(shown)[4]] == ["One", "Two"]
    shown.end()


def test_it_counts_the_chapters_like_the_search():
    so_far = listening.SoFar(names=["The Hill", "The Boy", "The Mill"])
    assert [so_far.add(mark, text) for mark, text in ((0, "The Hill. It was"), (90, "And then"), (200, "The Boy. He"),
                                                      (300, "The Mill. A"))] == [True, False, True, True]
    assert so_far.found() == ([(0, "The Hill"), (200, "The Boy"), (300, "The Mill")], [])


def test_the_list_knows_a_title_that_only_a_silence_ends(listener, monkeypatch):  # noqa: F811
    """As at the end of the search. The model wrote the title and the story as one sentence."""
    text, go_on = "chapter one the rabbit sends in a little bill it was the white rabbit", threading.Event()
    words = [(at, at + 0.2, word) for at, word in zip((0.5, 0.8, 1.2, 1.5, 1.8, 2.1, 2.4, 2.7, 3, 6, 6.3, 6.6, 6.9, 7.2), text.split())]

    def hear(self, book, spots, tools, progress):
        for spot in spots:
            self.tell_heard(spot, speech.Heard.of(text, words) if not spot.mark else "Then he")
        go_on.wait(20)
        return ["Then he"] * len(spots)
    monkeypatch.setattr(speech.Cloud, "hear", hear)
    monkeypatch.setattr("converter.window.listen_dialog.kept_pauses.load", lambda book: [Pause(3.3, 5.9), Pause(20, 22)])
    choose(listener, "groq")
    listener.key.setText("made-up")
    listener.start()
    wait(lambda: listener.live.places)
    listener.live._show()
    assert listed(listener.live) == ["0:00:00 Chapter 1: The Rabbit Sends in a Little Bill"]
    go_on.set()
    wait(lambda: not listener.work.busy)


def test_a_longer_text_does_not_move_what_is_below(window):  # noqa: F811
    shown = Live()
    shown.show()
    tiles, places = shown.tiles, set()
    for facts in ("They appear below", "12,345 between the others that are not heard yet"), ("Short", "Short"):
        for detail in facts:
            shown.tiles.show_facts([replace(fact, detail=detail) for fact in shown.facts()] * 3)
            shown.resize(560, 500)
            QApplication.processEvents()
            places.add(shown.bar.y())
    assert len(places) == 1 and tiles.tiles[0].detail.text() == "Short"
    shown.end()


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
    wait(lambda: not listener.live.isHidden())
    assert listener.settings.isHidden()
    wait(lambda: listener.live.places)
    listener.live._show()
    assert listener.live.bar.duration == listener.book.duration and 0 in listener.live.bar.places
    assert named(listener.live, "Cost").value.startswith("$")
    assert any("Chapter 1. The Hill" in line for line in lines(listener.live))
    go_on.set()
    wait(lambda: not listener.work.busy)
    assert listener.live.isHidden() and not listener.live.timer.isActive()


@needs_scripts
def test_every_piece_is_told_once(tmp_path, fake):  # noqa: F811
    from test_listening import recording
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
    assert named(shown, "Sound").detail == "Heard in 1 place, and 3 before" and len(shown.bar.places) == 4
    assert named(shown, "Chapters").value == "4" and shown.places == 1 and shown.sound == 8 and len(lines(shown)) == 1
    shown.end()


def test_the_chapters_have_a_list_of_their_own(window):  # noqa: F811
    shown = Live()
    shown.begin(lengths=[1000])
    hear(shown, (100, "Chapter 1. The Hill. He went"), (300, "chapter 2. the boy. He went"), (900, "Chapter 5. The Mill. He went"), (350, "He went"))
    assert listed(shown) == ["0:01:40 Chapter 1: The Hill", "0:05:00 Chapter 2: The Boy", "Chapters 3 and 4 not heard yet",
                             "0:15:00 Chapter 5: The Mill"]
    assert "2 not heard yet" == named(shown, "Chapters").detail
    assert shown.bar.sure == [(100, 300)] and [start for start, _ in shown.bar.chapters] == [100, 300, 900]
    hear(shown, (500, "Chapter 3. The Sea. He went"), (700, "Chapter 4. The End of It. He went"))
    assert len(listed(shown)) == 5 and shown.bar.sure == [(100, 300), (300, 500), (500, 700), (700, 900)]
    assert "about 3 min long" in named(shown, "Chapters").detail
    shown.end()


def test_a_list_of_titles_is_there_from_the_start(window):  # noqa: F811
    shown = Live()
    shown.begin(names=["Opening Credits", "The Hill", "The Boy", "The Mill", "The Sea"], lengths=[1000])
    shown.plan(0, [100, 500, 900])
    assert shown.about_list.text() == "Titles to find"
    assert listed(shown) == ["– Opening Credits", "– The Hill", "– The Boy", "– The Mill", "– The Sea"]
    wide = shown.list.columnWidth(0)
    hear(shown, (500, "The Mill. A"))
    assert shown.list.columnWidth(0) == wide >= shown.list.sizeHintForColumn(0)      # so nothing moves
    assert listed(shown)[3] == "0:08:20 The Mill" and shown.list.item(3, 1).font().bold()
    hear(shown, (100, "The Hill. It was"), (900, "The Sea. He"))
    assert listed(shown) == ["– Opening Credits", "0:01:40 The Hill", "– The Boy", "0:08:20 The Mill", "0:15:00 The Sea"]
    fact = named(shown, "Chapters")         # nobody announces the credits, so they are not missing
    assert (fact.value, fact.more, fact.detail) == ("3", "of 4 heard", "All are listed below")
    assert shown.bar.sure == [(500, 900)] and [start for start, _ in shown.bar.chapters] == [100, 500, 900]
    shown.end()


def test_a_list_of_another_book_makes_place_for_what_is_heard(window):  # noqa: F811
    shown = Live()
    shown.begin(names=["Chapter 11: The Hill", "Chapter 12: The Boy", "Chapter 13: The Mill"], lengths=[1000])
    hear(shown, *((number * 100, f"Chapter {number}. He went") for number in (1, 2, 3)))
    assert shown.about_list.text() == "Chapters found"
    assert listed(shown) == ["0:01:40 Chapter 1", "0:03:20 Chapter 2", "0:05:00 Chapter 3"]
    shown.end()


BOOK = [(0, "Opening Credits"), (100, "Chapter 1: The Hill"), (300, "Chapter 2: The Boy"), (500, "Chapter 3: The Mill"), (700, "Chapter 4: The Sea")]


def signs(shown):
    """What the sign beside each chapter says, if it has one."""
    row = {shown._list_icon(kind).cacheKey(): kind for kind in (True, False)}
    return [row.get(shown.list.item(row_, 0).icon().cacheKey()) for row_ in range(shown.list.rowCount())]


def test_the_chapters_of_the_book_are_there_while_they_are_checked(window):  # noqa: F811
    shown = Live()
    shown.begin(lengths=[1000], checked={0: BOOK})
    shown.plan(0, [100, 300, 500, 700])
    assert shown.about_list.text() == "Chapters to check"
    assert listed(shown)[1] == "0:01:40 Chapter 1: The Hill" and signs(shown) == [None] * 5
    assert [start for start, _ in shown.bar.waiting] == [0, 100, 300, 500, 700] and shown.bar.chapters == []
    hear(shown, (100, "Chapter 1. The Hill. He"), (300, "and then he went"))
    assert signs(shown) == [None, True, False, None, None] and shown.bar.chapters == [(100, "Chapter 1: The Hill")]
    hear(shown, (330, "Chapter 2. The Boy. He"), (320, "Chapter 2. The Boy. He"), (500, "Chapter 3. The Mill. He"), (650, "Chapter 9. He"))
    assert signs(shown) == [None, True, True, True, None] and shown.list.columnWidth(0) >= shown.list.sizeHintForColumn(0)
    assert listed(shown)[2] == "0:05:20 Chapter 2: The Boy" and shown.list.item(2, 0).font().bold()
    assert "0:05:00" in shown.list.item(2, 0).toolTip() and shown.bar.sure == [(100, 320), (320, 500)]
    fact = named(shown, "Chapters")
    assert (fact.value, fact.more, fact.detail) == ("3", "of 4 heard", "1 moved")
    shown.end()


def test_the_titles_of_the_book_make_place_for_those_that_are_heard(window):  # noqa: F811
    shown = Live()
    shown.begin(lengths=[1000], checked={0: [(0, "Track 1"), (300, "Track 2"), (600, "The Mill"), (800, "Track 4")]}, only_names=True)
    shown.plan(0, [0, 300, 600])
    assert shown.about_list.text() == "Titles of the chapters" and listed(shown)[0] == "0:00:00 Track 1"
    hear(shown, (0, "Chapter 1. The Hill. He went"), (300, "Chapter 2. The Boy. He went"), (600, "and then he went to the other side of it"))
    assert listed(shown) == ["0:00:00 Chapter 1: The Hill", "0:05:00 Chapter 2: The Boy", "0:10:00 The Mill", "0:13:20 Track 4"]
    assert signs(shown) == [True, True, False, None] and "Track 1" in shown.list.item(0, 1).toolTip()
    assert named(shown, "Chapters").detail == "2 renamed, 1 without a title"
    shown.end()


def test_a_number_that_is_written_in_another_way_is_no_other_title(window):  # noqa: F811
    shown = Live()
    shown.begin(lengths=[1000], checked={0: [(0, "Chapter One"), (300, "Chapter Two"), (600, "Chapter Three")]}, only_names=True)
    hear(shown, (0, "Chapter 1. He went"), (300, "Chapter 2. He went"))
    assert listed(shown)[:2] == ["0:00:00 Chapter One", "0:05:00 Chapter Two"] and signs(shown) == [True, True, None]
    assert not any(one.renamed for one in shown.known)
    shown.end()


def test_every_book_shows_what_is_known_about_it(window):  # noqa: F811
    shown = Live()
    shown.begin(lengths=[1000, 1000], checked={1: BOOK})
    hear(shown, (100, "Chapter 1. The Hill. He went"))
    assert shown.about_list.text() == "Chapters found" and len(listed(shown)) == 1
    shown.plan(1, [100])
    assert shown.about_list.text() == "Chapters to check" and len(listed(shown)) == 5
    shown.end()


@pytest.mark.parametrize("only_names", [False, True])
def test_the_known_chapters_end_as_the_search_does(only_names):
    """What is shown while it listens must be what comes out in the end."""
    texts = {100: "Chapter 1. The Hill. He", 300: "and then he went on with it", 318: "Chapter 2. The Boy. He", 500: "Chapter 3. The Mill. He",
             700: "Chapter 4. The Lake. He"}
    pauses = [Pause(mark - 2, mark) for mark in texts]
    marks = {pause.mark: text for pause, text in zip(pauses, texts.values())}
    book = [(0, BOOK[0][1]), *((pauses[place].mark, name) for place, (_, name) in zip((0, 1, 3, 4), BOOK[1:]))]
    so_far = listening.CheckedSoFar(book, 1000, only_names=only_names)

    def hear(spots, progress):
        said = [marks.get(spot.mark, "") for spot in spots]
        for spot, text in zip(spots, said):
            so_far.add(spot.mark, listening.with_silences(spot, text, pauses))
        return said
    result = (listening.names_at if only_names else listening.check)(pauses, 1000, book, hear)
    assert [(one.start, one.name) for one in so_far.known()] == (result.chapters or book)
    assert [one.start for one in so_far.known() if one.heard] == result.right


@pytest.mark.parametrize("names", [(), ("The Hill", "The Boy", "The Mill", "The Lake", "The Road")])
def test_a_chapter_without_a_pause_has_the_same_time_as_in_the_end(names):
    """The search through a whole stretch hears it in long pieces that begin anywhere, and then in short ones."""
    titles, at, words, pauses, starts = ("The Hill", "The Boy", "The Mill", "The Lake", "The Road"), 0, [], [], []
    for number, title in enumerate(titles, 1):
        if number == 3:
            at += 9         # music
        else:
            pauses.append(Pause(at, at + 2))
            at += 2
        starts.append(at)
        for text, silence in ((f"Chapter {number}.", 0.1), (f"{title}.", 1.5), *[("He went on and on with it.", 0.5)] * 40):
            for word in text.split():
                words.append((at, at + 0.3, word))
                at += 0.4
            pauses.append(Pause(at, at + silence))
            at += silence
        pauses.pop()
    so_far = listening.SoFar(names=names)

    def hear(spots, progress):
        said = []
        for spot in spots:
            some = [(begin - spot.listen, end - spot.listen, word) for begin, end, word in words
                    if spot.listen <= begin and end <= spot.listen + spot.length]
            said.append(speech.Heard.of(" ".join(word for *_, word in some), some))
            so_far.add(spot.mark, listening.with_silences(spot, said[-1], pauses), spot.length if listening.searched(spot) else 0)
        return said
    result = listening.find(pauses, at, hear, names=names, thorough=listening.Thorough(hear))
    known = so_far.known()
    shown = [one.start for one in known] if known else [start for start, _ in so_far.found()[0]]
    assert shown == [start for start, _ in result.chapters]
    assert abs(shown[2] - starts[2]) < listening.CLIP


def test_what_arrives_late_about_an_earlier_book(window):  # noqa: F811
    shown = Live()
    shown.begin(lengths=[1000, 2000])
    hear(shown, (100, "Chapter 1. The Hill. He went"))
    shown.plan(1, [0, 50])
    assert shown.bar.duration == 2000 and listed(shown) == []
    hear(shown, (300, "Chapter 2. The Boy. He went"))
    assert shown.bar.places == {} and shown.bar.duration == 2000
    shown.end()


def test_pieces_that_overlap_are_one_stretch(window):  # noqa: F811
    bar = ScanBar()
    bar.resize(620, bar.height())
    bar.begin(6000)             # ten seconds for every pixel
    for mark, length in ((3024, 28), (3000, 28), (3048, 28), (1000, 8)):
        bar.heard(mark, length)
    (alone, after), (left, right) = bar.stretches()
    assert after - alone == pytest.approx(1.2, abs=0.2) and left == bar.x(3000) - 0.5 and right == bar.x(3076)
    bar.end()


def test_the_bar_goes_to_where_it_listens(window):  # noqa: F811
    bar = ScanBar()
    bar.resize(620, bar.height())
    bar.begin(1000)
    bar.sweep(0.25)
    assert bar.head.now == 250
    bar.plan([100, 400, 900])
    assert bar.head.now == 100 and bar.swept is None        # it is hidden, so it does not glide
    bar.heard(100, 8)
    assert bar.head.now == 400 and bar.planned == [400, 900]
    bar.heard(600, 8, now=False)
    assert bar.head.now == 400
    bar.show_chapters([(100, "Chapter 1: The  Hill")], [])
    assert bar.about(bar.x(103)) == (100, "Chapter 1: The Hill")
    assert bar.about(bar.x(601))[1] == bar.about(bar.x(800))[1] == ""       # only chapters, and not what was heard
    bar.grab()
    bar.end()
    assert not bar.breath.isActive() and not bar.rings.isActive()


def test_what_a_site_costs(window):  # noqa: F811
    shown = Live()
    shown.begin(cost=lambda places: places * 0.01)
    hear(shown, (100, "He went"), (300, "He went"))
    assert (named(shown, "Cost").value, named(shown, "Cost").detail) == ("$0.020", "2 requests sent")
    shown.begin(cost=lambda places: None)
    shown.plan(0, [100])
    assert named(shown, "Cost").value == "Not known"
    shown.begin(cost=lambda places: 0)
    shown.plan(0, [100])
    assert named(shown, "Cost").value == "Free"
    shown.end()


def test_how_busy_the_computer_is(window, monkeypatch):  # noqa: F811
    first = room.processor_time()
    assert first is None or 0 <= first[0] <= first[1]
    now, times = [100.0], [(10, 100)]
    monkeypatch.setattr(live.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(room, "processor_time", lambda: times[0])
    shown = Live()
    shown.begin()
    assert named(shown, "Processor").value == "Measuring…"
    now[0], times[0] = 103.0, (40, 140)
    shown._show()
    assert named(shown, "Processor").value == "75%"
    shown.end()


def test_how_busy_a_graphics_card_is():
    said = "NVIDIA GeForce RTX 3050, 7, 4096, 4000\nNVIDIA GeForce RTX 4090, 93, 24564, 20000\n"
    use = room.use_of(said, "NVIDIA GeForce RTX 4090")
    assert use.share == 0.93 and use.memory == room.Room(24564 << 20, 20000 << 20)
    assert room.use_of("NVIDIA GeForce RTX 4090, [N/A], 24564, 20000", "NVIDIA GeForce RTX 4090") is None and room.use_of("", "A") is None


def test_nothing_is_shown_if_everything_was_heard_before(listener, monkeypatch):  # noqa: F811
    """With a job that takes longer than the window waits, because working it out can take a while for a long book."""
    choose(listener, "groq")
    listener.key.setText("made-up")
    listener.start()
    wait(lambda: not listener.work.busy)
    seen, real = [], listening.find
    monkeypatch.setattr(listening, "find", lambda *given, **more: (time.sleep(0.5), real(*given, **more))[1])
    for dialog in (ListenDialog(listener.book, TOOLS, listener.pauses, listener.memory), ListenToBooks([listener.book] * 2, TOOLS)):
        choose(dialog, "groq")
        dialog.key.setText("made-up")
        dialog.known = dict.fromkeys(range(2), listener.pauses)
        dialog.heard_of = {row: listener.memory for row in range(2)}
        dialog.show()
        dialog.start()
        wait(lambda: seen.append(dialog.live.isHidden()) or not dialog.work.busy)
        dialog.hide()
    assert seen and all(seen)


def test_the_live_view_grows_with_the_window(listener, monkeypatch):  # noqa: F811
    monkeypatch.setattr(speech.Cloud, "hear", lambda self, book, spots, tools, progress: (tools.go_on(), time.sleep(0.5)) and [""] * len(spots))
    dialog = ListenToBooks([listener.book] * 12, TOOLS)
    choose(dialog, "groq")
    dialog.key.setText("made-up")
    dialog.show()
    dialog.start()
    wait(lambda: not dialog.live.isHidden())
    table, shown = dialog.table.height(), dialog.live.height()
    dialog.resize(dialog.width(), dialog.height() + 200)
    QApplication.processEvents()
    assert abs(dialog.table.height() - table) < 5 and dialog.live.height() > shown + 190
    dialog.parts.setSizes([table + 60, dialog.live.height() - 60])
    assert dialog.table.height() > table + 50
    dialog.reject()
    wait(lambda: not dialog.looking_back.busy)
    dialog.hide()


def test_the_window_stays_the_same_if_there_is_nothing_left_to_hear(listener, tmp_path, monkeypatch):  # noqa: F811
    """A search is written down as not finished while it runs, and the settings say so for the next one."""
    monkeypatch.setattr(kept_heard, "folder", tmp_path / "heard")
    choose(listener, "groq")
    listener.key.setText("made-up")
    listener.start()
    wait(lambda: not listener.work.busy)
    go_on, real = threading.Event(), listening.find
    monkeypatch.setattr(listening, "find", lambda *given, **more: go_on.wait(20) and real(*given, **more))
    dialog = ListenDialog(listener.book, TOOLS, listener.pauses, listener.memory)
    choose(dialog, "groq")
    dialog.key.setText("made-up")
    dialog.show()
    QApplication.processEvents()
    size, texts = dialog.size(), (dialog.go.text(), dialog.told())
    dialog.start()
    wait(lambda: not dialog.settings.isEnabled())       # it takes long, so nothing can be chosen
    assert (dialog.size(), (dialog.go.text(), dialog.told())) == (size, texts) and dialog.live.isHidden()
    assert dialog.about_stopped.isHidden() and not kept_heard.stopped(listener.book) and dialog.cancel.text() == "Stop"
    dialog.reject()
    assert not dialog._goes_on()        # there is nothing to go on with
    go_on.set()
    wait(lambda: not dialog.looking_back.busy)
    dialog.hide()


def test_a_gap_without_words_is_only_heard_once(listener, tmp_path, monkeypatch):  # noqa: F811
    """Otherwise every search for chapters would listen there again, and never be known from the start."""
    monkeypatch.setattr(kept_heard, "folder", tmp_path / "heard")
    asked, steps = [], []

    def hear(self, book, spots, tools, progress):
        asked.extend(spots)
        progress(1)
        # Words only at the start of a piece, and one in what is left.
        return [speech.Heard.of("Chapter 1.", [(0.5, 0.8, "Chapter"), (0.9, 1.2, "1.")]) if spot.listen == 0 and spot.length == 30 else
                speech.Heard.of("Yeah.", [(1, 1.4, "Yeah.")]) for spot in spots]
    monkeypatch.setattr(speech.Cloud, "hear", hear)
    monkeypatch.setattr(listening, "find", lambda pauses, duration, hear, progress, *_, **more: (
        hear([listening.Spot(0, 0, 30)], lambda share: progress("Listening longer for the titles", share)), listening.Result([], {}, [], ""))[1])
    choose(listener, "groq")
    listener.key.setText("made-up")
    task = listener._task()
    for memory in ({}, {}):         # the second one only has what was kept
        found, _, problem = task.listen(listener.book, None, memory, TOOLS, lambda text, share: steps.append(text))
        assert found and not problem
    assert len(asked) > 1 and len(asked) == len(set(asked)) and asked[0].length == 30
    assert any("left out" in step for step in steps)
    before = len(asked)
    task.only_known = True
    task.listen(listener.book, found, {}, TOOLS, lambda *_: None)
    assert len(asked) == before


def test_it_only_gets_another_size_with_everything_in_its_place(listener):  # noqa: F811
    """What is drawn during a change of size stays on the screen as long as the computer is busy."""
    seen, resized = [], listener.resizeEvent

    def look(event):
        resized(event)
        seen.append((listener.layout().isEnabled(), listener.live.width() > listener.width() - 40 or listener.live.isHidden()))
    listener.resizeEvent = look
    listener.show()
    QApplication.processEvents()
    seen.clear()
    go_on, painted = threading.Event(), []

    def job(stopped, _):
        listener.stage.emit("Listening", 0.3, 0)
        go_on.wait(20)
    listener.paintEvent = lambda event: painted.append(listener.size())
    refresh = listener._refresh
    listener._refresh = lambda: (refresh(), painted and seen.append((painted[-1] == listener.size(), True)))
    listener._begin(job, lambda *_: listener._refresh())
    wait(lambda: not listener.live.isHidden())
    assert len(seen) == 2 and all(map(all, seen))       # one change of size, and what was painted after it
    assert painted[-1] == listener.size() and listener.bar.value() == 300
    go_on.set()
    wait(lambda: not listener.work.busy)
    assert all(map(all, seen)) and painted[-1] == listener.size()
    listener.hide()


@needs_scripts
def test_the_bar_also_moves_while_the_pieces_are_cut(listener, tmp_path, fake):  # noqa: F811
    """Otherwise it would stand still between two rounds. How quick the model is does not count that."""
    task, seen, told = listener._new_task(None), [], []
    task.forecast.progress = told.append
    engine = speech.Local(fake, speech.MODELS[0])
    task._hear(engine, listener.book, [listening.Spot(at, at) for at in (0, 22, 43, 65)], TOOLS, seen.append)
    assert seen == sorted(seen) and seen[-1] == 1 and told[-1] == 1
    assert seen[:4] == pytest.approx([0.025, 0.05, 0.075, 0.1]) and len(told) == len(seen) - 4
