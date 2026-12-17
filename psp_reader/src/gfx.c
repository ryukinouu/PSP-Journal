#include "gfx.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_RADIUS 12

/*
 * Blend two 565 pixels with a 5-bit alpha (0..32).
 *
 * Spreading the three channels apart inside a 32-bit word lets one multiply
 * do the work of three; this is the inner loop of all text drawing, so it
 * matters on a 333 MHz CPU.  It works for both RGB565 and BGR565 because the
 * channel layout (5-6-5 bits) is the same either way round.
 */
static inline pixel_t blend565(pixel_t bg, pixel_t fg, uint32_t a)
{
    uint32_t b = (bg | ((uint32_t)bg << 16)) & 0x07E0F81Fu;
    uint32_t f = (fg | ((uint32_t)fg << 16)) & 0x07E0F81Fu;
    uint32_t r = (b + (((f - b) * a) >> 5)) & 0x07E0F81Fu;
    return (pixel_t)(r | (r >> 16));
}

void gfx_init(Canvas *c, pixel_t *px, int pitch, int w, int h)
{
    c->px = px;
    c->pitch = pitch;
    c->w = w;
    c->h = h;
    gfx_reset_clip(c);
}

void gfx_set_clip(Canvas *c, int x, int y, int w, int h)
{
    c->cx0 = CLAMP(x, 0, c->w);
    c->cy0 = CLAMP(y, 0, c->h);
    c->cx1 = CLAMP(x + w, c->cx0, c->w);
    c->cy1 = CLAMP(y + h, c->cy0, c->h);
}

void gfx_reset_clip(Canvas *c)
{
    c->cx0 = 0;
    c->cy0 = 0;
    c->cx1 = c->w;
    c->cy1 = c->h;
}

/* Clip a rectangle to the canvas; returns false if nothing is left. */
static bool clip_rect(const Canvas *c, int *x, int *y, int *w, int *h)
{
    int x0 = MAX(*x, c->cx0), y0 = MAX(*y, c->cy0);
    int x1 = MIN(*x + *w, c->cx1), y1 = MIN(*y + *h, c->cy1);
    if (x1 <= x0 || y1 <= y0) return false;
    *x = x0;
    *y = y0;
    *w = x1 - x0;
    *h = y1 - y0;
    return true;
}

void gfx_clear(Canvas *c, pixel_t color)
{
    gfx_fill_rect(c, 0, 0, c->w, c->h, color);
}

void gfx_fill_rect(Canvas *c, int x, int y, int w, int h, pixel_t color)
{
    if (!clip_rect(c, &x, &y, &w, &h)) return;
    for (int row = 0; row < h; row++) {
        pixel_t *dst = c->px + (size_t)(y + row) * (size_t)c->pitch + x;
        for (int i = 0; i < w; i++) dst[i] = color;
    }
}

void gfx_blend_rect(Canvas *c, int x, int y, int w, int h, pixel_t color, int alpha)
{
    uint32_t a = (uint32_t)(CLAMP(alpha, 0, 255) + 4) >> 3;
    if (!clip_rect(c, &x, &y, &w, &h)) return;
    for (int row = 0; row < h; row++) {
        pixel_t *dst = c->px + (size_t)(y + row) * (size_t)c->pitch + x;
        for (int i = 0; i < w; i++) dst[i] = blend565(dst[i], color, a);
    }
}

void gfx_blit(Canvas *c, int x, int y, const pixel_t *src, int pitch, int w, int h)
{
    int x0 = MAX(x, c->cx0), y0 = MAX(y, c->cy0);
    int x1 = MIN(x + w, c->cx1), y1 = MIN(y + h, c->cy1);

    if (x0 >= x1 || y0 >= y1) return;
    for (int row = y0; row < y1; row++) {
        memcpy(c->px + (size_t)row * (size_t)c->pitch + x0,
               src + (size_t)(row - y) * (size_t)pitch + (x0 - x), (size_t)(x1 - x0) * sizeof(pixel_t));
    }
}

void gfx_sideways_get(Canvas *up, const Canvas *screen, int v0)
{
    int w = MIN(up->w, screen->h);

    for (int v = 0; v < up->h; v++) {
        int x = screen->w - 1 - (v0 + v);
        pixel_t *dst = up->px + (size_t)v * (size_t)up->pitch;
        const pixel_t *src;

        if (x < 0 || x >= screen->w) continue;
        src = screen->px + x;
        for (int u = 0; u < w; u++) dst[u] = src[(size_t)u * (size_t)screen->pitch];
    }
}

