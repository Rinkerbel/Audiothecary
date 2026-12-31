"""What a change of word_times.places does to every piece that was heard: the words that get another time, against the truth.

    python heading_fix.py <word_times.py as it was> [names of sources to leave out ...]

The code of BENCH_BRANCH (or /home/claude/audiothecary) is the new one. Nothing is listened to again. The first run finds
the pieces that have such a word. Later runs only look at those, and ask the speech finder about them as the app does.
"""
import importlib.util
import sys
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import final  # noqa: E402
from final import about_of, sources, word_times  # noqa: E402
from lab import late  # noqa: E402

spec = importlib.util.spec_from_file_location("word_times_old", sys.argv[1])
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)


def none_left(words, about, samples, model):
    """The numbers of the words for which the code as it was had no place to offer."""
    sound = old.Sound(samples)
    expect = old.expected(words, about, model)
    found = []
    for number, word in enumerate(words):
        if expect[number] is None:
            first_end = min(sound.count - 1, round(word[1] * old.RATE / old.FRAME))
            if all(sound.inner[n] for n in range(max(0, first_end - old.BEFORE_END), max(1, first_end - 4))):
                found.append(number)
    return found


import json  # noqa: E402

from vad_pieces import spoken as finder  # noqa: E402

HEARD = Path("/tmp/heading-vad.json")       # where the speech finder hears somebody in those pieces, as the app asks it
heard = json.loads(HEARD.read_text()) if HEARD.exists() else {}


def spoken_in(folder, key):
    name = f"{folder}/{key}"
    if name not in heard:
        heard[name] = finder(final.CACHE / folder / f"{key}.wav")
    return [tuple(one) for one in heard[name]]


KEPT = Path("/tmp/heading-open.json")       # the pieces that have such a word, so that a second run only looks at those
only = json.loads(KEPT.read_text()) if KEPT.exists() else None
seen = {}
total = {}
for source in sources():
    if source.name in sys.argv[2:] or only is not None and not only.get(source.folder):
        continue
    rows, pieces, hit = [], 0, 0
    for piece in source.pieces():
        if only is not None and piece["key"] not in only[source.folder]:
            continue
        samples = array("h", piece["samples"].tobytes())
        words, about = piece["words"], about_of(source, piece)
        if not words:
            continue
        spoken = spoken_in(source.folder, piece["key"]) if only is not None else None
        was = old.begun(words, about, samples, source.model, spoken)
        now = word_times.begun(words, about, samples, source.model, spoken, piece["listen"] <= 0)
        open_ones = none_left(words, about, samples, source.model) if source.model != word_times.PARAKEET else []
        hit += len(open_ones)
        if open_ones:
            seen.setdefault(source.folder, []).append(piece["key"])
        changed = [n for n in range(len(words)) if abs(was[n][0] - now[n][0]) > 0.0005]
        pieces += 1
        for n in sorted(set(changed) | set(open_ones)):
            known = piece["truth"].get(n)
            rows.append((piece, n, was[n][0], now[n][0], known, n in open_ones))
    known = [(late(a, k), late(b, k)) for _, _, a, b, k, _ in rows if k]
    print(f"== {source.name:28} {pieces:4d} pieces, {hit:3d} words without a place, {len(rows):3d} words changed or without a place, "
          f"{len(known):3d} of them with a known time")
    for piece, n, a, b, k, was_open in rows:
        words = piece["words"]
        around = " ".join(text for _, _, text in words[max(0, n - 2):n + 3])
        truth = f"truth {k['start']:7.2f} audible {k['audible']:7.2f}  late was {late(a, k) * 1000:+6.0f} now {late(b, k) * 1000:+6.0f}" if k else "truth unknown (edge of the piece, or not the same word)"
        print(f"   {piece['book'][:26]:26} at {piece['listen']:7.2f}  word {n:3d} {words[n][2][:14]:14} first part ends {words[n][1]:6.2f}  "
              f"was {a:6.2f} now {b:6.2f}  {'OPEN ' if was_open else '     '}{truth}   [{around}]")
    for a, b in known:
        for name, value in (("n", 1), ("was>1s", abs(a) > 1), ("now>1s", abs(b) > 1), ("was>100", abs(a) > 0.1), ("now>100", abs(b) > 0.1),
                            ("better", abs(b) < abs(a) - 0.02), ("worse", abs(b) > abs(a) + 0.02)):
            total[name] = total.get(name, 0) + value
print(total)
HEARD.write_text(json.dumps(heard))
if only is None:
    KEPT.write_text(json.dumps(seen))
