"""Uses the real window, without a screen."""

import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QBuffer, QMimeData, QPointF, QSettings, Qt, QUrl
from PySide6.QtGui import QColor, QDropEvent, QImage, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

from test_engine import TOOLS, cover, digest, m4b  # noqa: F401  (fixtures)
import app
import engine
from dialogs import CoverDialog, OpusDialog, TagEditor
from engine import OpusSettings
from table import COLUMNS


@pytest.fixture
def window(tmp_path):
    qt = QApplication.instance() or QApplication([])
    window = app.Window(QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat))
    window.show()
    yield window
    window.closing.set()
    window.stop.set()
    wait(lambda: not window.running)
    window.deleteLater()
    qt.processEvents()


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
    column = [c.label for c in COLUMNS].index(label)
    return window.table.sorter.index(row, column)


def test_drop_a_folder_and_convert(window, m4b):
    before = digest(m4b)
    folder = m4b.parent
    drop(window, folder)
    assert [r.book.path for r in window.rows] == [m4b]
    assert window.output.text() == str(folder / "Converted")
    assert cell(window, "Series").data() == "Spice and Wolf"
    assert "J. Michael Tatum" in window.details.text() and not window.cover.pixmap().isNull()

    window.start_button.click()
    wait(lambda: not window.running)
    assert window.rows[0].status == "Done", window.rows[0].detail
    assert engine.read_book(folder / "Converted" / m4b.name, TOOLS).codec == "opus"
    assert digest(m4b) == before

    drop(window, folder)    # neither the same book nor the converted one is added
    assert len(window.rows) == 1
    window.start_button.click()
    assert window.rows[0].status == "Already converted" and not window.running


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
    window.start_button.click()
    assert window.rows[0].status == "Not converted" and digest(m4b) == before


def test_settings_window_gives_back_what_it_was_given(window):
    for settings in [
            OpusSettings(),
            OpusSettings("opus", "auto", "superwideband", 48, "constrained", 5, 40, 5, True, True),
            OpusSettings("m4b", "voice", "wideband", 24, "off", 9, 60, 5, True),
            OpusSettings("m4b", "music", "fullband", 96, "constrained", 10, 2.5)]:
        assert OpusDialog(settings).settings() == settings


def test_settings_window_greys_out_what_a_mode_does_not_have(window):
    dialog = OpusDialog(OpusSettings(vbr="constrained", packet_loss=5, dtx=True))

    def available(mode):
        dialog.mode.setCurrentIndex(dialog.mode.findData(mode))
        return [w.isEnabled() for w in (dialog.constrained, dialog.loss, dialog.dtx)]

    assert available("voice") == [False, True, True] and dialog.settings().vbr == "on"
    assert available("music") == [True, False, False] and not dialog.settings().dtx
    assert available("auto") == [True, True, True]
    dialog.vbr.setChecked(False)
    assert available("auto") == [False, True, True]


def test_another_ffmpeg_on_the_computer_is_not_used(window, monkeypatch, tmp_path):
    assert engine.shutil.which("ffmpeg")
    monkeypatch.setattr(engine, "APP_DIR", tmp_path)
    window._find_ffmpeg()
    assert not window.warning_bar.isHidden() and not window.add_files.isEnabled()


