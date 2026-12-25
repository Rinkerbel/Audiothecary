"""Tests for settings.ini, the sizes of the windows and what the main window shows."""

import ast
import json
import re
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

from test_app import cell, drop, wait, window  # noqa: F401  (window is a fixture)
from test_engine import cover, m4b  # noqa: F401
from converter.audio import engine
from converter.audio.engine import OpusSettings
from converter.books import settings
from converter.books.fields import Field, default_columns, default_fields
from converter.window import app, book_info
from converter.window.table import make_column

OPUS = {"container": "opus", "mode": "music", "bandwidth": "auto", "bitrate": 48, "vbr": "off",
        "complexity": 5, "frame_length": 2.5, "packet_loss": 3, "dtx": True,
        "disable_phase_inversion": False}


def open_ini(path):
    return QSettings(str(path), QSettings.IniFormat)


def old_store(path):
    """What version 1.3 wrote."""
    store = open_ini(path)
    columns = [make_column(f) for f in default_columns() if f.name != "ISBN"]
    state = [[c.key, 111 if c.key == "author" else c.width, c.shown] for c in columns]
    state.insert(0, state.pop(3))       # the series first
    for name, value in {
            "output": "C:\\Books\\Converted", "processes": 7, "split": False, "detailed_log": True,
            "cover_compress": False, "cover_quality": 55, "lookup_source": "Yen Press",
            "lookup_region": "de", "opus": json.dumps(OPUS),
            "columns": json.dumps({"columns": state, "sort": ["title", True]}),
            "fields": json.dumps([[f.label, f.name, f.kind] for f in default_fields()[:-3]]
                                 + [["Größe, x", "SIZE", "number"]])}.items():
        store.setValue(name, value)
    store.sync()
    return store


def test_settings_of_an_older_version(tmp_path):
    before = old_store(tmp_path / "settings.ini")
    text = (tmp_path / "settings.ini").read_bytes()
    assert "settings-old.ini" in settings.update(before)
    assert (tmp_path / "settings-old.ini").read_bytes() == text
    store = open_ini(tmp_path / "settings.ini")
    assert settings.load_opus(store) == OpusSettings(**OPUS)
    assert settings.load_fields(store) == default_fields()[:-3] + [
        Field("Größe, x", "SIZE", "number")]
    layout = settings.load_layout(store)
    assert [c[0] for c in layout["columns"][:3]] == ["series", "title", "author"]
    assert layout["columns"][2][1] == 111 and layout["sort"] == ["title", True]
    assert "isbn" in [c[0] for c in layout["columns"]]
    assert store.value("Conversion/output_folder") == "C:\\Books\\Converted"
    assert store.value("Conversion/processes", 0, int) == 7
    assert store.value("Conversion/split_books", True, bool) is False
    assert store.value("Log/detailed", False, bool) is True
    assert store.value("Cover/quality", 0, int) == 55
    assert store.value("Cover/format") == "Original"
    assert store.value("Lookup/source") == "Yen Press" and store.value("Lookup/store") == "de"
    assert not store.childKeys() and settings.update(store) == ""
    ini = (tmp_path / "settings.ini").read_text(encoding="utf-8")
    assert "[Opus]" in ini and "bitrate=48" in ini and "{" not in ini and "@" not in ini
    assert "02=Title, title, text, 262, shown" in ini


def test_damaged_settings(tmp_path):
    store = open_ini(tmp_path / "settings.ini")
    for name in ("opus", "columns", "fields", "column_list"):
        store.setValue(name, '{"columns": [["title"')
    store.sync()
    settings.update(store)
    assert settings.load_opus(store) == OpusSettings()
    assert settings.load_fields(store) == default_fields()
    assert settings.load_columns(store) == default_columns()
    assert settings.load_layout(store) is None
    # What somebody typed into the new file and cannot be used is left out.
    for name, value in {"Opus/bitrate": "lots", "Opus/complexity": 99, "Opus/mode": "MUSIC",
                        "Opus/dtx": "maybe", "Columns/01": "Title",
                        "TagFields/01": ["a", "b"]}.items():
        store.setValue(name, value)
    assert settings.load_opus(store) == OpusSettings(mode="music")
    assert settings.load_columns(store) == default_columns()
    assert settings.load_fields(store) == default_fields()


def test_a_file_that_is_no_settings_file(tmp_path):
    (tmp_path / "settings.ini").write_bytes(b"\x00\xff[[broken\n=\n%%%")
    QApplication.instance() or QApplication([])
    window = app.Window(open_ini(tmp_path / "settings.ini"))
    assert window.settings == OpusSettings()
    window.close()


def visible_width(table):
    header = table.horizontalHeader()
    return sum(header.sectionSize(i) for i in range(header.count()))


