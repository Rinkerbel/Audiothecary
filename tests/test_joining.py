"""Pieces that were heard one after another become one text, without a loss."""

from converter.audio.transcript import Run, Transcript

FIRST = "they went through the lawless city at night and nobody saw them because".split()
SECOND = "in the lawless city everyone sleeps with one eye open".split()


def spread(words, start, each=0.4):
    return [(round(start + n * each, 2), word) for n, word in enumerate(words)]


def test_the_same_words_a_little_later_are_another_place():
    """The first piece ends before they are said again, so they only are in both pieces because of the first time."""
    one, two = Run(0, 6, spread(FIRST, 0)), Run(5.5, 20, spread(SECOND, 6))
    found = Transcript([one])
    found.join(two)
    assert " ".join(word for _, word in found.runs[0].words) == " ".join([*FIRST, *SECOND])


def test_guessed_times_can_be_far_off():
    one = Run(0, 11, spread(FIRST, 0), True)
    two = Run(4, 20, spread(FIRST[8:], 8) + spread(["it", "rained"], 12))
    found = Transcript([one])
    found.join(two)
    assert " ".join(word for _, word in found.runs[0].words) == " ".join([*FIRST, "it", "rained"]) and found.runs[0].guessed
    again = Transcript.from_list(found.as_list())
    assert again.runs[0].guessed and not Transcript.from_list([[0, 1, [[0, "a"]]]]).runs[0].guessed
