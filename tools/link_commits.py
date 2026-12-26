"""Puts a link to the commit behind every point of the newest version in CHANGELOG.md that has none yet.

A commit cannot contain its own link, so this runs on main later, at the latest before a release. It takes the commit
that last changed the first line of the point.
"""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMITS = "https://github.com/Rinkerbel/Audiothecary/commit/"


def link(root=ROOT):
    """Returns how many links were added."""
    path = root / "CHANGELOG.md"
    with path.open(encoding="utf-8", newline="") as file:
        lines = file.read().splitlines(keepends=True)
    blamed = subprocess.run(["git", "blame", "-s", "--abbrev=40", "--", path.name], cwd=root, check=True,
                            capture_output=True, encoding="utf-8").stdout.splitlines()
    versions = [number for number, line in enumerate(lines) if line.startswith("## ")] + [len(lines)] * 2
    added = 0
    # From the bottom up, so that the numbers of the lines above stay right.
    for start in reversed(range(versions[0], versions[1])):
        if not lines[start].startswith("- "):
            continue
        end = start + 1
        while end < len(lines) and lines[end].startswith("  "):
            end += 1
        commit = blamed[start].split()[0].lstrip("^")[:7]
        # Only zeros: this line is not in a commit yet.
        if COMMITS in "".join(lines[start:end]) or not commit.strip("0"):
            continue
        text = lines[end - 1].rstrip("\r\n")
        newline = lines[end - 1][len(text):] or "\n"
        lines[end - 1] = text + newline
        lines.insert(end, f"  ([`{commit}`]({COMMITS}{commit})){newline}")
        added += 1
    if added:
        with path.open("w", encoding="utf-8", newline="") as file:
            file.write("".join(lines))
    return added


if __name__ == "__main__":
    print(f"{link()} links added")
