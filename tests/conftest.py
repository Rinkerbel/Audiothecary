"""Fixtures for all tests."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))

import source_files


@pytest.fixture
def own_modules():
    """Lets a test load sources of its own, and puts the modules of the other tests back."""
    names = lambda: [n for n in sys.modules if n.split(".")[0] == "sources"]
    before, folder = {n: sys.modules[n] for n in names()}, source_files._Finder.folder
    yield
    for name in names():
        del sys.modules[name]
    sys.modules.update(before)
    source_files._Finder.folder = folder
