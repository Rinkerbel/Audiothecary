"""Tests for finding pauses, moving chapters to them, changing many names and reading chapters from files."""

import json
import random
import wave
import zipfile
from array import array

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from converter.audio import chapter_fit, chapter_import, chapter_words, pauses
from converter.audio.chapter_compare import differences
from converter.audio.chapter_names import (
    NUMBERS, Unusable, change_case, chapters_in, cut, move, number_all, number_style, replace_text, roman, shift_numbers, words,
    write_numbers,
)
from converter.audio.engine import Book
from converter.books import kept_pauses
from converter.window import chapter_editor
from converter.window.chapter_editor import LOCK, NAME, START, ChapterEditor, NamesDialog
from converter.window.names_dialog import ChangeNames
from test_app import wait, window  # noqa: F401
from test_engine import TOOLS

RATE = 8000


def recording(path, stretches, hiss=30):
    """A .wav file that is loud and quiet in turn, for so many seconds each. Gives a Book of it."""
    luck, sound = random.Random(1), array("h")
    loud = array("h", (luck.randint(-9000, 9000) for _ in range(RATE)))
    quiet = array("h", (luck.randint(-hiss, hiss) for _ in range(RATE)))
    for number, seconds in enumerate(stretches):
        source, count = quiet if number % 2 else loud, round(seconds * RATE)
        sound.extend((source * (count // RATE + 1))[:count])
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, RATE, 0, "NONE", ""))
        file.writeframes(sound.tobytes())
    return Book(path, duration=len(sound) / RATE, sample_rate=RATE)


def reading(path, chapters=8, hiss=30, seed=3):
    """A book with short pauses between sentences and long ones between chapters. Gives where those begin."""
    luck, stretches, starts, now = random.Random(seed), [], [0.0], 0
    for chapter in range(chapters):
        for sentence in range(luck.randint(8, 24)):
            stretches += [luck.uniform(2, 7), luck.uniform(0.45, 0.95)]
        stretches[-1] = luck.uniform(2.2, 3)
        now = sum(stretches)
        starts.append(now - pauses.BEFORE_SPEECH)
    return recording(path, stretches, hiss), starts[:-1]


# ---------------------------------------------------------------- pauses

@pytest.mark.parametrize("hiss", [0, 30, 900])
def test_pauses(tmp_path, hiss):
    """Also on a tape that hisses in its pauses."""
    book = recording(tmp_path / "a.wav", [5, 1, 4, 0.2, 3, 2, 5], hiss)
    found = pauses.everywhere(book, TOOLS)
    assert [(p.start, p.length) for p in found] == [
        (pytest.approx(5, abs=0.06), pytest.approx(1, abs=0.1)),
        (pytest.approx(13.2, abs=0.06), pytest.approx(2, abs=0.1))]
    assert found[1].mark == pytest.approx(14.95, abs=0.06)
    assert pauses.around(book, 14, TOOLS, 5)[-1].start == pytest.approx(13.2, abs=0.06)


def test_music_that_fades_is_no_pause():
    """Speech, a pause of 1 second, speech, 3 seconds of silence, and music that fades in for 4 seconds and out for 6."""
    any_of = random.Random(1)

    def level(loud):
        return max(0, loud + any_of.gauss(0, loud * 0.3))

    def speech(seconds):
        return [level(200 if n % 17 == 0 else 600) for n in range(seconds * 50)]

    def silence(seconds):
        return [level(12) for _ in range(seconds * 50)]

    def fading(seconds):
        return [level(12 + 500 * (n / seconds / 50) ** 2) for n in range(seconds * 50)]
    found = pauses.in_levels([*speech(60), *silence(1), *speech(60), *silence(3), *fading(4), *(level(500) for _ in range(1000)),
                              *reversed(fading(6)), *silence(4), *speech(30)])
    assert [(pause.start, pause.end) for pause in found] == [
        (pytest.approx(60, abs=0.1), pytest.approx(61, abs=0.1)), (pytest.approx(121, abs=0.1), pytest.approx(124.5, abs=0.7)),
        (pytest.approx(153.5, abs=0.8), pytest.approx(158, abs=0.1))]


def test_a_pause_stays_long_enough_for_a_chapter():
    fades = [12.0] * 15 + [12 + 2 * n for n in range(100)]                 # only a third of a second of it is really quiet
    assert pauses._without_fading(fades, 0, 115, 100, 0.4) == (0, 115)
    breath = [12.0] * 100 + [60.0] * 40
    assert pauses._without_fading(breath, 0, 140, 100, 0.4) == (0, 140)
    music = [12.0] * 100 + [60.0] * 80
    assert pauses._without_fading(music, 0, 180, 100, 0.4)[1] == pytest.approx(100, abs=6)


def test_pause_over_the_edge_of_a_piece(tmp_path, monkeypatch):
    monkeypatch.setattr(pauses, "PIECE", 10)
    shares = []
    found = pauses.everywhere(recording(tmp_path / "a.wav", [9, 2, 14]), TOOLS, shares.append)
    assert len(found) == 1 and found[0].length == pytest.approx(2, abs=0.1) and shares[-1] == 1


def test_book_of_several_files(tmp_path):
    files = [recording(tmp_path / "1.wav", [4, 1, 3]), recording(tmp_path / "2.wav", [2, 1.5, 4])]
    book = Book(tmp_path / "both", duration=15.5, files=files)
    assert [round(p.start) for p in pauses.everywhere(book, TOOLS)] == [4, 10]
    assert len(pauses.sound(book, 7, 9, TOOLS)) == pytest.approx(2 * pauses.RATE, abs=4)
    with wave.open(__import__("io").BytesIO(pauses.clip(book, 7, 9, TOOLS))) as file:
        assert file.getnframes() / file.getframerate() == pytest.approx(2, abs=0.01)


# ---------------------------------------------------------------- moving chapters to them

def test_fit(tmp_path):
    book, true = reading(tmp_path / "a.wav")
    found = pauses.everywhere(book, TOOLS)
    # Theirs has a longer introduction, and an advertisement in the middle.
    theirs = [0, *(start + (6 if n < 4 else 17) for n, start in enumerate(true[1:]))]
    result = chapter_fit.fit(theirs, found, book.duration)
    assert result.fits and result.starts == pytest.approx(true, abs=0.1) and not any(result.doubtful)
    # The same if they are only estimates, and with a chapter that is known.
    share = book.duration / (book.duration + 17)
    estimated = [start * share for start in theirs]
    assert chapter_fit.fit(estimated, found, book.duration, {3: true[3]}, [theirs]).starts == \
        pytest.approx(true, abs=0.1)


@pytest.mark.parametrize("seed", range(4, 9))
def test_another_reading_does_not_fit(tmp_path, seed):
    book, _ = reading(tmp_path / "a.wav")
    other, starts = reading(tmp_path / "b.wav", seed=seed)
    found = pauses.everywhere(book, TOOLS)
    assert not chapter_fit.fit([s * book.duration / other.duration for s in starts], found, book.duration).fits


# ---------------------------------------------------------------- the editor

@pytest.fixture
def editor(window, tmp_path):  # noqa: F811
    book, true = reading(tmp_path / "a.wav")
    book.chapters = [(0, "Chapter 1"), *((start + 3, f"Name {n}") for n, start in enumerate(true[1:], 2))]
    book.file_chapters = list(book.chapters)
    editor = ChapterEditor(book, TOOLS)
    editor.true = true
    yield editor
    editor.stop()


def ready(editor):
    wait(lambda: not editor.work.busy, 20)


def test_snap_and_nudge(editor):
    row = editor.table.selectRow
    assert not editor.snap_button.isEnabled()
    row(0)
    assert editor.play_button.isEnabled() and not editor.snap_button.isEnabled()
    row(2)
    editor.snap_button.click()
    ready(editor)
    assert editor.chapters[2][0] == pytest.approx(editor.true[2], abs=0.1) and "earlier" in editor.note.text()
    before = editor.chapters[2][0]
    editor.nudges[2].click()
    assert editor.chapters[2][0] == pytest.approx(before + 0.1)
    editor.pause_after.click()
    ready(editor)
    assert editor.chapters[2][0] > before + 1
    editor.pause_before.click()
    ready(editor)
    assert editor.chapters[2][0] == pytest.approx(before, abs=0.1)


def test_undo_and_redo(editor):
    first, said = list(editor.chapters), []
    editor.stepped.connect(said.append)
    editor.table.selectRow(1)
    editor.nudge(1)
    editor.set_names([f"Chapter {n}" for n in range(1, len(editor.chapters) + 1)])
    last = list(editor.chapters)
    editor.go_back()
    editor.go_back()
    assert editor.chapters == first and not editor.past and len(said) == 2
    editor.go_on()
    editor.go_on()
    assert editor.chapters == last and not editor.future and len(said) == 2
    editor.undo()
    editor.go_back()        # that can be undone too
    assert editor.chapters == last


def test_fit_in_the_editor(editor):
    editor.table.item(3, LOCK).setCheckState(Qt.Checked)
    locked = editor.chapters[3][0]
    editor.fit_button.click()
    ready(editor)
    starts = [start for start, _ in editor.chapters]
    assert starts[3] == locked and editor.locked == {locked}
    assert starts[1:3] + starts[4:] == pytest.approx(editor.true[1:3] + editor.true[4:], abs=0.1)
    assert "moved to a pause" in editor.note.text() and editor.fit_button.text() == "Snap all to pauses"
    editor.go_back()
    assert editor.chapters == editor.original
    # Chapters of something else: each one goes to a pause nearby.
    others = [(n * 31, str(n)) for n in range(8)]
    editor.show_chapters(others, locked=())
    editor.fit()
    ready(editor)
    assert "do not seem to be of this recording" in editor.note.text()
    assert all(abs(new - old) <= 20 for (new, _), (old, _) in zip(editor.chapters, others)) and editor.chapters != others


@pytest.mark.parametrize("count", [2, 3, 5])
def test_snapping_a_few_chapters(window, tmp_path, count):  # noqa: F811
    book, true = reading(tmp_path / "a.wav", count)
    book.chapters = [(0, "One"), *((start + 2, "Name") for start in true[1:])]
    editor = ChapterEditor(book, TOOLS)
    editor.fit()
    ready(editor)
    assert [start for start, _ in editor.chapters] == pytest.approx(true, abs=0.1)
    assert editor.note.text().startswith(f"{count - 1} chapter{'s' * (count > 2)} moved to a pause.")
    editor.stop()


def test_a_warning_for_a_chapter_that_moved_a_lot(window, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(kept_pauses, "folder", tmp_path / "pauses")
    book, true = reading(tmp_path / "a.wav", 4)
    book.chapters = [(0, "One"), (true[1] + 1, "Two"), (true[2] + 9, "Three"), (true[3] + 1, "Four")]
    editor = ChapterEditor(book, TOOLS)
    editor.fit()
    editor.began -= 60
    editor._show_share(editor.work.number, 0.4)
    assert editor.reading.isVisibleTo(editor) and editor.reading.share() == 0.4 and "40%" in editor.note.text()
    ready(editor)
    assert not editor.reading.isVisibleTo(editor) and [start for start, _ in editor.chapters] == pytest.approx(true, abs=0.1)
    assert "Chapter 3 moved a lot, unlike the chapters around it." in editor.note.text()
    assert list(editor.doubtful) == [editor.chapters[2][0]] and "9 s earlier" in editor.doubtful[editor.chapters[2][0]]
    editor.stop()
    # The pauses are there already for the next time.
    monkeypatch.setattr(pauses, "everywhere", None)
    editor = ChapterEditor(book, TOOLS)
    assert editor.near.missing(0, book.duration) is None
    editor.fit()
    ready(editor)
    assert "moved to a pause" in editor.note.text()
    editor.stop()


def test_a_chapter_without_a_pause_nearby():
    fit = chapter_fit.each([0, 50, 100, 200], [pauses.Pause(48, 51), pauses.Pause(198, 199)], 300, {3: 200})
    assert fit.starts == [0, 50.75, 100, 200] and fit.doubtful == [False, False, True, False]


def test_stop_listening(editor, monkeypatch):
    def slow(book, tools, progress):
        while True:
            tools.go_on()
    monkeypatch.setattr(pauses, "everywhere", slow)
    editor.fit_button.click()
    editor.fit_button.click()
    assert "Stopped" in editor.note.text() and editor.add_button.isEnabled()


def test_play(editor, monkeypatch):
    played = []
    monkeypatch.setattr(editor.sound, "play", lambda book, tools, start, until=None: played.append((start, until)))
    editor.table.selectRow(1)
    editor.play_button.click()
    assert played == [(editor.chapters[1][0], None)]

    monkeypatch.setattr(editor.sound, "play", lambda *_: editor.sound.ended.emit("no player"))
    editor.play_button.click()
    assert "no player" in editor.note.text() and editor.play_button.text() == "Play"


def test_without_ffmpeg(window):  # noqa: F811
    book = Book(duration=100, path=None, chapters=[(0, "a"), (50, "b")])
    editor = ChapterEditor(book)
    editor.table.selectRow(1)
    assert not any(b.isEnabled() for b in (editor.play_button, editor.snap_button, editor.fit_button))
    assert editor.nudges[0].isEnabled()


# ---------------------------------------------------------------- names

def test_changing_names():
    assert number_all(["A", ""], "Chapter {n}: {title}", 9, "I, II, III") == ["Chapter IX: A", "Chapter X"]
    assert number_all(["A"], "{title} {n}", 21, "One, Two, Three") == ["A Twenty-one"]
    assert [roman(n) for n in (4, 9, 14, 49, 90)] == ["IV", "IX", "XIV", "XLIX", "XC"]
    assert words(0) == "Zero" and words(342) == "Three hundred forty-two"
    assert replace_text(["a.b", "AB"], "A.", "$1x\\1") == ["$1x\\1b", "AB"]
    assert replace_text(["1 - One"], r"^(\d+) - ", r"\1. ", pattern=True) == ["1. One"]
    assert replace_text(["Aa"], "a", "", match_case=True) == ["A"]
    assert change_case(["THE LORD OF THE RINGS", "chapter ii: a NEW hope", "don't look IN"], "Title Case") == [
        "The Lord of the Rings", "Chapter II: A New Hope", "Don't Look In"]
    assert change_case(["THE ÉND"], "Sentence case") == ["The énd"] and change_case([""], "Title Case") == [""]
    assert cut(["abc", "a"], 2) == ["c", ""] and cut(["abc"], 0, 1) == ["ab"] and cut(["abcd", "ab"], 1, 1) == ["bc", ""]
    assert move(["a", "b", "c"], 1) == ["", "a", "b"] and move(["a", "b", "c"], -1) == ["b", "c", ""]
    assert move(["a"], -5) == [""]


def test_counters_and_groups():
    names = ["Part 1 - One", "Break", "Part 2 - Two"]
    assert replace_text(names, "Part", "${} Part") == ["1 Part 1 - One", "Break", "2 Part 2 - Two"]
    assert replace_text(names, r"^Part (\d) - (.*)", "$2 (${start=10,increment=5,padding=3}) $1", pattern=True) == [
        "One (010) 1", "Break", "Two (015) 2"]
    assert replace_text(["ab"], "(a)(b)", r"$2\1$$$0 $12", pattern=True) == ["ba$ab a2"]
    assert replace_text(["ab"], "a(x)?", "-$1", pattern=True) == ["-b"]
    for new in ("$3", "${start=x}", "${stop=1}"):
        with pytest.raises(Unusable):
            replace_text(["ab"], "(a)", new, pattern=True)
    assert shift_numbers(["Chapter 9: 5 men", "09", "Intro", "0"], 1) == ["Chapter 10: 5 men", "10", "Intro", "1"]
    assert shift_numbers(["01. A", "0"], -1) == ["00. A", "0"]
    assert number_all(["Intro", "A", "B"], "{n}. {title}", keep={0, 2}) == ["Intro", "1. A", "B"]
    assert replace_text(["ab"], "a.", "$&$0", pattern=True) == ["abab"]
    with pytest.raises(Unusable, match="no group 1"):       # as in other programs, it is not all that was found
        replace_text(["ab"], "a.", "$1", pattern=True)
    assert chapters_in(" 3, 7 - 9;12") == {3, 7, 8, 9, 12} and chapters_in("") == set()
    with pytest.raises(Unusable):
        chapters_in("three")


def test_numbering_some_chapters(window):  # noqa: F811
    dialog = ChangeNames(["Intro", "a", "Interlude", "b", "c", "Afterword"])
    dialog.numbered.setChecked(True)
    assert dialog.begin.itemText(2) == "3. Interlude" and dialog.end.currentText() == "6. Afterword"
    dialog.begin.setCurrentIndex(1)
    dialog.end.setCurrentIndex(4)
    dialog.skip.setText("3")
    assert dialog.names() == ["Intro", "Chapter 1", "Interlude", "Chapter 2", "Chapter 3", "Afterword"]
    dialog.skip.setText("x")
    assert "to skip" in dialog.note.text() and dialog.names()[1] == "a"
    dialog.skip.clear()
    dialog.end.setCurrentIndex(0)
    assert "after the last one" in dialog.note.text()


def test_what_a_list_changed_is_shown(editor):
    """The user chose it, so nobody has to look at it. Only the sound can give a chapter a warning sign."""
    def shown():
        return [editor.table.item(row, chapter_editor.DIFFERENCE).text() for row in range(4)]
    editor.checking.start = lambda *some: None
    old = list(editor.chapters)
    column = lambda: not editor.table.isColumnHidden(chapter_editor.DIFFERENCE)     # noqa: E731
    editor.set_names([*[name for _, name in old[:2]], "Three"], from_list=True)
    assert column() and shown() == ["", "", f"was “{old[2][1]}”", ""] and editor.review.isHidden() and not editor._to_check()
    editor.set_names([*[name for _, name in old[:2]], "Drei"], from_list=True)
    assert shown()[2] == f"was “{old[2][1]}”"             # the first one counts
    editor.table.selectRow(2)
    editor.nudge(1)                                             # what the user moves by hand is not a difference
    assert shown()[2] == f"was “{old[2][1]}”"
    editor.nudge(-1)
    editor.set_names([name for _, name in old], from_list=True)
    assert not column() and not editor.was
    editor.set_names(["By hand"])
    assert not column()
    editor.go_back()

    new = [old[0], (old[1][0] + 10, old[1][1]), *old[3:]]
    editor.show_new(new, "")
    assert column() and shown()[:2] == ["", "10.0 s later"] and "1 moved, 1 gone." in editor.note.text()
    editor.doubtful = {}
    editor._draw()
    assert editor.review.isHidden() and not editor._to_check()
    # Snapping is about where they were just before that.
    starts = [start for start, _ in new]
    moved = editor.moved_from(starts, [starts[0], starts[1] + 5, *starts[2:]])
    editor.show_chapters([new[0], (starts[1] + 5, new[1][1]), *new[2:]], was=moved)
    assert shown()[1] == "5.0 s later" and editor._to_check() == [1]
    editor.put_all_back()
    assert editor.chapters == new and not editor._to_check()


def test_nothing_that_can_be_heard_is_no_difference(editor):
    """Listening moved a chapter by less than anybody would hear, so there is no empty column."""
    old, new = list(editor.chapters), list(editor.chapters)
    new[2] = new[2][0] + 0.2, new[2][1]
    was, gone = differences(old, new)
    editor.show_chapters(new, was=was, gone=gone)
    assert was and editor.table.isColumnHidden(chapter_editor.DIFFERENCE) and editor.review.isHidden()


def test_chapters_from_somewhere_else(editor):
    """They have a warning sign until they turn out to start at a pause."""
    right = [(start, f"New {n}") for n, start in enumerate(editor.true)]
    right[0] = 0, "New 0"
    editor.show_found(right)
    assert set(editor.doubtful.values()) == {chapter_fit.UNCHECKED} and len(editor.doubtful) == len(right) - 1
    wait(lambda: not editor.checking.busy, 20)
    assert not editor.doubtful and "All chapters start at a pause" in editor.note.text() and editor.reading.isHidden()
    editor.go_back()
    editor.go_on()          # it is known by now, so this is quick
    wait(lambda: not editor.checking.busy, 20)
    assert not editor.doubtful
    odd = [*right[:2], (right[2][0] + 3, "Odd"), *right[3:]]
    editor.show_new(odd, "From x.")
    wait(lambda: not editor.checking.busy, 20)
    assert editor.doubtful == {odd[2][0]: chapter_fit.NO_PAUSE} and editor.note.text() == (
        "From x. Compared with before: 7 the same, 1 moved, 1 with another title. 1 chapter does not start at a pause.")
    editor.show_new([(0, "0"), *((start + 3, name) for start, name in right[1:])], "")
    wait(lambda: not editor.checking.busy, 20)
    assert set(editor.doubtful.values()) == {chapter_fit.MOST_ARE_OFF} and "do not fit" in editor.note.text()
    editor.fit()
    ready(editor)
    assert not any(why in (chapter_fit.MOST_ARE_OFF, chapter_fit.UNCHECKED) for why in editor.doubtful.values())


def test_new_chapters_that_are_all_a_little_late():
    """They are in the pause after the name of the chapter then."""
    starts = [0, *(100 * n for n in range(1, 9))]
    known = [pause for start in starts[1:] for pause in (
        pauses.Pause(start - 3, start + 0.2), pauses.Pause(start + 2, start + 3.5), pauses.Pause(start + 40, start + 40.8))]
    assert chapter_fit.compared(starts, known) == {}
    assert set(chapter_fit.compared([0, *(start + 3 for start in starts[1:])], known).values()) == {chapter_fit.ALL_ARE_OFF}
    assert chapter_fit.compared([0, 100, 210, *starts[3:]], known) == {210: chapter_fit.NO_PAUSE}


def test_a_click_edits_a_name(editor):
    editor.resize(900, 700)
    editor.show()
    table = editor.table
    view, middle = table.viewport(), lambda row, column: table.visualItemRect(table.item(row, column)).center()
    editing = lambda: table.state() == table.State.EditingState     # noqa: E731
    QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, middle(1, NAME))
    assert editor._row() == 1 and not editing()
    QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, middle(1, START))
    assert not editing()
    QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, middle(1, NAME))
    wait(editing, 2)
    QTest.keyClicks(QApplication.focusWidget() or view, "Better")
    editor.finish()
    assert editor.chapters[1][1] == "Better"
    table.selectAll()
    QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, middle(2, NAME))
    QApplication.processEvents()
    assert not editing()
    QTest.mouseDClick(view, Qt.LeftButton, Qt.NoModifier, middle(2, NAME))
    assert editing()


