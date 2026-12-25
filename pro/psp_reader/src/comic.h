/* Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE). */
/*
 * A chapter of a comic: one .pjc file (docs/FORMAT.md, "Comics").
 *
 * The downloader has done the heavy work on the computer.  Every page is
 * in the file three times, already scaled for this screen and cut into JPEG
 * pictures no larger than it:
 *
 *   the tall strip   for vertical reading, the PSP held sideways: every page
 *                    272 wide, one under the other, cut every 480 rows, and
 *                    each picture turned the way the screen lies then
 *   the wide strip   for full width: every page 480 wide, one under the
 *                    other, cut every 272 rows
 *   whole pages      every page 272 high: two side by side (not in a webtoon)
 *
 * So the PSP never opens a big picture and never scales one.  It decodes
 * the few pictures around what is on screen into a small set of tiles, a
 * little at a time between frames (comic_work), so that the page keeps
 * moving under the thumb while the next picture is being made ready.
 *
 * This file knows the chapter file and its pictures; comicview.c shows them.
 */
#ifndef JOURNAL_COMIC_H
#define JOURNAL_COMIC_H

#include <stdio.h>

#include "common.h"

#define COMIC_PIECE_W 480
#define COMIC_PIECE_H 272

/* Decoded pictures kept at once (each is a screenful of pixels, 255 KB). */
#define COMIC_TILES 12
/* Pictures the view may ask for at once: what is on screen, and around it. */
#define COMIC_WANTED 8

enum {
    COMIC_STRIP_ONLY = 1,       /* a webtoon: no whole pages */
    COMIC_RIGHT_TO_LEFT = 2,
};

enum {
    COMIC_MARK_FIRST = 1,       /* the two halves of one picture of two facing pages */
    COMIC_MARK_SECOND = 2,
    COMIC_MARK_COVER = 4,       /* shown alone */
};

enum {
    COMIC_TALL,                 /* the strip for vertical reading */
    COMIC_WIDE,                 /* the strip for full width */
    COMIC_STRIPS
};

typedef struct {
    uint32_t h;                 /* rows of pages, one under the other */
    int cut;                    /* rows in each of its pictures (the last has what is left) */
    int first, pieces;          /* its pictures in the file: the first, and how many */
} ComicStrip;

typedef struct {
    uint32_t y[COMIC_STRIPS];   /* where the page lies in each strip ... */
    uint32_t h[COMIC_STRIPS];   /* ... and how high it is there */
    uint16_t whole_w, whole_h;  /* its size as a whole page (0 in a webtoon) */
    uint16_t marks;
} ComicPage;

typedef struct {
    uint32_t offset, length;    /* a JPEG picture in the file */
} ComicPiece;

typedef struct {
    pixel_t *px;                /* COMIC_PIECE_W x COMIC_PIECE_H, rows COMIC_PIECE_W apart */
    int piece;                  /* which picture, or -1 */
    int w, h;                   /* its size, once that is known */
    int rows;                   /* rows decoded so far: h when it is ready */
    bool failed;                /* it cannot be read or is not a picture */
    uint32_t used;              /* when it was last asked for */
} ComicTile;

struct ComicDecoder;

typedef struct {
    bool open;
    char path[PATH_MAX_LEN];
    uint32_t flags;             /* COMIC_STRIP_ONLY, COMIC_RIGHT_TO_LEFT */
    int page_count;
    ComicStrip strips[COMIC_STRIPS];
    int whole_first;            /* the first whole page's picture ... */
    int whole_pieces;           /* ... and how many there are (page_count, or 0) */
    int piece_count;
    ComicPage *pages;
    ComicPiece *pieces;         /* the tall strip's, the wide strip's, the whole pages' */

    ComicTile tiles[COMIC_TILES];
    int tile_count;
    uint32_t clock;             /* counts the frames something was asked for */
    int wanted[COMIC_WANTED];   /* this frame's pictures, the most urgent first */
    bool on_screen[COMIC_WANTED];
    int wanted_count;

    FILE *fp;
    uint8_t *data;              /* the picture being decoded, as it is in the file */
    uint32_t data_cap;
    struct ComicDecoder *decoder;
    int job;                    /* the tile being decoded into, or -1 */
    uint32_t got;               /* how much of its picture has been read */
    int decoded;                /* pictures decoded since the chapter was opened */
    /* where comic_work() has a clock: how long reading and decoding took
     * since the chapter was opened, and the longest single step of either */
    uint32_t read_ms, decode_ms, longest_ms;
} Comic;

/* Open a chapter file.  False if it is not one or its tables make no sense. */
bool comic_open(Comic *c, const char *path);
void comic_close(Comic *c);

/* Picture `n` of a strip, or -1 where the strip has none.  A picture of the
 * tall strip lies turned: its first row of pages is its right-hand column,
 * and the left edge of the page its top row. */
static inline int comic_strip_piece(const Comic *c, int strip, int n)
{
    return n >= 0 && n < c->strips[strip].pieces ? c->strips[strip].first + n : -1;
}
/* The picture that holds whole page `page`. */
static inline int comic_whole_piece(const Comic *c, int page) { return c->whole_first + page; }

/* The page that row `y` of a strip belongs to (for a row between two pages,
 * the one above). */
int comic_page_at(const Comic *c, int strip, uint32_t y);

/*
 * Each frame, the view says which pictures it shows (`on_screen`) and which
 * it will show next: comic_begin(), then comic_want() for each, the most
 * urgent first.
 */
void comic_begin(Comic *c);
void comic_want(Comic *c, int piece, bool on_screen);

/* The tile that holds picture `piece`, or NULL.  tile->rows of its rows are
 * decoded so far: all of them (tile->h) once it is ready. */
const ComicTile *comic_tile(const Comic *c, int piece);

/*
 * Read and decode for a while.  `now` is a clock in milliseconds and
 * `budget_ms` how long this call may take: the work is done in steps of a
 * few milliseconds (some of a picture read, a band of its rows decoded), and
 * no step is begun that would run over, going by the longest one of this
 * call.  One step is always taken.  With `now` NULL everything asked for is
 * decoded before it returns (scripted runs, tests).  Returns true if a
 * picture that is on screen has more of itself to show than before.
 */
bool comic_work(Comic *c, uint32_t (*now)(void), uint32_t budget_ms);

/* Nothing asked for is waiting to be decoded. */
bool comic_idle(const Comic *c);

#endif
