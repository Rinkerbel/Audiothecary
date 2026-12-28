"""What some readers say about the book at every chapter, as in the recordings of LibriVox."""
import random

import pytest

from converter.audio import listening
from converter.audio.listening import Words, in_sentences, names_at
from converter.audio.pauses import Pause
from converter.audio.speech import Heard

ABOUT = ("The Old Lighthouse", "Louise Carter")
DOMAIN = "This LibriVox recording is in the public domain"
LONG = ("This is a LibriVox recording. All LibriVox recordings are in the public domain. For more information, or to volunteer, please visit "
        "librivox.org. Recording by Ann Smith.")


@pytest.mark.parametrize("text, name", [
    (f"Chapter three of The Old Lighthouse by Lewis Carter. {DOMAIN}. The Sleepy Harbour. Of course the first", "Chapter 3: The Sleepy Harbour"),
    (f"Chapter 3 of The Old Lighthouse by Louise Carter {DOMAIN} ‖ The sleepy harbour ‖ Of course", "Chapter 3: The sleepy harbour"),
    (f"Chapter 3 of The Old Lighthouse. {DOMAIN}. Chapter 3. The Sleepy Harbour. Of course the first", "Chapter 3: The Sleepy Harbour"),
    (f"chapter three of the old lighthouse by lewis carter {DOMAIN.lower()} ‖ chapter three ‖ the sleepy harbour ‖ of course",
     "Chapter 3: the sleepy harbour"),
    (f"Chapter 3 of The Old Lighthouse by Louise Carter. {DOMAIN}. Of course the first thing to do was", "Chapter 3"),
    (f"Chapter 3 of The Old Lighthouse by Louise Carter. {DOMAIN}.", "Chapter 3"),
    ("Chapter 3 of The Old Lighthouse by Louise Carter. This LibriVox recording is", "Chapter 3"),
    (f"Chapter 1 of The Old Lighthouse. {LONG} The Old Lighthouse by Louise Carter. Chapter 1. The Letter. It was dark and",
     "Chapter 1: The Letter"),
    (f"{LONG} The Old Lighthouse by Louise Carter. Chapter 1. The Letter. It was dark and", "Chapter 1: The Letter"),
    ("the old lighthouse by louise carter chapter one ‖ the letter ‖ it was dark", "Chapter 1: the letter"),
    ("chapter i of the old lighthouse this is a librivox recording", "Chapter 1"),
    ("Chapter 3 of The Old Lighthouse, a story of the North, by Louise Carter. The Sleepy Harbour. Of course the first", "Chapter 3: The Sleepy Harbour"),
    # With full stops in the middle, and the number more than once.
    ("CHAPTER IX. CHAPTER IX. CHAPTER IX. THE OLD LIGHTHOUSE. BY LOUISE CARTR. THIS LIBRIVOX. RECORDING IS IN THE PUBLIC DOMAIN.", "Chapter 9"),
    ("CHAPTER IX. THE OLD LIGHTHOUSE. BY LOUISE CARTR. THIS LIBRIVOX. RECORDING IS IN THE PUBLIC DOMAIN. SHAKING. She took her",
     "Chapter 9: Shaking"),
    # With new lines, which listening marks.
    ("Chapter 19\nOf The Old Lighthouse\nBy Louise Carter\nThis LibriVox recording is in the public domain.", "Chapter 19"),
    ("CHAPTER XXIV OF THE OLD LIGHTHOUSE\nBY LOUISE CARTER\nTHE HARBOUR ‖ Then", "Chapter 24: THE HARBOUR"),
    ("Chapter 3 of The Old Lighthouse\nThe Harbour by the Sea ‖ Then he went", "Chapter 3: The Harbour by the Sea"),
    # The number is said again without the word, or the piece ends after the word.
    (f"Chapter 12 of The Old Lighthouse by Louise Carter. {DOMAIN} XII. Mr. A. B. Smith, C. D. ‖ Then", "Chapter 12: Mr. A. B. Smith, C. D"),
    (f"Chapter 12 of The Old Lighthouse by Louise Carter. {DOMAIN}. Twelve. The Harbour. Then he", "Chapter 12: The Harbour"),
    (f"Chapter 2 of The Old Lighthouse by Louise Carter. {DOMAIN}. II The Harbour ‖ Then he", "Chapter 2: The Harbour"),
    ("CHAPTER XVI. XVI. THE HARBOUR\nThen he went", "Chapter 16: THE HARBOUR"),
    ("XVI. THE HARBOUR\nThen he went", "Chapter 16: THE HARBOUR"),
    ("Chapter 2 of The Old Lighthouse by Louise Carter. This is the public domain. CHAPTER ‖", "Chapter 2"),
    ("Chapter 13 A Highly Made-up History CHAPTER ‖ Then", "Chapter 13: A Highly Made-up History"),
    # What a model left out of it.
    ("CHAPTER XI. THE OLD LIGHTHOUSE Louise Carter. This LibriVox recording is in the public XI. A New Lamp ‖ Then he", "Chapter 11: A New Lamp"),
    ("Chapter 7 of The Old Lighthouse to the public domain. Recording by Ann Smith. The Harbour. Then he went", "Chapter 7: The Harbour"),
    # The title can also come before the sentence about the recording.
    (f"Chapter 3, The Sleepy Harbour. {DOMAIN}. Of course the first", "Chapter 3: The Sleepy Harbour"),
    (f"Chapter 3. The Sleepy Harbour by Louise Carter {DOMAIN}. Of course the first", "Chapter 3: The Sleepy Harbour"),
    (f"Chapter 3 of The Old Lighthouse. The Sleepy Harbour. {DOMAIN}. Of course the first", "Chapter 3: The Sleepy Harbour"),
    ("Kapitel 3 von The Old Lighthouse von Louise Carter. Diese LibriVox-Aufnahme ist in der Public Domain. Der Hafen. Es war",
     "Kapitel 3: Der Hafen")])