def test_settings_move_next_to_the_app(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    before = QSettings(str(old / "VoiceConverter.ini"), QSettings.IniFormat)
    before.setValue("opus", '{"application": "voip", "bitrate": 24}')
    before.sync()
    (old / "edits.json").write_text("{}")
    (old / "cover-1").write_bytes(b"x")
    names = sorted(p.name for p in old.iterdir())

    store, note = app.open_store(new, before)
    assert "Copied" in note and Path(store.fileName()) == new / "settings.ini"
    assert sorted(p.name for p in new.iterdir()) == ["cover-1", "edits.json", "settings.ini"]
    assert sorted(p.name for p in old.iterdir()) == names
    store.setValue("opus", '{"mode": "music"}')
    store.sync()
    again, note = app.open_store(new, before)       # the second start copies nothing
    assert "music" in again.value("opus") and "Copied" not in note
    assert "voip" in before.value("opus")


def test_settings_when_the_folder_is_not_writable(tmp_path, monkeypatch):
    before = QSettings(str(tmp_path / "old" / "VoiceConverter.ini"), QSettings.IniFormat)

    def refuse(**_):
        raise PermissionError("no")
    monkeypatch.setattr(app.tempfile, "TemporaryFile", refuse)
    store, note = app.open_store(tmp_path, before)
    assert store is before and "cannot be saved next to the app" in note


def test_rows_alternate_softly_in_any_theme(window):
    qt = QApplication.instance()
    usual = qt.palette()
    try:
        for base, text in [("#ffffff", "#000000"), ("#1e1e1e", "#ffffff")]:
            palette = QPalette(usual)
            palette.setColor(QPalette.Base, QColor(base))
            palette.setColor(QPalette.Text, QColor(text))
            palette.setColor(QPalette.AlternateBase, QColor("#0000ff"))
            qt.setPalette(palette)
            qt.processEvents()
            mix = window.table.palette().color(QPalette.AlternateBase)
            assert mix.name() == {"#ffffff": "#f5f5f5", "#1e1e1e": "#272727"}[base]
    finally:
        qt.setPalette(usual)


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
    target = m4b.parent / "Converted" / m4b.name
    assert engine.read_book(target, TOOLS).author == "Someone"

    # Editing a finished book only renews its tags.
    window.model.setData(window.table.sorter.mapToSource(cell(window, "Part")), "2")
    assert window.rows[0].status == "Tags changed"
    window.start_button.click()
    assert finish(window) == ["Done"] and "Updating the tags" in window.log.toPlainText()
    result = engine.read_book(target, TOOLS)
    assert (result.author, result.part, len(result.chapters)) == ("Someone", "2", 3)
    window.start_button.click()
    assert window.rows[0].status == "Already converted"
    assert digest(m4b) == before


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
    again.undo_edits()
    assert not book.is_edited() and book.series == "Spice and Wolf"
    assert not list(tmp_path.glob("cover-*"))
    again.deleteLater()


def test_edit_several_books_at_once(window, m4b):
    other = m4b.with_name("other.m4b")
    other.write_bytes(m4b.read_bytes())
    drop(window, m4b.parent)
    books = [row.book for row in window.rows]
    books[1].set("title", "Another title")
    editor = TagEditor(books)
    assert editor.fields["title"].placeholderText() == "<different values>"
    assert editor.fields["author"].text() == "Isuna Hasekura"
    editor.fields["GENRE"].setText("Fantasy")
    editor.fields["GENRE"].setModified(True)
    editor._add_row("mood", "calm")
    editor.others.selectRow([editor.others.item(r, 0).text()
                             for r in range(editor.others.rowCount())].index("RELEASE DATE"))
    editor.remove_tags()
    editor.accept()
    assert [b.title for b in books] == ["Spice and Wolf, Vol. 1", "Another title"]
    for book in books:
        assert book.tags["GENRE"] == ["Fantasy"] and book.tags["MOOD"] == ["calm"]
        assert "RELEASE DATE" not in book.tags and book.author == "Isuna Hasekura"


def test_sort_and_convert_only_the_selected_book(window, m4b):
    for name in ("b.m4b", "c.m4b"):
        m4b.with_name(name).write_bytes(m4b.read_bytes())
    drop(window, m4b.parent)
    for row, part in zip(window.rows, ["10", "9", "1"]):
        row.book.set("part", part)
    part = cell(window, "Part").column()
    window.table.sortByColumn(part, Qt.AscendingOrder)
    assert [cell(window, "Part", i).data() for i in range(3)] == ["1", "9", "10"]
    window.table.selectRow(0)
    assert window.selected_button.text() == "Convert selected (1)"
    window.selected_button.click()
    finish(window)
    assert [r.status for r in window.table.ordered_rows()] == ["Done", "Ready", "Ready"]


def test_columns_are_remembered(window):
    column = cell(window, "Publisher").column()
    menu = window.table.column_menu()
    next(a for a in menu.actions() if a.text() == "Publisher").trigger()
    window.table.horizontalHeader().moveSection(1, 0)
    state = window.table.layout_state()
    window.close()
    again = app.Window(window.store)
    assert not again.table.isColumnHidden(column) and again.table.layout_state() == state
    again.deleteLater()


def test_cover_dialog(window, cover):
    image, buffer = QImage(300, 200, QImage.Format_ARGB32), QBuffer()
    image.fill(0)
    buffer.open(QBuffer.WriteOnly)
    image.save(buffer, "BMP")
    dialog = CoverDialog(bytes(buffer.data()), compress=False)
    assert dialog.compress.isChecked() and dialog.data.startswith(b"\xff\xd8")
    assert CoverDialog(cover, compress=False).data == cover
    small, big = CoverDialog(cover, quality=50), CoverDialog(cover, quality=95)
    assert len(small.data) < len(big.data)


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
    assert cell(window, "Title").data() == m4b.stem and cell(window, "Title").data(Qt.EditRole) == ""
