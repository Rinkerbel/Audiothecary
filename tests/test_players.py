"""Tags that other players and servers look for, which are only in the converted file."""

import json
import re

import pytest
from mutagen.mp4 import MP4, MP4FreeForm
from mutagen.oggopus import OggOpus

from converter.audio import engine
from converter.audio.engine import FREEFORM, OpusSettings, convert, from_the_start, read_book, update_tags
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


def raw_tags(path):
    """The tags as other programs see them."""
    if path.suffix == ".m4b":
        return engine._mp4_to_names(MP4(path).tags)
    return {name.upper(): values for name, values in OggOpus(path).items()}


def change(path, **tags):
    """Like another program does, which knows nothing of the other tags."""
    file = MP4(path) if path.suffix == ".m4b" else OggOpus(path)
    for name, value in tags.items():
        file["\xa9day" if path.suffix == ".m4b" and name == "DATE" else name] = [value]
    file.save()


@pytest.mark.parametrize("ending", ["m4b", "opus"])
def test_date(plain, tmp_path, ending):
    plain.set("DATE", "2023-05-01")
    target = convert(plain, tmp_path / f"x.{ending}", OpusSettings(container=ending), TOOLS)
    there = raw_tags(target)
    assert there["DATE"] == ["2023"] and there["RELEASEDATE"] == ["2023-05-01"]
    assert ffprobe(target)["date"] == "2023"
    # Here it is one date again, and nothing looks edited or different.
    again = read_book(target, TOOLS)
    assert again.get("DATE") == "2023-05-01" and "RELEASEDATE" not in again.tags
    assert not again.is_edited() and not engine.compare(plain, target, TOOLS)
    assert not engine.needs_update(plain, target, TOOLS)
    # Another program that only knows the year changes that one.
    change(target, DATE="1999")
    again = read_book(target, TOOLS)
    assert again.get("DATE") == "1999" and not again.is_edited()


@pytest.mark.parametrize("ending", ["m4b", "opus"])
@pytest.mark.parametrize("typed, date, whole", [
    ("2024-02-03", ["2024"], ["2024-02-03"]), ("2024", ["2024"], None), ("", None, None),
    ("May 2024", ["May 2024"], None)])
def test_date_written_into_the_file_itself(plain, tmp_path, ending, typed, date, whole):
    plain.set("DATE", "2023-05-01")
    target = convert(plain, tmp_path / f"x.{ending}", OpusSettings(container=ending), TOOLS)
    book = read_book(target, TOOLS)
    book.set("DATE", typed)
    engine.save_tags(book, TOOLS)
    there = raw_tags(target)
    assert there.get("DATE") == date and there.get("RELEASEDATE") == whole
    again = read_book(target, TOOLS)
    assert again.get("DATE") == typed and not again.is_edited()


@pytest.mark.parametrize("ending", ["m4b", "opus"])
def test_an_older_file_gets_the_year(plain, tmp_path, monkeypatch, ending):
    plain.set("DATE", "2023-05-01")
    with monkeypatch.context() as old:
        old.setattr(engine, "_split_date", lambda tags: tags)
        target = convert(plain, tmp_path / f"x.{ending}", OpusSettings(container=ending), TOOLS)
    assert raw_tags(target)["DATE"] == ["2023-05-01"] and engine.needs_update(plain, target, TOOLS)
    update_tags(plain, target, TOOLS)
    assert raw_tags(target)["DATE"] == ["2023"] and not engine.needs_update(plain, target, TOOLS)


def test_the_date_of_another_program_stays(plain, tmp_path):
    """Until the date itself is edited."""
    path = tmp_path / "x.opus"
    convert(plain, path, OpusSettings(container="opus"), TOOLS)
    change(path, DATE="2023-05-01", ENCODER="Other")
    book = read_book(path, TOOLS)
    book.set("author", "New")
    engine.save_tags(book, TOOLS)
    assert raw_tags(path)["DATE"] == ["2023-05-01"] and "RELEASEDATE" not in raw_tags(path)
    book = read_book(path, TOOLS)
    book.set("DATE", "2023-05-02")
    engine.save_tags(book, TOOLS)
    assert raw_tags(path)["DATE"] == ["2023"]
    again = read_book(path, TOOLS)
    assert again.get("DATE") == "2023-05-02" and not again.is_edited()


