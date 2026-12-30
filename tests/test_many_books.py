"""Covers and chapters of many books at once, and the button for that."""

import shutil

import pytest
from PySide6.QtCore import QBuffer, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from test_app import drop, wait, window  # noqa: F401  (window is a fixture)
from test_engine import TOOLS, cover, digest, m4b  # noqa: F401  (fixtures)
from converter.audio import engine
from converter.audio.pauses import Pause
from converter.books import kept_pauses
from converter.window import app
from converter.window.covers_dialog import CoversDialog
from converter.window.lookup_dialog import Choice
from converter.window.snap_dialog import SnapDialog, SnapReview, snapped
from converter.window.widgets import OkCancel, picture_info


def picture(width, height, kind="PNG"):
    image, buffer = QImage(width, height, QImage.Format_RGB32), QBuffer()
    image.fill(QColor("navy"))
    painter = QPainter(image)
    for n in range(0, width, 7):
        painter.fillRect(n, n * 3 % height, 5, 90, QColor.fromHsv(n % 360, 200, 200))
    painter.end()
    buffer.open(QBuffer.WriteOnly)
    assert image.save(buffer, kind, 95 if kind == "JPEG" else -1)
    return buffer.data().data()


@pytest.fixture
def four(window, m4b, tmp_path):  # noqa: F811
    for name in "abcd":
        shutil.copy(m4b, tmp_path / f"{name}.m4b")
    drop(window, *(tmp_path / f"{name}.m4b" for name in "abcd"))
    window.table.selectAll()
    return window.table.selected_rows()


def finished(dialog):
    wait(lambda: not dialog.work.busy)
    return dialog


# ---------------------------------------------------------------- covers

def test_covers_of_many_books(window, four, monkeypatch):  # noqa: F811
    large, small, tall = picture(2000, 2000, "JPEG"), picture(300, 300, "JPEG"), picture(1800, 3200, "JPEG")
    for row, data in zip(four, (large, small, tall, b"")):
        row.book.set_cover(data)
    window._edited(four)

    def run(dialog):
        finished(dialog)
        texts = [[dialog.table.item(row, column).text() for column in (2, 3, 4)] for row in range(4)]
        assert texts[0][0].startswith("2000 × 2000, JPEG") and texts[0][1].startswith("1500 × 1500, JPEG")
        assert "small" in texts[1][2] and texts[2][2] == "It is not square." and texts[3][2] == "It has no cover."
        assert set(dialog.taken()) == {0, 2} and dialog.note.text().startswith("2 books get another cover")
        dialog.options.longest.setCurrentIndex(dialog.options.longest.findData(600))
        dialog.options._touched()
        wait(lambda: dialog.work.busy)
        finished(dialog)
        assert dialog.table.item(0, 3).text().startswith("600 × 600")
        dialog.table.selectRow(0)
        assert dialog.picture.picture.width() == 600
        dialog.table.item(2, 0).setCheckState(Qt.Unchecked)
        return True
    monkeypatch.setattr(CoversDialog, "exec", run)
    window.shrink_covers()
    assert picture_info(four[0].book.new_cover).startswith("600 × 600, JPEG")
    assert [row.book.new_cover for row in four[1:]] == [small, tall, b""]
    window.undo()
    assert four[0].book.new_cover == large


def test_covers_in_the_files_stay(window, four):  # noqa: F811
    before = [digest(row.book.path) for row in four]
    dialog = finished(CoversDialog([row.book for row in four], TOOLS, window))
    assert all("JPEG" in dialog.table.item(row, 2).text() or "PNG" in dialog.table.item(row, 2).text() for row in range(4))
    dialog.reject()
    assert [digest(row.book.path) for row in four] == before and not any(row.book.is_edited() for row in four)


def test_a_file_that_is_gone(window, four):  # noqa: F811
    four[1].book.path.unlink()
    dialog = finished(CoversDialog([row.book for row in four], TOOLS, window))
    assert "could not be read" in dialog.table.item(1, 4).text() and 1 not in dialog.results and len(dialog.results) == 3
    dialog.reject()


# ---------------------------------------------------------------- chapters

def book_with(starts, duration=7200):
    return engine.Book(None, duration=duration, chapters=[(start, f"Chapter {n}") for n, start in enumerate(starts, 1)])


def pauses_at(*marks, length=3.0):
    return [Pause(mark + 0.25 - length, mark + 0.25) for mark in marks]


def test_what_snapping_says():
    starts = [0, 1000, 2100, 3300, 4600, 6000]
    short = pauses_at(*range(50, 7200, 97), length=0.8)
    near = sorted(short + pauses_at(*(start + 2 for start in starts[1:])), key=lambda pause: pause.start)
    result, moved, farthest, remark, good = snapped(book_with(starts), near)
    assert [start for start, _ in result.chapters] == [0, *(start + 2 for start in starts[1:])]
    assert (moved, round(farthest), remark, good) == (5, 2, "", True) and not result.doubts
    # One of them goes far, unlike those beside it.
    marks = pauses_at(1002, 2102, 4602, 6002) + pauses_at(3308, length=15)
    far = sorted(short + marks, key=lambda pause: pause.start)
    result, moved, farthest, remark, good = snapped(book_with(starts), far)
    assert remark.startswith("“Chapter 4” moved 8 s.") and not good


