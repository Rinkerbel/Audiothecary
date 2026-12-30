"""Uses the real window, without a screen."""

import os
import shutil
import signal
import threading
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QBuffer, QMimeData, QPoint, QPointF, QRect, QSettings, Qt, QUrl
from PySide6.QtGui import QColor, QDropEvent, QImage, QPalette, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QListWidget, QStyle, QStyleOptionViewItem

from test_engine import TOOLS, cover, digest, m4b  # noqa: F401  (fixtures)
from converter.audio import engine
from converter.audio.engine import OpusSettings
from converter.audio.pauses import Pause
from converter.books import kept_pauses, settings
from converter.books.fields import Field, default_columns, default_fields, info_column, problem
from converter.online import lookup, source_files
from converter.window import app
from converter.window.cover_options import convert
from converter.window.dialogs import ColumnsDialog, CoverDialog, FieldsDialog, EncoderDialog, TagEditor
from test_source_files import made
from converter.books.settings import load_columns, load_fields, save_columns, save_fields
from converter.books.sizes import size_text
from converter.window.book_info import chapters_text
from converter.window.look import status_icon
from converter.window.progress import ProgressBar
from converter.window.table import Row, by_date, by_number
from converter.window.widgets import DateButton, NumberBox, Picture, wrap
from converter.window.work import ahead


@pytest.fixture
def window(tmp_path):
    qt = QApplication.instance() or QApplication([])
    window = app.Window(QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat))
    window.show()
    QTest.keyClick(window, Qt.Key_F24)      # an earlier test can leave Ctrl pressed, and a click then does something else
    yield window
    window.closing.set()
    window.stop.set()
    wait(lambda: not window.running)
    window.deleteLater()
    qt.processEvents()


def change_originals(window):
    """What the user has to choose before Update files writes into the files themselves."""
    window.save_to(engine.REPLACE)
    window._may_change = lambda: True


def delete(path):
    """Windows refuses it as long as the app reads the cover, which it does in the background."""
    def gone():
        try:
            path.unlink(missing_ok=True)
        except PermissionError:
            return False
        return True
    wait(gone)


def wait(ready, seconds=60):
    end = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < end, "took too long"
        QApplication.processEvents()
        time.sleep(0.01)


def drop(window, *paths):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    window.dropEvent(QDropEvent(QPointF(5, 5), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier))
    wait(lambda: not window.reading)


def cell(window, label, row=0):
    column = [c.label for c in window.model.columns].index(label)
    return window.table.sorter.index(row, column)


def test_drop_a_folder_and_convert(window, m4b):
    before = digest(m4b)
    folder = m4b.parent
    drop(window, folder)
    assert [r.book.path for r in window.rows] == [m4b]
    assert cell(window, "Series").data() == "Spice and Wolf"
    assert "J. Michael Tatum" in window.info.text()
    wait(lambda: not window.cover.picture.isNull())     # it is read in the background

    window.start_button.click()
    wait(lambda: not window.running)
    assert window.rows[0].status == "Done", window.rows[0].detail
    assert engine.read_book(folder / "in" / "Converted" / m4b.name, TOOLS).codec == "opus"
    assert digest(m4b) == before

    drop(window, folder)    # neither the same book nor the converted one is added
    assert len(window.rows) == 1
    window.start_button.click()
    assert window.rows[0].status == "Done" and not window.running and not window.start_button.isEnabled()


def test_many_books_are_shown_in_groups(window, m4b, monkeypatch):
    """The whole list is looked at every time, so doing that for every book takes ever longer."""
    paths = [m4b.with_name(f"book {number:02}.m4b") for number in range(30)]
    for path in paths:
        shutil.copy(m4b, path)
    looks, usual = [], window._refresh
    monkeypatch.setattr(window, "_refresh", lambda *a, **k: looks.append(len(window.rows)) or usual(*a, **k))
    drop(window, *paths, paths[3])
    assert [row.book.path for row in window.rows] == paths
    assert len({count for count in looks if count}) < 15, looks
    window.undo()
    assert not window.rows
    window.undo(True)
    assert [row.book.path for row in window.rows] == paths


def test_rows_are_selected_in_pieces(window, m4b):
    paths = [m4b.with_name(f"book {number}.m4b") for number in range(6)]
    for path in paths:
        shutil.copy(m4b, path)
    drop(window, *paths)
    rows = window.rows
    window.table.select_rows([rows[4], rows[0], rows[1], rows[5]])
    assert window.table.selected_rows() == [rows[0], rows[1], rows[4], rows[5]]
    assert len(window.table.selectionModel().selection()) == 2
    window.table.select_rows([])
    assert not window.table.selected_rows()
    window.table.selectAll()
    assert window.table.selected_rows() == rows
    for row in rows:
        row.book.set("author", "Ann")
    window._edited(list(rows))
    window.library_work.submit(int).result()
    assert window.library.places() == {str(path) for path in paths}
    window.undo()
    window.library_work.submit(int).result()
    assert not window.library.places()


def test_working_ahead():
    begun, lock = [], threading.Lock()

    def job(number):
        with lock:
            begun.append(number)
        time.sleep(0.01 * (number % 3))
        if number == 5:
            raise ValueError(number)
        return number
    answers = [one.exception() or one.result() for one in ahead(job, range(12), 3)]
    assert isinstance(answers.pop(5), ValueError) and answers == [0, 1, 2, 3, 4, 6, 7, 8, 9, 10, 11]
    begun.clear()
    for one in ahead(job, range(100), 3):
        break
    assert len(begun) < 12          # nothing goes on after the one who wanted them has left


def test_stop(window, m4b):
    drop(window, m4b)
    window.start_button.click()
    window.start_button.click()
    wait(lambda: not window.running)
    assert window.rows[0].status == "Stopped"
    assert not list((m4b.parent / "Converted").glob("*")) and window.start_button.isEnabled()


def test_output_in_the_folder_of_the_original(window, m4b):
    before = digest(m4b)
    drop(window, m4b)
    window.output.setText(str(m4b.parent))
    window.replace.setChecked(True)
    assert not window.start_button.isEnabled() and "would replace an original" in window.start_button.toolTip()
    window._start(window.rows)
    assert not window.running and digest(m4b) == before


def test_settings_window_gives_back_what_it_was_given(window):
    for settings in [
            OpusSettings(),
            OpusSettings("opus", "auto", "superwideband", 48, "constrained", 5, 40, 5, True, True),
            OpusSettings("m4b", "voice", "wideband", 24, "off", 9, 60, 5, True),
            OpusSettings("m4b", "music", "fullband", 96, "constrained", 10, 2.5, 5, True)]:
        assert EncoderDialog(settings).settings() == settings


def test_the_texts_of_the_encoder_are_whole(window):
    dialog = EncoderDialog(OpusSettings())
    dialog.show()
    for advanced in (False, True):
        dialog.fold.setChecked(advanced)
        QApplication.processEvents()
        dialog.resize(dialog.width(), 100)      # as low as it can be
        QApplication.processEvents()
        texts = [label for label in dialog.findChildren(QLabel) if label.isVisible() and label.wordWrap()]
        assert len(texts) >= (12 if advanced else 4)
        assert all(label.height() >= label.heightForWidth(label.width()) for label in texts)
    dialog.reject()


def test_every_option_is_available_in_every_mode(window):
    dialog = EncoderDialog(OpusSettings())
    for index in range(dialog.mode.count()):
        dialog.mode.setCurrentIndex(index)
        assert all(w.isEnabled() for w in (dialog.constrained, dialog.loss, dialog.dtx))
    dialog.vbr.setChecked(False)
    assert not dialog.constrained.isEnabled()       # it means nothing there


