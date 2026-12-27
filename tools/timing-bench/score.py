"""How well the times of the words in a transcript fit the truth.

    python score.py <variant>[/<model folder>] [...]        a table for every run under runs/
"""
import json
import os
import re
import sys
from bisect import bisect_right
from difflib import SequenceMatcher
from pathlib import Path

BENCH = Path(os.environ.get("BENCH_HOME") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(BENCH / "pylibs"))
import numpy as np  # noqa: E402

LEAD, STAYS = 0.02, 1.5         # as transcript_bar._find_now: a word is marked 20 ms early, and for 1.5 s at most


def bare(word):
    return re.sub(r"[\W_]+", "", word.lower())


def pairs(truth, heard):
    """(number in truth, number in heard) for the words that are the same, or stand where one was misheard."""
    one, two = [bare(word["word"]) for word in truth], [bare(word) for _, word in heard]
    found = []
    for tag, a, b, c, d in SequenceMatcher(None, one, two, autojunk=False).get_opcodes():
        if tag == "equal" or tag == "replace" and b - a == d - c:
            found += [(a + n, c + n, tag == "equal") for n in range(b - a)]
    return found


def errors(truth, heard):
    """A row for every word of the truth that was heard: how late its time is in seconds, and what kind of word it is."""
    rows = []
    for t, h, same in pairs(truth, heard):
        word, before = truth[t], truth[t - 1] if t else None
        time = heard[h][0]
        start, audible = word["start"], word.get("audible", word["start"])
        gap = start - before["end"] if before else 9
        if "audible" not in word and gap <= 0.12:
            # A made-up book: its voice leaves a moment between two words that belongs to neither.
            start = before["end"]
        # Between the start of a closure and its release, nobody could say that it is wrong.
        late = time - audible if time > audible else min(0.0, time - start)
        rows.append({"late": late, "raw": time - start, "gap": gap, "first": gap > 0.12, "same": same, "t": t, "h": h,
                     "word": word["word"], "length": word["end"] - start})
    return rows


def wrong_share(truth, heard, step=0.01):
    """The share of the time in which somebody speaks a word while another word is marked, or none."""
    times = [time for time, _ in heard]
    partner = {t: h for t, h, _ in pairs(truth, heard)}
    wrong = total = 0
    for t, word in enumerate(truth):
        count = max(1, round((word["end"] - word["start"]) / step))
        for n in range(count):
            now = word["start"] + (n + 0.5) * (word["end"] - word["start"]) / count
            row = bisect_right(times, now + LEAD) - 1
            marked = row if row >= 0 and now - times[row] <= STAYS else None
            total += 1
            wrong += marked != partner.get(t, -1)
    return wrong / max(1, total)


def summary(rows):
    late = np.array([row["late"] for row in rows])
    if not len(late):
        return {}
    size = np.abs(late)
    return {"n": len(late), "median": float(np.median(late)), "mean": float(late.mean()), "mae": float(size.mean()),
            "p90": float(np.percentile(size, 90)), "p99": float(np.percentile(size, 99)),
            "in50": float((size <= 0.05).mean()), "over100": float((size > 0.1).mean()),
            "over200": float((size > 0.2).mean()), "over500": float((size > 0.5).mean()),
            "early100": float((late < -0.1).mean()), "late100": float((late > 0.1).mean())}


def load(folder, corpus=BENCH / "corpus"):
    """{book: (truth words, heard words)} of a run."""
    found = {}
    for path in sorted(Path(folder).glob("*.json")):
        truth = json.loads((corpus / path.name).read_text("utf-8"))
        heard = [(time, word) for run in json.loads(path.read_text("utf-8"))["runs"] for time, word in run[2]]
        found[path.stem] = truth, heard
    return found


def table(folder, kinds=("timit", "piper")):
    books = load(folder)
    lines = []
    for kind in kinds:
        rows, shares, missing, extra, total = [], [], 0, 0, 0
        for name, (truth, heard) in books.items():
            if truth["kind"] != kind:
                continue
            found = errors(truth["words"], heard)
            rows += found
            total += len(truth["words"])
            missing += len(truth["words"]) - len(found)
            extra += len(heard) - len(found)
            shares.append((wrong_share(truth["words"], heard), sum(w["end"] - w["start"] for w in truth["words"])))
        if not rows:
            continue
        share = sum(s * w for s, w in shares) / sum(w for _, w in shares)
        for label, some in (("all", rows), ("after a pause", [r for r in rows if r["first"]]),
                            ("in speech", [r for r in rows if not r["first"]])):
            s = summary(some)
            lines.append(f"  {kind:5} {label:13} n={s['n']:5d}  median {s['median'] * 1000:+5.0f}  mean {s['mean'] * 1000:+5.0f}  "
                         f"mae {s['mae'] * 1000:4.0f}  p90 {s['p90'] * 1000:4.0f}  p99 {s['p99'] * 1000:4.0f} ms  "
                         f"within 50: {s['in50']:4.0%}  >100: {s['over100']:5.1%} (early {s['early100']:4.1%}, late "
                         f"{s['late100']:4.1%})  >200: {s['over200']:5.1%}")
        lines.append(f"  {kind:5} wrong word marked {share:5.1%} of the time that somebody speaks; {missing} of {total} words "
                     f"missing, {extra} extra")
    return "\n".join(lines)


if __name__ == "__main__":
    for name in sys.argv[1:]:
        folders = [BENCH / "runs" / name] if "/" in name else sorted((BENCH / "runs" / name).iterdir())
        for folder in folders:
            print(f"{folder.parent.name}/{folder.name}")
            print(table(folder))