@pytest.mark.parametrize("ending", ["m4b", "opus"])
def test_a_sort_order_that_no_longer_follows_is_removed(plain, tmp_path, ending):
    target = convert(plain, tmp_path / f"x.{ending}", OpusSettings(container=ending), TOOLS)
    assert "ALBUMSORT" in raw_tags(target)
    book = read_book(target, TOOLS)
    book.set("series", "")
    engine.save_tags(book, TOOLS)
    assert "ALBUMSORT" not in raw_tags(target)


@pytest.mark.parametrize("container, seconds, cover, size", [
    ("m4b", 108_910, 700_000, 436_391_031), ("m4b", 81_958, 700_000, 344_216_259),    # finished books
    ("m4b", 90_791, 700_000, 367_590_849)])
def test_estimated_size_of_long_books(container, seconds, cover, size):
    assert abs(OpusSettings(container=container).estimate(seconds, cover) / size - 1) < 0.04


def test_opus_files_add_less():
    m4b, opus = (OpusSettings(container=name).estimate(1000) for name in ("m4b", "opus"))
    assert m4b - opus == pytest.approx(1000 * 50 * 2.5)


OLD_FILE = {"\xa9too": ["[PZG]"], "\xa9enc": ["[PZG]"], "apID": ["somebody"], "ownr": ["Somebody"], "purd": ["2020-01-02 03:04:05"],
            "sfID": [143441], **{FREEFORM + name: [MP4FreeForm(b"[PZG]")] for name in (
                "ENCODER", "Encoded By", "iTunSMPB", "iTunNORM", "iTunes_CDDB_IDs", "Encoding Params", "Tagging Time")}}
ABOUT_THE_BOOK = {"cpil": True, "rtng": [2], "cnID": [5], "keyw": ["wolves"], "\xa9con": ["Conductor"],
                  FREEFORM + "MOOD": [MP4FreeForm(b"calm")], FREEFORM + "replaygain_track_gain": [MP4FreeForm(b"-3 dB")]}
LINES = "One\r\ntwo\n\nthree\rfour"


def with_leftovers(path):
    file = MP4(path)
    file.update({**OLD_FILE, **ABOUT_THE_BOOK, "desc": [LINES]})
    file.save()
    return read_book(path, TOOLS)


@pytest.mark.parametrize("settings", [OpusSettings(), OpusSettings("opus"), engine.AacSettings()], ids=lambda s: s.summary()[:14])
def test_nothing_is_left_of_the_old_file(m4b, tmp_path, settings):  # noqa: F811
    book = with_leftovers(m4b)
    assert {"KEYW", "\xa9CON", "MOOD", "REPLAYGAIN_TRACK_GAIN"} < set(book.tags)
    target = tmp_path / f"new.{settings.container}"
    convert(book, target, settings, TOOLS)

    def check(lines):
        content = target.read_bytes()
        assert b"PZG" not in content and b"omebody" not in content and lines.encode() in content and b"\r" not in lines.encode()
        assert not re.search(rb"One\r|\rfour", content)
        again = read_book(target, TOOLS)
        assert again.made_here and again.get("DESCRIPTION") == lines
        if settings.container == "m4b":
            tags = MP4(target).tags
            assert tags["\xa9too"] == [engine.MAKER] and not (set(OLD_FILE) - {"\xa9too"}) & set(tags)
            assert all(tags[key] == value for key, value in ABOUT_THE_BOOK.items())
        else:
            assert OggOpus(target)["encoder"] == [engine.MAKER]
            assert {"keyw", "mood", "replaygain_track_gain"} < {key.lower() for key in OggOpus(target).keys()}
    check("One\ntwo\n\nthree\nfour")
    assert not engine.needs_update(book, target, TOOLS)
    book.set("DESCRIPTION", "Five\r\nsix")
    book.set("KEYW", "")
    assert engine.needs_update(book, target, TOOLS)
    engine.update_tags(book, target, TOOLS)
    assert "KEYW" not in read_book(target, TOOLS).tags
    assert read_book(target, TOOLS).get("DESCRIPTION") == "Five\nsix" and b"Five\nsix" in target.read_bytes()


