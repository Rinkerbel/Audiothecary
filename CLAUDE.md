# Audiothecary

A small personal app for Windows and Linux. [README.md](README.md) says what it does, [BUILDING.md](BUILDING.md) how
to test and build it.

## How to work here

- **GitHub Actions only run for a release tag.** Never start or add them for tests or builds, and never wait for them.
- While working, run only the tests of what changed. The full set runs before a build or a merge:
  `python -m pytest -q -n auto`.
- No builds for trying a change. `Start newest version.bat` starts the newest main, so a change is ready to try when it
  is on main and tested.
- Candidates such as 1.7-rc6, releases and tags only when the maintainer asks. Never a force push on main.
- Test with made-up books only, a few minutes long, and never against real sites.
- Originals are never changed, unless **Save to** is **Replace the originals**. Then converting replaces them, and
  **Update files** writes into them.
- A comment says why something is the way it is, for somebody who only sees the code. Not how it came to be.
- Plain words in the app and in all texts, no emoji. What changed for the user goes into CHANGELOG.md.

## What goes where

- `app.py` only starts the app. `tests` has the tests, `tools` small scripts, `sources` the lookup sources.
- `converter/audio`: everything with sound. `engine.py` converts, checks and has the version.
- `converter/books`: tags, edits, the list and the settings, without windows.
- `converter/online`: the lookup. `converter/window`: everything that you see.
- `ffmpeg` builds the bundled ffmpeg, which goes into `bin` and is not in git.
