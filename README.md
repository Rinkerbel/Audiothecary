# Audiothecary

*The audiobook apothecary*

Converts audiobooks to Opus or AAC for audiobook players and keeps the tags, chapters and cover.

## Start it

The app comes with its own ffmpeg. Another ffmpeg on the computer is never used, because it lacks some
of the Opus options.

- **Windows, one file:** `Audiothecary.exe`. It needs no Python and no ffmpeg, and
  downloads nothing.
- **From the code, on Windows or Linux:** see [BUILDING.md](BUILDING.md). It also covers building and
  testing.

## Use it

1. Drop files or folders on the window. Every file becomes one book, and so does a book that is split into
   several files, see below.
2. Check the output folder. It starts as `Converted` inside the folder you dropped. All books go straight
   into it, unless you tick **Keep folder structure** or put tags in the folder, see below.
3. Press **Convert all** or **Convert selected**. Converted books get a green sign in the list, and failed ones are
   red and say why.

The title of the window begins with the progress of all books, and on Windows its icon on the taskbar shows it
too. That bar turns red if a book failed, and stays until you go to the window.

**Stop** keeps the books that are finished. **Convert all** then goes on with the others, and starts those
from the beginning.

**Save to** also has two other places. **Next to the originals** puts every book in the folder of its original,
with ` (Audiothecary)` in the name. **Replace the originals** moves each original to the recycle bin, but only after its
new file is finished. The app asks before every run, and this has to be chosen again after a restart.

**Insert** puts tags in the output folder, such as `Converted\{author}\{series}`, so that every book gets a folder from its own
tags. There are `{author}`, `{series}`, `{part}`, `{title}`, `{year}`, `{narrator}`, `{genre}`, `{publisher}`, `{asin}` and `{isbn}`. **Result**
shows where the selected book goes, with its folder and its name. A part gets zeros in front of it, so that names
sort well: `02`, or `002` if its series has a part of 100 or a hundred books, in the list or remembered. `{part:0}` gives it without zeros, and `{part:00}` and
`{part:000}` always with two or three digits. The tag itself does not change, and a file that is there already keeps its name when its series
grows, until you update it with **Rename files** or convert it again. What a book does not have is left out, together with its brackets, dashes and words such as
"Book". Characters that Windows does not allow become spaces. A book that was converted already stays where it is when its
tags change. **Keep folder structure** is grey then, because the tags already say which folders are made.

Otherwise, converting only reads the originals and never changes them. Every finished book is compared with its original (tags,
cover, chapters and length), and one that does not match is reported as failed and not kept.

## Opus or AAC

**Encoder settings…** has both encoders, each with its own settings.

- **Opus** is the usual choice. It sounds good for speech at 32 kbps, and many players know it.
- **AAC** is for players that do not know Opus. The app makes AAC-LC, the usual kind that plays everywhere. It needs about 64 kbps. At 32 kbps, Opus sounds clearly better. AAC
  always goes into an `.m4b` file. It keeps the sample rate of the original, up to 48 kHz, and mono stays mono.
  **Maximum bandwidth** leaves out the highest sounds, which leaves more of a low bitrate for the voice.

After you change the encoder, books that have a converted file already still count as converted. Tick **Allow
overwriting** to convert them again. The app never overwrites an `.m4b` file with AAC that it did not make itself.

## Books in several files

Files in one folder with the same album and with track numbers that follow each other are shown as one
book, for example "Ready, 12 files". If that is not clear, they stay apart. The app never does this with a
series.

- To join files yourself, select them, right-click and choose **Join into one book…**. There you see the
  order and can change it, and you choose the chapters: merge those that are in the files, one for each file,
  or none. The window says how many chapters come out. Afterwards **Edit book…** changes them or looks them up.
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
each group, more details to show for each book, and collapsing or expanding everything. The release date and the publisher are
below the names of a book, and the other details are in a second column, or below that in a narrow window. A book with several
genres is in the group of each of them, and is still converted once.

Both show the same books, and **Convert all** takes them in the order that you see. Small copies of the covers are kept
in the data folder, in `small-covers`, so that the list shows them at once. You can delete that folder at any time.

Below the details, a strip shows the chapters, each as wide as it is long. If a book has more chapters than fit, several
of them share a block, and a line says how many. A very short one, such as an introduction, joins the next one. Hover
over a block to see which chapters are in it.