def test_opus_window(window, m4b):
    sizes = []
    dialog = EncoderDialog(OpusSettings(), size=lambda s: sizes.append(s.bitrate) or f"{s.bitrate}")
    dialog.show()
    assert not dialog.advanced.isVisible() and dialog.changes.text() == "all as usual"
    assert dialog.bitrates[32].isChecked() and not dialog.restore.isEnabled()
    dialog.bitrates[48].click()
    assert dialog.settings().bitrate == 48 and dialog.size_text.text() == "48"
    assert dialog.bitrates[48].isChecked() and not dialog.bitrates[32].isChecked()
    dialog.fold.click()
    assert dialog.advanced.isVisible()
    dialog.complexity.setValue(5)
    dialog.constrained.setChecked(True)
    assert dialog.changes.text() == "changed: variable bitrate constrained, complexity 5"
    texts = [label.text() for label in dialog.advanced.findChildren(QLabel)]
    assert not any("ecommended" in text for text in texts)
    dialog.restore.click()
    assert dialog.settings() == OpusSettings() and dialog.bitrates[32].isChecked()
    dialog.reject()
    changed = EncoderDialog(OpusSettings(complexity=5))
    changed.show()
    assert changed.advanced.isVisible()         # what differs is not hidden
    changed.reject()


def test_nothing_is_selected_at_the_start(window):
    assert window.swap.isHidden() and not window.rows


def test_menu_entries_that_would_change_nothing(window, m4b, tmp_path):
    folder = tmp_path / "two"
    folder.mkdir()
    for name in ("a.m4b", "b.m4b"):
        shutil.copyfile(m4b, folder / name)
    drop(window, folder)
    window.table.selectAll()

    def names(row, author, narrator):
        row.book.set("author", author)
        row.book.set("narrator", narrator)
        row.saved = row.edits()

    def entry(text):
        return next((a for a in window._book_menu().actions() if a.text().startswith(text)), None)

    first, second = window.rows
    for author, narrator, changes in (("", "", False), ("Ann", "Ann", False), ("Ann", "Bob", True),
                                      ("Ann", "", True), ("", "Bob", True)):
        names(first, author, narrator)
        names(second, "", "")
        assert entry("Swap").isEnabled() == changes, (author, narrator)
    entry("Swap").trigger()         # only the narrator, and only in the first book
    assert (first.book.get("author"), first.book.get("narrator")) == ("Bob", "")
    assert second.book.get("author") == second.book.get("narrator") == ""

    window.table.selectRow(0)
    assert entry("Show in").isEnabled()
    delete(window.table.selected_rows()[0].book.path)
    window.check_files()
    wait(lambda: not window.checking)
    assert not entry("Show in").isEnabled()


def test_the_new_size(window, m4b):
    drop(window, m4b)
    row = window.rows[0]
    assert row.new_size == 0 and row.status == "Ready"
    assert cell(window, "New size").data().startswith("~")

    window.start_button.click()
    assert finish(window) == ["Done"]
    size = (m4b.parent / "in" / "Converted" / m4b.name).stat().st_size
    assert row.new_size == size
    window.replace.setChecked(True)
    assert row.new_size == size
    window.settings.bitrate = 64
    window._refresh()
    assert row.new_size == 0        # it will be made again in another way


def test_a_book_from_an_earlier_time_shows_as_converted(window, m4b):
    drop(window, m4b)
    window.start_button.click()
    finish(window)
    size = window.rows[0].new_size
    window._clear()
    drop(window, m4b)
    row = window.rows[0]
    assert (row.status, row.new_size) == ("Already converted", size)
    assert cell(window, "Status").data(Qt.BackgroundRole) is None and status_icon(row) == "good"
    window.output.setText(str(m4b.parent))      # there, the file is the original itself
    assert (row.status, row.new_size) == ("Ready", 0)


def test_progress_bar_has_a_section_for_every_part(window):
    bar = ProgressBar()
    bar.show_parts([(50, 100), (100, 100), (0, 200)], "A book")
    assert bar.share() == 0.375
    first, second, other = bar.sections(400)
    assert [share for *_, share in (first, second, other)] == [0.5, 1, 0]
    assert abs(first[1] - second[1]) < 0.01 and abs(other[1] - 2 * first[1]) < 0.01
    assert second[0] - first[0] - first[1] > 0 and abs(other[0] + other[1] - 400) < 0.01
    bar.show_parts([(0, 1)] * 400)      # far too many for gaps
    left, width, _ = bar.sections(400)[-1]
    assert width > 0 and abs(left + width - 400) < 0.01
    bar.resize(400, 22)
    assert not bar.grab().isNull()
    bar.show_parts([])
    assert bar.share() == 0 and not bar.grab().isNull()


def test_log_file(window, m4b, tmp_path):
    drop(window, m4b)
    window.start_button.click()
    finish(window)
    window.log_button.click()
    assert window.log.isVisible() and window.log_open.isVisible()
    window.log_file.flush()
    text = (tmp_path / "converter.log").read_text(encoding="utf-8")
    for part in (app.NAME + " " + engine.VERSION, "Using ffmpeg", "Input: ", "Output: Opus in .m4b",
                 "Checked: ", "Done in ", " kbps, "):
        assert part in text, part
    assert text.count("Input: ") == 1
    window.log_button.click()
    assert window.log_panel.isHidden()


def test_live_line_in_the_log(window, m4b, tmp_path):
    drop(window, m4b)
    window.log_button.click()
    row = window.rows[0]
    window.job, window.running, window.started = [(row, None, False)], True, time.monotonic() - 10
    row.started = time.monotonic() - 10
    before = window.log.toPlainText()
    window._progress(row, [(40, 40), (20, 80.18)])
    assert row.status == "Converting, 50%, 6x"
    assert row.detail == "0:01:00 of 0:02:00, 1 of 2 parts finished, about 10 s left"
    assert len(window.total.parts) == 1 and len(row.parts) == 2
    assert window.total_percent.text() == "50%" and window.total.isVisible()
    assert window.log.toPlainText() == before
    assert not window.table.grab().isNull()     # with the bar in the column
    window._finished(row, "Stopped", "")
    window.running = False
    assert "parts finished" not in (tmp_path / "converter.log").read_text(encoding="utf-8")


def test_new_lines_do_not_disturb_reading_the_log(window):
    window.log_button.click()
    for number in range(200):
        window._log(f"line {number}")
    bar = window.log.verticalScrollBar()
    assert bar.value() == bar.maximum()
    window.log.moveCursor(window.log.textCursor().MoveOperation.Start)
    window.log.moveCursor(window.log.textCursor().MoveOperation.EndOfLine,
                          window.log.textCursor().MoveMode.KeepAnchor)
    bar.setValue(5)
    chosen = window.log.textCursor().selectedText()
    window._log("another line")
    assert bar.value() == 5 and window.log.textCursor().selectedText() == chosen != ""


def test_low_log_opens_at_the_end(window):
    for number in range(9):
        window._log(f"a long line {number} " * 40)
    window.log_height = 1
    window.log.setMaximumHeight(60)
    window.log_button.click()
    QApplication.processEvents()
    bar = window.log.verticalScrollBar()
    assert 0 < bar.value() == bar.maximum()
    window._log("one more")
    window.log.setMaximumHeight(100)
    QApplication.processEvents()
    assert 0 < bar.value() == bar.maximum()
    bar.setValue(2)
    window._log("one more")
    window.log.setMaximumHeight(60)
    QApplication.processEvents()
    assert bar.value() == 2 < bar.maximum()


