#include "layout.h"

#include <stdlib.h>
#include <string.h>

#include "stream.h"
#include "utf8.h"

#define LOOKAHEAD      (MARKUP_MAX_TAG + 8)
#define MAX_LINE_BYTES 4000     /* forced break: keeps Line.len and draw buffers bounded */
#define MIN_COLUMN     96       /* never squeeze text narrower than this */
#define MAX_QUOTE      3
#define MAX_INDENT     4

/* What the previous block was; decides spacing and what may join up. */
enum { PK_NONE, PK_TEXT, PK_H1, PK_HEADING, PK_BUBBLE, PK_RULE, PK_GAP };

typedef struct {
    int base;               /* BASE_* */
    char align;             /* 'l', 'c', 'r' */
    int quote, indent;
    bool dim;
    bool box;
    char side;              /* 'L', 'R', 'C', 'F' */
    pixel_t box_bg, box_fg;
    int special;            /* LINE_RULE / LINE_GAP for {hr} / {gap}, else 0 */
} BlockAttr;

/* A place where the current line may be broken. */
typedef struct {
    bool valid;
    uint32_t end_off;       /* the line would end here ... */
    int end_x;              /* ... with this width ... */
    uint32_t next_off;      /* ... and the next one would start here, */
    int next_x;             /* at this pen position of the current line, */
    InlineState state;      /* with this formatting. */
} Break;

typedef struct {
    const LayoutConfig *cfg;
    Layout *out;
    Stream s;
    uint32_t y;             /* top of the next line to be emitted */

    /* the block being laid out */
    const BlockAttr *blk;
    int blk_first;          /* index of its first line */
    int blk_left;           /* left edge available to the block */
    int blk_avail;          /* width available to the block */
    int wrap_w;             /* width text is wrapped to */
    int max_w;              /* widest line so far */
    int line_h;
    bool merge;             /* the block continues the previous full-width box */

    /* the line being measured */
    uint32_t ls_off;
    InlineState ls_state;
    int x;
    Break brk;
    bool only_spaces;       /* nothing but spaces since the last forced break */

    /* the previous block */
    int prev_kind;
    int prev_last;          /* index of its last line, or -1 */
    uint32_t prev_bottom;   /* bottom of its last line of text */
    int prev_quote;
    bool prev_full_box;
    pixel_t prev_box_bg;
    int prev_box_x, prev_box_w;
    bool joinable;          /* nothing but gaps since the previous text block */
} Ctx;

/* ---- line storage -------------------------------------------------------- */

static Line *push_line(Ctx *c)
{
    Layout *l = c->out;
    Line *ln;

    if (l->truncated) return NULL;
    if (l->count == l->cap) {
        int cap = l->cap ? l->cap * 2 : 512;
        Line *grown = realloc(l->lines, (size_t)cap * sizeof(Line));
        if (!grown) {
            l->truncated = true;
            return NULL;
        }
        l->lines = grown;
        l->cap = cap;
    }
    ln = &l->lines[l->count++];
    memset(ln, 0, sizeof(*ln));
    return ln;
}

static void emit_text_line(Ctx *c, uint32_t end_off, int width)
{
    const BlockAttr *b = c->blk;
    Line *ln = push_line(c);

    if (!ln) return;
    ln->off = c->ls_off;
    ln->len = (uint16_t)(end_off - c->ls_off);
    ln->y = c->y;
    ln->w = (uint16_t)CLAMP(width, 0, 0xFFFF);
    ln->h = (uint8_t)c->line_h;
    ln->style = c->ls_state.style;
    ln->fg = c->ls_state.fg;
    ln->bg = c->ls_state.bg;
    ln->kind = LINE_TEXT;
    ln->base = (uint8_t)b->base;
    ln->quote = (uint8_t)b->quote;
    if (b->dim) ln->flags |= LF_DIM;
    if (b->box) {
        ln->flags |= LF_BOX | (b->side == 'F' ? LF_BOX_FULL : 0);
        ln->box_bg = b->box_bg;
        ln->box_fg = b->box_fg;
    }
    c->y += (uint32_t)c->line_h;
    if (width > c->max_w) c->max_w = width;
}