Books on a slow drive are added in the background. The line at the bottom says how far it is, and **Cancel** there keeps
what was read already.

On Windows, books can also be dropped from a phone or media device without a drive letter (MTP). **The app cannot change
files there.** It copies them into a folder on this computer and works on those copies. It asks for that folder the first
time and proposes **Copied books** on the desktop. **Change folder…** above the list, after such a drop, changes it for new
copies. **Update
tags** and **Replace the originals** only change the copy, so copy the files back when you are done. The details of such a
book say that it is a copy. The same goes for everything that another program only puts into the folder
for temporary files, because that can disappear at any time. Books from there that are already in the list are moved at the
next start, with your edits.

The app remembers the list, so the books are there again at the next start. It is in `book-list.json`, in the
data folder. **Clear list** empties it, and never touches the books themselves.

If a file is not where it was, its book is red and says **File not found**. It is left out when you convert,
and your edits are kept. Once the file is back, for example because its drive is connected again, the book
is normal again. The app looks when it starts and when you return to its window. To take these books out of
the list, right-click it and choose **Remove missing books**.

## Edit a book

- Double-click a book, or right-click it and choose **Edit book…**, for the tag editor. With several books selected, it edits
  all of them at once. With one book, **Next** and **Back** (Alt+Right and Alt+Left) save it and go
  through the books in the order of the list. **Cancel** only discards the changes to the book that is
  shown. Click a cell of a selected row, or press F2, to edit it in the list.
- The arrow at the top right of the selected book collapses its details, so that a small screen has more
  room for the list. A warning sign there says if something is wrong with the book.
- The right-click menu always has everything at the same place. What does not apply to the selected books is grey.
  **Discard all edits** brings back what is in the files.
- Click the cover to choose another one, look one up online, or convert, shrink, save or remove it.
- **Chapters** in the tag editor of one book changes their names and when they start, see below.
- Edits go into the converted book. Bold text in the list is edited. If the book is already converted,
  converting it again only updates its tags, cover and chapters.
- **Ctrl+Z** undoes the last step and **Ctrl+Y** or **Ctrl+Shift+Z** brings it back: every edit, also of many books at
  once, and also adding, removing, joining and separating books. The two arrows at the bottom do the same. The small arrow
  beside each has a list, where you can go back several steps at once. It goes back up to 100 steps, until you close the
  app. Files do not change: if the tags were written already, press **Update files** again.
- The tag editor has its own arrows and steps, for its fields and its chapters together, until you save the book.
- **Update files** writes the tags without encoding anything, and gives files their new names with **Rename files**, for the selected books, or for all if none is
  selected (Ctrl+A selects all). If a book has a converted file, that one is updated. If not, its original stays as it is, and a
  copy with your edits goes to the place that you chose under **Save to**, see below. Use it once for
  books that an older version converted, so that they get the tags described below.
- **Copy metadata from…** in the menu of the right mouse button copies the title, names, series, chapters, cover and other
  tags of one book to another file, for one or many books at once. It can copy them from any book that the app has read or
  that you edited, from the others in the list, or with **From a file…** from another audiobook or exported metadata. You tick what each
  book gets. Each book only shows what is likely: the same recording, other versions and a few volumes of its series.
  If the app knows the same recording from several files that each have a part, **All that is known** puts the best of them
  together, such as the chapters of one and the narrator of another. Where they disagree, a small arrow lets you choose, and
  the tooltip says where each value is from. **Another book…** has everything else, with a search. **Remembered books…** shows all of them too, and there you can
  forget some with **Del**. That never changes a file. For example, add the books on your player, copy their new chapters, choose
  **Replace the originals** and press **Update files**.
- The app remembers the metadata of every book that you edited, and of the newest 5000 others that it read, in `library.db`
  in the data folder, also after they are gone from the list. Of books that were only read, the cover is not kept, so it can
  only be copied while that file is still there. Those of edited books are kept in full size, because they can be copied into
  another book, each different one once. They are nearly all of the size of that file, often 1 or 2 MB per book. A copy with nothing new only notes where it is, and a file without any tags
  and chapters is not kept. If you add the same recording from another place, it offers to copy that. It also does so if a book in the
  list, or one that was there before, has a title, names, a series, a cover or chapters that the new file lacks. What you took out of a book on purpose is not offered for it. A long file without a title and an
  author is recognized by its length alone, and then the app says that it may be the same. Nothing is copied before you
  looked at it.
