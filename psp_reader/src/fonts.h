/*
 * Fonts and text drawing.
 *
 * SDL_ttf does the rasterising; this module adds what an e-reader needs on
 * top of it:
 *
 *   - a glyph cache (metrics + 8-bit coverage bitmaps) so each glyph is
 *     rasterised once and text is drawn by blitting, not by asking SDL_ttf
 *     to render strings every frame;
 *   - per-glyph font fallback: reading face -> symbols -> emoji, so stories
 *     full of arrows, stars and emoji render without one giant font;
 *   - the set of sizes/styles a page needs (regular, bold, italic, small,
 *     mono, headings) plus a separate UI face for menus.
 */
#ifndef JOURNAL_FONTS_H
#define JOURNAL_FONTS_H

#include "common.h"
#include "gfx.h"

typedef enum {
    /* reading text: FONT_BODY + (bold ? 1 : 0) + (italic ? 2 : 0) */
    FONT_BODY = 0, FONT_BODY_B, FONT_BODY_I, FONT_BODY_BI,
    FONT_SMALL, FONT_SMALL_B, FONT_SMALL_I, FONT_SMALL_BI,
    FONT_MONO,
    FONT_H1, FONT_H2,
    /* menus and bars */
    FONT_UI, FONT_UI_BOLD, FONT_UI_TITLE, FONT_UI_SMALL,
    FONT_COUNT
} FontId;

/* Reading families.  The numbers are what settings.dat holds: new ones go at the end. */
enum {
    FAMILY_SERIF = 0,       /* Literata */
    FAMILY_SANS = 1,        /* Atkinson Hyperlegible Next */
    FAMILY_CLASSIC = 2,     /* Charis SIL */
    FAMILY_SLAB = 3,        /* Bitter */
    FAMILY_ROUNDED = 4,     /* Nunito */
    FAMILY_DYSLEXIC = 5,    /* OpenDyslexic */
    FAMILY_COUNT
};

typedef struct {
    const uint8_t *alpha;   /* w*h coverage bytes; NULL for blank glyphs */
    int adv;                /* pen advance */
    int xoff;               /* bitmap position relative to the pen ... */
    int yoff;               /* ... and to the top of the font's line box */
    int w, h;
} Glyph;

bool fonts_init(void);
void fonts_shutdown(void);
/* (Re)open the reading fonts in the given family and body size (pixels).  A
 * family whose letters run large is opened a little smaller, so that every
 * text size looks about the same in each family. */
bool fonts_set_reading(int family, int body_px);
/* The family's name, as the options panel shows it. */
const char *font_family_name(int family);

int font_ascent(FontId id);
int font_descent(FontId id);         /* positive */
int font_size(FontId id);            /* pixel size it was opened at */
/* How far apart lines of this font are set: 1.25 x its size, or more for a
 * reading family that needs room between its lines. */
int font_line_height(FontId id);

/* Pen advance of a code point (does not rasterise). */
int font_advance(FontId id, uint32_t cp);
/* Metrics and bitmap of a code point.  out->alpha stays valid only until
 * the next font_glyph() call. */
void font_glyph(FontId id, uint32_t cp, Glyph *out);

/* The reading font for a block base (layout.h BASE_*) and ST_* style bits. */
FontId font_for(int base, uint8_t style);

/* ---- plain strings (menus, bars); len < 0 means "up to the NUL" ---------- */

int text_width(FontId id, const char *s, int len);
/* Draw with the top of the line box at y; returns the x after the text. */
int text_draw(Canvas *c, FontId id, int x, int y, const char *s, int len, pixel_t color);
/* Draw at most max_w pixels wide, ending in an ellipsis if cut. */
void text_draw_fit(Canvas *c, FontId id, int x, int y, int max_w, const char *s, pixel_t color);

/* Statistics for the debug log. */
int fonts_cached_glyphs(void);
int fonts_cache_bytes(void);

#endif
