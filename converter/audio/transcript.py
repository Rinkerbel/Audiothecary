"""What is known of the words of a book, with about when each of them is said. No window code in here."""

import re
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from converter.audio.listening import heading

AROUND = 30         # seconds around a piece in which its pauses can matter
LONGEST = 28        # seconds that Whisper can take at a time, with a little to spare
OVERLAP = 3         # seconds that a further piece shares with what is known, so that no word is cut in two
TAIL = 30           # words on both sides that are compared to find where two pieces meet
SLACK = 7           # seconds that the time of a word can be off, if it is a guess
NEAR = 2            # seconds that it can be off if not. Somebody can say the same words again after more than that
SAME = 3            # words in a row that say that it is the same place
CLOSE = 0.6         # seconds. The same word at nearly the same time is the same word
SILENCE = 2.5       # seconds. In a pause as long as this, a word that seems to be said was made up
EDGE = 0.3, 1.2     # seconds. A word that begins so close to the start or the end of a piece can be cut in two
HOLE = 2            # seconds of sound without a word, after which it is worth to listen there again
AGAIN = 5           # seconds that a short announcement can be off when it is heard once more
FEW = 3             # words. If there are less in such a place, it was music, unless they announce a chapter
QUIET = 0.8         # seconds before and after a short announcement, such as Afterword
A_WORD = 0.35       # seconds of sound that such a word takes at least
LONG_MUSIC = 6      # the same if the pauses are not known, so with those
MUSIC = 2           # seconds of sound without words after the word Music, which then was no word of the book
LEAST = 0.3         # seconds of sound. In less nobody says anything
LONG = 0.6          # seconds of a pause between two sentences. Shorter ones are often in the middle of one
ENOUGH = 20         # seconds. With less than this, Whisper often gets the words wrong
SHORT = 0.05        # seconds. No word is shorter, so if two begin as close as this, one of the times is wrong


@dataclass
class Run:
    """A stretch of the book that was listened to."""
    start: float
    end: float
    words: list = field(default_factory=list)       # (time, word)
    guessed: bool = False       # whether some of the times are a guess, because whoever listened did not say them


def _bare(word):
    return re.sub(r"[\W_]+", "", word.lower())


def timed(text, start, end, pauses=()):
    """(time, word) for every word of a text. Speech recognition only gives the text, so the words are spread over
    what is not a pause, longer words longer."""
    said = text.split()
    parts, at = [], start
    for pause in pauses or ():
        if pause.end > start and pause.start < end:
            if pause.start > at:
                parts.append((at, pause.start))
            at = max(at, pause.end)
    if at < end or not parts:
        parts.append((at, max(end, at)))
    total, letters = sum(two - one for one, two in parts), sum(len(word) + 1 for word in said)
    found, passed, number, before = [], 0, 0, 0
    for word in said:
        want = passed / letters * total
        while number + 1 < len(parts) and want >= before + parts[number][1] - parts[number][0] - 1e-6:
            before += parts[number][1] - parts[number][0]
            number += 1
        found.append((round(parts[number][0] + want - before, 2), word))
        passed += len(word) + 1
    return found


# What Whisper writes between round brackets or stars if it is no speech, such as (soft music) or *laughs*.
_SOUND = re.compile(r"music|laugh|chuckl|giggl|sigh|gasp|cough|cry|cries|sob|scream|groan|moan|sniff|breath|applau|clap|cheer|"
                    r"silence|inaudible|unintelligible|indistinct|foreign|speaking|sound|nois|static|beep|bell|ring|clears|"
                    r"thunder|footstep|knock|blank", re.IGNORECASE)
_MUSIC = re.compile(r"Music\W*")
MOST_SOUND = 4      # words in one of those. Longer ones are a part of the book between brackets


def _pieces(words):
    """The words, with a tag as a word of its own if it is written against another one, as in [Music]Prologue."""
    for *times, word in words:
        for piece in re.split(r"(?<=\])(?=\w)|(?<=\w)(?=\[)|(?<=[.!?,])(?=\[)", word):
            yield *times, piece


