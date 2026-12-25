/* Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE). */
#include "comic.h"

#include <setjmp.h>
#include <stdlib.h>
#include <string.h>

#include <jpeglib.h>

/*
 * A chapter file, little-endian (docs/FORMAT.md):
 *
 *    0  "PJC1"
 *    4  u16 480, u16 272        the size no picture in the file exceeds
 *    8  u32 pages
 *   12  u32 height of the tall strip (pages 272 wide; a picture every 480 rows)
 *   16  u32 height of the wide strip (pages 480 wide; a picture every 272 rows)
 *   20  u32 whole pages (pages, or 0 in a webtoon)
 *   24  u32 flags
 *   28  u32 reserved
 *   32  for each page:     u32 y, u32 height (in the tall strip),
 *                          u32 y, u32 height (in the wide strip),
 *                          u16 width, u16 height (as a whole page), u16 marks, u16 reserved
 *       for each picture:  u32 offset, u32 length
 *                          (the tall strip's, the wide strip's, the whole pages')
 *       the pictures, JPEG
 */
#define HEADER_SIZE 32
#define PAGE_SIZE   24
#define PIECE_SIZE  8

#define MAX_STRIP   0x7FFFF000u         /* (rows are counted in an int) */

#define MAX_PAGES   20000
#define MAX_PIECES  200000
#define MAX_PICTURE (512u * 1024u)      /* (one is a few tens of kilobytes) */
#define MIN_TILES   6
/* A picture is read this much at a time, so that a large one does not hold
 * a frame up (scripted runs and tests read it in one go). */
#define READ_STEP   (16u * 1024u)

struct ComicDecoder {
    struct jpeg_decompress_struct cinfo;
    struct jpeg_error_mgr err;
    jmp_buf escape;
    bool created;
    bool busy;                  /* a picture is being decoded */
    bool grey;
    uint8_t row[COMIC_PIECE_W * 3];
};

static unsigned get_u16(const uint8_t *p)
{
    return (unsigned)p[0] | ((unsigned)p[1] << 8);
}

static uint32_t get_u32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* ---- pixels -------------------------------------------------------------- */

/*
 * The screen has 16-bit colour: 32 shades of red and of blue, 64 of green.
 * Cut down plainly, a sky or a cheek turns into bands.  An ordered dither
 * (the same small pattern over the whole picture) trades them for a grain
 * too fine to see at this size.
 */
static const uint8_t bayer[16] = {0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5};

static pixel_t grey_pixels[16][256];
static bool grey_ready;

static void build_grey(void)
{
    if (grey_ready) return;
    for (int d = 0; d < 16; d++) {
        for (int v = 0; v < 256; v++) {
            int a = MIN(v + (bayer[d] >> 1), 255), b = MIN(v + (bayer[d] >> 2), 255);
            grey_pixels[d][v] = PIX(a, b, a);
        }
    }
    grey_ready = true;
}

static void grey_row(pixel_t *dst, const uint8_t *src, int w, int y)
{
    const pixel_t (*lut)[256] = &grey_pixels[(y & 3) * 4];

    for (int x = 0; x < w; x++) dst[x] = lut[x & 3][src[x]];
}

static void colour_row(pixel_t *dst, const uint8_t *src, int w, int y)
{
    const uint8_t *pattern = &bayer[(y & 3) * 4];

    for (int x = 0; x < w; x++, src += 3) {
        int d = pattern[x & 3];
        int r = src[0] + (d >> 1), g = src[1] + (d >> 2), b = src[2] + (d >> 1);

        if (r > 255) r = 255;
        if (g > 255) g = 255;
        if (b > 255) b = 255;
        dst[x] = PIX(r, g, b);
    }
}

/* ---- the JPEG library ---------------------------------------------------- */

/* A picture that cannot be decoded must not take the app with it: the
 * library's "exit" comes back to whoever called it. */
static void on_error(j_common_ptr cinfo)
{
    struct ComicDecoder *d = cinfo->client_data;

    longjmp(d->escape, 1);
}

static void on_message(j_common_ptr cinfo)
{
    (void)cinfo;                /* (nowhere to print a warning to) */
}

/* (What is still needed after the library has come back from an error is
 * kept out of the registers: `volatile`.) */
static struct ComicDecoder *decoder_new(void)
{
    struct ComicDecoder *volatile d = calloc(1, sizeof(*d));

