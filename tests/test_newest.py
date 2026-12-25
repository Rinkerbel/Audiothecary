"""Starting the newest version without a build, and the data folder that it shares with other copies of the app."""

import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from converter import ROOT
from converter.books import data_folder
from converter.online import source_files
from converter.window import app
from tools import start_newest as start

CHOSEN = "AUDIOTHECARY_DATA"
SOURCE = """from lookup import Source
class A(Source):
    name = "{name}"
    version = {version}
    hosts = ["https://example.com"]
    remark = "{remark}"
source = A()
"""


def run(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=T", "-c", "user.email=t@example.com",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


@pytest.fixture
def repos(tmp_path, monkeypatch):
    """GitHub, and the folder that is worked in. pip and ffmpeg are not needed."""
    github, work = tmp_path / "github", tmp_path / "work"
    (github / "ffmpeg").mkdir(parents=True)
    run(github, "init", "-q", "-b", "main")
    (github / "app.py").write_text("one")
    (github / "requirements.txt").write_text("nothing")
    (github / ".gitignore").write_text("/.newest/\n/.fresh/\n/bin/\n/data-folder.txt\n/Voice*/\n/voice*/\n/Audio*/\n/audio*/\n")
    (github / "ffmpeg" / "build.sh").write_text("--enable-encoder=libopus,aac \\\n--enable-muxer=mp4\n")
    run(github, "add", ".")
    run(github, "commit", "-q", "-m", "one")
    subprocess.run(["git", "clone", "-q", str(github), str(work)], check=True, capture_output=True)
    shutil.copytree(ROOT / "bin", work / "bin")
    installed = []
    monkeypatch.setattr(start, "install", lambda root, wanted: installed.append(wanted))
    return github, work, installed


def publish(github, text):
    (github / "app.py").write_text(text)
    run(github, "commit", "-qam", text)


def test_only_its_own_folder_changes(repos):
    github, work, installed = repos
    (work / "app.py").write_text("half finished")
    (work / "new.py").write_text("x")
    run(work, "add", "new.py")
    run(work, "checkout", "-q", "-b", "something")

    def state():
        return [start.git(*args, root=work) for args in (("status", "--porcelain=v2", "--branch"), ("diff",),
                                                         ("rev-parse", "main", "HEAD"))]
    before = state()
    new, told = start.prepare(work)
    assert (new / "app.py").read_text() == "one" and not told["AUDIOTHECARY_NOTE"] and installed == ["nothing"]
    publish(github, "two")
    (new / "app.py").write_text("damaged")
    new, told = start.prepare(work)
    assert (new / "app.py").read_text() == "two" and state() == before
    assert told["AUDIOTHECARY_NEWEST"] == start.git("rev-parse", "HEAD", root=github)[:7]
    assert told["AUDIOTHECARY_DATA"] == str(work / data_folder.NAME)
    assert (work / "app.py").read_text() == "half finished"


def test_without_a_connection(repos):
    github, work, _ = repos
    start.prepare(work)
    github.rename(github.with_name("gone"))
    new, told = start.prepare(work)
    assert (new / "app.py").read_text() == "one"
    assert "GitHub could not be reached" in told["AUDIOTHECARY_NOTE"]
    assert "so this is the version of " in told["AUDIOTHECARY_NOTE"]


def test_what_it_needs_cannot_be_installed(repos, monkeypatch):
    github, work, _ = repos
    start.prepare(work)
    publish(github, "two")

    def fails(root, wanted):
        raise subprocess.CalledProcessError(1, "pip")
    monkeypatch.setattr(start, "install", fails)
    new, told = start.prepare(work)
    assert (new / "app.py").read_text() == "one" and "The update did not work" in told["AUDIOTHECARY_NOTE"]


def test_install_only_if_something_changed(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    monkeypatch.setattr(start.subprocess, "run", lambda *args, **_: calls.append(args))
    for wanted in ("a", "a", "b", "b"):
        start.install(tmp_path, wanted)
    assert len(calls) == 2


def test_an_old_or_missing_ffmpeg(repos):
    github, work, _ = repos
    (github / "ffmpeg" / "build.sh").write_text("--enable-encoder=libopus,aac,flac\n")
    run(github, "commit", "-qam", "flac")
    _, told = start.prepare(work)
    assert "(without flac)" in told["AUDIOTHECARY_NOTE"]
    shutil.rmtree(work / "bin")
    with pytest.raises(start.Problem, match="ffmpeg is missing"):
        start.prepare(work)


def test_the_real_ffmpeg_has_everything(repos):
    _, work, _ = repos
    start.prepare(work)
    shutil.copy(ROOT / "ffmpeg" / "build.sh", work / start.FOLDER / "ffmpeg")
    assert not start.about_ffmpeg(work)


def test_the_data_of_another_copy(repos, tmp_path):
    github, work, _ = repos
    data = tmp_path / "data ä"
    data.mkdir()
    (data / "edits.json").write_text("first")
    (work / "data-folder.txt").write_text(f"{data}\n", encoding="utf-8")
    for text in ("later", "even later"):
        _, told = start.prepare(work)
        assert told["AUDIOTHECARY_DATA"] == str(data)
        assert (data / start.BACKUP / "edits.json").read_text() == "first"
        (data / "edits.json").write_text(text)
    data.rename(tmp_path / "moved")
    with pytest.raises(start.Problem, match="is not there"):
        start.prepare(work)


def test_the_data_from_before_the_new_name(repos):
    _, work, _ = repos
    old = work / data_folder.OLD_NAME
    old.mkdir()
    (old / "edits.json").write_text("first")
    _, told = start.prepare(work)
    assert told["AUDIOTHECARY_DATA"] == str(old) and (old / start.BACKUP / "edits.json").read_text() == "first"
    assert not (work / data_folder.NAME).exists()


# ---------------------------------------------------------------- a fresh start

def content(folder):
    """Everything in it, with the times."""
    return {str(path.relative_to(folder)): (path.stat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
            for path in [folder, *folder.rglob("*")]}


@pytest.fixture
def answers(monkeypatch):
    """What is typed at each question. More questions than answers are an error."""
    given = []
    monkeypatch.setattr("builtins.input", lambda _: given.pop(0))
    return given


@pytest.fixture
def usual(repos, tmp_path):
    """The data folder of every day, with something in it."""
    data = tmp_path / "every day"
    (data / "speech").mkdir(parents=True)
    for name in ("settings.ini", "edits.json", "library.db", "converter.log", "speech/model.bin"):
        (data / name).write_bytes(name.encode() * 50)
    (repos[1] / "data-folder.txt").write_text(str(data), encoding="utf-8")
    return data


def test_the_backup_has_no_empty_space(tmp_path):
    base = sqlite3.connect(tmp_path / "library.db")
    base.execute("create table one (data blob)")
    base.execute("insert into one values (?)", (b"x" * 3_000_000,))
    base.commit()
    base.execute("update one set data = 'still there'")
    base.commit()
    base.close()
    start.back_up(tmp_path)
    copy = tmp_path / start.BACKUP / "library.db"
    base = sqlite3.connect(copy)
    assert base.execute("select data from one").fetchall() == [("still there",)] and copy.stat().st_size < 50_000
    base.close()


def test_a_fresh_start(repos, usual, answers, capsys):
    _, work, _ = repos
    before = content(usual)
    _, told = start.prepare(work, True)
    data = work / start.FRESH / data_folder.NAME
    assert told["AUDIOTHECARY_DATA"] == str(data) and told["AUDIOTHECARY_FRESH"] and not list(data.iterdir())
    start.prepare(work, True)       # nothing in it yet, so there is nothing to ask
    (data / "settings.ini").write_text("mine")
    (data / "speech").mkdir()
    (data / "speech" / "model.bin").write_bytes(b"x" * 3_000_000)
    for answer in ("", "no", "g"):
        answers.append(answer)
        start.prepare(work, True)
        assert (data / "settings.ini").read_text() == "mine"
    assert "3 MB" in capsys.readouterr().out
    answers.append(" E ")
    start.prepare(work, True)
    assert not list(data.iterdir()) and not answers
    assert content(usual) == before and not start.git("status", "--porcelain", root=work)
    assert not start.prepare(work)[1]["AUDIOTHECARY_FRESH"]


def test_a_fresh_start_does_not_need_the_usual_data(repos, usual):
    _, work, _ = repos
    usual.rename(usual.with_name("moved"))
    with pytest.raises(start.Problem, match="put it back(.|\n)*Start fresh"):
        start.prepare(work)
    start.prepare(work, True)
    (work / "data-folder.txt").unlink()
    start.prepare(work, True)
    assert not usual.exists() and not (work / data_folder.NAME).exists()


def test_only_what_it_made_is_emptied(repos, usual, answers):
    _, work, _ = repos
    fresh, before = work / start.FRESH, content(usual)
    fresh.mkdir()
    (fresh / data_folder.NAME).mkdir()
    (fresh / data_folder.NAME / "edits.json").write_text("whose?")
    whose = content(fresh)
    with pytest.raises(start.Problem, match="not made by a fresh start"):
        start.prepare(work, True)
    assert content(fresh) == whose
    (fresh / start.MARKER).write_text(start.MARK, newline="\n")
    for place in (fresh, fresh / data_folder.NAME, work):       # it is, is in, or is around the usual one
        (work / "data-folder.txt").write_text(str(place), encoding="utf-8")
        with pytest.raises(start.Problem, match="usual data folder"):
            start.prepare(work, True)
    (work / "data-folder.txt").write_text(str(usual), encoding="utf-8")
    assert (fresh / data_folder.NAME / "edits.json").read_text() == "whose?"
    shutil.rmtree(fresh)
    if sys.platform == "win32":
        import _winapi
        _winapi.CreateJunction(str(usual), str(fresh))
    else:
        fresh.symlink_to(usual)
    with pytest.raises(start.Problem, match="is a link"):
        start.prepare(work, True)
    assert content(usual) == before


@pytest.mark.skipif(sys.platform != "win32", reason="made with a junction")
def test_a_link_in_it_is_not_followed(repos, usual, answers):
    import _winapi
    _, work, _ = repos
    before = content(usual)
    start.prepare(work, True)
    data = work / start.FRESH / data_folder.NAME
    _winapi.CreateJunction(str(usual), str(data / "speech"))
    _winapi.CreateJunction(str(usual), str(work / start.FRESH / "other"))
    answers.append("e")
    start.prepare(work, True)
    assert not list(data.iterdir()) and content(usual) == before


@pytest.mark.skipif(sys.platform != "win32", reason="only there a file can be locked by being open")
def test_the_code_stays_while_one_of_both_is_open(repos, usual, answers):
    github, work, _ = repos
    start.prepare(work)
    start.prepare(work, True)
    data = work / start.FRESH / data_folder.NAME
    for number, folder in enumerate((usual, data)):
        log = app.open_log(folder)
        log.emit(app.logging.makeLogRecord({"msg": "x"}))
        publish(github, f"open {number}")
        try:
            new, _ = start.prepare(work, folder is usual)       # the other one
            assert "open" not in (new / "app.py").read_text()
            if folder is data:
                with pytest.raises(start.Problem, match="open already"):
                    start.prepare(work, True)
        finally:
            log.close()
        if folder is usual:
            publish(github, "between")
            start.prepare(work)
    start.prepare(work)
    assert (new / "app.py").read_text() == "open 1"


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
    assert list(source_files.newer(mine, theirs, known)) == ["extra.py"]
    # Later, there are newer ones, and the user changed something.
    write(mine, "changed", 1, "mine")
    write(mine, "ahead", 3)
    before = {path.name: path.read_bytes() for path in mine.iterdir()}
    for name in ("same", "changed", "ahead"):
        write(theirs, name, 2)
    chosen = source_files.newer(mine, theirs, known, log.append)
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
