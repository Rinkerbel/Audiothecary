"""Tests for the player below the chapters, its close-up, and the words that the reader says."""

import math
import subprocess
import threading
import time
import wave
from array import array
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt
from PySide6.QtGui import QFontInfo, QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QPushButton

from converter.audio import chapter_fit, durations, pauses, transcript
from converter.audio.engine import Book
from converter.audio.listening import Spot
from converter.audio.pauses import Nearby, Pause
from converter.audio.speech import Heard
from converter.audio.stream import Stream
from converter.audio.transcript import Run, Transcript, timed
from converter.books import checks, transcripts
from converter.books.checks import Remark
from converter.window import chapter_editor, listen_dialog, sound, widgets
from converter.window.chapter_editor import LOCK, ChapterEditor
from converter.window.chapter_player import BookBar, CloseUp
from converter.window.check_dialog import CheckDialog
from converter.window.dialogs import TagEditor
from converter.window.transcript_bar import BEFORE, BUSY, HERE, MORE, Gap, Pill, Tag, Word
from converter.window.transcript_view import AHEAD, BACK, arrange
from test_app import wait, window  # noqa: F401
from test_chapter_tools import editor, reading, recording  # noqa: F401
from test_engine import TOOLS


# ---------------------------------------------------------------- the sound

def taken(stream):
    """All samples of a stream."""
    found, end = b"", time.monotonic() + 20
    while not stream.finished:
        assert time.monotonic() < end
        found += stream.read(50000)
        time.sleep(0.002)
    return found


def test_a_stream_begins_and_ends_exactly(tmp_path):
    book = recording(tmp_path / "a.wav", [5, 1, 4, 2, 30])
    whole = taken(Stream(book, 0, TOOLS, 8000, 1))
    assert len(whole) == round(book.duration * 8000) * 2
    soft = 240          # bytes in which it gets louder
    for start, until in ((10.5, None), (3, 6), (0.1, 2)):
        found, there = taken(Stream(book, start, TOOLS, 8000, 1, until)), whole[round(start * 16000):until and until * 16000]
        assert len(found) == len(there) and found[soft:] == there[soft:]
        loud = [[abs(sample) for sample in array("h", some[:soft])] for some in (found, there)]
        assert loud[0][0] == 0 and all(one <= two for one, two in zip(*loud)) and sum(loud[0]) > 0.3 * sum(loud[1])


def test_opus_sounds_right_at_once(tmp_path):
    """Its packets need the ones before them, so right after a jump the sound is another one for a moment."""
    file, chirp = tmp_path / "a.opus", tmp_path / "a.wav"
    with wave.open(str(chirp), "wb") as content:
        content.setparams((1, 2, 16000, 0, "NONE", ""))
        content.writeframes(array("h", (round(9000 * math.sin(20 * (n / 16000) ** 2 + n / 8)) for n in range(320000))).tobytes())
    subprocess.run([TOOLS.ffmpeg, "-v", "error", "-i", str(chirp), "-c:a", "libopus", "-b:a", "32k", str(file)], check=True)
    book = Book(file, duration=20)
    whole = pauses.sound(book, 0, 20, TOOLS, rate=16000)
    for start in (3.333, 7.777, 12.01):
        found, first = pauses.sound(book, start, start + 1, TOOLS, rate=16000), round(start * 16000)
        assert len(found) == 16000 and max(abs(found[n] - whole[first + n]) for n in range(800)) < 400


def test_a_stream_goes_on_in_the_next_file(tmp_path):
    files = [recording(tmp_path / f"{n}.wav", [3, 1, 2]) for n in range(3)]
    book = Book(files[0].path, duration=sum(f.duration for f in files), files=files)
    assert len(taken(Stream(book, 4, TOOLS, 8000, 1))) == (18 - 4) * 16000
    assert len(taken(Stream(book, 7, TOOLS, 8000, 1, until=11))) == 4 * 16000


def test_a_stream_that_is_stopped_or_fails(tmp_path):
    stream = Stream(recording(tmp_path / "a.wav", [200]), 0, TOOLS, 48000, 2)
    wait(lambda: stream.process, 10)
    stream.stop()
    wait(lambda: stream.ended, 10)
    assert not stream.problem
    stream = Stream(Book(tmp_path / "gone.wav", duration=5), 0, TOOLS, 8000, 1)
    wait(lambda: stream.finished, 10)
    assert "gone.wav" in stream.problem


class Sink:
    """Plays in pieces of 30 ms, after another 50 ms that it does not tell about."""

    class _Named:
        def __init__(self, name):
            self.name = name

    def __init__(self):
        self.got, self.problem, self.began = b"", "NoError", None

    def start(self):
        self.got, self.began = b"", None
        return self

    def write(self, piece):
        self.began = self.began or time.monotonic()
        self.got += piece
        return len(piece)

    def heard(self):
        return time.monotonic() - self.began if self.began else 0

    def bufferSize(self):
        return 6400

    def bytesFree(self):
        taken = min(len(self.got), int((self.heard() + 0.05) / 0.03) * 480) if self.began else 0
        return 6400 - (len(self.got) - taken)

    def state(self):
        return self._Named("ActiveState")

    def error(self):
        return self._Named(self.problem)

    def reset(self):
        pass


def test_the_place_is_what_is_heard(window, tmp_path, monkeypatch):  # noqa: F811
    sink, player, places, ends = Sink(), sound.Sound(), [], []
    monkeypatch.setattr(sound, "open_sink", lambda: (sink, 8000, 1))
    player.moved.connect(lambda place: places.append((place, 5 + sink.heard())))
    player.ended.connect(ends.append)
    book = recording(tmp_path / "a.wav", [20])
    player.play(book, TOOLS, 5, until=7)
    wait(lambda: ends, 20)
    assert ends == [""] and len(sink.got) == 2 * 16000 and not player.playing
    assert places == sorted(places) and places[0][0] >= 5 and places[-1][0] == pytest.approx(7, abs=0.06)
    assert all(abs(place - heard) < 0.03 for place, heard in places[:-3])
    player.play(book, TOOLS, 5)
    sink.problem = "FatalError"
    wait(lambda: len(ends) == 2, 20)
    assert "stopped" in ends[1]
    monkeypatch.setattr(sound, "open_sink", lambda: None)
    player.play(book, TOOLS, 0)
    assert len(ends) == 3 and ends[2]


# ---------------------------------------------------------------- the words

def test_words_are_not_in_pauses():
    found = timed("one two three four", 10, 20, [Pause(9, 11), Pause(14, 17)])
    assert [word for _, word in found] == ["one", "two", "three", "four"]
    assert found[0][0] == 11 and all(11 <= at < 14 or 17 <= at < 20 for at, _ in found)
    assert timed("", 0, 5) == [] and timed("a", 0, 5, [Pause(0, 5)])[0][0] == 5


def text(run):
    return " ".join(word for _, word in run.words)


def test_pieces_meet_at_the_same_words():
    known = Transcript()
    assert known.add(0, 10, "It was raining when she came down to the harb")
    assert known.add(7, 17, "came down to the harbour, and nobody looked")
    assert len(known.runs) == 1 and (known.runs[0].start, known.runs[0].end) == (0, 17)
    assert text(known.runs[0]) == "It was raining when she came down to the harbour, and nobody looked"
    times = [time for time, _ in known.runs[0].words]
    assert times == sorted(times)
    # Before it, with nothing in common.
    known.add(100, 110, "something else entirely over here now")
    known.add(92, 103, "before all that there were others")
    assert len(known.runs) == 2 and known.runs[1].start == 92
    # What is inside what is known says nothing new, and a longer piece takes its place.
    assert not known.add(1, 5, "wrong")
    known.add(90, 120, "a long piece")
    assert text(known.runs[1]) == "a long piece"
    assert known.at(95) is known.runs[1] and known.at(50) is None and known.at(120) is None


def heard(*words):
    return Heard.of(" ".join(word for _, _, word in words), list(words))


def test_real_times_fit_the_pauses():
    known, gap = Transcript(), [Pause(99, 100.5), Pause(103, 106), Pause(109, 110.5)]
    # The first word seems to begin before the pause ends, and another one is made up in the silence.
    known.add(100, 110, heard((0, 0.8, "Chapter"), (0.8, 1.4, "One."), (4.2, 4.6, "you"), (5.4, 6.4, "It"), (6.4, 6.9, "was.")), gap)
    assert known.runs[0].words == [(100.5, "Chapter"), (100.8, "One."), (106, "It"), (106.4, "was.")]
    assert not Transcript().runs
    silent = Transcript()
    silent.add(103.1, 105.9, heard((0, 1, "you")), gap)
    assert silent.runs == [Run(103.1, 105.9, [])]


def test_a_word_that_begins_softly_keeps_its_time():
    """The pauses are found in the low sounds, and an s has none, so such a word begins a little before a pause ends."""
    known, gap = Transcript(), [Pause(99, 100.5), Pause(103, 106)]
    known.add(100, 110, heard((0.35, 0.8, "Six"), (0.8, 1.4, "swans."), (5.85, 6.4, "So"), (6.4, 6.9, "far.")), gap)
    assert known.runs[0].words == [(100.35, "Six"), (100.8, "swans."), (105.85, "So"), (106.4, "far.")]


def test_words_that_are_cut_in_two_are_left_out():
    known = Transcript()
    piece = heard((0, 0.2, "otted"), (0.2, 0.6, "and"), (0.6, 1, "smiled"), (1, 1.4, "a"), (1.4, 2, "fai"))
    known.add(50, 52, piece, [Pause(10, 11)])
    assert text(known.runs[0]) == "and smiled a" and (known.runs[0].start, known.runs[0].end) == (50.2, 51.4)
    known = Transcript()
    known.add(50, 52, piece, [Pause(49, 50.01)], last=True)
    assert text(known.runs[0]) == "otted and smiled a fai"
    # Pieces that meet in a pause become one, and in an overlap one word that both heard is enough.
    known.add(52, 54, heard((0, 0.4, "next"), (0.4, 1, "word")), [Pause(51.9, 52.1), Pause(53.9, 54.1)])
    known.add(52.4, 56, heard((0, 0.4, "word"), (3, 3.3, "end")), [Pause(52, 52.4), Pause(55.9, 56.1)])
    assert len(known.runs) == 1 and text(known.runs[0]) == "otted and smiled a fai next word end"


def test_a_word_far_from_the_edge_is_whole():
    """Such as after a pause at the beginning of a piece, or before music at its end."""
    known = Transcript()
    known.add(50, 60, heard((5, 5.9, "The"), (5.9, 6.2, "Wolf"), (6.2, 6.5, "ran")), [Pause(51, 55.8)])
    assert text(known.runs[0]) == "The Wolf ran" and (known.runs[0].start, known.runs[0].end) == (50, 60)


@pytest.mark.parametrize("said, kept", [
    ("[music] Yen Audio", "Yen Audio"), ("[ Music ] Yen (upbeat music) Audio.", "Yen Audio."), ("(music)", ""),
    (">> My lady. >> Came", "My lady. Came"), (">>My lady - no", "My lady no"), ("♪ la ♪", "la"),
    ("He (as always) left", "He (as always) left"), ("a ( b c d e f g h", "a b c d e f g h"), ("*sighs* well-known", "well-known")])
def test_only_what_is_said(said, kept):
    known, timeless = Transcript(), Transcript()
    known.add(0, 20, heard(*((n, n + 1, word) for n, word in enumerate(said.split()))), last=True)
    timeless.add(0, 20, said)
    assert text(known.runs[0]) == text(timeless.runs[0]) == kept


def filled(text, start, end, pauses, hear):
    """One piece by itself."""
    return transcript.filled([(text, start, end)], pauses, lambda parts: [hear(*part) for part in parts])[0]


