#include "reader.h"

#include <stdlib.h>
#include <string.h>

#include "fonts.h"
#include "markup.h"
#include "ui.h"
#include "utf8.h"

#define TEXT_TOP    READER_TEXT_TOP

/* Where the text ends on the canvas, and how many rows of it a page has. */
static int view_bottom(const Reader *r)
{
    return r->view_h - READER_FOOTER_H;
}

static int text_h(const Reader *r)
{
    return view_bottom(r) - READER_TEXT_TOP - READER_TEXT_SLACK;
}

/* ---- configuration ------------------------------------------------------- */

static int advance_cb(void *user, int base, uint8_t style, uint32_t cp)
{
    (void)user;
    return font_advance(font_for(base, style), cp);
}

void reader_configure(Reader *r, int view_w, int view_h)
{
    LayoutConfig *cfg = &r->cfg;
    int body = font_line_height(FONT_BODY);     /* 16 px text on a 20 px line */

    r->view_w = view_w;
    r->view_h = view_h;
    cfg->page_x = 14;
    cfg->page_w = view_w - 2 * 14;
    cfg->line_h[BASE_BODY] = body;
    cfg->line_h[BASE_H1] = font_line_height(FONT_H1);
    cfg->line_h[BASE_H2] = font_line_height(FONT_H2);
    cfg->line_h[BASE_H3] = body;
    cfg->para_gap = body * 2 / 5;
    cfg->quote_step = 14;
    cfg->indent_step = 18;
    cfg->box_pad_x = 9;
    cfg->box_pad_y = 4;
    cfg->box_gap = 5;
    cfg->advance = advance_cb;
    cfg->user = NULL;
}

/* ---- finding lines ------------------------------------------------------- */

/* The nearest line of text at index i or beyond it in direction dir; -1 if none. */
static int text_line(const Reader *r, int i, int dir)
{
    for (; i >= 0 && i < r->layout.count; i += dir) {
        if (r->layout.lines[i].kind == LINE_TEXT) return i;
    }
    return -1;
}

/* Index of the first line whose top is at or below document position y. */
static int first_line_from(const Reader *r, int y)
{
    int i;

    if (y <= 0 || r->layout.count == 0) return 0;
    i = layout_line_at_y(&r->layout, (uint32_t)y);
    if ((int)r->layout.lines[i].y < y) i++;
    return i;
}

/* The line a page at document position `target` starts with (-1 only if the
 * chapter has no text). */
static int top_line_at(const Reader *r, int target)
{
    int i = text_line(r, first_line_from(r, target), +1);
    return i >= 0 ? i : text_line(r, r->layout.count - 1, -1);
}

static int top_line(const Reader *r)
{
    return top_line_at(r, r->target);
}

/* How far down the page a line reaches (document coordinates).  The last
 * line of a box brings the box's bottom padding with it, less the slack
 * that is kept free below the text anyway. */
static int line_bottom(const Reader *r, const Line *ln)
{
    int bottom = (int)ln->y + ln->h;

    if ((ln->flags & LF_BOX_LAST) && r->cfg.box_pad_y > READER_TEXT_SLACK)
        bottom += r->cfg.box_pad_y - READER_TEXT_SLACK;
    return bottom;
}

/* Does a page at `target` show the end of the chapter? */
static bool at_end_at(const Reader *r, int target)
{
    int last = text_line(r, r->layout.count - 1, -1);

    if (last < 0) return true;
    return line_bottom(r, &r->layout.lines[last]) <= target + text_h(r);
}

/* ---- where a page ends ---------------------------------------------------- */

/* A box up to this tall (a chat bubble, a short note) is never cut in two by
 * the bottom of the page.  A taller one breaks between lines as a paragraph
 * does, which beats leaving most of a page empty to keep it whole. */
#define KEEP_BOX_H  (text_h(r) / 2)
#define KEEP_SCAN   24              /* more lines than such a box can have */

static bool is_heading(const Line *ln)
{
    return ln->kind == LINE_TEXT && ln->base != BASE_BODY;
}

/* Would a page that ends before line i cut a box in two?  (The paragraphs of
 * one box are separate runs of lines, sometimes with a gap between them.) */
static bool box_open_before(const Layout *l, int i, int top)
{
    for (int q = i - 1; q >= top; q--) {
        const Line *ln = &l->lines[q];

        if (ln->flags & LF_BOX) return !(ln->flags & LF_BOX_LAST);
        if (ln->kind != LINE_GAP) return false;
    }
    return false;
}

