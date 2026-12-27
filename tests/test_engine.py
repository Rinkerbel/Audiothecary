"""Converts short made-up books and checks what comes out. Run with: python -m pytest

The converting uses the app's own ffmpeg in bin. Making the books needs a full ffmpeg on the PATH.
"""

import hashlib
import shutil
import subprocess
import sys
import threading
from array import array
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

import pytest
from mutagen.id3 import ID3, TXXX
from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from converter.audio import engine
from converter.audio.engine import (
    Book, OpusSettings, convert, find_books, plan_targets, read_book, update_tags)
from converter.books.languages import LANGUAGES, in_words, language_code
from converter.books.made import MadeStore

TOOLS = engine.find_tools()
FULL_FFMPEG = shutil.which("ffmpeg")


def ffmpeg(*args):
    subprocess.run([FULL_FFMPEG, "-v", "error", "-y", *map(str, args)], check=True)


def seconds(parts):
    """What a progress report adds up to."""
    return sum(done for done, _ in parts)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_source(folder, name, chapters, codec, source="sine=440:r=44100", extra=()):
    """chapters is a list of lengths in seconds."""
    meta, start = [";FFMETADATA1"], 0
    for number, length in enumerate(chapters, 1):
        meta += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={round(start * 1000)}",
                 f"END={round((start + length) * 1000)}", f"title=Chapter {number} – é狼"]
        start += length
    (folder / "meta.txt").write_text("\n".join(meta), encoding="utf-8")
    path = folder / name
    ffmpeg("-f", "lavfi", "-t", start, "-i", source, "-i", folder / "meta.txt", "-map", "0:a",
           "-map_chapters", 1, "-c:a", codec, *extra, path)
    return path


@pytest.fixture(scope="session")
def cover(tmp_path_factory):
    path = tmp_path_factory.mktemp("cover") / "cover.jpg"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=1200x1200", "-frames:v", 1, path)
    return path.read_bytes()


def tag_m4b(path, cover):
    mp4 = MP4(path)
    mp4["\xa9nam"] = mp4["\xa9alb"] = ["Spice and Wolf, Vol. 1"]
    mp4["\xa9ART"], mp4["\xa9wrt"] = ["Isuna Hasekura"], ["J. Michael Tatum"]
    mp4["\xa9gen"], mp4["\xa9grp"] = ["Audiobook"], ["Spice and Wolf #1"]
    mp4["desc"], mp4["rtng"], mp4["trkn"] = ["Long text. " * 200], [2], [(1, 0)]
    for name, value in {"SERIES": "Spice and Wolf", "SERIES-PART": "1", "ASIN": "B09SVNZDVX",
                        "RELEASE DATE": "2022-03-15"}.items():
        mp4["----:com.apple.iTunes:" + name] = [MP4FreeForm(value.encode())]
    mp4["covr"] = [MP4Cover(cover, MP4Cover.FORMAT_JPEG)]
    mp4.save()


@pytest.fixture
def m4b(tmp_path, cover):
    path = make_source(tmp_path, "Vol 1 [Yen] é.m4b", [19.98, 70.2, 30], "aac")
    tag_m4b(path, cover)
    return path


def check_player_fields(book):
    assert (book.title, book.author) == ("Spice and Wolf, Vol. 1", "Isuna Hasekura")
    assert (book.series, book.part) == ("Spice and Wolf", "1")
    assert (book.narrator, book.genre) == ("J. Michael Tatum", "Audiobook")


@pytest.mark.parametrize("container", ["m4b", "opus"])
def test_m4b_keeps_everything(m4b, tmp_path, cover, container):
    before, book = digest(m4b), read_book(m4b, TOOLS)
    seen = []
    target = convert(book, tmp_path / "out" / f"x.{container}", OpusSettings(container=container),
                     TOOLS, progress=seen.append)
    result = read_book(target, TOOLS)
    check_player_fields(result)
    assert result.codec == "opus" and result.series and result.genre and result.has_cover
    assert result.tags["ASIN"] == ["B09SVNZDVX"]
    assert [round(start, 1) for start, _ in result.chapters] == [0, 20, 90.2]
    assert result.chapters[1][1] == "Chapter 2 – é狼"
    assert engine.read_cover(result, TOOLS) == cover
    assert digest(m4b) == before
    assert seen and seconds(seen[-1]) > 100
    assert [p.name for p in target.parent.iterdir()] == [target.name]
    if container == "m4b":
        # And what test_players.py is about.
        more = {"aART": ["Isuna Hasekura"], "soal": ["Spice and Wolf 01 - Spice and Wolf, Vol. 1"],
                "stik": [2], "pgap": True, "\xa9too": [engine.MAKER], "\xa9day": ["2022"],
                "----:com.apple.iTunes:RELEASEDATE": [b"2022-03-15"]}
        assert dict(MP4(target).tags) == {**MP4(m4b).tags, **more}


