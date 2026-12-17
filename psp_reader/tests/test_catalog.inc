/*
 * The unit tests of catalogs and requests, and of removing a catalog,
 * included by test_layout.c.
 */
#include "catalog.h"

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


/* The part of test_remove that is about catalogs, in the folders it made. */
static void test_remove_catalog(const char *catalogs, const char *two, const char *top)
{
    CatalogList list;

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
}
