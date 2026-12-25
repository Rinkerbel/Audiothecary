"""AAC as the encoder instead of Opus."""

import shutil
import subprocess
from array import array
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from PySide6.QtCore import QSettings

from test_app import drop, finish, window  # noqa: F401
from test_engine import SPEECH, TOOLS, cover, digest, ffmpeg, m4b, make_source  # noqa: F401
from converter.audio import engine, joining
from converter.audio.engine import (
    AacSettings, OpusSettings, compare, convert, find_books, plan_targets, read_book, update_tags)
from converter.books import settings
from converter.books.book_list import ListStore
from converter.window import app
from converter.window.dialogs import EncoderDialog

RISING = "aevalsrc=0.4*sin(2*PI*(200*t+8*t*t)):s={rate}"


def sound(path, rate):
    raw = subprocess.run([TOOLS.ffmpeg, "-v", "error", "-i", path, "-ac", "1", "-ar", str(rate),
                          "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return array("h", raw)


def in_parts(book, target, settings=AacSettings(), parts=5):
    log = []
    convert(book, target, settings, TOOLS, parts=parts, pool=ThreadPoolExecutor(4), log=log.append)
    assert any(line.startswith("Encoding in ") and "parts" in line for line in log)
    assert not any("did not work" in line for line in log), log
    return target


def assert_same(one, two, rate, most=0.02):
    """No packet is missing, doubled or out of place, which would show at once in a rising tone."""
    assert len(one) == len(two)
    step = rate // 20
    for start in range(0, len(one) - step, step):
        a, b = one[start:start + step], two[start:start + step]
        assert sum((x - y) ** 2 for x, y in zip(a, b)) < most * sum(x * x for x in a), f"at {start / rate} s"


@pytest.mark.parametrize("name, codec, rate, new", [
    ("a.m4b", "aac", 44100, 44100), ("a.flac", "flac", 48000, 48000), ("a.mp3", "libmp3lame", 22050, 22050),
    ("a.flac", "flac", 88200, 48000), ("a.flac", "flac", 37800, 44100), ("a.opus", "libopus", 48000, 48000),
    ("a.flac", "flac", 11025, 11025)])
def test_parts_sound_like_one_piece(tmp_path, name, codec, rate, new):
    source = make_source(tmp_path, name, [20, 39.7123], codec, RISING.format(rate=rate))
    book = read_book(source, TOOLS)
    whole = convert(book, tmp_path / "whole.m4b", AacSettings(), TOOLS)
    parts = in_parts(book, tmp_path / "parts.m4b")
    results = [read_book(path, TOOLS) for path in (whole, parts)]
    assert [(r.codec, r.sample_rate, r.channels, r.made_here) for r in results] == [("aac", new, 1, True)] * 2
    assert abs(results[0].duration - results[1].duration) < 0.03
    one, two = sound(whole, new), sound(parts, new)
    # After a jump in an Opus file, the silent rest of its last packet is played too.
    most = new / (50 if codec == "libopus" else 1000) + 1
    assert abs(len(one) - len(two)) <= most
    size = min(len(one), len(two))
    assert_same(one[:size], two[:size], new)
    original = sound(source, new)
    size = min(size, len(original))
    assert abs(len(original) - len(two)) <= most
    assert_same(original[:size], two[:size], new, 0.05)


def share_above(path, frequency):
    """How much of the sound is above this frequency. A sample rate of twice that has only what is below."""
    all_of_it, below = (sum(x * x for x in values) / len(values)
                        for values in (sound(path, 44100), sound(path, 2 * frequency)))
    return 1 - below / all_of_it


def test_maximum_bandwidth(tmp_path):
    assert "-cutoff" not in AacSettings().ffmpeg_args()
    assert AacSettings(48, 8000).ffmpeg_args()[-2:] == ["-cutoff", "8000"]
    assert AacSettings(48).summary() == "AAC in .m4b, 48 kbps"
    assert AacSettings(48, 10000).summary() == "AAC in .m4b, 48 kbps, up to 10 kHz"
    source = make_source(tmp_path, "a.flac", [20, 39.7123], "flac", "anoisesrc=r=44100:a=0.3:seed=1")
    book = read_book(source, TOOLS)
    usual = in_parts(book, tmp_path / "usual.m4b", AacSettings(128))
    parts = in_parts(book, tmp_path / "parts.m4b", AacSettings(128, 8000))
    whole = convert(book, tmp_path / "whole.m4b", AacSettings(128, 8000), TOOLS)
    assert share_above(usual, 10000) > 0.3
    assert share_above(parts, 10000) < 0.02 and share_above(whole, 10000) < 0.02
    assert_same(sound(whole, 44100), sound(parts, 44100), 44100, most=0.1)
    # More than the sample rate can have does no harm.
    low = read_book(make_source(tmp_path, "low.flac", [5], "flac", "anoisesrc=r=11025:a=0.3"), TOOLS)
    assert read_book(convert(low, tmp_path / "low.m4b", AacSettings(48, 16000), TOOLS), TOOLS).sample_rate == 11025


def test_stereo_mono_and_more_channels(tmp_path):
    for layout, count in (("mono", 1), ("stereo", 2), ("5.1", 2)):
        source = tmp_path / f"{count}{layout}.flac"
        ffmpeg("-f", "lavfi", "-t", 5, "-i", f"anoisesrc=a=0.1:r=44100,aformat=channel_layouts={layout}", source)
        assert read_book(convert(read_book(source, TOOLS), tmp_path / "x.m4b", AacSettings(), TOOLS),
                         TOOLS).channels == count


@pytest.mark.parametrize("rates", [(44100, 44100, 44100), (44100, 22050, 48000)])
def test_joined_books(tmp_path, rates):
    files = []
    for number, rate in enumerate(rates):
        path = tmp_path / f"{number + 1}.{'mp3' if number == 1 else 'flac'}"
        ffmpeg("-f", "lavfi", "-t", 21.3 + number / 7, "-i", RISING.format(rate=rate), path)
        files.append(read_book(path, TOOLS))
    book = joining.join(files, "files")
    whole = convert(book, tmp_path / "whole.m4b", AacSettings(), TOOLS)
    parts = in_parts(book, tmp_path / "parts.m4b")
    result = read_book(parts, TOOLS)
    assert result.sample_rate == (44100 if len(set(rates)) == 1 else 48000) and len(result.chapters) == 3
    assert abs(result.duration - sum(21.3 + n / 7 for n in range(3))) < 0.1
    one, two = sound(whole, result.sample_rate), sound(parts, result.sample_rate)
    size = min(len(one), len(two))
    assert abs(len(one) - len(two)) <= result.sample_rate / 1000 + 1
    assert_same(one[:size], two[:size], result.sample_rate)


@pytest.mark.parametrize("parts", [1, 5])
def test_long_chapters(tmp_path, cover, parts):  # noqa: F811
    source = make_source(tmp_path, "a.m4b", [3700, 3200.5, 600], "aac", "sine=440:r=8000", ("-b:a", "16k"))
    book = read_book(source, TOOLS)
    target = tmp_path / "x.m4b"
    in_parts(book, target) if parts > 1 else convert(book, target, AacSettings(bitrate=16), TOOLS)
    assert [round(start, 2) for start, _ in read_book(target, TOOLS).chapters] == [0, 3700, 6900.5]


def test_tags_chapters_cover_and_language_later(m4b, tmp_path):  # noqa: F811
    book = read_book(m4b, TOOLS)
    target = in_parts(book, tmp_path / "x.m4b", parts=2)
    before = sound(target, 44100)
    book.set("title", "Better")
    book.set("LANGUAGE", "German")
    book.set_cover(b"")
    book.set_chapters([(0, "One"), (1.5, "Two")])
    assert engine.needs_update(book, target, TOOLS)
    update_tags(book, target, TOOLS)
    assert not compare(book, target, TOOLS) and not engine.needs_update(book, target, TOOLS)
    result = read_book(target, TOOLS)
    assert (result.title, result.track_language, result.has_cover) == ("Better", "deu", False)
    assert result.made_here and sound(target, 44100) == before
    # And as a book of its own.
    result.set("title", "Best")
    result.set_chapters([(0, "Start"), (1, "Middle"), (2, "End")])
    engine.save_tags(result, TOOLS)
    again = read_book(target, TOOLS)
    assert again.title == "Best" and len(again.chapters) == 3 and again.made_here
    assert sound(target, 44100) == before


@pytest.mark.parametrize("name, rate", [("mono", 44100), ("stereo", 44100), ("mono", 22050)])
@pytest.mark.parametrize("bitrate", [48, 64, 96, 128])
def test_estimated_size(tmp_path, name, rate, bitrate):
    source = make_source(tmp_path, "a.flac", [60], "flac",
                         SPEECH.replace("0.4*(random(0)-0.5))", "0.4*(random(0)-0.5))+0.02*(random(1)-0.5)"),
                         ("-ac", 2 if name == "stereo" else 1, "-ar", rate))
    book, settings = read_book(source, TOOLS), AacSettings(bitrate=bitrate)
    size = convert(book, tmp_path / "x.m4b", settings, TOOLS).stat().st_size
    share = size / settings.estimate(book.duration, 0, book.sample_rate, book.channels)
    print(f"{name} {rate} {bitrate}: {share:.3f}")
    assert 0.9 < share < 1.06


def test_an_aac_original_is_not_converted_already(m4b, tmp_path):  # noqa: F811
    aac, opus = AacSettings(), OpusSettings()
    original = read_book(m4b, TOOLS)
    mine = read_book(convert(original, tmp_path / "out" / "a.m4b", aac, TOOLS), TOOLS)
    other = read_book(convert(original, tmp_path / "out" / "b.m4b", opus, TOOLS), TOOLS)
    assert [engine.is_converted(book, aac) for book in (original, mine, other)] == [False, True, False]
    assert [engine.is_converted(book, opus) for book in (original, mine, other)] == [False, False, True]
    # The edits of an original do not make it one of ours.
    original.set("title", "Better")
    engine.save_tags(original, TOOLS)
    assert not read_book(m4b, TOOLS).made_here


def test_an_original_in_the_output_folder_stays(m4b, tmp_path):  # noqa: F811
    folder = tmp_path / "out"
    folder.mkdir()
    ffmpeg("-i", m4b, "-c:a", "flac", tmp_path / "a.flac")
    book = read_book(tmp_path / "a.flac", TOOLS)
    foreign = folder / "a.m4b"
    shutil.copy(m4b, foreign)
    before = digest(foreign)
    for settings in (AacSettings(), OpusSettings()):
        with pytest.raises(engine.ConversionError, match="did not make it"):
            convert(book, foreign, settings, TOOLS)
    with pytest.raises(engine.ConversionError, match="not made by this app"):
        update_tags(book, foreign, TOOLS)
    with pytest.raises(engine.ConversionError, match="would replace the original"):
        convert(read_book(m4b, TOOLS), m4b, AacSettings(), TOOLS)
    assert digest(foreign) == before and sorted(p.name for p in folder.iterdir()) == ["a.m4b"]
    foreign.unlink()
    convert(book, foreign, OpusSettings(), TOOLS)
    convert(book, foreign, AacSettings(), TOOLS)        # one that this app made may be replaced
    assert read_book(foreign, TOOLS).codec == "aac"


def test_names_next_to_the_originals(m4b, tmp_path):  # noqa: F811
    folder = tmp_path / "books"
    folder.mkdir()
    shutil.copy(m4b, folder / "a.m4b")
    book = read_book(folder / "a.m4b", TOOLS)
    [target] = plan_targets([book], "", AacSettings(), engine.NEXT_TO)
    assert target.name == "a (Audiothecary).m4b"
    convert(book, target, AacSettings(), TOOLS)
    assert [path.name for path, _ in find_books([folder])] == ["a.m4b"]
    # Until version 1.6 it was called this. An original that only has such a name is still found.
    old = target.rename(folder / "a (AAC).m4b")
    assert [path.name for path, _ in find_books([folder])] == ["a.m4b"]
    shutil.copy(m4b, old)
    assert [path.name for path, _ in find_books([folder])] == ["a (AAC).m4b", "a.m4b"]


def test_replacing(m4b, tmp_path):  # noqa: F811
    aac, book = AacSettings(), read_book(m4b, TOOLS)
    [target] = plan_targets([book], "", aac, engine.REPLACE)
    assert target == m4b
    new, gone = engine.unfinished(target), []
    convert(book, new, aac, TOOLS)
    engine.replace_original([m4b], new, target, lambda path: gone.append(path) or path.unlink() or True)
    assert gone == [m4b] and engine.is_converted(read_book(m4b, TOOLS), aac)
    convert(book, new, aac, TOOLS)
    with pytest.raises(engine.ConversionError, match=r"\(Audiothecary\)\.m4b"):
        engine.replace_original([m4b], new, target, lambda path: False)


def test_the_list_remembers_who_made_a_file(m4b, tmp_path):  # noqa: F811
    mine = read_book(convert(read_book(m4b, TOOLS), tmp_path / "x.m4b", AacSettings(), TOOLS), TOOLS)
    store = ListStore(tmp_path / "data")
    store.save([mine, read_book(m4b, TOOLS)])
    assert [book.made_here for book in store.load()[0]] == [True, False]
    # A list from before there was AAC.
    store.file.write_text(store.file.read_text(encoding="utf-8").replace('"made_here"', '"x"'), encoding="utf-8")
    books, bad = store.load()
    assert len(books) == 2 and not bad and not books[0].made_here


def test_the_log_says_what_is_made(m4b, tmp_path):  # noqa: F811
    log = []
    convert(replace(read_book(m4b, TOOLS)), tmp_path / "x.m4b", AacSettings(bitrate=48), TOOLS, log=log.append)
    assert "Output: AAC in .m4b, 48 kbps" in log
    assert MP4(tmp_path / "x.m4b").tags["\xa9too"] == [engine.MAKER]


@pytest.mark.parametrize("wanted", [OpusSettings("m4b"), OpusSettings("opus"), AacSettings()])
def test_a_book_made_before_the_new_name(m4b, tmp_path, wanted):  # noqa: F811
    made = convert(read_book(m4b, TOOLS), tmp_path / f"x.{wanted.container}", wanted, TOOLS)
    now = read_book(made, TOOLS)
    opus = wanted.container == "opus"
    file = OggOpus(made) if opus else MP4(made)
    file["encoder" if opus else "\xa9too"] = ["Voice Audiobook Converter"]
    file.save()
    before = read_book(made, TOOLS)
    assert now.made_here and before.made_here and before.file_tags == now.file_tags


# ---------------------------------------------------------------- the window

def test_both_encoders_keep_their_settings(window):  # noqa: F811
    dialog = EncoderDialog(OpusSettings(bitrate=24, mode="music"), other=AacSettings(96))
    assert dialog.settings() == OpusSettings(bitrate=24, mode="music") and dialog.aac() == AacSettings(96)
    assert dialog.aac_options.isHidden() and not dialog.opus_options.isHidden()
    dialog.encoder.setCurrentIndex(1)
    assert dialog.settings() == AacSettings(96) and dialog.aac_bitrates[96].isChecked()
    assert dialog.opus_options.isHidden() and not dialog.aac_options.isHidden()
    dialog.aac_bitrates[48].click()
    assert dialog.settings() == AacSettings(48) and dialog.restore.isEnabled()
    dialog.cutoff.setCurrentIndex(dialog.cutoff.findData(10000))
    assert dialog.settings() == AacSettings(48, 10000) and dialog.cutoff.currentText() == "10 kHz"
    dialog.restore.click()
    assert dialog.cutoff.currentText() == "Automatic"
    assert dialog.settings() == AacSettings() and not dialog.restore.isEnabled()
    assert dialog.opus() == OpusSettings(bitrate=24, mode="music")


def test_saved_encoder(tmp_path):
    store = QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat)
    assert settings.load_encoders(store) == (OpusSettings(), AacSettings())
    store.setValue("Opus/bitrate", 48)          # all that an older version saved
    assert settings.load_encoders(store) == (OpusSettings(bitrate=48), AacSettings())
    settings.save_encoders(store, AacSettings(80), OpusSettings(bitrate=24), AacSettings(80))
    assert settings.load_encoders(store) == (AacSettings(80), OpusSettings(bitrate=24))
    settings.save_encoders(store, AacSettings(48, 12000), OpusSettings(), AacSettings(48, 12000))
    assert settings.load_encoders(store)[0] == AacSettings(48, 12000)
    store.setValue("AAC/cutoff", "11000")
    assert settings.load_encoders(store)[0] == AacSettings(48)
    for text in ("", "many", "7", "9999"):
        store.setValue("AAC/bitrate", text)
        assert settings.load_encoders(store)[0] == AacSettings()


def test_converting_with_aac(window, m4b, monkeypatch):  # noqa: F811
    drop(window, m4b)
    monkeypatch.setattr(EncoderDialog, "exec", lambda dialog: (
        dialog.encoder.setCurrentIndex(1), dialog.aac_bitrate.setValue(48)) and True)
    window.save_to(engine.NEXT_TO)
    window.encoder_button.click()
    assert window.settings == AacSettings(48) and "AAC in .m4b, 48 kbps" in window.summary.text()
    assert window.about_place.text() == "The new files get (Audiothecary) in their names."
    [row] = window.rows
    assert row.status == "Ready" and window._made_with(None)[1] == {"bitrate": 48, "cutoff": 0}
    window.start_button.click()
    assert finish(window) == ["Done"]
    made = m4b.with_name(f"{m4b.stem} (Audiothecary).m4b")
    assert read_book(made, TOOLS).made_here
    # The name no longer says the codec, so as in the output folder, the book is converted already.
    window.settings = OpusSettings()
    window._refresh()
    assert row.status == "Done" and window.places[row].target == made


def test_replacing_with_aac_in_the_window(window, m4b, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app.MessageBox, "question", lambda *_: app.MessageBox.Yes)
    gone = []
    monkeypatch.setattr(window, "_trash", lambda path: gone.append(path) or path.unlink() or True)
    window.settings = AacSettings()
    drop(window, m4b)
    window.save_to(engine.REPLACE)
    [row] = window.rows
    assert row.status == "Ready"        # it is AAC, but not made here
    window.start_button.click()
    assert finish(window) == ["Done"] and gone == [m4b] and row.book.made_here
    window._clear()
    drop(window, m4b)
    [row] = window.rows
    assert (row.status, row.detail) == ("Already converted", "This file is AAC already.")
    window.start_button.click()
    finish(window)
    assert len(gone) == 1
