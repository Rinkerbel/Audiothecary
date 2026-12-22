# Voice Audiobook Converter

Converts audiobooks to Opus for the Voice player and keeps the tags, chapters and cover.

## Start it

You need Python 3.10 or newer and ffmpeg (7.1 or newer for every option).

- **Windows:** double-click `Start on Windows.bat`. If ffmpeg is missing, run
  `winget install Gyan.FFmpeg` in PowerShell first.
- **Linux:** run `./start-linux.sh`. If ffmpeg is missing, install it with your package manager.

The first start downloads two Python packages into a `.venv` folder next to the app. To remove the
app, delete its folder. Unzip it somewhere you can write to, such as Documents.

## Use it

1. Drop files or folders on the window. Every file becomes one book.
2. Check the output folder. It starts as `Converted` inside the folder you dropped.
3. Change **Opus settings** if you want to. The default is 32 kbps in an `.m4b` file.
4. For a phone test, tick **Only convert the first 3 minutes**.
5. Press **Start converting**.

The originals are only read, never changed. Every finished book is compared with its original (tags,
cover, chapters and length), and one that does not match is reported as failed and not kept.

## Good to know

- Folders called `Converted` are skipped when you drop a folder.
- An MP3 book split into many files becomes many books. Joining them is not supported.
- fre:ac's Voice/Music mode is a hint that ffmpeg does not offer. "Speech" is a different, stronger
  setting. "Audio" matches what fre:ac does otherwise.

## Tests

`pip install pytest`, then `python -m pytest`.
