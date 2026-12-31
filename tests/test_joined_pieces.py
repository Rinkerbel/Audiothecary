"""Pieces that were heard one after another become one text, without a loss."""

import pytest

from converter.audio import transcript
from converter.audio.pauses import Pause
from converter.audio.speech import Heard
from converter.audio.transcript import Run, Transcript, spoken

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


@pytest.mark.parametrize("said", ["he said no no he would not and then he left", "she said no no no no and then she left"])
@pytest.mark.parametrize("off", [0.01, 0.25, -0.25])
def test_a_word_that_is_said_twice_in_a_row(said, off):
    """Each of them is close to both in the other piece. The words beside it tell which one it is, and then the time, also
    if the times of the second piece are a quarter of a second off."""
    said = said.split()
    words = spread(said, 9.2)
    # They meet at the second no.
    one, two = Run(0, 11.8, words[:7]), Run(9, 20, [(round(time + off, 2), word) for time, word in words])
    found = Transcript([one])
    found.join(two)
    assert " ".join(word for _, word in found.runs[0].words) == " ".join(said)


def test_guessed_times_can_be_far_off():
    one = Run(0, 11, spread(FIRST, 0), True)
    two = Run(4, 20, spread(FIRST[8:], 8) + spread(["it", "rained"], 12))
    found = Transcript([one])
    found.join(two)
    assert " ".join(word for _, word in found.runs[0].words) == " ".join([*FIRST, "it", "rained"]) and found.runs[0].guessed
    again = Transcript.from_list(found.as_list())
    assert again.runs[0].guessed and not Transcript.from_list([[0, 1, [[0, "a"]]]]).runs[0].guessed


@pytest.mark.parametrize("heard, wanted", [
    ("[Music] Prologue. Preparing the stage.", "Prologue. Preparing the stage."),
    ("[Music]Prologue. Preparing", "Prologue. Preparing"), ("the end.[Music]", "the end."),
    ("[ Music ] She heard music from the hall", "She heard music from the hall"),
    ("(soft music) “Music,” he said. ♪ ♪", "“Music,” he said."), ("*laughs* You like music?", "You like music?"),
    ("The road (which was long) went on", "The road (which was long) went on"),
    ("He sang (the music was old and never went away)", "He sang (the music was old and never went away)")])
def test_only_what_the_book_says(heard, wanted):
    assert " ".join(word for _, word in spoken([(0, word) for word in heard.split()])) == wanted


MUSIC = [Pause(31.12, 34.94), Pause(35.38, 36.48), Pause(38.32, 40.14)]


def words(*parts, start=0):
    return Heard.of(" ".join(word for _, word in parts), [(at - start, at - start + 0.3, word) for at, word in parts])


def said(run):
    return " ".join(word for _, word in run.words)


def test_music_without_a_tag():
    """Whisper also writes only Music, which a character can say too. Then the reader goes on after it."""
    known, book, alone = Transcript(), Transcript(), Transcript()
    known.add(20, 45, words((25, "Lee."), (25.97, "Music"), (34.94, "Prologue."), (40.14, "I"), start=20), MUSIC, last=True)
    assert said(known.runs[0]) == "Lee. Prologue. I"
    book.add(0, 8, words((1, "Hear?"), (2, "Music."), (2.8, "Nothing"), (3.2, "but"), (3.5, "music.")), [Pause(4, 8)], last=True)
    assert said(book.runs[0]) == "Hear? Music. Nothing but music."
    alone.add(0, 8, words((7, "Music")), [])
    assert not alone.runs[0].words


def filled(text, start, end, pauses, hear):
    """One piece by itself."""
    return transcript.filled([(text, start, end)], pauses, lambda parts: [hear(*part) for part in parts])[0]


def test_a_short_announcement_that_was_left_out():
    piece = words((40.14, "I"), (40.4, "honestly"), start=34)
    asked = []

    def hear(start, end):
        asked.append((start, end))
        return words((35, "Prologue."), (36.5, "Preparing"), (37.3, "stage."), start=start)
    assert filled(piece, 34, 42, MUSIC, hear) == "Prologue. Preparing stage. I honestly" and len(asked) == 1