def test_a_book_of_an_older_version_loses_the_leftovers_too(m4b, tmp_path):  # noqa: F811
    book, target = with_leftovers(m4b), tmp_path / "new.m4b"
    convert(book, target, OpusSettings(), TOOLS)
    file = MP4(target)
    file.update({key: value for key, value in OLD_FILE.items() if key != "\xa9too"})
    file.save()
    assert engine.needs_update(book, target, TOOLS)
    engine.update_tags(book, target, TOOLS)
    assert b"PZG" not in target.read_bytes() and not engine.needs_update(book, target, TOOLS)


@pytest.mark.parametrize("ending", ["m4b", "opus"])
def test_the_file_of_the_book_itself_keeps_what_was_not_edited(m4b, tmp_path, ending):  # noqa: F811
    path = m4b
    if ending == "opus":
        path = convert(read_book(m4b, TOOLS), tmp_path / "own.opus", OpusSettings("opus"), TOOLS)
        file = OggOpus(path)
        file.update({"encoder": ["[PZG]"], "encoded_by": ["[PZG]"], "description": [LINES], "mood": ["calm"]})
        file.save()
        book = read_book(path, TOOLS)
    else:
        book = with_leftovers(path)

    def content():
        return dict(MP4(path).tags) if ending == "m4b" else dict(OggOpus(path).tags)
    before = content()
    assert not book.is_edited() and "ENCODED_BY" not in book.tags
    book.set("MOOD", "wild\r\nand free")
    engine.save_tags(book, TOOLS)
    after = content()
    changed = {key.rpartition(":")[2].upper() for key in {**before, **after} if before.get(key) != after.get(key)}
    assert changed <= {"MOOD", "AART", "SOAL", "STIK", "PGAP", "ALBUMARTIST", "ALBUMSORT"} and "MOOD" in changed
    assert read_book(path, TOOLS).get("MOOD") == "wild\nand free" and LINES in read_book(path, TOOLS).get("DESCRIPTION")


def test_leftovers_of_other_kinds_of_files(tmp_path):
    extra = ["-metadata", "album=T", "-metadata", "encoded_by=[PZG]", "-metadata", "TLEN=1234567", "-metadata", "MOOD=calm",
             "-metadata", "iTunNORM=[PZG]"]
    for name, codec in (("a.mp3", "libmp3lame"), ("a.flac", "flac"), ("a.mka", "aac")):
        book = read_book(make_source(tmp_path, name, [5], codec, extra=extra), TOOLS)
        assert set(book.tags) == {"ALBUM", "MOOD"}, name


def test_a_first_chapter_that_starts_later(tmp_path):
    """An m4b file cannot have that, so there is an opening before it."""
    assert from_the_start([]) == [] and from_the_start([(2.5, "One"), (9, "Two")]) == [(0, "One"), (9, "Two")]
    source = make_source(tmp_path, "a.opus", [12], "libopus")
    file = OggOpus(source)
    engine._put_chapters(file, [(5.0, "One"), (8.0, "Two")])
    file.save()
    book = read_book(source, TOOLS)
    assert book.chapters == [(0, "Opening"), (5, "One"), (8, "Two")] and not book.is_edited() and book.has_opening
    for ending in ("m4b", "opus"):
        target = convert(book, tmp_path / f"x.{ending}", OpusSettings(container=ending), TOOLS)
        result = read_book(target, TOOLS)
        assert result.chapter_names == book.chapter_names and not result.has_opening
        assert abs(result.chapters[1][0] - 5) < 0.05 and not engine.compare(book, target, TOOLS)
