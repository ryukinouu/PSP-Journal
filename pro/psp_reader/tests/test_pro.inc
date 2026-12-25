/* Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE). */

/*
 * The Pro version's unit tests, included by psp_reader/tests/test_layout.c:
 * a comic's chapter file with its pictures, and comics on the shelf.  PRO_TESTS is the
 * folder the samples are put together in (see desktop.mk here).
 */
#include "comic.h"
#include "comicview.h"

/* ---- comics -------------------------------------------------------------- */

static int luma(pixel_t p)
{
    return (PIX_R(p) * 77 + PIX_G(p) * 150 + PIX_B(p) * 29) >> 8;
}

static bool near(int value, int wanted)
{
    return value >= wanted - 12 && value <= wanted + 12;
}

static uint8_t *slurp(const char *path, long *size)
{
    FILE *fp = fopen(path, "rb");
    uint8_t *data = NULL;

    *size = 0;
    if (!fp) return NULL;
    if (fseek(fp, 0, SEEK_END) == 0 && (*size = ftell(fp)) > 0 && fseek(fp, 0, SEEK_SET) == 0) {
        data = malloc((size_t)*size);
        if (data && fread(data, 1, (size_t)*size, fp) != (size_t)*size) {
            free(data);
            data = NULL;
        }
    }
    fclose(fp);
    return data;
}

static void spit(const char *path, const uint8_t *data, long size)
{
    FILE *fp = fopen(path, "wb");

    CHECK(fp != NULL);
    if (!fp) return;
    fwrite(data, 1, (size_t)size, fp);
    fclose(fp);
}

static void poke(uint8_t *p, uint32_t value, int bytes)
{
    for (int i = 0; i < bytes; i++) p[i] = (uint8_t)(value >> (8 * i));
}

