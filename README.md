# PSP-Journal

[![CI](https://github.com/ryukinouu/PSP-Journal/actions/workflows/ci.yml/badge.svg)](https://github.com/ryukinouu/PSP-Journal/actions/workflows/ci.yml)

Read ebooks, manga, manhwa, manhua, webtoons and fanfiction offline on a
PlayStation Portable: books you already have (EPUB, Kindle, FictionBook,
Word, text), comics you already have (CBZ files, folders of pictures), and
stories from [Archive of Our Own](https://archiveofourown.org).
PSP-Journal is **Read** in [Raven Suite](https://raven-suite.com/), and wears
its look.

**What you read lives on the PSP.** The downloader puts it straight onto the
Memory Stick and shows what is there; the computer keeps no library of its
own. You remove a story or a comic on the PSP itself, or from the downloader
while the PSP is connected.

It was called AO3-PSP until December 2026. A Memory Stick with a
`PSP/GAME/AO3Reader` folder keeps being used as it is, and the preferences
are carried over. Stories that an earlier version kept on the computer (in
`Documents\AO3 Stories` or `Documents\PSP-Journal`) are not lost: the
downloader lists them as *Still on this computer* and moves them to the PSP
when you say so.

The project has two halves that meet at a small, documented file format:

| | | |
| --- | --- | --- |
| **Downloader** | Python, desktop | Give its window books that are on the computer (EPUB, Kindle, FictionBook, Word, plain text, Markdown, saved web pages), comics (CBZ files, folders of pictures) or AO3 links; it converts each one for the PSP (a story's formatting, work skins and all; a comic's pages scaled for the screen) and writes it onto the PSP. Give it a tag, a search or your bookmarks and it makes a catalog to choose from on the PSP instead. Comics and catalogs are part of Raven Suite Pro. |
| **Reader** | C, SDL2, PSP homebrew | A 480×272 e-reader: library, chapter list, smooth scrolling, nine themes and six reading fonts, bookmarks, removing what you have finished, vertical reading of everything (the PSP held sideways, like a book), comics side-by-side or at full width as well, and a Browse screen for picking what to download next. Developed for the PSP-3000, and frugal enough for every other model. |

Comics and catalogs come with **[Raven Suite Pro](https://raven-suite.com/)**: Raven Suite
installs the Pro version of PSP-Journal once Pro is on. This repository is
PSP-Journal without them: books and AO3 stories, and a reader that lists a
comic it finds on the Memory Stick and says what it comes with. The sections
below about comics and about browsing describe the Pro version.

![The desktop downloader](docs/screenshots/downloader.png)

> **Unofficial.** This project is not affiliated with or endorsed by the
> Organization for Transformative Works. Stories belong to their authors; this
> is a tool for reading, on your own device, things you could already read in
> a browser. Books and comics are read from files you already have: nothing
> is fetched from a shop or a manga site, and copy protection is not removed.

## Contents

- [Quick start](#quick-start)
- [The downloader](#the-downloader)
- [Linux and macOS](#linux-and-macos)
- [Browsing on the PSP](#browsing-on-the-psp)
- [The reader](#the-reader)
- [Memory Stick layout](#memory-stick-layout)
- [Building the reader](#building-the-reader)
- [How it works](#how-it-works)
- [Development](#development)
- [Fonts and licences](#fonts-and-licences)

## Quick start

**1. The downloader.** On Windows, download
[PSP-Journal.exe](https://github.com/ryukinouu/raven-suite-releases/releases/download/read-latest/PSP-Journal.exe)
and run it. There is nothing to install, Python included. The file is
code-signed (publisher: Mahir Hassan). Windows SmartScreen may still ask
whether you are sure, as it does with programs that few people have
downloaded: **More info → Run anyway**. For Linux and macOS there are
downloads too: see
[Linux and macOS](#linux-and-macos).

To run from the source instead, you need Python 3.10+ (with Tk: on Linux,
`python3-tk` or `python3-tkinter` from the system's packages):

```sh
python -m venv .venv
.venv/Scripts/activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python psp_journal.py               # opens the app
```

**2. The reader.** Connect the PSP with its USB cable and choose **USB
Connection** in its Settings menu (or pick an emulator's memory stick
folder). The downloader notices it by itself. Press **Install reader app**:
it fetches the reader released with this version of the downloader
([`read-vX.Y.Z`](https://github.com/ryukinouu/raven-suite-releases/releases))
and puts it in place. (Run from the source, it installs the reader you have
[built yourself](#building-the-reader) if there is one.)

After that the reader keeps up by itself: whenever the downloader sees a PSP
whose reader is older than the downloader, it puts the new reader on it,
and says so in its activity log. The stories, bookmarks and settings on the
PSP stay as they are, and a cable pulled half-way leaves the old reader in
place. The reader carries the downloader's version (`APP_VERSION` in
`psp_reader/src/common.h` and `__version__` are raised together; the tests
check it), and the version shown in the reader's options panel is how the
downloader tells which one a PSP has.

**3.** Press **Add files…** and choose a book or a comic, or paste a
story's link and press **Download to PSP**. That is the whole workflow; the
sections below are the details.

The PSP needs custom firmware (or any other way of running homebrew) to start
an unsigned `EBOOT.PBP`.

## The downloader

```sh
python psp_journal.py                         # the app
python psp_journal.py LINK [LINK ...]         # or straight from the command line
python psp_journal.py --help
```

`PSP-Journal.exe` is the same program and takes the same arguments. One
thing differs: being a windowed program it does not hold on to a terminal.
It prints there, but the prompt comes back first.

Paste one link per line. Any link that points into a work is fine, including
chapter links such as
`https://archiveofourown.org/works/61971136/chapters/158469586`. Each story
becomes a folder on the PSP's Memory Stick:

```
PSP/GAME/PSPJournal/books/
└── Bellflower/
    ├── meta.txt       title, author, tags, …, and the chapter list
    ├── about.txt      an "About this story" page
    ├── ch01.txt
    ├── ch02.txt
    └── …
```

### Books you already have

**Add files…**, or a file's name on the command line, takes books as well as
pages saved from AO3. A book becomes a story folder like any other: the
reader lists it, keeps your place in it and shows it in every theme and font.

| Kind of file | What is read |
| --- | --- |
| EPUB 2 and 3 (`.epub`, Kobo's `.kepub.epub`) | Chapters from the book's table of contents; its own styling (italics, centred lines, quotes); title, author, series and description. Footnotes that are marked as such follow their chapter. |
| Kindle (`.mobi`, `.azw3`, `.azw`, `.prc`) | The same as from an EPUB, for a book without copy protection. A book of the older kind that marks no chapters is cut at its headings. |
| FictionBook (`.fb2`, `.fb2.zip`) | Parts and chapters, poems, epigraphs, the book's description. A footnote follows the chapter that refers to it. |
| Word (`.docx`) | Chapters at its headings (the *Heading* styles); italics, bold, lists and footnotes; title and author from the document's properties. |
| Plain text (`.txt`) | Paragraphs and chapters are told from the layout: lines broken at a margin or a line for each paragraph, and headings such as "Chapter 4", "PART TWO", "Kapitel 3", "Глава 7" or "XII". Any usual encoding. |
| Markdown (`.md`) | Chapters at its headings. |
| Web pages (`.html`) | The text of the page, cut into chapters at its headings. |

What a file is, is told from what is in it, not from its name.

- **Copy-protected books are not opened.** A book with DRM (most books bought
  in the Kindle, Kobo, Apple or Google stores, and library loans) is
  recognised and refused. PSP-Journal does not remove protection. A Kindle
  book is readable when it has none: one you made or converted yourself, or
  one from a shop or library that sells without it.
- **A book in a script the reader has no font for** (Chinese, Japanese,
  Korean, Arabic, Hebrew, …) is refused too: it would be a book of question
  marks.
- Pictures in a book are not shown. One that has a description is replaced
  by it. A fixed-layout EPUB, which is made of pictures, is refused; a comic
  is read as [a comic](#manga-manhwa-manhua-and-webtoons).
- PDFs, old Word documents (`.doc`), RTF and OpenDocument files are not read.
  Save a document as `.docx` first.
- A book's colours are left out, so that it follows the reader's theme.
- Adding a book again replaces the copy that is on the PSP (same title and
  author). Your place in it stays.

### Manga, manhwa, manhua and webtoons

**Add files…** takes a comic as a CBZ file (a zip of pictures). **Add
folder…** takes one that is a folder: of pictures, or of chapters, each a
folder of pictures or a CBZ file. On the command line, give the name of the
file or the folder. Only what is on the computer is read: PSP-Journal
fetches nothing from manga or webtoon sites.

Comics come with [Raven Suite Pro](https://raven-suite.com/), the
thank-you for people who support the project: Raven Suite installs the Pro
version of PSP-Journal once Pro is on. Books and stories need neither.

- **The pages are made ready on the computer.** Each one is scaled for the
  PSP's screen, once for every way of reading it, and stored as pictures
  the PSP only has to show (JPEG, PNG, WebP, GIF, BMP and AVIF are read).
- **How a comic is read is told from its pictures.** Pictures far taller
  than they are wide make a webtoon: one strip, read downwards. Anything
  else is a book of pages, turned from right to left as a manga is, unless
  the file says otherwise (`ComicInfo.xml`, which comic programs write).
  **A comic is read**, in the window, or `--reading down`, `rtl` or `ltr`
  on the command line, decides it for a comic that comes out wrong.
- **Chapters** are the folders or CBZ files of a folder, or the folders
  inside a CBZ file, in the order of their numbers ("Chapter 2" before
  "Chapter 10"). A picture of two facing pages is cut into the two.
- **A comic that is added again** is renewed (same title), and your place
  in it stays. Chapters that come later join the ones that are there: add
  the folder again when it has new chapters, or the next CBZ file of a
  series (a file whose `ComicInfo.xml` names its series).
- CBR, CB7 and PDF files are not read. Unpack a CBR or CB7 file into a
  folder and add the folder.

### The library is on the PSP

The list in the window, **On your PSP**, is read from the Memory Stick: the
stories, comics and catalogs that are there, and how much room is left.
Nothing is kept on the computer.

- **Downloading needs the PSP.** With no PSP connected the window says so
  and **Download to PSP** waits. Plugging the PSP in, or unplugging it, is
  noticed within a couple of seconds.
- **Remove** deletes a story, a comic or a catalog from the PSP, after
  asking. The reader can do the same without a computer: START in its
  library.
- **If the PSP goes away in the middle** (the cable is pulled, the Memory
  Stick is full), the story that was just fetched is not thrown away and AO3
  is not asked for it twice: it waits on the computer under **Still on this
  computer**, with a **Move to PSP** button. Moving copies it over and then
  deletes it from the computer.
- **A library from an earlier version** is found in the same way. Everything
  in `Documents\AO3 Stories`, `Documents\PSP-Journal` or the folder you had
  chosen is listed under *Still on this computer*; **Move all to PSP** takes
  it over in one go. Your place in a story that is already on the PSP is
  kept, and a newer download on the PSP is never replaced by an older one
  from the computer.

From the command line, the stories go to the PSP that is connected, or to
the one you name:

```sh
python psp_journal.py LINK                    # onto the connected PSP
python psp_journal.py LINK --send-to E:/      # onto this Memory Stick (or PPSSPP's memstick folder)
python psp_journal.py LINK -o some/folder     # into a folder instead, for copying by hand
```

What the conversion takes care of:

- **Structure**: paragraphs, headings, block quotes, lists, tables, rules,
  line breaks, author's notes and chapter summaries.
- **Emphasis**: bold, italic, underline, strikethrough, monospace, small
  text, superscript numerals, ruby text.
- **Work skins.** Authors style things like text-message conversations,
  e-mails, chat logs and letters with custom CSS. The downloader has a small
  CSS engine (selectors, cascade, shorthands, `::before`/`::after` content)
  that works out what each element *looks like* and turns it into something
  the PSP can draw: left and right chat bubbles in the author's colours,
  full-width panels, coloured and highlighted text, blacked-out text. Labels
  that a skin hides stay hidden.
- **Characters.** Curly quotes, dashes and ellipses are kept (the reader's
  fonts have them) or flattened to ASCII if you prefer. Anything the fonts
  cannot draw is replaced by the closest thing they can, and the app tells
  you if a story lost characters that way. The supported set is generated
  from the font files themselves, so the two halves cannot disagree.

Re-downloading a story updates it in place (new chapters, edits) and keeps
your bookmark.

### Being a good guest on AO3

AO3 is run by volunteers and asks automated tools to be gentle. The
downloader:

- identifies itself honestly as a bot in its `User-Agent`; it does not
  pretend to be a browser and does not try to get around the Archive's bot
  protection;
- makes **one request per work** (the "entire work" page), never one per
  chapter, and one per page of a listing you asked for a catalog of: twenty
  works to a request, five pages unless you choose more, twenty-five at the
  most;
- waits at least five seconds between requests and backs off, for minutes if
  need be, when the Archive says it is busy;
- does not log in, so works restricted to registered users are out of reach.
  For those, and whenever the Archive is turning bots away, use AO3's own
  **Download → HTML** button and drop the file on **Add files…**
- only ever fetches what you asked for by name: a link you pasted, or a
  story you picked on the PSP. A catalog is read from the listing's own
  pages and does not open the works on it.

Adult-rated works are only fetched after you tick the box saying you want
them.

## Linux and macOS

The downloader runs on Linux and macOS as well, window and command line
alike. **Neither has been tried on a real Linux PC or Mac yet**: both are
built and tested automatically (the Linux one also under X11 and under
Wayland), but if something does not work, please say so.

**Linux** (a 64-bit PC). Download
[PSP-Journal-linux-x86_64](https://github.com/ryukinouu/raven-suite-releases/releases/download/read-latest/PSP-Journal-linux-x86_64),
make it executable once, and start it:

```sh
chmod +x PSP-Journal-linux-x86_64
./PSP-Journal-linux-x86_64                                  # the app
./PSP-Journal-linux-x86_64 LINK --send-to /media/$USER/PSP  # the command line, as above
```

- It is one file with Python and Tk inside, and needs a system at least as
  recent as Ubuntu 22.04 or Debian 12 (glibc 2.35).
- The window is drawn through X11. On a Wayland desktop (GNOME, KDE Plasma
  and most others) it is shown through **XWayland**, which those desktops
  provide; if yours does not, install XWayland or switch it on. Without any
  display at all (over SSH, on a server) the program says so instead of
  opening a window, and the command line works as everywhere.
- The window follows the desktop's scaling (its `Xft.dpi`, or `GDK_SCALE`).
- The PSP is found where it is mounted: under `/media/$USER`,
  `/run/media/$USER`, `/media` or `/mnt`, or wherever else a FAT or exFAT
  volume is mounted. A memory stick may show its folders as `PSP/GAME` or as
  `psp/game`; both are fine.
- Preferences are kept in `~/.config/PSP-Journal` (`$XDG_CONFIG_HOME`).

**macOS.** Download
[PSP-Journal-macos.zip](https://github.com/ryukinouu/raven-suite-releases/releases/download/read-latest/PSP-Journal-macos.zip),
open it, and move **PSP-Journal.app** to Applications. Its release notes say
which Macs it is for (Apple silicon, and Intel Macs too when the build
allows). The app is not signed by Apple, so the first time macOS refuses to
open it. Then, once: open **System Settings → Privacy & Security**, find the
message about PSP-Journal near the bottom, press **Open Anyway** and confirm.

- The PSP is found in `/Volumes`.
- Preferences are kept in `~/Library/Application Support/PSP-Journal`.
- The command line is the program inside the app:
  `/Applications/PSP-Journal.app/Contents/MacOS/PSP-Journal LINK --send-to /Volumes/PSP`

On both, a story that could not be written to the PSP waits in
`Documents/PSP-Journal`, as on Windows. The Pro version looks for Raven
Suite's file in `~/.config/Raven Suite` or
`~/Library/Application Support/Raven Suite`.

## Browsing on the PSP

The PSP cannot reach AO3 by itself (its browser and its network software are
too old for modern websites), and the reader is an offline program by design.
What it can do is show you a list that the downloader brought along, and
remember what you picked.

Catalogs come with **Raven Suite Pro**, the thank-you for people who
support the project. A supporter enters their key once on the Pro page of
Raven Suite (the app that installs PSP-Journal), which then installs the Pro
version of PSP-Journal and keeps a small signed file for this computer,
`%APPDATA%\Raven Suite\entitlement.json` (on Linux and macOS, see
[above](#linux-and-macos)). The Pro version only reads that file and checks
its signature: nothing is sent anywhere. Stories, and the stories asked for
on the PSP, download as always in either version.


1. **Make a catalog.** Paste the link of a page that lists works: a tag
   (`…/tags/Fluff/works`), a search or a filtered listing, your bookmarks, a
   series, an author's works, a collection. The downloader reads the first
   pages of that listing (100 works unless you choose otherwise) and keeps
   only what the listing says about each work: title, author, tags, summary,
   word count, kudos. That is one or two kilobytes a work, so a thousand
   works is a megabyte or two. The catalog is written onto the PSP like a
   story is.
2. **Browse.** In the reader, □ in the library opens *Browse*. Pick a
   catalog, look through its works, open one to read its summary and tags,
   and press ✕ on the ones you want. They are marked *Requested*, and written
   to a small file on the Memory Stick.
3. **Next time the PSP is plugged in**, the downloader shows **Get the
   stories asked for on the PSP**. One press downloads them onto the PSP and
   takes them off the list.

A catalog is a snapshot. Making it again from the same link updates it;
**Remove** in the downloader, or START in the reader's list of catalogs,
deletes it from the PSP. Listings
that need an account (your own private bookmarks, works restricted to
registered users) cannot be fetched, and at times the Archive turns all
automated tools away. Either way: open the page in your browser, save it
(Ctrl+S) and give the saved file to **Add files…**. Each saved page is
twenty works, and the pages of one listing add up to one catalog.

From the command line:

```sh
python psp_journal.py "https://archiveofourown.org/tags/Fluff/works" --pages 2
python psp_journal.py --requests                    # download what was asked for on the PSP
```

## The reader

| | |
| --- | --- |
| ![The library](docs/screenshots/reader-library.png) | ![A story's chapter list, with a bookmark](docs/screenshots/reader-chapters.png) |
| ![Reading in the dark theme](docs/screenshots/reader-dark.png) | ![Reading in the light theme](docs/screenshots/reader-light.png) |
| ![Reading in the pink theme](docs/screenshots/reader-pink.png) | ![The library in the pink theme](docs/screenshots/reader-pink-library.png) |
| ![A text-message conversation from a work skin](docs/screenshots/reader-messages.png) | ![The options panel](docs/screenshots/reader-options.png) |

These are the PSP build's own screenshots, taken while it ran in PPSSPP. The
story is a short original one that ships with the tests.

| Button | Library and chapter list | While reading |
| --- | --- | --- |
| D-pad ↑ ↓ | Move | Scroll one line (hold to keep going) |
| L / R | Page up / down | Previous / next page |
| ✕ | Open | Next page |
| ○ | Back | Back to the chapter list (saves your place) |
| △ | Next theme (its name is shown) | Next theme (its name is shown) |
| □ | Library: Browse | Text size: small, medium, large, extra large |
| D-pad ← → | | Previous / next chapter (press twice) |
| Analog stick | | Scroll smoothly, at any speed |
| START | Library: remove the story | Save your place now |
| SELECT | Options | Options: theme, text size, font, vertical reading |
| HOME | Quit (saves your place) | Quit (saves your place) |

- **Removing a story or a comic** is START on it in the library. The reader
  names it and asks first: ✕ removes it from the Memory Stick, with your
  place in it; ○ keeps it. This is how you make room, and it needs no
  computer.
- **Paging on at the end of a chapter** takes you to the next one, and
  paging back at the top returns to the end of the previous one. Chapter
  changes always take two presses, so a stray button never loses your page.
- **Your place is saved** to `save.dat` in the story's folder when you leave
  a chapter, press START, change chapter or quit, and quietly once a page has
  been on screen for a few seconds. The library shows how far through each
  story you are; *Continue reading* takes you back to the exact line.
- **Pages end in sensible places.** A page stops at a whole line; a chat
  bubble or short note moves to the next page instead of being cut in half,
  and a heading is never left alone at the bottom. L always takes you back
  to exactly the page R came from.
- The screen is kept awake while you read, and allowed to sleep if you put
  the PSP down for ten minutes.

![START in the library: the reader asks before it removes a story](docs/screenshots/reader-remove.png)

### Vertical reading

Anything that is read can be read with the PSP held sideways, its left end
(the D-pad) down. The screen is then 272 wide and 480 high: the page of a
book. In the options panel (SELECT), **Stories** switches it for stories,
books, the *About* pages and the pages of works in a catalog, and **Comics**
for comics (below). A chapter that is open is laid out again for the other
width and stays at its place.

| | | | |
| --- | --- | --- | --- |
| ![Vertical reading: a story](docs/screenshots/reader-vertical.png) | ![Vertical reading: a text-message conversation](docs/screenshots/reader-vertical-messages.png) | ![Vertical reading: a page of a manga](docs/screenshots/reader-comic-vertical.png) | ![Vertical reading: a webtoon](docs/screenshots/reader-webtoon-vertical.png) |

(The pictures are turned as the PSP is held.) Held so, the buttons are where
the hand finds them:

| Button | In vertical reading |
| --- | --- |
| D-pad ← | Down: it is the arrow that points down. One line of a story, a short way of a comic (hold to keep going) |
| D-pad → | Up |
| Analog stick | Scroll smoothly: left is down |
| L | Next page: held sideways it is the lower shoulder button, under the finger that holds the PSP |
| R | Previous page |
| ✕ | Next page |
| D-pad ↓ / ↑ | Next / previous chapter (press twice); in a catalog, the next work and the one before |

Everything else is as in the tables: ○ back, △ theme, □ text size (in a
comic, the next way of reading), START, SELECT. The line at the foot of the
page and the messages are turned with the page. The lists and the options
panel are not: they stay the way the PSP is usually held.

### Reading a comic

A comic is on the same shelf as the stories, and opens to its chapter list
in the same way. There are three ways of reading one. □ goes from one to the
next while you read, and the options panel (SELECT) has them as **Comics**;
the choice is kept.

**Vertical reading**, as above, is what a comic opens in. The comic runs
down the screen: a webtoon as one unbroken strip, a book page under page.

| ![Side-by-side: two pages of a manga](docs/screenshots/reader-comic-side.png) | ![Full width](docs/screenshots/reader-comic-full.png) |
| --- | --- |
| ![The options panel, with the way a comic is read](docs/screenshots/reader-comic-options.png) | ![Comics and a story in the library](docs/screenshots/reader-comic-library.png) |

**Side-by-side.** The PSP held as usual, two whole pages on the screen, in
the order the book is read (a manga's first page on the right). A press
turns the page as a leaf is turned. The cover, and a page too wide for half
the screen, is shown alone. A page that is alone keeps its side of the open
book: the cover lies where the front of the closed book is (on the left in
a manga), a last page with none beside it on the other side. A webtoon has
no pages to put side by side, so □ skips this way in one.

**Full width.** The PSP held as usual, the page as wide as the screen, and
you scroll down it. This is the largest a page gets, for lettering that is
too small in the other two.

| Button | Vertical reading (PSP sideways) | Side-by-side | Full width |
| --- | --- | --- | --- |
| D-pad ← | Scroll down (it is the arrow that points down) | Next pages in a manga, the ones before otherwise | Previous chapter |
| D-pad → | Scroll up | The pages before in a manga, the next otherwise | Next chapter |
| D-pad ↑ | Previous chapter | The pages before | Scroll up |
| D-pad ↓ | Next chapter | Next pages | Scroll down |
| Analog stick | Scroll smoothly: left is down | | Scroll smoothly |
| L | Next screenful, or the next page | The pages before | The screenful before |
| R | The screenful or the page before | Next pages | Next screenful |
| ✕ | Next screenful, or the next page | Next pages | Next screenful |
| □ | Side-by-side | Full width | Vertical reading |
| ○ | Back to the chapter list (saves your place) | the same | the same |
| START | Save your place now | the same | the same |
| SELECT, △ | Options; next theme | the same | the same |

- **Held sideways, L is the lower of the two shoulder buttons**, under the
  finger that holds the PSP: it is the one that goes on.
- **In a book of pages, vertical reading goes page by page**: L and ✕ stop
  at the top of the next page when it is less than a screenful away, so a
  page is not cut in two by a press.
- **At the end of a chapter** the buttons that go on take you into the next
  one, and at its top the ones that go back return to the end of the one
  before. The two buttons that change chapter ask for a second press.
- **Your place** is kept as in a story, and is the same place in all three
  ways of reading.
- The themes colour the bars and the lists; a comic's pages are shown as
  they are.

### Themes and fonts

△ goes round nine themes and names each one as it comes; the options panel
(SELECT) has them too, with the text size and the font. The reader remembers
all three.

| | |
| --- | --- |
| ![Reading in the sepia theme](docs/screenshots/reader-sepia.png) | ![Reading in the forest theme](docs/screenshots/reader-forest.png) |
| ![Reading in the dusk theme](docs/screenshots/reader-dusk.png) | ![Reading in the night theme](docs/screenshots/reader-night.png) |
| ![Reading in the monochrome theme](docs/screenshots/reader-mono.png) | ![A text-message conversation in the monochrome theme](docs/screenshots/reader-mono-messages.png) |

- **Dark**: Raven Suite's ink, blue-black with soft white text.
- **Light**: paper.
- **Pink**: rose paper with plum ink, and little hearts in the bars, the
  toasts and the breaks between scenes.
- **Sepia**: warm cream paper with brown ink, easy on the eyes for long
  sessions.
- **Forest**: pale sage paper with deep green ink, and leaves.
- **Dusk**: deep violet with lavender-white text, and a crescent moon.
- **Night**: true black with dim amber text, for reading in bed with the
  lights off. Bright colours (buttons, authors' colours) are toned down
  with it, and its ornament is a small star.
- **High contrast**: white on black, with yellow for what is selected.
- **Monochrome**: black, white and the greys between, with no colour at
  all. White marks what matters, and colours from elsewhere (the buttons,
  authors' colours) are shown as greys.

In every theme the text is at least 7:1 against its page and the secondary
text at least 4.5:1. Authors' colours are kept (as greys in Monochrome), and
adjusted when they would be unreadable on the current background.

There are six reading fonts, each with regular, bold, italic and bold
italic:

| Font | Typeface | What it is like |
| --- | --- | --- |
| Serif | Literata | The default: a book face made for screens |
| Sans | Atkinson Hyperlegible Next | Letters made to be told apart at a glance |
| Classic | Charis SIL | A traditional book face, drawn for low-resolution printers and fully hinted, so it is crisp on the PSP's screen |
| Slab | Bitter | Sturdy slab serifs, dark and even on the page |
| Rounded | Nunito | A soft, round sans |
| Dyslexic | OpenDyslexic | Heavy-bottomed, widely spaced letters for readers with dyslexia; set a little smaller, with more room between lines |

| | |
| --- | --- |
| ![Reading in the Classic font](docs/screenshots/reader-font-classic.png) | ![Reading in the Slab font](docs/screenshots/reader-font-slab.png) |
| ![Reading in the Rounded font](docs/screenshots/reader-font-rounded.png) | ![Reading in the Dyslexic font](docs/screenshots/reader-font-dyslexic.png) |
| ![Reading in the high-contrast theme](docs/screenshots/reader-contrast.png) | ![Reading in the Sans font](docs/screenshots/reader-font-sans.png) |

### Browse

□ in the library lists the [catalogs](#browsing-on-the-psp) on the Memory
Stick.

| | |
| --- | --- |
| ![Browse: the works of a catalog, two of them requested](docs/screenshots/reader-catalog.png) | ![Browse: a work's page, with its summary](docs/screenshots/reader-work.png) |

| Button | List of catalogs | A catalog's works | A work's page |
| --- | --- | --- | --- |
| D-pad ↑ ↓, L / R | Move | Move | Scroll, page |
| ✕ | Open | Open the work's page | Ask for the story, or take that back |
| □ | | Ask for the story, or take that back | Text size |
| D-pad ← → | | | Previous / next work |
| START | Remove the catalog (asks first) | | |
| ○ | Back to the library | Back | Back |

A work's page is its summary, tags and numbers, shown in the same view that
shows chapters, so the text size, font and theme you read with apply. Works
you have asked for say *Requested*; works that are already in the library
say *On PSP* (asking for one of those again fetches its new chapters). Your
requests are saved the moment you make them.

## Memory Stick layout

```
ms0:/                              (the Memory Stick)
└── PSP/
    └── GAME/
        └── PSPJournal/
            ├── EBOOT.PBP          the reader; fonts are built in
            ├── settings.dat       created by the reader (theme, text size, font, vertical reading)
            ├── requests.txt       created by the reader (stories you asked for)
            ├── books/
            │   ├── Bellflower/
            │   │   ├── meta.txt
            │   │   ├── about.txt
            │   │   ├── ch01.txt
            │   │   ├── ch02.txt
            │   │   ├── …
            │   │   └── save.dat   created by the reader (your place)
            │   └── Another_Story/
            │       └── …
            ├── comics/
            │   └── Paper_Lanterns/
            │       ├── meta.txt
            │       ├── about.txt
            │       ├── c001.pjc   a chapter: its pages, ready for the screen
            │       ├── …
            │       └── save.dat   created by the reader (your place)
            └── catalog/
                └── Works_in_Fluff.txt
```

This is the whole library: the downloader writes it, lists it and removes
from it, and never overwrites a `save.dat`. By hand: create
`PSP/GAME/PSPJournal/`, copy `EBOOT.PBP` into it, and copy story folders
(made with `-o some/folder`) into `PSP/GAME/PSPJournal/books/`, comics from
`some/folder/comics/` into `PSP/GAME/PSPJournal/comics/` and catalogs from
`some/folder/catalog/` into `PSP/GAME/PSPJournal/catalog/`. Deleting a
story's or a comic's folder by hand removes it.

The reader appears under **Game → Memory Stick** as *PSP-Journal*. It works
from whichever folder its `EBOOT.PBP` is in, so a Memory Stick that has
`PSP/GAME/AO3Reader/` from before the project was renamed keeps that folder:
the downloader goes on writing there, and updates the reader in it.

### Trying it in an emulator

[PPSSPP](https://www.ppsspp.org) works the same way. Point the downloader's
PSP target at PPSSPP's `memstick` folder, install and download as above,
then open `memstick/PSP/GAME/PSPJournal/EBOOT.PBP` from PPSSPP.

## Building the reader

The reader builds with the [pspdev](https://pspdev.github.io) toolchain. The
toolchain's Docker image has everything needed, including SDL2 and
SDL2_ttf:

```sh
# from the repository root
docker run --rm -v "$PWD":/src -w /src/psp_reader pspdev/pspdev make
```

(In PowerShell, write `${PWD}` instead of `"$PWD"`.)

The result is `psp_reader/EBOOT.PBP`. `make dist` additionally lays out
`dist/PSPJournal/` ready to copy to `PSP/GAME/`, and `make clean` removes the
build products.

Every push is also built by GitHub Actions. When the tests and the builds
pass on `main`, the workflow replaces the
[latest build](https://github.com/ryukinouu/raven-suite-releases/releases/tag/read-latest)
release with the new `EBOOT.PBP`, `PSP-Journal.exe` and
`PSP-Journal-linux-x86_64`, so those downloads are always the current code.
The macOS app is built only when the version is raised (and when the
workflow is started by hand); the latest build release carries the one of
the current version. That release lives in the public
`raven-suite-releases` repository, where Raven Suite installs PSP-Journal from; the
workflow writes to it with the `RELEASES_TOKEN` secret.

## How it works

```
 archiveofourown.org                                   PSP
        │                                               ▲
        ▼                                               │ USB / Memory Stick
  fetch ─────────► ao3 ─────────► convert ──────────► bundle ─────────► books/<story>/
  polite HTTP      parse the      HTML + work-skin     meta.txt, about.txt,
                   work page      CSS → markup         chNN.txt
                                       ▲
                                  css, textnorm

                   library ◄──────────────────────────────────────── requests.txt
                   downloads what was asked for, as above

  a book in a ───► ebook ────────► convert ──────────► bundle ─────────► books/<book>/
  file             epub, kindle,  the book's own CSS
                   fb2, word,     → markup
                   plaintext

  (the names are modules of the pspjournal package)
```

The Pro version has two more rows: a listing's pages become a catalog, and
a comic's pictures its chapter files.

The file formats in the middle are specified in
[docs/FORMAT.md](docs/FORMAT.md). They are plain text with a handful of
`{tags}`, chosen so that the PSP never has to parse HTML or CSS and can
find its place in a file with nothing more than a byte offset. Chapters are
stored as paragraphs rather than pre-wrapped lines: the PSP breaks the lines
itself, which is what allows proportional fonts and a choice of text size.

### Reader internals

The reader is C in `psp_reader/src`, split so that only
one file knows it is running on a PSP:

| File | Role |
| --- | --- |
| `platform.c` | The only PSP-specific code: pad, HOME/exit and power callbacks, clock, battery. A desktop implementation of the same interface lives beside it. |
| `gfx.c` | Software canvas: fills, rounded boxes, alpha-blended glyphs in RGB565. |
| `fonts.c` | Glyph cache over SDL_ttf, with per-glyph fallback (text → symbols → emoji). |
| `markup.c` | Tokenizer for the chapter markup. |
| `stream.c` | Buffered sequential reader and a random-access window over a file. |
| `layout.c` | Streaming line breaker: chapter file → index of display lines. |
| `reader.c` | The reading view: scrolling, paging, drawing, for a page as wide and as high as it is told. |
| `library.c`, `save.c` | Story and comic folders, `meta.txt`, bookmarks, settings. |
| `ui.c`, `main.c` | Themes, lists, bars, toasts; the screens and the main loop. |

A few decisions worth explaining:

**Chapters are never loaded into memory.** Opening a chapter makes one pass
over the file through an 8 KB buffer and records, for every line that will
appear on screen, a 32-byte entry: where its bytes are, where it sits on the
page, and what formatting is in effect when it starts. Drawing a screen then
means fetching the bytes of a dozen lines through a 48 KB sliding window.
Memory use depends on the number of lines, not the size of the file: a
500 KB chapter needs a few hundred kilobytes of index. The reader does not
ask for the PSP-2000/3000's extra memory, so nothing about it is specific to
one model.

**The bookmark is a byte offset.** Not a page number, not a scroll position.
Change the text size and the reader lays the chapter out again and finds the
line containing that byte, so your place survives any setting change.

**Pages are computed from the line index.** There is no fixed page height:
each page ends at the last line that fits, pulled back so that a short box
stays whole and a heading keeps the text under it. When a chapter opens the
reader walks those breaks once and remembers where every page starts, which
is what makes the footer's "7 / 165" exact and lets L undo R. Scrolling by
lines or with the analog stick moves freely between those positions.

**Text is drawn by the app, not by SDL_ttf.** SDL_ttf rasterises each glyph
once; the reader keeps the 8-bit coverage bitmaps in a 1.5 MB arena behind a
hash table and composes text itself. That makes mixed styles, colours,
highlights, per-glyph font fallback and baseline alignment across fonts
straightforward, and keeps scrolling cheap.

**Frames are only drawn when something changes.** The page is composed on
the CPU into one 16-bit texture and handed to the GPU as a single quad;
between button presses the main loop sleeps on the vertical blank. Good for
the battery, which is the point of an e-reader.

**A frame comes on between two refreshes of the screen.** The PSP draws its
screen from the top down, 60 times a second. A frame shown part way down
leaves the two parts of the screen a frame apart for an instant, which is
seen as a tear in whatever moves. So the system changes the picture at the
vertical blank and the reader waits for it; a frame that took longer than
a refresh is shown at the next one.

**Vertical reading turns the picture, not the program.** The reading view
does not know the screen: it lays a chapter out for a canvas of some width
and height. For the PSP held sideways that is a canvas of 272 by 480 in
memory, and the finished page is copied onto the screen a quarter turned, a
band of rows at a time so that the copy stays in the processor's cache.
Bookmarks, paging and every kind of formatting are the same code either way.

**File handles are not kept open.** A PSP can be put to sleep at any moment
and memory-stick handles do not survive that, so the text window opens,
reads and closes each time it refills.

**Fonts are compiled into the executable** (`src/assets.S`), about 2.6 MB
for twenty-seven faces, so `EBOOT.PBP` is the entire install. Switching
fonts opens the new ones straight from memory; with the chapter laid out
again, that takes about a tenth of a second at most.

**The engine is testable off-device.** The layout engine takes glyph widths
through a callback and has no SDL or PSP dependency; its unit tests use a
fake font where every character is 10 px wide. The whole app also builds for
desktop and can be driven by a script that presses buttons, saves
screenshots and records what is on screen at each stop (which chapter, how
far in, text size, theme, the message shown, and any pixel that is not grey
in the Monochrome theme). CI plays that script with no
display attached and compares the record with an expected file, so "X opens
the chapter" and "START saves the page" are tested on every push.

### Limits

- Scripts the embedded fonts do not cover (Chinese, Japanese, Korean,
  Arabic, Hebrew, …) are not supported; a CJK font alone would be several
  times the size of the whole app. Such text is replaced when downloading.
- Images in a story or a book are represented by their alt text.
- Emoji are monochrome.
- A comic's pages are scaled to the PSP's screen (480×272) when they are
  added, and there is no zooming in: full width is the largest a page gets.
  Very small lettering stays small.

## Development

```sh
pip install -r requirements-dev.txt
python -m pytest tests                       # downloader: parser, CSS engine, converter, …

cd psp_reader
make -f desktop.mk test                      # reader: unit tests (layout engine, settings, removing stories)
make -f desktop.mk                           # reader as a desktop program
build/desktop/pspjournal path/to/PSPJournal    # folder that contains books/
make -f desktop.mk shots                     # end-to-end test: two scripted runs (a story; a shelf with a comic on it), checked; saves screenshots
```

The desktop build needs a C compiler, SDL2 and SDL2_ttf. Keys:
arrows = D-pad, `Z` = ✕, `X` = ○, `T` = △, `S` = □, `A`/`D` = L/R, Space =
START, Tab = SELECT, `[` `]` = analog stick up and down, `;` `'` = left and
right.

The same script runs on the real build: `python tools/run_in_ppsspp.py
--ppsspp path/to/ppsspp` installs `EBOOT.PBP` and the sample story into a
folder of their own on PPSSPP's memory stick (so nothing of yours there is
touched), plays `psp_reader/tests/autotest.txt`, makes the same comparisons
and collects the screenshots. With `--download` it tests the build that CI
released, which needs no toolchain on your machine.

A scripted run does not wait for the screen, so that every run is the same.
Between `live` and `live off` in a script the reader behaves as it does in
use: frames wait for the screen.

The downloader's executable is made with [PyInstaller](https://pyinstaller.org):

```sh
pyinstaller psp_journal.spec    # -> dist/PSP-Journal.exe, dist/PSP-Journal-linux-x86_64 or dist/PSP-Journal.app
```

PyInstaller packages for the system it runs on, so this gives a Windows
program on Windows, a Linux one on Linux and a macOS app on a Mac. CI builds
all three, and before publishing it has each packaged program open its
window and convert a saved story, because what goes wrong with packaging (a
theme file or a library left out) only shows when the result is run. (The
Linux one opens its window on a display without a screen, Xvfb, and also
has to say, without one, why it cannot open it.) The macOS app is zipped
with `ditto -c -k --keepParent PSP-Journal.app PSP-Journal-macos.zip`.

Repository layout:

```
psp_journal.py          entry point of the downloader
psp_journal.spec        how the downloader is packaged (Windows, Linux, macOS)
pspjournal/               downloader package (fetch, parse, CSS, convert, bundle, books, GUI)
tests/                pytest suite and HTML fixtures
psp_reader/
  Makefile            PSP build
  desktop.mk          desktop build and tests
  src/                the reader
  assets/             embedded fonts, menu icon and backdrop
  tests/              C unit tests, sample story, autotest scripts
tools/                font subsetting, art and screenshot scripts
docs/FORMAT.md        the file formats: story folders, requests
```

`tools/build_fonts.py` regenerates the embedded fonts from their upstream
releases (instancing, subsetting, renaming) together with
`pspjournal/font_coverage.py`, the table that tells the downloader what the
reader can draw.

## Fonts and licences

Copyright (C) 2026 Mahir Hassan. PSP-Journal itself (the downloader, the reader, the tools, the tests and
the artwork) is free software: you can share and change it under the GNU General Public License, version 3 or
(at your option) any later version. See [LICENSE](LICENSE). The licence covers the code, not the Raven Suite name, the raven logo or the apps' names and icons: see [TRADEMARKS.md](TRADEMARKS.md). The fonts are other people's work and keep their own licences.

The Pro version of PSP-Journal adds comics (manga, manhwa, manhua and webtoons) and catalogs.
Its code is not part of this repository and not under this licence. Changes sent to this
repository may also be used in the Pro version.

The reader embeds subsets of the following typefaces, renamed as their
licences ask of modified versions (their licences reserve the names Charis,
SIL, Bitter Pro and OpenDyslexic, so the reader calls those Classic, Slab
and Dyslexic).
The licence texts are in
[`psp_reader/assets/fonts/licenses`](psp_reader/assets/fonts/licenses).

| Embedded as | From | Licence |
| --- | --- | --- |
| Reader Serif | [Literata](https://github.com/googlefonts/literata) | SIL OFL 1.1 |
| Reader Sans | [Atkinson Hyperlegible Next](https://www.brailleinstitute.org/freefont/) | SIL OFL 1.1 |
| Reader Classic | [Charis SIL](https://software.sil.org/charis/) | SIL OFL 1.1 |
| Reader Slab | [Bitter](https://github.com/solmatas/BitterPro) | SIL OFL 1.1 |
| Reader Rounded | [Nunito](https://github.com/googlefonts/nunito) | SIL OFL 1.1 |
| Reader Dyslexic | [OpenDyslexic](https://opendyslexic.org) | SIL OFL 1.1 |
| Reader Mono | Atkinson Hyperlegible Mono | SIL OFL 1.1 |
| Reader Symbols | [DejaVu Sans](https://dejavu-fonts.github.io) | Bitstream Vera / DejaVu licence |
| Reader Emoji | [Noto Emoji](https://github.com/googlefonts/noto-emoji) | SIL OFL 1.1 |

Built with [SDL2](https://www.libsdl.org), SDL2_ttf, FreeType and the
[pspdev](https://pspdev.github.io) toolchain; the downloader uses Requests,
Beautiful Soup, charset-normalizer, CustomTkinter and
[mammoth](https://github.com/mwilliamson/python-mammoth) (for Word documents). The packaged downloaders contain Python,
Tcl/Tk and those libraries, each under its own licence.
