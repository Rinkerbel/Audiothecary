"""Makes the hand-labelled test books from the TIMIT sample that comes with NLTK: for every speaker one book of ten
sentences with a pause between them, as a reader leaves them. Only what Python brings, so nothing has to be installed.

    python build_timit_pc.py <folder of the unpacked timit.zip, with dr1-fvmh0 and so on> <folder for the books>

The books must be as long as those that were made before, because the times of their words are kept elsewhere. It says so
if one is not.
"""
import math
import random
import sys
import wave
from array import array
from pathlib import Path

RATE = 16000
SAMPLES = {"timit-dr1-fvmh0": 577164, "timit-dr1-mcpm0": 563849, "timit-dr2-faem0": 612727, "timit-dr2-marc0": 522469,
           "timit-dr3-falk0": 614972, "timit-dr3-madc0": 624918, "timit-dr4-falr0": 577026, "timit-dr4-maeb0": 584830,
           "timit-dr5-ftlg0": 631898, "timit-dr5-mbgt0": 613339, "timit-dr6-fapb0": 730914, "timit-dr6-mbma1": 650881,
           "timit-dr7-fblv0": 647334, "timit-dr7-madd0": 598611, "timit-dr8-fbcg1": 622619, "timit-dr8-mbcg0": 580881}


def book(folder):
    """The samples of one speaker's book, as numbers from -1 to 1."""
    chance, noise = random.Random(folder.name), random.Random(folder.name + " hiss")
    samples, quiet_levels = [0.0] * (RATE // 2), []
    for sound in sorted(folder.glob("*.wav"), key=lambda path: path.name):
        with wave.open(str(sound)) as file:
            some = [value / 32768 for value in array("h", file.readframes(file.getnframes()))]
        for line in sound.with_suffix(".phn").read_text().splitlines():
            first, last, name = line.split()
            if name == "h#":            # before and after the sentence, where only the room is heard
                part = some[int(first):int(last)]
                quiet_levels += [math.sqrt(sum(value * value for value in part[n:n + 160]) / 160)
                                 for n in range(0, len(part) - 159, 160)]
        samples += some
        samples += [0.0] * round(chance.uniform(0.35, 1.0) * RATE)
    # The pauses hiss as the room does in its quiet moments: the level below which 30% of them are.
    quiet_levels.sort()
    place = 0.3 * (len(quiet_levels) - 1)
    low = int(place)
    level = quiet_levels[low] + (place - low) * (quiet_levels[min(low + 1, len(quiet_levels) - 1)] - quiet_levels[low])
    samples = [value if value else noise.gauss(0, level) for value in samples]
    gain = 0.6 / max(1e-9, max(map(abs, samples)))
    return [max(-1.0, min(1.0, value * gain)) for value in samples]


if __name__ == "__main__":
    source, target = Path(sys.argv[1]), Path(sys.argv[2])
    target.mkdir(parents=True, exist_ok=True)
    wrong = []
    for folder in sorted((path for path in source.iterdir() if path.is_dir() and path.name.startswith("dr")),
                         key=lambda path: path.name):
        name = f"timit-{folder.name}"
        samples = book(folder)
        with wave.open(str(target / f"{name}.wav"), "wb") as file:
            file.setparams((1, 2, RATE, 0, "NONE", ""))
            file.writeframes(array("h", [int(value * 32767) for value in samples]).tobytes())
        same = len(samples) == SAMPLES.get(name)
        wrong += [] if same else [name]
        print(f"{name}: {len(samples)} samples, {'as expected' if same else 'NOT AS EXPECTED: ' + str(SAMPLES.get(name))}", flush=True)
    print("All 16 books are as long as they should be." if not wrong and len(SAMPLES) == 16 else f"WRONG: {wrong}")
    sys.exit(1 if wrong else 0)
