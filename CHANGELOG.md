# Changes

The text under a version becomes the text of its release on GitHub.

## 1.6

- The description of the selected book starts next to the other details, with more room around its divider.
- The status says when a book is being prepared, joined, tagged or checked, instead of staying at 100%.
- Long books are joined much faster on Windows.
- Detailed log is called Debug log, has more of the technical lines, and works at once during a run.
- There is no frame around a single cell any more in the list of books and the results of the lookup.
- Tooltips no longer repeat what can be read anyway, such as in the Opus settings.
- Open in browser and Copy link for Audnexus lead to its own data, because Audible asks for a login.
- Long texts in the online lookup can be scrolled and read as a whole, and the found one is edited in place.
- **The sites of the online lookup are no longer part of the app.** They are in `lookup-sources.zip`: unpack
  it into the folder that **Open sources folder** opens.
- **Everything the app saves is in one folder** next to it, `Voice Audiobook Converter data`. Files of older
  versions move into it at the first start.
- The piece of a puzzle in the corner opens a window with the sources, their versions and their status. The
  app looks for newer ones when it starts, and asks before it uses them.
- A button in the corner switches between the light theme, the dark theme and that of the system.
- The lookup says clearly when a search failed and why, and offers saved pages only where they can be read.
- Empty cells in the list of books have a dim dash and are always last when you sort. A file name that is
  shown instead of a title is in italics.
- **Books that are split into several files become one book.** The app does it by itself where the tags are
  clear, and otherwise with Join into one book. The sound has no gaps, and every file can be a chapter.
- **Long MP3 files are converted much faster.** The app jumps to the place it needs instead of reading each file
  from its start again and again, and a single MP3 is also encoded in parts. Parts of a damaged MP3 in a book of
  several files no longer repeat a tiny moment where they meet.
- The status also says when the app is finding quiet moments.
- The icon on the Windows taskbar shows the progress of all books, and the title of the window says it in percent. The
  bar is red if a book failed.
- **More players and servers understand the converted books**, such as Audiobookshelf. They get a title, an album
  artist and a sort order that keeps a series in order, if they have none. In `.m4b` files the publisher is also
  where other programs look, all genres are found, and the file says that it is an audiobook. The date is only the
  year there, with the whole date in a tag of its own.
- The tag editor has a field for the subtitle, unless you customized its fields.
- The expected size fits long books better. It was several percent too low.
- Books are also encoded in parts with discontinuous transmission, so that is as fast as without it. Books of
  more than 40 files can be joined with it too.
- An `.m4b` file that was encoded in parts no longer plays up to 20 milliseconds too much at its very end.
- **Update tags** writes the tags, cover and chapters into the converted books, for the selected ones or the whole
  list. A `.m4b`, `.m4a`, `.mp4` or `.opus` file without a converted book gets its edits itself, so the app is also
  a tag editor for finished books. Nothing is encoded, and the files keep their names.
- Selecting a book, double-clicking it and resizing columns respond at once, also in a long list. The cover
  is read in the background.
- The chapters of a book can be edited: their names, when they start, and how many there are. The online
  lookup can also bring chapters with their times, for books that have none or other ones.
- The part of a book without a series is kept and shown. Before, it disappeared when it was typed in.
- Enter takes over a number that was typed in the list of books. Before, only Tab did.
- The window with the sources shows readable addresses, such as GitHub: user/project, file.
- The log always opens at its end.
- Seven Seas looks in the list of all its audiobooks, so spelling and "Vol. 01" do not matter any more. The
  description, narrator, ASIN and ISBN are also found on its newer pages, and the cover of a saved page.
- The arrow beside the title of the selected book collapses its details, for small screens. There is no handle
  to drag above them then.
- Books without a cover show the same drawn book everywhere, without "No cover" in it.
- Entries of the right-click menu that would change nothing are greyed out, such as swapping the author and
  narrator of a book that has neither.
