"""The words and numbers that announce a chapter, in every language. No window code in here.

word_lists.py has the lists. This makes all numbers of them that a book can have, such as "einundzwanzig" out of eins and
zwanzig, and reads them in what was heard.
"""

import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import lru_cache

from converter.audio.word_lists import LISTS

KINDS = {"chapter": "Chapter", "part": "Part", "other": "Other titles", "opening": "Opening credits", "closing": "End credits",
         "ending": "The end", "read_by": "Read by"}
# The window does not show the words for the credits and for who reads the book. Readers rarely say the first ones, and the app
# only needs the others to tell such a sentence from a title.
# Changes of the user can still have these, from when each of them had a line of its own, and the last one had no sentences.
_OLDER = {**dict.fromkeys(("prologue", "epilogue", "interlude", "foreword", "introduction", "afterword", "thanks", "note", "appendix"),
                          "other"), "the_end": "ending"}
COUNTED = [*range(1, 21), *range(30, 100, 10)]      # the numbers that a list has
ORDERS = ("both", "word first", "number first", "around")
SURE = 5            # letters. A shorter word of another language, such as Tak or Son, is often an ordinary one in this book
MOST_TOKENS = 8     # of a number, such as "nine hundred and ninety-nine"
ALIKE = 0.86        # how much two words must be alike to be one that was misheard. Daniel and Danielle are less
SHORTEST = 5        # letters. In a shorter word, one other letter often makes another word

# How 21 is made: the ones first or last, what stands between them, and which of the two is said as "first" in "twenty-first".
_MADE = {"en": ("last", "-", "ones"), "de": ("first", "und", "tens"), "nl": ("first", "en", "tens"), "da": ("first", "og", "tens"),
         "fr": ("last", "-", "ones"), "es": ("last", " y ", "both"), "it": ("last", "", "tens"), "pt": ("last", " e ", "both"),
         "pl": ("last", " ", "both"), "sv": ("last", "", "ones"), "no": ("last", "", "ones"), "fi": ("last", "", "both"),
         "ru": ("last", " ", "ones"), "uk": ("last", " ", "ones"), "cs": ("last", " ", "both"), "tr": ("last", " ", "ones"),
         "hu": ("last", "", "ones"), "ro": ("last", " și ", "ones"), "el": ("last", " ", "both"),
         "ar": ("first", " و", "both"), "hi": ("last", " ", "ones")}
# In Hindi, all of 21 to 99 have a word of their own. These are from the number lists of Unicode (CLDR).
_HINDI = """
    इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस
    इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस
    इकतालीस बयालीस तैंतालीस चौवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास
    इक्यावन बावन तिरेपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ
    इकसठ बासठ तिरेसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर
    इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उनासी
    इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी
    इक्यानबे बानबे तिरानबे चौरानबे पंचानबे छियानबे सत्तानबे अट्ठानबे निन्यानबे""".split()
# How 100 is said, and what stands before the rest of 101 to 199.
_HUNDRED = {"de": (("hundert", "einhundert"), ("hundert", "einhundert", "hundertund")),
            "nl": (("honderd",), ("honderd", "honderd ", "honderden", "honderd en ")),
            "fr": (("cent",), ("cent ",)), "es": (("cien",), ("ciento ",)), "it": (("cento",), ("cento",)),
            "pt": (("cem",), ("cento e ",)), "pl": (("sto",), ("sto ",)),
            "sv": (("hundra", "etthundra", "ett hundra"), ("hundra", "etthundra", "ett hundra ")),
            "no": (("hundre", "ett hundre"), ("hundre og ", "ett hundre og ")),
            "da": (("hundrede", "et hundrede"), ("hundrede og ", "et hundrede og ")), "fi": (("sata",), ("sata",)),
            "ru": (("сто",), ("сто ",)), "uk": (("сто",), ("сто ",)), "cs": (("sto",), ("sto ",)), "tr": (("yüz",), ("yüz ",)),
            "hu": (("száz",), ("száz",)), "ro": (("o sută",), ("o sută ",)), "el": (("εκατό",), ("εκατόν ",))}
