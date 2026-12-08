/*
 * Streaming layout: turns a chapter file into an index of display lines.
 *
 * The file is read once, front to back, through an 8 KB buffer.  For every
 * line that will appear on screen we keep a small fixed-size record: where
 * its bytes are in the file, where it sits in the document, and what
 * formatting is in effect when it starts.  The text itself is not kept.
 * Drawing a screenful later means fetching the bytes of ~13 lines.
 *
 * Memory is therefore proportional to the number of lines, not the size of
 * the file: a 500 KB chapter needs roughly 300 KB of index.
 *
 * This module has no dependency on SDL or the PSP; glyph widths come in
 * through a callback, which keeps it unit-testable on any machine.
 */
#ifndef JOURNAL_LAYOUT_H
#define JOURNAL_LAYOUT_H

#include "common.h"
#include "markup.h"

/* Which font family/size a block is set in. */
enum { BASE_BODY = 0, BASE_H1, BASE_H2, BASE_H3, BASE_COUNT };

enum { LINE_TEXT = 0, LINE_RULE, LINE_GAP };

enum {
    LF_BOX = 1 << 0,        /* line sits inside a filled box / chat bubble */
    LF_BOX_FIRST = 1 << 1,  /* first line of its box: round the top corners */
    LF_BOX_LAST = 1 << 2,   /* last line of its box: round the bottom corners */
    LF_BOX_FULL = 1 << 3,   /* full-width box (as opposed to a bubble) */
    LF_DIM = 1 << 4,        /* secondary text colour */
};

typedef struct {
    uint32_t off;           /* file offset of the line's first byte */
    uint32_t y;             /* top of the line, in document pixels */
    uint16_t len;           /* bytes of source text (tags included) */
    int16_t x;              /* left edge of the text, in screen pixels */
    uint16_t w;             /* width of the text */
    int16_t box_x;          /* LF_BOX: left edge of the box */
    uint16_t box_w;         /*         and its width */
    pixel_t fg, bg;         /* inline colours in effect at the start (see style) */
    pixel_t box_bg, box_fg; /* LF_BOX: fill and default text colour */
    uint8_t h;              /* height of the line */
    uint8_t pre;            /* decoration (quote bar, box fill) extends this far above y */
    uint8_t style;          /* ST_* bits in effect at the start */
    uint8_t kind;           /* LINE_* */
    uint8_t base;           /* BASE_* */
    uint8_t flags;          /* LF_* */
    uint8_t quote;          /* low nibble: quote depth; high nibble: bars continuing from above */
    uint8_t reserved;
} Line;

typedef int (*LayoutAdvanceFn)(void *user, int base, uint8_t style, uint32_t codepoint);

typedef struct {
    int page_x;             /* left edge of the text column */
    int page_w;             /* width of the text column */
    int line_h[BASE_COUNT]; /* line height per base font */
    int para_gap;           /* space between paragraphs */
    int quote_step;         /* indentation per quote level */
    int indent_step;        /* indentation per list / margin level */
    int box_pad_x, box_pad_y;
    int box_gap;            /* space between consecutive bubbles */
    LayoutAdvanceFn advance;
    void *user;
} LayoutConfig;

typedef struct {
    Line *lines;
    int count;
    int cap;
    uint32_t height;        /* total document height in pixels */
    bool truncated;         /* ran out of memory before the end of the file */
} Layout;

/* Index `path`.  Returns false only if the file cannot be opened. */
bool layout_build(Layout *out, const LayoutConfig *cfg, const char *path);
/* Index bytes [start, end) of `path` as a document of their own (end = 0: up
 * to the end of the file).  Line.off stays an offset in the whole file. */
bool layout_build_range(Layout *out, const LayoutConfig *cfg, const char *path,
                        uint32_t start, uint32_t end);
void layout_free(Layout *l);

/* Index of the last line whose top is at or above document position y. */
int layout_line_at_y(const Layout *l, uint32_t y);
/* Index of the line that contains file offset `off`. */
int layout_line_at_offset(const Layout *l, uint32_t off);

#endif