def test_what_a_model_leaves_out():
    """It listens again where there is sound but no words."""
    asked, end = [], heard((9, 9.5, "End"), (9.5, 10, "of"), (10, 11, "it."))

    def hear(*answer):
        """Hears this the first time, and then nothing."""
        return lambda *stretch: asked.append(stretch) or (heard(*answer) if len(asked) == 1 else Heard())
    gap = [Pause(107, 109)]
    said = filled(end, 100, 112, gap, hear((0, 1, "Because"), (1, 2, "she"), (2, 3, "knows."), (8, 9.3, "End")))
    assert asked == [(100, 109.2), (102.7, 109.2)] and said == "Because she knows. End of it."
    assert [word[2] for word in said.words] == ["Because", "she", "knows.", "End", "of", "it."]
    asked.clear()
    assert filled(end, 100, 112, gap, hear((0, 1, "[music]"), (1, 2, "January"))) is end        # that was music
    # The second time it leaves out something as well.
    answers = [heard((5, 6, "she"), (6, 7, "knows"), (7, 8, "more.")), heard((0, 1, "Zed"), (1, 2, "gave"), (2, 3, "him"))]
    assert filled(end, 100, 112, [], lambda *_: answers.pop(0) if answers else Heard()) == "Zed gave him she knows more. End of it." and not answers
    asked.clear()
    assert filled(end, 100, 112, [Pause(99, 109)], hear()) is end and not asked                 # and this is silence
    assert filled("no times", 100, 112, gap, hear()) == "no times" and not asked


def test_pauses_of_parts():
    near = Nearby(300)
    assert near.missing(100, 130) == 0 and near.missing(290, 400) == 2
    near.add(0, [Pause(5, 6), Pause(119, 121)])
    near.add(1, [Pause(119, 121), Pause(200, 201), Pause(239.8, 239.9)])
    assert near.pauses() == [Pause(5, 6), Pause(119, 121), Pause(200, 201)] and near.spans() == [(0, 240)]
    assert near.missing(0, 230) is None and near.missing(230, 250) == 2
    other = near.copy()
    other.add(2, [])
    assert near.missing(250, 260) == 2 and other.spans() == [(0, 300)]
    near.all([Pause(1, 2)])
    assert near.pauses() == [Pause(1, 2)] and near.missing(0, 300) is None and near.spans() == [(0, 300)]


def test_what_listening_heard():
    memory = {"small": {Spot(9.6, 10): "Chapter won.", Spot(50, 50): "And so"}, "voiceless": [Pause(1, 2)],
              "large": {Spot(9.6, 10): "Chapter One."}}
    known = Transcript()
    assert known.add_heard(memory) and not known.add_heard(memory)
    assert [text(run) for run in known.runs] == ["Chapter One.", "And so"]
    again = Transcript.from_list(known.as_list())
    assert again.as_list() == known.as_list()


def test_words_are_kept(tmp_path, monkeypatch):
    book, known = Book(tmp_path / "a.m4b", size=5), Transcript([Run(1, 9, [(1.5, "één"), (1.9, "two"), (4, "three")])])
    monkeypatch.setattr(transcripts, "folder", None)
    transcripts.save(book, known)
    assert not transcripts.load(book).runs
    monkeypatch.setattr(transcripts, "folder", tmp_path / "transcripts")
    transcripts.save(book, known)
    assert transcripts.load(book).as_list() == known.as_list()
    assert not transcripts.load(Book(tmp_path / "a.m4b", size=6)).runs      # another file
    assert not transcripts.load(Book(tmp_path / "b.m4b", size=5)).runs
    file = next((tmp_path / "transcripts").iterdir())
    text = file.read_text("utf-8")
    file.write_text(text.replace('"version":3', '"version":2'), "utf-8")    # its times were a little early
    assert transcripts.load(book).runs[0].words == [(1.5, "één"), (1.94, "two"), (4, "three")]
    file.write_text(text.replace('"version":3', '"version":1'), "utf-8")    # and these were only estimates
    assert not transcripts.load(book).runs
    file.write_text("{")
    assert not transcripts.load(book).runs


def shown(runs, chapters, place, row=0, duration=1000, **more):
    """What the transcript shows, in short."""
    found = arrange(runs, chapters, row, place, duration, place - 120, place + 240, **more)
    return [f"{item.kind} {item.seconds}" if isinstance(item, Pill) else f"[{item.text}]" if isinstance(item, Tag)
            else item.text for item in found]


def test_what_the_transcript_shows():
    book = [(0, "Opening"), (40, "One"), (500, "Two")]
    # At the very start there is nothing before it.
    assert shown([], book, 0) == ["[Opening]", "here 30"]
    # At the start of any other chapter there is.
    assert shown([], book, 500, 2) == ["before 30", "[Two]", "here 30"]
    run = Run(0, 35, [(1, "It"), (30, "was.")])
    assert shown([run], book, 5) == ["[Opening]", "It", "~ 29 s without words", "was.", "more 30"]
    # Far away from what is known, and between two pieces that are close to each other.
    assert shown([run], book, 130, 1) == ["~ 20 s without words", "was.", "more 30", "~ 5 s not transcribed", "[One]",
                                          "~ 1 min 30 s not transcribed", "before 30", "here 30"]
    two = Run(47, 60, [(47, "Then"), (59, "he")])
    assert shown([run, two], book, 45, 1) == ["[Opening]", "It", "~ 29 s without words", "was.", "more 12", "[One]", "Then",
                                              "~ 12 s without words", "he", "more 30"]
    # Without words, only the current chapter is there, also a little before it and long after its start.
    assert shown([], book, 64, 1) == ["[One]", "before 30", "here 30"]
    assert shown([], book, 400, 1) == ["[One]", "before 30", "here 30"]
    assert shown([], book, 35, 1) == ["before 30", "here 30", "[One]"]
    assert shown([run], book, 400, 1) == ["[One]", "before 30", "here 30"]
    # A chapter that starts right before words has its tag there.
    assert shown([Run(43, 60, [(43, "Then")])], book, 5) == ["[Opening]", "before 5", "here 30", "[One]",
                                                              "before 30", "Then", "~ 17 s without words", "more 30"]
    # The silent end of a book, with nothing left to transcribe.
    end = Run(990, 1000, [(991, "end.")])
    assert shown([end], book, 998, 2) == ["before 30", "end.", "~ 9 s without words"]
    assert shown([Run(980, 996, [(995, "end.")])], book, 998, 2)[-2:] == ["end.", "more 4"]
    # A book without chapters has no tag.
    assert shown([Run(0, 35, [(1, "It")])], [], 5, -1) == ["It", "~ 34 s without words", "more 30"]
    assert shown([], book, 0, ready=False)[0] == "[Opening]" and "here 30" not in shown([], book, 0, ready=False)
    # A button that works stays, also when the player is somewhere else by now.
    assert shown([], book, 80, busy=(HERE, 60)).count("here 30") == 2


# ---------------------------------------------------------------- the editor

@pytest.fixture
def played(editor, monkeypatch):  # noqa: F811
    """(from, to) of everything that was played."""
    found = []

    def play(book, tools, start, until=None):
        found.append((start, until))
        editor.sound.start, editor.sound.stream = start, object()

    def stop():
        editor.sound.stream = None
        return editor.sound.start
    monkeypatch.setattr(editor.sound, "play", play)
    monkeypatch.setattr(editor.sound, "stop", stop)
    monkeypatch.setattr(type(editor.sound), "place", property(lambda self: self.start))
    editor.show()
    return found


def move(editor, place):  # noqa: F811
    editor.sound.start = place
    editor.sound.moved.emit(place)


def test_the_list_follows(editor, played):  # noqa: F811
    starts = [start for start, _ in editor.chapters]
    editor.table.selectRow(1)
    assert editor.place == starts[1]
    editor.play_button.click()
    move(editor, starts[1] + 7)
    assert "0:00:07" in editor.time.text() and editor._row() == 1
    move(editor, starts[2] + 1)
    assert editor._row() == 2 and played == [(starts[1], None)]     # it went on by itself
    editor.table.selectRow(4)                                       # and this is the user
    assert played[-1] == (starts[4], None)
    editor.to_next.click()
    editor.to_start.click()
    assert played[-1] == (starts[4], None) and editor._row() == 4
    move(editor, starts[4] + 8)
    editor.to_start.click()
    assert played[-1] == (starts[4], None) and editor._row() == 4
    editor.back.click()
    assert played[-1][0] == pytest.approx(starts[4] - 10) and editor._row() == 3      # that is in the chapter before
    editor.play_button.click()
    assert editor.play_button.text() == "Play" and editor.place == pytest.approx(starts[4] - 10)


def test_a_click_on_a_flag_or_tag_opens_its_chapter(editor, played):  # noqa: F811
    editor.resize(900, 700)
    editor.show()
    editor.show_chapters([(0, "Opening"), (18, "One"), *((60 + 10 * n, f"Name {n}") for n in range(40))])
    flags, words, chapters = editor.close_up, editor.words, list(editor.chapters)
    flags.show_from(0, smoothly=False)

    def click(row):
        [place] = [place for number, _, place, _ in flags.labels() if number == row]
        QTest.mouseClick(flags, Qt.LeftButton, Qt.NoModifier, place.center().toPoint())

    def is_open(row):
        rows = [item.row for item in words.items if isinstance(item, Tag) and item.main]
        return (editor._row() == flags.selected == row and rows == [row] and editor.place == editor.chapters[row][0]
                and "before" not in editor.time.text())
    for row in (0, 1, 0):
        click(row)
        assert is_open(row) and editor.chapters == chapters
    editor.table.selectRow(1)
    words.opened.emit(0)
    assert is_open(0)
    # The list comes along, also if the chapter was selected already.
    editor.table.scrollToBottom()
    click(0)
    assert editor.table.verticalScrollBar().value() == 0
    editor.table.selectRow(1)
    editor.go_to(17.9)
    assert editor._row() == 0


def test_a_chapter_is_always_selected(editor, played):  # noqa: F811
    editor.show()
    assert editor._row() == 0
    editor.table.clearSelection()
    assert editor._row() == 0
    start = editor.chapters[3][0]
    editor.go_to(start + 5)
    editor.add_button.click()
    editor.finish()
    assert editor._row() == 4 and editor.chapters[4][1] == "New chapter"
    editor.go_to(start + 9)
    editor.go_back()
    assert editor._row() == 3 and editor.place == start + 9         # it does not go to the start of a chapter
    editor.go_to(start)
    editor.nudges[3].click()
    assert editor.place == editor.chapters[3][0] == pytest.approx(start + 1, abs=0.001) and editor._row() == 3
    editor.go_back()
    assert editor.place == start and editor._row() == 3             # it was at the start, so it still is
    # Several can still be selected, and the player leaves them alone.
    editor.table.selectAll()
    editor.go_to(start + 20)
    assert len(editor.table.selectionModel().selectedRows()) == len(editor.chapters)
    editor.table.selectRow(2)
    editor.play_button.click()
    editor.nudges[3].click()                    # it would be in the chapter before otherwise
    assert editor._row() == 2 and editor.place == editor.chapters[2][0]
    editor.divide(editor.chapters[4][0] + 10, "Later")
    assert editor._row() == 2 and editor.chapters[5][1] == "Later"          # it goes on playing


def test_starting_the_next_chapter_a_little_earlier(editor, played):  # noqa: F811
    start = editor.chapters[2][0]
    editor.go_to(start - 3)
    assert editor._row() == 1 and "Name 3" in editor.here_button.toolTip()
    editor.here_button.click()
    assert editor.chapters[2][0] == pytest.approx(start - 3, abs=0.001) and editor._row() == 2