    if (!d) return NULL;
    d->cinfo.err = jpeg_std_error(&d->err);
    d->err.error_exit = on_error;
    d->err.output_message = on_message;
    d->cinfo.client_data = d;
    if (setjmp(d->escape)) {
        free(d);
        return NULL;
    }
    jpeg_create_decompress(&d->cinfo);
    d->created = true;
    return d;
}

static void decoder_free(struct ComicDecoder *d)
{
    if (!d) return;
    if (d->created && !setjmp(d->escape)) jpeg_destroy_decompress(&d->cinfo);
    free(d);
}

/* ---- the chapter file ---------------------------------------------------- */

/* What is read goes straight to where it is wanted.  Through the C library's
 * buffer a picture would be fetched from the Memory Stick a kilobyte at a
 * time. */
static void unbuffered(FILE *fp)
{
    setvbuf(fp, NULL, _IONBF, 0);
}

static bool read_at(Comic *c, uint32_t offset, uint8_t *buf, uint32_t length)
{
    /* a file that was open when the PSP went to sleep can no longer be read:
     * open it again and try once more */
    for (int attempt = 0; attempt < 2; attempt++) {
        if (!c->fp) {
            c->fp = fopen(c->path, "rb");
            if (!c->fp) return false;
            unbuffered(c->fp);
        }
        if (fseek(c->fp, (long)offset, SEEK_SET) == 0 && fread(buf, 1, length, c->fp) == length) return true;
        fclose(c->fp);
        c->fp = NULL;
    }
    return false;
}

static bool read_tables(Comic *c, uint32_t file_size)
{
    uint8_t buf[64 * PAGE_SIZE];
    uint32_t at = HEADER_SIZE, end[COMIC_STRIPS] = {0, 0};
    int total = c->piece_count;
    uint32_t data_start = HEADER_SIZE + (uint32_t)c->page_count * PAGE_SIZE + (uint32_t)total * PIECE_SIZE;

    for (int i = 0; i < c->page_count;) {
        int n = MIN(c->page_count - i, 64);

        if (!read_at(c, at, buf, (uint32_t)n * PAGE_SIZE)) return false;
        for (int k = 0; k < n; k++, i++) {
            const uint8_t *p = buf + k * PAGE_SIZE;
            ComicPage *page = &c->pages[i];

            for (int s = 0; s < COMIC_STRIPS; s++) {
                uint32_t high = c->strips[s].h;

                page->y[s] = get_u32(p + s * 8);
                page->h[s] = get_u32(p + s * 8 + 4);
                /* one under the other, inside the strip */
                if (page->h[s] == 0 || page->y[s] < end[s] || page->y[s] > high || page->h[s] > high - page->y[s])
                    return false;
                end[s] = page->y[s] + page->h[s];
            }
            page->whole_w = (uint16_t)get_u16(p + 16);
            page->whole_h = (uint16_t)get_u16(p + 18);
            page->marks = (uint16_t)get_u16(p + 20);
            if (c->whole_pieces && (page->whole_w == 0 || page->whole_w > COMIC_PIECE_W
                                    || page->whole_h == 0 || page->whole_h > COMIC_PIECE_H))
                return false;
        }
        at += (uint32_t)n * PAGE_SIZE;
    }
    for (int i = 0; i < total;) {
        int n = MIN(total - i, 128);

        if (!read_at(c, at, buf, (uint32_t)n * PIECE_SIZE)) return false;
        for (int k = 0; k < n; k++, i++) {
            ComicPiece *piece = &c->pieces[i];

            piece->offset = get_u32(buf + k * PIECE_SIZE);
            piece->length = get_u32(buf + k * PIECE_SIZE + 4);
            if (piece->length < 4 || piece->length > MAX_PICTURE || piece->offset < data_start
                || piece->offset > file_size || piece->length > file_size - piece->offset)
                return false;
        }
        at += (uint32_t)n * PIECE_SIZE;
    }
    return true;
}

