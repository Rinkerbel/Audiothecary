"""Finds the chapters of a book by what is said after its long pauses. No window code in here.

Something else turns the speech into text, see speech.py. Only a few seconds after every long pause are
looked at, because a whole book would take hours.
"""

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from converter.audio.chapter_names import words

CLIP = 8                # seconds after a pause
BEFORE = 0.4            # seconds of the pause that come along
PER_HOUR, FEWEST_SPOTS = 30, 40
LONG_PAUSE, SHORT_PAUSE = 0.9, 0.6      # seconds, for the first time and for what is still missing
MORE_SPOTS = 90         # in all gaps together
ROUND = 40              # places at a time. A round without anything new is the last one
FEWEST = 3              # chapters. With less, it was chance
THE_END = 15 * 60       # seconds at the end of the book in which it looks for the credits
END_SPOTS = 25
OPENING = 3             # seconds before the first chapter that are no chapter of their own
BEGINNING = 60          # seconds in which also shorter pauses count, because of what comes before chapter 1
ALIKE = 0.8             # how much what was heard must be like a name in the list, because names are misheard

_CHAPTER = ("chapter", "chapitre", "kapitel", "hoofdstuk", "capítulo", "capitulo", "capitolo", "rozdział", "kapittel",
            "luku", "глава")
_PART = ("part", "book", "partie", "teil", "deel", "parte", "libro", "buch", "boek", "del", "section")
_SPECIAL = ("prologue", "epilogue", "introduction", "foreword", "preface", "afterword", "interlude", "author's note",
            "acknowledgements", "acknowledgments", "appendix", "prolog", "epilog", "vorwort", "nachwort", "einleitung",
            "proloog", "epiloog", "voorwoord", "nawoord", "inleiding", "épilogue", "avant-propos", "postface",
            "prólogo", "epílogo", "introducción", "prologo", "epilogo", "introduzione", "about the author", "dedication",
            "glossary", "postscript", "dramatis personae", "cast of characters", "over de auteur", "über den autor")
# What is said after the last chapter. Not "thank you for listening", because Whisper makes that up in silence, and
# nothing that a character in the book could easily say.
_THING = r"(?:audio ?book|book|recording|reading|program(?:me)?|production|presentation)"
_ENDING = re.compile(
    r"(?:the end|fin|ende|einde)\s*(?:[.!]|$)"
    r"|(?:this is )?(?:the )?end of (?:(?:the|this) )?" + _THING + r"\b"
    r"|(?:this is the )?end of (?!(?:side|tape|cassette|dis[ck]|cd|reel|part|chapter|story|discussion)\b)"
    r"[^.,;!?]{3,60}(?:[.,]|$)"
    r"|(?:this|that|which) concludes\b|(?:and )?(?:so|here|thus) ends (?:the|this) " + _THING +
    r"|this has been (?:an?|the) (?:\w+ ){0,3}" + _THING +
    r"|you(?: have|'ve|’ve) (?:just )?been listening to\b|you(?: have|'ve|’ve) just heard\b"
    r"|(?:\w+ ){0,4}hopes? (?:that )?you(?: have|'ve|’ve)? enjoyed (?:this|the|our|listening)\b"
    r"|this " + _THING + r" (?:was|is|has been) (?:produced|recorded|copyright|narrated|read)\b"
    r"|(?:text |recording |production )?copyright (?:\d|by|nineteen|two thousand)"
    r"|(?:recorded|produced|narrated) (?:by|at|for)\b"
    r"|(?:dit was|u luisterde naar|je luisterde naar) (?:het|de|een) (?:luister)?boek\b|sie hörten\b"
    r"|vous (?:avez écouté|venez d'écouter)\b", re.IGNORECASE)


