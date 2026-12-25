<!-- Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE). -->

# File formats of the Pro version (comics: version 2)

What the Pro version writes to the Memory Stick beside the stories
(docs/FORMAT.md has those, and `requests.txt`):

```
PSP/GAME/PSPJournal/
├── comics/                comics, one folder each        downloader → reader
│   └── Paper_Lanterns/
│       ├── meta.txt       details and the chapter list
│       ├── about.txt      "About this comic" page
│       ├── c001.pjc       chapters: pictures made ready for the screen
│       ├── …
│       └── save.dat       written by the reader: your place in the comic
```

## Comics

A comic (a manga, a manhwa, a manhua, a webtoon) is a folder in `comics/`,
named as a story folder is. All the work on its pictures is done on the
computer: the PSP never opens a big picture and never scales one.

```
comics/Paper_Lanterns/
├── meta.txt       details and the chapter list
├── about.txt      the "About this comic" page, in the markup of a chapter of text
├── c001.pjc       a chapter: its pages, scaled and cut for the screen
├── c002.pjc
└── save.dat       written by the reader: your place in the comic
```

### meta.txt of a comic

Written like a story's, with these keys:

```
format: 2
kind: comic
title: Paper Lanterns
author: …
reading: rtl
pages: 9
chapters: 2
source: folder
downloaded: 2026-12-15
summary: …

[chapters]
c001.pjc<TAB>6<TAB>The Lantern
c002.pjc<TAB>3<TAB>The River
```

* `reading` says how the comic is read: `down` (one unbroken strip: a
  webtoon), `rtl` (pages, from right to left: a manga) or `ltr` (pages, from
  left to right).
* `source` is `cbz` or `folder`.
* A chapter row is `file name`, `pages`, `title`. Chapter files are named
  `cNNN.pjc`.
* The reader takes a folder for a comic only in `comics/`, and only with
  `kind: comic`; a story only in `books/`. A reader older than 2.0 never
  looks into `comics/`.

### Chapter files (.pjc)

One file holds a chapter. Every page is in it three times, once for each way
the reader shows a comic, as JPEG pictures no larger than the PSP's screen
(480×272):

| | |
| --- | --- |
| **the tall strip** | For vertical reading, the PSP held sideways with its left end down. Every page 272 wide, one under the other, with 4 rows of dark grey between two pages (none in a webtoon). The strip is cut every 480 rows, and each piece is stored turned a quarter clockwise: the reader copies it to the screen as it is. The first row of a piece is its right-hand column, and the left edge of the page its top row. The last piece is as wide as what is left of the strip. |
| **the wide strip** | For full width, the PSP held as usual. Every page 480 wide, one under the other, with 6 rows between two pages (none in a webtoon), cut every 272 rows. The last piece is as high as what is left. |
| **whole pages** | For two pages side by side. Every page scaled to fit the screen: at most 480 wide and 272 high. A webtoon has none. |

Numbers are little-endian.

| Offset | Type | Field |
| --- | --- | --- |
| 0 | 4 bytes | `"PJC1"` |
| 4 | u16, u16 | 480, 272: the screen the pictures are made for |
| 8 | u32 | pages |
| 12 | u32 | height of the tall strip, in rows |
| 16 | u32 | height of the wide strip, in rows |
| 20 | u32 | whole pages: the number of pages, or 0 in a webtoon |
| 24 | u32 | flags: 1 the chapter is one strip (a webtoon), 2 it is read from right to left |
| 28 | u32 | reserved |

Then, for each page, 24 bytes:

| Offset | Type | Field |
| --- | --- | --- |
| 0 | u32, u32 | its first row and its height in the tall strip |
| 8 | u32, u32 | its first row and its height in the wide strip |
| 16 | u16, u16 | its width and height as a whole page (0 in a webtoon) |
| 20 | u16 | marks: 1 and 2 the first and the second half of one picture of two facing pages, 4 a cover |
| 22 | u16 | reserved |

Then, for each picture, 8 bytes: `u32` its offset in the file and `u32` its
length. The pictures of the tall strip come first (one for every 480 rows,
rounded up), then those of the wide strip (one for every 272 rows), then the
whole pages. The pictures themselves follow.

* A picture is a baseline JPEG (not progressive): greyscale where the page
  is grey, otherwise colour with the colour halved both ways (4:2:0).
* Pages follow one another in both strips, and never overlap. In a webtoon
  a "page" is one of the pictures the strip was made from.
* A picture of two facing pages is cut into the two, in the order they are
  read, unless most of the book is such pictures. Side by side, the reader
  shows the two halves together; a cover, and a page wider than half the
  screen, alone.
* The reader refuses a file whose tables do not agree with each other or
  with the file's size, and shows a blank for a picture that is not a JPEG of
  the size the tables give it.

### save.dat of a comic

The same 32 bytes as in a story. The offset is a row of the wide strip, the
one at the top of the screen (in whichever way the comic was being read), so
a bookmark made in one way of reading opens in another.
