"""The silences around the title of a chapter, which say where it ends."""

import pytest

from converter.audio import listening
from converter.audio.chapter_names import heard_title, same_numbers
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


# ---------------------------------------------------------------- the name before the number, and parts without a number

LONG_NAME = "This Situation Calls for a Very Long Walk Through All of the Old Woods"


def led(number, title="Fun Times at the Lake", between=1.4):
    return [(title, between), (f"Chapter {number}", 1.8), (" ".join(STORY), 0.5)]


@pytest.mark.parametrize("parts, number, before", [
    ([("Fun Times at the Lake", 1.4), ("Chapter 5", 1.8), ("He ran", 0)], 5, "Fun Times at the Lake"),
    ([("Circulating Fake Cash", 0.9), ("Chapter 6", 1.9), ("He ran", 0)], 6, "Circulating Fake Cash"),
    ([("The Last One", 1.4), ("Epilogue", 1.8), ("He ran", 0)], 0, "The Last One"),
    ([("Notes on a Brother", 1.3), ("Auxiliary Chapter", 1.7), ("He ran", 0)], 0, "Notes on a Brother"),
    ([("Part 2.", 1.3), ("Chapter 3", 1.7), ("He ran", 0)], 3, "")])
def test_a_name_before_the_number(parts, number, before):
    heard, pauses = told(*parts)
    head = heading(with_silences(Spot(9.6, 9.6), heard, pauses))
    assert head.number == number and head.led == before


def test_a_number_in_a_sentence_is_no_chapter():
    assert name(("Then he read chapter 6", 1.9), ("and left", 0)) is None
    assert name(("Afterward, he ran", 1.9), ("and left", 0)) is None


@pytest.mark.parametrize("said", ["Afterward", "Afterword from Someone", "Afterword."])
def test_afterword(said):
    assert name((said, 1.7), ("When I began", 0)) == "Afterword"


def test_names_before_the_numbers():
    chapters = [led(1), led(2, "In the Woods", 0.9), led(3, LONG_NAME), led(4, "Back Home"),
                [("The Last One", 1.4), ("Epilogue", 1.8), (" ".join(STORY), 0.5)],
                [("The Chronicles of the Lake", 1.6), (" ".join(STORY), 0.5)],
                [("Afterward", 1.6), (" ".join(STORY), 0.5)]]
    assert names(*chapters) == [
        "Chapter 1: Fun Times at the Lake", "Chapter 2: In the Woods", f"Chapter 3: {LONG_NAME}", "Chapter 4: Back Home",
        "Epilogue: The Last One", "The Chronicles of the Lake", "Afterword"]


def test_last_sentences_are_no_names():
    chapters = [[(f"Chapter {n}", 1.8), (" ".join(STORY), 0.5)] for n in range(1, 6)]
    chapters[3] = led(4, "It was over.")
    assert names(*chapters) == [f"Chapter {n}" for n in range(1, 6)]


def test_the_quote_at_the_start():
    credits = [("Someone presents The Lake, read by Someone Else", 0.8), ("and more", 0.5)]
    chapters = [[(f"Chapter {n}", 1.8), (" ".join(STORY), 0.5)] for n in range(1, 5)]
    assert names(credits, [(" ".join(STORY), 0.5)], *chapters) == ["Epigraph", *(f"Chapter {n}" for n in range(1, 5))]
    assert names(credits, *chapters) == [f"Chapter {n}" for n in range(1, 5)]


@pytest.mark.parametrize("parts, wanted", [
    ([("Death Inverted", 1.4), ("Part 1 Chapter 2", 1.2), ("The Lecture", 2.74), ("He", 0)], "Part 1, Chapter 2"),
    ([("Other Horizons", 1.32), ("Part 2 Chapter 5", 1.2), ("He ran", 3.38), ("on", 0)], "Part 2, Chapter 5"),
    ([("Death Inverted", 1.28), ("Part 1", 1.28), ("Chapter 6", 2.48), ("It's too dark", 0)], "Part 1, Chapter 6")])
def test_a_part_between_the_name_and_the_number(parts, wanted):
    heard, pauses = told(*parts)
    head = heading(with_silences(Spot(9.6, 9.6), heard, pauses))
    assert (head.bare or head.name) == wanted and head.led == parts[0][0]


def test_a_number_in_the_text_does_not_replace_the_chapter():
    chapters = [(at, heading(text)) for at, text in [
        (50.3, "Chapter 1. The Bunny ‖ 1. ‖ 1."), (56.4, "One. One day, he met a rabbit. ‖ It was"),
        (900.0, "Chapter 2. The Fox ‖"), (1900.0, "Chapter 3. The Bear ‖")]]
    assert listening.result_of(chapters, 3000).chapters[1] == (50.3, "Chapter 1: The Bunny")


def test_a_new_line_ends_a_title():
    text = "Prologue\nPreparing the Perfect Stage\nI honestly can't remember what it was"
    assert listening.in_sentences(text).replace(listening._LINE, "").startswith(
        "Prologue. Preparing the Perfect Stage. I")
    assert listening.in_sentences("He went to the\nold town.\n\nThere") == "He went to the old town. There"
    parts = [("Prologue", 1.0), ("Preparing the Perfect Stage", 1.8), ("I honestly can't remember what it was", 0)]
    heard, pauses = told(*parts)
    heard = Heard.of(text, heard.words)
    assert heading(with_silences(Spot(9.6, 9.6), heard, pauses)).name == "Prologue: Preparing the Perfect Stage"


