"""Finds the chapters of a book by what is said after its long pauses. No window code in here.

Something else turns the speech into text, see speech.py. Only a few seconds after every long pause are
looked at, because a whole book would take hours.
"""

import math
import re
from bisect import bisect_left
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from functools import lru_cache
from statistics import median

from converter.audio import chapter_words, counts, durations
from converter.audio.chapter_words import END, SOUNDS_LIKE, Counted
from converter.audio.engine import OPENING, OPENING_NAME
from converter.audio.introductions import SILENT, Introductions
from converter.audio.pauses import BEFORE_SPEECH

CLIP = 8                # seconds after a pause
BEFORE = 0.4            # seconds of the pause that come along
PER_HOUR, FEWEST_SPOTS = 30, 40
LONG_PAUSE, SHORT_PAUSE = 0.9, 0.6      # seconds, for the first time and for what is still missing
MORE_SPOTS = 90         # in all gaps together
ROUND = 40              # places at a time. A round without anything new is the last one
FEWEST = 3              # chapters. With less, it was chance
AT_THE_END = "Looking for the end of the last chapter"
THE_END = 15 * 60       # seconds at the end of the book in which it looks for the credits
END_SPOTS = 25
LAST_SPOTS = 15
ROOM_FOR_ONE = 1.2      # times the usual length of a chapter, from the start of the last one to the end of the book
NO_ROOM = 0.1           # of the usual length of a chapter: with less for each number before the first one, they are not in this book
FOR_USUAL = 5           # chapters with a number, before their usual length can say that others are not there. With less, one odd
                        # chapter changes it too much, and a needless search only costs time
AT_OWN = 2              # seconds between the start that a chapter has and where its name was heard
AT_LOCK = 2             # seconds around the start of a locked chapter in which nobody has to listen either
BEGINNING = 60          # seconds in which also shorter pauses count, because of what comes before chapter 1
LONG, STEP = 28, 24     # seconds of a piece when a whole stretch is searched, and from one to the next. They overlap
TITLED = 0.5            # of the chapters with a number must seem to have a title, otherwise these are first sentences
SURELY_TITLED = 0.65     # from here on, a short sentence without capitals after the number is a title too
WITH_TITLE = 15         # seconds of a clip in which a longer title ends
AFTER_TITLE = 1.1       # seconds of silence that end a title, also if the text has no full stop there. It is also longer
                        # than the one after the number: without titles, that one is the longest
TITLE_WITHIN = 25       # seconds from the start of a chapter in which that silence begins
INTRODUCED_SPOTS = 4    # of the longest pauses in such a stretch, if the reader says something about the book there
MOST_WORDS = 16         # of a title that ends in such a silence
LED_WITHIN = 20         # seconds between a name and the number that is said after it, at most
AS_LONG = 0.7           # of the usual pause before a chapter: a shorter one is not before a chapter
NAME_ALONE = 0.9        # the same for a name without any number
OPENING_WORDS, FEWEST_WORDS = 14, 7     # of what is said that are compared with the first words of a chapter in an e-book
SAME_OPENING = 0.7      # of those words must be the same
EPIGRAPH = 2.5          # seconds of silence before the quote at the start of a book
EPIGRAPH_WITHIN = 240   # seconds from the start of the book in which it begins
LONGEST_EPIGRAPH = 120  # seconds
LONGER = SILENT * 2     # that silence in what was heard, if it is longer than the pause before what was heard
_LINE = "\u200b"        # nobody sees this. It follows a full stop that only stands for a new line
LIKELY = 0.9            # of the usual pause before a chapter: from here on, a place without a number seems to be one
STANDS_ALONE = 1.25     # how much longer a pause counts if a short text follows it and then a silence, because that looks like a title
FIRST_WORDS = 6         # of a sentence, as a name for a place without a title. A longer "title" is often a first sentence
GRID = 2                # seconds between the places where such a piece is then looked at closely
MOST_THROUGH = 6 * 3600 # seconds that are searched like that in one book, at most
MUSIC = 2               # seconds without speech that can be music between chapters
LONGEST_JINGLE = 60     # seconds
NOT_ITS_MUSIC = 2       # seconds of silence after music
A_SOUND = 0.5           # seconds. Shorter ones are breaths and clicks, and no part of a jingle
ANNOUNCED = 3           # seconds in which "Chapter 12" is said, before the silence after it
NEAR = 60               # seconds from a chapter that the book has, in which its real start is looked for
ALIKE = 0.8             # how much what was heard must be like a name in the list, because names are misheard

# Speech recognition also writes "Afterward". That is an ordinary word too, so it must stand alone before a silence.
_AFTERWORD = re.compile(r"afterwards?\b(?=\W*(?:‖|$))|afterword\b(?=\s+(?:by|from)\b)", re.IGNORECASE)
# This is not the end of the book, whatever the list has. The numbers say where a part or a chapter ends.
_NOT_YET = re.compile(r"(?:this is )?(?:the )?end of (?:the |this )?(?:side|tape|cassette|dis[ck]|cd|reel|part|chapter|story|discussion)\b",
                      re.IGNORECASE)
# What is said around a book, which is neither its text nor the name of a chapter.
_CREDITS = re.compile(r"\b(?:(?:narrated|read|performed|translated|translation|written|produced|recorded|published|directed|"
                      r"illustrat\w+) by|presents?|copyright|audible|audio|audiobook|thank|thanks|productions?|recording|"
                      r"all rights)\b", re.IGNORECASE)


# "Eighth" after a number is the date on which the chapter begins, not its title.
_ORDINAL = re.compile(r"(?:the )?(?:\d+(?:st|nd|rd|th)|(?:(?:twen|thir)ty[- ])?(?:first|second|third|fourth|fifth|sixth|seventh|"
                      r"eighth|ninth|tenth|eleventh|twelfth|\w+teenth|twentieth|thirtieth))", re.IGNORECASE)
# A number as models write it above a chapter. A single letter also begins titles such as X Marks the Spot, so a stop must follow it.
_ROMAN = re.compile(rf"[IVXLC]{{2,8}}\b|[IVXLC](?=\s*[{END}{SILENT}])")
_SMALL = {"a", "an", "the", "of", "and", "in", "on", "at", "to", "for", "from", "with", "or", "by", "as", "de", "het",
          "een", "van", "en", "der", "die", "das", "und", "le", "la", "les", "du", "des", "et", "el", "los", "y"}


ESTIMATED = "The title was heard, but not its exact start, so this time is an estimate."


@dataclass(frozen=True)
class Heading:
    name: str               # how it is written
    number: int = 0         # 0 for one without a number, such as the epilogue
    sure: bool = True       # False if only a number was heard
    bare: str = field(default="", compare=False)    # the name without the title, if it has a number and a title
    short: str = field(default="", compare=False)   # what follows the number, if it could be a title without capitals
    led: str = field(default="", compare=False)     # what was said before the number, if that can be the name
    introduced: bool = field(default=False, compare=False)      # whether something about the book was said after the number
    announced: bool = field(default=False, compare=False)       # for a title of a list: whether "Chapter 5" was said here, before the title


@dataclass(frozen=True)
class Spot:
    listen: float           # where the clip starts
    mark: float             # where the chapter would start
    length: float = CLIP


@dataclass(frozen=True)
class Place:
    """Where a chapter may begin in a book whose reader says no numbers."""
    start: float
    pause: float            # seconds of silence before it
    text: str               # what was heard
    name: str               # what the chapter can be called
    sure: bool = False      # whether the name ends in a silence, as a title does
    credits: bool = False   # whether this is said around the book

    @property
    def weight(self):
        """How much it looks like a chapter, in seconds of silence."""
        is_title = self.sure and len(self.name.split()) <= FIRST_WORDS
        return 0 if self.credits else self.pause * (STANDS_ALONE if is_title else 1)


def usual_weight(places, duration):
    """From which weight on a place is likely to be a chapter. The longest pauses of a book are between its chapters, about
    one for an hour."""
    longest = sorted((place.pause for place in places if place.start and not place.credits), reverse=True)
    longest = longest[:max(5, round(duration / 3600))]
    return LIKELY * median(longest) if longest else 0


@dataclass
class Result:
    chapters: list          # (start, name)
    doubtful: dict          # start: why it is not sure
    missing: list           # numbers that were not heard
    note: str = ""
    heard: list = field(default_factory=list)   # (time, text) of every place
    right: list = field(default_factory=list)   # the starts where the title was heard for sure
    made_up: set = field(default_factory=set)   # those whose title nobody said, such as an opening
    places: list = field(default_factory=list)  # every Place, if no chapters with a number were heard
    untimed: list = field(default_factory=list) # the titles of the book that still have no time, see untimed.py

    def with_starts(self, moved):
        """The same after chapters got other starts, as {old: new}."""
        def new(start):
            return moved.get(start, start)
        return replace(self, chapters=[(new(start), name) for start, name in self.chapters],
                       doubtful={new(start): why for start, why in self.doubtful.items()},
                       right=[new(start) for start in self.right], made_up={new(start) for start in self.made_up})

    @property
    def not_heard(self):
        """The part of the note about missing chapters, which is still useful once these chapters are in the book."""
        return self.note[self.note.index("Not heard: "):] if self.missing and "Not heard: " in self.note else ""


_PRONOUN = re.compile(r"(?:I|he|she|it|they|we|you|there|this|that)\b", re.IGNORECASE)


_OPENING = re.compile(r"(?<=\s)[\"“„«]+['‘]*(?=\w)")
_CLOSING = re.compile(r"[\"“”»](?!\w)")


