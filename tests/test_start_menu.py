"""The menu that starts the app from the code. The repositories are made up, and no app is started."""

import contextlib
import importlib.util
import io
import json
import os
import re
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
    module.really_ask = module.pulls_on_github
    module.known = []
    monkeypatch.setattr(module, "pulls_on_github", lambda root: list(module.known))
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


def _text(cell):
    return "".join(text for text, *_ in [(part,) if isinstance(part, str) else part
                                         for part in (cell if isinstance(cell, list) else [cell])])


def _ask(module, root):
    """Like the menu when it is opened."""
    module.on_the_net.clear()
    module.ask_once(root)


def _press(module, monkeypatch, keys):
    left = list(keys)
    monkeypatch.setattr(module, "key", lambda: left.pop(0))
    return left


def _pull(number, branch, commit="", merged=None, login="writer", foreign=False):
    return {"number": number, "title": f"Pull {number}", "user": {"login": login}, "merged_at": merged,
            "state": "closed" if merged else "open", "head": {
                "ref": branch, "sha": commit, "user": {"login": login},
                "repo": {"full_name": "other/app" if foreign else "own/app"}},
            "base": {"repo": {"full_name": "own/app"}}}


def test_every_value_is_at_the_same_place(menu, monkeypatch):
    rows = [("a", {"Branch": "a", "Commit": "1234567", "None": "", "Date": "now"}, "Text"),
            ("b", {"Branch": "a-longer-name-日本", "Commit": "", "None": "", "Date": ("then", menu.GOOD)}, "")]
    table = menu.Table(rows)
    first, second = table.lines(0), table.lines(1)
    assert table.above.index("Date") == first[0].index("now") == second[0].index("then") + 2        # those two are wide
    assert "None" not in table.above and first[1] == "Text" and len(second) == 1
    monkeypatch.setenv("COLUMNS", "45")
    table = menu.Table([("a", {"Branch": "b" * 60, "Commit": "1234567", "Date": "2026-12-28 21:35"}, "word " * 30)])
    first = table.lines(0, chosen=True)
    assert "…" in first[0] and "1234567" in first[0] and {len(line) for line in first} == {45 - 6}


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
    menu.on_the_net["pulls"] = [_pull(3, "asked", _commit(root, "Asked"), "2026"), _pull(4, "alone", foreign=True)]
    _git(root, "checkout", "-q", "work")
    _commit(root, "Ahead")
    (root / "app.py").write_text("changed", encoding="utf-8")
    (root / menu.WHERE).write_text("", encoding="utf-8")       # that one belongs to the menu
    _git(root, "fetch", "-q", "--prune")

    rows = menu.local(root)
    found = {version: {name: _text(cell) for name, cell in cells.items()} for version, cells, _ in rows}
    assert rows[0][0] == "local work" and rows[0][2] == "Ahead"
    names = "GitHub", "Changes", "PR", "Ahead", "Behind", "Lines", "Merge", "Open in"
    assert {version: tuple(cells[name] for name in names) for version, cells in found.items()} == {
        "local work": ("1 ahead", "1 file", "", "1", "1", "+1 -1", "conflicts", "this folder"),
        "local main": ("1 behind", "", "", "", "", "", "", ""),
        "local gone": ("deleted", "", "", "", "", "", "merged", ""),
        "local asked": ("deleted", "", "#3", "", "", "", "merged", ""),
        "local alone": ("only local", "", "", "", "", "", "merged", "")}


def test_the_branch_that_is_checked_out_runs_where_it_is(menu, root, monkeypatch):
    (root / "app.py").write_text("changed", encoding="utf-8")
    _press(menu, monkeypatch, "511")
    code, told = menu.menu(root)
    assert code == root and "with changes" in told["AUDIOTHECARY_NEWEST"] and told["AUDIOTHECARY_FRESH"]
    _press(menu, monkeypatch, "521")
    code, told = menu.menu(root)
    assert code == root / ".branches" / "local work" / "code" and (code / "app.py").read_text(encoding="utf-8") == "First"
    assert _git(root, "branch", "--show-current") == "main"
    assert (root / "app.py").read_text(encoding="utf-8") == "changed"