def test_debug_log_during_a_run(window, m4b, tmp_path):
    assert not window.debug.isChecked()
    drop(window, m4b)
    window.split.setChecked(False)
    window.signals.progress.connect(lambda *_: window.debug.setChecked(True))
    window.start_button.click()
    assert finish(window) == ["Done"]
    command = next(line for line in window.log.toPlainText().splitlines() if "libopus" in line)
    assert "-progress pipe:1" in command and str(m4b) in command and command.endswith('.part"')
    assert command in (tmp_path / "converter.log").read_text(encoding="utf-8")
    again = app.Window(window.store)
    assert again.debug.isChecked() and again.debugging.is_set()
    again.deleteLater()


def test_log_file_stays_small(tmp_path):
    log = app.open_log(tmp_path)
    for _ in range(30):
        log.handle(app.logging.makeLogRecord({"msg": "x" * 100_000}))
    log.close()
    files = list(tmp_path.glob("converter.log*"))
    assert len(files) == 2 and all(f.stat().st_size <= 1_000_000 for f in files)


def test_another_ffmpeg_on_the_computer_is_not_used(window, monkeypatch, tmp_path):
    assert engine.shutil.which("ffmpeg")
    for name in ("AUDIOTHECARY_BIN", "VOICE_CONVERTER_BIN"):      # set if the tests run in a copy without bin
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(engine, "APP_DIR", tmp_path)
    window._find_ffmpeg()
    assert not window.warning_bar.isHidden() and not window.add_files.isEnabled()


def test_the_selection_is_soft_in_any_theme(window):
    qt = QApplication.instance()
    usual, style = qt.palette(), qt.style().name()
    app.use_style(qt)
    plain = QListWidget(window)         # any list, without doing something for it
    try:
        for base, text in [("#ffffff", "#000000"), ("#1e1e1e", "#ffffff")]:
            palette = QPalette(usual)
            palette.setColor(QPalette.Base, QColor(base))
            palette.setColor(QPalette.Text, QColor(text))
            palette.setColor(QPalette.Highlight, QColor("#0000ff"))
            qt.setPalette(palette)
            qt.processEvents()
            for view in (window.table, window.series, plain):
                colors = view.palette()
                assert colors.color(QPalette.HighlightedText).name() == text
                chosen = colors.color(QPalette.Active, QPalette.Highlight)
                assert chosen.name() not in (base, "#0000ff")
                assert abs(chosen.green() - QColor(base).green()) < 50
    finally:
        qt.setPalette(usual)
        qt.setStyle(style)


def finish(window):
    wait(lambda: not window.running)
    return [row.status for row in window.rows]


def test_edit_in_the_list_and_update_a_converted_book(window, m4b):
    before = digest(m4b)
    drop(window, m4b)
    assert window.model.setData(window.table.sorter.mapToSource(cell(window, "Author")), "Someone")
    assert cell(window, "Author").data(Qt.FontRole).bold()
    assert not cell(window, "Title").data(Qt.FontRole)
    window.start_button.click()
    assert finish(window) == ["Done"]
    target = m4b.parent / "in" / "Converted" / m4b.name
    assert engine.read_book(target, TOOLS).author == "Someone"

    # After an edit, Update files only renews its tags. Converting does nothing, because the file is there.
    window.model.setData(window.table.sorter.mapToSource(cell(window, "Part")), "2")
    assert window.rows[0].status == "Tags changed"
    assert not window.start_button.isEnabled() and "exists already" in window.start_button.toolTip()
    window.update_button.click()
    assert finish(window) == ["Updated"] and "Updating the tags" in window.log.toPlainText()
    result = engine.read_book(target, TOOLS)
    assert (result.author, result.part, len(result.chapters)) == ("Someone", "2", 3)
    assert not window.update_button.isEnabled() and digest(m4b) == before


def test_edits_are_still_there_after_a_restart(window, m4b, cover, tmp_path):
    drop(window, m4b)
    window.table.selectRow(0)
    window.rows[0].book.set("series", "")
    window.set_cover(cover[::-1])
    again = app.Window(window.store)
    drop(again, m4b)
    book = again.rows[0].book
    assert book.series == "" and book.new_cover == cover[::-1] and book.title
    again.table.selectRow(0)
    again.discard_edits()
    assert not book.is_edited() and book.series == "Spice and Wolf"
    assert not list(tmp_path.glob("cover-*"))
    again.deleteLater()


def test_edit_several_books_at_once(window, m4b):
    other = m4b.with_name("other.m4b")
    other.write_bytes(m4b.read_bytes())
    drop(window, m4b.parent)
    books = [row.book for row in window.rows]
    books[1].set("title", "Another title")
    for book in books:
        book.set("MY TAG", "x")
    editor = TagEditor(books)
    assert editor.fields["title"].placeholderText() == "<different values>"
    assert editor.fields["author"].text() == "Isuna Hasekura"
    editor.fields["GENRE"].setText("Fantasy")
    editor.fields["GENRE"].setModified(True)
    editor._add_row("mood", "calm")
    editor.others.selectRow([editor.others.item(r, 0).text()
                             for r in range(editor.others.rowCount())].index("MY TAG"))
    editor.remove_tags()
    editor.accept()
    assert [b.title for b in books] == ["Spice and Wolf, Vol. 1", "Another title"]
    for book in books:
        assert book.tags["GENRE"] == ["Fantasy"] and book.tags["MOOD"] == ["calm"]
        assert "MY TAG" not in book.tags and book.author == "Isuna Hasekura"


def test_sort_and_convert_only_the_selected_book(window, m4b):
    for name in ("b.m4b", "c.m4b"):
        m4b.with_name(name).write_bytes(m4b.read_bytes())
    drop(window, m4b.parent)
    for row, part in zip(window.rows, ["10", "9", "1"]):
        row.book.set("part", part)
    window.model.refresh()
    part = cell(window, "Part").column()
    window.table.sortByColumn(part, Qt.AscendingOrder)
    assert [cell(window, "Part", i).data() for i in range(3)] == ["1", "9", "10"]
    window.table.selectRow(0)
    assert window.selected_button.text() == "Convert selected"
    window.selected_button.click()
    finish(window)
    assert [r.status for r in window.table.ordered_rows()] == ["Done", "Ready", "Ready"]


def test_standard_fields_and_the_rest(window, m4b):
    names = [f.label for f in default_fields()]
    assert names == ["Title", "Author", "Narrator", "Series", "Part", "Genre", "Release date",
                     "Publisher", "Language", "ASIN", "ISBN", "Description"]
    drop(window, m4b)
    editor = TagEditor([window.rows[0].book])
    others = [editor.others.item(r, 0).text() for r in range(editor.others.rowCount())]
    assert "TITLE" in others and "TRACKNUMBER" in others and "ALBUM" not in others


def test_own_fields(window, m4b):
    drop(window, m4b)
    columns = [c.label for c in window.model.columns]
    book = window.rows[0].book
    editor = TagEditor([book], window, window.fields)
    editor.fields_changed.connect(window.set_fields)
    editor._type(editor.fields["author"], "Typed before")
    fields = [f for f in default_fields() if f.name != "ASIN"]
    fields.insert(1, Field("Mood", "MOOD"))
    fields[0].label = "Name"
    editor.set_shown(fields)
    assert editor.fields["author"].text() == "Typed before" and "ASIN" not in editor.fields
    assert "ASIN" in [editor.others.item(r, 0).text() for r in range(editor.others.rowCount())]
    editor._type(editor.fields["MOOD"], "calm")
    editor.accept()
    assert book.author == "Typed before" and book.tags["MOOD"] == ["calm"]
    assert book.tags["ASIN"] == ["B09SVNZDVX"]

    assert [f.label for f in load_fields(window.store)][:2] == ["Name", "Mood"]
    assert [c.label for c in window.model.columns] == columns       # the list is separate


def shown_columns(window):
    header = window.table.horizontalHeader()
    order = map(header.logicalIndex, range(header.count()))
    return [window.model.columns[i].label for i in order if not window.table.isColumnHidden(i)]