def test_selecting_as_in_other_texts(editor, played):  # noqa: F811
    _, words = with_words(editor)
    view = words.viewport()

    def click(text, keys=Qt.NoModifier, double=False):
        point = middle_of(words, text)
        kind = QMouseEvent.MouseButtonDblClick if double else QMouseEvent.MouseButtonPress
        for one, held in ((kind, Qt.LeftButton), (QMouseEvent.MouseButtonRelease, Qt.NoButton)):
            QApplication.sendEvent(view, QMouseEvent(one, point, view.mapToGlobal(point), Qt.LeftButton, held, keys))
    click("Drowned")
    assert words.chosen is None
    click("Drowned", double=True)
    assert words.chosen_text() == "Drowned" and words.bubble.isVisible()
    click("Drowned")
    assert words.chosen_text(whole=True) == "The Drowned Bell."
    QApplication.clipboard().clear()
    QTest.keyClick(editor, Qt.Key_C, Qt.ControlModifier)
    assert QApplication.clipboard().text() == "The Drowned Bell."
    words.clicked = None, -9, None
    click("Chapter")
    click("Chapter", double=True)
    click("Bell.", Qt.ShiftModifier)
    assert words.chosen_text(whole=True) == "Chapter Three. The Drowned Bell."
    words.choose(None)
    editor._copy()
    assert QApplication.clipboard().text() == editor.chapters[editor._row()][1]
    # What is in view goes on to the ends of its sentences.
    words.setFixedHeight(words.height_for(2))
    first, last = words.stretch()
    assert first in [words.times[start] for start in words._starts()] and words.times.index(last) + 1 in [
        *words._starts(), len(words.times)]


def test_sentences():
    ends = transcript.ends_sentence
    assert ends("No.", "He") and ends("no.") and not ends("No.", "5")
    assert ends("Bell.") and ends("“Run!”") and ends("what?") and ends("終わり。") and ends("so…", "Then")
    assert not ends("Mr.", "Smith") and not ends("J.", "Smith") and not ends("so…", "then") and not ends("bell,")
    said = [(1, "He"), (2, "left."), (4, "Then"), (5, "Mr."), (5.5, "Fox"), (6, "came."), (6.4, "And")]
    assert transcript.between_sentences(said, 7, 6, [Pause(2.4, 3.8)]) == pytest.approx(6.35)
    assert transcript.between_sentences(said, 7, 3, [Pause(2.4, 3.8)]) == pytest.approx(3.1)
    assert transcript.between_sentences(said[:-1], 7, 9, []) == 7
    assert transcript.between_sentences([(1, "no"), (2, "marks")], 3, 2, []) is None


def test_transcribing_ends_with_a_sentence(editor, monkeypatch):  # noqa: F811
    class Speaker:
        def hear(self, book, spots, tools, progress=None):
            """A sentence of 7 words every 7.7 seconds."""
            found = []
            for spot in spots:
                words = [(n * 1.1, "One" if n % 7 == 0 else "end." if n % 7 == 6 else "word") for n in range(400)]
                inside = [(time - spot.listen, time - spot.listen + 0.3, word) for time, word in words
                          if spot.listen <= time < spot.listen + spot.length]
                found.append(Heard.of(" ".join(word for *_, word in inside), inside))
            return found
    monkeypatch.setattr(transcript, "HOLE", 99)
    monkeypatch.setattr(listen_dialog, "saved_engine", lambda book: (Speaker(), "a test"))
    editor.go_to(100)
    for kind, at in ((HERE, 100), (MORE, None), (BEFORE, None), (MORE, None)):
        runs = editor.transcript.runs
        editor.transcribe(kind, at or (runs[0].start if kind == BEFORE else runs[-1].end))
        wait(lambda: not editor.hearing.busy, 20)
        assert len(editor.transcript.runs) == 1
        said = text(editor.transcript.runs[0]).split()
        assert said[-1] == "end." and (kind != BEFORE or said[0] == "One")
    assert editor.transcript.runs[0].end - editor.transcript.runs[0].start > 90
    times = [time for time, _ in editor.transcript.runs[0].words]
    assert all(0 < two - one < 5 for one, two in zip(times, times[1:]))


def test_names_at_the_edge_do_not_cover_each_other(editor):  # noqa: F811
    editor.resize(1000, 700)
    editor.show()
    editor.show_chapters([(0, "Opening"), (100, "The Long Road Home"), (107, "The Bridge at the End of the World")])
    flags = editor.close_up
    flags.show_from(48.5, smoothly=False)
    (_, one, first, _), (_, two, second, _) = [label for label in flags.labels() if label[0] > 0]
    assert first.right() < second.left() and first.width() > 40 and one[:2] == "Th" and two[:2] == "Th"


def test_one_chapter_is_selected_also_with_ctrl_down(editor):  # noqa: F811
    editor.show()
    QTest.keyPress(editor.table, Qt.Key_Control, Qt.ControlModifier)
    try:
        for row in (2, 4, 1):
            editor._select(row)
            assert {index.row() for index in editor.table.selectedIndexes()} == {row}
    finally:
        QTest.keyRelease(editor.table, Qt.Key_Control)


def test_long_names_run_on(editor):  # noqa: F811
    long = "The Knight Who Was Late for the Feast and Lost His Horse on the Way"
    editor.resize(1500, 700)
    editor.show()
    editor.show_chapters([(0, "Opening"), (100, long), (140, "Next"), (200, "x" * 900)])
    flags = editor.close_up

    def shown():
        return {row: (name, place) for row, name, place, _ in flags.labels()}
    flags.show_from(95, smoothly=False)
    assert shown()[1][0] == long
    flags.show_from(105, smoothly=False)
    assert shown()[1][0] == long and shown()[1][1].left() < 0           # its start is out of view
    editor.show_chapters([(0, "Opening"), (100, long), (110, "Next"), (200, "x" * 900)])
    flags.show_from(95, smoothly=False)
    assert shown()[1][0].endswith("…") and shown()[1][1].right() < flags.x(110)
    editor.transcript.runs = [Run(190, 230, [(195, "He"), (205, "left.")])]
    editor.go_to(202)
    words = editor.words
    [tag] = [item for item in words.items if isinstance(item, Tag) and item.row == 3]
    assert words.text_of(tag).endswith("…") and words._width_of(tag) <= words.viewport().width() - 2 * words.SIDE + 1
    bar = editor.bar

    def over(time_):
        point = QPointF(bar.x(time_), 10)
        QApplication.sendEvent(bar, QMouseEvent(QMouseEvent.MouseMove, point, bar.mapToGlobal(point), Qt.NoButton, Qt.NoButton,
                                                Qt.NoModifier))
        return bar.tip.x() + bar.tip.time_left() - bar.x(time_)
    at = over(104)
    assert bar.tip.isVisible() and long.startswith(bar.tip.title.rstrip("…")) and len(bar.tip.title) > 30 and bar.tip.text.startswith("0:01:4")
    assert over(130) == pytest.approx(at, abs=1.5) and bar.tip.wide.moving      # the time stays above the mouse
    wait(lambda: not bar.tip.wide.moving, 5)
    assert bar.tip.title == "Next" and bar.tip.width() < 100 and over(130) == pytest.approx(at, abs=1.5)


def test_where_the_player_is(editor, played):  # noqa: F811
    editor.table.selectRow(2)
    start = editor.chapters[2][0]
    editor.go_to(start + 4)
    editor.here_button.click()
    assert editor.chapters[2][0] == pytest.approx(start + 4, abs=0.001)
    editor.go_to(start + 14)
    editor.add_button.click()
    assert editor.chapters[3] == (pytest.approx(start + 14, abs=0.001), "New chapter")
    editor.table.selectRow(0)
    assert not editor.here_button.isEnabled()


def test_dragging_the_flag(editor, played):  # noqa: F811
    editor.resize(900, 800)
    editor.table.selectRow(2)
    view, start, true = editor.close_up, editor.chapters[2][0], editor.true[2]
    wait(lambda: view.pauses and not view.glide.moving, 20)
    QApplication.processEvents()
    y = view.height() // 2

    def drag(begin, end, keys=Qt.NoModifier):
        QTest.mousePress(view, Qt.LeftButton, keys, QPoint(round(view.x(begin)), y))
        point = QPointF(view.x(end), y)
        QApplication.sendEvent(view, QMouseEvent(QMouseEvent.MouseMove, point, view.mapToGlobal(point), Qt.NoButton,
                                                 Qt.LeftButton, keys))
        QTest.mouseRelease(view, Qt.LeftButton, keys, point.toPoint())
    drag(start, true + 0.2)
    assert editor.chapters[2][0] == pytest.approx(true, abs=0.05)       # it jumped to the pause
    drag(editor.chapters[2][0], true + 0.3, Qt.ShiftModifier)
    assert editor.chapters[2][0] == pytest.approx(true + 0.3, abs=0.06)
    before = editor.chapters[2][0]
    drag(before + 20, before + 25)              # not the flag, so the player goes there
    assert editor.place == pytest.approx(before + 25, abs=0.1) and editor.chapters[2][0] == before
    editor.table.selectRow(0)           # the first one too, and what comes before it is an opening then
    wait(lambda: not view.glide.moving, 20)
    name = editor.chapters[0][1]
    drag(0, 9, Qt.ShiftModifier)
    assert editor.chapters[0] == (0, "Opening") and editor.chapters[1] == (pytest.approx(9, abs=0.1), name)
    drag(editor.chapters[1][0], 0, Qt.ShiftModifier)
    assert editor.chapters[0] == (0, name)


def test_the_close_up_turns(editor):  # noqa: F811
    view = editor.close_up
    editor.table.selectRow(3)
    begin = view.begin
    assert begin == pytest.approx(editor.chapters[3][0] - 20)
    editor.go_to(begin + 50)
    assert view.begin == begin
    editor.go_to(begin + 65)
    assert view.begin == pytest.approx(begin + 65 - 24)
    editor.go_to(editor.duration)
    assert view.begin == pytest.approx(editor.duration - 60)
    editor.go_to(0)
    assert view.begin == 0


def test_the_close_up_glides_with_the_screen(window):  # noqa: F811
    view, began = CloseUp(), time.monotonic()
    view.resize(900, view.height())
    view.show()
    view.show_pauses([(0, 1000)], [Pause(80, 81), Pause(102, 103.2), Pause(103.5, 105.5)])
    view.clock, drawn = lambda: 100 + time.monotonic() - began, []
    view.show_from(64, smoothly=False)
    paint = view.paintEvent
    view.paintEvent = lambda event: (drawn.append((view.begin, dict(view.lengths(view.font())))), paint(event))
    view.turn_to(100, playing=True)             # only once, and it goes on by itself
    interval, start = view.frames.interval(), time.monotonic()
    wait(lambda: len(drawn) > 40, 10)           # a computer that is busy takes longer for it
    took = time.monotonic() - start
    view.turn_to(view.clock())
    assert not view.frames.isActive()
    begins = [begin for begin, _ in drawn]
    assert interval <= 1000 / 30 and len(drawn) <= took * 1000 / interval + 5        # as often as the screen, and no more
    assert begins == sorted(begins) and begins[-1] - begins[0] == pytest.approx(took, abs=0.15)
    # The lengths stay the same ones, and are between two pixels like everything else.
    assert {tuple(texts) for _, texts in drawn} == {("1.0 s", "2.0 s")}
    assert len({round(texts["2.0 s"] % 1, 2) for _, texts in drawn}) > 5


def test_the_close_up_does_not_wait_for_the_sound(window):  # noqa: F811
    view, began = CloseUp(), time.monotonic()
    view.resize(900, view.height())
    view.show()
    view.clock, drawn = lambda: 100 + max(0, time.monotonic() - began - 0.1), []      # the sound begins a little later
    view.show_from(30, smoothly=False)
    paint = view.paintEvent
    view.paintEvent = lambda event: (drawn.append((time.monotonic() - began, view.begin, view.place)), paint(event))
    view.turn_to(100, playing=True)
    wait(lambda: drawn and drawn[-1][0] > 0.8, 10)
    begins = [begin for _, begin, _ in drawn]
    assert begins == sorted(begins)
    later = [place - begin for at, begin, place in drawn if at > 0.4]
    assert later == pytest.approx([0.6 * view.span] * len(later), abs=0.02)
    # Once the sound goes on, it never stands still.
    steps = [(two[2] - one[2], two[1] - one[1]) for one, two in zip(drawn, drawn[1:]) if two[2] > one[2]]
    assert steps and all(moved > 0.9 * played for played, moved in steps)