def test_pull_requests_say_who_made_them(menu, root, tmp_path):
    there = tmp_path / "there"
    for number in (7, 8, 9):
        _git(there, "update-ref", f"refs/pull/{number}/head", "main")
    menu.known = [_pull(7, "work"), _pull(8, "main", login="stranger", foreign=True)]
    _ask(menu, root)
    rows = {version: cells for version, cells, _ in menu.pulls(root)}
    assert set(rows) == {"pull request 7", "pull request 8"}
    assert rows["pull request 8"]["PR"][:2] == ("#8", menu.OPEN)
    assert rows["pull request 8"]["Author"] == ("stranger", menu.CAREFUL)
    assert rows["pull request 8"]["Branch"][0] == "stranger:main" and rows["pull request 7"]["Branch"][0] == "work"
    menu.known.pop()
    _ask(menu, root)
    assert [version for version, *_ in menu.pulls(root)] == ["pull request 7"]


def test_zero_goes_back_and_leaves_nothing(menu, root, monkeypatch):
    left = _press(menu, monkeypatch, "52vvv0")
    assert menu.menu(root) is None and not left
    assert [path.name for path in (root / ".branches").iterdir()] == [menu.SEEN]


def test_deleting_temp_data_keeps_the_shared_models(menu, root, tmp_path, monkeypatch):
    real = tmp_path / "real"
    (real / "speech").mkdir(parents=True)
    (real / "speech" / "model").write_text("large", encoding="utf-8")
    (root / menu.WHERE).write_text(str(real), encoding="utf-8")
    _press(menu, monkeypatch, "521")
    data = Path(menu.menu(root)[1]["AUDIOTHECARY_DATA"])
    assert (data / "speech" / "model").read_text(encoding="utf-8") == "large"
    _press(menu, monkeypatch, "d11v0")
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
    _press(menu, monkeypatch, "13")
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
    _press(menu, monkeypatch, "s12v0")
    menu.menu(root)
    assert start.is_relative_to(tmp_path / "home") and menu.is_shortcut(start) and menu.is_shortcut(here)
    assert here.stem == "Audiothecary (dev)"
    here.write_text("of somebody else", encoding="utf-8")
    _press(menu, monkeypatch, "s12v0")
    menu.menu(root)
    assert not start.exists() and here.read_text(encoding="utf-8") == "of somebody else"


def test_the_last_start_can_be_repeated(menu, root, tmp_path, monkeypatch):
    _press(menu, monkeypatch, "0")
    assert menu.menu(root) is None and menu.last_starts(root) == []
    _press(menu, monkeypatch, "521")
    first = menu.menu(root)
    (Path(first[1]["AUDIOTHECARY_DATA"]) / "settings.ini").write_text("", encoding="utf-8")
    left = _press(menu, monkeypatch, [menu.ENTER, "v", "l", "1"])       # on top, and it asks about the temp data
    assert menu.menu(root) == first and not left
    menu.known = [_pull(7, "work")]
    _git(tmp_path / "there", "update-ref", "refs/pull/7/head", "main")
    _press(menu, monkeypatch, "413")
    assert menu.menu(root)[1]["AUDIOTHECARY_NEWEST"].startswith("pull request #7 ")
    _git(root, "update-ref", "-d", "refs/start-menu/pulls/7")
    _git(tmp_path / "there", "update-ref", "-d", "refs/pull/7/head")
    _press(menu, monkeypatch, "l0")
    assert menu.menu(root) is None                      # it is gone, and that is no reason to stop


def test_new_commits_and_the_list_of_all(menu, root, tmp_path, monkeypatch, capsys):
    assert menu.new_commits(root) == set()
    _press(menu, monkeypatch, "13")
    code, _ = menu.menu(root)
    commits = [_commit(tmp_path / "there", f"Number {number}") for number in range(30)]
    _git(root, "fetch", "-q")
    assert menu.new_commits(root) == set(commits)
    opened = []
    monkeypatch.setattr(menu, "name_on_github", lambda root: "own/app")
    monkeypatch.setattr(menu.webbrowser, "open", lambda address: opened.append(address) or True)
    capsys.readouterr()
    _press(menu, monkeypatch, ["c", menu.UP, menu.DOWN, menu.DOWN, "o", menu.END, menu.ENTER, "v", "0"])
    menu.menu(root)
    page = "https://github.com/own/app/commit/"
    assert opened == [page + commits[-3], page + _git(code, "rev-parse", "HEAD")]
    said = capsys.readouterr().out
    assert "30 new commits" in said and "3 of 31" in said and "31 of 31" in said
    _press(menu, monkeypatch, "1cvv0")                  # also from the question about the data of the newest version
    menu.menu(root)
    said = capsys.readouterr().out
    assert "Commits    30 new\n" in said and "1 of 31" in said
    left = _press(menu, monkeypatch, ["2", "v", "0"])
    menu.menu(root)
    assert not left


