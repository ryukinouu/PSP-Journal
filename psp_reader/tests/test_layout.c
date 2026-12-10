/*
 * Unit tests for the markup tokenizer, the streaming layout engine, the
 * reader of catalogs and requests, the settings file, and the removing of
 * stories and catalogs.
 *
 * These run on the build machine (make -f desktop.mk test): the code under
 * test has no SDL or PSP dependency, and glyph widths come from a fake font
 * in which every character is 10 px wide (12 px in bold), so expected
 * positions can be worked out by hand.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "catalog.h"
#include "layout.h"
#include "library.h"
#include "markup.h"
#include "save.h"
#include "stream.h"
#include "ui.h"

#define TMP_NAME "layout_test.tmp"

static int checks, failures;
static char tmp_dir[480];       /* ends with a slash */
static char tmp_path[512];      /* tmp_dir + TMP_NAME */

#define CHECK(cond) \
    do { \
        checks++; \
        if (!(cond)) { \
            failures++; \
            printf("  FAIL %s:%d  %s\n", __FILE__, __LINE__, #cond); \
        } \
    } while (0)

#define CHECK_INT(actual, expected) \
    do { \
        long a_ = (long)(actual), e_ = (long)(expected); \
        checks++; \
        if (a_ != e_) { \
            failures++; \
            printf("  FAIL %s:%d  %s = %ld, expected %ld\n", __FILE__, __LINE__, #actual, a_, e_); \
        } \
    } while (0)

/* ---- fixture ------------------------------------------------------------- */

static int fake_advance(void *user, int base, uint8_t style, uint32_t cp)
{
    (void)user;
    (void)base;
    if (cp < 0x20) return 0;
    return (style & ST_BOLD) ? 12 : 10;
}

/* A 200 px column starting at x = 10: twenty characters to the line. */
static LayoutConfig config(void)
{
    LayoutConfig cfg;

    memset(&cfg, 0, sizeof(cfg));
    cfg.page_x = 10;
    cfg.page_w = 200;
    cfg.line_h[BASE_BODY] = 20;
    cfg.line_h[BASE_H1] = 30;
    cfg.line_h[BASE_H2] = 24;
    cfg.line_h[BASE_H3] = 20;
    cfg.para_gap = 8;
    cfg.quote_step = 14;
    cfg.indent_step = 18;
    cfg.box_pad_x = 9;
    cfg.box_pad_y = 4;
    cfg.box_gap = 5;
    cfg.advance = fake_advance;
    return cfg;
}

static void write_file(const char *data, size_t len)
{
    FILE *fp = fopen(tmp_path, "wb");

    if (!fp || fwrite(data, 1, len, fp) != len) {
        printf("cannot write %s\n", tmp_path);
        exit(2);
    }
    fclose(fp);
}

static Layout build(const char *text)
{
    LayoutConfig cfg = config();
    Layout l;

    write_file(text, strlen(text));
    if (!layout_build(&l, &cfg, tmp_path)) {
        printf("layout_build failed for %s\n", tmp_path);
        exit(2);
    }
    return l;
}

/* ---- markup -------------------------------------------------------------- */

static int parse(const char *s, Tag *tag)
{
    return markup_parse_tag((const uint8_t *)s, (int)strlen(s), tag);
}

static void test_markup(void)
{
    Tag t;
    InlineState st = {0, 0, 0};

    printf("markup\n");
    CHECK_INT(parse("{b}", &t), 3);
    CHECK(t.id == TAG_BOLD && t.on);
    CHECK_INT(parse("{/b}", &t), 4);
    CHECK(t.id == TAG_BOLD && !t.on);
    CHECK_INT(parse("{sm}tail", &t), 4);
    CHECK(t.id == TAG_SMALL);

    CHECK_INT(parse("{fg=FF0000}", &t), 11);
    CHECK(t.id == TAG_FG && t.on && t.color == PIX_HEX(0xFF0000));
    CHECK_INT(parse("{/fg}", &t), 5);
    CHECK(t.id == TAG_FG && !t.on);
    CHECK_INT(parse("{fg}", &t), 0);            /* needs a colour */
    CHECK_INT(parse("{fg=12345}", &t), 0);      /* five digits */
    CHECK_INT(parse("{fg=GG0000}", &t), 0);
    CHECK_INT(parse("{/fg=FF0000}", &t), 0);
    CHECK_INT(parse("{b=1}", &t), 0);

    CHECK_INT(parse("{h1}", &t), 4);
    CHECK(t.id == TAG_H1 && markup_is_block_tag(t.id) && !markup_is_inline_tag(t.id));
    CHECK_INT(parse("{hr}", &t), 4);
    CHECK(t.id == TAG_HR);
    CHECK_INT(parse("{quote}", &t), 7);
    CHECK(t.id == TAG_QUOTE && t.value == 1);
    CHECK_INT(parse("{quote=2}", &t), 9);
    CHECK(t.value == 2);
    CHECK_INT(parse("{indent=3}", &t), 10);
    CHECK(t.id == TAG_INDENT && t.value == 3);
    CHECK_INT(parse("{indent}", &t), 0);
    CHECK_INT(parse("{/h1}", &t), 0);           /* block tags do not close */

    CHECK_INT(parse("{bubble=R:112233:FFFFFF}", &t), 24);
    CHECK(t.id == TAG_BUBBLE && t.side == 'R');
    CHECK(t.color == PIX_HEX(0x112233) && t.color2 == PIX_HEX(0xFFFFFF));
    CHECK_INT(parse("{bubble=X:112233:FFFFFF}", &t), 0);
    CHECK_INT(parse("{bubble=R:112233}", &t), 0);

    CHECK_INT(parse("{{", &t), 2);
    CHECK(t.id == TAG_LBRACE);
    CHECK_INT(parse("{", &t), 0);
    CHECK_INT(parse("{b", &t), 0);              /* never closed */
    CHECK_INT(parse("{b }", &t), 0);
    CHECK_INT(parse("{unknown}", &t), 0);
    CHECK_INT(parse("{}", &t), 0);

    parse("{b}", &t);
    markup_apply(&st, &t);
    parse("{bg=00FF00}", &t);
    markup_apply(&st, &t);
    CHECK(st.style == (ST_BOLD | ST_BG) && st.bg == PIX_HEX(0x00FF00));
    parse("{/b}", &t);
    markup_apply(&st, &t);
    CHECK(st.style == ST_BG);
}

/* ---- layout -------------------------------------------------------------- */

static void test_wrapping(void)
{
    Layout l;

    printf("wrapping\n");
    l = build("aaaa bbbb cccc dddd eeee\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].off, 0);
        CHECK_INT(l.lines[0].len, 19);          /* the space at the break is not part of either line */
        CHECK_INT(l.lines[0].w, 190);
        CHECK_INT(l.lines[0].x, 10);
        CHECK_INT(l.lines[0].y, 0);
        CHECK_INT(l.lines[0].h, 20);
        CHECK_INT(l.lines[1].off, 20);
        CHECK_INT(l.lines[1].len, 4);
        CHECK_INT(l.lines[1].w, 40);
        CHECK_INT(l.lines[1].y, 20);
    }
    CHECK_INT(l.height, 40);
    layout_free(&l);

    /* exactly full line: the space hangs past the margin */
    l = build("aaaaaaaaaaaaaaaaaaaa bbbb\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].len, 20);
        CHECK_INT(l.lines[0].w, 200);
        CHECK_INT(l.lines[1].off, 21);
    }
    layout_free(&l);

    /* a word longer than the line is split where it runs out of room */
    l = build("xxxxxxxxxxxxxxxxxxxxxxxxx\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].len, 20);
        CHECK_INT(l.lines[1].off, 20);
        CHECK_INT(l.lines[1].w, 50);
    }
    layout_free(&l);

    /* hyphens are break opportunities, and stay on the upper line */
    l = build("aaaaaaaa-bbbbbbbb-cccccccc\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].len, 18);
        CHECK_INT(l.lines[0].w, 180);
        CHECK_INT(l.lines[1].off, 18);
        CHECK_INT(l.lines[1].w, 80);
    }
    layout_free(&l);

    /* no newline at the end of the file */
    l = build("end");
    CHECK_INT(l.count, 1);
    if (l.count == 1) CHECK_INT(l.lines[0].len, 3);
    layout_free(&l);

    l = build("");
    CHECK_INT(l.count, 0);
    CHECK_INT(l.height, 0);
    layout_free(&l);
}

static void test_blocks(void)
{
    Layout l;

    printf("blocks\n");
    /* blank line = new paragraph; single newline = forced break */
    l = build("one\ntwo\n\nthree\n");
    CHECK_INT(l.count, 3);
    if (l.count == 3) {
        CHECK_INT(l.lines[0].y, 0);
        CHECK_INT(l.lines[1].y, 20);
        CHECK_INT(l.lines[1].off, 4);
        CHECK_INT(l.lines[2].y, 48);            /* 40 + paragraph gap */
        CHECK_INT(l.lines[2].off, 9);
    }
    layout_free(&l);

    /* Windows line endings */
    l = build("one\r\n\r\ntwo\r\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].w, 30);
        CHECK_INT(l.lines[1].w, 30);
        CHECK_INT(l.lines[1].y, 28);
    }
    layout_free(&l);

    /* headings: own line height, centred, extra space after a title */
    l = build("{h1}{center}Title\n\ntext\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].base, BASE_H1);
        CHECK_INT(l.lines[0].h, 30);
        CHECK_INT(l.lines[0].off, 12);          /* block tags are not part of the line */
        CHECK_INT(l.lines[0].x, 10 + (200 - 50) / 2);
        CHECK_INT(l.lines[1].y, 30 + 16);
    }
    layout_free(&l);

    l = build("{right}abc\n\n{indent=2}abc\n\n{dim}abc\n");
    CHECK_INT(l.count, 3);
    if (l.count == 3) {
        CHECK_INT(l.lines[0].x, 10 + 200 - 30);
        CHECK_INT(l.lines[1].x, 10 + 2 * 18);
        CHECK(l.lines[2].flags & LF_DIM);
    }
    layout_free(&l);

    /* rules and gaps are lines of their own */
    l = build("one\n\n{hr}\n\ntwo\n\n{gap}\n\nthree\n");
    CHECK_INT(l.count, 5);
    if (l.count == 5) {
        CHECK_INT(l.lines[1].kind, LINE_RULE);
        CHECK_INT(l.lines[1].y, 28);
        CHECK_INT(l.lines[1].h, 10);
        CHECK_INT(l.lines[2].kind, LINE_TEXT);
        CHECK_INT(l.lines[2].y, 46);
        CHECK_INT(l.lines[3].kind, LINE_GAP);
        CHECK_INT(l.lines[3].y, 66);
        CHECK_INT(l.lines[4].y, 89);
    }
    CHECK_INT(l.height, 109);
    layout_free(&l);
}

static void test_inline(void)
{
    Layout l;

    printf("inline formatting\n");
    /* bold is wider, and still in effect when the paragraph wraps */
    l = build("{b}aaaa bbbb cccc dddd eeee{/b} ffff\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].off, 0);
        CHECK_INT(l.lines[0].len, 17);
        CHECK_INT(l.lines[0].w, 168);
        CHECK_INT(l.lines[0].style, 0);
        CHECK_INT(l.lines[1].off, 18);
        CHECK_INT(l.lines[1].style, ST_BOLD);
        CHECK_INT(l.lines[1].w, 158);
    }
    layout_free(&l);

    /* colours are carried in the line record too */
    l = build("{fg=FF0000}aaaaaaaaa aaaaaaaaa aaaaaaaaa\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK(l.lines[1].style & ST_FG);
        CHECK(l.lines[1].fg == PIX_HEX(0xFF0000));
    }
    layout_free(&l);

    /* formatting does not leak into the next paragraph */
    l = build("{i}open\n\nnext\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) CHECK_INT(l.lines[1].style, 0);
    layout_free(&l);

    /* "{{" is one brace; unknown tags are plain text */
    l = build("a{{b}\n\n{foo}\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].w, 40);
        CHECK_INT(l.lines[0].len, 5);
        CHECK_INT(l.lines[1].w, 50);
    }
    layout_free(&l);

    /* two bytes, one character */
    l = build("caf\xC3\xA9\n");
    CHECK_INT(l.count, 1);
    if (l.count == 1) {
        CHECK_INT(l.lines[0].w, 40);
        CHECK_INT(l.lines[0].len, 5);
    }
    layout_free(&l);
}

static void test_boxes(void)
{
    Layout l;

    printf("bubbles, boxes and quotes\n");
    /* a bubble hugs its text and sits on its side of the page */
    l = build("{bubble=R:112233:FFFFFF}hello there\n");
    CHECK_INT(l.count, 1);
    if (l.count == 1) {
        const Line *ln = &l.lines[0];
        CHECK(ln->flags == (LF_BOX | LF_BOX_FIRST | LF_BOX_LAST));
        CHECK_INT(ln->y, 4);
        CHECK_INT(ln->w, 110);
        CHECK_INT(ln->box_w, 128);
        CHECK_INT(ln->box_x, 10 + 200 - 128);
        CHECK_INT(ln->x, ln->box_x + 9);
        CHECK(ln->box_bg == PIX_HEX(0x112233) && ln->box_fg == PIX_HEX(0xFFFFFF));
    }
    CHECK_INT(l.height, 28);
    layout_free(&l);

    /* bubbles wrap before they span the page */
    l = build("{bubble=L:112233:FFFFFF}aaaa bbbb cccc dddd\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].w, 140);           /* 142 px available */
        CHECK(l.lines[0].flags & LF_BOX_FIRST);
        CHECK(!(l.lines[0].flags & LF_BOX_LAST));
        CHECK(l.lines[1].flags & LF_BOX_LAST);
        CHECK_INT(l.lines[1].box_x, 10);
        CHECK_INT(l.lines[1].box_w, 158);
    }
    layout_free(&l);

    /* consecutive bubbles sit closer together than paragraphs */
    l = build("{bubble=L:111111:FFFFFF}hi\n\n{bubble=L:111111:FFFFFF}yo\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[1].y, 28 + 5 + 4);
        CHECK(l.lines[1].flags & LF_BOX_FIRST);
    }
    layout_free(&l);

    /* same-coloured full-width boxes merge into one */
    l = build("{bubble=F:EEEEEE:000000}one\n\n{bubble=F:EEEEEE:000000}two\n\n{bubble=F:CCCCCC:000000}three\n");
    CHECK_INT(l.count, 3);
    if (l.count == 3) {
        CHECK(l.lines[0].flags == (LF_BOX | LF_BOX_FULL | LF_BOX_FIRST));
        CHECK(l.lines[1].flags == (LF_BOX | LF_BOX_FULL | LF_BOX_LAST));
        CHECK_INT(l.lines[1].y, 36);
        CHECK_INT(l.lines[1].pre, 12);          /* the fill runs through the gap */
        CHECK_INT(l.lines[1].box_w, 200);
        CHECK(l.lines[2].flags == (LF_BOX | LF_BOX_FULL | LF_BOX_FIRST | LF_BOX_LAST));
        CHECK_INT(l.lines[2].pre, 0);
    }
    layout_free(&l);

    /* quote bars continue from one quoted paragraph to the next */
    l = build("{quote}aaa\n\n{quote}bbb\n\nccc\n\n{quote=2}ddd\n");
    CHECK_INT(l.count, 4);
    if (l.count == 4) {
        CHECK_INT(l.lines[0].x, 24);
        CHECK_INT(l.lines[0].quote, 0x01);
        CHECK_INT(l.lines[1].quote, 0x11);
        CHECK_INT(l.lines[1].pre, 8);
        CHECK_INT(l.lines[2].quote, 0);
        CHECK_INT(l.lines[3].quote, 0x02);      /* nothing above to join */
        CHECK_INT(l.lines[3].x, 38);
    }
    layout_free(&l);
}

static void test_lookup(void)
{
    Layout l;

    printf("lookup\n");
    l = build("one\n\ntwo\n\nthree\n");
    CHECK_INT(l.count, 3);
    if (l.count == 3) {
        CHECK_INT(layout_line_at_y(&l, 0), 0);
        CHECK_INT(layout_line_at_y(&l, 27), 0);
        CHECK_INT(layout_line_at_y(&l, 28), 1);
        CHECK_INT(layout_line_at_y(&l, 9999), 2);
        CHECK_INT(layout_line_at_offset(&l, 0), 0);
        CHECK_INT(layout_line_at_offset(&l, 5), 1);
        CHECK_INT(layout_line_at_offset(&l, 7), 1);
        CHECK_INT(layout_line_at_offset(&l, 12), 2);
    }
    layout_free(&l);
}

/*
 * What a hand-edited or damaged file can contain.  Each of these cases went
 * wrong at some point.
 */
static void test_untidy_input(void)
{
    enum { RUN = 70000 };                       /* more than Line.len (16 bits) can say */
    Layout l;
    char *big = malloc(RUN + 16);

    printf("untidy input\n");
    if (!big) exit(2);

    /* a line of nothing but spaces separates blocks, like an empty one */
    l = build("one\n \n{hr}\n\ntwo\n");
    CHECK_INT(l.count, 3);
    if (l.count == 3) {
        CHECK_INT(l.lines[1].kind, LINE_RULE);
        CHECK_INT(l.lines[1].y, 28);
        CHECK_INT(l.lines[2].off, 12);
        CHECK_INT(l.lines[2].y, 46);
    }
    layout_free(&l);

    l = build("{hr}\n \n{h1}Title\n\nbody\n");
    CHECK_INT(l.count, 3);
    if (l.count == 3) {
        CHECK_INT(l.lines[1].base, BASE_H1);
        CHECK_INT(l.lines[1].len, 5);
        CHECK_INT(l.lines[2].off, 18);
    }
    layout_free(&l);

    l = build("one\n  \n{bubble=L:E5E5EA:000000}hi\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK(l.lines[1].flags & LF_BOX);
        CHECK_INT(l.lines[1].len, 2);
    }
    layout_free(&l);

    /* the same in a file with Windows line ends */
    l = build("one\r\n \r\ntwo\r\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[1].off, 8);
        CHECK_INT(l.lines[1].y, 28);
    }
    layout_free(&l);

    /* the CR that follows a space hanging past the margin does not wrap */
    l = build("aaaaaaaaaaaaaaaaaaaa \r\nbbbb\r\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].w, 200);
        CHECK_INT(l.lines[1].off, 23);
        CHECK_INT(l.lines[1].w, 40);
    }
    layout_free(&l);

    /* trailing spaces never count towards a line's width, whatever tags or
     * further spaces stand between them and the end of the line */
    l = build("{center}aaaaaaaaaaaaaaaaaaa {i} bbbb\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].w, 190);
        CHECK_INT(l.lines[0].x, 15);
        CHECK_INT(l.lines[1].off, 32);
        CHECK_INT(l.lines[1].x, 90);
        CHECK(l.lines[1].style & ST_ITALIC);
    }
    layout_free(&l);

    l = build("{right}aaaaaaaaaaaaaaa      bbbbbbbb\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].w, 150);
        CHECK_INT(l.lines[0].x, 60);
        CHECK_INT(l.lines[1].off, 28);
        CHECK_INT(l.lines[1].x, 130);
    }
    layout_free(&l);

    l = build("{i}word {/i}\n");
    CHECK_INT(l.count, 1);
    if (l.count == 1) CHECK_INT(l.lines[0].w, 40);
    layout_free(&l);

    /* a dash may end a line ... */
    l = build("aaaaaaaaaaaaaa bbbb-cc\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].len, 20);
        CHECK_INT(l.lines[1].off, 20);
    }
    layout_free(&l);

    /* ... but not if that strands the closing quote of speech that was cut off */
    l = build("aaaaaaaaaaaaaa bbbb-\" cc\n");
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].len, 14);
        CHECK_INT(l.lines[1].off, 15);
        CHECK_INT(l.lines[1].w, 90);
    }
    layout_free(&l);

    l = build("aaaaaaaaaaaaaa bbbb\xE2\x80\x94\xE2\x80\x9D cc\n");     /* em dash, closing double quote */
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].len, 14);
        CHECK_INT(l.lines[1].off, 15);
        CHECK_INT(l.lines[1].len, 13);
        CHECK_INT(l.lines[1].w, 90);
    }
    layout_free(&l);

    /* no line is longer than Line.len can say: an endless run of spaces ... */
    big[0] = 'a';
    memset(big + 1, ' ', RUN);
    memcpy(big + 1 + RUN, "b\n", 3);
    l = build(big);
    CHECK_INT(l.count, 2);
    if (l.count == 2) {
        CHECK_INT(l.lines[0].w, 10);
        CHECK(l.lines[0].len <= 4040);
        CHECK_INT(l.lines[1].off, RUN + 1);
        CHECK_INT(l.lines[1].len, 1);
    }
    layout_free(&l);

    /* ... and an endless run of tags */
    for (int i = 0; i < RUN / 7; i++) memcpy(big + i * 7, "{b}{/b}", 7);
    memcpy(big + RUN, "x\n", 3);
    l = build(big);
    CHECK_INT(l.count, 1);
    if (l.count == 1) {
        CHECK_INT(l.lines[0].w, 10);
        CHECK(l.lines[0].len <= 4040);
        CHECK_INT(l.lines[0].off + l.lines[0].len, RUN + 1);
    }
    layout_free(&l);

    free(big);
}