def test_write_numbers():
    names = ["Prologue", "Chapter One", "Chapter Twenty-One: The Storm", "CHAPTER III. THE LAKE", "Part Two, Chapter 05 - 24 Hours",
             "Epilogue"]
    assert number_style(names) == ""
    assert write_numbers(names, "1, 2, 3") == [
        "Prologue", "Chapter 1", "Chapter 21: The Storm", "CHAPTER 3. THE LAKE", "Part Two, Chapter 5 - 24 Hours", "Epilogue"]
    assert write_numbers(names, "01, 02, 03")[1:3] == ["Chapter 01", "Chapter 21: The Storm"]
    assert write_numbers(names, "One, Two, Three")[2:5] == [
        "Chapter Twenty-one: The Storm", "CHAPTER THREE. THE LAKE", "Part Two, Chapter Five - 24 Hours"]
    assert write_numbers(names, "I, II, III")[1:3] == ["Chapter I", "Chapter XXI: The Storm"]
    assert write_numbers(names, "1, 2, 3", only={1})[1:4] == ["Chapter 1", *names[2:4]]
    # None of these is one number of a chapter.
    others = ["Chapter 4.5: Extra", "Chapter 3-4", "Chapter one of my life", "In chapter 3 we saw", "Chapter C", "Seven", "3-D"]
    assert all(write_numbers(others, style) == others for style in NUMBERS) and number_style(others) is None