# Numbers in signs that stand for themselves.
_SIGNS = {**{sign: number for number, sign in enumerate("一二三四五六七八九", 1)}, "两": 2, "兩": 2, "〇": 0, "零": 0,
          **{sign: number for number, sign in enumerate("일이삼사오육칠팔구", 1)}, "十": 10, "십": 10, "百": 100, "백": 100}
_SIGN = f"[{''.join(_SIGNS)}]"
# "3. Kapitel": in these languages a number with a full stop is "third".
_DOTTED = {"de", "sv", "no", "da", "fi", "cs", "pl", "hu", "tr"}
_ENDS = "st|nd|rd|th|ste|de|er|re|e|ème|eme|º|ª|°|η|ο|-?[а-яії]{1,3}|'?[a-zıü]{2,4}"
GAP = "…"           # in what is said at the end of a book, for the words that are different in every book
MOST_IN_GAP = 80    # letters
END = ".:!,。，：！،।"       # what can stand after a heading

# What speech recognition writes for a number that sounds the same. Only for a number that is missing.
SOUNDS_LIKE = {"won": 1, "wan": 1, "to": 2, "too": 2, "tu": 2, "tree": 3, "free": 3, "for": 4, "fore": 4, "fife": 5,
               "sex": 6, "sicks": 6, "ate": 8, "nein": 9, "tan": 10, "tin": 10}


def folded(text):
    """Without capitals and accents, because speech recognition does not always write them."""
    found = "".join(letter for letter in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(letter))
    return found.replace("’", "'").replace("ʼ", "'")


def nearly(one, two):
    """Whether two folded words are the same one with a small mistake in it, such as Interlude and Interlud."""
    return (min(len(one), len(two)) >= SHORTEST and one[0] == two[0]
            and SequenceMatcher(None, one, two, autojunk=False).ratio() >= ALIKE)


def misspelt(one, two):
    """The same for words that nearly() does not need to tell apart from others, because one of them is in a list. In a word of
    seven letters, it already sees two of them as too many."""
    return nearly(one, two) or (len(one) == len(two) >= 7 and one[0] == two[0]
                                and sum(mine != other for mine, other in zip(one, two)) == 1)


def slip(heard, right):
    """The same for two folded words in a longer sentence, where shorter words are safe too. The last letter must be right, because
    it often says who does something and when: "This concluded the day" is no end of a book. Only an s can be too much or missing."""
    return (min(len(heard), len(right)) >= 4 and heard[0] == right[0]
            and (heard[-1] == right[-1] or heard + "s" == right or right + "s" == heard)
            and (misspelt(heard, right) or SequenceMatcher(None, heard, right, autojunk=False).ratio() >= ALIKE))


_TOKEN = re.compile(rf"[^\s\-‐–—{re.escape(END)}?;…\"“”„()\[\]‖\u200b]+")


def _key(text):
    """A number as it is looked up. In Norwegian, only the å tells åttende, the eighth, from attende, the eighteenth."""
    return " ".join(_TOKEN.findall(folded(unicodedata.normalize("NFC", text.casefold()).replace("å", "aa"))))


def groups(text):
    """The words of a line in a list, each with the other ways to say it: "Prologue/Prolog, Glossary" is [["Prologue", "Prolog"],
    ["Glossary"]]. "Canto N" says no more than "Canto"."""
    found = []
    for part in re.split(r"[,،，、]", re.sub(r"\.{3,}", GAP, text)):
        ways = (re.sub(r"\s+N$", "", " ".join(way.split())) for way in part.split("/"))
        if some := [way for way in ways if way.strip(f"{GAP} ")]:
            found.append(some)
    return found


def split(text):
    """All words of a line in a list."""
    return [word for ways in groups(text) for word in ways]


def joined(found):
    """The line of what groups() gives."""
    return ", ".join("/".join(ways) for ways in found)


def added(line, usual):
    """What a line has besides the usual one, and nothing twice."""
    there, found = {folded(word) for word in split(usual)}, []
    for ways in groups(line):
        new = {folded(word): word for word in ways if folded(word) not in there}
        there |= new.keys()
        if new:
            found.append([*new.values()])
    return joined(found)


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    order: str
    words: dict         # {kind: [words]}
    numbers: dict       # {folded number: its value}, as three and third
    firsts: frozenset   # those that are like third

    def has(self, *kinds):
        return [word for kind in kinds for word in self.words.get(kind, ())]


