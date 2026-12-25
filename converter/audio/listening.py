"""Finds the chapters of a book by what is said after its long pauses. No window code in here.

Something else turns the speech into text, see speech.py. Only a few seconds after every long pause are
looked at, because a whole book would take hours.
"""

import math
import re
from bisect import bisect_left
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from statistics import median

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
LONG, STEP = 28, 24     # seconds of a piece when a whole stretch is searched, and from one to the next. They overlap
TITLED = 0.5            # of the chapters with a number must seem to have a title, otherwise these are first sentences
SURELY_TITLED = 0.65     # from here on, a short sentence without capitals after the number is a title too
WITH_TITLE = 15         # seconds of a clip in which a longer title ends
AFTER_TITLE = 1.1       # seconds of silence that end a title, also if the text has no full stop there. It is also longer
                        # than the one after the number: without titles, that one is the longest
TITLE_WITHIN = 25       # seconds from the start of a chapter in which that silence begins
MOST_WORDS = 16         # of a title that ends in such a silence
LED_WITHIN = 20         # seconds between a name and the number that is said after it, at most
AS_LONG = 0.7           # of the usual pause before a chapter: a shorter one is not before a chapter
NAME_ALONE = 0.9        # the same for a name without any number
EPIGRAPH = 2.5          # seconds of silence before the quote at the start of a book
EPIGRAPH_WITHIN = 240   # seconds from the start of the book in which it begins
LONGEST_EPIGRAPH = 120  # seconds
SILENT = "‖"            # stands for that silence in what was heard
LONGER = SILENT * 2     # the same, if it is longer than the pause before what was heard
_LINE = "\u200b"        # nobody sees this. It follows a full stop that only stands for a new line
GRID = 2                # seconds between the places where such a piece is then looked at closely
MOST_THROUGH = 6 * 3600 # seconds that are searched like that in one book, at most
MUSIC = 2               # seconds without speech that can be music between chapters
ANNOUNCED = 3           # seconds in which "Chapter 12" is said, before the silence after it
NEAR = 60               # seconds from a chapter that the book has, in which its real start is looked for
ALIKE = 0.8             # how much what was heard must be like a name in the list, because names are misheard

_CHAPTER = ("chapter", "chapitre", "kapitel", "hoofdstuk", "capítulo", "capitulo", "capitolo", "rozdział", "kapittel",
            "luku", "глава")
_PART = ("part", "book", "partie", "teil", "deel", "parte", "libro", "buch", "boek", "del", "section", "story", "side story",
         "bonus story", "interlude")
_SPECIAL = ("prologue", "epilogue", "introduction", "foreword", "preface", "afterword", "interlude", "author's note",
            "acknowledgements", "acknowledgments", "appendix", "prolog", "epilog", "vorwort", "nachwort", "einleitung",
            "proloog", "epiloog", "voorwoord", "nawoord", "inleiding", "épilogue", "avant-propos", "postface",
            "prólogo", "epílogo", "introducción", "prologo", "epilogo", "introduzione", "about the author", "dedication",
            "glossary", "extra chapter", "bonus chapter", "final chapter", "side story", "bonus story", "final story",
            "intermission", "epigraph", "translator's note", "a note from the translator", "a note from the author",
            "a note on the translation", "postscript", "dramatis personae", "cast of characters", "over de auteur",
            "über den autor", "auxiliary chapter", "auxiliary story", "auxiliary")
# Speech recognition also writes "Afterward". That is an ordinary word too, so it must stand alone before a silence.
_AFTERWORD = re.compile(r"afterwards?\b(?=\W*(?:‖|$))|afterword\b(?=\s+(?:by|from)\b)", re.IGNORECASE)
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
# What is said around a book, which is neither its text nor the name of a chapter.
_CREDITS = re.compile(r"\b(?:(?:narrated|read|performed|translated|translation|written|produced|recorded|published|directed|"
                      r"illustrat\w+) by|presents?|copyright|audible|audio|audiobook|thank|thanks|productions?|recording|"
                      r"all rights)\b", re.IGNORECASE)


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
# "Eighth" after a number is the date on which the chapter begins, not its title.
_ORDINAL = re.compile(r"(?:the )?(?:\d+(?:st|nd|rd|th)|(?:(?:twen|thir)ty[- ])?(?:first|second|third|fourth|fifth|sixth|seventh|"
                      r"eighth|ninth|tenth|eleventh|twelfth|\w+teenth|twentieth|thirtieth))", re.IGNORECASE)
_NUMBER = r"\d{1,3}|" + "|".join(sorted(map(re.escape, NUMBERS), key=len, reverse=True))
_ROMAN = r"[IVX]{1,7}"
_HEADED = re.compile(rf"\b({'|'.join(map(re.escape, _CHAPTER))})\s+(?:number\s+)?(?:({_NUMBER})\b|(?-i:({_ROMAN}))\b)", re.IGNORECASE)
_PARTED = re.compile(rf"\b({'|'.join(map(re.escape, _PART))})\s+(?:number\s+)?(?:({_NUMBER})\b|(?-i:({_ROMAN}))\b)", re.IGNORECASE)
_ALONE = re.compile(rf"({_NUMBER})\s*(?:[.:!,{SILENT}]|$)", re.IGNORECASE)
_NAMED = re.compile(rf"({'|'.join(map(re.escape, _SPECIAL))})\s*(?:[.:!,{SILENT}]|$)", re.IGNORECASE)
_SMALL = {"a", "an", "the", "of", "and", "in", "on", "at", "to", "for", "from", "with", "or", "by", "as", "de", "het",
          "een", "van", "en", "der", "die", "das", "und", "le", "la", "les", "du", "des", "et", "el", "los", "y"}


