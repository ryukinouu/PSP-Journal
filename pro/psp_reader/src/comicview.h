/* Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE). */
/*
 * The comic view: one chapter of a comic, shown in one of three ways.
 *
 *   vertical reading   the PSP held sideways, its left end down, so that the
 *                      screen stands tall: the pages one under the other, as
 *                      wide as the screen is then, scrolled along its long
 *                      side.  This is how a webtoon is made to be read.
 *   side by side       two whole pages next to each other, like the open
 *                      book: the first one on the right in a manga, on the
 *                      left otherwise.  The cover stands alone, and so does
 *                      a page that is wider than half the screen.  Going on
 *                      turns the page as a leaf is turned, over the fold in
 *                      the middle of the screen.  Not for a webtoon, which
 *                      has no pages.
 *   full width         the PSP held as usual: the pages one under the other,
 *                      as wide as the screen, scrolled like a chapter of
 *                      text.  The largest of the three, for small lettering.
 *
 * The place is kept as a row of the wide strip, whichever way is shown, so
 * the three can be switched between without losing it, and a bookmark made
 * in one opens in another.
 */
#ifndef JOURNAL_COMICVIEW_H
#define JOURNAL_COMICVIEW_H

#include "comic.h"
#include "common.h"
#include "gfx.h"
#include "save.h"       /* COMIC_VERTICAL, COMIC_SIDE, COMIC_FULL: the setting */

typedef struct {
    Comic comic;
    int layout;             /* COMIC_VERTICAL, COMIC_SIDE (never in a webtoon) or COMIC_FULL */

    /* vertical reading and full width: rows of the strip shown, as in reader.h */
    int scroll;             /* what is on screen now */
    int target;             /* what should be */
    int analog_frac;        /* sub-pixel remainder of analog scrolling, 1/256 px */
    int dir;                /* the way the page last moved: +1 on, -1 back */

    /* side by side */
    int page;               /* the first page of the two on screen */
    uint8_t *pairs;         /* for each page: 1 if it is shown with the next one */

    /* ... and a leaf being turned */
    bool turning;
    int turn_from;          /* the first page of the two that are being left */
    uint32_t turn_start;    /* ms */
    int turn_at;            /* how far it has come, 0 .. 1024 */
    pixel_t *sheets[2];     /* the screen before the turn and after it, to cut the leaf from */
} ComicView;

/* Open a chapter file at row `offset` of its wide strip (or at its end).
 * A webtoon asked for side by side opens in vertical reading. */
bool comicview_open(ComicView *v, const char *path, uint32_t offset, bool at_end, int layout);
void comicview_close(ComicView *v);

/* False if this chapter cannot be shown that way. */
bool comicview_set_layout(ComicView *v, int layout);
static inline bool comicview_can_side(const ComicView *v) { return !(v->comic.flags & COMIC_STRIP_ONLY); }
static inline bool comicview_right_to_left(const ComicView *v)
{
    return (v->comic.flags & COMIC_RIGHT_TO_LEFT) != 0;
}

/* Each returns false if there is nowhere further to go in that direction. */
bool comicview_step(ComicView *v, int dir);     /* a short way; side by side, the next two pages */
/* A screenful (in a book whose pages are no longer than that, to the top of
 * the next page); side by side, the next two pages. */
bool comicview_page(ComicView *v, int dir);
/* Analog scrolling (not side by side): `speed` is the stick's deflection
 * along the way the pages run, positive for on. */
void comicview_analog(ComicView *v, int speed);

/* Side by side: show the move that was just made from page `from` as a leaf
 * being turned, beginning at time `now` (ms).  Without this the new pages
 * are simply there, which is right while a button is held to leaf through. */
void comicview_turn(ComicView *v, int from, uint32_t now);
/* Advance the scrolling and the turning leaf to time `now`; true while
 * either is moving. */
bool comicview_animate(ComicView *v, uint32_t now);

/* Say which pictures are wanted and decode for a while (see comic_work).
 * True if the screen has more to show than before. */
bool comicview_work(ComicView *v, uint32_t (*now)(void), uint32_t budget_ms);
/* Every picture on screen is drawn in full. */
bool comicview_ready(const ComicView *v);

/* In vertical reading the picture is drawn turned, for the PSP held with its
 * left end down: gfx_sideways_get() and _put() draw over it the right way up. */
void comicview_draw(const ComicView *v, Canvas *c);

bool comicview_at_start(const ComicView *v);
bool comicview_at_end(const ComicView *v);
/* The reading position: a row of the wide strip. */
uint32_t comicview_offset(const ComicView *v);
int comicview_permille(const ComicView *v);
/* The pages on screen, counted from 1: `first` to `last` of `total`. */
void comicview_pages(const ComicView *v, int *first, int *last, int *total);

#endif
