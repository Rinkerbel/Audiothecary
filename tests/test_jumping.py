"""Jumping inside MP3 files gives exactly the same sound as reading them from the start."""

import random
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from converter.audio import engine
from converter.audio.engine import COUNTED, EXACT, TIMED, Book, OpusSettings, convert, read_book
from converter.audio.joining import join
from converter.audio.pauses import Pause
from test_engine import TOOLS, digest, ffmpeg

# A tone that keeps rising and some noise, so that every moment is different.
SOUND = "aevalsrc=0.3*sin(2*PI*(200*t+6*t*t))+0.05*(random(0)-0.5):s=48000:d={}"


def mp3(path, *how, seconds=20):
    ffmpeg("-f", "lavfi", "-i", SOUND.format(seconds), "-c:a", "libmp3lame", *how, path)
    return path


def raw(book, start=0):
    """All samples that go to the encoder, as bytes."""
    inputs, wanted, skip = engine._sound(book, start)
    return engine._run([TOOLS.ffmpeg, "-v", "fatal", *inputs, *wanted, *skip, "-f", "s16le", "-"])


def measured(*paths):
    first, *others = [read_book(path, TOOLS) for path in paths]
    return engine._measured(replace(first, files=[first, *others]), TOOLS)


def check(*paths, places=EXACT, count=6):
    """From any moment in the first file on, it is the same as from the start, bit for bit."""
    book = measured(*paths)
    assert book.files[0].measured["places"] == places
    whole, frame, rate = raw(book), 2 * book.channels, book.sample_rate
    assert len(whole) == book.files[-1].measured["end"] * frame
    chance, last = random.Random(3), book.files[0].measured["end"] - rate
    for place in [2 * rate, 2 * rate + 1, *(chance.randrange(2 * rate, last) for _ in range(count))]:
        inputs = engine._sound(book, place / rate)[0]
        assert ("-ss" in inputs) == (places == EXACT)
        assert raw(book, place / rate) == whole[place * frame:], place
    return book


@pytest.mark.parametrize("rate, channels", [(44100, 1), (44100, 2), (48000, 1), (48000, 2), (22050, 1),
                                            (11025, 1)])
@pytest.mark.parametrize("how", [["-b:a", "64k"], ["-q:a", "5"]], ids=["cbr", "vbr"])
@pytest.mark.parametrize("header", ["0", "1"], ids=["bare", "xing"])
def test_every_moment_is_the_same(tmp_path, rate, channels, how, header):
    check(mp3(tmp_path / "a.mp3", *how, "-ar", rate, "-ac", channels, "-write_xing", header))


def tag_with_cover(size):
    lengths = lambda n: bytes((n >> shift) & 127 for shift in (21, 14, 7, 0))
    picture = b"\0image/jpeg\0\3\0" + random.Random(1).randbytes(size)
    frame = b"APIC" + len(picture).to_bytes(4, "big") + b"\0\0" + picture
    return b"ID3\3\0\0" + lengths(len(frame)) + frame


def test_a_large_cover_and_other_rates(tmp_path):
    one = mp3(tmp_path / "a.mp3", "-ar", 44100, "-ac", 1)
    one.write_bytes(tag_with_cover(400_000) + one.read_bytes())
    check(one)
    # Here the sound is also changed to the rate and channels of the book.
    book = check(one, mp3(tmp_path / "b.mp3", "-ar", 22050, "-ac", 2, seconds=5))
    assert (book.sample_rate, book.channels) == (48000, 2)


@pytest.mark.parametrize("damage", ["junk", "lost", "two"])
def test_damaged_files_are_read_from_the_start(tmp_path, damage):
    path = mp3(tmp_path / "a.mp3", "-ar", 44100, "-ac", 1)
    data = path.read_bytes()
    half = len(data) // 2
    path.write_bytes({"junk": data[:half] + random.Random(2).randbytes(5000) + data[half:],
                      "lost": data[:half] + data[half + 777:], "two": data + data}[damage])
    check(path, places=COUNTED)
    check(path, mp3(tmp_path / "b.mp3", "-ar", 48000, "-ac", 2, seconds=4), places=COUNTED, count=3)
    # Only the first of these needs a filter, and the other one is longer.
    other = mp3(tmp_path / "c.mp3", "-ar", 44100, "-ac", 1, seconds=45)
    check(path, other, places=COUNTED, count=3)
    length = measured(path, other).duration
    target = in_parts(join([read_book(p, TOOLS) for p in (path, other)], "each"), tmp_path / "x.m4b")
    assert abs(read_book(target, TOOLS).duration - length) < 0.1