/*
 * A file many times larger than the stream buffer: every byte of text must
 * land in exactly one line, whatever buffer boundary it happened to cross.
 */
static void test_large_file(void)
{
    enum { WORDS = 40000 };
    char *text = malloc(WORDS * 16 + 64), *seen;
    size_t len = 0, total = 0;
    LayoutConfig cfg = config();
    Layout l;
    bool ordered = true, fits = true;

    printf("large file\n");
    if (!text) exit(2);
    for (int i = 0; i < WORDS; i++) {
        /* words of 1-9 letters, a multi-byte character now and then,
         * a paragraph break every 97 words */
        int n = 1 + (i * 7 + i / 3) % 9;
        for (int k = 0; k < n; k++) text[len++] = (char)('a' + (i + k) % 26);
        if (i % 11 == 0) {
            text[len++] = (char)0xE2;
            text[len++] = (char)0x80;
            text[len++] = (char)0x94;
        }
        if (i % 97 == 96) {
            text[len++] = '\n';
            text[len++] = '\n';
        } else {
            text[len++] = ' ';
        }
    }
    write_file(text, len);
    CHECK(len > 10 * STREAM_BUF_SIZE);

    CHECK(layout_build(&l, &cfg, tmp_path));
    CHECK(!l.truncated);
    CHECK(l.count > 1000);

    seen = calloc(1, len + 1);
    if (!seen) exit(2);
    for (int i = 0; i < l.count; i++) {
        const Line *ln = &l.lines[i];
        if (i > 0 && ln->off < l.lines[i - 1].off + l.lines[i - 1].len) ordered = false;
        if (i > 0 && ln->y < l.lines[i - 1].y + l.lines[i - 1].h) ordered = false;
        if (ln->w > cfg.page_w || ln->off + ln->len > len) fits = false;
        else memset(seen + ln->off, 1, ln->len);
        total += ln->len;
    }
    CHECK(ordered);
    CHECK(fits);
    /* everything that is not a space or a newline is on some line, once */
    {
        size_t missing = 0, extra = 0, expected = 0;
        for (size_t i = 0; i < len; i++) {
            bool blank = text[i] == ' ' || text[i] == '\n';
            if (!blank) expected++;
            if (!blank && !seen[i]) missing++;
            if (blank && seen[i] && text[i] == '\n') extra++;
        }
        CHECK_INT(missing, 0);
        CHECK_INT(extra, 0);
        CHECK(total >= expected);
    }
    free(seen);
    free(text);
    layout_free(&l);
}