def _listed(text):
    """{1: ["eins"], ...} of a line with numbers."""
    parts = [[one.strip() for one in part.split("/") if one.strip()] for part in text.split(",")]
    return {number: part for number, part in zip(COUNTED, parts) if part}


def _english():
    """Up to 999, because this is the one with the most long books."""
    one = _listed(LISTS["en"]["numbers"])
    said = {number: names[0] for number, names in one.items()}

    def below(number):
        if number in said:
            return said[number]
        return f"{said[number // 10 * 10]}-{said[number % 10]}"
    found = {_key(below(number)): number for number in range(1, 100)}
    for number in range(100, 1000):
        hundreds, rest = divmod(number, 100)
        for first in (said[hundreds], "a") if hundreds == 1 else (said[hundreds],):
            for between in (" ", " and ") if rest else ("",):
                found[_key(f"{first} hundred{between}{below(rest) if rest else ''}")] = number
        if 0 < rest < 10:
            found[_key(f"{said[hundreds]} oh {said[rest]}")] = number
    return found


def _names(code, ones, firsts):
    """({number: how it is written}, the same as "first") of all numbers of a language, out of those in its list. The usual way
    is first."""
    cards = {number: list(names) for number, names in ones.items()}
    order, usual, first = _MADE.get(code, ("last", " ", "ones"))

    def both(ten, unit, named=False):
        """How such a number is written out of a ten and a one."""
        between = " " if named else usual
        if order == "first":
            if code == "de":
                unit = "ein" if unit == "eins" else unit
            unit = "een" if unit == "één" else unit
            middle = "ën" if code == "nl" and unit.endswith("e") else between
            return [unit + middle + ten]
        if code == "it":        # ventuno, not ventiuno
            ten = ten[:-1] if unit[0] in "uo" and ten[-1] in "aei" else ten
            unit = "tré" if unit == "tre" else unit
        if code == "hu":
            ten = {"húsz": "huszon"}.get(ten, ten)
        return [ten + between + unit] + ([f"{ten} {unit}", ten + unit] if code not in _MADE else [])
    ordinals = {number: list(names) for number, names in firsts.items()}
    # "The first" has a word of its own, which is not always the one in "twenty-first".
    in_ordinal = {number: names[:] for number, names in ordinals.items()}
    in_ordinal[1] = {"fr": ["unième"], "hu": ["egyedik"], "ro": ["unulea", "una"], "ar": ["الحادي"]}.get(code, in_ordinal.get(1, []))
    in_ordinal[2] = {"hu": ["kettedik"]}.get(code, in_ordinal.get(2, []))
    if code == "ro":
        in_ordinal = {number: [re.sub("^al? ", "", name) for name in names] for number, names in in_ordinal.items()}
    for ten in range(20, 100, 10):
        for one in range(1, 10):
            if code == "fr" and ten in (70, 90):
                continue
            number = ten + one
            cards[number] = [text for t in ones.get(ten, ()) for o in ones.get(one, ()) for text in both(t, o)]
            tens = ones.get(ten, ()) if first == "ones" else ordinals.get(ten, ())
            units = ones.get(one, ()) if first == "tens" else in_ordinal.get(one, ())
            if code == "it":
                ordinals[number] = [re.sub("[aeioué]$", "", text) + end for text in cards[number] for end in ("esimo", "esima")]
            else:
                ordinals[number] = [text for t in tens for o in units for text in both(t, o, first == "both" and code not in ("fi", "ar"))]
    if code == "es":
        for one in range(1, 10):
            cards[20 + one][:0] = ["veinti" + {"dos": "dós", "tres": "trés", "seis": "séis"}.get(name, name) for name in ones.get(one, ())]
    if code == "ro":        # "al douăzeci și unulea", with the word in front only once
        for number in (ten + one for ten in range(20, 100, 10) for one in range(1, 10)):
            ordinals[number] = [start + name for name in ordinals.get(number, ()) for start in ("al ", "a ", "")]
    if code == "it":        # ventitreesimo and ventiseiesimo keep the last letter
        for number in (ten + one for ten in range(20, 100, 10) for one in (3, 6)):
            ordinals[number] += [re.sub("é$", "e", text) + end for text in cards.get(number, ()) for end in ("esimo", "esima")]
    if code == "hi":
        for number, word in zip((number for number in range(21, 100) if number % 10), _HINDI, strict=True):
            cards[number], ordinals[number] = [word], [word + "वाँ", word + "वां"]
    if code == "cs":
        ordinals |= {ten + one: ordinals.get(ten + one, []) + [f"{t} {o}" for t in ones.get(ten, ()) for o in firsts.get(one, ())]
                     for ten in range(20, 100, 10) for one in range(1, 10)}
    if code == "fr" and {60, 80} <= ones.keys():
        score = "quatre-vingt"
        for names, unit, last in ((cards, ones, "un"), (ordinals, {**firsts, 1: ["unième"]}, "unième")):
            for ten in range(20, 70, 10):
                names[ten + 1] = [f"{ones[ten][0]} et {last}"]
            for number in range(10, 20):
                names[60 + number] = [f"soixante{'-et-' if number == 11 else '-'}{name}" for name in unit.get(number, ())]
                names[80 + number] = [f"{score}-{name}" for name in unit.get(number, ())]
            for number in range(1, 10):
                names[80 + number] = [f"{score}-{name}" for name in unit.get(number, ())]
        cards[80] = [score, score + "s"]
        # In Belgium and Switzerland
        for ten, name in ((70, "septante"), (80, "huitante"), (90, "nonante")):
            for names, unit, last, whole in ((cards, ones, "un", name), (ordinals, firsts, "unième", name[:-1] + "ième")):
                names[ten] = [*names.get(ten, ()), whole]
                names[ten + 1] = [*names[ten + 1], f"{name} et {last}"]
                for number in range(2, 10):
                    names[ten + number] = [*names[ten + number], *(f"{name}-{one}" for one in unit.get(number, ()))]
    if code in _HUNDRED:
        whole, before = _HUNDRED[code]
        cards[100] = list(whole)
        for number in range(1, 100):
            cards[100 + number] = [start + name for start in before for name in cards.get(number, ())]
    if code == "de":        # erstes, erster, ersten
        ordinals = {number: [name + end for name in names for end in ("", *"rsnm")] for number, names in ordinals.items()}
    return cards, ordinals


