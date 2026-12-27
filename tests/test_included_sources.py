"""The lookup sources that come with the app: which ones, next to those of the user, and turned off."""

import json
import runpy
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from converter import ROOT
from converter.online import combine, lookup, source_files
from converter.window import app
from converter.window.lookup_dialog import places
from converter.window.source_dialog import SourcesDialog, news
from test_app import wait, window  # noqa: F401  (a fixture)
from test_source_files import folder, github, made  # noqa: F401  (fixtures)

FIVE = ["AudioSilo", "Audnexus", "Hardcover", "Open Library", "RanobeDB"]


@pytest.fixture
def inside(tmp_path, monkeypatch, own_modules):
    """Puts files into a folder as if the app came with them. An extra one is there too, but not in the index."""
    place = tmp_path / "inside"
    place.mkdir()
    (place / "extra.py").write_bytes(made(1, "Extra"))
    monkeypatch.setattr(source_files, "INCLUDED", place)

    def put(**files):
        for name, data in files.items():
            (place / f"{name}.py").write_bytes(data)
        (place / source_files.INDEX).write_text(json.dumps([path.name for path in place.glob("*.py")
                                                            if path.name != "extra.py"]))
    put()
    return put


def again(window):
    """Another start of the app with the same settings."""
    window.store.sync()
    return app.Window(QSettings(window.store.fileName(), QSettings.IniFormat))


def test_a_new_user_has_five_and_asks_them_together(window, monkeypatch, own_modules):
    monkeypatch.setattr(source_files, "INCLUDED", ROOT / "sources")
    window.lookup.sources = window._load_sources()
    assert sorted(window.lookup.sources) == FIVE and not window.source_problems
    assert not window.sources.exists()                          # nothing is put into the data folder
    assert window.lookup.source == "" and next(iter(places(window.lookup))) == combine.NAME
    assert "Open Database License" in window.lookup.sources["RanobeDB"].about


def test_who_works_on_the_app_has_all(inside, monkeypatch):
    inside(one=made(1, "One"))
    assert [path.name for path in source_files.included()] == ["one.py"]
    assert [path.name for path in source_files.included(everything=True)] == ["extra.py", "one.py"]
    monkeypatch.setattr(source_files, "INCLUDED", Path("not there"))
    assert source_files.included() == []


def test_the_built_app_gets_the_included_ones():
    [hook] = (ROOT / "hooks").glob("*source_files.py")
    assert hook.name == f"hook-{source_files.__name__}.py"
    datas = runpy.run_path(str(hook))["datas"]
    assert {place for _, place in datas} == {"sources"} and all(Path(path).is_file() for path, _ in datas)
    assert sorted(Path(path).name for path, _ in datas) == [
        "audiosilo.py", "audnexus.py", "hardcover.py", "index.json", "openlibrary.py", "ranobedb.py"]


def test_what_was_installed_before_is_there_once(window, inside):
    """Someone who unpacked the zip of an older version, and has a source of their own."""
    window.sources.mkdir()
    for name, version in (("same", 2), ("old", 1), ("ahead", 3), ("own", 1)):
        (window.sources / f"{name}.py").write_bytes(made(version, name))
    known = {"old.py": [1, source_files._sha256(made(1, "old"))]}
    window.store.setValue("Lookup/known_files", json.dumps(known))
    inside(same=made(2, "same"), old=made(2, "old"), ahead=made(2, "ahead"), fresh=made(2, "fresh"))
    before = {path.name: path.read_bytes() for path in window.sources.iterdir()}
    found = window._load_sources()
    assert {name: source.version for name, source in found.items()} == {
        "same": 2, "old": 2, "ahead": 3, "own": 1, "fresh": 2}
    states, *_ = source_files.check(window.sources, known, {}, online=False, newer=window.newer_sources)
    assert sorted(state.file for state in states) == ["ahead.py", "fresh.py", "old.py", "own.py", "same.py"]
    assert {path.name: path.read_bytes() for path in window.sources.iterdir()} == before