ESTIMATED = "The name was heard, but not its exact start, so this time is an estimate."


@dataclass(frozen=True)
class Heading:
    name: str               # how it is written
    number: int = 0         # 0 for one without a number, such as the epilogue
    sure: bool = True       # False if only a number was heard
    bare: str = field(default="", compare=False)    # the name without the title, if it has a number and a title
    short: str = field(default="", compare=False)   # what follows the number, if it could be a title without capitals
    led: str = field(default="", compare=False)     # what was said before the number, if that can be the name


@dataclass(frozen=True)
class Spot:
    listen: float           # where the clip starts
    mark: float             # where the chapter would start
    length: float = CLIP


@dataclass
class Result:
    chapters: list          # (start, name)
    doubtful: dict          # start: why it is not sure
    missing: list           # numbers that were not heard
    note: str = ""
    heard: list = field(default_factory=list)   # (time, text) of every place
    right: list = field(default_factory=list)   # after a check: the starts where the name was heard

    def with_chapters(self, chapters, doubtful):
        """The same after the user changed something about the chapters."""
        starts = {start for start, _ in chapters}
        return replace(self, chapters=chapters, doubtful=doubtful, right=[start for start in self.right if start in starts])

    @property
    def not_heard(self):
        """The part of the note about missing chapters, which is still useful once these chapters are in the book."""
        return self.note[self.note.index("Not heard: "):] if self.missing and "Not heard: " in self.note else ""


def _value(digits, letters):
    if letters:
        total, before = 0, 0
        for letter in reversed(letters):
            value = {"I": 1, "V": 5, "X": 10}[letter]
            total, before = total + (value if value >= before else -value), max(value, before)
        return total
    return int(digits) if digits.isdecimal() else NUMBERS[digits.lower()]


def _title(text, strict=True):
    """The name of a chapter that comes right after its number, or an empty text.

    Speech recognition writes a title with capitals, so an ordinary first sentence is not taken for one. A very short
    one still can be, such as "Darkness.", so titled looks at all chapters together. Without strict, capitals do not
    matter.
    """
    if ended := _ended(text):
        return ended
    text = text.replace(SILENT, " ")
    sentence = re.match(rf"[\s.:,!–—{_LINE}-]*([^.!?]{{2,70}})([.!?]|$)", text)
    if not sentence or not sentence[2] or not text[sentence.end():].strip():
        return ""       # the clip ends here, so nobody knows whether it goes on
    title = sentence[1].strip(" ,:;-–—\"“”")
    if _ORDINAL.fullmatch(title):
        return ""
    important = [word for word in re.findall(r"[^\W\d_][\w'’]*", title) if word.lower() not in _SMALL]
    if not important or len(title.split()) > 9 or (
            strict and sum(word[0].isupper() for word in important) < len(important)):
        return ""
    # "He ran." has capitals too, but it is a sentence.
    if re.match(r"(?:I|he|she|it|they|we|you|there|this|that)\b", title, re.IGNORECASE):
        return ""
    return title


def _whole(text):
    """Without the full stops that only stand for a new line, because a long title can be on two lines."""
    return text.replace("." + _LINE, "")


def _ended(text):
    """The title that ends in a silence, or an empty text. After a title, readers wait longer than after the number, and
    that is clearer than the capitals and full stops that speech recognition writes or not."""
    first, silence, _ = text.lstrip(f" .:,!–—-{SILENT}{_LINE}").partition(SILENT)
    first = _whole(first).strip(" .,:;-–—\"“”")
    return first if silence and re.search(r"\w", first) and not _ORDINAL.fullmatch(first) and len(first.split()) <= MOST_WORDS else ""


def _capitals(title):
    """Whether speech recognition wrote this as a title."""
    important = [word for word in re.findall(r"[^\W\d_][\w'’]*", title) if word.lower() not in _SMALL]
    return bool(important) and all(word[0].isupper() for word in important)


def _led(text, begin, end):
    """The name before "Chapter 5", which is from begin to end in this text, or an empty text. Some readers say the name
    first. There is a silence between the two, or at least one after the number. The one before the name is longer."""
    before = text[:begin].rstrip(f" \"“”{_LINE}")
    if before.endswith(LONGER):
        return ""
    name = _whole(text[:begin]).strip(f" .,:;-–—\"“”{SILENT}")
    if not re.search(r"\w", name) or SILENT in name or len(name.split()) > MOST_WORDS or _PARTED.fullmatch(name):
        return ""
    if before[-1] == SILENT:
        return name
    silent = text[end:].lstrip(f" .:,!\"“”{_LINE}").startswith(SILENT)
    return name if silent and (before[-1] in ".,:;!?–—-" or _capitals(name)) else ""


