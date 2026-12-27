"""What some readers say about the book at the start of every chapter, such as "Chapter 3 of The Lake by Ann Smith. This LibriVox
recording is in the public domain." The real title of the chapter comes after it, or before that last sentence, or not at all."""
import re
from difflib import SequenceMatcher

SILENT = "‖"            # as in listening, which stands on this
NEW_LINE = ".\u200b"     # what listening writes for a new line, because a title often ends there
ALIKE = 0.8             # how much the title that was heard must be like that of the book, because names are misheard
AUTHOR_ALIKE = 0.7      # the same for the author. Names have more spellings, such as Lewis and Louis
MOST_AUTHOR = 5         # words after "by", if nobody knows the author
FARTHEST = 400          # signs in which the introduction must begin and end

_STOP = rf"[.!?;…{SILENT}]"
# Speech recognition writes "Libra Vox" and "LibreVox" as well.
_LIBRIVOX = r"\blib\w{1,3}[ -]?[vbf]ox\w*(?:\.(?:org|com)\b)?"
_DOMAIN = r"recordings? (?:is|are) in the public domain\b"
_STATEMENT = re.compile(
    rf"(?:\b(?:this|these|all|it|for (?:more|further) information|diese[rs]?|alle|dit|deze|cette|tou[ts]e?s?|esta|todas|questa|tutte)\b[^.!?;…{SILENT}]{{0,70}}?)?"
    rf"(?:{_LIBRIVOX}(?:\W{{1,3}}{_DOMAIN}|[^.!?;…{SILENT}]{{0,40}}?\bpublic domain\b|[^.!?;…{SILENT}]*)|{_DOMAIN}|"
    r"\b(?:is|are|in|to) (?:in )?the public domain\b)", re.IGNORECASE)
_READ_BY = re.compile(rf"(?:this )?(?:recording|recorded|read|narrated|translated)(?: for you)? by\b[^.!?;…{SILENT}]*", re.IGNORECASE)
_LINK = re.compile(r"\s*(?:of|from|von|aus|van|uit|de|du|di|del|della)\s+(?=\w)", re.IGNORECASE)
_BY = r"[\s,]*\b(?:by|von|door|van|par|de|di|por)\s+"
_SIGNS = f" \"“”'‘’,:;.!?…–—-{SILENT}\u200b"
_WORD = re.compile(r"\w+(?:['’]\w+)*")


def _plain(word):
    return word.lower().replace("'", "").replace("’", "")


def _alike(one, other):
    return SequenceMatcher(None, " ".join(one), " ".join(other), autojunk=False).ratio()


class Introductions:
    """Finds them for one book, whose title and author can be empty."""

    def __init__(self, title="", author=""):
        # "The Lake: A Story of the North" is often only called The Lake.
        titles = [title, re.split(r"[:;,(\[]| [–—-] ", title)[0]]
        self.titles = [words for words in ([_plain(word) for word in _WORD.findall(name)] for name in dict.fromkeys(titles)) if words]
        self.authors = [words for name in re.split(r"[,;&/]| and ", author) if (words := [_plain(word) for word in _WORD.findall(name)])]

    @staticmethod
    def _begins_with(text, names, least):
        """Where the best of these names ends that the text begins with, or 0."""
        words, best, end = list(_WORD.finditer(text[:FARTHEST])), least, 0
        for name in names:
            for count in range(max(1, len(name) - 1), min(len(words), len(name) + 1) + 1):
                if (alike := _alike([_plain(word[0]) for word in words[:count]], name)) >= best and (alike > best or not end):
                    best, end = alike, words[count - 1].end()
        return end

    def _author(self, text):
        """Where "by Ann Smith" ends that the text begins with, or 0."""
        by = re.match(_BY, text, re.IGNORECASE)
        if not by:
            return 0
        if end := self._begins_with(text[by.end():], self.authors, AUTHOR_ALIKE):
            return by.end() + end
        name = re.match(rf"[^,:\n{_STOP[1:-1]}]+", text[by.end():])
        return by.end() + name.end() if name and len(name[0].split()) <= MOST_AUTHOR else 0

    def _book(self, text):
        """Where the title of the book, and its author, end that the text begins with, or 0. A chapter can be called as its book,
        so there must be something that shows that the book is meant: "of" before the title, or the author after it."""
        text = text.replace(NEW_LINE, "\n ")     # of the same length. Here a new line ends nothing
        link = _LINK.match(text)
        if link and self._begins_with(text, [title for title in self.titles if title[0] == link[0].strip().lower()], ALIKE):
            link = None         # Of Mice and Men begins like this itself
        begin = link.end() if link else 0
        known = self._begins_with(text[begin:], self.titles, ALIKE)
        if not known and not link:
            return 0
        end = begin + known
        sentence = re.match(rf"[^{_STOP[1:-1]}]*", text[end:])[0]
        for by in re.finditer(_BY, sentence, re.IGNORECASE):       # a subtitle can stand between the two
            if author := self._begins_with(text[end + by.end():], self.authors, AUTHOR_ALIKE):
                return end + by.end() + author
        # Some models write a full stop between the two. Another name can be a misheard one, but "The Lake by the Sea" can be a
        # chapter.
        if known and (stop := re.match(rf"(?:{_STOP}|\s)*(?={_BY})", text[end:], re.IGNORECASE)):
            by = re.match(_BY, text[end + stop.end():], re.IGNORECASE)
            begins = self._begins_with(text[end + stop.end() + by.end():], self.authors, AUTHOR_ALIKE)
            if (begins or link or not self.authors) and (author := self._author(text[end + stop.end():])):
                return end + stop.end() + author
        return end if known and link else 0

    def _after(self, text):
        """The text without all that is said about the recording and the book at its start."""
        while True:
            text = text.lstrip(_SIGNS.replace("\"", "").replace("“", ""))
            found = _STATEMENT.match(text) or _READ_BY.match(text)
            end = found.end() if found else self._book(text)
            if not end:
                return text
            text = text[end:]

    def before(self, text):
        """The text from where a chapter can begin, if it starts with an introduction."""
        return self._after(text) if _STATEMENT.match(text) or self._book(text) else text

    def after_number(self, text):
        """(what follows the number of a chapter without the introduction, whether there was one)."""
        about = self._book(text)
        statement = _STATEMENT.search(text[:FARTHEST])
        if not statement:
            return (" " + self._after(text[about:]), True) if about else (text, False)
        first, rest = text[:statement.start()], self._after(text[statement.start():])
        if about or _LINK.match(first):         # "of" a book that is not known by this title
            first = first[about or re.match(rf"[^{_STOP[1:-1]}]*", first).end():]
        title = first.strip(_SIGNS)
        # A model can leave out "by" between the book and its author.
        of_book = title[self._begins_with(title, self.titles, ALIKE):].strip(_SIGNS)
        if not title or not of_book or len(of_book) < len(title) and self._begins_with(of_book, self.authors, AUTHOR_ALIKE) == len(of_book):
            return " " + rest, True
        # The title comes first. It ends where the sentence about the recording begins, also without a full stop. If there is more
        # than one sentence before it, the story has begun already.
        if re.search(rf"{_STOP}\W*\w", title):
            return text, False
        for by in re.finditer(_BY, title, re.IGNORECASE):
            if self._author(title[by.start():]) == len(title) - by.start():
                title = title[:by.start()]
                break
        return f" {title} {SILENT} {rest}", True