/* The random-access window must return the same bytes the file holds. */
static void test_window(void)
{
    enum { SIZE = 200000 };
    uint8_t *data = malloc(SIZE);
    Window w;
    bool same = true;

    printf("window\n");
    if (!data) exit(2);
    for (int i = 0; i < SIZE; i++) data[i] = (uint8_t)((i * 31 + i / 251) & 0xFF);
    write_file((const char *)data, SIZE);

    CHECK(window_open(&w, tmp_path));
    CHECK_INT(w.file_size, SIZE);
    for (int i = 0; i < 400 && same; i++) {
        uint32_t off = (uint32_t)((i * 7919u) % (SIZE - 500));
        const uint8_t *p = window_get(&w, off, 500);
        if (!p || memcmp(p, data + off, 500) != 0) same = false;
    }
    CHECK(same);
    CHECK(window_get(&w, SIZE - 10, 10) != NULL);
    CHECK(window_get(&w, SIZE - 10, 11) == NULL);       /* past the end */
    CHECK(window_get(&w, 0, WINDOW_SIZE + 1) == NULL);  /* larger than the window */
    window_close(&w);
    free(data);
}

/* ---- a part of a file as a document --------------------------------------- */

static void test_ranges(void)
{
    static const char small[] = "aaa bbb\n\nccc ddd\n\neee fff\n";
    enum { PARAS = 600 };
    char *text = malloc(PARAS * 80), line[32];
    uint32_t *starts = malloc((PARAS + 1) * sizeof(uint32_t));
    Stream *s = malloc(sizeof(*s));
    LayoutConfig cfg = config();
    Layout part, alone;
    size_t len = 0;
    uint32_t from, to;
    bool same = true;

    printf("ranges\n");
    if (!text || !starts || !s) exit(2);

    /* a stream over bytes 9-17 sees one line, and still counts from the file's start */
    write_file(small, strlen(small));
    CHECK(stream_open_range(s, tmp_path, 9, 17));
    CHECK_INT(stream_tell(s), 9);
    CHECK(stream_read_line(s, line, sizeof(line)) && strcmp(line, "ccc ddd") == 0);
    CHECK_INT(stream_tell(s), 17);
    CHECK(!stream_read_line(s, line, sizeof(line)));
    stream_close(s);
    /* end = 0: up to the end of the file */
    CHECK(stream_open_range(s, tmp_path, 18, 0));
    CHECK(stream_read_line(s, line, sizeof(line)) && strcmp(line, "eee fff") == 0);
    CHECK(!stream_read_line(s, line, sizeof(line)));
    stream_close(s);
    /* an empty range, and one that lies past the end of the file */
    CHECK(stream_open_range(s, tmp_path, 9, 9));
    CHECK(!stream_read_line(s, line, sizeof(line)));
    stream_close(s);
    CHECK(stream_open_range(s, tmp_path, 500, 600));
    CHECK(!stream_read_line(s, line, sizeof(line)));
    stream_close(s);

    CHECK(layout_build_range(&part, &cfg, tmp_path, 9, 17));
    CHECK_INT(part.count, 1);
    if (part.count == 1) {
        CHECK_INT(part.lines[0].off, 9);
        CHECK_INT(part.lines[0].len, 7);
        CHECK_INT(part.lines[0].y, 0);
    }
    layout_free(&part);

    /* a range several buffers long, in the middle of a file, is laid out
     * exactly like a file that holds nothing else */
    for (int i = 0; i < PARAS; i++) {
        starts[i] = (uint32_t)len;
        len += (size_t)sprintf(text + len, "paragraph %d of the long file has some words in it to wrap\n\n", i);
    }
    starts[PARAS] = (uint32_t)len;
    from = starts[150];
    to = starts[450];
    CHECK(from > STREAM_BUF_SIZE && to - from > 2 * STREAM_BUF_SIZE);
    write_file(text, len);
    CHECK(layout_build_range(&part, &cfg, tmp_path, from, to));
    write_file(text + from, to - from);
    CHECK(layout_build(&alone, &cfg, tmp_path));
    CHECK(part.count > 600);
    CHECK_INT(part.count, alone.count);
    CHECK_INT(part.height, alone.height);
    for (int i = 0; i < part.count && i < alone.count && same; i++) {
        const Line *p = &part.lines[i], *q = &alone.lines[i];
        if (p->off != q->off + from || p->len != q->len || p->y != q->y || p->w != q->w) same = false;
    }
    CHECK(same);
    layout_free(&part);
    layout_free(&alone);
    free(starts);
    free(text);
    free(s);
}

