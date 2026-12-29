"""Tests for the folder that has everything the app saves."""

import os
from pathlib import Path

import pytest
from PySide6.QtCore import QLockFile, QSettings
from PySide6.QtWidgets import QApplication

from converter.books import data_folder
from converter.window import app

LOOSE = {"settings.ini": b"[Opus]\nbitrate=24\n", "edits.json": b"{}", "converted.json": b"{}",
         "converter.log": b"log", "converter.log.1": b"old", "cover-" + "a" * 24: b"picture",
         "lookup-cache/x.json": b"1", "sources/mine.py": b"source"}
OTHERS = {"Voice Audiobook Converter 1.5.exe": b"app", "cover-mine.jpg": b"x", "book.m4b": b"x",
          "edits.json.bak": b"x"}


NONE = Path("no such folder", "VoiceConverter.ini")       # nothing in the settings folder of the user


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
    folder, said = data_folder.find(place, tmp_path / "other", NONE, packed=True)
    assert folder == place / data_folder.NAME and content(folder) == LOOSE
    assert {path.name for path in place.iterdir()} == {*OTHERS, data_folder.NAME}
    assert all(line.startswith("Moved ") for line in said) and not (tmp_path / "other").exists()
    assert data_folder.find(place, tmp_path / "other", NONE, packed=True) == (folder, [])    # second start
    assert content(folder) == LOOSE


def test_nothing_is_overwritten(place, tmp_path):
    """Such as when an older version was started again later."""
    folder = place / data_folder.NAME
    put(folder, {"settings.ini": b"new", "sources/a.py": b"new"})
    put(place, LOOSE)
    _, said = data_folder.find(place, tmp_path, NONE, packed=True)
    assert (folder / "settings.ini").read_bytes() == b"new"
    assert content(folder / "sources") == {"a.py": b"new"}
    assert (place / "settings.ini").read_bytes() == LOOSE["settings.ini"]
    assert (place / "sources/mine.py").exists() and sum("alone" in line for line in said) == 2
    assert (folder / "edits.json").exists()         # the others move, as after an interrupted start


def test_the_folder_from_before_the_new_name(place, tmp_path):
    old = place / data_folder.OLD_NAME
    put(old, LOOSE)
    store, _ = app.open_store(place, QSettings(str(tmp_path / "user" / "VoiceConverter.ini"), QSettings.IniFormat),
                              tmp_path / "own")
    assert Path(store.fileName()) == old / "settings.ini" and store.value("Opus/bitrate") == "24"
    assert content(old) == LOOSE and [path.name for path in place.iterdir()] == [old.name]
    old.rename(place / data_folder.NAME)        # by the user
    folder, said = data_folder.find(place, tmp_path / "other", NONE)
    assert folder == place / data_folder.NAME and content(folder) == LOOSE and not said
    put(old, {"settings.ini": b"older"})        # an old version was started again
    assert data_folder.find(place, tmp_path / "other", NONE)[0] == folder


def test_sources_only_with_files_and_not_from_the_code(place, tmp_path):
    (place / "sources").mkdir()
    data_folder.find(place, tmp_path, NONE, packed=True)
    assert (place / "sources").exists()
    put(place, {"sources/a.py": b"x"})
    data_folder.find(place, tmp_path, NONE, packed=False)
    assert (place / "sources/a.py").exists()


def test_a_file_that_cannot_be_moved(place, tmp_path, monkeypatch):
    put(place, LOOSE)
    rename = os.rename

    def refuse(path, target):
        if Path(path).name in ("edits.json", "sources"):
            raise PermissionError("in use")
        rename(path, target)
    monkeypatch.setattr(data_folder.os, "rename", refuse)
    folder, said = data_folder.find(place, tmp_path, NONE, packed=True)
    assert (place / "edits.json").exists() and (folder / "edits.json").read_bytes() == b"{}"
    assert (place / "sources/mine.py").exists() and not (folder / "sources").exists()
    assert sum("could not be moved" in line for line in said) == 2


# ---------------------------------------------------------------- in the settings of the user

OLD = {**{name: data for name, data in LOOSE.items() if name != "settings.ini"}, "covers/cover-" + "b" * 24: b"picture",
       "speech/ggml-small.bin": b"model"}


@pytest.fixture
def user(tmp_path):
    """The settings folder of the user, with what version 1.7 kept there."""
    put(tmp_path / "user" / "VoiceConverter", {**OLD, "VoiceConverter.ini": LOOSE["settings.ini"]})
    return tmp_path / "user"


def start(place, user):
    old = QSettings(str(user / "VoiceConverter" / "VoiceConverter.ini"), QSettings.IniFormat)
    store, said = app.open_store(place, old, user / "audiothecary")
    return Path(store.fileName()).parent, said, store


def install(place):
    (place / data_folder.INSTALLED).write_text("")


def refuse(*_, **__):
    raise PermissionError("no")


def test_an_installed_app_keeps_nothing_next_to_it(place, tmp_path):
    install(place)
    folder, said, store = start(place, tmp_path / "user")
    assert folder == tmp_path / "user" / "audiothecary" and len(said) == 1 and folder.is_dir()
    store.setValue("Opus/bitrate", 32)
    store.sync()
    assert (folder / "settings.ini").exists() and [path.name for path in place.iterdir()] == [data_folder.INSTALLED]


def test_data_next_to_an_installed_app_is_used(place, user):
    """Such as when it was installed into the folder of the single file."""
    install(place)
    put(place / data_folder.NAME, LOOSE)
    before = content(user)
    folder, _, store = start(place, user)
    assert folder == place / data_folder.NAME and store.value("Opus/bitrate") == "24"
    assert content(folder) == LOOSE and content(user) == before


