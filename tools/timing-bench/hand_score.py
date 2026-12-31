"""The word times of the app against marks that somebody made by hand in Audacity (a label file: start, end, word).

    python hand_score.py <clip name> [words]        runs/hand-main and runs/hand-branch against hand/<clip name>.txt

Only the start of a label counts. A ? before a word means that the marker was unsure. PAUSE and MUSIC say, per clip,
which words come after a pause and where music plays under the voice: they were read from the loudness of the clip.
"""
import json
import os
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path
from statistics import mean, median

BENCH = Path(os.environ.get("BENCH_HOME") or Path(__file__).resolve().parents[1])
# Per clip: the numbers of the words after a pause of at least 0.12 s, and the stretches with music under the voice.
PAUSE = {"saw1": [0, 3, 4, 6, 8, 9, 11, 12, 16, 18, 21, 22, 26, 27, 30, 40, 46, 49]}
MUSIC = {"saw1": [(10.0, 28.7)]}
MODELS = ("tiny.en", "base.en", "small.en", "medium", "large-v3-turbo", "large-v3", "parakeet-tdt-0.6b-v3")


def bare(word):
    return re.sub(r"[\W_]+", "", word.lower())


def marks(name):
    rows = [line.split(None, 2) for line in (BENCH / "hand" / f"{name}.txt").read_text("utf-8").splitlines() if line.strip()]
    return [{"time": float(start), "word": word.lstrip("?"), "unsure": word.startswith("?")} for start, _, word in rows]


def heard(side, model):
    folder = next(path for path in (BENCH / "runs" / f"hand-{side}").iterdir() if f"ggml-{model}-q" in path.name)
    return folder


def late(known, said):
    """{number of the mark: seconds that the app is late} for the marks whose word was heard."""
    one, two = [bare(mark["word"]) for mark in known], [bare(word) for _, word in said]
    found = {}
    for tag, a, b, c, d in SequenceMatcher(None, one, two, autojunk=False).get_opcodes():
        if tag == "equal" or tag == "replace" and b - a == d - c:
            for n in range(b - a):
                if abs(said[c + n][0] - known[a + n]["time"]) < 3:      # a word that is said again much later is another one
                    found[a + n] = said[c + n][0] - known[a + n]["time"]
    return found


def line(values):
    if not values:
        return "n= 0"
    size = [abs(value) for value in values]
    return (f"n={len(values):2d} mean {mean(values) * 1000:+5.0f} median {median(values) * 1000:+5.0f} "
            f"average distance {mean(size) * 1000:4.0f} ms, more than 100 ms off: {sum(s > 0.1 for s in size):2d}")


if __name__ == "__main__":
    name = sys.argv[1]
    known = marks(name)
    first = set(PAUSE[name])
    music = {n for n, mark in enumerate(known) if any(a <= mark["time"] < b for a, b in MUSIC[name])}
    groups = {"all": set(range(len(known))), "after a pause": first, "in speech": set(range(len(known))) - first,
              "under music": music, "no music": set(range(len(known))) - music,
              "after a pause, music": first & music, "after a pause, no music": first - music}
    table = {}
    for model in MODELS:
        for side in ("main", "branch"):
            try:
                folder = heard(side, model)
                said = [(time, word) for run in json.loads((folder / f"{name}.json").read_text("utf-8"))["runs"]
                        for time, word in run[2]]
            except (StopIteration, FileNotFoundError):
                continue
            table[model, side] = late(known, said)
    for label, numbers in groups.items():
        print(f"\n{label} ({len(numbers)} marks)")
        for (model, side), found in table.items():
            print(f"  {model:15s} {side:6s} " + line([found[n] for n in sorted(numbers) if n in found]))
        for side in ("main", "branch"):
            every = [found[n] for (model, s), found in table.items() if s == side for n in sorted(numbers) if n in found]
            print(f"  {'all models':15s} {side:6s} " + line(every))
    if "words" in sys.argv:
        print("\nper word: the mark, then for every model how late main and the branch are, in ms")
        print(" " * 31 + "  ".join(f"{model[:9]:>9s}" for model in MODELS))
        for n, mark in enumerate(known):
            cells = []
            for model in MODELS:
                a, b = table.get((model, "main"), {}).get(n), table.get((model, "branch"), {}).get(n)
                cells.append(f"{'' if a is None else round(a * 1000):>4}/{'' if b is None else round(b * 1000):<4}")
            flags = ("P" if n in first else " ") + ("M" if n in music else " ") + ("?" if mark["unsure"] else " ")
            print(f"{n:2d} {mark['time']:7.3f} {flags} {mark['word'][:12]:12s} " + "  ".join(cells))