static void test_lines(void)
{
    static const char text[] = "\xEF\xBB\xBFone\r\ntwo\n\nabc\xC3\xA9 and more than fits\nlast";
    char line[5], wide[64];
    Stream *s = malloc(sizeof(*s));

    printf("lines\n");
    if (!s) exit(2);
    write_file(text, strlen(text));
    CHECK(stream_open(s, tmp_path));
    CHECK(stream_read_line(s, wide, sizeof(wide)) && strcmp(wide, "one") == 0);     /* no BOM, no CR */
    CHECK(stream_read_line(s, wide, sizeof(wide)) && strcmp(wide, "two") == 0);
    CHECK(stream_read_line(s, wide, sizeof(wide)) && wide[0] == '\0');
    /* a line longer than the buffer is cut between characters, and read to its end */
    CHECK(stream_read_line(s, line, sizeof(line)) && strcmp(line, "abc") == 0);
    CHECK(stream_read_line(s, wide, sizeof(wide)) && strcmp(wide, "last") == 0);    /* no newline after it */
    CHECK(!stream_read_line(s, wide, sizeof(wide)));
    stream_close(s);
    free(s);
}

/* ---- catalogs and requests ------------------------------------------------ */

/* Does the file have these bytes at this offset? */
static bool file_has(const char *path, uint32_t off, const char *expected)
{
    char buf[64];
    size_t n = strlen(expected);
    FILE *fp = fopen(path, "rb");
    bool same = false;

    if (!fp) return false;
    if (n <= sizeof(buf) && fseek(fp, (long)off, SEEK_SET) == 0 && fread(buf, 1, n, fp) == n)
        same = memcmp(buf, expected, n) == 0;
    fclose(fp);
    return same;
}

