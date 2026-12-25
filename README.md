# Audiothecary

*The audiobook apothecary*

Audiothecary converts audiobooks to Opus or AAC and keeps their tags, chapters and cover. It also helps you put those in order first. It runs on Windows and Linux.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/library-dark.png">
  <img src="docs/library-light.png" alt="The main window, with books in groups by series">
</picture>

- **Convert a whole library.** Books of many files become one. Every new file is compared with its original, and your originals stay as they are unless you choose to replace them.
- **Complete the tags.** Read them from file names, look them up online, or copy them from another file. **Check books…** finds what is missing or does not fit.
- **Put chapters in the right place.** Listen, see the pauses and read along. The app can also find chapters by listening for the reader to say "Chapter 5", on your own computer or online.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/chapters-dark.png">
  <img src="docs/chapters-light.png" alt="The chapter editor, with the pauses and the words around the start of a chapter">
</picture>

## Get started

1. Download the app from the [releases](../../releases). On Windows it is one file, with nothing to install.
2. Drop your books on the window.
3. Press **Convert all**. The new files go into a folder `Converted` inside the one that you dropped, unless you choose another place.

At 32 kbps, the usual setting, an hour of audio takes about 15 MB.

## Learn more

The [wiki](../../wiki) explains everything. Good places to begin:

- [Getting started](../../wiki/Getting-started)
- [Many books at once](../../wiki/Many-books-at-once), for a new series
- [Editing chapters](../../wiki/Editing-chapters)
- [Lookup sources](../../wiki/Lookup-sources), because the app comes without sites for the online lookup
- [Players and their tags](../../wiki/Players-and-their-tags), such as Audiobookshelf and Voice

What is new is in [CHANGELOG.md](CHANGELOG.md). To run the app from the code or build it, see [BUILDING.md](BUILDING.md). To add a site to the lookup, see [sources](sources/README.md).

## Thanks to

- [ABChapterize](https://github.com/Inguiotar/ABChapterize), for many of the ideas behind finding chapters by listening
- [whisper.cpp](https://github.com/ggml-org/whisper.cpp) and [Silero VAD](https://github.com/snakers4/silero-vad), which make that possible on your own computer
- [Voice](https://github.com/PaulWoitaschek/Voice), the audiobook player that this app began for
- the providers of the book data in [sources](sources)

## How AI was used

The code, tests and texts of this app were written with Claude, an AI model by Anthropic. I decide what the app does and how it should work, and I try it out myself.

The app itself does not need AI. Only finding chapters by listening and asking a model for chapter names use it, and only when you start them. Listening can run entirely on your own computer.

## License

Audiothecary is free software under the [GNU General Public License](LICENSE), version 3 or later. You may use, change and share it. If you share a changed version, share its code under the same license. The parts that come with the app have [their own licenses](licenses/README.md).