def test_write_numbers_without_the_word():
    """A few that count up are chapters. Parts only count if there is nothing else."""
    assert write_numbers(["Intro", "1. The Lamp", "02 - Salt", "III", "Four"], "One, Two, Three") == [
        "Intro", "One. The Lamp", "Two - Salt", "Three", "Four"]
    assert write_numbers(["Part I", "Part II: The Sea"], "1, 2, 3") == ["Part 1", "Part 2: The Sea"]
    assert write_numbers(["Part I", "Chapter I"], "1, 2, 3") == ["Part I", "Chapter 1"]


def test_write_numbers_in_other_languages():
    names = ["Hoofdstuk 21: De Storm", "Kapitel 3", "Capítulo 22", "第1章 始まり"]
    assert write_numbers(names, "One, Two, Three") == [
        "Hoofdstuk Eenentwintig: De Storm", "Kapitel Drei", "Capítulo Veintidós", "第1章 始まり"]
    assert write_numbers(["1", "2"], "One, Two, Three", "de") == ["Eins", "Zwei"]


@pytest.mark.parametrize("code", ["en", "de", "nl", "fr", "es", "it", "ru", "tr"])
def test_every_number_can_be_changed_back(code):
    word = chapter_words.languages()[code].has("chapter")[0]
    for pattern in (f"{word} {{}}", f"{word} {{}} the end", "{}. The End"):
        names = [pattern.format(number) for number in range(1, 420)]
        for style in NUMBERS:
            there = write_numbers(names, style, code)
            assert write_numbers(there, "1, 2, 3", code) == names