def test_own_columns(window, m4b):
    drop(window, m4b)
    book, before = window.rows[0].book, digest(m4b)
    tags = dict(book.tags)
    window.table.setColumnWidth(cell(window, "Title").column(), 333)
    window.table.setColumnHidden(cell(window, "Publisher").column(), False)
    window.table.horizontalHeader().moveSection(1, 0)       # the author first
    columns = window.table.ordered_columns()
    assert [c.name for c in columns[:2]] == ["author", "title"]
    columns = [c for c in columns if c.name != "series"]
    columns.insert(1, Field("Rating", "RTNG", "number"))
    columns[2].label = "Name"
    window.set_columns(columns)
    assert shown_columns(window)[:4] == ["Author", "Rating", "Name", "Narrator"]
    assert "Publisher" in shown_columns(window) and "Series" not in shown_columns(window)
    assert window.table.columnWidth(cell(window, "Name").column()) == 333
    assert len(window.table.selected_rows()) == 1
    assert window.fields == default_fields()                # the tag editor is separate
    assert book.tags == tags and digest(m4b) == before

    window.table.reset_columns()
    assert shown_columns(window)[:3] == ["Name", "Author", "Narrator"]
    assert shown_columns(window)[-1] == "Rating"            # still there
    window.close()
    again = app.Window(window.store)
    assert shown_columns(again) == shown_columns(window)
    assert [c.name for c in load_columns(window.store)][-1] == "RTNG"
    again.deleteLater()


def test_columns_window(window):
    dialog = ColumnsDialog(default_columns())
    assert not dialog.remove_button.isEnabled()         # the title stays
    dialog.table.selectRow(3)
    dialog.remove()
    codec = info_column("Codec")
    row = dialog.fields.index(codec)
    assert not dialog.table.cellWidget(row, 2).isEnabled()
    dialog.table.selectRow(row)
    dialog.remove()
    assert codec not in dialog.fields
    dialog._fill_menu()
    free = [a.text() for a in dialog.add_menu.actions() if a.isEnabled() and a.text()]
    assert free == ["Tag", "Codec"]
    next(a for a in dialog.add_menu.actions() if a.text() == "Codec").trigger()
    assert dialog.fields[-1] == codec
    dialog.add()
    last = len(dialog.fields) - 1
    dialog.table.item(last, 0).setText("Saga")
    dialog.table.item(last, 1).setText("series")
    dialog.accept()
    # A tag with a field of its own is found as that field.
    assert dialog.result() and dialog.fields[-1] == Field("Saga", "series")


def test_columns_sort_by_their_type(window, m4b):
    assert sorted(["10/12", "", "2.5", "x", "9"], key=by_number) == ["2.5", "9", "10/12", "x", ""]
    assert sorted(["2006-02-01", "", "2006", "soon", "1999-12-31"], key=by_date) == [
        "1999-12-31", "2006", "2006-02-01", "soon", ""]
    drop(window, m4b)
    for name in ("Sample rate", "Channel layout", "Container", "Codec profile"):
        assert cell(window, name).data().strip("0 Hz"), name


def test_columns_that_cannot_be_used(window):
    usual = default_columns()
    assert not problem(usual, ["title"])
    assert "missing" in problem(usual[1:], ["title"])
    save_columns(window.store, [*usual, Field("X", "info:nothing")])
    assert load_columns(window.store) == usual


def test_fields_window(window):
    dialog = FieldsDialog(default_fields())
    dialog.table.selectRow(0)
    assert not dialog.remove_button.isEnabled() and not dialog.up.isEnabled()
    dialog.move(1)
    assert [f.name for f in dialog.fields][:2] == ["author", "title"]
    dialog.add()
    dialog.table.item(12, 0).setText("Rating")
    dialog.table.item(12, 1).setText("my rating")
    dialog.table.cellWidget(12, 2).setCurrentIndex(2)
    dialog.accept()
    assert dialog.result() and dialog.fields[-1] == Field("Rating", "MY RATING", "number")
    dialog.table.selectRow(12)
    dialog.remove()
    assert len(dialog.fields) == 12
    dialog.restore()
    assert dialog.fields == default_fields()


def test_fields_that_cannot_be_used(window):
    usual = default_fields()
    assert not problem(usual)
    assert "twice" in problem([*usual, Field("Album", "ALBUM")])
    assert "display name" in problem([*usual, Field("", "X")])
    assert "tag name" in problem([*usual, Field("X", "")])
    assert "cannot be used" in problem([*usual, Field("X", "CHAPTER001")])
    assert "missing" in problem(usual[1:])
    save_fields(window.store, usual[1:])
    assert load_fields(window.store) == usual


def test_date_and_number_helpers(window, m4b):
    drop(window, m4b)
    editor = TagEditor([window.rows[0].book])
    date, part = editor.fields["DATE"], editor.fields["part"]
    button = next(b for b in editor.findChildren(DateButton) if b.edit is date)
    date.setText("2006")
    button.open()
    assert button.calendar.selectedDate().year() == 2006
    button.pick(button.calendar.selectedDate())
    assert date.text() == "2006-01-01"
    part.setText("9")
    QTest.keyClick(part, Qt.Key_Up)
    assert part.text() == "10"
    QTest.keyClicks(part, "a-.5b")
    assert part.text() == "10.5"
    box = part.parent()
    box.stepBy(-1)
    assert part.text() == "9.5"
    part.clear()
    QTest.keyClicks(part, ".5")
    assert part.text() == ".5"
    part.clear()
    box.stepBy(1)
    assert part.text() == "1"
    box.stepBy(-3)
    assert part.text() == "0"


def test_text_in_a_number_field_stays(window, m4b):
    drop(window, m4b)
    book = window.rows[0].book
    book.set("part", "1-3")
    before = dict(book.tags)
    editor = TagEditor([book])
    editor.show()
    part = editor.fields["part"]
    part.setFocus()
    QTest.keyClick(part, Qt.Key_Up)
    assert part.text() == "1-3" and "Not a plain number" in "".join(
        label.text() for label in editor.findChildren(QLabel))
    editor.accept()
    assert book.tags == before
    editor = TagEditor([book])
    part = editor.fields["part"]
    part.setCursorPosition(3)
    QTest.keyClick(part, Qt.Key_Backspace)
    QTest.keyClick(part, Qt.Key_Backspace)
    QTest.keyClicks(part, "2")
    assert part.text() == "12"
    editor.accept()
    assert book.part == "12"


def test_number_in_the_list(window, m4b):
    drop(window, m4b)
    window.table.edit(cell(window, "Part"))
    box = window.table.findChild(NumberBox)
    assert box.lineEdit().text() == "1"
    box.stepBy(1)
    window.table.commitData(box)
    assert window.rows[0].book.part == "2"


def test_books_at_once_without_splitting(window):
    window.split.setChecked(True)
    assert window.processes_label.text() == "Processes at once:"
    window.split.setChecked(False)
    assert window.processes_label.text() == "Books at once:" and window.processes.isEnabled()
    assert "MP3" not in window.split.toolTip()


def test_an_older_column_layout_still_loads(window):
    saved = {"columns": [["author", 111, True], ["track title", 50, True], ["title", 222, True],
                         ["date", 77, True], ["status", 99, True]], "sort": ["subtitle", False]}
    window.table.restore_layout(saved)
    header = window.table.horizontalHeader()
    assert [window.model.columns[header.logicalIndex(i)].label for i in range(4)] == [
        "Author", "Title", "Release date", "Status"]
    date = [c.label for c in window.model.columns].index("Release date")
    assert window.table.columnWidth(date) == 77