def _numbers():
    """How numbers up to 199 are said in English, and up to 99 in Dutch, German, French and Spanish."""
    found = {}
    for number in range(1, 200):
        text = words(number).lower()
        found[text], found[text.replace("-", " ")] = number, number
        found[text.replace("hundred ", "hundred and ")] = number
        if number >= 100:
            found["a" + text[3:]] = number
    ones = {
        "nl": "een twee drie vier vijf zes zeven acht negen tien elf twaalf dertien veertien vijftien zestien zeventien "
              "achttien negentien",
        "de": "eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn sechzehn siebzehn "
              "achtzehn neunzehn",
        "fr": "un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize dix-sept dix-huit "
              "dix-neuf",
        "es": "uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciséis diecisiete "
              "dieciocho diecinueve"}
    tens = {"nl": "twintig dertig veertig vijftig zestig zeventig tachtig negentig",
            "de": "zwanzig dreißig vierzig fünfzig sechzig siebzig achtzig neunzig",
            "fr": "vingt trente quarante cinquante soixante", "es": "veinte treinta cuarenta cincuenta sesenta setenta "
            "ochenta noventa"}
    for language, text in ones.items():
        one = text.split()
        for number, name in enumerate(one, 1):
            found.setdefault(name, number)
        for ten, name in enumerate(tens[language].split(), 2):
            found.setdefault(name, ten * 10)
            for number in range(1, 10):
                unit = one[number - 1]
                said = {"nl": unit + ("ën" if unit.endswith("e") else "en") + name,
                        "de": ("ein" if number == 1 else unit) + "und" + name,
                        "fr": f"{name} et un" if number == 1 else f"{name}-{unit}",
                        "es": f"{name} y {unit}" if ten > 2 else "veinti" + unit}[language]
                found.setdefault(said, ten * 10 + number)
                found.setdefault(said.replace("-", " "), ten * 10 + number)
    found["één"] = 1
    for number in range(20, 70, 10):        # both ways of writing it
        name = tens["fr"].split()[number // 10 - 2]
        found[f"{name}-et-un"] = found[f"{name} et un"] = number + 1
    french = ones["fr"].split()
    for number in range(10, 20):
        found.setdefault(f"soixante-{french[number - 1]}", 60 + number)
        found.setdefault(f"quatre-vingt-{french[number - 1]}", 80 + number)
    for number in range(1, 10):
        found.setdefault(f"quatre-vingt-{french[number - 1]}", 80 + number)
    found["quatre-vingts"], found["soixante et onze"] = 80, 71
    return found


NUMBERS = _numbers()
_NUMBER = r"\d{1,3}|" + "|".join(sorted(map(re.escape, NUMBERS), key=len, reverse=True))
_ROMAN = r"[IVX]{1,7}"
_HEADED = re.compile(rf"\b({'|'.join(map(re.escape, _CHAPTER))})\s+(?:number\s+)?(?:({_NUMBER})\b|(?-i:({_ROMAN}))\b)", re.IGNORECASE)
_PARTED = re.compile(rf"\b({'|'.join(map(re.escape, _PART))})\s+(?:number\s+)?(?:({_NUMBER})\b|(?-i:({_ROMAN}))\b)", re.IGNORECASE)
_ALONE = re.compile(rf"({_NUMBER})\s*(?:[.:!,]|$)", re.IGNORECASE)
_NAMED = re.compile(rf"({'|'.join(map(re.escape, _SPECIAL))})\s*(?:[.:!,]|$)", re.IGNORECASE)
_SMALL = {"a", "an", "the", "of", "and", "in", "on", "at", "to", "for", "from", "with", "or", "by", "as", "de", "het",
          "een", "van", "en", "der", "die", "das", "und", "le", "la", "les", "du", "des", "et", "el", "los", "y"}


@dataclass(frozen=True)
class Heading:
    name: str               # how it is written
    number: int = 0         # 0 for one without a number, such as the epilogue
    sure: bool = True       # False if only a number was heard


@dataclass(frozen=True)
class Spot:
    listen: float           # where the clip starts
    mark: float             # where the chapter would start


@dataclass
class Result:
    chapters: list          # (start, name)
    doubtful: list          # their starts
    missing: list           # numbers that were not heard
    note: str = ""
    heard: list = field(default_factory=list)   # (time, text) of every place


def _value(digits, letters):
    if letters:
        total, before = 0, 0
        for letter in reversed(letters):
            value = {"I": 1, "V": 5, "X": 10}[letter]
            total, before = total + (value if value >= before else -value), max(value, before)
        return total
    return int(digits) if digits.isdecimal() else NUMBERS[digits.lower()]


def _title(text):
    """The name of a chapter that comes right after its number, or an empty text.

    Speech recognition writes a title with capitals, so an ordinary first sentence is not taken for one.
    """
    sentence = re.match(r"[\s.:,!–—-]*([^.!?]{2,70})([.!?]|$)", text)
    if not sentence or not sentence[2] or not text[sentence.end():].strip():
        return ""       # the clip ends here, so nobody knows whether it goes on
    title = sentence[1].strip(" ,:;-–—\"“”")
    important = [word for word in re.findall(r"[^\W\d_][\w'’]*", title) if word.lower() not in _SMALL]
    if not important or len(title.split()) > 9 or sum(word[0].isupper() for word in important) < len(important):
        return ""
    # "He ran." has capitals too, but it is a sentence.
    if re.match(r"(?:I|he|she|it|they|we|you|there|this|that)\b", title, re.IGNORECASE):
        return ""
    return title


def _clean(text):
    return " ".join(re.sub(r"\[[^\]]*\]|\([^)]*\)|♪", " ", text).split()).strip(" -–—\"“”")


class Words:
    """What announces a chapter: the usual words, and those of the user."""

    def __init__(self, own=()):
        own = sorted({word.strip().lower() for word in own if word.strip()}, key=len, reverse=True)
        self.numbered, self.alone = _HEADED, _NAMED
        if own:
            also = "|".join(map(re.escape, own))
            self.numbered = re.compile(_HEADED.pattern.replace(r"\b(", rf"\b({also}|", 1), re.IGNORECASE)
            self.alone = re.compile(_NAMED.pattern.replace("(", f"({also}|", 1), re.IGNORECASE)

    def heading(self, text):
        """The Heading that this text begins with, or None."""
        text = _clean(text)
        start = text[:90]
        chapter, part = self.numbered.search(start), _PARTED.match(start)
        if chapter and chapter.start() > 60:
            chapter = None
        if chapter:         # not "In chapter 3 we saw" or "He read the chapter five times"
            before = start[:chapter.start()].rstrip(" \"“”")
            if before and before[-1] not in ".:,;!?–—-" and not (part and part.end() >= len(before)):
                chapter = None
        if chapter:
            number = _value(chapter[2], chapter[3])
            name = f"{chapter[1].capitalize()} {number}"
            if part and part.end() <= chapter.start():
                name = f"{part[1].capitalize()} {_value(part[2], part[3])}, {name}"
            title = _title(text[chapter.end():])
            return Heading(f"{name}: {title}" if title else name, number)
        if named := self.alone.match(start):
            return Heading(named[1].capitalize())
        if part and re.match(r"\s*(?:[.:!,]|$)", start[part.end():]):
            title = _title(text[part.end():])
            name = f"{part[1].capitalize()} {_value(part[2], part[3])}"
            return Heading(f"{name}: {title}" if title else name)
        if alone := _ALONE.match(start):
            number = _value(alone[1], None)
            title = _title(text[alone.end():])
            return Heading(f"Chapter {number}: {title}" if title else f"Chapter {number}", number, False)
        return None


heading = Words().heading


def _bare(text):
    return re.findall(r"\w+", text.lower().replace("'", "").replace("’", ""))


def _likeness(one, other):
    return SequenceMatcher(None, " ".join(one), " ".join(other), autojunk=False).ratio()


class Names:
    """A list with the names of all chapters, such as that of an e-book. It finds them in what was heard."""

    def __init__(self, names, words=None):
        self.names, self.words = list(names), words or Words()
        self.titles, self.numbers, count = [], {}, 0
        for place, name in enumerate(self.names):
            head = self.words.heading(name + ".")
            special = bool(head and not head.number)
            own = head.number if head and head.number and (head.sure or re.match(r"\W*\d", name)) else 0
            if own:
                name = re.sub(rf"^.*?\b(?:{_NUMBER}|{_ROMAN})\b", "", name, count=1, flags=re.IGNORECASE)
            count = own or count + (not special)
            self.titles.append(_bare(name))
            if own or not special:
                # Twice the same number, as in a book whose parts count from one again, says nothing.
                self.numbers[count] = None if count in self.numbers else place

    def find(self, text):
        """A Heading whose number is the place in the list, from 1, or None."""
        text = _clean(text)[:200]
        sentences = [_bare(part) for part in re.split(r"[.:;,!?–—]+", text)]
        sentences = [part for part in sentences if part][:5]
        spoken = _bare(text)
        head = self.words.heading(text)
        best, place = 0, None
        for number, title in enumerate(self.titles):
            if not title:
                continue
            # A short title must be a sentence of its own, because its words can also begin an ordinary one.
            tries = sentences if len(title) < 3 else [*sentences, *(
                spoken[first:first + len(title)] for first in range(min(8, len(spoken))))]
            alike = max((_likeness(title, part) for part in tries), default=0)
            if head and head.number and self.numbers.get(head.number) == number:
                alike += 0.2
            if alike > best:
                best, place = alike, number
        if place is not None and best >= ALIKE:
            return Heading(self.names[place], place + 1)
        if head and head.number and (place := self.numbers.get(head.number)) is not None:
            return Heading(self.names[place], place + 1, head.sure and not self.titles[place])
        return None


# ---------------------------------------------------------------- where to listen

def _spot(pause):
    return Spot(max(0, pause.end - BEFORE), pause.mark)


def first_spots(pauses, duration):
    """The start of the book and its longest pauses, the longest first."""
    most = max(FEWEST_SPOTS, round(duration / 3600 * PER_HOUR))
    long = sorted((pause for pause in pauses if pause.length >= LONG_PAUSE and pause.end < duration - 5),
                  key=lambda pause: -pause.length)
    spots = [_spot(pause) for pause in long if pause.mark >= 3]
    early = [_spot(pause) for pause in pauses if 3 <= pause.mark < min(BEGINNING, duration - 5)
             and pause.length >= SHORT_PAUSE][:10]
    return list(dict.fromkeys([Spot(0, 0), *early, *spots]))[:most]


def expected(duration):
    """How many places it will listen to: the fewest and the most, about."""
    most = max(FEWEST_SPOTS, round(duration / 3600 * PER_HOUR))
    return min(most, 2 * ROUND) + END_SPOTS, most + MORE_SPOTS + END_SPOTS


def gaps(chain, duration):
    """(from, to, numbers) where chapters are missing between those that were found."""
    found, before, begin = [], 0, 0
    for start, head in chain:
        if head.number > before + 1:
            found.append((begin, start, list(range(before + 1, head.number))))
        before, begin = head.number, start
    return found


def more_spots(pauses, chain, heard, duration):
    """Shorter pauses in the gaps, without those that were listened to."""
    found = []
    for begin, end, numbers in gaps(chain, duration):
        inside = [pause for pause in pauses if begin + 5 < pause.mark < end - 5 and pause.length >= SHORT_PAUSE]
        new = [spot for spot in map(_spot, sorted(inside, key=lambda pause: -pause.length)) if spot not in heard]
        found += new[:15 * len(numbers)]
    length = {pause.mark: pause.length for pause in pauses}
    return sorted(found, key=lambda spot: -length[spot.mark])[:MORE_SPOTS]


# ---------------------------------------------------------------- what belongs together

def chain_of(hits):
    """Of all (start, Heading) with a number, those that count up. The text of a book has other numbers too."""
    hits = sorted((hit for hit in hits if hit[1].number), key=lambda hit: hit[0])
    best = []           # for every hit: (value, the one before)
    for index, (_, head) in enumerate(hits):
        gain = 1 if head.sure else 0.3
        value, before = gain - 0.05 * min(head.number - 1, 10), None
        for earlier in range(index):
            step = head.number - hits[earlier][1].number
            if step == 1:
                more = 0.5
            elif step > 1:
                more = -0.15 * min(step - 1, 8)
            elif head.number == 1 and head.sure and hits[earlier][1].number > 2:
                more = -0.5         # a new part that counts from one again
            else:
                continue
            if best[earlier][0] + gain + more > value:
                value, before = best[earlier][0] + gain + more, earlier
        best.append((value, before))
    chain, at = [], max(range(len(best)), key=lambda n: best[n][0]) if best else None
    while at is not None:
        chain.append(hits[at])
        at = best[at][1]
    chain.reverse()
    # A number alone only counts next to its neighbour.
    numbers = [head.number for _, head in chain]
    return [hit for place, hit in enumerate(chain) if hit[1].sure
            or place and numbers[place - 1] == hit[1].number - 1
            or place + 1 < len(chain) and numbers[place + 1] == hit[1].number + 1]


def _once(hits):
    """Without those that heard the same as the next one, because a piece goes on after the next pause."""
    hits = sorted(hits, key=lambda hit: hit[0])
    return [hit for hit, later in zip(hits, [*hits[1:], None])
            if not (later and hit[1].number and hit[1].number == later[1].number and later[0] - hit[0] < CLIP
                    and not _PARTED.match(hit[1].name))]


def result_of(hits, duration, names=()):
    """The chapters of (start, Heading) pairs. With names, the numbers are places in that list."""
    chain = chain_of(_once(hits))
    if len(chain) < FEWEST:
        return Result([], [], [], "No chapters were heard. The reader may not announce them.")
    others = [(start, head) for start, head in hits if not head.number]
    found = sorted({start: head for start, head in [*others, *chain]}.items())
    after_gap = {end for _, end, _ in gaps(chain, duration)}
    doubtful = [start for start, head in found if not head.sure or start in after_gap]
    chapters = [(start, head.name) for start, head in found]
    if chapters[0][0] <= OPENING:
        doubtful = [0 if start == chapters[0][0] else start for start in doubtful]
        chapters[0] = (0, chapters[0][1])
    else:
        chapters.insert(0, (0, "Opening"))
    missing = [number for _, _, numbers in gaps(chain, duration) for number in numbers]
    if names:
        missing += range(chain[-1][1].number + 1, len(names) + 1)
    note = f"{len(chapters)} chapters were found."
    if missing:
        told = [names[number - 1] if names else str(number) for number in missing]
        note += f" Not heard: {', '.join(told[:12])}" + (" and more." if len(told) > 12 else ".")
    return Result(chapters, doubtful, missing, note)


def is_ending(text):
    """Whether this is what comes after the last chapter, such as "This concludes" or "You have been listening to"."""
    return bool(_ENDING.match(_clean(text)))


def end_spots(pauses, last, duration):
    """The longest pauses near the end of the book, where the last chapter may end."""
    inside = [pause for pause in pauses if max(last + 20, duration - THE_END) < pause.mark < duration - 1
              and pause.length >= SHORT_PAUSE]
    return [_spot(pause) for pause in sorted(inside, key=lambda pause: -pause.length)[:END_SPOTS]]


def find(pauses, duration, hear, progress=lambda text, share: None, words=(), names=()):
    """Listens where it is worth it. hear(spots, progress) gives the text for each of them.

    words are more words that announce a chapter. names is a list with the names of all chapters, if there is one.
    """
    words, spots = Words(words), first_spots(pauses, duration)
    listed = Names(names, words) if names else None
    heard, texts = set(), []

    def hits(by):
        return [(mark, head) for mark, text in texts if (head := by(text))]

    def listen(places, text):
        places = sorted(places, key=lambda spot: spot.mark)     # so that a file is read in order
        said = hear(places, lambda share: progress(text, share))
        heard.update(places)
        texts.extend((spot.mark, " ".join(text.split())) for spot, text in zip(places, said))

    def chain():
        """What was found so far: with the list, if it seems to be of this book."""
        plain = chain_of(_once(hits(words.heading)))
        ours = chain_of(_once(hits(listed.find))) if listed else []
        return (ours, True) if len(ours) >= FEWEST and len(ours) >= len(plain) / 2 else (plain, False)
    # The pauses between chapters are among the longest, so usually the first rounds are enough.
    rounds = -(-len(spots) // ROUND)
    for number in range(rounds):
        before = len(chain()[0])
        listen(spots[number * ROUND:(number + 1) * ROUND],
               f"Listening after the longest pauses, round {number + 1} of at most {rounds}")
        if FEWEST <= before >= len(chain()[0]):
            break
    links, with_list = chain()
    if len(links) >= FEWEST and (more := more_spots(pauses, links, heard, duration)):
        listen(more, f"Last round: looking for missing chapters in {len(more)} places")
        links, with_list = chain()
    result = (result_of(hits(listed.find), duration, listed.names) if with_list
              else result_of(hits(words.heading), duration))
    if listed and not with_list and result.chapters:
        result.note += " They did not match the list of names, so these are as they were heard."
    if result.chapters:
        last = result.chapters[-1][0]
        if new := [spot for spot in end_spots(pauses, last, duration) if spot not in heard]:
            listen(new, "Looking for the end of the last chapter")
        end = next((mark for mark, text in sorted(texts)
                    if mark > max(last + 20, duration - THE_END) and is_ending(text)), None)
        if end is not None:
            result.chapters.append((end, "End credits"))
            result.note = f"{len(result.chapters)} chapters were found.{result.note.partition('.')[2]}"
    result.heard = sorted(texts)
    return result
