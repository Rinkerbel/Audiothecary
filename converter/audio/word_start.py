"""Finds the moment at which a word begins, close to the time that Whisper gives for it. No window code in here.

Between words that follow each other without a pause there is no silence to look for. So this weighs the loudness, how much
the sound changes, the times of the words around it, and the letters where both words meet. What each counts for was learned
from about 3000 words of 4 books, of which speech recognition of Windows knew the place because it got the text. In 4 other
books, 9 of 100 words began with more than 0.02 s of the word before. It was 21 with the quietest moment.
"""

import math
from operator import add, mul, sub

RATE = 16000
SPOT, SPAN, AROUND = -6, 41, 12     # in steps of 5 ms: the first possible place from Whisper's time, how many, and more around
EARLY = 1.5                         # how much worse it is to begin too early than too late
# What speaks for a place: for all words, by the first sound of the word, and by the last one of the word before.
ALL = (0.19, -0.273, -0.822, -0.359, -0.0855, 0.00962, -0.459, -0.651, -0.434, 1.55, 0.169, 0.0741, -0.0295, 0.0649,
       -0.224, 0.0371, 0.128, 0.0195, -0.0296, -0.146, 0.0911, -0.183, 0.0111, -0.293, 0.124, -0.186, 0.0367, 0.133, -0.102)
FIRST = ((-0.505, -0.0395, 0.233, 0.161, 0.21, -0.151, 0.93, 0.655, 0.11, 0.397, 0.238, -0.661),
         (0.125, -0.0587, -0.255, -0.119, 0.0552, -0.383, -0.298, -0.331, -0.0552, -0.014, -0.299, 0.0856),
         (0.347, -0.122, 0.0455, -0.0144, -0.575, 0.806, 0.185, -0.71, -0.585, -0.183, -0.885, 0.314),
         (-0.208, 0.103, 0.361, 0.0296, -0.232, -0.236, -0.0664, 0.0155, -0.532, 0.111, -0.39, -0.0123),
         (0.121, -0.0284, 0.141, 0.241, 0.873, -0.986, -0.514, -0.166, 0.109, 0.135, -0.349, 0.494),
         (-0.525, 0.325, -0.148, -0.0551, 0.67, -0.809, -0.216, 0.184, -0.09, -0.27, -0.151, 0.585))
LAST = ((0.0329, -0.211, -0.14, -0.156, 0.697, -0.402, -0.309),
        (-0.6, 0.0217, -0.106, -0.374, -0.407, -0.0664, 0.829),
        (0.0891, 0.152, 0.228, -0.331, -0.778, -0.337, -0.00299),
        (-0.0143, -0.153, -0.0266, -0.275, -0.493, -0.624, 0.166),
        (-0.412, -0.493, -0.297, 0.16, 1.02, -0.0461, -0.179),
        (-0.168, 0.434, -0.266, -0.0466, 0.615, -0.222, -0.572))


def _sound_of(word, last=False):
    """Vowel, stop, hiss, soft, nasal or another: what a word begins or ends with."""
    word = "".join(filter(str.isalpha, word.lower())) or "l"
    two, one = (word[-2:], word[-1]) if last else (word[:2], word[0])
    if two in ("sh", "ch", "th", "ph"):
        return 2 if two in ("sh", "ch") else 3
    return next((n for n, some in enumerate(("aeiou", "ptkcqbdg", "szxj", "fvh", "mn")) if one in some), 5)


def _sums(values):
    found = [0]
    for value in values:
        found.append(found[-1] + value)
    return found


def _bands(x):
    """For 5 bands, the sums of the logarithm of the loudness every 5 ms, and its mean. Each time the sound is halved."""
    found = []
    for size in (40, 20, 10, 5, 5):
        high = x
        if len(found) < 4:
            one, two = x[::2], x[1::2]
            high, x = list(map(sub, one, two)), list(map(add, one, two))
        high = list(map(abs, high))
        level = [sum(high[k:k + size]) for k in range(0, len(high), size)]
        low = 0.01 * max(*level, size)
        sums = _sums(math.log(value + low) for value in level)
        found.append((sums, sums[-1] / len(level)))
    return found


def start_of(samples, raw, since, until, before, word):
    """The second at which a word begins. raw is Whisper's time, since and until are the seconds from the time of the word
    before and to that of the next one, and before is that word."""
    first, size = round(raw * RATE) + (SPOT - AROUND) * 80, (SPAN - 1 + 2 * AROUND) * 80
    x = [0] * max(0, -first) + list(samples[max(0, first):max(0, first + size)])
    x += [0] * (size - len(x))
    loud = [sum(map(abs, x[k:k + 80])) for k in range(0, size, 80)]
    top, sound, bands = max(loud) or 1, _sums(loud), _bands(x)
    since, until, letters = min(0.5, max(0, since)) * 10, min(0.5, max(0, until)) * 10, min(10, len(before)) / 5
    weights = (*ALL, *FIRST[_sound_of(word)], *LAST[_sound_of(before, True)])
    points = []
    for n in range(AROUND, AROUND + SPAN):
        d = (n - AROUND + SPOT) / 10
        dip, wide = (math.log((sound[n + k] - sound[n - k]) / (2 * k * top) + 0.01) for k in (2, 4))
        old = [(c[n] - c[n - 4]) / 4 - mean for c, mean in bands]
        new = [(c[n + 4] - c[n]) / 4 - mean for c, mean in bands]
        later = [(c[n + 10] - c[n + 4]) / 6 - mean - value for (c, mean), value in zip(bands, new)]
        change = list(map(sub, new, old))
        size_of = list(map(abs, change))
        points.append(sum(map(mul, weights, (
            dip, wide, d, d * d, d * since, d * d * since, abs(d - since * 0.3), max(0, 0.2 - d), dip * since / 5, d * letters,
            d * until, max(0, d + 0.8 - until * 0.5), sum(size_of),
            sum(abs(c[n + 6] - 2 * c[n] + c[n - 6]) for c, _ in bands) / 6,
            *change, *size_of, *later, *change, *new, d, dip, *old, d, dip))))
    best = max(points)
    chance = [math.exp(point - best) for point in points]
    # Not the most likely place, but the one with which the least goes wrong.
    costs = [sum(p * (min(8, n - k) if k < n else EARLY * min(8, k - n)) for k, p in enumerate(chance)) for n in range(SPAN)]
    return max(0, raw + (costs.index(min(costs)) + SPOT) / 200)