/* Index of the first line that a page resting at `target` leaves for the next
 * one.  Normally that is the first line that does not fit, but a short box is
 * not split and a heading is not left behind at the bottom of a page. */
static int page_break(const Reader *r, int target)
{
    const Layout *l = &r->layout;
    int top = top_line_at(r, target), bottom = target + text_h(r);
    int i, j, k, natural;
    bool body = false;

    if (l->count == 0) return 0;
    i = layout_line_at_y(l, (uint32_t)MAX(bottom, 0));
    if (line_bottom(r, &l->lines[i]) <= bottom) i++;
    /* at the end of the chapter there is no next page to hold anything back for */
    if (i >= l->count || top < 0 || at_end_at(r, target)) return i;
    natural = i;

    if (box_open_before(l, i, top)) {
        j = i - 1;
        while (j > top && !(l->lines[j].flags & LF_BOX_FIRST) && i - j < KEEP_SCAN) j--;
        k = i;
        while (k < l->count - 1 && !(l->lines[k].flags & LF_BOX_LAST) && k - i < KEEP_SCAN) k++;
        if (j > top && (l->lines[j].flags & LF_BOX_FIRST) && (l->lines[k].flags & LF_BOX_LAST)
            && line_bottom(r, &l->lines[k]) - (int)l->lines[j].y <= KEEP_BOX_H)
            i = j;                      /* the whole box moves to the next page */
    }

    /* headings go with the text they introduce */
    k = i;
    for (;;) {
        while (k > top && l->lines[k - 1].kind == LINE_GAP) k--;
        if (k <= top + 1 || !is_heading(&l->lines[k - 1])) break;
        i = --k;
    }

    /* ...unless that would leave nothing on this page except headings */
    for (j = top; j < i && !body; j++)
        body = l->lines[j].kind == LINE_RULE || (l->lines[j].kind == LINE_TEXT && !is_heading(&l->lines[j]));
    return body ? i : natural;
}

/* Where the page after the one at `target` starts, or -1 if that one is the
 * last.  Always further down than `target`. */
static int page_after(const Reader *r, int target)
{
    const Layout *l = &r->layout;
    int top = top_line_at(r, target), i;

    if (top < 0 || at_end_at(r, target)) return -1;
    i = page_break(r, target);
    /* a rule that did not fit opens the next page, so it is never skipped */
    while (i < l->count && l->lines[i].kind == LINE_GAP) i++;
    if (i < l->count && l->lines[i].kind == LINE_RULE && (int)l->lines[i].y > target)
        return (int)l->lines[i].y;
    i = text_line(r, i, +1);
    if (i >= 0 && (int)l->lines[i].y <= target) i = text_line(r, top + 1, +1);
    return (i < 0 || (int)l->lines[i].y <= target) ? -1 : (int)l->lines[i].y;
}

/* Note where each page starts when the chapter is paged through from the
 * top, so that the footer's "3 / 12" is the number of presses it says. */
static void index_pages(Reader *r)
{
    int cap = 0, y = 0;

    free(r->pages);
    r->pages = NULL;
    r->page_count = 0;
    while (y >= 0) {
        if (r->page_count == cap) {
            int bigger = cap ? cap * 2 : 64;
            int *grown = realloc(r->pages, (size_t)bigger * sizeof(int));

            if (!grown) break;          /* out of memory: the count stops short, nothing else suffers */
            r->pages = grown;
            cap = bigger;
        }
        r->pages[r->page_count++] = y;
        y = page_after(r, y);
    }
}

/* Index of the last page that starts at or above `target`; -1 without pages. */
static int page_index(const Reader *r, int target)
{
    int lo = 0, hi = r->page_count - 1, best = -1;

    while (lo <= hi) {
        int mid = (lo + hi) / 2;
        if (r->pages[mid] <= target) {
            best = mid;
            lo = mid + 1;
        } else {
            hi = mid - 1;
        }
    }
    return best;
}

static void jump_to(Reader *r, int y)
{
    r->target = r->scroll = MAX(y, 0);
    r->free_scroll = false;
    r->analog_frac = 0;
    r->anchored = false;
}

static void seek_offset(Reader *r, uint32_t offset)
{
    const Layout *l = &r->layout;
    int y = 0;

    if (offset > 0 && l->count > 0) {
        int i = text_line(r, layout_line_at_offset(l, offset), +1);
        if (i < 0) i = text_line(r, l->count - 1, -1);
        if (i >= 0) y = (int)l->lines[i].y;
    }
    jump_to(r, y);
}

