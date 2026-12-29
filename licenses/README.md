# Licenses

Audiothecary is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License
as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version. It
comes without any warranty. The text is in [LICENSE](../LICENSE).

## What is in the released files

| Part | What it does | License | Source |
| --- | --- | --- | --- |
| [Qt](https://www.qt.io) and [PySide6](https://doc.qt.io/qtforpython-6/) | the window and the sound | [LGPL 3](LGPL-3.0.txt), or GPL 2 or 3 | [Qt 6.12.1](https://download.qt.io/official_releases/qt/6.12/6.12.1/single/) and [PySide6 6.12.1](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/), unchanged. [Notices of the parts of Qt](https://doc.qt.io/qt-6/licenses-used-in-qt.html) |
| [mutagen](https://github.com/quodlibet/mutagen) | reads and writes tags | [GPL 2](GPL-2.0.txt) or later | [mutagen 1.48.1](https://pypi.org/project/mutagen/1.48.1/#files), unchanged |
| [FFmpeg](https://ffmpeg.org) | reads and encodes the sound | [LGPL 2.1](LGPL-2.1.txt) or later, from 1.8 on used under [LGPL 3](LGPL-3.0.txt) | [FFmpeg 9.1](https://github.com/FFmpeg/FFmpeg/archive/refs/tags/n9.1.tar.gz). Our changes are the patches in the folder `ffmpeg`, which have the same license as FFmpeg |
| [Opus](https://opus-codec.org) | the encoder, inside FFmpeg | [BSD](Opus.txt) | [Opus 1.6.1](https://github.com/xiph/opus/archive/refs/tags/v1.6.1.tar.gz), unchanged |
| [zlib](https://zlib.net) | inside FFmpeg | [zlib](zlib.txt) | [GitHub](https://github.com/madler/zlib) |
| [Python](https://www.python.org) | runs the app | [PSF](Python.txt) | [python.org](https://www.python.org/downloads/source/) |
| [PyInstaller](https://pyinstaller.org) | starts the single file | GPL 2 or later, with an exception for what it builds | [GitHub](https://github.com/pyinstaller/pyinstaller) |

The text of each release from 1.8 on ends with the links to the versions in it, which come from this page. For 1.7, the source
of FFmpeg and Opus is with the release itself.

FFmpeg and ffprobe are programs of their own, which the app starts. [CONTRIBUTING.md](../CONTRIBUTING.md#the-bundled-ffmpeg)
says how they are built. The Windows files also have parts of [mingw-w64](https://www.mingw-w64.org), and the file for Linux has
libraries of Ubuntu 24.04, whose source and licenses are at [Ubuntu](https://packages.ubuntu.com/noble/).

## What the app downloads only when you ask for it

- [whisper.cpp](https://github.com/ggml-org/whisper.cpp) and [llama.cpp](https://github.com/ggml-org/llama.cpp), under the
  MIT license. The version for NVIDIA cards comes with libraries of NVIDIA, which have a license of their own.
- The models of [Whisper](https://github.com/openai/whisper) by OpenAI and [Silero VAD](https://github.com/snakers4/silero-vad),
  under the MIT license.
- The model [Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) by NVIDIA, made smaller by the makers of
  whisper.cpp, under the [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) license.
- Eleven seconds of a speech by John F. Kennedy from 1961, from the samples of whisper.cpp, to test the speed at the first start. The
  recording is in the public domain.

## Where the lookup gets its data

- [RanobeDB](https://ranobedb.org), under the [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/) (ODbL). Its
  API is for non-commercial use.
- [Audnexus](https://audnex.us), [AudioSilo](https://meta.audiosilo.app), [Open Library](https://openlibrary.org) and
  [Hardcover](https://hardcover.app), under their own terms.
