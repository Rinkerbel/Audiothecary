"""All that is known about one recording, from several copies that each have a part of it."""

import shutil

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from converter.books import library, together
from converter.books.library import CHAPTERS, COVER, EDITED, LISTED, OTHER, PEOPLE, SEEN, SERIES, TITLE, Known, Library, Record
from converter.books.together import OWN, Together
from converter.window import widgets
from converter.window.metadata_dialog import FIRST, KINDS, SEVERAL, MetadataDialog
from test_app import drop, wait, window  # noqa: F401  (fixture)
from test_engine import TOOLS, cover, m4b  # noqa: F401  (fixture)
from test_library import JPEG, named, ticks

PNG = b"\x89PNG" + b"y" * 9000
NAMES = [(0, "Prologue"), (500, "The road"), (900, "Home")]


def known(tmp_path, name, how=SEEN, picture=None, chapters=(), when=1, **tags):
    book = named(tmp_path / name / "tale.m4b", title="Tale", **tags)
    book.chapters = list(chapters)
    record = Record.of(book, picture)
    record.when = when
    return Known.of(record, how)


@pytest.fixture
def bare(tmp_path):
    return named(tmp_path / "new" / "tale.m4b", title="Tale")


def fields(one, book):
    return {name: new for some in library.advised(one.record, book)[0].values() for name, _, new in some}


def test_each_has_what_the_other_lacks(tmp_path, bare):
    a = known(tmp_path, "a", author="Ann", GENRE="Fantasy", chapters=NAMES)
    b = known(tmp_path, "b", narrator="Bob", series="Tales", part="3", PUBLISHER="House", picture=JPEG)
    for ones in ([a, b], [b, a]):
        whole = Together.made(ones, bare)
        assert fields(whole, bare) == {"author": "Ann", "narrator": "Bob", "series": "Tales", "part": "3", "GENRE": "Fantasy",
                                       "PUBLISHER": "House", "chapters": "3", "cover": "5 kB"}
        assert whole.is_useful and not any(map(whole.disagreements, KINDS))
        assert together.is_more(whole, a, bare) and together.is_more(whole, b, bare)
        log = together.told(whole.record, bare, [PEOPLE, CHAPTERS])
        assert f"author, chapters from {a.record.place} (seen)" in log and f"narrator from {b.record.place}" in log
        assert "GENRE" not in log
    library.take(whole.record, bare, library.KINDS)
    assert (bare.author, bare.narrator, bare.series, bare.part, bare.chapters) == ("Ann", "Bob", "Tales", "3", NAMES)


def test_one_with_everything_is_enough(tmp_path, bare):
    a = known(tmp_path, "a", author="Ann", narrator="Bob", chapters=NAMES)
    assert not Together.made([a, known(tmp_path, "b", author="Ann")], bare).is_useful
    assert Together.made([a, known(tmp_path, "b", author="Eve")], bare).is_useful


def test_three_that_disagree(tmp_path, bare):
    """Edited before in the list before only read, and newer before older."""
    seen = known(tmp_path, "seen", GENRE="Seen", narrator="Bob", when=9, chapters=[(n * 90, f"Chapter {n}") for n in range(20)])
    listed = known(tmp_path, "listed", LISTED, GENRE="Listed", LANGUAGE="en", chapters=NAMES[:2])
    old = known(tmp_path, "old", EDITED, GENRE="Old", when=2)
    new = known(tmp_path, "new2", EDITED, GENRE="New", when=3, chapters=NAMES)
    whole = Together.made([seen, listed, old, new], bare)
    assert [choice.key for choice in whole.disagreements(OTHER)["GENRE"]] == ["New", "Old", "Listed", "Seen"]
    assert fields(whole, bare)["GENRE"] == "New" and fields(whole, bare)["LANGUAGE"] == "en"
    # Chapters with names before those that only count, and more before fewer.
    assert [len(choice.one.record.chapters) for choice in whole.disagreements(CHAPTERS)[CHAPTERS]] == [3, 2, 20]
    whole.pick("GENRE", "Seen")
    whole.pick(CHAPTERS, whole.choices[CHAPTERS][2].key)
    assert fields(whole, bare)["GENRE"] == "Seen" and len(whole.record.chapters) == 20


