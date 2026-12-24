"""Tests for the player below the chapters, its close-up, and the words that the reader says."""

import time

import pytest
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QFontInfo, QMouseEvent, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from converter.audio.engine import Book
from converter.audio.listening import Spot
from converter.audio.pauses import Pause
from converter.audio.stream import Stream
from converter.audio.transcript import Run, Transcript, timed
from converter.books import transcripts
from converter.window import listen_dialog, sound
from converter.window.chapter_editor import LOCK, ChapterEditor
from converter.window.chapter_player import BookBar
from converter.window.dialogs import TagEditor
from converter.window.transcript_bar import BEFORE, BUSY, HERE, LABEL, MORE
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
    assert taken(Stream(book, 10.5, TOOLS, 8000, 1)) == whole[round(10.5 * 8000) * 2:]
    assert taken(Stream(book, 3, TOOLS, 8000, 1, until=6)) == whole[3 * 16000:6 * 16000]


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
    """Plays at once whatever it gets, except for the last 1000 bytes."""

    class _Named:
        def __init__(self, name):
            self.name = name

    def __init__(self):
        self.got, self.problem = b"", "NoError"

    def start(self):
        return self

    def write(self, piece):
        self.got += piece
        return len(piece)

    def bufferSize(self):
        return 16000

    def bytesFree(self):
        return 15000

    def state(self):
        return self._Named("IdleState")

    def error(self):
        return self._Named(self.problem)

    def reset(self):
        pass


def test_the_place_is_what_is_heard(window, tmp_path, monkeypatch):  # noqa: F811
    sink, player, places, ends = Sink(), sound.Sound(), [], []
    monkeypatch.setattr(sound, "open_sink", lambda: (sink, 8000, 1))
    player.moved.connect(places.append)
    player.ended.connect(ends.append)
    book = recording(tmp_path / "a.wav", [20])
    player.play(book, TOOLS, 5, until=8)
    wait(lambda: ends, 20)
    assert ends == [""] and len(sink.got) == 3 * 16000 and not player.playing
    assert places == sorted(places) and places[0] >= 5 and places[-1] == pytest.approx(8 - 1000 / 16000)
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


def test_what_listening_heard():
    memory = {"small": {Spot(9.6, 10): "Chapter won.", Spot(50, 50): "And so"}, "voiceless": [Pause(1, 2)],
              "large": {Spot(9.6, 10): "Chapter One."}}
    known = Transcript()
    assert known.add_heard(memory) and not known.add_heard(memory)
    assert [text(run) for run in known.runs] == ["Chapter One.", "And so"]
    again = Transcript.from_list(known.as_list())
    assert again.as_list() == known.as_list()


def test_words_are_kept(tmp_path, monkeypatch):
    book, known = Book(tmp_path / "a.m4b", size=5), Transcript([Run(1, 9, [(1.5, "één")])])
    monkeypatch.setattr(transcripts, "folder", None)
    transcripts.save(book, known)
    assert not transcripts.load(book).runs
    monkeypatch.setattr(transcripts, "folder", tmp_path / "transcripts")
    transcripts.save(book, known)
    assert transcripts.load(book).as_list() == known.as_list()
    assert not transcripts.load(Book(tmp_path / "a.m4b", size=6)).runs      # another file
    assert not transcripts.load(Book(tmp_path / "b.m4b", size=5)).runs
    next((tmp_path / "transcripts").iterdir()).write_text("{")
    assert not transcripts.load(book).runs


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
    assert played[-1][0] == pytest.approx(starts[4] - 10) and editor._row() == 4
    assert "before the start" in editor.time.text()
    editor.play_button.click()
    assert editor.play_button.text() == "Play" and editor.place == pytest.approx(starts[4] - 10)


def test_playing_up_to_it_comes_back(editor, played):  # noqa: F811
    editor.table.selectRow(3)
    start = editor.chapters[3][0]
    editor.lead_button.click()
    assert played == [(start - 3, start)]
    move(editor, start - 1)
    editor.sound.stream = None
    editor.sound.ended.emit("")
    assert editor.place == start and editor._row() == 3
    editor.nudge(0.1)
    assert editor.place == editor.chapters[3][0] == pytest.approx(start + 0.1, abs=0.001)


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
    assert not editor.here_button.isEnabled() and not editor.close_up.movable


def test_dragging_the_flag(editor, played):  # noqa: F811
    editor.resize(900, 800)
    editor.table.selectRow(2)
    view, start, true = editor.close_up, editor.chapters[2][0], editor.true[2]
    wait(lambda: view.pauses, 20)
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


def test_the_close_up_turns(editor):  # noqa: F811
    view = editor.close_up
    editor.table.selectRow(3)
    begin = view.begin
    assert begin == pytest.approx(editor.chapters[3][0] - 20)
    editor.go_to(begin + 50)
    assert view.begin == begin
    editor.go_to(begin + 59)
    assert view.begin == pytest.approx(begin + 59 - 7.2)
    editor.go_to(editor.duration)
    assert view.begin == pytest.approx(editor.duration - 60)
    editor.go_to(0)
    assert view.begin == 0


