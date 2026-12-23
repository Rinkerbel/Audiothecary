# Voice Audiobook Converter

Converts audiobooks to Opus for the Voice player and keeps the tags, chapters and cover.

## Start it

The app comes with its own ffmpeg. Another ffmpeg on the computer is never used, because it lacks some
of the Opus options.

- **Windows, one file:** `Voice Audiobook Converter.exe`. It needs no Python and no ffmpeg, and
  downloads nothing.
- **From the code, on Windows or Linux:** see [BUILDING.md](BUILDING.md). It also covers building and
  testing.

## Use it

1. Drop files or folders on the window. Every file becomes one book.
2. Check the output folder. It starts as `Converted` inside the folder you dropped. All books go straight
   into it, unless you tick **Keep folder structure**.
3. Press **Convert all** or **Convert selected**. Tick **Only convert the first … minutes** to try
   something out first. Converted books turn green in the list, failed ones red.

**Stop** keeps the books that are finished. **Convert all** then goes on with the others, and starts those
from the beginning.

**Save next to the originals** puts every book in the folder of its original, with ` (Opus)` in the name.
**Replace the originals** moves each original to the recycle bin, but only after its new file is complete
and was checked. The app asks before every run, and this option is off again after a restart.

Without that option, the originals are only read, never changed. Every finished book is compared with its original (tags,
cover, chapters and length), and one that does not match is reported as failed and not kept.

## Edit tags

- Double-click a book, or right-click it, for the tag editor. With several books selected, it edits
  all of them. Click a cell of a selected row, or press F2, to edit it in the list.
- Click the cover to choose another one. Right-click it to look one up online, or to convert, shrink,
  save or remove it.
- Edits go into the converted book. Bold text in the list is edited. If the book is already converted,
  converting it again only updates its tags.
- **Look up online…** in the tag editor searches at once, with the ASIN, ISBN, title or file name of the
  book. It asks one site, which you can choose: [Audnexus](https://audnex.us) for the audiobooks of
  Audible, [Yen Press](https://yenpress.com) or [Seven Seas](https://sevenseasentertainment.com). Only
  the words in the search field are sent, and the store for Audnexus.
- You choose the book and tick what to take over, also the cover and the names of the chapters, which
  keep their times. Double-click a found value to change it first. A found cover can be saved as JPEG or
  PNG and made smaller.
- With several books, **Back** goes to the book before, with what you chose there. Another site or store
  is searched at once, and what was found before is still there when you return to it.
- The **match** says how well a result fits your book. Point at it to see what was compared.
- Answers are kept for a week in the folder `lookup-cache`. Press **Search** again with the same words to
  ask the site anew. **More** can clear what is kept.
- A site may want to see that you are a person. **Open the page here…** then shows it in a small window.
  Pass the check there, and the app reads the page as soon as it appears. Or save the page with your
  browser and drop the file on the lookup window, which works for Seven Seas. On Windows, the small window
  uses the web view of Windows. On Linux, it uses an installed Chrome, Chromium, Edge, Brave or Vivaldi,
  and `browser` under `[Lookup]` in `settings.ini` chooses another one.
- Right-click a result to open its page in your browser or copy the link. For Audnexus, that is the data
  it has about the book.
- The language becomes the language of the audio track too, which players can show. It can be a name such
  as `German` or `Deutsch`, or a code. An `.opus` file only has the tag.
- **Customize fields…** in the tag editor chooses which tags have their own field there. Tags without a
  field are under **Other tags** and are kept.
- Put `\\` between several values of one tag. They are stored as separate values, and some players only
  show the first.
- Tags that Voice does not read, such as `NARRATOR` or `SERIES INDEX`, are copied to where it does.

## Update the sites of the lookup

The app saves its own three sites as files in a folder called `sources` next to itself, and uses them from
there. So a site can be fixed by replacing its file, without a new version of the app.

- When it starts, the app looks for newer files on GitHub in the background. If that does not work, it goes
  on with the files it has, and only the debug log mentions it. To turn it off, close the app and put
  `update_sources=false` under `[Lookup]` in `settings.ini`.
- A file that you changed is never overwritten. The log says when there is a newer one.
- A site whose file you delete stays away. Delete the whole folder to get all of them back as they come with
  the app, but keep a copy of your own files.
- If a file does not work or the folder cannot be written to, the app uses the one it has inside, and the
  log says so.

## Add a site to the lookup

Put a Python file in the folder `sources` next to the app and start the app again. The site is then
in the list of the lookup. If something is wrong with the file, the log says what.

The app asks the file for a book and gets back a list of values, which it checks. The file is still
ordinary Python code, so only use files you trust.

```python
from lookup import Found, Source


class Example(Source):
    name = "Example"
    hosts = ["https://example.com"]     # the app does not ask any other place

    def search(self, way, region, web):
        books = web.json("https://example.com/search", q=way.text) or []
        return [Found(key=book["id"], cover=book["image"], minutes=book["minutes"],
                      values={"title": book["title"], "author": book["author"],
                              "PUBLISHER": "Example"}) for book in books]


source = Example()
```

`Source` in [lookup.py](lookup.py) lists what else a site can have, such as details from another page or
chapter names. [sources/yenpress.py](sources/yenpress.py) reads a web page. The app itself sorts the
results, keeps answers for a week, and waits between requests.

## Good to know

- The lines between the parts of a window can be dragged, and so can the lower edge of long texts in
  the tag editor. The app remembers them, the columns and the size of its windows.
- Click a column header to sort, right-click it to choose columns, drag it to move it. **Customize
  columns…** in that menu adds columns for other tags or properties of the file.
- A book counts as converted when there is a file with its name where it would go.
- Sizes are in the units of your system: MiB on Windows, like in Explorer, and MB on Linux.
- One book is encoded in several parts at once and joined at quiet moments. The log says
  why if a book is done in one piece.
- Folders called `Converted` and converted files next to their originals are skipped when you drop a
  folder.
- An MP3 book split into many files becomes many books. Joining them is not supported.
- Settings and edits are saved next to the app: `settings.ini`, `edits.json`, `converted.json` and
  `cover-` files. Move them along with it. The log is there too, as `converter.log`. **Debug log** adds the
  ffmpeg commands and their output and where the parts of a book were joined, for finding problems. It
  can be ticked while books are converted. Where the app may not write there, it uses `%APPDATA%\VoiceConverter` on Windows or `~/.config/VoiceConverter` on
  Linux, and says so in the log.