static void emit_special(Ctx *c, int kind)
{
    const LayoutConfig *cfg = c->cfg;
    int body_h = cfg->line_h[BASE_BODY];
    Line *ln;

    if (kind == LINE_RULE && c->prev_kind != PK_NONE) c->y += (uint32_t)cfg->para_gap;
    ln = push_line(c);
    if (!ln) return;
    ln->off = stream_tell(&c->s);
    ln->y = c->y;
    ln->kind = (uint8_t)kind;
    ln->x = (int16_t)cfg->page_x;
    ln->w = (uint16_t)cfg->page_w;
    ln->h = (uint8_t)(kind == LINE_RULE ? body_h / 2 : body_h * 3 / 4);
    c->y += ln->h;
    if (kind == LINE_RULE) {
        c->prev_kind = PK_RULE;
        c->joinable = false;
    } else if (c->prev_kind != PK_NONE) {
        /* a gap does not stop a quote bar or a box from continuing */
        c->prev_kind = c->prev_kind == PK_BUBBLE ? PK_TEXT : c->prev_kind;
    }
}

/* ---- blocks -------------------------------------------------------------- */

/* Does this block continue the full-width box of the previous one? */
static bool joins_previous_box(const Ctx *c, const BlockAttr *b, int box_x, int box_w)
{
    return b->box && b->side == 'F' && c->joinable && c->prev_full_box && c->prev_last >= 0
        && c->prev_box_bg == b->box_bg && c->prev_box_x == box_x && c->prev_box_w == box_w;
}

static void begin_block(Ctx *c, const BlockAttr *b)
{
    const LayoutConfig *cfg = c->cfg;
    int right = cfg->page_x + cfg->page_w;
    int left = cfg->page_x + b->quote * cfg->quote_step + b->indent * cfg->indent_step;
    int gap = 0;

    if (right - left < MIN_COLUMN) left = right - MIN_COLUMN;
    c->blk = b;
    c->blk_first = c->out->count;
    c->blk_left = left;
    c->blk_avail = right - left;
    c->line_h = cfg->line_h[b->base];
    c->max_w = 0;

    if (b->box && b->side != 'F')
        c->wrap_w = c->blk_avail * 4 / 5 - 2 * cfg->box_pad_x;     /* bubbles stay narrow */
    else if (b->box)
        c->wrap_w = c->blk_avail - 2 * cfg->box_pad_x;
    else
        c->wrap_w = c->blk_avail;

    if (c->prev_kind != PK_NONE) {
        gap = cfg->para_gap;
        if (b->base == BASE_H1 || b->base == BASE_H2 || c->prev_kind == PK_H1)
            gap = cfg->para_gap * 2;
        else if (b->box && b->side != 'F' && c->prev_kind == PK_BUBBLE)
            gap = cfg->box_gap;
    }
    c->y += (uint32_t)gap;
    /* a full-width box spans the block's whole column, so we already know
     * whether it lines up with the one above */
    c->merge = joins_previous_box(c, b, c->blk_left, c->blk_avail);
    if (b->box && !c->merge) c->y += (uint32_t)cfg->box_pad_y;
}