static uint32_t file_size(const char *path)
{
    FILE *fp = fopen(path, "rb");
    long size = -1;

    if (fp) {
        if (fseek(fp, 0, SEEK_END) == 0) size = ftell(fp);
        fclose(fp);
    }
    return size < 0 ? 0 : (uint32_t)size;
}

static void test_catalog(void)
{
    static const char text[] =
        "format: 1\n"
        "name: Test Shelf\n"
        "updated: 2026-12-03\n"
        "works: 3\n"
        "total: 40\n"
        "\n"
        "{work=101}\n"
        "title: First\n"
        "author: A. Writer\n"
        "fandom: Some Fandom\n"
        "words: 1200\n"
        "chapters: 2/5\n"
        "kudos: 7\n"
        "\n"
        "{h1}First\n"
        "\n"
        "{{work=5} is text, not a work.\n"
        "\n"
        "{work=102}\r\n"                    /* as a Windows editor would save it */
        "title: Second: the sequel\r\n"
        "a line that is not a field\r\n"
        "\r\n"
        "{h1}Second\r\n"
        "\r\n"
        "{work=103}\n";
    LayoutConfig cfg = config();
    CatalogList list;
    Catalog cat;
    Layout l;
    uint32_t size;

    printf("catalog\n");
    write_file(text, strlen(text));
    CHECK(catalog_open(&cat, tmp_dir, TMP_NAME));
    CHECK(strcmp(cat.name, "Test Shelf") == 0);
    CHECK_INT(cat.count, 3);
    if (cat.count == 3) {
        const CatalogWork *w = cat.works;
        bool inside = true;

        CHECK_INT(w[0].id, 101);
        CHECK(strcmp(w[0].title, "First") == 0);
        CHECK(strcmp(w[0].author, "A. Writer") == 0);
        CHECK(strcmp(w[0].fandom, "Some Fandom") == 0);
        CHECK(strcmp(w[0].chapters, "2/5") == 0);
        CHECK_INT(w[0].words, 1200);
        CHECK_INT(w[0].kudos, 7);
        /* a page runs from the line after the details to the next work */
        CHECK(file_has(tmp_path, w[0].page_start, "{h1}First\n"));
        CHECK(file_has(tmp_path, w[0].page_end, "{work=102}"));
        CHECK(layout_build_range(&l, &cfg, tmp_path, w[0].page_start, w[0].page_end));
        CHECK(l.count >= 2);
        for (int i = 0; i < l.count; i++) {
            if (l.lines[i].off < w[0].page_start || l.lines[i].off + l.lines[i].len > w[0].page_end)
                inside = false;
        }
        CHECK(inside);
        layout_free(&l);

        CHECK_INT(w[1].id, 102);
        CHECK(strcmp(w[1].title, "Second: the sequel") == 0);
        CHECK(w[1].author[0] == '\0' && w[1].chapters[0] == '\0' && w[1].words == 0);
        CHECK(file_has(tmp_path, w[1].page_start, "{h1}Second\r\n"));
        CHECK(file_has(tmp_path, w[1].page_end, "{work=103}"));

        /* a work with nothing after its first line still has a name, and an empty page */
        CHECK_INT(w[2].id, 103);
        CHECK(strcmp(w[2].title, "Work 103") == 0);
        CHECK_INT(w[2].page_start, strlen(text));
        CHECK_INT(w[2].page_end, strlen(text));
        CHECK(layout_build_range(&l, &cfg, tmp_path, w[2].page_start, w[2].page_end));
        CHECK_INT(l.count, 0);
        layout_free(&l);
    }
    catalog_close(&cat);
    CHECK(!catalog_open(&cat, tmp_dir, "no_such_catalog.txt"));
    catalog_close(&cat);

    /* the sample catalogs: written by the downloader from its test fixtures
     * (tools/make_sample_catalogs.py), so this is the two halves meeting */
    CHECK(catalog_open(&cat, "tests/sample_catalog/", "Works_in_Lighthouses.txt"));
    CHECK(strcmp(cat.name, "Works in Lighthouses") == 0);
    CHECK_INT(cat.count, 5);
    size = file_size(cat.path);
    for (int i = 0; i < cat.count; i++) {
        const CatalogWork *w = &cat.works[i];

        CHECK_INT(w->id, 4000000001u + (uint32_t)i);
        CHECK(w->title[0] && w->author[0] && w->fandom[0] && w->chapters[0] && w->words > 0);
        CHECK(file_has(cat.path, w->page_start, "{h1}{center}"));
        if (i + 1 < cat.count)
            CHECK(file_has(cat.path, w->page_end, "{work="));
        else
            CHECK_INT(w->page_end, size);
        CHECK(layout_build_range(&l, &cfg, cat.path, w->page_start, w->page_end));
        CHECK(l.count > 8);
        layout_free(&l);
    }
    if (cat.count == 5) {
        CHECK(strcmp(cat.works[0].title, "The Keeper of Harrow Point") == 0);
        CHECK(strcmp(cat.works[1].chapters, "7/?") == 0);
        CHECK_INT(cat.works[1].words, 23410);
        CHECK_INT(cat.works[1].kudos, 1304);
        CHECK_INT(cat.works[2].kudos, 0);
    }
    catalog_close(&cat);

    /* the list of catalogs is read from their first lines, and sorted by name */
    catalog_list_scan(&list, "tests/sample_catalog/");
    CHECK_INT(list.count, 2);
    if (list.count == 2) {
        CHECK(strcmp(list.items[0].name, "Bookmarks by harrow_reader") == 0);
        CHECK(strcmp(list.items[0].file, "Bookmarks_by_harrow_reader.txt") == 0);
        CHECK_INT(list.items[0].works, 2);
        CHECK_INT(list.items[0].total, 2);
        CHECK(strcmp(list.items[1].name, "Works in Lighthouses") == 0);
        CHECK(strcmp(list.items[1].updated, "2026-12-03") == 0);
        CHECK_INT(list.items[1].works, 5);
        CHECK_INT(list.items[1].total, 47);
    }
    catalog_list_free(&list);
    catalog_list_scan(&list, "tests/no_such_folder/");
    CHECK_INT(list.count, 0);
    catalog_list_free(&list);
}