- It also finds **another version of the same book,** with another name or length: "Wizard's First Rule" and "Sword of Truth
  01 - Wizard's First Rule (Unabridged)". That version only fills what is empty. Its chapters are ticked if the lengths
  differ by no more than 1 %, and **Snap all to pauses** then moves them to the right places. If you expected an offer and
  got none, the **debug log** says why, as long as it was on when you added the book.
- **Export metadata…** writes everything about the selected books, with their covers, into one `.json` file.
- **A copy with the new tags** has the same sound as the original, and its status is **Tags copied**. That works for `.m4b`,
  `.m4a`, `.mp4` and `.opus` files, and others have to be converted first. It is not a converted book: **Convert** still
  converts the original. The converted book takes the place of the copy if it gets the same name. If not, for example because it is
  an `.opus` file or goes to another folder, the copy stays, and you can delete it yourself. **Update files** brings a copy up to
  date again, and never replaces any other file.
- **Update files** only writes **into the originals** if you choose **Replace the originals** under **Save to**, and it asks first.
  So you can add finished books just to edit their tags. No copy of the old tags is kept, so only **Ctrl+Z** and then
  **Update files** brings them back, until you close the app.
- **Rename files**, below **Save to**, gives files names from a pattern such as `{series} {part} - {title}`. Without a
  series, that is only the title. **Insert** has a list of tags, and **Result** shows the whole path of the selected book, or of the first one. It counts for
  every file that the app writes: new books, copies with the new tags, and with **Update files** also the files that are there already.
  With **Replace the originals**, the original gets the name too, and the app shows all new names first.
- No file is ever replaced by a new name. If the name of a new file is taken, it gets a number. A file that is there already keeps its
  old name then, and only gets its tags. If you convert a book again with **Allow overwriting**, its file gets the new name, so there is
  no second one under the old name.
- Files with exactly the same name, such as a `.cue`, `.jpg`, `.opf`, `.json`, `.nfo` or `.txt`, get the new name too, but not if another
  audiobook has that name as well. Others, such as `cover.jpg` and e-books, keep theirs. A `.cue` in that folder that names the
  audio file gets the new name in its `FILE` line, and nothing else in it changes. **Ctrl+Z** gives the old names back, until you close
  the app. The log has them too.
