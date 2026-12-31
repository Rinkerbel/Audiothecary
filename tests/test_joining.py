"""Tests for one book of several files: its sound, and what belongs together."""

import math
import subprocess
import wave
from array import array
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from converter.audio import engine, joining
from converter.audio.engine import Book, ConversionError, OpusSettings, convert, read_book, update_tags
from converter.audio.joining import JoinStore, belong_together, join, part_of_volume
from test_engine import TOOLS, digest, ffmpeg, sound

CODECS = {"mp3": "libmp3lame", "m4a": "aac", "flac": "flac", "ogg": "libvorbis", "wav": "pcm_s16le"}


def pieces(folder, lengths, kind="flac", rates=(44100,), channels=(1,), names="{:02} part"):
    """Files that are one tone together, which goes on over their borders. lengths is in seconds."""
    whole, files, start = folder / "whole.wav", [], 0
    ffmpeg("-f", "lavfi", "-i", f"sine=440:r=48000:d={sum(lengths)}", "-af", "volume=3", whole)
    for number, length in enumerate(lengths, 1):
        end, path = start + round(length * 48000), folder / f"{names.format(number)}.{kind}"
        # "-ac 2" would make it quieter.
        more = ",pan=stereo|c0=c0|c1=c0" if channels[number % len(channels)] == 2 else ""
        ffmpeg("-i", whole, "-af", f"atrim=start_sample={start}:end_sample={end},"
               f"asetpts=PTS-STARTPTS{more}", "-ar", rates[number % len(rates)], "-c:a", CODECS[kind], path)
        files.append(path)
        start = end
    return files


def read(files):
    return [read_book(path, TOOLS) for path in files]


def samples(path):
    """The sound as one channel, without its first and last moments."""
    return array("h", subprocess.run(
        [TOOLS.ffmpeg, "-v", "error", "-i", path, "-map", "0:a:0", "-ac", "1", "-f", "s16le", "-"],
        capture_output=True, check=True).stdout)[4800:-4800]


def to_encoder(book, start=0):
    """All samples that go to the encoder."""
    inputs, wanted, skip = engine._sound(book, start)
    return array("h", engine._run([TOOLS.ffmpeg, "-v", "error", *inputs, *wanted, *skip,
                                   "-f", "s16le", "-"]))


def assert_same_place(heard, wanted):
    """The same sound at the same place, for AAC after a jump.

    Its decoder can fill in noise that depends on where it started, so single samples may differ.
    """
    near = sum(abs(a - b) <= 4 for a, b in zip(heard, wanted))
    assert near >= 0.95 * len(wanted)
    middle = range(20000, 24000)
    off = {shift: sum(abs(heard[i + shift] - wanted[i]) for i in middle) for shift in range(-3, 4)}
    assert min(off, key=off.get) == 0


def decoded(book, start=0):
    """The left channel of them."""
    return to_encoder(book, start)[::2]


def in_one_piece(folder, files):
    """What the decoded files sound like when they are one file before they are encoded.

    MP3 and AAC change the first and last moments of every file a little, which cannot be undone.
    """
    glued = folder / "glued.wav"
    with wave.open(str(glued), "wb") as out:
        out.setparams((1, 2, 44100, 0, "NONE", ""))
        for path in files:
            out.writeframes(sound(path))
    return samples(convert(read_book(glued, TOOLS), folder / "one.opus",
                           OpusSettings(container="opus"), TOOLS))


def roughness(values):
    """How far the sound is from a clean tone of 440 Hz. A click at a border is a peak in this."""
    turn = 2 * math.cos(2 * math.pi * 440 / 48000)
    return max(abs(a - turn * b + c) for a, b, c in zip(values, values[1:], values[2:]))


def in_parts(book, target, parts=3, settings=None, **more):
    with ThreadPoolExecutor(4) as pool:
        return convert(book, target, settings or OpusSettings(container=target.suffix[1:]), TOOLS,
                       parts=parts, pool=pool, **more)


