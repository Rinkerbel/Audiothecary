"""What the log says, and what it never says."""

import threading
import time

import pytest

from test_app import drop, wait, window     # noqa: F401  (a fixture)
from test_engine import TOOLS, cover, m4b      # noqa: F401  (fixtures)
from converter import journal
from converter.window.lookup_dialog import Choice
from converter.window.dialogs import TagEditor


@pytest.fixture
def lines(monkeypatch):
    found = []
    monkeypatch.setattr(journal, "write", lambda text, debug: found.append((text, debug)))
    return found


def text_of(window):  # noqa: F811
    return window.log.toPlainText()


def test_without_a_window(monkeypatch):
    monkeypatch.setattr(journal, "write", None)
    journal.say("Nobody hears this")

    def gone(*_):
        raise RuntimeError("The window is gone")
    monkeypatch.setattr(journal, "write", gone)
    journal.say("Nor this")


def test_every_step_is_in_the_log(window, m4b):  # noqa: F811
    drop(window, m4b)
    book, name = window.rows[0].book, "Spice and Wolf"
    book.set("author", "Ann")
    window._edited(window.rows)
    window.table.selectAll()
    window.swap_author_and_narrator()
    window.set_cover(b"")
    window.undo()
    window.undo(redo=True)
    window._remove_selected()
    said = [line[10:] for line in text_of(window).splitlines()]
    for start in ("Added 1 book: ", "Author of 1 book: ", "Swapped, author and narrator of 1 book: ",
                  "Removed, cover of 1 book: ", "Undone: cover of 1 book: ", "Redone: cover of 1 book: ",
                  "Removing 1 book: "):
        assert any(line.startswith(start) and name in line for line in said), (start, said)
    assert "from “" not in text_of(window)      # that is for the debug log


def test_old_and_new_values_in_the_debug_log(window, m4b):  # noqa: F811
    drop(window, m4b)
    window.debug.setChecked(True)
    window.rows[0].book.set("DESCRIPTION", "long " * 100)
    window._edited(window.rows)
    line = next(line for line in text_of(window).splitlines() if "DESCRIPTION from" in line)
    assert "long long" in line and "…" in line and len(line) < 300
    window.rows[0].book.set_chapters([(0, "New"), (50, "Names")])
    window._edited(window.rows)
    assert "chapters from" in text_of(window) and "50.000 “Names”" in text_of(window)
    window.debug.setChecked(False)


def test_from_other_threads(window):  # noqa: F811
    threads = [threading.Thread(target=journal.say, args=(f"From thread {n}",)) for n in range(5)]
    for thread in threads:
        thread.start()
    wait(lambda: all(f"From thread {n}" in text_of(window) for n in range(5)))


def test_keys_are_never_in_it(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(journal, "_hidden", set())
    journal.hide(["abc-secret-123", "", None, "x"])
    window._log("The service said: abc-secret-123 is not valid, max")
    assert "abc-secret" not in text_of(window) and "is not valid, max" in text_of(window)
    asked = journal.address("https://me:pass@site.org/a?q=tale&api_key=zzz&Token=yyy&page=2")
    assert asked == "https://site.org/a?q=tale&api_key=…&Token=…&page=2"
    assert "abc-secret" not in journal.address("https://site.org/abc-secret-123/tale")


def test_a_disk_that_does_not_work(tmp_path):
    written = []

    class Handler:
        baseFilename = str(tmp_path / "log")

        def handle(self, record):
            if len(written) == 1:
                written.append("")
                raise OSError("No space left")
            time.sleep(0.05)
            written.append(record.msg)

        def close(self):
            pass
    writer = journal.Writer(Handler())
    began = time.monotonic()
    for n in range(4):
        writer.write(f"line {n}")
    assert time.monotonic() - began < 0.15      # nobody waits for the disk
    writer.close()
    assert written == ["line 0", "", "line 2", "line 3"]


def test_settings(window):  # noqa: F811
    window.split.toggle()
    window.output.setText("C:/somewhere/else")
    window._say_output()
    assert "Split books: o" in text_of(window) and "Output folder: C:/somewhere/else" in text_of(window)


def test_the_edit_window(window, m4b, monkeypatch):  # noqa: F811
    drop(window, m4b)
    window.table.selectAll()

    def edit(editor):
        editor.use_found({0: Choice({"GENRE": "Fantasy"})})
        editor.accept()
    monkeypatch.setattr(TagEditor, "exec", edit)
    window.edit_tags()
    assert "Edit window, genre of 1 book: " in text_of(window)
