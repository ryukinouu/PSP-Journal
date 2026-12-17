/*
 * Look and feel shared by every screen: the colour themes, the header and
 * footer bars, list navigation, progress bars and toasts.
 */
#ifndef JOURNAL_UI_H
#define JOURNAL_UI_H

#include "common.h"
#include "fonts.h"
#include "gfx.h"

#define UI_HEADER_H 26
#define UI_FOOTER_H 18

/* The numbers are what settings.dat holds: new themes go at the end.  △ steps
 * through them in this order, so the light ones come before the dark ones. */
enum {
    THEME_DARK = 0, THEME_LIGHT, THEME_PINK,
    THEME_SEPIA, THEME_FOREST, THEME_DUSK, THEME_NIGHT, THEME_CONTRAST,
    THEME_MONO,
    THEME_COUNT
};

/* What a theme decorates itself with. */
enum { MOTIF_NONE = 0, MOTIF_HEARTS, MOTIF_LEAVES, MOTIF_MOON, MOTIF_STARS, MOTIF_COUNT };

typedef struct {
    const char *name;       /* as the options panel shows it */
    pixel_t bg;             /* page */
    pixel_t text;           /* body text */
    pixel_t dim;            /* secondary text */
    pixel_t faint;          /* tracks, disabled things */
    pixel_t rule;           /* hairlines */
    pixel_t outline;        /* the edge of pills, keys and panels */
    pixel_t bar;            /* header / footer */
    pixel_t panel;          /* something raised above the page: the options panel */
    pixel_t select;         /* highlighted list row ... */
    pixel_t select_line;    /* ... and its edge */
    pixel_t accent;
    pixel_t on_accent;      /* text on top of the accent colour */
    pixel_t quote;          /* blockquote bar */
    pixel_t scrim;          /* laid over the page, half see-through, behind the options panel */
    pixel_t toast;          /* a toast, its edge and its text */
    pixel_t toast_line;
    pixel_t toast_text;
    pixel_t charm;          /* the motif's colour */
    uint8_t motif;          /* MOTIF_* */
    /* How far colours that are not the theme's own (the buttons' colours, the
     * app's tile, authors' colours) are toned down towards the page, out of
     * 256: a theme for reading in the dark keeps them from glaring. */
    uint8_t mute;
    /* A theme of greys alone: those colours lose their hue, each becoming the
     * grey that is as bright as it. */
    uint8_t grey;
} Theme;

extern Theme theme;
void ui_set_theme(int id);
/* A colour that is not the theme's own, toned down as the theme asks. */
pixel_t ui_muted(pixel_t color);
/* The same colour with only its hue as the theme asks, and not toned down:
 * for what is written on a fill that is not the theme's own either. */
pixel_t ui_shade(pixel_t color);

/* Symbols drawn for the PSP's buttons (all present in the embedded fonts). */
#define GLYPH_CROSS     "\xE2\x9C\x95"
#define GLYPH_CIRCLE    "\xE2\x97\x8B"
#define GLYPH_TRIANGLE  "\xE2\x96\xB3"
#define GLYPH_SQUARE    "\xE2\x96\xA1"
#define GLYPH_UPDOWN    "\xE2\x86\x95"
#define GLYPH_LEFTRIGHT "\xE2\x86\x94"
#define GLYPH_MIDDOT    "\xC2\xB7"
#define GLYPH_BULLET    "\xE2\x97\x8F"
#define GLYPH_LSAQUO    "\xE2\x80\xB9"
#define GLYPH_RSAQUO    "\xE2\x80\xBA"
#define GLYPH_HEART     "\xE2\x99\xA5"

/* ---- text, positioned by baseline so mixed sizes line up ----------------- */

int ui_text(Canvas *c, FontId font, int x, int baseline, const char *s, pixel_t color);
void ui_text_fit(Canvas *c, FontId font, int x, int baseline, int max_w, const char *s, pixel_t color);
void ui_text_right(Canvas *c, FontId font, int right, int baseline, const char *s, pixel_t color);
void ui_text_center(Canvas *c, FontId font, int center, int baseline, const char *s, pixel_t color);

/* 1234567 -> "1,234,567" */
void ui_format_count(int n, char *out, size_t cap);
/* "14:02   87%" (clock, battery); the battery part is left out when unknown. */
void ui_status(char *out, size_t cap);

/* ---- shapes -------------------------------------------------------------- */

/* A rounded box with a one-pixel edge. */
void ui_panel(Canvas *c, int x, int y, int w, int h, int radius, pixel_t fill, pixel_t line);
/* The highlight behind the selected row of a list. */
void ui_select(Canvas *c, int x, int y, int w, int h, int radius);
/* A word in a pill, ending at `right`; returns where it starts.  `fill` is what it sits on. */
int ui_pill(Canvas *c, int right, int baseline, const char *text, pixel_t color, pixel_t line, pixel_t fill);
/* The app's tile from Raven Suite; `size` is a multiple of 16. */
void ui_app_tile(Canvas *c, int x, int y, int size);
/* A hairline across `w`, in the middle of a strip `h` high. */
void ui_rule(Canvas *c, int x, int y, int w, int h);

/*
 * The theme's ornament: hearts, leaves, a crescent moon or stars (a theme
 * without one draws nothing here).  ui_charm puts one after a word that ended
 * at `x` on `baseline` and returns the x after it, or `x`; ui_charm_width is
 * how much room that takes.  ui_charm_at centres one on a point, 9 pixels wide
 * (8 or 9 high), or 7 for a small one.
 */
int ui_charm(Canvas *c, int x, int baseline);
int ui_charm_width(void);
void ui_charm_at(Canvas *c, int cx, int cy, bool small, pixel_t color);

/* ---- bars ---------------------------------------------------------------- */

typedef struct {
    const char *button;     /* a GLYPH_* or a word such as "START" */
    const char *label;
} Hint;

/* Title bar with the clock and battery on the right. */
void ui_header(Canvas *c, const char *title, const char *detail);
/* The same for the first screen: the app's tile and name. */
void ui_header_home(Canvas *c, const char *detail);
/* Button legend along the bottom edge. */
void ui_footer(Canvas *c, const Hint *hints, int count);
/* The legend alone, from x on a line of your own; returns the x after it. */
int ui_hints(Canvas *c, int x, int baseline, const Hint *hints, int count);
void ui_progress(Canvas *c, int x, int y, int w, int h, int permille, pixel_t fill);
/* Thin position marker on the right edge of a list. */
void ui_scrollbar(Canvas *c, int y, int h, int count, int top, int visible);
/* A line of text in the middle of an otherwise empty page. */
void ui_message(Canvas *c, const char *title, const char *line1, const char *line2, const char *line3);

/* ---- lists --------------------------------------------------------------- */

typedef struct {
    int count;
    int sel;
    int top;                /* first visible row */
} List;

void list_reset(List *l, int count, int sel, int visible);
/* Up/Down move, L/R page.  Returns true if the selection changed. */
bool list_input(List *l, uint32_t pressed, uint32_t repeat, int visible);

/* ---- toasts -------------------------------------------------------------- */

void ui_toast(const char *text, uint32_t now_ms, uint32_t duration_ms);
bool ui_toast_active(uint32_t now_ms);
/* The message on screen, or NULL. */
const char *ui_toast_text(uint32_t now_ms);
void ui_toast_clear(void);
void ui_toast_draw(Canvas *c, uint32_t now_ms);
/* The same in the top left `w` x `h` of a canvas, as if that were the screen. */
void ui_toast_draw_in(Canvas *c, uint32_t now_ms, int w, int h);

#endif