@pytest.mark.parametrize("kind", ["mp3", "m4a", "flac", "ogg"])
def test_a_tone_goes_on_over_the_borders(tmp_path, kind):
    files = pieces(tmp_path, [13.337, 9.123, 11.54], kind)
    before = [digest(path) for path in files]
    book = join(read(files), "each")
    # Exactly the files behind each other, from the start and from any other moment.
    exact, glued = engine._measured(book, TOOLS), array("h", b"".join(map(sound, files)))
    assert (exact.sample_rate, exact.channels) == (44100, 1)
    for moment in (0, 5, 13.34, 14, 23):
        heard, wanted = to_encoder(exact, moment), glued[round(moment * 44100):]
        assert len(heard) == len(wanted)
        # After a jump, a decoder needs a moment, also in a single file. The app leaves out much more.
        settling = 2048 if moment and kind != "flac" else 0
        assert settling < engine.RUN_UP * 44100 / 10
        if moment and kind == "m4a":
            assert_same_place(heard[settling:], wanted[settling:])
        else:
            assert heard[settling:] == wanted[settling:]
    single = in_one_piece(tmp_path, files)
    for parts in (1, 3):
        for ending in ("opus", "m4b"):
            target = in_parts(book, tmp_path / f"x{parts}.{ending}", parts)
            heard = samples(target)
            assert abs(len(heard) - len(single)) < 1000
            # The others change the first and last moments of a file, and each version in its own way.
            # A click is in the thousands, and the encoder alone gives up to about 130.
            assert kind != "flac" or roughness(heard) < 1.2 * roughness(single) + 100
            if parts == 1 and kind == "flac":
                assert max(abs(a - b) for a, b in zip(heard, single)) < 30
            found = read_book(target, TOOLS)
            assert [round(start, 2) for start, _ in found.chapters] == [0, 13.34, 22.46]
    assert [digest(path) for path in files] == before
    book.set("title", "Another")
    book.set_chapters([(0, "Only one")])
    update_tags(book, tmp_path / "x3.m4b", TOOLS)       # without encoding again
    found = read_book(tmp_path / "x3.m4b", TOOLS)
    assert found.title == "Another" and found.chapters == [(0, "Only one")]


def test_different_files(tmp_path):
    """Other rates and one or two channels, and all as loud as before."""
    files = pieces(tmp_path, [8, 7.77, 6.4, 5], "flac", (44100, 22050, 48000, 11025), (1, 2))
    book = join(read(files), "none")
    exact = engine._measured(book, TOOLS)
    heard = decoded(exact)
    size = 24000        # half a second
    for start in range(0, len(heard) - size, size):
        assert 12250 < max(heard[start:start + size]) < 12320       # as in the whole tone
    # Only the last moment (0.2 ms) of a file at another rate differs a little, also without joining.
    edges = [0, *(file.measured["end"] for file in exact.files)]
    assert all(roughness(heard[a + 10:b - 10]) < 60 for a, b in zip(edges, edges[1:]))
    assert max(roughness(heard[max(0, b - 10):b + 10]) for b in edges[1:-1]) < 1200
    # Any place is the same if only the end is read.
    for moment in (3, 7.98, 8, 8.02, 15.76, 15.78, 23):
        assert decoded(exact, moment) == heard[round(moment * 48000):]
    # In parts it sounds like one ordinary file with the same sound that is cut in the same places.
    glued = tmp_path / "glued.wav"
    ffmpeg(*engine._sound(exact)[0], *engine._sound(exact)[1], glued)
    for parts in (1, 2):
        one = samples(in_parts(read_book(glued, TOOLS), tmp_path / f"one{parts}.opus", parts))
        many = samples(in_parts(book, tmp_path / f"x{parts}.opus", parts))
        assert abs(len(many) - len(one)) < 1000 and abs(max(many) - max(one)) < 150
    assert read_book(tmp_path / "x2.opus", TOOLS).channels == 2