/* Put the end of the chapter at the bottom of the page. */
static void seek_end(Reader *r)
{
    const Layout *l = &r->layout;
    int last = text_line(r, l->count - 1, -1);
    int y = 0;

    if (last >= 0) {
        int want = line_bottom(r, &l->lines[last]) - text_h(r);
        if (want > 0) {
            int i = text_line(r, first_line_from(r, want), +1);
            if (i >= 0) y = (int)l->lines[i].y;
        }
    }
    jump_to(r, y);
}

/* ---- open / close -------------------------------------------------------- */

bool reader_open(Reader *r, const char *path, uint32_t offset, bool at_end)
{
    return reader_open_range(r, path, 0, 0, offset, at_end);
}

bool reader_open_range(Reader *r, const char *path, uint32_t start, uint32_t end,
                       uint32_t offset, bool at_end)
{
    reader_close(r);
    str_copy(r->path, sizeof(r->path), path);
    r->start = start;
    r->end = end;
    if (!layout_build_range(&r->layout, &r->cfg, path, start, end)) return false;
    if (!window_open(&r->win, path)) {
        layout_free(&r->layout);
        return false;
    }
    r->open = true;
    index_pages(r);
    if (at_end)
        seek_end(r);
    else
        seek_offset(r, offset);
    return true;
}

void reader_close(Reader *r)
{
    if (r->open) {
        layout_free(&r->layout);
        window_close(&r->win);
    }
    free(r->pages);
    r->pages = NULL;
    r->page_count = 0;
    r->open = false;
    jump_to(r, 0);
}

bool reader_relayout(Reader *r)
{
    uint32_t offset;

    if (!r->open) return true;
    /* Changing the size several times in a row keeps returning to the same
     * byte, not to the start of whatever line it landed on last time:
     * otherwise the page would creep backwards a line per change. */
    offset = r->anchored ? r->anchor : reader_offset(r);
    layout_free(&r->layout);
    if (!layout_build_range(&r->layout, &r->cfg, r->path, r->start, r->end)) {
        reader_close(r);
        return false;
    }
    index_pages(r);
    seek_offset(r, offset);
    r->anchor = offset;
    r->anchored = true;
    return true;
}

/* ---- position ------------------------------------------------------------ */

bool reader_at_start(const Reader *r)
{
    return r->target <= 0;
}

bool reader_at_end(const Reader *r)
{
    return at_end_at(r, r->target);
}

uint32_t reader_offset(const Reader *r)
{
    int i = top_line(r);
    return (i < 0 || r->target <= 0) ? 0 : r->layout.lines[i].off;
}

int reader_permille(const Reader *r)
{
    long long height = r->layout.height;

    if (height <= 0 || reader_at_end(r)) return 1000;
    return (int)CLAMP((long long)(r->target + text_h(r)) * 1000 / height, 0, 999);
}

void reader_pages(const Reader *r, int *page, int *total)
{
    int best = page_index(r, r->target);

    *total = MAX(r->page_count, 1);
    if (best < 0 || reader_at_end(r)) {
        *page = *total;
        return;
    }
    /* the page that starts at or above the top of the screen, or the next
     * one if scrolling by lines has brought that closer */
    if (best + 1 < r->page_count && r->pages[best + 1] - r->target < r->target - r->pages[best]) best++;
    *page = best + 1;
}

/* ---- movement ------------------------------------------------------------ */

bool reader_step(Reader *r, int dir)
{
    const Layout *l = &r->layout;
    int top = top_line(r), next;

    if (top < 0) return false;
    if (dir > 0) {
        if (reader_at_end(r)) return false;
        /* off a line boundary (after analog scrolling): settle on the line below
         * first.  Not at the very top, where the first line may simply sit a
         * little lower (below a box's padding, or a rule). */
        if ((int)l->lines[top].y > r->target && r->target > 0)
            next = top;
        else
            next = text_line(r, top + 1, +1);
        if (next < 0) return false;
        r->target = (int)l->lines[next].y;
    } else {
        if (r->target <= 0) return false;
        next = text_line(r, top - 1, -1);
        r->target = next < 0 ? 0 : (int)l->lines[next].y;
    }
    r->free_scroll = false;
    r->anchored = false;
    return true;
}