def test_number_format_button(window):  # noqa: F811
    book = Book("book.m4b", duration=4000)
    book.file_chapters = book.chapters = [(0, "Prologue"), (600, "Chapter One"), (1200, "Chapter Two"), (1800, "Chapter Three")]
    book.untimed = [(1800, "Chapter Four")]
    editor = ChapterEditor(book)

    def names():
        return [name for _, name in [*editor.chapters, *editor.untimed]]

    def entries():
        editor.numbers_button.menu().aboutToShow.emit()
        return editor.numbers_button.menu().actions()
    assert [action.text() for action in entries() if action.isChecked()] == ["One, Two, Three"]
    editor.lock_all()
    entries()[0].trigger()
    assert names() == ["Prologue", "Chapter 1", "Chapter 2", "Chapter 3", "Chapter 4"]
    assert editor.note.text() == "Changed the number in 4 titles." and entries()[0].isChecked()
    assert editor.table.isColumnHidden(chapter_editor.DIFFERENCE) and not editor.doubtful and len(editor.locked) == 4
    editor.go_back()
    assert names()[1:] == ["Chapter One", "Chapter Two", "Chapter Three", "Chapter Four"]
    # Only the selected ones, if there are several.
    editor.table.selectRow(1)
    editor.table.selectionModel().select(editor.table.model().index(2, 0), chapter_editor.QItemSelectionModel.Select
                                         | chapter_editor.QItemSelectionModel.Rows)
    editor.write_numbers("I, II, III")
    assert names()[1:] == ["Chapter I", "Chapter II", "Chapter Three", "Chapter Four"]
    # A title that is what it was before again is not different any more.
    editor.table.clearSelection()
    editor.set_names(["Prologue", "Chapter 1", "Chapter 2", "The Lake"], from_list=True)
    editor.write_numbers("I, II, III")
    assert [old.name for old in editor.was.values()] == ["Chapter Three"]
    editor.show_chapters([(0, "Prologue"), (600, "The Lake")], untimed=())
    assert [action.isEnabled() for action in entries()] == [False]