bool comic_open(Comic *c, const char *path)
{
    uint8_t head[HEADER_SIZE];
    uint32_t pages, high[COMIC_STRIPS], wholes, total = 0, need;
    long size;

    memset(c, 0, sizeof(*c));
    c->job = -1;
    if (!path[0] || strlen(path) >= sizeof(c->path)) return false;
    str_copy(c->path, sizeof(c->path), path);
    c->fp = fopen(path, "rb");
    if (!c->fp) return false;
    unbuffered(c->fp);
    if (fseek(c->fp, 0, SEEK_END) != 0 || (size = ftell(c->fp)) < HEADER_SIZE) goto fail;
    if (!read_at(c, 0, head, HEADER_SIZE) || memcmp(head, "PJC1", 4) != 0) goto fail;
    if (get_u16(head + 4) != COMIC_PIECE_W || get_u16(head + 6) != COMIC_PIECE_H) goto fail;

    pages = get_u32(head + 8);
    high[COMIC_TALL] = get_u32(head + 12);
    high[COMIC_WIDE] = get_u32(head + 16);
    wholes = get_u32(head + 20);
    c->flags = get_u32(head + 24);
    if (pages == 0 || pages > MAX_PAGES) goto fail;
    if (wholes != 0 && wholes != pages) goto fail;
    if (wholes == 0) c->flags |= COMIC_STRIP_ONLY;      /* no pages to lay side by side */
    else c->flags &= ~(uint32_t)COMIC_STRIP_ONLY;
    /* the tall strip is cut along the screen's long side, the wide one along its short side */
    c->strips[COMIC_TALL].cut = COMIC_PIECE_W;
    c->strips[COMIC_WIDE].cut = COMIC_PIECE_H;
    for (int s = 0; s < COMIC_STRIPS; s++) {
        ComicStrip *strip = &c->strips[s];

        if (high[s] == 0 || high[s] > MAX_STRIP) goto fail;
        strip->h = high[s];
        strip->first = (int)total;
        strip->pieces = (int)((high[s] + (uint32_t)strip->cut - 1) / (uint32_t)strip->cut);
        total += (uint32_t)strip->pieces;
    }
    if (total > MAX_PIECES) goto fail;
    c->whole_first = (int)total;
    total += wholes;
    need = HEADER_SIZE + pages * PAGE_SIZE + total * PIECE_SIZE;
    if ((uint32_t)size < need) goto fail;

    c->page_count = (int)pages;
    c->whole_pieces = (int)wholes;
    c->piece_count = (int)total;
    c->pages = malloc(pages * sizeof(ComicPage));
    c->pieces = malloc(total * sizeof(ComicPiece));
    if (!c->pages || !c->pieces || !read_tables(c, (uint32_t)size)) goto fail;

    for (int i = 0; i < COMIC_TILES; i++) {
        c->tiles[i].px = malloc((size_t)COMIC_PIECE_W * COMIC_PIECE_H * sizeof(pixel_t));
        if (!c->tiles[i].px) break;
        c->tiles[i].piece = -1;
        c->tile_count++;
    }
    if (c->tile_count < MIN_TILES) goto fail;
    c->decoder = decoder_new();
    if (!c->decoder) goto fail;
    build_grey();
    c->open = true;
    return true;

fail:
    comic_close(c);
    return false;
}

void comic_close(Comic *c)
{
    decoder_free(c->decoder);
    for (int i = 0; i < COMIC_TILES; i++) free(c->tiles[i].px);
    free(c->pages);
    free(c->pieces);
    free(c->data);
    if (c->fp) fclose(c->fp);
    memset(c, 0, sizeof(*c));
    c->job = -1;
}

int comic_page_at(const Comic *c, int strip, uint32_t y)
{
    int lo = 0, hi = c->page_count - 1;

    /* the last page that starts at or above y */
    while (lo < hi) {
        int mid = (lo + hi + 1) / 2;
        if (c->pages[mid].y[strip] <= y) lo = mid;
        else hi = mid - 1;
    }
    return lo;
}

/* ---- tiles --------------------------------------------------------------- */

static ComicTile *find_tile(Comic *c, int piece)
{
    for (int i = 0; i < c->tile_count; i++) {
        if (c->tiles[i].piece == piece) return &c->tiles[i];
    }
    return NULL;
}

static bool is_wanted(const Comic *c, int piece)
{
    for (int i = 0; i < c->wanted_count; i++) {
        if (c->wanted[i] == piece) return true;
    }
    return false;
}

void comic_begin(Comic *c)
{
    c->clock++;
    c->wanted_count = 0;
}

void comic_want(Comic *c, int piece, bool on_screen)
{
    ComicTile *tile;

    if (!c->open || piece < 0 || piece >= c->piece_count) return;
    /* (two tiles are always left over to decode into) */
    if (!is_wanted(c, piece) && c->wanted_count < MIN(COMIC_WANTED, c->tile_count - 2)) {
        c->wanted[c->wanted_count] = piece;
        c->on_screen[c->wanted_count++] = on_screen;
    }
    tile = find_tile(c, piece);
    if (tile) tile->used = c->clock;
}

const ComicTile *comic_tile(const Comic *c, int piece)
{
    if (!c->open || piece < 0) return NULL;
    for (int i = 0; i < c->tile_count; i++) {
        if (c->tiles[i].piece == piece) return &c->tiles[i];
    }
    return NULL;
}