def test_what_is_said_about_the_book_is_no_title(text, name):
    assert Words(about=ABOUT).heading(in_sentences(text)).name == name


def test_also_if_the_book_has_no_tags():
    words = Words()
    assert words.heading(f"Chapter 3 of The Old Lighthouse by Louise Carter. {DOMAIN}. The Harbour. Of course the").name == "Chapter 3: The Harbour"


@pytest.mark.parametrize("text, name", [
    ("Chapter 3. The Old Lighthouse. Of course the first", "Chapter 3: The Old Lighthouse"),        # called as the book
    ("Chapter 3. Of Ships and Men. He was there and", "Chapter 3: Of Ships and Men"),
    (f"Chapter 3. Of Ships and Men. {DOMAIN}. He was there and", "Chapter 3: Of Ships and Men"),
    ("Chapter 3. By the Lake. He was there and", "Chapter 3: By the Lake"),
    ("Chapter 3. The Old Lighthouse by the Sea. He was there and", "Chapter 3: The Old Lighthouse by the Sea"),
    ("Chapter 3. The Last Chapter. He was there and", "Chapter 3: The Last Chapter"),
    ("CHAPTER 3. THE LAST CHAPTER. HE WAS THERE AND", "Chapter 3: THE LAST CHAPTER"),
    ("Chapter 10. X Marks the Spot. He was there and", "Chapter 10: X Marks the Spot"),
    ("Chapter 3. The Public Library. He was there and", "Chapter 3: The Public Library"),
    ("Chapter 3. The Old Lighthouse Keeper. He was there and", "Chapter 3: The Old Lighthouse Keeper")])
def test_real_titles_stay(text, name):
    assert Words(about=ABOUT).heading(text).name == name


def test_capitals_of_one_word():
    assert Words().heading("CHAPTER X. SHAKING She took her. And").name == "Chapter 10"       # nobody knows where it ends
    assert Words().heading("CHAPTER X. SHAKING. She took her").name == "Chapter 10: Shaking"
    assert Words().heading("Chapter 10. NASA. She took her").name == "Chapter 10: NASA"


def test_a_book_that_begins_with_of():
    assert Words(about=("Of Boats and Men", "Louise Carter")).heading("Chapter 3 Of Boats and Men. He was there").name == "Chapter 3: Of Boats and Men"


def test_a_small_letter_is_no_number():
    assert Words().heading("the chapter i wrote was long") is None and Words().heading("chapter i wrote") is None


