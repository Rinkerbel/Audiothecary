"""Finds the moment at which every word of a piece begins, from what the speech model says and from the sound.

A model of Whisper gives the moment when each part of a word ends, and Parakeet the moment when it begins. Both are off:
by an amount that differs for every model and that depends on how long the parts around it are, and by a whole pause
where there is one. So the model's time only says where to look. Around that place, a small network says for every
hundredth of a second how much the sound looks like the start of this word, and then all words of the piece are placed
together, so that they stay in order and none gets too short. What each thing counts for was learned from speech of
which the times were known, and is in word_weights. No window code in here.
"""

import math
from itertools import accumulate
from operator import add, mul, sub

from converter.audio.word_weights import AT_END, BIAS, FIRST, HIDDEN, LAST, MARKS, MODELS, OUT

RATE = 16000
FRAME = 80                      # samples: 5 ms
STEP = 2                        # frames between two places where a word may begin
SLOTS = (-16, -8, -4, -2, -1, 0, 1, 2, 4, 8, 16)       # frames around a place: the sound is averaged between each two
STRETCH = 24                    # frames that a quiet stretch takes at least: 0.12 s
SEEN = 0.98                     # of the speech finder's pauses: if the loudness shows so much of them, it is left out
WARM = 50                       # frames before the finder's first speech in a piece that do not count for that: 0.25 s
EDGE = 12                       # frames at the end of a quiet stretch where a word may begin, because many begin softly
BEFORE_END = 120                # frames before the end of its first part where a word of unknown start may begin
WORD = 10                       # frames that a word takes at least
FEW, A_LETTER, MOST = 8, 5, 24  # frames that a word should take: some for every letter, between these
TOO_SHORT, THROUGH = 3.0, 6.0   # what it costs if a word is shorter than that, and if it lasts through a whole pause
BREATH = 24                     # frames of sound between two quiet stretches that can be a breath and no word
REACH, MANY = 24, 90             # frames from the expected place where a word may begin, and the most places it gets
# ms from where a mark ends to where the word after it begins, and the frames around that, for Whisper and for Parakeet.
# Parakeet puts a mark right after the word before it, so the pause comes after the mark.
AFTER_MARK = {False: (-50, 40), True: (100, 60)}
# Frames of sound between the end of the part before a word and a pause in which the model left that word: so few that the
# word comes after the pause, and so many that it was said before it.
NO_ROOM, ROOM = 20, 70
LATE = 30                       # frames before the end of that pause: a first part that ends later can be of either kind
# Frames at the start and at the end of a pause in which the speech finder may hear somebody: it ends a word later than
# the loudness does, and it hears a word that begins softly before the loudness shows it.
STILL, ALREADY = 50, 50
FIRST_PART = 0.6                # seconds that the first part of a word takes at most: speech.py cuts it there
PAUSE_IN_IT = 1.0               # seconds. A first part that takes longer than this has a pause in it
PARAKEET, PARAKEET_STEP = "parakeet", 0.08      # its name here, and the seconds that it counts in
CLOSES = tuple(".,!?;:…。、，！？；：")      # after a word with one of these comes the pause, if there is one
# A model that nobody measured is taken for the one that is most like it.
LIKE = {"medium.en": "medium", "large.v1": "large.v3", "large.v2": "large.v3"}

try:
    sumprod = math.sumprod              # Python 3.12 and newer, twice as quick
except AttributeError:
    def sumprod(one, two):
        return sum(map(mul, one, two))


def sound_of(word, last=False):
    """Vowel, stop, hiss, soft, nasal or another: what a word begins or ends with."""
    word = "".join(filter(str.isalpha, word.lower())) or "l"
    two, one = (word[-2:], word[-1]) if last else (word[:2], word[0])
    if two in ("sh", "ch", "th", "ph"):
        return 2 if two in ("sh", "ch") else 3
    return next((n for n, some in enumerate(("aeiou", "ptkcqbdg", "szxj", "fvh", "mn")) if one in some), 5)


