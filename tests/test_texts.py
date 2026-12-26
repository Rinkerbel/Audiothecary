"""What the texts in the app say about players and codecs."""

import ast
import re
from pathlib import Path

import pytest

from converter.audio import durations, engine
from converter.window import app, book_info


@pytest.mark.parametrize("codec, profile, shown", [
    ("aac", "LC", "AAC-LC"), ("aac", "HE-AAC", "HE-AAC"), ("aac", "xHE-AAC", "xHE-AAC"), ("aac", "Main", "AAC-Main"),
    ("aac", "", "AAC"), ("mp3", "", "MP3")])
def test_the_kind_of_aac(codec, profile, shown):
    assert book_info.audio_facts(engine.Book(Path("a.m4b"), codec=codec, profile=profile))[0] == shown


def test_texts_are_about_players_in_general():
    """No text names one player. "Voice" is only the mode of Opus."""
    found = set()
    for path in (Path(app.__file__).parent).glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.search(r"\bVoice\b", node.value):
                found.add((path.name, node.value))
    assert all(name == "dialogs.py" and ("Voice: for speech" in text or "Recommended: Voice." in text)
               for name, text in found), found


def test_hours_are_hours_everywhere():
    """Only durations.py writes minutes and hours, because a text of its own easily has "90 min" in it."""
    unit, found = re.compile(r"\s?(min|h|minutes?|hours?)\b"), []
    for path in Path(app.__file__).parents[1].rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.JoinedStr) and path.name != "durations.py":
                found += [f"{path.name}:{node.lineno} {ast.unparse(node)}" for one, after in zip(node.values, node.values[1:])
                          if isinstance(one, ast.FormattedValue) and isinstance(after, ast.Constant) and unit.match(after.value)]
    assert not found, "\n".join(found)


@pytest.mark.parametrize("seconds, exact, text", [
    (0, 600, "0 s"), (59.7, 600, "1 min"), (86, 600, "1 min 26 s"), (86, 60, "1 min"), (754, 600, "13 min"),
    (59 * 60, 600, "59 min"), (3590, 600, "1 h"), (3600, 600, "1 h"), (66 * 60, 600, "1 h 6 min"),
    (85 * 60, 600, "1 h 25 min"), (7200, 600, "2 h")])
def test_how_long_something_is(seconds, exact, text):
    assert durations.length(seconds, exact) == text
