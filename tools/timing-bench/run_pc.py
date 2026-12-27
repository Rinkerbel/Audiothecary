"""Runs the speech models of the app on the made-up test books, one after the other, and packs what they wrote.

    python run_pc.py            everything in PLAN that is not done yet
    python run_pc.py pack       only pack what is there

Needs BENCH_HOME (this folder, with the books in corpus), BENCH_REPO (a copy of the app's code) and BENCH_SPEECH (the app's
folder with its speech programs and models). Books that are not there are left out. Every run is kept, so starting again
goes on where it stopped.
"""
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path

HOME = Path(os.environ["BENCH_HOME"])
CORPUS = HOME / "corpus"
BOOKS = {"timit": sorted(CORPUS.glob("timit-*.wav")),
         "piper6": [CORPUS / f"{name}.wav" for name in ("lighthouse-libritts_r12", "bakery-ryan", "expedition-alba",
                                                        "market-libritts_r233", "garden-libritts_r404",
                                                        "detective-libritts_r58")],
         "nl": sorted(path for path in CORPUS.glob("*.wav") if path.name.split("-")[0] in ("molen", "veerboot", "zaadje")),
         "de": sorted(path for path in CORPUS.glob("*.wav") if path.name.split("-")[0] in ("uhrmacher", "bergbahn", "bibliothek"))}
LANGUAGE = {"timit": "en", "piper6": "en", "nl": "nl", "de": "de"}
# (model, books), the most wanted first.
PLAN = [("medium-q5_0", "timit"), ("large-v3-q5_0", "timit"), ("large-v3-turbo-q5_0", "timit"), ("small-q5_1", "timit"),
        ("parakeet-tdt-0.6b-v3-q4_k", "timit"), ("base-q5_1", "timit"), ("tiny-q5_1", "timit"),
        ("small-q5_1", "nl"), ("small-q5_1", "de"), ("large-v3-turbo-q5_0", "nl"), ("large-v3-turbo-q5_0", "de"),
        ("parakeet-tdt-0.6b-v3-q4_k", "nl"), ("parakeet-tdt-0.6b-v3-q4_k", "de"),
        ("medium-q5_0", "piper6"), ("large-v3-q5_0", "piper6"), ("large-v3-turbo-q5_0", "piper6"),
        ("medium-q5_0", "nl"), ("medium-q5_0", "de"), ("large-v3-q5_0", "nl"), ("large-v3-q5_0", "de"),
        ("base-q5_1", "nl"), ("base-q5_1", "de"), ("tiny-q5_1", "nl"), ("tiny-q5_1", "de"),
        ("small-q5_1", "piper6"), ("parakeet-tdt-0.6b-v3-q4_k", "piper6")]


def pack():
    """Everything but the sound, which the other side has already."""
    target = HOME / "results.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as file:
        for folder in ("cache", "runs"):
            for path in sorted((HOME / folder).rglob("*")):
                if path.is_file() and path.suffix != ".wav":
                    file.write(path, path.relative_to(HOME).as_posix())
        if (HOME / "log.txt").exists():
            file.write(HOME / "log.txt", "log.txt")
    return target


if __name__ == "__main__":
    if sys.argv[1:] != ["pack"]:
        with open(HOME / "log.txt", "a", encoding="utf-8") as log:
            for model, books in PLAN:
                if not BOOKS[books] or not all(path.exists() for path in BOOKS[books]):
                    continue                # these books are not on this computer
                began = time.monotonic()
                log.write(f"== {model}:{books} {time.strftime('%H:%M:%S')}\n")
                log.flush()
                done = subprocess.run([sys.executable, str(HOME / "bench_pc.py"), model, "gpu", *map(str, BOOKS[books])],
                                      env={**os.environ, "BENCH_LANGUAGE": LANGUAGE[books]}, stdout=log,
                                      stderr=subprocess.STDOUT)
                log.write(f"== ended with {done.returncode} after {time.monotonic() - began:.0f} s\n")
                log.flush()
                print(f"{model}:{books} ended with {done.returncode} after {time.monotonic() - began:.0f} s", flush=True)
    print(f"packed: {pack()}", flush=True)
