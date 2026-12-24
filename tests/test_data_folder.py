"""Tests for the folder that has everything the app saves."""

import os
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from converter.books import data_folder
from converter.window import app

LOOSE = {"settings.ini": b"[Opus]\nbitrate=24\n", "edits.json": b"{}", "converted.json": b"{}",
         "converter.log": b"log", "converter.log.1": b"old", "cover-" + "a" * 24: b"picture",
         "lookup-cache/x.json": b"1", "sources/mine.py": b"source"}
OTHERS = {"Voice Audiobook Converter 1.5.exe": b"app", "cover-mine.jpg": b"x", "book.m4b": b"x",
          "edits.json.bak": b"x"}


def put(folder, files):
    for name, data in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)


def content(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes()
            for path in folder.rglob("*") if path.is_file()}


@pytest.fixture
def place(tmp_path):
    (tmp_path / "app").mkdir()
    return tmp_path / "app"


def test_loose_files_move(place, tmp_path):
    put(place, {**LOOSE, **OTHERS})
    folder, said = data_folder.find(place, tmp_path / "other", packed=True)
    assert folder == place / data_folder.NAME and content(folder) == LOOSE
    assert {path.name for path in place.iterdir()} == {*OTHERS, data_folder.NAME}
    assert all(line.startswith("Moved ") for line in said) and not (tmp_path / "other").exists()
    assert data_folder.find(place, tmp_path / "other", packed=True) == (folder, [])    # second start
    assert content(folder) == LOOSE


def test_nothing_is_overwritten(place, tmp_path):
    """Such as when an older version was started again later."""
    folder = place / data_folder.NAME
    put(folder, {"settings.ini": b"new", "sources/a.py": b"new"})
    put(place, LOOSE)
    _, said = data_folder.find(place, tmp_path, packed=True)
    assert (folder / "settings.ini").read_bytes() == b"new"
    assert content(folder / "sources") == {"a.py": b"new"}
    assert (place / "settings.ini").read_bytes() == LOOSE["settings.ini"]
    assert (place / "sources/mine.py").exists() and sum("alone" in line for line in said) == 2
    assert (folder / "edits.json").exists()         # the others move, as after an interrupted start


def test_the_folder_from_before_the_new_name(place, tmp_path):
    old = place / data_folder.OLD_NAME
    put(old, LOOSE)
    store, _ = app.open_store(place, QSettings(str(tmp_path / "user" / "VoiceConverter.ini"), QSettings.IniFormat))
    assert Path(store.fileName()) == old / "settings.ini" and store.value("Opus/bitrate") == "24"
    assert content(old) == LOOSE and [path.name for path in place.iterdir()] == [old.name]
    old.rename(place / data_folder.NAME)        # by the user
    folder, said = data_folder.find(place, tmp_path / "other")
    assert folder == place / data_folder.NAME and content(folder) == LOOSE and not said
    put(old, {"settings.ini": b"older"})        # an old version was started again
    assert data_folder.find(place, tmp_path / "other")[0] == folder


def test_sources_only_with_files_and_not_from_the_code(place, tmp_path):
    (place / "sources").mkdir()
    data_folder.find(place, tmp_path, packed=True)
    assert (place / "sources").exists()
    put(place, {"sources/a.py": b"x"})
    data_folder.find(place, tmp_path, packed=False)
    assert (place / "sources/a.py").exists()


def test_a_file_that_cannot_be_moved(place, tmp_path, monkeypatch):
    put(place, LOOSE)
    rename = os.rename

    def refuse(path, target):
        if Path(path).name in ("edits.json", "sources"):
            raise PermissionError("in use")
        rename(path, target)
    monkeypatch.setattr(data_folder.os, "rename", refuse)
    folder, said = data_folder.find(place, tmp_path, packed=True)
    assert (place / "edits.json").exists() and (folder / "edits.json").read_bytes() == b"{}"
    assert (place / "sources/mine.py").exists() and not (folder / "sources").exists()
    assert sum("could not be moved" in line for line in said) == 2


def test_where_the_app_may_not_write(place, tmp_path, monkeypatch):
    put(place, {"sources/a.py": b"x"})

    def refuse(**_):
        raise PermissionError("no")
    monkeypatch.setattr(data_folder.tempfile, "TemporaryFile", refuse)
    old = QSettings(str(tmp_path / "user" / "VoiceConverter.ini"), QSettings.IniFormat)
    monkeypatch.setattr(data_folder.find, "__defaults__", (True,))
    for _ in range(2):
        store, said = app.open_store(place, old)
        assert store is old and "Nothing can be saved next to the app" in said[0]
        assert content(tmp_path / "user") == {"sources/a.py": b"x"}
    assert (place / "sources/a.py").exists()


def test_settings_of_the_first_versions(place, tmp_path):
    user = tmp_path / "user"
    put(user, {"edits.json": b"{}", "cover-1": b"x"})
    old = QSettings(str(user / "VoiceConverter.ini"), QSettings.IniFormat)
    old.setValue("opus", '{"application": "voip", "bitrate": 24}')
    old.sync()
    before = content(user)
    store, said = app.open_store(place, old)
    folder = place / data_folder.NAME
    assert "Copied" in said[0] and Path(store.fileName()) == folder / "settings.ini"
    assert set(content(folder)) == {"cover-1", "edits.json", "settings.ini"}
    assert content(user) == before
    store.setValue("opus", '{"mode": "music"}')
    store.sync()
    again, said = app.open_store(place, old)        # the second start copies nothing
    assert "music" in again.value("opus") and not any("Copied" in line for line in said)
    assert "voip" in old.value("opus")


def test_everything_is_in_that_folder(place, tmp_path):
    qt = QApplication.instance() or QApplication([])      # it may be the first test with a window
    old = QSettings(str(tmp_path / "user" / "VoiceConverter.ini"), QSettings.IniFormat)
    window = app.Window(app.open_store(place, old)[0])
    folder = place / data_folder.NAME
    assert window.sources == window.lookup.folder == folder / "sources"
    window._log("x")
    assert (folder / "converter.log").exists() and [p.name for p in place.iterdir()] == [folder.name]
    window.log_file.close()
    window.deleteLater()
    qt.processEvents()
