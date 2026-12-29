# Audiothecary

A small personal app for Windows and Linux. [README.md](README.md) says what it does, [CONTRIBUTING.md](CONTRIBUTING.md)
how to test and build it, and the top of `.github/workflows/release.yml` how to release it.

## How to work here

- Run only the tests around what changed, however large the change is, also before it goes on main. The full set only runs
  before a release: `python -m pytest -q -n auto`.
- Test with made-up books only, a few minutes long, and never against real sites.
- Originals are never changed, unless **Save to** is **Replace the originals**. Then converting replaces them, and
  **Update files** writes into them. Otherwise, **Update files** only does that if the user picks it in the question about
  books that are not converted.
- A comment says why something is the way it is, for somebody who only sees the code. Not how it came to be.
- Plain words in the app and in all texts, no emoji, except in the headings of CHANGELOG.md.
- What changed for the user goes into CHANGELOG.md, under the newest version that is not released yet: `### ⭐ Highlights`
  for the few things that most people will notice, `### ✨ New features`, `### 🔧 Smaller changes` or `### 🐛 Fixes`. Each
  change is there once. `python tools/link_commits.py` adds the links to the commits, on main with the next change.

## What goes where

- `app.py` only starts the app. `tests` has the tests, `tools` small scripts, `sources` the lookup sources.
- `converter/audio`: everything with sound. `engine.py` converts, checks and has the version.
- `converter/books`: tags, edits, the list and the settings, without windows.
- `converter/online`: the lookup. `converter/window`: everything that you see.
- `packaging`: the Windows installer and the packages for Linux.
- `ffmpeg` builds the bundled ffmpeg, which goes into `bin` and is not in git.
