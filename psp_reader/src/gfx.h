/*
 * Software canvas.
 *
 * Every frame is composed on the CPU into one 480x272 16-bit buffer, which is
 * the pixel memory of a single streaming SDL texture.  An e-reader's screen
 * is static almost all of the time, so we only redraw when something changes
 * and hand SDL exactly one textured quad to present.  That keeps the renderer
 * identical on a real PSP, in PPSSPP and on a desktop build.
 */
#ifndef JOURNAL_GFX_H
#define JOURNAL_GFX_H

#include "common.h"

typedef struct {
    pixel_t *px;            /* top-left pixel */
    int pitch;              /* pixels (not bytes) per row */
    int w, h;
    int cx0, cy0, cx1, cy1; /* clip rectangle, exclusive on the right/bottom */
} Canvas;

enum {
    CORNER_TL = 1, CORNER_TR = 2, CORNER_BL = 4, CORNER_BR = 8,
    CORNERS_TOP = CORNER_TL | CORNER_TR,
    CORNERS_BOTTOM = CORNER_BL | CORNER_BR,
    CORNERS_ALL = 15,
};

void gfx_init(Canvas *c, pixel_t *px, int pitch, int w, int h);
void gfx_set_clip(Canvas *c, int x, int y, int w, int h);
void gfx_reset_clip(Canvas *c);

void gfx_clear(Canvas *c, pixel_t color);
void gfx_fill_rect(Canvas *c, int x, int y, int w, int h, pixel_t color);
/* Translucent fill; alpha is 0..255. */
void gfx_blend_rect(Canvas *c, int x, int y, int w, int h, pixel_t color, int alpha);
/* Filled rectangle with anti-aliased rounded corners (only those in `corners`). */
void gfx_round_rect(Canvas *c, int x, int y, int w, int h, int radius, pixel_t color, int corners);
/* Copy a picture: `w` x `h` pixels, its rows `pitch` pixels apart (a comic's page). */
void gfx_blit(Canvas *c, int x, int y, const pixel_t *src, int pitch, int w, int h);
/*
 * The PSP held sideways, its left end down.  What the eye then sees as
 * column u, row v of an upright picture is the screen's pixel
 * (screen width - 1 - v, u).  These copy between the screen and an upright
 * canvas `up` that stands for rows v0 and on of that picture, as wide as the
 * screen is high: get what the screen shows there, draw on it the right way
 * up, put it back.
 */
void gfx_sideways_get(Canvas *up, const Canvas *screen, int v0);
void gfx_sideways_put(Canvas *screen, const Canvas *up, int v0);
/* Draw an 8-bit coverage bitmap in a solid colour (this is how text is drawn). */
void gfx_blit_alpha(Canvas *c, int x, int y, const uint8_t *alpha, int w, int h, pixel_t color);

/* Mix two colours: t = 0 gives a, t = 256 gives b. */
pixel_t gfx_mix(pixel_t a, pixel_t b, int t);
/* Perceived brightness, 0..255. */
int gfx_luma(pixel_t p);
/* Return `fg`, nudged towards `fallback` if it would be hard to read on `bg`. */
pixel_t gfx_readable(pixel_t fg, pixel_t bg, pixel_t fallback);
/* How many pixels of the canvas are not grey: a scripted run checks a theme of
 * greys alone with it. */
int gfx_count_colour(const Canvas *c);

/* Write the canvas as a 24-bit BMP (used by the autotest "shot" command). */
bool gfx_save_bmp(const Canvas *c, const char *path);

#endif