def test_whether_a_branch_can_go_into_main(menu, root, tmp_path):
    there = tmp_path / "there"
    _git(there, "checkout", "-q", "work")
    (there / "more.txt").write_text("one\ntwo\n", encoding="utf-8")
    _git(there, "add", ".")
    _git(there, "commit", "-q", "-m", "More")
    _git(root, "fetch", "-q")
    [(_, cells, _)] = menu.branches(root)
    assert [_text(cells[name]) for name in ("Ahead", "Behind", "Lines", "Merge")] == ["1", "", "+2 -0", "clean"]


def test_links_are_only_for_what_is_on_github(menu, root, monkeypatch):
    _git(root, "remote", "set-url", "origin", "git@github.com:own/app.git")
    assert menu.link(root, "tree", "a/b c") == "https://github.com/own/app/tree/a/b%20c"
    _git(root, "checkout", "-q", "-b", "alone")
    _commit(root, "Only here")
    rows = {version: cells for version, cells, _ in menu.local(root)}
    assert not rows["local alone"]["Branch"][2] and len(rows["local alone"]["Commit"]) == 2
    assert rows["local main"]["Branch"][2].endswith("/tree/main") and "/commit/" in rows["local main"]["Commit"][2]
    monkeypatch.setattr(menu, "has_colors", lambda: True)
    assert menu.paint("main", "", "https://a.b") == "\033]8;;https://a.b\033\\main\033]8;;\033\\"


def test_every_way_through_a_list(menu, monkeypatch):
    monkeypatch.setenv("LINES", "60")
    rows = [(str(number), {"Branch": str(number)}, "Text") for number in range(20)]
    up, down, enter = [menu.UP], [menu.DOWN], [menu.ENTER]
    for keys, chosen in (("nn1", 18), ("nb3", 2), ("nnv", None), ("0nv", None), ("b2", 1), (enter, 0),
                         (up + enter, 0), (down * 9 + ["2"], 10),
                         (["n"] + up + enter, 8), ([menu.END] + down + enter, 19), ("nn32", 19), ("nnn1", 18),
                         ([menu.RIGHT, menu.RIGHT, menu.LEFT, "3"], 11)):
        left = _press(menu, monkeypatch, keys)
        assert menu.pick("Many", rows) == chosen and not left
    _press(menu, monkeypatch, enter + ["v"])
    assert menu.pick("None", []) is None


def test_a_page_in_the_middle_fits_in_the_window(menu, monkeypatch):
    monkeypatch.setenv("COLUMNS", "120")
    screens = []
    monkeypatch.setattr(menu, "draw", screens.append)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(menu, "has_colors", lambda: False)
    rows = [(str(number), {"Branch": str(number)}, "Text") for number in range(300)]
    plain = [(version, cells, "") for version, cells, _ in rows]
    for high in range(24, 41):
        monkeypatch.setenv("LINES", str(high))
        for given in ({"rows": rows}, {"rows": plain, "apart": False, "numbers": False, "below": lambda place: "word " * 200}):
            _press(menu, monkeypatch, ["n", menu.END, "b", "v"])
            menu.pick("Many", pages=["address"] * 300, **given)
            assert len(screens[-1]) == high
            # The keys stay where they are on every page and in every list.
            assert all(screen[-1] == "  V Back   B Previous   N Next   O Open on GitHub " for screen in screens)


def test_the_highlight_keeps_the_colors_and_fits_the_theme(menu, monkeypatch):
    monkeypatch.setattr(menu, "has_colors", lambda: True)
    table = menu.Table([("a", {"Branch": ("main", menu.NAMES), "Merge": ("clean", menu.GOOD)}, "")])
    assert "\033[1;36;7mmain" in table.lines(0, chosen=True)[0]
    for answer, behind in (("]11;rgb:0c0c/0c0c/0c0c\033\\", "48;2;51;51;51"), ("]11;rgb:ff/ff/ff\x07", "48;2;214;214;214")):
        assert menu.is_whole(answer) and not menu.is_whole(answer[:-1])
        menu.hear_background(answer)
        line = table.lines(0, chosen=True)[0]
        assert f"\033[1;36;{behind}mmain" in line and f"\033[32;{behind}mclean" in line
        assert behind not in table.lines(0)[0]
    assert menu.is_whole("[A") and menu.is_whole("[5~") and menu.is_whole("OB") and not menu.is_whole("[5")


