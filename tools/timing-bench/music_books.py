"""Makes book openings with music from the made-up test books, so that the true time of every word stays known.

    python music_books.py           writes corpus-music/<book>-<kind>.wav and .json

Every opening is the first 75 seconds or so of a test book. The kinds:
    plain    no music, to compare with
    before   music alone, which fades out before the reader begins
    under    music alone, which goes on softly under the first 20 seconds of the reader and fades out there
    bed      soft music under everything, 18 dB below the voice
    loud     music under everything, 9 dB below the voice
The music is six recordings with a free licence from the examples of librosa, in music/. They are fetched if they are
not there. BENCH_HOME is the folder with corpus (without it, the folder above this one), BENCH_BOOKS=timit takes all
hand-labelled books and no others, and BENCH_TOOLS or BENCH_REPO says where an ffmpeg is, as for bench_pc.py.
"""
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
import wave
from pathlib import Path

BENCH = Path(os.environ.get("BENCH_HOME") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(BENCH / "pylibs"))
import numpy as np  # noqa: E402

CORPUS, OUT, MUSIC = BENCH / "corpus", BENCH / "corpus-music", BENCH / "music"
SOURCE = "https://raw.githubusercontent.com/librosa/data/main/audio/"
TRACKS = {"nutcracker": "Kevin_MacLeod_-_P_I_Tchaikovsky_Dance_of_the_Sugar_Plum_Fairy",
          "brahms": "Hungarian_Dance_number_5_-_Allegro_in_F_sharp_minor_(string_orchestra)",
          "vibeace": "Kevin_MacLeod_-_Vibe_Ace", "sweetwaltz": "147793__setuniman__sweet-waltz-0i-22mi",
          "pistachio": "442789__lena-orsa__happy-music-pistachio-ice-cream-ragtime",
          "choice": "admiralbob77_-_Choice_-_Drum-bass"}
BOOKS = ("lighthouse-libritts_r12", "bakery-ryan", "expedition-alba", "market-libritts_r233", "garden-libritts_r404",
         "detective-libritts_r58", "molen-nathalie", "veerboot-ronnie", "zaadje-pim", "uhrmacher-thorsten",
         "bergbahn-karlsson", "bibliothek-kerstin", "timit-dr1-fvmh0", "timit-dr2-marc0", "timit-dr3-falk0",
         "timit-dr4-maeb0")
KINDS = ("plain", "before", "under", "bed", "loud")
LENGTH, ALONE = 75, {"before": 12.0, "under": 6.0}


def read(path):
    with wave.open(str(path)) as file:
        assert file.getnchannels() == 1 and file.getsampwidth() == 2
        return file.getframerate(), np.frombuffer(file.readframes(file.getnframes()), "<i2").astype(np.float32) / 32768


def ffmpeg():
    if os.environ.get("BENCH_TOOLS"):
        return os.environ["BENCH_TOOLS"].split(";")[0]
    if os.environ.get("BENCH_REPO"):
        sys.path.insert(0, os.environ["BENCH_REPO"])
        from converter.audio import engine
        return engine.find_tools().ffmpeg
    return "ffmpeg"


def music(track, rate, seconds, skip):
    """That much of a track from a place in it, around again if it is shorter."""
    path = MUSIC / f"{track}.ogg"
    if not path.exists():
        MUSIC.mkdir(parents=True, exist_ok=True)
        ask = urllib.request.Request(SOURCE + urllib.parse.quote(TRACKS[track]) + ".hq.ogg", headers={"User-Agent": "python-urllib"})
        path.write_bytes(urllib.request.urlopen(ask, timeout=120).read())
    raw = subprocess.run([ffmpeg(), "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(rate),
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    sound = np.frombuffer(raw, "<f4")
    sound = np.roll(sound, -int(skip * rate) % len(sound))
    return np.resize(sound, int(seconds * rate)).copy()


def level(sound):
    return float(np.sqrt(np.mean(sound ** 2)) + 1e-9)


def ramp(count, first, last, rate, up=False):
    """1 before first seconds, 0 after last, or the other way around."""
    line = np.clip((np.arange(count) / rate - first) / max(1e-6, last - first), 0, 1)
    return line if up else 1 - line


def opening(name, kind, number):
    truth = json.loads((CORPUS / f"{name}.json").read_text("utf-8"))
    rate, voice = read(CORPUS / f"{name}.wav")
    words = truth["words"]
    # It ends in a pause between two words, so that no word is cut.
    last = next((n for n in range(1, len(words)) if words[n - 1]["end"] > LENGTH - 5
                 and words[n]["start"] - words[n - 1]["end"] > 0.25), len(words))
    end = words[last - 1]["end"] + 0.4 if last < len(words) else len(voice) / rate
    voice, words = voice[:int(end * rate)], words[:last]
    said = np.concatenate([voice[int(w["start"] * rate):int(w["end"] * rate)] for w in words])
    loud, shift, spans = level(said), 0.0, []
    track = list(TRACKS)[number % len(TRACKS)]
    if kind != "plain":
        shift = ALONE.get(kind, 0.0)
        count = len(voice) + int(shift * rate)
        sound = music(track, rate, count / rate, 7 * number)
        sound *= loud / level(sound)
        first = words[0]["start"] + shift
        if kind == "before":
            gain = 0.7 * ramp(count, first - 2.5, first - 0.5, rate)
            spans = [[0, first - 0.5, -3]]
        elif kind == "under":
            gain = (0.7 - 0.45 * ramp(count, first - 1.5, first - 0.2, rate, up=True)) * ramp(count, first + 14, first + 20, rate)
            spans = [[0, first + 20, -12]]
        else:
            decibels = -18 if kind == "bed" else -9
            gain = np.full(count, 10 ** (decibels / 20))
            spans = [[0, count / rate, decibels]]
        voice = np.concatenate([np.zeros(count - len(voice), np.float32), voice]) + sound * gain
    peak = float(np.abs(voice).max())
    voice = voice * min(1.0, 0.97 / peak)
    moved = []
    for word in words:
        word = dict(word)
        for key in ("start", "end", "audible"):
            if key in word:
                word[key] = round(word[key] + shift, 4)
        if "sounds" in word:
            word["sounds"] = [[s, round(a + shift, 4), round(b + shift, 4)] for s, a, b in word["sounds"]]
        moved.append(word)
    OUT.mkdir(exist_ok=True)
    with wave.open(str(OUT / f"{name}-{kind}.wav"), "wb") as file:
        file.setnchannels(1), file.setsampwidth(2), file.setframerate(rate)
        file.writeframes((voice * 32767).astype("<i2").tobytes())
    truth = {**{key: value for key, value in truth.items() if key not in ("words", "chapters")}, "source": truth["kind"],
             "kind": kind, "base": name, "track": track if kind != "plain" else None, "music": spans, "words": moved,
             "duration": len(voice) / rate}
    (OUT / f"{name}-{kind}.json").write_text(json.dumps(truth, ensure_ascii=False), "utf-8")
    return len(moved), len(voice) / rate


if __name__ == "__main__":
    total = 0
    if os.environ.get("BENCH_BOOKS") == "timit":
        BOOKS = sorted(path.stem for path in CORPUS.glob("timit-*.wav"))
    for number, name in enumerate(BOOKS):
        if not (CORPUS / f"{name}.wav").exists():
            print("missing", name)
            continue
        for kind in KINDS:
            count, seconds = opening(name, kind, number)
            total += seconds
        print(name, count, "words", round(seconds), "s", flush=True)
    print(round(total / 60), "minutes")