def silences(pauses, begin, end):
    """The pauses in a stretch that can stand before or after a title: the first one, which is after the number, and those
    that are longer than it."""
    inside = pauses[bisect_left(pauses, begin, key=lambda pause: pause.start):
                    bisect_left(pauses, end, key=lambda pause: pause.start)]
    return [pause for pause in inside if pause.length >= AFTER_TITLE and (
        pause is inside[0] or pause.length > inside[0].length)]


def in_sentences(heard):
    """The text in one line. Speech recognition begins a new line after a title, often without a full stop."""
    lines = [line for line in (" ".join(line.split()) for line in heard.splitlines()) if line]
    return " ".join(line + "." + _LINE if later[:1].isupper() and line[-1].isalnum() else line
                    for line, later in zip(lines, [*lines[1:], ""]))


def with_silences(spot, heard, pauses):
    """The text of this place with SILENT where nobody speaks for as long as after a title."""
    text = in_sentences(heard)
    if not (words := getattr(heard, "words", None)):
        return text
    begin = spot.listen + BEFORE + 0.3      # if it begins with a silence, something was said before that was left out
    found = [(pause.start - spot.listen, pause.length) for pause in silences(pauses, begin, spot.listen + spot.length)]
    near = pauses[bisect_left(pauses, spot.listen + BEFORE - 0.05, key=lambda pause: pause.end):][:1]
    before = near[0].length if near and near[0].start <= spot.listen + BEFORE else math.inf
    signs = [LONGER if length > before else SILENT for _, length in found]
    parts, ended = [], text.split()
    if len(ended) != len(words):        # in a language without spaces
        ended = [word for *_, word in words]
    for (start, *_), word in zip(words, ended):
        # The time of a word after a pause is early, so it is inside the pause. The last one before it can be just inside.
        while found and start >= found[0][0] + 0.3:
            found.pop(0)
            parts.append(signs.pop(0))
        parts.append(word)
    return " ".join([*parts, *signs[:1]])


def _clean(text):
    return " ".join(re.sub(r"\[[^\]]*\]|\([^)]*\)|♪", " ", text).split()).strip(" -–—\"“”").lstrip(f" {SILENT}")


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
        chapter, part = self.numbered.search(text[:200]), _PARTED.match(start)
        led = ""
        if chapter:         # "The Lake. Part 1, Chapter 2" has a part between the name and the number
            own = next((found for found in _PARTED.finditer(text, 0, chapter.start())
                        if not text[found.end():chapter.start()].strip(f" .,:;-–—{SILENT}{_LINE}")), None)
            if led := _led(text, own.start() if own else chapter.start(), chapter.end()):
                part = own
        if chapter and chapter.start() > 60 and not led:
            chapter = None
        if chapter and not led:         # not "In chapter 3 we saw" or "He read the chapter five times"
            before = start[:chapter.start()].rstrip(f" \"“”{_LINE}")
            if before and before[-1] not in f".:,;!?–—-{SILENT}" and not (part and part.end() >= len(before)):
                chapter = None
        if chapter and (half := re.match(r"(?:\.| point )(\d|five)\b", text[chapter.end():], re.IGNORECASE)):
            rest = text[chapter.end() + half.end():]        # it belongs to no place in the count
            name = f"{chapter[1].capitalize()} {_value(chapter[2], chapter[3])}.{half[1].lower().replace('five', '5')}"
            return Heading(f"{name}: {title}" if (title := _title(rest)) else name, bare=name if title else "")
        if chapter:
            number = _value(chapter[2], chapter[3])
            name = f"{chapter[1].capitalize()} {number}"
            if part and part.end() <= chapter.start():
                name = f"{part[1].capitalize()} {_value(part[2], part[3])}, {name}"
            return self._with_title(name, number, True, text[chapter.end():], led)
        if after := _AFTERWORD.match(start):
            title = _ended(text[after.end():]) if after[0].lower() != "afterword" else ""
            return Heading(f"Afterword: {title}" if title else "Afterword", bare="Afterword" if title else "")
        if named := self.alone.match(start):
            name, title = named[1].capitalize(), _ended(text[named.end(1):])
            return Heading(f"{name}: {title}" if title else name, bare=name if title else "")
        if part and re.match(rf"\s*(?:[.:!,{SILENT}]|$)", start[part.end():]):
            title = _title(text[part.end():])
            name = f"{part[1].capitalize()} {_value(part[2], part[3])}"
            return Heading(f"{name}: {title}" if title else name, bare=name if title else "")
        if alone := _ALONE.match(start):
            number = _value(alone[1], None)
            return self._with_title(f"Chapter {number}", number, False, text[alone.end():])
        for found in re.finditer(rf"(?<=[\s{SILENT}])(?=\w)", text[:200]):
            if (named := self.alone.match(text, found.start())) and (led := _led(text, named.start(), named.end(1))):
                return Heading(named[1].capitalize(), led=led)
        return None

    @staticmethod
    def _with_title(name, number, sure, rest, led=""):
        title = _title(rest)
        return Heading(f"{name}: {title}" if title else name, number, sure, name if title else "",
                       "" if title else _title(rest, strict=False), led)


heading = Words().heading


