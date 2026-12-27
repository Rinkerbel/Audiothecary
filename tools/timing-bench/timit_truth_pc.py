"""Writes the true time of every word of the hand-labelled test books, beside the books that build_timit_pc.py made.

    python timit_truth_pc.py <folder of the unpacked timit.zip, with dr1-fvmh0 and so on> <folder with the books>

Only what Python brings. The pauses between the sentences are the same ones as in build_timit_pc.py, because both ask
the same chance for them.
"""
import json
import random
import sys
import wave
from pathlib import Path

RATE = 16000
CLOSURES = {"bcl", "dcl", "gcl", "pcl", "tcl", "kcl"}
SILENT = {"h#", "pau", "epi"}


def words_of(folder):
    chance, at, words = random.Random(folder.name), 0.5, []
    for sound in sorted(folder.glob("*.wav"), key=lambda path: path.name):
        with wave.open(str(sound)) as file:
            count = file.getnframes()
        phones = [(int(a), int(b), c) for a, b, c in (line.split() for line in sound.with_suffix(".phn").read_text().splitlines())]
        for line in sound.with_suffix(".wrd").read_text().splitlines():
            first, last, text = line.split()
            first, last = int(first), int(last)
            audible = first
            for a, b, name in phones:               # a word begins to sound after the closure of its first stop
                if a >= first and b <= last:
                    if name in CLOSURES or name in SILENT:
                        audible = b
                    else:
                        break
            before = next((c for a, b, c in phones if b == first), "h#")
            words.append({"word": text, "start": round(at + first / RATE, 4), "end": round(at + last / RATE, 4),
                          "audible": round(at + audible / RATE, 4), "heading": False, "first": before in SILENT})
        at += count / RATE + round(chance.uniform(0.35, 1.0) * RATE) / RATE
    return words, at


if __name__ == "__main__":
    source, target = Path(sys.argv[1]), Path(sys.argv[2])
    for folder in sorted((path for path in source.iterdir() if path.is_dir() and path.name.startswith("dr")),
                         key=lambda path: path.name):
        words, end = words_of(folder)
        truth = {"kind": "timit", "book": folder.name, "voice": folder.name, "words": words, "duration": round(end, 4)}
        (target / f"timit-{folder.name}.json").write_text(json.dumps(truth, ensure_ascii=False), "utf-8")
        print(f"timit-{folder.name}: {len(words)} words", flush=True)
