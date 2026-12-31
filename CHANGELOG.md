# Changes

## 1.10

### ✨ New features

- **Words…** in **Find chapters by listening** is shorter and easier to change. Ten of its lines did the same, so they are one
  now, **Other titles**, and those for the credits and **Read by** are gone, because the app knows such sentences itself. Every
  word is a tag, and different ways to say the same are in one tag. Type a word and press Enter to add it. Words that you added
  before are still there.
  ([`da3ecc3`](https://github.com/Rinkerbel/Audiothecary/commit/da3ecc3))
- The words that come with the app always stay in the list now, so you also get the new ones of later versions. If you had removed
  one of them, it is back.
  ([`8bfd56e`](https://github.com/Rinkerbel/Audiothecary/commit/8bfd56e))
- **Export…** in **Words…** saves what you added to a language as a file, and **Import…** adds the words of somebody else to
  yours.
  ([`8bfd56e`](https://github.com/Rinkerbel/Audiothecary/commit/8bfd56e))
- Titles such as Final act, Glossary and Side story are now known in all 24 languages instead of only in English. Only the English words
  were tested with many books, so better ones for your language are welcome.
  ([`da3ecc3`](https://github.com/Rinkerbel/Audiothecary/commit/da3ecc3))
- The list in **Words…** has its labels and explanations in the language that you choose there. **Try it** shows the chapter that
  a sentence makes, and which of the words it was found by.
  ([`cb0d79e`](https://github.com/Rinkerbel/Audiothecary/commit/cb0d79e))
- **The end** in **Words…** now has the sentences that tell the app that the story is over, such as “End of …” and “This has been
  … production”. … stands for any words, so you can add those of other readers and languages. Small mistakes in them do not matter
  either.
  ([`f1e714d`](https://github.com/Rinkerbel/Audiothecary/commit/f1e714d))

### 🔧 Smaller changes

- A usual title or word for a chapter is also found if one letter of it was not heard right, such as Interlud or Chaptar 3.
  ([`da3ecc3`](https://github.com/Rinkerbel/Audiothecary/commit/da3ecc3))
- The numbers in **Words…** are complete now up to 99 for every language that comes with the app, and were compared with those of
  Unicode. That adds many in Arabic, Czech, Greek and Hindi, and septante, huitante and nonante in French. They can only be
  changed for a language that you added yourself.
  ([`3848b5e`](https://github.com/Rinkerbel/Audiothecary/commit/3848b5e))
- Every title can have a number, such as Intermission 2. That only worked for a few of them.
  ([`da3ecc3`](https://github.com/Rinkerbel/Audiothecary/commit/da3ecc3))
- In the chapter editor, a chapter that was not found has a dashed label with only its title, without "gone:" in front of it.
  ([`b2732f1`](https://github.com/Rinkerbel/Audiothecary/commit/b2732f1))
- The marked word in the transcript follows the voice more closely, with every speech model and most of all with Tiny,
  Large and Parakeet. Each model tells the time of a word wrong in its own way, so the app now knows by how much, and it
  looks at the sound around every word to see where it really begins. A word after a pause is marked when it is said: not
  during the pause, and not late if it begins softly, as with an s or an f. That also works where music plays under the
  voice, because the pauses are then found by the part of the app that tells speech from music. While a book plays, the
  mark moves on at the moment a word begins, not up to a twenty-fifth of a second later. Transcripts that you already
  have keep their times, until you transcribe a part again.

### 🐛 Fixes

- If you find chapters with a list of titles and the reader pauses between "Chapter One" and its title, the chapter starts at
  "Chapter One" now. It started a few seconds late, at the title.
- While the app listens, the list shows the right time for a chapter that has no pause before it. It could be up to half a minute
  early there. The chapters that you got in the end were right.
- The end of the story is also found if the reader says the credits over music, without a pause before them.
  ([`f1e714d`](https://github.com/Rinkerbel/Audiothecary/commit/f1e714d))
- While the app listens to a long stretch of a book, the bar shows it as one even gray part, no longer with darker and lighter
  stripes in it.
  ([`99afd16`](https://github.com/Rinkerbel/Audiothecary/commit/99afd16))
- With Ctrl and the mouse wheel, the sound in the chapter editor can show ten minutes again, instead of about two.
  ([`b2732f1`](https://github.com/Rinkerbel/Audiothecary/commit/b2732f1))
- If finding chapters goes on with a long search for missing ones, the time left shows it right away. It stayed at a few seconds
  for a while.
  ([`90a75e6`](https://github.com/Rinkerbel/Audiothecary/commit/90a75e6))
- Finding chapters by listening keeps a chapter that only has a name, such as Sunset Road, if your book has it at that place and the
  reader says it there. It was removed as not found. If your book does not have it yet, it is found after the last chapter with a
  number, with a warning to look at it.
  ([`da3ecc3`](https://github.com/Rinkerbel/Audiothecary/commit/da3ecc3))
- In a book that begins at a later number, such as chapter 4 in a second volume, the ones before it are not missing anymore if there
  is clearly no room for them. That takes at least five chapters to say, so with fewer it still looks for them.
  ([`14438e4`](https://github.com/Rinkerbel/Audiothecary/commit/14438e4))
- It no longer searches all of a long last part for more chapters if an ending such as an epilogue follows it and the pauses also
  say that there are none.
  ([`14438e4`](https://github.com/Rinkerbel/Audiothecary/commit/14438e4))
- While it listens, a chapter without a number, such as an intermission, is no longer in the list twice with a few seconds in between.
  ([`14438e4`](https://github.com/Rinkerbel/Audiothecary/commit/14438e4))
- If everything in a book was heard before, finding its chapters goes straight to the result again. A stretch in which nobody
  says much, such as music, was listened to again every time, so the window with the transcript opened for a moment, and after
  **Stop** it offered to go on with a search that was done.
  ([`9843bb2`](https://github.com/Rinkerbel/Audiothecary/commit/9843bb2))
- The window for finding chapters no longer grows for a moment, with an empty strip at the bottom, before it shows the result.
  ([`9843bb2`](https://github.com/Rinkerbel/Audiothecary/commit/9843bb2))
- While the app gets the next pieces of the book ready to listen to, the bar moves along. It stayed at 100% until then. When it
  listens again where words were left out, the window now says so.
  ([`f2d4815`](https://github.com/Rinkerbel/Audiothecary/commit/f2d4815))

## 1.9.1

### ⭐ Highlights

#### The app asks chatbots for you

**Press Ask, and the titles come into the list. There is nothing to copy and paste.**

<img src="https://raw.githubusercontent.com/Rinkerbel/Audiothecary/bceba9591e1baa62c2f136b39722a462862ac386/docs/1.9/ask.webp" width="800" alt="The app asks chatbots for you">

**Look online for chapter titles** can read the answers of chatbots by itself, so there is nothing to copy and paste. The pages of
  the chatbots stay hidden, and only show if a site asks for something that only you can do, such as a check that you are a person.
  This uses the web view of Windows, or else an installed browser such as Chrome, Edge, Firefox or
  LibreWolf. Every question begins in an empty profile, which is deleted after it. Some sites do not allow this and can block you.
  The window says for which, and asks once before it starts. **Open in browser** opens the chatbot in your own browser as before.
  While it searches, books, pages and letters fly around the mortar of the logo, and a check mark shows when it found something.
  ([`207bac0`](https://github.com/Rinkerbel/Audiothecary/commit/207bac0))

#### Find chapter titles online: a new window

**See which title each chapter gets, next to the one that it has now.**

<img src="https://raw.githubusercontent.com/Rinkerbel/Audiothecary/bceba9591e1baa62c2f136b39722a462862ac386/docs/1.9/titles-online.webp" width="800" alt="Find chapter titles online: a new window">

**Look online for chapter titles** has a calmer layout. Each list shows where it is from and how many chapters it has, in green
  if that fits your book, and the new titles are beside the ones that your chapters have now. Asking a chatbot is in one box
  below that, either without a key or with your own.
  ([`936024f`](https://github.com/Rinkerbel/Audiothecary/commit/936024f))

#### Titles that have no time yet

**Chapters that are still missing stay in the list until you find where they start.**

<img src="https://raw.githubusercontent.com/Rinkerbel/Audiothecary/bceba9591e1baa62c2f136b39722a462862ac386/docs/1.9/no-time-yet.webp" width="640" alt="Titles that have no time yet">

The chapter editor can list titles that have no time yet, as gray rows in their place: those of a list with more titles than your
  book has chapters, and those that listening did not find. Play the book and press **Starts here**, type the time, or let
  **Find all by listening…** look for them. They are kept with your edits, but never written into a file.
  ([`6497079`](https://github.com/Rinkerbel/Audiothecary/commit/6497079))

#### And also

- **Number format** in the chapter editor writes the numbers in all chapter titles as 1, 01, One or I in one go, or only in the
  selected ones. The rest of each title stays as it is, and words are in the language of the title, such as Kapitel Drei.
  ([`7f8288a`](https://github.com/Rinkerbel/Audiothecary/commit/7f8288a))

### ✨ New features

- If **Look online for chapter titles** has more titles than your book has chapters, **Find times by listening…** looks for them in
  the book, so that each one that the reader says gets a chapter. It works for lists from sites, from a model and for pasted ones.
  ([`1368063`](https://github.com/Rinkerbel/Audiothecary/commit/1368063))
- The first chapter can start later than the book: type a time, drag its flag or use the buttons for the player. What comes before
  it becomes a chapter called **Opening**, which goes away again if you move the first chapter back.
  ([`ab08684`](https://github.com/Rinkerbel/Audiothecary/commit/ab08684))

### 🔧 Smaller changes

There are more chatbots to ask for titles, and the question to them is better. The chapter editor shows in one column what a
  list from elsewhere changed, and a release only has the two apps to download.

<details>
<summary>All other smaller changes</summary>

- Releases only have two files to download, also 1.8 by now: the app for Windows and the app for Linux. The text of the
  release ends with links to the source of the parts in it.
  ([`c7d3654`](https://github.com/Rinkerbel/Audiothecary/commit/c7d3654))
- The question for a chatbot about the titles of the chapters says where to look and when a list is good enough, so the answer
  should be “Not found” less often. In the browser, the chatbot then also says why.
  ([`4ad4177`](https://github.com/Rinkerbel/Audiothecary/commit/4ad4177))
- There are more chatbots to ask in the browser for the titles of the chapters: Lumo, Duck.ai, Brave and Bing are new, next to
  Gemini, ChatGPT and Google. All of them work without signing in, and all but Gemini open with the question filled in. Claude and
  Perplexity are gone, because they only answer if you are signed in.
  ([`9a0fca3`](https://github.com/Rinkerbel/Audiothecary/commit/9a0fca3))
- The list of what was found says which chatbot an answer is from. If a chatbot did not find the chapters, that is in the list
  too, with the reason. The question now also asks for the numbers of the chapters, and they are always written like “Chapter 3: The Storm”.
  ([`5645d8f`](https://github.com/Rinkerbel/Audiothecary/commit/5645d8f))
- **Look online for chapter titles** can also ask DeepSeek and Grok with your own key. For DeepSeek, it is the same key as for finding
  chapters by listening.
  ([`523aefd`](https://github.com/Rinkerbel/Audiothecary/commit/523aefd))
- The window for sites that check for a person also works with Firefox and LibreWolf. On Windows, it uses an installed browser if
  there is no web view.
  ([`207bac0`](https://github.com/Rinkerbel/Audiothecary/commit/207bac0))
- The column that shows what is different from before is now also there for titles and chapters from a site, a file or a chatbot, and
  after **Snap all to pauses**. You chose those from a list yourself, so only chapters that do not start at a pause get a warning sign.
  ([`d15a01a`](https://github.com/Rinkerbel/Audiothecary/commit/d15a01a))
- **Look online for chapter titles** is about titles, so the chapters that your book has keep their times. If it has no chapters yet,
  or only one, it can get those times too. Lists that bring them say so, and the table shows when each chapter starts.
  ([`4148a93`](https://github.com/Rinkerbel/Audiothecary/commit/4148a93))
- The button **Look online…** beside the chapters is now called **Find titles online…**, because the tag editor also has
  **Look up online…** for the whole book.
  ([`a33ce1e`](https://github.com/Rinkerbel/Audiothecary/commit/a33ce1e))
- While it listens for titles that are already known, the window shows all of them from the start, and each one gets its time once it is
  heard. If it checks the chapters that your book has, they are in the list and on the bar with their own times, with a green sign for each
  one that is right and a warning sign where the title was not heard.
  ([`e185dc9`](https://github.com/Rinkerbel/Audiothecary/commit/e185dc9))
- The menus for the speech model in **Transcribe again** and for the site that a tag comes from mark your choice with a dot, like the
  other menus in which only one thing can be chosen.
  ([`1767a73`](https://github.com/Rinkerbel/Audiothecary/commit/1767a73))

</details>

### 🐛 Fixes

Titles that were found online go to the chapters that they belong to, a list of titles is always used or the window says why not,
  and books whose first chapter starts later than 0:00 can be converted.

<details>
<summary>All fixes</summary>

- If you add files from a phone and choose no folder to copy them to, the app keeps saying that nothing was copied. Before, that
  text was gone at once.
  ([`933308d`](https://github.com/Rinkerbel/Audiothecary/commit/933308d))
- Titles that only write the number in another way, such as **Chapter 1** for **Chapter One**, no longer count as a change. Your book
  keeps its own way, in **Look online for chapter titles**, after listening and with chapters from a site or a file.
  ([`22ddbbf`](https://github.com/Rinkerbel/Audiothecary/commit/22ddbbf))
- After listening, the column that shows what is different could be empty, if chapters only moved by less than you can hear.
  ([`d15a01a`](https://github.com/Rinkerbel/Audiothecary/commit/d15a01a))
- A book whose first chapter does not start at 0:00 could not be converted to M4B. It gets a chapter **Opening** at 0:00 now.
  ([`ab08684`](https://github.com/Rinkerbel/Audiothecary/commit/ab08684))
- **Look online for chapter titles** puts each title on the chapter that it belongs to. A list without the opening credits no longer
  moves all titles up. It compares the titles and the chapter numbers, so it also works if the list has no numbers or other ones.
  Chapters that are not in the list keep their title, and the window says how many. If a list has no numbers, your chapters keep
  theirs. If your chapters have no titles to compare, the list is filled in from the first chapter on. After **OK**, the titles go
  straight into the chapter editor.
  ([`a0a0c0e`](https://github.com/Rinkerbel/Audiothecary/commit/a0a0c0e))
- **OK** in **Look online for chapter titles** did not always use the list. If your book has no chapters or only one, a list with
  times that fit now brings all its chapters. If only titles can be used, or nothing at all, the window says so before you press
  **OK**, and the chapter editor says afterwards how many titles were filled in.
  ([`4114984`](https://github.com/Rinkerbel/Audiothecary/commit/4114984))

</details>

## 1.8

> **Good to know before you update**
>
> - **Convert** always converts now. To only write tags, use **Update files**.
> - New books go into the folder `Audiothecary` in your documents, unless you chose a folder yourself.
> - The lookup sources for Yen Press and Seven Seas have moved. If you use them, get them once from [audiothecary-extra-sources](https://github.com/Rinkerbel/audiothecary-extra-sources).

### ⭐ Highlights

#### Fill in from files: a new window

**See at once what the app reads in your folders and file names, and what changes in each book.**

<img src="https://raw.githubusercontent.com/Rinkerbel/Audiothecary/39d6f1d88060c5d2646fccc9d60559adb2dabcb8/docs/1.8/fill-in.webp" width="800" alt="Fill in from files: a new window">

**Fill in from files** has a new window. The folders and the file name are at the top, with below each part what it was read
  as, and you can select any part of them. Each book has a line with its values: what is new is bold, with the old value small
  below it. You can edit every cell as in the list of books, and leave out a book or a field with one click. The cover,
  the description and what else is in files next to a book are below the list, and can be changed there too.
  ([`cf95647`](https://github.com/Rinkerbel/Audiothecary/commit/cf95647))

#### Larger covers

**Covers of paper books use all the room that there is.**

<img src="https://raw.githubusercontent.com/Rinkerbel/Audiothecary/39d6f1d88060c5d2646fccc9d60559adb2dabcb8/docs/1.8/covers.webp" width="480" alt="Larger covers">

Covers that are higher than wide, such as those of paper books, are larger in the library. Beside the list, a blurred
  copy of the cover fills the empty space around it.
  ([`c556176`](https://github.com/Rinkerbel/Audiothecary/commit/c556176))

#### The online lookup works right away

**Five lookup sources come with the app, so there is nothing to install first.**

<img src="https://raw.githubusercontent.com/Rinkerbel/Audiothecary/39d6f1d88060c5d2646fccc9d60559adb2dabcb8/docs/1.8/sources.webp" width="640" alt="The online lookup works right away">

The app comes with five lookup sources: Audnexus, AudioSilo, Open Library, RanobeDB
  and Hardcover, which needs your own free key. Those for Yen Press and Seven Seas are now in
  [audiothecary-extra-sources](https://github.com/Rinkerbel/audiothecary-extra-sources). If you have them already, they keep
  working. Get their new versions there once, so that the app finds later updates at the new place.
  ([`d0ada41`](https://github.com/Rinkerbel/Audiothecary/commit/d0ada41))

#### And also

- Adding many books is several times as fast, and the window no longer stands still while it happens.
  ([`40eb91a`](https://github.com/Rinkerbel/Audiothecary/commit/40eb91a))
- **Convert** always converts now, and **Update files** only writes tags. The buttons count the books that they really do
  something for, and are grey with the reason if there are none. A converted book is only converted again with **Allow
  overwriting**. Before it starts, the app says which books are left out and which ones have open remarks.
  ([`bbdc639`](https://github.com/Rinkerbel/Audiothecary/commit/bbdc639))

### ✨ New features

#### Follow the whole book while it listens

**One bar shows the whole book, with every chapter as soon as it is found.**

<img src="https://raw.githubusercontent.com/Rinkerbel/Audiothecary/074f74a3b7c2f32d920055447368dc62fc2d90e3/docs/1.8/listening.webp" width="800" alt="Follow the whole book while it listens">

While it finds chapters by listening, a bar shows the whole book: where the model listens now and will listen next, what
  it has heard, and every chapter as soon as it is found. The chapters also have their own list, with the ones that are not
  heard yet in between. New numbers are the words, how busy the graphics card or the processor is, and what a site costs so
  far. Point at a chapter on the bar for its title. While it looks for the pauses, it only shows the time that is left and
  how busy the processor is.
  ([`6911240`](https://github.com/Rinkerbel/Audiothecary/commit/6911240))

#### Go through what is different

**Listen to each chapter that changed, and keep the new one or put the old one back.**

<img src="https://raw.githubusercontent.com/Rinkerbel/Audiothecary/39d6f1d88060c5d2646fccc9d60559adb2dabcb8/docs/1.8/differences.webp" width="800" alt="Go through what is different">

When listening finds other chapters than the book has, you go through the differences in the chapter editor, with the
  player and the close-up, also for one of several books. A bar shows what moved, has another name, is new or was not
  found, and each of those can stay or go back. This replaces the window that only played the old and the new start.
  ([`c1cf69d`](https://github.com/Rinkerbel/Audiothecary/commit/c1cf69d))

#### What was heard in several books

**The chapters that need a look are on top, with the reason.**

<img src="https://raw.githubusercontent.com/Rinkerbel/Audiothecary/39d6f1d88060c5d2646fccc9d60559adb2dabcb8/docs/1.8/several-books.webp" width="800" alt="What was heard in several books">

What was heard in several books now has a window of its own. Each book can be opened to see its chapters: those that need a
  look are on top with the reason, and the others are below a line that you can open. Double-click one to hear it in the
  chapter editor. Afterwards its remark is gone, and the next one is selected.
  ([`48517da`](https://github.com/Rinkerbel/Audiothecary/commit/48517da))

#### Verified chapters

**A green box means that a chapter is right, and finding chapters leaves it alone.**

<img src="https://raw.githubusercontent.com/Rinkerbel/Audiothecary/39d6f1d88060c5d2646fccc9d60559adb2dabcb8/docs/1.8/verified.webp" width="800" alt="Verified chapters">

Locked chapters are now called verified, which says that their start and title are right. They have a green box,
  and the box at the top of the column is for all of them at once. Finding chapters by listening leaves them alone too, also for
  several books, as **Snap all to pauses** does, and it is kept with the book. **It is right** verifies a chapter, and so does
  listening if it hears the title where the chapter already is. The first chapter is then verified too.
  ([`2028b9e`](https://github.com/Rinkerbel/Audiothecary/commit/2028b9e))

#### A welcome page

**The app can set up finding chapters by listening for you, with the model that fits your computer.**

<img src="https://raw.githubusercontent.com/Rinkerbel/Audiothecary/39d6f1d88060c5d2646fccc9d60559adb2dabcb8/docs/1.8/welcome.webp" width="420" alt="A welcome page">

The first start has a welcome page, with links to the readme and the wiki. It can set up finding chapters by listening: it
  recommends a model for your computer, says how large the download is, and then tests how quick it is. You can also do that later.
  ([`521b772`](https://github.com/Rinkerbel/Audiothecary/commit/521b772))

#### And also

- After listening to several books, the box above the ticks ticks or unticks all of them at once. The windows that snap
  chapters or shrink covers of many books have it too.
  ([`c1cf69d`](https://github.com/Rinkerbel/Audiothecary/commit/c1cf69d))
- Every way of finding or checking chapters shows its changes in the same way: each one has a warning sign, and the bar
  below the close-up asks whether it is right. A title that was not heard can be changed or its chapter deleted there.
  ([`2028b9e`](https://github.com/Rinkerbel/Audiothecary/commit/2028b9e))
- For edited books that are not converted yet, **Update files** asks whether to make a copy with the new tags or to write
  them into the original. Books that the app converted get them right away, wherever they are, also if they took the place of
  their originals and **Save to** is something else now.
  ([`bbdc639`](https://github.com/Rinkerbel/Audiothecary/commit/bbdc639))
- **Linux:** the app downloads the program for finding chapters by listening itself, for the processor and for graphics cards
  with Vulkan, as on Windows. You no longer have to install whisper.cpp. If you did, it is still used, and only CUDA needs it.
  ([`fa395d1`](https://github.com/Rinkerbel/Audiothecary/commit/fa395d1))
- You can turn each lookup source off under **Plugins**. The app then no longer asks that site.
  ([`d0ada41`](https://github.com/Rinkerbel/Audiothecary/commit/d0ada41))
- **Fill in from files** reads many more ways of naming without a pattern: folders such as Author/Series/Book, names
  as shops and other programs write them, with or without the series, its part, the year and who reads it, in English,
  German, Dutch, French and Spanish. All books are read together, so a writer that one name is sure of is found in the
  others too, and if most names have the writer in front or behind, the others are read the same way. A part of a name
  that could be two things is left out instead of guessed, and a double click selects it whole, so that you can say what
  it is. Collections with folders such as (Writer)/Series/Volume 04 {Reader} are read too, with several readers,
  and "SoT 03" in the folder "Sword of Truth" gets the series in full.
  ([`964a547`](https://github.com/Rinkerbel/Audiothecary/commit/964a547))
- Reading names without a pattern also uses what the app remembers: the writers and the series of the books in the list and
  of all books that it has seen. A part of a name that is one of them is no longer left out, also if it is written as
  "Holt, Maren", or with one wrong letter in a long name.
  ([`30897da`](https://github.com/Rinkerbel/Audiothecary/commit/30897da))
- **A search for chapters that you stopped** says so. The list of books and the window for several books show how many
  chapters it found, such as "12 so far", and the button in the chapter editor is **Go on listening…** until it is finished.
  You can go on with another model too, which then only listens to the rest, or to everything if you untick that.
  **Check books…** has a remark about it, from which you can go on.
  ([`606dd1c`](https://github.com/Rinkerbel/Audiothecary/commit/606dd1c))
- **Learned times…** in the window **Speech models** shows what the app measured on your computer to tell how long listening
  takes, and what it learned from the books that you listened to. You can forget one of them or all, such as after you
  changed something in your computer.
  ([`793ccb2`](https://github.com/Rinkerbel/Audiothecary/commit/793ccb2))
- **BYOE, free**, your own ears, also works for several books. They come one after the other in one window, and while you listen,
  the app already finds the pauses of the next ones.
  ([`60881c9`](https://github.com/Rinkerbel/Audiothecary/commit/60881c9))
- The window that listens to several books shows with an icon which book it works on and which are done, also after you stop it.
  Books of which everything was heard before have their number of chapters before you press **Start**, and take no time.
  ([`60881c9`](https://github.com/Rinkerbel/Audiothecary/commit/60881c9))

### 🔧 Smaller changes

#### A quicker model without a graphics card

**Without a graphics card, Parakeet is now recommended: several times as quick as Small, with fewer mistakes.**

<img src="https://raw.githubusercontent.com/Rinkerbel/Audiothecary/39d6f1d88060c5d2646fccc9d60559adb2dabcb8/docs/1.8/models.webp" width="640" alt="A quicker model without a graphics card">

Without a graphics card, or with only the one in the processor, **Parakeet** is now the recommended speech model instead of
  Small: it is several times as quick and makes fewer mistakes. For languages that it does not know, that is still Small. With a
  separate graphics card that has more than about 2.3 GB of memory, Large turbo is recommended, and Parakeet has half a star.
  ([`793ccb2`](https://github.com/Rinkerbel/Audiothecary/commit/793ccb2))

#### Check books says what to do

**Remarks are sorted by what to do about them, with what the app can fix for you first.**

<img src="https://raw.githubusercontent.com/Rinkerbel/Audiothecary/39d6f1d88060c5d2646fccc9d60559adb2dabcb8/docs/1.8/check-books.webp" width="800" alt="Check books says what to do">

**Check books** has headers that say what to do: what can be fixed for you comes first, then what needs your check, what is
  not finished, missing data and missing books. In the other order there is a header for every book. The headers can be closed
  like in the library, and a selected one stands for everything below it.
  ([`36fce3f`](https://github.com/Rinkerbel/Audiothecary/commit/36fce3f))

#### And also

The windows for listening and for the speech models are calmer and explain their choices better, with closer guesses of how
  long it takes. New books go into a folder `Audiothecary` in your documents. Editing in the table works more like in
  Windows, and the online lookup has simpler buttons.

<details>
<summary>All other smaller changes</summary>

- The window that listens to several books is smaller before it starts, and has a size of its own while it listens. What it
  does now is in the line of the book. The button after a stop is **Listen to the rest**, and the remarks there
  change along with what you solved in the results.
  ([`60881c9`](https://github.com/Rinkerbel/Audiothecary/commit/60881c9))
- **Speech models** has one line for each kind of program. If several graphics cards can do the work, you choose one below it.
  ([`793ccb2`](https://github.com/Rinkerbel/Audiothecary/commit/793ccb2))
- **Test speed** is only there for models that were not measured yet, and the card with the time keeps its size,
  as does the window if you choose something else under **Runs on**.
  ([`a11a940`](https://github.com/Rinkerbel/Audiothecary/commit/a11a940))
- New books go into the folder `Audiothecary` in your documents, by author and series, and no longer into a folder
  `Converted` beside the first book that you added. What a book does not have is left out, so one without a series goes into
  the folder of its author. A folder that you chose yourself stays, and so do books that are in a folder `Converted` already.
  ([`e833edc`](https://github.com/Rinkerbel/Audiothecary/commit/e833edc))
- The line at the bottom of the chapters only says what happened and never takes more than one line. **Snap all to pauses**
  says there in plain words why chapters did not move, and the list no longer turns gray for a moment.
  ([`deb2377`](https://github.com/Rinkerbel/Audiothecary/commit/deb2377))
- The buttons for chapters to look at say in their tooltips what they do to this chapter, with its times and titles.
  ([`2028b9e`](https://github.com/Rinkerbel/Audiothecary/commit/2028b9e))
- What a chapter is called is now its title everywhere in the app, and no longer its name, as in other apps for audiobooks.
  ([`2028b9e`](https://github.com/Rinkerbel/Audiothecary/commit/2028b9e))
- A long description gets more room in the details below the table: it is as wide as the other details allow. In the
  library, the cover beside the list is as large as there is room for. Drag the line beside or above the description for
  another size, and double-click that line to go back.
  ([`d675952`](https://github.com/Rinkerbel/Audiothecary/commit/d675952))
- A description gets all the room in the table that the other columns do not need, and always enough for a few words.
  Columns that you made wider or narrower yourself keep their width. In the library it goes on over two or three lines.
  ([`21c73f6`](https://github.com/Rinkerbel/Audiothecary/commit/21c73f6))
- The menu of a right click on books also has **Convert**, **Update files**, **Prepare…**, **Check…** and **Convert or
  shrink cover…**, for one book or for all that are selected.
  ([`21c73f6`](https://github.com/Rinkerbel/Audiothecary/commit/21c73f6))
- The settings of a lookup source say in a readable way where its updates come from, such as "GitHub: someone/thing,
  sources/x.py".
  ([`cc1f552`](https://github.com/Rinkerbel/Audiothecary/commit/cc1f552))
- The list and the details show the name of a language, such as English, also if a file only has its code, such as eng. The
  file keeps what it has.
  ([`cc1f552`](https://github.com/Rinkerbel/Audiothecary/commit/cc1f552))
- The online lookup has simpler buttons. **Next** uses what is ticked and goes on to the next book, **Finish** uses it and
  closes the window, and **Skip** goes on without using anything. **Cancel** only leaves out the page that you see: what you
  used for the books before it stays.
  ([`2010cbc`](https://github.com/Rinkerbel/Audiothecary/commit/2010cbc))
- When you add a book that the app knows already, one click on **Fill in** gives it what it lacks: the title, series, names,
  chapters, cover and other tags. If you edited it before in another place, **Use those edits** takes them over. You can undo
  both. The window **Copy metadata from…** is gone, and **Remembered books…** is below the log.
  ([`cf95647`](https://github.com/Rinkerbel/Audiothecary/commit/cf95647))
- **Fill in from files** also reads the files that **Export metadata…** makes, next to a book or in the folder around it. If the
  name of a book says something else than such a file or a metadata.json, you choose which of them goes first.
  ([`cf95647`](https://github.com/Rinkerbel/Audiothecary/commit/cf95647))
- Chapters of another version of a book are only offered if it is about as long, because their times are wrong otherwise.
  ([`cf95647`](https://github.com/Rinkerbel/Audiothecary/commit/cf95647))
- Editing in the table works more like renaming in Windows. A click on a highlighted book no longer opens a field right
  away: click a cell to choose it, and click it once more to edit it. A double click still opens the book.
  ([`cb89e98`](https://github.com/Rinkerbel/Audiothecary/commit/cb89e98))
- Editing a cell of the table with a click or F2 no longer selects the whole text, so what you type is added to it. The
  cursor is where you clicked, or at the end after F2.
  ([`cb89e98`](https://github.com/Rinkerbel/Audiothecary/commit/cb89e98))
- Editing hundreds of books at once, and undoing that, no longer makes the window wait for seconds.
  ([`40eb91a`](https://github.com/Rinkerbel/Audiothecary/commit/40eb91a))
- Finding chapters by listening is faster when the model leaves out sentences: it listens to all of those spots in one go.
  ([`40eb91a`](https://github.com/Rinkerbel/Audiothecary/commit/40eb91a))
- The first guess of how long listening takes is closer, and fits more kinds of computers. It now looks at the number of
  cores of the processor, at how strong an NVIDIA card is, and at the length of the book. When one model was tested, the
  guesses for the others follow from it better. Very long books got a guess that was too high.
  ([`6d4ee7a`](https://github.com/Rinkerbel/Audiothecary/commit/6d4ee7a))
- The window for finding chapters by listening is calmer: every drop-down list keeps its length, whatever is chosen.
  **Keep the starts, and only listen for the names** is now called **Only listen for the titles**, and your own ears are
  called **BYOE, free**.
  ([`fa9a30b`](https://github.com/Rinkerbel/Audiothecary/commit/fa9a30b))
- While it listens, there is one time left, for everything. The line about the step no longer has a second one.
  ([`1d33af1`](https://github.com/Rinkerbel/Audiothecary/commit/1d33af1))
- The time left no longer jumps up and down while it listens. It ignores a short peak and glides to a new time.
  ([`bcc913f`](https://github.com/Rinkerbel/Audiothecary/commit/bcc913f))
- While it listens, the time left counts every second, also above a minute. When it has to go up or down, it does that slowly at
  first and at the end.
  ([`fbd7514`](https://github.com/Rinkerbel/Audiothecary/commit/fbd7514))
- **Speech models** shows how well a model hears 24 languages instead of 8, ranked from top to bottom. Nothing jumps any
  more when you go from one model to the next, and the card about the version is gone.
  ([`4ad9b16`](https://github.com/Rinkerbel/Audiothecary/commit/4ad9b16))
- Every length of time from 60 minutes on is in hours and minutes, such as "1 h 6 min", in the whole app. Some places wrote
  "66 min" or "1.5 h".
  ([`4ad9b16`](https://github.com/Rinkerbel/Audiothecary/commit/4ad9b16))
- Testing the speed of one model shows how far it is, in a place of its own, so the list of models is no longer squeezed.
  ([`4ad9b16`](https://github.com/Rinkerbel/Audiothecary/commit/4ad9b16))
- The window for finding chapters by listening says below **What to do** and **Chapter titles** where each choice listens, what
  it can change and when to use it. The choices have clearer names: **Search the whole book for chapters**, or
  for the titles that it has now, **Check the chapters where they are now** and **Only listen for the titles**. A link below
  them opens a flowchart that shows which one to choose.
  ([`c1cf69d`](https://github.com/Rinkerbel/Audiothecary/commit/c1cf69d))
- After listening, a name that says the same as the one in the book is no difference any more, such as "Chapter One" and
  "Chapter 1", or "Epilogue" and a misheard "Epilog". The name in the book stays then.
  ([`c1cf69d`](https://github.com/Rinkerbel/Audiothecary/commit/c1cf69d))
- A right click on **+ 30s from here**, or on the other small buttons in the transcript, lets you choose the speech model. The
  model that you clicked last there is used from then on, until you search for chapters with another one.
  ([`892a3c8`](https://github.com/Rinkerbel/Audiothecary/commit/892a3c8))
- The icons on buttons and beside texts are drawn again for every size and every scale of the screen, so they are sharp
  everywhere. Before, most of them were small pictures that were made larger or smaller.
  ([`355336f`](https://github.com/Rinkerbel/Audiothecary/commit/355336f))
- On Linux with Wayland, the app adds itself to the menu of the desktop when it starts. The taskbar needs that to show its icon.
  ([`355336f`](https://github.com/Rinkerbel/Audiothecary/commit/355336f))
- A converted book that you edit is **Tags changed** until its file has the edits or you take them back, also after a new
  start. Books that are converted show the warning sign for remarks too.
  ([`bbdc639`](https://github.com/Rinkerbel/Audiothecary/commit/bbdc639))
- The text at the top right says how much smaller all books get. Once all of them are converted, it has the real size.
  ([`bbdc639`](https://github.com/Rinkerbel/Audiothecary/commit/bbdc639))
- A book in several files is also joined on its own if only the names say that it is one, such as "Some Tale 1.mp3" and
  "Some Tale 2.mp3" in the folder "Series 01 - Some Tale", also if each file is many hours long. The same files in a folder
  without the number of a volume stay apart, because they can be a series.
  ([`292dfd6`](https://github.com/Rinkerbel/Audiothecary/commit/292dfd6))
- The app now tells the lookup sites that it is Audiothecary. Before, it said that it was a browser. If a site wants to see a
  person, you can still pass its check in the small window.
  ([`d0ada41`](https://github.com/Rinkerbel/Audiothecary/commit/d0ada41))
- While it finds chapters in several books, a larger window gives its room to the transcript and the chapters, and you can
  drag the line above them to divide it. The list no longer says which model a book was begun with,
  and the ticks are with the results.
  ([`73c4bac`](https://github.com/Rinkerbel/Audiothecary/commit/73c4bac))
- In **Check books**, **Ignore** replaces **Hide**. Ignored remarks are in a closed list at the bottom, where you can take
  them back. **Mark as fixed** is gone: double-click a remark about chapters to open the chapter editor at the first
  chapter that needs a look, and **It is right** there solves it. That now also works for one that is very long or very short.
  ([`a65dad8`](https://github.com/Rinkerbel/Audiothecary/commit/a65dad8))
- An arrow in the heading of the list closes or opens all headers at once, in **Check books** and in the results of several
  books. Alt+click or Shift+click on another arrow does the same for all headers like that one.
  ([`ccbfee4`](https://github.com/Rinkerbel/Audiothecary/commit/ccbfee4))
- In **Check books** and in the results of several books, the line that sums it up is below the list, as in most windows.
  ([`2501621`](https://github.com/Rinkerbel/Audiothecary/commit/2501621))
- In the results of several books, counts are words, so that they do not look like the numbers of chapters.
  ([`a65dad8`](https://github.com/Rinkerbel/Audiothecary/commit/a65dad8))
- Menus with checkboxes stay open after a click, such as **What to check** and the columns of the list.
  ([`a65dad8`](https://github.com/Rinkerbel/Audiothecary/commit/a65dad8))
- The window with only the chapters of a book also has the buttons for undo and redo.
  ([`a65dad8`](https://github.com/Rinkerbel/Audiothecary/commit/a65dad8))
- If everything in a book was heard before, finding its chapters again goes straight to the result, also for several books.
  ([`73c4bac`](https://github.com/Rinkerbel/Audiothecary/commit/73c4bac))
- Finding chapters by listening no longer listens between verified chapters that follow each other, such as 4 and 5, so it is
  done sooner. It still looks where a number is missing, before the first verified chapter and after the last one.
  ([`6805407`](https://github.com/Rinkerbel/Audiothecary/commit/6805407))
- **For running the app from the code:** `Start Audiothecary` replaces the files `Start on Windows` and `Start on Linux`. It opens
  a menu that starts the newest version, a branch, a tag, a pull request or your own code, with your real data, data for
  development or temporary data. It works with keys and with the mouse, shows what is running, the commits, what merges
  without conflicts and what is new, and can add a shortcut. Your list and settings stay where they are.
  ([`a572b84`](https://github.com/Rinkerbel/Audiothecary/commit/a572b84))

</details>

### 🐛 Fixes

Better titles and fewer false warnings when chapters are found by listening, **Update files** works with more books from other
  programs, and on Linux the theme button, the icon in the taskbar and the window for finding chapters are right again.

<details>
<summary>All fixes</summary>

- Finding chapters by listening leaves out what some readers say about the book at every chapter, such as "Chapter 3 of Alice
  in Wonderland by Lewis Carroll. This LibriVox recording is in the public domain." It ended up in the titles, and the first
  chapter could be missed because of it. The real title is used, also if it comes after the number is said again.
  ([`47e7c15`](https://github.com/Rinkerbel/Audiothecary/commit/47e7c15))
- If fewer than three chapters are heard in a book, the app says so, and no longer that no numbers were heard.
  ([`47e7c15`](https://github.com/Rinkerbel/Audiothecary/commit/47e7c15))
- Finding chapters by listening no longer replaces titles such as "Intro - Opening Credits" with "Opening" or "End credits".
  Nobody says such titles, so those in the book stay, and they get no warning sign for not being heard.
  ([`2028b9e`](https://github.com/Rinkerbel/Audiothecary/commit/2028b9e))
- When the author and the narrator are swapped, **Check books** says so once, and no longer also that the author differs from
  the rest of the series.
  ([`bbdc639`](https://github.com/Rinkerbel/Audiothecary/commit/bbdc639))
- The warning about a swapped author and narrator is no longer missing for books with more than one year in their copyright,
  such as "©2006; 2010". The button that swaps them now also shows when such a book is among the selected ones.
  ([`95a53d0`](https://github.com/Rinkerbel/Audiothecary/commit/95a53d0))
- The transcript no longer says "Prologue" four times where the reader says it once, after music for example. In transcripts
  that have this already, it goes away when you open the book.
  ([`892a3c8`](https://github.com/Rinkerbel/Audiothecary/commit/892a3c8))
- **Update files** no longer fails with "tags differ (ALBUMARTIST)" when it makes a copy of a book from another program
  whose album artist is the same as its author.
  ([`cf392b5`](https://github.com/Rinkerbel/Audiothecary/commit/cf392b5))
- Scrolling a long text or a list no longer leaves small bits of its border behind. In the online lookup, there are no
  parts of letters any more beside the current description, and the menu with the sites opens at its button instead of
  below the whole description.
  ([`c31fd35`](https://github.com/Rinkerbel/Audiothecary/commit/c31fd35))
- The explanations in the encoder settings are no longer cut off when **Advanced** is open or the window is made lower.
  ([`18034c0`](https://github.com/Rinkerbel/Audiothecary/commit/18034c0))
- Switching between the table and the library keeps all selected books selected, and no longer only the first one.
  ([`7e12460`](https://github.com/Rinkerbel/Audiothecary/commit/7e12460))
- **Remembered books** no longer shows the single files of a book that was joined from them.
  ([`cf95647`](https://github.com/Rinkerbel/Audiothecary/commit/cf95647))
- When chapters are found by listening, the first word of the story no longer ends up in the title of the chapter, as in
  The Pool of Tears "'Curiouser. A title with a quote in it, such as The Man Called "Fox", keeps both quotation marks.
  ([`11c8e6e`](https://github.com/Rinkerbel/Audiothecary/commit/11c8e6e))
- **With your own ears**, the suggested name counts on from any chapter before it, also from one with a title. After
  "Chapter 2: The Pool of Tears" it is "Chapter 3", and no longer "Chapter 1".
  ([`e9a565d`](https://github.com/Rinkerbel/Audiothecary/commit/e9a565d))
- Temporary folders with sound that a crash left behind are removed when the app starts, after three days.
  ([`3559a9c`](https://github.com/Rinkerbel/Audiothecary/commit/3559a9c))
- **Fill in from files** shows which part of a file name is selected. The cell around it got the same colour, which hid
  the selection.
  ([`3cb4eda`](https://github.com/Rinkerbel/Audiothecary/commit/3cb4eda))
- **Linux:** the button for the light and the dark theme works on every desktop. On some, such as COSMIC, the app was always
  light, and it did not follow the theme of the system there either.
  ([`355336f`](https://github.com/Rinkerbel/Audiothecary/commit/355336f))
- **Linux:** the taskbar shows the icon of the app on desktops with Wayland.
  ([`355336f`](https://github.com/Rinkerbel/Audiothecary/commit/355336f))
- **Linux:** the window for finding chapters by listening no longer opens squashed, with its fields on top of each other.
  ([`355336f`](https://github.com/Rinkerbel/Audiothecary/commit/355336f))
- After **Update selected** in the window with the lookup sources, the button beside it says **Close** and no longer
  **Not now**.
  ([`355336f`](https://github.com/Rinkerbel/Audiothecary/commit/355336f))
- **Speech models** is wider with a wide font, as some Linux systems have. The texts beside a model were on top of each other
  there, and the time was cut off.
  ([`6cbd012`](https://github.com/Rinkerbel/Audiothecary/commit/6cbd012))
- **Speech models** opens in its final size. It was a few pixels too low before, so its parts moved a moment later.
  ([`63d4807`](https://github.com/Rinkerbel/Audiothecary/commit/63d4807))
- The downloaded speech program is whisper.cpp 1.9.6. Without a graphics card, or with Vulkan, the older one could stop at a
  very short piece while it worked out when each word is said, so those words got less exact times. If you already
  have the older program, it stays, and works as before.
  ([`0d44610`](https://github.com/Rinkerbel/Audiothecary/commit/0d44610))
- When you go on with a search for chapters that was stopped, the number of chapters goes on from what was found before.
  ([`606dd1c`](https://github.com/Rinkerbel/Audiothecary/commit/606dd1c))
- The speed of the model while it finds chapters no longer counts the time for finding the pauses, which made it look slower
  than it was.
  ([`cfb9b75`](https://github.com/Rinkerbel/Audiothecary/commit/cfb9b75))
- The window for finding chapters no longer changes its size and stays half drawn for a moment if there is nothing left to
  listen to.
  ([`73c4bac`](https://github.com/Rinkerbel/Audiothecary/commit/73c4bac))
- **Clear the transcript of this book** now also clears what finding chapters by listening kept, so the next search really
  listens again. Before, the old transcript came back. Undo brings back both.
  ([`2701c79`](https://github.com/Rinkerbel/Audiothecary/commit/2701c79))

</details>

## 1.7

The first public version, and the first one called Audiothecary.

### ⭐ Highlights

- A library view with your books in groups by series, author, narrator or genre, beside the table.
- A chapter editor with a player, pauses that chapters snap to, and the words of the reader.
- Chapters that are found by listening, on your own computer or online, in 24 languages.
- Checks for a whole library, and one button that prepares a whole series.
- Tags from file names, more sites for the online lookup, and names for files and folders made from the tags.
- AAC beside Opus, undo and redo for everything, and a new look.

### 📦 Which file you need

- **Windows:** `Audiothecary.exe`. There is nothing to install. Windows may warn you, because the file is not signed. Choose
  **More info** and then **Run anyway**.
- **Linux:** `audiothecary`, for Ubuntu 24.04 or a system that is as new (glibc 2.38). Make it executable first.
- **Online lookup:** `lookup-sources.zip`. Unpack it into the folder that **Open sources folder** opens.
- The other files are licenses and the source of FFmpeg and Opus. You do not need them to use the app.

### ✨ New features

**The app**

- **The app is now called Audiothecary, the audiobook apothecary,** because it does a lot more by now than converting
  books. It also has a new icon. Put the new app in the folder of the old one, and it goes on with
  the same list, edits and settings. Books that you converted before are still recognized.
  ([`813ec6d`](https://github.com/Rinkerbel/Audiothecary/commit/813ec6d))
- **Audiothecary is free software under the GNU GPL, version 3 or later.** The licenses of the parts in it are in `licenses.zip`.
  ([`dd5c5dc`](https://github.com/Rinkerbel/Audiothecary/commit/dd5c5dc))
- **Ctrl+Z undoes the last step, and Ctrl+Y brings it back.** That goes for everything that you change in one or many
  books, such as tags, covers and chapters, and for adding, removing, joining and separating books. It never changes a
  file, so press **Update files** again if the old tags should be in there.
  ([`99e7ac8`](https://github.com/Rinkerbel/Audiothecary/commit/99e7ac8),
  [`b0d3839`](https://github.com/Rinkerbel/Audiothecary/commit/b0d3839))
- **Two arrows for undo and redo** are at the bottom of the window. The small arrow beside each lists the last steps
  with what was changed, and a click on one goes back to there at once.
  ([`b0d3839`](https://github.com/Rinkerbel/Audiothecary/commit/b0d3839),
  [`a26cc9a`](https://github.com/Rinkerbel/Audiothecary/commit/a26cc9a))
- **The tag editor has the same arrows, for everything that you do in it** before you save: typing, clearing, dates, the
  online lookup, other tags and chapters. Ctrl+Z goes to the field or chapter where it happened.
  ([`b0d3839`](https://github.com/Rinkerbel/Audiothecary/commit/b0d3839))
- **Books dropped from a phone or media device are copied to a folder that stays,** on Windows. The app asks where, with
  **Copied books** on the desktop as proposal, and you can change it after a drop. Before, they could be in the folder for
  temporary files, where Windows can delete them. Such books in the list are moved at the next start, with your edits. The
  app cannot change files on the device itself, and says so: copy them back when you are done.
  You can drop more while it copies: each book is in the list as soon as it is there, and you can skip one or stop all.
  ([`5fc4c95`](https://github.com/Rinkerbel/Audiothecary/commit/5fc4c95),
  [`c90a37d`](https://github.com/Rinkerbel/Audiothecary/commit/c90a37d),
  [`e3ee3f9`](https://github.com/Rinkerbel/Audiothecary/commit/e3ee3f9),
  [`ad1f0bb`](https://github.com/Rinkerbel/Audiothecary/commit/ad1f0bb))

**The list and the library**

- **A second view shows the books in groups,** by series, author, narrator or genre, with the details beside them. The two buttons at the top right switch
  between the views. A group can be collapsed, and the button next to them has the kind of groups,
  the order of the groups and of the books in them, and more details to show.
  ([`e42acaa`](https://github.com/Rinkerbel/Audiothecary/commit/e42acaa))
- **You can type straight into the list,** as in a spreadsheet. Click a cell and type, and it replaces what was there. Enter or
  the arrow down saves it and goes to the same column of the next book, so that a row of dates is quickly typed. The cell
  has a thin line around it. Escape leaves it as it was, and a letter no longer jumps to another book.
  ([`b93898b`](https://github.com/Rinkerbel/Audiothecary/commit/b93898b))
- **The chapters of the selected book are shown as a strip,** each as wide as it is long. Very short ones stay wide
  enough to be seen, and if there are too many, they share a block. Hover over a block to see what is in it.
  ([`e42acaa`](https://github.com/Rinkerbel/Audiothecary/commit/e42acaa),
  [`9e6e60e`](https://github.com/Rinkerbel/Audiothecary/commit/9e6e60e))

**Converting and files**

- **AAC is a second encoder,** for players that do not know Opus. Choose it in **Encoder settings…**, the new name of
  Opus settings. It starts at 64 kbps and always makes `.m4b` files. Opus stays the usual choice, because it sounds
  clearly better at 32 kbps. **Maximum bandwidth** leaves out the highest sounds, which can help at 48 kbps or less.
  ([`0f3f551`](https://github.com/Rinkerbel/Audiothecary/commit/0f3f551),
  [`238b3ab`](https://github.com/Rinkerbel/Audiothecary/commit/238b3ab))
- **The output folder can have tags in it,** such as `Converted\{author}\{series}`. **Insert** has a list of them, and **Result**
  shows where the selected book goes. What a book does not have leaves no empty folder, bracket or dash. A book that was
  converted already stays where it is when its tags change. With tags in the folder, **Keep folder structure** does nothing.
  ([`5547ec1`](https://github.com/Rinkerbel/Audiothecary/commit/5547ec1))
- **Rename files** is a box below **Save to**, for example for `{series} {part} - {title}`. It has the pattern next to it,
  and a list of tags to insert. **Result** below it always shows the whole path of the selected book. It counts for converting and for **Update files**. A name that is taken is never replaced: a
  new file gets a number, and one that is there already keeps its name. Only originals that you replace are shown to you first.
  **Ctrl+Z** gives the old names back.
  ([`c2046cb`](https://github.com/Rinkerbel/Audiothecary/commit/c2046cb),
  [`4d62bbb`](https://github.com/Rinkerbel/Audiothecary/commit/4d62bbb))

**Chapters**

- **The chapters have a real player,** with pause, 10 seconds back and on, and a bar to drag. The bar is
  the whole book, cut into its chapters. A close-up shows one minute with its pauses, where you drag the start of any
  chapter to the right one. The mouse wheel and the middle button move the close-up,
  and Ctrl with the wheel shows more or less of it. It follows the player, until you look somewhere else. Then **Back to the
  player** or the play button brings you back.
  ([`f64ce2f`](https://github.com/Rinkerbel/Audiothecary/commit/f64ce2f),
  [`9e6e60e`](https://github.com/Rinkerbel/Audiothecary/commit/9e6e60e),
  [`3a30ee2`](https://github.com/Rinkerbel/Audiothecary/commit/3a30ee2))
- **Keys for the player:** the space bar, the left and right arrows for a second, `,` and `.` for a tenth, and
  Ctrl with an arrow for the pause before or after.
  ([`9e6e60e`](https://github.com/Rinkerbel/Audiothecary/commit/9e6e60e),
  [`0effebb`](https://github.com/Rinkerbel/Audiothecary/commit/0effebb))
- **The words of the reader are below the player,** and scroll along while it plays, until you scroll
  away. **Back to the player** then brings you back. Select some of them to use them as the
  name of the chapter. The chapters stand between the words, where you can drag them too.
  The word that is said is marked, and stays marked during a short pause until the next one begins.
  ([`f64ce2f`](https://github.com/Rinkerbel/Audiothecary/commit/f64ce2f),
  [`9e6e60e`](https://github.com/Rinkerbel/Audiothecary/commit/9e6e60e),
  [`3a30ee2`](https://github.com/Rinkerbel/Audiothecary/commit/3a30ee2),
  [`312a963`](https://github.com/Rinkerbel/Audiothecary/commit/312a963))
- **+ 30s more** and **+ 30s before** listen to more of the words, from any place in the book.
  With the right mouse button on the words, you can transcribe a part again, also with another model, or clear the transcript.
  It listens to whole sentences and only replaces the words that you selected. The line at the bottom shows how far it is.
  ([`9e6e60e`](https://github.com/Rinkerbel/Audiothecary/commit/9e6e60e),
  [`fe0c5ce`](https://github.com/Rinkerbel/Audiothecary/commit/fe0c5ce),
  [`154eac4`](https://github.com/Rinkerbel/Audiothecary/commit/154eac4))
- You can move the start of a chapter by a second or a tenth, and snap it to a pause.
  ([`3682487`](https://github.com/Rinkerbel/Audiothecary/commit/3682487),
  [`f64ce2f`](https://github.com/Rinkerbel/Audiothecary/commit/f64ce2f))
- **Snap all to pauses** moves all chapters to the pauses of your recording, such as those from the online lookup with
  estimated times. It warns about chapters that moved a lot, and reads each book only once.
  The close-up shows the old start of a chapter that moved, with an arrow to the new one. Click it to listen there. A bar below
  it goes through the chapters that moved or have a warning sign: **It is right**, **Put it back**, or the same for all of them.
  No chapter goes to the silence at the very end of the file.
  Where music slowly fades in or out, the pause now ends where the music begins. The pauses of each book are found once more for that.
  ([`3682487`](https://github.com/Rinkerbel/Audiothecary/commit/3682487),
  [`63d5431`](https://github.com/Rinkerbel/Audiothecary/commit/63d5431),
  [`2268901`](https://github.com/Rinkerbel/Audiothecary/commit/2268901),
  [`3a43e9c`](https://github.com/Rinkerbel/Audiothecary/commit/3a43e9c))
- **Change names…** finds and replaces, removes characters, changes upper and lower case and numbers many chapters at once,
  all together and with a preview. The numbers can begin and end at any chapter and skip some. It has counters as in PowerRename and `$1` for groups.
  ([`63d5431`](https://github.com/Rinkerbel/Audiothecary/commit/63d5431),
  [`154eac4`](https://github.com/Rinkerbel/Audiothecary/commit/154eac4))
- **Chapters from a site or a file are compared with your recording,** and those that do not start at a pause get a warning
  sign. **Check books…** says it if that was not done yet.
  ([`154eac4`](https://github.com/Rinkerbel/Audiothecary/commit/154eac4))
- **Edit as text…** has all names in one text, with a line for each chapter.
  ([`63d5431`](https://github.com/Rinkerbel/Audiothecary/commit/63d5431))
- **Look online…** finds the names of the chapters on every site that has them, such as Audnexus, AudioSilo and Open Library, or on those that
  you choose. It can also let a model of Google Gemini, OpenAI, Claude, Groq or OpenRouter search the web for them, with your own key. The pages that it used are beside the names, so you can check them first. Without
  a key, it asks Google or a chatbot in your browser, and takes the list that you copy there.
  ([`50f6b41`](https://github.com/Rinkerbel/Audiothecary/commit/50f6b41),
  [`5aa089f`](https://github.com/Rinkerbel/Audiothecary/commit/5aa089f))
- **Names from an e-book,** and chapters from cue sheets, CSV and JSON files, or from another copy of the book.
  ([`3682487`](https://github.com/Rinkerbel/Audiothecary/commit/3682487),
  [`b4b5a75`](https://github.com/Rinkerbel/Audiothecary/commit/b4b5a75))

**Finding chapters by listening**

- **Find by listening…** makes chapters where the reader says something like "Chapter 5". It works on your own
  computer with a Whisper model that you choose and download first, also on a graphics card with CUDA or Vulkan, or online with your own key at Groq, OpenAI, Google
  Gemini, DeepSeek, OpenRouter or any address that works like OpenAI. The window says how long it takes, what it costs
  and what leaves your computer before you start. It can also listen for your own words, and for the names in a list,
  and it looks for the place where the last chapter ends and the credits begin.
  ([`3682487`](https://github.com/Rinkerbel/Audiothecary/commit/3682487),
  [`24c0761`](https://github.com/Rinkerbel/Audiothecary/commit/24c0761))
- **Bring your own ears.** **Your own ears, free (BYOE)** under **Listen with** needs no speech model: the tag editor plays what comes
  after each long pause, and you write down the chapter or skip it. Enter goes to the next one, and a number alone
  becomes "Chapter 5". If you stop halfway, it goes on from there the next time.
  ([`8bfe27d`](https://github.com/Rinkerbel/Audiothecary/commit/8bfe27d))
- **Parakeet is one more speech model,** made by NVIDIA. It hears nearly as well as Large turbo, and without a graphics
  card it was more than ten times as quick in our test. It knows 25 languages of Europe.
  ([`88c229e`](https://github.com/Rinkerbel/Audiothecary/commit/88c229e))
- **Chapters are found in 24 languages,** with their numbers in words, also as "Drittes Kapitel" or "Third chapter". Set
  **Language of the book** in the window for listening if you know it, because short words such as the Turkish "Son" only
  count then.
  ([`7467faa`](https://github.com/Rinkerbel/Audiothecary/commit/7467faa))
- **A number that was misheard is put right.** "Chapter 40" or "Chapter fawn" between 13 and 15 becomes 14, with a remark that
  says what was heard. If there is more than one possible number, it stays missing. "Chapter two hundred and ten" is no longer read as 2.
  ([`7467faa`](https://github.com/Rinkerbel/Audiothecary/commit/7467faa))
- **You can change the words and numbers that announce a chapter, and add a language.** **Words…** behind the language of the book has
  them for every language. Type a sentence there to see what the app makes of it. Your changes are in `chapter words.json` in the
  data folder.
  ([`67426cc`](https://github.com/Rinkerbel/Audiothecary/commit/67426cc))
- **Chapters without numbers can be chosen from a list.** If the reader says no "Chapter 5", you see every place with a long pause
  before it, what was heard there, and a name. Those that look like chapters have a tick, and **Fewer** and **More** change how many.
  You can listen to a place, change its name, and tick it yourself. Nothing is saved before **Use these chapters**. For several
  books at once, **Look at the places…** opens the list of one of them.
  ([`67426cc`](https://github.com/Rinkerbel/Audiothecary/commit/67426cc))
- **Look for a missing chapter in it…** in the menu of a chapter in the tag editor shows every place with a pause in it, with what
  was heard there. Tick one, and it becomes a chapter. It can also listen in more places of only that part.
  ([`67426cc`](https://github.com/Rinkerbel/Audiothecary/commit/67426cc))
- **If chapters are missing, it can search that whole part of the book,** also with a larger model. It also finds chapters
  that start after music without a pause.
  ([`24c0761`](https://github.com/Rinkerbel/Audiothecary/commit/24c0761))
- **It can check the chapters that a book already has,** and moves those that start a little too early or too late.
  ([`24c0761`](https://github.com/Rinkerbel/Audiothecary/commit/24c0761))
- **Find chapters by listening…** in the menu of the list does that for all selected books, one after another. You see
  what was found for each book and choose what to keep.
  ([`3682487`](https://github.com/Rinkerbel/Audiothecary/commit/3682487))
- **Old and new chapters side by side,** before the ones that were found replace those of the book. You can play both starts,
  change a new name or time right there, keep some of the old ones and leave out new ones.
  ([`f06cb55`](https://github.com/Rinkerbel/Audiothecary/commit/f06cb55),
  [`2c1434f`](https://github.com/Rinkerbel/Audiothecary/commit/2c1434f))
- **While it listens, you see what the model hears,** piece by piece, with the chapters in colour. Above it are how many times
  quicker than playing it goes, how much sound and how many words were heard, and how many chapters it has so far.
  ([`01d780a`](https://github.com/Rinkerbel/Audiothecary/commit/01d780a))
- **After listening to several books, there is a list of the places to look at.** A double click opens that chapter in the chapter
  editor. A title that was left out, or that may be the first sentence of the chapter, is now in it too.
  ([`e08702e`](https://github.com/Rinkerbel/Audiothecary/commit/e08702e))
- **A window for the speech models,** behind **Manage…** in the window for listening. You see which ones are
  downloaded, how many words each got wrong in OpenAI's own test in the language of the book, how long this book takes and
  how much memory it needs. A star marks the one that suits your computer. This is where you download and delete them, and
  also the programs that run them on the graphics card or the processor. Before the download, it says whether your graphics card
  and its driver are suitable for CUDA or Vulkan. After it, the app tests whether it really works, and says what is wrong if not. English books use a version that only knows English,
  where that hears better.
  ([`7647cad`](https://github.com/Rinkerbel/Audiothecary/commit/7647cad),
  [`9b745a1`](https://github.com/Rinkerbel/Audiothecary/commit/9b745a1),
  [`01d780a`](https://github.com/Rinkerbel/Audiothecary/commit/01d780a),
  [`8c43eab`](https://github.com/Rinkerbel/Audiothecary/commit/8c43eab))
- **Keep the starts, and only listen for the names** is a new choice under **What to do** in the window for listening, for books whose
  chapters are called "Track 01".
  ([`67426cc`](https://github.com/Rinkerbel/Audiothecary/commit/67426cc))

**Tags and covers**

- **A genre can be added to several books at once.** Select them and choose **Edit books…**. When their genres differ, there is a
  field **Add genre** below Genre. Every book gets what you type there and keeps its own genres and all other tags.
  ([`c80d69f`](https://github.com/Rinkerbel/Audiothecary/commit/c80d69f))
- **Fill in from files…** in the menu of a book reads the tags from the names of its file and folders, and from
  `metadata.json`, OPF files, `desc.txt`, `reader.txt` and a cover next to it. You see everything first.
  ([`3682487`](https://github.com/Rinkerbel/Audiothecary/commit/3682487))
- **Check books…** lists what may need attention before you convert, such as an author and narrator that are swapped, a missing cover, a gap in a
  series, two spellings of a name, or chapters that look wrong. Books with such a remark also have a small warning sign in the
  list. Keep the mouse on it to read why.
  ([`3682487`](https://github.com/Rinkerbel/Audiothecary/commit/3682487))
- **Fill from previous** in the tag editor fills the empty fields from the volume before this one, with the next part.
  Keep the mouse on it to see which volume that is.
  ([`3682487`](https://github.com/Rinkerbel/Audiothecary/commit/3682487),
  [`b0d3839`](https://github.com/Rinkerbel/Audiothecary/commit/b0d3839))
- **Copy metadata from…** brings the title, names, series, chapters, cover or other tags of one book to another file, for one
  or many books. The app remembers every book that it read or that you edited, and offers its metadata if you add the same
  recording from another place. It also offers what a book in the list has and a new file lacks. If a long file does not say what it is,
  the app finds it by its length, and says that it only may be the same. It also finds another version of the same book, with
  another name or length, and then only fills what is empty. If several copies each have a part of the metadata, **All that is known** puts it
  together, and you can choose where they disagree. **Remembered books…** in that window lets you search
  and forget them. **Export metadata…** writes it into a file.
  ([`b4b5a75`](https://github.com/Rinkerbel/Audiothecary/commit/b4b5a75),
  [`b0d3839`](https://github.com/Rinkerbel/Audiothecary/commit/b0d3839),
  [`096247d`](https://github.com/Rinkerbel/Audiothecary/commit/096247d),
  [`a031b3b`](https://github.com/Rinkerbel/Audiothecary/commit/a031b3b),
  [`e6556d4`](https://github.com/Rinkerbel/Audiothecary/commit/e6556d4),
  [`83fc907`](https://github.com/Rinkerbel/Audiothecary/commit/83fc907))

**Many books at once**

- **Prepare… does a whole series in one go:** fill in from files, look up online, shrink covers and snap chapters. It only
  uses what is sure, then says what every step did and lists the books that still need a look. One Undo takes all of it back.
  Every step shows how far it is and how long it still takes, and you choose which sites are asked. It remembers
  the steps that you ticked.
  ([`a178db8`](https://github.com/Rinkerbel/Audiothecary/commit/a178db8),
  [`3a46088`](https://github.com/Rinkerbel/Audiothecary/commit/3a46088))
- **Change all books** is a new button for a whole series at once: fill in from files, look up online, edit, covers,
  chapters by listening and snapping. If several books are selected, it is about those.
  ([`6cc6709`](https://github.com/Rinkerbel/Audiothecary/commit/6cc6709))
- **Check books compares the books of a series with each other.** It finds typing errors in titles, series that almost
  have the same name, titles that are written in another way, fields that only the rest of the series has or that differ
  from it, and a part that is not the number in the title. The new column **Fix** shows what would solve it, and **Fix**
  does that for all selected books in one step. **Edit books…** opens several at once.
  ([`6cc6709`](https://github.com/Rinkerbel/Audiothecary/commit/6cc6709))
- **Covers can be converted or shrunk for many books at once,** with a list of what they are now and what they become.
  ([`6cc6709`](https://github.com/Rinkerbel/Audiothecary/commit/6cc6709))
- **Chapters can be snapped to pauses for many books at once.** Books with a big move are not ticked, and **Look at it…** opens
  the chapters of one book with their old and new starts.
  ([`6cc6709`](https://github.com/Rinkerbel/Audiothecary/commit/6cc6709),
  [`2268901`](https://github.com/Rinkerbel/Audiothecary/commit/2268901))

**Online lookup**

- New sites: **AudioSilo** (with chapters), **RanobeDB** for light novels, and **Hardcover**, which needs a free key of
  your own and shows every audiobook edition of a book, so you can choose one. Books without an audiobook are left out.
  ([`3682487`](https://github.com/Rinkerbel/Audiothecary/commit/3682487),
  [`22c603a`](https://github.com/Rinkerbel/Audiothecary/commit/22c603a),
  [`2c1434f`](https://github.com/Rinkerbel/Audiothecary/commit/2c1434f))
- **Several sites** asks the sites that you choose at once, and makes one result of it. The list of results says which
  site each one is from, and beside every value is a list with what the other sites say.
  ([`3682487`](https://github.com/Rinkerbel/Audiothecary/commit/3682487),
  [`22c603a`](https://github.com/Rinkerbel/Audiothecary/commit/22c603a))
- **The app remembers which site you prefer,** for everything or for one field, so a whole series can come from the same
  site. **Forget** ends that.
  ([`22c603a`](https://github.com/Rinkerbel/Audiothecary/commit/22c603a))
- **Look up all books…** looks up all selected books and shows how far it is. For every field you choose whether it is never filled, filled if
  it is empty or always replaced, and from which site. You see what would change before you use it, beside
  what every site says. The app keeps your choices for the next time.
  ([`22c603a`](https://github.com/Rinkerbel/Audiothecary/commit/22c603a),
  [`2c1434f`](https://github.com/Rinkerbel/Audiothecary/commit/2c1434f),
  [`ab9d092`](https://github.com/Rinkerbel/Audiothecary/commit/ab9d092))

### 🔧 Smaller changes

**The app**

- **The log says what you did:** books that come and go, every edit, what was undone, lookups, listening and settings, and
  what failed. The debug log also has old and new values. Keys are never in it.
  ([`b0d3839`](https://github.com/Rinkerbel/Audiothecary/commit/b0d3839))
- **Starting the app a second time with the same data folder is no longer possible,** because both would write their own list
  and edits.
  ([`cda1d70`](https://github.com/Rinkerbel/Audiothecary/commit/cda1d70))
- **Adding books from a slow drive no longer stops the window.** It says how many books it found and which one it reads,
  and you can cancel. What was read already stays.
  ([`f4d7c9f`](https://github.com/Rinkerbel/Audiothecary/commit/f4d7c9f),
  [`e6556d4`](https://github.com/Rinkerbel/Audiothecary/commit/e6556d4))
- One line at the bottom has the progress of everything, with the text beside its bar. Nothing moves when it comes or goes.
  ([`844e3c4`](https://github.com/Rinkerbel/Audiothecary/commit/844e3c4),
  [`ad1f0bb`](https://github.com/Rinkerbel/Audiothecary/commit/ad1f0bb))
- **The right-click menu is tidier.** Everything is always at the same place, and grey if it does not apply to the
  selected books. **Edit tags…** is now **Edit
  book…**, and **Undo all edits** is **Discard all edits**. A cover is changed with a click on it, and the buttons for
  converting and for updating tags are at the bottom of the window.
  ([`75e0ea6`](https://github.com/Rinkerbel/Audiothecary/commit/75e0ea6),
  [`b0d3839`](https://github.com/Rinkerbel/Audiothecary/commit/b0d3839))
- Far fewer tooltips, and none with a very long line. No button is highlighted all the time any more.
  ([`d518583`](https://github.com/Rinkerbel/Audiothecary/commit/d518583))
- **Stop works at once in every step,** also while the app reads or measures a file, looks for quiet moments,
  joins the parts, writes the tags or checks the result. The same goes for closing the window. Only putting a
  finished book in its place is not interrupted.
  ([`3464984`](https://github.com/Rinkerbel/Audiothecary/commit/3464984))
- **The app cleans up after itself.** Pauses that it found are removed after 90 days without use, because it can find them
  again. The cover of a book goes half a year after the book is converted and off the list, but only if the converted file
  has the same one. Tags, chapters, other edits and transcripts always stay.
  ([`a192de7`](https://github.com/Rinkerbel/Audiothecary/commit/a192de7))
- **The data folder stays much smaller.** Each cover is kept only once, exactly as it was, and its space is free again when you
  choose another one. Your library moves to this by itself at the next start.
  ([`a192de7`](https://github.com/Rinkerbel/Audiothecary/commit/a192de7))
- There is one bar for the progress of everything, only while there is work. Each book has its own in the list, with
  its parts.
  ([`e42acaa`](https://github.com/Rinkerbel/Audiothecary/commit/e42acaa))
- The log says when ffmpeg gets no further for 3 minutes, in which step and with which file.
  ([`3464984`](https://github.com/Rinkerbel/Audiothecary/commit/3464984))
- **The settings below the book details are tidier.** One list says where the books go: the output folder, next to
  the originals, or in their place. The buttons for converting are together at the bottom.
  ([`d518583`](https://github.com/Rinkerbel/Audiothecary/commit/d518583))
- **Allow overwriting** is the new name of "Replace books that are already converted".
  ([`d518583`](https://github.com/Rinkerbel/Audiothecary/commit/d518583))
- The option to only convert the first minutes is gone.
  ([`d518583`](https://github.com/Rinkerbel/Audiothecary/commit/d518583))
- **A click on the cover opens its menu,** like a right click: another cover, look up, convert or shrink, save
  and remove.
  ([`d518583`](https://github.com/Rinkerbel/Audiothecary/commit/d518583))
- **The search field of the online lookup shows what was searched.** If an ISBN finds nothing and the title does,
  the title is in the field, the text above the results says so, and **Search** looks for that again.
  What you type yourself, such as an ISBN, is searched as it is and nothing else.
  ([`d518583`](https://github.com/Rinkerbel/Audiothecary/commit/d518583),
  [`ba8e8ac`](https://github.com/Rinkerbel/Audiothecary/commit/ba8e8ac))
- The box with the selected book has no title any more, so it is as high as the list beside it.
  ([`b0d3839`](https://github.com/Rinkerbel/Audiothecary/commit/b0d3839))
- **The whole app has rounded corners:** buttons, fields, lists, tabs, menus and tooltips, in the light and the dark
  theme. Scroll bars are thinner and have no arrows.
  ([`b4b5a75`](https://github.com/Rinkerbel/Audiothecary/commit/b4b5a75))

**The list and the library**

- **The list of books is easier to read.** Every book has its cover, its status is an icon with a word, and one that
  failed says why. Finished books are no longer green all over, only those that need attention have a colour.
  ([`e42acaa`](https://github.com/Rinkerbel/Audiothecary/commit/e42acaa))
- A click on the heading **Status** puts the books that need you at the top: first what failed, then those with remarks. Finished
  books are last, and another click turns it around.
  ([`c96989e`](https://github.com/Rinkerbel/Audiothecary/commit/c96989e))
- **The size of a book and of the new one are in one column,** with a bar for what is left of it. The column New size is
  still there, but hidden until you choose it.
  ([`e42acaa`](https://github.com/Rinkerbel/Audiothecary/commit/e42acaa))
- In the library view, each detail that you add under **Show for each book** has an icon and its own column, in a fixed order, so
  that for example codec and bitrate line up from book to book. What a book does not have stays empty. The mouse shows the name
  of a detail and its whole text.
  ([`188ea29`](https://github.com/Rinkerbel/Audiothecary/commit/188ea29))
- **The library has a second column.** Below the names of a book are only its release date and publisher, and they are shown at
  first. Everything else that you choose is in the second column, with what belongs together on one line, such as the codec with
  the bitrate and the ISBN with the ASIN. What you do not show leaves no gap. Nothing runs below the length, the size and the status any more. In a narrow window, the second
  column moves below the first.
  ([`7ff1c00`](https://github.com/Rinkerbel/Audiothecary/commit/7ff1c00),
  [`1ada039`](https://github.com/Rinkerbel/Audiothecary/commit/1ada039))
- **Bold is only what is not in the converted file yet.** Once a book is converted, or its tags are updated, its edits are no
  longer bold in the list. The original stays the source and is not changed.
  ([`20c9716`](https://github.com/Rinkerbel/Audiothecary/commit/20c9716))
- The covers in the list are there at once at the next start, and no longer appear one by one. The app keeps small copies of them in its data folder, for
  the books in the list.
  ([`e42acaa`](https://github.com/Rinkerbel/Audiothecary/commit/e42acaa),
  [`d8333ec`](https://github.com/Rinkerbel/Audiothecary/commit/d8333ec))
- All details of a book have the same text colour in the table and the library. Only what is missing is weaker.
  ([`c2b5ff2`](https://github.com/Rinkerbel/Audiothecary/commit/c2b5ff2))
- The icon of a book that is being converted turns, unless Windows is set to show no animations.
  ([`b5e8eb3`](https://github.com/Rinkerbel/Audiothecary/commit/b5e8eb3))
- The details of a book say AAC-LC or HE-AAC, and the encoder settings say that the app makes AAC-LC, the usual kind.
  ([`21127d6`](https://github.com/Rinkerbel/Audiothecary/commit/21127d6))
- The status of a book in its details is always two lines high. A longer text is shortened, and its tooltip has all of it.
  ([`3717c79`](https://github.com/Rinkerbel/Audiothecary/commit/3717c79))
- Beside the library, the line above the description moves room between the cover and the description, and stays within limits.
  ([`3717c79`](https://github.com/Rinkerbel/Audiothecary/commit/3717c79))

**Converting and files**

- **Converting uses the pauses that are known already.** A long book is encoded in several parts, which are cut in pauses. If you
  snapped its chapters to pauses or let the app listen to it before, it does not look for them again.
  ([`d8333ec`](https://github.com/Rinkerbel/Audiothecary/commit/d8333ec))
- **Update files is quick for books that did not change,** also for those made of several files or of an MP3. It compares the tags,
  the cover and the chapters, and only reads all of the sound again if you moved, added or removed chapters.
  ([`4d4aff7`](https://github.com/Rinkerbel/Audiothecary/commit/4d4aff7))
- **Update files does four books at the same time.** The status is **Updating** and then **Updated**.
  ([`b814dd0`](https://github.com/Rinkerbel/Audiothecary/commit/b814dd0),
  [`0e34741`](https://github.com/Rinkerbel/Audiothecary/commit/0e34741))
- **Update files no longer changes originals.** A book without a converted file gets a copy with the new tags, in the output folder
  or next to its original, whichever you chose under **Save to**. The sound is not encoded, and the status is **Tags copied**. It
  only writes into the originals with **Replace the originals**, and asks first.
  ([`bfd1e03`](https://github.com/Rinkerbel/Audiothecary/commit/bfd1e03))
- The button **Update tags** is now called **Update files**, because it can also give files their new names.
  ([`3717c79`](https://github.com/Rinkerbel/Audiothecary/commit/3717c79))
- **Parts in names get zeros,** such as `Saga 02 - Title`, so that they sort well. A series with a part of 100 or a hundred
  books gets three digits. A number says how many zeros instead: `{part:0}` gives 1, `{part:1}` gives 01 and `{part:2}` gives 001.
  ([`3717c79`](https://github.com/Rinkerbel/Audiothecary/commit/3717c79),
  [`5f929cc`](https://github.com/Rinkerbel/Audiothecary/commit/5f929cc))
- **Next to the originals,** new files now get ` (Audiothecary)` in their names instead of ` (Opus)` or ` (AAC)`. Books with
  the old names are still recognized.
  ([`5547ec1`](https://github.com/Rinkerbel/Audiothecary/commit/5547ec1))
- **Converted files no longer have leftovers of the old file:** the name of the program that made it, iTunes data about gaps
  and loudness, and who bought it and when. **Update files** also takes them out of books that you converted before. Everything about
  the book stays, and unknown texts in `.m4b` files are now visible under Other tags.
  ([`dfd4fc6`](https://github.com/Rinkerbel/Audiothecary/commit/dfd4fc6))
- Patterns are written the same way everywhere, as `{author} - {title}`. Your own patterns with `%author%` still work.
  ([`7280ace`](https://github.com/Rinkerbel/Audiothecary/commit/7280ace))

**Chapters**

- **Double-click a word to select it,** click a third time for its sentence, and copy it with Ctrl+C.
  ([`3a30ee2`](https://github.com/Rinkerbel/Audiothecary/commit/3a30ee2))
- **The selected chapter is always the one where the player is.** The bar of the book shows the names of the chapters when the mouse
  is on it, and names on flags and between the words are no longer cut off when there is room for them.
  ([`3a30ee2`](https://github.com/Rinkerbel/Audiothecary/commit/3a30ee2))
- A click on the name of the selected chapter edits it.
  ([`154eac4`](https://github.com/Rinkerbel/Audiothecary/commit/154eac4))
- With **Replace the originals**, chapters that were not compared yet keep their warning signs, and a book keeps its transcript and
  its pauses.
  ([`a396cd4`](https://github.com/Rinkerbel/Audiothecary/commit/a396cd4))

**Finding chapters by listening**

- **Titles of chapters are found by the silence after them,** so also if the speech recognition writes no full stop there. The
  same goes for a prologue or epilogue with a title.
  ([`b540ea2`](https://github.com/Rinkerbel/Audiothecary/commit/b540ea2))
- **The name can also come before the number,** as in "Fun Times at the Lake. Chapter 1". The chapter then begins at its
  name. An afterword and an auxiliary chapter are found too. After the last chapter, a name alone is enough if the pause
  before it is as long as those before the chapters, such as that of an appendix. A quote between the opening credits and the first chapter becomes
  "Epigraph". The last two get a warning sign, because the reader does not say what they are.
  ([`6496478`](https://github.com/Rinkerbel/Audiothecary/commit/6496478))
- Names of chapters that were heard are written in title case, except in books in another language than English.
  ([`1ab610a`](https://github.com/Rinkerbel/Audiothecary/commit/1ab610a))
- The window for listening is as large as its settings, and can be resized once there is text to read. **Chapter names** under
  **More options** says what each choice does.
  ([`1ab610a`](https://github.com/Rinkerbel/Audiothecary/commit/1ab610a))
- The transcript only has what you would read in the book, so no "[Music]" or "(laughs)", also not in what was kept before.
  Where somebody says "music", it stays. A short "Prologue" or "Afterword" between two silences is listened to again if the
  speech program left it out.
  ([`1ab610a`](https://github.com/Rinkerbel/Audiothecary/commit/1ab610a))
- **An e-book also helps if the reader announces nothing.** When you match with the names in an EPUB file, a chapter is also
  known by its first words. An epilogue after a short pause near the end of the book is found more often.
  ([`67426cc`](https://github.com/Rinkerbel/Audiothecary/commit/67426cc))
- **What was heard is kept while the app listens.** If the app or the computer stops halfway, start it again with the same model and it
  goes on from there. The same goes for closing the window.
  ([`e08702e`](https://github.com/Rinkerbel/Audiothecary/commit/e08702e))
- **Chapters can start before or after a jingle,** the same for the whole book: **If there is a jingle, start** is under **More options**.
  ([`e08702e`](https://github.com/Rinkerbel/Audiothecary/commit/e08702e))
- **The language of a book is worked out once.** If a book has no language and you choose none, Whisper used to guess it again for
  every short piece, and not always the same one. Now some pieces decide it for the whole book.
  ([`e08702e`](https://github.com/Rinkerbel/Audiothecary/commit/e08702e))
- **A last chapter that was missed is looked for,** also if it begins long before the end of the book.
  ([`e08702e`](https://github.com/Rinkerbel/Audiothecary/commit/e08702e))
- **If you stop halfway, the chapters that were found until then can be used,** for one book and for several.
  ([`e08702e`](https://github.com/Rinkerbel/Audiothecary/commit/e08702e))
- **Start** stays grey if the chosen model does not know the language of the book.
  ([`e08702e`](https://github.com/Rinkerbel/Audiothecary/commit/e08702e))
- **The large models use the whole processor,** except for one thread that is left for the rest of the computer. With 12 cores, that is almost twice as
  quick as before. The small ones use every core once, because more did not help them.
  ([`8c43eab`](https://github.com/Rinkerbel/Audiothecary/commit/8c43eab))
- **What listening was not sure about stays with the book.** The list and Check books say which chapters, and the warning
  sign beside a chapter says why.
  ([`f06cb55`](https://github.com/Rinkerbel/Audiothecary/commit/f06cb55))
- The window for listening shows time, memory, cost and privacy at a glance. A new model gets a short test of its speed as the
  last part of its download, so its times fit your computer, and the app learns from every book how much is usually needed.
  Other times say that they are a rough guess, and **Test speed** makes them exact, for one model or for all that were not measured.
  ([`b4b5a75`](https://github.com/Rinkerbel/Audiothecary/commit/b4b5a75),
  [`8c43eab`](https://github.com/Rinkerbel/Audiothecary/commit/8c43eab))
- **While it listens, you see how long everything still takes** and around what time it is done, also for several books together.
  It gets more exact with every round.
  ([`8c43eab`](https://github.com/Rinkerbel/Audiothecary/commit/8c43eab))
- **Runs on** names your graphics cards. With more than one, such as in a laptop, each has a line for CUDA or Vulkan if it can work
  with that.
  ([`8c43eab`](https://github.com/Rinkerbel/Audiothecary/commit/8c43eab))

**Tags and covers**

- The tag editor suggests one genre at a time, also for books that have several, and again after each `;`.
  ([`c80d69f`](https://github.com/Rinkerbel/Audiothecary/commit/c80d69f))
- Several genres are shown with commas, such as "Fantasy, Isekai". In the files and where you edit them, nothing changes.
  ([`7ff1c00`](https://github.com/Rinkerbel/Audiothecary/commit/7ff1c00))
- **Remembered books** says what takes the space, which is nearly always the covers of the books that you edited. The folder of a
  book is only shown if two of them look the same. It is always in the tooltip.
  ([`56024a4`](https://github.com/Rinkerbel/Audiothecary/commit/56024a4))
- The tag editor suggests authors, narrators, series, genres, publishers and languages while you type.
  ([`3682487`](https://github.com/Rinkerbel/Audiothecary/commit/3682487))
- The subtitle has no field of its own any more, unless you changed the list of fields. It is under Other tags, and the online
  lookup still fills it in.
  ([`916626d`](https://github.com/Rinkerbel/Audiothecary/commit/916626d))
- The **Delete** key removes the marked tags under Other tags, and hovering over a field shows the tag that it is saved as.
  ([`7c157fb`](https://github.com/Rinkerbel/Audiothecary/commit/7c157fb))
- Covers can also be limited to 2400 pixels, the size that publishers use for Audible.
  ([`6cc6709`](https://github.com/Rinkerbel/Audiothecary/commit/6cc6709))

**Many books at once**

- **Mark as fixed** in Check books is for remarks about chapters, once you listened to them. Locking a chapter is only for
  **Snap all to pauses**, and is not needed for that.
  ([`2268901`](https://github.com/Rinkerbel/Audiothecary/commit/2268901))
- **Fill in from files… shows the names of all files,** with what is read from each in columns beside it. It offers patterns
  that fit your files, and you can make one: select a part of a name in the list and press the button for it. The
  same field can be there more than once, and if it says two different things, the list shows both. It also understands names that
  end with something like `[ABC]`.
  ([`6cc6709`](https://github.com/Rinkerbel/Audiothecary/commit/6cc6709),
  [`f447553`](https://github.com/Rinkerbel/Audiothecary/commit/f447553),
  [`3a46088`](https://github.com/Rinkerbel/Audiothecary/commit/3a46088))

**Online lookup**

- **An ASIN or ISBN that one site knows** helps to find the book on the others. If you type one, **Several sites** also
  looks for the title and author that belong to it.
  ([`ab9d092`](https://github.com/Rinkerbel/Audiothecary/commit/ab9d092))
- **Back and Next in the lookup** also work when you opened it for one book. They go through the other books of the list.
  ([`22c603a`](https://github.com/Rinkerbel/Audiothecary/commit/22c603a))
- **Tick the chapters that you want,** one by one, instead of all names or none. A book without chapters can get some of
  those that were found, too.
  ([`22c603a`](https://github.com/Rinkerbel/Audiothecary/commit/22c603a))
- **The publisher is the label of the audiobook,** as on Audible: Seven Seas Siren instead of Seven Seas Entertainment, and
  Yen Audio instead of Yen Press, also from RanobeDB.
  ([`c998147`](https://github.com/Rinkerbel/Audiothecary/commit/c998147))
- **Seven Seas has covers and complete descriptions.** The ASIN and the ISBN are left out, because the site is not
  consistent: its ASIN can be of Audible or of Amazon, and some ISBNs in the names of its sound clips are wrong.
  ([`22c603a`](https://github.com/Rinkerbel/Audiothecary/commit/22c603a),
  [`50f6b41`](https://github.com/Rinkerbel/Audiothecary/commit/50f6b41))
- **The window with the plugins has a card for every site,** with its icon, what it is good for and its status. The button
  on the card has the settings of the site, and where its updates come from, which you can change.
  ([`22c603a`](https://github.com/Rinkerbel/Audiothecary/commit/22c603a))

### 🐛 Fixes

**The app**

- **The app could end by itself, without a message.** That was possible when a window was closed while something was still
  loading in the background, and very rarely at other moments.
  ([`2dce5ef`](https://github.com/Rinkerbel/Audiothecary/commit/2dce5ef))
- What moves no longer stutters while books are converted, above all in the library view with many books.
  ([`d8333ec`](https://github.com/Rinkerbel/Audiothecary/commit/d8333ec))
- The window no longer opens a little lower after every start.
  ([`e42acaa`](https://github.com/Rinkerbel/Audiothecary/commit/e42acaa))
- The menu of the columns is no longer cut off when the list has little room, and neither is any other menu of a list.
  ([`6ece895`](https://github.com/Rinkerbel/Audiothecary/commit/6ece895))
- No small white window flashes any more when **Fill in from files** and a few other windows open.
  ([`e0eea15`](https://github.com/Rinkerbel/Audiothecary/commit/e0eea15))
- The app no longer freezes when two covers are read at the same moment.
  ([`22c5152`](https://github.com/Rinkerbel/Audiothecary/commit/22c5152))
- **Show converted file** is grey for a book that was not converted, if its original has the name that
  the new file will get.
  ([`ba8e8ac`](https://github.com/Rinkerbel/Audiothecary/commit/ba8e8ac),
  [`b0d3839`](https://github.com/Rinkerbel/Audiothecary/commit/b0d3839))
- The app no longer overwrites a book in the output folder that it did not make itself, also with **Allow
  overwriting**.
  ([`0f3f551`](https://github.com/Rinkerbel/Audiothecary/commit/0f3f551))
- Tables no longer have a second line right beside their frame.
  ([`b0d3839`](https://github.com/Rinkerbel/Audiothecary/commit/b0d3839))
- The lines between the headings of the list are exactly above those between its columns.
  ([`d518583`](https://github.com/Rinkerbel/Audiothecary/commit/d518583))

**Converting and files**

- Line breaks in a description are the same in every converted file.
  ([`dfd4fc6`](https://github.com/Rinkerbel/Audiothecary/commit/dfd4fc6))

**Finding chapters by listening**

- Fewer words are missing in what was transcribed: the speech program no longer skips parts of a piece, and where two
  pieces meet, nothing between is lost if the reader says the same words twice.
  ([`6496478`](https://github.com/Rinkerbel/Audiothecary/commit/6496478))
- The window no longer stands still at the end of a round, after listening to a long book, or at the start of checking the chapters
  that a book has.
  ([`e08702e`](https://github.com/Rinkerbel/Audiothecary/commit/e08702e),
  [`c8a8f02`](https://github.com/Rinkerbel/Audiothecary/commit/c8a8f02))
- Listening no longer fails when Whisper breaks off while it works out the exact time of the words. That one place then gets less exact times.
  ([`8c43eab`](https://github.com/Rinkerbel/Audiothecary/commit/8c43eab))
- In dark mode, only the round button that is chosen looks chosen.
  ([`88c229e`](https://github.com/Rinkerbel/Audiothecary/commit/88c229e))
- Windows no longer flash white when they open, and neither do small squares in the middle of the screen.
  ([`9b745a1`](https://github.com/Rinkerbel/Audiothecary/commit/9b745a1))

**Tags and covers**

- After **Update files** or a new name, a book keeps its transcript, its pauses, its hidden remarks and its small cover, and a
  book that was converted before is still recognized.
  ([`06addbc`](https://github.com/Rinkerbel/Audiothecary/commit/06addbc))
- **Removing a tag under Other tags no longer changes a field.** If the part came from the tag `PART`, for example, it stays
  in the field, in its own tag.
  ([`f272552`](https://github.com/Rinkerbel/Audiothecary/commit/f272552))

## 1.6

### ⭐ Highlights

- **Books that are split into several files become one book.** The app does it by itself where the tags are
  clear, and otherwise with **Join into one book…**. The sound has no gaps. Chapters can be merged from the
  files, or every file becomes one.
  ([`9f214c4`](https://github.com/Rinkerbel/Audiothecary/commit/9f214c4),
  [`5238c5b`](https://github.com/Rinkerbel/Audiothecary/commit/5238c5b))
- **The chapters of a book can be edited:** their names, when they start, and how many there are.
  ([`b5e7db6`](https://github.com/Rinkerbel/Audiothecary/commit/b5e7db6))
- **Update tags** writes the tags, cover and chapters without encoding anything. It changes the converted
  books, or a dropped `.m4b`, `.m4a`, `.mp4` or `.opus` file itself, so the app is also a tag editor.
  ([`280aff2`](https://github.com/Rinkerbel/Audiothecary/commit/280aff2))
- Long MP3 files are converted much faster, and a single MP3 is also encoded in parts. Long books are joined much
  faster on Windows.
  ([`6efd068`](https://github.com/Rinkerbel/Audiothecary/commit/6efd068),
  [`783b711`](https://github.com/Rinkerbel/Audiothecary/commit/783b711))

### 📦 Which file you need

**Windows:** start `Voice.Audiobook.Converter.exe`. **Linux:** needs glibc 2.38 or newer, such as Ubuntu
24.04. Make `voice-audiobook-converter` executable first.

### ⬆️ If you come from 1.5

- The sites of the online lookup are no longer part of the app. Unpack `lookup-sources.zip` into the folder that
  **Open sources folder** opens.
- Everything the app saves is now in one folder next to it, `Voice Audiobook Converter data` (on Linux
  `voice-audiobook-converter-data`). Your settings and edits move into it at the first start.
- To give books that are already converted the new tags, select them and press **Update tags**.

### ✨ New features

- **Audiobookshelf and other players understand more of the converted books:** the publisher, all genres, the
  year, a title and an album artist, and a sort order that keeps a series in order.
  ([`c2781f2`](https://github.com/Rinkerbel/Audiothecary/commit/c2781f2),
  [`b7e9ab7`](https://github.com/Rinkerbel/Audiothecary/commit/b7e9ab7))
- The tag editor of one book has **Back** and **Next**, which save it and go through the list.
  ([`b194277`](https://github.com/Rinkerbel/Audiothecary/commit/b194277))
- The tag editor has a field for the subtitle, unless you customized its fields.
  ([`b7e9ab7`](https://github.com/Rinkerbel/Audiothecary/commit/b7e9ab7))
- The Windows taskbar and the title of the window show the progress of all books.
  ([`cadfe14`](https://github.com/Rinkerbel/Audiothecary/commit/cadfe14))
- The list of books is still there after a restart. Books whose files are gone are red, and **Remove missing
  books** takes them out.
  ([`8f61cc9`](https://github.com/Rinkerbel/Audiothecary/commit/8f61cc9))
- A button in the corner switches between the light theme, the dark theme and that of the system.
  ([`1d69583`](https://github.com/Rinkerbel/Audiothecary/commit/1d69583))
- The arrow beside the title of the selected book collapses its details, for small screens.
  ([`00c3b09`](https://github.com/Rinkerbel/Audiothecary/commit/00c3b09))
- It can add chapters with their times to a book that has none or other ones. If the book is up to 10 percent
  longer or shorter than the one that was found, the times are estimates, and it says so.
  ([`b5e7db6`](https://github.com/Rinkerbel/Audiothecary/commit/b5e7db6),
  [`6af01f6`](https://github.com/Rinkerbel/Audiothecary/commit/6af01f6))
- The piece of a puzzle in the corner shows the installed sources. The app looks for newer ones when it starts,
  and asks before it uses them. You can also write a source yourself, see the README.
  ([`309257d`](https://github.com/Rinkerbel/Audiothecary/commit/309257d),
  [`bf70e4f`](https://github.com/Rinkerbel/Audiothecary/commit/bf70e4f))

### 🔧 Smaller changes

- Discontinuous transmission no longer slows a book down, because it is encoded in parts too.
  ([`a76016f`](https://github.com/Rinkerbel/Audiothecary/commit/a76016f))
- The status says when a book is being prepared, joined, tagged or checked, instead of staying at 100%.
  ([`4d726b8`](https://github.com/Rinkerbel/Audiothecary/commit/4d726b8))
- Selecting books and resizing columns respond at once, also in a long list. The columns are easier to tell
  apart, and empty cells have a dim dash and are always last when you sort.
  ([`bf70e4f`](https://github.com/Rinkerbel/Audiothecary/commit/bf70e4f),
  [`5a433dc`](https://github.com/Rinkerbel/Audiothecary/commit/5a433dc),
  [`c31258a`](https://github.com/Rinkerbel/Audiothecary/commit/c31258a))
- Tooltips no longer repeat what can be read anyway, and long texts in them keep their lines.
  ([`a76016f`](https://github.com/Rinkerbel/Audiothecary/commit/a76016f))
- Entries of the right-click menu that would change nothing are greyed out.
  ([`1750abd`](https://github.com/Rinkerbel/Audiothecary/commit/1750abd))
- **Detailed log** is called **Debug log**, says more, and can be switched on while books are converted.
  ([`4d726b8`](https://github.com/Rinkerbel/Audiothecary/commit/4d726b8))
- Seven Seas looks in the list of all its audiobooks and finds more, such as the narrator and the ASIN.
  ([`5e585cb`](https://github.com/Rinkerbel/Audiothecary/commit/5e585cb))
- A click on a column sorts the results, and long texts can be scrolled and edited in place.
  ([`58e2547`](https://github.com/Rinkerbel/Audiothecary/commit/58e2547),
  [`5e585cb`](https://github.com/Rinkerbel/Audiothecary/commit/5e585cb))
- It says clearly when a search failed and why.
  ([`bf70e4f`](https://github.com/Rinkerbel/Audiothecary/commit/bf70e4f))
- Looking up the covers of several books saves each one when you choose it.
  ([`b194277`](https://github.com/Rinkerbel/Audiothecary/commit/b194277))
- For Audnexus, **Open in browser** and **Copy link** lead to its own data, because Audible asks for a login.
  ([`4d726b8`](https://github.com/Rinkerbel/Audiothecary/commit/4d726b8))

### 🐛 Fixes

- The part of a book without a series is kept. Before, it disappeared when it was typed in.
  ([`23fbaf1`](https://github.com/Rinkerbel/Audiothecary/commit/23fbaf1))
- The expected size fits long books better, and an `.m4b` file no longer plays a few milliseconds too much at
  its end.
  ([`b7e9ab7`](https://github.com/Rinkerbel/Audiothecary/commit/b7e9ab7),
  [`a76016f`](https://github.com/Rinkerbel/Audiothecary/commit/a76016f))
- Enter takes over a number that was typed in the list. Before, only Tab did.
  ([`16d4020`](https://github.com/Rinkerbel/Audiothecary/commit/16d4020))

## 1.5

### ⭐ Highlights

- Two progress bars: one for all books and one for the book that is being converted, with its parts. Every
  running book also has a bar in the Status column.
  ([`876d501`](https://github.com/Rinkerbel/Audiothecary/commit/876d501))
- Books go straight into the output folder now. New options keep the folder structure, save next to the
  originals, or replace them. A replaced original goes to the recycle bin after its new file was checked.
  ([`d87ce0e`](https://github.com/Rinkerbel/Audiothecary/commit/d87ce0e),
  [`876d501`](https://github.com/Rinkerbel/Audiothecary/commit/876d501))

### 📦 Which file you need

**Windows:** start `Voice.Audiobook.Converter.exe`. **Linux:** needs glibc 2.38 or newer, such as Ubuntu
24.04. Make `voice-audiobook-converter` executable first.

### ⬆️ If you come from 1.4

If you converted books into subfolders before, tick Keep folder structure so that they are found again.

### ✨ New features

- The language of a book is also set on the audio track.
  ([`d87ce0e`](https://github.com/Rinkerbel/Audiothecary/commit/d87ce0e))
- Right-click a lookup result to open its page or copy the link.
  ([`5925ff5`](https://github.com/Rinkerbel/Audiothecary/commit/5925ff5))

### 🔧 Smaller changes

- After Stop the bars are empty again, and Convert all goes on with the books that are not finished.
  ([`876d501`](https://github.com/Rinkerbel/Audiothecary/commit/876d501))
- The selected book is easier to read: a description without a frame, a shortened file path, the usual
  chapter length without very short ones, and covers with round corners.
  ([`876d501`](https://github.com/Rinkerbel/Audiothecary/commit/876d501),
  [`9ad7ab3`](https://github.com/Rinkerbel/Audiothecary/commit/9ad7ab3))
- File sizes use the units of the system, so they match Explorer on Windows.
  ([`5925ff5`](https://github.com/Rinkerbel/Audiothecary/commit/5925ff5))

### 🐛 Fixes

- Closing the log gives its space back to the list.
  ([`876d501`](https://github.com/Rinkerbel/Audiothecary/commit/876d501))

## 1.4

### ⭐ Highlights

- The online lookup has a Back button, a box to select all tags, and keeps answers for a week. Point at
  a match to see what was compared.
  ([`1344457`](https://github.com/Rinkerbel/Audiothecary/commit/1344457))
- If a site wants to see a person, you can pass the check in a small window, or drop a saved page on the
  lookup.
  ([`1344457`](https://github.com/Rinkerbel/Audiothecary/commit/1344457),
  [`7346d64`](https://github.com/Rinkerbel/Audiothecary/commit/7346d64))

### 📦 Which file you need

**Windows:** start `Voice.Audiobook.Converter.exe`. **Linux:** needs glibc 2.38 or newer, such as Ubuntu
24.04. Make `voice-audiobook-converter` executable first.

### ✨ New features

- Look up only a cover by right-clicking it, and convert or shrink a found cover.
  ([`1344457`](https://github.com/Rinkerbel/Audiothecary/commit/1344457))
- Books can leave the list when they are done.
  ([`b7035f8`](https://github.com/Rinkerbel/Audiothecary/commit/b7035f8))

### 🔧 Smaller changes

- The list fills the window, and the app remembers its size, columns and dividers.
  ([`b7035f8`](https://github.com/Rinkerbel/Audiothecary/commit/b7035f8))
- The selected book shows its description and more about the file, in aligned columns.
  ([`b7035f8`](https://github.com/Rinkerbel/Audiothecary/commit/b7035f8))
- The Opus settings start with bitrate, mode and file type. The rest is under Advanced.
  ([`91edded`](https://github.com/Rinkerbel/Audiothecary/commit/91edded))
- `settings.ini` is easier to read. The old one is converted and kept as `settings-old.ini`.
  ([`b7035f8`](https://github.com/Rinkerbel/Audiothecary/commit/b7035f8))

## 1.3

### ⭐ Highlights

- The online lookup can use Audnexus, Yen Press or Seven Seas, or a site of your own from a file in a
  `sources` folder next to the app.
  ([`e5abf30`](https://github.com/Rinkerbel/Audiothecary/commit/e5abf30))

### 📦 Which file you need

**Windows:** start `Voice.Audiobook.Converter.exe`. **Linux:** needs glibc 2.38 or newer, such as Ubuntu
24.04. Make `voice-audiobook-converter` executable first.

### ✨ New features

- Found values and chapter names can be changed before they are used.
  ([`e5abf30`](https://github.com/Rinkerbel/Audiothecary/commit/e5abf30))

### 🔧 Smaller changes

- Covers show their dimensions, type and size.
  ([`e5abf30`](https://github.com/Rinkerbel/Audiothecary/commit/e5abf30))
- Number fields have arrows, and the date picker follows the colours of the app.
  ([`ff182b8`](https://github.com/Rinkerbel/Audiothecary/commit/ff182b8))
- The app limits how often it asks a site.
  ([`e5abf30`](https://github.com/Rinkerbel/Audiothecary/commit/e5abf30))