def test_the_order_of_the_data(menu, root, monkeypatch, capsys):
    """Real data is the last one, so that a wrong key does the least harm."""
    for key, name in zip("1234", ("temp data", "temp data no persistent data", "dev data", "real data"), strict=True):
        _press(menu, monkeypatch, ["5", "1", key, "1"])
        told = menu.menu(root)[1]
        assert menu.last_starts(root)[0]["data"] == name
        assert (Path(told["AUDIOTHECARY_DATA"]) / "speech").exists() == (key != "2")
        assert (told["AUDIOTHECARY_DATA"] == str(menu.real_data(root))) == (key == "4")
    (root / ".branches" / menu.AGAIN).write_text('{"version": "", "data": "1", "when": "2026-12-28 23:00"}', encoding="utf-8")
    assert menu.last_starts(root) == []                # from when the data had numbers


def test_an_answer_of_the_terminal_in_pieces_is_no_key(menu):
    """The 1 in it would start the newest version."""
    for cut in range(12):
        left, waited = list("]11;rgb:0c0c/0c0c/0c0c\033\\1"), []

        def more(seconds, cut=cut, left=left, waited=waited):
            waited.append(seconds)
            # The first sign after Escape comes within a moment, and the others can take longer.
            return bool(left) and seconds >= (0.1 if len(waited) == 1 else 0.5 if len(waited) == cut else 0)
        assert menu.after_escape(lambda left=left: left.pop(0), more).startswith("]11;") and left == ["1"]
    assert menu.after_escape(lambda: "", lambda seconds: False) == ""       # only the key Escape
    left = list("[A1")
    assert menu.after_escape(lambda: left.pop(0), lambda seconds: bool(left)) == "[A" and left == ["1"]


def test_temp_data_of_what_is_finished(menu, root, tmp_path, monkeypatch, capsys):
    there = tmp_path / "there"
    _git(there, "branch", "gone")
    _git(there, "checkout", "-q", "-b", "going")
    _commit(there, "Going on")
    _git(there, "checkout", "-q", "main")
    for name in ("gone", "going"):
        _git(there, "update-ref", f"refs/pull/{7 if name == 'gone' else 8}/head", name)
    menu.known = [_pull(7, "gone"), _pull(8, "going")]
    _ask(menu, root)
    for version in ("gone", "going", "work", "pull request 7", "pull request 8", "tag v1", "local work", "local main", ""):
        menu.temp_data(root, version).mkdir(parents=True)
        (menu.folder_of(root, version) / menu.MARKER).write_text(menu.MARK, encoding="utf-8")
    _git(there, "branch", "-D", "gone")
    menu.known.pop(0)
    menu.on_the_net.clear()
    look = menu.look_for_news(root)
    look.join()
    assert {version: state for version, (state, _) in menu.finished(root).items()} == {
        "gone": "deleted", "work": "merged", "pull request 7": "closed", "local work": "merged"}
    _press(menu, monkeypatch, "df1v0")
    assert menu.menu(root) is None
    assert "2 merged, 1 closed, 1 deleted" in capsys.readouterr().out
    assert {version for version, _ in menu.kept(root)} == {"", "going", "pull request 8", "tag v1", "local main"}
    assert not menu.folder_of(root, "gone").exists() and not menu.finished(root)


def test_only_code_can_be_deleted_too(menu, root, monkeypatch):
    """But not what somebody changed in it."""
    _press(menu, monkeypatch, "511")
    code, _ = menu.menu(root)
    _press(menu, monkeypatch, "521")
    code, _ = menu.menu(root)
    menu.clear(root, menu.temp_data(root, "local work"))
    (code / "app.py").write_text("Changed", encoding="utf-8")
    _press(menu, monkeypatch, ["d", "f", menu.ENTER, "1", "v", "0"])        # work has nothing that is not in main
    menu.menu(root)
    assert (code / "app.py").exists()
    _git(code, "checkout", "-q", "app.py")
    _press(menu, monkeypatch, "df1v0")
    menu.menu(root)
    assert not code.parent.exists() and [version for version, _ in menu.kept(root)] == ["local main"]