def _made(code, ones, firsts):
    """({folded number: its value}, the same as "first") of all numbers of a language."""
    found = []
    for table in _names(code, ones, firsts):
        said = [(name, number) for number, names in reversed(table.items()) for name in names]
        plain = {_key(folded(name)): number for name, number in said}       # also without any accents
        found.append(plain | {_key(name): number for name, number in said})
    return tuple(found)


@lru_cache(8)
def _written(code, version):
    lists = lists_of(code)
    return {number: names[0] for number, names in _names(code, _listed(lists["numbers"]), {})[0].items() if names}


def in_words(number, code):
    """A number as a word of this language, such as "einundzwanzig", or an empty text if that is not known. In a language that is
    not in _MADE, those above 20 are only a guess that is good enough for reading them."""
    return _written(code, version).get(number, "") if code in _MADE else ""


file = None         # with the changes of the user. The app says where. Without one, nothing is kept
changes = {}        # {code: {"words": {kind: line}, "order": ...}} with only the words that LISTS does not have, so that who added a
                    # word also gets the new ones of a later version. A language that is not in LISTS also has its numbers
version = 0         # goes up with every change, for what is made of these words


def built(lists):
    """The same as languages(), of other lists. For who is still changing them."""
    return {code: _built(code, one) for code, one in lists.items()}


def lists_of(code):
    """The lines of a language, with the changes of the user. Empty for one that is unknown."""
    own, usual = changes.get(code, {}), LISTS.get(code, {})
    return {"name": "", "order": "both", "numbers": "", "ordinals": "", **usual, **own,
            "words": usual.get("words", {}) | {kind: ", ".join(filter(None, [usual.get("words", {}).get(kind), line]))
                                               for kind, line in own.get("words", {}).items()}}


def _keys(code):
    """What the user can change besides the words. The numbers of a language in LISTS are complete, and right or wrong for all."""
    return ("order",) if code in LISTS else ("name", "order", "numbers", "ordinals")