def test_what_the_book_has_stays(tmp_path):
    book = named(tmp_path / "new" / "tale.m4b", title="Tale", narrator="Own", GENRE="Own", series="Own", part="1")
    book.chapters = [(0, "a"), (1, "b"), (2, "c"), (3, "d")]
    seen = known(tmp_path, "a", narrator="Bob", GENRE="Seen", author="Ann", chapters=NAMES)
    other = known(tmp_path, "b", series="Tales", part="2", LANGUAGE="en")
    whole = Together.made([seen, other], book)
    changes, good = library.advised(whole.record, book)
    assert good == {PEOPLE, OTHER} and changes[PEOPLE] == [("author", "", "Ann")] and changes[OTHER] == [("LANGUAGE", "", "en")]
    assert SERIES in changes and CHAPTERS in changes        # but they are not ticked
    whole.pick("GENRE", "Seen")
    assert ("GENRE", "Own", "Seen") in library.advised(whole.record, book)[0][OTHER]
    whole.pick("series", ("Tales", "2"))
    assert SERIES in library.advised(whole.record, book)[1]
    whole.pick("series", OWN)
    assert SERIES not in library.advised(whole.record, book)[0]


def test_a_part_stays_with_its_series(tmp_path, bare):
    a = known(tmp_path, "a", EDITED, series="Tales", when=5)
    b, c = known(tmp_path, "b", series="Other", part="7", when=4), known(tmp_path, "c", series="Tales", part="2")
    whole = Together.made([a, b, c], bare)
    assert (fields(whole, bare)["series"], fields(whole, bare)["part"]) == ("Tales", "2")
    bare.set("series", "Mine")
    alone = Together.made([known(tmp_path, "d", series="Other", part="7"), known(tmp_path, "e", author="Ann")], bare)
    changes, good = library.advised(alone.record, bare)
    assert SERIES not in good and good == {PEOPLE}


def test_only_the_same_recording(window, tmp_path, bare):  # noqa: F811
    """Not another version with another length, and none that may only be the same."""
    a, b = known(tmp_path, "a", author="Ann"), known(tmp_path, "b", narrator="Bob")
    longer = named(tmp_path / "long" / "tale.m4b", length=2100, title="Tale", author="Ann", GENRE="Longer")
    dialog = MetadataDialog([bare, named(tmp_path / "x" / "x1.m4b")], [a, b, Known.of(Record.of(longer))], TOOLS)
    first, second = dialog.sources
    assert first.itemText(1) == first.currentText() == "All that is known (2 copies)" and not dialog._record(0).tags.get("GENRE")
    assert not any("All that is known" in second.itemText(n) for n in range(second.count()))


def click(dialog, row, kind):
    column = FIRST + KINDS.index(kind)
    rect = dialog.table.visualItemRect(dialog.table.item(row, column))
    QTest.mouseClick(dialog.table.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(rect.right() - 10, rect.center().y()))


def test_choosing_in_the_window(window, tmp_path, bare, monkeypatch):  # noqa: F811
    bare.set("PUBLISHER", "Own")
    a = known(tmp_path, "a", EDITED, author="Ann", GENRE="Fantasy", PUBLISHER="House", picture=JPEG)
    b = known(tmp_path, "b", narrator="Bob", GENRE="Horror & more", PUBLISHER="Other", picture=PNG)
    dialog = MetadataDialog([bare], [a, b], TOOLS)
    dialog.show()
    marked = [kind for column, kind in enumerate(KINDS, FIRST) if dialog.table.item(0, column).data(SEVERAL)]
    assert marked == [COVER, OTHER] and ticks(dialog) == [PEOPLE, COVER, OTHER]
    other = dialog.table.item(0, FIRST + KINDS.index(OTHER))
    assert "GENRE" in other.toolTip().upper() and "Fantasy (from a, edited)" in other.toolTip()
    menus = []

    def choose(*words):
        def opened(menu, _):
            menus.append({one.text(): [action.text() for action in one.menu().actions() if action.text()] if one.menu() else None
                          for one in menu.actions()})
            for word in words:
                action = next(action for action in menu.actions() if word in action.text())
                menu = action.menu()
            action.trigger()
        monkeypatch.setattr(widgets, "open_menu", opened)
    dialog.table.item(0, FIRST + KINDS.index(PEOPLE)).setCheckState(Qt.Unchecked)
    choose("Genre", "Horror")
    click(dialog, 0, OTHER)
    assert menus[0] == {"Genre": ["Fantasy  (a, edited)", "Horror && more  (b, only added)"],
                        "Publisher": ["House  (a, edited)", "Other  (b, only added)", "Keep what the book has: Own"]}
    choose("Publisher", "Keep")
    click(dialog, 0, OTHER)
    choose("9 kB")
    click(dialog, 0, COVER)
    assert ticks(dialog) == [COVER, OTHER]          # and what was not ticked stays like that
    [(book, record, kinds)] = dialog.chosen()
    library.take(record, book, kinds)
    assert (book.genre, book.get("PUBLISHER"), book.new_cover, book.author) == ("Horror & more", "Own", PNG, "")
    click(dialog, 0, PEOPLE)            # nothing disagrees there
    assert len(menus) == 3