def test_columns_fill_the_view(window, m4b):  # noqa: F811
    drop(window, m4b)
    table = window.table
    window.resize(1200, 760)        # the screen of a test can be smaller than the usual window
    QApplication.processEvents()
    assert visible_width(table) == table.viewport().width()
    assert not table.horizontalScrollBar().isVisible()
    title, status = (cell(window, name).column() for name in ("Title", "Status"))
    table.setColumnWidth(title, 100)
    assert visible_width(table) == table.viewport().width()
    table.setColumnWidth(title, 2000)
    assert table.columnWidth(status) == 155 and visible_width(table) > table.viewport().width()
    table.setColumnWidth(title, 100)
    # Another last column gets the space, and what is saved is the width without it.
    table._show_column(status, False)
    assert visible_width(table) == table.viewport().width()
    assert ["status", 155, False] in table.layout_state()["columns"]
    window.resize(window.width() - 60, window.height())
    QApplication.processEvents()
    assert visible_width(table) == table.viewport().width()


def test_sizes_are_remembered(window):  # noqa: F811
    window.resize(1700, 760)
    window.info.splitter.setSizes([400, 300])
    dividers = window.info.splitter.sizes()
    window.close()
    again = app.Window(window.store)
    assert (again.width(), again.height()) == (1700, 760)
    again.show()
    QApplication.processEvents()
    assert abs(again.info.splitter.sizes()[0] - dividers[0]) < 25
    again.close()
    window.store.setValue("Window/main_position", [90000, 90000])   # that screen is gone
    lost = app.Window(window.store)
    assert lost.x() < 5000


def test_details_of_books(window, m4b, tmp_path):  # noqa: F811
    import shutil
    other = tmp_path / "other.m4b"
    shutil.copyfile(m4b, other)
    drop(window, m4b, other)
    window.rows[1].book.set("title", "Other")
    window.rows[1].book.set("DESCRIPTION", "Something\n\nlong")
    window.table.selectRow(1)
    wait(lambda: " JPEG, " in window.info.text())
    text = window.info.text()
    for part in ("Other", "Something\n\nlong", "AAC-LC", "kHz", "M4B", str(other), " JPEG, "):
        assert part in text
    window.table.selectAll()
    text = window.info.text()
    assert "2 books selected" in text and "2 of 2 books have one" in text and "in total" in text
    assert "J. Michael Tatum" in text and "ouble-click" not in text
    window.table.clearSelection()
    assert window.info.cover.picture.isNull() and "books" not in window.info.text()


@pytest.mark.parametrize("remove", [True, False])
def test_finished_books_leave_the_list(window, m4b, tmp_path, remove):  # noqa: F811
    broken = tmp_path / "broken.m4b"
    broken.write_bytes(m4b.read_bytes())
    drop(window, m4b, broken)
    window.rows[1].book.path = tmp_path / "text.m4b"
    (tmp_path / "text.m4b").write_text("This is not a book.")
    window.remove_done.setChecked(remove)
    window.start_button.click()
    wait(lambda: not window.running)
    assert [r.status for r in window.rows] == (["Failed"] if remove else ["Done", "Failed"])
    assert ("Removed from the list" in window.left.text()) == remove
    assert m4b.exists()
    assert app.Window(window.store).remove_done.isChecked() == remove


def test_the_window_stays_where_it_was(window):  # noqa: F811
    """The place is that of the inside, so a window with a title bar must not be moved there with its frame."""
    window.show()
    window.setGeometry(60, 80, 900, 640)
    for _ in range(2):
        QApplication.processEvents()
        place = window.geometry()
        window.close()
        window = app.Window(window.store)
        window.show()
        QApplication.processEvents()
        assert window.geometry() == place
    window.close()
    window.deleteLater()


def test_the_subtitle_is_no_field_any_more(tmp_path):
    """Except for those who changed the list, and kept it."""
    store, usual = open_ini(tmp_path / "settings.ini"), default_fields()
    assert "SUBTITLE" not in [field.name for field in usual]
    old = [usual[0], Field("Subtitle", "SUBTITLE"), *usual[1:]]
    settings.save_fields(store, old)
    assert settings.load_fields(store) == usual
    for own in (old[:-1], old + [Field("Mood", "MOOD")], [old[1], old[0], *old[2:]]):
        settings.save_fields(store, own)
        assert settings.load_fields(store) == own


@pytest.mark.parametrize("codec, profile, shown", [
    ("aac", "LC", "AAC-LC"), ("aac", "HE-AAC", "HE-AAC"), ("aac", "xHE-AAC", "xHE-AAC"), ("aac", "Main", "AAC-Main"),
    ("aac", "", "AAC"), ("mp3", "", "MP3")])
def test_the_kind_of_aac(codec, profile, shown):
    assert book_info.audio_facts(engine.Book(Path("a.m4b"), codec=codec, profile=profile))[0] == shown


def test_texts_are_about_players_in_general():
    """The name of the Voice player is only in the tooltip of a chapter, for what that player does by itself."""
    found = set()
    for path in (Path(app.__file__).parent).glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.search(r"\bVoice\b", node.value):
                found.add((path.name, node.value))
    assert all(name == "chapter_editor.py" and text == "Voice shows: "
               or name == "dialogs.py" and ("Voice: for speech" in text or "Recommended: Voice." in text)
               for name, text in found), found