@pytest.mark.parametrize("parts", [1, 3])
def test_a_hundred_short_files(tmp_path, parts):
    files = pieces(tmp_path, [1.21] * 100, "mp3")
    single = in_one_piece(tmp_path, files)
    book = join(read(files), "each")
    commands = []
    target = in_parts(book, tmp_path / "x.m4b", parts, log=commands.append, debug=True)
    found = read_book(target, TOOLS)
    assert abs(found.duration - 121) < 0.1 and len(found.chapters) == 100
    assert roughness(samples(target)) < 1.2 * roughness(single) + 40
    assert max(text.count(" -i ") for text in commands) <= engine.MOST_INPUTS + 1
    quiet = in_parts(book, tmp_path / "y.m4b", parts, OpusSettings(dtx=True))
    assert abs(read_book(quiet, TOOLS).duration - 121) < 0.1
    assert roughness(samples(quiet)) < 1.2 * roughness(single) + 40
    assert abs(read_book(convert(book, tmp_path / "z.opus", OpusSettings(container="opus"), TOOLS),
                         TOOLS).duration - 121) < 0.1


def test_names_with_strange_letters(tmp_path):
    folder = tmp_path / "It's {a} [test]; é狼 = 100%"
    folder.mkdir()
    files = pieces(folder, [70, 70], "mp3", names="{:02} - it's, [x]; {{y}} é狼 #=%")
    book = join(read(files), "each")
    assert (book.title, book.chapter_names) == (folder.name, ["it's, [x]; {y} é狼 #=%"] * 2)
    target = in_parts(book, tmp_path / "x.m4b", 2)
    assert abs(read_book(target, TOOLS).duration - 140) < 0.1
    broken = folder / "03.mp3"
    broken.write_bytes(files[0].read_bytes()[:300])
    book.files.append(Book(broken, duration=5, sample_rate=44100, channels=1, channel_layout="mono"))
    with pytest.raises(ConversionError, match="03.mp3 could not be read"):
        in_parts(book, tmp_path / "y.m4b")
    assert not list(tmp_path.glob("*.part"))


def test_wrong_lengths_are_corrected(tmp_path):
    """The chapters follow the real lengths, also where a file says something else about itself."""
    books = read(pieces(tmp_path, [10, 20, 5], "mp3"))
    books[0].duration, books[1].duration = 12, 19
    book = join(books, "each")
    assert [start for start, _ in book.chapters] == [0, 12, 31]
    book.set_chapters([(0, "a"), (6, "b"), (12, "c"), (15, "d"), (31, "e")])
    found = read_book(in_parts(book, tmp_path / "x.m4b"), TOOLS)
    assert [round(start, 2) for start, _ in found.chapters] == [0, 6, 10, 13, 30]


def test_replacing_several_originals(tmp_path):
    def setup():
        files = [tmp_path / f"{n}.mp3" for n in range(3)]
        for path in files:
            path.write_bytes(b"old")
        new = tmp_path / "Book (converting).m4b"
        new.write_bytes(b"new")
        return files, new

    files, new = setup()
    gone, target = [], tmp_path / "Book.m4b"
    engine.replace_original(files, new, target, lambda path: gone.append(path) or path.unlink() or True)
    assert gone == files and target.read_bytes() == b"new"
    target.unlink()
    files, new = setup()

    def refuse(path):
        return path != files[1] and (path.unlink() or True)
    with pytest.raises(ConversionError, match=r"1.mp3 could not be moved.*1 of the 3 files"):
        engine.replace_original(files, new, target, refuse)
    assert files[1].exists() and files[2].exists() and not target.exists()
    assert (tmp_path / "Book (Audiothecary).m4b").read_bytes() == b"new"


# ---------------------------------------------------------------- what belongs together

def part(number, folder="C:/x/Some Tale", seconds=600, ending="mp3", chapters=(), name="", **tags):
    tags = {"ALBUM": "Some Tale", "ARTIST": "A B", "TRACKNUMBER": str(number), **tags}
    return Book(Path(folder) / f"{name or f'{number:02}'}.{ending}", duration=seconds, size=10,
                codec="mp3", channels=1, sample_rate=44100, chapters=list(chapters),
                tags={n: [v] for n, v in tags.items() if v},
                file_tags={n: [v] for n, v in tags.items() if v})