def spoken(words):
    """Only what is said. Whisper also writes [music], (laughs), or >> where somebody else speaks. The word music itself stays,
    and so does what the book has between round brackets."""
    words, kept, number = list(_pieces(words)), [], 0
    while number < len(words):
        word = words[number][-1]
        if close := {"[": "]", "(": ")", "*": "*"}.get(word[:1]):
            last = next((n for n in range(number, min(number + 6, len(words)))
                         if words[n][-1].rstrip(".,!?;:").endswith(close) and (n > number or len(word) > 1)), None)
            if last is not None and (close == "]" or last - number < MOST_SOUND
                                     and _SOUND.search(" ".join(said[-1] for said in words[number:last + 1]))):
                number = last + 1
                continue
        if re.search(r"\w", word):
            kept.append((*words[number][:-1], re.sub(r"^(>>|[♪♫-])+(?=\w)", "", word)))
        number += 1
    return kept


def apart(words, pauses=()):
    """(time, word) for words, but none begins at the same moment as the next, because then it could not be chosen. Mostly the
    time of the first one is wrong: it was put where it ends. So it moves back, or the next one on if there is no room."""
    times, first = [time for time, _ in words], 0
    while first < len(times):
        last = first
        while last + 1 < len(times) and times[last + 1] - times[last] < SHORT:
            last += 1
        if count := last - first:
            low = times[first - 1] if first else max(0, times[last] - 1)
            low = max([low, *(pause.end for pause in pauses or () if low < pause.end <= times[last] + 0.01)])
            high = times[last + 1] if last + 1 < len(times) else times[last] + 1
            back, on = (min(0.15, room / (count + 1)) for room in (times[last] - low, high - times[first]))
            begin, step = (times[last] - count * back, back) if back >= min(SHORT, on) else (times[first], on)
            times[first:last + 1] = [round(begin + n * step, 2) for n in range(count + 1)]
        first = last + 1
    return [(time, word) for time, (_, word) in zip(times, words)]


def fitted(words, start, pauses):
    """(time, word) for the words of a piece that begins at start, with (start, end of the first part, word) for each.
    No word begins inside a pause. What seems to be said in the middle of a long one is left out: Whisper makes up a word
    if there is only silence."""
    found, last = [], start
    for one, two, word in words:
        one, two = start + one, start + two
        for pause in pauses or ():
            if pause.start < two and one < pause.end:
                if two >= pause.end - 0.1 or pause.end - two < two - pause.start and pause.end - two < 0.5:
                    one = max(one, pause.end)
                elif one >= pause.start - 0.05 and two > pause.start + 0.3:
                    if pause.length >= SILENCE and two > pause.start + 0.5:
                        break
                    one = max(last, pause.start - 0.2)
        else:
            last = max(last, one)
            found.append((round(last, 2), word))
    return apart(found, pauses)


def sound_in(start, end, pauses):
    """Seconds of a stretch that are not a pause."""
    return end - start - sum(max(0, min(end, pause.end) - max(start, pause.start)) for pause in pauses or ())


def holes(text, start, end, pauses):
    """(start, end) of where there is sound in a piece, but none of its words. The larger models sometimes leave out whole
    sentences, mostly if a piece begins in the middle of one."""
    if not getattr(text, "words", None):
        return []
    times = [time for time, _ in fitted(spoken(text.words), start, pauses)]
    found = []
    for one, two in zip([start, *(time + 0.7 for time in times)], [*times, end]):
        if two > one and sound_in(one, two, pauses) >= HOLE:
            # The end is a little later, because the last word there would be cut in two otherwise.
            found.append((one, min(end, two + 0.2)))
        elif two > one:
            # A single word between two silences, such as Prologue.
            near = [pause for pause in pauses or () if pause.end > one - 0.7 and pause.start < two + 0.1]
            found += [(max(start, before.end - 0.4), min(end, after.start + 0.4)) for before, after in zip(near, near[1:])
                      if min(before.length, after.length) >= QUIET and after.start - before.end >= A_WORD
                      and one <= before.end and after.start <= two]
    return found


def _announces(words):
    head = heading(" ".join(word for *_, word in words))
    return bool(head and head.sure)


def said_once(words, pauses=()):
    """(time, word) with a short announcement such as Prologue only once, if it is there several times in a row. Before
    version 1.7.1, each time that the app listened again could add it. The one that begins right after a pause stays."""
    found, number = [], 0
    while number < len(words):
        size = next((size for size in range(1, FEW) if _announces(words[number:number + size])
                     and _repeats(words, number, size)), 0)
        if not size:
            found.append(words[number])
            number += 1
            continue
        places = [number]
        while _repeats(words, places[-1], size):
            places.append(places[-1] + size)
        ends = [pause.end for pause in pauses or ()]
        best = min(places, key=lambda place: min((abs(words[place][0] - end) for end in ends), default=0))
        found += words[best:best + size]
        number = places[-1] + size
    return found


