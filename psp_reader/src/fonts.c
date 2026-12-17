#include "fonts.h"

#include <stdlib.h>
#include <string.h>

#include <SDL.h>
#include <SDL_ttf.h>

#include "layout.h"
#include "markup.h"
#include "utf8.h"

/* ---- embedded font files (src/assets.S) ---------------------------------- */

#define DECLARE_BLOB(name) extern const uint8_t name[], name##_end[]
#define DECLARE_FAMILY(name) \
    DECLARE_BLOB(name##_regular); DECLARE_BLOB(name##_bold); \
    DECLARE_BLOB(name##_italic); DECLARE_BLOB(name##_bolditalic)
DECLARE_FAMILY(font_serif);
DECLARE_FAMILY(font_sans);
DECLARE_FAMILY(font_classic);
DECLARE_FAMILY(font_slab);
DECLARE_FAMILY(font_rounded);
DECLARE_FAMILY(font_dyslexic);
DECLARE_BLOB(font_mono_regular);
DECLARE_BLOB(font_symbols);
DECLARE_BLOB(font_emoji);

typedef struct {
    const uint8_t *start, *end;
} Blob;

#define BLOB(name) {name, name##_end}
#define FACES(name) {BLOB(name##_regular), BLOB(name##_bold), BLOB(name##_italic), BLOB(name##_bolditalic)}

typedef struct {
    const char *name;       /* as the options panel shows it */
    Blob faces[4];          /* regular, bold, italic, bold italic */
    uint8_t scale;          /* percent of the text size it is opened at */
    uint8_t leading;        /* line height, percent of the size */
} Family;

/*
 * OpenDyslexic's letters are big for their size (its capitals are 0.85 of it,
 * Literata's 0.7) and far apart, so it is opened smaller, and given more room
 * between lines, which its long ascenders and descenders need.
 */
static const Family families[FAMILY_COUNT] = {
    [FAMILY_SERIF] = {"Serif", FACES(font_serif), 100, 125},
    [FAMILY_SANS] = {"Sans", FACES(font_sans), 100, 125},
    [FAMILY_CLASSIC] = {"Classic", FACES(font_classic), 100, 125},
    [FAMILY_SLAB] = {"Slab", FACES(font_slab), 100, 125},
    [FAMILY_ROUNDED] = {"Rounded", FACES(font_rounded), 100, 125},
    [FAMILY_DYSLEXIC] = {"Dyslexic", FACES(font_dyslexic), 88, 135},
};
static const Blob mono_blob = BLOB(font_mono_regular);

/* Fonts tried, in order, when a slot's own font lacks a glyph. */
enum { FB_TEXT = 0, FB_SYMBOLS, FB_EMOJI, FB_COUNT };
static const Blob fallback_blobs[FB_COUNT] = {
    BLOB(font_serif_regular),       /* letters another family or the mono face lacks (Greek, Cyrillic) */
    BLOB(font_symbols),
    BLOB(font_emoji),
};

/* ---- state --------------------------------------------------------------- */

typedef struct {
    TTF_Font *font;
    int px, ascent, descent;
} Slot;

#define FALLBACK_SIZES 8
typedef struct {
    TTF_Font *font;
    int px, ascent;
} Fallback;

/*
 * Glyph cache: an open-addressing hash table of metrics, with the coverage
 * bitmaps packed into one arena.  When either fills up the whole cache is
 * simply dropped - a page of text touches a few hundred glyphs, so it
 * refills in a frame or two and there is no eviction bookkeeping to get wrong.
 */
#define CACHE_BITS  12
#define CACHE_SLOTS (1 << CACHE_BITS)
#define CACHE_LIMIT (CACHE_SLOTS * 3 / 4)
#define ARENA_SIZE  (1536 * 1024)
#define NO_BITMAP   0xFFFFFFFFu

typedef struct {
    uint32_t key;           /* 0 = empty, else ((id + 1) << 21) | code point */
    uint32_t data;          /* arena offset of the bitmap, or NO_BITMAP */
    int16_t adv;
    int16_t xoff, yoff;
    uint8_t w, h;
    uint8_t rendered;       /* bitmap has been produced (it may still be blank) */
    uint8_t source;         /* 0 = slot font, 1 + FB_* = fallback, 255 = nothing has it */
} Entry;

static Slot slots[FONT_COUNT];
static Fallback fallbacks[FB_COUNT][FALLBACK_SIZES];
static Entry *cache;
static uint8_t *arena;
static uint32_t arena_used;
static int cache_count;
static int16_t ascii_adv[FONT_COUNT][128];
static bool ttf_ready;
static int reading_leading = 125;   /* the open reading family's, in percent */

/* ---- opening fonts ------------------------------------------------------- */

static TTF_Font *open_blob(const Blob *blob, int px)
{
    SDL_RWops *rw = SDL_RWFromConstMem(blob->start, (int)(blob->end - blob->start));
    TTF_Font *font;

    if (!rw) return NULL;
    font = TTF_OpenFontRW(rw, 1, px);           /* SDL_ttf frees the RWops */
    if (font) {
        /* full hinting gives the crispest stems at 128 ppi, and whole-pixel
         * advances, which the layout pass relies on */
        TTF_SetFontHinting(font, TTF_HINTING_NORMAL);
        TTF_SetFontKerning(font, 0);
    }
    return font;
}

static bool open_slot(FontId id, const Blob *blob, int px)
{
    Slot *s = &slots[id];

    if (s->font) TTF_CloseFont(s->font);
    s->font = open_blob(blob, px);
    if (!s->font) return false;
    s->px = px;
    s->ascent = TTF_FontAscent(s->font);
    s->descent = -TTF_FontDescent(s->font);
    return true;
}

static Fallback *get_fallback(int kind, int px)
{
    Fallback *table = fallbacks[kind];
    Fallback *spare = NULL;

    for (int i = 0; i < FALLBACK_SIZES; i++) {
        if (table[i].font && table[i].px == px) return &table[i];
        if (!table[i].font && !spare) spare = &table[i];
    }
    if (!spare) {                               /* table full: recycle the first entry */
        spare = &table[0];
        TTF_CloseFont(spare->font);
        spare->font = NULL;
    }
    spare->font = open_blob(&fallback_blobs[kind], px);
    if (!spare->font) return NULL;
    spare->px = px;
    spare->ascent = TTF_FontAscent(spare->font);
    return spare;
}

static void close_fallbacks(void)
{
    for (int kind = 0; kind < FB_COUNT; kind++) {
        for (int i = 0; i < FALLBACK_SIZES; i++) {
            if (fallbacks[kind][i].font) TTF_CloseFont(fallbacks[kind][i].font);
            fallbacks[kind][i].font = NULL;
        }
    }
}

static void cache_reset(void)
{
    if (cache) memset(cache, 0, CACHE_SLOTS * sizeof(Entry));
    arena_used = 0;
    cache_count = 0;
    memset(ascii_adv, 0xFF, sizeof(ascii_adv));  /* -1 = not measured yet */
}

bool fonts_init(void)
{
    static const struct { FontId id; int style; int px; } ui[] = {
        {FONT_UI, 0, 13}, {FONT_UI_BOLD, 1, 13}, {FONT_UI_TITLE, 1, 16}, {FONT_UI_SMALL, 0, 11},
    };

    if (TTF_Init() != 0) return false;
    ttf_ready = true;
    cache = calloc(CACHE_SLOTS, sizeof(Entry));
    arena = malloc(ARENA_SIZE);
    if (!cache || !arena) return false;
    cache_reset();
    for (int i = 0; i < ARRAY_LEN(ui); i++) {
        if (!open_slot(ui[i].id, &families[FAMILY_SANS].faces[ui[i].style], ui[i].px)) return false;
    }
    return true;
}

void fonts_shutdown(void)
{
    for (int i = 0; i < FONT_COUNT; i++) {
        if (slots[i].font) TTF_CloseFont(slots[i].font);
        slots[i].font = NULL;
    }
    close_fallbacks();
    free(cache);
    free(arena);
    cache = NULL;
    arena = NULL;
    if (ttf_ready) TTF_Quit();
    ttf_ready = false;
}

bool fonts_set_reading(int family, int body_px)
{
    const Family *f = &families[CLAMP(family, 0, FAMILY_COUNT - 1)];
    const Blob *face = f->faces;
    int mono_px = body_px - 1;                  /* the monospaced face is the same in every family */
    int small_px;
    bool ok = true;

    body_px = (body_px * f->scale + 50) / 100;
    small_px = MAX(10, body_px - 3);
    reading_leading = f->leading;
    for (int style = 0; style < 4; style++) {
        ok = open_slot((FontId)(FONT_BODY + style), &face[style], body_px) && ok;
        ok = open_slot((FontId)(FONT_SMALL + style), &face[style], small_px) && ok;
    }
    ok = open_slot(FONT_MONO, &mono_blob, mono_px) && ok;
    ok = open_slot(FONT_H1, &face[1], body_px + 6) && ok;
    ok = open_slot(FONT_H2, &face[1], body_px + 3) && ok;
    cache_reset();                              /* every cached metric is stale now */
    close_fallbacks();                          /* they reopen on demand at the new sizes */
    return ok;
}

const char *font_family_name(int family)
{
    return families[CLAMP(family, 0, FAMILY_COUNT - 1)].name;
}

int font_ascent(FontId id) { return slots[id].ascent; }
int font_descent(FontId id) { return slots[id].descent; }
int font_size(FontId id) { return slots[id].px; }

int font_line_height(FontId id)
{
    /* the menus' fonts are set by hand; this is for the reading view */
    return (slots[id].px * reading_leading + 50) / 100;
}

FontId font_for(int base, uint8_t style)
{
    int ribbi = ((style & ST_BOLD) ? 1 : 0) | ((style & ST_ITALIC) ? 2 : 0);

    switch (base) {
    case BASE_H1: return FONT_H1;
    case BASE_H2: return FONT_H2;
    case BASE_H3: return (FontId)(FONT_BODY + (ribbi | 1));
    default: break;
    }
    if (style & ST_MONO) return FONT_MONO;
    return (FontId)((style & ST_SMALL ? FONT_SMALL : FONT_BODY) + ribbi);
}

/* ---- glyph cache --------------------------------------------------------- */

/* Which font draws `cp` for slot `id`?  Returns NULL if none of them can. */
static TTF_Font *font_with_glyph(FontId id, uint32_t cp, uint8_t *source, int *ascent)
{
    const Slot *s = &slots[id];

    if (s->font && TTF_GlyphIsProvided32(s->font, cp)) {
        *source = 0;
        *ascent = s->ascent;
        return s->font;
    }
    for (int kind = 0; kind < FB_COUNT; kind++) {
        Fallback *fb = get_fallback(kind, s->px);
        if (fb && TTF_GlyphIsProvided32(fb->font, cp)) {
            *source = (uint8_t)(1 + kind);
            *ascent = fb->ascent;
            return fb->font;
        }
    }
    return NULL;
}

static TTF_Font *font_of_source(FontId id, uint8_t source, int *ascent)
{
    if (source == 0) {
        *ascent = slots[id].ascent;
        return slots[id].font;
    }
    if (source <= FB_COUNT) {
        Fallback *fb = get_fallback(source - 1, slots[id].px);
        if (fb) {
            *ascent = fb->ascent;
            return fb->font;
        }
    }
    return NULL;
}

static Entry *cache_find(uint32_t key)
{
    uint32_t i = (key * 2654435761u) >> (32 - CACHE_BITS);
    for (;;) {
        Entry *e = &cache[i];
        if (e->key == key || e->key == 0) return e;
        i = (i + 1) & (CACHE_SLOTS - 1);
    }
}

/* Look up (and if needed measure) a glyph.  Never returns NULL. */
static Entry *get_entry(FontId id, uint32_t cp)
{
    uint32_t key;
    Entry *e;
    TTF_Font *font;
    int ascent = 0, minx = 0, maxx = 0, miny = 0, maxy = 0, advance = 0;

    if (cp == '\t' || cp == 0x00A0) cp = ' ';
    if (cp > 0x10FFFF) cp = UTF8_REPLACEMENT;
    key = ((uint32_t)(id + 1) << 21) | cp;
    e = cache_find(key);
    if (e->key == key) return e;

    if (cache_count >= CACHE_LIMIT) {
        cache_reset();
        e = cache_find(key);
    }
    memset(e, 0, sizeof(*e));
    e->key = key;
    e->data = NO_BITMAP;
    cache_count++;

    if (cp < 0x20) {                            /* control characters take no space */
        e->rendered = 1;
        e->source = 255;
        return e;
    }
    font = font_with_glyph(id, cp, &e->source, &ascent);
    if (!font) {
        /* nothing can draw it: stand in a question mark */
        Entry *q = cp == '?' ? NULL : get_entry(id, '?');
        e = cache_find(key);                    /* the recursive call may have reset the cache */
        if (e->key != key) {
            memset(e, 0, sizeof(*e));
            e->key = key;
            e->data = NO_BITMAP;
            cache_count++;
        }
        e->source = 255;
        e->rendered = 1;
        e->adv = q ? q->adv : 0;
        return e;
    }
    if (TTF_GlyphMetrics32(font, cp, &minx, &maxx, &miny, &maxy, &advance) == 0)
        e->adv = (int16_t)advance;
    return e;
}

/* Produce the coverage bitmap for an entry. */
static void render_entry(FontId id, uint32_t cp, Entry *e)
{
    static const SDL_Color white = {255, 255, 255, 255}, black = {0, 0, 0, 255};
    TTF_Font *font;
    SDL_Surface *surf;
    int ascent = 0, minx = 0, maxx = 0, miny = 0, maxy = 0, advance = 0;
    int x0, y0, x1, y1, w, h;
    const uint8_t *pixels;

    e->rendered = 1;
    if (e->source == 255) return;
    font = font_of_source(id, e->source, &ascent);
    if (!font) return;
    TTF_GlyphMetrics32(font, cp, &minx, &maxx, &miny, &maxy, &advance);
    surf = TTF_RenderGlyph32_Shaded(font, cp, white, black);
    if (!surf) return;
    if (surf->format->BitsPerPixel != 8) {
        SDL_FreeSurface(surf);
        return;
    }
    if (SDL_MUSTLOCK(surf)) SDL_LockSurface(surf);
    pixels = surf->pixels;

    /* crop to the inked area: smaller to store, faster to blit */
    x0 = surf->w;
    y0 = surf->h;
    x1 = y1 = -1;
    for (int y = 0; y < surf->h; y++) {
        const uint8_t *row = pixels + (size_t)y * (size_t)surf->pitch;
        for (int x = 0; x < surf->w; x++) {
            if (row[x]) {
                if (x < x0) x0 = x;
                if (x > x1) x1 = x;
                if (y < y0) y0 = y;
                y1 = y;
            }
        }
    }
    w = x1 - x0 + 1;
    h = y1 - y0 + 1;
    if (x1 >= 0 && w <= 255 && h <= 255 && arena_used + (uint32_t)(w * h) <= ARENA_SIZE) {
        uint8_t *dst = arena + arena_used;
        for (int y = 0; y < h; y++)
            memcpy(dst + (size_t)y * (size_t)w, pixels + (size_t)(y0 + y) * (size_t)surf->pitch + x0, (size_t)w);
        e->data = arena_used;
        e->w = (uint8_t)w;
        e->h = (uint8_t)h;
        /*
         * SDL_ttf draws the glyph with its pen origin at x = max(0, -minx)
         * and its baseline `ascent` rows down (lower still if the glyph is
         * taller than the font's ascent).  Convert that to offsets from our
         * pen position and from the top of the slot's own line box.
         */
        e->xoff = (int16_t)(x0 + MIN(minx, 0));
        e->yoff = (int16_t)(y0 - MAX(0, maxy - ascent) + (slots[id].ascent - ascent));
        arena_used += (uint32_t)(w * h);
    }
    if (SDL_MUSTLOCK(surf)) SDL_UnlockSurface(surf);
    SDL_FreeSurface(surf);
}

int font_advance(FontId id, uint32_t cp)
{
    if (cp < 128) {
        int16_t *slot = &ascii_adv[id][cp];
        if (*slot < 0) *slot = get_entry(id, cp)->adv;
        return *slot;
    }
    return get_entry(id, cp)->adv;
}

void font_glyph(FontId id, uint32_t cp, Glyph *out)
{
    Entry *e;

    if (cp > 0x10FFFF) cp = UTF8_REPLACEMENT;   /* as get_entry() files it */
    e = get_entry(id, cp);
    if (!e->rendered) {
        if (cp == '\t' || cp == 0x00A0) cp = ' ';
        /* nearly out of bitmap space: start the cache afresh, then render */
        if (arena_used > ARENA_SIZE - 4096) {
            cache_reset();
            e = get_entry(id, cp);
        }
        render_entry(id, cp, e);
    }
    if (e->source == 255 && cp >= 0x20 && cp != '?') {
        /* undrawable: show the question mark it was measured as */
        font_glyph(id, '?', out);
        return;
    }
    out->adv = e->adv;
    out->xoff = e->xoff;
    out->yoff = e->yoff;
    out->w = e->w;
    out->h = e->h;
    out->alpha = e->data == NO_BITMAP ? NULL : arena + e->data;
}

int fonts_cached_glyphs(void) { return cache_count; }
int fonts_cache_bytes(void) { return (int)arena_used; }

/* ---- plain strings ------------------------------------------------------- */

int text_width(FontId id, const char *s, int len)
{
    const uint8_t *p = (const uint8_t *)s;
    const uint8_t *end = p + (len < 0 ? (int)strlen(s) : len);
    int width = 0;

    while (p < end) {
        uint32_t cp;
        p += utf8_decode(p, end, &cp);
        width += font_advance(id, cp);
    }
    return width;
}

int text_draw(Canvas *c, FontId id, int x, int y, const char *s, int len, pixel_t color)
{
    const uint8_t *p = (const uint8_t *)s;
    const uint8_t *end = p + (len < 0 ? (int)strlen(s) : len);

    while (p < end) {
        uint32_t cp;
        Glyph g;
        p += utf8_decode(p, end, &cp);
        font_glyph(id, cp, &g);
        if (g.alpha) gfx_blit_alpha(c, x + g.xoff, y + g.yoff, g.alpha, g.w, g.h, color);
        x += g.adv;
    }
    return x;
}

void text_draw_fit(Canvas *c, FontId id, int x, int y, int max_w, const char *s, pixel_t color)
{
    static const char ellipsis[] = "\xE2\x80\xA6";
    const uint8_t *p = (const uint8_t *)s;
    const uint8_t *end = p + strlen(s);
    int dots, width = 0;

    if (text_width(id, s, -1) <= max_w) {
        text_draw(c, id, x, y, s, -1, color);
        return;
    }
    dots = text_width(id, ellipsis, -1);
    while (p < end) {
        uint32_t cp;
        int n = utf8_decode(p, end, &cp);
        int adv = font_advance(id, cp);
        if (width + adv + dots > max_w) break;
        width += adv;
        p += n;
    }
    /* do not leave a space dangling before the dots */
    while (p > (const uint8_t *)s && p[-1] == ' ') p--;
    x = text_draw(c, id, x, y, s, (int)(p - (const uint8_t *)s), color);
    text_draw(c, id, x, y, ellipsis, -1, color);
}