- **Look up online…** in the tag editor searches at once, with the ASIN, ISBN, title or file name of the
  book. It asks one site, which you can choose: [Audnexus](https://audnex.us) for the audiobooks of
  Audible, [Yen Press](https://yenpress.com) or [Seven Seas](https://sevenseasentertainment.com). Only
  the words in the search field are sent, and the store for Audnexus.
- You choose the book and tick what to use, also the cover and the names of the chapters, which
  keep their times. If the book has no chapters or other ones, you can add or
  replace them with their times. If it is up to 10 percent longer or shorter than the one that was found, the times
  are estimates, so check a few of them. With a larger difference it is probably another edition, and they are not offered. Double-click a found value to change it first. A found cover can be saved as JPEG or
  PNG and made smaller.
- With several books, **Back** goes to the book before, with what you chose there. Another site or store
  is searched at once, and what was found before is still there when you return to it.
- With one book from a longer list, **Back** and **Next** go through the other books of the list without closing the
  lookup. What you use for them is saved at once.
- You can tick the chapters one by one, for example to keep your own name for one of them. If the book has no chapters,
  you can add only some of those that were found.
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
- Tags that many players do not read, such as `NARRATOR` or `SERIES INDEX`, are copied to where they look.

### The chapters of a book

- **The player** below the list plays from any place. The upper bar is the whole book, cut into its
  chapters. Each is as wide as it is long, only very short ones are a little wider so that you can see them. The bar below
  it is a close-up of one minute, where the gaps are pauses, so you can also be precise in a book of 20 hours. Click or drag
  in either of them. While it plays, the list follows to the next chapter.
- **To look around in the close-up,** turn the mouse wheel or drag with the middle button. With Ctrl, the wheel shows more or
  less of the book. While it is
  playing, the close-up follows the player until you look somewhere else. **Back to the player** in its corner or the play
  button brings you back.
- **Keys for the player:** the space bar plays and pauses, the left and right arrows go one second back and on, and `,` and
  `.` a tenth of a second. With Ctrl, the arrows go to the pause before or after.
- **The selected chapter** is always the one where the player is. Select another one, and the player goes to its start. You can
  still select several in the list, to delete them or change their names together. Keep the mouse on the bar of the book to see
  the name of the chapter there.
- **To go to a chapter,** click its flag in the close-up, or its name between the words.
- **To move the start of a chapter,** drag its flag in the close-up, or its name between the words. The flag jumps to pauses
  that are near, unless you hold Shift. The row of buttons below the player also changes the selected chapter: to the pause
  before or after, by a second or a tenth, to the best pause nearby, or to where the player is. That last one moves the
  chapter that starts nearest, so also the next one if the player is just before it. The last two make a
  new chapter where the player is, and delete the selected one. The right mouse button on a flag or a name deletes too.
- **The words of the reader** are below that: about five minutes before the player and ten after it, or more if the box has
  room for it, as far as something listened to them. They scroll along with the player. If you scroll away, they stay where they
  are until you click **Back to the player**, play again or go somewhere else. A line with `~` says how much is missing in between. Click a word to play from there, and drag the line
  above the box to make it higher. Select some words, and they become the name of the chapter, are added to it, or begin a
  new chapter. A double click selects a word and a third click its sentence, a click with Shift goes on to there, and Ctrl+C
  copies.
  **+ 30s more**, **+ 30s before** and **+ 30s from here** listen to that much more, or to what is left, with the model or
  service that you chose the last time in **Find by listening…**. Click it again to stop. It always listens from one longer
  pause to another, about 20 seconds or more. If the words that were there end in the middle of a sentence, it hears that
  sentence again as a whole. The new words end with a sentence too, if the model writes full stops and the times are known. With a model on this computer,
  and with the Whisper models at Groq and OpenAI, the time of every word is known. With other services it is an estimate, so
  the marked word can be a little off.
  With the right mouse button you can also transcribe the selected words, or the sentences that you see in the box, once more, or clear the
  transcript of the book. A click uses the model of the last time, and if you have more of them, they are in a menu beside
  it. It listens to whole sentences, but only replaces the words that you selected. The old words stay until the new ones are there, and undo brings them back.
  Chapters and names never change with that.
  The words are kept in the folder `transcripts` in the data folder, which you can delete at any time.
- **Snap all to pauses** moves all chapters to the pauses of your recording, for example after they came from the online
  lookup with estimated times. Locked chapters stay, and the others are fitted around them. The first chapter is always
  locked, because it starts with the book. With 5 chapters or more, it first tries to fit all of them together, which also
  works for the chapters of a recording that is longer or shorter, such as one with another introduction. If they do not
  match, each chapter goes to the best pause within 20 seconds. One that moves more than 5 seconds, unlike those around it,
  gets a warning sign. A chapter starts a quarter of a second before the first sound after the pause.
  The whole book is read only once: its pauses are kept in the folder `pauses` in the data folder, which you can delete at any
  time.
  A warning sign shows where there is no clear pause.
- **Chapters from a site or a file** have a warning sign until the app compared them with your recording. The chapter editor
  does that by itself: it looks for a pause at every start, and only those without one keep their sign. **Check books…**
  also says it if the chapters of a book were never compared, or do not seem to fit.
- **Find by listening…** makes chapters where the reader says something like "Chapter 5" or "Epilogue". The app
  listens to a few seconds after every long pause, so it finds nothing if the reader never announces chapters.
  It also writes the title that comes after the number, but only if at least half of the chapters have one. Otherwise it
  is probably the first sentence of the chapter. If the reader says the name before the number, the chapter begins at the
  name. A name without a number after the last chapter, such as that of an appendix, and a quote before the first one, which
  becomes "Epigraph", are also found by their long pauses, with a warning sign.
  Chapters that it is less sure of get a warning sign. Hover over the sign to see why. These remarks stay with the
  book, also in the list and in **Check books**, until you move or lock the chapter. There are two ways:
  - **On this computer,** free and private. The app runs one of the [Whisper](https://github.com/openai/whisper) models
    with [whisper.cpp](https://github.com/ggml-org/whisper.cpp). **Manage…** opens a window where you download,
    choose and delete the models and the programs that run them. Nothing is downloaded anywhere else. It shows for each one how many words it got wrong in OpenAI's own test in the language of the
    book, how long this book takes, and how much memory it needs. A star marks the one that suits your computer: Large turbo
    with a graphics card, and Small without one. English books use the version of Tiny, Base or Small that only knows
    English, because it hears that better. It comes along with the download. A long book can take from minutes to more than
    an hour, and without a graphics card the processor is busy all that time. Another model for whisper.cpp also appears
    there if you put it in the folder `speech` in the data folder, with a name like `ggml-dutch.bin`.
    **Runs on** shows what can do the work, and tests for about a second whether it really does:
    - The processor. Its program is 8 MB.
    - CUDA, 671 MB, for NVIDIA cards from the GTX 750 and the 900 series on. The 30 and 40 series need driver 528.33 or
      newer, the others 551.61.
    - Vulkan, 41 MB, for cards of every brand if their driver has Vulkan 1.2 and 16-bit storage. Some older graphics
      inside processors do not have that.

    What finds speech after music (1 MB) comes along with every download. On Linux, install whisper.cpp yourself first, with
    support for your card.
  - **Online,** with a key of your own at Groq, OpenAI, Google Gemini, DeepSeek or OpenRouter. This is quick, also on a
    slow computer, and usually costs a few cents. Short pieces of the book are sent there. The key is kept as plain
    text in `settings.ini`. Claude is not among them, because it does not take sound.
  - **At another address** that works like OpenAI (`/audio/transcriptions`), such as a server of your own.

  The window shows the time, memory, cost and privacy of what you chose. When a model is there for the first
  time, the app tests for some seconds how quick it is on your computer, and it learns from every book after that.
  While it listens, the window shows the text that the model hears and what it has found so far.

  Under **More options**, **Also listen for** takes more words that announce a chapter, such as "Letter" or "Canto". With **Chapter names** you can
  give it the names of the chapters, those that the book has now or for example from an e-book. It then listens for these
  names, also if they are misheard a little or if the reader only says the name, and writes them as they are in the list. If
  too few of them are heard, it goes by the numbers instead. It does not use the times that the book has now, so if those
  are almost right, checking the chapters is quicker. Without a list, the names that were heard get title case, unless
  the book is in another language than English.

  **If some are missing** chooses what happens when numbers are skipped, or when the last chapter is much longer than the
  others. The app can only say which ones, or search the whole part of the book where they should be, also with a larger
  model than the usual one. That finds chapters without a pause before them. If it hears no chapters at all, it looks for
  the places where speech begins again after music, with [Silero VAD](https://github.com/snakers4/silero-vad), and listens
  there. On Linux this needs `whisper-vad-speech-segments`, which is part of whisper.cpp.

  **What to do** can also check the chapters that a book already has. The app listens where each of them starts. If the
  reader says the name a little earlier or later, up to a minute away, the chapter moves there. Those that are right get
  locked, those that it could not hear get a warning sign, and names never change. If too few are heard, nothing changes.

  Near the end of the book it listens for words such as "This concludes" or "You have been listening to", and starts a
  chapter "End credits" there. It cannot find credits with only music.

  For several books at once, select them in the main list and choose **Find chapters by listening…** in the menu of the
  right mouse button. They are done one after another. After that you tick the books that get their new chapters.
  **Stop** keeps the books that were done, and you can go on with the others.

  If the book has chapters already, a window shows them beside those that were found, with what moves, what is new and
  what goes away. You can play both starts, and then use the new chapters or keep the old ones. For several books, that
  is **Compare…** or a double click on a book.

  **Get list** asks the service which models it has, and you can also type the name of a model. **Requests a minute** keeps
  the app under the limit of a free account.

  Prices and limits often change. The window says from when its prices are and has links to the pages of the service.
  Under **More options** you can fill in your own price and limits, which then count for that model.
  The prices of OpenRouter are looked up when you choose it, and Groq tells the app how much your account can do in a day.
- **Change names…** moves the names to other chapters, finds and replaces, removes characters, changes upper and lower
  case and numbers with a pattern, as many of these at once as you like. It changes the selected chapters if there are
  several, or all. In **Replace with**, `${}` counts, and `${start=10,increment=5,padding=3}` gives 010, 015 and so on, as
  in PowerRename. With a regular expression, `$1` is what its first group between `(` and `)` found, and `$0`
  or `$&` is all that was found. You choose with which chapter the numbers begin and end, and which ones in between are
  skipped. Voice puts a number
  before every chapter and leaves out what only repeats it. Keep the mouse on a name to see that, if it differs.
- **To change one name,** click it in the list while its chapter is selected, or double-click it.
- **Edit as text…** shows all names in one text with a line for each chapter, to change them there or to paste a list.
- **From a file…** takes the names from the table of contents of an e-book (EPUB without copy protection) or a list with
  one name on every line. A cue sheet, CSV or JSON file can bring the times too. You can also drop the file on the list.
- **Look online…** finds the names of the chapters in the printed book, in one of three ways:
  - **Open Library** is searched at once, but it only has the chapters of a few books.
  - **Ask** lets a model search the web, with your own key at Google Gemini, OpenAI, Claude, Groq or OpenRouter, which has
    the models of nearly every company. A key that you use for finding chapters by listening is there already. Only the
    title, author, narrator and series are sent. The models in the list can all search the web, and **See models…** opens the
    page of the service about them. A free account at Google cannot do this.
  - **Ask in the browser** needs no key. Google opens its search with AI, also without an account. For ChatGPT, Gemini, Claude
    and Perplexity the question is copied, so paste it there. Then copy the list and press **Paste the answer**.

  A model can make names up. So the pages that it used are below the names, and nothing changes before you press OK.
- The arrows for undo and redo also go through the changes of the chapters, and keep the steps of a book while you go through
  the list with **Back** and **Next**. **Undo all** brings back the chapters of the file.

### What is written for which player

All tags of the book are kept. These are added or written in another way, only in the converted file, and
follow when you change the title, author, series or part:

- **Voice:** the title as album, the author as artist, the narrator as composer, and `SERIES` with
  `SERIES-PART`. It plays Opus in `.m4b`, shows a part only together with a series, puts a number before every chapter and
  leaves out of its name what only repeats that number. The chapter list shows such a name when you keep the mouse on it.
- **Audiobookshelf:** in `.m4b` files, the publisher also as a tag with that name, and all genres in one tag with
  `;` between them. In `.opus` files each genre is a tag of its own. The date is only the year, because
  Audiobookshelf cannot use more, and the whole date is in `RELEASEDATE`. The app shows them as one.
- **Other players:** the title as title too, the author as album artist, and a sort order such as `Series 02 -
  Title`. Values that the book has already are not replaced. An `.m4b` file is also marked as an audiobook that plays without gaps.

## Fill in and check tags

- **Prepare…** does the whole routine for a new series in one go: it fills in from the files, looks the books up online,
  shrinks the covers and snaps the chapters to pauses. If several books are selected, it is about those, and otherwise about
  all. The first time you tick the steps and press **Start**. After that it starts by itself with the same steps, and
  **Stop** changes nothing. It only uses what is sure: clear matches, and only empty fields unless you chose other rules for
  the lookup. **Change…** beside a step has its settings, such as how the file names are read. At the end you see what still needs a look, together with the remarks of **Check books**. The whole run is one
  step to undo.
- **Change all books** has everything that works on many books at once, in the order in which you would do it for a new
  series. If several books are selected, it is about those and says how many. Every entry is one step that can be undone.
- **Fill in from files…** guesses the tags from the names of the files and their folders. Every book is a row with its file
  name, and what will be filled in is ticked. A click on a heading ticks the whole column. If the guess is wrong, select a
  part of a file name or folder in the list, such as the author, and press the button for that. The names of all books are then
  read in the same way. **Patterns that fit** says what the usual patterns would read from your files. A `/` stands for a folder. It also
  reads `metadata.json` (Audiobookshelf), OPF files (calibre), `desc.txt`, `reader.txt` and a cover next to the book. In a
  folder with several books, only files with the name of the book count.
- **Check books…** lists what may need attention: missing tags, small covers, missing volumes, typing errors, and what
  is different from the rest of a series. The column **Fix** shows the new value where the app knows one. Select some
  remarks, or press **Select all with a fix**, and **Fix** does them all in one step that can be undone. **Edit books…**
  opens all selected books at once. **What to check** turns checks on and off, and **Hide** is for a remark that is
  fine as it is. The app has no dictionary: it finds typing errors by comparing your books with each other.
- **Convert or shrink covers…** makes the covers of all selected books smaller with the same settings, and shows what they are
  now and what they become. Only those that get clearly smaller are ticked. Covers of 1500 pixels are sharp on a phone.
- **Snap chapters to pauses…** moves the chapters of all selected books to the pauses in their sound. Books where a chapter
  moved a lot, or whose chapters do not match the recording, are not ticked. **Compare…** shows the old and the new
  times, which you can change there, and plays both. The app keeps the pauses that it found, so the next time is quick.
- **Fill from previous** in the tag editor fills the empty fields from the volume before this one in the series, also from
  a book that you converted before. Keep the mouse on it to see which one. It is grey if none is known.
- In the online lookup, **Several sites** puts together what the sites say about the same recording. The button next to it
  chooses which sites. The most common value
  counts, or else that of the best match. The column **From** says which site has a result, and the list beside each value
  has what the other sites say. **Take everything from** prefers one site. The app remembers these choices for the
  next book, so a whole series can come from the same site, until you click **Forget**.
- **An ASIN or ISBN finds a book best.** If you know one, add it to the tags or type it in the lookup first. **Several
  sites** then also finds the book on sites that only know titles. The other way round, an ASIN or ISBN that one site
  has for a clear match is used to find the book on the others.
- **Look up all books…** does the lookup for many books. For every field you choose whether it is never filled, filled if
  it is empty or always replaced, and from which site. Below the books, you see what would change
  in the selected one, and what every site says about it. Your choices are kept for the next time. Books without a clear match are not ticked.

## The sites of the lookup

The app comes without sites. They are small Python files, called sources, in the folder `sources` with
the files of the app. For the sites in the table below, unpack `lookup-sources.zip` from the release there, or copy the
`.py` files from [sources](sources). If the lookup has no sites yet, it has a button that opens the folder.

| Site | What it is good for |
|---|---|
| Audnexus | The audiobooks of Audible, with chapters |
| AudioSilo | Another large list of audiobooks, with chapters |
| RanobeDB | Light novels, with their narrators |
| Hardcover | Books of all kinds. Needs a free key of your own |
| Yen Press, Seven Seas | The audiobooks of these publishers |
| Open Library | Chapter names of some printed books, for **Look online…** |

For Hardcover, make a key with the scope `read:catalog` in your account there. Then click the button with the sliders on the card of Hardcover in
the window with the plugins. The app keeps the key as plain text in `settings.ini`, so do not share that file.

The piece of a puzzle in the lower right corner of the app shows what is installed. Every site has a card with its
icon, what it is good for, the version and the status, and a button for its settings. **Open sources folder** makes the folder and opens it. **Check again** also finds files that you just put in the folder.

- When it starts, the app asks the update address of every source whether there is a newer version. If there
  is, it asks you first. After **Not now** it does not ask again for that version, but the piece of the puzzle
  stays orange. It is red if a source cannot be loaded.
- The settings of a site also say where its updates come from. You can put another `https` address there, such as that of
  your own version of the file. **Use the usual one** goes back to the address in the file. Right-click a card to open
  or copy the address.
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
[lookup.py](converter/online/lookup.py) that the file was written for. Write them as plain values, because the app reads them
without running the file. A source can build on another one with `from sources.sevenseas import SevenSeas`.

`about` is a short sentence and `icon` the `https` address of a small square picture, such as the favicon of the site. Both
are on the card of the source. Write them as plain values too. Without an icon, the card has the first letter.

`gives` has the names of the values that the site can have, and `"cover"` if it has covers. **Look up all books…** then only
offers the site for those. Without it, the site is offered for everything.

A source that needs a key or another setting lists it in `options`, and reads it with `self.option("key")`.

`Source` in [lookup.py](converter/online/lookup.py) lists what else a site can have, such as details from another page or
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
- Everything the app saves is in one folder next to it: `Audiothecary data` on Windows and
  `audiothecary-data` on Linux. It has the settings, your edits, the log, the lookup sources
  and what the lookup keeps. Move it along with the app. If there is a folder `Voice Audiobook Converter data`
  from before the app got its new name, it uses that one and leaves its name as it is. Files of older versions that
  are next to the app move into it at the first start. Where the app may not write there, it uses
  `%APPDATA%\VoiceConverter` on Windows or `~/.config/VoiceConverter` on Linux, and says so in the log.
- The log says what you did and what failed, and never has your keys. It is also saved, as `converter.log`.
  **Debug log** adds old and new values, the pages that were asked, the ffmpeg commands and their output and
  where the parts of a book were joined, for finding problems. It can be ticked while books are converted.
