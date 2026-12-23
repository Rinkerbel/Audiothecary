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

1. Drop files or folders on the window. Every file becomes one book, and so does a book that is split into
   several files, see below.
2. Check the output folder. It starts as `Converted` inside the folder you dropped. All books go straight
   into it, unless you tick **Keep folder structure**.
3. Press **Convert all** or **Convert selected**. Converted books get a green sign in the list, and failed ones are
   red and say why.

The title of the window begins with the progress of all books, and on Windows its icon on the taskbar shows it
too. That bar turns red if a book failed, and stays until you go to the window.

**Stop** keeps the books that are finished. **Convert all** then goes on with the others, and starts those
from the beginning.

**Save to** also has two other places. **Next to the originals** puts every book in the folder of its original,
with ` (Opus)` in the name. **Replace the originals** moves each original to the recycle bin, but only after its
new file is finished. The app asks before every run, and this has to be chosen again after a restart.

Otherwise, converting only reads the originals and never changes them. Every finished book is compared with its original (tags,
cover, chapters and length), and one that does not match is reported as failed and not kept.

## Books in several files

Files in one folder with the same album and with track numbers that follow each other are shown as one
book, for example "Ready, 12 files". If that is not clear, they stay apart. The app never does this with a
series.

- To join files yourself, select them, right-click and choose **Join into one book…**. There you see the
  order and can change it, and you choose the chapters: merge those that are in the files, one for each file,
  or none. The window says how many chapters come out. Afterwards **Edit tags…** changes them or looks them up.
- A chapter that goes on in the next file, such as "Chapter 5" and "Chapter 5 (continued)", becomes one
  when chapters are merged.
- **Order of the files…** opens that window again. **Separate again** makes single books of them. The app
  remembers both.
- A joined book has a badge with the number of its files beside its title. Point at the title to see their
  names. **Files** is also a column of its own, which you can show by right-clicking the headings.
- The book gets the tags that its files have in common, and the first cover. If no file has one, it uses
  `cover.jpg` or `folder.jpg` in the folder.
- The sound goes on from one file to the next without a gap, also if the files are of different kinds.
- With **Replace the originals**, all files of the book go to the recycle bin after the new one is finished.

## The list of books

The two buttons at the top right choose how it looks. The table has a column for everything, which you can sort, move,
hide and edit in. The other view has larger rows in groups, by series at first, with the details of the selected book
beside them. A click on the name of a group selects all of its books, and the arrow in front of it or a double click
collapses it. Collapsed books are still converted by **Convert all**. The button with the sliders, next to those two,
has the rest: groups by series, author, narrator, genre or none, the order of the groups, the order of the books in
each group, more details to show for each book, and collapsing or expanding everything. A book with several
genres is in the group of each of them, and is still converted once.

Both show the same books, and **Convert all** takes them in the order that you see. Small copies of the covers are kept
in the data folder, in `small-covers`, so that the list shows them at once. You can delete that folder at any time.

Below the details, a strip shows the chapters, each as wide as it is long. If a book has more chapters than fit, several
of them share a block, and a line says how many. A very short one, such as an introduction, joins the next one. Hover
over a block to see which chapters are in it.

The app remembers the list, so the books are there again at the next start. It is in `book-list.json`, in the
data folder. **Clear list** empties it, and never touches the books themselves.

If a file is not where it was, its book is red and says **File not found**. It is left out when you convert,
and your edits are kept. Once the file is back, for example because its drive is connected again, the book
is normal again. The app looks when it starts and when you return to its window. To take these books out of
the list, right-click it and choose **Remove missing books**.

## Edit tags

- Double-click a book, or right-click it, for the tag editor. With several books selected, it edits
  all of them at once. With one book, **Next** and **Back** (Alt+Right and Alt+Left) save it and go
  through the books in the order of the list. **Cancel** only discards the changes to the book that is
  shown. Click a cell of a selected row, or press F2, to edit it in the list.
- The arrow at the top right of the selected book collapses its details, so that a small screen has more
  room for the list. A warning sign there says if something is wrong with the book.
- Click the cover to choose another one, look one up online, or convert, shrink, save or remove it.
- **Chapters** in the tag editor of one book changes their names and when they start. You can also add and
  remove chapters, number all, and paste a list of names.
- Edits go into the converted book. Bold text in the list is edited. If the book is already converted,
  converting it again only updates its tags, cover and chapters.
- **Update tags** writes the tags without encoding anything, for the selected books, or for all if none is
  selected (Ctrl+A selects all). If a book has a converted file, that one is updated, and the original is not touched. Use it once for
  books that an older version converted, so that they get the tags described below.
- If there is no converted file, **Update tags** writes your edits **into the file itself**, if it is an `.m4b`,
  `.m4a`, `.mp4` or `.opus` file. So you can drop finished books into the app just to edit their tags. As in other
  tag editors, this cannot be undone. Other kinds of files are skipped.
