/* Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE). */
#include "comicview.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "ui.h"

#define VIEW_W SCREEN_W
#define VIEW_H SCREEN_H
#define HALF   (VIEW_W / 2)

/* A short way is a quarter of the screen; a screenful is the screen less a
 * little that stays in sight, to keep the eye's place. */
#define KEEP_PX 32

/* How long a leaf takes to turn. */
#define TURN_MS 380
/* How much nearer its free edge comes on the way over: that much larger. */
#define TURN_LIFT 0.14f
/* The shadow it casts on the page under it: how wide, how dark (of 255). */
#define TURN_SHADOW_W 30
#define TURN_SHADOW   150

/* Around the pages, whatever the theme: a picture is drawn for a dark room
 * or a light one by its artist, not by us.  (The gaps between the pages of
 * the strip are this grey too: pspjournal/comicpack.py.) */
#define SURROUND PIX(16, 16, 16)
/* Where a picture is still on its way. */
#define WAITING  PIX(36, 36, 40)
#define FAINT    PIX(120, 120, 128)

/* ---- side by side: which pages go together -------------------------------- */

/*
 * The cover stands alone; so does a page too wide for half the screen.  The
 * two halves of one picture of two facing pages always go together.  The
 * rest pair off in order.
 */
static void pair_pages(ComicView *v)
{
    const Comic *c = &v->comic;

    for (int p = 0; p < c->page_count;) {
        const ComicPage *a = &c->pages[p], *b = p + 1 < c->page_count ? &c->pages[p + 1] : NULL;
        bool fits = b && a->whole_w <= HALF && b->whole_w <= HALF;
        bool together;

        if (a->marks & COMIC_MARK_FIRST)
            together = fits && (b->marks & COMIC_MARK_SECOND);
        else
            together = fits && !(a->marks & COMIC_MARK_COVER)
                && !(b->marks & (COMIC_MARK_COVER | COMIC_MARK_FIRST));
        v->pairs[p] = together;
        if (together) v->pairs[p + 1] = 0;
        p += together ? 2 : 1;
    }
}

/* The first page of the two that `page` is shown with (pairs[] is 1 only
 * at the first of two). */
static int pair_start(const ComicView *v, int page)
{
    page = CLAMP(page, 0, v->comic.page_count - 1);
    return page > 0 && v->pairs[page - 1] ? page - 1 : page;
}

static int pair_last(const ComicView *v, int first)
{
    return first + (v->pairs[first] ? 1 : 0);
}

/* ---- the two strips ------------------------------------------------------ */

/* The strip a way of reading scrolls, and how many of its rows the screen
 * shows: its long side while the PSP is held sideways. */
static inline int strip_of(const ComicView *v)
{
    return v->layout == COMIC_VERTICAL ? COMIC_TALL : COMIC_WIDE;
}

static inline int view_len(const ComicView *v)
{
    return v->layout == COMIC_VERTICAL ? VIEW_W : VIEW_H;
}

static int max_scroll(const ComicView *v)
{
    return MAX((int)v->comic.strips[strip_of(v)].h - view_len(v), 0);
}

/* Row `row` of one strip as a row of the other: as far into the same page. */
static uint32_t convert(const Comic *c, int from, int to, uint32_t row)
{
    const ComicPage *p;
    uint32_t into;

    if (from == to) return row;
    p = &c->pages[comic_page_at(c, from, row)];
    into = row > p->y[from] ? MIN(row - p->y[from], p->h[from]) : 0;
    return p->y[to] + (uint32_t)(((uint64_t)into * p->h[to] + p->h[from] / 2) / p->h[from]);
}

/* ---- opening ------------------------------------------------------------- */

#define SHEET_PIXELS ((size_t)VIEW_W * VIEW_H)

/* What a sheet shows is noted after its last pixel: see fill_sheet(). */
static uint32_t *sheet_note(const ComicView *v, int n)
{
    return (uint32_t *)(void *)(v->sheets[n] + SHEET_PIXELS);
}

