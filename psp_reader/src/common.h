/*
 * PSP-Journal for PSP - shared definitions.
 *
 * Source layout
 *   platform.c  the only file that talks to the PSP firmware (pad, power, clock)
 *   gfx.c       software canvas: rectangles, rounded boxes, alpha-blended glyphs
 *   fonts.c     SDL_ttf-backed glyph cache with fallback fonts
 *   markup.c    tokenizer for the chapter markup (docs/FORMAT.md)
 *   stream.c    buffered sequential reader + random-access window cache
 *   layout.c    streaming line breaker: chapter file -> index of display lines
 *   library.c   scans books/, reads meta.txt and the chapter list
 *   catalog.c   catalog/ (works to browse) and requests.txt (the ones asked for)
 *   save.c      save.dat (per story) and settings.dat (global)
 *   ui.c        theme, bars, lists, toasts
 *   reader.c    the reading view
 *   main.c      application state machine, autotest script runner
 */
#ifndef JOURNAL_COMMON_H
#define JOURNAL_COMMON_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define APP_NAME    "PSP-Journal"
#define APP_TITLE   "Journal"          /* at the top of the library */
#define APP_VERSION "1.4.3"

#define SCREEN_W 480
#define SCREEN_H 272

/* Story format understood by this build (meta.txt "format:"). */
#define FORMAT_VERSION 1

#define PATH_MAX_LEN 256

/* 16-bit colour.  The PSP's native 5650 layout has red in the low bits; SDL
 * calls that BGR565.  Desktop builds use the more common RGB565. */
typedef uint16_t pixel_t;

#ifdef __PSP__
#define PIX(r, g, b) ((pixel_t)((((b) >> 3) << 11) | (((g) >> 2) << 5) | ((r) >> 3)))
#define PIX_R(p) ((uint8_t)((((p) & 0x1F) * 527 + 23) >> 6))
#define PIX_B(p) ((uint8_t)(((((p) >> 11) & 0x1F) * 527 + 23) >> 6))
#else
#define PIX(r, g, b) ((pixel_t)((((r) >> 3) << 11) | (((g) >> 2) << 5) | ((b) >> 3)))
#define PIX_R(p) ((uint8_t)(((((p) >> 11) & 0x1F) * 527 + 23) >> 6))
#define PIX_B(p) ((uint8_t)((((p) & 0x1F) * 527 + 23) >> 6))
#endif
#define PIX_G(p) ((uint8_t)(((((p) >> 5) & 0x3F) * 259 + 33) >> 6))

/* 0xRRGGBB -> pixel */
#define PIX_HEX(rgb) PIX(((rgb) >> 16) & 0xFF, ((rgb) >> 8) & 0xFF, (rgb) & 0xFF)

/* (some libc headers define these two as well) */
#undef MIN
#undef MAX
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define CLAMP(v, lo, hi) ((v) < (lo) ? (lo) : (v) > (hi) ? (hi) : (v))
#define ARRAY_LEN(a) ((int)(sizeof(a) / sizeof((a)[0])))

/* Bounded string copy that always terminates (strncpy does not). */
void str_copy(char *dst, size_t cap, const char *src);
/* Join two path pieces into dst; `a` is expected to end with '/'. */
void path_join(char *dst, size_t cap, const char *a, const char *b);

#endif