def wheel(view, steps, keys=Qt.NoModifier):
    point = QPointF(view.width() / 2, 20)
    QApplication.sendEvent(view, QWheelEvent(point, view.mapToGlobal(point), QPoint(), QPoint(0, 120 * steps),
                                             Qt.NoButton, keys, Qt.NoScrollPhase, False))


def test_ten_minutes_fit_in_the_close_up(window):  # noqa: F811
    view = CloseUp()
    view.resize(600, view.height())
    view.duration = 3600
    wheel(view, -40, Qt.ControlModifier)
    assert view.span == 600


def test_looking_around_in_the_close_up(editor, played):  # noqa: F811
    view = editor.close_up
    editor.table.selectRow(3)
    editor.play_button.click()
    move(editor, editor.chapters[3][0] + 1)
    wait(lambda: not view.glide.moving)
    begin = view.begin
    wheel(view, -1)
    wait(lambda: not view.glide.moving)
    assert view.begin == pytest.approx(begin + 10) and view.away
    move(editor, editor.chapters[3][0] + 2)
    assert view.begin == pytest.approx(begin + 10)          # it does not go back while somebody looks there
    QTest.mousePress(view, Qt.MiddleButton, Qt.NoModifier, QPoint(300, 20))
    by = 6 / view.span * (view.width() - 2 * view.EDGE)
    point = QPointF(300 + by, 20)
    QApplication.sendEvent(view, QMouseEvent(QMouseEvent.MouseMove, point, view.mapToGlobal(point), Qt.NoButton,
                                             Qt.MiddleButton, Qt.NoModifier))
    QTest.mouseRelease(view, Qt.MiddleButton, Qt.NoModifier, point.toPoint())
    assert view.begin == pytest.approx(begin + 4, abs=0.1) and not view.grabbed
    editor.play_button.click()
    middle = view.time(view.width() / 2)
    wheel(view, 2, Qt.ControlModifier)
    assert view.span == pytest.approx(60 * 0.64) and view.time(view.width() / 2) == pytest.approx(middle, abs=0.1)
    wait(lambda: editor.near.missing(view.begin, view.end) is None, 20)
    assert view.known and view.pauses


def test_back_to_the_player_in_the_close_up(editor, played):  # noqa: F811
    view, start = editor.close_up, editor.chapters[3][0]

    def calm():
        wait(lambda: not view.glide.moving)

    def in_view():
        return view.begin <= view.place <= view.end
    editor.show()
    editor.table.selectRow(3)
    calm()
    wheel(view, 9)
    calm()
    begin = view.begin
    editor._show_place()                        # such as after something else changed
    calm()
    assert not in_view() and view.home.isVisible() and view.begin == begin
    editor.play_button.click()                  # playing goes back to the player at once
    calm()
    assert in_view() and view.home.isHidden()
    for steps in (-12, 5, -20, 9):              # further out and in again it stays in view
        wheel(view, steps, Qt.ControlModifier)
        assert in_view() and not view.away
    wheel(view, 20)
    calm()
    move(editor, start + 5)
    assert not in_view() and view.home.isVisible()
    editor.play_button.click()                  # and pausing does not move it
    calm()
    assert not in_view()
    view.home.click()
    calm()
    assert in_view() and view.home.isHidden()
    editor.play_button.click()
    calm()
    view.show_from(start + 5 - 0.5 * view.span, smoothly=False)
    wheel(view, 1)                              # only a little, so the player is still in view
    calm()
    begin = view.begin
    move(editor, start + 5 + 0.2 * view.span)
    calm()
    assert view.begin == begin and view.away and in_view()
    view.looked_at -= 10
    move(editor, start + 5.1 + 0.2 * view.span)
    calm()
    assert view.begin > begin and not view.away
    wheel(view, 20)
    editor.back.click()                         # so does going somewhere
    calm()
    assert in_view()


def test_the_sound_moves_along(editor, played):  # noqa: F811
    view = editor.close_up
    editor.table.selectRow(2)
    editor.play_button.click()
    start = editor.chapters[2][0]
    places = []
    for step in range(200):
        move(editor, start + step / 5)
        places.append(view.x(editor.place))
    assert all(two > one - 0.001 for one, two in zip(places, places[1:])) and max(places) == pytest.approx(view.x(view.begin + 0.6 * view.span), abs=0.5)


def test_the_bar_of_the_book(window):  # noqa: F811
    bar = BookBar()
    bar.resize(1018, 22)
    chapters = [(n * 1800, f"Name {n + 1}") for n in range(40)]         # 20 hours
    bar.show_place(chapters, 3, 72000, 5400)
    assert bar.x(0) == bar.EDGE and bar.x(72000) == pytest.approx(1018 - bar.EDGE)
    assert bar.x(36000) == pytest.approx(1018 / 2)                      # true to the length of the book
    for time_ in (0, 100, 5400, 6000, 7200, 50000, 72000):
        assert bar.time(bar.x(time_)) == pytest.approx(time_)
    assert len(bar.parts()) == 40 and bar.about(6000) == "1:40:00"
    bar.show_place([(0, "Credits"), (10, "Long"), (71990, "End")], 0, 72000, 0)
    parts = bar.parts()
    assert parts[0][1] - parts[0][0] >= 6 and parts[2][1] - parts[2][0] == pytest.approx(8)
    assert bar.x(36000) == pytest.approx(1018 / 2)
    bar.show_place([], -1, 0, 0)                                        # nothing is known
    assert bar.about(0) and len(bar.parts()) == 1


def test_going_from_pause_to_pause(editor, played):  # noqa: F811
    editor.table.setFocus()
    editor.activateWindow()
    QApplication.processEvents()
    marks = [pause.mark for pause in pauses.everywhere(editor.book, TOOLS)]
    editor.go_to(100)
    after = [mark for mark in marks if mark > 100][:3]
    for mark in after:
        QTest.keyClick(editor.table, Qt.Key_Right, Qt.ControlModifier)
        wait(lambda: not editor.seeking.busy)
        assert editor.place == pytest.approx(mark, abs=0.05)
    QTest.keyClick(editor.table, Qt.Key_Left, Qt.ControlModifier)
    wait(lambda: not editor.seeking.busy)
    assert editor.place == pytest.approx(after[1], abs=0.05)


@pytest.mark.parametrize("seconds, said", [(4, "4 s"), (59.7, "1 min"), (86, "1 min 26 s"), (754, "13 min"), (3590, "1 h"),
                                           (3600, "1 h"), (5190, "1 h 26 min")])
def test_how_long_a_gap_is(seconds, said):
    assert durations.length(seconds) == said


def test_the_time_at_the_mouse(editor, played):  # noqa: F811
    bar = editor.bar
    QTest.mouseMove(bar, QPoint(300, 11))
    QApplication.sendEvent(bar, QMouseEvent(QMouseEvent.MouseMove, QPointF(300, 11), bar.mapToGlobal(QPointF(300, 11)),
                                            Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    tip = bar.tip
    assert tip.isVisible() and tip.text.count(":") == 2
    middle = tip.mapTo(editor, tip.rect().center()).x()
    assert middle == pytest.approx(bar.mapTo(editor, QPoint(300, 0)).x(), abs=2) and not bar.toolTip()
    QApplication.sendEvent(bar, QEvent(QEvent.Leave))
    assert not tip.isVisible()


def test_keys(editor, played, monkeypatch):  # noqa: F811
    editor.activateWindow()
    editor.table.selectRow(2)
    editor.table.setFocus()
    QApplication.processEvents()
    start = editor.place
    for key, by in ((Qt.Key_Right, 1), (Qt.Key_Left, -1), (Qt.Key_Period, 0.1), (Qt.Key_Comma, -0.1)):
        before = editor.place
        QTest.keyClick(editor.table, key)
        assert editor.place == pytest.approx(before + by)
    QTest.keyClick(editor.table, Qt.Key_Space)
    assert played == [(pytest.approx(start), None)] and editor.sound.playing
    QTest.keyClick(editor.table, Qt.Key_Period)         # looks for the exact place, so it stops
    assert not editor.sound.playing
    item = editor.table.item(2, 2)                      # somebody types a name
    editor.table.setCurrentItem(item)
    editor.table.editItem(item)
    field = QApplication.focusWidget()
    field.selectAll()
    before = editor.place
    QTest.keyClicks(field, "A b, c.")
    QTest.keyClick(field, Qt.Key_Left)
    assert field.text() == "A b, c." and editor.place == before and not editor.sound.playing
    assert not editor.play_button.focusPolicy() & Qt.ClickFocus


def test_going_to_another_chapter_on_the_bar(editor, played):  # noqa: F811
    editor.table.selectRow(1)
    QApplication.processEvents()
    bar = editor.bar
    start = editor.chapters[4][0]
    QTest.mouseClick(bar, Qt.LeftButton, Qt.NoModifier, QPoint(round(bar.x(start + 10)), 11))
    assert editor._row() == 4 and editor.chapters[4][0] < editor.place < editor._bounds(4)[1]


def pills(editor):  # noqa: F811
    """The kinds of the small buttons, and the names of the chapters between them."""
    return [item.kind if isinstance(item, Pill) else item.text for item in editor.words.items
            if isinstance(item, (Pill, Tag))]


def find(words, kind):
    """The place in the text of a small button, and where it is in view."""
    number = [n for n, item in enumerate(words.items) if isinstance(item, Pill) and item.kind == kind][-1]
    words.glide.stop()
    words.verticalScrollBar().setValue(round(words.rooms[number].top()) - 6)
    return words.seen(number).center().toPoint()


def press(editor, kind):  # noqa: F811
    """A click on a small button in the text."""
    QTest.mouseClick(editor.words.viewport(), Qt.LeftButton, Qt.NoModifier, find(editor.words, kind))


def drag(view, *points, release=True):
    """Moves the mouse with the left button down over these points."""
    points = [QPointF(point) for point in points]
    QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, points[0].toPoint())
    for point in points[1:]:
        QApplication.sendEvent(view, QMouseEvent(QMouseEvent.MouseMove, point, view.mapToGlobal(point), Qt.NoButton,
                                                 Qt.LeftButton, Qt.NoModifier))
    if release:
        QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, points[-1].toPoint())


class Engine:
    def __init__(self, *texts):
        self.texts, self.asked = list(texts), []

    def hear(self, book, spots, tools, progress=None):
        self.asked += spots
        assert all(spot.length <= 28 for spot in spots)
        answer = self.texts.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if len(spots) == 1:
            return [answer]
        words = answer.split()          # both halves hear what they share
        half = len(words) // 2
        return [" ".join(words[:half + 3]), " ".join(words[max(0, half - 3):])]