bool comicview_open(ComicView *v, const char *path, uint32_t offset, bool at_end, int layout)
{
    const Comic *c = &v->comic;

    comicview_close(v);
    if (!comic_open(&v->comic, path)) return false;
    v->dir = 1;
    if (comicview_can_side(v)) {
        v->pairs = calloc((size_t)v->comic.page_count, 1);
        if (!v->pairs) {
            comicview_close(v);
            return false;
        }
        pair_pages(v);
        /* to turn a leaf, the screen before and the screen after are kept
         * flat; without the memory for them the pages change at once */
        for (int i = 0; i < 2; i++) v->sheets[i] = malloc(SHEET_PIXELS * sizeof(pixel_t) + sizeof(uint32_t));
        if (!v->sheets[0] || !v->sheets[1]) {
            free(v->sheets[0]);
            free(v->sheets[1]);
            v->sheets[0] = v->sheets[1] = NULL;
        } else {
            *sheet_note(v, 0) = *sheet_note(v, 1) = 0;      /* (nothing on them) */
        }
    }
    if (layout < 0 || layout >= COMIC_LAYOUTS || (layout == COMIC_SIDE && !comicview_can_side(v)))
        layout = COMIC_VERTICAL;
    v->layout = layout;
    offset = MIN(offset, c->strips[COMIC_WIDE].h - 1);
    if (layout == COMIC_SIDE) {
        v->page = pair_start(v, at_end ? c->page_count - 1 : comic_page_at(c, COMIC_WIDE, offset));
    } else {
        uint32_t most = (uint32_t)max_scroll(v);

        v->scroll = v->target = (int)(at_end ? most : MIN(convert(c, COMIC_WIDE, strip_of(v), offset), most));
    }
    return true;
}

void comicview_close(ComicView *v)
{
    comic_close(&v->comic);
    free(v->pairs);
    free(v->sheets[0]);
    free(v->sheets[1]);
    memset(v, 0, sizeof(*v));
    v->comic.job = -1;
}

bool comicview_set_layout(ComicView *v, int layout)
{
    const Comic *c = &v->comic;

    if (!c->open || layout < 0 || layout >= COMIC_LAYOUTS) return false;
    if (layout == COMIC_SIDE && !comicview_can_side(v)) return false;
    if (layout == v->layout) return true;
    v->turning = false;
    if (layout == COMIC_SIDE) {
        /* the page in the middle of the screen is the one being read */
        v->page = pair_start(v, comic_page_at(c, strip_of(v), (uint32_t)(v->target + view_len(v) / 2)));
        v->layout = layout;
    } else {
        int to = layout == COMIC_VERTICAL ? COMIC_TALL : COMIC_WIDE;
        /* the same page from its top; or the same place in it, at the top of the screen */
        uint32_t row = v->layout == COMIC_SIDE ? c->pages[v->page].y[to]
                                               : convert(c, strip_of(v), to, (uint32_t)MAX(v->target, 0));

        v->layout = layout;
        v->scroll = v->target = (int)MIN(row, (uint32_t)max_scroll(v));
        v->analog_frac = 0;
    }
    return true;
}

/* ---- moving -------------------------------------------------------------- */

static bool turn(ComicView *v, int dir)
{
    int next;

    v->dir = dir;
    if (dir > 0) {
        next = pair_last(v, v->page) + 1;
        if (next >= v->comic.page_count) return false;
    } else {
        if (v->page <= 0) return false;
        next = pair_start(v, v->page - 1);
    }
    v->page = next;
    v->turning = false;         /* (a leaf still on its way lands at once) */
    return true;
}

static bool move(ComicView *v, int by)
{
    int to = CLAMP(v->target + by, 0, max_scroll(v));

    v->dir = by > 0 ? 1 : -1;
    if (to == v->target) return false;
    v->target = to;
    return true;
}

/*
 * A screenful on or back.  Where the next page begins no further away than
 * that, it is brought to the top of the screen instead: in a book held
 * sideways, whose pages are about as long as the screen, each press shows
 * the next page from its top.
 */
static bool move_screen(ComicView *v, int dir)
{
    const Comic *c = &v->comic;
    int strip = strip_of(v), far = view_len(v) - KEEP_PX;
    int by = dir * far;

    if (!(c->flags & COMIC_STRIP_ONLY)) {
        int at = comic_page_at(c, strip, (uint32_t)MAX(v->target, 0));
        /* the first page that begins below the top of the screen, or the last one above it */
        int other = dir > 0 ? at + 1 : (int)c->pages[at].y[strip] < v->target ? at : at - 1;

        if (other >= 0 && other < c->page_count) {
            int top = (int)c->pages[other].y[strip];

            if ((top - v->target) * dir <= far) by = top - v->target;
        }
    }
    return move(v, by);
}

bool comicview_step(ComicView *v, int dir)
{
    if (!v->comic.open) return false;
    return v->layout == COMIC_SIDE ? turn(v, dir) : move(v, dir * (view_len(v) / 4));
}

