"""Tags that other players and servers look for, which are only in the converted file."""

import json

import pytest
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus

import engine
from engine import OpusSettings, convert, read_book, update_tags
from test_engine import TOOLS, digest, make_source, m4b, cover  # noqa: F401  (fixtures)


@pytest.fixture
def plain(tmp_path):
    """A book without the tags that are worked out."""
    book = read_book(make_source(tmp_path, "a.flac", [6], "flac"), TOOLS)
    for name, value in {"title": "The Tale", "author": "A B", "narrator": "C D", "series": "Some Series",
                        "part": "2", "PUBLISHER": "House", "GENRE": "Fantasy\\\\Adventure"}.items():
        book.set(name, value)
    book.tags.pop("TITLE", None)
    return book


def ffprobe(path):
    """What Audiobookshelf sees."""
    info = json.loads(engine._run([TOOLS.ffprobe, "-v", "error", "-of", "json", "-show_format",
                                   "-show_streams", str(path)]))
    tags = {**info["streams"][0].get("tags", {}), **info["format"].get("tags", {})}
    return {name.casefold(): value for name, value in tags.items()}


def fields(book):
    return (book.title, book.author, book.narrator, book.series, book.part)


def test_m4b_for_other_players(plain, tmp_path):
    target = convert(plain, tmp_path / "x.m4b", OpusSettings(), TOOLS)
    atoms = MP4(target).tags
    assert atoms["\xa9nam"] == atoms["\xa9alb"] == ["The Tale"] and atoms["aART"] == ["A B"]
    assert atoms["soal"] == ["Some Series 02 - The Tale"] and atoms["\xa9gen"] == ["Fantasy; Adventure"]
    assert atoms["stik"] == [2] and atoms["pgap"] is True and atoms["\xa9pub"] == ["House"]
    seen = ffprobe(target)
    assert (seen["publisher"], seen["genre"], seen["title"], seen["album_artist"]) == (
        "House", "Fantasy; Adventure", "The Tale", "A B")
    # Read again, it is the same book, and nothing looks edited.
    again = read_book(target, TOOLS)
    assert again.tags == {**plain.tags, "TITLE": ["The Tale"]}
    assert not again.is_edited() and fields(again) == fields(plain)
    assert not engine.compare(plain, target, TOOLS) and not engine.compare(again, target, TOOLS)


def test_opus_for_other_players(plain, tmp_path):
    target = convert(plain, tmp_path / "x.opus", OpusSettings(container="opus"), TOOLS)
    tags = OggOpus(target)
    assert tags["GENRE"] == ["Fantasy", "Adventure"] and tags["TITLE"] == ["The Tale"]
    assert tags["ALBUMARTIST"] == ["A B"] and tags["ALBUMSORT"] == ["Some Series 02 - The Tale"]
    again = read_book(target, TOOLS)
    assert again.tags == {**plain.tags, "TITLE": ["The Tale"]}
    assert not again.is_edited() and fields(again) == fields(plain)


@pytest.mark.parametrize("ending", ["m4b", "opus"])
def test_they_follow_the_book(plain, tmp_path, ending):
    settings = OpusSettings(container=ending)
    target = convert(plain, tmp_path / f"x.{ending}", settings, TOOLS)
    book = read_book(target, TOOLS)
    for name, value in {"title": "New", "author": "E F", "part": "2.5"}.items():
        book.set(name, value)
    before = digest(target)
    second = convert(book, tmp_path / f"y.{ending}", settings, TOOLS)
    raw = (engine._mp4_to_names(MP4(second).tags) if ending == "m4b" else
           {name.upper(): values for name, values in OggOpus(second).items()})
    assert (raw["TITLE"], raw["ALBUMARTIST"], raw["ALBUMSORT"]) == (
        ["New"], ["E F"], ["Some Series 02.5 - New"])
    assert digest(target) == before


def test_values_of_the_book_stay(plain, tmp_path):
    own = {"TITLE": ["Part one"], "ALBUMARTIST": ["Somebody"], "ALBUMSORT": ["Tale, The"]}
    plain.tags.update(own)
    for ending in ("m4b", "opus"):
        target = convert(plain, tmp_path / f"x.{ending}", OpusSettings(container=ending), TOOLS)
        again = read_book(target, TOOLS)
        assert {name: again.tags[name] for name in own} == own and again.title == "The Tale"


@pytest.mark.parametrize("part, wanted", [
    ("1", "S 01 - T"), ("10", "S 10 - T"), ("2.5", "S 02.5 - T"), ("007", "S 007 - T"),
    ("1-3", "S 1-3 - T"), ("Prequel", "S Prequel - T"), ("", None)])
def test_sort_order(part, wanted):
    tags = {"ALBUM": ["T"], "SERIES": ["S"], **({"SERIES-PART": [part]} if part else {})}
    assert engine._derived(tags).get("ALBUMSORT") == (wanted and [wanted])
    assert "ALBUMSORT" not in engine._derived({"ALBUM": ["T"]})


@pytest.mark.parametrize("typed", [
    "Fantasy; Adventure", "Fantasy;Adventure", "Fantasy\\\\Adventure", "Fantasy ;  Adventure;",
    "Fantasy; Adventure\\\\adventure", "Fantasy\\\\Adventure; Fantasy"])
def test_genres_are_the_same_however_they_are_typed(plain, typed):
    plain.set("GENRE", typed)
    assert engine._mp4_atoms(plain, TOOLS)["\xa9gen"] == ["Fantasy; Adventure"]


def test_files_of_others_are_read_as_they_are(m4b, tmp_path):  # noqa: F811
    """Only a file from here has worked out tags."""
    path = tmp_path / "other.m4b"
    path.write_bytes(m4b.read_bytes())
    file = MP4(path)
    file.tags.update({"\xa9nam": ["T"], "\xa9alb": ["T"], "\xa9ART": ["A"], "aART": ["A"], "\xa9gen": ["X; Y"]})
    file.save()
    tags = read_book(path, TOOLS).file_tags
    assert (tags["TITLE"], tags["ALBUMARTIST"], tags["GENRE"]) == (["T"], ["A"], ["X; Y"])


def test_an_older_file_gets_them_without_encoding(plain, tmp_path, monkeypatch):
    with monkeypatch.context() as old:
        old.setattr(engine, "_derived", lambda tags: {})
        target = convert(plain, tmp_path / "x.m4b", OpusSettings(), TOOLS)
    assert engine.compare(plain, target, TOOLS)
    monkeypatch.setattr(engine, "_encode", None)
    update_tags(plain, target, TOOLS)
    assert ffprobe(target)["title"] == "The Tale" and not engine.compare(plain, target, TOOLS)
