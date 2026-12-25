# Building Audiothecary

How to run it from the code, test it and build it. For using the app, see [README.md](README.md).

## After a fresh clone: the bin folder

The app needs its own `ffmpeg` and `ffprobe` in a folder called `bin` next to `app.py`. That folder is
not in Git, so after a fresh clone either copy it from an existing build of the same system, or build it
as described under [The bundled ffmpeg](#the-bundled-ffmpeg). The app does not use another ffmpeg on the
computer, because that lacks some of the Opus options.

## Run from the code

Needs Python 3.10 or newer.

- **Windows:** double-click `Start on Windows.bat`.
- **Linux:** run `./start-linux.sh`. On Debian and Ubuntu, this needs the package `python3-venv`.

The first start downloads PySide6 (the window) and mutagen (tags), about 85 MB, into a `.venv` folder
next to the app.

## Try the newest version

On Windows, `Start newest version.bat` gets the newest `main` from GitHub and starts it, without a build. Its code goes
into the folder `.newest`, so the folder that you work in stays as it is. It uses the `.venv` and `bin` of this folder,
so start `Start on Windows.bat` once before. Without a connection it starts the version it has. The title of the window
says which commit runs.

Its list, edits and settings are in the data folder next to this file. To use those of another copy of the app, write the
path of its data folder into `data-folder.txt`. Before the first start with it, the app copies the most important files
there into `backup before newest`. Only one app at a time can use a data folder.

`Start fresh.bat` starts the same version as if it was just installed: no list, settings, remembered books or speech models.
Its data is in the folder `.fresh`, so your usual data folder is not needed and does not change, and both can be open at the
same time. If there is something from the last time, it asks whether to go on with it or to begin empty again.

The variable `AUDIOTHECARY_DATA` also chooses the data folder, on Windows and on Linux.

## Run the tests

They also need a normal, full ffmpeg on the PATH to make their clips. The bundled one is too small for
that. The converting itself is tested with the bundled one. No real books are used.

Windows:

```powershell
.venv\Scripts\python.exe -m pip install pytest
.venv\Scripts\python.exe -m pytest
```

Linux:

```sh
.venv/bin/python -m pip install pytest
.venv/bin/python -m pytest
```

## Publish a release

GitHub does this. Write what is new under a heading such as `## 1.5` in [CHANGELOG.md](CHANGELOG.md), set
the same `VERSION` in `converter/audio/engine.py`, and push that. Then push a tag:

```sh
git tag v1.5
git push origin v1.5
```

GitHub then builds and tests both apps, which takes about 15 minutes, and publishes them as a release.
Only such a tag starts anything there. Tests and builds to try out run on your own computer, see above.

Before a release, `VERSION` and the name of a build to try out end with `-rc1`, `-rc2` and so on, such as
`1.7-rc1`. Only the commit for the release itself has the plain number, because the tag must match it.

## Build the Windows exe

Start the app from the code once, so that `.venv` exists. Then run `Build Windows exe.bat`. It installs
PyInstaller into `.venv` and makes `dist\Audiothecary.exe`, with Python and `bin` inside.
Close the app first if it runs from that file.

PySide6-Addons plays the sound, and has the small window in which you can show a site that you are a person. The files
in `hooks` make sure that only those parts end up in the exe. The app also starts without PySide6-Addons, but then it
plays nothing, and you save such a page with your browser instead. On Linux, playing needs PulseAudio or PipeWire, and
the packages `libpulse0`, `libva2` and `libva-drm2`, which most systems have.

The lookup sources are not in the app. `python tools/pack_sources.py` puts them in `dist/lookup-sources.zip`. When
you change one, raise its `version`. The app looks at the files on the `main` branch, so everyone who has the
source is asked to update as soon as it is pushed there. A new file also has to be in `sources/index.json`.

## Where things are

- `app.py` only starts the app. The code is in `converter`: `audio` for converting, joining, chapters and
  listening, `books` for tags, edits, the list and the settings, `online` for the lookup, and `window` for all
  windows.
- `sources` must stay where it is, because installed apps look there for newer files. A source imports what it
  needs from `lookup`, which the app also offers under that name.
- `tools` has the scripts for the sources, `ffmpeg` builds the bundled ffmpeg, and `hooks` is for PyInstaller.

## Build the Linux file

This has to be done on Linux, because PyInstaller only builds for the system it runs on. Start the app
from the code once and make sure that `bin` has the Linux `ffmpeg` and `ffprobe`. Then, in this folder:

```sh
.venv/bin/python -m pip install -r requirements-build.txt
.venv/bin/python -m PyInstaller --noconfirm --onefile --windowed \
    --add-data "$PWD/converter/icon.ico:converter" --additional-hooks-dir "$PWD/hooks" \
    --add-data "$PWD/LICENSE:." --add-data "$PWD/licenses:licenses" \
    --add-binary "$PWD/bin/ffmpeg:bin" --add-binary "$PWD/bin/ffprobe:bin" \
    --name audiothecary \
    --workpath build --specpath build --distpath dist app.py
```

The result is `dist/audiothecary`. It needs a Linux that is about as new as the one it was
built on, or newer. A file built on Ubuntu 24.04 needs glibc 2.38 or newer.

## The bundled ffmpeg

It is the official FFmpeg 9.1 source (GitHub tag `n9.1`) with libopus 1.6.1 (GitHub tag `v1.6.1`) built
in. There are three differences from a normal ffmpeg:

- `ffmpeg/libopus-options.patch` changes `libavcodec/libopusenc.c`. It adds the options `-signal` and
  `-bandwidth`, which pass the encoder mode and the bandwidth on to libopus.
- `ffmpeg/long-m4b-files.patch` changes `libavformat/movenc.c`, so that writing a long m4b file does not
  get slower and slower on Windows.
- Only the formats that audiobooks use are enabled, which makes it about 10 MB. It can make Opus and AAC, the latter
  with ffmpeg's own encoder. If your `bin` is older than version 1.7, build it again, because it lacks AAC.

It is licensed under the LGPL 2.1 or later, and so are the patches. That license asks for the source with every binary, so
a release also has the source of FFmpeg and Opus. What else is in the app is in [licenses](licenses/README.md).

`ffmpeg/build.sh` downloads both sources and puts the result in `bin`. FFmpeg's configure script and
makefiles need a Unix shell and tools, which Windows does not have by itself. On Windows, WSL provides
them.

### On Windows, with WSL

1. In PowerShell, install Ubuntu. Restart if it asks for that.

   ```powershell
   wsl --install -d Ubuntu
   ```

2. Open Ubuntu from the Start menu and go to this folder. Drive `C:` is `/mnt/c` there, for example:

   ```sh
   cd /mnt/c/Users/YOUR-NAME/Documents/GitHub/Audiothecary
   ```

3. Follow the steps for Ubuntu below.

### On Ubuntu or Debian

1. Install the tools.

   ```sh
   sudo apt update
   sudo apt install build-essential cmake nasm pkg-config zlib1g-dev curl
   ```

   To build the Windows version, also install the cross-compiler:

   ```sh
   sudo apt install gcc-mingw-w64-x86-64 g++-mingw-w64-x86-64 libz-mingw-w64-dev
   ```

2. Build one or both. The results go to `bin`.

   ```sh
   bash ffmpeg/build.sh linux
   bash ffmpeg/build.sh windows
   ```

   In WSL, building under `/mnt/c` is slow. `WORK` puts the temporary files in a folder inside Linux. The
   results still go to `bin`:

   ```sh
   WORK=~/ffmpeg-build bash ffmpeg/build.sh windows
   ```

Both versions are built on Ubuntu 24.04 for the releases, the Windows version with mingw-w64. The steps
with WSL have not been tried, but should work the same as on Ubuntu itself. The script was not written for MSYS2.

## Checking the lookup sources

`python tools/check_sources.py` asks every lookup source for a known book and says which ones no longer work. Run it
on a computer at home, because some sites refuse those of clouds. New files in `sources` are
included by themselves. Add `--ask-key` to also check those that need a key, which you then type. A book in `BOOKS` in that file makes the check of one more thorough.