def test_updates_of_an_included_one(folder, github, inside):  # noqa: F811
    """Looking for updates must not make the app think that the user deleted or changed its file."""
    mine = lambda version, name: made(version, name, address=f"{github.address}{name}.py")
    inside(new=mine(2, "new"), old=mine(2, "old"))
    (folder / "old.py").write_bytes(mine(1, "old"))
    known = {"old.py": [1, source_files._sha256(mine(1, "old"))]}
    github.files |= {"new.py": mine(2, "new"), "old.py": mine(2, "old")}

    def look():
        nonlocal known
        used = source_files.newer(folder, source_files.included(), known)
        source_files.load(folder, newer=used)
        states, _, known = source_files.check(folder, known, {}, newer=used)
        return used, {state.file: state for state in states}
    for _ in range(2):
        used, states = look()
        assert sorted(used) == ["new.py", "old.py"] and {s.status for s in states.values()} == {"Up to date"}
    github.files["new.py"] = mine(3, "new")
    offer = look()[1]["new.py"].offer
    assert (offer.old, offer.version, offer.changed, offer.deleted) == (2, 3, False, False)
    source_files.install(folder, offer, known)
    used, states = look()
    assert sorted(used) == ["old.py"] and states["new.py"].version == 3 and states["new.py"].status == "Up to date"
    inside(new=mine(4, "new"))                      # a newer version of the app brings a newer one
    assert sorted(look()[0]) == ["new.py", "old.py"]


def test_an_update_that_builds_on_an_included_one(folder, inside):  # noqa: F811
    inside(base=made(1, "Base"))
    source_files.load(folder, newer=source_files.newer(folder, source_files.included(), {}))
    data = b"from sources.base import A\nclass Mine(A):\n    name = 'Mine'\nsource = Mine()"
    source_files.install(folder, source_files.Offer("mine.py", "Mine", 1, None, "", data), {})
    assert (folder / "mine.py").read_bytes() == data


def test_turning_one_off(window, inside, monkeypatch):
    inside(one=made(1, "One"), two=made(1, "Two", extra="1 / 0"))
    monkeypatch.setattr(source_files, "_get", lambda address: b"[]")
    window.lookup.sources = window._load_sources()
    window.show_sources()

    def card(name):
        return next(card for card in window.sources_window.cards if card.state.file == name + ".py")
    window.check_sources()
    wait(lambda: len(window.sources_window.cards) == 2)
    assert list(window.lookup.sources) == ["One"] and card("one").on.isChecked()
    assert "1 cannot be loaded" in window.puzzle.accessibleDescription()
    card("two").on.click()
    assert card("two").status.text() == "Turned off" and not window.puzzle.accessibleDescription()
    card("one").on.click()
    assert not window.lookup.sources and not card("one").on.isChecked()
    later = again(window)
    assert not later.lookup.sources and not later.source_problems       # it is not even run
    later.deleteLater()
    window._check_sources_again()
    wait(lambda: window.sources_window.again.isEnabled())
    assert card("one").status.text() == "Turned off"
    card("two").on.click()
    assert "ZeroDivisionError" in card("two").status.text()
    card("one").on.click()
    assert list(window.lookup.sources) == ["One"] and card("one").status.text() != "Turned off"
    window.sources_window.reject()


def test_what_is_off_is_left_alone(window, monkeypatch):
    """No question about its updates, and no picture from its site. A window that came by itself asks no site at all."""
    asked = []
    monkeypatch.setattr(lookup, "site_icon", asked.append)
    offer = source_files.Offer("b.py", "B", 2, 1, "", b"")
    states = [source_files.State(f"{name}.py", name, 1, icon=f"https://{name}.test/i.png", off=name == "b",
                                 offer=offer if name == "b" else None) for name in "ab"]
    assert not news(states)
    itself = SourcesDialog(window, asking=True)
    itself.show_states(states)
    time.sleep(0.1)
    assert not asked
    dialog = SourcesDialog(window)
    dialog.show_states(states)
    wait(lambda: asked)
    time.sleep(0.1)
    assert asked == ["https://a.test/i.png"] and not dialog.chosen()