def _shown(text):
    """What was heard, without the signs that are added to it here."""
    return " ".join(_whole(text).replace(SILENT, " ").split())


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
        sentences = [_bare(part) for part in re.split(rf"[.:;,!?–—{SILENT}]+", text)]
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
            return Heading(self.names[place], place + 1, led=head.led if head else "")
        if head and head.number and (place := self.numbers.get(head.number)) is not None:
            return Heading(self.names[place], place + 1, head.sure and not self.titles[place], led=head.led)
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


def after_last(chain, duration, count=0):
    """The same for what follows the last chapter that was found, if that is much longer than the chapters are.

    count is how many chapters there are, if that is known.
    """
    steps = [(later[0] - start) / max(1, later[1].number - head.number)
             for (start, head), later in zip(chain, chain[1:])]
    if not steps:
        return []
    start, last = chain[-1][0], chain[-1][1].number
    usual = median(steps)
    if count:
        numbers = range(last + 1, count + 1)
    else:       # only if it is clear, because a last chapter is often a little longer
        numbers = range(last + 1, last + max(2, round((duration - start) / usual))) \
            if duration - start > max(1.7 * usual, 1.2 * max(steps)) else ()
    return [(start, duration, list(numbers))] if numbers else []


def stretches(chain, duration, count=0):
    return gaps(chain, duration) + after_last(chain, duration, count)


def more_spots(pauses, chain, heard, duration, count=0):
    """Shorter pauses in the gaps, without those that were listened to."""
    found = []
    for begin, end, numbers in stretches(chain, duration, count):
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


def names_first(heads):
    """Whether this reader says the name of a chapter before its number. The last sentence of a chapter can also stand
    before a number, so most chapters must have one."""
    numbers = {head.number for head in heads if head.number and head.sure}
    led = {head.number for head in heads if head.number and head.led}
    return len(led) >= FEWEST and len(led) >= TITLED * len(numbers)


def _once(hits):
    """Without those that heard the same as the next one, because a piece goes on after the next pause. If the name comes
    first, the chapter begins there, so then it is the next one that goes."""
    hits = sorted(hits, key=lambda hit: hit[0])
    if names_first([head for _, head in hits]):
        found = []
        for start, head in hits:
            if not any(other.led and start - at < LED_WITHIN and other.number == head.number
                       and (head.number or (other.bare or other.name) == (head.bare or head.name))
                       for at, other in found[-4:]):
                found.append((start, head))
        return found
    hits = [hit for hit in hits if hit[1].number or not hit[1].led]
    return [hit for hit, later in zip(hits, [*hits[1:], None])
            if not (later and hit[1].number and hit[1].number == later[1].number and later[0] - hit[0] < CLIP
                    and hit[1].sure <= later[1].sure        # "Chapter 1", and then "One" at the start of its text
                    and not _PARTED.match(hit[1].name))]


def inside(text, by, only_sure=True, words=None):
    """(place in the text, Heading) of the sentences in a longer text that are headings. by finds one in a text.

    A capital is also enough, as in "to the town Chapter 4", because after music there is often no full stop.
    """
    found, words = [], words or Words()
    starts = {0, *(match.end() for match in re.finditer(rf"[.!?:;…{SILENT}]\W*\s", text)),
              *(match.start(1) for match in words.numbered.finditer(text) if text[match.start(1)].isupper())}
    for start in sorted(starts):
        head = by(text[start:start + 200])
        if head and head.number and (head.sure or not only_sure) and not any(head.number == other.number for _, other in found):
            found.append((start, head))
    return found


def share_of_titles(heads):
    """How many of the chapters with a number seem to have a title, from 0 to 1."""
    heads = [head for head in heads if head.number]
    return sum(bool(head.bare) for head in heads) / len(heads) if heads else 0


def titled(heads):
    """(names, how many titles were left out). A reader says the titles of all chapters or of none, so if only a few
    chapters seem to have one, those are first sentences. If nearly all have one, a short sentence is one too."""
    if names_first(heads):
        return [f"{head.bare or head.name}: {head.led}" if head.led else head.bare or head.name for head in heads], 0
    share = share_of_titles(heads)
    if share < TITLED:
        return [head.bare or head.name for head in heads], sum(bool(head.bare) for head in heads)
    return [f"{head.name}: {head.short}" if head.short and share >= SURELY_TITLED else head.name for head in heads], 0


def _why(head, lost, names=()):
    """Why a chapter is not sure. lost has the numbers that are missing before it, if there are any."""
    why = [] if head.sure else ["Only a number was heard here, without a word such as “chapter”."]
    if lost:
        what = f"“{names[lost[-1] - 1]}”" if names else f"Chapter {lost[-1]}"
        why.append(f"{what} was not heard before this one, so this may be that one.")
    return " ".join(why)