def test_transcribing_and_names(editor, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(transcripts, "folder", tmp_path / "transcripts")
    spoken = "Chapter Three. The Drowned Bell. " + " ".join(f"word{n}" for n in range(60)) + " it was raining when she"
    engine = Engine(spoken, "came down. " + " ".join(f"more{n}" for n in range(60)), "He left.", OSError("no connection"))
    monkeypatch.setattr(listen_dialog, "saved_engine", lambda book: (engine, "a test"))
    lines = []
    editor.logged.connect(lambda line, debug: lines.append((line, debug)))
    editor.show()
    editor.table.selectRow(2)
    start = editor.chapters[2][0]
    assert [kind for kind in pills(editor) if kind != "Name 2"][:3] == [BEFORE, "Name 3", HERE]
    press(editor, HERE)
    words = editor.words
    assert words.busy == (HERE, pytest.approx(start)) and words.spinner.isActive()
    wait(lambda: not editor.hearing.busy, 20)
    assert not words.busy and not words.spinner.isActive()
    run = editor.transcript.runs[0]
    first, last = engine.asked[0], engine.asked[-1]
    # From one longer pause to another, around the 30 seconds.
    assert start - 13 <= first.listen <= start and first.listen == run.start
    assert start + 24 < last.listen + last.length == run.end <= start + 46
    for edge in (run.start, run.end):
        assert any(pause.start < edge < pause.end and pause.length >= transcript.LONG for pause in editor.near.pauses())
    seen = pills(editor)
    at = seen.index("Name 3")
    assert seen[at - 1:at + 2] == [BEFORE, "Name 3", MORE] and HERE not in seen
    assert any("Transcribed" in line and debug for line, debug in lines)
    press(editor, MORE)
    wait(lambda: not editor.hearing.busy, 20)
    assert len(editor.transcript.runs) == 1 and editor.transcript.runs[0].end > start + 50
    assert "when she came down. more0 more1" in text(transcripts.load(editor.book).runs[0])

    assert not words.bubble.isVisible()
    named = [words.items[n].text for n in words.words].index("Drowned")
    words.choose((named - 1, named + 1))
    assert words.chosen_text() == "The Drowned Bell" and words.bubble.isVisible()
    words.bubble.add.click()
    assert editor.chapters[2][1] == "Name 3: The Drowned Bell" and not words.bubble.isVisible()
    words.choose((named - 1, named + 1))
    words.bubble.use.click()
    assert editor.chapters[2][1] == "The Drowned Bell"
    editor.go_back()
    editor.go_back()
    assert editor.chapters[2][1] == "Name 3"
    words.choose((named, named + 1))
    words.bubble.divide.click()
    assert editor.chapters[editor._row()][1] == "Drowned Bell"
    editor.go_back()

    editor.go_to(start)
    before = editor.transcript.runs[0].start
    press(editor, BEFORE)
    wait(lambda: not editor.hearing.busy, 20)
    assert engine.asked[-1].listen + engine.asked[-1].length == pytest.approx(before)      # because that is in a pause
    press(editor, BEFORE)
    wait(lambda: not editor.hearing.busy, 20)
    assert "no connection" in editor.note.text() and not words.busy and BEFORE in pills(editor)
    assert any("no connection" in line and not debug for line, debug in lines)


def test_a_small_gap(editor, monkeypatch):  # noqa: F811
    """More than the gap is heard, but what was known around it stays."""
    place = editor.chapters[2][0]
    for part in range(int(place // 120) - 1, int(place // 120) + 2):
        editor.near.add(part, editor.near.listen(editor.book, part, TOOLS))
    marks = [(pause.start + pause.end) / 2 for pause in editor.near.pauses()
             if pause.start > place - 40 and pause.length >= transcript.LONG]
    before, start, end, after = marks[0], marks[4], marks[5], marks[9]
    editor.transcript.runs = [Run(before, start, [(start - 2, "Zedd")]), Run(end, after, [(end + 1, "Denna")])]

    class Whole:
        def hear(self, book, spots, tools, progress=None):
            self.spots = spots
            times = [start - 2, start + 0.5, end + 1]
            return [Heard.of("Zed new Denner", [(time - spots[0].listen, time - spots[0].listen + 0.2, word)
                                                for time, word in zip(times, ("Zed", "new", "Denner"))])]
    engine = Whole()
    monkeypatch.setattr(transcript, "HOLE", 99)
    monkeypatch.setattr(listen_dialog, "saved_engine", lambda book: (engine, "a test"))
    editor.go_to(start)
    editor.transcribe(MORE, start)
    wait(lambda: not editor.hearing.busy, 20)
    assert len(engine.spots) == 1 and engine.spots[0].listen < start - 3 and engine.spots[0].length <= transcript.LONGEST
    assert [text(run) for run in editor.transcript.runs] == ["Zedd new Denna"]


def test_silence_is_not_transcribed(window, tmp_path, monkeypatch):  # noqa: F811
    """Whisper makes up a word for it."""
    book = recording(tmp_path / "a.wav", [6, 0.8] * 12 + [5, 6])
    book.chapters = [(0, "One")]
    editor, engine = ChapterEditor(book, TOOLS), Engine("made up")
    monkeypatch.setattr(listen_dialog, "saved_engine", lambda book: (engine, "a test"))
    editor.show()
    editor.transcript.add(60, book.duration - 4, "the end")
    editor.go_to(book.duration - 3)
    assert MORE in pills(editor) and HERE not in pills(editor)
    press(editor, MORE)
    wait(lambda: not editor.hearing.busy, 20)
    assert not engine.asked and "Nobody" in editor.about_words.text()
    assert MORE not in pills(editor) and editor.transcript.runs[-1].end == pytest.approx(book.duration)
    assert text(editor.transcript.runs[-1]) == "the end"
    editor.stop()


def test_the_letters_are_in_the_middle_of_the_highlight(editor):  # noqa: F811
    if not QFontInfo(editor.font()).family():
        pytest.skip("Without fonts, there are only boxes instead of letters")
    editor.show()
    editor.table.selectRow(2)
    start, words = editor.chapters[2][0], editor.words
    editor.transcript.add(start, start + 20, "HHHH HHHH HHHH")
    editor.drawn = None
    editor._show_words()
    words.choose((1, 1))
    room = words._letters(words.seen(words.words[1]))
    picture = words.viewport().grab().toImage()
    ratio, x = picture.devicePixelRatio(), room.center().x()
    dark = [y / ratio for y in range(round((room.top() + 1) * ratio), round((room.bottom() - 1) * ratio))
            if any(picture.pixelColor(round((x + by) * ratio), y).lightness() < 90 for by in range(-6, 7))]
    assert (dark[0] + dark[-1]) / 2 == pytest.approx(room.center().y(), abs=1.1)
    one, two = words._ends()
    assert one.top() < room.top() and one.bottom() > room.bottom() and one.right() <= room.left() < two.left()


def test_stopping_to_transcribe(editor, monkeypatch):  # noqa: F811
    class Slow:
        def hear(self, book, spots, tools, progress=None):
            while True:
                tools.go_on()
                time.sleep(0.01)
    monkeypatch.setattr(listen_dialog, "saved_engine", lambda book: (Slow(), "a test"))
    editor.show()
    editor.table.selectRow(2)
    words = editor.words
    point = find(words, HERE)
    before = words.rooms[words.item_at(point)].width()
    press(editor, HERE)
    assert editor.hearing.busy
    number = next(n for n, item in enumerate(words.items) if isinstance(item, Pill) and words.is_busy(item))
    assert words.text_of(words.items[number]) == BUSY and words.rooms[number].width() == pytest.approx(before, abs=2)
    wait(lambda: not words.growth.moving and words.turn > 0, 10)        # it grows to the longer text
    assert words.rooms[number].width() != pytest.approx(before, abs=2)
    press(editor, HERE)
    assert not editor.hearing.busy and not words.busy and not editor.transcript.runs
    monkeypatch.setattr(listen_dialog, "saved_engine", lambda book: None)
    press(editor, HERE)
    assert "Find by listening" in editor.note.text() and not editor.hearing.busy


def with_words(editor):  # noqa: F811
    """Chapter 3 with some words, and the end of the one before."""
    editor.show()
    editor.table.selectRow(2)
    start = editor.chapters[2][0]
    wait(lambda: editor.near.missing(start - 15, start + 25) is None and not editor.close_up.glide.moving, 20)
    editor.transcript.runs = [
        Run(start - 10, start + 20, [(start - 9, "He"), (start - 8, "did"), (start - 7, "not."), (start + 0.3, "Chapter"),
                                     (start + 1, "Three."), (start + 5, "The"), (start + 5.5, "Drowned"), (start + 6, "Bell.")])]
    editor._show_words()
    editor.words.follow()
    editor.words.glide.stop()
    return start, editor.words


def middle_of(words, text):
    number = next(n for n, item in enumerate(words.items) if not isinstance(item, Pill) and item.text == text)
    return words.seen(number).center()


def test_a_click_on_a_word_goes_there(editor, played):  # noqa: F811
    start, words = with_words(editor)
    names = [item.text for item in words.items if isinstance(item, (Word, Tag))]
    at = names.index("Name 3")
    assert names[at - 1:at + 2] == ["not.", "Name 3", "Chapter"]
    assert not next(item for item in words.items if isinstance(item, Word) and item.text == "not.").main
    QTest.mouseClick(words.viewport(), Qt.LeftButton, Qt.NoModifier, middle_of(words, "Drowned").toPoint())
    assert editor.place == pytest.approx(start + 5.5) and words.items[words.now].text == "Drowned"
    editor.go_to(start + 12)
    assert words.now is None                    # nothing is said there
    QTest.mouseClick(words.viewport(), Qt.LeftButton, Qt.NoModifier, middle_of(words, "Name 3").toPoint())
    assert editor.place == start


def test_dragging_a_selection(editor):  # noqa: F811
    _, words = with_words(editor)
    view, before = words.viewport(), editor.place
    drag(view, middle_of(words, "The"), middle_of(words, "Drowned"))
    assert words.chosen_text() == "The Drowned" and words.bubble.isVisible()
    drag(view, words._ends()[1].center(), middle_of(words, "Bell."))
    assert words.chosen_text() == "The Drowned Bell"
    drag(view, words._ends()[0].center(), middle_of(words, "Drowned"))
    assert words.chosen_text() == "Drowned Bell"
    drag(view, words._ends()[0].center(), words._ends()[0].center())        # only a click on it
    assert words.chosen_text() == "Drowned Bell" and editor.place == before
    editor.words.show_items(words.items[:-1] + [Gap(1, "~ x")])             # other text, with the same words in it
    drag(view, middle_of(words, "not."), middle_of(words, "Three."))
    assert words.chosen_text() == "not. Chapter Three"                      # without the tag between them


def test_a_word_is_marked_when_it_is_said(editor):  # noqa: F811
    _, words = with_words(editor)
    row = next(number for number, word in enumerate(words.words) if words.items[word].text == "Drowned")
    time_of, now = words.times[row], lambda: words.items[words.now].text
    words.show_place(time_of - 0.08, True)
    assert now() != "Drowned"
    words.show_place(time_of, True)
    assert now() == "Drowned"
    drag(words.viewport(), middle_of(words, "Bell."))
    assert editor.place == words.times[row + 1] and words.items[words.now].text == "Bell."


def test_the_marked_word_follows_the_clock(editor):  # noqa: F811
    """The player only tells its place a few times a second. A word that begins in between is marked when it begins."""
    _, words = with_words(editor)
    row = next(number for number, word in enumerate(words.words) if words.items[word].text == "Drowned")
    time_of, now = words.times[row], lambda: words.items[words.now].text
    place = [time_of - 0.03]
    words.clock = lambda: place[0]
    words.show_place(place[0], True)
    assert words.frames.isActive() and now() != "Drowned"
    place[0] = time_of - 0.005
    words._mark_on()
    assert now() == "Drowned"
    words.show_place(place[0], False)
    assert not words.frames.isActive()          # nothing moves while it does not play


def test_a_tag_and_its_flag_move_together(editor):  # noqa: F811
    editor.resize(900, 900)
    start, words = with_words(editor)
    view, flags = words.viewport(), editor.close_up
    target = middle_of(words, "The")
    drag(view, middle_of(words, "Name 3"), target - QPointF(4, 0), release=False)
    row, place = editor.held
    assert row == 2 and flags.holds == (row, place) and start + 1 < place <= start + 5
    names = [item.text for item in words.items if isinstance(item, (Word, Tag))]
    assert names[names.index("Name 3") - 1:][:3] == ["Three.", "Name 3", "The"]
    QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, target.toPoint())
    assert editor.chapters[2][0] == pytest.approx(place, abs=0.001) and not editor.held and not flags.holds
    editor.go_back()
    # And the other way round.
    y = flags.height() // 2
    drag(flags, QPointF(flags.x(start), y), QPointF(flags.x(start + 5.7), y), release=False)
    names = [item.text for item in words.items if isinstance(item, (Word, Tag))]
    assert names.index("Name 3") > names.index("Three.")
    QTest.mouseRelease(flags, Qt.LeftButton, Qt.NoModifier, QPoint(round(flags.x(start + 5.7)), y))
    assert editor.chapters[2][0] > start + 4


def test_the_menus_of_a_tag_and_a_word(editor, monkeypatch):  # noqa: F811
    start, words = with_words(editor)
    monkeypatch.setattr(widgets, "open_menu", lambda menu, _: menu.actions()[0].trigger())
    steps = []
    editor.stepped.connect(steps.append)
    editor.divide(editor._start_before(start + 5.5), "New chapter")
    assert editor.chapters[3][1] == "New chapter" and start + 5 < editor.chapters[3][0] <= start + 5.5
    QTest.mouseClick(words.viewport(), Qt.RightButton, Qt.NoModifier, middle_of(words, "New chapter").toPoint())
    assert editor.chapters == editor.original and steps == ["new chapter", "deleted chapter"]
    flags = editor.close_up
    QTest.mouseClick(flags, Qt.RightButton, Qt.NoModifier, QPoint(round(flags.x(start)) + 6, 6))
    assert len(editor.chapters) == 7
    editor.go_back()
    assert steps[2:] == ["deleted chapter"]         # going back is no new step


def test_the_text_follows_the_player(editor, played):  # noqa: F811
    editor.show()
    editor.table.selectRow(2)
    start, words = editor.chapters[2][0], editor.words
    editor.transcript.runs = [Run(start, start + 60, [(start + n / 4, f"word{n}") for n in range(240)])]
    editor.play_button.click()

    def in_view():
        return words.now is not None and words.viewport().rect().contains(words.seen(words.now).center().toPoint())
    bar = words.verticalScrollBar()
    for place in (10, 20, 40):
        move(editor, start + place)
        wait(lambda: not words.glide.moving)
        assert in_view() and bar.value() > 0
    assert words.home.isHidden()
    wheel(words.viewport(), 20)                     # somebody reads something else, so it stays there
    wait(lambda: not words.glide.moving)
    words.scrolled_at -= 10
    move(editor, start + 40.3)
    assert not in_view() and words.home.isVisible()
    words.home.click()
    wait(lambda: not words.glide.moving)
    assert in_view() and words.home.isHidden()
    move(editor, start + 50)
    wait(lambda: not words.glide.moving)
    assert in_view()
    wheel(words.viewport(), 1)                      # only a little, so it goes on by itself
    wait(lambda: not words.glide.moving)
    words.scrolled_at -= 10
    assert in_view() and words.away
    move(editor, start + 50.3)
    assert not words.away
    wheel(words.viewport(), 20)
    editor.go_to(start + 30)
    wait(lambda: not words.glide.moving)
    assert in_view() and words.home.isHidden()


def test_how_much_text_there_is(editor):  # noqa: F811
    """What is far away in the book stays away, also if hardly anything near the player is transcribed."""
    editor.show()
    editor.duration = 9000
    editor.transcript.runs = [Run(0, 100, [(at, "far") for at in range(100)]),
                              Run(3900, 5000, [(at, "near") for at in range(3900, 5000)])]
    editor.go_to(4000)
    assert editor.stretch == (4000 - BACK, 4000 + AHEAD)
    times = [item.time for item in editor.words.items if item.time is not None]
    assert min(times) >= 3900 and max(times) <= 4000 + AHEAD + 1


def test_dragging_a_flag_by_its_label(editor, played):  # noqa: F811
    """The flag keeps its distance to the mouse, and does not jump to it."""
    editor.resize(900, 800)
    editor.table.selectRow(2)
    view, start = editor.close_up, editor.chapters[2][0]
    wait(lambda: view.pauses and not view.glide.moving, 20)
    QApplication.processEvents()
    flag, grabbed = view.x(start), view.x(start) + 30
    y = next(y for y in range(view.height()) if view.flag_at(QPointF(grabbed, y)) == 2)
    QTest.mousePress(view, Qt.LeftButton, Qt.ShiftModifier, QPoint(round(grabbed), y))
    for far in (6, 40):
        point = QPointF(round(grabbed) + far, y)
        QApplication.sendEvent(view, QMouseEvent(QMouseEvent.MouseMove, point, view.mapToGlobal(point), Qt.NoButton,
                                                 Qt.LeftButton, Qt.ShiftModifier))
        assert view.x(view.holds[1]) == pytest.approx(flag + far, abs=1)
    QTest.mouseRelease(view, Qt.LeftButton, Qt.ShiftModifier, point.toPoint())
    assert editor.chapters[2][0] == pytest.approx(view.time(flag + 40), abs=0.1)


def test_what_somebody_reads_is_not_taken_away(editor, played):  # noqa: F811
    editor.show()
    editor.duration = 9000
    editor.transcript.runs = [Run(0, 9000, [(at, "word") for at in range(0, 9000)])]
    editor.go_to(1000)
    editor.play_button.click()
    wheel(editor.words.viewport(), 100)
    for place in range(1000, 2000, 50):
        move(editor, place)
    assert editor.words.away and editor.words.items[0].time <= 700 and editor.words.items[-1].time > 2000
    editor.words.home.click()
    assert not editor.words.away


def test_the_text_still_follows_after_a_change_of_its_size(editor, played):  # noqa: F811
    editor.show()
    editor.table.selectRow(2)
    start, words = editor.chapters[2][0], editor.words
    editor.transcript.runs = [Run(start, start + 60, [(start + n / 4, f"word{n}") for n in range(240)])]
    editor.play_button.click()
    move(editor, start + 20)
    assert words.glide.moving
    editor.resize(editor.width() - 60, editor.height())     # while it is on its way
    QApplication.processEvents()
    wait(lambda: not words.glide.moving)
    assert words.viewport().rect().contains(words.seen(words.now).center().toPoint())


def test_a_higher_transcript(window, tmp_path, monkeypatch):  # noqa: F811
    kept = {}
    monkeypatch.setattr(widgets, "load", lambda name, usual: kept.get(name, usual))
    monkeypatch.setattr(widgets, "save", kept.__setitem__)
    book, _ = reading(tmp_path / "a.wav", 3)
    editor = ChapterEditor(book)
    editor.show()
    handle, high = editor.findChildren(widgets.Handle)[0], editor.words.height()
    drag(handle, QPoint(50, 4), QPoint(50, -76))         # it is above the text, so up makes that higher
    assert editor.words.height() == high + 80 and list(kept.values()) == [high + 80]
    again = ChapterEditor(book)
    assert again.words.height() == high + 80


def test_both_times_go_on_together(editor):  # noqa: F811
    start, seen = editor.chapters[1][0], []
    for step in range(30):
        editor.go_to(start + step / 10)
        seen.append((editor.time.text(), editor.time_in_book.text()))
    assert len(set(seen)) == len({time for time, _ in seen}) == 3
    assert "." not in seen[0][1] and " in the book" in seen[0][1] and seen[0][1].endswith("%")


def test_enough_around_what_is_transcribed():
    around = transcript.with_context
    long, short = [Pause(80, 81), Pause(126, 127.4)], [Pause(n, n + 0.45) for n in range(1, 300, 4)]
    known = sorted(long + short, key=lambda pause: pause.start)
    # 4 seconds that are left over: with what is before and after it, from one longer pause to another.
    first, last = around(100, 104, [Pause(91, 91.8), Pause(98, 98.4), Pause(112, 113)])
    assert (first, last) == (pytest.approx(91.4), 112.5)
    # Without a longer one, a short pause is better than the middle of a word.
    first, last = around(100, 104, short)
    assert any(pause.start < first < pause.end for pause in short) and 85 < first < 97 and 107 < last < 120
    assert around(100, 104, []) == (92, 112)
    # Enough by itself, and in long pauses already.
    assert around(80.5, 126.5, known) == (80.5, 126.5)
    assert around(80.5, 124, long, 125)[1] == 125 and around(1, 40, known, 127)[0] == 0
    assert around(50, 80.5, known)[0] < 47.1 and around(50, 80.5, known)[1] == 80.5
    assert around(5, 9, known, 14) == (0, 14)


def test_no_two_words_at_one_moment(tmp_path, monkeypatch):
    by = [(4.53, "1,"), (5.12, "by"), (5.12, "Terry"), (5.43, "Goodkind.")]
    assert transcript.apart(by) == [(4.53, "1,"), (4.97, "by"), (5.12, "Terry"), (5.43, "Goodkind.")]
    # With a pause right before them, the next one moves instead.
    assert transcript.apart(by, [Pause(4.8, 5.12)])[1:3] == [(5.12, "by"), (5.27, "Terry")]
    crowd = [(1, "a"), (1.1, "b"), (1.1, "c"), (1.12, "d"), (1.13, "e"), (1.2, "f"), (1.2, "g")]
    for known in (crowd, [(0, "a"), (0, "b")], [(3, "a"), (3, "b"), (3, "c")], [(5, "a")], []):
        times = [time for time, _ in transcript.apart(known)]
        assert len(times) == len(known) and all(one < two for one, two in zip(times, times[1:]))
    # Those in a transcript of before are put right too.
    monkeypatch.setattr(transcripts, "folder", tmp_path)
    book = Book(path=tmp_path / "a.m4b")
    transcripts.save(book, Transcript([Run(0, 9, by)]))
    assert [time for time, _ in transcripts.load(book).runs[0].words] == [4.53, 4.97, 5.12, 5.43]


def test_other_words_for_a_stretch():
    words = [(n, f"w{n}") for n in range(1, 20)]
    known = Transcript([Run(0, 12, words[:11]), Run(12.5, 20, words[12:])])
    before = known.taken(5, 14)
    assert [(run.start, run.end, len(run.words)) for run in before] == [(5, 12, 7), (12.5, 14, 1)]
    known.put(5, 14, [Run(5, 14, [(6, "new")])])
    assert [text(run) for run in known.runs] == ["w1 w2 w3 w4 new w14 w15 w16 w17 w18 w19"]
    known.put(5, 14, before)
    assert [(run.start, run.end) for run in known.runs] == [(0, 12), (12.5, 20)] and known.runs[0].words == words[:11]
    known.put(0, float("inf"))
    assert not known.runs


def menu_of(editor, monkeypatch):
    """{text: action} of what the right mouse button shows on the words, with the models as 'more > name'."""
    shown = {}

    def look(menu, point):
        for action in menu.actions():
            shown[action.text()] = action
            for model in action.menu().actions() if action.menu() else ():
                shown["> " + model.text()] = model
        shown["menu"] = menu
    monkeypatch.setattr(widgets, "open_menu", look)
    editor.words.word_menu.emit(QPoint())
    return shown


def test_transcribing_again(editor, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(transcripts, "folder", tmp_path / "transcripts")
    start, words = with_words(editor)
    old, chapters, steps = editor.transcript.as_list(), list(editor.chapters), []
    editor.stepped.connect(steps.append)
    row = [words.items[number].text for number in words.words].index("The")
    words.choose((row, row + 2))
    said = Heard.of("not. The Drowned Hell.", [(3, 3.3, "The"), (3.5, 3.9, "Drowned"), (4.2, 4.6, "Hell.")])
    kept = {}
    monkeypatch.setattr(widgets, "load", lambda name, usual: kept.get(name, usual))
    monkeypatch.setattr(widgets, "save", kept.__setitem__)
    engines = [(Engine(OSError("no memory")), "Small"), (Engine(said), "Large & new")]
    monkeypatch.setattr(listen_dialog, "ready_engines", lambda book: engines)
    monkeypatch.setattr(transcript, "HOLE", 99)
    menu = menu_of(editor, monkeypatch)
    assert "Copy" in menu and any("the selection again (about 1" in name for name in menu)
    assert menu["> Small"].isChecked() and not menu["> Large && new"].isChecked()       # the first is that of the last search
    menu["> Small"].trigger()
    assert editor.reading.isVisibleTo(editor) and "%" in editor.about_words.text()
    assert editor.hearing.busy and editor.transcript.as_list() == old and "Small" in editor.about_words.text()
    assert "Stop transcribing" in menu_of(editor, monkeypatch) and words.busy
    wait(lambda: not editor.hearing.busy, 20)
    assert editor.transcript.as_list() == old and "no memory" in editor.note.text() and not steps and not words.busy
    assert editor.reading.isHidden()
    menu_of(editor, monkeypatch)["> Large && new"].trigger()
    wait(lambda: not editor.hearing.busy, 20)
    now = " ".join(text(run) for run in editor.transcript.runs)
    assert "Hell." in now and "Bell." not in now and now.startswith("He did not. Chapter Three.") and steps == ["transcribed again"]
    assert transcripts.load(editor.book).as_list() == editor.transcript.as_list() and editor.chapters == chapters
    assert any(isinstance(item, Word) and item.text == "Hell." for item in words.items)
    editor.go_back()
    assert editor.transcript.as_list() == old == transcripts.load(editor.book).as_list()
    editor.go_on()
    assert "Hell." in text(editor.transcript.runs[-1])
    editor.go_back()
    assert menu_of(editor, monkeypatch)["> Large && new"].isChecked()       # used last, so a click on the entry uses it

    # A single word that is not heard this time stays.
    engines[1] = Engine(Heard("")), "Large & new"
    words.choose((row + 2, row + 2))
    menu_of(editor, monkeypatch)["> Large && new"].trigger()
    wait(lambda: not editor.hearing.busy, 20)
    assert editor.transcript.as_list() == old and "stayed" in editor.note.text()
    words.choose(None)
    engines[:] = engines[:1]
    assert not any(name.startswith("> ") for name in menu_of(editor, monkeypatch))      # there is nothing to choose

    # Without a selection it is about what is in view.
    assert not words.chosen and any("what is in view again" in name for name in menu_of(editor, monkeypatch))
    menu_of(editor, monkeypatch)["Clear the transcript of this book"].trigger()
    assert not editor.transcript.runs and not words.words and not list((tmp_path / "transcripts").iterdir())
    menu = menu_of(editor, monkeypatch)
    assert not menu["Clear the transcript of this book"].isEnabled() and not any("again" in name for name in menu)
    editor.go_back()
    assert editor.transcript.as_list() == old and editor.chapters == chapters and not editor.is_changed


def test_only_what_was_asked_for_is_replaced():
    run = Run(10, 20, [(n + 10, word) for n, word in enumerate("He saw the bell in the cold lake and left".split())])
    heard = [(n + 10.2, word) for n, word in enumerate("She saw the well in the old lake and wept".split())]
    new = transcript.replaced(run, heard, 13, 14)
    assert new.words == [(13.2, "well")] and (new.start, new.end) == (13, 14)
    new = transcript.replaced(run, heard, 16, 18)
    assert [word for _, word in new.words] == ["old", "lake"]
    assert [word for _, word in transcript.replaced(run, heard, 19, 20).words] == ["wept"]
    # What was missed beside it comes along, and nothing from before the run.
    more = [(8, "Then"), (9, "so"), *heard[:4], (13.6, "of"), (13.8, "gold"), *heard[4:], (22, "again")]
    new = transcript.replaced(run, more, 13, 14)
    assert [word for _, word in new.words] == ["well", "of", "gold"] and new.end <= 14
    assert [word for _, word in transcript.replaced(run, more, 10, 11).words] == ["She"]
    assert [word for _, word in transcript.replaced(run, more, 19, 20).words] == ["wept"]
    assert not transcript.replaced(run, [], 13, 14).words
    run, heard = Run(0, 5, [(1, "a"), (2, "man"), (3, "child"), (4, "ran")]), [(1, "a"), (2, "man-child"), (3.8, "ran")]
    assert transcript.replaced(run, heard, 2, 3).words == [(2, "man")]
    run, heard = Run(0, 5, [(1, "a"), (2, "God"), (3, "stile"), (4, "ran")]), [(1, "a"), (2.6, "god-style"), (4, "ran")]
    assert transcript.replaced(run, heard, 3, 4).words == [(2.6, "style")]


def test_back_to_the_start_of_a_sentence():
    known = [Pause(5, 6), Pause(9, 9.4), Pause(30, 31)]
    assert transcript.sentence_edge(12, -1, known) == 5.5 and transcript.sentence_edge(5.2, -1, known) == 5.2
    assert transcript.sentence_edge(12, 1, known) == 12 and transcript.sentence_edge(25, 1, known) == 30.5
    assert ChapterEditor._stretch(SimpleNamespace(transcript=SimpleNamespace(runs=[Run(0, 12)]), duration=100), MORE, 12, known) == (
        5.5, 42)


def test_an_entry_with_a_menu_can_be_clicked(window):  # noqa: F811
    menu, others, done = widgets.DirectMenu(), QMenu(), []
    entry = menu.addAction("Again", lambda: done.append("usual"))
    others.addAction("Other", lambda: done.append("other"))
    entry.setMenu(others)
    menu.popup(QPoint(50, 50))
    QTest.mouseClick(menu, Qt.LeftButton, Qt.NoModifier, menu.actionGeometry(entry).center())
    assert done == ["usual"] and not menu.isVisible()
    menu.popup(QPoint(50, 50))
    menu.setActiveAction(entry)
    QTest.keyClick(menu, Qt.Key_Return)
    assert done == ["usual"] * 2


def test_a_long_part_is_divided():
    known = [Pause(n, n + 1) for n in range(5, 200, 11)]
    for some in (known, []):
        spots = ChapterEditor._pieces(3, 190, some)
        assert spots[0].listen == 3 and spots[-1].listen + spots[-1].length == pytest.approx(190)
        assert all(3 < spot.length <= 28 for spot in spots) and all(
            one.listen < two.listen <= one.listen + one.length + 1e-6 for one, two in zip(spots, spots[1:]))


def test_what_transcribes(window, tmp_path, monkeypatch):  # noqa: F811
    """The choice of the last time, but only if nothing has to be downloaded or typed first."""
    kept = {}
    monkeypatch.setattr(listen_dialog, "_saved", lambda name, usual="": kept.get(name, usual))
    monkeypatch.setattr(listen_dialog, "folder", tmp_path)
    monkeypatch.setattr(listen_dialog.graphics, "cards", lambda: [])
    monkeypatch.setattr(listen_dialog.speech.Shelf, "program", lambda *_, **__: "whisper-cli")
    book = Book(tmp_path / "a.m4b", duration=10)
    assert listen_dialog.saved_engine(book) is None
    (tmp_path / "ggml-small-q5_1.bin").write_bytes(b"x")
    engine, about = listen_dialog.saved_engine(book)
    assert engine.model.name == "ggml-small-q5_1.bin" and "this computer" in about
    (tmp_path / "ggml-dutch.bin").write_bytes(b"x")
    names = [name for _, name in listen_dialog.ready_engines(book)]
    assert names == [about, "dutch on this computer"]
    kept["with"] = "groq"
    assert listen_dialog.saved_engine(book) is None         # without a key
    kept["groq_key"] = "k"
    engine, about = listen_dialog.saved_engine(book)
    assert engine.key == "k" and engine.model in about and "Groq" in about


def test_the_model_that_was_clicked_stays(editor, monkeypatch):  # noqa: F811
    """Also for the small buttons, from the menu of one of them or from that of the words."""
    kept, used, shown = {}, [], {}
    monkeypatch.setattr(widgets, "load", lambda name, usual: kept.get(name, usual))
    monkeypatch.setattr(widgets, "save", kept.__setitem__)
    engines = [(object(), "Small"), (object(), "Large & new")]
    monkeypatch.setattr(listen_dialog, "ready_engines", lambda book: engines)
    monkeypatch.setattr(listen_dialog, "saved_engine", lambda book: engines[0])
    monkeypatch.setattr(editor, "_hear", lambda engine, name, *_, **__: used.append(name))

    def look(menu, point):
        shown.clear()
        shown.update({action.text(): action for action in menu.actions()})
        shown.update({"> " + model.text(): model for action in menu.actions() if action.menu() for model in action.menu().actions()})
        shown["menu"] = menu
    monkeypatch.setattr(widgets, "open_menu", look)
    editor.show()
    editor.go_to(100)
    QTest.mouseClick(editor.words.viewport(), Qt.RightButton, Qt.NoModifier, find(editor.words, HERE))
    assert "+ 30s from here" in shown and shown["> Small"].isChecked() and not used
    assert shown["> Small"].actionGroup().isExclusive()     # so it has a dot, because only one can be chosen
    shown["> Large && new"].trigger()
    editor.words.show_busy(None)
    press(editor, HERE)
    editor.words.show_busy(None)
    QTest.mouseClick(editor.words.viewport(), Qt.RightButton, Qt.NoModifier, find(editor.words, HERE))
    assert shown["> Large && new"].isChecked()
    shown["+ 30s from here"].trigger()
    assert used == ["Large & new"] * 3
    engines.pop()                       # that model was deleted
    editor.words.show_busy(None)
    press(editor, HERE)
    assert used[-1] == "Small"


def test_the_box_in_the_heading_stays_there(editor):  # noqa: F811
    editor.show()
    old = list(editor.chapters)
    for gone in ({old[1][0]: (old[1], "")}, None, {old[1][0]: (old[1], "")}):
        editor.show_chapters(old, gone=gone)            # with it, there is a column before that of the box
        QTest.qWait(50)
        header = editor.table.horizontalHeader()
        middle = header.sectionViewportPosition(LOCK) + header.sectionSize(LOCK) / 2
        assert abs(editor.all_box.geometry().center().x() - middle) <= 2


def test_ticks_in_the_middle(editor):  # noqa: F811
    editor.show()
    table = editor.table
    room = table.visualRect(table.model().index(2, LOCK))
    QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier, room.center())
    assert editor.locked == {editor.chapters[2][0]}
    QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier, room.center())
    assert not editor.locked
    QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(room.left() + 3, room.center().y()))
    assert not editor.locked