/* So many rows of `up` are turned at a time.  A row of it becomes a column
 * of the screen, and a column is a row apart in memory from pixel to pixel:
 * a whole screen turned row by row would miss the processor's cache at every
 * pixel.  A band of rows stays in it while it is written down the screen. */
#define SIDEWAYS_BAND 16

void gfx_sideways_put(Canvas *screen, const Canvas *up, int v0)
{
    int w = MIN(up->w, screen->h);
    int first = MAX(0, -v0), end = MIN(up->h, screen->w - v0);

    for (int band = first; band < end; band += SIDEWAYS_BAND) {
        int rows = MIN(SIDEWAYS_BAND, end - band);
        int x = screen->w - 1 - (v0 + band);        /* where the band's first row goes */

        for (int u = 0; u < w; u++) {
            const pixel_t *src = up->px + (size_t)band * (size_t)up->pitch + u;
            pixel_t *dst = screen->px + (size_t)u * (size_t)screen->pitch + x;

            for (int k = 0; k < rows; k++) {
                *dst-- = *src;
                src += up->pitch;
            }
        }
    }
}

void gfx_blit_alpha(Canvas *c, int x, int y, const uint8_t *alpha, int w, int h, pixel_t color)
{
    int x0 = MAX(x, c->cx0), y0 = MAX(y, c->cy0);
    int x1 = MIN(x + w, c->cx1), y1 = MIN(y + h, c->cy1);

    if (!alpha || x1 <= x0 || y1 <= y0) return;
    for (int row = y0; row < y1; row++) {
        const uint8_t *src = alpha + (size_t)(row - y) * (size_t)w + (x0 - x);
        pixel_t *dst = c->px + (size_t)row * (size_t)c->pitch + x0;
        for (int i = 0; i < x1 - x0; i++) {
            uint32_t a = src[i];
            if (a == 0) continue;
            if (a >= 252)
                dst[i] = color;
            else
                dst[i] = blend565(dst[i], color, (a + 4) >> 3);
        }
    }
}

/*
 * Coverage of one rounded corner, r x r bytes, for the top-left corner
 * (the others are mirror images).  Built once per radius.
 */
static const uint8_t *corner_mask(int r)
{
    static uint8_t masks[MAX_RADIUS + 1][MAX_RADIUS * MAX_RADIUS];
    static bool built[MAX_RADIUS + 1];

    if (!built[r]) {
        for (int y = 0; y < r; y++) {
            for (int x = 0; x < r; x++) {
                float dx = (float)r - ((float)x + 0.5f), dy = (float)r - ((float)y + 0.5f);
                float cover = (float)r - sqrtf(dx * dx + dy * dy) + 0.5f;
                masks[r][y * r + x] = (uint8_t)(CLAMP(cover, 0.0f, 1.0f) * 255.0f);
            }
        }
        built[r] = true;
    }
    return masks[r];
}

static inline void blend_pixel(Canvas *c, int x, int y, pixel_t color, uint32_t a8)
{
    pixel_t *dst;
    if (a8 == 0 || x < c->cx0 || x >= c->cx1 || y < c->cy0 || y >= c->cy1) return;
    dst = c->px + (size_t)y * (size_t)c->pitch + x;
    *dst = a8 >= 252 ? color : blend565(*dst, color, (a8 + 4) >> 3);
}

