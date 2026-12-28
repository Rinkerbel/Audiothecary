"""Counts for texts that also have the numbers of chapters, so that nobody takes "3 to look at" for chapter 3."""

_SMALL = ("no one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen "
          "nineteen").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()


def spelled(count):
    """Such as "three" or "forty-nine". From a hundred on it is a number, because those words are too long."""
    if count < 20:
        return _SMALL[count]
    if count < 100:
        return _TENS[count // 10 - 2] + (f"-{_SMALL[count % 10]}" if count % 10 else "")
    return f"{count:,}"


def spelled_first(count):
    """The same for the beginning of a sentence."""
    return spelled(count).capitalize()


def chapters(count):
    """Such as "Three chapters", for the beginning of a sentence."""
    return f"{spelled_first(count)} chapter{'' if count == 1 else 's'}"