def test_another_rate_in_the_middle(tmp_path):
    one, two = (mp3(tmp_path / f"{rate}.mp3", "-ar", rate, "-ac", 1) for rate in (44100, 48000))
    one.write_bytes(one.read_bytes() + two.read_bytes())
    assert measured(one).files[0].measured["places"] == TIMED


def in_parts(book, target, parts=4, log=None, **more):
    with ThreadPoolExecutor(4) as pool:
        return convert(book, target, OpusSettings(container=target.suffix[1:]), TOOLS, parts=parts, pool=pool,
                       log=None if log is None else log.append, **more)


def test_the_same_file_as_without_jumping(tmp_path, monkeypatch):
    for name, seconds in (("1", 25), ("2", 31)):
        mp3(tmp_path / f"{name}.mp3", "-ar", 44100, "-ac", 1, "-b:a", "48k", seconds=seconds)
    book = lambda: join([read_book(tmp_path / f"{name}.mp3", TOOLS) for name in "12"], "each")
    commands = []
    fast = in_parts(book(), tmp_path / "fast.opus", log=commands, debug=True)
    assert any("Part 4" in line and " -ss " in line.partition(" -i ")[0] for line in commands)
    exact = engine._measure

    def timed(*args):         # as it was before: all is read from the start, and the time says where to begin
        return (*exact(*args)[:3], TIMED)
    monkeypatch.setattr(engine, "_measure", timed)
    slow = in_parts(book(), tmp_path / "slow.opus", log=commands, debug=True)
    assert digest(fast) == digest(slow)


def test_a_single_file_in_parts(tmp_path):
    path = mp3(tmp_path / "a.mp3", "-q:a", "6", "-ar", 44100, "-ac", 1, "-write_xing", "0", seconds=60)
    before, book, log, stages = digest(path), read_book(path, TOOLS), [], []
    book.set_chapters([(0, "One"), (30, "Two")])
    book.duration *= 1.4                # as if the bitrate said something else
    target = in_parts(book, tmp_path / "x.m4b", log=log, stage=stages.append)
    found = read_book(target, TOOLS)
    assert "Encoding in 4 parts" in log and not any("did not work" in line for line in log)
    assert abs(found.duration - 60) < 0.1 and found.chapters == [(0, "One"), (30, "Two")]
    assert stages[:3] == [engine.PREPARING, engine.SEARCHING, engine.JOINING]
    assert digest(path) == before
    # The same sound as in one go. Without a header the length is a guess, which would be refused there.
    path = mp3(tmp_path / "b.mp3", "-q:a", "6", "-ar", 44100, "-ac", 1, seconds=60)
    whole = convert(read_book(path, TOOLS), tmp_path / "whole.opus", OpusSettings(container="opus"), TOOLS)
    parts = in_parts(read_book(path, TOOLS), tmp_path / "parts.opus")
    from test_engine import samples
    one, two = samples(whole), samples(parts)
    assert abs(len(one) - len(two)) <= 160
    for start in range(0, len(two) - 800, 800):
        a, b = one[start:start + 800], two[start:start + 800]
        assert sum((x - y) ** 2 for x, y in zip(a, b)) < 0.1 * sum(x * x for x in a), start / 8000


def test_single_files_that_stay_in_one_piece(tmp_path):
    path, log = mp3(tmp_path / "a.mp3", "-ar", 44100, "-ac", 1), []
    path.write_bytes(path.read_bytes() * 2)
    target = in_parts(read_book(path, TOOLS), tmp_path / "y.opus", log=log)
    assert any("one piece, because this MP3 file is damaged" in line for line in log)
    assert abs(read_book(target, TOOLS).duration - 40) < 0.2