def test_without_chapters_or_ffmpeg(window, tmp_path):  # noqa: F811
    book, _ = reading(tmp_path / "a.wav", 3)
    editor = ChapterEditor(book, TOOLS)
    assert editor.play_button.isEnabled() and not editor.to_next.isEnabled()
    editor.go_to(30)
    assert "0:00:30" in editor.time.text()
    editor.stop()
    editor = ChapterEditor(book)
    assert not editor.play_button.isEnabled() and BEFORE not in pills(editor) and HERE not in pills(editor)
    editor.stop()


def test_the_keys_belong_to_the_page(window, tmp_path, monkeypatch):  # noqa: F811
    """On the page with the tags, the space bar does what it always does."""
    book, _ = reading(tmp_path / "a.wav", 3)
    book.chapters = [(0, "One"), (20, "Two")]
    dialog, pressed = TagEditor([book], window), []
    dialog.show()
    dialog.activateWindow()
    monkeypatch.setattr(dialog.chapters, "play", lambda: pressed.append("play"))
    dialog.tabs.setCurrentIndex(0)
    dialog.setFocus()
    QTest.keyClick(dialog, Qt.Key_Space)
    assert not pressed
    dialog.tabs.setCurrentIndex(1)
    QApplication.processEvents()
    QTest.keyClick(dialog.chapters.table, Qt.Key_Space)
    assert pressed == ["play"]
    dialog.chapters.set_names(["Other"])
    button = dialog.chapters.undo_button               # reached with Tab
    button.setFocus(Qt.TabFocusReason)
    QTest.keyClick(button, Qt.Key_Space)
    wait(lambda: len(dialog.chapters.past) == 2)
    assert pressed == ["play"]
    dialog.reject()