def _repeats(words, number, size):
    """Whether these words are said again right after them."""
    one, two = words[number:number + size], words[number + size:number + 2 * size]
    return (len(two) == size and [_bare(word) for _, word in one] == [_bare(word) for _, word in two]
            and two[0][0] - one[0][0] <= AGAIN)


def without_music(words, start, end, pauses, until=float("inf")):
    """(time, word) without the word Music that Whisper writes for music. There, nobody speaks for a while after it. If
    somebody in the book says it, there are words or a silence. Without pauses, only a very long time without words counts.
    The pauses are known up to until."""
    if pauses is None:
        return [(time, word) for (time, word), (then, _) in zip(words, [*words[1:], (end, "")])
                if not (_MUSIC.fullmatch(word) and then - time >= LONG_MUSIC)]
    return [(time, word) for (time, word), (then, _) in zip(words, [*words[1:], (end, "")])
            if not (_MUSIC.fullmatch(word) and (sound_in(min(time + 0.7, then), min(then, until), pauses) >= MUSIC
                                                or len(words) == 1 and sound_in(start, end, pauses) >= MUSIC + 1))]


def _without_known(words, known):
    """The words that were heard in a hole, without those that are known right beside it. The time of a word can be so far off
    that the hole around it still seems to be empty, and then the same word is heard there every time."""
    if not words or not known:
        return words
    said, there = [_bare(word) for *_, word in words], [_bare(word) for *_, word in known]
    if len(words) < FEW:
        length = len(said)
        if any(there[n:n + length] == said and abs(known[n][0] - words[0][0]) <= AGAIN for n in range(len(there))):
            return []
    at = sum(word[0] <= words[0][0] for word in known)
    first = next((n for n in range(min(len(said), at), 0, -1) if there[at - n:at] == said[:n]
                  and (n >= SAME or words[0][0] - known[at - n][0] <= NEAR)), 0)
    words, said = words[first:], said[first:]
    if not words:
        return words
    at = sum(word[0] < words[-1][0] for word in known)
    last = next((n for n in range(min(len(said), len(there) - at), 0, -1) if there[at:at + n] == said[-n:]
                 and (n >= SAME or known[at][0] - words[-n][0] <= NEAR)), 0)
    return words[:len(words) - last]


def filled(pieces, pauses, hear, times=3):
    """The texts of some pieces, each a (text, start, end), with what was left out in them. hear([(start, end), …]) listens to
    parts again. What that leaves out is tried again too, as long as something new is heard.

    It gets those of all pieces together, because a speech program takes longer to start than to hear one of them.
    """
    texts, left = [text for text, _, _ in pieces], range(len(pieces))
    for _ in range(times):
        parts = [(number, one, two) for number in left for one, two in holes(texts[number], *pieces[number][1:], pauses)]
        if not parts:
            break
        more = {}
        for (number, one, two), again in zip(parts, hear([(one, two) for _, one, two in parts])):
            start = pieces[number][1]
            words = [(first + one - start, last + one - start, word)
                     for first, last, word in spoken(getattr(again, "words", None) or ()) if one + last < two]
            if len(words) >= FEW or _announces(words):
                words = _without_known(words, sorted([*texts[number].words, *more.get(number, ())], key=lambda word: word[0]))
            else:
                words = []
            if words:
                more.setdefault(number, []).extend(words)
        for number, words in more.items():
            words = sorted([*texts[number].words, *words], key=lambda word: word[0])
            texts[number] = type(texts[number]).of(" ".join(word for *_, word in words), words)
        left = list(more)
    return texts


