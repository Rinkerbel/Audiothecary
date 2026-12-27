"""The data folder: a chosen one, only one app for each, and the lookup sources in it."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from converter import ROOT
from converter.books import data_folder
from converter.online import source_files
from converter.window import app

CHOSEN = "AUDIOTHECARY_DATA"
SOURCE = """from lookup import Source
class A(Source):
    name = "{name}"
    version = {version}
    hosts = ["https://example.com"]
    remark = "{remark}"
source = A()
"""


def test_what_the_app_does_with_it(tmp_path, monkeypatch):
    """Like for a new user: nothing from the settings folder of the user, which the first versions used."""
    old = tmp_path / "user" / "VoiceConverter"
    old.mkdir(parents=True)
    (old / "VoiceConverter.ini").write_text("[Window]\ntheme=dark\n")
    monkeypatch.setenv(CHOSEN, str(tmp_path / "fresh"))
    store, _ = app.open_store(tmp_path / "app", app.QSettings(str(old / "VoiceConverter.ini"), app.QSettings.IniFormat))
    assert not store.allKeys() and not list((tmp_path / "fresh").iterdir())
    code = "from converter.window import app; print(app.TITLE)"
    for fresh, title in (("1", "Audiothecary, fresh start (abc)"), ("", "Audiothecary, newest (abc)")):
        said = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, env={
            **os.environ, "AUDIOTHECARY_NEWEST": "abc", "AUDIOTHECARY_FRESH": fresh})
        assert said.stdout.strip() == title


# ---------------------------------------------------------------- one app for each data folder

@pytest.mark.parametrize("name", [CHOSEN, "VOICE_CONVERTER_DATA"])
def test_the_chosen_folder(tmp_path, monkeypatch, name):
    """Also with the name that a file for starting from before the new name of the app uses."""
    monkeypatch.setenv(name, str(tmp_path / "mine"))
    store, notes = app.open_store(tmp_path / "app")
    assert Path(store.fileName()) == tmp_path / "mine" / "settings.ini" and "mine" in notes[0]
    assert not (tmp_path / "app").exists()
    monkeypatch.setenv(name, str(tmp_path / "no" / "such"))
    with pytest.raises(OSError):
        app.open_store(tmp_path / "app")


def test_a_second_app_with_the_same_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(data_folder, "_lock", None)
    code = ("import sys, time; from converter.books import data_folder as d; print(d.take(sys.argv[1]), flush=True); "
            "sys.stdin.read()")
    other = subprocess.Popen([sys.executable, "-c", code, str(tmp_path)], cwd=ROOT, text=True, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE)
    try:
        assert other.stdout.readline().strip() == "True"
        assert not data_folder.take(tmp_path)
    finally:
        other.kill()
        other.communicate()
    assert data_folder.take(tmp_path)       # it was not closed properly, but is gone
    data_folder._lock.unlock()


@pytest.mark.skipif(sys.platform != "win32", reason="only there a file can be locked by being open")
def test_an_older_version_is_open(tmp_path, monkeypatch):
    monkeypatch.setattr(data_folder, "_lock", None)
    assert not data_folder.in_use(tmp_path)
    log = app.open_log(tmp_path)
    log.emit(app.logging.makeLogRecord({"msg": "x"}))
    assert data_folder.in_use(tmp_path) and not data_folder.take(tmp_path)
    log.close()
    assert not data_folder.in_use(tmp_path)
    assert os.path.getsize(tmp_path / "converter.log")


# ---------------------------------------------------------------- lookup sources

def test_which_sources_are_used(tmp_path):
    mine, theirs = tmp_path / "mine", tmp_path / "theirs"
    for folder in (mine, theirs):
        folder.mkdir()

    def write(folder, name, version, remark=""):
        (folder / f"{name}.py").write_text(SOURCE.format(name=name, version=version, remark=remark))
    known, log = {"deleted.py": [1, ""]}, []
    for name in ("same", "changed", "ahead"):
        for folder in (mine, theirs):
            write(folder, name, 1)
    write(mine, "own", 1)
    write(theirs, "extra", 1)
    write(theirs, "deleted", 1)
    assert list(source_files.newer(mine, sorted(theirs.glob("*.py")), known)) == ["extra.py"]
    # Later, there are newer ones, and the user changed something.
    write(mine, "changed", 1, "mine")
    write(mine, "ahead", 3)
    before = {path.name: path.read_bytes() for path in mine.iterdir()}
    for name in ("same", "changed", "ahead"):
        write(theirs, name, 2)
    chosen = source_files.newer(mine, sorted(theirs.glob("*.py")), known, log.append)
    assert sorted(chosen) == ["extra.py", "same.py"] and len(log) == 3
    folder, newer = source_files._Finder.folder, source_files._Finder.newer
    try:
        found = source_files.load(mine, newer=chosen)
        assert {name: source.version for name, source in found.items()} == {
            "ahead": 3, "changed": 1, "extra": 1, "own": 1, "same": 2}
        assert found["changed"].remark == "mine"
        states, _, _ = source_files.check(mine, known, {}, online=False, newer=chosen)
        assert sorted((s.file, s.version) for s in states) == [
            ("ahead.py", 3), ("changed.py", 1), ("extra.py", 1), ("own.py", 1), ("same.py", 2)]
    finally:
        source_files.forget()
        source_files._Finder.folder, source_files._Finder.newer = folder, newer
    assert {path.name: path.read_bytes() for path in mine.iterdir()} == before
