/*
 * Chapter markup tokenizer (see docs/FORMAT.md).
 *
 *   {b} {/b}  {i} {/i}  {u} {/u}  {s} {/s}  {m} {/m}  {sm} {/sm}
 *   {fg=RRGGBB} {/fg}   {bg=RRGGBB} {/bg}                       inline
 *   {h1} {h2} {h3} {center} {right} {dim}
 *   {quote} {quote=N} {indent=N} {bubble=S:RRGGBB:RRGGBB}
 *   {hr} {gap}                                                   block
 *   {{                                                           a literal '{'
 *
 * Anything else in braces is not a tag and is shown as written, so a plain
 * text file is also a valid chapter.
 */
#ifndef JOURNAL_MARKUP_H
#define JOURNAL_MARKUP_H

#include "common.h"

/* Longest tag, including braces: "{bubble=R:RRGGBB:RRGGBB}" is 24 bytes. */
#define MARKUP_MAX_TAG 32

enum {
    ST_BOLD = 1 << 0,
    ST_ITALIC = 1 << 1,
    ST_UNDERLINE = 1 << 2,
    ST_STRIKE = 1 << 3,
    ST_MONO = 1 << 4,
    ST_SMALL = 1 << 5,
    ST_FG = 1 << 6,     /* InlineState.fg is valid */
    ST_BG = 1 << 7,     /* InlineState.bg is valid */
};

/* Character formatting in effect at some point in a block. */
typedef struct {
    uint8_t style;      /* ST_* bits */
    pixel_t fg;
    pixel_t bg;
} InlineState;

typedef enum {
    TAG_NONE = 0,
    TAG_LBRACE,         /* "{{" */
    /* inline: `on` says whether it opens or closes */
    TAG_BOLD, TAG_ITALIC, TAG_UNDERLINE, TAG_STRIKE, TAG_MONO, TAG_SMALL, TAG_FG, TAG_BG,
    /* block */
    TAG_H1, TAG_H2, TAG_H3, TAG_CENTER, TAG_RIGHT, TAG_DIM,
    TAG_QUOTE, TAG_INDENT, TAG_BUBBLE, TAG_HR, TAG_GAP,
} TagId;

typedef struct {
    TagId id;
    bool on;            /* inline tags: true for {x}, false for {/x} */
    int value;          /* quote / indent level */
    char side;          /* bubble: 'L', 'R', 'C' or 'F' */
    pixel_t color;      /* fg / bg colour; bubble fill */
    pixel_t color2;     /* bubble text colour */
} Tag;

/*
 * Try to read a tag at p[0] == '{' with `avail` bytes readable.
 * Returns the number of bytes the tag occupies, or 0 if this brace is just
 * text (unknown name, missing '}', malformed value).
 */
int markup_parse_tag(const uint8_t *p, int avail, Tag *out);

static inline bool markup_is_block_tag(TagId id) { return id >= TAG_H1; }
static inline bool markup_is_inline_tag(TagId id) { return id >= TAG_BOLD && id <= TAG_BG; }

/* Apply an inline tag to a formatting state. */
void markup_apply(InlineState *st, const Tag *tag);

#endif