TITLES = ["The Letter", "The Sleepy Harbour", "A Light at Night", "The Storm", "Two Boats"]


class Reader:
    """Says it as the readers of LibriVox do, and is heard without capitals and full stops."""

    def __init__(self, titles=TITLES, again=True, short=()):
        self.short = short      # the chapters of which the model only hears the number, if the piece begins there
        self.words, self.pauses, self.starts, at = [], [], [], 0.0
        luck = random.Random(3)
        for number, title in enumerate(titles, 1):
            self.starts.append(at)
            said = [f"chapter {number} of the old lighthouse by lewis carter {DOMAIN.lower()}", f"chapter {number}" if again else "", title.lower()]
            for part, pause in zip(said, (0.9, 0.8, 1.5)):
                at = self.say(part, at)
                at = self.wait(at, pause) if part else at
            for _ in range(60):
                at = self.wait(self.say("then he walked on to the town and said nothing about it", at), luck.uniform(0.4, 1))
            at = self.wait(at, 3)
        self.duration = at

    def say(self, text, at):
        for word in text.split():
            self.words.append((at, word))
            at += 0.4
        return at

    def wait(self, at, length):
        self.pauses.append(Pause(at, at + length))
        return at + length

    def hear(self, spots, progress):
        found = []
        for spot in spots:
            if number := next((n for n in self.short if abs(spot.listen + listening.BEFORE - self.starts[n - 1]) < 0.5), 0):
                found.append(Heard(f"CHAPTER {number}.\n"))
                continue
            inside = [(at - spot.listen, at + 0.4 - spot.listen, word) for at, word in self.words
                      if spot.listen <= at < spot.listen + spot.length]
            found.append(Heard.of(" ".join(word for *_, word in inside), inside))
        return found


@pytest.mark.parametrize("again", [True, False])
@pytest.mark.parametrize("about", [ABOUT, ("", "")])
def test_a_whole_book(again, about):
    reader = Reader(again=again)
    result = listening.find(reader.pauses, reader.duration, reader.hear, about=about)
    assert [name.lower() for _, name in result.chapters] == [f"chapter {n}: {title.lower()}" for n, title in enumerate(TITLES, 1)]
    assert all(abs(start - real) < 3.1 for (start, _), real in zip(result.chapters, reader.starts)) and result.chapters[0][0] == 0
    assert not result.doubtful and not result.missing


@pytest.mark.parametrize("short", [(2,), (4, 5)])
def test_a_model_that_leaves_the_introduction_out(short):
    """The other chapters show that there is one, so the title is looked for behind it."""
    titles = [*TITLES, "The Way Home"]
    reader = Reader(titles, short=short)
    result = listening.find(reader.pauses, reader.duration, reader.hear, about=ABOUT)
    assert [name.lower() for _, name in result.chapters] == [f"chapter {n}: {title.lower()}" for n, title in enumerate(titles, 1)]
    assert all(abs(start - real) < 3.1 for (start, _), real in zip(result.chapters, reader.starts)) and not result.doubtful
    old = [(start, f"Track {n}") for n, start in enumerate(reader.starts, 1)]
    result = names_at(reader.pauses, reader.duration, old, reader.hear, about=ABOUT)
    assert [name.lower() for _, name in result.chapters] == [f"chapter {n}: {title.lower()}" for n, title in enumerate(titles, 1)]


def test_two_chapters_are_heard_but_not_enough():
    reader = Reader(TITLES[:2])
    result = listening.find(reader.pauses, reader.duration, reader.hear, about=ABOUT)
    assert not result.chapters and result.note.startswith("Only two chapters with a number were heard")


def test_a_book_without_titles():
    reader = Reader([""] * 5)
    result = listening.find(reader.pauses, reader.duration, reader.hear, about=ABOUT)
    assert [name for _, name in result.chapters] == [f"Chapter {n}" for n in range(1, 6)] and not result.missing


def test_only_the_titles():
    reader = Reader()
    old = [(start, f"Track {n}") for n, start in enumerate(reader.starts, 1)]
    result = names_at(reader.pauses, reader.duration, old, reader.hear, about=ABOUT)
    assert [name.lower() for _, name in result.chapters] == [f"chapter {n}: {title.lower()}" for n, title in enumerate(TITLES, 1)]
