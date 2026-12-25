"""What the texts in the app say about players and codecs."""

import ast
import re
from pathlib import Path

import pytest

from converter.audio import engine
from converter.window import app, book_info


@pytest.mark.parametrize("codec, profile, shown", [
    ("aac", "LC", "AAC-LC"), ("aac", "HE-AAC", "HE-AAC"), ("aac", "xHE-AAC", "xHE-AAC"), ("aac", "Main", "AAC-Main"),
    ("aac", "", "AAC"), ("mp3", "", "MP3")])
def test_the_kind_of_aac(codec, profile, shown):
    assert book_info.audio_facts(engine.Book(Path("a.m4b"), codec=codec, profile=profile))[0] == shown


def test_texts_are_about_players_in_general():
    """The name of the Voice player is only in the tooltip of a chapter, for what that player does by itself."""
    found = set()
    for path in (Path(app.__file__).parent).glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.search(r"\bVoice\b", node.value):
                found.add((path.name, node.value))
    assert all(name == "chapter_editor.py" and text == "Voice shows: "
               or name == "dialogs.py" and ("Voice: for speech" in text or "Recommended: Voice." in text)
               for name, text in found), found