def result_of(hits, duration, names=()):
    """The chapters of (start, Heading) pairs. With names, the numbers are places in that list."""
    first = names_first([head for _, head in hits])
    hits = _once(hits) if first else [hit for hit in hits if hit[1].number or not hit[1].led]
    chain = chain_of(_once(hits))
    if len(chain) < FEWEST:
        return Result([], {}, [], "No chapters were heard. The reader may not announce them.")
    others = [(start, head) for start, head in hits if not head.number]
    found = sorted({start: head for start, head in [*others, *chain]}.items())
    after_gap = {end: numbers for _, end, numbers in gaps(chain, duration)}
    doubtful = {start: _why(head, after_gap.get(start), names) for start, head in found
                if not head.sure or start in after_gap}
    given, dropped = ([head.name for _, head in found], 0) if names else titled([head for _, head in found])
    chapters = [(start, name) for (start, _), name in zip(found, given)]
    if chapters[0][0] <= OPENING:
        doubtful = {0 if start == chapters[0][0] else start: why for start, why in doubtful.items()}
        chapters[0] = (0, chapters[0][1])
    else:
        chapters.insert(0, (0, "Opening"))
    missing = [number for _, _, numbers in gaps(chain, duration) for number in numbers]
    if names:
        missing += range(chain[-1][1].number + 1, len(names) + 1)
    note = f"{len(chapters)} chapters were found."
    if dropped:
        note += (f" {dropped} seemed to have a title, but the others have none, so "
                 f"{'that is' if dropped == 1 else 'those are'} probably the first sentence.")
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


def music_spots(voiceless, pauses, duration):
    """Where speech begins again without a real pause before it, such as after music. The longest first."""
    ends = [pause.end for pause in pauses if pause.length >= SHORT_PAUSE]
    most = max(FEWEST_SPOTS, round(duration / 3600 * PER_HOUR))
    found = []
    for part in sorted(voiceless, key=lambda part: -part.length):
        near = bisect_left(ends, part.end - 1)
        if part.length >= MUSIC and part.end < duration - 5 and not (near < len(ends) and ends[near] < part.end + 0.5):
            found.append(_spot(part))
    return found[:most]


@dataclass(frozen=True)
class Thorough:
    """How chapters are looked for that the pauses did not give.

    hear is what listens, which can be better than the usual one. voiceless(progress) gives the stretches without
    speech, or None if this computer cannot find them.
    """
    hear: object = None
    voiceless: object = None


def _links(plain, ours):
    """(the chapters, whether they are those of the list) from the hits without and with a list."""
    plain, ours = chain_of(_once(plain)), chain_of(_once(ours))
    with_list = len(ours) >= FEWEST and len(ours) >= len(plain) / 2
    return ours if with_list else plain, with_list