static void end_block(Ctx *c)
{
    const LayoutConfig *cfg = c->cfg;
    const BlockAttr *b = c->blk;
    Layout *l = c->out;
    int first = c->blk_first, last = l->count - 1;
    int box_x = c->blk_left, box_w = c->blk_avail, text_left = c->blk_left, text_w = c->blk_avail;
    Line *head;

    if (last < first) return;                   /* nothing was emitted (out of memory) */

    if (b->box) {
        if (b->side != 'F') {
            box_w = c->max_w + 2 * cfg->box_pad_x;
            if (b->side == 'R') box_x = c->blk_left + c->blk_avail - box_w;
            else if (b->side == 'C') box_x = c->blk_left + (c->blk_avail - box_w) / 2;
            text_w = c->max_w;
        } else {
            text_w = c->blk_avail - 2 * cfg->box_pad_x;
        }
        text_left = box_x + cfg->box_pad_x;
    }

    for (int i = first; i <= last; i++) {
        Line *ln = &l->lines[i];
        int x = text_left;
        /* text inside a bubble is always left-aligned: the bubble hugs it */
        if (!(b->box && b->side != 'F')) {
            if (b->align == 'c') x += (text_w - ln->w) / 2;
            else if (b->align == 'r') x += text_w - ln->w;
        }
        ln->x = (int16_t)x;
        ln->box_x = (int16_t)box_x;
        ln->box_w = (uint16_t)box_w;
    }

    /* connect to the block above: quote bars run through the paragraph gap,
     * and same-coloured full-width boxes merge into one */
    head = &l->lines[first];
    if (c->joinable && c->prev_last >= 0 && head->y - c->prev_bottom <= 255) {
        int shared = MIN(c->prev_quote, b->quote);
        bool merge = c->merge;
        if (shared > 0 || merge) {
            head->pre = (uint8_t)(head->y - c->prev_bottom);
            head->quote |= (uint8_t)(shared << 4);
        }
        if (merge)
            l->lines[c->prev_last].flags &= (uint8_t)~LF_BOX_LAST;
        else if (b->box)
            head->flags |= LF_BOX_FIRST;
    } else if (b->box) {
        head->flags |= LF_BOX_FIRST;
    }

    c->prev_last = last;
    c->prev_bottom = l->lines[last].y + l->lines[last].h;
    c->prev_quote = b->quote;
    c->prev_full_box = b->box && b->side == 'F';
    c->prev_box_bg = b->box_bg;
    c->prev_box_x = box_x;
    c->prev_box_w = box_w;
    c->joinable = true;
    if (b->box) {
        l->lines[last].flags |= LF_BOX_LAST;
        c->y += (uint32_t)cfg->box_pad_y;
        c->prev_kind = b->side == 'F' ? PK_TEXT : PK_BUBBLE;
    } else if (b->base == BASE_BODY) {
        c->prev_kind = PK_TEXT;
    } else {
        c->prev_kind = b->base == BASE_H1 ? PK_H1 : PK_HEADING;
        c->joinable = false;                    /* nothing runs through a heading */
    }
}

static void start_line(Ctx *c, uint32_t off, const InlineState *st)
{
    c->ls_off = off;
    c->ls_state = *st;
    c->x = 0;
    c->brk.valid = false;
    c->only_spaces = true;
}

/* Close the current line at `end_off`; trailing spaces do not count towards
 * its width (nothing has been drawn since the last break opportunity if the
 * pen has not moved, whatever tags came in between). */
static void finish_line(Ctx *c, uint32_t end_off)
{
    int width = c->x;
    if (c->brk.valid && c->brk.next_x == c->x) width = c->brk.end_x;
    emit_text_line(c, end_off, width);
}

static bool breaks_after(uint32_t cp)
{
    return cp == '-' || cp == '/' || cp == 0x2013 || cp == 0x2014;
}

/* After a dash, may the line break before what comes next in the stream
 * (its first byte is `next`)?  Not before punctuation that belongs to the
 * dash - dialogue that is cut off ends in a dash and a closing quote - and
 * not before a tag. */
static bool no_break_before(const Stream *s, int next)
{
    const uint8_t *q = stream_ptr(s);

    if (next == '-' || next == '.' || next == ',' || next == '{' || next == '"' || next == '\''
        || next == '!' || next == '?' || next == ';' || next == ':' || next == ')')
        return true;
    /* U+2019 and U+201D, the closing quotes */
    return s->len - s->pos >= 3 && q[0] == 0xE2 && q[1] == 0x80 && (q[2] == 0x99 || q[2] == 0x9D);
}

