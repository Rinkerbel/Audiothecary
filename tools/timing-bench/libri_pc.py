"""Makes test books from LibriVox readings of which a program found the time of every word: the dev-clean part of
LibriSpeech with the alignments of the Montreal Forced Aligner, as the dataset gilkeyio/librispeech-alignments has them.

    python libri_pc.py fetch        downloads that part, about 365 MB, into BENCH_HOME/libri-dl
    python libri_pc.py build        writes BENCH_HOME/corpus-libri/libri-<reader>.wav and .json: about 150 seconds of one
                                    chapter for each of 20 readers, 10 women and 10 men

Needs BENCH_HOME, and for build pyarrow (in BENCH_HOME/pylibs or installed) and an ffmpeg: BENCH_TOOLS as for bench_pc.py,
or BENCH_REPO with the app's own.
"""
import json
import os
import subprocess
import sys
import urllib.request
import wave
from array import array
from pathlib import Path

BENCH = Path(os.environ.get("BENCH_HOME") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(BENCH / "pylibs"))
DOWNLOADS, OUT = BENCH / "libri-dl", BENCH / "corpus-libri"
SITE, DATASET = "https://huggingface.co", "gilkeyio/librispeech-alignments"
RATE, LENGTH, READERS = 16000, 150, 10          # seconds of a book, and readers of each sex


def ask(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "python-urllib"}), timeout=60)


def fetch():
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    listed = json.load(ask(f"{SITE}/api/datasets/{DATASET}/tree/main/data"))
    wanted = [entry for entry in listed if "dev_clean" in entry["path"] and entry["path"].endswith(".parquet")]
    assert wanted, [entry["path"] for entry in listed][:20]
    for entry in wanted:
        target = DOWNLOADS / Path(entry["path"]).name
        if target.exists() and target.stat().st_size == entry["size"]:
            print(f"{target.name}: already here", flush=True)
            continue
        part = target.with_suffix(".part")
        with ask(f"{SITE}/datasets/{DATASET}/resolve/main/{entry['path']}") as source, open(part, "wb") as file:
            while piece := source.read(1 << 20):
                file.write(piece)
        assert part.stat().st_size == entry["size"], (part.stat().st_size, entry["size"])
        part.replace(target)
        print(f"{target.name}: {entry['size'] / 1e6:.0f} MB", flush=True)


def ffmpeg():
    if os.environ.get("BENCH_TOOLS"):
        return os.environ["BENCH_TOOLS"].split(";")[0]
    sys.path.insert(0, os.environ["BENCH_REPO"])
    from converter.audio import engine
    return engine.find_tools().ffmpeg


def samples_of(sound, program):
    """The samples of one sentence as it is in the dataset: a whole sound file."""
    raw = subprocess.run([program, "-v", "error", "-i", "pipe:0", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"],
                         input=sound, capture_output=True, check=True).stdout
    return array("h", raw)


def build():
    import pyarrow.parquet as parquet
    files = sorted(DOWNLOADS.glob("*.parquet"))
    assert files, f"nothing in {DOWNLOADS}: run fetch first"
    # First only what is said, to choose. The sound of what is chosen comes after it.
    rows = []
    for number, path in enumerate(files):
        table = parquet.read_table(path, columns=["id", "sex", "transcript", "words"])
        rows += [{**row, "file": number} for row in table.to_pylist()]
    chapters = {}
    for row in rows:
        reader, chapter, sentence = row["id"].split("-")
        chapters.setdefault((reader, chapter), []).append((int(sentence), row))
    chosen, sexes = {}, {}
    for (reader, chapter), sentences in sorted(chapters.items(), key=lambda item: (int(item[0][0]), int(item[0][1]))):
        sentences.sort(key=lambda item: item[0])
        # Only sentences that follow each other, from the first one of the chapter that is there.
        run = [sentences[0]]
        for one in sentences[1:]:
            if one[0] != run[-1][0] + 1:
                break
            run.append(one)
        length = sum(row["words"][-1]["end"] for _, row in run if row["words"])
        if length > chosen.get(reader, (0, None))[0]:
            chosen[reader] = length, run
            sexes[reader] = run[0][1]["sex"]
    readers = []
    for sex in ("F", "M"):
        readers += [reader for reader in sorted(chosen, key=int) if sexes[reader] == sex and chosen[reader][0] >= 100][:READERS]
    wanted = {}
    for reader in readers:
        total = 0
        for _, row in chosen[reader][1]:
            if total >= LENGTH:
                break
            wanted[row["id"]] = row
            total += row["words"][-1]["end"] + 0.4 if row["words"] else 0
    sounds = {}
    for path in files:
        table = parquet.ParquetFile(path)
        for batch in table.iter_batches(batch_size=32, columns=["id", "audio"]):
            for row in batch.to_pylist():
                if row["id"] in wanted:
                    sounds[row["id"]] = row["audio"]["bytes"]
    program = ffmpeg()
    OUT.mkdir(parents=True, exist_ok=True)
    for reader in readers:
        samples, words, chapter = array("h"), [], None
        for name, row in wanted.items():
            if name.split("-")[0] != reader:
                continue
            chapter = name.split("-")[1]
            at = len(samples) / RATE
            texts = row["transcript"].split()
            same = len(texts) == len(row["words"])
            for place, word in enumerate(row["words"]):
                text = texts[place] if same else word["word"]
                if word["end"] > word["start"] and "<" not in text:
                    words.append({"word": text.lower(), "start": round(at + word["start"], 4), "end": round(at + word["end"], 4)})
            samples += samples_of(sounds[name], program)
        with wave.open(str(OUT / f"libri-{reader}.wav"), "wb") as file:
            file.setparams((1, 2, RATE, 0, "NONE", ""))
            file.writeframes(samples.tobytes())
        truth = {"kind": "libri", "book": f"{reader}-{chapter}", "voice": reader, "sex": sexes[reader], "words": words,
                 "duration": round(len(samples) / RATE, 4)}
        (OUT / f"libri-{reader}.json").write_text(json.dumps(truth, ensure_ascii=False), "utf-8")
        print(f"libri-{reader} ({sexes[reader]}): {len(samples) / RATE:.0f} s, {len(words)} words", flush=True)


if __name__ == "__main__":
    {"fetch": fetch, "build": build}[sys.argv[1]]()