class _Search:
    """What was heard in one book, and what follows from it."""

    def __init__(self, pauses, duration, hear, progress, words, names):
        self.pauses, self.duration, self.hear, self.progress = pauses, duration, hear, progress
        self.words, self.listed = Words(words), None
        if names:
            self.listed = Names(names, self.words)
        self.heard, self.texts, self.unsure = set(), [], set()
        self.links, self.with_list = [], False

    def hits(self, by):
        return [(mark, head) for mark, text in self.texts if (head := by(text))]

    @property
    def by(self):
        return self.listed.find if self.with_list else self.words.heading

    @property
    def count(self):
        """How many chapters there are, or 0 if that is not known."""
        return len(self.listed.names) if self.with_list else 0

    def ask(self, places, text, hear=None):
        """[(Spot, what was heard)], without keeping it."""
        places = sorted(places, key=lambda spot: (spot.mark, spot.listen))      # so that a file is read in order
        said = (hear or self.hear)(places, lambda share: self.progress(text, share)) if places else []
        return [(spot, with_silences(spot, text, self.pauses)) for spot, text in zip(places, said)]

    def listen(self, places, text, hear=None):
        for spot, said in self.ask(places, text, hear):
            self.heard.add(spot)
            self.texts.append((spot.mark, said))
        self.look()

    def look(self):
        """What was found so far: with the list, if it seems to be of this book."""
        self.links, self.with_list = _links(self.hits(self.words.heading), self.hits(self.listed.find) if self.listed else [])

    def rounds(self, spots, text):
        """Until a round brings nothing new."""
        rounds = -(-len(spots) // ROUND)
        for number in range(rounds):
            before = len(self.links)
            self.listen(spots[number * ROUND:(number + 1) * ROUND], f"{text}, round {number + 1} of at most {rounds}")
            if FEWEST <= before >= len(self.links):
                break

    @property
    def names_first(self):
        return names_first([head for _, head in self.hits(self.by)])

    def usual(self):
        """How long the pause before a chapter usually is in this book, or 0."""
        length = {pause.mark: pause.length for pause in self.pauses}
        found = [length[start] for start, _ in self.links if start in length]
        return median(found) if len(found) >= FEWEST else 0

    def names_before(self):
        """Listens longer where a name can be so long that the number after it was not in the clip. Also before a number
        whose name was not heard."""
        if not self.names_first:
            return
        least, hits, places = AS_LONG * self.usual(), self.hits(self.by), {}
        known, starts = {mark for mark, _ in hits}, [start for start, head in _once(hits) if not head.led]
        parts = [*self.missing(), (-10, self.links[0][0] + 5, []), (self.links[-1][0], self.duration, [])]
        for pause in self.pauses:
            if pause.length >= least and pause.mark not in known and (
                    any(begin + 5 < pause.mark < end - 5 for begin, end, _ in parts)
                    or any(0 < start - pause.mark < LED_WITHIN for start in starts)):
                places[pause.mark] = Spot(max(0, pause.end - BEFORE), pause.mark, WITH_TITLE)
        said = self.ask(places.values(), f"Listening for longer names in {len(places)} places")
        for spot, text in said:
            if self.by(text):
                self.texts = [(mark, old) for mark, old in self.texts if mark != spot.mark] + [(spot.mark, text)]
        self.look()

    def only_names(self):
        """{start: name} of what comes after the last number and only has a name, such as an appendix. Its pause must be as
        long as those of the chapters, and the silence after it as that after a title."""
        heads = [head for _, head in self.links]
        if self.with_list or not (names_first(heads) or share_of_titles(heads) >= TITLED) or not (usual := self.usual()):
            return {}
        length, known = {pause.mark: pause.length for pause in self.pauses}, [mark for mark, _ in self.hits(self.by)]
        found = {}
        for mark, text in self.texts:
            text = _clean(text)
            name = _ended(text)
            if (mark > self.links[-1][0] + LED_WITHIN and length.get(mark, 0) >= NAME_ALONE * usual and len(name.split()) > 1
                    and _capitals(name) and not _CREDITS.search(name) and not is_ending(text)
                    and not any(abs(mark - other) < LED_WITHIN for other in known)):
                found[mark] = name
        return found

    def epigraph(self, first):
        """Where the quote before the first chapter begins, or None. Nobody says that it is one, so only its place tells:
        after a long pause, between the opening credits and the first chapter."""
        length, start = {pause.mark: pause.length for pause in self.pauses}, None
        for mark, text in sorted(dict(self.texts).items()):
            text = _clean(text)
            if mark >= first - 5 or not re.search(r"\w", text):
                continue
            name = _ended(text)
            if _CREDITS.search(text):
                start = None
            elif start is None and not (name and _capitals(name)) and length.get(mark, 0) >= EPIGRAPH and len(text.split()) >= 5:
                start = mark
        return start if start is not None and start < EPIGRAPH_WITHIN and first - start < LONGEST_EPIGRAPH else None

    def titles(self):
        """Listens longer where a title did not end within the clip: up to the silence after it, if there is one."""
        if self.with_list or self.names_first:
            return
        starts = {pause.mark: pause.end for pause in self.pauses}
        special = [(mark, head) for mark, head in self.hits(self.by) if not head.number]
        places, titled = [], share_of_titles([head for _, head in self.links]) >= TITLED
        for mark, head in [*self.links, *special] if self.links else ():
            if head.bare:
                continue
            begin = max(0, starts.get(mark, mark) - BEFORE)
            # The first silence can be that between the number and the title.
            until = [pause.start for pause in silences(self.pauses, begin + BEFORE, begin + TITLE_WITHIN)
                     if pause.start >= begin + CLIP][:1]
            if until:
                places.append(Spot(begin, mark, math.ceil(until[0] - begin + 1)))
            elif titled and head.number and not head.short:
                places.append(Spot(begin, mark, WITH_TITLE))
        said = {spot.mark: text for spot, text in self.ask(places, "Listening longer for the titles")}

        def better(mark, text):
            old, new = self.by(text), self.by(said.get(mark, ""))
            return said[mark] if old and new and new.number == old.number and (new.bare or new.short) else text
        self.texts = [(mark, better(mark, text)) for mark, text in self.texts]
        self.look()

    def missing(self):
        return stretches(self.links, self.duration, self.count) if len(self.links) >= FEWEST else []

    def announced(self):
        """Hears again only the first words, up to the silence after them, where chapters are missing, before the first one,
        where a prologue may be, and after the long pauses behind the last one, where an afterword may be. Speech
        recognition sometimes leaves out a short "Chapter 12" if a long silence and a sentence follow it."""
        enough = len(self.links) >= FEWEST
        parts = [*self.missing(), (-10, self.links[0][0] + 5, [])] if enough else [(-10, self.duration, [])]
        known, places = {mark for mark, _ in self.hits(self.by)}, []
        length = {pause.mark: pause.length for pause in self.pauses}
        last, least = (self.links[-1][0] + 5, AS_LONG * self.usual()) if enough and self.usual() else (self.duration, 0)
        for spot in sorted(self.heard, key=lambda spot: spot.mark):
            if spot.mark not in known and (any(begin + 5 < spot.mark < end - 5 for begin, end, _ in parts)
                                           or spot.mark > last and length.get(spot.mark, 0) >= least):
                begin = spot.listen + BEFORE
                if until := next((pause.start for pause in silences(self.pauses, begin + 0.3, begin + ANNOUNCED)), None):
                    places.append(Spot(spot.listen, spot.mark, round(until - spot.listen + 0.1, 2)))
        if places:
            said = self.ask(places, f"Listening again to the first words in {len(places)} places")
            before = dict(self.texts)       # the title can be in what was heard there first, after the silence
            for spot, text in said:
                if self.by(text):
                    first = before.get(spot.mark, "")
                    self.texts.append((spot.mark, f"{text} {first}" if first.startswith(SILENT) else text))
            self.look()

    # ---- the thorough search

    def again(self, hear):
        """A better model hears again what was heard where chapters are missing. The number may have been misheard."""
        parts = self.missing()
        places = [spot for spot in self.heard if any(begin + 5 < spot.mark < end - 5 for begin, end, _ in parts)]
        length = {pause.mark: pause.length for pause in self.pauses}
        places = sorted(places, key=lambda spot: -length.get(spot.mark, 0))[:MORE_SPOTS]
        self.listen(places, f"Listening again with the other model in {len(places)} places", hear)

    def through(self, hear):
        """Listens to all of the stretches where chapters are missing, also where there is no pause at all."""
        windows, wanted, left = [], set(), MOST_THROUGH
        for begin, end, numbers in sorted(self.missing(), key=lambda part: (part[1] - part[0]) / len(part[2])):
            if end - begin > left:
                continue
            left -= end - begin
            wanted.update(numbers)
            windows += self._windows(begin + 2, end - 2)
        if not windows:
            return
        what = f"{(MOST_THROUGH - left) / 3600:.1f} hours" if MOST_THROUGH - left > 5400 else \
            f"{(MOST_THROUGH - left) / 60:.0f} minutes"
        found, only_sure = {}, any(head.sure for _, head in self.links)
        for spot, text in self.ask(windows, f"Searching {what} of the book for the missing chapters", hear):
            text = _clean(text)
            for place, head in inside(text, self.by, only_sure, self.words):
                if head.number in wanted:
                    found.setdefault(head.number, []).append((spot, place / max(1, len(text)), text[place:], head))
        close = {near: None for some in found.values() for spot, *_ in some for near in self._near(spot)}
        said = self.ask(close, "Looking for the exact start of what was found", hear)
        exact, places, first = {pause.mark for pause in self.pauses}, [], self.names_first
        for near, text in said:
            text = _clean(text)
            for place, head in inside(text, self.by, only_sure, self.words):
                later = place / max(1, len(text)) * CLIP
                if later < GRID:
                    after = near.mark in exact and not place
                    mark = near.mark if after or not place else near.mark + max(0, later - BEFORE)
                    places.append((after, first and bool(head.led), mark, text[place:], head.number, near.listen))
        for number, some in found.items():
            for spot, share, text, _ in some:
                right = [near[:4] for near in places
                         if near[4] == number and spot.listen <= near[5] <= spot.listen + LONG]
                if right:       # the last one, because the others heard it further on
                    _, _, mark, text = max(right)
                else:
                    mark = spot.listen + share * LONG
                    self.unsure.add(mark)
                self.texts.append((mark, text))
        self.look()

    def _windows(self, begin, end):
        """The whole stretch in pieces that begin and end in a pause, so that no word is cut in two. Where there is none,
        they overlap."""
        found, at = [], begin
        while at < end:
            inside = [pause for pause in self.pauses[bisect_left(self.pauses, at + LONG / 2, key=lambda pause: pause.start):][:40]
                      if pause.end <= at + LONG]
            if inside and at + LONG < end:
                longest = max(inside, key=lambda pause: pause.length)
                until = (longest.start + longest.end) / 2
                found.append(Spot(at, at, round(until - at, 2)))
                at = until
            else:
                found.append(Spot(at, at, LONG))
                at += STEP
        return found

    def _near(self, spot):
        """Where to listen in a long piece: after all its pauses, and every few seconds."""
        first = bisect_left(self.pauses, spot.listen, key=lambda pause: pause.end)
        after = [_spot(pause) for pause in self.pauses[first:first + 40] if pause.end < spot.listen + LONG]
        grid = [spot.listen + GRID * n for n in range(LONG // GRID)]
        return after + [Spot(at, at) for at in grid if at < self.duration - 1]


class SoFar:
    """The chapters in what was heard up to now, for who watches."""

    def __init__(self, words=(), names=()):
        self.words = Words(words)
        self.listed = Names(names, self.words) if names else None
        self.plain, self.ours = [], []

    def add(self, mark, text):
        """Whether this begins like a chapter."""
        text = in_sentences(text)
        if head := self.words.heading(text):
            self.plain.append((mark, head))
        if own := self.listed and self.listed.find(text):
            self.ours.append((mark, own))
        return bool(head or own)

    def count(self):
        return len(_links(self.plain, self.ours)[0])


def find(pauses, duration, hear, progress=lambda text, share: None, words=(), names=(), thorough=None):
    """Listens where it is worth it. hear(spots, progress) gives the text for each of them.

    words are more words that announce a chapter. names is a list with the names of all chapters, if there is one.
    With thorough, it does not give up on chapters that are missing.
    """
    search = _Search(pauses, duration, hear, progress, words, names)
    # The pauses between chapters are among the longest, so usually the first rounds are enough.
    search.rounds(first_spots(pauses, duration), "Listening after the longest pauses")
    if thorough and thorough.voiceless and len(search.links) < FEWEST:
        parts = thorough.voiceless(lambda share: progress("Looking for music between the chapters", share))
        search.rounds(music_spots(parts or [], pauses, duration), "Listening after music")
    if search.missing() and (more := more_spots(pauses, search.links, search.heard, duration, search.count)):
        search.listen(more, f"Looking for missing chapters in {len(more)} places")
    search.announced()
    if thorough and search.missing():
        if thorough.hear:
            search.again(thorough.hear)
        search.through(thorough.hear)
    search.names_before()
    search.titles()
    result = result_of(search.hits(search.by), duration, search.listed.names if search.with_list else ())
    if result.chapters and not search.with_list:
        more = {start: (name, "Only this name was heard here, without a word such as “chapter”.")
                for start, name in search.only_names().items()}
        starts = [start for start, name in result.chapters if start > OPENING]
        if starts and not any(name.startswith("Epigraph") for _, name in result.chapters) and (
                quote := search.epigraph(starts[0])) is not None and quote > OPENING:
            more[quote] = ("Epigraph", "Nobody says “epigraph”. This is where such a quote usually is.")
        if more:
            result.chapters = sorted([*result.chapters, *((start, name) for start, (name, _) in more.items())])
            result.doubtful |= {start: why for start, (_, why) in more.items()}
            result.note = f"{len(result.chapters)} chapters were found.{result.note.partition('.')[2]}"
    result.doubtful |= {start: f"{result.doubtful.get(start, '')} {ESTIMATED}".strip()
                        for start, _ in result.chapters if start in search.unsure}
    if search.listed and not search.with_list and result.chapters:
        result.note += " They did not match the list of names, so these are as they were heard."
    if result.chapters:
        last = result.chapters[-1][0]
        if new := [spot for spot in end_spots(pauses, last, duration) if spot not in search.heard]:
            search.listen(new, "Looking for the end of the last chapter")
        end = next((mark for mark, text in sorted(search.texts)
                    if mark > max(last + 20, duration - THE_END) and is_ending(text)), None)
        if end is not None:
            result.chapters.append((end, "End credits"))
            result.note = f"{len(result.chapters)} chapters were found.{result.note.partition('.')[2]}"
    result.heard = sorted((mark, _shown(text)) for mark, text in search.texts)
    return result


# ---------------------------------------------------------------- the chapters that a book has

_NOT_SAID = re.compile(r"\W*(?:opening|intro|end|closing)?\W*(?:credits?)?\W*", re.IGNORECASE)


def check(pauses, duration, chapters, hear, progress=lambda text, share: None, words=()):
    """Whether the reader says every name where its chapter starts. One that is said nearby gets its start there."""
    words = Words(words)
    listed = Names([name for _, name in chapters], words)
    own = [words.heading(name + ".") for _, name in chapters]
    said_by = [not _NOT_SAID.fullmatch(name) for _, name in chapters]
    texts, moved = [], {}

    def ask(places, text):
        said = hear(places, lambda share: progress(text, share)) if places else []
        said = [in_sentences(text) for text in said]
        texts.extend((spot.mark, _shown(text)) for spot, text in zip(places, said))
        return said

    def right(row, text):
        head, mine = words.heading(text), own[row]
        if head and mine and head.sure and (head.number == mine.number if mine.number else head.name == mine.name):
            return True
        other = listed.find(text)
        return bool(other and other.sure and other.number == row + 1)
    rows = [row for row in range(len(chapters)) if said_by[row]]
    said = ask([Spot(max(0, chapters[row][0] - 0.2), chapters[row][0]) for row in rows], "Listening to every chapter")
    good = {row for row, text in zip(rows, said) if right(row, text)}
    places = []
    for row in rows:
        if row not in good:
            start = chapters[row][0]
            low = max(start - NEAR, chapters[row - 1][0] + 1 if row else 0)
            high = min(start + NEAR, chapters[row + 1][0] - 1 if row + 1 < len(chapters) else duration)
            near = [pause for pause in pauses if low < pause.mark < high]
            some = {*sorted(near, key=lambda pause: abs(pause.mark - start))[:3],
                    *sorted(near, key=lambda pause: -pause.length)[:8]}
            places += [(row, _spot(pause)) for pause in sorted(some, key=lambda pause: pause.end)]
    said = ask([spot for _, spot in places], "Looking around the chapters that were not right")
    for (row, spot), text in zip(places, said):
        if right(row, text):
            start = chapters[row][0]
            if row not in moved or abs(spot.mark - start) < abs(moved[row] - start):
                moved[row] = spot.mark
    new = [(moved.get(row, start), name) for row, (start, name) in enumerate(chapters)]
    for row in range(1, len(new)):          # two that were moved towards each other
        if new[row][0] <= new[row - 1][0]:
            for one in (row - 1, row):
                moved.pop(one, None)
                new[one] = chapters[one]
    moved = {row: start for row, start in moved.items() if row or start > OPENING}
    if 0 not in moved:
        new[0] = chapters[0]
    lost = [row for row in rows if row not in good and row not in moved]
    if len(good) + len(moved) < max(min(FEWEST, len(rows)), len(rows) * 0.3) or not rows:
        return Result([], {}, [], f"Only {len(good) + len(moved)} of the {len(chapters)} chapters were heard where they "
                      "should be, so nothing was changed. The reader may not say them, or they belong to another "
                      "reading of the book.", sorted(texts))
    note = f"{len(good)} chapters are right."
    if moved:
        note += f" {len(moved)} got a better start."
    if lost:
        note += f" {len(lost)} could not be heard."
    return Result(new, {new[row][0]: "This name was not heard here." for row in lost}, [], note, sorted(texts),
                  [new[row][0] for row in rows if row not in lost])
