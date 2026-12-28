"""Counts of chapters, in texts that can also have the numbers of chapters."""

import re

_SMALL = ("no one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen "
          "nineteen").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()


def _spelled(count):
    """Such as "three" or "forty-nine". From a hundred on it is a number, because those words are too long."""
    if count < 20:
        return _SMALL[count]
    if count < 100:
        return _TENS[count // 10 - 2] + (f"-{_SMALL[count % 10]}" if count % 10 else "")
    return f"{count:,}"


def chapters(count):
    """Such as "3 chapters"."""
    return f"{count:,} chapter{'' if count == 1 else 's'}"


def in_words(text):
    """The same text with words for its counts, so that nobody takes the 3 in "3 seemed to have a title. Not heard: 18." for
    chapter 3. Those are at the beginning of a sentence or behind "the" and "only", where the number of a chapter never is."""
    def word(match):
        said = _spelled(int(match[2]))
        return match[1] + (said if match[1].strip() in ("the", "Only") else said.capitalize())
    return re.sub(r"(^|[.!?] |\bthe |\bOnly )(\d+)(?= [a-z])", word, text)