def with_context(start, end, pauses, duration=0):
    """(start, end) of what to listen to for the words from start to end. It begins and ends in a longer pause, so not in
    the middle of a sentence and never halfway a word, and it is about ENOUGH seconds long or more.

    More is heard than was asked for, so afterwards only use what is needed, or what fits what was known: see Transcript.add.
    """
    most = duration or float("inf")
    start, end = max(0, start), min(end, most)
    short = max(0, ENOUGH - (end - start)) / 2          # what is missing on both sides
    marks = [((pause.start + pause.end) / 2, pause) for pause in pauses or ()]

    def edge(place, way, limit, room):
        """room is how much more there can be without a second piece."""
        if not short and any(pause.length >= LONG and pause.start - 0.05 <= place <= pause.end + 0.05 for _, pause in marks):
            return place
        wanted = place + way * short
        if (wanted - limit) * way >= -2:
            return limit            # the book begins or ends there
        nearest, furthest = max(min(short, OVERLAP), short - 5), short + (4 if short else 10)
        found = [(mark, pause.length, (mark - place) * way) for mark, pause in marks if (limit - mark) * way >= 0]
        # A long pause is better, but one of 2 seconds is as good as one of 10, and it may not be far away.
        good = [one for one in found if one[1] >= LONG and nearest <= one[2] <= furthest]
        found = ([one for one in good if one[2] <= room] or good
                 or [one for one in found if max(nearest, OVERLAP) <= one[2] <= furthest])
        if not found:
            return wanted if short >= OVERLAP else place + way * OVERLAP
        return max(found, key=lambda one: min(one[1], 2) - abs(one[0] - wanted) / 10)[0]
    first = max(0, edge(start, -1, 0, LONGEST - (end - start) - max(short, OVERLAP)))
    return first, min(most, edge(end, 1, most, LONGEST - (end - first)))


def sentence_edge(place, way, pauses, reach=12):
    """The nearest longer pause from here, back (-1) or on (1), so that a sentence is not cut in two. The place itself if it
    is in one already, or if there is none nearby."""
    marks = []
    for pause in pauses or ():
        if pause.length >= LONG:
            if pause.start - 0.05 <= place <= pause.end + 0.05:
                return place
            mark = (pause.start + pause.end) / 2
            if 0 < (mark - place) * way <= reach:
                marks.append(mark)
    return min(marks, key=lambda mark: abs(mark - place), default=place)


_SHORT = {"mr", "mrs", "ms", "dr", "st", "prof", "rev", "hon", "capt", "col", "gen", "lt", "sgt", "jr", "sr", "vs", "vol"}


def ends_sentence(word, after=""):
    """Whether a sentence ends with this word. after is the next one."""
    if not re.search(r"[.!?…。！？][\"'”’»)\]」』]*$", word) or after[:1].islower():
        return False
    if word.lower().endswith("no.") and after[:1].isdigit():         # number 5, and not the answer
        return False
    bare = word.strip("\"'“”‘’«»()[]")
    return not (bare.endswith(".") and (bare[:-1].lower() in _SHORT or re.fullmatch(r"(?:[A-Z]\.)+", bare) and bare != "I."))


def between_sentences(words, end, place, pauses, reach=12):
    """The moment between two sentences that is closest to a place, or None. words are (time, word) of what was heard until
    end. In the pause between them if there is one."""
    found = []
    for (one, word), (two, after) in zip(words, [*words[1:], (end, "")]):
        if ends_sentence(word, after) and one < two and abs(two - place) <= reach:
            quiet = [pause for pause in pauses or () if one < (pause.start + pause.end) / 2 < two]
            pause = max(quiet, key=lambda pause: pause.length, default=None)
            found.append((pause.start + pause.end) / 2 if pause else end if not after else max((one + two) / 2, two - 0.05))
    return min(found, key=lambda moment: abs(moment - place), default=None)


def _counterpart(codes, new, at, time, first):
    """Where in new the place at of the old words is. first says whether it is the start of what is replaced, and then
    words that were missed right there belong to it, just as at its end."""
    touching = [code for code in codes if code[1] <= at <= code[2]]
    if exact := [c + at - a for tag, a, _, c, _ in touching if tag == "equal"]:
        return min(exact) if first else max(exact)
    low, high = min((code[3] for code in touching), default=0), max((code[4] for code in touching), default=len(new))
    if at in (0, len(codes) and codes[-1][2]):          # there is no word beside it to go by
        return next((n for n in range(low, high) if new[n][0] >= time - (0.3 if first else 0)), high)
    return min(range(low, high + 1), key=lambda n: abs((new[n][0] if n < len(new) else new[-1][0] + 0.5) - time) if new else 0)