static bool is_on_screen(const Comic *c, int piece)
{
    for (int i = 0; i < c->wanted_count; i++) {
        if (c->wanted[i] == piece) return c->on_screen[i];
    }
    return false;
}

/* A tile to decode into: a free one, or the one not asked for the longest. */
static int spare_tile(const Comic *c)
{
    int best = -1;

    for (int i = 0; i < c->tile_count; i++) {
        const ComicTile *t = &c->tiles[i];

        if (t->piece < 0) return i;
        if (is_wanted(c, t->piece)) continue;
        if (best < 0 || (int32_t)(t->used - c->tiles[best].used) < 0) best = i;
    }
    return best;
}

/* The size picture `piece` must have: anything else is not shown. */
static void expected_size(const Comic *c, int piece, int *w, int *h)
{
    const ComicStrip *tall = &c->strips[COMIC_TALL], *wide = &c->strips[COMIC_WIDE];

    if (piece < wide->first) {
        /* (turned: what is left of the strip is how wide its last picture is) */
        uint32_t left = tall->h - (uint32_t)(piece - tall->first) * (uint32_t)tall->cut;

        *w = (int)MIN(left, (uint32_t)tall->cut);
        *h = COMIC_PIECE_H;
    } else if (piece < c->whole_first) {
        uint32_t left = wide->h - (uint32_t)(piece - wide->first) * (uint32_t)wide->cut;

        *w = COMIC_PIECE_W;
        *h = (int)MIN(left, (uint32_t)wide->cut);
    } else {
        const ComicPage *page = &c->pages[piece - c->whole_first];

        *w = page->whole_w;
        *h = page->whole_h;
    }
}

/* Take tile `index` for picture `piece`.  The picture is read, then decoded:
 * both a step at a time (continue_job). */
static void begin_job(Comic *c, int index, int piece)
{
    const ComicPiece *where = &c->pieces[piece];
    ComicTile *tile = &c->tiles[index];
    int wide, high;

    tile->piece = piece;
    tile->rows = 0;
    tile->failed = true;        /* until there is room to read it into */
    tile->used = c->clock;
    expected_size(c, piece, &wide, &high);
    tile->w = wide;
    tile->h = high;

    if (where->length > c->data_cap) {
        uint32_t cap = MAX(where->length, 96u * 1024u);
        uint8_t *grown = realloc(c->data, cap);

        if (!grown) return;
        c->data = grown;
        c->data_cap = cap;
    }
    tile->failed = false;
    c->got = 0;
    c->job = index;
}

/* The picture in hand is all read: begin to decode it.  False if it is not
 * the picture the tables say it is. */
static bool open_picture(Comic *c, const ComicTile *tile)
{
    struct ComicDecoder *d = c->decoder;
    volatile int w = tile->w, h = tile->h;

    if (setjmp(d->escape)) {
        jpeg_abort_decompress(&d->cinfo);
        return false;
    }
    jpeg_mem_src(&d->cinfo, c->data, c->pieces[tile->piece].length);
    if (jpeg_read_header(&d->cinfo, TRUE) != JPEG_HEADER_OK) {
        jpeg_abort_decompress(&d->cinfo);
        return false;
    }
    d->grey = d->cinfo.jpeg_color_space == JCS_GRAYSCALE;
    d->cinfo.out_color_space = d->grey ? JCS_GRAYSCALE : JCS_RGB;
    /* the quick ways: on this screen their small errors cannot be seen */
    d->cinfo.dct_method = JDCT_IFAST;
    d->cinfo.do_fancy_upsampling = FALSE;
    d->cinfo.do_block_smoothing = FALSE;
    jpeg_start_decompress(&d->cinfo);
    if ((int)d->cinfo.output_width != w || (int)d->cinfo.output_height != h
        || d->cinfo.output_components != (d->grey ? 1 : 3)) {
        jpeg_abort_decompress(&d->cinfo);
        return false;
    }
    d->busy = true;
    return true;
}

/* How a call of comic_work() is doing for time. */
typedef struct {
    uint32_t (*now)(void);      /* NULL: there is no hurry */
    uint32_t started, budget_ms;
    uint32_t mark;              /* when the step in hand began */
    uint32_t longest;           /* the longest step of this call */
} Pace;

/* A step is done, and what it took is added to `*total`.  True if there is
 * no time for another as long as the longest. */
