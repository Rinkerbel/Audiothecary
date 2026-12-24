"""Fixtures for all tests."""

import sys
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox

ROOT = Path(__file__).parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

from converter.online import source_files
from converter.window import widgets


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


@pytest.fixture(autouse=True)
def no_waiting_windows(monkeypatch):
    """A window that waits for an answer would wait for ever, so it is closed and the test fails.

    A test that expects one replaces these itself.
    """
    opened = []

    def instead_of(name, answer):
        def opens(*given, **_):
            texts = [text for text in given if isinstance(text, str)]
            first = given[0] if given else None
            if not texts and first is not None:
                texts = [getattr(first, part)() for part in ("windowTitle", "text") if hasattr(first, part)]
            opened.append(f"{name}: {type(first).__name__} {' | '.join(texts)}")
            return answer
        return opens

    for kind, name, answer in (
            (QDialog, "exec", 0), (QMessageBox, "exec", 0), (widgets, "open_menu", None),
            (QMessageBox, "question", QMessageBox.No), (QMessageBox, "warning", QMessageBox.Ok),
            (QMessageBox, "information", QMessageBox.Ok), (QMessageBox, "critical", QMessageBox.Ok),
            (QFileDialog, "getOpenFileName", ("", "")), (QFileDialog, "getOpenFileNames", ([], "")),
            (QFileDialog, "getSaveFileName", ("", "")), (QFileDialog, "getExistingDirectory", "")):
        monkeypatch.setattr(kind, name, instead_of(f"{kind.__name__}.{name}", answer))
    for name in "question", "warning", "information":
        usual = QMessageBox.No if name == "question" else QMessageBox.Ok
        monkeypatch.setattr(widgets.MessageBox, name, instead_of(name, usual))
    yield
    if opened:
        pytest.fail("A window waited for an answer:\n" + "\n".join(opened))