def replaced(run, heard, start, end, guessed=False):
    """A Run to put in place of the words of run from start to end, with only the words of heard that belong there. heard
    has (time, word) of a longer stretch, so the words around it say where they begin and end."""
    old = [word for word in run.words if heard and heard[0][0] - SLACK <= word[0] <= heard[-1][0] + SLACK or
           start <= word[0] < end]
    first = next((n for n, (time, _) in enumerate(old) if time >= start), len(old))
    last = next((n for n, (time, _) in enumerate(old) if time >= end), len(old))
    codes = SequenceMatcher(None, [_bare(word) for _, word in old], [_bare(word) for _, word in heard],
                            autojunk=False).get_opcodes()
    one = _counterpart(codes, heard, first, start, True)
    two = max(one, _counterpart(codes, heard, last, end, False))
    low = old[first - 1][0] + SHORT if first else min(run.start, start)
    high = old[last][0] if last < len(old) else max(run.end, end)
    words = heard[one:two]
    # Beside it nothing was known, so there are no words that say where it ends.
    words = [word for word in words if (first or word[0] >= low - CLOSE) and (last < len(old) or word[0] < high + 0.3)]
    # Two words that are written as one now, such as man-child, of which only one was asked for.
    for at, beside, part in ((0, old[first - 1] if first else None, 0), (-1, old[last] if last < len(old) else None, -1)):
        parts = words[at][1].split("-") if words and beside else []
        if len(parts) > 1 and _bare(parts[part]) == _bare(beside[1]):
            words[at] = words[at][0], "-".join(parts[1:] if part == 0 else parts[:-1])
    words = apart([(min(max(time, low), max(low, high - SHORT)), word) for time, word in words])
    words = [(min(max(time, low), high), word) for time, word in words]
    if not words:
        return Run(start, end)
    return Run(min(start, words[0][0]), min(high, max(end, words[-1][0] + 0.01)), words, guessed)


def in_pause(place, pauses):
    """Otherwise a word could be cut in two here."""
    return any(pause.start - 0.05 <= place <= pause.end + 0.05 for pause in pauses or ())


def _joined(one, two):
    """Two runs that overlap, where two begins later. They meet at words that both of them heard."""
    middle, guessed = (two.start + one.end) / 2, one.guessed or two.guessed

    def beside(n, m):
        """How many words in a row are the same in both runs, right before and right after these two: up to SAME each way."""
        count = 0
        for way in (-1, 1):
            for far in range(1, SAME + 1):
                here, there = n + way * far, m + way * far
                if not (0 <= here < len(one.words) and 0 <= there < len(two.words)
                        and _bare(one.words[here][1]) == _bare(two.words[there][1])):
                    break
                count += 1
        return count

    # A word that is said twice in a row, as in no, no, is close to both of them in the other run. The words beside it
    # tell which of the two it is, and then the time. Otherwise one of them would be there once more, or not at all.
    both = [(abs(time - middle), -beside(n, m), abs(time - other), n, m)
            for n, (time, word) in enumerate(one.words) if time >= two.start - CLOSE
            for m, (other, same) in enumerate(two.words[:TAIL]) if abs(time - other) <= CLOSE and _bare(word) == _bare(same)]
    if both:
        *_, n, m = min(both)
        return Run(one.start, two.end, one.words[:n + 1] + [(max(one.words[n][0], t), w) for t, w in two.words[m + 1:]], guessed)
    near = [n for n, (time, _) in enumerate(one.words) if time >= two.start - SLACK][-TAIL:]
    first = near[0] if near else len(one.words)
    tail = [_bare(word) for _, word in one.words[first:]]
    head = [_bare(word) for time, word in two.words[:TAIL] if time <= one.end + SLACK]
    matches = [match for match in SequenceMatcher(None, tail, head, autojunk=False).get_matching_blocks() if match.size >= SAME
               and (guessed or abs(one.words[first + match.a][0] - two.words[match.b][0]) <= NEAR)]
    if matches:
        match = max(matches, key=lambda match: match.size)
        words = one.words[:first + match.a + match.size]
        last = words[-1][0]
        words = words + [(max(last, time), word) for time, word in two.words[match.b + match.size:]]
    else:
        words = [w for w in one.words if w[0] < middle] + [w for w in two.words if w[0] >= middle]
    return Run(one.start, two.end, words, guessed)