def _before_story(title, after=""):
    """A title without the first words of the story, for when nobody noticed where it ends. after is the text that follows.

    What somebody says in the story begins with a quotation mark that is not closed yet, or it goes on as in "Oh!" cried Ann.
    Some models write the title in capitals and the story not. A title with a quote in it, such as The Man Called "Fox", stays.
    """
    text = title + after
    for mark in _OPENING.finditer(title):
        if not re.search(r"\w", title[:mark.start()]):
            continue
        closing = _CLOSING.search(text, mark.end())
        # The mark can come after the full stop that ended the title.
        if not closing or re.search(r"\w", text[len(title):closing.start()]) or (
                text[closing.start() - 1] in ",.!?" and re.match(r"[\s‖]*[a-z]", text[closing.end():])):
            return title[:mark.start()].rstrip()
    words = title.split()
    capitals = next((n for n, word in enumerate(words) if not word.isupper() and re.search(r"[^\W\d_]", word)), len(words))
    # "THE STORY of Ann" and "THE STORY OF McCoy" are titles too.
    if sum(len(re.findall(r"[^\W\d_]", word)) > 1 for word in words[:capitals]) > 1 and capitals < len(words) and re.match(
            r"\W*[A-Z][a-z'’]*\W*$", words[capitals]) and not any(word.isupper() and len(word) > 1 for word in words[capitals:]):
        return " ".join(words[:capitals])
    return title


def _tidy(title, signs):
    """Without these signs around it and the quotation marks, unless those belong to a word in it."""
    marks = "\"“”"
    bare = title.strip(signs + marks)
    begin = title.index(bare) if bare else 0
    before, after = title[:begin].rstrip(signs)[-1:], title[begin + len(bare):].lstrip(signs)[:1]
    inside = sum(bare.count(mark) for mark in marks)
    if inside % 2:
        if after and re.search(r"(?:^|\s)[\"“]['‘]*\w[^\"“”]*$", bare):
            return bare + after
        if before and re.match(r"[^\"“”]*\w\W?[\"”]", bare):
            return before + bare
    return bare


def _title(text, strict=True):
    """The name of a chapter that comes right after its number, or an empty text.

    Speech recognition writes a title with capitals, so an ordinary first sentence is not taken for one. A very short
    one still can be, such as "Darkness.", so titled looks at all chapters together. Without strict, capitals do not
    matter.
    """
    if ended := _ended(text):
        return ended
    text = text.replace(SILENT, " ")
    sentence = re.match(rf"[\s{END}–—{_LINE}-]*([^.!?。！？।]{{2,70}})([.!?。！？।]|$)", text)
    if not sentence or not sentence[2] or not text[sentence.end():].strip():
        return ""       # the clip ends here, so nobody knows whether it goes on
    said = _before_story(sentence[1], text[sentence.end(1):])
    title = _tidy(said + (re.match(r"[.!?]?[\"”]?", text[sentence.end(1):])[0] if said == sentence[1] else ""), f" {END};-–—")
    if _ORDINAL.fullmatch(title):
        return ""
    important = [word for word in re.findall(r"[^\W\d_][\w'’]*", title) if word.lower() not in _SMALL]
    if not important or len(title.split()) > 9 or (
            strict and sum(word[0].isupper() for word in important) < len(important)):
        return ""
    # "He ran." has capitals too, but it is a sentence.
    if _PRONOUN.match(title):
        return ""
    return title


def _whole(text):
    """Without the full stops that only stand for a new line, because a long title can be on two lines."""
    return text.replace("." + _LINE, "")


def _ended(text):
    """The title that ends in a silence, or an empty text. After a title, readers wait longer than after the number, and
    that is clearer than the capitals and full stops that speech recognition writes or not."""
    first, silence, later = text.lstrip(f" {END}–—-{SILENT}{_LINE}").partition(SILENT)
    first = _tidy(_before_story(_whole(first), silence + later), f" {END};-–—")
    return first if silence and re.search(r"\w", first) and not _ORDINAL.fullmatch(first) and len(first.split()) <= MOST_WORDS else ""


def _capitals(title):
    """Whether speech recognition wrote this as a title."""
    important = [word for word in re.findall(r"[^\W\d_][\w'’]*", title) if word.lower() not in _SMALL]
    return bool(important) and all(word[0].isupper() for word in important)