/* Lay out one block of text.  The stream is at its first byte of content. */
static void text_block(Ctx *c, const BlockAttr *b)
{
    const LayoutConfig *cfg = c->cfg;
    Stream *s = &c->s;
    InlineState st = {0, 0, 0};

    begin_block(c, b);
    start_line(c, stream_tell(s), &st);

    for (;;) {
        const uint8_t *p;
        uint32_t off, cp;
        int avail, n, adv;
        Tag tag;

        if (s->len - s->pos < LOOKAHEAD) stream_ensure(s, LOOKAHEAD);
        avail = s->len - s->pos;
        if (avail <= 0) {                               /* end of file */
            finish_line(c, stream_tell(s));
            break;
        }
        p = stream_ptr(s);
        off = stream_tell(s);

        if (p[0] == '\n') {
            /* a line of nothing but spaces separates blocks like an empty one
             * (hand-edited files); as a block's first line it is kept */
            bool blank = c->only_spaces && c->out->count > c->blk_first;
            int next;
            stream_skip(s, 1);
            while ((next = stream_peek(s)) == '\r') stream_skip(s, 1);
            if (blank) break;
            finish_line(c, off);
            if (next < 0 || next == '\n') break;        /* blank line: block ends */
            start_line(c, stream_tell(s), &st);         /* forced line break */
            continue;
        }

        /* An absurdly long line (thousands of bytes without a place to wrap)
         * is cut here, so that Line.len always fits its 16 bits. */
        if (off - c->ls_off > MAX_LINE_BYTES) {
            if (c->x > 0) {
                finish_line(c, off);
                c->x = 0;
                c->brk.valid = false;
            }
            c->ls_off = off;
            c->ls_state = st;
        }

        if (p[0] == '{' && (n = markup_parse_tag(p, avail, &tag)) > 0 && tag.id != TAG_LBRACE) {
            if (markup_is_inline_tag(tag.id)) markup_apply(&st, &tag);
            c->only_spaces = false;
            stream_skip(s, n);
            continue;
        }
        if (p[0] == '{' && avail >= 2 && p[1] == '{') {
            cp = '{';
            n = 2;
        } else if (p[0] < 0x80) {
            cp = p[0];
            n = 1;
        } else {
            n = utf8_decode(p, p + avail, &cp);
        }

        adv = cfg->advance(cfg->user, b->base, st.style, cp);
        if (cp != ' ' && cp != '\r') c->only_spaces = false;

        if (cp == ' ') {
            if (c->x == 0) {                            /* never start a line with a space */
                stream_skip(s, 1);
                c->ls_off = stream_tell(s);
                c->ls_state = st;
                continue;
            }
            /* in a run of spaces, the line's width is the one before the first */
            if (!(c->brk.valid && c->brk.next_x == c->x)) c->brk.end_x = c->x;
            c->brk.valid = true;
            c->brk.end_off = off;
            c->brk.next_off = off + 1;
            c->brk.state = st;
            c->x += adv;                                /* a space may hang past the margin */
            c->brk.next_x = c->x;
            stream_skip(s, 1);
            continue;
        }

        /* (a character without width, such as the CR of a CRLF file, never wraps) */
        if (adv > 0 && c->x > 0 && c->x + adv > c->wrap_w) {
            if (c->brk.valid) {
                /* break at the last opportunity; the part of the word already
                 * measured moves down to the new line */
                int carried = c->x - c->brk.next_x;
                emit_text_line(c, c->brk.end_off, c->brk.end_x);
                c->ls_off = c->brk.next_off;
                c->ls_state = c->brk.state;
                c->x = carried;
                if (c->x > 0 && c->x + adv > c->wrap_w) {
                    /* the carried part fills the new line on its own */
                    emit_text_line(c, off, c->x);
                    c->ls_off = off;
                    c->ls_state = st;
                    c->x = 0;
                }
            } else {
                /* a word longer than the line: break it right here */
                emit_text_line(c, off, c->x);
                c->ls_off = off;
                c->ls_state = st;
                c->x = 0;
            }
            c->brk.valid = false;
        }

        c->x += adv;
        stream_skip(s, n);

        if (breaks_after(cp) && c->x > adv) {
            int next = stream_peek(s);
            if (next > ' ' && !no_break_before(s, next)) {
                c->brk.valid = true;
                c->brk.end_off = c->brk.next_off = off + (uint32_t)n;
                c->brk.end_x = c->brk.next_x = c->x;
                c->brk.state = st;
            }
        }
        if (c->out->truncated) break;
    }
    end_block(c);
}