@pytest.mark.parametrize("books, together", [
    ([part(1), part(2), part(3)], True),
    ([part(1, DISCNUMBER="1/2"), part(2, DISCNUMBER="1/2"), part(1, DISCNUMBER="2/2")], True),
    ([part(1, DISCNUMBER="1"), part(2, DISCNUMBER="1"), part(3, DISCNUMBER="2")], True),
    ([part(1)], False), ([part(1), part(3)], False), ([part(1), part(1)], False),
    ([part(2), part(3)], False), ([part(1), part(2, TRACKNUMBER="")], False),
    ([part(1), part(2, ALBUM="Other")], False), ([part(1), part(2, ARTIST="Other")], False),
    # A series, with all the ways to see that it is one.
    ([part(1, SERIES="S", **{"SERIES-PART": "1"}), part(2, SERIES="S", **{"SERIES-PART": "2"})], False),
    ([part(1, ASIN="B000000001"), part(2, ASIN="B000000002")], False),
    ([part(1, seconds=9 * 3600), part(2, seconds=8 * 3600)], False),
    ([part(1, ending="m4b"), part(2, ending="m4b")], False)])
def test_belong_together(books, together):
    assert belong_together(books) == together


@pytest.mark.parametrize("folder, name, found", [
    ("ST 01 - The Tales Start", "The Tales Start 2", ("the tales start", 2)),
    ("Some Tales, Vol. 3 - Its End (Unabridged)", "Its End - Part 02", ("its end", 2)),
    ("A B - Some Tales 1.5 - Its Middle", "Its Middle (1 of 3)", ("its middle", 1)),
    ("02. Tale's End [2012]", "Tale’s End CD 1", ("tales end", 1)),
    ("ST 02 - Area 51", "Area 51 1", ("area 51", 1)), ("ST 02 - Area 51", "Area 51", None),
    ("ST 01 - Its End", "ST 01 - Its End 2", ("its end", 2)),
    # The files can be the volumes of a series here.
    ("Some Tales", "Some Tales 1", None), ("Some Tales 1-3 - All of It", "All of It 1", None),
    ("2012 - Some Tales", "Some Tales 1", None), ("Some Tales 01", "Some Tales 1", None),
    ("ST 01 - Its End", "Another 1", None), ("ST 01 - Its End", "Its End", None), ("ST 01 - Its End", "01", None)])
def test_part_of_a_volume(folder, name, found):
    assert part_of_volume(Path("C:/x", folder, f"{name}.mp3")) == (found and (tuple(found[0].split()), found[1]))
    assert part_of_volume(Path("C:/x", folder, f"{name}.m4b")) is None


def volume(numbers, folder="C:/x/Some Tales/ST 01 - Its End", hours=11, each=lambda n: {}, **more):
    """Long parts of one book, without tags."""
    return [part(n, folder, hours * 3600, name=f"Its End {n}", **{"ALBUM": "", "ARTIST": "", "TRACKNUMBER": "", **each(n)},
                 **more) for n in numbers]


@pytest.mark.parametrize("books, together", [
    (volume([1, 2, 3]), True), (volume([1, 2], each=lambda n: {"TRACKNUMBER": "1", "ALBUM": f"Its End {n}"}), True),
    (volume([1, 2], each=lambda n: {"TRACKNUMBER": str(n), "ALBUM": "Its End"}), True),
    (volume([1]), False), (volume([1, 3]), False), (volume([2, 3]), False),
    (volume([1, 2], "C:/x/Its End"), False), (volume([1, 2], ending="m4b"), False),
    (volume([1, 2], each=lambda n: {"ALBUM": ("One", "Other")[n - 1]}), False),
    (volume([1, 2], each=lambda n: {"SERIES": "S", "SERIES-PART": str(n)}), False),
    (volume([1, 2], each=lambda n: {"ASIN": f"B00000000{n}"}), False)])
def test_long_parts_of_a_volume(tmp_path, books, together):
    """Three files of 11 hours in the folder of volume 1 are its parts, also without any tags."""
    store = JoinStore(tmp_path)
    found = store.arrange(books[::-1])
    assert len(found) == (1 if together else len(books))
    if together:
        assert all(map(store.waits, books))
        assert found[0].originals == [book.path for book in books]
        assert found[0].title == "Its End" and found[0].chapters == []
        store.separate(found[0])
        assert len(JoinStore(tmp_path).arrange(books)) == len(books)