class Transcript:
    def __init__(self, runs=()):
        self.runs = list(runs)      # in order, and they do not overlap

    def add(self, start, end, text, pauses=(), begins_well=False, last=False):
        """What was heard in a piece. What was known already stays. Says whether anything is new.

        The words at its edges can be cut in two, so they are left out, unless it begins_well or is the last of the book.
        """
        words, known = getattr(text, "words", None), bool(pauses)
        # Only those nearby, because a long book has thousands of them.
        pauses = pauses and pauses[max(0, bisect_right(pauses, start - AROUND, key=lambda pause: pause.end) - 1):
                                   bisect_right(pauses, end + AROUND, key=lambda pause: pause.start) + 1]
        if not text.strip() or sound_in(start, end, pauses) < LEAST:
            new = Run(start, end)
        elif words is None:
            text = " ".join(word for word, in spoken([(word,) for word in text.split()]))
            new = Run(start, end, timed(text, start, end, pauses), True)
        else:
            new = Run(start, end, said_once(without_music(
                [word for word in fitted(spoken(words), start, pauses) if word[0] < end], start, end, pauses), pauses))
            if len(new.words) > 2 and new.words[0][0] < start + EDGE[0] and start > 0 and not (
                    begins_well or in_pause(start, pauses)):
                del new.words[0]
                new.start = new.words[0][0]
            if len(new.words) > 2 and new.words[-1][0] > end - EDGE[1] and not last and not in_pause(end, pauses):
                new.end = new.words.pop()[0]
        added = self.join(new)
        for run in self._near(start, end):       # only now it is known how long nobody speaks after the last word of a piece
            if known and run.start < end and run.end > start:
                first = next((n for n, (time, _) in enumerate(run.words) if time >= start - SLACK), len(run.words))
                run.words[first:] = without_music(run.words[first:], run.words[first][0] if first < len(run.words) else start,
                                                  run.end, pauses, end)
        return added

    def join(self, new):
        """Another run, of which the words that were known already stay. Says whether anything is new."""
        start, end = new.start, new.end
        near = self._near(start, end)
        if any(run.start <= start + 0.01 and run.end >= end - 0.01 for run in near):
            return False
        kept, first = [], bisect_left(self.runs, start - 1, key=lambda run: run.end)
        for run in near:
            if abs(run.end - new.start) < 0.05:
                new = Run(run.start, new.end, run.words + new.words, run.guessed or new.guessed)
            elif abs(run.start - new.end) < 0.05:
                new = Run(new.start, run.end, new.words + run.words, run.guessed or new.guessed)
            elif run.end <= new.start or run.start >= new.end:
                kept.append(run)
            elif run.start < new.start:
                new = _joined(run, new)
            elif run.end > new.end:
                new = _joined(new, run)
            # What is left is a run inside the new one, which has the words around it too.
        self.runs[first:first + len(near)] = sorted([*kept, new], key=lambda run: run.start)
        return True

    def _near(self, start, end):
        """The runs that can touch this stretch."""
        return self.runs[bisect_left(self.runs, start - 1, key=lambda run: run.end):
                         bisect_right(self.runs, end + 1, key=lambda run: run.start)]

    def add_heard(self, memory, pauses=()):
        """What finding chapters by listening heard: {engine: {Spot: Heard}}. The last engine is the best one."""
        new = False
        for name in reversed(list(memory)):
            if name not in ("voiceless", "language", "gaps"):       # these are no texts
                for spot, text in sorted(memory[name].items(), key=lambda item: item[0].listen):
                    new |= self.add(spot.listen, spot.listen + spot.length, text, pauses, begins_well=True)
        return new

    def taken(self, start, end):
        """What is known from start to end, as runs that end there."""
        return [Run(max(run.start, start), min(run.end, end), [word for word in run.words if start <= word[0] < end],
                    run.guessed)
                for run in self.between(start, end)]

    def put(self, start, end, runs=()):
        """These runs instead of what is known from start to end."""
        kept = []
        for run in [*self.taken(float("-inf"), start), *runs, *self.taken(end, float("inf"))]:
            if kept and run.start - kept[-1].end < 0.001:
                kept[-1] = Run(kept[-1].start, run.end, kept[-1].words + run.words, kept[-1].guessed or run.guessed)
            elif run.end - run.start > 0.001:
                kept.append(run)
        self.runs = kept

    def at(self, place):
        """The run at this place, or None."""
        row = bisect_right(self.runs, place, key=lambda run: run.start) - 1
        return self.runs[row] if row >= 0 and place < self.runs[row].end else None

    def between(self, start, end):
        return [run for run in self.runs if run.end > start and run.start < end]

    def as_list(self):
        return [[round(run.start, 3), round(run.end, 3), run.words, *([True] if run.guessed else [])] for run in self.runs]

    @classmethod
    def from_list(cls, runs):
        return cls(Run(start, end, [(time, word) for time, word in words], bool(guessed)) for start, end, words, *guessed in runs)