def test_opus_back_to_m4b(m4b, tmp_path, cover):
    opus = convert(read_book(m4b, TOOLS), tmp_path / "a.opus", OpusSettings("opus"), TOOLS)
    target = convert(read_book(opus, TOOLS), tmp_path / "b.m4b", OpusSettings(), TOOLS)
    result = read_book(target, TOOLS)
    check_player_fields(result)
    assert engine.read_cover(result, TOOLS) == cover and len(result.chapters) == 3


@pytest.mark.parametrize("name,codec", [("a.mp3", "libmp3lame"), ("a.flac", "flac"),
                                        ("a.mka", "aac")])
@pytest.mark.parametrize("container", ["m4b", "opus"])
def test_other_formats(tmp_path, name, codec, container):
    extra = ["-metadata", "title=T", "-metadata", "album=Spice and Wolf, Vol. 1",
             "-metadata", "artist=Isuna Hasekura", "-metadata", "composer=J. Michael Tatum",
             "-metadata", "genre=Audiobook", "-metadata", "SERIES=Spice and Wolf",
             "-metadata", "SERIES-PART=1", "-metadata", "track=3/9"]
    source = make_source(tmp_path, name, [20, 40], codec, extra=extra)
    if name.endswith("mp3"):
        assert isinstance(ID3(source).getall("TXXX:SERIES")[0], TXXX)
    target = convert(read_book(source, TOOLS), tmp_path / f"out.{container}",
                     OpusSettings(container=container), TOOLS)
    check_player_fields(read_book(target, TOOLS))


@pytest.mark.parametrize("parts", [1, 4])
@pytest.mark.parametrize("container", ["m4b", "opus"])
def test_long_chapters(tmp_path, cover, container, parts):
    """Chapters over about 50 minutes, which ffmpeg 9.1 gets wrong without help."""
    source = make_source(tmp_path, "long.m4b", [60, 5400, 4000], "aac", "anullsrc=r=8000:cl=mono")
    tag_m4b(source, cover)
    target = convert(read_book(source, TOOLS), tmp_path / f"out.{container}",
                     OpusSettings(container=container, complexity=0), TOOLS, parts=parts,
                     pool=ThreadPoolExecutor(4))
    # Read the chapter track instead of the short list where there is one.
    result = subprocess.run([TOOLS.ffprobe, "-v", "error", "-ignore_chapters", "0",
                             "-show_entries", "chapter=start_time", "-of", "csv=p=0", target],
                            capture_output=True, text=True, check=True)
    assert [round(float(v)) for v in result.stdout.split()] == [0, 60, 5460]


def sound(path):
    return subprocess.run([TOOLS.ffmpeg, "-v", "error", "-i", path, "-map", "0:a:0", "-f", "s16le",
                           "-"], capture_output=True, check=True).stdout


@pytest.mark.parametrize("container", ["m4b", "opus"])
@pytest.mark.parametrize("parts", [1, 2])
def test_new_chapter_names(tmp_path, container, parts):
    source = make_source(tmp_path, "a.m4b", [10, 10, 10], "aac")
    settings, before = OpusSettings(container=container), digest(source)
    book = read_book(source, TOOLS)
    plain = convert(book, tmp_path / f"plain.{container}", settings, TOOLS)
    names = ["Prologue", 'The "=;#\\ road – é狼', "End"]
    book.set_chapter_names(names)
    assert book.is_edited()
    target = convert(book, tmp_path / f"x.{container}", settings, TOOLS, parts=parts,
                     pool=ThreadPoolExecutor(2))
    assert read_book(target, TOOLS).chapter_names == names
    # Books that are converted already only need the names, and the audio stays the same.
    heard = sound(plain)
    update_tags(book, plain, TOOLS)
    result = read_book(plain, TOOLS)
    assert result.chapter_names == names
    now = sound(plain)      # it may keep the last few milliseconds of padding
    assert now.startswith(heard) and len(now) - len(heard) < 0.02 * 48000 * 4
    assert [round(s, 1) for s, _ in result.chapters] == [0, 10, 20]
    book.undo_edits()
    assert not book.is_edited() and book.chapter_names != names
    assert digest(source) == before and not list(tmp_path.glob("*.new"))