def test_a_low_screen(window, tmp_path):  # noqa: F811
    book, _ = reading(tmp_path / "a.wav", 3)
    dialog = TagEditor([book], window, start="chapters")
    dialog.show()
    dialog.resize(800, 560)
    QApplication.processEvents()
    room = dialog.tabs.widget(1)
    assert dialog.height() == 560 and room.verticalScrollBar().maximum() > 0
    room.ensureWidgetVisible(dialog.chapters.words)
    assert not dialog.chapters.words.visibleRegion().isEmpty()
    dialog.reject()


# ---------------------------------------------------------------- chapters that were snapped, and warning signs

def snapped_far(editor):
    """Chapter 4 went 12 seconds further than those around it, and chapter 6 a little."""
    old = list(editor.chapters)
    new = [(start + {3: 12, 5: 0.2}.get(row, 2 * bool(row)), name) for row, (start, name) in enumerate(old)]
    editor.show_chapters(new, was=editor.moved_from([start for start, _ in old], [start for start, _ in new]),
                         doubtful={new[3][0]: chapter_fit.about_move(12)}, what="snap all to pauses")
    return old, new


def test_the_old_start_beside_the_new_one(editor, played):  # noqa: F811
    editor.show()
    old, new = snapped_far(editor)
    review, view = editor.review, editor.close_up
    assert [row for row, _ in view.olds] == [1, 2, 3, 4, 6, 7]          # nobody hears a fifth of a second
    editor.next_to_check()
    assert editor._row() == 3 and review.text.text() == "“Name 4” moved 12 s later, unlike the chapters around it."
    assert review.next_button.isHidden() and not review.back_button.isHidden()
    wait(lambda: not view.glide.moving)
    [place] = [place for row, _, place in view.old_marks() if row == 3]
    QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, place.center().toPoint())
    assert editor.place == old[3][0] and editor._row() == 2             # the chapter before it is there now
    assert "“Name 4”" in review.text.text() and review.other_button.text() == "Go to the new start"
    review.other_button.click()
    assert editor.place == new[3][0] and review.other_button.text() == "Go to the old start"
    review.back_button.click()
    assert editor.chapters[3] == old[3] and editor.place == old[3][0] and not editor.doubtful
    assert 3 not in [row for row, _ in view.olds]
    editor.go_back()
    assert editor.chapters == new and editor.doubtful and 3 in [row for row, _ in view.olds]
    editor.table.selectRow(3)
    review.right_button.click()
    assert editor.chapters == new and not editor.doubtful and 3 not in [row for row, _ in view.olds] and editor.locked == {new[3][0]}
    assert editor._row() == 4 and "moved 2.0 seconds later" in review.text.text() and review.next_button.text() == "Next (4)"
    editor.go_back()
    assert editor.doubtful
    review.all_back_button.click()
    assert editor.chapters == old and not editor.doubtful and review.isHidden() and not view.olds
    editor.go_back()
    review.all_right_button.click()
    assert editor.chapters == new and not editor.doubtful and not editor.was and review.isHidden()