def _checked(code, lists):
    """What can be used of the changes of one language. Raises ValueError if it is something else."""
    if not isinstance(lists, dict) or not isinstance(lists.get("words", {}), dict):
        raise ValueError
    found = {key: lists[key] for key in _keys(code) if key in lists}
    # A word list to share has every word on its own.
    words = {kind: ",".join(map(str, line)) if isinstance(line, list) else line for kind, line in lists.get("words", {}).items()
             if kind in KINDS or kind in _OLDER}
    if not all(isinstance(text, str) for text in [*found.values(), *words.values()]) or found.get("order", "both") not in ORDERS:
        raise ValueError
    for older, now in _OLDER.items():
        words[now] = ",".join([words.get(now, ""), words.pop(older, "")])
    usual = LISTS.get(code, {}).get("words", {})
    words = {kind: own for kind, line in words.items() if (own := added(line, usual.get(kind, "")))}
    return found | ({"words": words} if words else {})


def _take(new):
    global version
    changes.clear()
    changes.update(new)
    version += 1
    languages.cache_clear()


def load(path):
    """Reads the changes of the user. Gives what is wrong with the file, or an empty text. A part that is wrong is left
    out, and the rest is still used."""
    global file
    file, new, wrong = path, {}, []
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
        for code, lists in kept.items():
            try:
                new[code] = _checked(code, lists)
                if code not in LISTS and not split(new[code].get("words", {}).get("chapter", "")):
                    raise ValueError
            except ValueError:
                new.pop(code, None)
                wrong.append(code)
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError) as error:
        wrong.append(str(error))
    _take(new)
    return f"Some of your words for chapters could not be used ({', '.join(wrong)}). They are in {path}." if wrong else ""


def different(code, lists):
    """What the lines of a language have that is not in LISTS, as in changes."""
    usual = LISTS.get(code, {})
    found = {key: lists[key] for key in _keys(code) if lists[key] != usual.get(key, "")}
    words = {kind: own for kind, line in lists["words"].items() if (own := added(line, usual.get("words", {}).get(kind, "")))}
    return found | ({"words": words} if words else {})


def to_share(code, lists):
    """The text of a file with the words that somebody added to a language, for who wants them too."""
    own = different(code, lists)
    if words := own.get("words"):
        own["words"] = {kind: list(map("/".join, groups(line))) for kind, line in words.items()}
    return json.dumps({code: {"name": lists["name"], **own}}, ensure_ascii=False, indent=2) + "\n"


def shared(text):
    """{code: what a file of to_share() has for that language}. Raises ValueError if it is something else."""
    kept = json.loads(text)
    if not isinstance(kept, dict) or not kept:
        raise ValueError
    found = {code: _checked(code, lists) for code, lists in kept.items()}
    if any(code not in LISTS and not (re.fullmatch(r"[a-z]{2,3}", code) and one.get("name")) for code, one in found.items()):
        raise ValueError
    return found