def test_dev_data_can_be_wiped_and_copied(menu, root, monkeypatch):
    real, dev = menu.real_data(root), root / ".branches" / menu.DEV
    _press(menu, monkeypatch, "e2v0")
    assert menu.menu(root) is None and not dev.exists()         # there is no real data yet
    for name in ("settings.ini", "library.db-journal", "speech/model", "covers/one.jpg", "backup before work/settings.ini",
                 "app.lock"):
        (real / name).parent.mkdir(parents=True, exist_ok=True)
        (real / name).write_text("real", encoding="utf-8")
    with menu.closing(menu.sqlite3.connect(real / "library.db")) as base:
        base.execute("create table books (title)")
        base.execute("insert into books values ('One')")
        base.commit()

    def files(folder):
        return {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}
    before = files(real)
    _press(menu, monkeypatch, "e2v0")
    menu.menu(root)
    assert files(dev) == {"settings.ini", "library.db", "covers/one.jpg"}
    with menu.closing(menu.sqlite3.connect(dev / "library.db")) as base:
        assert base.execute("select title from books").fetchall() == [("One",)]
    (dev / "settings.ini").write_text("dev", encoding="utf-8")
    _press(menu, monkeypatch, "e2vv0")                  # 0 at the question keeps it
    menu.menu(root)
    assert (dev / "settings.ini").read_text(encoding="utf-8") == "dev"
    menu.share_models(root, dev)
    _press(menu, monkeypatch, "e21v0")
    menu.menu(root)
    assert (dev / "settings.ini").read_text(encoding="utf-8") == "real"
    menu.share_models(root, dev)
    _press(menu, monkeypatch, "e11v0")
    menu.menu(root)
    assert not dev.exists() and files(real) == before


def test_the_mouse_gives_what_is_under_it(menu, monkeypatch, capsys):
    """A click is the key or the row there, also if a long line takes two lines of the window or the first ones do not fit."""
    monkeypatch.setattr(menu.shutil, "get_terminal_size", lambda *_: os.terminal_size((40, 10)))
    monkeypatch.setattr(menu, "double_click", lambda: 0.6)
    monkeypatch.setattr(menu.time, "monotonic", lambda: 100)
    controls = menu.controls([("v", "Back", True), ("b", "Previous", False), ("n", "Next", True)])
    lines = ["x" * 50, menu.Line("a row", (0, 40, 7)), *controls]
    menu.clear_screen()
    menu.draw(lines)
    for clicked, now, counts in ((99.9, 100.1, False), (99.9, 100.45, False), (99.9, 100.55, True), (90, 100.1, False),
                                 (90, 100.3, True), (100.3, 100.4, True)):         # the last one is twice on this screen
        menu.mouse["clicked"] = clicked
        monkeypatch.setattr(menu.time, "monotonic", lambda now=now: now)
        assert (menu.moused(3, 2, True, 0) == 7) == counts, (clicked, now)
    places = [controls[0].index(text) for text in ("Back", "Previous", "Next")]
    assert menu.moused(3, 2, True, 0) == 7 and menu.moused(3, 1, True, 0) is None
    assert [menu.moused(x, 3, True, 0) for x in places] == ["v", None, "n"]
    menu.draw([""] * 6 + lines)
    assert menu.moused(3, 8, True, 0) == 7

    assert menu.mouse_of_linux("[<35;4;9M") == menu.Over(7) and menu.mouse_of_linux("[<35;5;9M") is None
    assert menu.mouse_of_linux("[<0;4;9M") == 7 and menu.mouse_of_linux("[<0;4;9m") is None
    assert menu.mouse_of_linux("[<16;4;9M") is None         # with Ctrl, the terminal opens the link
    assert menu.mouse_of_linux("[<64;4;9M") == menu.UP and menu.mouse_of_linux("[<65;4;9M") == menu.DOWN
    back, forward = sorted(menu.SIDES)
    assert menu.mouse_of_linux(f"[<{back};4;9M") == "v" and menu.mouse_of_linux(f"[<{forward};4;9M") == menu.FORWARD
    assert menu.mouse_of_linux(f"[<{back};4;9m") is None
    assert not menu.is_whole("[M 1") and menu.is_whole("[M 1!") and menu.mouse_of_linux("[M 1!") is None


def test_the_mouse_moves_the_highlight(menu, monkeypatch, capsys):
    rows = [(name, {"Branch": name}, "") for name in ("one", "two", "three")]
    for keys, chosen in (([menu.Over(2), menu.ENTER], 2), ([menu.Over(1), menu.Over(None), menu.ENTER], 1),
                         ([menu.Over("v"), menu.DOWN, menu.ENTER], 1), ([1], 1), (["v"], None)):
        monkeypatch.setattr(menu, "key", lambda keys=keys: keys.pop(0))
        assert menu.pick("Branches", rows) == chosen