def test_columns_are_remembered(window):
    menu = window.table.column_menu()
    next(a for a in menu.actions() if a.text() == "Publisher").trigger()
    window.table.horizontalHeader().moveSection(1, 0)
    state = window.table.layout_state()
    window.close()
    again = app.Window(window.store)
    assert not again.table.isColumnHidden(cell(again, "Publisher").column()) and again.table.layout_state() == state
    again.deleteLater()


def test_cover_dialog(window, cover):
    image, buffer = QImage(300, 200, QImage.Format_ARGB32), QBuffer()
    image.fill(0)
    buffer.open(QBuffer.WriteOnly)
    image.save(buffer, "BMP")
    window.store.setValue("Cover/format", "Original")
    dialog = CoverDialog(bytes(buffer.data()), window)
    assert dialog.options.kind.currentText() == "JPEG"      # a BMP cannot stay as it is
    dialog.accept()
    assert dialog.data.startswith(b"\xff\xd8")
    dialog = CoverDialog(cover, window)
    dialog.accept()
    assert dialog.data == cover
    dialog = CoverDialog(cover, window)
    options = dialog.options
    options.kind.setCurrentText("PNG")
    options.kind.activated.emit(2)
    assert options.data == cover        # it waits a moment
    wait(lambda: options.data.startswith(b"\x89PNG"), 5)
    assert ", PNG, " in options.after.text() and not options.slider.isEnabled()
    options.kind.setCurrentText("JPEG")
    options.kind.activated.emit(1)
    options.slider.setValue(20)
    dialog.accept()                     # OK does not have to wait
    assert dialog.data.startswith(b"\xff\xd8") and len(dialog.data) < len(cover)
    assert window.store.value("Cover/quality", 0, int) == 20


def test_converting_a_cover(window, cover):
    image, buffer = QImage(300, 200, QImage.Format_ARGB32), QBuffer()
    image.fill(0)
    buffer.open(QBuffer.WriteOnly)
    image.save(buffer, "PNG")
    png = bytes(buffer.data())
    assert convert(png) == png and convert(cover, "Original", 10, 5000) == cover
    white = QImage.fromData(convert(png, "JPEG"))
    assert white.pixelColor(5, 5).lightness() > 250     # instead of black
    small = convert(png, "Original", 90, 150)
    assert small.startswith(b"\x89PNG") and QImage.fromData(small).width() == 150
    assert QImage.fromData(small).height() == 100
    assert QImage.fromData(convert(png, "PNG", 90, 1000)).width() == 300    # never larger
    assert convert(cover, "JPEG", 100) == cover     # nothing to gain
    assert convert(b"no picture", "JPEG") == b"no picture"


def test_clicks_and_keys_in_the_list(window, m4b, monkeypatch):
    opened = []
    monkeypatch.setattr(window, "edit_tags", lambda: opened.append(1))
    drop(window, m4b)
    table = window.table
    place = table.visualRect(cell(window, "Author")).center()

    def typing():
        return [e for e in table.viewport().findChildren(QLineEdit) if e.isVisible()]

    QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=place)     # the row is selected already
    QTest.mouseDClick(table.viewport(), Qt.LeftButton, pos=place)
    QTest.qWait(QApplication.doubleClickInterval() + 200)
    assert opened == [1] and not typing()

    QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=place)
    wait(typing, 5)
    editor = typing()[0]
    editor.selectAll()
    QTest.keyClicks(editor, "Typed")
    QTest.keyClick(editor, Qt.Key_Return)
    wait(lambda: window.rows[0].book.author == "Typed", 5)

    table.setFocus()
    window._remove_selected()
    assert not window.rows and window.model.rowCount() == 0


def test_a_book_without_a_title_shows_its_file_name(window, m4b):
    drop(window, m4b)
    window.rows[0].book.set("title", "")
    window.rows[0].book.set("TITLE", "")
    window.model.refresh()
    assert cell(window, "Title").data() == m4b.stem and cell(window, "Title").data(Qt.EditRole) == ""


def two_books(m4b, folder):
    """The same made-up book in two folders."""
    paths = [folder / name / "Book.m4b" for name in ("One", "Two")]
    for path in paths:
        path.parent.mkdir(parents=True)
        shutil.copyfile(m4b, path)
    return paths


def test_where_the_books_go(window, m4b, tmp_path):
    first, second = two_books(m4b, tmp_path / "in")
    drop(window, tmp_path / "in")
    out = tmp_path / "in" / "Converted"

    def targets():
        return [window.places[row].target for row in window.rows]

    assert targets() == [out / "Book.m4b", out / "Book (2).m4b"]
    window.keep_folders.setChecked(True)
    assert targets() == [out / "One" / "Book.m4b", out / "Two" / "Book.m4b"]
    assert window.output.isVisible() and not window.about_place.isVisible()
    window.save_to(engine.NEXT_TO)
    assert targets() == [p.with_name("Book (Audiothecary).m4b") for p in (first, second)]
    assert not window.output.isVisible() and not window.keep_folders.isEnabled()
    assert "(Audiothecary)" in window.about_place.text()
    window.save_to(engine.REPLACE)
    assert targets() == [first, second]
    assert "recycle bin" in window.about_place.text()
    again = app.Window(window.store)
    # Replacing has to be chosen again, so it is what was chosen before that.
    assert again.keep_folders.isChecked() and again.place.currentData() == engine.NEXT_TO
    again.deleteLater()


def test_replacing_originals(window, m4b, tmp_path, monkeypatch):
    first, second = two_books(m4b, tmp_path / "in")
    old, asked, gone = digest(first), [], tmp_path / "bin"
    gone.mkdir()
    answers = [None, 0]
    monkeypatch.setattr(app.MessageBox, "choose", lambda *a: asked.append(a[2]) or answers.pop(0))
    monkeypatch.setattr(app.MessageBox, "question", lambda *_: app.MessageBox.Yes)
    monkeypatch.setattr(window, "_trash", lambda path: "Two" not in str(path) and bool(
        shutil.move(path, gone / f"{len(list(gone.iterdir()))}.m4b")))
    drop(window, tmp_path / "in")
    row, other = window.rows
    row.book.set("title", "A new title")
    window._edited([row])
    window.save_to(engine.REPLACE)
    window.start_button.click()
    assert "2 originals" in asked[0] and not window.running and digest(first) == old
    assert row.status == "Ready"

    window.start_button.click()
    assert finish(window) == ["Done", "Failed"]
    result = engine.read_book(first, TOOLS)
    assert (result.codec, result.title) == ("opus", "A new title")
    assert digest(gone / "0.m4b") == old
    assert "recycle bin" in other.detail and digest(second) == old      # that one could not go
    assert engine.read_book(second.with_name("Book (Audiothecary).m4b"), TOOLS).codec == "opus"
    assert row.book.codec == "opus" and not row.has_unsaved_edits() and not window.edits.edits

    # From now on the row is about the new file. Its tags can change, but it is not encoded again.
    window.model.remove([other])
    window.replace.setChecked(True)
    assert window.start_button.isEnabled()          # it is asked for, so it is converted again
    window.replace.setChecked(False)
    row.book.set("title", "Another title")
    window._edited([row])
    assert row.status == "Tags changed" and not window.start_button.isEnabled()
    window.update_button.click()
    assert finish(window) == ["Updated"]
    assert engine.read_book(first, TOOLS).title == "Another title" and len(list(gone.iterdir())) == 1
    assert sorted(p.name for p in first.parent.iterdir()) == ["Book.m4b"]