bool reader_page(Reader *r, int dir)
{
    const Layout *l = &r->layout;
    int top = top_line(r), i;

    if (top < 0) return false;
    if (dir > 0) {
        int next = page_after(r, r->target);

        if (next < 0) return false;
        r->target = next;
    } else {
        int want = r->target - text_h(r);
        int k = page_index(r, r->target);

        if (r->target <= 0) return false;
        if (k > 0 && r->pages[k] == r->target) {
            /* on a page boundary: back to where that page was entered from,
             * so that L undoes R exactly */
            r->target = r->pages[k - 1];
        } else {
            /* in between (after scrolling by lines): the earliest place from
             * which one page shows everything above the current top.  A page
             * can end early (see page_break), so try later starts until one
             * reaches. */
            int start = 0;

            if (want > 0) {
                i = text_line(r, first_line_from(r, want), +1);
                start = i < 0 ? -1 : (int)l->lines[i].y;
            }
            while (start >= 0 && start < r->target) {
                int next = page_after(r, start);

                if (next < 0 || next >= r->target) break;
                i = text_line(r, top_line_at(r, start) + 1, +1);
                start = i < 0 ? -1 : (int)l->lines[i].y;
            }
            if (start < 0 || start >= r->target) {
                i = text_line(r, top - 1, -1);
                start = i < 0 ? 0 : (int)l->lines[i].y;
            }
            r->target = start;
        }
    }
    r->free_scroll = false;
    r->anchored = false;
    return true;
}

void reader_analog(Reader *r, int speed)
{
    const Layout *l = &r->layout;
    int delta, limit;

    if (!r->open || l->count == 0) return;
    if (speed == 0) {
        /* stick released: come to rest on a line, in the direction of travel */
        if (r->free_scroll) {
            int i = r->analog_dir >= 0
                ? top_line(r)
                : text_line(r, layout_line_at_y(l, (uint32_t)MAX(r->target, 0)), -1);
            r->target = i < 0 ? 0 : (int)l->lines[i].y;
            r->free_scroll = false;
            r->analog_frac = 0;
            r->anchored = false;
        }
        return;
    }

    /* quadratic response: a slight tilt creeps at reading pace, a full one flies */
    r->analog_frac += speed * (speed < 0 ? -speed : speed) / 4;
    delta = r->analog_frac / 256;
    r->analog_frac -= delta * 256;
    if (delta == 0) return;

    limit = MAX(MAX((int)l->height - text_h(r), r->target), 0);
    r->target = r->scroll = CLAMP(r->target + delta, 0, limit);
    r->free_scroll = true;
    r->analog_dir = delta;
    r->anchored = false;
}

bool reader_animate(Reader *r)
{
    int distance = r->target - r->scroll, step;

    if (distance == 0) return false;
    /* cover two fifths of what is left each frame: quick start, soft landing */
    step = distance * 2 / 5;
    if (step > -2 && step < 2) step = CLAMP(distance, -2, 2);
    r->scroll += step;
    return true;
}

/* ---- drawing ------------------------------------------------------------- */

/* Near-black or near-white, whichever reads on `bg`. */
static pixel_t contrast_for(pixel_t bg)
{
    return gfx_luma(bg) >= 128 ? PIX_HEX(0x1B1D25) : PIX_HEX(0xE6E9F1);
}

/*
 * Colour to draw text in, given the formatting in effect.  Authors pick
 * colours for a white page; make sure they still read on ours.  A theme for
 * the dark tones down the fills of authors' boxes and highlights (`back` is
 * already one), and their colours for text on the page; text on a fill of
 * their own keeps its colour, so that it keeps its contrast with the fill.
 * On the page, a colour that does not read gives way to the theme's own ink.
 */
static pixel_t ink(const InlineState *st, pixel_t base_fg, pixel_t back)
{
    pixel_t bg = (st->style & ST_BG) ? ui_muted(st->bg) : back;
    pixel_t fg = (st->style & ST_FG) ? st->fg : base_fg;

    /* identical on purpose: text that was blacked out stays blacked out */
    if ((st->style & (ST_FG | ST_BG)) == (ST_FG | ST_BG) && st->fg == st->bg) return bg;
    if (bg == theme.bg) {
        if (st->style & ST_FG) fg = ui_muted(fg);
        return gfx_readable(fg, bg, theme.text);
    }
    return ui_shade(gfx_readable(fg, bg, contrast_for(bg)));
}