bool comicview_page(ComicView *v, int dir)
{
    if (!v->comic.open) return false;
    return v->layout == COMIC_SIDE ? turn(v, dir) : move_screen(v, dir);
}

void comicview_analog(ComicView *v, int speed)
{
    int delta;

    if (!v->comic.open || v->layout == COMIC_SIDE) return;
    if (speed == 0) {
        v->analog_frac = 0;
        return;
    }
    /* quadratic response: a slight tilt creeps at reading pace, a full one flies */
    v->analog_frac += speed * (speed < 0 ? -speed : speed) / 4;
    delta = v->analog_frac / 256;
    v->analog_frac -= delta * 256;
    if (delta == 0) return;
    v->target = v->scroll = CLAMP(v->target + delta, 0, max_scroll(v));
    v->dir = delta > 0 ? 1 : -1;
}

void comicview_turn(ComicView *v, int from, uint32_t now)
{
    if (!v->comic.open || v->layout != COMIC_SIDE || !v->sheets[0] || from == v->page) return;
    if (from < 0 || from >= v->comic.page_count) return;
    v->turning = true;
    v->turn_from = from;
    v->turn_start = now;
    v->turn_at = 0;
}

bool comicview_animate(ComicView *v, uint32_t now)
{
    int distance, step;

    if (!v->comic.open) return false;
    if (v->layout == COMIC_SIDE) {
        uint32_t gone = now - v->turn_start;

        if (!v->turning) return false;
        if (gone >= TURN_MS) v->turning = false;        /* one more frame: the pages at rest */
        else v->turn_at = (int)(gone * 1024 / TURN_MS);
        return true;
    }
    distance = v->target - v->scroll;
    if (distance == 0) return false;
    /* cover two fifths of what is left each frame: quick start, soft landing */
    step = distance * 2 / 5;
    if (step > -2 && step < 2) step = CLAMP(distance, -2, 2);
    v->scroll += step;
    return true;
}

/* ---- what is wanted ------------------------------------------------------ */

static void want_pair(ComicView *v, int first, bool on_screen)
{
    if (first < 0 || first >= v->comic.page_count) return;
    comic_want(&v->comic, comic_whole_piece(&v->comic, first), on_screen);
    if (v->pairs[first]) comic_want(&v->comic, comic_whole_piece(&v->comic, first + 1), on_screen);
}

static void want_piece(ComicView *v, int n, bool on_screen)
{
    comic_want(&v->comic, comic_strip_piece(&v->comic, strip_of(v), n), on_screen);
}

bool comicview_work(ComicView *v, uint32_t (*now)(void), uint32_t budget_ms)
{
    Comic *c = &v->comic;

    if (!c->open) return false;
    comic_begin(c);
    if (v->layout == COMIC_SIDE) {
        int after = pair_last(v, v->page) + 1;
        int before = v->page > 0 ? pair_start(v, v->page - 1) : -1;

        want_pair(v, v->page, true);
        if (v->turning) want_pair(v, v->turn_from, true);
        /* then the two that come next the way the reader is going, then the two behind */
        want_pair(v, v->dir >= 0 ? after : before, false);
        want_pair(v, v->dir >= 0 ? before : after, false);
    } else {
        int len = view_len(v), cut = c->strips[strip_of(v)].cut;
        int top = v->scroll / cut, bottom = (v->scroll + len - 1) / cut;
        int ahead = (v->target + len - 1) / cut, behind = v->target / cut;

        if (v->dir >= 0) {
            want_piece(v, top, true);
            want_piece(v, bottom, true);
            /* where the page is gliding to, and on from there */
            want_piece(v, behind, false);
            want_piece(v, ahead, false);
            want_piece(v, ahead + 1, false);
            want_piece(v, ahead + 2, false);
            want_piece(v, top - 1, false);
        } else {
            want_piece(v, bottom, true);
            want_piece(v, top, true);
            want_piece(v, ahead, false);
            want_piece(v, behind, false);
            want_piece(v, behind - 1, false);
            want_piece(v, behind - 2, false);
            want_piece(v, bottom + 1, false);
        }
    }
    return comic_work(c, now, budget_ms);
}

/* ---- drawing ------------------------------------------------------------- */

/* Where the two pages that begin with page `first` go.  Returns how many. */
typedef struct {
    int piece, x, y, w, h;
} Placed;

