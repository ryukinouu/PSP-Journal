/*
 * The reading view: one chapter, laid out and scrolled.
 *
 * Positions are kept in "document pixels" (0 = top of the chapter).  `target`
 * is where the page should be and normally sits on the top of a line, so a
 * page at rest shows whole lines only; `scroll` chases it over a few frames,
 * which is what makes line and page turns glide instead of jump.
 *
 * The view does not know the screen: it is `view_w` by `view_h` pixels of a
 * canvas, 480 x 272 with the PSP held as usual and 272 x 480 for vertical
 * reading, where the PSP is held sideways and the canvas is turned onto the
 * screen by whoever draws it.
 */
#ifndef JOURNAL_READER_H
#define JOURNAL_READER_H

#include "common.h"
#include "gfx.h"
#include "layout.h"
#include "stream.h"

#define READER_FOOTER_H   16    /* rows at the foot of the view that the text leaves free */
#define READER_TEXT_TOP   4     /* margin above the first line */
#define READER_TEXT_SLACK 2     /* room under the last line for descenders */

typedef struct {
    bool open;
    char path[PATH_MAX_LEN];
    uint32_t start, end;    /* the part of the file that is shown; 0, 0 = all of it */
    LayoutConfig cfg;
    int view_w, view_h;     /* the canvas the page is drawn on, footer included */
    Layout layout;
    Window win;
    int scroll;             /* what is on screen now */
    int target;             /* what should be */
    bool free_scroll;       /* the analog stick has moved the page off a line boundary */
    int analog_frac;        /* sub-pixel remainder of analog scrolling, 1/256 px */
    int analog_dir;         /* direction of the last analog movement */
    int *pages;             /* where each page starts, paging through from the top */
    int page_count;
    uint32_t anchor;        /* byte the last relayout was asked to show ... */
    bool anchored;          /* ... still valid: the page has not been moved since */
} Reader;

/* Derive margins and line heights from the current reading fonts, for a view
 * of `view_w` by `view_h` pixels.  Call after fonts_set_reading(), before
 * reader_open() or reader_relayout(). */
void reader_configure(Reader *r, int view_w, int view_h);

/* Open a chapter at the line containing byte `offset` (or on its last page). */
bool reader_open(Reader *r, const char *path, uint32_t offset, bool at_end);
/* The same for bytes [start, end) of a file: one work's page in a catalog. */
bool reader_open_range(Reader *r, const char *path, uint32_t start, uint32_t end,
                       uint32_t offset, bool at_end);
void reader_close(Reader *r);
/* Lay the chapter out again (text size or font changed), keeping the place. */
bool reader_relayout(Reader *r);

/* Each returns false if there is nowhere further to go in that direction. */
bool reader_step(Reader *r, int dir);       /* one line */
bool reader_page(Reader *r, int dir);       /* one screenful */
/* Analog scrolling: `speed` is the stick deflection, 0 once it is released. */
void reader_analog(Reader *r, int speed);

/* Advance the scroll animation by one frame; true while it is moving. */
bool reader_animate(Reader *r);
void reader_draw(Reader *r, Canvas *c);

bool reader_at_start(const Reader *r);
bool reader_at_end(const Reader *r);
/* Byte offset of the first line on the page: the reading position. */
uint32_t reader_offset(const Reader *r);
int reader_permille(const Reader *r);
void reader_pages(const Reader *r, int *page, int *total);

#endif