def test_a_file_beside_the_parts_of_a_volume(tmp_path):
    parts, other = volume([1, 2, 3]), part(1, "C:/x/Some Tales/ST 01 - Its End", name="About it", ALBUM="", TRACKNUMBER="")
    assert sorted(len(book.originals) for book in JoinStore(tmp_path).arrange([other, *parts])) == [1, 3]


def test_order():
    names = lambda books: [book.path.stem for book in books]
    books = [part(n, name=f"CD{d} {n}", DISCNUMBER=str(d)) for d in (2, 1) for n in (10, 2, 1)]
    assert names(joining.in_order(books)) == ["CD1 1", "CD1 2", "CD1 10", "CD2 1", "CD2 2", "CD2 10"]
    books = [part(1, name=name) for name in ("Tale 10", "Tale 2", "Tale 1")]
    assert names(joining.in_order(books)) == ["Tale 1", "Tale 2", "Tale 10"]


def test_tags_of_the_book():
    book = join([part(n, TITLE=f"Some Tale - Part {n}", GENRE="Fantasy", COMMENT=f"file {n}",
                      NARRATOR="Reader", DATE="2020" if n > 1 else "") for n in (1, 2, 3)])
    assert (book.title, book.author, book.narrator, book.genre) == (
        "Some Tale", "A B", "Reader", "Fantasy")
    assert book.tags["DATE"] == ["2020"] and not {"COMMENT", "TRACKNUMBER", "TITLE"} & set(book.tags)
    assert book.duration == 1800 and book.size == 30 and not book.is_edited()
    assert book.path == Path("C:/x/Some Tale/Some Tale.joined") and book.chapters == []
    for albums, title in ((("Tale, Part 1", "Tale, Part 2"), "Tale"), (("", ""), "Some Tale"),
                          (("Tale (Disc 1 of 2)", "Tale (Disc 2 of 2)"), "Tale"),
                          (("One", "Two"), "Some Tale"), (("Catch 22", "Catch 22"), "Catch 22"),
                          (("What? A: B", "What? A: B"), "What? A: B")):
        book = join([part(n, ALBUM=album) for n, album in enumerate(albums, 1)])
        assert book.title == title
    assert book.path.name == "What A B.joined"


@pytest.mark.parametrize("titles, source, names", [
    (["Part 01", "Part 02"], "none", []), (["01", "02"], "none", []),
    (["Some Tale - Track 1", "Some Tale - Track 2"], "none", []),
    (["Chapter 1", "Chapter 2"], "each", ["Chapter 1", "Chapter 2"]),
    (["01 - Prologue", "02 - The Road"], "each", ["Prologue", "The Road"]),
    (["Some Tale: Prologue", "Some Tale: 2001"], "each", ["Prologue", "2001"])])
def test_usual_chapters(titles, source, names):
    book = join([part(n, TITLE=title) for n, title in enumerate(titles, 1)])
    assert (book.chapters_from, book.chapter_names) == (source, names)
    assert join(book.files, "each").chapters_from == "each" and len(join(book.files, "each").chapters) == 2


def test_chapters_of_the_files():
    files = [part(1, chapters=[(0.02, "a"), (300, "b")]), part(2, TITLE="Middle"),
             part(3, chapters=[(0, "c"), (599, "d"), (700, "beyond the end")])]
    book = join(files)
    assert book.chapters_from == "files"
    assert book.chapters == [(0, "a"), (300, "b"), (600, "02"), (1200, "c"), (1799, "d")]


def with_names(*files):
    return [part(n, chapters=[(i * 60, name) for i, name in enumerate(names)])
            for n, names in enumerate(files, 1)]