def test_all_pieces_are_heard_again_together():
    """Every time that a speech program starts, it reads its whole model."""
    end, asked = words((9, "End"), (9.5, "of"), (10, "it.")), []

    def hear(parts):
        asked.append(parts)
        return [words((0, f"Piece{start:.0f}"), (1, "she"), (2, "knows.")) if len(asked) == 1 else Heard() for start, _ in parts]
    pieces = [(end, 100, 111), (words((0, "All"), (0.5, "here.")), 200, 201), (end, 300, 311)]
    assert transcript.filled(pieces, [Pause(105, 109), Pause(305, 309)], hear) == [
        "Piece100 she knows. End of it.", "All here.", "Piece300 she knows. End of it."]
    assert [len(parts) for parts in asked] == [2, 2] and asked[0][0][0] == 100 and asked[0][1][0] == 300


def test_one_word_between_two_pauses():
    pauses = [Pause(10, 13), Pause(13.7, 15.5)]
    piece = words((9, "end."), (15.5, "When"), (15.8, "I"), start=8)
    assert filled(piece, 8, 16.5, pauses, lambda start, _: words((13, "Afterword."), start=start)) == "end. Afterword. When I"
    assert filled(piece, 8, 16.5, pauses, lambda start, _: words((13, "you"), start=start)) is piece


def test_music_at_the_end_of_a_piece():
    known = Transcript()
    known.add(20, 28, words((25, "Lee."), (25.97, "Music"), start=20), MUSIC, last=True)
    known.add(28, 45, words((34.94, "Prologue."), (40.14, "I"), start=28), MUSIC, begins_well=True, last=True)
    assert " ".join(map(said, known.runs)) == "Lee. Prologue. I"
    kept = [(25, "Lee."), (25.97, "Music"), (34.94, "Prologue."), (36, "Music."), (37, "Yes")]
    assert [word for _, word in transcript.without_music(kept, 20, 45, None)] == ["Lee.", "Prologue.", "Music.", "Yes"]


@pytest.mark.parametrize("off, long, music", [(-1.2, 1, 0), (-0.9, 1.6, 4), (-0.6, 1.6, 4), (0, 1.6, 4)])
def test_an_announcement_is_not_added_every_time(off, long, music):
    """The model can say that it begins in the pause before it. Then there still seems to be sound without words."""
    begins, ends = 11, 11 + long
    after = ends + 1 + music
    pauses = [Pause(10, begins), Pause(ends, ends + 1)]

    def hear(start, end):
        return words((max(start, begins + off), "Prologue."), start=start) if start < ends and end >= ends - 0.1 else Heard()
    piece = words((9, "the"), (9.4, "end."), (after, "When"), (after + 0.4, "I"))
    known = Transcript()
    known.add(0, after + 5, filled(piece, 0, after + 5, pauses, hear), pauses, last=True)
    assert said(known.runs[0]) == "the end. Prologue. When I"


def test_words_beside_a_hole_are_not_added_again():
    piece = words((1, "He"), (1.4, "went"), (1.8, "home."), (9, "She"), (9.4, "stayed."))
    again = words((1.8, "Home."), (4, "It"), (4.4, "was"), (4.8, "late."), (9, "She"))
    answers = [again]
    assert filled(piece, 0, 12, [], lambda start, _: Heard.of(again, [(max(0, a - start), max(0, b - start), word) for a, b, word in answers.pop().words])
                  if answers else Heard()) == "He went home. It was late. She stayed."


def test_repeats_of_before_are_repaired():
    many = [(9, "end."), (9.8, "Prologue."), (11, "Prologue."), (11.7, "Prologue"), (12.4, "Prologue."), (15, "No."), (15.5, "No.")]
    assert transcript.said_once(many, [Pause(10, 11)]) == [many[0], many[2], *many[5:]]
    chapters = [(1, "Chapter"), (1.5, "1."), (2, "Chapter"), (2.5, "1."), (9, "Chapter"), (9.5, "2.")]
    assert transcript.said_once(chapters) == [*chapters[:2], *chapters[4:]]
    apart = [(1, "Prologue."), (20, "Prologue.")]
    assert transcript.said_once(apart) == apart


def test_music_before_an_announcement():
    """There is sound without words before it every time, so it is listened to three times, and each time ends with the
    same word."""
    asked = []

    def hear(start, end):
        asked.append((start, end))
        return words((34.3, "Prologue"), start=start)
    piece = words((24.7, "Lee"), (25.7, "The"), (34.88, "Prologue"), (36.5, "Preparing"), (37.2, "the"), (37.4, "stage"), start=20)
    known = Transcript()
    known.add(20, 42, filled(piece, 20, 42, MUSIC, hear), MUSIC, last=True)
    assert said(known.runs[0]) == "Lee The Prologue Preparing the stage" and asked
