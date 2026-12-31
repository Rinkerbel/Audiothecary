"""Runs the speech models of the app on a clip that somebody marked by hand, with the app of main and with the app of the
branch, and scores both against the marks.

    python hand_pc.py <name> [<model key> ...]      without models: all seven

The clip is hand/<name>.wav in BENCH_HOME and its marks hand/<name>.txt: a label file of Audacity, or lines of start, end
and word with spaces between them. Needs BENCH_HOME, BENCH_SPEECH, BENCH_REPO (a copy of the app's code on the branch) and
BENCH_REPO_MAIN (one on main), as extra_pc.py. What the speech programs wrote is kept. The scores are printed and kept in
score-hand-<name>.txt.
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
    name, models = sys.argv[1], sys.argv[2:] or MODELS
    clip = HOME / "hand" / f"{name}.wav"
    assert clip.is_file() and clip.with_suffix(".txt").is_file(), f"{clip} and its .txt have to be there"
    with open(HOME / "log-hand.txt", "a", encoding="utf-8") as log:
        for model in models:
            for variant, repo in (("hand-main", os.environ["BENCH_REPO_MAIN"]), ("hand-branch", os.environ["BENCH_REPO"])):
                began = time.monotonic()
                log.write(f"== {model} {variant} {time.strftime('%H:%M:%S')}\n")
                log.flush()
                done = subprocess.run([sys.executable, str(HERE / "bench_pc.py"), model, variant, str(clip)],
                                      env={**os.environ, "BENCH_REPO": repo, "BENCH_LANGUAGE": "en"}, stdout=log,
                                      stderr=subprocess.STDOUT)
                log.write(f"== ended with {done.returncode} after {time.monotonic() - began:.0f} s\n")
                log.flush()
                print(f"{model} {variant}: ended with {done.returncode} after {time.monotonic() - began:.0f} s", flush=True)
    scored = subprocess.run([sys.executable, str(HERE / "hand_score.py"), name, "words"], capture_output=True, text=True,
                            encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    (HOME / f"score-hand-{name}.txt").write_text(scored.stdout + scored.stderr, "utf-8")
    print(scored.stdout + scored.stderr)