@pytest.mark.parametrize("files, names, goes_on", [
    # The same name, or one that says that it goes on.
    ([["One", "Two"], ["Two", "Three"]], ["One", "Two", "Three"], 1),
    ([["Chapter 1", "Chapter 2"], ["chapter  2", "Chapter 3"], ["Chapter 4"]],
     ["Chapter 1", "Chapter 2", "Chapter 3", "Chapter 4"], 1),
    ([["One", "Two"], ["Two (continued)", "Three"], ["Three - cont.", "Four"]],
     ["One", "Two", "Three", "Four"], 2),
    ([["One"], ["One (cont'd)"]], ["One"], 1),
    ([["One", "Two (part 1)"], ["Two (Part 2 of 2)", "Three"]], ["One", "Two", "Three"], 1),
    ([["One", "Two"], ["Two, pt. 2", "Three"]], ["One", "Two", "Three"], 1),
    # One chapter over three files.
    ([["One", "Two"], ["Two"], ["Two", "Three"]], ["One", "Two", "Three"], 1),
    ([["One", "Two, part 1"], ["Two, part 2"], ["Two, part 3", "Three"]], ["One", "Two", "Three"], 1),
    # Other names, and parts that do not follow each other.
    ([["One", "Two"], ["Three"]], ["One", "Two", "Three"], 0),
    ([["One", "Two, part 1"], ["Two, part 3"]], ["One", "Two, part 1", "Two, part 3"], 0),
    ([["One", "Part 1"], ["Part 2", "Two"]], ["One", "Part 1", "Part 2", "Two"], 0),
    ([["One", "To be continued"], ["Two"]], ["One", "To be continued", "Two"], 0),
    # Parts are chapters here, as inside the first file.
    ([["A, part 1", "A, part 2", "B, part 1"], ["B, part 2"]],
     ["A, part 1", "A, part 2", "B, part 1", "B, part 2"], 0),
    # Names that say nothing: the same everywhere, the title, or numbers that start again.
    ([["Chapter 1"]] * 3, ["Chapter 1"] * 3, 0),
    ([["Chapter 1"], ["Chapter 1"], ["Chapter 1"], ["Credits"]], ["Chapter 1"] * 3 + ["Credits"], 0),
    ([["Tale, part 1"], ["Tale, part 2"]], ["Tale, part 1", "Tale, part 2"], 0),
    ([["Some Tale"], ["Some Tale"], ["Some Tale", "Credits"]], ["Some Tale"] * 3 + ["Credits"], 0),
    ([["Chapter 1", "Chapter 2"], ["Chapter 1"], ["Chapter 1", "Chapter 2"]],
     ["Chapter 1", "Chapter 2", "Chapter 1", "Chapter 1", "Chapter 2"], 0),
    ([["Book 1 Chapter 1", "Book 1 Chapter 2"], ["Book 1 Chapter 2", "Book 1 Chapter 3"]],
     ["Book 1 Chapter 1", "Book 1 Chapter 2", "Book 1 Chapter 3"], 1)])
def test_chapters_that_go_on_in_the_next_file(files, names, goes_on):
    files = with_names(*files)
    book = join(files, "files")
    assert book.chapter_names == names
    assert joining.preview(files, "files") == (len(names), goes_on)
    # The whole chapter starts where it began, and those after it stay at their places.
    starts = [600 * n + at for n, file in enumerate(files) for at, _ in file.chapters]
    assert [at for at, _ in book.chapters] == sorted(set(starts) & {at for at, _ in book.chapters})
    assert [file.chapters for file in book.files] == [file.chapters for file in files]


def test_a_chapter_that_starts_later_does_not_go_on():
    files = [part(1, chapters=[(0, "One")]), part(2, chapters=[(90, "One"), (200, "Two")])]
    assert [at for at, _ in join(files, "files").chapters] == [0, 690, 800]
    # A file without chapters of its own is one, and nothing goes on into it.
    files = [part(1, chapters=[(0, "One")]), part(2, TITLE="One"), part(3, chapters=[(0, "One"), (9, "Two")])]
    assert joining.with_chapters(files) == 2 and joining.preview(files, "files") == (4, 0)
    assert joining.preview(files, "each") == (3, 0) and joining.preview(files, "none") == (0, 0)


