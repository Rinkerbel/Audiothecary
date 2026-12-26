"""What the app forgets by itself, and what it never forgets."""

import json
import os
import time

import pytest

from converter.audio.pauses import Pause
from converter.books import clean_up, kept_pauses
from converter.books.edits import EditStore
from converter.books.library import Library, Record
from converter.books.pictures import Pictures
from test_app import wait, window  # noqa: F401  (fixture)
from test_same_book import make

ONE, TWO = b"\xff\xd8one" * 50, b"\xff\xd8two" * 50


class App:
    def __init__(self, folder):
        self.folder = folder / "data"
        self.start()
        self.book = make(folder, "a", title="Tale")
        self.book.set_cover(ONE)
        self.book.set("title", "Another tale")
        self.edits.remember([self.book])
        self.library.put([Record.of(self.book, ONE)])
        self.converted = folder / "a.opus"
        self.converted.write_bytes(b"x")
        self.targets, self.listed, self.looked = {self.book.key: str(self.converted)}, set(), []

    def start(self):
        pictures = Pictures(self.folder)
        self.edits, self.library = EditStore(self.folder, pictures), Library(self.folder, pictures)

    def clean(self, there=ONE):
        self.start()
        clean_up.run(self.folder, self.edits, self.library, self.targets, self.listed,
                     lambda path: self.looked.append(path) or there)
        self.start()
        return len(list(self.edits.covers.glob("*")))

    def wait(self, days):
        file = self.folder / "off-list.json"
        file.write_text(json.dumps({key: since - days * 86400 for key, since in json.loads(file.read_text()).items()}))


@pytest.fixture
def of(tmp_path):
    return App(tmp_path)


def test_a_cover_goes_half_a_year_after_the_book(of):
    assert of.clean() == 1
    of.wait(181)
    assert of.clean() == 1 and not of.looked
    of.wait(2)
    assert of.clean() == 0 and of.looked
    [record] = of.library.all()
    assert record.title == "Another tale" and record.cover is None and not of.library.known()[0].cover
    again = make(of.book.path.parent, "a", title="Tale")
    of.edits.apply(again)
    assert again.title == "Another tale" and again.new_cover is None


def test_when_a_cover_stays(of):
    of.listed = {EditStore.key(of.book)}
    assert of.clean() == 1 and not (of.folder / "off-list.json").exists()
    of.listed = set()
    of.clean()
    of.wait(200)
    of.listed = {EditStore.key(of.book)}        # it is back, so the time begins again
    of.clean()
    of.listed = set()
    assert of.clean() == 1 and not of.looked
    of.wait(200)
    os.rename(of.converted, str(of.converted) + "x")        # such as on a drive that is not connected
    assert of.clean() == 1 and not of.looked
    os.rename(str(of.converted) + "x", of.converted)
    assert of.clean(TWO) == 1 and of.clean(None) == 1       # another cover was chosen after converting
    assert len(of.looked) == 1                              # and it does not look at every start
    of.wait(200)
    of.targets = {}                             # it was never converted
    assert of.clean() == 1 and len(of.looked) == 1


def test_a_picture_stays_while_anybody_uses_it(of):
    other = make(of.book.path.parent, "b", title="Other")
    other.set_cover(ONE)
    of.edits.remember([other])
    assert len(list(of.edits.covers.glob("*"))) == 1
    of.library.forget([str(of.book.path)])
    of.edits.forget(of.book)
    assert of.edits.cover(EditStore.key(other)) == ONE
    of.library.put([Record.of(other, ONE)])
    of.edits.forget(other)
    assert [record.cover for record in of.library.all()] == [ONE]
    of.library.forget([str(other.path)])
    assert not list(of.edits.covers.glob("*"))


def test_nothing_goes_when_the_edits_cannot_be_read(of):
    of.library.forget([str(of.book.path)])
    left = of.edits.covers / ("cover-" + "0" * 24)
    left.write_bytes(b"x")
    good = of.edits.file.read_bytes()
    of.edits.file.write_text("{")
    assert of.clean() == 2
    of.edits.file.write_bytes(good)
    assert of.clean() == 1 and not left.exists()        # nobody used that one


def test_pauses_go_when_nobody_needs_them(tmp_path, monkeypatch):
    monkeypatch.setattr(kept_pauses, "folder", tmp_path / "pauses")
    used, old = make(tmp_path, "a"), make(tmp_path, "b")
    for book in (used, old):
        kept_pauses.save(book, [Pause(1, 2)])
    for file in kept_pauses.folder.iterdir():
        os.utime(file, (time.time() - 100 * 86400,) * 2)
    assert kept_pauses.load(used)
    kept_pauses.clean_up()
    assert kept_pauses.load(used) and kept_pauses.load(old) is None


def test_the_window_cleans_up_at_the_start(window, monkeypatch):  # noqa: F811
    ran = []
    monkeypatch.setattr(clean_up, "run", lambda *args: ran.append(args))
    window.restore_list()
    wait(lambda: ran)
    assert window.edits.pictures is window.library.pictures and len(window.edits.pictures.users) == 2


def test_folders_that_a_crash_left_behind(tmp_path, monkeypatch):
    monkeypatch.setattr(clean_up.tempfile, "gettempdir", lambda: str(tmp_path))
    for name, days in (("audiothecary-old", 4), ("audiothecary-new", 1), ("listen-other", 9)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "sound.wav").write_text("x")
        when = clean_up.time.time() - days * 86400
        os.utime(tmp_path / name, (when, when))
    clean_up._temporary()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["audiothecary-new", "listen-other"]