/* Read the block tags that may open a block. */
static void read_block_tags(Ctx *c, BlockAttr *b)
{
    Stream *s = &c->s;

    memset(b, 0, sizeof(*b));
    b->base = BASE_BODY;
    b->align = 'l';

    for (;;) {
        Tag tag;
        int avail = stream_ensure(s, LOOKAHEAD);
        int n;

        if (avail < 2 || stream_ptr(s)[0] != '{') return;
        n = markup_parse_tag(stream_ptr(s), avail, &tag);
        if (n == 0 || !markup_is_block_tag(tag.id)) return;
        stream_skip(s, n);

        switch (tag.id) {
        case TAG_H1: b->base = BASE_H1; break;
        case TAG_H2: b->base = BASE_H2; break;
        case TAG_H3: b->base = BASE_H3; break;
        case TAG_CENTER: b->align = 'c'; break;
        case TAG_RIGHT: b->align = 'r'; break;
        case TAG_DIM: b->dim = true; break;
        case TAG_QUOTE: b->quote = MIN(tag.value, MAX_QUOTE); break;
        case TAG_INDENT: b->indent = MIN(tag.value, MAX_INDENT); break;
        case TAG_BUBBLE:
            b->box = true;
            b->side = tag.side;
            b->box_bg = tag.color;
            b->box_fg = tag.color2;
            break;
        case TAG_HR: b->special = LINE_RULE; break;
        case TAG_GAP: b->special = LINE_GAP; break;
        default: break;
        }
    }
}

/* Consume the rest of the current block (up to and including its last newline). */
static void skip_block(Stream *s)
{
    int prev = 0, ch;
    while ((ch = stream_peek(s)) >= 0) {
        if (ch == '\n' && prev == '\n') return;
        if (ch != '\r' && ch != ' ') prev = ch;
        stream_skip(s, 1);
    }
}

bool layout_build(Layout *out, const LayoutConfig *cfg, const char *path)
{
    return layout_build_range(out, cfg, path, 0, 0);
}

bool layout_build_range(Layout *out, const LayoutConfig *cfg, const char *path,
                        uint32_t start, uint32_t end)
{
    Ctx *c;
    BlockAttr blk;

    memset(out, 0, sizeof(*out));
    c = calloc(1, sizeof(*c));                  /* holds the 8 KB stream buffer: keep it off the stack */
    if (!c) return false;
    c->cfg = cfg;
    c->out = out;
    c->prev_kind = PK_NONE;
    c->prev_last = -1;
    if (!stream_open_range(&c->s, path, start, end)) {
        free(c);
        return false;
    }

    for (;;) {
        int ch;
        /* between blocks: empty lines, and lines of nothing but spaces */
        while ((ch = stream_peek(&c->s)) == '\n' || ch == '\r' || ch == ' ') stream_skip(&c->s, 1);
        if (ch < 0 || out->truncated) break;

        read_block_tags(c, &blk);
        if (blk.special) {
            emit_special(c, blk.special);
            skip_block(&c->s);
        } else {
            text_block(c, &blk);
        }
    }

    out->height = c->y;
    stream_close(&c->s);
    free(c);
    return true;
}

void layout_free(Layout *l)
{
    free(l->lines);
    memset(l, 0, sizeof(*l));
}

int layout_line_at_y(const Layout *l, uint32_t y)
{
    int lo = 0, hi = l->count - 1, best = 0;
    while (lo <= hi) {
        int mid = (lo + hi) / 2;
        if (l->lines[mid].y <= y) {
            best = mid;
            lo = mid + 1;
        } else {
            hi = mid - 1;
        }
    }
    return best;
}

int layout_line_at_offset(const Layout *l, uint32_t off)
{
    int lo = 0, hi = l->count - 1, best = 0;
    while (lo <= hi) {
        int mid = (lo + hi) / 2;
        if (l->lines[mid].off <= off) {
            best = mid;
            lo = mid + 1;
        } else {
            hi = mid - 1;
        }
    }
    return best;
}
