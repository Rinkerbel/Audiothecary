"""Finding chapters with your own ears."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from converter.audio import ears
from converter.audio.pauses import Pause
from converter.books import kept_pauses
from converter.window import chapter_editor
from converter.window.listen_dialog import ListenDialog, OwnEars
from tests.test_chapter_player import editor, played, window  # noqa: F401


def test_the_next_name():
    chapters = [(0, "Opening"), (100, "Chapter 3"), (200, "Interlude"), (300, "Book 2")]
    assert ears.next_name(chapters, 50) == "Chapter 1" and ears.next_name(chapters, 250) == "Chapter 4"
    assert ears.next_name(chapters, 300) == "Chapter 4" and ears.next_name(chapters, 400) == "Book 3"
    chapters = [(0, "Chapter 2: The Pool of Tears"), (100, "7. The Garden"), (200, "20 Years Later"), (300, "Teil 4 – Ein Tag")]
    assert [ears.next_name(chapters, place) for place in (50, 150, 250, 350)] == ["Chapter 3", "8", "8", "Teil 5"]
    chapters = [(0, "Opening"), (100, "Chapter Two: The Pool of Tears"), (200, "Prologue"), (300, "Part I")]
    assert [ears.next_name(chapters, place) for place in (50, 150, 250, 350)] == ["Chapter 1", "Chapter 3", "Chapter 3", "Part 2"]
    chapters = [(0, "Opening"), (50, "Prologue"), (100, "Down the Rabbit-Hole"), (200, "Interlude"), (300, "The Pool of Tears")]
    assert [ears.next_name(chapters, place) for place in (75, 150, 250, 350)] == ["Chapter 1", "Chapter 2", "Chapter 2", "Chapter 3"]
    assert ears.full_name(" 12 ", "Chapter 4") == "Chapter 12" and ears.full_name("4. The  Road", "Chapter 4") == "4. The Road"


def test_a_round():
    pauses = [Pause(0, 1), Pause(50, 52), Pause(80, 80.7), Pause(100, 103), Pause(150, 152.5), Pause(396, 400)]
    going = ears.Round(pauses, 400)
    assert [pause.start for pause in going.pauses] == [50, 80, 100, 150]        # not the start and the end of the book
    going.shortest = 1
    chapters = [(0, "Opening")]
    assert going.go_on(chapters) and going.at.start == 50 and not going.go_back()
    going.skip()
    chapters.append((102.75, "Chapter 1"))
    assert going.go_on(chapters) and going.at.start == 150
    assert going.go_back() and going.at.start == 100 and going.row_at(chapters) == 1
    going.shortest = 0.6
    assert [pause.start for pause in going.left(chapters)] == [80, 150]
    later = ears.Round([Pause(50.004, 52.003), *pauses[2:]], 400, going.skipped)
    assert 50.004 not in [pause.start for pause in later.left(chapters)]
    many = ears.Round([Pause(n * 10, n * 10 + 1 + n / 100) for n in range(1, 101)], 3600)
    assert ears.FEWEST <= len(many.places) < 40


def test_going_through_the_pauses(editor, played, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(kept_pauses, "folder", tmp_path / "pauses")
    editor.show()
    editor.show_chapters([(0, "Opening")])
    true, bar = editor.true, editor.ears
    editor._know([Pause(start - 2, start + 0.25) for start in true[1:]])
    kept_pauses.save(editor.book, editor.pauses)
    editor.listen_yourself()
    first = editor.pauses[0].mark
    assert bar.isVisible() and not editor.review.isVisible() and editor.place == pytest.approx(first)
    assert "Pause 1 of" in bar.text.text() and bar.chapter_button.text() == "Add “Chapter 1”" and not bar.back_button.isEnabled()
    bar.chapter_button.click()
    assert editor.chapters[1] == (round(first, 3), "Chapter 1") and editor.place == pytest.approx(editor.pauses[1].mark)
    QTest.keyClick(bar.name, Qt.Key_Return)                             # nothing is written, so it is skipped
    assert len(editor.chapters) == 2 and editor.round.at is editor.pauses[2]
    bar.back_button.click()
    bar.back_button.click()
    assert bar.name.text() == "Chapter 1" and bar.skip_button.text() == "No chapter"
    bar.name.setText("Prologue")
    QTest.keyClick(bar.name, Qt.Key_Return)
    assert editor.chapters[1][1] == "Prologue" and editor.round.at is editor.pauses[2]
    bar.name.setText("7")
    QTest.keyClick(bar.name, Qt.Key_Return)
    assert editor.chapters[2][1] == "Chapter 7"
    editor.go_back()
    assert len(editor.chapters) == 2
    if editor.round:
        QTest.keyClick(bar.name, Qt.Key_Escape)
    assert editor.round is None and not bar.isVisible() and not editor.sound.playing
    assert kept_pauses.skipped(editor.book) == {round(editor.pauses[1].mark, 2)}
    kept_pauses.save(editor.book, editor.pauses)
    editor.listen_yourself()                                            # it goes on where it was
    assert editor.round.at.mark == pytest.approx(editor.pauses[2].mark, abs=0.02)


def test_choosing_your_own_ears(editor):  # noqa: F811
    window = ListenDialog(editor.book, editor.tools, parent=editor, chapters=editor.chapters)
    window.where.setCurrentIndex(window.where.findText(OwnEars.name))
    assert window.by_ear and not window.form.isRowVisible(window.local_line) and window.note.text() == OwnEars.about
    window.where.setCurrentIndex(0)
    assert window.form.isRowVisible(window.local_line) and window.form.isRowVisible(window.more) and window.note.text() != OwnEars.about
    window.where.setCurrentIndex(window.where.findText(OwnEars.name))
    window.go.click()
    assert window.result() == window.DialogCode.Accepted and window.result_ is None


def test_listening_yourself_needs_the_pauses(editor, monkeypatch):  # noqa: F811
    found = [Pause(10, 12), Pause(30, 33)]
    editor.pauses = None
    monkeypatch.setattr(kept_pauses, "of", lambda *_: found)
    monkeypatch.setattr(chapter_editor.ChapterEditor, "_begin", lambda self, job, then: then(job(self.tools, None)))
    editor.listen_yourself()
    assert editor.round.at is found[0]