def test_the_bar_of_the_book(window):  # noqa: F811
    bar = BookBar()
    bar.resize(1016, 22)
    chapters = [(n * 1800, f"Name {n + 1}") for n in range(40)]         # 20 hours
    bar.show_place(chapters, 3, 72000, 5400)
    assert bar.x(0) == bar.EDGE and bar.x(72000) == pytest.approx(1016 - bar.EDGE)
    assert bar.x(7200) - bar.x(5400) == pytest.approx(bar.ROOM * (1016 - 2 * bar.EDGE))
    places = [bar.x(time) for time in range(0, 72001, 100)]
    assert places == sorted(places)
    for time in (0, 100, 5400, 6000, 7200, 50000, 72000):
        assert bar.time(bar.x(time)) == pytest.approx(time)
    assert len(bar._parts()) == 40 and "Name 4" in bar.about(6000) and "0:10:00 in" in bar.about(6000)
    bar.show_place([(0, "Long"), (900, "Short")], 0, 1000, 0)           # it has enough room already
    assert bar.time(bar.x(500)) == pytest.approx(500) and bar.x(900) == pytest.approx(bar.EDGE + 0.9 * (1016 - 2 * bar.EDGE))
    bar.show_place([], -1, 0, 0)                                        # nothing is known
    assert bar.about(0) and len(bar._parts()) == 1


def test_going_to_another_chapter_on_the_bar(editor, played):  # noqa: F811
    editor.table.selectRow(1)
    QApplication.processEvents()
    bar = editor.bar
    start = editor.chapters[4][0]
    QTest.mouseClick(bar, Qt.LeftButton, Qt.NoModifier, QPoint(round(bar.x(start + 10)), 11))
    assert editor._row() == 4 and editor.chapters[4][0] < editor.place < editor._bounds(4)[1]


def pills(editor):  # noqa: F811
    return [pill.kind for _, pill in editor.words.pills]


def press(editor, kind):  # noqa: F811
    """A click on a small button in the text."""
    words = editor.words
    number = [n for n, (_, pill) in enumerate(words.pills) if pill.kind == kind][0]
    bar = words.verticalScrollBar()
    bar.setValue(round(words.pill_room(number).top()) + bar.value() - 6)
    QTest.mouseClick(words.viewport(), Qt.LeftButton, Qt.NoModifier, words.pill_room(number).center().toPoint())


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
    engine = Engine(spoken, "it was raining when she came down. " + " ".join(f"more{n}" for n in range(60)),
                    "He left.", OSError("no connection"))
    monkeypatch.setattr(listen_dialog, "saved_engine", lambda book: (engine, "a test"))
    editor.show()
    editor.table.selectRow(2)
    start = editor.chapters[2][0]
    assert pills(editor) == [LABEL, HERE]
    press(editor, HERE)
    busy = editor.words.busy
    assert busy == (HERE, pytest.approx(start)) and editor.words.spinner.isActive()
    turn, view = editor.words.turn, editor.words.viewport()
    assert QRectF(view.rect()).contains(editor.words.pill_room(1))
    wait(lambda: not editor.hearing.busy, 20)
    assert not editor.words.busy and not editor.words.spinner.isActive() and editor.words.turn >= turn
    assert pills(editor) == [BEFORE, LABEL, MORE]
    assert engine.asked[0].listen == pytest.approx(start - 0.3) and len(engine.asked) == 2
    assert engine.asked[1].listen + engine.asked[1].length == pytest.approx(start + 30)
    assert engine.asked[1].listen + 3 == pytest.approx(engine.asked[0].listen + engine.asked[0].length)
    press(editor, MORE)
    wait(lambda: not editor.hearing.busy, 20)
    assert engine.asked[2].listen == pytest.approx(start + 30 - 3)
    assert engine.asked[-1].listen + engine.asked[-1].length <= editor.duration
    assert text(transcripts.load(editor.book).runs[0]).startswith(spoken + " came down. more0 more1")

    words = editor.words
    assert not words.bubble.isVisible()
    words.setTextCursor(words._cursor(2, 4))
    assert words.chosen_text() == "The Drowned Bell" and words.bubble.isVisible()
    words.bubble.add.click()
    assert editor.chapters[2][1] == "Name 3: The Drowned Bell" and not words.bubble.isVisible()
    words.setTextCursor(words._cursor(2, 4))
    words.bubble.use.click()
    assert editor.chapters[2][1] == "The Drowned Bell"
    editor.go_back()
    editor.go_back()
    assert editor.chapters[2][1] == "Name 3"

    press(editor, BEFORE)
    wait(lambda: not editor.hearing.busy, 20)
    assert engine.asked[-1].listen + engine.asked[-1].length == pytest.approx(engine.asked[0].listen + 3)
    assert MORE not in pills(editor)        # the whole chapter is known
    press(editor, BEFORE)
    wait(lambda: not editor.hearing.busy, 20)
    assert "no connection" in editor.note.text() and not editor.words.busy and BEFORE in pills(editor)