def test_other_names_of_a_tag():
    """The fields show and change the tag that the file uses, instead of adding a second one."""
    book = Book(Path("x.m4b"), tags={"DATE": ["2022"], "RELEASE DATE": ["2022-03-15"],
                                     "Audible ASIN".upper(): ["B0099RKI5W"], "LANG": ["en"]})
    assert book.get("DATE") == "2022-03-15" and book.tag_of("DATE") == "RELEASE DATE"
    assert book.get("ASIN") == "B0099RKI5W" and book.get("LANGUAGE") == "en"
    book.set("DATE", "2023-01-02")
    book.set("ASIN", "B000000001")
    book.set("PUBLISHER", "New")
    assert book.tags == {"DATE": ["2023-01-02"], "RELEASE DATE": ["2023-01-02"], "LANG": ["en"],
                         "AUDIBLE ASIN": ["B000000001"], "PUBLISHER": ["New"]}
    book.set("DATE", "")
    assert not {"DATE", "RELEASE DATE"} & set(book.tags)
    # A full date in the usual tag is what counts, and a tag with other contents is left alone.
    book.tags = {"DATE": ["2022-03-15"], "RELEASEDATE": ["2010"]}
    book.set("DATE", "2022-03-16")
    assert book.tags == {"DATE": ["2022-03-16"], "RELEASEDATE": ["2010"]}


@pytest.mark.parametrize("container", ["m4b", "opus"])
@pytest.mark.parametrize("parts", [1, 2])
def test_new_chapter_times(tmp_path, container, parts):
    book = read_book(make_source(tmp_path, "a.mp3" if parts == 1 else "a.flac", [10, 10, 10],
                                 "libmp3lame" if parts == 1 else "flac"), TOOLS)
    settings, plain = OpusSettings(container=container), tmp_path / f"plain.{container}"
    convert(book, plain, settings, TOOLS)
    for new in ([(0, "One"), (12.345, "Two"), (20, ""), (25.5, "é狼")], [], [(0, "All")]):
        book.set_chapters(new)
        target = convert(book, tmp_path / f"x.{container}", settings, TOOLS, parts=parts,
                         pool=ThreadPoolExecutor(2))
        heard = sound(plain)
        update_tags(book, plain, TOOLS)         # without encoding it again
        assert sound(plain).startswith(heard)
        for file in (target, plain):
            found = read_book(file, TOOLS).chapters
            assert [name for _, name in found] == [name for _, name in new]
            assert all(abs(a[0] - b[0]) < 0.002 for a, b in zip(found, new))
    assert book.is_edited() and not list(tmp_path.glob("*.new")) + list(tmp_path.glob("*.chapters"))
    for wrong in ([(0, ""), (0, "")], [(5, ""), (3, "")], [(0, ""), (31, "")], [(-1, "")]):
        with pytest.raises(ValueError):
            book.set_chapters(wrong)
    assert book.chapters == [(0, "All")]


def test_many_new_chapter_names(tmp_path):
    """More names than fit in one command."""
    book = read_book(make_source(tmp_path, "a.m4b", [0.5] * 300, "aac"), TOOLS)
    book.set_chapter_names([f"The name of number {n}" * 9 for n in range(300)])
    target = convert(book, tmp_path / "x.m4b", OpusSettings(), TOOLS)
    assert read_book(target, TOOLS).chapter_names == book.chapter_names


@pytest.mark.parametrize("container", ["m4b", "opus"])
def test_many_chapters(tmp_path, container):
    source = make_source(tmp_path, "many.mka", [1] * 300, "aac", "anullsrc=r=8000:cl=mono")
    target = convert(read_book(source, TOOLS), tmp_path / f"out.{container}",
                     OpusSettings(container=container), TOOLS)
    assert len(read_book(target, TOOLS).chapters) == 300


@pytest.mark.parametrize("vbr", ["on", "constrained", "off"])
@pytest.mark.parametrize("mode", ["auto", "voice", "music"])
def test_every_option_is_accepted(m4b, tmp_path, mode, vbr):
    settings = OpusSettings(mode=mode, bandwidth="superwideband", bitrate=48, vbr=vbr,
                            complexity=5, frame_length=60, packet_loss=5, dtx=True,
                            disable_phase_inversion=True)
    convert(read_book(m4b, TOOLS), tmp_path / "o.m4b", settings, TOOLS)