void gfx_round_rect(Canvas *c, int x, int y, int w, int h, int radius, pixel_t color, int corners)
{
    const uint8_t *mask;
    int r = MIN(radius, MAX_RADIUS);
    int top = (corners & CORNERS_TOP) ? r : 0, bottom = (corners & CORNERS_BOTTOM) ? r : 0;

    if (w <= 0 || h <= 0) return;
    r = MIN(r, MIN(w / 2, h / 2));
    if (r < 2 || !corners) {
        gfx_fill_rect(c, x, y, w, h, color);
        return;
    }
    top = top ? r : 0;
    bottom = bottom ? r : 0;
    mask = corner_mask(r);

    /* the body, then the strips between each pair of corners */
    gfx_fill_rect(c, x, y + top, w, h - top - bottom, color);
    if (top) {
        int left = (corners & CORNER_TL) ? r : 0, right = (corners & CORNER_TR) ? r : 0;
        gfx_fill_rect(c, x + left, y, w - left - right, r, color);
    }
    if (bottom) {
        int left = (corners & CORNER_BL) ? r : 0, right = (corners & CORNER_BR) ? r : 0;
        gfx_fill_rect(c, x + left, y + h - r, w - left - right, r, color);
    }
    for (int j = 0; j < r; j++) {
        for (int i = 0; i < r; i++) {
            uint32_t a = mask[j * r + i];
            if (corners & CORNER_TL) blend_pixel(c, x + i, y + j, color, a);
            if (corners & CORNER_TR) blend_pixel(c, x + w - 1 - i, y + j, color, a);
            if (corners & CORNER_BL) blend_pixel(c, x + i, y + h - 1 - j, color, a);
            if (corners & CORNER_BR) blend_pixel(c, x + w - 1 - i, y + h - 1 - j, color, a);
        }
    }
}

pixel_t gfx_mix(pixel_t a, pixel_t b, int t)
{
    return blend565(a, b, (uint32_t)CLAMP(t, 0, 256) >> 3);
}

int gfx_luma(pixel_t p)
{
    return (PIX_R(p) * 77 + PIX_G(p) * 150 + PIX_B(p) * 29) >> 8;
}

pixel_t gfx_readable(pixel_t fg, pixel_t bg, pixel_t fallback)
{
    int contrast = abs(gfx_luma(fg) - gfx_luma(bg));
    if (contrast >= 90) return fg;
    /* keep a hint of the author's colour, but make sure it can be read */
    return gfx_mix(fg, fallback, contrast >= 45 ? 128 : 200);
}

int gfx_count_colour(const Canvas *c)
{
    int count = 0;

    for (int y = 0; y < c->h; y++) {
        const pixel_t *row = c->px + (size_t)y * (size_t)c->pitch;
        for (int x = 0; x < c->w; x++) {
            /* grey is red and blue alike, and green as far along its 63 steps as
             * they are along their 31; where two greys are mixed, each channel
             * is rounded by itself, which leaves green a step or two off that */
            int high = row[x] >> 11, green = (row[x] >> 5) & 0x3F, low = row[x] & 0x1F;
            int off = green - (high * 63 + 15) / 31;

            if (high != low || off < -2 || off > 2) count++;
        }
    }
    return count;
}

bool gfx_save_bmp(const Canvas *c, const char *path)
{
    uint8_t header[54] = {0};
    int row_bytes = (c->w * 3 + 3) & ~3;
    uint32_t data_size = (uint32_t)row_bytes * (uint32_t)c->h;
    uint32_t file_size = 54 + data_size;
    uint8_t *row;
    FILE *fp;

    row = calloc(1, (size_t)row_bytes);
    if (!row) return false;
    fp = fopen(path, "wb");
    if (!fp) {
        free(row);
        return false;
    }
    header[0] = 'B';
    header[1] = 'M';
    header[2] = (uint8_t)file_size;
    header[3] = (uint8_t)(file_size >> 8);
    header[4] = (uint8_t)(file_size >> 16);
    header[5] = (uint8_t)(file_size >> 24);
    header[10] = 54;
    header[14] = 40;
    header[18] = (uint8_t)c->w;
    header[19] = (uint8_t)(c->w >> 8);
    header[22] = (uint8_t)c->h;
    header[23] = (uint8_t)(c->h >> 8);
    header[26] = 1;
    header[28] = 24;
    header[34] = (uint8_t)data_size;
    header[35] = (uint8_t)(data_size >> 8);
    header[36] = (uint8_t)(data_size >> 16);
    header[37] = (uint8_t)(data_size >> 24);
    fwrite(header, 1, sizeof(header), fp);

    for (int y = c->h - 1; y >= 0; y--) {           /* BMP rows run bottom-up */
        const pixel_t *src = c->px + (size_t)y * (size_t)c->pitch;
        for (int x = 0; x < c->w; x++) {
            row[x * 3 + 0] = PIX_B(src[x]);
            row[x * 3 + 1] = PIX_G(src[x]);
            row[x * 3 + 2] = PIX_R(src[x]);
        }
        fwrite(row, 1, (size_t)row_bytes, fp);
    }
    fclose(fp);
    free(row);
    return true;
}