def test_change_names_window(window):  # noqa: F811
    dialog = ChangeNames(["one", "two", "three"], [1, 2])
    ok = dialog.box.button(dialog.box.StandardButton.Ok)
    assert dialog.names() == ["one", "two", "three"] and not ok.isEnabled() and not dialog.pattern.isEnabled()
    dialog.numbered.setChecked(True)
    assert dialog.names() == ["one", "Chapter 1", "Chapter 2"] and ok.isEnabled()
    # Several at once, from top to bottom.
    dialog.old.setText("t")
    dialog.new.setText("s")
    dialog.case.setCurrentText("UPPER CASE")
    dialog.from_end.setValue(1)
    dialog.pattern.setEditText("{n}: {title}")
    dialog.first.setValue(5)
    assert dialog.names() == ["one", "5: SW", "6: SHRE"] and "2 of 2" in dialog.note.text()
    dialog.begin.setCurrentIndex(1)
    assert dialog.names() == ["one", "SW", "5: SHRE"]
    dialog.old.setText("(")
    dialog.expression.setChecked(True)
    assert "cannot be used" in dialog.note.text() and dialog.names() == ["one", "two", "three"] and not ok.isEnabled()
    dialog.old.setText("(t)")
    dialog.new.setText("$2")
    assert "no group 2" in dialog.note.text()


