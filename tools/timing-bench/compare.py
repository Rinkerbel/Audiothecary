"""The whole way through the app, for the app of today and the branch side by side.

    python compare.py <variant of today> <variant of the branch> [lead=0.02] [corpus=<folder with the truth>]
                      [brief=1] [worst=<how many of the largest errors of the branch to list>]
"""
import sys
from pathlib import Path

import score
from score import BENCH, errors, load, summary, wrong_share

if __name__ == "__main__":
    options = dict(flag.split("=") for flag in sys.argv[3:])
    score.LEAD = float(options.get("lead", score.LEAD))
    corpus = Path(options.get("corpus", BENCH / "corpus"))
    total, marked = {}, {}
    for folder in sorted((BENCH / "runs" / sys.argv[2]).iterdir()):
        for variant in sys.argv[1:3]:
            if not (BENCH / "runs" / variant / folder.name).exists():
                continue
            books = load(BENCH / "runs" / variant / folder.name, corpus)
            if variant == sys.argv[1]:          # only the books that the branch did too
                books = {name: book for name, book in books.items() if (folder / f"{name}.json").exists()}
            for kind in sorted({truth["kind"] for truth, _ in books.values()}):
                rows, shares, words = [], [], 0
                for truth, heard in books.values():
                    if truth["kind"] == kind:
                        found = errors(truth["words"], heard)
                        for row in found:
                            row["book"], row["model"], row["at"] = truth.get("book") or "", folder.name[5:], truth["words"][row["t"]]["start"]
                        rows += found
                        words += len(truth["words"])
                        shares.append((wrong_share(truth["words"], heard), sum(w["end"] - w["start"] for w in truth["words"])))
                share = sum(s * w for s, w in shares) / sum(w for _, w in shares)
                marked.setdefault(variant, []).extend(shares)
                parts = []
                for label, some in (("all", rows), ("pause", [r for r in rows if r["first"]]), ("speech", [r for r in rows if not r["first"]])):
                    s = summary(some)
                    parts.append(f"{label} n={s['n']:4d} mean {s['mean'] * 1000:+4.0f} mae {s['mae'] * 1000:3.0f} >100 {s['over100']:5.1%} >200 {s['over200']:4.1%}")
                    total.setdefault((variant, label), []).extend(some)
                if "brief" not in options:
                    print(f"{folder.name[5:]:34} {kind:5} {variant:10} wrong word marked {share:5.1%} | " + " | ".join(parts))
    for (variant, label), some in total.items():
        s = summary(some)
        print(f"everything {variant:10} {label:6} n={s['n']} mean {s['mean'] * 1000:+4.0f} median {s['median'] * 1000:+4.0f} "
              f"mae {s['mae'] * 1000:3.0f} >100 {s['over100']:5.1%} >200 {s['over200']:4.1%} >500 {s['over500']:5.2%}")
    for variant, shares in marked.items():
        print(f"everything {variant:10} wrong word marked {sum(s * w for s, w in shares) / sum(w for _, w in shares):5.1%}")
    for row in sorted(total.get((sys.argv[2], "all"), []), key=lambda row: -abs(row["late"]))[:int(options.get("worst", 0))]:
        print(f"worst {row['model']:34} {row['book']:24} at {row['at']:7.2f} s {row['late'] * 1000:+6.0f} ms  "
              f"{row['word']!r}{'' if row['same'] else ' (heard as another word)'}{' after a pause' if row['first'] else ''}")
