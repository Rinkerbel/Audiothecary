"""Discontinuous transmission in books that are encoded in parts, and the very end of the sound."""

import json
import subprocess
from array import array
from concurrent.futures import ThreadPoolExecutor

import pytest

from converter.audio import engine
from converter.audio.engine import OpusSettings, convert, read_book
from test_engine import TOOLS, ffmpeg

# Three seconds of a changing sound, then two of silence.
PAUSES = ("aevalsrc=0.4*(0.6+0.4*sin(9*t))*sin(2*PI*180*t+2*sin(5*t))*lt(mod(t\\,5)\\,3):s=48000")
SECONDS = 62


@pytest.fixture(scope="module")
def pauses(tmp_path_factory):
    path = tmp_path_factory.mktemp("pauses") / "a.flac"
    ffmpeg("-f", "lavfi", "-t", SECONDS, "-i", PAUSES, path)
    return path


def packets(path):
    """When each packet starts, and its size."""
    said = subprocess.run([TOOLS.ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries",
                           "packet=pts_time,size", "-of", "json", path], capture_output=True, check=True)
    return [(float(p["pts_time"]), int(p["size"])) for p in json.loads(said.stdout)["packets"]]


def sound(path):
    return array("h", subprocess.run([TOOLS.ffmpeg, "-v", "error", "-i", path, "-map", "0:a:0", "-ac", "1",
                                      "-f", "s16le", "-"], capture_output=True, check=True).stdout)


def convert_in(parts, source, target, settings, log=None):
    with ThreadPoolExecutor(4) as pool:
        return convert(read_book(source, TOOLS), target, settings, TOOLS, parts=parts, pool=pool,
                       log=(log.append if log is not None else None), debug=True)


@pytest.mark.parametrize("ending, frame", [("m4b", 20), ("opus", 20), ("m4b", 60), ("opus", 60),
                                           ("opus", 2.5), ("opus", 5), ("m4b", 10), ("m4b", 40)])
def test_the_same_packets_as_in_one_piece(pauses, tmp_path, ending, frame):
    log, settings = [], OpusSettings(container=ending, dtx=True, frame_length=frame)
    one = convert_in(1, pauses, tmp_path / f"one.{ending}", settings)
    many = convert_in(4, pauses, tmp_path / f"many.{ending}", settings, log)
    assert "did not work" not in "".join(log)
    cuts = next(line for line in log if "joined at" in line).partition("joined at ")[2].split(", ")
    places = [sum(int(n) * 60 ** i for i, n in enumerate(reversed(cut.split(":")))) for cut in cuts]
    assert len(places) == 3 and all(place % 5 >= 2 for place in places)        # in the silence
    ours, usual = packets(many), packets(one)
    assert [place for place, _ in ours] == [place for place, _ in usual]
    tiny = [sum(size <= 3 for _, size in found) for found in (ours, usual)]
    assert tiny[1] > 0.2 * len(usual) and abs(tiny[0] - tiny[1]) < 0.05 * tiny[1]
    # Not further from the original than without parts, also right after the cuts.
    wanted, one, many = sound(pauses), sound(one), sound(many)
    assert len(one) == len(many) == len(wanted)

    def error(found, place):
        begin = place * 48000
        return sum(abs(a - b) for a, b in zip(found[begin:begin + 96000], wanted[begin:begin + 96000])) / 96000
    for place in places:
        for begin in (place, place + 2):
            assert error(many, begin) < 1.25 * error(one, begin) + 20


@pytest.mark.parametrize("length", [30, 30.005, 30.0125, 30.0195])
def test_the_end_is_cut_exactly(tmp_path, length):
    source = tmp_path / "a.flac"
    ffmpeg("-f", "lavfi", "-t", length, "-i", "sine=440:r=48000", source)
    wanted, target = round(length * 48000), tmp_path / "x.m4b"
    for parts in (1, 3):
        convert_in(parts, source, target, OpusSettings())
        assert abs(len(sound(target)) - wanted) <= 48           # the edit list counts in milliseconds
        # Also with other chapters, for which the packets are copied.
        book = read_book(source, TOOLS)
        book.set_chapters([(0, "One"), (10, "Two")])
        engine.update_tags(book, target, TOOLS)
        assert abs(len(sound(target)) - wanted) <= 48
        assert len(read_book(target, TOOLS).chapters) == 2
