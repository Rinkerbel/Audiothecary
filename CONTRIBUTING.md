# Contributing to Audiothecary

For using the app, see [README.md](README.md).

## Report a bug or an idea

Open an [issue](../../issues). For a bug, say what you did, what happened, your system and the version of the app. The
log helps too: tick **Debug log** and do it again. Look through the log before you share it, because it has the names of
your books and folders.

## Change something

1. For something large, open an issue first, so that we can talk about it before you do the work.
2. Fork the repository, clone your fork and make a branch.
3. [Get the bin folder](#after-a-fresh-clone-the-bin-folder) and [run the app from the code](#run-from-the-code).
4. Make your change, with a test for it, and [run the tests](#run-the-tests). Use made-up books of a few minutes, and no
   real sites.
5. If people who use the app will notice it, add a line to the newest version in [CHANGELOG.md](CHANGELOG.md).
6. Open a pull request that says what changes and why. Nothing runs on GitHub for it, so say how you tested it.

A new site for the lookup is one file. [How to write a source](sources/README.md) explains it.

## After a fresh clone: the bin folder

The app needs its own `ffmpeg` and `ffprobe` in a folder called `bin` next to `app.py`. That folder is
not in Git, so after a fresh clone either copy it from an existing build of the same system, or build it
as described under [The bundled ffmpeg](#the-bundled-ffmpeg). The app does not use another ffmpeg on the
computer, because that lacks some of the Opus options.

## Run from the code

Needs Python 3.10 or newer.

- **Windows:** double-click `Start Audiothecary.bat`.
- **Linux:** run `"./Start Audiothecary.sh"` in a terminal. On Debian, Ubuntu and Mint, this needs the package `python3-venv`.

The first start downloads PySide6 (the window) and mutagen (tags), about 125 MB, into a `.venv` folder next to the app.

Then a menu asks which version to start, with one key for each choice:

- **Newest**, **Branch**, **Tag** and **Pull request** are what is on GitHub. Their code goes into the folders `.newest`
  and `.branches`, so your own work is not touched. A pull request of somebody else runs their code on your computer.
- **Local** has your own branches. The one that is checked out runs as it is, with what is not committed yet.
- **C** shows all commits of main. Next to **Newest** is how many there are since you started it the last time.
- **L** starts the same version with the same data as the last time, with its newest code.
- **S** adds a shortcut with the name Audiothecary (dev) to the start menu or to this folder, or removes it.
- **E** wipes the dev data, or replaces it with a copy of the real data.
- **D** deletes the temp data of the versions that you tried. Beside it is how many of them are merged, closed or deleted.

The lists show how many commits a branch is ahead of main and behind it, the lines that it changes, and whether it can be
merged without conflicts, which needs Git 2.38 or newer. For a local branch, **GitHub**
compares it to the same branch there. The names, commits and pull requests are links: hold Ctrl and click. **O**
opens the page of the highlighted row, also if your terminal does not know links.

All lists work the same: a number starts that row, or go to it with the arrows and press Enter. **N** and **B**,
or the arrows to the right and left, are the next page and the one before. **V** always goes back to the menu before, and
**0** on the first screen closes it.

After the version, the menu asks for the data, which are the list, the edits and the settings:

- **Temp data** begins empty, and each version has its own. If there is some from the last time, the menu asks whether to
  keep or wipe it. All data uses the speech models of the real data, but **Temp data no persistent data** has none, as
  for a new user.
- **Dev data** begins empty too, but is kept. All versions share it.
- **Real data** is in the folder whose path is in `data-folder.txt`, a file next to `app.py` that you can make. Without that
  file, it is the data folder next to `app.py` if there is one, or else `%LOCALAPPDATA%\Audiothecary` or
  `~/.config/audiothecary`. Before anything but the newest version uses it, the menu makes a back-up in it.

Without the menu, `python app.py` uses the data folder next to `app.py`, or the one that the variable `AUDIOTHECARY_DATA`
names. Only one app at a time can use a data folder. With a new one, the app first shows the window in
`converter/window/first_start.py`, but not with a folder from `AUDIOTHECARY_DATA`, so that nothing waits for an answer in a
script. `AUDIOTHECARY_FRESH=1` shows it there too.

The single file has its data folder next to itself too. An app that is installed uses `%LOCALAPPDATA%\Audiothecary` on Windows and
`~/.config/audiothecary` on Linux, or `~/.var/app/io.github.rinkerbel.Audiothecary/config/audiothecary` as a Flatpak. It knows that
by the file `installed`, which the installer and the packages put next to it.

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

`tests/file_names.txt` has made-up names in the ways that programs and people name audiobooks, with what each one says.
`python tools/measure_names.py` counts how many of them the app reads right, leaves empty and gets wrong without a
pattern, and `--wrong` and `--empty` list them. A way of naming that is read badly goes into that file first.

## Build the Windows exe

Start the app from the code once, so that `.venv` exists. Then run `Build Windows exe.bat` in `tools`. It installs
PyInstaller into `.venv` and makes `dist\Audiothecary.exe`, with Python and `bin` inside.
Close the app first if it runs from that file.

PySide6-Addons plays the sound, and has the small window in which you can show a site that you are a person. The files
in `hooks` make sure that only those parts end up in the exe. The app also starts without PySide6-Addons, but then it
plays nothing, and you save such a page with your browser instead. On Linux, playing needs PulseAudio or PipeWire, and
the packages `libpulse0`, `libva2` and `libva-drm2`, which most systems have.

The app comes with the lookup sources in `sources/index.json`, which a file in `hooks` puts into it. Others are in
[audiothecary-extra-sources](https://github.com/Rinkerbel/audiothecary-extra-sources). When you change a source, raise its
`version`. The app looks at the files on the `main` branch, so everyone who has the source is asked to update as soon as it
is pushed there.

## Where things are

- `app.py` only starts the app. The code is in `converter`: `audio` for converting, joining, chapters and
  listening, `books` for tags, edits, the list and the settings, `online` for the lookup, and `window` for all
  windows.
- `sources` must stay where it is, because installed apps look there for newer files. A source imports what it
  needs from `lookup`, which the app also offers under that name.
- `tools` has the scripts for the sources and the ones that build the Windows exe and installer, `packaging` has the installer and the
  packages for Linux, `ffmpeg` builds the bundled ffmpeg, and `hooks` is for PyInstaller.

## Build the Windows installer

It needs [NSIS](https://nsis.sourceforge.io), for example with `winget install NSIS.NSIS`. `Build Windows installer.bat` in `tools`
then makes `dist\Audiothecary-Setup.exe`. It installs for one user, without an administrator, and `/S` makes it ask nothing. The
installed app is a folder instead of one file, so it does not have to unpack itself at every start.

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

## Build the packages for Linux

`packaging/linux/install.sh` puts the app, its menu entry and its icon where a package wants them. Both packages use it, and
build the bundled ffmpeg themselves.

- **Flatpak:** with `flatpak-builder` and [Flathub](https://flathub.org/setup) set up, run this in the main folder:

  ```sh
  flatpak-builder --user --install --force-clean --install-deps-from=flathub build/flatpak \
      packaging/flatpak/io.github.rinkerbel.Audiothecary.yaml
  ```

  It cannot open a browser window for sites that want to see a person. Do not send this manifest to Flathub, because it was
  written with AI, and [Flathub does not take those](https://docs.flathub.org/docs/for-app-authors/requirements#generative-ai-policy).
- **Arch and CachyOS:** `packaging/aur/PKGBUILD` is for the AUR. It downloads the release with the version in `pkgver`, so it
  works from the first release that has the folder `packaging`.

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