def _led(text, begin, end, part=lambda name: False):
    """The name before "Chapter 5", which is from begin to end in this text, or an empty text. Some readers say the name
    first. There is a silence between the two, or at least one after the number. The one before the name is longer."""
    before = text[:begin].rstrip(f" \"“”{_LINE}")
    if before.endswith(LONGER):
        return ""
    name = _tidy(_whole(text[:begin]), f" .,:;-–—{SILENT}")
    if not re.search(r"\w", name) or SILENT in name or len(name.split()) > MOST_WORDS or part(name):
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
    return " ".join(re.sub(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|♪", " ", text).split()).strip(" -–—\"“”").lstrip(f" {SILENT}")


class Words:
    """What announces a chapter: the usual words of all languages, and those of the user. language is that of the book, such as
    "de", or empty. Its words go first, and its short ones only count in that language. there are other languages than the
    usual ones, as from chapter_words.built(). about is the title and the author of the book, because some readers say them at every
    chapter."""

    def __init__(self, own=(), language="", there=None, about=("", "")):
        self.introductions = Introductions(*about)
        own = chapter_words.split(",".join(own))
        codes = chapter_words.in_order(language, there)
        self.chapters, self.parts = Counted("chapter", codes, own, there), Counted("part", codes, (), there)
        after = rf"(?=\s*(?:[{END}{SILENT}]|$))"
        titles = [*own, *chapter_words.alone(("other", "opening"), language, there)]
        self.alone = re.compile(f"({chapter_words.any_of(titles)}){after}", re.IGNORECASE)
        self.numbers = chapter_words.numbers_alone(language, there)
        endings = chapter_words.alone(("closing", "ending"), language, there)
        if not language:        # these are short, but they are no words of another language
            endings += [word for code in ("de", "fr") if code in codes for word in (there or chapter_words.languages())[code].has("ending")]
        self.ending = re.compile(chapter_words.sentences(dict.fromkeys(endings)), re.IGNORECASE)
        # As with self.near, only for the language of the book and English.
        self.of_ending = {part for code in codes[:2] if code in (language, "en")
                          for word in (there or chapter_words.languages())[code].has("closing", "ending", "chapter", "part")
                          for part in chapter_words.folded(word).split() if len(part) >= 4}
        self.credits = re.compile(chapter_words.any_of(chapter_words.alone(("read_by",), language, there)), re.IGNORECASE)
        # The word with at most two others, as in "Chapter fawn." With more, it is a sentence.
        self.word_alone = re.compile(rf"({self.chapters.word.pattern})(?:\s+(?!\d)([\w'’-]+(?:\s+[\w'’-]+)?))?(?=\s*[{END}{SILENT}])", re.IGNORECASE)
        # For what is not written right, only the language of the book and English. In 24 of them, too many words are like another.
        self.near = {}      # {first letter: [(the folded words of one, how it is written)]}
        kinds = [kind for kind in chapter_words.KINDS if kind != "read_by"]
        for word in [*own, *(word for code in codes[:2] if code in (language, "en")
                             for word in (there or chapter_words.languages())[code].has(*kinds))]:
            if (parts := chapter_words.folded(word).split()) and not chapter_words.around(word) and chapter_words.GAP not in word:
                self.near.setdefault(parts[0][0], []).append((parts, word))
        self.sounds = re.compile(rf"(?i:({self.chapters.word.pattern})\s+({'|'.join(SOUNDS_LIKE)}))(?=\s*[{END}{SILENT}]|\s+[A-Z]|\s*$)")

    def is_part(self, name):
        return bool((part := self.parts.at_start(name)) and part.end == len(name))

    def is_ending(self, text):
        """Whether this is what comes after the last chapter, such as "This concludes" or "You have been listening to"."""
        return any(self.ending.match(one) for one in self.as_ending(text))

    def as_ending(self, text):
        """The ways to read a text as the end of the book: as it was heard, and without small mistakes."""
        text = re.sub(r"\byou['’]?ve\b", "you have", _clean(text), flags=re.IGNORECASE)
        better = re.sub(r"[^\W\d_][\w'’]{3,}", self._word_of_ending, text)
        return () if _NOT_YET.match(better) else (text, better, self._righted(text))

    def _word_of_ending(self, match):
        """What a word is without a small mistake, if that is one of a sentence at the end of a book. Otherwise the word itself."""
        heard = chapter_words.folded(match[0])
        if heard in self.of_ending:
            return match[0]
        return next((right for right in sorted(self.of_ending) if chapter_words.slip(heard, right)), match[0])

    def _righted(self, text):
        """This text with the usual word at its start, if that has a small mistake in it, such as "Interlud." or "Chaptar 3." Otherwise
        an empty text. It must be all that is said there, because more words are likely to be a sentence."""
        said = list(re.finditer(rf"[^\s{END}{SILENT}]+", re.match(rf"[^{END}{SILENT}]{{0,60}}", text)[0]))
        if not said:
            return ""
        heard = [chapter_words.folded(word[0]) for word in said]
        for parts, word in self.near.get(heard[0][:1], ()):
            if (len(parts) <= len(heard) and heard[:len(parts)] != parts
                    and all(one == two or chapter_words.misspelt(one, two) for one, two in zip(parts, heard))):
                right = word + text[said[len(parts) - 1].end():]
                number = self.chapters.at_start(right) or self.parts.at_start(right)
                # A comma is not enough: "Afterward, it was quiet" is no afterword.
                if re.match(rf"\s*(?:[.:!。：！।{SILENT}]|$)", right[number.end if number else len(word):]):
                    return right
        return ""

    def has_credits(self, text):
        return bool(_CREDITS.search(text) or self.credits.search(text))

    def without_number(self, name):
        """The name of a chapter without what comes before its title."""
        if found := self.chapters.search(name) or self.parts.at_start(name):
            return name[found.end:]
        alone = self._number_alone(name + ".")
        return name[alone[1]:] if alone else name

    def _number_alone(self, text):
        """(number, where it ends) if a text begins with only a number."""
        digits = re.match(r"\d{1,3}(?!\w)", text)
        if (letters := _ROMAN.match(text)) and letters.end() > 1 and (value := chapter_words.roman(letters[0])):
            return (value, letters.end()) if re.match(rf"\s*(?:[{END}{SILENT}]|$)", text[letters.end():]) else None
        found = (int(digits[0]), digits.end()) if digits else chapter_words.number_at(text, 0, self.numbers)
        return found if found and re.match(rf"\s*(?:[{END}{SILENT}]|$)", text[found[1]:]) else None

    def unread(self, text):
        """(a Said without a number, the number that it sounds like or 0) if a text begins with "Chapter" and something that
        is no number. That can still be one that was misheard."""
        text = _clean(text)
        if found := self.sounds.match(text):
            return chapter_words.Said(0, found.end(), found[1]), SOUNDS_LIKE[found[2].lower()]
        if found := self.word_alone.match(text):
            return chapter_words.Said(0, found.end(), found[1]), 0
        return None

    def heading(self, text, number=0):
        """The Heading that this text begins with, or None. With number, this is the one that it must be, whatever was heard."""
        text = self.introductions.before(_clean(text))
        if not (found := self._heading(text, number)) and (right := self._righted(text)):
            found = self._heading(right, number)
        return found

    def _heading(self, text, number):
        start = text[:90]
        chapter, part = self.chapters.search(text[:200]), self.parts.at_start(start)
        led = ""
        if chapter:         # "The Lake. Part 1, Chapter 2" has a part between the name and the number
            own = next((found for found in self.parts.all(text[:chapter.start])
                        if not text[found.end:chapter.start].strip(f" .,:;-–—{SILENT}{_LINE}")), None)
            if led := _led(text, own.start if own else chapter.start, chapter.end, self.is_part):
                part = own
        if chapter and chapter.start > 60 and not led:
            chapter = None
        if chapter and not led:         # not "In chapter 3 we saw" or "He read the chapter five times"
            before = start[:chapter.start].rstrip(f" \"“”{_LINE}")
            if before and before[-1] not in f"{END};?–—-{SILENT}" and not (part and part.end >= len(before)):
                chapter = None
        if number and (not chapter or chapter.start) and (unread := self.unread(text)):
            chapter, part, led = unread[0], None, ""
        if chapter and not number and (half := re.match(r"(?:\.| point )(\d|five)\b", text[chapter.end:], re.IGNORECASE)):
            rest = text[chapter.end + half.end():]          # it belongs to no place in the count
            name = f"{chapter.written()}.{half[1].lower().replace('five', '5')}"
            return Heading(f"{name}: {title}" if (title := _title(rest)) else name, bare=name if title else "")
        if chapter:
            name = chapter.written(number or None)
            if part and part.end <= chapter.start:
                name = f"{part.written()}, {name}"
            rest, introduced = self.introductions.after_number(self._after_same(text[chapter.end:], chapter))
            if introduced:
                rest = self._after_same(rest, chapter)
            signs = len(rest) - len(rest.lstrip(f" .:,{SILENT}{_LINE}"))
            if (alone := self._number_alone(rest[signs:]) if introduced else None) and alone[0] == chapter.number:
                rest = rest[signs + alone[1]:]
            elif (letters := _ROMAN.match(rest, signs)) and chapter_words.roman(letters[0]) == chapter.number:
                rest = rest[letters.end():]
            head = self._with_title(name, number or chapter.number, True, rest, led)
            # Beside CHAPTER in capitals, the capitals of a single word mean nothing. Alone, it could be NASA.
            title = head.name.removeprefix(f"{head.bare}: ") if head.bare and chapter.name.isupper() else ""
            if title.isupper() and len(title.split()) == 1:
                head = replace(head, name=f"{head.bare}: {title.capitalize()}")
            # A model that hears the number again can stop after the word: "A New Friend CHAPTER".
            title, _, last = head.name.rpartition(" ")
            if head.bare and last.isupper() and self.chapters.word.fullmatch(last) and not title.removeprefix(head.bare).isupper():
                head = replace(head, name=title.rstrip(" :"), bare="" if title == f"{head.bare}:" else head.bare)
            return replace(head, introduced=introduced)
        if after := _AFTERWORD.match(start):
            title = _ended(text[after.end():]) if after[0].lower() != "afterword" else ""
            return Heading(f"Afterword: {title}" if title else "Afterword", bare="Afterword" if title else "")
        if named := self.alone.match(start):
            name, title = named[1].capitalize(), _ended(text[named.end(1):])
            return Heading(f"{name}: {title}" if title else name, bare=name if title else "")
        if part and re.match(rf"\s*(?:[{END}{SILENT}]|$)", start[part.end:]):
            title = _title(text[part.end:])
            name = part.written()
            return Heading(f"{name}: {title}" if title else name, bare=name if title else "")
        if alone := self._number_alone(start):
            return self._with_title(f"Chapter {alone[0]}", alone[0], False, text[alone[1]:])
        for found in re.finditer(rf"(?<=[\s{SILENT}])(?=\w)", text[:200]):
            if (named := self.alone.match(text, found.start())) and (
                    led := _led(text, named.start(), named.end(1), self.is_part)):
                return Heading(named[1].capitalize(), led=led)
        return None

    def announces(self, text):
        """Whether a text begins with what announces a chapter, such as "Chapter 5", and not with a title or another sentence."""
        text = self.introductions.before(_clean(text))
        return bool(self.chapters.at_start(text) or self.parts.at_start(text) or self.alone.match(text) or self._number_alone(text))

    def _after_same(self, text, chapter):
        """What follows the number of this chapter, if that is said or written again right after it."""
        while (again := self.chapters.search(text)) and again.number == chapter.number and not re.search(r"\w", text[:again.start]):
            text = text[again.end:]
        only = re.match(rf"\W*(?:{self.chapters.word.pattern})(?=\W*(?:[{END}{SILENT}]|$))", text, re.IGNORECASE)
        return text[only.end():] if only else text

    @staticmethod
    def _with_title(name, number, sure, rest, led=""):
        title = _title(rest)
        return Heading(f"{name}: {title}" if title else name, number, sure, name if title else "",
                       "" if title else _title(rest, strict=False), led)


@lru_cache(1)
def _usual_words(version):
    return Words()


def usual_words():
    """Those of all languages. They are made once, because that takes a moment, and again after the user changed some."""
    return _usual_words(chapter_words.version)


_AROUND_THE_BOOK = {"opening", "intro", "outro", "end", "ending", "closing", "credit", "credits"}


@lru_cache(1024)
def _never_said(name, version):
    words = [chapter_words.folded(word) for word in re.findall(r"[^\W_]+", name)]
    known = {chapter_words.folded(word) for language in chapter_words.languages().values() for word in language.has("opening", "closing")}
    return all(word in _AROUND_THE_BOOK for word in words) or " ".join(words) in known


def never_said(name):
    """Whether a title is only what somebody wrote for the start or the end of a book, such as "Intro - Opening Credits". The
    reader does not announce those, so it means nothing that they are not heard. The same goes for an empty title."""
    return _never_said(name, chapter_words.version)


def heading(text):
    """The Heading that a text begins with, with the usual words."""
    return usual_words().heading(text)


def _shown(text):
    """What was heard, without the signs that are added to it here."""
    return " ".join(_whole(text).replace(SILENT, " ").split())


def _bare(text):
    return re.findall(r"\w+", text.lower().replace("'", "").replace("’", ""))


def _likeness(matcher, title, least):
    """How much this title is like the text of the matcher, or 0 if that is less than least. Most titles are nothing like it, and
    that shows from the letters alone. A real comparison takes much longer."""
    matcher.set_seq1(title)
    if matcher.real_quick_ratio() < least or matcher.quick_ratio() < least:
        return 0
    return matcher.ratio()


class Names:
    """A list with the names of all chapters, such as that of an e-book. It finds them in what was heard."""

    def __init__(self, names, words=None, openings=()):
        self.openings = [_bare(opening)[:2 * OPENING_WORDS] for opening in openings]
        self.names, self.words = list(names), words or usual_words()
        self.titles, self.numbers, count = [], {}, 0
        for place, name in enumerate(self.names):
            head = self.words.heading(name + ".")
            special = bool(head and not head.number)
            own = head.number if head and head.number and (head.sure or re.match(r"\W*\d", name)) else 0
            if own:
                name = self.words.without_number(name)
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
        best, place, matchers = 0, None, {}

        def matcher(words):
            if (part := " ".join(words)) not in matchers:
                matchers[part] = SequenceMatcher(None, "", part, autojunk=False)
            return matchers[part]
        for number, title in enumerate(self.titles):
            if not title:
                continue
            # A short title must be a sentence of its own, because its words can also begin an ordinary one.
            tries = sentences if len(title) < 3 else [*sentences, *(
                spoken[first:first + len(title)] for first in range(min(8, len(spoken))))]
            more = 0.2 if head and head.number and self.numbers.get(head.number) == number else 0
            least = max(ALIKE, best) - more - 0.001
            alike = max((_likeness(matcher(part), " ".join(title), least) for part in tries), default=0) + more
            if alike > best:
                best, place = alike, number
        if place is not None and best >= ALIKE:
            return Heading(self.names[place], place + 1, led=head.led if head else "", introduced=bool(head and head.introduced),
                           announced=self.words.announces(text))
        if head and head.number and (place := self.numbers.get(head.number)) is not None:
            return Heading(self.names[place], place + 1, head.sure and not self.titles[place], led=head.led, introduced=head.introduced,
                           announced=self.words.announces(text))
        if (place := self._opening(spoken)) is not None:
            return Heading(self.names[place], place + 1)
        return None

    def _opening(self, spoken):
        """The place in the list of the chapter that begins with these words, for a reader who announces nothing."""
        spoken = spoken[:OPENING_WORDS]
        if len(spoken) < FEWEST_WORDS:
            return None
        best, place = 0, None
        for number, opening in enumerate(self.openings):
            blocks = [block for block in SequenceMatcher(None, opening, spoken, autojunk=False).get_matching_blocks() if block.size]
            # The reader can leave out a line above the text, but not whole sentences.
            if blocks and blocks[0].a - blocks[0].b <= OPENING_WORDS // 2:
                share = sum(block.size for block in blocks) / len(spoken)
                if share > best:
                    best, place = share, number
        return place if best >= SAME_OPENING else None


# ---------------------------------------------------------------- places without a number

def place_of(mark, pause, text, words, duration):
    """The Place for what was heard after a pause."""
    text = _clean(text)
    shown, title, head = _shown(text), _ended(text), words.heading(text)
    ends = words.is_ending(text)
    if head and head.sure and not ends:     # first, because an afterword can thank the listener too
        return Place(mark, pause, shown, head.name, True)
    if ends or words.has_credits(shown[:120]):
        return Place(mark, pause, shown, "End credits" if mark > duration / 2 else "Opening credits", credits=True)
    if title and not _PRONOUN.match(title):
        return Place(mark, pause, shown, title, True)
    sentence = re.split(r"[.:!?;…。！？।]", shown, maxsplit=1)[0].split()
    # A short sentence can be the title, so it stays whole.
    name = " ".join(sentence if len(sentence) <= FIRST_WORDS + 3 else sentence[:FIRST_WORDS]).strip(" ,-–—\"“”")
    return Place(mark, pause, shown, name[:1].upper() + name[1:])


class _Timed(str):
    """A text with the time of every word, as (seconds, word)."""

    def __new__(cls, words):
        text = super().__new__(cls, " ".join(word for *_, word in words))
        text.words = words
        return text


def places_between(pauses, begin, end, known, words, duration):
    """(the places after the pauses from begin to end, the Spots that nobody listened to yet, the longest pause first).

    known(start, end) gives [(seconds, word)] of what is said there, or None if that is not known.
    """
    found, new = [], []
    for pause in pauses[bisect_left(pauses, begin, key=lambda pause: pause.start):]:
        if pause.start >= end:
            break
        if pause.length < SHORT_PAUSE or not begin + 1 < pause.mark < end - 1:
            continue
        spot = _spot(pause)
        said = known(spot.listen, spot.listen + CLIP)
        if said is None:
            new.append((pause.length, spot))
            continue
        said = [(time - spot.listen, word) for time, word in said]
        text = with_silences(spot, _Timed(said), pauses) if said else ""
        found.append(place_of(pause.mark, pause.length, text, words, duration))
    return found, [spot for _, spot in sorted(new, key=lambda one: -one[0])]


# ---------------------------------------------------------------- a jingle between the chapters

def around_starts(starts, duration):
    """The parts of a book in which a jingle can be, before and right after these starts. What is left out between two of
    them is longer than a jingle, so that nobody takes it for one."""
    found = []
    for start in sorted(starts):
        begin, end = max(0, start - LONGEST_JINGLE), min(duration, start + LONGEST_JINGLE)
        if found and begin <= found[-1][1] + LONGEST_JINGLE:
            found[-1] = (found[-1][0], end)
        else:
            found.append((begin, end))
    return found


def at_jingle(starts, voiceless, pauses, before):
    """{start: the new one} for the chapters with a jingle around their start: before it, or after it, right before somebody
    speaks. voiceless are the stretches without speech, as pauses."""
    found, last = {}, 0
    for start in sorted(starts):
        # Speech can begin a moment before the start, because the two are measured in another way.
        part = next((part for part in voiceless if part.start - 0.5 <= start <= part.end + 0.5), None)
        new = start
        if part and start > OPENING and part.length < LONGEST_JINGLE:
            sounds, at = [], part.start
            for pause in pauses[bisect_left(pauses, part.start, key=lambda pause: pause.end):]:
                if pause.start >= part.end:
                    break
                sounds.append((at, pause.start))
                at = pause.end
            sounds = [(one, two) for one, two in [*sounds, (at, part.end)] if two - one >= A_SOUND]
            # What ends long before the speech belongs to the chapter before it. Music of this one runs into the speech.
            jingle, end = [], part.end
            for one, two in reversed(sounds):
                if end - two >= NOT_ITS_MUSIC:
                    break
                jingle.insert(0, (one, two))
                end = one
            sounds = jingle
            if sum(two - one for one, two in sounds) >= MUSIC:
                new = sounds[0][0] - BEFORE_SPEECH if before else part.end - BEFORE_SPEECH
                new = round(max(part.start, new), 3)
                # Before the music is never later, and after it never earlier. Then the sounds are something else, such as effects.
                new = min(start, new) if before else max(start, new)
        if new > last + 1 and abs(new - start) > 0.3:
            found[start] = new
        last = found.get(start, start)
    return found


# ---------------------------------------------------------------- where to listen

def _spot(pause):
    return Spot(max(0, pause.end - BEFORE), pause.mark)


@dataclass(frozen=True)
class Locked:
    """The chapters of a book that are right for sure, and the stretches between them in which none can be missing."""
    chapters: tuple = ()        # (start, name)
    closed: tuple = ()          # (from, to)

    @staticmethod
    def of(chapters, starts, untimed=()):
        """chapters are all that the book has, and starts those of the locked ones. After those with untimed titles, some are missing."""
        return _locked(tuple(map(tuple, chapters)), frozenset(starts), frozenset(start for start, _ in untimed))

    def has(self, mark):
        """Whether nobody has to listen here, also at the start of a locked chapter itself."""
        return any(begin - AT_LOCK <= mark <= end + AT_LOCK for begin, end in self.closed)

    @property
    def length(self):
        return sum(end - begin for begin, end in self.closed)


@lru_cache(maxsize=1000)        # the window asks for it after every change
def _locked(chapters, starts, lacking):
    if not starts:
        return Locked()
    numbers = [head.number if (head := usual_words().heading(name + ".")) else
               int(first[0]) if (first := re.match(r"\s*\d{1,4}\b", name)) else 0 for _, name in chapters]     # such as 05 - The Lake
    closed = []
    for place, ((start, _), (after, _)) in enumerate(zip(chapters, chapters[1:])):
        if start not in starts or after not in starts or start in lacking:
            continue
        # Some have no number, such as an interlude, so the nearest numbers tell whether one is missing.
        before = next((number for number in reversed(numbers[:place + 1]) if number), 0)
        later = next((number for number in numbers[place + 1:] if number), 0)
        if later == before + 1 or not later and not numbers[place]:
            closed.append((start, after))
    return Locked(tuple(chapter for chapter in chapters if chapter[0] in starts),
                  (*closed, *((start, start) for start, _ in chapters if start in starts)))


def first_spots(pauses, duration, locked=Locked()):
    """The start of the book and its longest pauses, the longest first."""
    most = max(FEWEST_SPOTS, round((duration - locked.length) / 3600 * PER_HOUR))
    pauses = [pause for pause in pauses if not locked.has(pause.mark)]
    long = sorted((pause for pause in pauses if pause.length >= LONG_PAUSE and pause.end < duration - 5),
                  key=lambda pause: -pause.length)
    spots = [_spot(pause) for pause in long if pause.mark >= 3]
    early = [_spot(pause) for pause in pauses if 3 <= pause.mark < min(BEGINNING, duration - 5)
             and pause.length >= SHORT_PAUSE][:10]
    return list(dict.fromkeys([*([] if locked.has(0) else [Spot(0, 0)]), *early, *spots]))[:most]


def expected(duration):
    """How many places it will listen to: the fewest and the most, about."""
    most = max(FEWEST_SPOTS, round(duration / 3600 * PER_HOUR))
    return min(most, 2 * ROUND) + END_SPOTS, most + MORE_SPOTS + END_SPOTS


def _steps(chain):
    """How long the chapters are, going by the numbers. Those of a new part that counts from one again say nothing."""
    return [(after - start) / (later.number - head.number) for (start, head), (after, later) in zip(chain, chain[1:])
            if later.number > head.number]


def gaps(chain, duration):
    """(from, to, numbers) where chapters are missing between those that were found."""
    found, before, begin = [], 0, 0
    for start, head in chain:
        if head.number > before + 1:
            found.append((begin, start, list(range(before + 1, head.number))))
        before, begin = head.number, start
    return found


def lacking(chain, listed=False):
    """The same without the numbers before the first chapter if they clearly cannot fit there, because a later volume of a story can
    go on with the numbers of the one before it. That takes FOR_USUAL chapters to say. With listed,
    the numbers are places in a list, and that has all of them."""
    found = gaps(chain, 0)
    if found and not listed and found[0][1] == chain[0][0] and len(steps := _steps(chain)) >= FOR_USUAL - 1:
        _, until, numbers = found[0]
        if until < NO_ROOM * median(steps) * len(numbers):
            del found[0]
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
    return lacking(chain, bool(count)) + after_last(chain, duration, count)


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


def misread(texts, chain, words):
    """({(start, text): the number that it must be}, {start: why}) for "Chapter 40" between 13 and 15, and for "Chapter" with
    something behind it that is no number. Only where the chapters around it leave no other choice, or behind the last one.

    texts are all (start, what was heard).
    """
    numbers, why = {}, {}
    in_chain = {start for start, _ in chain}
    found = []          # (start, text, the number that was heard or that it sounds like, what was heard, whether it was a number)
    for start, text in sorted(set(texts)):
        if start in in_chain or found and start - found[-1][0] < CLIP:
            continue
        head = words.heading(text)
        if head and head.number and head.sure and not head.led:
            found.append((start, text, head.number, head.bare or head.name, True))
        elif not head and (unread := words.unread(text)):
            said, sounds = unread
            found.append((start, text, sounds, _shown(_clean(text)[:said.end]).strip(" .,:;!"), False))

    def use(one, number, sure=False):
        start, text, _, said, _ = one
        numbers[start, text] = number
        why[start] = f"“{said}” was heard here. " + ("It sounds the same as this number." if sure else
                                                     "Only this number fits between the chapters around it.")
    for begin, end, missing in gaps(chain, 0):
        some = [one for one in found if (begin < one[0] if begin else True) and one[0] < end]
        if right := [one for one in some if one[2] in missing and not one[4]]:
            for one in right:
                if one[2] not in numbers.values():
                    use(one, one[2], True)
        elif len(some) == len(missing):
            for one, number in zip(some, missing):
                use(one, number)
        elif not some and len(missing) == 1:        # 13, 15, 15: the first of those was 14
            later = next((start for start, _ in chain if start > end), math.inf)
            twice = [one for one in found if one[4] and end < one[0] < later and one[2] == missing[0] + 1]
            text = next((text for start, text in texts if start == end and (head := words.heading(text)) and head.number), None)
            if len(twice) == 1 and text:
                use((end, text, 0, words.heading(text).bare or words.heading(text).name, True), missing[0])
                why[end] = f"The same number was heard at two chapters, so this must be {missing[0]}."
                numbers[twice[0][0], twice[0][1]] = twice[0][2]
    if chain:
        number = chain[-1][1].number
        for one in found:
            if one[0] > chain[-1][0] and not one[4]:
                number += 1
                use(one, number, one[2] == number)
                if one[2] != number:
                    why[one[0]] = f"“{one[3]}” was heard here, so the number is a guess."
    return numbers, why


def names_first(heads):
    """Whether this reader says the name of a chapter before its number. The last sentence of a chapter can also stand
    before a number, so most chapters must have one."""
    numbers = {head.number for head in heads if head.number and head.sure}
    led = {head.number for head in heads if head.number and head.led}
    return len(led) >= FEWEST and len(led) >= TITLED * len(numbers)


def _said_twice(hits):
    """Without the second "Chapter 3" after "Chapter 3 of The Lake by Ann Smith". The chapter begins at the first, but its title can
    follow the second."""
    found, introduced = [], introduces([head for _, head in hits])
    for start, head in hits:
        before = next((n for n in range(len(found) - 1, max(-1, len(found) - 5), -1)
                       if found[n][1].number == head.number and start - found[n][0] < LONG
                       and (found[n][1].introduced or introduced and start - found[n][0] >= CLIP)), None) if head.number else None
        if before is None:
            found.append((start, head))
        elif head.bare and not found[before][1].bare:
            found[before] = found[before][0], replace(head, introduced=True, sure=head.sure or found[before][1].sure)
    return found


def _from_number(hits):
    """Without the title that is said after "Chapter 5" and a pause. A list has it, so it is heard as that chapter once more, but the
    chapter begins at its number. If that is said again there too, it is the same word, and nothing goes."""
    found = []
    for start, head in hits:
        before, other = found[-1] if found else (0, None)
        if (other and head.number and other.number == head.number and start - before < CLIP
                and other.announced and not head.announced):
            found[-1] = before, replace(other, sure=other.sure or head.sure)
        else:
            found.append((start, head))
    return found


def _once(hits):
    """Without those that heard the same as the next one, because a piece goes on after the next pause. If the name comes
    first, the chapter begins there, so then it is the next one that goes."""
    hits = _said_twice(sorted(hits, key=lambda hit: hit[0]))
    if names_first([head for _, head in hits]):
        found = []
        for start, head in hits:
            if not any(other.led and start - at < LED_WITHIN and other.number == head.number
                       and (head.number or (other.bare or other.name) == (head.bare or head.name))
                       for at, other in found[-4:]):
                found.append((start, head))
        return found
    hits = _from_number(hit for hit in hits if hit[1].number or not hit[1].led)
    return [hit for hit, later in zip(hits, [*hits[1:], None])
            if not (later and hit[1].number and hit[1].number == later[1].number and later[0] - hit[0] < CLIP
                    and hit[1].sure <= later[1].sure        # "Chapter 1", and then "One" at the start of its text
                    and not usual_words().parts.at_start(hit[1].name))]


def inside(text, by, only_sure=True, words=None):
    """(place in the text, Heading) of the sentences in a longer text that are headings. by finds one in a text.

    A capital is also enough, as in "to the town Chapter 4", because after music there is often no full stop.
    """
    found, words = [], words or usual_words()
    starts = {0, *(match.end() for match in re.finditer(rf"[.!?:;…{SILENT}]\W*\s", text)),
              *(said.start for said in words.chapters.all(text) if text[said.start].isupper())}
    for start in sorted(starts):
        head = by(text[start:start + 200])
        if head and head.number and (head.sure or not only_sure) and not any(head.number == other.number for _, other in found):
            found.append((start, head))
    return found


def searched(spot):
    """Whether this piece is from the search through a whole stretch. It begins anywhere, so a chapter in it does not start where the
    piece does. The pieces for one place, such as after a pause, begin a little before their mark."""
    return spot.mark == spot.listen > 0


def _how_far(place, text, length):
    """About how many seconds after the start of a piece something is said, going by its place in the text."""
    return place / max(1, len(text)) * length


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


def _unsure_title(head, name):
    """What to say about a title that may be the first sentence of the chapter, or the other way around."""
    if head.bare and head.bare == name:
        return f"“{head.name.removeprefix(head.bare).strip(' :')}” was left out of the title, because most chapters have no title."
    if head.short and name.endswith(f": {head.short}") and (len(head.short.split()) > FIRST_WORDS or _PRONOUN.match(head.short)):
        return "The title may also be the first sentence of the chapter."
    return ""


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
    # A longer piece can begin in the pause before the same word. The later one is right after that pause.
    others = [(start, head) for start, head in others
              if not any(0 < later - start < CLIP and other.name == head.name for later, other in others)]
    found = sorted({start: head for start, head in [*others, *chain]}.items())
    gone = lacking(chain, bool(names))
    after_gap = {end: numbers for _, end, numbers in gone}
    doubtful = {start: _why(head, after_gap.get(start), names) for start, head in found
                if not head.sure or start in after_gap}
    heads = [head for _, head in found]
    given, dropped = ([head.name for head in heads], 0) if names else titled(heads)
    if not names and not names_first(heads):
        for (start, head), name in zip(found, given):
            if title := _unsure_title(head, name):
                doubtful[start] = f"{doubtful.get(start, '')} {title}".strip()
    chapters, made_up = [(start, name) for (start, _), name in zip(found, given)], set()
    if chapters[0][0] <= OPENING:
        doubtful = {0 if start == chapters[0][0] else start: why for start, why in doubtful.items()}
        chapters[0] = (0, chapters[0][1])
    else:
        chapters.insert(0, (0, OPENING_NAME))
        made_up = {0}
    missing = [number for _, _, numbers in gone for number in numbers]
    if names:
        missing += range(chain[-1][1].number + 1, len(names) + 1)
    note = f"{counts.chapters(len(chapters))} were found."
    if dropped:
        note += (f" {dropped} seemed to have a title, but the others have none, so "
                 f"{'that is' if dropped == 1 else 'those are'} probably the first sentence.")
    if missing:
        told = [names[number - 1] if names else str(number) for number in missing]
        note += f" Not heard: {', '.join(told[:12])}" + (" and more." if len(told) > 12 else ".")
    return Result(chapters, doubtful, missing, note, made_up=made_up)


def end_spots(pauses, last, duration):
    """The longest pauses near the end of the book, where the last chapter may end."""
    inside = [pause for pause in pauses if max(last + 20, duration - THE_END) < pause.mark < duration - 1
              and pause.length >= SHORT_PAUSE]
    return [_spot(pause) for pause in sorted(inside, key=lambda pause: -pause.length)[:END_SPOTS]]


def last_spots(pauses, chain, duration):
    """The longest pauses after the last chapter, if another one fits in there. That one can begin long before the end."""
    steps = [later[0] - start for (start, _), later in zip(chain, chain[1:])]
    last = chain[-1][0]
    if not steps or duration - last < ROOM_FOR_ONE * median(steps):
        return []
    inside = [pause for pause in pauses if last + 20 < pause.mark < duration - 5 and pause.length >= SHORT_PAUSE]
    return [_spot(pause) for pause in sorted(inside, key=lambda pause: -pause.length)[:LAST_SPOTS]]


def introduces(heads):
    """Whether this reader says something about the book at the chapters. Models leave that out in some of them."""
    return sum(head.introduced for head in heads) >= FEWEST


def with_title(by, text, others):
    """The one of these other texts of the same place that has a title, or else this text. by finds the Heading of a text."""
    old, introduced = by(text), ""
    for other in others if old else ():
        new = by(other)
        if new and new.number == old.number:
            if new.bare or new.short:
                return other if new.sure or not old.sure else f"{old.bare or old.name}. {other}"
            if new.introduced and not old.introduced:
                introduced = other
    return introduced or text


def introduced_spots(pauses, begin, mark):
    """Where the title can be heard after "Chapter 3 of The Lake by Ann Smith": in a piece with all of it, and after the pauses in
    it, because many readers say the number again before the title. Without the introduction, it is clear where a title ends."""
    first = bisect_left(pauses, begin + 2, key=lambda pause: pause.end)
    inside = [pause for pause in pauses[first:first + 60] if pause.end < begin + TITLE_WITHIN and pause.length >= SHORT_PAUSE]
    inside = sorted(sorted(inside, key=lambda pause: -pause.length)[:INTRODUCED_SPOTS], key=lambda pause: -pause.end)
    return [*(Spot(max(0, pause.end - BEFORE), mark, WITH_TITLE) for pause in inside), Spot(begin, mark, LONG)]


def start_spots(chapters, only_names=False):
    """Where names_at() and check() listen first."""
    return [Spot(max(0, start - (BEFORE if only_names else 0.2)), start, WITH_TITLE if only_names else CLIP) for start, _ in chapters]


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

    def __init__(self, pauses, duration, hear, progress, words, names, language="", openings=(), about=("", ""),
                 locked=Locked(), own=()):
        self.locked = locked
        self.pauses, self.duration, self.hear, self.progress = pauses, duration, hear, progress
        self.words, self.listed = Words(words, language, about=about), None
        self.own = [(start, name, _bare(name)) for start, name in own
                    if not never_said(name) and not has_no_title(name) and not self.words.heading(name + ".")]
        self.numbers, self.guesses = {}, {}         # what misread() found
        if names:
            self.listed = Names(names, self.words, openings)
        self.heard, self.texts, self.unsure = set(), [], set()
        self.links, self.with_list, self.heads = [], False, {}
        if locked.chapters:         # as if they were heard, so that their numbers are not missing
            self.texts = [(start, name + ".") for start, name in locked.chapters]
            self.look()

    def hits(self, by):
        found = []
        for mark, text in self.texts:
            number = self.numbers.get((mark, text), 0) if by == self.words.heading else 0
            key = by, mark, text, number
            if key not in self.heads:       # it is asked for again after every round
                self.heads[key] = (self.words.heading(text, number) if number else by(text)) or self.own_name(mark, text)
            if head := self.heads[key]:
                found.append((mark, head))
        return found

    def own_name(self, mark, text):
        """The Heading of a chapter that the book has here, if the reader says its name and that is no usual one, such as Sunset Road.
        Only the place makes it sure, because the same words can be a sentence anywhere else."""
        said = None
        for start, name, words in self.own:
            if abs(start - mark) <= AT_OWN:
                if said is None:
                    said = _bare(re.split(rf"[.:;!?…{SILENT}]", _clean(text), maxsplit=1)[0])
                if said and SequenceMatcher(None, " ".join(words), " ".join(said), autojunk=False).ratio() >= ALIKE:
                    return Heading(name)
        return None

    @property
    def by(self):
        return self.listed.find if self.with_list else self.words.heading

    @property
    def count(self):
        """How many chapters there are, or 0 if that is not known."""
        return len(self.listed.names) if self.with_list else 0

    def ask(self, places, text, hear=None):
        """[(Spot, what was heard)], without keeping it."""
        places = sorted((spot for spot in places if not self.locked.has(spot.mark)), key=lambda spot: (spot.mark, spot.listen))      # so that a file is read in order
        said = (hear or self.hear)(places, lambda share: self.progress(text, share)) if places else []
        return [(spot, with_silences(spot, text, self.pauses)) for spot, text in zip(places, said)]

    def listen(self, places, text, hear=None):
        for spot, said in self.ask(places, text, hear):
            self.heard.add(spot)
            self.texts.append((spot.mark, said))
        self.look()

    def guess(self):
        """Finds chapters whose number was not heard right, by the numbers around them."""
        self.numbers, self.guesses = {}, {}
        self.look()
        if not self.with_list and len(self.links) >= FEWEST:
            self.numbers, self.guesses = misread(self.texts, self.links, self.words)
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

    def end(self):
        """Listens after the last chapter. Between two chapters a missing number shows, but nothing tells that the last one
        is missing. Goes on as long as there is a new last chapter."""
        last = None
        while len(self.links) >= FEWEST and self.links[-1][0] != last:
            last = self.links[-1][0]
            # Before an epilogue the pause is often shorter, and the end credits are also there.
            spots = [*end_spots(self.pauses, last, self.duration), *last_spots(self.pauses, self.links, self.duration)]
            self.listen([spot for spot in dict.fromkeys(spots) if spot not in self.heard], AT_THE_END)
            self.guess()
        if last is not None:
            self.after_music(last)

    def after_music(self, last):
        """Some readers say the credits over music, without a pause before them. So where only music was heard near the end, this
        listens on until somebody speaks. The story is over where the music begins."""
        words = {}
        for mark, text in self.texts:
            words[mark] = words.get(mark) or bool(re.search(r"\w", _clean(text)))
        silent = [mark for mark, some in sorted(words.items()) if not some and max(last + 20, self.duration - THE_END) < mark]
        for step in range(0, LONGEST_JINGLE, STEP):
            spots = [Spot(mark + step, mark, LONG) for mark in silent if mark + step < self.duration - CLIP]
            said = self.ask([spot for spot in spots if spot not in self.heard], AT_THE_END)
            self.heard |= {spot for spot, _ in said}
            found = [(spot.mark, text) for spot, text in said if re.search(r"\w", _clean(text))]
            self.texts += found
            silent = [mark for mark in silent if mark not in dict(found)]
        self.guess()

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
        said = self.ask(places.values(), f"Listening for longer titles in {len(places)} places")
        for spot, text in said:
            if self.by(text):
                self.texts = [(mark, old) for mark, old in self.texts if mark != spot.mark] + [(spot.mark, text)]
        self.look()

    def only_names(self):
        """{start: name} of what comes after the last number and only has a name, such as an appendix. Its pause must be as
        long as those of the chapters, and the silence after it as that after a title."""
        if self.with_list or not (usual := self.usual()):
            return {}
        length, known = {pause.mark: pause.length for pause in self.pauses}, [mark for mark, _ in self.hits(self.by)]
        found = {}
        for mark, text in self.texts:
            text = _clean(text)
            name = _ended(text)
            if (mark > self.links[-1][0] + LED_WITHIN and length.get(mark, 0) >= NAME_ALONE * usual and len(name.split()) > 1
                    and _capitals(name) and not self.words.has_credits(name) and not self.words.is_ending(text)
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
            if self.words.has_credits(text):
                start = None
            elif start is None and not (name and _capitals(name)) and length.get(mark, 0) >= EPIGRAPH and len(text.split()) >= 5:
                start = mark
        return start if start is not None and start < EPIGRAPH_WITHIN and first - start < LONGEST_EPIGRAPH else None

    def titles(self):
        """Listens longer where a title did not end within the clip: up to the silence after it, if there is one."""
        if self.with_list or self.names_first:
            return
        starts = {pause.mark: pause.end for pause in self.pauses}
        asked = set()
        for _ in range(2):          # the longer pieces can show that most have a title, or that something is said about the book
            special = [(mark, head) for mark, head in self.hits(self.by) if not head.number]
            heads = [head for _, head in self.links]
            places, titled, introduced = [], share_of_titles(heads) >= TITLED, introduces([*heads, *(head for _, head in special)])
            for mark, head in [*self.links, *special] if self.links else ():
                if head.bare:
                    continue
                begin = max(0, starts.get(mark, mark) - BEFORE)
                if head.introduced or introduced and head.number:
                    places += introduced_spots(self.pauses, begin, mark)
                    continue
                # The first silence can be that between the number and the title.
                until = [pause.start for pause in silences(self.pauses, begin + BEFORE, begin + TITLE_WITHIN)
                         if pause.start >= begin + CLIP][:1]
                if until:
                    places.append(Spot(begin, mark, math.ceil(until[0] - begin + 1)))
                elif titled and head.number and not head.short:
                    places.append(Spot(begin, mark, WITH_TITLE))
            places = [spot for spot in places if spot not in asked]
            if not places:
                break
            asked.update(places)
            said = {}
            for spot, text in self.ask(places, "Listening longer for the titles"):
                said.setdefault(spot.mark, []).append(text)
            self.texts = [(mark, with_title(self.by, text, said.get(mark, ()))) for mark, text in self.texts]
            self.look()

    def places(self):
        """Every Place that was listened to. Where nothing was heard after a long pause, it listens again with more sound,
        because speech recognition often leaves out a single word."""
        length = {pause.mark: pause.length for pause in self.pauses}

        def all_places():
            texts = {}
            for mark, text in self.texts:
                if len(_clean(text)) > len(texts.setdefault(mark, "")):
                    texts[mark] = _clean(text)
            return [place_of(mark, length.get(mark, 0), text, self.words, self.duration) for mark, text in sorted(texts.items())]
        found = all_places()
        least = usual_weight(found, self.duration)
        listen = {spot.mark: spot.listen for spot in self.heard}
        empty = [Spot(listen[place.start], place.start, WITH_TITLE) for place in found
                 if place.start in listen and not re.search(r"\w", place.text) and place.pause >= least > 0]
        if empty:
            self.listen(empty, f"Listening again in {len(empty)} places where nothing was heard")
            found = all_places()
        return found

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
        parts = [part for part in self.missing() if part[0] != self.links[-1][0] or not self.has_its_end()]
        for begin, end, numbers in sorted(parts, key=lambda part: (part[1] - part[0]) / len(part[2])):
            if end - begin > left:
                continue
            left -= end - begin
            wanted.update(numbers)
            windows += self._windows(begin + 2, end - 2)
        if not windows:
            return
        what = durations.length(MOST_THROUGH - left, 60)
        found, only_sure = {}, any(head.sure for _, head in self.links)
        for spot, text in self.ask(windows, f"Searching {what} of the book for the missing chapters", hear):
            text = _clean(text)
            for place, head in inside(text, self.by, only_sure, self.words):
                if head.number in wanted:
                    found.setdefault(head.number, []).append((spot, _how_far(place, text, spot.length), text[place:], head))
        close = {near: None for some in found.values() for spot, *_ in some for near in self._near(spot)}
        said = self.ask(close, "Looking for the exact start of what was found", hear)
        exact, places, first = {pause.mark for pause in self.pauses}, [], self.names_first
        for near, text in said:
            text = _clean(text)
            for place, head in inside(text, self.by, only_sure, self.words):
                later = _how_far(place, text, CLIP)
                if later < GRID:
                    after = near.mark in exact and not place
                    mark = near.mark if after or not place else near.mark + max(0, later - BEFORE)
                    places.append((after, first and bool(head.led), mark, text[place:], head.number, near.listen))
        for number, some in found.items():
            for spot, later, text, _ in some:
                right = [near[:4] for near in places
                         if near[4] == number and spot.listen <= near[5] <= spot.listen + LONG]
                if right:       # the last one, because the others heard it further on
                    _, _, mark, text = max(right)
                else:
                    mark = spot.listen + later
                    self.unsure.add(mark)
                self.texts.append((mark, text))
        self.look()

    def has_its_end(self):
        """Whether it is only the length of the last chapter with a number that says that others follow it, and the rest says that
        they do not: a chapter with only a name comes after it, such as an epilogue, and all chapters begin after a pause that is
        longer than nearly all others, so another one would have been heard."""
        if self.with_list or len(steps := _steps(self.links)) < FOR_USUAL - 1:
            return False
        last, usual = self.links[-1][0], median(steps)
        named = [*(mark for mark, head in self.hits(self.by) if not head.number), *self.only_names()]
        if not any(mark > last and self.duration - mark < ROOM_FOR_ONE * usual for mark in named):
            return False
        length, starts = {pause.mark: pause.length for pause in self.pauses}, {start for start, _ in self.links}
        least = NAME_ALONE * min(length.get(start, 0) for start in starts)
        others = [pause for pause in self.pauses if self.links[0][0] < pause.mark < last and pause.length >= least
                  and pause.mark not in starts]
        unheard = {pause.mark for pause in self.pauses if last < pause.mark and pause.end < self.duration - 5
                   and pause.length >= least} - {spot.mark for spot in self.heard}
        return least >= LONG_PAUSE and len(others) <= len(starts) / 2 and not unheard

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


@dataclass(frozen=True)
class Known:
    """A chapter that is known before anybody listens, for who watches."""
    start: float | None         # None as long as nobody knows it
    name: str
    heard: bool | None = None   # False if it was not heard where it should be, and None if nobody listened there yet
    said: bool = True           # whether it can be heard at all, see never_said()
    was: tuple = ()             # its (start, name) in the book, if it is one of the book

    @property
    def moved(self):
        return bool(self.was) and self.start != self.was[0]

    @property
    def renamed(self):
        return bool(self.was) and self.name != self.was[1]


def _spoken(names):
    """(first, last) of the names without those around the book that nobody says."""
    said = [place for place, name in enumerate(names) if not never_said(name)]
    return (said[0], said[-1] + 1) if said else (0, 0)


class SoFar:
    """The chapters in what was heard up to now, for who watches."""

    def __init__(self, words=(), names=(), language="", openings=()):
        self.words, self.names = Words(words, language), list(names)
        self.first, last = _spoken(self.names)
        self.listed = Names(self.names[self.first:last], self.words, openings[self.first:last]) if last else None
        self.plain, self.ours = [], []
        self.rough = {}         # {Words.heading or Names.find: [(about when, whether the piece begins there, Heading)]}

    def add(self, mark, text, length=0):
        """Whether this begins like a chapter. length is that of a searched() piece, and then also whether there is one in it."""
        text = in_sentences(text)
        if length:
            return self._add_searched(mark, _clean(text), length)
        head, own = self.words.heading(text), self.listed.find(text) if self.listed else None
        for found, exact in ((head, self.plain), (own, self.ours)):
            # The search also listens after the pauses in the last sentences before a chapter, and those are no name of it.
            if found and not (self.rough and found.led and not names_first([head for _, head in exact])):
                exact.append((mark, found))
        return bool(head or own)

    def _add_searched(self, mark, text, length):
        found = False
        if (head := self.words.heading(text)) and not head.number:      # only numbers are missing, so nothing looks closer at others
            self.plain.append((mark, head))
            found = True
        for by, exact in ((self.words.heading, self.plain), (self.listed and self.listed.find, self.ours)):
            for place, head in inside(text, by, any(head.sure for _, head in exact), self.words) if by else ():
                later = _how_far(place, text, length)
                if head.led and not names_first([head for _, head in exact]):
                    head = replace(head, led="")
                # As through() does: the short pieces only say where it is if they begin with it.
                if length > CLIP or later < GRID:
                    at = mark + (max(0, later - BEFORE) if place and length <= CLIP else later)
                    self.rough.setdefault(by, []).append((at, length <= CLIP, head))
                    found = True
        return found

    def _hits(self, by, exact):
        """All (start, Heading). Where a chapter was only found by the search through a stretch, this has its best time up to now."""
        exact, rough = list(exact), {}      # another thread adds to them
        for at, close, head in list(self.rough.get(by, ())):
            if not any(other.number == head.number and abs(start - at) < LONG for start, other in exact):
                rough.setdefault(head.number, []).append((close, at, head))
        for some in rough.values():
            # The last of the short ones, because the others heard it further on.
            close, at, head = max(some, key=lambda one: one[:2])
            exact.append((at, head))
        return exact

    def _all_hits(self):
        return self._hits(self.words.heading, self.plain), self._hits(self.listed.find, self.ours) if self.listed else []

    def found(self):
        """(the chapters as (start, name), where some are missing as (from, to, which)). They are named as at the end, as far as
        that can be known yet."""
        plain, ours = self._all_hits()
        links, with_list = _links(plain, ours)
        names = self.listed.names if with_list else ()
        missing = [(begin, end, [names[number - 1] if names else str(number) for number in numbers])
                   for begin, end, numbers in lacking(links, with_list)]
        result = result_of(ours if with_list else plain, 0, names)
        chapters = [chapter for chapter in result.chapters if chapter[0] not in result.made_up]
        return chapters or [(start, head.name) for start, head in links], missing

    def known(self):
        """The list as Known, or None if there is none or it does not seem to be of this book. That is only clear after some
        chapters, so until then the list counts."""
        if not self.listed:
            return None
        plain, ours = self._all_hits()
        links, with_list = _links(plain, ours)
        if not with_list:
            if len(links) >= FEWEST:
                return None
            links = chain_of(_once(ours))
        starts = {self.first + head.number - 1: 0 if start <= OPENING else start for start, head in links}
        return [Known(starts.get(place), name, True if place in starts else None, not never_said(name))
                for place, name in enumerate(self.names)]


class CheckedSoFar:
    """The same while check() listens to the chapters that a book has, or names_at() with only_names."""

    def __init__(self, chapters, duration, words=(), language="", only_names=False):
        self.chapters, self.duration, self.only_names = list(chapters), duration, only_names
        self.words = Words(words, language)
        self.right = _Right(self.chapters, self.words)
        self.said = [not never_said(name) for _, name in self.chapters]
        self.texts = [None] * len(self.chapters)        # what was heard at every start
        self.starts = [None] * len(self.chapters)       # where the title was heard

    def add(self, mark, text, length=0):
        """Whether this begins like a chapter. Nobody searches whole stretches here."""
        rows = [row for row, (start, _) in enumerate(self.chapters) if start == mark]
        if self.only_names:
            for row in rows:
                self.texts[row] = self._better(self.texts[row], text, mark)
            return bool(self.words.heading(text))
        text, good = in_sentences(_shown(text)), False
        for row in rows:
            self.texts[row] = text
        for row, (start, _) in enumerate(self.chapters):
            low, high = _around(self.chapters, row, self.duration)
            if self.said[row] and self.starts[row] != start and (start == mark or low < mark < high) and self.right(row, text):
                good = True
                if self.starts[row] is None or abs(mark - start) < abs(self.starts[row] - start):
                    self.starts[row] = mark
        return good or bool(self.words.heading(text))

    def _better(self, old, new, mark):
        """What names_at() uses if it listens to the same start again."""
        if old is None or self.words.heading(old):
            return new if old is None else with_title(self.words.heading, old, [new])
        one, other = (_name_in(mark, text, self.words, self.duration) for text in (old, new))
        return new if other and not one.casefold().startswith(other.casefold()) else old

    def found(self):
        """None of them is missing, and those that were heard are in known()."""
        return [], []

    def known(self):
        return self._with_names() if self.only_names else self._with_starts()

    def _with_starts(self):
        moved = {row: start for row, start in enumerate(self.starts) if start is not None and start != self.chapters[row][0]}
        new, moved = _with_moved(self.chapters, moved)
        return [Known(*chapter, True if was[0] == at or row in moved else None if text is None or not said else False, said, was)
                for row, (chapter, was, at, text, said) in enumerate(zip(new, self.chapters, self.starts, self.texts, self.said))]

    def _with_names(self):
        texts = list(self.texts)        # another thread adds to them
        heads = [self.words.heading(text) if text else None for text in texts]
        given, found = _titles_of(heads), []
        for (start, old), text, head in zip(self.chapters, texts, heads):
            name, said = old, None
            if text is not None:
                name, said = _name_of(old, text, head, given.get(id(head)), place_of(start, 0, text, self.words, self.duration))
            found.append(Known(start, name, said, said is not None or not never_said(old), (start, old)))
        return found


def find(pauses, duration, hear, progress=lambda text, share: None, words=(), names=(), thorough=None,
         language="", openings=(), about=("", ""), locked=Locked(), own=()):
    """Listens where it is worth it. hear(spots, progress) gives the text for each of them.

    words are more words that announce a chapter. names is a list with the names of all chapters, if there is one, and
    openings the first words of each, if they are known.
    language is that of the book, such as "de", if it is known, and about its title and author. With thorough, it does not give up
    on chapters that are missing. It does not listen between those that are Locked and follow each other. own are the chapters
    that the book has, as (start, name), whose names count where they are said.
    """
    # Such titles would only be missing, and make the chapters beside them look doubtful.
    first, last = _spoken(names)
    before, after = names[:first], names[last:] if last else ()
    names, openings = names[first:last], openings[first:last]
    search = _Search(pauses, duration, hear, progress, words, names, language, openings, about, locked, own)
    # The pauses between chapters are among the longest, so usually the first rounds are enough.
    search.rounds(first_spots(pauses, duration, locked), "Listening after the longest pauses")
    if thorough and thorough.voiceless and len(search.links) < FEWEST:
        parts = thorough.voiceless(lambda share: progress("Looking for music between the chapters", share))
        search.rounds(music_spots(parts or [], pauses, duration), "Listening after music")
    if search.missing() and (more := more_spots(pauses, search.links, search.heard, duration, search.count)):
        search.listen(more, f"Looking for missing chapters in {len(more)} places")
    search.announced()
    if thorough and search.missing():
        if thorough.hear:
            search.again(thorough.hear)
        search.guess()
        search.through(thorough.hear)
    search.names_before()
    search.guess()
    search.titles()
    search.guess()          # again, because a longer text took the place of some
    search.end()
    result = result_of(search.hits(search.by), duration, search.listed.names if search.with_list else ())
    if result.chapters and not search.with_list:
        more = {start: (name, "Only this title was heard here, without a word such as “chapter”.")
                for start, name in search.only_names().items()}
        starts = [start for start, name in result.chapters if start > OPENING]
        if starts and not any(name.startswith("Epigraph") for _, name in result.chapters) and (
                quote := search.epigraph(starts[0])) is not None and quote > OPENING:
            more[quote] = ("Epigraph", "Nobody says “epigraph”. This is where such a quote usually is.")
        if more:
            result.chapters = sorted([*result.chapters, *((start, name) for start, (name, _) in more.items())])
            result.doubtful |= {start: why for start, (_, why) in more.items()}
            result.note = f"{counts.chapters(len(result.chapters))} were found.{result.note.partition('.')[2]}"
    if search.with_list and before and 0 in result.made_up:
        result.chapters[0] = (0, before[0])
    result.doubtful |= {start: search.guesses[start] for start, _ in result.chapters if start in search.guesses}
    result.doubtful |= {start: f"{result.doubtful.get(start, '')} {ESTIMATED}".strip()
                        for start, _ in result.chapters if start in search.unsure}
    if search.listed and not search.with_list and result.chapters:
        result.note += " They did not match the list of titles, so these are as they were heard."
    if result.chapters:
        last = result.chapters[-1][0]
        end = next((mark for mark, text in sorted(search.texts)
                    if mark > max(last + 20, duration - THE_END) and search.words.is_ending(text)), None)
        if end is not None:
            result.chapters.append((end, after[0] if search.with_list and after else "End credits"))
            result.made_up.add(end)
            result.note = f"{counts.chapters(len(result.chapters))} were found.{result.note.partition('.')[2]}"
        result.right = [start for start, _ in result.chapters if start not in result.doubtful and start not in result.made_up]
    else:
        result.places = search.places()
        if likely := sum(place.weight >= usual_weight(result.places, duration) > 0 for place in result.places):
            count = len(search.links)
            heard = ("No numbers were heard." if not count else
                     f"Only {count} chapter{'' if count == 1 else 's'} with a number {'was' if count == 1 else 'were'} heard, which can be chance.")
            result.note = (f"{heard} {likely} place{' looks' if likely == 1 else 's look'} like "
                           f"{'a chapter' if likely == 1 else 'chapters'}.")
        else:
            result.places = []
    result.heard = sorted((mark, _shown(text)) for mark, text in search.texts)
    return result


# ---------------------------------------------------------------- the chapters that a book has

_NO_NAME = re.compile(r"\W*(?:track|chapter|section|part|file|dis[ck]|cd|kapitel|hoofdstuk|chapitre|titel|title)?[\W\d_]*", re.IGNORECASE)


def has_no_title(name):
    """Whether it is only a number, or what a file was called."""
    return bool(_NO_NAME.fullmatch(name))


def _short_sentence(text):
    """The first sentence of what was heard, if it ends and is as short as most titles."""
    found = re.match(rf"([^.!?…。！？।{SILENT}]+)[.!?…。！？।{SILENT}]", _whole(_clean(text)))
    name = _tidy(found[1], " ,;:-–—") if found else ""
    return name if re.search(r"\w", name) and len(name.split()) <= FIRST_WORDS + 2 else ""


def _name_in(start, text, words, duration):
    """The name that the reader says at the start of a chapter, or an empty text."""
    head, place = words.heading(text), place_of(start, 0, text, words, duration)
    return place.name if head and head.sure or place.sure else ""


def _titles_of(heads):
    """{id of a Heading: the name to use} for those that are sure."""
    sure = [head for head in heads if head and head.sure]
    return {id(head): name for head, name in zip(sure, titled(sure)[0])}


def _name_of(old, text, head, given, place):
    """(the name for a chapter that the book calls old, whether the reader said it) from what was heard at its start. None is for
    one that nobody says."""
    if head is None and old.strip() and never_said(old):       # what is said there is no title
        return old, None
    if given or place.sure or place.credits and _NO_NAME.fullmatch(old):
        return given or place.name, True
    return _NO_NAME.fullmatch(old) and _short_sentence(text) or old, False


def names_at(pauses, duration, chapters, hear, progress=lambda text, share: None, words=(), language="", about=("", "")):
    """The names that the reader says at the starts that the book has. The starts stay."""
    words = Words(words, language, about=about)
    spots = start_spots(chapters, only_names=True)
    said = hear(spots, lambda share: progress("Listening to the start of every chapter", share)) if spots else []
    texts = [with_silences(spot, text, pauses) for spot, text in zip(spots, said)]

    def name_in(start, text):
        return _name_in(start, text, words, duration)
    # In a longer piece, a model sometimes leaves out the title and begins with the sentence after it. The usual piece then
    # has it, so that is heard too where there is no name, or one that is as long as a sentence.
    again = [row for row, (start, _) in enumerate(chapters) if not words.heading(texts[row])
             and not 0 < len(name_in(start, texts[row]).split()) <= FIRST_WORDS]
    short = [replace(spots[row], length=CLIP) for row in again]
    said = hear(short, lambda share: progress("Listening again where no title was heard", share)) if short else []
    for row, spot, text in zip(again, short, said):
        text, start = with_silences(spot, text, pauses), spot.mark
        old, name = name_in(start, texts[row]), name_in(start, text)
        if name and not old.casefold().startswith(name.casefold()):     # it can also be the first half of a long title
            texts[row] = text
    heads = [words.heading(text) for text in texts]
    introduced = introduces([head for head in heads if head])
    longer = [(row, spot) for row, head in enumerate(heads)
              if head and not head.bare and (head.introduced or introduced and head.number)
              for spot in introduced_spots(pauses, spots[row].listen, spots[row].mark)]
    said = hear([spot for _, spot in longer], lambda share: progress("Listening longer for the titles", share)) if longer else []
    others = {}
    for (row, spot), text in zip(longer, said):
        others.setdefault(row, []).append(with_silences(spot, text, pauses))
    for row, some in others.items():
        texts[row] = with_title(words.heading, texts[row], some)
        heads[row] = words.heading(texts[row])
    given = _titles_of(heads)
    length, new, doubtful = {pause.mark: pause.length for pause in pauses}, [], {}
    right = []
    for (start, old), text, head in zip(chapters, texts, heads):
        place = place_of(start, length.get(start, 0), text, words, duration)
        name, said = _name_of(old, text, head, given.get(id(head)), place)
        if said:
            right.append(start)
        elif said is False and _NO_NAME.fullmatch(old):
            doubtful[start] = ("This can also be the first sentence of the chapter." if _short_sentence(text) else
                               f"No title was heard here, but “{_shown(text)[:100]}”." if _shown(text) else "Nothing was heard here.")
        new.append((start, name))
    heard = [(start, _shown(text)) for (start, _), text in zip(chapters, texts)]
    changed = sum(one != two for one, two in zip(new, chapters))
    if not changed:
        return Result([], {}, [], "No other titles were heard. The reader may not say them.", heard)
    note = f"{counts.chapters(changed)} got another title."
    if doubtful:
        note += f" Look at {'the one that is' if len(doubtful) == 1 else f'the {len(doubtful)} that are'} not sure."
    return Result(new, doubtful, [], note, heard, right)


class _Right:
    """Whether what was heard is the name of a chapter that the book has."""

    def __init__(self, chapters, words):
        self.words, self.listed = words, Names([name for _, name in chapters], words)
        self.own = [words.heading(name + ".") for _, name in chapters]

    def __call__(self, row, text):
        head, mine = self.words.heading(text), self.own[row]
        if head and mine and head.sure and (head.number == mine.number if mine.number else head.name == mine.name):
            return True
        if mine and mine.number and (unread := self.words.unread(text)) and unread[1] == mine.number:
            return True
        other = self.listed.find(text)
        return bool(other and other.sure and other.number == row + 1)


def _around(chapters, row, duration):
    """(from, to) where the real start of this chapter can be."""
    start = chapters[row][0]
    return (max(start - NEAR, chapters[row - 1][0] + 1 if row else 0),
            min(start + NEAR, chapters[row + 1][0] - 1 if row + 1 < len(chapters) else duration))


def _with_moved(chapters, moved):
    """(the chapters with the starts in moved, as {row: start}, and what is left of moved)."""
    moved = dict(moved)
    new = [(moved.get(row, start), name) for row, (start, name) in enumerate(chapters)]
    for row in range(1, len(new)):          # two that were moved towards each other
        if new[row][0] <= new[row - 1][0]:
            for one in (row - 1, row):
                moved.pop(one, None)
                new[one] = chapters[one]
    moved = {row: start for row, start in moved.items() if row or start > OPENING}
    if chapters and 0 not in moved:
        new[0] = chapters[0]
    return new, moved


def check(pauses, duration, chapters, hear, progress=lambda text, share: None, words=(), language="", about=("", "")):
    """Whether the reader says every name where its chapter starts. One that is said nearby gets its start there."""
    words = Words(words, language, about=about)
    right = _Right(chapters, words)
    said_by = [not never_said(name) for _, name in chapters]
    texts, moved = [], {}

    def ask(places, text):
        said = hear(places, lambda share: progress(text, share)) if places else []
        said = [in_sentences(text) for text in said]
        texts.extend((spot.mark, _shown(text)) for spot, text in zip(places, said))
        return said
    rows = [row for row in range(len(chapters)) if said_by[row]]
    said = ask(start_spots([chapters[row] for row in rows]), "Listening to every chapter")
    good = {row for row, text in zip(rows, said) if right(row, text)}
    places = []
    for row in rows:
        if row not in good:
            start, (low, high) = chapters[row][0], _around(chapters, row, duration)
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
    new, moved = _with_moved(chapters, moved)
    lost = [row for row in rows if row not in good and row not in moved]
    if len(good) + len(moved) < max(min(FEWEST, len(rows)), len(rows) * 0.3) or not rows:
        few = len(good) + len(moved)
        return Result([], {}, [], f"{f'Only {few}' if few else 'None'} of the {len(chapters)} chapters were heard where they "
                      "should be, so nothing was changed. The reader may not say them, or they belong to another "
                      "reading of the book.", sorted(texts))
    note = f"{counts.chapters(len(good))} {'is' if len(good) == 1 else 'are'} right."
    if moved:
        note += f" {len(moved)} got a better start."
    if lost:
        note += f" {len(lost)} could not be heard."
    if silent := sum(bool(name.strip()) and not said for (_, name), said in zip(chapters, said_by)):
        note += f" {silent} {'is' if silent == 1 else 'are'} an opening or credits, which nobody announces, so {'it' if silent == 1 else 'they'} stayed."
    return Result(new, {new[row][0]: "This title was not heard here." for row in lost}, [], note, sorted(texts),
                  [new[row][0] for row in rows if row not in lost])
