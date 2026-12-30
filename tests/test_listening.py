"""Tests for finding chapters by what is said after the pauses. The recognition itself is always made up here."""

import hashlib
import http.server
import io
import json
import math
import os
import random
import shutil
import stat
import sys
import tarfile
import threading
import time
import zipfile
from array import array
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox, QLineEdit

from converter.audio import engine, graphics, listening, room, speech, speed
from converter.audio.chapter_compare import Pair, Was, compare, differences, same_name, settled, summary, with_old_names
from converter.audio.engine import Book, Cancelled
from converter.audio.listening import Heading, Spot, Thorough, chain_of, find, heading, result_of
from converter.audio.pauses import Pause
from converter.books import checks, kept_heard, kept_pauses, settings
from converter.books.edits import EditStore
from converter.books.history import State
from converter.window import chapter_editor, ears_books, listen_books, listen_dialog, progress, widgets
from converter.window.chapter_editor import ChapterEditor
from converter.window.heard_books import HeardBooks
from converter.window.listen_books import ListenToBooks
from converter.window.listen_dialog import LISTED, ListenDialog, ONLY_NAMES, OWN_TITLES
from converter.window.snap_dialog import SnapReview
from test_app import drop, wait, window  # noqa: F401
from test_chapter_tools import recording
from test_engine import TOOLS, cover, m4b  # noqa: F401


# ---------------------------------------------------------------- what is said

@pytest.mark.parametrize("text, name, number", [
    ("Chapter 1. An Unexpected Party. In a hole in the ground there lived", "Chapter 1: An Unexpected Party", 1),
    ("Chapter Twenty-Three. He ran down the hill. Then", "Chapter 23", 23),
    ("chapter one hundred and five the storm", "Chapter 105", 105),
    ("Chapter IV. The storm came over the hills. It", "Chapter 4", 4),
    ("Part Two. Chapter Five. The Road. It was dark and", "Part 2, Chapter 5: The Road", 5),
    ("The Two Towers. Chapter 7. It was", "Chapter 7", 7),
    ("Kapitel siebenundzwanzig. Es war", "Kapitel 27", 27),
    ("Hoofdstuk tweeëntwintig. De", "Hoofdstuk 22", 22),
    ("Chapitre vingt-et-un. Il", "Chapitre 21", 21),
    ("Capítulo treinta y dos. Era", "Capítulo 32", 32),
    ("[Music] Epilogue. Years later", "Epilogue", 0),
    ("Part Three. The Return of the King. It", "Part 3: The Return of the King", 0)])
def test_headings(text, name, number):
    assert heading(text) == Heading(name, number)


@pytest.mark.parametrize("text", [
    "", "In chapter 3 we saw that", "He read the chapter five times.", "One of the men said", "12 men came in.",
    "I. The beginning", "Part of the reason was", "The prologue was long."])
def test_no_headings(text):
    assert heading(text) is None


def test_only_a_number_is_not_sure():
    assert heading("Twelve. The morning was cold and") == Heading("Chapter 12", 12, False)


# ---------------------------------------------------------------- what belongs together

def hits(*numbers, sure=True):
    return [(100 * place, Heading(f"Chapter {number}", number, sure)) for place, number in enumerate(numbers, 1)]


def test_the_chapters_count_up():
    found = [head.number for _, head in chain_of(hits(1, 2, 40, 3, 4, 2, 5, 6))]
    assert found == [1, 2, 3, 4, 5, 6]


def test_parts_that_count_from_one_again():
    assert [head.number for _, head in chain_of(hits(1, 2, 3, 4, 1, 2, 3))] == [1, 2, 3, 4, 1, 2, 3]


def test_a_number_alone_needs_a_neighbour():
    said = [*hits(1, 2, 3), (450, Heading("Chapter 9", 9, False)), (500, Heading("Chapter 4", 4, False))]
    assert [head.number for _, head in chain_of(said)] == [1, 2, 3, 4]


def test_the_first_chapter_starts_where_it_is_said():
    """Not at the beginning of the file, where a publisher or the title is announced."""
    result = result_of([(12.5, Heading("Chapter 1", 1)), *hits(2, 3, 4)], 1000)
    assert result.chapters[:2] == [(0, "Opening"), (12.5, "Chapter 1")]
    assert result_of([(1.5, Heading("Chapter 1", 1)), *hits(2, 3, 4)], 1000).chapters[0] == (0, "Chapter 1")


def test_a_piece_that_goes_on_after_the_next_pause():
    said = [(0, Heading("Chapter 1", 1)), (6, Heading("Chapter 1", 1)), *hits(2, 3, 4)]
    assert [start for start, _ in result_of(said, 1000).chapters] == [0, 6, 100, 200, 300]
    said[0] = (0, Heading("Part 1, Chapter 1", 1))
    assert result_of(said, 1000).chapters[0] == (0, "Part 1, Chapter 1")


def test_short_pauses_count_at_the_beginning():
    found = [Pause(10, 10.7), Pause(200, 200.7), Pause(300, 303)]
    assert [round(spot.mark) for spot in listening.first_spots(found, 4000)] == [0, 10, 303]


def test_own_words():
    words = listening.Words(["Letter", " day ", ""])
    assert words.heading("Letter five. Dear Tom, I") == Heading("Letter 5", 5)
    assert words.heading("Chapter 3. It was") == Heading("Chapter 3", 3)
    assert words.heading("Day. It was") == Heading("Day")
    assert words.heading("Letter to my son.") is None and heading("Letter five. Dear Tom, I") is None


LIST = ["Prologue", "1. Loomings", "2. The Carpet-Bag", "Chapter 3: The Spouter-Inn", "Knights and Squires", "Epilogue"]


@pytest.mark.parametrize("text, place", [
    ("Prologue. The wind", 1), ("Chapter 1. Lumings. Call me", 2), ("The Carpet Bag. I stuffed", 3),
    ("Chapter three, the Spouter Inn. Entering", 4), ("Knights and Squires the chief mate", 5),
    ("Chapter 4. The chief", 5), ("Epilogue. The drama", 6), ("Knights rode out", 0), ("He carried a bag. It was", 0),
    ("Chapter 9. It was", 0), ("", 0)])
def test_names_of_a_list(text, place):
    found = listening.Names(LIST).find(text)
    assert (found.number, found.name) == (place, LIST[place - 1]) if place else found is None


@pytest.mark.parametrize("before, first", [
    ("", "Chapter {}. ‖"), ("", "{}. ‖"), ("", "Part one. Chapter {}. ‖"),
    ("Chapter {}. ‖ {title}", "Chapter {}. ‖ {title}"),      # a pause with a click in it: the same words after both halves
    ("And so he left. Chapter {}. ‖", "Chapter {}. ‖ {title}")])
def test_a_chapter_of_a_list_starts_at_its_number(before, first):
    """The title after it is in the list, so that is heard as the same chapter once more."""
    names, said = ["The Lake", "Sunset Road", "The Old Mill", "Winter"], {}
    for place, (number, title) in enumerate(zip(("one", "two", "three", "four"), names)):
        at = 100 * place + 50
        if before and place == 2:
            said[at] = before.format(number, title=title)
        said[at + 2] = first.format(number, title=title)
        said[at + 5] = f"{title}. ‖ It was a long day"
    pauses = [Pause(mark - 1, mark) for mark in said]
    texts = {pause.mark: text for pause, text in zip(pauses, said.values())}
    result = find(pauses, 450, lambda spots, progress: [texts.get(spot.mark, "") for spot in spots], names=names)
    assert [round(at, 2) for at, name in result.chapters if name in names] == [100 * place + 51.75 for place in range(4)]
    assert not result.doubtful


