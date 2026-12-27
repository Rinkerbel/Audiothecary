"""Runs the speech models of the app on extra test books, with the app of main and with the app of the branch, and scores
both against the true word times.

    python extra_pc.py libri|music [<model key> ...]        without models: all seven

Needs BENCH_HOME (this folder, with the books in corpus-libri or corpus-music), BENCH_SPEECH (the app's folder with its
speech programs and models), BENCH_REPO (a copy of the app's code on the branch) and BENCH_REPO_MAIN (one on main).
What the speech programs wrote is kept, so the second app does not listen again, and starting again goes on where it
stopped. The scores are printed and kept in score-<libri or music>.txt.

BENCH_TAG=2 is for a later commit of the branch: its runs are kept as <kind>-branch2, and they are scored against main and
against the runs of the branch before it, into score-<kind>2.txt.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

HOME = Path(os.environ["BENCH_HOME"])
HERE = Path(__file__).resolve().parent
MODELS = ("large-v3-turbo-q5_0", "small-q5_1", "medium-q5_0", "large-v3-q5_0", "base-q5_1", "tiny-q5_1",
          "parakeet-tdt-0.6b-v3-q4_k")

if __name__ == "__main__":
    kind, models, tag = sys.argv[1], sys.argv[2:] or MODELS, os.environ.get("BENCH_TAG", "")
    books = sorted((HOME / f"corpus-{kind}").glob("*.wav"))
    assert books, f"no books in {HOME / f'corpus-{kind}'}"
    with open(HOME / f"log-{kind}.txt", "a", encoding="utf-8") as log:
        for model in models:
            for variant, repo in ((f"{kind}-main", os.environ["BENCH_REPO_MAIN"]), (f"{kind}-branch{tag}", os.environ["BENCH_REPO"])):
                began = time.monotonic()
                log.write(f"== {model} {variant} {time.strftime('%H:%M:%S')}\n")
                log.flush()
                done = subprocess.run([sys.executable, str(HERE / "bench_pc.py"), model, variant, *map(str, books)],
                                      env={**os.environ, "BENCH_REPO": repo, "BENCH_LANGUAGE": "en"}, stdout=log,
                                      stderr=subprocess.STDOUT)
                log.write(f"== ended with {done.returncode} after {time.monotonic() - began:.0f} s\n")
                log.flush()
                print(f"{model} {variant}: ended with {done.returncode} after {time.monotonic() - began:.0f} s", flush=True)
    text = ""
    for first in (f"{kind}-main", *([f"{kind}-branch"] if tag else [])):
        scored = subprocess.run([sys.executable, str(HERE / "compare.py"), first, f"{kind}-branch{tag}",
                                 f"corpus={HOME / f'corpus-{kind}'}", "worst=30" if first.endswith("main") else "worst=0"],
                                capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        text += f"== {first} against {kind}-branch{tag}\n{scored.stdout}{scored.stderr}\n"
    (HOME / f"score-{kind}{tag}.txt").write_text(text, "utf-8")
    print(text)
