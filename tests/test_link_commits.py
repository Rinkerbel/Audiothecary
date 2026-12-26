"""The links to commits in CHANGELOG.md."""

import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _tool():
    spec = importlib.util.spec_from_file_location("link_commits", ROOT / "tools" / "link_commits.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(folder, *words):
    return subprocess.run(["git", "-c", "user.name=A", "-c", "user.email=a@example.com", "-c", "core.autocrlf=false",
                           *words], cwd=folder, check=True, capture_output=True, encoding="utf-8").stdout.strip()


def test_points_of_the_newest_version_get_the_commit_that_wrote_them(tmp_path):
    tool, path = _tool(), tmp_path / "CHANGELOG.md"
    _git(tmp_path, "init", "-q")

    def commit(text):
        path.write_text(text, encoding="utf-8", newline="\n")
        _git(tmp_path, "add", ".")
        _git(tmp_path, "commit", "-q", "-m", "x")
        return _git(tmp_path, "rev-parse", "HEAD")[:7]

    old = "\n## 1\n\n- Old\n"
    first = commit("# Changes\n\n## 2\n\n### 🐛 Fixes\n\n- One\n  goes on\n" + old)
    second = commit("# Changes\n\n## 2\n\n### 🐛 Fixes\n\n- One\n  goes on\n- Two\n" + old)
    path.write_text(path.read_text(encoding="utf-8").replace("- Two\n", "- Two\n- Not in a commit\n"),
                    encoding="utf-8", newline="\n")

    assert tool.link(tmp_path) == 2
    assert path.read_text(encoding="utf-8") == (
        "# Changes\n\n## 2\n\n### 🐛 Fixes\n\n"
        f"- One\n  goes on\n  ([`{first}`]({tool.COMMITS}{first}))\n"
        f"- Two\n  ([`{second}`]({tool.COMMITS}{second}))\n"
        "- Not in a commit\n" + old)
    assert tool.link(tmp_path) == 0