def test_a_cover_whose_file_is_gone(window, m4b, tmp_path):  # noqa: F811
    """The next copy that still has one gives it."""
    from converter.audio.engine import read_book
    whole = read_book(m4b, TOOLS)
    here, gone = tmp_path / "here" / "tale.m4b", tmp_path / "gone" / "tale.m4b"
    for place in (here, gone):
        place.parent.mkdir()
        shutil.copy(m4b, place)
    ones = []
    for place, when, tag in ((gone, 5, "PUBLISHER"), (here, 1, "LANGUAGE")):
        book = named(place, length=whole.duration, title="Tale", **{tag: "x"})
        record = Record.of(book)
        record.when = when
        ones.append(Known.of(record, SEEN, True, place.stat().st_size))
    gone.unlink()
    bare = named(tmp_path / "new" / "tale.m4b", length=whole.duration, title="Tale")
    dialog = MetadataDialog([bare], ones, TOOLS)
    assert "All that is known" in dialog.sources[0].currentText()
    wait(lambda: not dialog.looking.busy)
    assert COVER in ticks(dialog)
    [(_, record, _)] = dialog.chosen()
    assert record.cover and record.sources[COVER].record.place == str(here)


def test_several_books_and_one_step(window, m4b, tmp_path, monkeypatch):  # noqa: F811
    """From the library to the books, with the notice, the log and undo."""
    from mutagen.mp4 import MP4
    from converter.audio.engine import read_book
    length, places = read_book(m4b, TOOLS).duration, []
    for n in range(3):
        name = f"Tale of number {'ABC'[n]}"
        place = tmp_path / "new" / f"{n}.m4b"
        place.parent.mkdir(exist_ok=True)
        shutil.copy(m4b, place)
        sound = MP4(place)
        sound.tags.clear()
        sound["\xa9alb"] = [name]
        sound.save()
        places.append(place)
        for folder, tags in (("a", {"author": "Ann"}), ("b", {"narrator": "Bob", "series": "Tales", "part": str(n)})):
            book = named(tmp_path / folder / f"{n}.m4b", length=length, title=name, **tags)
            window.library.see([(Record.of(book), False, 10, True)])
    window.library.flush()
    drop(window, places[0])
    wait(lambda: not window.looking.busy and window.offered)
    text = window.known_before.text.text()
    assert text == "The app knows this recording of Tale of number A with series, author and narrator."
    for place in places[1:]:
        drop(window, place)
    wait(lambda: len(window.offered) == 3)
    monkeypatch.setattr(MetadataDialog, "exec", lambda dialog: True)
    said = []
    monkeypatch.setattr("converter.journal.say", lambda text, *_: said.append(text))
    window.known_before.action.click()
    wait(lambda: all(row.book.author for row in window.rows))
    assert [(row.book.author, row.book.narrator, row.book.series) for row in window.rows] == [("Ann", "Bob", "Tales")] * 3
    assert sum("Metadata of" in text and "author from" in text and "narrator, series, part from" in text for text in said) == 3
    window.undo()
    assert not any(row.book.author or row.book.narrator for row in window.rows)


def test_the_picks_stay_when_others_are_forgotten(window, tmp_path, bare):  # noqa: F811
    store = Library(tmp_path / "data")
    for name, tags in (("a", {"GENRE": "One"}), ("b", {"GENRE": "Two"}), ("c", {"author": "Ann"})):
        book = named(tmp_path / name / "tale.m4b", title="Tale", **tags)
        store.see([(Record.of(book), False, 10, True)])
    store.flush()
    dialog = MetadataDialog([bare], store.known(), TOOLS, of=store)
    whole = dialog.sources[0].currentData()
    assert isinstance(whole, Together)
    key = next(choice.key for choice in whole.choices["GENRE"] if choice.key != whole.choices["GENRE"][0].key)
    dialog._pick(0, FIRST + KINDS.index(OTHER), "GENRE", key)
    dialog.known = [one for one in dialog.known if "\\c\\" not in one.record.place and "/c/" not in one.record.place]
    dialog._sort()
    dialog._fill(0, dialog.before[0])
    assert dialog._record(0).tags["GENRE"] == [key] and not dialog._record(0).author and TITLE not in ticks(dialog)