static int place_pages(const ComicView *v, int first, Placed out[2])
{
    const Comic *c = &v->comic;
    int count = v->pairs[first] ? 2 : 1;
    /* a manga opens the other way: the page read first is the right-hand one */
    bool rtl = comicview_right_to_left(v);

    for (int i = 0; i < count; i++) {
        int page = first + (rtl ? count - 1 - i : i);
        const ComicPage *p = &c->pages[page];
        bool left = i == 0;

        if (count == 1) {
            /* A page alone has its side of the open book too, or a leaf would
             * be turned from the middle of the screen.  The first page lies
             * where the front of the closed book does: the leaf that is turned
             * from there opens it.  Any other lies where the first of two
             * would, with nothing beside it: the back of the leaf that was
             * turned to reach it. */
            bool front = first == 0 || (p->marks & COMIC_MARK_COVER);

            left = front == rtl;
        }
        out[i].piece = comic_whole_piece(c, page);
        /* against the fold, which is the middle of the screen; a picture of
         * two facing pages, too wide for one side, lies across it */
        if (p->whole_w > HALF) out[i].x = (VIEW_W - p->whole_w) / 2;
        else out[i].x = left ? HALF - p->whole_w : HALF;
        out[i].y = (VIEW_H - p->whole_h) / 2;
        out[i].w = p->whole_w;
        out[i].h = p->whole_h;
    }
    return count;
}

/* Part of a picture: `w` x `h` pixels of it from (sx, sy), at (x, y) on the
 * screen.  What is not decoded yet is a blank. */
static void draw_part(const Comic *comic, Canvas *c, int piece, int sx, int sy, int w, int h, int x, int y)
{
    const ComicTile *tile = comic_tile(comic, piece);
    int have = tile && !tile->failed ? CLAMP(tile->rows - sy, 0, h) : 0;

    if (have > 0) gfx_blit(c, x, y, tile->px + (size_t)sy * COMIC_PIECE_W + sx, COMIC_PIECE_W, w, have);
    if (have < h) gfx_fill_rect(c, x, y + have, w, h - have, WAITING);
    if (tile && tile->failed && w >= 180 && h >= 40) {
        gfx_set_clip(c, x, y, w, h);
        ui_text_center(c, FONT_UI_SMALL, x + w / 2, y + h / 2 + 4, "This picture could not be read", FAINT);
        gfx_reset_clip(c);
    }
}

/* The strip, from row `scroll` on. */
static void draw_strip(const ComicView *v, Canvas *c)
{
    const Comic *comic = &v->comic;
    int strip = strip_of(v), len = view_len(v);
    const ComicStrip *s = &comic->strips[strip];
    /* a chapter shorter than the screen sits in the middle of it */
    int lift = (int)s->h < len ? (len - (int)s->h) / 2 : 0;
    int end = MIN(v->scroll + len, (int)s->h);
    int shown = MAX(end - v->scroll, 0);        /* this much of the strip is on the screen */

    /* the dark before and after the strip: it is as wide as the screen, so
     * there is none beside it (and nothing is filled that a picture will cover) */
    if (strip == COMIC_WIDE) {
        gfx_fill_rect(c, 0, 0, VIEW_W, lift, SURROUND);
        gfx_fill_rect(c, 0, lift + shown, VIEW_W, len - lift - shown, SURROUND);
    } else {
        gfx_fill_rect(c, VIEW_W - lift, 0, lift, VIEW_H, SURROUND);
        gfx_fill_rect(c, 0, 0, VIEW_W - lift - shown, VIEW_H, SURROUND);
    }
    for (int row = v->scroll; row < end;) {
        int n = row / s->cut, from = row - n * s->cut;
        int rows = MIN(s->cut - from, end - row);
        int at = lift + row - v->scroll;        /* how far down the screen, as it is held */
        int piece = comic_strip_piece(comic, strip, n);

        if (strip == COMIC_WIDE) {
            draw_part(comic, c, piece, 0, from, VIEW_W, rows, 0, at);
        } else {
            /* held sideways, down the page is towards the screen's left end;
             * and so it is in the picture, whose first row is its last column */
            int have = MIN((int)s->h - n * s->cut, s->cut);

            draw_part(comic, c, piece, have - from - rows, 0, rows, VIEW_H, VIEW_W - at - rows, 0);
        }
        row += rows;
    }
}

/* The two pages that begin with page `first`, as they lie open. */
static void draw_pages(const ComicView *v, Canvas *c, int first)
{
    Placed placed[2];
    int count = place_pages(v, first, placed);

    gfx_fill_rect(c, 0, 0, VIEW_W, VIEW_H, SURROUND);
    for (int i = 0; i < count; i++)
        draw_part(&v->comic, c, placed[i].piece, 0, 0, placed[i].w, placed[i].h, placed[i].x, placed[i].y);
}