@pytest.mark.parametrize("text, silent, wanted", [
    ("Chapter One\nEighth\nIt rained this morning.\nA quiet shower.", (1.9, 1.7), "Chapter 1"),
    ("Chapter 1\nMy Official Beginning\nAs a Mastermind in Action\nIt rained", (1.2, 1.9),
     "Chapter 1: My Official Beginning As a Mastermind in Action")])
def test_what_a_new_line_is_not(text, silent, wanted):
    lines = text.split("\n")
    title = " ".join(lines[1:2] if silent[0] > 1.5 else lines[1:3])
    heard, pauses = told((lines[0], silent[0]), (title, silent[1]), (" ".join(STORY), 0))
    count = len(f"{lines[0]} {title}".split())
    words = heard.words[:count] + [(*word[:2], said) for word, said in zip(heard.words[count:], text.split()[count:])]
    assert heading(with_silences(Spot(9.6, 9.6), Heard.of(text, words), pauses)).name == wanted


def test_the_pause_before_a_name_is_the_longest():
    heard, pauses = told(("Stay tuned for next time.", 3.6), ("Afterword.", 1.6), ("Thank you", 0))
    assert heading(with_silences(Spot(9.6, 9.6), heard, pauses)) is None
    heard, pauses = told(("Until Next Time", 2.6), ("Afterword.", 1.6), ("Thank you", 0))
    assert heading(with_silences(Spot(9.6, 9.6), heard, pauses)).led == "Until Next Time"


def test_a_name_a_part_and_a_number_on_three_lines():
    heard, pauses = told(("Other Horizons", 1.32), ("Part 2", 1.2), ("Chapter 5", 3.38), ("He", 0))
    head = heading(with_silences(Spot(9.6, 9.6), Heard.of("Other Horizons\nPart 2\nChapter 5\nHe", heard.words), pauses))
    assert (head.bare or head.name) == "Part 2, Chapter 5" and head.led == "Other Horizons"


def test_a_chapter_on_a_new_line():
    assert heading(listening.in_sentences("and he left\nChapter 5\nIt was dark and he")).name == "Chapter 5"


def test_an_interlude_with_a_number():
    assert name(("Interlude 1.", 1.8), ("It's the middle of the night.", 0.6), ("He", 0)) == "Interlude 1"


@pytest.mark.parametrize("said, wanted", [
    ("Chapter 7: showing off a smidgen of my strength", "Chapter 7: Showing Off a Smidgen of My Strength"),
    ("Chapter 2: THE LONG ROAD", "Chapter 2: The Long Road"),
    ("Chapter 3: a day at NASA with McCoy", "Chapter 3: A Day at NASA with McCoy"),
    ("The Chronicles of the Lake", "The Chronicles of the Lake"), ("Part 1, Chapter 2", "Part 1, Chapter 2")])
def test_names_that_were_heard_get_title_case(said, wanted):
    assert heard_title(said) == wanted


@pytest.mark.parametrize("text, wanted", [
    ("Chapter 2. THE POOL OF TEARS \"'Curiouser ‖ and curiouser!' cried Ann.", "Chapter 2: THE POOL OF TEARS"),
    ("Chapter 2. The Pool of Tears \"Curiouser and curiouser!\" cried Ann. She", "Chapter 2: The Pool of Tears"),
    ("Chapter 2 ‖ The Pool of Tears “Oh dear!” ‖ cried Ann", "Chapter 2: The Pool of Tears"),
    ("Chapter 3 ‖ THE POOL OF TEARS Curiouser ‖ and", "Chapter 3: THE POOL OF TEARS"),
    ("Chapter 3. \"Oh dear!\" cried Ann. She", "Chapter 3")])
def test_a_title_stops_where_the_story_begins(text, wanted):
    assert heading(text).name == wanted


@pytest.mark.parametrize("said, wanted", [
    ("Who Stole the Tarts?", "Who Stole the Tarts?"), ('"Who Stole the Tarts?"', "Who Stole the Tarts?"),
    ('The Man Called "Fox"', 'The Man Called "Fox"'), ('The Man Called "Fox."', 'The Man Called "Fox"'),
    ('"Fox" and the Bear', '"Fox" and the Bear'), ('What "Yes" Means', 'What "Yes" Means'),
    ("The 'Burbs", "The 'Burbs"), ("THE STORY OF McCoy", "THE STORY OF McCoy"), ("NASA and Me", "NASA and Me")])
def test_a_title_with_a_quote_or_capitals_stays_whole(said, wanted):
    assert heading(f"Chapter 3 ‖ {said} ‖ He ran").name == f"Chapter 3: {wanted}"
    ended = said if {".", "?"} & set(said[-2:]) else said + "."
    assert heading(f"Chapter 3. {ended} He ran away").name == f"Chapter 3: {wanted}"


def test_numbers_of_names_from_elsewhere():
    names = ["Prologue", "Chapter Three - The Storm", "CHAPTER IV. The Sea", "Chapter 05", "Chapter 4.5: Harbour", "Chapter 12: 1984",
             "Chapter one of my life", "Kapitel 7 – Sturm", "Chapter 8 The End"]
    assert same_numbers(names) == ["Prologue", "Chapter 3: The Storm", "Chapter 4: The Sea", "Chapter 5", "Chapter 4.5: Harbour",
                                   "Chapter 12: 1984", "Chapter one of my life", "Kapitel 7: Sturm", "Chapter 8: The End"]
    assert same_numbers(["Prologue", "1. A", "2. B", "3. C"]) == ["Prologue", "Chapter 1: A", "Chapter 2: B", "Chapter 3: C"]
    assert same_numbers(["1984", "2. B"]) == ["1984", "2. B"]