def change(code, lists):
    """The lines of a language from now on. Only what is different from the usual ones is kept. None gives the usual ones back,
    and removes a language of the user."""
    new = dict(changes)
    new.pop(code, None)
    if lists is not None and (own := different(code, lists)):
        new[code] = own
    if file is not None:
        file.parent.mkdir(parents=True, exist_ok=True)
        part = file.with_name(file.name + ".part")
        part.write_text(json.dumps(new, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(part, file)
    _take(new)


def _built(code, lists):
    numbers, firsts = _made(code, _listed(lists.get("numbers", "")), _listed(lists.get("ordinals", "")))
    if code == "en":
        numbers = {**numbers, **_english()}
    return Language(code, lists["name"], lists.get("order", "both"),
                    {kind: split(line) for kind, line in lists.get("words", {}).items()}, {**firsts, **numbers}, frozenset(firsts))


@lru_cache(1)
def languages():
    """{code: Language}"""
    return {code: _built(code, lists_of(code)) for code in [*LISTS, *(code for code in changes if code not in LISTS)]}


def _loosely(word):
    """A pattern for a word, in which accents can be left out."""
    found = []
    for letter in word:
        plain = folded(letter)
        found.append(r"\s+" if letter == " " else "['’]" if letter in "'’" else
                     f"[{letter}{plain}]" if len(plain) == 1 and plain != letter.lower() else re.escape(letter))
    return "".join(found)


def any_of(words):
    """A pattern for whole words, the longest first. It never matches if there are none."""
    some = sorted({word.lower(): word for word in words}.values(), key=len, reverse=True)
    return rf"(?<!\w)(?:{'|'.join(map(_loosely, some)) or '(?!)'})(?!\w)"


def sentences(words):
    """A pattern for what is said at the end of a book, in which GAP can stand for some words. If the last ones are open, the
    sentence must end after them. Otherwise "End of" would also be the start of an ordinary one."""
    ends, found = rf"(?=\s*(?:[{END}‖]|$))", []
    for word in words:
        said, last = "", ""
        for piece in re.split(f"({GAP})", word):
            piece = piece.strip()
            if piece == GAP:
                said += rf"[^.!?;。！？।‖]{{1,{MOST_IN_GAP}}}?"
            elif piece:         # Chinese and Japanese have no spaces around a word
                near = [r"\b" if ord(letter) < 0x3000 else "" for letter in (piece[0], piece[-1])]
                said += near[0] + _loosely(piece) + near[1]
            last = piece or last
        found.append(said + (ends if last == GAP or GAP not in word else ""))
    return f"(?:{'|'.join(found) or '(?!)'})"


def around(word):
    """Whether the number is inside this word, as in 第N章."""
    return bool(re.search(r"(?<![A-Za-z])N(?![A-Za-z])", word)) and len(word) > 1


@dataclass(frozen=True)
class Said:
    """A word with its number, and where they are in the text."""
    start: int
    end: int
    name: str           # as it is written, without a number inside it
    number: int = 0     # 0 if it could not be read
    template: str = ""
    place: tuple = field(default=(), compare=False)     # (start, end) of the number, if it follows the word or is inside it

    def written(self, number=None):
        number = self.number if number is None else number
        return self.template.replace("N", str(number)) if self.template else f"{self.name.capitalize()} {number}"


def roman(letters):
    """The value of a Roman number up to 399, or 0 if it is none."""
    if not re.fullmatch(r"C{0,3}(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})", letters) or letters in ("", "C", "L"):
        return 0
    values = [{"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}[letter] for letter in letters]
    return sum(-value if value < max(values[place:]) else value for place, value in enumerate(values))


def _from_signs(text):
    if text.isdecimal():
        return int(text)
    total = now = 0
    for sign in text:
        value = _SIGNS[sign]
        if value >= 10:
            total, now = total + (now or 1) * value, 0
        else:
            now = now * 10 + value
    return total + now


class Counted:
    """Words that have a number, in all languages at once. The language of the book goes first where two of them do not agree.
    kind is "chapter", or "part" for everything with a number that does not count along with the chapters, also Interlude 2."""

    def __init__(self, kind, codes, own=(), there=None):
        there = there or languages()
        self.numbers, self.firsts, self.templates, self.dotted = {}, {}, [], set()
        plain = {}
        for code in codes:
            language = there[code]
            for word in [*language.has(kind), *(_sure(language.has("other"), code, codes[0]) if kind == "part" else ())]:
                if around(word):
                    self.templates.append(word)
                    continue
                key = folded(word)
                plain.setdefault(key, word)
                self.numbers[key] = {**language.numbers, **self.numbers.get(key, {})}
                if language.order in ("both", "number first"):
                    self.firsts[key] = self.firsts.get(key, frozenset()) | language.firsts
                if code in _DOTTED:
                    self.dotted.add(key)
        everything = {}
        for code in reversed(codes[:6]):
            everything |= there[code].numbers
        for word in own:
            if around(word):
                self.templates.insert(0, word)
            else:
                plain[folded(word)] = word
                self.numbers[folded(word)] = everything
        self.word = re.compile(any_of(plain.values()), re.IGNORECASE)
        self.inside = re.compile("|".join(
            re.escape(word).replace("N", rf"\s*(\d{{1,3}}|{_SIGN}{{1,6}})\s*", 1) for word in self.templates) or "(?!)")

    def all(self, text):
        """Every Said in a text, in order."""
        found = [Said(match.start(), match.end(), match[0], _from_signs(match[match.lastindex]),
                      self.templates[match.lastindex - 1], match.span(match.lastindex)) for match in self.inside.finditer(text)]
        for match in self.word.finditer(text):
            if said := self._after(text, match) or self._before(text, match):
                found.append(said)
        return sorted((said for said in found if said.number), key=lambda said: said.start)

    def search(self, text):
        return next(iter(self.all(text)), None)

    def at_start(self, text):
        return next((said for said in self.all(text) if not said.start), None)

    def _after(self, text, match):
        if not (space := re.compile(r"\s+(?:(?:number|nummer|numero|número|numéro)\s+)?", re.IGNORECASE).match(text, match.end())):
            return None
        at = space.end()
        if digits := re.compile(r"\d{1,3}(?!\w)").match(text, at):
            return Said(match.start(), digits.end(), match[0], int(digits[0]), place=digits.span())
        if read := number_at(text, at, self.numbers[folded(match[0])]):
            return Said(match.start(), read[1], match[0], read[0], place=(at, read[1]))
        # In small letters only before a full stop or "of", because "the chapter I wrote" can be without capitals too.
        letters = re.compile(rf"[IVXLC]{{1,15}}(?!\w)|[ivxlc]{{1,15}}(?=\s*(?:[{END}‖]|$|of\b))").match(text, at)
        value = letters and roman(letters[0].upper())
        return Said(match.start(), letters.end(), match[0], value, place=letters.span()) if value else None

    def _before(self, text, match):
        """Third chapter, if nothing follows it, because "The third chapter was long" is an ordinary sentence."""
        key = folded(match[0])
        if key not in self.firsts or not re.compile(rf"\s*(?:[{END}‖]|$)").match(text, match.end()):
            return None
        before = text[max(0, match.start() - 60):match.start()]
        moved = match.start() - len(before)
        dot = r"\.|" if key in self.dotted else ""
        digits = re.search(rf"(?<!\w)(\d{{1,3}})(?:{dot}{_ENDS})\s+$", before, re.IGNORECASE)
        if digits:
            start, number = digits.start(), int(digits[1])
        else:
            tokens = list(_TOKEN.finditer(before))[-MOST_TOKENS:]
            for token in tokens:
                read = number_at(before, token.start(), self.numbers[key])
                # "Three chapters" is no heading, but "Third chapter" is. Only a list of firsts says which is which.
                if read and not before[read[1]:].strip() and _key(before[token.start():read[1]]) in self.firsts[key]:
                    start, number = token.start(), read[0]
                    break
            else:
                return None
        if article := re.search(r"(?<!\w)(?:the|das|der|het|de|le|la|el|il|o|a)\s+$", before[:start], re.IGNORECASE):
            start = article.start()
        return Said(moved + start, match.end(), match[0], number)


def number_at(text, at, numbers):
    """(the number in words that begins here, where it ends) or None. The longest one, so "twenty-one" is not 20."""
    tokens, end = [], at
    while len(tokens) < MOST_TOKENS and (token := _TOKEN.match(text, end)):
        tokens.append(token)
        between = re.compile(r"\s+|[-‐]").match(text, token.end())
        if not between:
            break
        end = between.end()
    for count in range(len(tokens), 0, -1):
        if value := numbers.get(_key(text[at:tokens[count - 1].end()])):
            return value, tokens[count - 1].end()
    return None


def in_order(code="", there=None):
    """The codes of all languages, that of the book first and then English."""
    there = there or languages()
    return [*dict.fromkeys([*([code] if code in there else []), "en", *there])]


def _sure(words, code, book):
    """Those that say enough without anything else. Short ones only do in the language of the book."""
    return [word for word in words
            if code in (book, "en") or len(word) >= SURE or (len(word) > 1 and not word.isascii() and ord(word[0]) > 0x3000)]


def alone(kinds, code="", there=None):
    """The words that can stand alone."""
    return [word for other, language in (there or languages()).items() for word in _sure(language.has(*kinds), other, code)]


def numbers_alone(code="", there=None):
    """The numbers that announce a chapter without any word. In another language than that of the book, they often are
    ordinary words."""
    found, there = {}, there or languages()
    for one in ([code] if code in there else ["de", "nl", "fr", "es"]) + ["en"]:
        language = there[one]
        found = {**{name: number for name, number in language.numbers.items() if name not in language.firsts}, **found}
    return found
