# File formats (stories: version 1)

The downloader and the PSP reader never talk to each other: they exchange
files on the Memory Stick. This document is the whole contract between the
two halves of the project.

The Memory Stick is also where the library is. The downloader writes these
files there directly and keeps no copy; either half may remove a story (its
folder with everything in it).

```
PSP/GAME/PSPJournal/
├── books/                 stories, one folder each       downloader → reader
│   └── Bellflower/
│       ├── meta.txt       story details and the chapter list
│       ├── about.txt      "About this story" page (optional)
│       ├── ch01.txt       chapters, in reading order
│       ├── ch02.txt
│       ├── …
│       └── save.dat       written by the reader: your place in the story
├── catalog/               works to browse, one file per listing   downloader → reader
│   └── Works_in_Lighthouses.txt
└── requests.txt           the works asked for while browsing      reader → downloader
```

The Pro version keeps one more folder there, `comics/`, in a format of its
own. This version lists what is in it, and removes it when asked to: a
comic is a folder with a `meta.txt` like a story's, whose `kind:` line says
`comic`.

- [Story folders](#story-folders): [meta.txt](#metatxt), [chapter files](#chapter-files),
  [characters](#characters), [save.dat](#savedat)
- [Catalogs](#catalogs), [requests.txt](#requeststxt)

## Story folders

Everything the downloader writes is UTF-8 text with `\n` line endings and no
byte-order mark. The reader also accepts `\r\n` and a BOM, so files edited by
hand on Windows still work.

Folder names are ASCII (`A–Z a–z 0–9 _`), at most 48 characters, derived from
the title. If two different works would get the same name, the second gets
its work id appended (`Title_12345678`).

### meta.txt

`key: value` lines, then a blank line, then the chapter table.

```
format: 1
title: Bellflower
author: blackstarlove19
work_id: 61971136
url: https://archiveofourown.org/works/61971136
fandoms: …
rating: Mature
warnings: …
categories: …
relationships: …
characters: …
tags: …
series: Part 1 of …
language: English
published: 2025-01-05
updated: 2026-11-15
status: Work in Progress
words: 444476
chapters: 69
chapters_planned: 69/?
downloaded: 2026-12-02
summary: …

[chapters]
ch01.txt<TAB>6134<TAB>Enter: Kikyō Uzumaki!
ch02.txt<TAB>6417<TAB>The Bonds of Training
```

* Each value is a single line. Unknown keys are ignored, so later versions
  can add more.
* A book that was read from a file has `source:` in place of `work_id` and
  `url`: the kind of file it came from (`epub`, `kindle`, `fb2`, `docx`, `text`,
  `markdown` or `html`). It may have `publisher:` as well. The reader treats it as any
  other story.
* The reader uses `title`, `author`, `words` and `chapters` for the library
  list, and `work_id` to tell which works of a [catalog](#catalogs) are
  already on the PSP; the rest is shown on the *About* page, which is
  pre-rendered into `about.txt`.
* A chapter row is `file name`, `word count`, `title`, separated by tabs. The
  title may be empty; the reader then shows "Chapter N".
* Chapter files are named `chNN.txt`, zero-padded to at least two digits
  (`ch001.txt` once a work has 100 chapters or more).

If `meta.txt` is missing, the reader lists every `.txt` file in the folder as
a chapter, in name order. A folder of plain text files is a valid story.

### Chapter files

A chapter is a sequence of **blocks** separated by a blank line (a line that
is empty or holds nothing but spaces). A block is a paragraph, a heading, a
chat bubble, and so on. A single newline inside a block is a forced line
break.

Formatting is written as tags in braces. A file with no tags at all is just
paragraphs of text, and is a valid chapter.

#### Block tags

Block tags only have meaning at the very start of a block, and several can be
combined (`{quote}{dim}…`).

| Tag | Meaning |
| --- | --- |
| `{h1}` `{h2}` `{h3}` | Heading, largest to smallest |
| `{center}` `{right}` | Alignment (left is the default) |
| `{quote}` `{quote=N}` | Block quote, nested N deep (1–3) |
| `{indent=N}` | Indent by N steps (1–4): lists, margins |
| `{dim}` | Secondary text colour: notes, timestamps |
| `{bubble=S:BG:FG}` | Filled box. `S` is the side: `L` left, `R` right, `C` centred, `F` full width. `BG` and `FG` are fill and text colours as `RRGGBB` |
| `{hr}` | Horizontal rule (a block of its own) |
| `{gap}` | Extra vertical space (a block of its own) |

`L`, `R` and `C` bubbles shrink to fit their text, like chat messages.
Consecutive `F` bubbles of the same colour are drawn as one continuous box,
which is how multi-paragraph panels (letters, system messages, terminal
windows) are represented.

#### Inline tags

Inline tags switch formatting on and off anywhere in a block.

| Tag | Meaning |
| --- | --- |
| `{b}` … `{/b}` | Bold |
| `{i}` … `{/i}` | Italic |
| `{u}` … `{/u}` | Underline |
| `{s}` … `{/s}` | Strikethrough |
| `{m}` … `{/m}` | Monospace |
| `{sm}` … `{/sm}` | Small |
| `{fg=RRGGBB}` … `{/fg}` | Text colour |
| `{bg=RRGGBB}` … `{/bg}` | Highlight colour |

* Tags are independent switches, not a tree: `{b}a{i}b{/b}c{/i}` is fine.
* All inline formatting ends at the end of the block. The downloader does
  not bother to close tags that are still open there.
* `{{` is a literal `{`. Any other brace sequence that is not one of the
  tags above is shown as written.

#### Example

```
{h1}{center}Chapter 2: Signal

{center}{dim}{sm}Today 06:14

{bubble=L:E5E5EA:000000}is this the lighthouse

{bubble=R:0B84FE:FFFFFF}Who is this?

Odile looked up at her own lamp, which had been {i}dark{/i} since dawn.

{quote}Dear Miss Verrin,
We regret that we are no longer able to guarantee delivery.

{hr}
```

### Characters

The reader's fonts cover Latin (including Vietnamese), Greek, Cyrillic,
general punctuation, arrows, mathematical operators, box drawing, geometric
shapes, dingbats and monochrome emoji. The downloader knows exactly which
code points those are (`pspjournal/font_coverage.py` is generated from the font
files) and rewrites anything else before it reaches the PSP:

1. invisible characters, variation selectors and skin-tone modifiers are
   removed; exotic spaces and look-alike dashes and quotes are folded;
2. a character the fonts can draw is kept;
3. otherwise its compatibility form is tried (`ﬁ` → `fi`, `①` → `1`), then
   its base letter without accents;
4. symbols with no drawable form become their name in brackets, and anything
   left becomes `?` (the downloader reports how many).

Non-breaking spaces (U+00A0) are kept and are never used as line-break
points; the downloader uses them to preserve indentation in preformatted
text.

### save.dat

Written by the reader into the story's folder; the downloader never touches
it, so re-downloading a story to pick up new chapters keeps your place.

32 bytes, little-endian:

| Offset | Type | Field |
| --- | --- | --- |
| 0 | 4 bytes | `"AO3S"` |
| 4 | u16 | version (1) |
| 6 | u16 | reserved |
| 8 | u32 | chapter index, from 0 |
| 12 | u32 | byte offset in that chapter's file of the first line on screen |
| 16 | u16 | progress through the chapter, 0–1000 |
| 18 | u16 | progress through the story, 0–1000 |
| 20 | 8 bytes | reserved |
| 28 | u32 | FNV-1a checksum of bytes 0–27 |

The position is a byte offset rather than a page or line number so that it
survives a change of text size or font: the reader lays the chapter out again
and finds the line containing that byte.

A file that is the wrong size or fails the checksum is ignored.

## Catalogs

A catalog is what one AO3 listing (a tag, a search, someone's bookmarks, a
series, an author's works) said about its works: enough to choose from on
the PSP, without any of the stories themselves. It is a single text file in
`catalog/`, named after the listing like a story folder is named after its
title, and costs one to two kilobytes per work.

```
format: 1
name: Works in Lighthouses
source: https://archiveofourown.org/tags/Lighthouses/works
updated: 2026-12-03
works: 2
total: 47

{work=4000000001}
title: The Keeper of Harrow Point
author: PSP-Journal sample
fandom: Original Work
words: 1018
chapters: 3/3
kudos: 128

{h1}{center}The Keeper of Harrow Point

{center}by PSP-Journal sample

{hr}

{h3}Summary

{quote}A new keeper, an old lamp, and a signal nobody has sent in forty years.

{b}Tags: {/b}Lighthouses, Slow Burn

{work=4000000002}
title: Salt and Signal Fires
…
```

* The file starts with `key: value` lines about the catalog. `name` is what
  the reader lists it as (without one, the file name is used). `works` is
  the number of works in the file and `total` the number in the whole
  listing on AO3, which is larger when only its first pages were read.
  `source` is the listing's address; the downloader uses it to replace the
  file when the listing is read again. A catalog made from pages saved in a
  browser has none: there, each page imported adds its works to the file of
  that name.
* A work starts at a line that is exactly `{work=N}`, where `N` is AO3's
  number for the work.
* The `key: value` lines that follow, up to the first blank line, are what
  the reader shows in its list: `title`, `author`, `fandom`, `words`,
  `chapters` (as AO3 writes it: `3/3`, `7/?`) and `kudos`. All are optional
  and unknown keys are ignored.
* Everything from there to the next `{work=N}` line, or the end of the file,
  is the work's **page**: text in the [chapter markup](#chapter-files), with
  the summary, the tags and the numbers. No line of a page can be mistaken
  for the start of a work, because a brace in text is written `{{`.

The reader reads a catalog once to build its list, remembering for each work
where its page starts and ends, and then shows a page with the same code
that shows a chapter, pointed at that range of bytes. It reads at most 100
catalogs of at most 2,000 works each.

## requests.txt

Written by the reader, next to `books/`. One line for each
work its owner asked for in a catalog:

```
4000000002<TAB>Salt and Signal Fires
61971136<TAB>Bellflower
```

Only the number counts; the title is there for people, and may be missing.
The reader rewrites the whole file whenever a request is made or taken back.

The downloader reads the file when the PSP is connected, downloads each
work into `books/` and removes its line. A line is also removed when
AO3 says the work no longer exists; a work that could not be fetched for
another reason (the Archive was busy, it is adult-rated and that was not
allowed, it needs an account) stays on the list. When no lines are left the
file is deleted.