# ---------------------------------------------------------------- files

NAV = """<html xmlns:epub="http://www.idpf.org/2007/ops"><nav epub:type="toc"><ol>
<li><a href="c.xhtml">Cover</a></li><li><a href="1.xhtml">Chapter 1: <i>Wolf</i> &amp;&nbsp;Spice</a></li>
<li><span>Part Two</span><ol><li><a href="2.xhtml">Chapter 2</a></li></ol></li>
<li><a href="n.xhtml">Yen Newsletter</a></li></ol></nav>
<nav epub:type="landmarks"><ol><li><a href="x">Start</a></li></ol></nav></html>"""
NCX = """<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>
<navPoint><navLabel><text>Copyright</text></navLabel><navPoint><navLabel><text>One</text></navLabel></navPoint>
</navPoint></navMap></ncx>"""


def epub(path, nav=True):
    item = ('<item href="nav.xhtml" properties="nav" media-type="application/xhtml+xml"/>' if nav else "")
    with zipfile.ZipFile(path, "w") as book:
        book.writestr("META-INF/container.xml", '<container xmlns="urn:x"><rootfiles>'
                      '<rootfile full-path="OEBPS/book.opf"/></rootfiles></container>')
        book.writestr("OEBPS/book.opf", f'<package xmlns="http://www.idpf.org/2007/opf"><manifest>'
                      f'<item href="toc.ncx" media-type="application/x-dtbncx+xml"/>{item}</manifest></package>')
        book.writestr("OEBPS/nav.xhtml", NAV)
        book.writestr("OEBPS/toc.ncx", NCX)
    return path