static void test_requests(void)
{
    static const char text[] =
        "\xEF\xBB\xBF" "4000000002\tSalt and Signal Fires\r\n"
        "17\n"
        "\n"
        "not a number\n"
        "17\tthe same work again\n"
        "0\tnot a work\n"
        "99999999999\ttoo large to be one\n";
    static const char saved[] = "4000000002\tSalt and Signal Fires\n5\tFive\n";
    char missing[600];
    Requests rq, again;
    int added = 0;

    printf("requests\n");
    write_file(text, strlen(text));
    requests_load(&rq, tmp_path);
    CHECK_INT(rq.count, 2);
    if (rq.count == 2) {
        CHECK_INT(rq.items[0].id, 4000000002u);
        CHECK(strcmp(rq.items[0].title, "Salt and Signal Fires") == 0);
        CHECK_INT(rq.items[1].id, 17);
        CHECK(rq.items[1].title[0] == '\0');
    }
    CHECK_INT(requests_find(&rq, 17), 1);
    CHECK_INT(requests_find(&rq, 5), -1);

    /* asking adds to the end, asking again takes it back; the file is what the downloader reads */
    CHECK_INT(requests_toggle(&rq, 5, "Five"), 1);
    CHECK_INT(requests_toggle(&rq, 17, ""), -1);
    CHECK_INT(rq.count, 2);
    CHECK(requests_save(&rq));
    CHECK_INT(file_size(tmp_path), strlen(saved));
    CHECK(file_has(tmp_path, 0, saved));
    requests_load(&again, tmp_path);
    CHECK_INT(again.count, 2);
    CHECK(again.count == 2 && again.items[1].id == 5 && strcmp(again.items[1].title, "Five") == 0);
    requests_free(&again);

    /* the list has a limit; a full one still lets go of a work */
    for (uint32_t id = 1000; rq.count < REQUESTS_MAX && id < 5000; id++)
        added += requests_toggle(&rq, id, "filler");
    CHECK_INT(rq.count, REQUESTS_MAX);
    CHECK_INT(added, REQUESTS_MAX - 2);
    CHECK_INT(requests_toggle(&rq, 7, "one too many"), 0);
    CHECK_INT(requests_toggle(&rq, 5, ""), -1);
    CHECK_INT(requests_toggle(&rq, 7, "there is room now"), 1);
    requests_free(&rq);

    /* no file yet: nothing is asked for, and the first request is kept */
    snprintf(missing, sizeof(missing), "%sno_such_requests.txt", tmp_dir);
    requests_load(&rq, missing);
    CHECK_INT(rq.count, 0);
    CHECK_INT(requests_toggle(&rq, 12, "Twelve"), 1);
    CHECK_INT(requests_find(&rq, 12), 0);
    requests_free(&rq);
}

/* Write a settings.dat of 104 bytes, putting its checksum in. */
static void write_settings_raw(const char *path, uint8_t *raw)
{
    uint32_t sum = 2166136261u;
    FILE *fp;

    for (int i = 0; i < 100; i++) sum = (sum ^ raw[i]) * 16777619u;     /* FNV-1a */
    for (int i = 0; i < 4; i++) raw[100 + i] = (uint8_t)(sum >> (8 * i));
    fp = fopen(path, "wb");
    if (!fp || fwrite(raw, 1, 104, fp) != 104) {
        printf("cannot write %s\n", path);
        exit(2);
    }
    fclose(fp);
}

