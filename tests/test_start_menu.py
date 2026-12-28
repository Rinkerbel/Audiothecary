"""The menu that starts the app from the code. The repositories are made up, and no app is started."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _git(folder, *words):
    return subprocess.run(["git", "-c", "user.name=A", "-c", "user.email=a@example.com", "-c", "core.autocrlf=false",
                           "-c", "protocol.file.allow=always", *words],
                          cwd=folder, check=True, capture_output=True, encoding="utf-8").stdout.strip()


def _commit(folder, text):
    (folder / "app.py").write_text(text, encoding="utf-8")
    _git(folder, "add", ".")
    _git(folder, "commit", "-q", "-m", text)
    return _git(folder, "rev-parse", "HEAD")


@pytest.fixture
def menu(tmp_path, monkeypatch):
    """The module, with real data and a home of its own, and without the internet."""
    spec = importlib.util.spec_from_file_location("start_menu", ROOT / "tools" / "start_menu.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("LOCALAPPDATA", "APPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(name, str(tmp_path / "home"))
    module.known = {"open": [], "closed": []}
    monkeypatch.setattr(module, "pulls_on_github", lambda root, state="open": module.known[state])
    monkeypatch.setattr(module, "install", lambda wanted: None)
    monkeypatch.setattr(module, "about_ffmpeg", lambda root, code: "")
    return module


@pytest.fixture
def root(tmp_path):
    """A clone with the branches main, which is checked out, and work."""
    there, here = tmp_path / "there", tmp_path / "here"
    there.mkdir()
    _git(there, "init", "-q", "-b", "main")
    (there / "requirements.txt").write_text("", encoding="utf-8")
    _commit(there, "First")
    _git(there, "branch", "work")
    _git(tmp_path, "clone", "-q", str(there), "here")
    _git(here, "branch", "work", "origin/work")
    return here


def _press(module, monkeypatch, keys):
    left = list(keys)
    monkeypatch.setattr(module, "key", lambda: left.pop(0))
    return left


def _pull(number, branch, commit="", merged=None, login="writer", foreign=False):
    return {"number": number, "title": f"Pull {number}", "user": {"login": login}, "merged_at": merged,
            "head": {"ref": branch, "sha": commit, "repo": {"full_name": "other/app" if foreign else "own/app"}},
            "base": {"repo": {"full_name": "own/app"}}}


def test_every_value_is_at_the_same_place(menu, monkeypatch):
    rows = [("a", {"Branch": "a", "Commit": "1234567", "None": "", "Date": "now"}, "Text"),
            ("b", {"Branch": "a-longer-name-日本", "Commit": "", "None": "", "Date": ("then", menu.GOOD)}, "")]
    above, (first, second) = menu.table(rows)
    assert above.index("Date") == first.splitlines()[0].index("now") == second.index("then") + 2      # those two are wide
    assert "None" not in above and first.endswith("\n     Text")
    monkeypatch.setenv("COLUMNS", "45")
    above, (first,) = menu.table([("a", {"Branch": "b" * 60, "Commit": "1234567", "Date": "2026-12-28 21:35"}, "word " * 30)])
    assert "…" in first and "1234567" in first and max(map(len, first.splitlines())) < 45


def test_a_title_cannot_control_the_terminal(menu):
    assert menu.plain("One\x1b[2J\ntwo é") == "One [2J two é"


def test_local_says_how_a_branch_compares_to_github(menu, root, tmp_path):
    there = tmp_path / "there"
    _commit(there, "Second")
    for name in ("gone", "asked", "alone"):
        _git(root, "branch", "--no-track", name)
    _git(root, "push", "-q", "-u", "origin", "gone")
    _git(there, "branch", "-D", "gone")
    _git(root, "checkout", "-q", "asked")
    menu.known["closed"] = [_pull(3, "asked", _commit(root, "Asked"), "2026"), _pull(4, "alone", foreign=True)]
    _git(root, "checkout", "-q", "work")
    _commit(root, "Ahead")
    (root / "app.py").write_text("changed", encoding="utf-8")
    (root / menu.WHERE).write_text("", encoding="utf-8")       # that one belongs to the menu
    _git(root, "fetch", "-q", "--prune")

    rows = menu.local(root)
    found = {version: {name: cell[0] if isinstance(cell, tuple) else cell for name, cell in cells.items()}
             for version, cells, _ in rows}
    assert rows[0][0] == "local work" and rows[0][2] == "Ahead"
    names = "GitHub", "Main", "Changes", "Open in"
    assert {version: tuple(cells[name] for name in names) for version, cells in found.items()} == {
        "local work": ("1 ahead", "1 behind", "1 file", "this folder"),
        "local main": ("1 behind", "", "", ""),
        "local gone": ("removed", "merged", "", ""),
        "local asked": ("removed", "merged", "", ""),
        "local alone": ("only on this PC", "merged", "", "")}


def test_the_branch_that_is_checked_out_runs_where_it_is(menu, root, monkeypatch):
    (root / "app.py").write_text("changed", encoding="utf-8")
    _press(menu, monkeypatch, "513")
    code, told = menu.menu(root)
    assert code == root and "with changes" in told["AUDIOTHECARY_NEWEST"] and told["AUDIOTHECARY_FRESH"]
    _press(menu, monkeypatch, "523")
    code, told = menu.menu(root)
    assert code == root / ".branches" / "local work" / "code" and (code / "app.py").read_text(encoding="utf-8") == "First"
    assert _git(root, "branch", "--show-current") == "main"
    assert (root / "app.py").read_text(encoding="utf-8") == "changed"


def test_pull_requests_say_who_made_them(menu, root, tmp_path):
    there = tmp_path / "there"
    for number in (7, 8, 9):
        _git(there, "update-ref", f"refs/pull/{number}/head", "main")
    menu.known["open"] = [_pull(7, "work"), _pull(8, "main", login="stranger", foreign=True)]
    rows = {version: cells for version, cells, _ in menu.pulls(root)}
    assert set(rows) == {"pull request 7", "pull request 8"}
    assert rows["pull request 8"]["By"] == ("stranger", menu.CAREFUL)
    assert "own copy" in rows["pull request 8"]["Branch"][0]
    menu.known["open"].pop()
    assert [version for version, *_ in menu.pulls(root)] == ["pull request 7"]


def test_zero_goes_back_and_leaves_nothing(menu, root, monkeypatch):
    left = _press(menu, monkeypatch, "52000")
    assert menu.menu(root) is None and not left
    assert list((root / ".branches").iterdir()) == []


def test_deleting_temp_data_keeps_the_shared_models(menu, root, tmp_path, monkeypatch):
    real = tmp_path / "real"
    (real / "speech").mkdir(parents=True)
    (real / "speech" / "model").write_text("large", encoding="utf-8")
    (root / menu.WHERE).write_text(str(real), encoding="utf-8")
    _press(menu, monkeypatch, "523")
    data = Path(menu.menu(root)[1]["AUDIOTHECARY_DATA"])
    assert (data / "speech" / "model").read_text(encoding="utf-8") == "large"
    _press(menu, monkeypatch, "d1100")
    assert menu.menu(root) is None
    assert not data.exists() and (real / "speech" / "model").exists()


def test_real_data_stays_where_it_was(menu, root, tmp_path):
    installed = menu.real_data(root)
    assert installed.parent == tmp_path / "home" and installed.name.lower() == "audiothecary"
    beside = menu.data_folder.beside(root)
    beside.mkdir()
    assert menu.real_data(root) == beside
    (root / menu.WHERE).write_text(f'"{tmp_path}"\n', encoding="utf-8")
    assert menu.real_data(root) == tmp_path
    (root / menu.WHERE).write_text(str(tmp_path / "moved"), encoding="utf-8")
    with pytest.raises(menu.Problem, match="moved"):
        menu.real_data(root)


def test_code_without_git_can_still_start(menu, tmp_path, monkeypatch, capsys):
    root = tmp_path / "download"
    root.mkdir()
    (root / "requirements.txt").write_bytes(b"")
    _press(menu, monkeypatch, "12")
    code, told = menu.menu(root)
    assert code == root and told["AUDIOTHECARY_NOTE"] == "This is the code in this folder, with the dev data."
    assert "no other versions" in capsys.readouterr().out


def test_shortcuts_come_and_go(menu, root, tmp_path, monkeypatch):
    def write(root, path):          # Windows would write into its own format
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(menu.entry(menu.SHORTCUT, "icon", root=root), encoding="utf-8")
    if sys.platform == "win32":
        monkeypatch.setattr(menu, "write_shortcut", write)
    (_, start), (_, here) = menu.shortcut_places(root)
    _press(menu, monkeypatch, "s1200")
    menu.menu(root)
    assert start.is_relative_to(tmp_path / "home") and menu.is_shortcut(start) and menu.is_shortcut(here)
    assert here.stem == "Audiothecary (dev)"
    here.write_text("of somebody else", encoding="utf-8")
    _press(menu, monkeypatch, "s1200")
    menu.menu(root)
    assert not start.exists() and here.read_text(encoding="utf-8") == "of somebody else"