def test_the_arrows_work_in_the_small_menus(menu, monkeypatch, capsys):
    """Enter alone does nothing where something gets lost."""
    down, enter, choices = menu.DOWN, menu.ENTER, [("1", "One"), ("2", "Two"), ("c", "Three")]
    for keys, place, chosen in (([enter], 0, "1"), ([down, enter], 0, "2"), ([down] * 5 + [menu.UP, enter], 0, "2"),
                                ([menu.Over("c"), menu.Over(None), enter], 0, "c"), ([enter, enter, "v"], None, None),
                                ([enter, down, enter], None, "1"), ([menu.LEFT, "x", "2"], 0, "2")):
        monkeypatch.setattr(menu, "key", lambda keys=keys: keys.pop(0))
        assert menu.choose("Data", choices, place=place) == chosen
    place = [0]
    _press(menu, monkeypatch, "c")
    menu.choose("First", choices, place=place)
    assert place == [2]


def test_forward_only_opens_what_was_left(menu, root, tmp_path, monkeypatch, capsys):
    """Wherever the highlight is."""
    opened = []
    for name in ("show_commits", "shortcuts"):
        monkeypatch.setattr(menu, name, lambda root, name=name: opened.append(name))
    left = _press(menu, monkeypatch, [menu.FORWARD, "c", menu.HOME, menu.FORWARD, "s", menu.Over("1"), menu.FORWARD, "0"])
    assert menu.menu(root) is None and not left
    assert opened == ["show_commits", "show_commits", "shortcuts", "shortcuts"]
    # In a list, it goes back to the question about the data of the same version, and there it does nothing.
    asked, really = [], menu.data_for
    monkeypatch.setattr(menu, "data_for", lambda root, version, again="": asked.append(version) or really(root, version, again))
    left = _press(menu, monkeypatch, ["5", menu.FORWARD, "2", menu.FORWARD, "v", menu.HOME, menu.FORWARD, "v", "v", "0"])
    assert menu.menu(root) is None and not left and asked == ["local work", "local work"]