static uint32_t peek(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* Does the chapter file open with `bytes` bytes at `at` set to `value`? */
static bool opens_with(const uint8_t *original, long size, long at, uint32_t value, int bytes)
{
    uint8_t *copy = malloc((size_t)size);
    Comic c;
    bool opened;

    if (!copy) return false;
    memcpy(copy, original, (size_t)size);
    poke(copy + at, value, bytes);
    spit(tmp_path, copy, size);
    free(copy);
    opened = comic_open(&c, tmp_path);
    if (opened) comic_close(&c);
    return opened;
}

/* Decode one picture in full, as a scripted run does. */
static const ComicTile *decode(Comic *c, int piece)
{
    comic_begin(c);
    comic_want(c, piece, true);
    comic_work(c, NULL, 0);
    return comic_tile(c, piece);
}

static uint32_t fake_ticks, fake_step = 1;

/* A clock that moves on a millisecond (or `fake_step` of them) each time it
 * is looked at. */
static uint32_t fake_now(void)
{
    uint32_t now = fake_ticks;

    fake_ticks += fake_step;
    return now;
}

static void test_comic(void)
{
    static const int marks[6] = {COMIC_MARK_COVER, 0, 0, COMIC_MARK_FIRST, COMIC_MARK_SECOND, 0};
    static const int shades[6] = {240, 208, 176, 112, 144, 80};
    const char *path = PRO_TESTS "sample_comic/c001.pjc";
    const ComicTile *tile;
    uint8_t *file, *copy;
    long size, table;
    int calls, partial;
    uint32_t began;
    Comic c;

    puts("comics");
    /* the sample: six pages, of which the fourth and fifth were one picture
     * of two facing pages.  They are one under the other twice: 272 wide
     * with four rows between two, for the PSP held sideways, and 480 wide
     * with six rows between, for the PSP held as usual */
    CHECK(comic_open(&c, path));
    CHECK_INT(c.page_count, 6);
    CHECK_INT(c.strips[COMIC_TALL].h, 6 * 389 + 5 * 4);
    CHECK_INT(c.strips[COMIC_TALL].cut, 480);
    CHECK_INT(c.strips[COMIC_TALL].first, 0);
    CHECK_INT(c.strips[COMIC_TALL].pieces, 5);
    CHECK_INT(c.strips[COMIC_WIDE].h, 6 * 686 + 5 * 6);
    CHECK_INT(c.strips[COMIC_WIDE].cut, 272);
    CHECK_INT(c.strips[COMIC_WIDE].first, 5);
    CHECK_INT(c.strips[COMIC_WIDE].pieces, 16);
    CHECK_INT(c.whole_first, 21);
    CHECK_INT(c.whole_pieces, 6);
    CHECK_INT(c.piece_count, 27);
    CHECK_INT(c.flags, COMIC_RIGHT_TO_LEFT);
    for (int i = 0; i < 6 && i < c.page_count; i++) {
        CHECK_INT(c.pages[i].y[COMIC_TALL], i * 393);
        CHECK_INT(c.pages[i].h[COMIC_TALL], 389);
        CHECK_INT(c.pages[i].y[COMIC_WIDE], i * 692);
        CHECK_INT(c.pages[i].h[COMIC_WIDE], 686);
        CHECK_INT(c.pages[i].whole_w, 190);
        CHECK_INT(c.pages[i].whole_h, 272);
        CHECK_INT(c.pages[i].marks, marks[i]);
    }
    CHECK_INT(comic_page_at(&c, COMIC_WIDE, 0), 0);
    CHECK_INT(comic_page_at(&c, COMIC_WIDE, 685), 0);
    CHECK_INT(comic_page_at(&c, COMIC_WIDE, 688), 0);       /* between two pages: the one above */
    CHECK_INT(comic_page_at(&c, COMIC_WIDE, 692), 1);
    CHECK_INT(comic_page_at(&c, COMIC_WIDE, 4145), 5);
    CHECK_INT(comic_page_at(&c, COMIC_WIDE, 999999), 5);
    CHECK_INT(comic_page_at(&c, COMIC_TALL, 392), 0);
    CHECK_INT(comic_page_at(&c, COMIC_TALL, 393), 1);
    CHECK_INT(comic_page_at(&c, COMIC_TALL, 2353), 5);
    /* each strip has its own pictures, and no more than those */
    CHECK_INT(comic_strip_piece(&c, COMIC_TALL, 4), 4);
    CHECK_INT(comic_strip_piece(&c, COMIC_TALL, 5), -1);
    CHECK_INT(comic_strip_piece(&c, COMIC_WIDE, 0), 5);
    CHECK_INT(comic_strip_piece(&c, COMIC_WIDE, 15), 20);
    CHECK_INT(comic_strip_piece(&c, COMIC_WIDE, 16), -1);
    CHECK_INT(comic_strip_piece(&c, COMIC_WIDE, -1), -1);

    /* nothing is decoded until it is asked for */
    CHECK(comic_tile(&c, 0) == NULL);
    CHECK(comic_idle(&c));
    CHECK(!comic_work(&c, NULL, 0));

    /* a picture of the wide strip: as large as the screen, each page in its shade */
    tile = decode(&c, 5);
    CHECK(tile && !tile->failed && tile->w == 480 && tile->h == 272 && tile->rows == 272);
    if (tile) CHECK(near(luma(tile->px[136 * COMIC_PIECE_W + 120]), 240));
    tile = decode(&c, 5 + 3);                       /* rows 816 to 1087: all of it page 2 */
    CHECK(tile && tile->rows == 272);
    if (tile) CHECK(near(luma(tile->px[136 * COMIC_PIECE_W + 360]), 208));
    tile = decode(&c, 5 + 15);                      /* the last one is as high as what is left */
    CHECK(tile && tile->h == 4146 - 15 * 272 && tile->rows == tile->h);
    /* a picture of the tall strip lies turned, for the screen held with its
     * left end down: the strip's first row is the picture's right-hand
     * column, and the left edge of the page its top row.  Rows 0 to 479 are
     * page 1, four rows of the dark between two pages, and the top of page 2 */
    tile = decode(&c, 0);
    CHECK(tile && !tile->failed && tile->w == 480 && tile->h == 272 && tile->rows == 272);
    if (tile) {
        CHECK(near(luma(tile->px[86 * COMIC_PIECE_W + 479 - 194]), 240));       /* row 194: page 1 */
        CHECK(luma(tile->px[136 * COMIC_PIECE_W + 479 - 390]) < 40);            /* row 390: between */
        CHECK(near(luma(tile->px[68 * COMIC_PIECE_W + 479 - 471]), 208));       /* row 471: page 2 */
    }
    tile = decode(&c, 4);                           /* the last one is as wide as what is left */
    CHECK(tile && !tile->failed && tile->w == 2354 - 4 * 480 && tile->h == 272 && tile->rows == 272);
    if (tile) CHECK(near(luma(tile->px[68 * COMIC_PIECE_W + 310]), 80));        /* page 6 */
    /* ... and every page whole, for two side by side */
    for (int i = 0; i < 6; i++) {
        tile = decode(&c, comic_whole_piece(&c, i));
        CHECK(tile && !tile->failed && tile->w == 190 && tile->h == 272 && tile->rows == 272);
        if (tile) CHECK(near(luma(tile->px[136 * COMIC_PIECE_W + 60]), shades[i]));
    }
    CHECK(comic_tile(&c, 99) == NULL);
    comic_want(&c, 99, true);                       /* no such picture: nothing happens */
    comic_want(&c, -1, true);
    CHECK(comic_idle(&c));
    comic_close(&c);

    /* a little at a time: with a millisecond for each call, eight rows a call */
    CHECK(comic_open(&c, path));
    calls = partial = 0;
    do {
        comic_begin(&c);
        comic_want(&c, 2, true);
        comic_work(&c, fake_now, 1);
        tile = comic_tile(&c, 2);
        if (tile && tile->rows > 0 && tile->rows < tile->h) partial++;
        calls++;
    } while (!comic_idle(&c) && calls < 1000);
    CHECK(calls >= 30 && calls <= 40);
    CHECK(partial >= 25);
    tile = comic_tile(&c, 2);
    CHECK(tile && tile->rows == 272);
    CHECK(c.decode_ms >= 30 && c.longest_ms >= 1);  /* (it kept count) */

    /* one step is always taken, however little time there is: with a clock
     * that moves on 5 ms at each look, a picture is taken in hand, then
     * read, then its first eight rows are decoded */
    fake_step = 5;
    for (int i = 0; i < 3; i++) {
        comic_begin(&c);
        comic_want(&c, 3, true);
        comic_work(&c, fake_now, 1);
        tile = comic_tile(&c, 3);
        CHECK(tile && !tile->failed);
        if (tile) CHECK_INT(tile->rows, i < 2 ? 0 : 8);
    }
    /* ... and no step is begun that would run over, going by the longest
     * of the call: 40 ms are six steps of 5 ms, with the two looks at the
     * clock before the first */
    began = fake_ticks;
    comic_begin(&c);
    comic_want(&c, 3, true);
    CHECK(comic_work(&c, fake_now, 40));
    tile = comic_tile(&c, 3);
    if (tile) CHECK_INT(tile->rows, 8 + 6 * 8);
    CHECK(fake_ticks - began <= 40);
    comic_begin(&c);
    comic_want(&c, 3, true);
    comic_work(&c, fake_now, 12);
    if (tile) CHECK_INT(tile->rows, 8 + 7 * 8);
    CHECK(c.longest_ms == 5);
    fake_step = 1;

    /* the page moves on while a picture is half made: it is let go, and
     * made from its beginning when it is asked for again */
    for (int i = 0; i < 5; i++) {
        comic_begin(&c);
        comic_want(&c, 5, true);
        comic_work(&c, fake_now, 1);
    }
    tile = comic_tile(&c, 5);
    CHECK(tile && tile->rows > 0 && tile->rows < 272);
    tile = decode(&c, 7);
    CHECK(tile && tile->rows == 272);
    CHECK(comic_tile(&c, 5) == NULL);
    tile = decode(&c, 5);
    CHECK(tile && tile->rows == 272);

    /* a large picture is read a part at a time: here picture 4, put at the
     * end of the file with 40,000 bytes of nothing after it */
    file = slurp(path, &size);
    CHECK(file != NULL);
    if (file) {
        long entry = 32 + 6 * 24 + 4 * 8;
        uint32_t at = peek(file + entry), length = peek(file + entry + 4);
        long longer = size + (long)length + 40000;
        const ComicTile *same;
        int waiting = 0;
        Comic big;

        copy = calloc((size_t)longer, 1);
        CHECK(copy != NULL);
        if (copy) {
            memcpy(copy, file, (size_t)size);
            memcpy(copy + size, file + at, length);
            poke(copy + entry, (uint32_t)size, 4);
            poke(copy + entry + 4, length + 40000, 4);
            spit(tmp_path, copy, longer);
            free(copy);
        }
        free(file);
        CHECK(comic_open(&big, tmp_path));
        calls = 0;
        do {
            comic_begin(&big);
            comic_want(&big, 4, true);
            comic_work(&big, fake_now, 1);
            tile = comic_tile(&big, 4);
            if (tile && !tile->failed && tile->rows == 0) waiting++;
            calls++;
        } while (!comic_idle(&big) && calls < 1000);
        CHECK(waiting >= 4);                /* taken in hand, and three parts of 16 KB */
        CHECK(big.read_ms >= 3);
        tile = comic_tile(&big, 4);
        same = decode(&c, 4);
        CHECK(tile && same && !tile->failed && tile->rows == tile->h && tile->h == same->h);
        if (tile && same && tile->h == same->h) {
            bool equal = true;

            for (int y = 0; y < tile->h; y++) {
                if (memcmp(tile->px + (size_t)y * COMIC_PIECE_W, same->px + (size_t)y * COMIC_PIECE_W,
                           (size_t)tile->w * sizeof(pixel_t)) != 0)
                    equal = false;
            }
            CHECK(equal);
        }
        comic_close(&big);
        CHECK(comic_open(&big, tmp_path));  /* ... and in one go where there is no clock */
        tile = decode(&big, 4);
        CHECK(tile && !tile->failed && tile->rows == tile->h);
        comic_close(&big);
    }

    /* only so many are kept: the one not asked for the longest makes room */
    for (int i = 0; i < 16; i++) CHECK(decode(&c, i) != NULL);
    CHECK(comic_tile(&c, 15) != NULL);
    CHECK(comic_tile(&c, 0) == NULL);
    {
        int kept = 0;
        for (int i = 0; i < 22; i++) kept += comic_tile(&c, i) != NULL;
        CHECK_INT(kept, COMIC_TILES);
    }
    comic_close(&c);

    /* a file that is not a chapter, or whose tables make no sense, does not open */
    CHECK(!comic_open(&c, PRO_TESTS "sample_comic/meta.txt"));
    CHECK(!comic_open(&c, PRO_TESTS "sample_comic/no_such_file.pjc"));
    CHECK(!comic_open(&c, ""));
    file = slurp(path, &size);
    CHECK(file != NULL);
    if (!file) return;
    table = 32 + 6 * 24;                            /* where the pictures are listed */
    CHECK(opens_with(file, size, 28, 0, 4));        /* (the reserved word: as it was) */
    CHECK(!opens_with(file, size, 0, 'X', 1));      /* not "PJC1" */
    CHECK(!opens_with(file, size, 4, 960, 2));      /* pictures for another screen */
    CHECK(!opens_with(file, size, 8, 0, 4));        /* no pages */
    CHECK(!opens_with(file, size, 8, 7, 4));        /* more pages than there are */
    CHECK(!opens_with(file, size, 8, 3000000, 4));
    CHECK(!opens_with(file, size, 12, 0, 4));       /* a strip of no height */
    CHECK(!opens_with(file, size, 16, 0, 4));
    CHECK(!opens_with(file, size, 12, 2354 + 480, 4));      /* ... or with more pictures than it has */
    CHECK(!opens_with(file, size, 16, 4146 + 272, 4));
    CHECK(!opens_with(file, size, 12, 0xFFFFFFF0u, 4));
    CHECK(!opens_with(file, size, 20, 3, 4));       /* whole pages for some of the pages */
    CHECK(!opens_with(file, size, 32 + 24, 100, 4));        /* page 2 begins inside page 1 */
    CHECK(!opens_with(file, size, 32 + 24 + 8, 100, 4));
    CHECK(!opens_with(file, size, 32 + 4, 0, 4));           /* a page of no height */
    CHECK(!opens_with(file, size, 32 + 12, 0, 4));
    CHECK(!opens_with(file, size, 32 + 5 * 24 + 4, 9000, 4));   /* the last page runs out of its strip */
    CHECK(!opens_with(file, size, 32 + 5 * 24 + 12, 9000, 4));
    CHECK(!opens_with(file, size, 32 + 16, 481, 2));        /* a whole page wider than the screen */
    CHECK(!opens_with(file, size, 32 + 18, 0, 2));
    CHECK(!opens_with(file, size, table, 16, 4));           /* a picture inside the tables */
    CHECK(!opens_with(file, size, table, (uint32_t)size - 2, 4));   /* ... and one that runs out of the file */
    CHECK(!opens_with(file, size, table + 4, 2, 4));
    CHECK(!opens_with(file, size, table + 4, 0x7FFFFFFF, 4));
    spit(tmp_path, file, size / 2);                 /* cut short */
    CHECK(!comic_open(&c, tmp_path));
    spit(tmp_path, file, 40);
    CHECK(!comic_open(&c, tmp_path));

    /* a picture that is not one, or not the size it should be, is a blank:
     * the rest of the chapter is read all the same */
    copy = malloc((size_t)size);
    CHECK(copy != NULL);
    if (copy) {
        uint32_t first = peek(file + table), length = peek(file + table + 4);
        long strip1 = table + 8, whole0 = table + 21 * 8;

        memcpy(copy, file, (size_t)size);
        memset(copy + first, 0, 64);                        /* picture 0: no JPEG any more */
        memset(copy + peek(copy + strip1) + peek(copy + strip1 + 4) / 2, 0,
               peek(copy + strip1 + 4) / 2);                /* picture 1: its second half is gone */
        memcpy(copy + table + 2 * 8, file + whole0, 8);     /* picture 2 is page 1 whole: the wrong size */
        spit(tmp_path, copy, size);
        free(copy);
        (void)length;
        CHECK(comic_open(&c, tmp_path));
        tile = decode(&c, 0);
        CHECK(tile && tile->failed && tile->rows == 0);
        tile = decode(&c, 1);
        CHECK(tile != NULL);                                /* (what it shows does not matter: it ends) */
        tile = decode(&c, 2);
        CHECK(tile && tile->failed);
        tile = decode(&c, 4);
        CHECK(tile && !tile->failed && tile->rows == 272);
        CHECK(comic_idle(&c));
        comic_close(&c);
    }
    free(file);

    /* a webtoon: one strip in colour, and no whole pages */
    CHECK(comic_open(&c, PRO_TESTS "sample_webtoon/c001.pjc"));
    CHECK_INT(c.page_count, 3);
    CHECK_INT(c.strips[COMIC_TALL].h, 3 * 816);
    CHECK_INT(c.strips[COMIC_TALL].pieces, 6);
    CHECK_INT(c.strips[COMIC_WIDE].h, 3 * 1440);
    CHECK_INT(c.strips[COMIC_WIDE].pieces, 16);
    CHECK_INT(c.whole_pieces, 0);
    CHECK_INT(c.flags, COMIC_STRIP_ONLY);
    CHECK_INT(c.pages[1].y[COMIC_TALL], 816);       /* nothing between two pictures */
    CHECK_INT(c.pages[1].y[COMIC_WIDE], 1440);
    tile = decode(&c, 0);                           /* held sideways: the top of the first picture */
    CHECK(tile && tile->w == 480 && tile->rows == 272);
    if (tile) {
        pixel_t p = tile->px[68 * COMIC_PIECE_W + 422];
        CHECK(near(PIX_R(p), 40) && near(PIX_G(p), 120) && near(PIX_B(p), 140));
    }
    tile = decode(&c, 2);                           /* rows 960 to 1439: the second picture */
    if (tile) {
        pixel_t p = tile->px[204 * COMIC_PIECE_W + 457];
        CHECK(near(PIX_R(p), 230) && near(PIX_G(p), 180) && near(PIX_B(p), 90));
    }
    tile = decode(&c, 5);                           /* the last 48 rows */
    CHECK(tile && tile->w == 48 && tile->h == 272 && tile->rows == 272);
    tile = decode(&c, 6);                           /* at full width: the top of the first picture */
    CHECK(tile && tile->rows == 272);
    if (tile) {
        pixel_t p = tile->px[100 * COMIC_PIECE_W + 120];
        CHECK(near(PIX_R(p), 40) && near(PIX_G(p), 120) && near(PIX_B(p), 140));
    }
    tile = decode(&c, 6 + 6);                       /* rows 1632 to 1903: the second picture */
    if (tile) {
        pixel_t p = tile->px[100 * COMIC_PIECE_W + 360];
        CHECK(near(PIX_R(p), 230) && near(PIX_G(p), 180) && near(PIX_B(p), 90));
    }
    CHECK(comic_tile(&c, 22) == NULL);
    comic_close(&c);
}

/* Comics are on the shelf with the stories, each kind from its own folder. */
static void test_shelf(void)
{
    char label[80], path[PATH_MAX_LEN], settings[sizeof(tmp_dir) + 16];
    Settings s, back;
    Library lib;
    Book book;

    puts("the shelf");
    /* tests/ as both folders: as books it holds the sample story and the
     * catalogs' folder (two text files: read as a story dropped in by hand);
     * as comics, the two sample comics */
    library_scan(&lib, PRO_TESTS "");
    CHECK_INT(lib.count, 2);
    for (int i = 0; i < lib.count; i++) CHECK(!lib.items[i].comic);
    library_add_comics(&lib, PRO_TESTS "");
    CHECK_INT(lib.count, 4);
    if (lib.count == 4) {
        CHECK(strcmp(lib.items[0].title, "Night Tide") == 0 && lib.items[0].comic);
        CHECK_INT(lib.items[0].pages, 3);
        CHECK_INT(lib.items[0].chapters, 1);
        CHECK(strcmp(lib.items[0].dir, "sample_webtoon") == 0);
        CHECK(strcmp(lib.items[1].title, "Paper Lanterns") == 0 && lib.items[1].comic);
        CHECK_INT(lib.items[1].pages, 9);
        CHECK_INT(lib.items[1].chapters, 2);
        CHECK(strcmp(lib.items[1].author, "PSP-Journal sample") == 0);
        CHECK(!lib.items[2].comic && !lib.items[3].comic);
        CHECK(strcmp(lib.items[3].title, "The Keeper of Harrow Point") == 0);
        CHECK_INT(lib.items[3].pages, 0);
    }
    library_free(&lib);
    library_add_comics(&lib, PRO_TESTS "no_such_folder/");
    CHECK_INT(lib.count, 0);
    library_free(&lib);

    /* a comic's chapters are its .pjc files, with their pages for words */
    CHECK(book_open(&book, PRO_TESTS "", "sample_comic"));
    CHECK(book.comic && book.has_about);
    CHECK_INT(book.count, 2);
    CHECK_INT(book.words, 9);
    if (book.count == 2) {
        CHECK(strcmp(book.chapters[0].file, "c001.pjc") == 0);
        CHECK_INT(book.chapters[0].words, 6);
        CHECK_INT(book.chapters[1].words, 3);
        book_chapter_label(&book, 1, label, sizeof(label));
        CHECK(strcmp(label, "2. The River") == 0);
        book_chapter_path(&book, 1, path, sizeof(path));
        CHECK(strcmp(path, PRO_TESTS "sample_comic/c002.pjc") == 0);
        CHECK_INT(book_story_permille(&book, 1, 0), 666);       /* six of nine pages read */
    }
    book_close(&book);
    CHECK(book_open(&book, PRO_TESTS "", "sample_story"));
    CHECK(!book.comic);
    book_close(&book);

    /* how comics are shown, and which shelf the last one opened is on, are kept */
    snprintf(settings, sizeof(settings), "%ssettings.dat", tmp_dir);
    settings_defaults(&s);
    CHECK(s.comic_layout == COMIC_VERTICAL && !s.last_comic);
    /* (a story is read with the PSP held as usual until it is asked otherwise) */
    CHECK(!s.story_vertical);
    s.comic_layout = COMIC_FULL;
    s.last_comic = true;
    s.story_vertical = true;
    str_copy(s.last_story, sizeof(s.last_story), "Paper_Lanterns");
    CHECK(settings_save(&s, tmp_dir));
    settings_load(&back, tmp_dir);
    CHECK(back.comic_layout == COMIC_FULL && back.last_comic);
    CHECK(back.story_vertical);
    CHECK(strcmp(back.last_story, "Paper_Lanterns") == 0);
    CHECK_INT(back.theme, s.theme);
    s.comic_layout = COMIC_SIDE;
    CHECK(settings_save(&s, tmp_dir));
    settings_load(&back, tmp_dir);
    CHECK(back.comic_layout == COMIC_SIDE && back.last_comic);
    /* a number a later build may write there reads as the plain way */
    write_settings_byte(settings, 9, COMIC_LAYOUTS);
    write_settings_byte(settings, 10, 2);
    write_settings_byte(settings, 11, 2);
    settings_load(&back, tmp_dir);
    CHECK(back.comic_layout == COMIC_VERTICAL && !back.last_comic);
    CHECK(!back.story_vertical);
    remove(settings);
}

static void test_pro(void)
{
    test_comic();
    test_shelf();
}