/* settings.dat with one byte changed (6 is the theme, 8 the font), checksum and all. */
static void write_settings_byte(const char *path, int offset, int value)
{
    uint8_t raw[104];
    FILE *fp = fopen(path, "rb");

    if (!fp || fread(raw, 1, sizeof(raw), fp) != sizeof(raw)) {
        printf("cannot read %s\n", path);
        exit(2);
    }
    fclose(fp);
    raw[offset] = (uint8_t)value;
    write_settings_raw(path, raw);
}

static void test_settings(void)
{
    char path[600];
    Settings s, back;

    printf("settings\n");
    /* the numbers are in people's settings.dat: they must keep their meaning */
    CHECK_INT(THEME_DARK, 0);
    CHECK_INT(THEME_LIGHT, 1);
    CHECK_INT(THEME_PINK, 2);
    CHECK_INT(THEME_SEPIA, 3);
    CHECK_INT(THEME_FOREST, 4);
    CHECK_INT(THEME_DUSK, 5);
    CHECK_INT(THEME_NIGHT, 6);
    CHECK_INT(THEME_CONTRAST, 7);
    CHECK_INT(THEME_COUNT, 8);
    CHECK_INT(FAMILY_SERIF, 0);
    CHECK_INT(FAMILY_SANS, 1);
    CHECK_INT(FAMILY_CLASSIC, 2);
    CHECK_INT(FAMILY_SLAB, 3);
    CHECK_INT(FAMILY_ROUNDED, 4);
    CHECK_INT(FAMILY_DYSLEXIC, 5);
    CHECK_INT(FAMILY_COUNT, 6);

    snprintf(path, sizeof(path), "%ssettings.dat", tmp_dir);
    remove(path);
    settings_load(&back, tmp_dir);
    CHECK_INT(back.theme, THEME_DARK);          /* no file: the defaults */
    CHECK_INT(back.text_size, 1);
    CHECK_INT(back.family, FAMILY_SERIF);

    /* a settings.dat as the builds before this one wrote it: pink, extra
     * large, sans, and the story read last */
    {
        uint8_t raw[104] = {'A', 'O', '3', 'C', 1, 0, 2, 3, 1};
        memcpy(raw + 20, "Bellflower", 10);
        write_settings_raw(path, raw);
        settings_load(&back, tmp_dir);
        CHECK_INT(back.theme, THEME_PINK);
        CHECK_INT(back.text_size, 3);
        CHECK_INT(back.family, FAMILY_SANS);
        CHECK(strcmp(back.last_story, "Bellflower") == 0);
    }

    for (int id = 0; id < THEME_COUNT; id++) {
        settings_defaults(&s);
        s.theme = id;
        s.text_size = 2;
        s.family = 1;
        snprintf(s.last_story, sizeof(s.last_story), "Sample_Story");
        CHECK(settings_save(&s, tmp_dir));
        settings_load(&back, tmp_dir);
        CHECK_INT(back.theme, id);
        CHECK_INT(back.text_size, 2);
        CHECK_INT(back.family, 1);
        CHECK(strcmp(back.last_story, "Sample_Story") == 0);
    }
    for (int family = 0; family < FAMILY_COUNT; family++) {
        settings_defaults(&s);
        s.theme = THEME_NIGHT;
        s.family = family;
        CHECK(settings_save(&s, tmp_dir));
        settings_load(&back, tmp_dir);
        CHECK_INT(back.family, family);
        CHECK_INT(back.theme, THEME_NIGHT);
    }

    /* a theme from a later build than this one reads as light, as every number
     * but 0 did when there were two themes; the rest of the file is still used */
    write_settings_byte(path, 6, THEME_COUNT);
    settings_load(&back, tmp_dir);
    CHECK_INT(back.theme, THEME_LIGHT);
    CHECK_INT(back.text_size, 1);
    CHECK_INT(back.family, FAMILY_DYSLEXIC);
    write_settings_byte(path, 6, 255);
    settings_load(&back, tmp_dir);
    CHECK_INT(back.theme, THEME_LIGHT);

    /* so does a font family from a later build, as sans */
    write_settings_byte(path, 8, FAMILY_COUNT);
    settings_load(&back, tmp_dir);
    CHECK_INT(back.family, FAMILY_SANS);
    CHECK_INT(back.theme, THEME_LIGHT);

    /* and a theme that is out of range in memory is not written as such */
    settings_defaults(&s);
    s.theme = 40;
    s.family = 40;
    CHECK(settings_save(&s, tmp_dir));
    settings_load(&back, tmp_dir);
    CHECK(back.theme >= 0 && back.theme < THEME_COUNT);
    CHECK(back.family >= 0 && back.family < FAMILY_COUNT);

    /* a damaged file falls back to the defaults */
    {
        FILE *fp = fopen(path, "r+b");
        if (fp) {
            fputc(0x7F, fp);
            fclose(fp);
        }
        settings_load(&back, tmp_dir);
        CHECK_INT(back.theme, THEME_DARK);
    }
    remove(path);
}

/* ---- removing stories and catalogs --------------------------------------- */

static void make_dir(const char *path)
{
#ifdef _WIN32
    mkdir(path);
#else
    mkdir(path, 0777);
#endif
}

static void put_file(const char *dir, const char *name, const char *text)
{
    char path[700];
    FILE *fp;

    snprintf(path, sizeof(path), "%s%s", dir, name);
    fp = fopen(path, "wb");
    if (!fp || fputs(text, fp) < 0) {
        printf("cannot write %s\n", path);
        exit(2);
    }
    fclose(fp);
}

static bool is_there(const char *dir, const char *name)
{
    char path[700];
    struct stat st;

    snprintf(path, sizeof(path), "%s%s", dir, name);
    return stat(path, &st) == 0;
}

static void drop(const char *dir, const char *name)
{
    char path[700];

    snprintf(path, sizeof(path), "%s%s", dir, name);
    if (remove(path) != 0) rmdir(path);
}