def test_epub(tmp_path):
    found = chapter_import.read(epub(tmp_path / "a.epub"))
    assert found.names == ["Chapter 1: Wolf & Spice", "Part Two", "Chapter 2"] and not found.starts
    assert found.left_out == ["Cover", "Yen Newsletter"]
    found = chapter_import.read(epub(tmp_path / "b.epub", nav=False))
    assert found.names == ["One"] and found.left_out == ["Copyright"]
    (tmp_path / "c.epub").write_bytes(b"no zip")
    with pytest.raises(chapter_import.CannotRead):
        chapter_import.read(tmp_path / "c.epub")


def test_first_words_of_an_epub(tmp_path):
    path = epub(tmp_path / "a.epub")
    assert not chapter_import.read(path).openings       # its chapters are not in the file
    with zipfile.ZipFile(path, "a") as book:
        book.writestr("OEBPS/1.xhtml", "<html><head><title>Wolf</title></head><body><h1>Chapter 1: Wolf &amp; Spice</h1>"
                                       "<p>The merchant came at dusk.</p></body></html>")
        book.writestr("OEBPS/2.xhtml", "<html><body><p>Rain fell.</p></body></html>")
    assert chapter_import.read(path).openings == ["The merchant came at dusk.", "", "Rain fell."]


def test_first_words_after_a_mark():
    page = "<p>Before.</p><h2 id='two'>Two</h2><p>It was late.</p>"
    assert chapter_import._openings([("Two", "a.xhtml#two"), ("Three", "gone.xhtml")], {"a.xhtml": page}.__getitem__) == [
        "It was late.", ""]


CUE = 'TITLE "Book"\nFILE "a.mp3" MP3\n TRACK 01 AUDIO\n  TITLE "One"\n  INDEX 01 00:00:00\n' \
      ' TRACK 02 AUDIO\n  TITLE "Two"\n  INDEX 00 61:00:00\n  INDEX 01 61:02:30\n'


