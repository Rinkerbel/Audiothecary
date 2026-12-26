"""What a book gets from all that is known about it, also from several copies that each have a part of it."""

import shutil

import pytest

from converter.audio.engine import read_book
from converter.books import library, together
from converter.books.library import EDITED, LISTED, SAME, SEEN, VERSION, Known, Library, Offer, Record
from test_app import drop, wait, window  # noqa: F401  (fixture)
from test_engine import TOOLS, cover, m4b  # noqa: F401  (fixture)
from test_library import JPEG, named

PNG = b"\x89PNG" + b"y" * 9000
NAMES = [(0, "Prologue"), (500, "The road"), (900, "Home")]


def known(tmp_path, name, how=SEEN, picture=None, chapters=(), when=1, length=2000, **tags):
    book = named(tmp_path / name / "tale.m4b", length=length, **{"title": "Tale"} | tags)
    book.chapters = list(chapters)
    record = Record.of(book, picture)
    record.when = when
    return Known.of(record, how)


@pytest.fixture
def bare(tmp_path):
    return named(tmp_path / "new" / "tale.m4b", title="Tale")


def gather(ones, book, how=SAME, edits=False, gets=library.KINDS_OF_OFFERS):
    return together.gather(Offer(book, ones[0], how, list(gets), ones=ones), lambda one: one, {}, TOOLS, edits)


def test_each_has_what_the_other_lacks(tmp_path, bare):
    a = known(tmp_path, "a", author="Ann", GENRE="Fantasy", chapters=NAMES)
    b = known(tmp_path, "b", narrator="Bob", series="Tales", part="3", PUBLISHER="House", picture=JPEG)
    for ones in ([a, b], [b, a]):
        found = gather(ones, bare)
        assert found.texts == {"author": "Ann", "narrator": "Bob", "series": "Tales", "part": "3", "GENRE": "Fantasy",
                               "PUBLISHER": "House"} and found.cover == JPEG
        assert f"author, GENRE, chapters from {a.record.place}" in found.told()
    assert together.put(found)
    assert (bare.author, bare.narrator, bare.series, bare.part, bare.chapters) == ("Ann", "Bob", "Tales", "3", NAMES)
    assert bare.new_cover == JPEG and not gather([a, b], bare)


def test_which_one_goes_first(tmp_path, bare):
    """Edited before in the list before only read, and newer before older. For chapters, names before numbers."""
    seen = known(tmp_path, "seen", GENRE="Seen", narrator="Bob", when=9, chapters=[(n * 90, f"Chapter {n}") for n in range(20)])
    listed = known(tmp_path, "listed", LISTED, GENRE="Listed", LANGUAGE="en", chapters=NAMES[:2])
    old, new = known(tmp_path, "old", EDITED, GENRE="Old", when=2), known(tmp_path, "new2", EDITED, GENRE="New", when=3, chapters=NAMES)
    assert gather([seen, listed, old], bare).texts == {"GENRE": "Old", "LANGUAGE": "en", "narrator": "Bob"}
    found = gather([seen, listed, old, new], bare)
    assert found.texts["GENRE"] == "New" and found.chapters.chapters == [list(one) for one in NAMES]


def test_what_the_book_has_stays(tmp_path):
    book = named(tmp_path / "new" / "tale.m4b", title="Tale", narrator="Own", GENRE="Own", series="Own", part="1")
    ones = [known(tmp_path, "a", narrator="Bob", GENRE="Seen", author="Ann", series="Tales", part="2", LANGUAGE="en")]
    found = gather(ones, book)
    assert found.texts == {"author": "Ann", "LANGUAGE": "en"}
    book.set("author", "Typed meanwhile")
    together.put(found)
    assert (book.author, book.narrator, book.get("LANGUAGE")) == ("Typed meanwhile", "Own", "en")
    # What somebody took out on purpose is no part of the offer.
    assert "author" not in gather(ones, named(tmp_path / "x.m4b", title="Tale"), gets=["narrator"]).texts