def test_after_a_stop(window, m4b, tmp_path):
    two_books(m4b, tmp_path / "in")
    drop(window, tmp_path / "in")
    window.replace.setChecked(True)
    window.processes.setValue(1)
    log = window.signals.log.emit

    def stopping(text):         # in the thread of the conversion, before it goes on
        if "Done in" in text:
            window.stop.set()
        log(text)
    window.signals.log.emit = stopping
    window.start_button.click()
    assert finish(window) == ["Done", "Stopped"]
    assert not window.total.parts and not window.total.isVisible()
    assert not window.total_percent.text()
    assert "1 of 2 books are finished and 1 not" in window.left.text()
    first = window.places[window.rows[0]].target
    made = first.stat().st_mtime_ns
    assert "all books again" in window.left.text()
    window.signals.log.emit = log
    window.start_button.click()     # all of them, because overwriting is allowed
    assert finish(window) == ["Done", "Done"] and first.stat().st_mtime_ns != made


def test_log_gives_the_space_back(window, monkeypatch):
    class Large:
        def availableGeometry(self):
            return QRect(0, 0, 3000, 3000)

    monkeypatch.setattr(window, "screen", Large)
    window.resize(1200, 760)
    QApplication.processEvents()

    def upper():
        QApplication.processEvents()
        return window.splitter.sizes()[0]

    window.log_height, before, height = 150, upper(), window.height()
    window.log_button.click()
    assert upper() == before and window.height() > height
    window.splitter.setSizes([upper() - 90, 5000])      # drag the line up
    taken = window.log_panel.height()
    window.log_button.click()
    assert upper() == before and window.height() == height and window.log_height == taken
    window.log_button.click()
    window.log_button.click()
    assert upper() == before and window.height() == height


def test_usual_chapter_length():
    def book(*minutes):
        starts = [sum(minutes[:i]) * 60 for i in range(len(minutes))]
        return engine.Book(Path("x.m4b"), duration=sum(minutes) * 60,
                           chapters=[(start, "") for start in starts])

    assert chapters_text([book(0.5, 40, 44, 42, 1)]) == ("5, about 42 min each",
                                                         "Without 2 very short ones")
    assert chapters_text([book(60, 70, 65)]) == ("3, about 1 h 5 min each", "")
    assert chapters_text([book(60, 60, 60)])[0] == "3, about 1 h each"
    assert chapters_text([book(5, 60)]) == ("2", "") and chapters_text([book()]) == ("none", "")


def test_selected_book_is_only_shown(window, m4b):
    drop(window, m4b)
    info, row = window.info, window.rows[0]
    row.book.set("DESCRIPTION", "What it is about")
    row.book.set("series", "")
    window._show_details()
    assert "has no" not in info.text() and "What it is about" in info.text()
    assert info.description.isReadOnly() and info.status.text() == "Ready"
    row.status, row.detail = "Failed", "The reason"
    window._show_details()
    assert info.status.text() == "Failed – The reason"
    color = info.status.palette().color(QPalette.Text)
    assert color.red() > color.green()
    path = info.values["File"]
    path.resize(90, path.height())
    assert "…" in path.text() and path.full == str(m4b) and path.toolTip() == wrap(str(m4b))
    starts = []
    window.edit_tags = starts.append
    info.description.mouseDoubleClickEvent(None)
    assert starts == ["DESCRIPTION"]


@pytest.mark.parametrize("size,windows,linux", [
    (0, "0 bytes", "0 bytes"), (1, "1 byte", "1 byte"), (999, "999 bytes", "999 bytes"),
    (1000, "1 KiB", "1 kB"), (373_760, "365 KiB", "374 kB"), (1_048_576, "1.0 MiB", "1.0 MB"),
    (52_428_800, "50.0 MiB", "52.4 MB"), (104_857_600, "100 MiB", "105 MB"),
    (1000 * 1024**2, "0.98 GiB", "1.05 GB"), (999_600_000, "953 MiB", "1.00 GB"),
    (1_610_612_736, "1.50 GiB", "1.61 GB")])
def test_sizes(size, windows, linux):
    assert (size_text(size, True), size_text(size, False)) == (windows, linux)


def test_covers_have_round_corners(window, cover):
    picture = Picture()
    picture.resize(200, 200)
    picture.show_picture(cover)
    picture.grab()
    shown = picture.scaled.toImage()
    assert shown.pixelColor(0, 0).alpha() == 0 and shown.pixelColor(100, 100).alpha() == 255
    # Without a text, the outline of the book is exactly in the middle.
    picture.show_picture(None, "")
    image = picture.grab().toImage()
    back = image.pixelColor(20, 20)
    rows = [y for y in range(10, 190) if any(image.pixelColor(x, y) != back
                                             for x in range(60, 140, 3))]
    assert rows and abs((rows[0] + rows[-1]) / 2 - 99.5) <= 2


def test_description_starts_next_to_the_details(window, m4b):
    drop(window, m4b)
    window.rows[0].book.set("DESCRIPTION", "What it is about. " * 30)
    window._show_details()
    QApplication.processEvents()
    info = window.info

    def top(widget):
        return widget.mapTo(info, QPoint()).y()

    assert top(info.description) == top(info.facts) > top(info.narrator)
    assert abs(top(info.description) - top(info.values["Series"])) < 5
    assert info.title.width() > info.facts.width() + 100

    # In a high section, the details stay together.
    info.setFixedHeight(700)
    QApplication.processEvents()
    assert top(info.values["File"]) - top(info.values["Cover"]) < 40
    assert top(info.status) - top(info.values["File"]) < 40


def test_stages_in_the_status(window, m4b, monkeypatch):
    monkeypatch.setattr(engine, "SHORTEST_PART", 30)
    drop(window, m4b)
    row, seen = window.rows[0], []
    refresh = window.model.refresh
    window.model.refresh = lambda *rows: refresh(*rows) or rows and seen.append(row.status)
    window.start_button.click()
    assert finish(window) == ["Done"]
    names = [s.split(",")[0] for s in seen]
    order = [name for i, name in enumerate(names) if i == 0 or name != names[i - 1]]
    assert order == ["Preparing", "Finding quiet moments", "Converting", "Joining the parts",
                     "Writing the tags", "Checking", "Done"]

    window._show_stage(row, engine.CHECKING)        # too late
    assert row.status == "Done"
    row.status, row.parts = "Waiting", [(60, 60)]
    window._show_stage(row, engine.JOINING)
    assert row.running and window.info.status.text() == "Joining the parts"
    window._finished(row, "Stopped", "")
    window._show_stage(row, engine.WRITING)
    assert row.status == "Stopped"


def test_no_frame_around_a_cell(window, m4b):
    drop(window, m4b)
    index = window.table.model().index(0, 0)
    option = QStyleOptionViewItem()
    option.state |= QStyle.State_HasFocus
    window.table.itemDelegate().initStyleOption(option, index)
    assert not option.state & QStyle.State_HasFocus
    window.table.setCurrentIndex(index)
    QTest.keyClick(window.table, Qt.Key_F2)
    assert window.table.findChildren(QLineEdit)     # editing still works


@pytest.fixture
def update(window, tmp_path, monkeypatch, own_modules):  # noqa: F811
    """Checks with made-up states as the answer. Gives the window with them, if there is one."""
    folder = tmp_path / "sources"
    folder.mkdir()
    (folder / "x.py").write_bytes(made(1, "X"))
    window.sources = folder

    def check(place, known, problems, online, debug, newer, addresses, off):
        update.addresses = addresses
        update.calls += 1
        debug("only for the debug log")
        return update.states, "", {**known, "x.py": [1, ""]}

    def update(*states, action=window.check_sources):
        update.states, before = list(states), window.source_check
        action()
        wait(lambda: update.calls == window.source_check > before
             and window.source_states is update.states)
        for _ in range(10):
            QApplication.processEvents()
            time.sleep(0.01)
        return window.sources_window

    update.calls = 0
    monkeypatch.setattr(app.source_files, "check", check)
    return update


