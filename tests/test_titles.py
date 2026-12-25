"""The silences around the title of a chapter, which say where it ends."""

import pytest

from converter.audio import listening
from converter.audio.listening import CLIP, Spot, find, heading, with_silences
from converter.audio.pauses import Pause
from converter.audio.speech import Heard

STORY = "It was cold and he ran down the hill to look for the others before it was dark".split()


def told(*parts, at=10.0, length=CLIP):
    """(what is heard, the pauses) of parts that are read with these seconds of silence after each of them. As with the real
    models, the first word after a pause comes a little early."""
    words, pauses, now, early = [], [Pause(at - 3, at)], at, 0
    for text, silence in parts:
        for word in text.split():
            words.append((now - early, now + 0.3, word))
            now, early = now + 0.3, 0
        if silence:
            pauses.append(Pause(now, now + silence))
            now, early = now + silence, min(0.4, silence / 2)
    begin = at - 0.4
    inside = [(start - begin, end - begin, word) for start, end, word in words if start < begin + length]
    return Heard.of(" ".join(word for *_, word in inside), inside), pauses


def name(*parts, length=CLIP):
    heard, pauses = told(*parts, length=length)
    head = heading(with_silences(Spot(9.6, 9.6, length), heard, pauses))
    return head and head.name


@pytest.mark.parametrize("parts, wanted", [
    ([("Chapter 3", 1.1), ("The Fifth Turning Point", 2.8), ("When I got back,", 0)], "Chapter 3: The Fifth Turning Point"),
    ([("Chapter 5.", 1), ("She Used To.", 2.9), ("When", 0)], "Chapter 5: She Used To"),
    ([("Chapter 2.", 1), ("Escape.", 9)], "Chapter 2: Escape"),
    ([("Chapter 8", 0.8), ("the old road", 1.3), ("They went", 0)], "Chapter 8: the old road"),
    ([("Chapter 4.", 2.2), ("It was dark.", 0.7), ("He ran", 0)], "Chapter 4"),
    ([("Chapter 4.", 2.2), ("It was dark.", 1.4), ("He ran", 0)], "Chapter 4"),
    ([("Epilogue.", 1), ("Prologue Zero", 2.5), ("He", 0)], "Epilogue: Prologue Zero"),
    ([("Story one.", 1.2), ("The Final Dream.", 2.5), ("I", 0)], "Story 1: The Final Dream"),
    ([("Chapter 14.5", 1), ("The Boy", 2.5), ("He", 0)], "Chapter 14.5: The Boy"),
    ([("Chapter 5. 5 people", 0.5), ("came in", 0)], "Chapter 5"),
    ([("And then", 2), ("he left", 2)], None)])
def test_a_title_ends_in_a_silence(parts, wanted):
    assert name(*parts) == wanted


def parts_end(parts):
    """When the first words of a chapter are over, from the start of the clip."""
    return 0.4 + 0.3 * len(parts[0][0].split())


def book(*chapters, skipped=()):
    """(pauses, hear) of a book with a chapter every 100 seconds. In a long clip, the model leaves out the first words of
    those in skipped."""
    pauses, parts = [], {}
    for number, chapter in enumerate(chapters, 1):
        parts[number * 100] = chapter
        pauses += told(*chapter, at=number * 100.0)[1]

    def hear(spots, _):
        said = []
        for spot in spots:
            at = round(spot.listen + 0.4)
            heard = told(*parts[at], at=float(at), length=spot.length)[0] if at in parts else Heard("and then")
            if at in skipped and spot.length >= CLIP:
                words = [word for word in heard.words if word[0] > parts_end(parts[at])]
                heard = Heard.of(" ".join(word for *_, word in words), words)
            said.append(heard)
        return said
    return pauses, hear


def names(*chapters, skipped=()):
    pauses, hear = book(*chapters, skipped=skipped)
    return [found for _, found in find(pauses, 100 * len(chapters) + 150, hear).chapters[1:]]


def test_a_title_that_ends_after_the_clip():
    long = "The Appendix of the Kingdom and the Very Long Road Home for Everyone in Town"
    chapters = [[(f"Chapter {n}", 1.8), (long, 2.8), (" ".join(STORY), 0.5)] for n in range(1, 5)]
    assert names(*chapters) == [f"Chapter {n}: {long}" for n in range(1, 5)]


def test_first_sentences_are_no_titles():
    chapters = [[(f"Chapter {n}.", 2.6), ("It was dark.", 1.2), (" ".join(STORY), 0.5)] for n in range(1, 6)]
    assert names(*chapters) == [f"Chapter {n}" for n in range(1, 6)]


def test_an_announcement_that_the_model_leaves_out():
    chapters = [[("Prologue", 2.7), (" ".join(STORY), 0.5)]] + [
        [(f"Chapter {n}", 2.7), (" ".join(STORY), 0.5)] for n in range(1, 6)]
    assert names(*chapters, skipped=(100, 400)) == ["Prologue", *(f"Chapter {n}" for n in range(1, 6))]


def test_the_title_of_an_announcement_that_was_left_out():
    chapters = [[(f"Chapter {n}", 1.2), ("The Old Road", 2.7), (" ".join(STORY), 0.5)] for n in range(1, 6)]
    assert names(*chapters, skipped=(300,)) == [f"Chapter {n}: The Old Road" for n in range(1, 6)]


def test_a_stretch_is_cut_in_pauses():
    pauses = [Pause(at, at + 0.6) for at in range(15, 200, 10)]
    search = listening._Search(pauses, 400, None, None, (), ())
    pieces = search._windows(2, 300)
    assert all(any(pause.start < piece.listen < pause.end for pause in pauses) for piece in pieces[1:8])
    for piece, later in zip(pieces, pieces[1:]):
        assert piece.length <= listening.LONG and later.listen <= piece.listen + piece.length + 0.01
    assert pieces[-1].listen + pieces[-1].length >= 300