def test_the_limit_of_github(menu, root, monkeypatch):
    """One question is enough for all lists, and without an answer, the last one is there."""
    asked, now = [], [1_800_000_000]
    monkeypatch.setattr(menu, "name_on_github", lambda root: "own/app")
    monkeypatch.setattr(menu.time, "time", lambda: now[0])
    one, many = [_pull(1, "one")], [_pull(number, "more") for number in range(200, 100, -1)]
    answers = [one, ({"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(now[0] + 1000)}, 403), many,
               [many[0], *one], ({"Retry-After": "30"}, 429), ({}, 500)]

    def ask(address, timeout):
        asked.append(address)
        if isinstance(answer := answers.pop(0), list):
            return io.StringIO(json.dumps(answer))
        raise menu.urllib.error.HTTPError(address, answer[1], "No", answer[0], None)
    monkeypatch.setattr(menu.urllib.request, "urlopen", ask)
    for seconds, count, known, late in ((0, 1, one, False), (100, 2, one, True), (900, 2, one, True),
                                        (1100, 4, many + one, False), (1200, 5, many + one, True),
                                        (1220, 5, many + one, True), (1240, 6, many + one, True)):
        now[0] = 1_800_000_000 + seconds
        menu.on_the_net.clear()
        assert [pull["number"] for pull in menu.really_ask(root)] == [pull["number"] for pull in known], seconds
        assert len(asked) == count and ("late" in menu.on_the_net) == late, seconds
    (root / ".branches" / menu.ANSWERS).unlink()
    answers.append(({}, 403))
    with pytest.raises(OSError, match="limit"):
        menu.really_ask(root)                           # there is no answer from before


def test_all_lists_ask_github_only_once(menu, root, monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(menu, "pulls_on_github", lambda root: asked.append("pulls") or [])
    really = menu.fetch
    monkeypatch.setattr(menu, "fetch", lambda *words: asked.append("git") or really(*words))
    left = _press(menu, monkeypatch, "2v3v4v5v2v0")
    assert menu.menu(root) is None and not left and asked == ["pulls", "git"]
    _press(menu, monkeypatch, "4v0")
    menu.menu(root)
    assert asked == ["pulls", "git"] * 2                # it is opened again

    def fail(root):
        menu.on_the_net["late"] = "It is late."
        raise OSError("limit")
    monkeypatch.setattr(menu, "pulls_on_github", fail)
    capsys.readouterr()
    _press(menu, monkeypatch, "2v4v5v0")
    menu.menu(root)
    assert capsys.readouterr().out.count("It is late.") == 3


def _look(module, root, monkeypatch, keys="2v0"):
    """Opens the menu, lets it ask GitHub, and closes it. Gives what it said was new."""
    _press(module, monkeypatch, keys)
    module.menu(root)
    return {name: text for name, text in module.notices(root).items() if text and name != "5"}


def test_what_is_new_since_the_menu_was_open(menu, root, tmp_path, monkeypatch, capsys):
    there = tmp_path / "there"

    def change(text):
        commit = _commit(there, text)
        _git(there, "update-ref", "refs/pull/3/head", commit)
        menu.known = [_pull(3, "work", commit)]
    _git(there, "checkout", "-q", "work")
    change("Work")
    assert _look(menu, root, monkeypatch) == {}         # the first time, everything would be new
    _git(there, "checkout", "-q", "-b", "other")
    _commit(there, "Other")
    _git(there, "tag", "v1")
    _git(there, "checkout", "-q", "work")
    change("More work")
    capsys.readouterr()
    new = {"2": "1 new, 1 changed", "3": "1 new", "4": "1 changed"}
    assert _look(menu, root, monkeypatch, "2v3v2v0") == new                 # also after a look at the lists
    said = capsys.readouterr().out
    assert "Branch              1 new, 1 changed" in said and "Pull request        1 changed" in said
    _press(menu, monkeypatch, "212")
    menu.menu(root, again=True)
    assert len(menu.what_is_new(root, "")) == 1 and menu.notices(root)["3"] == "1 new"      # not what was started
    change("Even more work")
    menu.on_the_net.clear()
    _press(menu, monkeypatch, "2v0")                    # like after a refresh
    menu.menu(root, again=True)
    assert "changed" in menu.what_is_new(root, "").values()
    assert _look(menu, root, monkeypatch) == {}         # it was closed, so everything was seen


def test_new_commits_stay_marked_while_the_menu_is_open(menu, root, tmp_path, monkeypatch, capsys):
    _press(menu, monkeypatch, "11")
    menu.menu(root)
    assert _look(menu, root, monkeypatch) == {}
    _commit(tmp_path / "there", "Second")
    assert _look(menu, root, monkeypatch) == {"1": "1 new commit"}
    _press(menu, monkeypatch, "111")
    menu.menu(root, again=True)
    left = _press(menu, monkeypatch, "cv0")
    capsys.readouterr()
    assert menu.menu(root, again=True) is None and not left
    said = capsys.readouterr().out
    assert "1 new commit" not in said and re.search(r"\d\d:\d\d  new ", said)         # started, but still marked in the list
    assert _look(menu, root, monkeypatch) == {} and not menu.new_commits(root, True)
    _commit(tmp_path / "there", "Third")
    assert _look(menu, root, monkeypatch) == {"1": "1 new commit"}
    assert _look(menu, root, monkeypatch) == {}         # seen, also without a start


def test_a_long_line_does_not_move_the_screen(menu, monkeypatch):
    monkeypatch.setattr(menu.shutil, "get_terminal_size", lambda *_: os.terminal_size((40, 20)))
    monkeypatch.setattr(menu.sys, "stdout", type("Screen", (), {"isatty": lambda self: True})())
    lines = menu.at_the_bottom(["", "x" * 90, "Text"], ["Keys"])
    assert len(lines) + 2 == 20 and lines[-1] == "Keys"


def test_how_long_ago_github_answered(menu, root, monkeypatch, capsys):
    assert menu.updated(root) == ""
    _look(menu, root, monkeypatch)
    assert "Refresh from GitHub  just now" in capsys.readouterr().out
    now = (root / ".branches" / menu.SEEN).stat().st_mtime
    watch = menu.Watch(root, None)
    for seconds, text in ((59, "just now"), (61, "1 minute ago"), (3599, "59 minutes ago"), (7300, "2 hours ago"),
                          (90000, "1 day ago"), (-5, "just now")):
        monkeypatch.setattr(menu.time, "time", lambda seconds=seconds: now + seconds)
        assert menu.updated(root) == text
        watch.checked -= 2
        assert watch.is_alive() == (text == "just now")             # else the first screen shows the new time


def _open_app(module, monkeypatch, folder, pid=4321):
    """Makes it look as if an app has this data folder open. Gives a set that has to be emptied to close it."""
    (folder / "app.lock").write_text(f"{pid}\npython\n", encoding="utf-8")
    there = {folder}
    for name in ("in_use", "is_locked"):
        monkeypatch.setattr(module, name, lambda data: data in there)
    monkeypatch.setattr(module, "pid_of", lambda data: pid if data in there else None)
    return there


def test_the_last_starts_and_what_is_running(menu, root, monkeypatch, capsys):
    """Those that run are in it too, however old, and the last one is on top."""
    monkeypatch.setenv("COLUMNS", "120")
    now = iter(f"2026-12-29 01:{minute}" for minute in range(10, 60))
    really = menu.time.strftime
    monkeypatch.setattr(menu.time, "strftime", lambda how, *when: really(how, *when) if when else next(now))
    for keys in ("513", "11", "521", "13", "12", "11"):
        _press(menu, monkeypatch, keys)
        menu.menu(root)
    names = [(one["version"], one["data"]) for one in menu.last_starts(root)]
    assert len(names) == len(set(names)) and names[0] == ("", "temp data")
    there = _open_app(menu, monkeypatch, root / ".branches" / menu.DEV)
    capsys.readouterr()
    _press(menu, monkeypatch, "0")
    menu.menu(root)
    said = capsys.readouterr().out
    assert said.index("Last started") < said.index("L  Newest") < said.index("1  Newest")
    [line] = [line for line in said.splitlines() if "running" in line]
    assert "Newest" in line and "Dev data" in line
    assert len(menu.recent(root, 1)) == 2               # the last one, and the one that runs
    there.clear()
    assert len(menu.recent(root, 1)) == 1


def test_a_running_app_can_be_closed(menu, root, monkeypatch, capsys):
    """Only after a question, and by force only after another one."""
    _press(menu, monkeypatch, "11")
    menu.menu(root)
    folder = menu.temp_data(root, "")
    there, asked = _open_app(menu, monkeypatch, folder), []
    monkeypatch.setattr(menu, "wait_for", lambda ready, seconds: ready())
    monkeypatch.setattr(menu, "ask_to_close", lambda pid: asked.append(pid) or True)
    left = _press(menu, monkeypatch, [menu.ENTER, menu.ENTER, "v", "l", "1", menu.ENTER, "v", "0"])
    assert menu.menu(root) is None and not left and asked == [4321]
    assert "Maybe it asks something" in capsys.readouterr().out
    monkeypatch.setattr(menu, "ask_to_close", lambda pid: there.clear() or True)
    left = _press(menu, monkeypatch, "l10")
    assert menu.menu(root) is None and not left and not menu.running(root)


def test_refreshing_asks_github_again(menu, root, tmp_path, monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(menu, "pulls_on_github", lambda root: asked.append(1) or [])
    left = _press(menu, monkeypatch, "2v3vr2v0")
    assert menu.menu(root) is None and not left and len(asked) == 2


def test_the_menu_stays_open(menu, root, monkeypatch, capsys):
    """Also after something went wrong, but not if nobody can press a key."""
    seen, results = [], [("code", {}), menu.Problem("Not there"), menu.Problem("Not there"), ("code", {}), None]

    def fake(root, again=False, said=""):
        seen.append((again, said))
        menu.mouse["used"] = len(seen) < 6
        if isinstance(result := results.pop(0), Exception):
            raise result
        return result
    monkeypatch.setattr(menu, "menu", fake)
    monkeypatch.setattr(menu, "launch", lambda *words: None)
    monkeypatch.setattr(menu, "last_starts", lambda root: [{"version": "", "data": "dev data"}])
    monkeypatch.setattr(menu, "keys_of_linux", contextlib.nullcontext)
    monkeypatch.setattr(menu, "keep_out_of_menu", lambda: None)
    monkeypatch.setattr(menu.sys, "argv", ["start_menu.py"])
    monkeypatch.setattr(menu.sys, "stdin", type("Keys", (), {"isatty": lambda self: True})())
    assert menu.main() == 0
    assert seen == [(False, ""), (True, ""), (True, "Not there"), (True, "Not there"), (True, "")]
    results[:] = [menu.Problem("At once")]
    assert menu.main() == 1                             # before a key, so it would only happen again
    seen.clear()
    results[:] = [menu.NoKeys("Nothing was chosen.")]
    assert menu.main() == 1
