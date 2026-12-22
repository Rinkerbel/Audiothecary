# Voice Audiobook Converter

Converts audiobooks to Opus for the Voice player and keeps the tags, chapters and cover.

## Start it

The app uses its own ffmpeg, which has all the Opus options of fre:ac. Another ffmpeg on the computer
is never used, because it lacks some of them.

- **Windows, one file:** `Voice Audiobook Converter.exe`. It needs no Python and no ffmpeg, and
  downloads nothing.
- **From the code, on Windows or Linux:** see [BUILDING.md](BUILDING.md). It also covers building and
  testing.

## Encoder modes

Auto, Voice and Music are the modes of fre:ac. They tell Opus what kind of sound to expect. Constrained
bitrate is not available in Voice mode. Packet loss and discontinuous transmission are not available in
Music mode.

## Use it

1. Drop files or folders on the window. Every file becomes one book.
2. Check the output folder. It starts as `Converted` inside the folder you dropped.
3. Press **Convert all** or **Convert selected**. For a phone test, first tick **Only convert the
   first 3 minutes**.

The originals are only read, never changed. Every finished book is compared with its original (tags,
cover, chapters and length), and one that does not match is reported as failed and not kept.

## Edit tags

- Double-click a book, or right-click it, for the tag editor. With several books selected, it edits
  all of them. Click a cell of a selected row, or press F2, to edit it in the list.
- Click the cover to choose another one. Right-click it to compress, save or remove it.
- Edits go into the converted book. Bold text in the list is edited. If the book is already converted,
  converting it again only updates its tags.
- Tags that Voice does not read, such as `NARRATOR` or `SERIES INDEX`, are copied to where it does.

## Good to know

- Click a column header to sort, right-click it to choose columns, drag it to move it.
- A book counts as converted when the output folder has a file with its name.
- One book is encoded in several parts at once and joined at quiet moments. MP3 and Ogg Vorbis books
  are done in one piece.
- Folders called `Converted` are skipped when you drop a folder.
- An MP3 book split into many files becomes many books. Joining them is not supported.
- Settings and edits are saved next to the app: `settings.ini`, `edits.json` and `cover-` files. Move
  them along with it. Where the app may not write there, it uses `%APPDATA%\VoiceConverter` on Windows
  or `~/.config/VoiceConverter` on Linux, and says so in the log.
