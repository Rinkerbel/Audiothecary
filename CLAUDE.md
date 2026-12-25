# Audiothecary

A small personal app for Windows and Linux. [README.md](README.md) says what it does, [BUILDING.md](BUILDING.md) how
to test and build it.

## How to work here

- **GitHub Actions only run for a release tag.** Never start or add them for tests or builds, and never wait for them.
- While working, run only the tests of what changed. The full set runs on Rick's PC at full speed before a build:
  `python -m pytest -q -n auto`, about 1 minute 40.
- No builds for trying a change. Rick starts the newest main with `Start newest version.bat`, so a change is ready to
  try when it is on main and tested.
- A candidate such as 1.7-rc6 only when Rick asks, for something public, built on Rick's PC. Release and tag only with
  Rick's go-ahead.
- Commits on main only show Rick's name, without lines about Claude. Never a force push.
- Test with made-up books only, a few minutes long, and never against real sites.
- Originals are never changed, unless **Save to** is **Replace the originals**. Then converting replaces them, and
  **Update files** writes into them.
- Plain words in the app and in all texts, no emoji. What changed for the user goes into CHANGELOG.md.

## What goes where

- `app.py` only starts the app. `tests` has the tests, `tools` small scripts, `sources` the lookup sources.
- `converter/audio`: everything with sound. `engine.py` converts, checks and has the version.
- `converter/books`: tags, edits, the list and the settings, without windows.
- `converter/online`: the lookup. `converter/window`: everything that you see.
- `ffmpeg` builds the bundled ffmpeg, which goes into `bin` and is not in git.