def test_data_with_the_first_name_of_the_app_moves(place, user):
    install(place)
    for expected in ("Moved your data", "Settings: "):      # the second start finds it there
        folder, said, store = start(place, user)
        assert said[0].startswith(expected) and store.value("Opus/bitrate") == "24"
        assert content(folder) == {**OLD, "settings.ini": LOOSE["settings.ini"]}
        assert [path.name for path in user.iterdir()] == ["audiothecary"]


def test_it_also_moves_where_the_app_may_not_write(place, user, monkeypatch):
    put(place, {"sources/a.py": b"x"})
    monkeypatch.setattr(data_folder.tempfile, "TemporaryFile", refuse)
    monkeypatch.setattr(data_folder.find, "__defaults__", (True,))
    for _ in range(2):
        folder, said, _ = start(place, user)
        assert folder == user / "audiothecary" and "Nothing can be saved next to the app" in said[0]
        assert content(folder) == {**OLD, "settings.ini": LOOSE["settings.ini"]}
    assert (place / "sources/a.py").exists()


def test_sources_from_next_to_an_app_that_may_not_write(place, tmp_path, monkeypatch):
    put(place, {"sources/a.py": b"x"})
    monkeypatch.setattr(data_folder.tempfile, "TemporaryFile", refuse)
    monkeypatch.setattr(data_folder.find, "__defaults__", (True,))
    for _ in range(2):
        folder, _, _ = start(place, tmp_path / "user")
        assert content(folder) == {"sources/a.py": b"x"}
    assert (place / "sources/a.py").exists()


def test_a_start_that_ended_while_it_moved(place, user):
    install(place)
    (user / "VoiceConverter").rename(user / "audiothecary")
    folder, _, store = start(place, user)
    assert store.value("Opus/bitrate") == "24" and content(folder) == {**OLD, "settings.ini": LOOSE["settings.ini"]}


def test_newer_data_is_not_replaced(place, user):
    install(place)
    put(user / "audiothecary", {"settings.ini": b"[Opus]\nbitrate=64\n"})
    before = content(user)
    assert start(place, user)[2].value("Opus/bitrate") == "64" and content(user) == before


def test_from_another_drive(place, user, monkeypatch):
    install(place)
    before, rename = content(user / "VoiceConverter"), os.rename
    put(user / "audiothecary.new", {"half": b"x"})      # of a copy that was interrupted
    monkeypatch.setattr(data_folder.os, "rename", lambda path, target: refuse() if Path(path).name == "VoiceConverter"
                        else rename(path, target))
    folder, said, store = start(place, user)
    assert said[0].startswith("Copied your data") and store.value("Opus/bitrate") == "24"
    assert content(folder) == {**OLD, "settings.ini": LOOSE["settings.ini"]}
    assert content(user / "VoiceConverter") == before and not (user / "audiothecary.new").exists()


def test_data_that_cannot_be_moved_is_used_where_it_is(place, user, monkeypatch):
    install(place)
    before = content(user)
    monkeypatch.setattr(data_folder.os, "rename", refuse)
    folder, said, store = start(place, user)
    assert folder == user / "VoiceConverter" and said[0].startswith("Left your data")
    assert store.value("Opus/bitrate") == "24" and content(user) == before


def test_data_of_an_app_that_is_open_stays(place, user):
    install(place)
    lock = QLockFile(str(user / "VoiceConverter" / "app.lock"))
    assert lock.tryLock(100)
    folder, said, _ = start(place, user)
    assert folder == user / "VoiceConverter" and "is open there" in said[0] and not (user / "audiothecary").exists()
    lock.unlock()
    assert start(place, user)[0] == user / "audiothecary"


def test_the_usual_folder_of_the_user():
    assert data_folder.of_user().name.lower() == "audiothecary" and data_folder.of_user().is_absolute()


# ---------------------------------------------------------------- next to the app

def test_settings_of_the_first_versions(place, tmp_path):
    user = tmp_path / "user"
    put(user, {"edits.json": b"{}", "cover-1": b"x"})
    old = QSettings(str(user / "VoiceConverter.ini"), QSettings.IniFormat)
    old.setValue("opus", '{"application": "voip", "bitrate": 24}')
    old.sync()
    before = content(user)
    store, said = app.open_store(place, old, tmp_path / "own")
    folder = place / data_folder.NAME
    assert "Copied" in said[0] and Path(store.fileName()) == folder / "settings.ini"
    assert set(content(folder)) == {"cover-1", "edits.json", "settings.ini"}
    assert content(user) == before
    store.setValue("opus", '{"mode": "music"}')
    store.sync()
    again, said = app.open_store(place, old, tmp_path / "own")        # the second start copies nothing
    assert "music" in again.value("opus") and not any("Copied" in line for line in said)
    assert "voip" in old.value("opus")


def test_everything_is_in_that_folder(place, tmp_path):
    qt = QApplication.instance() or QApplication([])      # it may be the first test with a window
    old = QSettings(str(tmp_path / "user" / "VoiceConverter.ini"), QSettings.IniFormat)
    window = app.Window(app.open_store(place, old, tmp_path / "own")[0])
    folder = place / data_folder.NAME
    assert window.sources == window.lookup.folder == folder / "sources"
    window._log("x")
    assert (folder / "converter.log").exists() and [p.name for p in place.iterdir()] == [folder.name]
    window.log_file.close()
    window.deleteLater()
    qt.processEvents()