def _bands(samples, count):
    """For 5 bands, each half as high as the one before: the logarithm of the loudness in every frame against the loud
    moments of the piece, added up from the start, so that the mean of any stretch is a subtraction."""
    x, found = samples[:count * FRAME], []
    for size in (40, 20, 10, 5, 5):
        high = x
        if len(found) < 4:
            one, two = x[::2], x[1::2]
            high, x = list(map(sub, one, two)), list(map(add, one, two))
        high = list(map(abs, high))
        level = [sum(high[k:k + size]) for k in range(0, len(high), size)]
        # The loud moments: louder than 95 of 100.
        order, place = sorted(level), 0.95 * (count - 1)
        low = int(place)
        loud = order[low] + (place - low) * (order[min(low + 1, count - 1)] - order[low]) + 1e-9
        found.append(list(accumulate((math.log(value / loud + 0.01) for value in level), initial=0.0)))
    return found


def _quiet(samples, count):
    """For every frame whether it is quiet, and whether it lies in a quiet stretch of at least 0.12 s. Quiet is less than
    4% of the loud moments, or if the recording hisses, up to 1.6 times its hiss: the most common loudness among the
    quieter moments."""
    size = 2 * FRAME
    level = [sum(map(abs, samples[n:n + size])) for n in range(0, count // 2 * size, size)]
    many = len(level)
    if not many:
        return [False] * count, [False] * count
    loud = sorted(level)[many * 9 // 10]
    low, bins = 0.04 * loud, {}
    for value in level:
        if 0 < value < 0.15 * loud:
            which = round(math.log(value) / 0.15)
            bins[which] = bins.get(which, 0) + 1
    if sum(bins.values()) >= 0.03 * many:
        order = sorted(bins)
        best = max(range(len(order)), key=lambda n: (bins[order[n]], -n))
        if sum(bins[order[n]] for n in range(max(0, best - 1), min(len(order), best + 2))) >= 0.03 * many:
            low = min(0.15 * loud, max(low, 1.6 * math.exp(order[best] * 0.15)))
    quiet = [value < low for value in level]
    # A click of up to 50 ms in a pause does not end it: no word is that short.
    n = 1
    while n < many:
        if not quiet[n] and quiet[n - 1]:
            after = next((m for m in range(n + 1, min(many, n + 6)) if quiet[m]), None)
            if after is not None:
                quiet[n:after] = [True] * (after - n)
                n = after
        n += 1
    long, first = [False] * many, None
    for n in range(many + 1):
        if n < many and quiet[n]:
            first = n if first is None else first
        elif first is not None:
            if 2 * (n - first) >= STRETCH:
                long[first:n] = [True] * (n - first)
            first = None
    rest = [False] * (count - 2 * many)
    return [value for value in quiet for _ in (0, 1)] + rest, [value for value in long for _ in (0, 1)] + rest


def _without_speech(low, spoken, count):
    """The same two lists as _quiet gives, with as quiet also every moment in which the speech finder hears nobody. spoken
    are its (start, end) in seconds. Under music no moment is quiet, but it tells a voice from music."""
    heard = [False] * count
    for start, end in spoken:
        first, after = max(0, round(start * RATE / FRAME)), min(count, round(end * RATE / FRAME))
        heard[first:after] = [True] * max(0, after - first)
    low = [quiet or not voice for quiet, voice in zip(low, heard)]
    long, first = [False] * count, None
    for n in range(count + 1):
        if n < count and low[n]:
            first = n if first is None else first
        elif first is not None:
            if n - first >= STRETCH:
                long[first:n] = [True] * (n - first)
            first = None
    return low, long


def _hidden(quiet, spoken, count):
    """Whether the loudness misses a part of the time in which the speech finder hears nobody, before and between its
    stretches of speech. Then there is music or noise under the voice, and only the finder knows the pauses. Otherwise the
    loudness is the better judge of them: the finder hears a word that begins softly up to a quarter of a second late.
    The quarter of a second before its first speech does not count: a piece mostly begins in a pause, so that is where
    the finder is late most often."""
    edges = [0, *(min(count, round(time * RATE / FRAME)) for times in spoken for time in times)]
    edges[1] -= WARM
    gaps = [(first, after) for first, after in zip(edges[::2], edges[1::2]) if after - first >= STRETCH]
    return sum(sum(quiet[first:after]) for first, after in gaps) < SEEN * sum(after - first for first, after in gaps)


def _stretches(quiet):
    """(first, after last) frame of every quiet stretch."""
    found, first = [], None
    for n, value in enumerate([*quiet, False]):
        if value and first is None:
            first = n
        elif not value and first is not None:
            found.append((first, n))
            first = None
    return found


class Sound:
    """What is known of the sound of a piece, for every frame of 5 ms."""

    def __init__(self, samples, spoken=None):
        self.count = count = len(samples) // FRAME
        self.bands = _bands(samples, count) if count else []
        low, quiet = _quiet(samples, count)
        # shown: in a quiet stretch that the loudness itself shows. Where only the speech finder hears nobody, music plays.
        self.shown = quiet
        if spoken and _hidden(quiet, spoken, count):
            low, quiet = _without_speech(low, spoken, count)
        self.stretches = _stretches(quiet)
        # The time without the quiet moments, however short. Whoever looks for a word after a pause skips the pause.
        self.speaking = list(accumulate(not value for value in low))
        # inner: deep in a quiet stretch, where no word begins. Only its last frames can be where one begins softly.
        # ending: those last frames and the three after them. since: how many frames ago a quiet stretch ended, up to 60.
        self.inner, self.ending, self.since = [False] * count, [False] * count, [60] * count
        for first, after in self.stretches:
            # The end of the piece is no end of a pause.
            edge = after if after == count else max(first, after - EDGE)
            self.inner[first:edge] = [True] * (edge - first)
            self.ending[edge:after] = [True] * (after - edge)
            self.ending[after:after + 3] = [True] * (min(count, after + 3) - after)
            self.since[first:after] = [0] * (after - first)
            self.since[after:after + 60] = range(min(count, after + 60) - after)
        self._seen = {}

    def hidden(self, frame):
        """What the network makes of the sound around a frame, before the letters are added."""
        if frame not in self._seen:
            count, x = self.count, []
            edges = [frame + slot for slot in SLOTS]
            places = [min(count, max(0, edge)) for edge in edges]
            for sums in self.bands:
                first, last = sums[1], sums[count] - sums[count - 1]
                # Past the ends of the piece, the sound is taken to go on as it began and ended.
                values = [sums[place] + (edge - place) * (first if edge < 0 else last) for place, edge in zip(places, edges)]
                x += [(values[n + 1] - values[n]) / (SLOTS[n + 1] - SLOTS[n]) for n in range(len(SLOTS) - 1)]
            self._seen[frame] = [sumprod(weights, x) for weights in HIDDEN]
        return self._seen[frame]


def _letters(text):
    return sum(map(str.isalnum, text))


def _is_mark(text):
    """Whether a part is only a full stop, a comma or another mark."""
    return bool(text.strip("\u2581 ")) and not _letters(text)


def _closes(text):
    """Whether a word has a full stop, a comma or another such mark after it."""
    return text.rstrip("\"'”’»)]")[-1:] in CLOSES


def _pace(words, about):
    """Seconds for a letter in this piece: the middle one of what the first parts of its words take."""
    each = sorted((end - until) / _letters(first) for (_, end, _), (_, until, _, first) in zip(words, about)
                  if _letters(first) and 0.02 < end - until < 0.59)
    middle = len(each) // 2
    return 0.07 if not each else each[middle] if len(each) % 2 else (each[middle - 1] + each[middle]) / 2


def _weights(model):
    """What was learned for a model: the weights for clues(), and what the distance to the expected place counts for."""
    return MODELS.get(model) or MODELS[LIKE[model]]


def closing(words, number):
    """Whether a word closes a sentence or a part of one, and whether the word after it does."""
    return tuple(place < len(words) and _closes(words[place][2]) for place in (number, number + 1))


def clues(word, known, per_letter, parakeet, closes=(False, False)):
    """The numbers that say how far the model's time is from the start of a word in speech, for the weights of the model.
    closes is what closing() says of the word."""
    (start, end, _), (since, until, before, first) = word, known
    if parakeet:
        # It says how many steps a part takes and how many it leaves out before it, and those tell how far off it is.
        # Towards the end of a sentence it runs late.
        steps, steps_before = round((end - start) / PARAKEET_STEP), round((until - since) / PARAKEET_STEP)
        return (1, steps == 1, steps == 3, steps >= 4, steps_before == 1, steps_before == 3, steps_before >= 4,
                min(3, round((start - until) / PARAKEET_STEP)), _letters(before), _letters(first), *closes)
    # Whisper puts the line between two parts too early after a long part and too late after a short one, and the longer
    # the part that begins there, the more.
    return 1, (_letters(before) - _letters(first)) * per_letter * 1000, min(FIRST_PART, end - until) * 1000


def expected(words, about, model):
    """For every word (the frames from the model's time to where it is expected, whether it comes after a mark, how many
    frames from there it may be, how long its first part is around a quarter of a second, whether a pause may lie
    between that place and the word), or None if the model's time says nothing about where the word begins: the first
    word of a piece of Whisper, one whose first part takes no time and one whose first part has a pause in it.
    about has for every word (when the part before it began, when that ended, its text, the text of its own first part),
    in seconds. The part before the first word of Parakeet begins and ends where that word begins."""
    weights, parakeet = _weights(model)[0], model == PARAKEET
    per_letter, found = _pace(words, about), []
    for number, (word, known) in enumerate(zip(words, about)):
        (start, end, text), (_, until, before, _) = word, known
        took = end - start if parakeet else end - until
        # A word that closes a sentence has the pause after it. The small models of Whisper now and then end its first
        # part after that pause, so a long first part says nothing of a pause before it, and none is skipped to find it.
        closes = not parakeet and _closes(text) and not _is_mark(before)
        if not parakeet and (not number or took < 0.03 or took > PAUSE_IN_IT and not closes):
            found.append(None)
            continue
        # The first part was cut at FIRST_PART. The part before it really ends at until.
        uncut, length = 0.0 if parakeet else (until - start) * RATE / FRAME, min(FIRST_PART, took)
        if _is_mark(before):
            # A mark takes its time from the words around it. If there is a pause, that is skipped anyway.
            shift, reach = AFTER_MARK[parakeet]
            found.append((uncut + shift / 5, True, reach, 0.0, True))
        else:
            reach = 44 if parakeet else round(16 + 40 * length)
            shift = sumprod(weights, clues(word, known, per_letter, parakeet, closing(words, number))) / 5
            found.append((uncut + shift, False, reach, length - 0.25, not closes))
    return found


def left_in(word, sound):
    """The quiet stretch in which the model left a word of unknown start, as (first frame, the frame after it): all of the
    0.6 s before the end of its first part lies deep in that stretch. None for every other word."""
    first_end = min(sound.count - 1, round(word[1] * RATE / FRAME))
    if not all(sound.inner[n] for n in range(max(0, first_end - BEFORE_END), max(1, first_end - 4))):
        return None
    return next(((first, after) for first, after in sound.stretches if first <= max(0, first_end - 5) < after), None)


def silence(pause, sound, spoken):
    """Whether nobody speaks in a quiet stretch for sure: the loudness shows all of it, and the speech finder hears nobody
    in it either. A word that is said softly is quiet as well, and where music plays, the model writes words that
    nobody says. spoken is where the finder hears somebody, or None without one."""
    first, after = pause
    if spoken is None or not all(sound.shown[first:after]):
        return False
    return not any(start * RATE / FRAME < after - ALREADY and end * RATE / FRAME > first + STILL for start, end in spoken)


def around(pause, before, word, sound, spoken):
    """The frames where a word may begin that the model left deep in a silence. before is the frame at which the part
    before it ended, and None for the first word of a piece. Empty if nothing tells where it is."""
    first, after = pause
    if before is None or first - before <= NO_ROOM:
        # Nothing was said between the part before it and the silence, so the word comes after it: where the silence
        # ends, as far as the piece shows that. Not a word that closes a sentence: the silence comes after that.
        if after == sound.count or before is not None and _closes(word[2]):
            return []
        # A word that begins softly is heard by the speech finder before the loudness shows it.
        again = min((frame for frame in (round(start * RATE / FRAME) for start, _ in spoken) if after - ALREADY <= frame),
                    default=after)
        return list(range(max(first, min(after - EDGE, again)), min(sound.count, after + 3)))
    if first - before >= ROOM and after - round(word[1] * RATE / FRAME) > LATE:
        # There is sound for a whole word between them. That is this word, and the model ended it late: the last word
        # of a heading.
        return [n for n in range(max(0, before - REACH), min(first, before + 3 * REACH)) if not sound.inner[n]]
    return []


_NOTES = {"(": ")", "[": "]", "*": "*", "♪": "♪"}


def _notes(words):
    """For every word whether it is a note of the model, and nothing that somebody says: (upbeat music), [Music], a note
    sign or a dash. The words between its brackets belong to it, if they close within a few words."""
    texts = [text.strip() for _, _, text in words]
    found, number = [False] * len(texts), 0
    while number < len(texts):
        text, last = texts[number], None
        if close := _NOTES.get(text[:1]):
            last = next((n for n in range(number, min(number + 6, len(texts)))
                         if texts[n].rstrip(".,!?;:").endswith(close) and (n > number or len(text) > 1)), None)
        if last is None:
            found[number], last = not _letters(text), number
        else:
            found[number:last + 1] = [True] * (last + 1 - number)
        number = last + 1
    return found


def places(word, expect, sound, among=()):
    """Where a word may begin: (frames, how far each is from the expected place in tenths of a second of speech), or
    (frames, None) for a word of which only the end of its first part is known. among is what around() gives, for a
    word that the model left in a pause."""
    start, end, _ = word
    count, inner, last = sound.count, sound.inner, sound.count - 1
    first_end = min(last, round(end * RATE / FRAME))
    if expect is None:
        # It begins somewhere in the 0.6 s before the end of its first part.
        centre = max(0, first_end - 40)
        frames = list(among) or [n for n in range(max(0, first_end - BEFORE_END), max(1, first_end - 4)) if not inner[n]]
        order = [abs(n - centre) for n in frames]
        far = None
    else:
        shift, _, reach, _, over_pauses = expect
        centre = min(last, max(0, min(last, max(0, round(start * RATE / FRAME))) + int(round(shift))))
        frames = [n for n in range(max(0, centre - reach), centre) if not inner[n]]
        far = [(n - centre) / 20 for n in frames]
        # Forward a quiet moment does not count, because the model often leaves a word at the start of the pause before
        # it. Backward it does: no word begins before a pause and goes on after it. And forward too for a word that
        # closes a sentence: that pause comes after it.
        speaking, n = sound.speaking if over_pauses else range(count), centre
        while n < count and speaking[n] - speaking[centre] <= reach:
            if not inner[n]:
                frames.append(n)
                far.append((speaking[n] - speaking[centre]) / 20)
            n += 1
        order = list(map(abs, far))
    keep = [k for k, n in enumerate(frames) if not n % STEP] or list(range(len(frames)))
    if len(keep) > MANY:
        keep = sorted(sorted(keep, key=order.__getitem__)[:MANY])
    if not keep:
        return [centre], None if far is None else [0.0]
    return [frames[k] for k in keep], far and [far[k] for k in keep]


def scores(word, before, expect, frames, far, sound, model):
    """How much each of those frames looks like the start of the word, after the word before."""
    letters = list(map(add, map(add, FIRST[sound_of(word)], LAST[sound_of(before or "l", True)]), BIAS))
    prior, found = _weights(model)[1], []
    mark = MARKS[model == PARAKEET]
    for k, frame in enumerate(frames):
        value = sum(weight * level for weight, level in zip(OUT, map(add, sound.hidden(frame), letters)) if level > 0)
        at_end = sound.ending[frame]
        if expect is None:
            near = sound.since[frame] / 20
            value += AT_END[1] * at_end + AT_END[2] * near + AT_END[3] * near * near
        elif expect[1]:
            value += mark[0] * far[k] + mark[1] * far[k] ** 2 + mark[2] * at_end
        else:
            d, long = far[k], expect[3]
            value += AT_END[0] * at_end + (prior[0] + prior[2] * long) * d + (prior[1] + prior[3] * long) * d * d
        found.append(value)
    return found


def line_up(values, frames, stretches, sizes):
    """The frame for every word of a piece, chosen together: the words stay in order, each takes at least WORD frames, one
    that is shorter than its letters need costs something, and so does one that lasts through a whole quiet stretch
    without the next word beginning where that ends. values and frames have a list for every word."""
    best, back = values[0], []
    for number in range(1, len(values)):
        before, here, value = frames[number - 1], frames[number], best
        through = []
        for at, (first, after) in enumerate(stretches):
            if after + EDGE < here[-1] and first + EDGE >= before[0]:
                # A breath or a click in a pause is no word: the next word may as well begin after it, at the end of a
                # quiet stretch that follows within BREATH frames.
                ends, last = [], after
                for later, end in stretches[at + 1:]:
                    if later - last > BREATH:
                        break
                    ends.append(end)
                    last = end
                through.append((first + EDGE, after + EDGE, THROUGH * min(1.0, max(0.1, (after - first - 20) / 30)), ends))
        needs = max(WORD, min(MOST, max(FEW, A_LETTER * sizes[number - 1])))
        # The best of the places of the word before, up to each one of them, and which that is.
        tops, top, which = [], -1e18, 0
        for k, one in enumerate(value):
            if one > top:
                top, which = one, k
            tops.append((top, which))
        best, picks, long, close = [], [], 0, 0
        for k, frame in enumerate(here):
            while long < len(before) and before[long] <= frame - needs:
                long += 1                   # so many places leave the word before long enough
            while close < len(before) and before[close] <= frame - WORD:
                close += 1                  # and so many leave it as long as a word must be
            costly = [(limit, much) for limit, beyond, much, ends in through
                      if frame > beyond and all(abs(frame - end) > EDGE for end in ends)]
            if costly:
                top, which = -1e18, 0
                for j in range(close):
                    total = value[j] - max((much for limit, much in costly if before[j] <= limit), default=0)
                    if before[j] > frame - needs:
                        total -= TOO_SHORT * (1 - (frame - before[j]) / needs)
                    if total > top:
                        top, which = total, j
            else:
                top, which = tops[long - 1] if long else (-1e18, 0)
                for j in range(long, close):
                    total = value[j] - TOO_SHORT * (1 - (frame - before[j]) / needs)
                    if total > top:
                        top, which = total, j
            # If no place of the word before fits, that word wins and this one follows it as closely as it can.
            best.append(values[number][k] + (top if close else -1e9))
            picks.append(which)
        back.append(picks)
    chosen = [max(range(len(best)), key=best.__getitem__)]
    for picks in reversed(back):
        chosen.append(picks[chosen[-1]])
    chosen.reverse()
    found = [frames[number][k] for number, k in enumerate(chosen)]
    for number in range(1, len(found)):
        found[number] = max(found[number], found[number - 1])
    return found


def _hears(spoken, words):
    """Whether the speech finder heard somebody where most of the words are. If not, it took this voice for something else,
    and where it hears nobody is no pause."""
    inside = sum(any(start - 0.3 <= end <= after + 0.3 for start, after in spoken) for _, end, _ in words)
    return inside >= 0.8 * len(words)


def begun(words, about, samples, model, spoken=None):
    """The words, as (start, end of the first part, word), with the moment when each really begins. about is what
    expected() wants to know of them, samples the sound of the piece at 16000 a second, and model what whisper.cpp calls
    the model, or PARAKEET. spoken is where the speech finder hears somebody in the piece, as (start, end) in seconds, if
    there is one: with it, the pauses are also found where music plays under the voice."""
    spoken = spoken if spoken and _hears(spoken, words) else None
    sound = Sound(samples, spoken)
    if not words or not sound.count:
        return list(words)
    expect, frames, values, notes = expected(words, about, model), [], [], _notes(words)
    pause = among = None
    for number, word in enumerate(words):
        # A note stays where the model has it: it has no sound to look for.
        left = None if notes[number] or expect[number] is not None else left_in(word, sound)
        if left and left != pause:
            before = None if all(notes[:number]) else round(about[number][1] * RATE / FRAME)
            among = around(left, before, word, sound, spoken) if silence(left, sound, spoken) else []
        elif left and among and among[-1] >= left[1]:
            # A word that was left in the same silence as the word before it is on the same side of that silence. After
            # it, that is a word later.
            among = among + list(range(among[-1] + 1, min(sound.count, among[-1] + 1 + MOST)))
        if not notes[number]:
            pause = left
        some, far = places(word, expect[number], sound, among if left else ())
        frames.append(some)
        values.append(scores(word[2], words[number - 1][2] if number else "", expect[number], some, far, sound, model))
    sizes = [max(1, _letters(text)) for _, _, text in words]
    starts = [frame * FRAME / RATE for frame in line_up(values, frames, sound.stretches, sizes)]
    found = []
    for start, (_, end, text), known in zip(starts, words, expect):
        if known is not None and not known[4]:
            # The first part of a word that closes a sentence ends before the pause after it, wherever the model put
            # that end. Otherwise the transcript takes the pause to lie in the word, and marks it after the pause.
            end = min([end, *(first * FRAME / RATE for first, _ in sound.stretches if first * FRAME / RATE > start)])
        found.append((round(start, 3), max(end, start), text))
    return found