def test_find_with_a_list():
    """The names are read without a number, and one of them is missing."""
    found = [Pause(n * 100, n * 100 + 3) for n in range(9)]
    names = ["The Storm", "A Letter from Home", "The Old Mill", "Winter", "The Last Road"]
    said = dict(zip([0, 100, 300, 400, 600], [f"{name}. It was dark. And" for name in names]))
    said[400] = "He went away."
    result = find(found, 900, lambda spots, _: [said.get(int(spot.mark) // 100 * 100, "Then he") for spot in spots],
                  names=names)
    assert [name for _, name in result.chapters] == ["The Storm", "A Letter from Home", "The Old Mill", "The Last Road"]
    assert "Not heard: Winter." in result.note
    other = find(found, 900, lambda spots, _: [f"Chapter {int(spot.mark) // 100 + 1}. It was" for spot in spots],
                 names=["Prologue", *(["Track 5"] * 3)])
    assert other.chapters[1][1] == "Chapter 2" and "did not match the list" in other.note


def test_missing_and_doubtful():
    result = result_of([*hits(1, 2, 4), (900, Heading("Epilogue"))], 1000)
    assert result.chapters == [(0, "Opening"), (100, "Chapter 1"), (200, "Chapter 2"), (300, "Chapter 4"),
                               (900, "Epilogue")]
    assert result.missing == [3] and list(result.doubtful) == [300] and "Chapter 3 was" in result.doubtful[300] and "Not heard: 3." in result.note


def test_chance_is_no_chapter():
    assert not result_of(hits(5, 9), 1000).chapters


def book_of(chapters, luck, quiet=()):
    """The pauses of a book of made-up length, and what is said after them."""
    found, said, now = [], {}, 0.0
    for chapter in range(1, chapters + 1):
        length = 1.8 if chapter in quiet else 3
        found.append(Pause(now, now + length))
        said[found[-1].mark if now else 0] = f"Chapter {chapter}. It was a dark night. And"
        now += length
        for _ in range(40):
            now += luck.uniform(5, 30)
            length = luck.uniform(0.4, 2)
            found.append(Pause(now, now + length))
            said[found[-1].mark] = "He said nothing about it."
            now += length
    return found, said, now


def test_find_goes_from_long_to_short_pauses():
    """Two chapters come after a short pause, and are found when they turn out to be missing."""
    found, said, duration = book_of(20, random.Random(1), quiet=(5, 6))
    asked = []

    def hear(spots, progress):
        asked.extend(spots)
        return [said[spot.mark if spot.listen else 0] for spot in spots]
    result = find(found, duration, hear)
    assert [name for _, name in result.chapters] == [f"Chapter {n}" for n in range(1, 21)]
    assert not result.missing
    assert len(asked) == len(set(asked)) < listening.expected(duration)[1] < len(found) / 2


def test_find_without_announcements():
    found, said, duration = book_of(5, random.Random(1))
    result = find(found, duration, lambda spots, _: ["Then it rained."] * len(spots))
    assert not result.chapters and "No numbers were heard" in result.note and len(result.places) > 4 and result.heard[0] == (0, "Then it rained.")


@pytest.mark.parametrize("text", [
    "The end.", "This concludes Wizard's First Rule by", "You have been listening to Stone of Tears", "End of Stone of Tears.",
    "This has been a production of the National Library Service.", "We hope you have enjoyed this book.",
    "This book was recorded in the studios of", "Copyright 1994 by", "[Music] Here ends the book"])
def test_endings(text):
    assert listening.Words().is_ending(text)


@pytest.mark.parametrize("text", [
    "", "The end of the road was near.", "End of side one. Turn the tape", "End of tape 4.", "You have heard the rumors",
    "I hope you have enjoyed your stay", "Thank you for listening.", "The ending was sad.", "This was a book he knew"])
def test_no_endings(text):
    assert not listening.Words().is_ending(text)


@pytest.mark.parametrize("said, name", [
    ({5100: "This concludes the book."}, "End credits"), ({5100: "Then he slept."}, "Chapter 5"),
    ({900: "The end."}, "Chapter 5"), ({5100: "The end.", 5150: "You have been listening to it"}, "End credits")])
def test_end_of_the_last_chapter(said, name):
    """The pauses near the end are short, so the usual rounds would not need them."""
    said = {**{n * 1000: f"Chapter {n + 1}. It was" for n in range(5)}, **said}
    pauses = [Pause(time - 1, time + 1) for time in sorted(said) if 0 < time < 5000]
    pauses += [Pause(time - 0.7, time) for time in (5050, 5100, 5150)]
    result = find(pauses, 5200, lambda spots, _: [
        next((text for time, text in said.items() if abs(spot.mark - time) < 2), "Then") for spot in spots])
    assert len(result.chapters) == (6 if name == "End credits" else 5) and result.chapters[-1][1] == name
    assert result.note.startswith(f"{len(result.chapters)} chapters were found.")
    if name == "End credits":
        assert abs(result.chapters[-1][0] - 5100) < 2


# ---------------------------------------------------------------- chapters that the pauses do not give

class Reader:
    """A book of words with their times. Every chapter is (start, what is said there, whether a pause comes before it)."""

    def __init__(self, chapters, duration, deaf=(), whole=False):
        self.words, self.pauses, self.asked, self.deaf = [], [], [], set(deaf)
        self.duration = duration
        ends = [start for start, *_ in chapters[1:]] + [duration]
        for (start, said, pause), end in zip(chapters, ends):
            time = start
            for number, word in enumerate([*said.split(), *("Then he walked on to the town.".split() * 2000)]):
                if time > end - 4 and (not whole or word == "Then"):
                    break
                self.words.append((time, word))
                time += 0.4
                if number > len(said.split()) and word == "town." and int(time) % 5 == 0:
                    self.pauses.append(Pause(time, time + 0.65))       # between sentences
                    time += 0.65
            if pause:
                self.pauses.append(Pause(start - 3, start))
        self.pauses.sort(key=lambda pause: pause.end)

    def hear(self, spots, progress, deaf=None):
        self.asked.extend(spots)
        deaf = self.deaf if deaf is None else deaf
        return [" ".join("Mumble," if word.strip(".") in deaf else word for time, word in self.words
                         if spot.listen - 0.05 <= time < spot.listen + spot.length) for spot in spots]

    def better(self, spots, progress):
        return self.hear(spots, progress, ())

    def find(self, **more):
        return find(self.pauses, self.duration, self.hear, **more)


def book(without=(), count=10, long=400):
    return [(n * long + 3, f"Chapter {n + 1}. The Road.", n + 1 not in without) for n in range(count)]


@pytest.mark.parametrize("without", [(4,), (4, 5), (1, 8), (9, 10)])
def test_chapters_without_a_pause(without):
    reader = Reader(book(without), 4000)
    short = reader.find()
    assert set(without) <= {*short.missing, 1, 9, 10} and len(short.chapters) < 11
    found = reader.find(thorough=Thorough())
    names = [name for _, name in found.chapters if name != "Opening"]
    assert names == [f"Chapter {n}: The Road" for n in range(1, 11)] and not found.missing
    for start, name in found.chapters[-10:]:
        real = (int(name.split(":")[0].split()[1]) - 1) * 400 + 3
        assert -3.1 < start - real <= 0.1, name


def test_another_model_for_misheard_chapters():
    """Chapter 6 has a pause, so no long search is needed. The first model never understands its number."""
    reader = Reader(book(), 4000, deaf={"6"})
    guessed = reader.find(thorough=Thorough())
    assert not guessed.missing and len(guessed.doubtful) == 1
    reader.asked.clear()
    found = reader.find(thorough=Thorough(reader.better))
    assert not found.missing and not found.doubtful and len(found.chapters) == 10
    assert all(spot.length == listening.CLIP for spot in reader.asked)


def test_only_the_missing_part_is_searched():
    reader = Reader(book((5,)), 4000)
    reader.find(thorough=Thorough())
    long = [spot.listen for spot in reader.asked if spot.length == listening.LONG]
    assert long and min(long) > 1200 and max(long) < 2003


def test_an_epilogue_after_a_short_pause():
    """It is found while the app looks for the end credits."""
    pauses, said = [], {}
    for n in range(1, 9):
        pauses += [Pause(n * 600 - 3, n * 600)] + [Pause(n * 600 + k * 9, n * 600 + k * 9 + 0.65) for k in range(2, 50)]
        said[pauses[-49].mark] = f"Chapter {n}. It was dark. And"
    pauses = [pause for pause in pauses if pause.end < 5230] + [Pause(5250, 5250.7), Pause(5300, 5303)]
    said[pauses[-2].mark] = "Epilogue. Years later"
    result = find(pauses, 5400, lambda spots, _: [said.get(spot.mark, "Then it rained.") for spot in spots])
    assert result.chapters[-1] == (pauses[-2].mark, "Epilogue")


def test_a_very_long_part_is_not_searched():
    reader = Reader([(3, "Chapter 1.", True), (300, "Chapter 2.", True), (600, "Chapter 3.", True),
                     (30000, "Chapter 9.", True)], 30300)
    assert reader.find(thorough=Thorough()).missing == [4, 5, 6, 7, 8]
    assert not any(spot.length == listening.LONG for spot in reader.asked)


def test_a_longer_last_chapter_is_searched():
    reader = Reader(book((9, 10)), 4000)
    assert [part[2] for part in listening.after_last(
        [(n * 400, Heading("", n + 1)) for n in range(8)], 4000)] == [[9, 10]]
    assert not listening.after_last([(n * 400, Heading("", n + 1)) for n in range(8)], 3300)
    assert reader.find().chapters[-1][1] == "Chapter 8: The Road"


def later_volume(*ends, first=100, long=400):
    """Chapters 4 to 9 without titles, with an intermission before them and these (seconds after chapter 9, what is said) after it."""
    last = first + 5 * long
    return [(50, "Intermission. Then", True), *((first + n * long, f"Chapter {n + 4}. Then", True) for n in range(6)),
            *((last + after, said, True) for after, said in ends)]


def test_a_book_that_begins_at_a_later_number():
    reader = Reader(later_volume(), 2500)
    found = reader.find(thorough=Thorough())
    assert [name for _, name in found.chapters] == ["Opening", "Intermission", *(f"Chapter {n}" for n in range(4, 10))]
    assert not found.missing and not found.doubtful and not any(spot.length == listening.LONG for spot in reader.asked)
    # With more room before chapter 4, the others can be there.
    assert Reader(later_volume(first=1300), 3700).find().missing == [1, 2, 3]
    assert listening.lacking(hits(4, 5, 6), listed=True)        # places in a list, which has the first ones too
    few = [(20 + n * 400, Heading("", n + 4)) for n in range(5)]
    assert not listening.lacking(few) and listening.lacking(few[:4])    # four say too little about how long they usually are


def test_a_last_chapter_that_only_has_a_name():
    """Chapter 9 is so long that others could follow it, but the pauses and the name after it say that there are none."""
    chapters, end = later_volume((1000, "Sunset Road. Then")), 3500
    sure = Reader(chapters, end)
    found = sure.find(thorough=Thorough(), own=[(0, "Opening Credits"), (2100, "Chapter 9"), (3099, "Sunset Road")])
    assert found.chapters[-1][1] == "Sunset Road" and not found.doubtful and abs(found.chapters[-1][0] - 3100) < 1
    assert not any(spot.length == listening.LONG for spot in sure.asked)
    for own in ([(500, "Sunset Road")], [(3099, "The Long Road")]):       # it is said somewhere else, or something else is
        assert Reader(chapters, end).find(own=own).chapters[-1][1] != "Sunset Road"


@pytest.mark.parametrize("starts, found", [(12, True), (40, True), (90, False)])
def test_credits_over_music(starts, found):
    """No pause comes before them, so a clip at the start of the music has no words."""
    pauses, over = [*(Pause(n * 400 - 3, n * 400) for n in range(1, 6)), Pause(2297, 2300)], 2300
    asked = []

    def hear(spots, progress):
        asked.extend(spots)
        said = []
        for spot in spots:
            if spot.mark < over - 5:
                said.append(f"Chapter {round(spot.mark / 400)}. Then he")
            else:
                speaks = spot.listen + spot.length > over + starts + 2
                said.append("*music* This has been an Example production." if speaks else "*music*")
        return said
    result = find(pauses, 2420, hear)
    assert ("End credits" in [name for _, name in result.chapters]) == found
    assert not found or abs(result.chapters[-1][0] - over) < 1
    assert sum(spot.length == listening.LONG for spot in asked) <= 3


def test_a_name_in_the_middle_does_not_end_the_search():
    reader = Reader([*later_volume((400, "Interlude. Then")), (2900, "Chapter 10. Then", False), (3300, "Chapter 11. Then", False)], 3700)
    assert [name for _, name in reader.find(thorough=Thorough()).chapters[-3:]] == ["Interlude", "Chapter 10", "Chapter 11"]


def test_a_name_is_there_once_if_two_pieces_begin_with_it():
    so_far = listening.SoFar()
    for start, text in [(46.2, "Intermission. The town"), (43.9, "Intermission. The town was"), (190, "Chapter 1. He"),
                        (900, "Chapter 2. He"), (1800, "Chapter 3. He"), (2700, "Intermission. The road")]:
        so_far.add(start, text)
    assert [start for start, name in so_far.found()[0] if name == "Intermission"] == [46.2, 2700]


def test_all_chapters_start_after_music():
    """The music follows the speech at once, so the only pauses are those between sentences."""
    reader = Reader(book(range(1, 11)), 4000)
    asked = []

    def voiceless(progress):
        asked.append(1)
        return [Pause(max(0, start - 4), start) for start, *_ in book()] + [Pause(50, 50.8)]
    assert not reader.find().chapters
    found = reader.find(thorough=Thorough(None, voiceless))
    assert [name for _, name in found.chapters if name != "Opening"] == [f"Chapter {n}: The Road" for n in range(1, 11)]
    assert not reader.find(thorough=Thorough(None, lambda progress: None)).chapters
    reader = Reader(book(), 4000)
    asked.clear()
    reader.find(thorough=Thorough(None, voiceless))
    assert not asked        # not needed


def test_names_of_missing_chapters():
    names = ["The Hill", "The Boy", "The Mill", "The Lake", "The Storm", "The Return"]
    reader = Reader([(n * 400 + 3, f"{name}.", n != 3) for n, name in enumerate(names)], 2400, whole=True)
    found = reader.find(names=names, thorough=Thorough())
    assert [name for _, name in found.chapters if name != "Opening"] == names and not found.missing


@pytest.mark.parametrize("text, found", [
    ("he went home. Chapter 7. The Lake. It was cold", [7]), ("In chapter 3 we saw that. Then he left", []),
    ("Chapter Two. It was. He read. Chapter Three. And", [2, 3]), ("it was dark. Then twelve men came", [])])
def test_headings_inside_a_text(text, found):
    assert [head.number for _, head in listening.inside(text, heading)] == found


# ---------------------------------------------------------------- the chapters that a book has

def checked(starts, names=None, **more):
    reader = Reader(book(), 4000)
    names = names or [f"Chapter {n + 1}" for n in range(10)]
    return listening.check(reader.pauses, 4000, list(zip(starts, names)), reader.hear, **more)


def test_check_right_chapters():
    starts = [n * 400 + 3 for n in range(10)]
    result = checked(starts)
    assert result.chapters == [(start, f"Chapter {n + 1}") for n, start in enumerate(starts)]
    assert result.right == starts and not result.doubtful and result.note == "10 chapters are right."


def test_check_moves_what_is_near():
    starts = [n * 400 + 3 for n in range(10)]
    starts[3] += 25
    starts[5] -= 40
    starts[7] += 150        # too far
    result = checked(starts)
    assert abs(result.chapters[3][0] - 1203) < 0.5 and abs(result.chapters[5][0] - 2003) < 0.5
    assert list(result.doubtful) == [starts[7]] == [result.chapters[7][0]] and len(result.right) == 9
    assert result.note == "7 chapters are right. 2 got a better start. 1 could not be heard."


def test_check_names_without_numbers():
    names = ["Opening", *["The Road"] * 8, "End credits"]
    result = checked([0, *(n * 400 + 3 for n in range(1, 10))], names)
    assert len(result.right) == 8       # the reader says the number of the place in the list
    result = checked([n * 400 + 3 for n in range(10)], ["Opening", *(f"{n + 1}" for n in range(1, 9)), "End credits"])
    assert len(result.right) == 8 and not result.doubtful


def test_check_another_reading():
    result = checked([n * 400 + 200 for n in range(10)])
    assert not result.chapters and "nothing was changed" in result.note and result.heard


# ---------------------------------------------------------------- the program on this computer

@pytest.fixture
def fake(tmp_path, monkeypatch):
    """A program that takes what whisper-cli takes, and says how long every piece is."""
    program = tmp_path / "bin" / "whisper-cli"
    program.parent.mkdir()
    program.write_text(f"""#!{sys.executable}
import sys, wave
given = sys.argv[1:]
print(given, file=open({str(tmp_path / 'asked')!r}, "a"))
names = [given[n + 1] for n, word in enumerate(given) if word == "-f"]
targets = [given[n + 1] for n, word in enumerate(given) if word == "-of"]
if "broken" in open(given[given.index("-m") + 1]).read():
    sys.exit("error: failed to initialize whisper context")
for name, target in zip(names, targets):
    with wave.open(name) as sound:
        assert (sound.getframerate(), sound.getnchannels(), sound.getsampwidth()) == (16000, 1, 2)
        open(target + ".txt", "w").write(f" {{round(sound.getnframes() / 16000)}} seconds\\n")
""")
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(speech.shutil, "which", lambda name: str(program))
    monkeypatch.setattr(speech.sys, "platform", "linux")
    shelf = speech.Shelf(tmp_path / "speech")
    shelf.folder.mkdir()
    (shelf.folder / speech.MODELS[0].file_name).write_text("model")
    return shelf


needs_scripts = pytest.mark.skipif(sys.platform == "win32", reason="the made-up program is a script")


@needs_scripts
def test_local(tmp_path, fake, monkeypatch):
    monkeypatch.setattr(speech, "TOGETHER", 2)
    book, shares = recording(tmp_path / "a.wav", [20, 1, 5]), []
    engine = speech.Local(fake, speech.MODELS[0], "nl")
    said = engine.hear(book, [Spot(0, 0), Spot(15, 15), Spot(25.5, 25.5)], TOOLS, shares.append)
    assert [text.strip() for text in said] == ["8 seconds", "8 seconds", "1 seconds"]
    assert shares[-1] == 1 and shares == sorted(shares)
    asked = (tmp_path / "asked").read_text().splitlines()
    assert len(asked) == 2 and "'-l', 'nl'" in asked[0]


@needs_scripts
def test_graphics_card(tmp_path, fake):
    book = recording(tmp_path / "a.wav", [20])
    engine = speech.Local(fake, speech.MODELS[0], card=graphics.CUDA)
    engine.hear(book, [Spot(0, 0)], TOOLS)
    assert engine.used_card is False         # the made-up program does not say that it did
    speech.Local(fake, speech.MODELS[0]).hear(book, [Spot(0, 0)], TOOLS)
    with_card, without = (tmp_path / "asked").read_text().splitlines()
    assert "'-ng'" not in with_card and "'-ng'" in without
    program = tmp_path / "bin" / "whisper-cli"
    program.write_text(program.read_text() + "\nprint('init_gpu: using CUDA0 backend', file=sys.stderr)\n")
    engine.used_card = None
    engine.hear(book, [Spot(0, 0)], TOOLS)
    assert engine.used_card


@needs_scripts
def test_local_problem_and_stop(tmp_path, fake):
    book = recording(tmp_path / "a.wav", [20])
    (fake.folder / speech.MODELS[0].file_name).write_text("broken")
    with pytest.raises(speech.SpeechFailed, match="failed to initialize"):
        speech.Local(fake, speech.MODELS[0]).hear(book, [Spot(0, 0)], TOOLS)
    stop = threading.Event()
    stop.set()
    with pytest.raises(Cancelled):
        speech.Local(fake, speech.MODELS[0]).hear(book, [Spot(0, 0)], TOOLS.until(stop))


@needs_scripts
def test_long_pieces(tmp_path, fake):
    """The model has to look at all of them, so the option for a short look is left out."""
    said = speech.Local(fake, speech.MODELS[0]).hear(recording(tmp_path / "a.wav", [60]), [Spot(5, 5, 28)], TOOLS)
    assert said[0].strip() == "28 seconds" and "'-ac'" not in (tmp_path / "asked").read_text()


def told(*tokens):
    """What whisper-cli writes with -ojf, for (token, hundredths of a second where it ends)."""
    parts = [{"text": "[_BEG_]", "offsets": {"from": 0, "to": 0}, "t_dtw": -1}]
    parts += [{"text": text, "offsets": {"from": 0, "to": 0}, "t_dtw": end} for text, end in tokens]
    return json.dumps({"transcription": [{"tokens": parts}]}, ensure_ascii=False).encode()


def test_when_each_word_is_said():
    """A word begins where the one before it ends, but the first part of a word does not take long."""
    found = speech._words_of(told((" The", 640), (" Wolf", 674), (" Prom", 710), ("ise", 740), (".", 742), (" Plop", 980)))
    assert [(round(start, 2), end, word) for start, end, word in found] == [
        (5.8, 6.4, "The"), (6.4, 6.74, "Wolf"), (6.74, 7.1, "Promise."), (9.2, 9.8, "Plop")]
    assert [word for *_, word in speech._words_of(told((" The", 60), (" [", 90), ("BL", 95), ("ANK_AUDIO", 99), ("]", 99)))] == ["The"]
    # Without -dtw there are only the ordinary times.
    plain = {"transcription": [{"tokens": [{"text": " One", "offsets": {"from": 500, "to": 900}}]}]}
    assert speech._words_of(json.dumps(plain).encode()) == [(0.5, 0.9, "One")]
    # The time of a quotation mark is before the pause, and that of its word is after it.
    quoted = speech._words_of(told((" Tears", 640), (' "', 650), ("'", 655), ("Cur", 900), ("ious", 930), ('"', 935)))
    assert quoted[1] == (pytest.approx(8.4), 9.0, "\"'Curious\"")


def test_where_a_word_begins(tmp_path):
    """Every word is a sound of another height here, with 40 ms between them in which it is softer."""
    begins, heights = (0.55, 1.06, 1.72), (9, 3, 14, 5)
    hum = [round((1000 if any(abs(n / 16000 - at) < 0.02 for at in begins) else 9000)
                 * math.sin(n / heights[sum(n / 16000 >= at for at in begins)])) for n in range(32000)]
    (tmp_path / "a.wav").write_bytes(speech._wav(array("h", hum)))
    early = [(0.5, 1, "one"), (1, 1.65, "two"), (1.7, 1.9, "three")]
    found = speech._begun(early, tmp_path / "a.wav")
    assert [start for start, *_ in found] == pytest.approx(begins, abs=0.021) and [word for *_, word in found] == [
        "one", "two", "three"]
    late = [(start + 0.1, end + 0.1, word) for start, end, word in early]
    assert speech._begun(late, tmp_path / "a.wav", 0.1) == [
        (start, pytest.approx(end), word) for start, end, word in found]
    # Two words at one moment stay in order, and there can be words past the end of the sound.
    known = [(0.5, 0.9, "one"), (1, 1.2, "two"), (1.01, 1.2, "a"), (1.99, 2.2, "end"), (3, 3.1, "after")]
    times = [start for start, *_ in speech._begun(known, tmp_path / "a.wav")]
    assert times == sorted(times) and len(times) == 5
    assert speech._begun([(0, 0.2, "a"), (0.2, 0.4, "狼")], tmp_path / "a.wav")


def test_two_words_that_got_one_moment(tmp_path):
    """As in 'by Terry': the first was put where the second begins, but it is softer where it really begins."""
    hum = [round((500 if any(abs(n / 16000 - at) < 0.02 for at in (0.9, 1.12)) else 9000) * math.sin(n / 9)) for n in range(32000)]
    (tmp_path / "a.wav").write_bytes(speech._wav(array("h", hum)))
    found = speech._begun([(0.4, 0.8, "1,"), (1.09, 1.09, "by"), (1.09, 1.4, "Terry")], tmp_path / "a.wav")
    assert [start for start, *_ in found][1:] == pytest.approx([0.9, 1.12], abs=0.03)


def test_a_word_after_a_pause(tmp_path, monkeypatch):
    """The pause is only in the sound here. The word begins at its end, and not somewhere in the word."""
    hum = [0 if 0.8 <= n / 16000 < 1.1 else round(9000 * math.sin(n / 9)) for n in range(32000)]
    (tmp_path / "a.wav").write_bytes(speech._wav(array("h", hum)))
    monkeypatch.setattr(speech, "start_of", lambda *_: pytest.fail("This is for words without a pause between them."))
    found = speech._begun([(0.5, 0.8, "one"), (1.09, 1.4, "two")], tmp_path / "a.wav")
    assert speech._quiet(hum) == [(0.8, 1.1)] and not speech._quiet([]) and 1.07 <= found[1][0] <= 1.1


@pytest.mark.parametrize("told_at", [0.75, 0.8, 0.95])
def test_a_word_waits_for_the_end_of_a_short_pause(tmp_path, told_at):
    """Whisper often says that a word begins where the one before it ends. Until it is said, the other one stays marked."""
    hum = [0 if 0.8 <= n / 16000 < 1.1 else round(9000 * math.sin(n / 9)) for n in range(32000)]
    (tmp_path / "a.wav").write_bytes(speech._wav(array("h", hum)))
    found = speech._begun([(0.5, told_at, "one"), (told_at, 1.4, "two"), (1.4, 1.6, "three")], tmp_path / "a.wav")
    assert found[1][0] == pytest.approx(1.08, abs=0.021) and found[2][0] == pytest.approx(1.4, abs=0.1)
    # But not if the word itself is over by then, because then the silence is in it or after it.
    found = speech._begun([(0.5, 0.7, "one"), (0.7, 1, "two"), (1.1, 1.6, "three")], tmp_path / "a.wav")
    assert found[1][0] < 0.85


def test_words_without_spaces():
    assert [word for *_, word in speech._words_of(told(("狼", 50), ("と", 80), ("香辛料", 150), ("。", 160)))] == [
        "狼", "と", "香辛料。"]
    letter = "狼".encode()          # one letter in two parts
    content = told(("@1", 50), ("@2", 80)).replace(b"@1", letter[:2]).replace(b"@2", letter[2:])
    assert [word for *_, word in speech._words_of(content)] == ["狼"]


@needs_scripts
def test_local_tells_the_times(tmp_path, fake):
    program = tmp_path / "bin" / "whisper-cli"
    given = told((" Chapter", 60), (" One", 90)).decode()
    program.write_text(program.read_text() + f"""
if "-dtw" in given:
    for target in targets:
        open(target + ".json", "w").write({given!r})
""")
    book = recording(tmp_path / "a.wav", [20])
    said, = speech.Local(fake, speech.MODELS[0]).hear(book, [Spot(0, 0)], TOOLS)
    assert [word for *_, word in said.words] == ["Chapter", "One"] and said.strip() == "8 seconds"
    assert "'-dtw', 'tiny', '-nfa'" in (tmp_path / "asked").read_text()
    assert {speech.Local(fake, model).timed for model in speech.MODELS if not model.is_parakeet} == {
        "tiny", "base", "small", "medium", "large.v3.turbo", "large.v3"}
    assert speech.Local(fake, speech.Model("distil", "own")).timed is None


@needs_scripts
def test_an_old_program_that_tells_no_times(tmp_path, fake):
    program = tmp_path / "bin" / "whisper-cli"
    first, rest = program.read_text().split("given = sys.argv[1:]\n")
    program.write_text(first + """given = sys.argv[1:]
if "-nfa" in given:
    print("error: unknown argument: -nfa", file=sys.stderr)
    sys.exit(0)
""" + rest)
    engine, book = speech.Local(fake, speech.MODELS[0]), recording(tmp_path / "a.wav", [20])
    said, = engine.hear(book, [Spot(0, 0)], TOOLS)
    assert said.strip() == "8 seconds" and said.words is None and not engine.tells_times
    assert engine.hear(book, [Spot(1, 1)], TOOLS)[0].strip() == "8 seconds"


@needs_scripts
def test_a_program_that_breaks_off_over_the_times(tmp_path, fake):
    program = tmp_path / "bin" / "whisper-cli"
    program.write_text(program.read_text() + """
if "-dtw" in given and len(targets) in (2, 4):
    import os
    for target in targets[1:]:
        os.remove(target + ".txt")
    sys.exit(3)
""")
    engine, told = speech.Local(fake, speech.MODELS[0]), []
    engine.tell_heard = lambda spot, text: told.append(spot.mark)
    said = engine.hear(recording(tmp_path / "a.wav", [20]), [Spot(at, at) for at in range(4)], TOOLS)
    assert [text.strip() for text in said] == ["8 seconds"] * 4 and told == [0, 1, 2, 3]
    asked = (tmp_path / "asked").read_text().splitlines()       # all, the second alone, two, the last alone
    assert [(line.count("'-f'"), "-dtw" in line) for line in asked] == [(4, True), (1, False), (2, True), (1, False)]
    assert engine.timed == "tiny" and engine.tells_times      # the next ones get exact times again
    program.write_text(program.read_text().replace('if "-dtw" in given and len(targets) in (2, 4)', "if True").replace("targets[1:]", "targets"))
    with pytest.raises(speech.SpeechFailed):
        engine.hear(recording(tmp_path / "b.wav", [20]), [Spot(0, 0)], TOOLS)


@pytest.fixture
def finder(tmp_path, monkeypatch):
    """A program that says there is speech in the first 5 seconds of every piece, and in seconds 15 to 20."""
    program = tmp_path / "bin" / "finder"
    program.parent.mkdir(exist_ok=True)
    program.write_text(f"""#!{sys.executable}
import sys
if "broken" in open(sys.argv[sys.argv.index("-vm") + 1]).read():
    sys.exit("error: failed to detect speech")
print("Speech segment 0: start = 0.00, end = 500.00")
print("Speech segment 1: start = 1500.00, end = 2000.00")
""")
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    shelf = speech.Shelf(tmp_path / "speech")
    shelf.folder.mkdir()
    (shelf.folder / speech._SILERO).write_text("model")
    monkeypatch.setattr(speech.Shelf, "program", lambda self, card=None, name="": str(program))
    return shelf


@needs_scripts
def test_stretches_without_speech(tmp_path, finder, monkeypatch):
    monkeypatch.setattr(speech.pauses, "PIECE", 20)
    book, shares = recording(tmp_path / "a.wav", [40]), []
    assert speech.Shelf(finder.folder).speech_finder()
    found = speech.voiceless(book, finder, TOOLS, shares.append)
    assert [(part.start, part.end) for part in found] == [(5, 15), (25, 35)] and shares[-1] == 1
    (finder.folder / speech._SILERO).write_text("broken")
    with pytest.raises(speech.SpeechFailed, match="failed to detect"):
        speech.voiceless(book, finder, TOOLS)
    monkeypatch.setattr(speech.Shelf, "program", lambda self, card=None, name="": "")
    assert speech.voiceless(book, finder, TOOLS) is None


def test_nothing_is_downloaded_while_listening(tmp_path, monkeypatch):
    monkeypatch.setattr(speech.sys, "platform", "win32")
    monkeypatch.setattr(speech, "fetch", lambda *_: pytest.fail("a download"))
    assert speech.Shelf(tmp_path / "speech").speech_finder() is None


def test_what_was_heard_is_kept():
    class Engine:
        name, asked, together = "x", [], 20

        def hear(self, book, spots, tools, progress):
            self.asked += spots
            if len(self.asked) > 20:
                raise speech.SpeechFailed("limit")
            return [str(spot.mark) for spot in spots]
    memory, spots = {}, [Spot(n, n) for n in range(30)]
    engine = speech.Remembering(Engine(), memory)
    with pytest.raises(speech.SpeechFailed):
        engine.hear(None, spots, None)
    assert len(memory["x"]) == 20
    Engine.asked = []
    assert speech.Remembering(Engine(), memory).hear(None, spots, None) == [str(n) for n in range(30)]
    assert Engine.asked == spots[20:]


# ---------------------------------------------------------------- at a site

@pytest.fixture
def site():
    """A site on this computer. answers has what it says, one after another: (code, headers, content)."""
    class Site(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"] or 0))
            server.asked.append((self.headers, body))
            server.paths.append(self.path)
            code, headers, content = server.answers.pop(0) if len(server.answers) > 1 else server.answers[0]
            self.send_response(code)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(json.dumps(content).encode())

        do_GET = do_POST

        def log_message(self, *_):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    server.asked, server.paths, server.answers = [], [], [(200, {}, {"text": "Chapter 1."})]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.service = speech.replace(speech.SERVICES[0], base=f"http://127.0.0.1:{server.server_port}/v1")
    yield server
    server.shutdown()
    server.server_close()


def test_cloud(tmp_path, site):
    book, shares = recording(tmp_path / "a.wav", [30]), []
    site.answers.insert(0, (429, {"Retry-After": "0"}, {"error": {"message": "slow down"}}))
    said = speech.Cloud(site.service, "made-up", "de").hear(
        book, [Spot(0, 0), Spot(9, 9)], TOOLS, shares.append)
    assert said == ["Chapter 1."] * 2 and shares[-1] == 1 and len(site.asked) == 3
    headers, body = site.asked[0]
    assert headers["Authorization"] == "Bearer made-up"
    assert b'name="language"\r\n\r\nde\r\n' in body and b"whisper-large-v3-turbo" in body and b"RIFF" in body
    assert b"a.wav" not in body


def test_cloud_tells_the_times(tmp_path, site):
    """The words come without punctuation, and sometimes one is missing."""
    words = [{"word": word, "start": n, "end": n + 0.5} for n, word in enumerate(["Chapter", "One", "was", "raining"])]
    site.answers = [(200, {}, {"text": "Chapter One. It was raining.", "words": words})]
    said, = speech.Cloud(site.service, "made-up").hear(recording(tmp_path / "a.wav", [9]), [Spot(0, 0)], TOOLS)
    assert said.words == [(0, 0.5, "Chapter"), (1, 1.5, "One."), (1.5, 1.5, "It"), (2, 2.5, "was"), (3, 3.5, "raining.")]
    assert b'name="timestamp_granularities[]"' in site.asked[0][1] and b"verbose_json" in site.asked[0][1]
    _, body, _ = speech.Cloud(speech.SERVICES[1], "x")._question(b"")       # its usual model cannot do that
    assert b"verbose_json" not in body


def test_several_languages(site):
    _, body, _ = speech.Cloud(speech.SERVICES[1], "x", "nl")._question(b"")
    assert b'name="languages[]"' in body and b'name="language"' not in body


@pytest.mark.parametrize("code, headers, content, text", [
    (401, {}, {}, "did not accept your key"),
    (302, {"Location": "http://127.0.0.1:1/"}, {}, "refused this"),
    (400, {}, {"error": {"message": "bad sound"}}, "bad sound"),
    (400, {}, {"error": "odd"}, "refused this"),
    (429, {"Retry-After": "3600"}, {}, "limit of your account"),
    (429, {}, {"error": {"code": "insufficient_quota"}}, "no credit")])
def test_cloud_problems(tmp_path, site, code, headers, content, text):
    site.answers = [(code, headers, content)]
    with pytest.raises(speech.SpeechFailed, match=text) as problem:
        speech.Cloud(site.service, "made-up").hear(recording(tmp_path / "a.wav", [9]), [Spot(0, 0)], TOOLS)
    assert "made-up" not in str(problem.value) and len(site.asked) == 1


def test_gemini(tmp_path, site):
    service = speech.replace(speech.SERVICES[2], base=site.service.base)
    site.answers = [(200, {}, {"candidates": [{"content": {"parts": [
        {"text": "Chapter"}, {"audioTranscription": {"text": "One."}}]}}]})]
    book = recording(tmp_path / "a.wav", [9])
    assert speech.Cloud(service, "made-up", "de").hear(book, [Spot(0, 0)], TOOLS) == ["Chapter One."]
    headers, body = site.asked[0]
    asked = json.loads(body)
    assert site.paths == ["/v1/models/gemini-transcribe-1:generateContent"] and headers["x-goog-api-key"] == "made-up"
    assert asked["generationConfig"] == {"audioTranscriptionConfig": {"languageCodes": ["de"]}}
    assert len(asked["contents"][0]["parts"]) == 1
    site.answers = [(200, {}, {"candidates": [{"finishReason": "STOP"}]})]
    assert speech.Cloud(service, "made-up", model="gemini-3.8-flash").hear(book, [Spot(0, 0)], TOOLS) == [""]
    assert "word for word" in json.loads(site.asked[1][1])["contents"][0]["parts"][1]["text"]


def google(kind, value, delay):
    return (429, {}, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [
        {"@type": "QuotaFailure", "violations": [{"quotaId": kind, "quotaValue": value}]}, "odd",
        {"@type": "RetryInfo", "retryDelay": delay}]}})


def test_limits_of_gemini(tmp_path, site):
    """It waits as long as Google says, for all requests, and then keeps to the limit that it was told."""
    service, book = speech.replace(speech.SERVICES[2], base=site.service.base), recording(tmp_path / "a.wav", [30])
    good = (200, {}, {"candidates": [{"content": {"parts": [{"text": "Yes."}]}}]})
    site.answers = [google("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "601", "0.2s"), good]
    cloud, began = speech.Cloud(service, "x"), time.monotonic()
    assert cloud.hear(book, [Spot(n, n) for n in range(5)], TOOLS) == ["Yes."] * 5
    assert time.monotonic() - began > 0.7 and cloud.pace.between == 0.1 and len(site.asked) == 6
    site.answers = [google("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "300", "20s")]
    with pytest.raises(speech.SpeechFailed, match="limit for today"):
        speech.Cloud(service, "x").hear(book, [Spot(0, 0)], TOOLS)


def test_requests_are_spread(tmp_path, site):
    began = time.monotonic()
    cloud = speech.Cloud(site.service, "x", per_minute=300)
    cloud.hear(recording(tmp_path / "a.wav", [30]), [Spot(n, n) for n in range(6)], TOOLS)
    assert 0.95 < time.monotonic() - began < 5


def test_deepseek(tmp_path, site):
    service = speech.replace(speech.SERVICES[3], base=site.service.base)
    said = speech.Cloud(service, "made-up", "de").hear(recording(tmp_path / "a.wav", [9]), [Spot(0, 0)], TOOLS)
    assert said == ["Chapter 1."] and site.paths == ["/v1/v1/tools/asr"] and b'name="model"' not in site.asked[0][1]


def test_without_a_key(tmp_path, site):
    other = speech.SERVICES[-1]
    cloud = speech.Cloud(other, "", "", "my-model", site.service.base)
    assert cloud.hear(recording(tmp_path / "a.wav", [9]), [Spot(0, 0)], TOOLS) == ["Chapter 1."]
    assert "Authorization" not in site.asked[0][0] and b"my-model" in site.asked[0][1]
    site.answers = [(401, {}, {})]
    with pytest.raises(speech.SpeechFailed, match="127.0.0.1.* wants a key"):
        cloud.models(TOOLS)


@pytest.mark.parametrize("number, answer, names", [
    (0, {"data": [{"id": "llama"}, {"id": "whisper-large-v3"}, {"id": "x-transcribe"}]}, ["whisper-large-v3", "x-transcribe"]),
    (-1, {"data": [{"id": "my-model"}, None, {}]}, ["my-model"]),
    (-1, {"odd": 1}, []),
    (2, {"models": [{"name": "models/" + name, "supportedGenerationMethods": ways} for name, ways in (
        ("gemini-transcribe-1", ["generateContent"]), ("gemini-3.8-flash", ["generateContent"]),
        ("gemini-3.8-flash-tts", ["generateContent"]), ("gemini-transcribe-live-1", ["bidiGenerateContent"]),
        ("embedding-9", ["embedContent"]))]}, ["gemini-3.8-flash", "gemini-transcribe-1"])])
def test_list_of_models(site, number, answer, names):
    site.answers = [(200, {}, answer)]
    assert speech.Cloud(speech.SERVICES[number], "x", base=site.service.base).models(TOOLS)[0] == names


@pytest.mark.parametrize("typed, base", [
    ("https://example.com/v1/", "https://example.com/v1"), ("example.com", "https://example.com/v1"),
    ("https://example.com/v1/audio/transcriptions", "https://example.com/v1"),
    ("http://localhost:8000", "http://localhost:8000/v1"), ("http://192.168.1.5:9000/api", "http://192.168.1.5:9000/api"),
    ("http://example.com/v1", ""), ("ftp://example.com", ""), ("", ""), ("two words", ""), ("http://a:b", ""),
    ("https://me:secret@example.com", "")])
def test_addresses(typed, base):
    if base:
        assert speech.base_of(typed) == base
    else:
        with pytest.raises(speech.SpeechFailed):
            speech.base_of(typed)


def test_groq_tells_how_much_the_account_can_do(tmp_path, site):
    book = recording(tmp_path / "a.wav", [30])
    for service, a_day in ((site.service, 2000), (speech.replace(speech.SERVICES[1], base=site.service.base), 0)):
        site.answers = [(200, {"x-ratelimit-limit-requests": "2000"}, {"text": "Yes."})]
        cloud = speech.Cloud(service, "x")
        cloud.with_language("nl").hear(book, [Spot(0, 0)], TOOLS)
        assert cloud.pace.a_day == a_day


def test_prices_of_today(site):
    router = speech.replace(speech.SERVICES[4], base=site.service.base)
    site.answers = [(200, {}, {"data": [
        {"id": "second", "pricing": {"prompt": "0.0000075", "completion": "0"}},
        {"id": "hour", "pricing": {"prompt": "0.1", "completion": "0"}},
        {"id": "words", "pricing": {"prompt": "0.0000025", "completion": "0.00001"}},
        {"id": "free", "pricing": {"prompt": "0"}}, {"id": "odd", "pricing": {"prompt": "?"}}, {"id": "none"}, 3]})]
    prices = speech.Cloud(router, "").prices(TOOLS)
    assert prices == {"second": pytest.approx(0.027), "hour": 0.1, "free": 0}
    assert "Authorization" not in site.asked[0][0]
    assert router.price("hour", 360 / 8.4 * 10, prices) == pytest.approx(0.1)
    site.answers = [(200, {}, {"data": 5})]
    assert speech.Cloud(router, "").prices(TOOLS) == {}


def test_prices():
    groq, router = speech.SERVICES[0], speech.SERVICES[4]
    assert groq.price("whisper-large-v3-turbo", 360) == pytest.approx(0.04)
    assert router.price("anything", 100) is None


# ---------------------------------------------------------------- downloads

class Answer(io.BytesIO):
    headers = {}


def test_downloads(tmp_path, monkeypatch):
    content = b"model" * 1000
    download = speech.Download("https://example.com/x", len(content), "sha1", hashlib.sha1(content).hexdigest())
    monkeypatch.setattr(speech, "_open", lambda address: Answer(content))
    target, shares = tmp_path / "new" / "x.bin", []
    speech.fetch(download, target, progress=shares.append)
    assert target.read_bytes() == content and shares[-1] == 1
    with pytest.raises(speech.SpeechFailed, match="not the file that was expected"):
        speech.fetch(speech.replace(download, check="0"), tmp_path / "y.bin")
    with pytest.raises(Cancelled):
        speech.fetch(download, tmp_path / "y.bin", stopped=lambda: True)
    assert not list(tmp_path.glob("y*"))


def test_windows_also_gets_the_program(tmp_path, monkeypatch):
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as file:
        file.writestr("Release/whisper-cli.exe", "x")
    monkeypatch.setattr(speech.sys, "platform", "win32")
    monkeypatch.setattr(speech, "fetch", lambda download, target, stopped, progress: (
        target.parent.mkdir(exist_ok=True),
        target.write_bytes(packed.getvalue() if download is speech.PROGRAM else b"model"), progress(1)))
    shelf, model, shares = speech.Shelf(tmp_path / "speech"), speech.MODELS[1], []
    assert [name for _, name in shelf.needed(model)] == ["program.zip", model.file_name]
    shelf.get(model, progress=shares.append)
    assert shelf.program().endswith("whisper-cli.exe") and shelf.model(model) and not shelf.needed(model)
    assert shares[-1] == 1 and not (shelf.folder / "program.zip").exists()
    assert [download for download, _ in shelf.needed(model, graphics.CUDA)] == [speech.GPU_PROGRAM]
    monkeypatch.setattr(speech, "PROGRAM", speech.GPU_PROGRAM)
    shelf.get(model, card=graphics.CUDA)
    assert "program-gpu" in shelf.program(graphics.CUDA) and "program-gpu" not in shelf.program()
    shelf.remove(model)
    assert shelf.needed(model) and shelf.program()
    assert shelf.program_size(graphics.CUDA) > 0
    shelf.remove_program(graphics.CUDA)
    assert shelf.program() and not shelf.program(graphics.CUDA) and not list(shelf.folder.glob("deleted*"))


# ---------------------------------------------------------------- the window

@pytest.fixture
def listener(window, tmp_path, monkeypatch):  # noqa: F811
    """A window for a book of four chapters, with a site that knows what is said."""
    book = recording(tmp_path / "a.wav", [20, 2, 20, 1.2, 20, 2, 20, 2, 20])
    book.chapters = [(0, "All")]
    said = {0: "Chapter 1.", 22: "Chapter 2. The Boy. And", 43: "Then he", 65: "Chapter 3.", 87: "Chapter 4."}

    def hear(self, book, spots, tools, progress):
        return [next((text for time, text in said.items() if abs(spot.mark - time) < 1), "Then he") for spot in spots]
    monkeypatch.setattr(speech.Cloud, "hear", hear)
    monkeypatch.setattr(listen_dialog, "folder", tmp_path / "speech")
    monkeypatch.setattr(graphics, "cards", list)        # whatever this computer has
    monkeypatch.setattr(speech.Shelf, "speech_finder", lambda *_: None)     # on Windows it would be downloaded
    monkeypatch.setattr(speech.Cloud, "prices", lambda *_: {})
    dialog = ListenDialog(book, TOOLS)
    dialog.said = said
    yield dialog
    dialog.work.stop()


def choose(dialog, key):
    dialog.where.setCurrentIndex(1 + [service.key for service in speech.SERVICES].index(key))


def downloaded(dialog, *keys):
    """As if these models were downloaded, with what finds speech, so that no window gets that."""
    dialog.shelf.folder.mkdir(exist_ok=True)
    (dialog.shelf.folder / speech._SILERO).write_text("model")
    for key in keys:
        (dialog.shelf.folder / f"ggml-{key}.bin").write_text("model")


def test_window(listener):
    choose(listener, "groq")
    assert not listener.key.isHidden() and not listener.go.isEnabled()
    assert "$0.0" in listener.told() and "Sent to Groq" in listener.told()
    listener.key.setText(" made-up ")
    listener.start()
    assert listener.work.busy
    wait(lambda: not listener.work.busy, 20)
    assert listener.result() == ListenDialog.Accepted
    assert [name for _, name in listener.result_.chapters] == ["Chapter 1", "Chapter 2", "Chapter 3", "Chapter 4"]
    assert listener.pauses and settings.store.value("Speech/groq_key") == "made-up"


def test_window_without_announcements(listener):
    listener.said.update(dict.fromkeys(listener.said, "And then he"))
    choose(listener, "openai")
    listener.key.setText("made-up")
    listener.start()
    wait(lambda: not listener.work.busy, 20)
    assert not listener.result() and listener.heard.isHidden() and "no numbers" in listener.likely.about.text()
    assert listener.likely.table.item(1, 3).text() == "And then he" and listener.use_likely.isEnabled()
    listener.go.click()             # back to the settings
    assert not listener.likely and not listener.settings.isHidden() and listener.use_likely.isHidden()


def test_window_stops(listener, monkeypatch):
    never = threading.Event()
    monkeypatch.setattr(speech.Cloud, "hear", lambda *_: never.wait(20))
    choose(listener, "groq")
    listener.key.setText("made-up")
    listener.start()
    listener.reject()
    never.set()
    assert not listener.work.busy and listener.cancel.text() == "Cancel" and "Stopped" in listener.note.text()


def test_window_tells_what_the_computer_needs(listener, monkeypatch):
    downloaded(listener, "large-v3-turbo-q5_0")
    listener._fill_local()
    listener._refresh()
    needs = listener.local_model.currentData().memory / 1024
    assert f"Memory: {needs:.1f}" in listener.told() and "A rough guess" in listener.told()
    monkeypatch.setattr(speech.sys, "platform", "win32")
    listener._refresh()
    assert listener.go.text().startswith("Choose") and listener.go.isEnabled() and "Get the program" in listener.told()
    listener.show_cards([graphics.CUDA])
    assert "NVIDIA graphics card (CUDA)" in listener.told()
    listener.show_cards([])
    listen_dialog._save("pace_large-v3-turbo-q5_0", "2.000")
    listener._refresh()
    assert "Measured on this computer" in listener.told()


def test_window_with_the_graphics_card(listener, monkeypatch):
    assert listener.runs_on.currentText() == "Processor"
    monkeypatch.setattr(speech.sys, "platform", "win32")
    listener.show_cards([graphics.CUDA])
    listener._refresh()
    assert not listener.runs_on.isHidden() and "Graphics memory" in listener.told()
    # Without a model, each of them gets the recommended one.
    assert "Get the model" in listener.told() and "Large v3 turbo" in listener.local_model.currentText()
    listener.runs_on.setCurrentIndex(1)
    assert "Parakeet" in listener.local_model.currentText()
    assert "The processor" in listener.told()


def test_the_window_only_grows_with_text(listener):
    listener.show()
    wait(lambda: listener.minimumSize() == listener.maximumSize())

    def job(stopped, _):
        listener.stage.emit("Listening", 0, 0)
        stopped.wait(5)
    size = listener.size()
    listener._begin(job, lambda *_: None)
    assert listener.size() == size and listener.live.isHidden()     # it may be done before anybody could see it
    wait(lambda: listener.maximumWidth() > 5000)
    assert listener.cancel.text() == "Stop" and not listener.live.isHidden()
    listener.reject()
    wait(lambda: listener.minimumSize() == listener.maximumSize())


def test_window_with_names(listener, tmp_path, monkeypatch):
    file = tmp_path / "names.txt"
    file.write_text("The Hill\nThe Boy\nThe Mill\nThe Road\n")
    listener.said.update({0: "Chapter 1.", 22: "The Boy. And"})
    monkeypatch.setattr(listen_dialog.QFileDialog, "getOpenFileName", lambda *_: (str(file), ""))
    listener.names.setCurrentIndex(listener.names.count() - 1)
    listener._chose_names(listener.names.currentIndex())
    assert listener.names.currentText() == "Look for the 4 titles in names.txt"
    choose(listener, "groq")
    listener.key.setText("made-up")
    listener.words.setText("Letter")
    listener.start()
    wait(lambda: not listener.work.busy, 20)
    assert [name for _, name in listener.result_.chapters] == ["The Hill", "The Boy", "The Mill", "The Road"]
    assert ListenDialog(listener.book, TOOLS).words.text() == "Letter"


def test_names_of_the_book(listener):
    dialog = ListenDialog(listener.book, TOOLS, chapters=[(0, "One"), (20, "Two"), (40, "Three")])
    assert [dialog.what.itemData(row) for row in range(dialog.what.count())] == [False, OWN_TITLES, True, ONLY_NAMES]
    dialog.shows_more = True
    assert dialog.titles == [] and dialog.keeps_names and not dialog.which_one.isHidden()
    dialog.what.setCurrentIndex(1)
    assert dialog.titles == ["One", "Two", "Three"] and not dialog.keeps_names and dialog.finds and not dialog.checks
    assert dialog.names.isHidden() and not dialog.missing.isHidden()        # its titles are chosen already
    dialog.what.setCurrentIndex(2)
    assert dialog.titles == [] and dialog.keeps_names and dialog.checks is True
    assert listener.what.findData(OWN_TITLES) < 0 and listener.which_one.isHidden()
    assert dialog.names.count() == listener.names.count() == 2


@pytest.mark.parametrize("spent, share, text", [
    (1, 0.5, ""), (10, 0.01, ""), (10, 0.5, ""), (20, 0.5, "About 20 s left."), (60, 0.2, "About 4 min left."),
    (60, 1, ""), (75, 0.5, "About 1 min left."), (58, 0.5, "About 1 min left."),
    (54, 0.5, "About 55 s left."), (95, 0.5, "About 2 min left."), (4500, 0.5, "About 1 h 15 min left.")])
def test_time_left(spent, share, text):
    assert progress.time_left(spent, share) == text


def test_time_left_at_the_end():
    """Once it is there it stays until the last seconds, but it does not appear for those."""
    assert progress.time_left(90, 0.9) == "" and progress.time_left(90, 0.9, True) == "About 10 s left."
    assert progress.time_left(96, 0.96, True) == ""


def test_window_gets_the_models(listener, site):
    choose(listener, "other")
    assert not listener.get_list.isEnabled() and not listener.go.isEnabled()
    listener.address.setText("http://example.com")
    listener.ask_models()
    assert "https://" in listener.note.text() and not listener.work.busy
    listener.address.setText(site.service.base)
    site.answers = [(200, {}, {"data": [{"id": "whisper-b"}, {"id": "whisper-a"}]})]
    listener.ask_models()
    wait(lambda: not listener.work.busy, 20)
    assert [listener.model.itemText(n) for n in range(listener.model.count())] == ["whisper-a", "whisper-b"]
    assert not listener.go.isEnabled()
    listener.model.setCurrentIndex(1)
    assert listener.go.isEnabled() and "that address" in listener.told()
    listener.start()
    wait(lambda: not listener.work.busy, 20)
    assert listener.result_.chapters
    again = ListenDialog(listener.book, TOOLS)
    assert (again.service.key, again.model.currentText(), again.address.text()) == (
        "other", "whisper-b", site.service.base)


def test_requests_a_minute(listener):
    choose(listener, "gemini")
    assert listener.per_minute.value() == 25 and "25 requests a minute" in listener.told()
    listener.per_minute.setValue(5)
    listener._keep()
    choose(listener, "openai")
    assert listener.per_minute.value() == 0 and "a few minutes" in listener.told()
    choose(listener, "gemini")
    assert listener.per_minute.value() == 5


def test_every_service_has_what_it_needs(listener):
    for service in speech.SERVICES:
        choose(listener, service.key)
        assert listener.model.currentText() == service.model
        assert listener.model.isHidden() == (service.key == "deepseek")
        assert listener.address.isHidden() == (service.key != "other")
    choose(listener, "openrouter")
    assert "does not know the price" in listener.told()


def test_prices_and_limits_of_now(listener, monkeypatch):
    choose(listener, "groq")
    assert f"Price of {speech.CHECKED}" in listener.told() and "could do 100 a day" in listener.told()
    listen_dialog._save(listen_dialog._name(listener.service, "a_day", listener.model.currentText()), "2000")
    assert "Your account can do 2000 a day" in listener.told()
    monkeypatch.setattr(speech.Cloud, "prices", lambda *_: {"openai/whisper-large-v3": 0.027, "x": 0})
    choose(listener, "openrouter")
    wait(lambda: not listener.pricing.busy, 20)
    assert "Price of today" in listener.told()
    listener.model.setEditText("x")
    assert "Cost: Free" in listener.told()


def test_own_price_and_limit(listener):
    def write(edit, text):
        edit.setText(text)
        edit.textEdited.emit(text)
    choose(listener, "groq")
    assert listener.price.placeholderText() == "0.04" and "100 for a free account" in listener.a_day.placeholderText()
    before = listener.told()
    write(listener.price, "36,5")
    write(listener.a_day, "7")
    assert "With your own price" in listener.told() and "Your account can do 7 a day" in listener.told()
    listener.model.setEditText("whisper-large-v3")
    assert not listener.price.text() and "own price" not in listener.told()
    listener.model.setEditText("whisper-large-v3-turbo")
    assert listener.price.text() == "36.5" and listener.a_day.text() == "7"
    write(listener.a_day, "0")
    assert "Requests:" not in listener.told()
    for edit in (listener.price, listener.a_day):
        write(edit, "about 3")
        assert listener.told() != "" and edit.text() == "about 3"
        write(edit, "")
    assert listener.told() == before
    choose(listener, "other")
    assert "Cost" not in listener.told()
    write(listener.price, "0")
    assert "Cost: Free" in listener.told()


def test_the_first_chapter_can_be_locked_too(window, tmp_path):  # noqa: F811
    editor = ChapterEditor(Book(tmp_path / "a.m4b", duration=1000, chapters=[(0, "One"), (500, "Two")]), TOOLS)
    first, second = editor.table.item(0, chapter_editor.LOCK), editor.table.item(1, chapter_editor.LOCK)
    for item in (first, second):            # its title can be wrong, although its start cannot
        assert item.checkState() == Qt.Unchecked and item.flags() & Qt.ItemIsUserCheckable


def test_editor_shows_what_was_found(window, tmp_path, monkeypatch):  # noqa: F811
    editor = ChapterEditor(Book(tmp_path / "a.m4b", duration=1000, chapters=[(0, "All")]), TOOLS)

    def found(dialog):
        dialog.pauses, dialog.result_ = [Pause(1, 2)], result_of(hits(1, 2, 4), 1000)
        return 1
    monkeypatch.setattr(ListenDialog, "exec", found)
    editor.listen_button.click()
    assert [name for _, name in editor.chapters] == ["Opening", "Chapter 1", "Chapter 2", "Chapter 4"]
    assert list(editor.doubtful) == [300] and "Not heard: 3." in editor.note.text() and editor.pauses
    editor.go_back()
    assert editor.chapters == [(0, "All")]


def test_what_was_not_sure_stays_with_the_book(window, tmp_path):  # noqa: F811
    def book():
        return Book(tmp_path / "a.m4b", size=5, duration=1000, chapters=[(0, "All")])
    heard, store = book(), EditStore(tmp_path / "data")
    heard.take_heard(result_of(hits(1, 2, 4), 1000))
    store.remember([heard])
    again = book()
    EditStore(tmp_path / "data").apply(again)
    assert again.doubts == heard.doubts and list(again.doubts) == [300] and again.not_heard == "Not heard: 3."
    said = [remark.text for _, remark in checks.check([again]) if remark.kind == "chapters"]
    assert "Not sure about Chapter 4." in said and "Chapters that were not heard: 3." in said
    editor = ChapterEditor(again, TOOLS)
    assert not editor.is_changed and "Not heard: 3." in editor.note.text()
    assert "Chapter 3 was not heard" in " ".join(editor.table.item(3, chapter_editor.START).toolTip().split())
    editor.table.item(3, chapter_editor.LOCK).setCheckState(Qt.Checked)
    assert editor.is_changed and not editor.doubtful        # a locked chapter is right
    editor._with_start(3, 301)
    editor.apply(again)
    assert not again.doubts and again.locks == {301}
    store.remember([again])
    later = book()
    EditStore(tmp_path / "data").apply(later)
    assert later.locks == {301} and State.of(later).locked == again.locked
    later.chapters[3] = (301, "Another title")
    assert not later.locks
    again.chapters = [*again.chapters[:3], (250, "Chapter 3"), *again.chapters[3:]]
    assert not again.not_heard
    heard.undo_edits()
    assert not heard.doubts and not heard.not_heard


def test_compare_chapters():
    old = [(0, "Opening"), (100, "One"), (200, "Two"), (500, "Three"), (900, "Extra"), (2000, "Late")]
    new = [(0, "Opening"), (100.2, "One"), (230, "Two"), (501, "Chapter 3"), (700, "Four"), (2300, "late")]
    pairs = compare(old, new)
    assert [(pair.old and pair.old[0], pair.new and pair.new[0]) for pair in pairs] == [
        (0, 0), (100, 100.2), (200, 230), (500, 501), (None, 700), (900, None), (2000, 2300)]
    was, gone = differences(old, new, {900: "Quiet."})
    assert was == {100.2: Was(100), 230: Was(200), 501: Was(500, "", "Three"), 700: Was(None), 2300: Was(2000, "", "Late")}
    assert gone == {900: ("Extra", "Quiet.")}
    assert summary(pairs) == "2 the same, 3 moved, 2 with another title, 1 new, 1 gone."
    assert compare([], new)[0] == Pair(None, new[0]) and compare(old, [])[0] == Pair(old[0], None)


@pytest.mark.parametrize("one, two", [
    ("Chapter One", "Chapter 1"), ("Epilogue", "Epilog"), ("Prologue: Home", "Prolog - home"), ("Chapter IV", "chapter 4."),
    ("Chapter Twenty-One: The Pool", "Chapter 21: The Pool"), ("Part Two, Chapter Three", "Part 2, Chapter 3"), ("Hoofdstuk Een", "Hoofdstuk 1"),
    ("The Queen's Croquet-Ground", "The Queens Croquet Ground"), ("A Mad Tea-Party", "A Mad Teaparty"),
    ("The Lobster Quadrille", "The Lobster Quadrill"), ("Twenty Years Later", "20 Years Later")])
def test_names_that_say_the_same(one, two):
    assert same_name(one, two) and same_name(two, one)


@pytest.mark.parametrize("one, two", [
    ("Chapter 1", "Chapter 11"), ("Part One", "Part Two"), ("Chapter Six", "Chapter Sixteen"), ("Chapter 1", "Part 1"),
    ("Prologue", "Epilogue"), ("Chapter 1", "Chapter 1: The Pool"), ("Chapter 1.5", "Chapter 15"), ("Day 3a", "Day 3b"),
    ("Daniel", "Danielle"), ("East", "West"), ("Book I", "Book II"), ("The Known World", "The Unknown World"), ("", "Chapter 1")])
def test_names_that_really_differ(one, two):
    assert not same_name(one, two) and not same_name(two, one)


def test_a_name_that_says_the_same_stays():
    old, new = [(0, "Chapter One"), (100, "Epilogue")], [(0, "Chapter 1"), (130, "Epilog")]
    assert with_old_names(old, new) == [(0, "Chapter One"), (130, "Epilogue")]
    # Two people of the same book are not one that was misheard.
    old, new = [(0, "Christina"), (100, "Christine")], [(0, "Christine"), (100, "Christine")]
    assert with_old_names(old, new) == new


def test_titles_that_nobody_says_stay():
    for name in ("Intro - Opening Credits", "Outro - Ending Credits ☕", "End credits", "Abspann", ""):
        assert listening.never_said(name)
    for name in ("Introduction", "The End of the Road", "Chapter 1", "Credits 2"):
        assert not listening.never_said(name)
    old = [(0, "Intro - Opening Credits ☕"), (100, "Chapter 1"), (200, "Chapter 2"), (300, "Chapter 3"), (900, "Outro - Ending Credits")]
    result = result_of(hits(1, 2, 3), 1000)
    assert result.made_up == {0} and result.chapters[0] == (0, "Opening")
    assert settled(result, old).chapters == old             # also the last one, that was not found
    result.chapters.append((903, "End credits"))
    result.made_up.add(903)
    assert settled(result, old).chapters == [*old[:4], (903, "Outro - Ending Credits")]
    # A made-up title is still better than what a file was called, or the title of a chapter that was found elsewhere.
    for name in ("Track 01", "Chapter 1"):
        assert settled(result, [(0, name), *old[1:]]).chapters[0] == (0, "Opening")
    assert settled(result, [(0, "Alice in Wonderland")]).chapters[0] == (0, "Opening")


def test_credits_in_a_list_of_titles():
    reader = Reader(book(), 4000)
    names = ["Intro - Opening Credits", *(f"Chapter {n}" for n in range(1, 11)), "Outro - Ending Credits"]
    result = listening.find(reader.pauses, 4000, reader.hear, names=names)
    assert not result.missing and not result.doubtful and [name for _, name in result.chapters][:1] in (names[:1], names[1:2])
    assert set(name for _, name in result.chapters) >= set(names[1:-1]) and "Not heard" not in result.note


def test_locked_chapters_stay():
    old = [(0, "Opening"), (105, "My own title"), (200, "Chapter 2"), (290, "Lost"), (400, "Other")]
    result = result_of(hits(1, 2, 4), 1000)     # at 100, 200 and 300
    result.right = [100, 200, 300]
    found = settled(result, old, {105, 290, 400})
    assert found.chapters == [(0, "Opening"), (105, "My own title"), (200, "Chapter 2"), (290, "Lost"), (400, "Other")]
    assert found.right == [0, 105, 200, 290, 400] and "3 were verified and stayed" in found.note
    assert not {105, 290, 400} & found.doubtful.keys()
    assert settled(result, old).right == [0, 200]       # heard, and what it was before. Nobody says what the first one is
    # Something was heard at the start now, so the title that was made up gives way.
    result = result_of(hits(1, 2, 4), 1000)
    result.chapters, result.made_up = [(0, "Prologue"), *result.chapters[1:]], set()
    assert settled(result, old, {0}).chapters[0] == (0, "Prologue") and 0 not in settled(result, old, {0}).right
    assert settled(result, [(0, "My own title"), *old[1:]], {0}).chapters[0] == (0, "My own title")


BEFORE = [(0, "Chapter 1"), (290, "Four"), (600, "Five")]


@pytest.fixture
def compared(window, tmp_path, monkeypatch):  # noqa: F811
    """The chapter editor after listening found other chapters than those in BEFORE."""
    editor = ChapterEditor(Book(tmp_path / "a.m4b", duration=1000, chapters=list(BEFORE)), TOOLS)
    result = result_of(hits(1, 2, 4), 1000)
    monkeypatch.setattr(ListenDialog, "exec", lambda dialog: setattr(dialog, "result_", result) or 1)
    editor.find_by_listening()
    editor.result = result
    yield editor
    editor.stop()


def test_what_was_found_beside_the_chapters_before(compared):
    editor, review = compared, compared.review
    assert editor.chapters == [(0, "Opening"), (100, "Chapter 1"), (200, "Chapter 2"), (300, "Chapter 4")]
    assert "Compared with before: 1 moved, 2 with another title, 2 new, 1 gone." in editor.note.text()
    assert not editor.table.isColumnHidden(chapter_editor.DIFFERENCE)
    assert [editor.table.item(row, chapter_editor.DIFFERENCE).text() for row in range(4)] == [
        "was “Chapter 1”", "New", "New", "10.0 s later, was “Four”"]
    assert review.text.text() == "“Opening” was called “Chapter 1”." and review.next_button.text() == "Next (4)"
    assert review.back_button.isHidden() and not review.name_button.isHidden()
    review.right_button.click()
    assert editor._row() == 1 and review.text.text() == "“Chapter 1” is new." and review.back_button.text() == "Leave it out"
    review.back_button.click()
    assert [name for _, name in editor.chapters] == ["Opening", "Chapter 2", "Chapter 4"]
    review.next_button.click()
    review.right_button.click()
    assert "“Chapter 4” was called “Four” and moved 10 seconds later. " in review.text.text() and "not heard" in review.text.text()
    review.back_button.click()
    assert editor.chapters[2] == (290, "Chapter 4") and not review.name_button.isHidden()
    review.name_button.click()
    assert editor.chapters[2] == (290, "Four")
    review.next_button.click()
    assert editor.place == 600 and review.text.text() == "“Five” started here before, but was not found."
    assert review.other_button.isHidden() and review.name_button.isHidden()
    review.back_button.click()
    assert editor.chapters == [(0, "Opening"), (200, "Chapter 2"), (290, "Four"), (600, "Five")] and review.isHidden()
    editor.go_back()
    assert editor.gone == {600: ("Five", "")} and len(editor.chapters) == 3


def test_everything_back_or_everything_right(compared):
    editor, found = compared, list(compared.chapters)
    editor.review.all_back_button.click()
    assert editor.chapters == BEFORE and not editor.is_changed and editor.review.isHidden()
    assert editor.table.isColumnHidden(chapter_editor.DIFFERENCE)
    editor.go_back()
    assert editor.chapters == found and editor.gone
    editor.review.all_right_button.click()
    assert editor.chapters == found and not editor.doubtful and not editor.gone and editor.review.isHidden()
    for _ in range(2):
        editor.go_back()
    assert editor.chapters == BEFORE


def test_a_chapter_that_is_gone_in_the_close_up(compared):
    editor, view = compared, compared.close_up
    editor.resize(800, 700)
    editor.show()
    editor.go_to(600, show_start=True)
    wait(lambda: not view.glide.moving)
    [(start, _, place, text)] = view.gone_marks()
    assert start == 600 and text == "Five" and editor.missed is None
    QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, place.center().toPoint())
    assert editor.missed == 600 and editor.review.right_button.text() == "Leave it out"
    editor.review.right_button.click()
    assert not editor.gone and not view.gone_marks() and 600 not in dict(editor.chapters)


def test_the_same_names_are_no_difference(window, tmp_path, monkeypatch):  # noqa: F811
    old = [(0, "Opening"), (100, "Chapter One"), (200, "Chapter Two"), (300, "Epilogue")]
    result = result_of([], 1000)
    result.chapters = [(0, "Opening"), (100, "Chapter 1"), (200, "Chapter 2"), (300, "Epilog")]
    editor = ChapterEditor(Book(tmp_path / "a.m4b", duration=1000, chapters=list(old)), TOOLS)
    monkeypatch.setattr(ListenDialog, "exec", lambda dialog: setattr(dialog, "result_", result) or 1)
    editor.find_by_listening()
    assert editor.chapters == old and editor.review.isHidden() and not editor.is_changed
    # Names that the user chose are used as they are, but the book keeps its own way to write a number.
    monkeypatch.setattr(ListenDialog, "keeps_names", False)
    editor.find_by_listening()
    assert editor.chapters == [*old[:3], (300, "Epilog")] and not editor.review.isHidden() and len(editor.was) == 1
    editor.stop()


def test_only_books_with_titles_get_them():
    def names(*said):
        return listening.titled([heading(f"Chapter {n}. {text}") for n, text in enumerate(said, 1)])
    plain = "It was cold and he ran down the hill"
    assert names("Darkness. Then a light", plain, plain, plain) == ([f"Chapter {n}" for n in range(1, 5)], 1)
    assert names("The Hill. It was", "The Mill. He ran", "the old road. They went", "The Boy. She") == (
        ["Chapter 1: The Hill", "Chapter 2: The Mill", "Chapter 3: the old road", "Chapter 4: The Boy"], 0)
    found = result_of([(n * 100, heading(f"Chapter {n}. {text}")) for n, text in enumerate(
        ("Darkness. Then a light", plain, plain, plain), 1)], 1000)
    assert found.chapters[1] == (100, "Chapter 1") and "1 seemed to have a title" in found.note


def test_a_title_that_did_not_end_within_the_clip():
    titles = {100: "The Hill", 200: "The Mill", 300: "The Very Long Road", 400: "The Boy"}

    def hear(spots, _):
        return [f"Chapter {round(spot.mark) // 100}. {titles[round(spot.mark)]}." + (
            " It was" if spot.length > listening.CLIP or round(spot.mark) != 300 else "") if round(spot.mark) in titles
            else "and then" for spot in spots]
    found = find([Pause(n - 2, n) for n in range(100, 900, 100)], 1000, hear)
    assert [name for _, name in found.chapters[1:]] == [f"Chapter {n // 100}: {name}" for n, name in titles.items()]


def test_more_options(listener):
    assert listener.words.isHidden() and listener.more.text() == "More options"
    listener.words.setText("Letter")
    assert "also Letter" in listener.more.text()
    listener.more.click()
    assert not listener.words.isHidden() and not ListenDialog(listener.book, TOOLS).words.isHidden()


def test_a_stopped_run_says_how_quick_the_model_is(listener, monkeypatch):
    calls = []

    def hear(self, book, spots, tools, progress):
        calls.append(spots)
        while len(calls) > 1:
            tools.go_on()
        time.sleep(0.1)
        return ["Then he"] * len(spots)
    monkeypatch.setattr(speech.Shelf, "program", lambda *_, **__: "whisper")
    monkeypatch.setattr(speech.Local, "hear", hear)
    monkeypatch.setattr(speech.Local, "together", 1)
    monkeypatch.setattr(speed, "ENOUGH", 1)
    downloaded(listener, "small-q5_1")
    listener._fill_local("small-q5_1")
    listener.language.setCurrentIndex(listener.language.findData("en"))
    listener.start()
    wait(lambda: len(calls) > 1, 20)
    listener.reject()
    assert listener._measured(listener.local_model.currentData())


def test_the_choices_line_up(listener):
    """Also after More options was opened and closed again, which hides the longest names."""
    dialog = ListenDialog(listener.book, TOOLS, chapters=[(0, "One"), (9, "Two")])
    dialog.show()
    for _ in range(3):
        wait(lambda: len({part.mapTo(dialog, QPoint(0, 0)).x() for part in (
            dialog.what, dialog.where, dialog.local_model, dialog.runs_on)}) == 1)
        dialog.more.click()


def test_the_choices_are_always_as_long(listener):
    dialog = ListenDialog(listener.book, TOOLS, chapters=[(0, "One"), (9, "Two")])
    dialog.names.insertItem(1, "Use the 24 names in " + "a very long name of a file " * 9, ["One"] * 24)
    dialog.names.setCurrentIndex(1)
    dialog.show()
    seen = {}
    for place in range(dialog.where.count()):
        dialog.where.setCurrentIndex(place)
        for _ in range(2):
            if not dialog.by_ear:
                dialog.more.click()
            QTest.qWait(1)
            for field in dialog.form.rows:
                if isinstance(field, (QComboBox, QLineEdit)) and field.isVisible():
                    seen.setdefault(field, set()).add((field.x(), field.width()))
    assert len({place for places in seen.values() for place, _ in places}) == 1
    assert all(len(places) == 1 for places in seen.values()), seen
    # Those without a button go on above it, to the edge of the window.
    (_, long), (_, short) = *seen[dialog.where], *seen[dialog.local_model]
    assert seen[dialog.what] == seen[dialog.jingle] == seen[dialog.where] and seen[dialog.runs_on] == seen[dialog.local_model]
    assert long > short + dialog.manage.width()


@pytest.mark.parametrize("seconds, most, text", [
    (20, False, "1 min"), (250, False, "4 min"), (250, True, "5 min"), (5400, True, "1 h 30 min"), (3960, True, "1 h 6 min"), (7200, False, "2 h")])
def test_how_long(seconds, most, text):
    assert speed.how_long(seconds, most) == text


# ---------------------------------------------------------------- the speed

def test_speed():
    known = speed.Speed.of("2.000 0.5000")
    assert known == speed.Speed(2, 0.5) and speed.Speed.of(str(known)) == known and speed.Speed.of("2.5") == speed.Speed(0, 2.5)
    assert speed.Speed.of("") is speed.Speed.of("a b") is speed.Speed.of("1 0") is None
    assert known.seconds(speech.TOGETHER + 1) == 4 + 41 * 0.5
    assert known.seconds(speech.TOGETHER, 3) == 8 + 20
    # A long run says more than a short one.
    assert known.after(20, 1, 2 + 20 * 0.3).each == pytest.approx(0.4) and known.after(1, 1, 2.3).each > 0.49
    assert speed.Speed.of("7.137 0.0010") is None      # an older test that measured nothing


def test_how_much_a_book_needs():
    assert speed.usually(100, [0.2, 0.4, 0.9]) == 40 and speed.usually(100, [0.2, 0.4, 0.9], 50) == 90
    assert speed.usually(100, [0.2], 200) == pytest.approx(220)
    assert speed.seldom_more(100, [n / 10 for n in range(1, 11)]) == 90
    text = ""
    for number in range(30):
        text = speed.with_share(text, number)
    assert speed.shares_of(text, "plain") == list(range(10, 30))
    assert speed.shares_of("3", "plain") == [3, *speed.USUAL["plain"]] and speed.shares_of("a", "check")


def test_the_time_that_is_left(monkeypatch):
    now, first, second = [0.0], object(), object()
    monkeypatch.setattr(speed.time, "monotonic", lambda: now[0])
    shares = [0.5, 0.5, 3]
    run = speed.Forecast([speed.Plan(first, 3600, 100, shares), speed.Plan(second, 0, 100, shares)], speed.Pace(1, 2), 100)
    assert run.left() == pytest.approx(100 + 50 + 50)
    run.next(first)
    run.begin("read", 3600)
    now[0] += 100
    run.end()
    run.coming(0, 40)           # a round, ten times as slow as was guessed
    run.begin("hear", 40)
    now[0] += 200
    run.progress(0.5)
    each = 202 / 22
    assert run.left() == pytest.approx((20 + 10 + 50) * each)
    now[0] += 200
    run.end(1)
    assert run.left() == pytest.approx((10 + 50) * 402 / 42) and run.used == {None: (40, 1, 400)}
    run.coming(10, 200)         # a long search, in portions
    assert run.left() == pytest.approx((200 + 50 + 50) * 402 / 42)
    run.next(second)
    assert run.books == 1 and run.left() == pytest.approx(50 * 402 / 42)


def test_the_time_that_is_left_after_the_rounds(monkeypatch):
    now, book = [0.0], object()
    monkeypatch.setattr(speed.time, "monotonic", lambda: now[0])
    run = speed.Forecast([speed.Plan(book, 0, 100, [0.5], "search")], speed.Pace(1), 3600 / speed.MUSIC)
    run.next(book)
    run.step("Listening after the longest pauses")
    run.coming(10, 0)
    assert run.left() == pytest.approx(40)
    run.begin("music", 600)         # it goes through all of the sound
    assert run.left() == pytest.approx(600 + 40)
    now[0] += 300
    run.progress(0.5)
    assert run.left() == pytest.approx(300 + 40)
    now[0] += 300
    run.end()
    run.step("Listening longer for the titles")
    assert run.left() == pytest.approx(speed.LAST_STEPS)
    run.step("Looking for the end of the last chapter")
    assert run.left() == 0
    run.next(book)
    assert run.left() == pytest.approx(50)


def test_the_forecast_says_when_the_work_changes():
    book = object()
    run = speed.Forecast([speed.Plan(book, 0, 100, [1], "search")], speed.Pace(0.1))
    run.paces["better"] = speed.Pace(5)
    run.next(book)
    for step in ("Listening after the longest pauses", "Listening after the longest pauses"):
        run.coming(0, 60)
        run.step(step)
    assert run.turns == 0
    run.coming(0, 20)
    run.step("Listening again to the first words in 20 places")
    assert run.turns == 1           # no more rounds
    run.coming(0, 20)
    assert run.turns == 1           # that was to be expected
    before = run.left()
    run.coming(0, 900)
    assert run.turns == 2 and before < 6 and run.left() > 90
    run.coming(0, 20, "better")     # as few places, but this model needs much longer
    assert run.turns == 3
    run.step("Looking for the end of the last chapter")
    assert run.turns == 4


def test_the_guess_without_a_test(monkeypatch):
    """What two computers took: 12 cores with an RTX 4090, and a laptop with 8, an RTX 3050 and the Radeon in its processor."""
    models = {model.size: model for model in speech.MODELS}
    monkeypatch.setattr(graphics, "power", lambda card: {"RTX 4090": 85.5, "RTX 3050": 4.3}.get(card.name, 0))
    strong, weak = graphics.Card("cuda", "RTX 4090"), graphics.Card("vulkan", "RTX 3050")
    radeon, unknown = graphics.Card("vulkan", "Radeon", built_in=True), graphics.Card("vulkan", "Arc")
    for size, desktop, on_strong, laptop, on_weak, on_radeon in (
            ("base", 0.4, 0.13, 0.47, 0.19, 0.47), ("small", 1.07, 0.19, 1.21, 0.36, 1.06), ("parakeet", 0.21, 0.05, 0.32, 0.08, 0.24),
            ("large-v3-turbo", 3.2, 0.165, 5.5, 0.75, 2.9)):
        for cores, card, seconds in ((12, None, desktop), (12, strong, on_strong), (8, None, laptop), (8, weak, on_weak), (8, radeon, on_radeon)):
            monkeypatch.setattr(speed, "cores", lambda: cores)
            monkeypatch.setattr(speed, "processors", lambda: 2 * cores)
            assert 1 / 1.6 < speed.guess(models[size], card) / seconds < 1.6, (size, cores, card)
        assert speed.guess(models[size], strong) < speed.guess(models[size], unknown) < speed.guess(models[size], radeon)


def test_how_much_a_book_usually_needs():
    # Hours and places of books that were measured.
    for hours, places in ((4.9, 112), (6.43, 108), (7.3, 114), (11.88, 164), (12.29, 163), (30.25, 279)):
        assert speed.usual_work(hours * 3600) == pytest.approx(places, rel=0.15)
    assert speed.usual_work(300) < 60


def test_what_the_computer_has():
    assert 1 <= engine.cores() <= engine.processors()
    assert graphics.power(graphics.Card("vulkan", "Nobody has this card")) == 0


def test_how_many_threads(monkeypatch):
    small, large = (next(model for model in speech.MODELS if model.key == key) for key in ("small-q5_1", "large-v3-q5_0"))
    for processors, few, all_but_one in ((24, "12", "23"), (12, "8", "11"), (4, "3", "3"), (1, "1", "1")):
        monkeypatch.setattr(speech, "processors", lambda: processors)
        assert (speech._threads(small), speech._threads(large)) == (few, all_but_one)


def test_the_test_of_the_speed(tmp_path, monkeypatch):
    class Engine:
        def __init__(self, start, each, tells=True):
            self.start, self.each, self.tells = start, each, tells

        def hear(self, book, spots, tools):
            assert all(0 <= spot.mark < book.duration for spot in spots)
            now[0] += self.start
            for spot in spots:
                now[0] += self.each
                if self.tells:
                    self.tell_heard(spot, "")
                tools.go_on()
            for spot in () if self.tells else spots:
                self.tell_heard(spot, "")
    now, book = [0.0], Book(tmp_path / "a.wav", duration=100)
    monkeypatch.setattr(speed.time, "monotonic", lambda: now[0])
    found = speed.test(Engine(2, 0.3), book, TOOLS)
    assert (found.start, found.each) == pytest.approx((2, 0.3))
    began = now[0]
    found = speed.test(Engine(1, 10), book, TOOLS)      # a slow one does not have to hear everything
    assert (found.start, found.each) == pytest.approx((1, 10)) and now[0] - began == pytest.approx(31)
    slow = Engine(9, 0.3)       # the first start with a card takes longer than all others
    slow.card = graphics.CUDA
    hear = slow.hear
    slow.hear = lambda *given: (hear(*given), setattr(slow, "start", 1))
    slow.tell_heard = lambda *_: None
    found = speed.test(slow, book, TOOLS)
    assert (found.start, found.each) == pytest.approx((1, 0.3))
    # Parakeet says everything at the end.
    assert speed.test(Engine(1.2, 0.3, False), book, TOOLS).each == pytest.approx(0.4)
    shares = []
    speed.test(Engine(2, 0.3), book, TOOLS, shares.append, 5)
    assert shares == sorted(shares) and len(shares) > 5 and shares[-1] == 1
    # It goes on, but not to the end, while a slow one says nothing.
    far = [speed._how_far(passed, 0, 5) for passed in range(0, 40, 2)]
    assert far == sorted(set(far)) and far[1] == 0.4 and far[-1] < 1
    stop = threading.Event()
    stop.set()
    with pytest.raises(Cancelled):
        speed.test(Engine(1, 1), book, TOOLS.until(stop))


def test_the_window_never_tests_by_itself(listener, monkeypatch):
    monkeypatch.setattr(speech.Shelf, "program", lambda *_, **__: "whisper")
    monkeypatch.setattr(speech.Local, "hear", lambda *_: pytest.fail("It listens"))
    downloaded(listener, "small-q5_1", "large-v3-q5_0")
    for key in ("small-q5_1", "large-v3-q5_0"):
        listener._fill_local(key)
        listener._refresh()
        assert "A rough guess" in listener.told()
    listener.show_cards([graphics.CUDA])
    listener._refresh()


def test_the_estimate_is_for_all_books_that_are_left(several):
    several.where.setCurrentIndex(0)
    whole = several._time()[0]
    assert len(several._plans()) == 3 and whole > ListenDialog(several.books[0], TOOLS)._time()[0]
    several.found.results[0] = listening.Result([], {}, [])
    assert len(several._plans()) == 2 and several._time()[0] < whole


def test_a_run_says_something_about_the_next_ones(listener, monkeypatch):
    monkeypatch.setattr(speech.Shelf, "program", lambda *_, **__: "whisper")
    monkeypatch.setattr(speech.Local, "hear", lambda self, book, spots, tools, progress: listener.said and [
        next((text for time, text in listener.said.items() if abs(spot.mark - time) < 1), "Then he") for spot in spots])
    monkeypatch.setattr(speed, "ENOUGH", 1)
    downloaded(listener, "small-q5_1")
    listener._fill_local("small-q5_1")
    listener.start()
    wait(lambda: not listener.work.busy, 20)
    assert listener.result() and speed.Speed.of(listen_dialog._saved("pace_small-q5_1"))
    assert float(listen_dialog._saved("needs_search")) > 0


def test_the_button_goes_to_the_models(listener, monkeypatch):
    opened = []
    monkeypatch.setattr(speech.sys, "platform", "win32")
    monkeypatch.setattr(listen_dialog.ModelsWindow, "exec", lambda dialog: (opened.append(dialog.listener), dialog.done(0)))
    listener._refresh()
    listener.go.click()
    listener.manage.click()
    assert opened == [listener] * 2 and not listener.work.busy


def test_tiles(listener):
    listener.rooms[None] = room.Room(16 << 30, 1 << 29)
    listener._refresh()
    names = [fact.name for fact in listener._facts()]
    assert names[:2] == ["Time", "Memory"] and "Privacy" in names and listener.about.count == len(names)
    assert "too little" in listener.told()
    choose(listener, "gemini")
    listener.book.duration = 36000
    assert "300 a day" in listener.told() and [fact.name for fact in listener._facts()][:2] == ["Time", "Cost"]


def test_memory_of_the_computer(tmp_path):
    there = room.memory()
    assert 0 < there.free < there.total and 0 < room.disk(tmp_path / "not" / "there").free
    said = "NVIDIA GeForce RTX 4090, 24564, 22000\nOther, x, 1\n"
    assert room.nvidia(said) == room.nvidia(said, "NVIDIA GeForce RTX 4090") == room.Room(24564 << 20, 22000 << 20)
    assert room.nvidia(said, "Radeon") is None and room.nvidia("") is None


# ---------------------------------------------------------------- several books

@pytest.fixture
def several(listener, tmp_path):
    """Three books of which the second cannot be read, and the third has chapters."""
    other = recording(tmp_path / "c.wav", [20, 2, 20, 1.2, 20, 2, 20, 2, 20])
    other.chapters, listener.book.chapters = [(0, "One"), (30, "Two")], []
    dialog = ListenToBooks([listener.book, Book(tmp_path / "gone.wav", duration=100), other], TOOLS)
    choose(dialog, "groq")
    dialog.key.setText("made-up")
    dialog.said = listener.said
    yield dialog
    dialog.work.stop()


def cells(dialog, column):
    return [dialog.table.item(row, column).text() for row in range(dialog.table.rowCount())]


def test_several_books(several):
    assert several.names.isHidden() and "Time" in several.told()
    several.start()
    wait(lambda: not several.work.busy, 20)
    assert several.result() == ListenDialog.Accepted        # the results are in another window
    assert cells(several, listen_books.FOUND) == ["4", "", "4"] and cells(several, listen_books.REMARK)[1]
    assert [several._state(row) for row in range(3)] == ["good", "bad", "good"]
    assert "in 2 of 3 books" in several.said and "are not ticked" in several.said
    assert [book for book, _ in several.found.taken()] == [several.books[0]] and "gone" not in several.found.results
    several.go_on()             # the one that could not be read can be tried again
    assert several._to_do()[0][0] is several.books[1] and several.go.text() == "Listen to the rest"


def test_what_it_does_now_is_above_the_view_of_one_book_and_below_several(listener, several):
    for dialog, above in ((listener, True), (several, False)):
        order = [dialog.layout().indexOf(part) for part in (dialog.bar, dialog.note, dialog.heard)]
        assert -1 not in order and (order == sorted(order)) is above and (order[1] < order[2]) is above


def test_the_descriptions_keep_their_room(listener):
    chapters = [(0, "One"), (9, "Two"), (18, "Three")]
    dialog = ListenDialog(listener.book, TOOLS, chapters=chapters)
    dialog._add_names("Use the 3 titles in a file", ["One", "Two", "Three"], "Only listens for these titles, in the whole book.", 1)
    dialog.shows_more = True
    dialog._refresh()
    dialog.show()
    QTest.qWait(50)
    places = set()
    for choices, about in ((dialog.what, dialog.about_what), (dialog.names, dialog.about_names)):
        texts = set()
        for row in range(choices.count()):
            if choices is dialog.names and choices.itemData(row) is None:
                continue
            choices.setCurrentIndex(row)
            QTest.qWait(50)     # the window follows a moment later
            texts.add(about.text())
            places.add((dialog.where.y(), dialog.height()) if choices is dialog.names else (dialog.where.y(), 0))
            assert about.height() >= about.fontMetrics().boundingRect(about.rect(), int(Qt.TextWordWrap), about.text()).height()
        assert len(texts) > 1 and "" not in texts
        choices.setCurrentIndex(0)
    assert len(places) == 2 and len({y for y, _ in places}) == 1
    assert dialog.keeps_names
    dialog.names.setCurrentIndex(1)
    assert not dialog.keeps_names
    dialog.reject()


def test_the_names_of_the_book_help_to_find_its_chapters(several, listener, monkeypatch):
    given, real = [], listening.find
    monkeypatch.setattr(listening, "find", lambda *args, own=(), **more: given.append(list(own)) or real(*args, own=own, **more))
    for dialog in (several, ListenDialog(listener.book, TOOLS, chapters=[(0, "Opening"), (20, "Final Act")])):
        given.clear()
        dialog.what.setCurrentIndex(0)
        choose(dialog, "groq")
        dialog.key.setText("made-up")
        dialog.start()
        wait(lambda dialog=dialog: not dialog.work.busy, 20)
        assert given and given[-1] == list(dialog.chapters if dialog is not several else several.books[-1].chapters)


def test_a_wrong_key_stops_all_books(several, monkeypatch):
    asked = []

    def hear(self, book, *_):
        asked.append(book)
        raise speech.SpeechFailed("The key is wrong.")
    monkeypatch.setattr(speech.Cloud, "hear", hear)
    several.start()
    wait(lambda: not several.work.busy, 20)
    assert len(asked) == 1 and several.note.text() == "The key is wrong." and not several.found.results
    assert several.known[0]


def test_stop_keeps_the_books_that_are_done(several, monkeypatch):
    hear, go_on = speech.Cloud.hear, threading.Event()

    def slow(self, book, spots, tools, progress):
        if book is several.books[2] and not go_on.is_set():
            while True:
                tools.check() if hasattr(tools, "check") else time.sleep(0.05)
                if several.work.stopped.is_set():
                    raise Cancelled
        return hear(self, book, spots, tools, progress)
    monkeypatch.setattr(speech.Cloud, "hear", slow)
    several.start()
    wait(lambda: 0 in several.found.results and several.known.get(1, 0) is None, 20)
    several.reject()
    several.reject()            # a second click does not close it without the results
    wait(lambda: not several.stopping, 20)
    assert several.result() == ListenDialog.Accepted and several.said.startswith("Stopped.") and list(several.found.results) == [0]
    go_on.set()
    several.go_on()
    several.start()
    wait(lambda: not several.work.busy, 20)
    assert sorted(several.found.results) == [0, 2] and not several.said.startswith("Stopped.")


def test_every_book_has_its_language(several, monkeypatch):
    used = []
    monkeypatch.setattr(speech.Cloud, "hear", lambda self, book, spots, *_: used.append(
        (self.language, self.pace)) or [""] * len(spots))
    monkeypatch.setattr(listen_dialog, "audio_language", lambda book: "nld" if book is several.books[0] else "eng")
    several.start()
    wait(lambda: not several.work.busy, 20)
    assert {language for language, _ in used} == {"nl", "en"} and len({id(pace) for _, pace in used}) == 1


def test_chapters_of_the_selected_books(window, m4b, tmp_path, monkeypatch):  # noqa: F811
    books = []
    shutil.copy(m4b, tmp_path / "another.m4b")
    drop(window, m4b, tmp_path / "another.m4b")
    window.table.selectAll()

    def run(dialog):
        books.extend(dialog.books)
        return True
    monkeypatch.setattr(ListenToBooks, "exec", run)

    def use(heard):
        heard.found.put(1, listening.Result([(0, "One"), (5, "Two")], {}, []))
        heard.found.ticked.add(1)
        return True
    monkeypatch.setattr(HeardBooks, "exec", use)
    window.find_chapters()
    assert len(books) == 2 and books[1].chapters == [(0, "One"), (5, "Two")] and books[1].is_edited()
    assert not books[0].is_edited()


# ---------------------------------------------------------------- missing chapters and checking, in the window

def missing_ways(dialog):
    return [dialog.missing.itemText(n) for n in range(dialog.missing.count())]


def test_ways_to_look_for_missing_chapters(listener):
    assert listener.way == "same" and "more per hour" in listener.told()
    assert len(missing_ways(listener)) == 2
    downloaded(listener, speech.USUAL, speech.BETTER)       # only what is there is a choice
    listener._fill_local(speech.USUAL)
    listener._refresh()
    assert missing_ways(listener)[2:] == ["Search it with Whisper Large v3 turbo"]
    listener.missing.setCurrentIndex(2)
    listener.missing.activated.emit(2)
    assert listener.better.key == speech.BETTER
    listener._keep()
    assert ListenDialog(listener.book, TOOLS).better.key == speech.BETTER
    downloaded(listener, "large-v3-q5_0")       # nothing is better than this one
    listener._fill_local("large-v3-q5_0")
    listener._refresh()
    assert len(missing_ways(listener)) == 2 and not listener.better
    choose(listener, "groq")
    assert len(missing_ways(listener)) == 2 and "150 requests more per hour" in listener.told()
    listener.missing.setCurrentIndex(0)
    listener._refresh()
    assert not listener.way and "If some" not in listener.told()
    listener._keep()
    assert ListenDialog(listener.book, TOOLS).way == ""


def test_check_in_the_editor(listener, monkeypatch):
    book = listener.book
    book.chapters = [(0, "Chapter 1"), (24.5, "Chapter 2"), (65, "Chapter 3"), (87, "Chapter 4")]
    editor = ChapterEditor(book, TOOLS)

    def run(dialog):
        assert dialog.what.currentData() is False and not dialog.what.isHidden()
        choose(dialog, "groq")
        dialog.key.setText("made-up")
        dialog.what.setCurrentIndex(dialog.what.findText("Check", Qt.MatchStartsWith))
        assert dialog.checks and dialog.missing.isHidden() and dialog.names.isHidden() and dialog._places() == (4, 20)
        dialog.start()
        wait(lambda: not dialog.work.busy, 20)
        return dialog.result()
    monkeypatch.setattr(ListenDialog, "exec", run)
    editor.find_by_listening()
    starts = [start for start, _ in editor.chapters]
    assert abs(starts[1] - 22) < 0.5 and starts[2:] == [65, 87] and editor.locked >= {65, 87}
    assert starts[1] not in editor.locked and "3 are verified now" in editor.note.text()           # it waits for the user
    editor.next_to_check()
    editor.review.right_button.click()
    assert starts[1] in editor.locked
    editor.go_back()
    editor.go_back()
    assert editor.chapters[1][0] == 24.5


def test_a_list_that_was_brought_along(listener):
    """It is chosen already, also for a book without chapters, which has nothing else to choose."""
    listed = "3 titles from a site", ["The Hill", "The Boy", "The Mill"]
    dialog = ListenDialog(listener.book, TOOLS, listed=listed)
    assert dialog.titles == listed[1] and not dialog.checks and not dialog.keeps_names and not dialog.what.isHidden()
    assert "3 titles from a site" in dialog.what.currentText() and dialog.names.isHidden()
    assert [dialog.what.itemData(row) for row in range(dialog.what.count())] == [LISTED, False]
    dialog.what.setCurrentIndex(1)
    assert not dialog.titles and dialog.keeps_names
    dialog = ListenDialog(listener.book, TOOLS, chapters=[(0, "One"), (20, "Two"), (40, "Three")], listed=listed)
    assert [dialog.what.itemData(row) for row in range(dialog.what.count())] == [LISTED, False, OWN_TITLES, True, ONLY_NAMES]


def test_only_one_chapter_cannot_be_checked(listener):
    dialog = ListenDialog(listener.book, TOOLS, chapters=[(0, "All")])
    assert dialog.what.isHidden() and not dialog.checks


def test_check_several_books(several):
    several.books[2].chapters = [(0, "Chapter 1"), (24.5, "Chapter 2"), (65, "Chapter 3"), (87, "Chapter 4")]
    several.what.setCurrentIndex(1)
    assert several._if_missing()       # for the books without chapters
    several.start()
    wait(lambda: not several.work.busy, 20)
    assert "One got a better start" in cells(several, listen_books.REMARK)[2] and "not ticked" not in several.said
    assert [len(result.chapters) for _, result in several.found.taken()] == [4, 4]


# ---------------------------------------------------------------- graphics cards

RADEON, INTEL = graphics.Card("vulkan", "Radeon", 1), graphics.Card("vulkan", "Intel", 0, True)


def test_which_cards_can_be_used():
    new, old = 1 << 22 | 3 << 12, 1 << 22 | 1 << 12
    found = graphics._sorted([(new, 1, "Intel"), (new, 2, "Radeon"), (old, 2, "Old"), (new, 4, "llvmpipe")])
    assert found == [RADEON, INTEL]


def test_no_vulkan_here(monkeypatch):
    def missing():
        raise OSError("not there")
    monkeypatch.setattr(graphics, "_library", missing)
    graphics.vulkan_cards.cache_clear()
    assert graphics.vulkan_cards() == []
    graphics.vulkan_cards.cache_clear()


def test_which_card_is_chosen(listener, monkeypatch):
    monkeypatch.setattr(speech.sys, "platform", "win32")
    listener.show_cards([graphics.CUDA, RADEON, INTEL])
    assert [listener.runs_on.itemText(n) for n in range(4)] == [
        "NVIDIA graphics card (CUDA)", "Radeon (Vulkan)", "Intel (Vulkan)", "Processor"] and listener.card == graphics.CUDA
    listener.show_cards([RADEON, INTEL])
    assert listener.card == RADEON
    listener.show_cards([INTEL])
    assert listener.card is None        # often not quicker, so the user has to choose it
    listener.runs_on.setCurrentIndex(0)
    listener._keep()
    listener.show_cards([RADEON, INTEL])
    assert listener.card == INTEL
    listener.show_cards([graphics.CUDA])
    assert listener.card == graphics.CUDA


def test_on_linux_cuda_needs_a_program_of_the_user(listener, monkeypatch):
    """The app has no program for CUDA there, and the same card also works with Vulkan."""
    monkeypatch.setattr(speech.sys, "platform", "linux")
    monkeypatch.setattr(speech.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(speech.shutil, "which", lambda name: "")
    listener.show_cards([graphics.CUDA, RADEON, INTEL])
    assert listener.card == RADEON and not listener.must_install
    listener.runs_on.setCurrentIndex(0)
    listener._refresh()
    assert listener.must_install and "Install whisper.cpp" in listener.told() and "can download" in listener.told()
    monkeypatch.setattr(speech.shutil, "which", lambda name: f"/usr/bin/{name}")
    listener.show_cards([graphics.CUDA, RADEON, INTEL])
    assert listener.card == graphics.CUDA and not listener.must_install
    listener.show_cards([INTEL])
    assert listener.card is None


def test_choice_of_an_older_version(listener):
    listen_dialog._save("gpu", "no")
    listener.show_cards([graphics.CUDA])
    assert listener.card is None


@needs_scripts
def test_vulkan(tmp_path, fake):
    program = tmp_path / "bin" / "whisper-cli"
    program.write_text(program.read_text() + "\nimport os\nprint('using Vulkan0 backend', file=sys.stderr)\n"
                       f"print(os.environ['GGML_VK_VISIBLE_DEVICES'], file=open({str(tmp_path / 'asked')!r}, 'a'))\n")
    engine = speech.Local(fake, speech.MODELS[0], card=RADEON)
    engine.hear(recording(tmp_path / "a.wav", [20]), [Spot(0, 0)], TOOLS)
    given, place = (tmp_path / "asked").read_text().splitlines()
    assert engine.used_card and place == "1" and "'-ng'" not in given


def packed(*names):
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as file:
        for name in names:
            file.writestr(name, name)
    return content.getvalue()


def test_windows_gets_the_part_for_vulkan(tmp_path, monkeypatch):
    files = {speech.PROGRAM: packed("Release/whisper-cli.exe"), speech.VULKAN: packed("ggml-vulkan.dll", "llama.exe")}
    monkeypatch.setattr(speech.sys, "platform", "win32")
    monkeypatch.setattr(speech, "fetch", lambda download, target, stopped, progress: (
        target.parent.mkdir(exist_ok=True), target.write_bytes(files.get(download, b"model"))))
    shelf, model = speech.Shelf(tmp_path / "speech"), speech.MODELS[1]
    assert [download for download, _ in shelf.needed(model, RADEON)] == [speech.PROGRAM, speech.VULKAN, model.file]
    shelf.get(model, card=RADEON)
    program = speech.Path(shelf.program(RADEON))
    assert program.with_name("ggml-vulkan.dll").read_text() == "ggml-vulkan.dll" and not shelf.needed(model, RADEON)
    assert sorted(path.name for path in program.parent.iterdir()) == ["ggml-vulkan.dll", "whisper-cli.exe"]
    assert not list(shelf.folder.glob("*.zip"))
    program.with_name("ggml-vulkan.dll").unlink()       # as if it stopped halfway
    assert not shelf.program(RADEON) and len(shelf.needed(model, RADEON)) == 2
    files[speech.VULKAN] = packed("something else")
    with pytest.raises(speech.SpeechFailed, match="could not be unpacked"):
        shelf.get(model, card=RADEON)


def tarred(*names, links=()):
    content = io.BytesIO()
    with tarfile.open(fileobj=content, mode="w:gz") as file:
        for name in names:
            one = tarfile.TarInfo(f"made/{name}")
            one.size, one.mode = len(name), 0o755
            file.addfile(one, io.BytesIO(name.encode()))
        for name, place in links:
            one = tarfile.TarInfo(f"made/{name}")
            one.type, one.linkname = tarfile.SYMTYPE, place
            file.addfile(one)
    return content.getvalue()


@needs_scripts
def test_linux_gets_the_programs_too(tmp_path, monkeypatch):
    files = {speech.LINUX_PROGRAM: tarred("whisper-cli", "parakeet-cli", "libwhisper.so.1.9", links=[("libwhisper.so.1", "libwhisper.so.1.9")]),
             speech.LINUX_VULKAN: tarred("libggml-vulkan.so", "llama")}
    installed = []
    monkeypatch.setattr(speech.sys, "platform", "linux")
    monkeypatch.setattr(speech.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(speech.shutil, "which", lambda name: name in installed and f"/usr/bin/{name}")
    monkeypatch.setattr(speech, "fetch", lambda download, target, stopped, progress: (
        target.parent.mkdir(exist_ok=True), target.write_bytes(files.get(download, b"model"))))
    shelf, model = speech.Shelf(tmp_path / "speech"), speech.MODELS[1]
    needed = lambda card=None, **more: [download for download, _ in shelf.needed(None, card, **more)]     # noqa: E731
    assert needed() == [speech.LINUX_PROGRAM] and needed(RADEON) == [speech.LINUX_PROGRAM, speech.LINUX_VULKAN]
    assert needed(graphics.CUDA) == [] and shelf.must_install(model, graphics.CUDA) and not shelf.must_install(model, RADEON)
    installed.append("whisper-cli")             # which is enough, but it can be made without the part for the card
    assert needed(RADEON) == [] and shelf.program(RADEON) == "/usr/bin/whisper-cli" and not shelf.must_install(None, graphics.CUDA)
    assert needed(RADEON, own=True) == [speech.LINUX_PROGRAM, speech.LINUX_VULKAN]
    shelf.get(None, card=RADEON, own=True)
    program = speech.Path(shelf.program(RADEON))
    assert program.is_relative_to(shelf.folder) and os.access(program, os.X_OK) and shelf.program() == "/usr/bin/whisper-cli"
    assert sorted(path.name for path in program.parent.iterdir()) == [
        "libggml-vulkan.so", "libwhisper.so.1", "libwhisper.so.1.9", "parakeet-cli", "whisper-cli"]
    assert program.with_name("libwhisper.so.1").read_text() == "libwhisper.so.1.9" and not list(shelf.folder.glob("*.gz"))
    assert needed(RADEON, own=True) == []
    shelf.remove_program(RADEON)
    assert shelf.program(RADEON) == "/usr/bin/whisper-cli"
    monkeypatch.setattr(speech.platform, "machine", lambda: "aarch64")
    installed.clear()
    assert needed() == [] and shelf.must_install(model)
    monkeypatch.setattr(speech.platform, "machine", lambda: "x86_64")
    files[speech.LINUX_PROGRAM] = b"broken"
    with pytest.raises(speech.SpeechFailed, match="could not be unpacked"):
        shelf.get(None)
    assert not shelf.program()


def test_programs_do_not_get_the_libraries_of_the_built_app(monkeypatch):
    monkeypatch.setattr(speech.sys, "platform", "linux")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEI1")
    assert "env" not in speech._options(None)
    monkeypatch.setattr(speech.sys, "_MEIPASS", "/tmp/_MEI1", raising=False)
    assert "LD_LIBRARY_PATH" not in speech._options(None)["env"] and "LD_LIBRARY_PATH" not in speech._options(RADEON)["env"]
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/own")
    assert speech._options(RADEON)["env"]["LD_LIBRARY_PATH"] == "/own"


def test_models_that_are_deleted_by_hand(listener):
    folder = listener.shelf.folder
    folder.mkdir(parents=True, exist_ok=True)
    mine, small = folder / "ggml-mine.bin", folder / "ggml-small-q5_1.bin"
    for path in (mine, small):
        path.write_bytes(b"x")
    listener.look_again()
    keys = [listener.local_model.itemData(n).key for n in range(listener.local_model.count())]
    listener.local_model.setCurrentIndex(keys.index("mine"))
    assert keys == ["small-q5_1", "mine"]
    mine.unlink()
    small.unlink()
    listener._refresh()             # before the window knows
    listener.event(QEvent(QEvent.WindowActivate))
    assert listener.local_model.currentText() == "Parakeet v3 (not downloaded yet)"
    assert "No longer in the folder: small-q5_1, mine." in listener.note.text()
    listener.look_again()


def test_the_chapters_found_until_stop_can_be_used(listener, monkeypatch):
    hear, asked = speech.Cloud.hear, []
    monkeypatch.setattr(listening, "ROUND", 4)

    def slow(self, book, spots, tools, progress):
        asked.append(spots)
        while len(asked) > 1 and not listener.work.stopped.is_set():
            time.sleep(0.02)
        if len(asked) > 1:
            raise Cancelled
        return hear(self, book, spots, tools, progress)
    monkeypatch.setattr(speech.Cloud, "hear", slow)
    monkeypatch.setattr(speech.Cloud, "together", 4, raising=False)
    choose(listener, "groq")
    listener.key.setText("made-up")
    listener.start()
    wait(lambda: len(asked) > 1, 20)
    listener.reject()
    wait(lambda: not listener.looking_back.busy, 20)
    assert "were found until then" in listener.note.text() and not listener.use_likely.isHidden() and listener.go.isEnabled()
    listener.use_likely.click()
    assert listener.result() == ListenDialog.Accepted and len(listener.result_.chapters) >= 3


def test_a_language_that_the_model_does_not_know(listener, monkeypatch):
    monkeypatch.setattr(ListenDialog, "must_install", False)
    monkeypatch.setattr(ListenDialog, "_needed", lambda *_: [])
    downloaded(listener, "large-v3-turbo-q5_0")
    listener._fill_local()
    listener.language.setCurrentIndex(listener.language.findData("ja"))
    before = listener.go.isEnabled()
    listener._unknown = lambda: ["Japanese"]
    listener._refresh()
    assert before and not listener.go.isEnabled() and "does not know Japanese" in listener.told()


def test_a_long_stretch_goes_through_a_file(tmp_path, monkeypatch):
    book = recording(tmp_path / "a.wav", [20, 2, 20])
    direct = speech.pauses.sound(book, 0, book.duration, TOOLS)
    monkeypatch.setattr(speech.pauses, "IN_A_PIPE", 1)
    assert speech.pauses.sound(book, 0, book.duration, TOOLS) == direct and len(direct) > 60000
    (tmp_path / "a.wav").write_text("no sound")
    with pytest.raises(speech.ConversionError):
        speech.pauses.sound(book, 0, book.duration, TOOLS)


def test_a_stopped_search_is_shown_and_goes_on_with_another_model(listener, monkeypatch, tmp_path):

    from converter.window.chapter_editor import ChapterEditor
    monkeypatch.setattr(kept_heard, "folder", tmp_path / "heard")
    hear, asked, book = speech.Cloud.hear, [], listener.book
    monkeypatch.setattr(listening, "ROUND", 4)

    def slow(self, book, spots, tools, progress):
        asked.append(spots)
        while len(asked) == 2 and not listener.work.stopped.is_set():
            time.sleep(0.02)
        if len(asked) == 2:
            raise Cancelled
        said = hear(self, book, spots, tools, progress)
        for spot, text in zip(spots, said):
            self.tell_heard(spot, text)
        return said
    monkeypatch.setattr(speech.Cloud, "hear", slow)
    monkeypatch.setattr(speech.Cloud, "together", 4, raising=False)
    choose(listener, "groq")
    listener.key.setText("made-up")
    assert listener.go.text() == "Start" and listener.take_over.isHidden()
    listener.start()
    wait(lambda: len(asked) > 1, 20)
    listener.reject()
    wait(lambda: not listener.looking_back.busy, 20)
    assert listener.go.text() == "Go on with the search" and listener.take_over.isHidden()
    found = len(listener.result_.chapters)
    assert kept_heard.stopped(book).found == found >= 3
    books = ListenToBooks([book, book], TOOLS)
    assert cells(books, listen_books.FOUND) == [f"{found} so far"] * 2 and cells(books, listen_books.REMARK) == ["", ""]
    editor = ChapterEditor(book, TOOLS)
    assert editor.listen_button.text().startswith("Go on") and f"{found} chapters" in editor.listen_button.toolTip()
    again = ListenDialog(book, TOOLS)
    choose(again, "openai")
    again.key.setText("made-up")
    assert f"It found {found} chapters" in again.about_stopped.text() and again.go.text() == "Go on with the search"
    assert not again.take_over.isHidden() and "at Groq" in again.take_over.text()
    again.take_over.setChecked(False)
    assert again.go.text() == "Start"
    again.take_over.setChecked(True)
    counts, end = [], again.live.end
    monkeypatch.setattr(again.live, "end", lambda: (again.live._show(), counts.append(len(again.live.chapters)), end()))
    again.start()
    wait(lambda: not again.work.busy, 20)
    assert len(again.result_.chapters) == 4 and max(counts) == 4 and not {*asked[0]} & {spot for some in asked[2:] for spot in some}
    assert kept_heard.stopped(book) is None


# ---------------------------------------------------------------- locked chapters

def test_between_which_locked_chapters_nothing_is_missing():
    book = [(0, "Prologue"), (100, "Chapter 1"), (200, "Chapter 2: The Hill"), (300, "Interlude"), (400, "Chapter 3"),
            (500, "Chapter 6"), (600, "Chapter 7"), (700, "Chapter 8"), (800, "Epilogue"), (900, "End credits")]
    locked = listening.Locked.of(book, {start for start, _ in book})
    assert [part for part in locked.closed if part[0] < part[1]] == [
        (0, 100), (100, 200), (200, 300), (300, 400), (500, 600), (600, 700), (800, 900)]
    assert locked.has(150) and locked.has(499) and not locked.has(450) and not locked.has(750) and locked.length == 700
    some = listening.Locked.of(book, {100, 300, 400})
    assert [part for part in some.closed if part[0] < part[1]] == [(300, 400)] and len(some.chapters) == 3
    assert listening.Locked.of([(0, "One Day"), (50, "The Boy")], {0, 50}).has(20)       # titles without any numbers
    assert not listening.Locked.of([(0, "05 - The Lake"), (50, "09 - The Boy")], {0, 50}).has(20)
    assert not listening.Locked.of(book, ()).closed


def test_it_does_not_listen_between_locked_chapters():
    pauses, asked = [Pause(n * 100 - 3, n * 100) for n in range(1, 40)], []
    book = [(n * 300 - 300 and n * 300 - 300.25, f"Chapter {n}") for n in range(1, 14)]

    def hear(spots, progress):
        asked.extend(spot.mark for spot in spots)
        return [next((f"{name}. It was dark. And" for start, name in book if abs(start - spot.mark) < 1), "Then he") for spot in spots]
    every = find(pauses, 3900, hear, thorough=Thorough())
    before = len(asked)
    asked.clear()
    # 1 to 6 are right, 7 and 8 are missing, and so is what comes after 10.
    locked = listening.Locked.of([*book[:6], *book[8:10]], {start for start, _ in book[:6] + book[8:10]})
    result = find(pauses, 3900, hear, thorough=Thorough(), locked=locked)
    assert result.chapters == every.chapters and len(result.chapters) == 13 and not result.missing
    assert asked and len(asked) < before and not [mark for mark in asked if mark < 1499 or 2400 < mark < 2698]


def test_a_book_with_only_locked_chapters_is_quick(listener):
    book = [(0, "Chapter 1"), (21.75, "Chapter 2"), (64.95, "Chapter 3"), (86.95, "Chapter 4")]
    dialog = ListenDialog(listener.book, TOOLS, chapters=book, locked={start for start, _ in book})
    assert "does not listen between" in dialog.about_locks.text()
    assert dialog._to_search(dialog.book) == pytest.approx(dialog.book.duration - 86.95)
    assert dialog._plans()[0].usual <= listener._plans()[0].usual
    choose(dialog, "groq")
    dialog.key.setText("made-up")
    dialog.start()
    wait(lambda: not dialog.work.busy, 20)
    assert len(dialog.result_.chapters) == 4 and all(text for _, text in dialog.result_.heard)
    dialog.what.setCurrentIndex(dialog.what.findText("Check", Qt.MatchStartsWith))
    assert "does not listen between" not in dialog.about_locks.text()


def test_a_cleared_transcript_is_heard_again(listener, monkeypatch, tmp_path):

    monkeypatch.setattr(kept_heard, "folder", tmp_path / "heard")
    monkeypatch.setattr(ListenDialog, "exec", lambda dialog: False)
    editor, book = ChapterEditor(listener.book, TOOLS), listener.book
    editor.heard = {"small en": {Spot(0, 0): speech.Heard.of("Chapter 1", [(0.1, 0.4, "Chapter"), (0.5, 0.6, "1")])}}
    kept_heard.begins(book, "Whisper Small", "small en")
    kept_heard.save(book, editor.heard)
    editor.find_by_listening()
    assert editor.transcript.runs
    editor.clear_words()
    again = {}
    kept_heard.load(book, again)
    assert not again and not editor.heard and kept_heard.stopped(book) is None
    editor.find_by_listening()
    assert not editor.transcript.runs
    editor.go_back()
    kept_heard.load(book, again)
    assert editor.transcript.runs and again == editor.heard and again["small en"][Spot(0, 0)] == "Chapter 1"
    assert kept_heard.stopped(book).model == "Whisper Small" and editor.listen_button.text().startswith("Go on")
    editor.go_on()
    assert not editor.transcript.runs and not editor.heard and kept_heard.stopped(book) is None


# ---------------------------------------------------------------- several books: what is known, what is done, and your own ears

@pytest.fixture
def kept(tmp_path, monkeypatch):
    """The folders for what was heard, which the other tests do without."""
    for module in (kept_heard, kept_pauses):
        monkeypatch.setattr(module, "folder", tmp_path / module.__name__)


def test_what_was_heard_before_is_there_before_it_starts(several, kept, monkeypatch):
    several.start()
    wait(lambda: not several.work.busy, 20)
    monkeypatch.setattr(speech.Cloud, "hear", lambda *_: pytest.fail("It listens again"))
    again = ListenToBooks([several.books[0], several.books[2]], TOOLS)
    again.show()
    wait(lambda: len(again.ready) == 2)
    assert cells(again, listen_books.FOUND) == ["4", "4"] and cells(again, listen_books.REMARK) == ["Heard before"] * 2
    assert not again._to_do() and not again.found.results
    wait(lambda: "No time" in again.told())
    again.start()               # and it has nothing to do then, so nothing of this window changes any more
    assert not again.work.busy and again.result() == ListenDialog.Accepted and sorted(again.found.results) == [0, 1]
    assert [book for book, _ in again.found.taken()] == [several.books[0]]


def test_another_setting_looks_again_at_what_was_heard_before(several, kept):
    several.start()
    wait(lambda: not several.work.busy, 20)
    again = ListenToBooks(several.books[:1], TOOLS)
    wait(lambda: again.ready)
    choose(again, "openai")     # which heard nothing yet
    assert not again.ready and cells(again, listen_books.FOUND) == [""]
    wait(lambda: not again.soon.isActive() and not again.ahead.busy)
    assert not again.ready and len(again._to_do()) == 1
    again.done(0)


def test_only_the_books_that_are_not_known_are_listened_to(several, kept):
    several.start()
    wait(lambda: not several.work.busy, 20)
    other = recording(several.books[0].path.parent / "new.wav", [20, 2, 20, 1.2, 20, 2, 20, 2, 20])
    again = ListenToBooks([other, several.books[0]], TOOLS)
    wait(lambda: again.ready)
    assert [book for book, *_ in again._to_do()] == [other] and [again._state(row) for row in (0, 1)] == ["", "good"]
    again.start()
    assert again.work.busy and 1 in again.found.results         # at once, before the other one is heard
    wait(lambda: not again.work.busy, 20)
    assert sorted(again.found.results) == [0, 1]


@pytest.mark.parametrize("busy_with, what", [("Reading", 0), ("Listening", 0), ("Listening", 1)])
def test_the_list_shows_which_book_it_works_on(several, monkeypatch, busy_with, what):
    """Also after a stop, whatever it was doing with that book."""
    monkeypatch.setattr(listen_dialog, "PATIENCE", 0)

    def stays_busy(job, place):
        def held(*given):
            *_, tools, progress = given
            book = given[place]
            progress(0)
            while book is several.books[2]:
                tools.go_on()
                time.sleep(0.02)
            return job(*given)
        return held
    if busy_with == "Reading":
        monkeypatch.setattr(listen_dialog.pauses, "everywhere", stays_busy(listen_dialog.pauses.everywhere, 0))
    else:
        monkeypatch.setattr(speech.Cloud, "hear", stays_busy(speech.Cloud.hear, 1))
    several.what.setCurrentIndex(what)
    several.show()
    small = several.size()
    several.start()
    # It can say that it is at the third book a moment before the answer about the second one arrives.
    wait(lambda: several.working == 2 and several.large and several.found.problems)
    assert [several._state(row) for row in range(3)] == ["good", "bad", "start"]
    wait(lambda: cells(several, listen_books.REMARK)[2].startswith(busy_with) and "%" in cells(several, listen_books.REMARK)[2])
    assert several.note.isHidden() and several.bar.isHidden()       # the list says it already
    assert several.table.item(2, listen_books.BOOK).font().bold() and not several.table.item(0, listen_books.BOOK).font().bold()
    assert several.width() > small.width()
    several.reject()
    wait(lambda: not several.stopping)
    several.go_on()
    assert not several.large and several.size() == small and several.go.text() == "Listen to the rest"
    assert [several._state(row) for row in range(3)] == ["good", "bad", "stopped"]


def test_the_list_knows_what_was_changed_in_the_results(several):
    several.start()
    wait(lambda: not several.work.busy, 20)
    several.go_on()
    chapters = several.found.results[0].chapters
    several.found.look(0, SimpleNamespace(chapters=chapters[:3], doubtful={}, locked=set(), was={}, gone=None, untimed=[]))
    several.go_on()
    assert cells(several, listen_books.FOUND)[0] == "3" and cells(several, listen_books.REMARK)[0] == several.found.remark(0) != ""


def test_your_own_ears_for_several_books(several, monkeypatch):
    several.where.setCurrentIndex(several.where.findText(listen_dialog.OwnEars.name))
    assert several.by_ear and not several.form.shows(several.local_model) and "one after the other" in several.note.text()
    monkeypatch.setattr(ListenToBooks, "exec", lambda dialog: dialog.where.setCurrentIndex(
        dialog.where.findText(listen_dialog.OwnEars.name)) or dialog.start() or dialog.result())

    def go_through(window):
        window.editor.show_chapters([(0, "Opening"), (22, "One")])
        window.next.click()
        assert window.at == 1 and not window.editor.isHidden() and window.pages.currentWidget() is window.editor
        window.editor.show_chapters([(0, "Opening"), (30, "Not this")])
        window.skip.click()
        assert not window.next.isEnabled() and not window.skip.isEnabled()
        window.editor.show_chapters([(0, "Opening"), (50, "Two")])
        window.arrows.currentWidget().go()
        window.editor.show_chapters([(0, "Opening"), (60, "Three")])
        window.finish.click()
        return window.result()
    monkeypatch.setattr(ears_books.EarsBooks, "exec", go_through)
    monkeypatch.setattr(HeardBooks, "exec", lambda _: pytest.fail("There is nothing to look at"))
    taken = listen_books.listen_to_books(several.books, TOOLS)
    assert [(book, result.chapters) for book, result in taken] == [
        (several.books[0], [(0, "Opening"), (22, "One")]), (several.books[2], [(0, "Opening"), (60, "Three")])]


def test_a_book_without_an_answer_of_the_ears_stays_as_it_is(several):
    window = ears_books.EarsBooks(several.books[:1], TOOLS)
    window.editor.show_chapters([(0, "Opening")])       # which the first pause adds
    window.finish.click()
    assert not window.heard and window.result() == ListenDialog.Accepted
    window = ears_books.EarsBooks([several.books[0], several.books[2]], TOOLS)
    window.editor.show_chapters([(0, "Opening"), (22, "One")])
    window.next.click()
    window.editor.show_chapters([(0, "Opening"), (22, "Two")])
    window.reject()
    assert list(window.heard) == [0]        # only what was done in the book that is shown is lost