/*
 * The two pages that begin with page `first`, as they lie open, on sheet `n`.
 * A leaf takes some twenty frames to turn and they are all cut from the same
 * two sheets: so a sheet is drawn only when it does not show just that
 * already, which pages and how much of each picture there is.
 */
static void fill_sheet(const ComicView *v, int n, int first)
{
    Placed placed[2];
    int count = place_pages(v, first, placed);
    uint32_t shows = (uint32_t)first * 2u + 1u;         /* (never 0: nothing) */
    Canvas sheet;

    for (int i = 0; i < count; i++) {
        const ComicTile *tile = comic_tile(&v->comic, placed[i].piece);

        shows = shows * 1009u + (uint32_t)(!tile ? 0 : tile->failed ? 1 : 2 + tile->rows);
    }
    if (*sheet_note(v, n) == shows) return;
    *sheet_note(v, n) = shows;
    gfx_init(&sheet, v->sheets[n], VIEW_W, VIEW_W, VIEW_H);
    draw_pages(v, &sheet, first);
}

/* A pixel at `light` thirty-seconds of its brightness. */
static inline pixel_t dimmed(pixel_t p, unsigned light)
{
    return (pixel_t)(((((uint32_t)p & 0xF81F) * light >> 5) & 0xF81F)
                     | ((((uint32_t)p & 0x07E0) * light >> 5) & 0x07E0));
}

/*
 * A leaf on its way over.
 *
 * The screen is the open book, its fold down the middle.  The half that is
 * being left swings up from its side, about the fold, and comes down on the
 * other side showing its back: that half of the pages turned to.  Under it
 * are, on the side it left, the new pages already; on the other, the old
 * ones until it lands.
 *
 * Seen from above, a leaf at an angle is its picture squeezed towards the
 * fold.  Its free edge is nearer the eye than the fold, so it is drawn a
 * little larger there; it catches less light the steeper it stands, and
 * throws a shadow on the page under its edge.  Only the page itself is the
 * leaf: the dark around it stays where it is.
 */
static void draw_turn(const ComicView *v, Canvas *c)
{
    bool forward = v->page > v->turn_from;
    /* going on, a manga's leaf comes from the left; any other book's from the right */
    bool from_left = forward == comicview_right_to_left(v);
    float t = (float)v->turn_at / 1024.0f, angle, rise, lie;
    bool over;                  /* past upright: its back is showing */
    bool on_left;               /* the half of the screen it is above */
    const pixel_t *leaf;
    Placed placed[2];
    int sx[HALF], dx[HALF], top[HALF], bottom[HALF];
    int32_t squeeze[HALF];
    unsigned light;
    int w, count, reach = 0;

    fill_sheet(v, 0, v->turn_from);         /* the screen before the turn ... */
    fill_sheet(v, 1, v->page);              /* ... and after it */

    t = t * t * (3.0f - 2.0f * t);          /* away gently, and gently down */
    angle = t * 3.14159265f;
    rise = sinf(angle);
    lie = cosf(angle);
    over = lie < 0.0f;
    on_left = from_left != over;
    leaf = over ? v->sheets[1] : v->sheets[0];
    w = (int)(HALF * fabsf(lie) + 0.5f);
    count = place_pages(v, over ? v->page : v->turn_from, placed);

    /* the leaf: for each column of the screen it is above, which column of
     * its picture shows there, which rows of that column are page, and how
     * much larger it is drawn */
    for (int d = 0; d < w; d++) {
        int s = d * HALF / w;               /* (columns counted from the fold outwards) */
        float larger = 1.0f + TURN_LIFT * rise * (float)(d + 1) / (float)w;

        dx[d] = on_left ? HALF - 1 - d : HALF + d;
        sx[d] = on_left ? HALF - 1 - s : HALF + s;
        squeeze[d] = (int32_t)(65536.0f / larger);
        top[d] = bottom[d] = 0;
        for (int i = 0; i < count; i++) {
            if (sx[d] < placed[i].x || sx[d] >= placed[i].x + placed[i].w) continue;
            top[d] = placed[i].y;
            bottom[d] = placed[i].y + placed[i].h;
            reach = d + 1;                  /* how far from the fold the page's edge is now */
        }
    }

    /* what lies under the leaf, and the leaf's shadow on it */
    gfx_blit(c, 0, 0, from_left ? v->sheets[1] : v->sheets[0], VIEW_W, HALF, VIEW_H);
    gfx_blit(c, HALF, 0, (from_left ? v->sheets[0] : v->sheets[1]) + HALF, VIEW_W, HALF, VIEW_H);
    if (reach <= 0 || c->w < VIEW_W || c->h < VIEW_H) return;
    for (int k = 0; k < TURN_SHADOW_W; k++) {
        int x = on_left ? HALF - 1 - reach - k : HALF + reach + k;
        int dark = (int)(TURN_SHADOW * rise) * (TURN_SHADOW_W - k) / TURN_SHADOW_W;

        if (x >= 0 && x < VIEW_W) gfx_blend_rect(c, x, 0, 1, VIEW_H, PIX(0, 0, 0), dark);
    }

    light = (unsigned)(32.0f - 15.0f * rise);
    for (int y = 0; y < VIEW_H; y++) {
        pixel_t *row = c->px + (size_t)y * (size_t)c->pitch;
        int from_middle = y - VIEW_H / 2;

        for (int d = 0; d < reach; d++) {
            /* (never outside the picture: it is drawn larger, so read smaller) */
            int sy = VIEW_H / 2 + (int)((from_middle * squeeze[d]) >> 16);

            if (sy >= top[d] && sy < bottom[d]) row[dx[d]] = dimmed(leaf[(size_t)sy * VIEW_W + sx[d]], light);
        }
    }
}