def test_chapters_of_many_books(window, four, monkeypatch):  # noqa: F811
    asked = []

    def everywhere(book, tools, progress):
        asked.append(book.path.stem)
        progress(1)
        if book.path.stem == "d":
            raise engine.ConversionError("Broken.")
        return pauses_at(book.duration * 0.5)
    monkeypatch.setattr(kept_pauses.pauses, "everywhere", everywhere)
    length = four[0].book.duration
    for row in four:
        row.book.set_chapters([(0, "One"), (length * 0.5 - 1, "Two")])
    four[1].book.set_chapters([])
    window._edited(four)

    def run(dialog):
        finished(dialog)
        assert set(dialog.taken()) == {0, 2} and dialog.box.button(OkCancel.Ok).isEnabled()
        assert dialog.table.item(0, 3).text() == "1" and dialog.table.item(0, 4).text() == "1.0 s"
        assert dialog.table.item(1, 5).text() == "There is nothing to snap." and "Broken" in dialog.table.item(3, 5).text()
        return True
    monkeypatch.setattr(SnapDialog, "exec", run)
    window.snap_chapters()
    assert [round(row.book.chapters[1][0], 2) for row in (four[0], four[2])] == [round(length * 0.5, 2)] * 2
    assert four[0].book.chapter_names == ["One", "Two"]
    assert asked == ["a", "c", "d"]
    monkeypatch.setattr(SnapDialog, "exec", lambda dialog: finished(dialog) and False)
    window.snap_chapters()
    assert asked == ["a", "c", "d", "d"]            # the others are kept
    window.undo()
    assert [round(row.book.chapters[1][0], 2) for row in (four[0], four[2])] == [round(length * 0.5 - 1, 2)] * 2


def test_stopping_and_the_real_sound(window, four, monkeypatch):  # noqa: F811
    dialog = SnapDialog([row.book for row in four], TOOLS, window)
    dialog.stop()
    assert dialog.stop_button.isHidden() and "Stopped" in dialog.note.text()
    dialog.go()
    finished(dialog)
    assert not any("could not" in dialog.table.item(row, 5).text() for row in range(4))
    dialog.reject()


# ---------------------------------------------------------------- the button

def test_the_button_for_many_books(window, four, monkeypatch):  # noqa: F811
    assert window.many.text() == "Change 4 books" and window.prepare_button.text() == "Prepare 4 books…"
    window.table.select_rows(four[:2])
    assert window.many.text() == "Change 2 books" and window.many_rows() == four[:2]
    window.table.select_rows(four[:1])
    assert window.many.text() == "Change all books" and len(window.many_rows()) == 4
    assert window.prepare_button.text() == "Prepare all books…"
    window._fill_many_menu()
    actions = {action.text(): action for action in window.many.menu().actions()}
    opened = []
    monkeypatch.setattr(CoversDialog, "exec", lambda dialog: opened.append(len(dialog.books)))
    actions["Convert or shrink covers…"].trigger()
    assert opened == [4] and len(window.table.selected_rows()) == 4
    window.running = True
    window._refresh()
    assert not window.many.isEnabled()
    window.running = False


def test_looking_up_many_books(window, four, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app.TagEditor, "look_up", lambda editor: editor.use_found({1: Choice({"PUBLISHER": "New"})}))
    window.look_up_books()
    assert [row.book.get("PUBLISHER") == "New" for row in four] == [False, True, False, False]
    window.undo()
    assert not four[1].book.is_edited()
    monkeypatch.setattr(app.TagEditor, "look_up", lambda editor: None)
    steps = len(window.history.done)
    window.look_up_books()
    assert len(window.history.done) == steps


def test_looking_at_one_of_the_books(window, four, monkeypatch):  # noqa: F811
    length = four[0].book.duration
    monkeypatch.setattr(kept_pauses.pauses, "everywhere", lambda book, tools, progress: pauses_at(length * 0.5))
    for row in four:
        row.book.set_chapters([(0, "One"), (length * 0.5 - 1, "Two")])
    dialog = SnapDialog([row.book for row in four], TOOLS, window)
    finished(dialog)
    dialog.table.selectRow(1)

    def put_back(review):
        assert review.editor.close_up.olds and not review.editor.review.isHidden()
        review.editor.put_all_back()
        review.accept()
        return True
    monkeypatch.setattr(SnapReview, "exec", put_back)
    dialog.compare_button.click()
    assert dialog.taken()[1].chapters == four[1].book.chapters and dialog.taken()[0].chapters != four[0].book.chapters
    dialog.reject()


def test_one_book_snaps_in_the_tag_editor(window, four, monkeypatch):  # noqa: F811
    asked = []
    monkeypatch.setattr(window, "edit_tags", asked.append)
    window.table.select_rows([four[0]])
    window.snap_chapters()
    assert asked == ["snap"]