- **Look up online…** in the tag editor searches at once, with the ASIN, ISBN, title or file name of the
  book. It asks one site, which you can choose: [Audnexus](https://audnex.us) for the audiobooks of
  Audible, [Yen Press](https://yenpress.com) or [Seven Seas](https://sevenseasentertainment.com). Only
  the words in the search field are sent, and the store for Audnexus.
- You choose the book and tick what to take over, also the cover and the names of the chapters, which
  keep their times. If the book has no chapters or other ones, you can add or
  replace them with their times. If it is up to 10 percent longer or shorter than the one that was found, the times
  are estimates, so check a few of them. With a larger difference it is probably another edition, and they are not offered. Double-click a found value to change it first. A found cover can be saved as JPEG or
  PNG and made smaller.
- With several books, **Back** goes to the book before, with what you chose there. Another site or store
  is searched at once, and what was found before is still there when you return to it.
- The **match** says how well a result fits your book. Point at it to see what was compared. A click on a
  column sorts the results, and the third click brings the best match back to the top.
- Answers are kept for a week. Press **Search** again with the same words to
  ask the site anew. **More** can clear what is kept.
- A site may want to see that you are a person. **Open the page here…** then shows it in a small window.
  Pass the check there, and the app reads the page as soon as it appears. Or save the page with your
  browser and drop the file on the lookup window, which works for Seven Seas. For the cover, save the
  complete page and keep its folder next to it. On Windows, the small window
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
- Several genres are separated with `;`, and several authors or narrators with a comma.
- Tags that Voice does not read, such as `NARRATOR` or `SERIES INDEX`, are copied to where it does.

### What is written for which app

All tags of the book are kept. These are added or written in another way, only in the converted file, and
follow when you change the title, author, series or part:

- **Voice:** the title as album, the author as artist, the narrator as composer, and `SERIES` with
  `SERIES-PART`.
- **Audiobookshelf:** in `.m4b` files, the publisher also as a tag with that name, and all genres in one tag with
  `;` between them. In `.opus` files each genre is a tag of its own. The date is only the year, because
  Audiobookshelf cannot use more, and the whole date is in `RELEASEDATE`. The app shows them as one.
- **Other players:** the title as title too, the author as album artist, and a sort order such as `Series 02 -
  Title`. Values that the book has already are not replaced. An `.m4b` file is also marked as an audiobook that plays without gaps.

## The sites of the lookup

The app comes without sites. They are small Python files, called sources, in the folder `sources` with
the files of the app. For Audnexus, Yen Press and Seven Seas, unpack `lookup-sources.zip` from the release there, or copy the
`.py` files from [sources](sources). If the lookup has no sites yet, it has a button that opens the folder.

The piece of a puzzle in the lower right corner of the app shows what is installed, with the version and the
status. **Open sources folder** makes the folder and opens it. **Check again** also finds files that you just put in the folder.

- When it starts, the app asks the update address of every source whether there is a newer version. If there
  is, it asks you first. After **Not now** it does not ask again for that version, but the piece of the puzzle
  stays orange. It is red if a source cannot be loaded.
- Point at an address to see all of it. Right-click it to open its page or copy it.
- The file before an update is kept, as `name.py.old`. If the new one does not work, the old one comes back.
- A file that you changed is not ticked for an update by itself.
- To only look when you click **Check again**, close the app and put `update_sources=false` under `[Lookup]`
  in `settings.ini`.

## Add a site to the lookup

Put a Python file in the folder `sources` (**Open sources folder** opens it) and start the app again. The site is then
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

Put `; ` between several genres, such as `"GENRE": "Fantasy; Epic"`, so that other programs can tell them apart.

Three more lines in the class make updates work: `version`, a whole number that goes up with every change,
`update_url`, the `https` address of the newest version of the file, and `needs`, the `INTERFACE` in
[lookup.py](lookup.py) that the file was written for. Write them as plain values, because the app reads them
without running the file. A source can build on another one with `from sources.sevenseas import SevenSeas`.

`Source` in [lookup.py](lookup.py) lists what else a site can have, such as details from another page or
chapter names. [sources/yenpress.py](sources/yenpress.py) reads a web page. The app itself sorts the
results, keeps answers for a week, and waits between requests.

## Good to know

- The lines between the parts of a window can be dragged, and so can the lower edge of long texts in
  the tag editor. The app remembers them, the columns and the size of its windows.
- Click a column header to sort, right-click it to choose columns, drag it to move it. **Customize
  columns…** in that menu adds columns for other tags or properties of the file.
- The sun and moon in the lower right corner switch between the light theme, the dark one and that of the
  system.
- A book counts as converted when there is a file with its name where it would go.
- Sizes are in the units of your system: MiB on Windows, like in Explorer, and MB on Linux.
- One book is encoded in several parts at once and joined at quiet moments. The log says
  why if a book is done in one piece, such as a damaged MP3 or Ogg Vorbis.
- Folders called `Converted` and converted files next to their originals are skipped when you drop a
  folder.
- Everything the app saves is in one folder next to it: `Voice Audiobook Converter data` on Windows and
  `voice-audiobook-converter-data` on Linux. It has the settings, your edits, the log, the lookup sources
  and what the lookup keeps. Move it along with the app. Files of older versions that are next to the app
  move into it at the first start. Where the app may not write there, it uses `%APPDATA%\VoiceConverter` on
  Windows or `~/.config/VoiceConverter` on Linux, and says so in the log.
- The log is also saved, as `converter.log`. **Debug log** adds the ffmpeg commands and their output and
  where the parts of a book were joined, for finding problems. It can be ticked while books are converted.
