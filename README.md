<h1><img src="docs/header.png" alt="Audiothecary, the audiobook apothecary"></h1>

Audiothecary converts audiobooks to small files, and puts their tags, covers and chapters in order. It runs on Windows and Linux, and it is free.

**[Download](../../releases/latest)** · **[Wiki](../../wiki)** · **[What is new](CHANGELOG.md)**

![Short moving pictures of the app: a cover is found, a chapter snaps to a pause, typing errors are fixed and books get smaller](docs/words.webp)

## What it does

| | |
|---|---|
| **Convert** | Makes one Opus or AAC file of every book, also of a book in many files. An hour takes about 15 MB. |
| **Complete the tags** | Reads them from the names of files and from other files next to a book, or looks them up online. |
| **Fix the chapters** | Shows the pauses and the words of the reader, so that every chapter starts in the right place. |
| **Find the chapters** | Listens for the reader to say "Chapter 5", on your own computer or online. |
| **Do a whole series** | Looks up, joins and checks many books in one go. |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/library-dark.png">
  <img src="docs/library-light.png" alt="The main window, with books in groups by series">
</picture>

Your originals stay as they are, unless you choose to replace them or to write new tags into them. Every new file is compared with its original.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/chapters-dark.png">
  <img src="docs/chapters-light.png" alt="The chapter editor, with the pauses and the words around the start of a chapter">
</picture>

## Get started

1. **[Download the app](../../releases/latest)** for Windows or Linux. It is one file, with nothing to install.
2. **Drop your books** on the window.
3. **Press Convert all.** The new files go into the folder `Audiothecary` in your documents, by author and series, unless you
   choose another place.

### On Linux

The app needs a system that is about as new as Ubuntu 24.04 (glibc 2.38).

1. Put the file `audiothecary` in a folder of its own, such as `~/Apps/Audiothecary`. The app keeps your list and settings beside
   it, in the folder `audiothecary-data`.
2. Make it executable, in the properties of the file or with `chmod +x ~/Apps/Audiothecary/audiothecary`.
3. Start it. With Wayland, it then adds itself to the menu of your desktop.

To move the app, move both the file and the folder `audiothecary-data`, and start it once from the new place. That also corrects
the menu. To update it, replace the file. To remove it, delete the folder, and for the menu also
`~/.local/share/applications/audiothecary.desktop` and `~/.local/share/icons/hicolor/256x256/apps/audiothecary.png`.

## Learn more

| I want to | Read |
|---|---|
| Convert my first books | [Getting started](../../wiki/Getting-started) |
| Look up tags online | [Lookup sources](../../wiki/Lookup-sources). The app comes with five, and you can add others. |
| Add a new series | [Many books at once](../../wiki/Many-books-at-once) |
| Put chapters in the right place | [Editing chapters](../../wiki/Editing-chapters) |
| Know what my player shows | [Players and their tags](../../wiki/Players-and-their-tags), such as Audiobookshelf and Voice |
| Report a bug, help, or build it myself | [CONTRIBUTING.md](CONTRIBUTING.md) |
| Add a site to the lookup | [How to write a source](sources/README.md) |

## How AI was used

The code, tests and texts of this app were written with Claude, an AI model by Anthropic. I decide what the app does and how it should work, and I try it out myself.

The app itself does not need AI. Only finding chapters by listening and asking a model for chapter titles use it, and only when you start them. Listening can run entirely on your own computer.

## Thanks to

- [ABChapterize](https://github.com/Inguiotar/ABChapterize), for many of the ideas behind finding chapters by listening
- [whisper.cpp](https://github.com/ggml-org/whisper.cpp) and [Silero VAD](https://github.com/snakers4/silero-vad), which make that possible on your own computer
- [Voice](https://github.com/PaulWoitaschek/Voice), the audiobook player that this app began for
- the providers of the book data in [sources](sources)
- the volunteers of [LibriVox](https://librivox.org), whose recordings are the books in the pictures

## License

Audiothecary is free software under the [GNU General Public License](LICENSE), version 3 or later. You may use, change and share it. If you share a changed version, share its code under the same license. The parts that come with the app have [their own licenses](licenses/README.md).