def test_only_the_book_gets_an_opening_and_not_every_file():
    files = [part(n, chapters=[(0, "Opening"), (20, name)]) for n, name in enumerate(("One", "Two", "Three"), 1)]
    for file in files:
        file.has_opening = True
    book = join(files, "files")
    assert book.chapter_names == ["Opening", "One", "Two", "Three"]
    assert [at for at, _ in book.chapters] == [0, 20, 620, 1220]


def test_edits_of_the_files_are_kept():
    files = [part(1), part(2)]
    for book in files:
        book.set("title", "Better")
        book.set("GENRE", "Fantasy")
    files[1].set_cover(b"picture")
    book = join(files)
    assert (book.title, book.genre, book.new_cover) == ("Better", "Fantasy", b"picture")
    book.undo_edits()
    assert (book.title, book.genre) == ("Some Tale", "")
    assert files[0].title == "Better"


def test_picture_beside_the_files(tmp_path):
    (tmp_path / "Folder.JPG").write_bytes(b"\xff\xd8picture")
    files = [part(1, tmp_path), part(2, tmp_path)]
    book = join(files)
    assert book.has_cover and engine.read_cover(book, TOOLS) == b"\xff\xd8picture"
    files[1].has_cover = files[1].file_has_cover = True
    assert join(files).cover_file is None


def test_remembered_choices(tmp_path):
    files = [part(1), part(2), part(3)]
    others = [part(1, name="x", ALBUM=""), part(7, name="y", ALBUM="", ending="m4b")]
    store = JoinStore(tmp_path)
    titles = lambda books: [[path.stem for path in book.originals] for book in books]
    assert sorted(titles(store.arrange(files + others))) == [["01", "02", "03"], ["x"], ["y"]]
    joined = next(b for b in store.arrange(files + others) if b.files)
    store.separate(joined)
    store = JoinStore(tmp_path)
    assert all(not b.files for b in store.arrange(files + others))
    mine = join([others[1], others[0]], "each")
    store.join(mine)
    store = JoinStore(tmp_path)
    assert store.waits(others[1]) and not store.waits(part(9, name="z", ALBUM=""))
    [again] = [b for b in store.arrange(files + others) if b.files]
    assert again.originals == mine.originals and again.chapters_from == "each"
    assert again.key == mine.key == join([others[0], others[1]]).key != others[0].key
    # One of its files is gone, so the others stay as they are.
    assert all(not b.files for b in store.arrange(files + others[:1]))
    store.join(join(files))         # later choices take the place of earlier ones
    assert any(b.files for b in JoinStore(tmp_path).arrange(files))
    store.forget(join(files))
    (tmp_path / "joined.json").write_text("{broken")
    assert JoinStore(tmp_path).joined == []


@pytest.mark.parametrize("kind", ["mp3", "m4a"])
def test_tags_are_updated_without_reading_all_sound(tmp_path, monkeypatch, kind):
    """The converted file has the exact times already, unless the chapters were moved since."""
    files = pieces(tmp_path, [13.337, 9.123, 11.54], kind)
    target = convert(join(read(files), "each"), tmp_path / "x.m4b", OpusSettings(), TOOLS)
    book = join(read(files), "each")        # after another start, so that nothing is measured
    # What files say about their length is often a guess.
    book.duration += 0.9
    book.set_chapters([(start * 1.02, name) for start, name in book.chapters])
    times = [start for start, _ in read_book(target, TOOLS).chapters]
    decoded, real = [], engine._decode
    monkeypatch.setattr(engine, "_decode", lambda *args, **more: decoded.append(1) or real(*args, **more))
    assert not engine.needs_update(book, target, TOOLS, same_times=True)
    book.set("title", "Another")
    book.set_chapter_names(["A", "B", "C"])
    assert engine.needs_update(book, target, TOOLS, same_times=True)
    update_tags(book, target, TOOLS, same_times=True)
    found = read_book(target, TOOLS)
    assert not decoded and found.title == "Another"
    assert found.chapters == [(pytest.approx(start, abs=0.002), name) for start, name in zip(times, "ABC")]
    # Of another number of chapters, the times have to be found.
    book.set_chapters(book.chapters[:2])
    assert engine.needs_update(book, target, TOOLS, same_times=True) and decoded