void comicview_draw(const ComicView *v, Canvas *c)
{
    const Comic *comic = &v->comic;

    if (!comic->open) {
        gfx_fill_rect(c, 0, 0, VIEW_W, VIEW_H, SURROUND);
    } else if (v->layout != COMIC_SIDE) {
        draw_strip(v, c);
    } else if (v->turning && v->sheets[0]) {
        draw_turn(v, c);
    } else {
        draw_pages(v, c, v->page);
    }
}

bool comicview_ready(const ComicView *v)
{
    const Comic *comic = &v->comic;
    int pieces[3], count = 0;

    if (!comic->open) return false;
    if (v->layout == COMIC_SIDE) {
        Placed placed[2];

        count = place_pages(v, v->page, placed);
        for (int i = 0; i < count; i++) pieces[i] = placed[i].piece;
    } else {
        const ComicStrip *s = &comic->strips[strip_of(v)];
        int end = MIN(v->scroll + view_len(v), (int)s->h);

        for (int n = v->scroll / s->cut; n <= (end - 1) / s->cut && count < 3; n++)
            pieces[count++] = comic_strip_piece(comic, strip_of(v), n);
    }
    for (int i = 0; i < count; i++) {
        const ComicTile *tile = comic_tile(comic, pieces[i]);

        if (!tile || (!tile->failed && tile->rows < tile->h)) return false;
    }
    return true;
}

/* ---- where the reader is --------------------------------------------------- */

bool comicview_at_start(const ComicView *v)
{
    return v->layout == COMIC_SIDE ? v->page <= 0 : v->target <= 0;
}

bool comicview_at_end(const ComicView *v)
{
    if (!v->comic.open) return true;
    return v->layout == COMIC_SIDE ? pair_last(v, v->page) >= v->comic.page_count - 1
                                   : v->target >= max_scroll(v);
}

uint32_t comicview_offset(const ComicView *v)
{
    if (!v->comic.open) return 0;
    if (v->layout == COMIC_SIDE) return v->comic.pages[v->page].y[COMIC_WIDE];
    return convert(&v->comic, strip_of(v), COMIC_WIDE, (uint32_t)MAX(v->target, 0));
}

int comicview_permille(const ComicView *v)
{
    if (!v->comic.open) return 0;
    if (comicview_at_end(v)) return 1000;
    if (v->layout == COMIC_SIDE) return (int)((long long)v->page * 1000 / v->comic.page_count);
    return (int)((long long)v->target * 1000 / MAX(max_scroll(v), 1));
}

void comicview_pages(const ComicView *v, int *first, int *last, int *total)
{
    *first = *last = *total = 0;
    if (!v->comic.open) return;
    *total = v->comic.page_count;
    if (v->layout == COMIC_SIDE) {
        *first = v->page + 1;
        *last = pair_last(v, v->page) + 1;
    } else {
        /* the page in the middle of the screen is the one being read */
        *first = *last = comic_page_at(&v->comic, strip_of(v), (uint32_t)(v->target + view_len(v) / 2)) + 1;
    }
}