def test_a_part_stays_with_its_series(tmp_path, bare):
    a = known(tmp_path, "a", EDITED, series="Tales", when=5)
    b, c = known(tmp_path, "b", series="Other", part="7", when=4), known(tmp_path, "c", series="Tales", part="2")
    assert gather([a, b, c], bare).texts == {"series": "Tales", "part": "2"}
    bare.set("series", "Mine")
    assert not gather([b], bare).texts
    bare.set("series", "tales")
    assert gather([a, b, c], bare).texts == {"part": "2"}


def test_another_version_does_not_give_what_only_that_recording_has(tmp_path, bare):
    one = known(tmp_path, "a", length=2600, author="Ann", GENRE="Fantasy", ASIN="B00B5HZGUG", PUBLISHER="House")
    assert gather([one], bare, VERSION).texts == {"author": "Ann", "GENRE": "Fantasy"}
    near = known(tmp_path, "b", length=2010, author="Ann", PUBLISHER="House", chapters=NAMES)
    found = gather([near], bare, VERSION)
    assert found.texts == {"author": "Ann", "PUBLISHER": "House"} and found.seconds == 10


def test_edits_replace_what_the_book_has(tmp_path):
    book = named(tmp_path / "new" / "tale.m4b", title="Tale", author="A", narrator="N")
    book.chapters = NAMES[:1] + [(100, "x"), (200, "y"), (300, "z")]
    mine, other = known(tmp_path, "a", EDITED, author="Ann", chapters=NAMES), known(tmp_path, "b", narrator="Bob")
    found = gather([mine, other], book, edits=True)
    assert found.texts == {"author": "Ann"}
    together.put(found)
    assert (book.author, book.narrator, book.chapters) == ("Ann", "N", NAMES)


def test_a_cover_whose_file_is_gone(m4b, tmp_path):  # noqa: F811
    """The next copy that still has one gives it."""
    here, gone, other = (tmp_path / name / "tale.m4b" for name in ("here", "gone", "other"))
    ones = []
    for when, place in enumerate((here, other, gone)):
        place.parent.mkdir()
        shutil.copy(m4b, place)
        record = Record.of(read_book(place, TOOLS))
        record.when = when
        ones.append(Known.of(record, SEEN, True, place.stat().st_size))
    gone.unlink()
    other.write_bytes(b"something else")
    found = gather(ones, named(tmp_path / "x.m4b", length=ones[0].record.duration))
    assert found.cover.startswith(b"\xff\xd8") and found.places["cover"] == str(here)


def test_several_books_and_one_step(window, m4b, tmp_path, monkeypatch):  # noqa: F811
    """From the library to the books, with the notice, the log and undo."""
    from mutagen.mp4 import MP4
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
    said = []
    monkeypatch.setattr("converter.journal.say", lambda text, *_: said.append(text))
    assert window.known_before.action.text() == "Fill in"
    window.known_before.action.click()
    wait(lambda: not window.taking.busy)
    assert [(row.book.author, row.book.narrator, row.book.series) for row in window.rows] == [("Ann", "Bob", "Tales")] * 3
    assert "Filled in 3 books" in window.left.text()
    assert sum("Metadata of" in text and "author from" in text and "narrator, series, part from" in text for text in said) == 3
    window.undo()
    assert not any(row.book.author or row.book.narrator for row in window.rows)


def test_a_library_gives_the_whole_record(tmp_path, bare):
    store = Library(tmp_path / "data")
    book = named(tmp_path / "a" / "tale.m4b", title="Tale", GENRE="One", author="Ann")
    store.see([(Record.of(book), False, 10, True)])
    store.flush()
    [offer] = library.offers([bare], [], store)
    assert together.gather(offer, store.complete, {}, TOOLS).texts == {"GENRE": "One", "author": "Ann"}