static bool time_up(Comic *c, Pace *p, uint32_t *total)
{
    uint32_t t, step;

    if (!p->now) return false;
    t = p->now();
    step = t - p->mark;
    p->mark = t;
    *total += step;
    if (step > p->longest) p->longest = step;
    if (step > c->longest_ms) c->longest_ms = step;
    return t - p->started + p->longest >= p->budget_ms;
}

/* The picture in hand cannot be shown: its tile says so. */
static bool give_up(Comic *c)
{
    c->decoder->busy = false;
    c->tiles[c->job].failed = true;
    c->job = -1;
    return true;
}

/*
 * Go on with the picture in hand: read the rest of it, then decode its rows.
 * Returns true if there is more of it to show than before, or if it turned
 * out that it cannot be shown.  The picture is still in hand afterwards
 * (c->job) only if time ran out.
 */
static bool continue_job(Comic *c, Pace *p)
{
    struct ComicDecoder *d = c->decoder;
    ComicTile *tile = &c->tiles[c->job];
    const ComicPiece *where = &c->pieces[tile->piece];
    int before = tile->rows;

    if (p->now) p->mark = p->now();
    if (!d->busy) {
        while (c->got < where->length) {
            uint32_t n = where->length - c->got;

            if (p->now) n = MIN(n, READ_STEP);
            if (!read_at(c, where->offset + c->got, c->data + c->got, n)) return give_up(c);
            c->got += n;
            if (time_up(c, p, &c->read_ms)) return false;
        }
        if (!open_picture(c, tile)) return give_up(c);
    }

    if (setjmp(d->escape)) {
        /* what was decoded so far is all there will be */
        jpeg_abort_decompress(&d->cinfo);
        return give_up(c);
    }
    while (d->cinfo.output_scanline < d->cinfo.output_height) {
        int y = (int)d->cinfo.output_scanline;
        JSAMPROW row = d->row;

        if (jpeg_read_scanlines(&d->cinfo, &row, 1) != 1) break;
        if (d->grey) grey_row(tile->px + (size_t)y * COMIC_PIECE_W, d->row, tile->w, y);
        else colour_row(tile->px + (size_t)y * COMIC_PIECE_W, d->row, tile->w, y);
        tile->rows = y + 1;
        /* (the decoder works in bands of 8 or 16 rows: a step is one or two of them) */
        if ((y & 7) == 7 && tile->rows < tile->h && time_up(c, p, &c->decode_ms)) return tile->rows > before;
    }
    time_up(c, p, &c->decode_ms);
    if (tile->rows < tile->h) {
        jpeg_abort_decompress(&d->cinfo);
        return give_up(c);
    }
    jpeg_finish_decompress(&d->cinfo);
    d->busy = false;
    c->decoded++;
    c->job = -1;
    return true;
}

/* The page has moved on: the picture in hand can wait until it is asked for again. */
static void drop_job(Comic *c)
{
    struct ComicDecoder *d = c->decoder;

    if (d->busy && !setjmp(d->escape)) jpeg_abort_decompress(&d->cinfo);
    d->busy = false;
    c->tiles[c->job].piece = -1;
    c->job = -1;
}

bool comic_work(Comic *c, uint32_t (*now)(void), uint32_t budget_ms)
{
    Pace pace = { now, now ? now() : 0, budget_ms, 0, 0 };
    bool progress = false;

    if (!c->open) return false;
    for (;;) {
        if (c->job >= 0) {
            if (!is_wanted(c, c->tiles[c->job].piece)) {
                drop_job(c);
            } else {
                bool seen = is_on_screen(c, c->tiles[c->job].piece);

                if (continue_job(c, &pace) && seen) progress = true;
                if (c->job >= 0) break;         /* (out of time) */
            }
        } else {
            int piece = -1, index;

            for (int i = 0; i < c->wanted_count && piece < 0; i++) {
                if (!find_tile(c, c->wanted[i])) piece = c->wanted[i];
            }
            if (piece < 0) break;               /* everything asked for is there */
            index = spare_tile(c);
            if (index < 0) break;
            begin_job(c, index, piece);
            if (c->tiles[index].failed && is_on_screen(c, piece)) progress = true;      /* (it says so) */
        }
        if (now && now() - pace.started + pace.longest >= budget_ms) break;
    }
    return progress;
}

bool comic_idle(const Comic *c)
{
    if (!c->open || c->job >= 0) return c->job < 0;
    for (int i = 0; i < c->wanted_count; i++) {
        bool found = false;

        for (int k = 0; k < c->tile_count && !found; k++) found = c->tiles[k].piece == c->wanted[i];
        if (!found) return false;
    }
    return true;
}