def state_of(version, data=None, file="x.py", old=1, **more):
    offer = source_files.Offer(file, "X", version, old, "https://x.test/x.py",
                               data or made(version, "X"), **more)
    return source_files.State(file, "X", old, "https://x.test/x.py", f"Version {version} available",
                              offer=offer)


def test_newer_sources_are_only_used_after_a_yes(window, update):
    fine = source_files.State("x.py", "X", 1, "", "Up to date")
    assert not update(fine) and window.puzzle.toolTip() == wrap("Plugins")
    quiet = window.puzzle.color
    question = update(state_of(2))
    assert question.isVisible() and question.update_button.isEnabled() and question.close_button.text() == "Not now"
    card = question.cards[0]
    assert [card.name.text(), card.version.text(), card.status.text(), card.tick.text()] == [
        "X", "Version 1", "Version 2 available", "Update to version 2"]
    question.reject()
    file = window.sources / "x.py"
    assert file.read_bytes() == made(1, "X") and window.sources_window is None
    assert "1 update" in window.puzzle.accessibleDescription() and window.puzzle.color != quiet
    assert not update(state_of(2))                          # it was refused before
    assert not update(state_of(3, deleted=True)) and "update" not in window.puzzle.accessibleDescription()
    window.running = True
    assert not update(state_of(3)) and "1 update" in window.puzzle.accessibleDescription()
    window.running = False
    question = update(state_of(3))
    assert update(fine, action=question.update_button.click) is question
    assert file.read_bytes() == made(3, "X") and window.lookup.sources["X"].version == 3
    assert not question.update_button.isEnabled() and window.puzzle.color == quiet
    assert question.close_button.text() == "Close"
    question.reject()
    text = window.log.toPlainText()
    assert "Updated the lookup source X to version 3" in text and "only for the debug" not in text


def test_window_with_the_sources(window, update, monkeypatch):
    said = []
    monkeypatch.setattr(app.MessageBox, "warning", lambda *a: said.append(a[2]))
    broken = source_files.State("b.py", "", 1, "", "Cannot be loaded: x", broken=True)
    assert not update(broken) and "1 cannot be loaded" in window.puzzle.accessibleDescription()
    states = [state_of(2, changed=True), state_of(5, file="y.py", old=None),
              state_of(5, b"1 / 0", "z.py", None), state_of(1, file="d.py", old=None, deleted=True)]
    question = update(*states)
    ticks = [card.tick.isChecked() for card in question.cards]
    assert ticks == [False, True, True, False]
    update(*states, action=question.update_button.click)
    assert "ZeroDivisionError" in said[0] and not (window.sources / "z.py").exists()
    assert (window.sources / "y.py").exists() and (window.sources / "x.py").read_bytes() == made(1, "X")
    question.reject()
    window.puzzle.click()
    question = window.sources_window
    (window.sources / "late.py").write_bytes(made(1, "Late"))
    update(action=question.again.click)
    assert "Late" in window.lookup.sources and "no sources yet" in question.remark.text()
    question.reject()


def test_another_address_for_updates(window, update, monkeypatch):
    """It is kept, used for the next check, and can go back to the usual one."""
    state, typed, said = state_of(1), [], []
    state.offer, state.status = None, "Up to date"
    monkeypatch.setattr(app.MessageBox, "warning", lambda *a: said.append(a[2]))

    def answer(dialog):
        dialog.updates.setText(typed[-1])
        dialog.accept()
        return dialog.result()
    monkeypatch.setattr(app.OptionsDialog, "exec", answer)
    window.show_sources()
    update(state, action=window.check_sources)
    options = window.sources_window.cards[0].options
    typed.append("http://x.test/other.py")
    options.click()
    assert "https://" in said[0] and update.addresses == {}
    typed.append("https://github.com/someone/thing/blob/main/x.py")
    now = "https://raw.githubusercontent.com/someone/thing/main/x.py"
    other = source_files.State("x.py", "X", 1, now, "Up to date", usual=state.address)
    update(other, action=options.click)
    assert update.addresses == {"x.py": now} and "someone/thing" in window.log.toPlainText()
    typed.append(state.address)
    update(state, action=window.sources_window.cards[0].options.click)
    assert update.addresses == {}
    window.sources_window.reject()


def test_an_address_for_updates_is_readable(window):
    address = "https://raw.githubusercontent.com/someone/thing/main/sources/x.py"
    dialog = app.OptionsDialog(None, window, source_files.State("x.py", "X", 1, address, "Up to date", usual=address))
    assert dialog.place.text() == "GitHub: someone/thing, sources/x.py" and dialog.updates.text() == address
    dialog.updates.setText("https://x.test/x.py")
    assert dialog.place.text() == ""        # it would only say the same again
    dialog.back.click()
    assert dialog.place.text().startswith("GitHub: ")


def test_no_sites_to_ask(window, tmp_path, monkeypatch):
    said, opened = [], []

    def answer(box):
        said.append(box.text())
        next(b for b in box.buttons() if b.text() == "Open sources folder").click()

    monkeypatch.setattr("converter.window.lookup_dialog.MessageBox.exec", answer)
    monkeypatch.setattr("converter.window.source_dialog.QDesktopServices.openUrl", opened.append)
    window.lookup.sources, window.lookup.load = {}, dict
    window.lookup.folder = tmp_path / "sources"
    editor = TagEditor([engine.Book(Path("x.m4b"))], window, window.fields, window.lookup)
    editor.look_up()
    assert "no sites" in said[0] and (tmp_path / "sources").is_dir()
    assert Path(opened[0].toLocalFile()) == tmp_path / "sources"
    window.lookup.load = lambda: {"X": lookup.Source()}               # files that came while the app was open
    assert app.can_look_up(window.lookup, window) and len(said) == 1
    editor.deleteLater()


def test_empty_cells(window):
    books = [("b.m4b", {"title": "B", "author": "Zed"}), ("a file.m4b", {}),
             ("c.m4b", {"title": "C", "author": "Ann", "narrator": "Bob"})]
    for name, tags in books:
        book = engine.Book(Path(name))
        for tag, text in tags.items():
            book.set(tag, text)
        window.model.add(Row(book))
    table, keys = window.table, [c.key for c in window.model.columns]
    author, title, length = (keys.index(key) for key in ("author", "title", "length"))

    def option(row, column):
        found = QStyleOptionViewItem()
        found.palette = table.palette()
        table.itemDelegate().initStyleOption(found, table.sorter.index(row, column))
        return found

    names = lambda: [row.book.path.name for row in table.ordered_rows()]
    table.sortByColumn(author, Qt.AscendingOrder)
    assert names() == ["c.m4b", "b.m4b", "a file.m4b"]
    table.sortByColumn(author, Qt.DescendingOrder)
    assert names() == ["b.m4b", "c.m4b", "a file.m4b"]
    assert option(0, author).text == "Zed" and option(2, author).text == "–"
    empty = option(2, author)       # it owns the palette
    dim, usual = empty.palette, table.palette()
    assert dim.text().color().alphaF() < 0.7
    for group in (QPalette.Active, QPalette.Inactive):      # a selection without focus has others
        for role in (QPalette.Text, QPalette.HighlightedText):
            assert dim.color(group, role).rgb() == usual.color(group, role).rgb()
    assert option(0, author).palette.text().color().alphaF() == 1
    assert option(1, keys.index("narrator")).text == "Bob"
    assert option(1, keys.index("narrator")).palette.text().color().alphaF() == 1
    index = table.sorter.index(2, author)
    assert index.data() == index.data(Qt.EditRole) == "" and index.data(Qt.ToolTipRole) == "No author"
    assert option(2, title).text == "a file" and option(2, title).font.italic()
    assert not option(0, title).font.italic()
    assert "file name" in table.sorter.index(2, title).data(Qt.ToolTipRole)
    assert option(0, length).text == "–"