- Hiding a column no longer leaves a hole in the list.
- The columns of the list are easier to tell apart: each heading begins or ends where its cells do, there is
  more space beside them and a thin line between them. Only amounts such as the length and size are at the
  right.
- **The list of books is still there after a restart.** Books whose files are not where they were are red and
  say File not found. **Remove missing
  books** in the right-click menu takes all of them out of the list.
- The tag editor of one book has Back and Next, which save it and go through the books in the order of the
  list. Alt+Left and Alt+Right do the same, and the cursor stays in its field. Cancel only discards the changes
  to the book that is shown.
- Chosen covers are kept in the folder `covers` of the app's data, no longer loose beside the settings.
- Chapters that were all removed stay removed after a restart, and chapters that were added or removed in single
  files are still so when the files are joined.
- The online lookup can add chapters to a book without any, also if the book is up to 10 percent longer or shorter.
  Their times are estimates then, which it says.
- The lookup puts `;` between genres, so that they stay separate in other programs. This needs the new
  `lookup-sources.zip`.
- Looking up the covers of several books saves each one when you choose it, so Cancel keeps the ones before.
- There is no frame around a single cell any more in the other tables where whole rows are selected.
- The window for joining always shows all choices for the chapters and says how many come out. Merging puts a
  chapter that goes on in the next file together again.
- A joined book has a badge with the number of its files in the list, and pointing at it shows their names.
  There is also a column Files, see Customize columns.
- A click on a column sorts the results of the lookup.
- The pop-ups with texts of a book show them as they are stored, in a box instead of one long line.

**Windows:** start `Voice.Audiobook.Converter.exe`. **Linux:** needs glibc 2.38 or newer, such as Ubuntu
24.04. Make `voice-audiobook-converter` executable first.

## 1.5

- Two progress bars: one for all books and one for the book that is being converted, with its parts. Every
  running book also has a bar in the Status column.
- After Stop the bars are empty again, and Convert all goes on with the books that are not finished.
- Books go straight into the output folder now. New options keep the folder structure, save next to the
  originals, or replace them. A replaced original goes to the recycle bin after its new file was checked.
- The language of a book is also set on the audio track.
- Closing the log gives its space back to the list.
- The selected book is easier to read: a description without a frame, a shortened file path, the usual
  chapter length without very short ones, and covers with round corners.
- Right-click a lookup result to open its page or copy the link.
- File sizes use the units of the system, so they match Explorer on Windows.

If you converted books into subfolders before, tick Keep folder structure so that they are found again.

**Windows:** start `Voice.Audiobook.Converter.exe`. **Linux:** needs glibc 2.38 or newer, such as Ubuntu
24.04. Make `voice-audiobook-converter` executable first.

## 1.4

- The list fills the window, and the app remembers its size, columns and dividers.
- The selected book shows its description and more about the file, in aligned columns.
- The online lookup has a Back button, a box to select all tags, and keeps answers for a week. Point at
  a match to see what was compared.
- Look up only a cover by right-clicking it, and convert or shrink a found cover.
- If a site wants to see a person, you can pass the check in a small window, or drop a saved page on the
  lookup.
- The Opus settings start with bitrate, mode and file type. The rest is under Advanced.
- Books can leave the list when they are done.
- `settings.ini` is easier to read. The old one is converted and kept as `settings-old.ini`.

**Windows:** start `Voice.Audiobook.Converter.exe`. **Linux:** needs glibc 2.38 or newer, such as Ubuntu
24.04. Make `voice-audiobook-converter` executable first.

## 1.3

- The online lookup can use Audnexus, Yen Press or Seven Seas, or a site of your own from a file in a
  `sources` folder next to the app.
- Found values and chapter names can be changed before they are used.
- Covers show their dimensions, type and size.
- Number fields have arrows, and the date picker follows the colours of the app.
- The app limits how often it asks a site.

**Windows:** start `Voice.Audiobook.Converter.exe`. **Linux:** needs glibc 2.38 or newer, such as Ubuntu
24.04. Make `voice-audiobook-converter` executable first.