@pytest.mark.parametrize("bandwidth", [value for _, value in engine.BANDWIDTHS])
def test_every_bandwidth_is_accepted(m4b, tmp_path, bandwidth):
    convert(read_book(m4b, TOOLS), tmp_path / "o.m4b", OpusSettings(bandwidth=bandwidth),
            TOOLS)


def test_arguments_for_the_modes():
    assert OpusSettings(mode="auto").ffmpeg_args() == [
        "-c:a", "libopus", "-ar", "48000", "-b:a", "32k", "-vbr", "on", "-application", "audio",
        "-signal", "auto", "-bandwidth", "auto", "-compression_level", "10",
        "-frame_duration", "20", "-packet_loss", "0"]
    for mode in ("voice", "music"):
        args = OpusSettings(mode=mode).ffmpeg_args()
        assert args[args.index("-application") + 1] == "audio"
        assert args[args.index("-signal") + 1] == mode


def test_defaults():
    assert OpusSettings() == OpusSettings("m4b", "voice", "auto", 32, "on", 10, 20, 0, False, False)


@pytest.mark.parametrize("saved,expected", [
    ({}, OpusSettings()),
    ({"application": "voip", "bandwidth": 12000, "bitrate": 24},
     OpusSettings(mode="voice", bandwidth="superwideband", bitrate=24)),
    ({"application": "audio", "bandwidth": 0, "something": 1}, OpusSettings(mode="auto")),
    (asdict(OpusSettings(mode="music", bandwidth="wideband")),
     OpusSettings(mode="music", bandwidth="wideband")),
])
def test_saved_settings(saved, expected):
    assert OpusSettings.from_saved(saved) == expected


def test_original_is_never_replaced(m4b):
    before = digest(m4b)
    with pytest.raises(engine.ConversionError):
        convert(read_book(m4b, TOOLS), m4b, OpusSettings(), TOOLS)
    assert digest(m4b) == before


def test_cancel_leaves_nothing_behind(m4b, tmp_path):
    stop = threading.Event()
    stop.set()
    with pytest.raises(engine.Cancelled):
        convert(read_book(m4b, TOOLS), tmp_path / "out" / "x.m4b", OpusSettings(), TOOLS,
                cancelled=stop)
    assert list((tmp_path / "out").iterdir()) == []


def test_damage_is_noticed(m4b, tmp_path):
    book = read_book(m4b, TOOLS)
    target = convert(book, tmp_path / "x.m4b", OpusSettings(), TOOLS)
    mp4 = MP4(target)
    del mp4["----:com.apple.iTunes:SERIES"], mp4["covr"]
    mp4.save()
    problems = " ".join(engine.compare(book, target, TOOLS))
    assert "SERIES" in problems and "cover" in problems


def test_folders(tmp_path):
    for name in ["a.m4b", "sub/a.m4b", "sub/notes.txt", "Converted/a.m4b", "Out/b.m4b"]:
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).touch()
    found = find_books([tmp_path], tmp_path / "Out")
    assert found == [(tmp_path / "a.m4b", Path()), (tmp_path / "sub" / "a.m4b", Path("sub"))]


def test_same_names_do_not_collide(tmp_path):
    books = [engine.Book(tmp_path / "x" / "a.m4b"), engine.Book(tmp_path / "y" / "a.mp3")]
    names = [t.name for t in plan_targets(books, tmp_path, OpusSettings())]
    assert names == ["a.m4b", "a (2).m4b"]