def test_both_buttons_open_the_menu_of_the_cover(window, m4b, monkeypatch):
    shown = []
    monkeypatch.setattr(app.widgets, "open_menu",
                        lambda menu, _: shown.append([a.text() for a in menu.actions()]))
    QTest.mouseClick(window.cover, Qt.LeftButton)
    assert not shown            # there is no book
    drop(window, m4b)
    window.table.selectRow(0)
    QTest.mouseClick(window.cover, Qt.LeftButton)
    QTest.mouseClick(window.cover, Qt.LeftButton)       # the second one of a double click
    assert len(shown) == 1
    window.cover_menu.closed = 0
    window.cover.customContextMenuRequested.emit(window.cover.rect().center())
    assert len(shown) == 2 and shown[0] == shown[1] and "Convert or shrink this cover…" in shown[0]


def test_stop_does_not_move_the_buttons(window, m4b):
    drop(window, m4b)
    window.show()
    QApplication.processEvents()
    before = window.selected_button.geometry()
    window.running = True
    window._refresh()
    QApplication.processEvents()
    assert window.start_button.text() == "Stop" and window.selected_button.geometry() == before
    window.running = False


def test_the_wheel_does_not_choose_a_place(window):
    window.show()
    window.place.setFocus()
    middle = QPointF(window.place.rect().center())
    QApplication.sendEvent(window.place, QWheelEvent(
        middle, middle, QPoint(), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
    assert window.place.currentData() == engine.FOLDER


def test_messages(window, monkeypatch):
    """They answer like those of Qt. The one that is patched is the last step."""
    monkeypatch.undo()
    seen = []

    def answer(box):
        box.show()
        QApplication.processEvents()
        button = box.defaultButton()
        shown = button.grab().toImage()
        button.setDefault(False)
        seen.append((box.text(), button.text(), shown == button.grab().toImage()))
        box.close()
        return int(app.MessageBox.Yes.value)
    monkeypatch.setattr(app.MessageBox, "exec", answer)
    assert app.MessageBox.question(window, "T", "Sure?", app.MessageBox.Yes | app.MessageBox.No,
                                   app.MessageBox.No) == app.MessageBox.Yes
    [(text, button, same)] = seen
    assert text == "Sure?" and "No" in button and same


def test_the_menu_always_has_everything(window, m4b, tmp_path):
    """In the same order, so that a hand finds it. What does not apply is grey."""
    for name in ("a.m4b", "b.m4b"):
        shutil.copyfile(m4b, tmp_path / name)
    drop(window, tmp_path / "a.m4b", tmp_path / "b.m4b")
    seen = []

    def on():
        actions = window._book_menu().actions()
        seen.append([a.text().replace("Edit books", "Edit book").replace("covers", "cover") for a in actions])
        return [a.text().replace("covers", "cover") for a in actions if a.isEnabled() and a.text()]
    show = "Show in Explorer" if app.sys.platform == "win32" else "Show in folder"
    remove = "Remove from list\tDel"
    for row in window.rows:
        row.book.set("author", "")
        row.book.set("narrator", "")
    window.table.selectRow(0)
    editing = ["Fill in from files…", "Look up online…", "Convert or shrink cover…", "Find chapters by listening…", "Snap chapters to pauses…",
               "Export metadata…",
               "Discard all edits"]
    first = ["Convert", "Update files"]
    then = ["Prepare…", "Check…"]
    assert on() == [*first, "Edit book…", *then, *editing, show, remove]
    window.table.selectAll()
    assert on() == [*first, "Edit books…", *then, *editing, "Join into one book…", remove]
    window.running = True
    assert on() == []
    window.running = False
    window._edited(window.rows)
    next(a for a in window._book_menu().actions() if a.text() == "Discard all edits").trigger()
    assert not any(row.book.is_edited() for row in window.rows)
    assert on() == ["Convert", "Edit books…", *then, *editing[:-1], "Swap author and narrator", "Join into one book…", remove]
    # Several books can get one cover with a click on it.
    assert next(a for a in window._cover_menu().actions() if a.text() == "Choose another cover…").isEnabled()
    window.table.clearSelection()
    assert on() == []
    assert all(entries == seen[0] for entries in seen) and not any("Undo" in text for text in seen[0])


def test_the_menu_works_on_the_selected_books(window, m4b, cover, tmp_path, monkeypatch):
    for name in ("a.m4b", "b.m4b", "c.m4b"):
        shutil.copyfile(m4b, tmp_path / name)
    drop(window, *(tmp_path / name for name in ("a.m4b", "b.m4b", "c.m4b")))

    def entry(text):
        return next(a for a in window._book_menu().actions() if a.text() == text)
    for row in window.rows:
        row.book.set_cover(b"")
    window.table.select_rows(window.rows[:1])
    assert not entry("Convert or shrink cover…").isEnabled()
    window.rows[0].book.set_cover(cover)
    done = []
    monkeypatch.setattr(window, "compress_cover", lambda: done.append("one"))
    monkeypatch.setattr(window, "shrink_covers", lambda: done.append("several"))
    entry("Convert or shrink cover…").trigger()
    window.table.select_rows(window.rows[:2])
    entry("Convert or shrink covers…").trigger()
    assert done == ["one", "several"]

    asked = []
    monkeypatch.setattr(app, "PrepareDialog", lambda books, *_: asked.append(books) or SimpleNamespace(exec=lambda: 0))
    monkeypatch.setattr(window, "check_books", asked.append)
    for count in (1, 2):
        window.table.select_rows(window.rows[:count])
        entry("Prepare…").trigger()
        entry("Check…").trigger()
        assert asked == 2 * [[row.book for row in window.rows[:count]]]
        asked.clear()
    window.as_series.click()        # both views have the same menu
    entry("Convert").trigger()
    assert finish(window)[2] == "Ready" and {row.status for row in window.rows[:2]} == {"Done"}


def test_show_converted_file_only_with_one(window, m4b, monkeypatch):
    """The original itself is not the converted file, also where it has the name that this will get."""
    def is_offered():
        return next(a for a in window._book_menu().actions() if a.text() == "Show converted file").isEnabled()

    drop(window, m4b)
    window.table.selectRow(0)
    assert not is_offered()
    window.save_to(engine.REPLACE)
    assert window.rows[0].status == "Ready" and not is_offered()
    window.save_to(engine.FOLDER)
    folder = window.output.text()
    window.output.setText(str(m4b.parent))
    assert window.rows[0].status == "Ready" and not is_offered()
    window.output.setText(folder)
    window.start_button.click()
    assert finish(window) == ["Done"] and is_offered()


def test_converting_knows_the_pauses_that_were_kept(window, m4b, monkeypatch):
    drop(window, m4b)
    found, given, usual = [Pause(1.0, 2.0)], [], engine.convert
    kept_pauses.save(window.rows[0].book, found)

    def look(*args):
        given.append(args[-1])
        return usual(*args)
    monkeypatch.setattr(engine, "convert", look)
    window.start_button.click()
    finish(window)
    assert given == [found] and window.rows[0].status == "Done"


@pytest.mark.skipif(not hasattr(signal, "SIGUSR1"), reason="Windows has other ways to close a window")
def test_the_start_menu_can_close_it(window, monkeypatch):
    """Its signal does the same as the button of the window, so a window that is converting can still ask."""
    before, closed = signal.getsignal(signal.SIGUSR1), []
    monkeypatch.setattr(window, "close", lambda: closed.append(True))
    app.close_at_signal(window)
    try:
        for count in (1, 2):
            os.kill(os.getpid(), signal.SIGUSR1)
            for _ in range(100):
                QTest.qWait(20)
                if len(closed) == count:
                    break
            assert len(closed) == count
    finally:
        signal.set_wakeup_fd(-1)
        signal.signal(signal.SIGUSR1, before)