@pytest.mark.parametrize("name, text, names, starts", [
    ("a.cue", CUE, ["One", "Two"], [0, 3662.4]),
    ("a.txt", "One\n\n Two \n", ["One", "Two"], []),
    ("a.txt", "0:00 One\n1:01:02.5 - Two, too\n", ["One", "Two, too"], [0, 3662.5]),
    ("a.csv", "number,start,title\n1,0:00:00,One\n2,0:10:00,\"Two, too\"\n", ["One", "Two, too"], [0, 600]),
    ("a.csv", "One;0\nTwo;90.5\n", ["One", "Two"], [0, 90.5]),
    ("a.tsv", "start_ms\ttitle\n0\tOne\n1500\tTwo\n", ["One", "Two"], [0, 1.5]),
    ("a.json", json.dumps({"chapters": [{"title": "One", "startOffsetMs": 0},
                                        {"title": "Two", "startOffsetMs": 2000}]}), ["One", "Two"], [0, 2]),
    ("a.json", json.dumps({"chapters": [{"title": "Two", "start": 5}, {"title": "One", "start": 0}]}),
     ["One", "Two"], [0, 5]),
    ("a.json", '["One"]', ["One"], [])])
def test_lists(tmp_path, name, text, names, starts):
    (tmp_path / name).write_text(text, encoding="utf-8")
    found = chapter_import.read(tmp_path / name)
    assert found.names == names and found.starts == pytest.approx(starts)


@pytest.mark.parametrize("name, text", [("a.txt", ""), ("a.json", "{"), ("a.json", "[1]"), ("a.pdf", "x"),
                                        ("a.json", '{"chapters": 5}'), ("a.cue", "x")])
def test_files_without_chapters(tmp_path, name, text):
    (tmp_path / name).write_text(text)
    with pytest.raises(chapter_import.CannotRead):
        chapter_import.read(tmp_path / name)


def test_files_in_the_editor(editor, tmp_path, monkeypatch):
    epub(tmp_path / "a.epub")
    asked = []
    monkeypatch.setattr(chapter_editor.QFileDialog, "getOpenFileName", lambda *some: asked.append(some[2]) or ("", ""))
    editor.file_button.click()
    assert asked == [str(tmp_path / "a.epub")] and editor.online_button.isVisibleTo(editor)
    shown = []

    def accept(dialog):
        shown.append(dialog)
        return 1
    monkeypatch.setattr(NamesDialog, "exec", accept)
    editor.read_file(tmp_path / "a.epub")
    assert "3 titles for 8 chapters" in shown[0].note.text() and editor.chapters[1][1] == "Part Two"
    (tmp_path / "x.csv").write_text("0:01,One\n1:00,Two\n")
    editor.read_file(tmp_path / "x.csv")
    assert editor.chapters == [(0, "One"), (60, "Two")] and "2 chapters" in editor.note.text()
    (tmp_path / "x.csv").write_text("0:00,One\n99:00:00,Two\n")
    editor.read_file(tmp_path / "x.csv")
    assert "do not fit" in editor.note.text() and len(editor.chapters) == 2
    editor.show_chapters([])
    editor.read_file(tmp_path / "a.epub")
    assert len(editor.chapters) == 1 and len(editor.untimed) == 2


def test_chapters_that_moved_a_lot():
    far = chapter_fit.moved_far
    assert far([0, 100, 200, 300], [0, 130, 230, 330]) == []            # an introduction that this recording has
    assert far([0, 100, 200, 300], [0, 101, 212, 301]) == [2] and far([0, 100, 200], [0, 100, 190]) == [2]
    assert far([0, 100, 200], [0, 104.9, 200]) == []
    found = [pauses.Pause(98, 100.5), pauses.Pause(214, 218), pauses.Pause(299, 301)]
    result = chapter_fit.snap([0, 100, 200, 300], found, 400)
    assert not result.fits and result.far == [2] and result.starts[1:] == [100.25, 217.75, 300.75]


def test_no_chapter_at_the_end_of_the_file():
    found = [pauses.Pause(98, 100.5), pauses.Pause(286, 289), pauses.Pause(290, 292), pauses.Pause(293, 300)]
    assert chapter_fit.before_sound(found, 300) == found[:1]            # after the others are only slivers of sound
    assert chapter_fit.before_sound(found, 310) == found and chapter_fit.before_sound([], 300) == []
    assert chapter_fit.snap([0, 100, 285], found, 300).starts[2] == 285


def test_pauses_are_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(kept_pauses, "folder", tmp_path / "pauses")
    book, reads = Book(path=tmp_path / "a.m4b", size=5, duration=60), []
    monkeypatch.setattr(pauses, "everywhere", lambda *_: reads.append(1) or [pauses.Pause(3.02, 4.1), pauses.Pause(7, 8.5)])
    first = kept_pauses.of(book, None)
    assert kept_pauses.of(book, None) == first == kept_pauses.load(book) and len(reads) == 1
    book.size = 6               # another file
    assert kept_pauses.load(book) is None
    next((tmp_path / "pauses").iterdir()).write_text("nonsense")
    book.size = 5
    assert kept_pauses.load(book) is None
    monkeypatch.setattr(kept_pauses, "folder", None)
    kept_pauses.save(book, first)
    assert kept_pauses.load(book) is None