def test_how_much_a_button_transcribes(editor):  # noqa: F811
    editor.show()
    end = editor.duration
    editor.transcript.add(12, 40, "one two three")
    editor.transcript.add(52, 60, "four five six")
    editor.transcript.add(end - 50, end - 20, "seven eight nine")
    assert [editor._pill(kind, at).seconds for kind, at in ((BEFORE, 12), (MORE, 40), (BEFORE, 52), (MORE, 60),
                                                            (HERE, 100), (MORE, end - 20))] == [12, 12, 12, 30, 30, 20]
    editor.table.selectRow(len(editor.chapters) - 1)
    form = QTextCursor(editor.words.document())
    form.setPosition(next(place for place, pill in editor.words.pills if pill.kind == MORE) + 1)
    assert form.charFormat().property(editor.words.drawer.TEXT) == "+ 20 s more"


def test_the_letters_are_in_the_middle_of_the_highlight(editor):  # noqa: F811
    if not QFontInfo(editor.font()).family():
        pytest.skip("Without fonts, as in the tests on Windows, there are only boxes instead of letters")
    editor.show()
    editor.table.selectRow(2)
    start = editor.chapters[2][0]
    editor.transcript.add(start, start + 20, "HHHH HHHH HHHH")
    editor._show_words()
    words = editor.words
    words.setTextCursor(words._cursor(1, 1))
    room, = words._rooms(*words.words[1])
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
    press(editor, HERE)
    assert editor.hearing.busy
    drawer, (place, _) = editor.words.drawer, editor.words.pills[-1]
    assert editor.words.document().characterAt(place) == "\N{OBJECT REPLACEMENT CHARACTER}"
    cursor = QTextCursor(editor.words.document())
    cursor.setPosition(place + 1)
    form = cursor.charFormat()
    assert form.objectType() == drawer.KIND and form.property(drawer.TEXT) == BUSY
    editor.words.turn = 0
    wait(lambda: editor.words.turn > 0, 10)
    press(editor, HERE)
    assert not editor.hearing.busy and not editor.words.busy and not editor.transcript.runs
    monkeypatch.setattr(listen_dialog, "saved_engine", lambda book: None)
    press(editor, HERE)
    assert "Find by listening" in editor.note.text() and not editor.hearing.busy


def test_a_click_on_a_word_goes_there(editor, played):  # noqa: F811
    editor.table.selectRow(2)
    start = editor.chapters[2][0]
    editor.transcript.add(start - 10, start - 1, "He did not look back.")
    editor.transcript.add(start, start + 20, "Chapter Three. It was raining when Maren came down.")
    editor._show_words()
    words = editor.words
    label = next(place for place, pill in words.pills if pill.kind == LABEL)
    assert words.words[4][1] < label < words.words[5][0]        # between the two pieces
    assert pills(editor) == [BEFORE, LABEL, MORE]               # nothing to transcribe in a gap of a second
    row = next(n for n, (first, after) in enumerate(words.words) if words.toPlainText()[first:after] == "raining")
    middle = words.cursorRect(words._cursor(row, row)).center() - QPoint(12, 0)
    QTest.mouseClick(words.viewport(), Qt.LeftButton, Qt.NoModifier, middle)
    assert editor.place == words.times[row]
    assert words.now == row and len(words.extraSelections()) == 1


def test_dragging_an_end_of_the_selection(editor):  # noqa: F811
    editor.show()
    editor.table.selectRow(2)
    start = editor.chapters[2][0]
    editor.transcript.add(start, start + 20, "Chapter Three. The Drowned Bell. It was raining.")
    editor._show_words()
    words = editor.words
    words.setTextCursor(words._cursor(3, 3))
    assert words.chosen_text() == "Drowned"
    view, before = words.viewport(), editor.place

    def drag(begin, end):
        QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, begin)
        QApplication.sendEvent(view, QMouseEvent(QMouseEvent.MouseMove, QPointF(end), view.mapToGlobal(QPointF(end)),
                                                 Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, end)
    _, right = words._ends()
    drag(right.center().toPoint(), words.cursorRect(words._cursor(4, 4)).center() - QPoint(3, 0))
    assert words.chosen_text() == "Drowned Bell"
    the, = words._rooms(*words.words[2])
    drag(words._ends()[0].center().toPoint(), QPointF(the.left() + 2, the.center().y()).toPoint())
    assert words.chosen_text() == "The Drowned Bell"
    drag(words._ends()[0].center().toPoint(), words._ends()[0].center().toPoint())      # only a click on it
    assert words.chosen_text() == "The Drowned Bell" and editor.place == before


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
    kept["with"] = "groq"
    assert listen_dialog.saved_engine(book) is None         # without a key
    kept["groq_key"] = "k"
    engine, about = listen_dialog.saved_engine(book)
    assert engine.key == "k" and engine.model in about and "Groq" in about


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
    assert not editor.play_button.isEnabled() and pills(editor) == [LABEL]
    editor.stop()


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