@pytest.mark.parametrize("kind", ["cbr", "bare", "vbr", "low", "junk", "lost", "two", "long", "short"])
def test_measuring_in_pieces(tmp_path, monkeypatch, kind):
    """The same as in one go, also for damaged files and wrong lengths."""
    monkeypatch.setattr(engine, "PIECE", 4)
    how = {"bare": ["-write_xing", 0], "vbr": ["-q:a", 5], "low": ["-ar", 22050]}.get(kind, [])
    path = mp3(tmp_path / "a.mp3", "-ar", 44100, *how, seconds=21.3)
    data = path.read_bytes()
    half = len(data) // 2
    path.write_bytes({"junk": data[:half] + random.Random(2).randbytes(5000) + data[half:],
                      "lost": data[:half] + data[half + 777:], "two": data + data}.get(kind, data))
    book = read_book(path, TOOLS)
    book.duration *= {"long": 1.6, "short": 0.6}.get(kind, 1)
    one, pieces = replace(book, measured={}), replace(book, measured={})
    whole = engine._measure(one, "", TOOLS)
    with ThreadPoolExecutor(4) as pool:
        engine._measure_in_pieces([pieces], TOOLS, pool)
    assert pieces.measured == ({} if kind in ("junk", "lost", "two", "long") else {"": whole})
    assert (whole[3] == EXACT) == (kind not in ("junk", "lost", "two"))


def test_measuring_can_be_stopped(tmp_path, monkeypatch):
    from threading import Event
    path, stop, run = mp3(tmp_path / "a.mp3", seconds=5), Event(), engine.subprocess.Popen
    stop.set()

    def slow(command, **more):
        return run(["ping", "-n", "30", "127.0.0.1"] if engine.os.name == "nt" else ["sleep", "30"], **more)
    monkeypatch.setattr(engine.subprocess, "Popen", slow)
    with pytest.raises(engine.Cancelled):
        engine._measure(engine.Book(path), "", TOOLS.until(stop))


def seconds_of(text):
    return sum(float(part) * 60 ** power for power, part in enumerate(reversed(text.split(":"))))


def cuts(log):
    return [line.partition(", joined at ")[2] for line in log if line.startswith("Encoding in ")]


def test_known_pauses_are_not_looked_for_again(tmp_path):
    for name in "12":
        mp3(tmp_path / f"{name}.mp3", "-ar", 44100, "-ac", 1, "-b:a", "48k", seconds=30)
    book, log, stages = join([read_book(tmp_path / f"{name}.mp3", TOOLS) for name in "12"], "each"), [], []
    known = [Pause(14, 14.6), Pause(17, 19), Pause(33, 34), Pause(45.5, 46.5), Pause(58, 59)]
    target = in_parts(book, tmp_path / "a.opus", log=log, debug=True, stage=stages.append, pauses=known)
    assert engine.SEARCHING not in stages and abs(read_book(target, TOOLS).duration - 60) < 0.2
    assert [int(seconds_of(place)) for place in cuts(log)[0].split(", ")] == [18, 33, 46]
    # Only for the cut without a pause nearby.
    stages.clear()
    in_parts(book, tmp_path / "b.opus", stage=stages.append, pauses=known[:3])
    assert engine.SEARCHING in stages


def test_pauses_with_the_exact_lengths():
    """The first file is a little shorter than it says, and the length of the second one was a wrong guess."""
    files = [Book(Path(f"{n}.mp3"), duration=length) for n, length in enumerate([10, 20, 10])]
    exact = [replace(file, measured={"start": start, "end": end}) for file, start, end in zip(files, (0, 995, 2495), (995, 2495, 3495))]
    book, measured = Book(Path("0.mp3"), files=files), Book(Path("0.mp3"), files=exact, sample_rate=100)
    found = engine._pauses_as_measured(book, measured, [Pause(5, 6), Pause(15, 16), Pause(35, 36)])
    assert found == [(5, 6), (pytest.approx(29.95), pytest.approx(30.95))]
    one = replace(book, files=[])
    assert engine._pauses_as_measured(one, one, [Pause(5, 6)]) == [(5, 6)]