def samples(path):
    raw = subprocess.run([TOOLS.ffmpeg, "-v", "error", "-i", path, "-ac", "1", "-ar", "8000",
                          "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return array("h", raw)


@pytest.mark.parametrize("name,codec", [("a.m4b", "aac"), ("a.flac", "flac"), ("a.opus", "libopus")])
@pytest.mark.parametrize("container,frame", [("m4b", 20), ("opus", 60), ("opus", 2.5)])
@pytest.mark.parametrize("mode", ["auto", "voice", "music"])
def test_parts_sound_like_one_piece(tmp_path, name, codec, container, frame, mode):
    """A tone that keeps rising shows every packet that is missing, doubled or out of place."""
    source = make_source(tmp_path, name, [20, 40], codec,
                         "aevalsrc=0.4*sin(2*PI*(200*t+8*t*t)):s=44100")
    book, log = read_book(source, TOOLS), []
    settings = OpusSettings(container=container, mode=mode, frame_length=frame, bitrate=64)
    whole = convert(book, tmp_path / f"whole.{container}", settings, TOOLS)
    seen = []
    parts = convert(book, tmp_path / f"parts.{container}", settings, TOOLS, parts=5,
                    pool=ThreadPoolExecutor(3), log=log.append, progress=seen.append)
    assert "Joining the parts" in log and not any("did not work" in line for line in log)
    assert len(seen[-1]) == 5 and abs(seconds(seen[-1]) - 60) < 0.01
    assert all(abs(done - length) < 0.01 for done, length in seen[-1])
    assert "Encoding in 5 parts" in log
    assert not any("speed=" in line or "-progress" in line for line in log)
    one, two = samples(whole), samples(parts)
    # An m4b file made from joined parts may play the silent rest of its last packet.
    assert abs(len(one) - len(two)) <= 8 * max(frame, 20)
    for start in range(0, min(len(one), len(two)) - 800, 800):     # every tenth of a second
        a, b = one[start:start + 800], two[start:start + 800]
        difference = sum((x - y) ** 2 for x, y in zip(a, b))
        assert difference < 0.05 * sum(x * x for x in a), f"different at {start / 8000} s"


SPEECH = ("aevalsrc='0.5*sin(2*PI*2.3*t)^2*gt(sin(2*PI*0.4*t),-0.6)*(sin(2*PI*130*t+3*sin(4*PI*t))"
          "+0.6*sin(2*PI*260*t+6*sin(4*PI*t))+0.4*(random(0)-0.5))':s=44100")


@pytest.mark.parametrize("mode", ["auto", "voice", "music"])
def test_splitting_does_not_change_the_size(tmp_path, mode):
    source = make_source(tmp_path, "a.m4b", [240], "aac", SPEECH)
    book, settings = read_book(source, TOOLS), OpusSettings(mode=mode)
    whole = convert(book, tmp_path / "whole.m4b", settings, TOOLS).stat().st_size
    parts = convert(book, tmp_path / "parts.m4b", settings, TOOLS, parts=6,
                    pool=ThreadPoolExecutor(6)).stat().st_size
    assert abs(whole - parts) < 0.01 * whole


def test_log_explains_one_piece(tmp_path):
    source, log = make_source(tmp_path, "a.ogg", [20], "libvorbis"), []
    convert(read_book(source, TOOLS), tmp_path / "x.m4b", OpusSettings(), TOOLS, parts=3,
            pool=ThreadPoolExecutor(3), log=log.append)
    assert any("one piece, because .ogg files" in line for line in log)


def test_cuts_stay_in_order(tmp_path):
    """The only silence is between two cuts, so both would like to be there."""
    source = make_source(tmp_path, "a.m4b", [30], "aac",
                         "aevalsrc=0.4*sin(2000*t)*(lt(t\\,14.5)+gt(t\\,15.5)):s=44100")
    log = []
    convert(read_book(source, TOOLS), tmp_path / "x.m4b", OpusSettings(), TOOLS, parts=6,
            pool=ThreadPoolExecutor(6), log=log.append, debug=True)
    cuts = next(line for line in log if "joined at" in line).partition("joined at ")[2].split(", ")
    assert len(set(cuts)) == 5 and cuts == sorted(cuts)
    assert "did not work" not in "".join(log)


def test_debug_log(tmp_path):
    source, plain, debug = make_source(tmp_path, "a {1} & b.m4b", [30], "aac"), [], []
    for log in (plain, debug):
        convert(read_book(source, TOOLS), tmp_path / "x.m4b", OpusSettings(), TOOLS, parts=2,
                pool=ThreadPoolExecutor(2), log=log.append, debug=log is debug)
    plain, debug = "\n".join(plain), "\n".join(debug)
    for text in ("-progress", "ffmpeg says:", "Joining took", "x speed", "Checking took",
                 "joined at", "Part 1 of 2 finished", f'-i "{source}"'):
        assert text in debug and text not in plain, text
    assert "out_time" not in debug and "size=" not in plain and "Encoding in 2 parts" in plain
    assert not engine._running


def test_debug_log_in_the_middle(tmp_path):
    """The commands that run already are logged too, but only once."""
    source, log, on = make_source(tmp_path, "a.m4b", [30], "aac"), [], threading.Event()

    def progress(parts):
        if not on.is_set() and engine._running:
            on.set()
            engine.log_running()
            engine.log_running()

    convert(read_book(source, TOOLS), tmp_path / "x.m4b", OpusSettings(), TOOLS, progress,
            log=log.append, debug=on.is_set)
    assert len([line for line in log if line.startswith("running: ") and "libopus" in line]) == 1
    assert any("took" in line for line in log) and not engine._running


def test_only_the_harmless_warning_is_hidden():
    said = ("[mov,mp4,m4a,3gp,3g2,mj2 @ 000001] stream 1, timescale not set\n"
            "    Last message repeated 1 times\n[aac @ 02] Input buffer exhausted\n"
            "    Last message repeated 3 times\n[mov @ 03] stream 0, something else")
    assert engine._worth_logging(said) == ("[aac @ 02] Input buffer exhausted\n"
                                           "    Last message repeated 3 times\n"
                                           "[mov @ 03] stream 0, something else")


def test_log_has_the_whole_ffmpeg_error(tmp_path):
    source, log = make_source(tmp_path, "a.m4b", [20], "aac"), []
    with pytest.raises(engine.ConversionError):
        convert(read_book(source, TOOLS), tmp_path / "x.m4b", OpusSettings(bitrate=9000), TOOLS,
                log=log.append)
    text = "\n".join(log)
    assert "The command was:" in text and "9000k" in text and "ffmpeg says:" in text


def test_cancel_and_failure_in_parts(m4b, tmp_path):
    stop = threading.Event()
    with pytest.raises(engine.Cancelled):
        convert(read_book(m4b, TOOLS), tmp_path / "out" / "x.m4b", OpusSettings(), TOOLS, parts=3,
                pool=ThreadPoolExecutor(3), cancelled=stop, progress=lambda parts: seconds(parts) and stop.set())
    assert list((tmp_path / "out").iterdir()) == []


@pytest.mark.parametrize("container", ["m4b", "opus"])
def test_edited_tags_and_cover(m4b, tmp_path, cover, container):
    before, book = digest(m4b), read_book(m4b, TOOLS)
    book.set("title", "New title")
    book.set("part", "1.5")
    book.set("GENRE", "Fantasy\\\\Adventure")
    book.set("ASIN", "")
    book.set("MOOD", "calm")
    book.set_cover(cover + b"new")
    result = read_book(convert(book, tmp_path / f"x.{container}", OpusSettings(container),
                               TOOLS), TOOLS)
    assert (result.title, result.tags["TITLE"], result.part) == ("New title", ["New title"], "1.5")
    assert result.tags["GENRE"] == ["Fantasy", "Adventure"] and result.tags["MOOD"] == ["calm"]
    assert "ASIN" not in result.tags and engine.read_cover(result, TOOLS) == cover + b"new"
    book.set_cover(b"")
    engine.update_tags(book, result.path, TOOLS)
    assert not read_book(result.path, TOOLS).has_cover and digest(m4b) == before


@pytest.mark.parametrize("container", ["m4b", "opus"])
def test_tags_like_those_of_other_programs(tmp_path, cover, container):
    """The narrator as the artist, PART instead of SERIES-PART and atoms that are less common."""
    source = make_source(tmp_path, "a.m4b", [20], "aac")
    mp4 = MP4(source)
    mp4["\xa9alb"], mp4["aART"], mp4["\xa9ART"] = ["Vol. 01"], ["[PZG]"], ["J. Michael Tatum"]
    mp4["\xa9wrt"], mp4["\xa9pub"], mp4["\xa9st3"] = ["Isuna Hasekura"], ["Yen Audio"], ["Sub"]
    mp4["cprt"], mp4["ldes"] = ["\xa92006 Isuna Hasekura (P)2022 Yen Audio"], ["Long"]
    for name, value in {"SERIES": "Spice and Wolf", "PART": "01"}.items():
        mp4["----:com.apple.iTunes:" + name] = [MP4FreeForm(value.encode())]
    mp4.save()
    book = read_book(source, TOOLS)
    assert (book.series, book.part, book.tags["PUBLISHER"]) == ("Spice and Wolf", "01", ["Yen Audio"])
    assert book.looks_swapped()
    book.swap_author_and_narrator()
    assert not book.looks_swapped()
    result = read_book(convert(book, tmp_path / f"x.{container}", OpusSettings(container),
                               TOOLS), TOOLS)
    assert (result.author, result.narrator) == ("Isuna Hasekura", "J. Michael Tatum")
    assert (result.series, result.part) == ("Spice and Wolf", "01")
    assert result.tags["SUBTITLE"] == ["Sub"] and result.tags["PUBLISHER"] == ["Yen Audio"]


@pytest.mark.parametrize("tags,expected", [
    ({"SHOW": "S", "EPISODE_ID": "2"}, ("S", "2")),
    ({"MOVEMENTNAME": "S", "MOVEMENT": "3/7"}, ("S", "3")),
    ({"GROUPING": "Cosmere; The Stormlight Archive #2"}, ("The Stormlight Archive", "2")),
    ({"GROUPING": "Audiobook"}, ("", "")),
    ({"SERIES": "S", "SERIES INDEX": "4"}, ("S", "4")),
    ({"COMMENT": "Text / Series: Spice and Wolf, Book 1 / Unabridged"}, ("Spice and Wolf", "1")),
])
def test_series_in_other_places(tags, expected):
    book = Book(Path("a.m4b"), tags={name: [value] for name, value in tags.items()})
    engine._fill_in(book)
    assert (book.series, book.part) == expected
    book.set("series", "")
    assert book.series == "" and book.part == (expected[1] if "GROUPING" not in tags else "")       # it is kept for the next series
    book.set("part", "")
    assert (book.series, book.part) == ("", "")


def test_tags_from_quicktime_keys(tmp_path):
    source = make_source(tmp_path, "a.m4b", [20], "aac", extra=[
        "-movflags", "use_metadata_tags", "-metadata", "album=Book", "-metadata", "AUTHOR=Writer",
        "-metadata", "narrator=Reader"])
    result = read_book(convert(read_book(source, TOOLS), tmp_path / "x.m4b", OpusSettings(), TOOLS),
                       TOOLS)
    assert (result.title, result.author, result.narrator) == ("Book", "Writer", "Reader")


@pytest.mark.parametrize("text,code", [
    ("English", "eng"), ("en-US", "eng"), ("en", "eng"), ("Deutsch", "deu"), ("ger", "deu"),
    ("Nederlands", "nld"), ("English (UK)", "eng"), ("日本語", "jpn"), ("jpn", "jpn"),
    ("French, English", "fra"), ("Klingon", ""), ("", "")])
def test_language_codes(text, code):
    assert language_code(text) == code


@pytest.mark.parametrize("text, words", [
    ("eng", "English"), ("EN", "English"), ("en-US", "English (US)"), ("ger", "German"), ("nob", "Norwegian"),
    ("und", "und"), ("Deutsch", "Deutsch"), ("British English", "British English"), ("", "")])
def test_language_codes_in_words(text, words):
    assert in_words(text) == words


def test_every_language_has_a_name():
    assert all(in_words(code).isalpha() and len(in_words(code)) > 3 for code in LANGUAGES)


def test_language_of_the_audio(m4b, tmp_path):
    logged = []

    def made(name, language, **more):
        book = read_book(m4b, TOOLS)
        book.set("LANGUAGE", language)
        return book, convert(book, tmp_path / name, OpusSettings(**more), TOOLS, log=logged.append)

    book, target = made("a.m4b", "German")
    assert read_book(target, TOOLS).track_language == "deu"
    assert not engine.compare(book, target, TOOLS)
    before = digest(target)
    book.set("LANGUAGE", "Japanese")            # also when only the tags change
    update_tags(book, target, TOOLS)
    assert read_book(target, TOOLS).track_language == "jpn" and digest(target) != before
    assert not any("is not known" in line for line in logged)
    _, target = made("b.m4b", "Klingon")
    result = read_book(target, TOOLS)
    assert result.track_language == "" and result.get("LANGUAGE") == "Klingon"
    assert any("'Klingon' is not known" in line for line in logged)
    _, target = made("c.opus", "German", container="opus")
    assert read_book(target, TOOLS).get("LANGUAGE") == "German"


def test_language_of_the_original_track_stays(m4b, tmp_path):
    source = tmp_path / "dutch.m4b"
    ffmpeg("-i", m4b, "-map", "0:a", "-c", "copy", "-metadata:s:a:0", "language=nld", source)
    book = read_book(source, TOOLS)
    book.set("LANGUAGE", "")
    assert book.track_language == "nld"
    target = convert(book, tmp_path / "new.m4b", OpusSettings(), TOOLS)
    assert read_book(target, TOOLS).track_language == "nld"


def touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


def test_where_books_go(tmp_path):
    out, settings = tmp_path / "out", OpusSettings()
    one, two = (Book(touch(tmp_path / f / "a.mp3"), Path(f)) for f in ("x", "y"))
    opus = Book(touch(tmp_path / "x" / "b.opus"), codec="opus")

    def names(books, **more):
        return [p.relative_to(tmp_path).as_posix()
                for p in plan_targets(books, out, settings, **more)]

    assert names([one, two]) == ["out/a.m4b", "out/a (2).m4b"]
    assert names([one, two], keep_folders=True) == ["out/x/a.m4b", "out/y/a.m4b"]
    assert names([one, two], where=engine.NEXT_TO) == ["x/a (Audiothecary).m4b", "y/a (Audiothecary).m4b"]
    assert names([one, opus], where=engine.REPLACE) == ["x/a.m4b", "x/b.opus"]
    assert names([opus], where=engine.REPLACE, again=True) == ["x/b.m4b"]    # encoded once more
    mka = Book(touch(tmp_path / "x" / "c.mka"), codec="opus")
    assert names([mka], where=engine.REPLACE) == ["x/c.m4b"]
    touch(tmp_path / "x" / "a.m4b")         # somebody else's file is never in danger
    assert names([one], where=engine.REPLACE) == ["x/a (2).m4b"]


def test_every_book_finds_its_own_file(tmp_path):
    """Also when another list of books is open than when the files were made."""
    out, settings, made = tmp_path / "out", OpusSettings(), MadeStore(tmp_path)
    one, two = (Book(touch(tmp_path / f / "a.mp3")) for f in ("x", "y"))
    for book, target in zip([one, two], plan_targets([one, two], out, settings, made=made)):
        made.remember(book, touch(target))
    made = MadeStore(tmp_path)
    assert plan_targets([two], out, settings, made=made) == [out / "a (2).m4b"]
    assert plan_targets([two, one], out, settings, made=made) == [out / "a (2).m4b", out / "a.m4b"]
    three = Book(touch(tmp_path / "z" / "a.mp3"))
    assert plan_targets([three, one], out, settings, made=made)[0] == out / "a (3).m4b"
    one.path.rename(tmp_path / "a.mp3")     # a book that was moved is still the same one
    assert plan_targets([Book(tmp_path / "a.mp3")], out, settings, made=made) == [out / "a.m4b"]


def test_converted_books_next_to_originals_are_not_added(tmp_path):
    for name in ("a.mp3", "a (Opus).m4b", "a (2) (Opus).m4b", "a (first 3 min) (Opus).m4b",
                 "b (Opus).m4b", "c (converting).m4b"):
        touch(tmp_path / name)
    assert [p.name for p, _ in find_books([tmp_path])] == ["a.mp3", "b (Opus).m4b"]


def test_replacing_an_original(tmp_path):
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir()

    def trash(path):
        assert new.read_bytes() == b"new"       # the new file is complete before anything goes
        path.rename(bin_folder / path.name)
        return True

    original, new = tmp_path / "a.mp3", tmp_path / "a (converting).m4b"
    original.write_bytes(b"old")
    new.write_bytes(b"new")
    target = engine.replace_original([original], new, tmp_path / "a.m4b", trash)
    assert target.read_bytes() == b"new" and not original.exists() and not new.exists()
    assert (bin_folder / "a.mp3").read_bytes() == b"old"

    original.write_bytes(b"old")
    new.write_bytes(b"new")
    with pytest.raises(engine.ConversionError, match="another file called a.m4b"):
        engine.replace_original([original], new, tmp_path / "a.m4b", trash)
    new.write_bytes(b"new")
    with pytest.raises(engine.ConversionError, match="recycle bin"):
        engine.replace_original([original], new, tmp_path / "b.m4b", lambda path: False)
    assert original.read_bytes() == b"old"
    assert (tmp_path / "a (Audiothecary).m4b").read_bytes() == b"new"
    assert (tmp_path / "b (Audiothecary).m4b").read_bytes() == b"new"


@pytest.mark.parametrize("seconds, text", [
    (2.34, "2.3 s"), (59.9, "59.9 s"), (59.97, "1 min"), (125, "2 min 5 s"), (3900, "1 h 5 min")])
def test_time_for_the_log(seconds, text):
    assert engine.time_text(seconds) == text
