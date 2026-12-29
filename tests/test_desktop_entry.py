"""The entry for the menu of a Linux desktop, from which the taskbar takes the icon."""

import pytest
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

from converter.window import app, desktop_entry


@pytest.fixture
def picture():
    QApplication.instance() or QApplication([])
    picture = QPixmap(256, 256)
    picture.fill("red")
    return picture


def test_the_entry_starts_this_app(tmp_path, picture):
    desktop_entry.write(tmp_path, ["/home/a b/50%/audiothecary"], picture)
    path = tmp_path / "applications" / "audiothecary.desktop"
    lines = path.read_text().splitlines()
    assert 'Exec="/home/a b/50%%/audiothecary" %F' in lines and "TryExec=/home/a b/50%/audiothecary" in lines
    icon = next(line for line in lines if line.startswith("Icon=")).removeprefix("Icon=")
    assert not QPixmap(icon).isNull()
    desktop_entry.write(tmp_path, ["/elsewhere/audiothecary"], picture)     # the app was moved
    assert 'Exec="/elsewhere/audiothecary" %F' in path.read_text()


def test_signs_with_a_meaning_in_a_command():
    assert desktop_entry._argument('a"b$c') == r'"a\\"b\\$c"'


def test_an_entry_of_the_user_stays(tmp_path, picture):
    path = tmp_path / "applications" / "audiothecary.desktop"
    path.parent.mkdir()
    path.write_text("[Desktop Entry]")
    desktop_entry.write(tmp_path, ["/a"], picture)
    assert path.read_text() == "[Desktop Entry]" and not (tmp_path / "icons").exists()


def test_only_on_wayland(monkeypatch, picture):
    written = []
    monkeypatch.setattr(desktop_entry, "write", lambda *given: written.append(given))
    before = QApplication.desktopFileName()
    try:
        assert desktop_entry.add(app.ICON) == "" and not written        # the tests have no real desktop
        assert QApplication.desktopFileName() == "audiothecary"
        monkeypatch.setenv("FLATPAK_ID", "io.example.App")
        monkeypatch.setattr(desktop_entry.QGuiApplication, "platformName", lambda: "wayland")
        assert desktop_entry.add(app.ICON) == "" and not written        # it brings an entry with that name
        assert QApplication.desktopFileName() == "io.example.App"
    finally:
        QApplication.setDesktopFileName(before)