def test_an_old_start_stays_while_its_chapter_is_changed(editor):  # noqa: F811
    old, new = snapped_far(editor)
    editor.table.selectRow(3)
    editor.nudge(1)
    assert editor.was[editor.chapters[3][0]][0] == old[3][0] and "“Name 4”" in editor.review.text.text()
    editor.show_new([(0, "One"), (90, "Two")], "")
    assert all(was.chosen for was in editor.was.values())


def test_snapping_says_what_can_be_heard(editor):  # noqa: F811
    editor.chapters[2:3] = [(editor.true[2] + 0.3, "Name 3")]
    editor.fit()
    wait(lambda: not editor.work.busy, 30)
    assert editor.note.text().startswith("6 chapters moved to a pause. 1 other moved less than half a second.")
    assert len(editor.close_up.olds) == 6 and not editor.review.isHidden()


@pytest.mark.parametrize("numbers, text", [     # chapters, verified, moved, little, unclear, far, whole
    ((9, set(range(1, 9)), 0, 0, 0, [], False), "Nothing moved, because all chapters are verified."),
    ((20, set(range(13)), 0, 0, 0, [], False), "Nothing moved, because the chapters start at a pause already. 13 verified chapters stayed."),
    ((20, set(range(13)), 0, 0, 2, [], False), "Nothing moved. 2 had no pause nearby and stayed. 13 verified chapters stayed."),
    ((9, {3}, 6, 1, 0, [], True), "6 chapters moved to a pause. 1 other moved less than half a second. 1 verified chapter stayed."),
    ((9, set(), 0, 1, 1, [], True), "1 chapter moved less than half a second. The pause at 1 of them is not clear."),
    ((9, set(), 3, 0, 0, [2, 4], True), "3 chapters moved to a pause. Chapters 3 and 5 moved a lot, unlike the chapters around them."),
    ((9, {0}, 5, 0, 0, [], False), "The times do not seem to be of this recording, so each chapter went to a pause nearby. 5 moved. 1 verified chapter stayed."),
])
def test_what_snapping_did(numbers, text):
    assert chapter_editor.about_snap(*numbers) == text


@pytest.mark.parametrize("long", [False, True])
def test_snapping_does_not_make_the_list_gray_for_a_moment(editor, monkeypatch, long):  # noqa: F811
    editor.show()
    # On a busy computer, finding the pauses can take so long that the list does turn gray.
    editor._know(pauses.everywhere(editor.book, TOOLS))
    snap, go_on = chapter_fit.snap, threading.Event()
    monkeypatch.setattr(chapter_fit, "snap", lambda *values: go_on.wait(30) and snap(*values))
    old, turned_gray = list(editor.chapters), []

    class Watch(QObject):
        def eventFilter(self, watched, event):
            if event.type() == QEvent.EnabledChange and not watched.isEnabled():
                turned_gray.append(watched)
            return False
    watch = Watch()
    for thing in (editor.table, editor.fit_button, editor.listen_button, editor.names_button, editor.add_button, editor.all_box):
        thing.installEventFilter(watch)
    editor.fit()
    assert editor.work.busy
    # It cannot be used meanwhile, although it looks so.
    table = editor.table
    QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier, table.visualRect(table.model().index(2, LOCK)).center())
    editor.names_button.setFocus()
    QTest.keyClick(editor.names_button, Qt.Key_Space)
    assert not editor.locked and editor.chapters == old
    if long:
        wait(lambda: editor.cursor().shape() == Qt.BusyCursor, 20)
        assert editor.work.busy
    go_on.set()
    wait(lambda: not editor.work.busy, 30)
    assert not turned_gray and editor.fit_button.text() == chapter_editor.FIT and editor.chapters != old
    assert editor.cursor().shape() == Qt.ArrowCursor
    QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier, table.visualRect(table.model().index(2, LOCK)).center())
    assert len(editor.locked) == 1


def test_reading_a_long_book_can_be_seen_and_stopped(editor, monkeypatch):  # noqa: F811
    def slow(book, tools, progress):
        for part in range(1000):
            tools.go_on()
            time.sleep(0.02)
            progress(part / 1000)
    monkeypatch.setattr(pauses, "everywhere", slow)
    editor.fit()
    wait(lambda: editor.fit_button.text() == "Stop", 10)
    assert not editor.table.isEnabled() and editor.reading.isVisibleTo(editor)
    editor.fit_button.click()
    assert editor.table.isEnabled() and "Stopped" in editor.note.text() and editor.fit_button.text() == chapter_editor.FIT
    editor.fit()
    QTest.mouseClick(editor.fit_button, Qt.LeftButton)          # also before it can be seen
    assert not editor.work.busy and "Stopped" in editor.note.text()
    editor.all_box.click()
    editor.fit()
    assert not editor.work.busy and editor.note.text() == "Nothing moved, because all chapters are verified."


def test_the_line_at_the_bottom_stays_one_line(editor):  # noqa: F811
    editor.show()
    editor.note.setText("Short.")
    QApplication.processEvents()
    high = editor.note.height()
    long = "A long text about what happened. " * 30
    editor.note.setText(long)
    QApplication.processEvents()
    assert editor.note.height() == high and editor.note.text() == long and QLabel.text(editor.note).endswith("…")
    assert "about what happened" in editor.note.toolTip()


def test_a_lock_says_that_a_chapter_is_right(editor):  # noqa: F811
    old, new = snapped_far(editor)
    sign = lambda row: not editor.table.item(row, chapter_editor.START).icon().isNull()     # noqa: E731
    assert sign(3) and not sign(1)          # those that the bar goes through, first the doubtful ones
    editor.table.item(3, LOCK).setCheckState(Qt.Checked)
    assert editor.locked == {new[3][0]} and not editor.doubtful and not sign(3) and sign(1)
    editor.table.selectRow(1)
    editor.review.back_button.click()
    assert editor.chapters[1] == old[1] and old[1][0] in editor.locked and not sign(1)
    assert editor.all_box.checkState() == Qt.PartiallyChecked
    editor.all_box.click()
    assert len(editor.locked) == 8 and not editor.was and editor.review.isHidden() and editor.all_box.checkState() == Qt.Checked
    editor.apply(editor.book)
    assert editor.book.locks == editor.locked
    editor.all_box.click()
    assert not editor.locked and editor.all_box.checkState() == Qt.Unchecked
    editor.go_back()
    assert len(editor.locked) == 8


def test_what_the_buttons_in_the_bar_say(editor):  # noqa: F811
    old, new = snapped_far(editor)
    review = editor.review
    editor.table.selectRow(3)
    assert chapter_editor.time_text(old[3][0]) in review.back_button.toolTip() and chapter_editor.time_text(new[3][0]) in review.right_button.toolTip()
    assert "1 with" not in review.all_back_button.toolTip() and "moved" in review.all_back_button.toolTip()
    # One that was not heard has nothing to go back to.
    editor.show_chapters(old, doubtful={old[2][0]: "This title was not heard here."}, was={})
    editor.table.selectRow(2)
    assert review.back_button.isHidden() and not review.change_button.isHidden() and all(
        button.toolTip() for button in review.findChildren(QPushButton) if not button.isHidden())
    review.delete_button.click()
    assert old[2] not in editor.chapters and review.isHidden()


def test_the_lock_of_the_selected_chapter(editor):  # noqa: F811
    editor.show()
    table = editor.table
    table.selectRow(2)
    for locked in ({editor.chapters[2][0]}, set()):
        QApplication.processEvents()        # the columns can move a little
        room = table.visualRect(table.model().index(2, LOCK))
        QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier, room.center())
        QTest.qWait(QApplication.doubleClickInterval() + 20)        # else the second one is a double click
        assert editor.locked == locked


def test_the_editor_shows_what_check_books_says(window, tmp_path):  # noqa: F811
    book, _ = reading(tmp_path / "a.wav", 3)
    book.chapters = [(0, "One"), (60, "Two"), (120, "Three"), (121, "Four")]
    book.unsure, book.lost = {60: "Unclear."}, ("Not heard: 5.", 5)

    def about():
        return [remark.text for _, remark in checks.check([book], {"chapters"})]
    assert len(about()) == 3
    dialog = TagEditor([book], window, start="chapters", tools=TOOLS)
    chapters, review = dialog.chapters, dialog.chapters.review
    assert "“Two”: Unclear." in review.text.text() and not review.isHidden()
    review.right.emit()
    assert "“Three”: It is shorter than 3 seconds." in review.text.text()
    review.right.emit()
    assert "Not heard: 5." in review.text.text()
    review.right.emit()
    assert review.isHidden() and chapters.locked == {60, 120} and not chapters.doubtful
    dialog.undo()
    assert "Not heard: 5." in review.text.text()
    dialog.undo(redo=True)
    dialog.accept()
    assert not about() and book.locks == {60, 120} and not book.unsure
    # Without coming from there, only what nobody was sure about needs a look.
    book.lock(())
    plain = TagEditor([book], window, tools=TOOLS)
    assert len(about()) == 1 and plain.chapters.review.isHidden()


def test_a_long_chapter_that_is_right(window):  # noqa: F811
    chapters = [(0, "One"), (600, "Two"), (1200, "Three"), (1200 + 4 * 3600, "Four")]
    odd = checks.odd_chapters(chapters, 17000)
    assert odd.long == (2, 4 * 3600) and list(odd.why(chapters)) == [1200]
    assert not checks.odd_chapters(chapters, 17000, {1200}).long