static void test_remove(void)
{
    static const char meta_one[] =
        "format: 1\ntitle: One\nauthor: A\nwork_id: 11\nwords: 20\nchapters: 2\n\n"
        "[chapters]\nch01.txt\t10\tFirst\nch02.txt\t10\tSecond\n";
    static const char meta_two[] =
        "format: 1\ntitle: Two\nauthor: B\nwork_id: 22\nwords: 10\nchapters: 1\n\n"
        "[chapters]\nch01.txt\t10\tOnly\n";
    char top[520], books[560], catalogs[560], one[600], two[600], mixed[600], sub[640];
    char long_name[PATH_MAX_LEN + 8];
    Bookmark mark = {1, 5, 500, 750};
    CatalogList list;
    Library lib;

    printf("removing\n");
    snprintf(top, sizeof(top), "%sremove_test/", tmp_dir);
    snprintf(books, sizeof(books), "%sbooks/", top);
    snprintf(catalogs, sizeof(catalogs), "%scatalog/", top);
    snprintf(one, sizeof(one), "%sStory_One/", books);
    snprintf(two, sizeof(two), "%sStory_Two/", books);
    snprintf(mixed, sizeof(mixed), "%sMixed/", books);
    snprintf(sub, sizeof(sub), "%spictures/", mixed);
    make_dir(top);
    make_dir(books);
    make_dir(catalogs);
    make_dir(one);
    make_dir(two);
    make_dir(mixed);
    make_dir(sub);

    put_file(top, "outside.txt", "not a story\n");
    put_file(one, "meta.txt", meta_one);
    put_file(one, "about.txt", "About.\n");
    put_file(one, "ch01.txt", "First.\n");
    put_file(one, "ch02.txt", "Second.\n");
    put_file(one, "notes.md", "something its owner put there\n");
    put_file(one, ".hidden", "and this\n");
    CHECK(save_write(one, &mark));
    put_file(two, "meta.txt", meta_two);
    put_file(two, "ch01.txt", "Only.\n");
    put_file(mixed, "ch01.txt", "A text file dropped in by hand.\n");
    put_file(sub, "kept.txt", "not the reader's to delete\n");
    put_file(catalogs, "Works_in_A.txt", "format: 1\nname: Works in A\nworks: 0\ntotal: 0\n");
    put_file(catalogs, "Works_in_B.txt", "format: 1\nname: Works in B\nworks: 0\ntotal: 0\n");
    put_file(catalogs, "notes.md", "not a catalog\n");

    library_scan(&lib, books);
    CHECK_INT(lib.count, 3);
    CHECK_INT(library_find_work(&lib, 11), 1);      /* sorted by title: Mixed, One, Two */
    CHECK(lib.count == 3 && lib.items[1].has_mark);

    /* only a folder inside books/, by its name: nothing that leads elsewhere */
    memset(long_name, 'x', sizeof(long_name) - 1);
    long_name[sizeof(long_name) - 1] = '\0';
    CHECK(!library_delete_story(books, ""));
    CHECK(!library_delete_story(books, "."));
    CHECK(!library_delete_story(books, ".."));
    CHECK(!library_delete_story(books, "../books/Story_Two"));
    CHECK(!library_delete_story(books, "Story_Two/"));
    CHECK(!library_delete_story(books, "Story_Two\\"));
    CHECK(!library_delete_story(books, "ms0:Story_Two"));
    CHECK(!library_delete_story(books, long_name));
    CHECK(!library_delete_story(books, "No_Such_Story"));
    CHECK(!library_delete_story("", "Story_Two"));
    CHECK(is_there(top, "outside.txt"));
    CHECK(is_there(two, "meta.txt"));
    CHECK(is_there(two, "ch01.txt"));
    CHECK(is_there(one, "save.dat"));

    /* a story goes with everything in its folder, bookmark included */
    CHECK(library_delete_story(books, "Story_One"));
    CHECK(!is_there(books, "Story_One"));
    CHECK(is_there(two, "meta.txt"));
    CHECK(is_there(two, "ch01.txt"));
    CHECK(is_there(top, "outside.txt"));
    library_remove(&lib, 1);
    CHECK_INT(lib.count, 2);
    CHECK(lib.count == 2 && strcmp(lib.items[0].dir, "Mixed") == 0 && strcmp(lib.items[1].dir, "Story_Two") == 0);
    CHECK_INT(library_find_work(&lib, 11), -1);
    CHECK_INT(library_find_work(&lib, 22), 1);
    library_remove(&lib, 7);                        /* no such row: nothing happens */
    library_remove(&lib, -1);
    CHECK_INT(lib.count, 2);
    library_free(&lib);

    /* a folder inside a story folder is not the reader's: its files stay, the
     * story folder stays, and that is reported; the story is gone all the same */
    CHECK(!library_delete_story(books, "Mixed"));
    CHECK(!is_there(mixed, "ch01.txt"));
    CHECK(is_there(sub, "kept.txt"));
    library_scan(&lib, books);
    CHECK_INT(lib.count, 1);
    CHECK(lib.count == 1 && strcmp(lib.items[0].dir, "Story_Two") == 0);
    library_free(&lib);

    /* catalogs: one .txt file inside catalog/, by its name */
    CHECK(!catalog_delete(catalogs, ""));
    CHECK(!catalog_delete(catalogs, "notes.md"));
    CHECK(!catalog_delete(catalogs, "../books/Story_Two/meta.txt"));
    CHECK(!catalog_delete(catalogs, "..\\outside.txt"));
    CHECK(!catalog_delete(catalogs, ".txt"));
    CHECK(!catalog_delete(catalogs, "No_Such_Catalog.txt"));
    CHECK(!catalog_delete("", "Works_in_A.txt"));
    CHECK(catalog_delete(catalogs, "Works_in_A.txt"));
    CHECK(!is_there(catalogs, "Works_in_A.txt"));
    CHECK(is_there(catalogs, "notes.md"));
    CHECK(is_there(two, "meta.txt"));
    CHECK(is_there(top, "outside.txt"));
    catalog_list_scan(&list, catalogs);
    CHECK_INT(list.count, 1);
    CHECK(list.count == 1 && strcmp(list.items[0].file, "Works_in_B.txt") == 0);
    catalog_list_free(&list);

    /* leave the build folder as it was */
    CHECK(library_delete_story(books, "Story_Two"));
    drop(sub, "kept.txt");
    drop(mixed, "pictures");
    drop(books, "Mixed");
    drop(catalogs, "Works_in_B.txt");
    drop(catalogs, "notes.md");
    drop(top, "outside.txt");
    drop(top, "books");
    drop(top, "catalog");
    drop(tmp_dir, "remove_test");
    CHECK(!is_there(tmp_dir, "remove_test"));
}

int main(int argc, char **argv)
{
    snprintf(tmp_dir, sizeof(tmp_dir), "%s/", argc > 1 ? argv[1] : ".");
    snprintf(tmp_path, sizeof(tmp_path), "%s%s", tmp_dir, TMP_NAME);

    test_markup();
    test_wrapping();
    test_blocks();
    test_inline();
    test_boxes();
    test_lookup();
    test_untidy_input();
    test_large_file();
    test_window();
    test_ranges();
    test_lines();
    test_catalog();
    test_requests();
    test_settings();
    test_remove();

    remove(tmp_path);
    printf("%d checks, %d failed\n", checks, failures);
    return failures ? 1 : 0;
}