/* Box fills and quote bars behind a line. */
static void draw_decor(const Reader *r, Canvas *c, const Line *ln, int sy)
{
    const LayoutConfig *cfg = &r->cfg;
    int depth = ln->quote & 0x0F, joined = ln->quote >> 4;

    if (ln->flags & LF_BOX) {
        int top = sy - ((ln->flags & LF_BOX_FIRST) ? cfg->box_pad_y : ln->pre);
        int bottom = sy + ln->h + ((ln->flags & LF_BOX_LAST) ? cfg->box_pad_y : 0);
        int corners = ((ln->flags & LF_BOX_FIRST) ? CORNERS_TOP : 0)
                    | ((ln->flags & LF_BOX_LAST) ? CORNERS_BOTTOM : 0);
        int radius = (ln->flags & LF_BOX_FULL) ? 5 : 9;

        gfx_round_rect(c, ln->box_x, top, ln->box_w, bottom - top, radius, ui_muted(ln->box_bg), corners);
    }
    for (int q = 0; q < depth; q++) {
        int top = sy - (q < joined ? ln->pre : 0);
        gfx_fill_rect(c, cfg->page_x + q * cfg->quote_step + 2, top, 3, sy + ln->h - top, theme.quote);
    }
}

static void draw_text_line(Reader *r, Canvas *c, const Line *ln, int sy)
{
    const uint8_t *p, *end;
    InlineState st;
    FontId base_font = font_for(ln->base, 0), font;
    pixel_t base_fg, back, color;
    int baseline, x = ln->x;

    if (ln->len == 0) return;
    p = window_get(&r->win, ln->off, ln->len);
    if (!p) return;
    end = p + ln->len;

    st.style = ln->style;
    st.fg = ln->fg;
    st.bg = ln->bg;
    if (ln->flags & LF_BOX) {
        back = ui_muted(ln->box_bg);
        base_fg = gfx_readable(ln->box_fg, back, contrast_for(back));
    } else {
        back = theme.bg;
        base_fg = (ln->flags & LF_DIM) ? theme.dim : theme.text;
    }
    /* centre the font's own line box in the line; every font on the line
     * then shares this baseline */
    baseline = sy + (ln->h - font_ascent(base_font) - font_descent(base_font)) / 2
             + font_ascent(base_font);
    font = font_for(ln->base, st.style);
    color = ink(&st, base_fg, back);

    while (p < end) {
        uint32_t cp;
        Glyph g;

        if (*p == '{') {
            Tag tag;
            int n = markup_parse_tag(p, (int)(end - p), &tag);

            if (n > 0 && tag.id != TAG_LBRACE) {
                if (markup_is_inline_tag(tag.id)) {
                    markup_apply(&st, &tag);
                    font = font_for(ln->base, st.style);
                    color = ink(&st, base_fg, back);
                }
                p += n;
                continue;
            }
            cp = '{';                   /* "{{", or a brace that is just a brace */
            p += n > 0 ? n : 1;
        } else if (*p < 0x80) {
            cp = *p++;
        } else {
            p += utf8_decode(p, end, &cp);
        }

        font_glyph(font, cp, &g);
        if (st.style & ST_BG) gfx_fill_rect(c, x, sy, g.adv, ln->h, ui_muted(st.bg));
        if (g.alpha)
            gfx_blit_alpha(c, x + g.xoff, baseline - font_ascent(font) + g.yoff, g.alpha, g.w, g.h, color);
        if (st.style & ST_UNDERLINE) gfx_fill_rect(c, x, baseline + 2, g.adv, 1, color);
        if (st.style & ST_STRIKE)
            gfx_fill_rect(c, x, baseline - font_size(font) * 3 / 10, g.adv, 1, color);
        x += g.adv;
    }
}

void reader_draw(Reader *r, Canvas *c)
{
    const Layout *l = &r->layout;
    bool resting = r->scroll == r->target && !r->free_scroll;
    int origin = TEXT_TOP - r->scroll;
    int i, stop;

    if (!r->open || l->count == 0) return;
    gfx_set_clip(c, 0, 0, r->view_w, view_bottom(r));
    i = layout_line_at_y(l, (uint32_t)MAX(r->scroll, 0));
    if (!resting && i > 0) i--;         /* its bottom padding may still be in view */
    /* a page at rest ends where the next one begins: with a whole line, a
     * whole bubble, and no heading left dangling */
    stop = resting ? page_break(r, r->target) : l->count;

    for (; i < stop; i++) {
        const Line *ln = &l->lines[i];
        int sy = origin + (int)ln->y;
        int pad = (ln->flags & LF_BOX_FIRST) ? r->cfg.box_pad_y : 0;

        if (sy - ln->pre - pad >= view_bottom(r)) break;

        draw_decor(r, c, ln, sy);
        if (ln->kind == LINE_TEXT)
            draw_text_line(r, c, ln, sy);
        else if (ln->kind == LINE_RULE)
            ui_rule(c, ln->x + ln->w / 6, sy, ln->w - ln->w / 3, ln->h);
    }
    gfx_reset_clip(c);
}
