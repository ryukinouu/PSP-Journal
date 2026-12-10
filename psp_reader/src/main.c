/*
 * PSP-Journal - an offline e-reader for the PlayStation Portable.
 *
 * This file is the application: the screens for reading (library, chapter
 * list, reader) and for browsing (catalogs, the works of one, a work's
 * page), an options panel, and the loop that ties them to the pad.
 *
 * The screen is only redrawn when something changed.  A reader spends most
 * of its life showing a page that does not move; between button presses the
 * loop just sleeps until the next vertical blank.
 */
#ifndef SDL_MAIN_HANDLED
#define SDL_MAIN_HANDLED
#endif
#include <SDL.h>

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "catalog.h"
#include "common.h"
#include "fonts.h"
#include "gfx.h"
#include "library.h"
#include "platform.h"
#include "reader.h"
#include "save.h"
#include "ui.h"

#ifdef __PSP__
#define PIXEL_FORMAT SDL_PIXELFORMAT_BGR565     /* the PSP's native 5650 */
#define WINDOW_SCALE 1
#else
#define PIXEL_FORMAT SDL_PIXELFORMAT_RGB565
#define WINDOW_SCALE 2
#endif

#define LIST_TOP (UI_HEADER_H + 4)
#define LIB_ROW_H 44
#define LIB_ROWS  5
#define CH_ROW_H  22
#define CH_ROWS   10

#define ELLIPSIS "\xE2\x80\xA6"

/* Keep the screen awake while reading, unless nothing was pressed for this long. */
#define KEEP_AWAKE_MS (10 * 60 * 1000)
/* Quiet bookmark saves: once the page has been still this long ... */
#define AUTOSAVE_STILL_MS 4000
/* ... and at most this often. */
#define AUTOSAVE_EVERY_MS 20000

static const int text_sizes[TEXT_SIZE_COUNT] = {14, 16, 18, 20};
static const char *const text_size_names[TEXT_SIZE_COUNT] = {"Small", "Medium", "Large", "Extra large"};

enum {
    SCREEN_LOADING,
    SCREEN_LIBRARY, SCREEN_CHAPTERS, SCREEN_READER,     /* the stories on the PSP */
    SCREEN_BROWSE, SCREEN_CATALOG, SCREEN_WORK,         /* catalogs of ones that are not */
};

/* A question laid over a list, waiting for its answer. */
enum { CONFIRM_NONE, CONFIRM_STORY, CONFIRM_CATALOG };

/* A scripted run: buttons and screenshots from autotest.txt (see below). */
typedef struct {
    char *text;
    char *next;             /* the next line to run */
    uint32_t held;
    int hold, release;      /* frames left with the buttons down, then up */
    char shot[40];          /* screenshot to take this frame */
    bool active, finished;
} Script;

typedef struct {
    SDL_Window *window;
    SDL_Renderer *renderer;
    SDL_Texture *texture;

    char books_dir[PATH_MAX_LEN];
    Settings settings;
    bool settings_dirty;

    int screen;
    bool dirty;             /* the screen needs redrawing */
    bool quit;
    bool toast_shown;       /* the last frame drawn had a toast on it */
    uint32_t now;           /* this frame's time, ms */
    uint32_t frame;
    uint32_t last_input_ms;
    int clock_minute;

    Library lib;
    List lib_list;

    Book book;
    int story;              /* index of the open story in lib */
    List ch_list;
    int ch_special;         /* rows above the chapters: "continue", "about" */
    Bookmark mark;
    bool has_mark;

    Reader reader;
    int chapter;            /* chapter being read, or -1 for the about page */
    int last_target;
    uint32_t last_move_ms;
    uint32_t last_save_ms;
    int pending_dir;        /* a chapter change waiting for its confirming press */
    uint32_t pending_until;

    /* browsing: catalogs made by the downloader, and what was asked for */
    char catalog_dir[PATH_MAX_LEN];
    CatalogList catalogs;
    List cat_list;
    Catalog catalog;        /* the open one */
    List work_list;
    int work;               /* index of the work whose page is open */
    Requests requests;      /* requests.txt */

    bool options_open;
    int options_sel;
    int confirm;            /* CONFIRM_*: "Remove this story?" about the selected row */

    Script script;
    FILE *log;              /* scripted runs: shots/log.txt, everything that happened */
    FILE *states;           /* scripted runs: shots/states.txt, the screen at each shot */
} App;

static App app;

static void present(App *a);

/* ---- logging (autotest runs only) ---------------------------------------- */

static void app_log(App *a, const char *fmt, ...)
{
    va_list args;

    if (!a->log) return;
    va_start(args, fmt);
    vfprintf(a->log, fmt, args);
    va_end(args);
    fputc('\n', a->log);
    fflush(a->log);
}

/* ---- autotest ------------------------------------------------------------ */

/*
 * If autotest.txt sits next to the app, it drives the app instead of the
 * pad, one command per line:
 *
 *     tap cross          press and release a button
 *     hold down 45       keep a button down for 45 frames
 *     wait 30            do nothing for 30 frames
 *     shot library       save shots/library.bmp
 *     quit               leave (also happens at the end of the file)
 *
 * Time is simulated (16 ms per frame) so runs are repeatable.  This is how
 * the screenshots in the README are made, on an emulator and in CI alike.
 */
static void script_load(Script *sc, const char *root)
{
    char path[PATH_MAX_LEN];
    FILE *fp;

    memset(sc, 0, sizeof(*sc));
    path_join(path, sizeof(path), root, "autotest.txt");
    fp = path[0] ? fopen(path, "rb") : NULL;
    if (!fp) return;
    sc->text = malloc(16384);
    if (sc->text) {
        size_t n = fread(sc->text, 1, 16383, fp);
        sc->text[n] = '\0';
        sc->next = sc->text;
        sc->active = true;
    }
    fclose(fp);
}

static void script_step(Script *sc)
{
    sc->shot[0] = '\0';
    if (sc->hold > 0) {
        sc->hold--;
        return;
    }
    sc->held = 0;
    if (sc->release > 0) {
        sc->release--;
        return;
    }

    while (*sc->next) {
        char line[96], cmd[16] = "", arg[48] = "";
        int count = 0;
        char *eol = strchr(sc->next, '\n');
        size_t len = eol ? (size_t)(eol - sc->next) : strlen(sc->next);
        size_t keep = MIN(len, sizeof(line) - 1);

        memcpy(line, sc->next, keep);
        line[keep] = '\0';
        sc->next += len + (eol ? 1 : 0);

        if (sscanf(line, "%15s %47s %d", cmd, arg, &count) < 1 || cmd[0] == '#') continue;
        if (strcmp(cmd, "tap") == 0) {
            sc->held = input_button_named(arg);
            sc->hold = 1;
            sc->release = 2;
            return;
        }
        if (strcmp(cmd, "hold") == 0) {
            sc->held = input_button_named(arg);
            sc->hold = MAX(count, 1) - 1;
            sc->release = 2;
            return;
        }
        if (strcmp(cmd, "wait") == 0) {
            sc->release = MAX(atoi(arg), 1) - 1;
            return;
        }
        if (strcmp(cmd, "shot") == 0) {
            str_copy(sc->shot, sizeof(sc->shot), arg);
            return;
        }
        if (strcmp(cmd, "quit") == 0) break;
    }
    sc->finished = true;
}

static void appendf(char *out, size_t cap, const char *fmt, ...)
{
    size_t used = strlen(out);
    va_list args;

    if (used + 1 >= cap) return;
    va_start(args, fmt);
    vsnprintf(out + used, cap - used, fmt, args);
    va_end(args);
}

/* ", name" in lower case: how the record of a scripted run names a theme or a font. */
static void append_name(char *out, size_t cap, const char *name)
{
    size_t used = strlen(out);

    appendf(out, cap, ", %s", name);
    for (char *p = out + used; *p; p++) {
        if (*p >= 'A' && *p <= 'Z') *p = (char)(*p - 'A' + 'a');
    }
}

static bool is_requested(const App *a, const CatalogWork *w)
{
    return requests_find(&a->requests, w->id) >= 0;
}

static bool is_on_psp(const App *a, const CatalogWork *w)
{
    return library_find_work(&a->lib, w->id) >= 0;
}

static const char *work_state(const App *a, const CatalogWork *w)
{
    return is_requested(a, w) ? "requested" : is_on_psp(a, w) ? "on PSP" : "not requested";
}

/* Where the reading view is in its text (see describe_screen). */
static void describe_position(const App *a, bool exact, char *out, size_t cap)
{
    int page = 0, total = 0;

    if (exact) {
        reader_pages(&a->reader, &page, &total);
        appendf(out, cap, ", page %d of %d, y %d, byte %u", page, total, a->reader.target,
                (unsigned)reader_offset(&a->reader));
    } else {
        appendf(out, cap, ", %s", reader_at_start(&a->reader) ? "start"
                                  : reader_at_end(&a->reader) ? "end" : "middle");
    }
}

/*
 * What is on screen, in words, so that a scripted run can be checked without
 * looking at the pictures.  With `exact`, the reading position is given in
 * pages, pixels and bytes; without, only as start / middle / end, which does
 * not depend on where a particular font build happens to break the lines.
 */
static void describe_screen(const App *a, bool exact, char *out, size_t cap)
{
    const char *toast = ui_toast_text(a->now);

    out[0] = '\0';
    switch (a->screen) {
    case SCREEN_LIBRARY:
        if (a->lib.count == 0)
            appendf(out, cap, "library, no stories");
        else
            appendf(out, cap, "library, row %d of %d", a->lib_list.sel + 1, a->lib_list.count);
        break;
    case SCREEN_CHAPTERS:
        appendf(out, cap, "chapter list, row %d of %d", a->ch_list.sel + 1, a->ch_list.count);
        if (a->has_mark)
            appendf(out, cap, ", bookmark in chapter %d", (int)a->mark.chapter + 1);
        else
            appendf(out, cap, ", no bookmark");
        break;
    case SCREEN_READER:
        if (a->chapter < 0)
            appendf(out, cap, "about page");
        else
            appendf(out, cap, "chapter %d", a->chapter + 1);
        describe_position(a, exact, out, cap);
        appendf(out, cap, ", %d px", text_sizes[a->settings.text_size]);
        append_name(out, cap, font_family_name(a->settings.family));
        break;
    case SCREEN_BROWSE:
        if (a->catalogs.count == 0)
            appendf(out, cap, "browse, no catalogs");
        else
            appendf(out, cap, "browse, row %d of %d", a->cat_list.sel + 1, a->cat_list.count);
        appendf(out, cap, ", %d requested", a->requests.count);
        break;
    case SCREEN_CATALOG:
        appendf(out, cap, "catalog, row %d of %d (%s), %d requested", a->work_list.sel + 1,
                a->work_list.count, work_state(a, &a->catalog.works[a->work_list.sel]),
                a->requests.count);
        break;
    case SCREEN_WORK:
        appendf(out, cap, "work %d of %d (%s)", a->work + 1, a->catalog.count,
                work_state(a, &a->catalog.works[a->work]));
        describe_position(a, exact, out, cap);
        appendf(out, cap, ", %d px", text_sizes[a->settings.text_size]);
        append_name(out, cap, font_family_name(a->settings.family));
        break;
    default:
        appendf(out, cap, "loading");
        break;
    }
    append_name(out, cap, theme.name);
    if (a->options_open) appendf(out, cap, ", options open");
    if (a->confirm == CONFIRM_STORY) appendf(out, cap, ", asking to remove the story");
    if (a->confirm == CONFIRM_CATALOG) appendf(out, cap, ", asking to remove the catalog");
    if (toast) appendf(out, cap, ", toast \"%s\"", toast);
}

static void save_shot(App *a, const Canvas *c)
{
    char dir[PATH_MAX_LEN], name[64], path[PATH_MAX_LEN], what[240];

    path_join(dir, sizeof(dir), platform_root(), "shots/");
    snprintf(name, sizeof(name), "%s.bmp", a->script.shot);
    path_join(path, sizeof(path), dir, name);
    if (path[0] && gfx_save_bmp(c, path)) {
        describe_screen(a, true, what, sizeof(what));
        app_log(a, "shot %s: %s (frame %u, heap %ld, glyphs %d)", name, what, (unsigned)a->frame,
                platform_heap_used(), fonts_cached_glyphs());
    }
    /* states.txt is what tests compare: see tests/autotest.expected */
    if (a->states) {
        describe_screen(a, false, what, sizeof(what));
        fprintf(a->states, "%s: %s\n", a->script.shot, what);
        fflush(a->states);
    }
}

/* ---- settings ------------------------------------------------------------ */

static bool apply_fonts(App *a)
{
    uint32_t started = SDL_GetTicks(), opened;
    bool ok = fonts_set_reading(a->settings.family, text_sizes[a->settings.text_size]);

    opened = SDL_GetTicks();
    reader_configure(&a->reader);
    if (ok && a->reader.open) ok = reader_relayout(&a->reader);
    a->last_target = a->reader.target;
    app_log(a, "fonts: %s at %d px, opened in %u ms, laid out in %u ms, heap %ld",
            font_family_name(a->settings.family), text_sizes[a->settings.text_size],
            (unsigned)(opened - started), (unsigned)(SDL_GetTicks() - opened), platform_heap_used());
    return ok;
}

/* Any step along the themes, in either direction; after the last comes the first. */
static void set_theme(App *a, int id)
{
    id = (id % THEME_COUNT + THEME_COUNT) % THEME_COUNT;
    a->settings.theme = id;
    a->settings_dirty = true;
    ui_set_theme(id);
    a->dirty = true;
}

/* Write the settings if they changed.  Not during a scripted run: that
 * starts from the defaults and leaves the user's choices alone. */
static void store_settings(App *a)
{
    if (a->settings_dirty && !a->script.active) settings_save(&a->settings, platform_root());
    a->settings_dirty = false;
}

/* Apply a change of text size or font to the open chapter.  Laying it out
 * again reads the file, which can fail (the Memory Stick was pulled): then
 * there is no chapter to show any more. */
static void refresh_fonts(App *a)
{
    a->settings_dirty = true;
    a->dirty = true;
    if (apply_fonts(a) || a->reader.open) return;
    if (a->screen == SCREEN_READER) {
        a->screen = SCREEN_CHAPTERS;
        a->options_open = false;
        ui_toast("This chapter could not be opened", a->now, 2500);
    } else if (a->screen == SCREEN_WORK) {
        a->screen = SCREEN_CATALOG;
        a->options_open = false;
        ui_toast("This page could not be opened", a->now, 2500);
    }
}

static void set_text_size(App *a, int size)
{
    a->settings.text_size = (size + TEXT_SIZE_COUNT) % TEXT_SIZE_COUNT;
    refresh_fonts(a);
}

static void set_family(App *a, int family)
{
    a->settings.family = family;
    refresh_fonts(a);
}

/* ---- stories and chapters ------------------------------------------------ */

/* Write the reading position to the story's save.dat. */
static void save_progress(App *a, bool announce)
{
    Bookmark m;

    if (a->screen != SCREEN_READER || !a->reader.open) return;
    if (a->chapter < 0) {
        if (announce) ui_toast("Bookmarks are kept for chapters", a->now, 1800);
        a->dirty = true;
        return;
    }
    m.chapter = a->chapter;
    m.offset = reader_offset(&a->reader);
    m.chapter_permille = reader_permille(&a->reader);
    m.story_permille = book_story_permille(&a->book, m.chapter, m.chapter_permille);
    a->last_save_ms = a->now;

    if (!announce && a->has_mark && a->mark.chapter == m.chapter && a->mark.offset == m.offset)
        return;                         /* nothing new to write */
    if (save_write(a->book.dir, &m)) {
        a->mark = m;
        a->has_mark = true;
        if (announce) ui_toast("Progress saved", a->now, 1400);
    } else if (announce) {
        ui_toast("Could not save progress", a->now, 2500);
    }
    if (announce) a->dirty = true;
}

static bool open_story(App *a, int index)
{
    const Story *st = &a->lib.items[index];

    if (!book_open(&a->book, a->books_dir, st->dir)) {
        ui_toast("This story could not be opened", a->now, 2500);
        return false;
    }
    a->story = index;
    a->has_mark = save_read(a->book.dir, &a->mark);
    if (a->has_mark && a->mark.chapter >= a->book.count) {
        /* the story was re-downloaded with fewer chapters */
        a->mark.chapter = a->book.count - 1;
        a->mark.offset = 0;
    }
    a->ch_special = a->book.has_about ? 2 : 1;
    list_reset(&a->ch_list, a->ch_special + a->book.count, 0, CH_ROWS);
    if (strcmp(a->settings.last_story, st->dir) != 0) {
        str_copy(a->settings.last_story, sizeof(a->settings.last_story), st->dir);
        a->settings_dirty = true;
    }
    a->screen = SCREEN_CHAPTERS;
    return true;
}

static void close_story(App *a)
{
    Story *st = &a->lib.items[a->story];

    st->has_mark = a->has_mark;         /* the library shows fresh progress */
    st->mark = a->mark;
    book_close(&a->book);
    a->screen = SCREEN_LIBRARY;
}

/* Open chapter `chapter` (-1: the about page) at byte `offset`. */
static bool open_chapter(App *a, int chapter, uint32_t offset, bool at_end)
{
    char path[PATH_MAX_LEN];
    Uint32 started;
    bool opened;

    if (chapter < 0)
        path_join(path, sizeof(path), a->book.dir, "about.txt");
    else
        book_chapter_path(&a->book, chapter, path, sizeof(path));

    /* indexing a long chapter takes a moment on real hardware: say so first */
    ui_toast("Opening" ELLIPSIS, a->now, 60000);
    present(a);
    ui_toast_clear();

    started = SDL_GetTicks();
    opened = path[0] && reader_open(&a->reader, path, offset, at_end);
    /* that may have taken seconds: messages are timed from now, not from the
     * start of the frame (a scripted run keeps its own clock) */
    if (!a->script.active) a->now = SDL_GetTicks();
    if (!opened) {
        ui_toast("This chapter could not be opened", a->now, 2500);
        if (a->screen == SCREEN_READER) a->screen = SCREEN_CHAPTERS;
        a->dirty = true;
        return false;
    }
    app_log(a, "open %s: %d lines, %u px, %u ms, heap %ld", path, a->reader.layout.count,
            (unsigned)a->reader.layout.height, (unsigned)(SDL_GetTicks() - started),
            platform_heap_used());

    a->chapter = chapter;
    a->screen = SCREEN_READER;
    a->pending_dir = 0;
    a->last_target = a->reader.target;
    a->last_move_ms = a->now;
    a->last_save_ms = a->now;
    a->dirty = true;
    if (a->reader.layout.truncated)
        ui_toast("Very long chapter: only the first part is shown", a->now, 3000);
    return true;
}

static void leave_chapter(App *a)
{
    int row = a->chapter < 0 ? 1 : a->ch_special + a->chapter;

    save_progress(a, false);
    reader_close(&a->reader);
    a->screen = SCREEN_CHAPTERS;
    list_reset(&a->ch_list, a->ch_list.count, row, CH_ROWS);
    a->dirty = true;
}

/*
 * Move to the next or previous chapter.  A single stray press must not lose
 * your page, so the first press only asks; a second one within a couple of
 * seconds goes.  Returns true if the chapter changed.
 */
static bool change_chapter(App *a, int dir, bool land_at_end)
{
    int next = a->chapter + dir;

    a->dirty = true;
    if (a->chapter < 0) return false;   /* the about page is not part of the sequence */
    if (next < 0 || next >= a->book.count) {
        ui_toast(dir > 0 ? "You have reached the end of the story" : "This is the first chapter",
                 a->now, 1800);
        a->pending_dir = 0;
        return false;
    }
    if (a->pending_dir != dir || (int32_t)(a->pending_until - a->now) <= 0) {
        a->pending_dir = dir;
        a->pending_until = a->now + 2500;
        ui_toast(dir > 0 ? "Press again for the next chapter" : "Press again for the previous chapter",
                 a->now, 2500);
        return false;
    }
    a->pending_dir = 0;
    save_progress(a, false);            /* in case the next chapter cannot be opened */
    if (!open_chapter(a, next, 0, land_at_end)) return false;
    save_progress(a, false);            /* the bookmark follows you into the new chapter */
    return true;
}

/* ---- browsing ------------------------------------------------------------ */

/* List the catalogs the downloader put next to books/. */
static void open_browse(App *a)
{
    catalog_list_free(&a->catalogs);
    catalog_list_scan(&a->catalogs, a->catalog_dir);
    list_reset(&a->cat_list, a->catalogs.count, a->cat_list.sel, LIB_ROWS);
    app_log(a, "browse: %d catalogs in %s", a->catalogs.count, a->catalog_dir);
    a->screen = SCREEN_BROWSE;
    a->dirty = true;
}

static bool open_catalog(App *a, int index)
{
    const CatalogInfo *info = &a->catalogs.items[index];
    Uint32 started;
    bool opened;

    /* a long catalog takes a moment to read on real hardware: say so first */
    ui_toast("Opening" ELLIPSIS, a->now, 60000);
    present(a);
    ui_toast_clear();

    started = SDL_GetTicks();
    opened = catalog_open(&a->catalog, a->catalog_dir, info->file);
    if (!a->script.active) a->now = SDL_GetTicks();
    a->dirty = true;
    if (!opened || a->catalog.count == 0) {
        catalog_close(&a->catalog);
        ui_toast(opened ? "This catalog is empty" : "This catalog could not be opened", a->now, 2500);
        return false;
    }
    app_log(a, "catalog %s: %d works, %u ms, heap %ld", info->file, a->catalog.count,
            (unsigned)(SDL_GetTicks() - started), platform_heap_used());
    list_reset(&a->work_list, a->catalog.count, 0, LIB_ROWS);
    a->screen = SCREEN_CATALOG;
    return true;
}

static void close_catalog(App *a)
{
    catalog_close(&a->catalog);
    a->screen = SCREEN_BROWSE;
    a->dirty = true;
}

/* Show a work's page: that part of the catalog file, in the reading view. */
static bool open_work(App *a, int index)
{
    const CatalogWork *w = &a->catalog.works[index];

    a->dirty = true;
    if (!reader_open_range(&a->reader, a->catalog.path, w->page_start, w->page_end, 0, false)) {
        ui_toast("This page could not be opened", a->now, 2500);
        a->screen = SCREEN_CATALOG;
        return false;
    }
    app_log(a, "work %u: bytes %u-%u, %d lines", (unsigned)w->id, (unsigned)w->page_start,
            (unsigned)w->page_end, a->reader.layout.count);
    a->work = index;
    a->screen = SCREEN_WORK;
    a->last_target = a->reader.target;
    return true;
}

static void leave_work(App *a)
{
    reader_close(&a->reader);
    a->screen = SCREEN_CATALOG;
    list_reset(&a->work_list, a->catalog.count, a->work, LIB_ROWS);
    a->dirty = true;
}

/* The work before or after the one on screen.  Returns true if it changed. */
static bool step_work(App *a, int dir)
{
    int next = a->work + dir;

    if (next < 0 || next >= a->catalog.count) {
        ui_toast(dir > 0 ? "This is the last work in the catalog" : "This is the first work in the catalog",
                 a->now, 1500);
        a->dirty = true;
        return false;
    }
    return open_work(a, next);
}

/*
 * Ask for a work, or take the request back.  The list is written to
 * requests.txt at once, so it survives whatever happens next; the
 * downloader reads it the next time the PSP is connected.
 */
static void toggle_request(App *a, int index)
{
    const CatalogWork *w = &a->catalog.works[index];
    int change = requests_toggle(&a->requests, w->id, w->title);

    a->dirty = true;
    if (change == 0) {
        ui_toast("Your list of requests is full", a->now, 2500);
    } else if (!requests_save(&a->requests)) {
        requests_toggle(&a->requests, w->id, w->title);     /* nothing was written: as it was */
        ui_toast("Could not save your request", a->now, 2500);
    } else {
        ui_toast(change > 0 ? "Added to your requests" : "Removed from your requests", a->now, 1500);
    }
}

/* ---- removing ------------------------------------------------------------ */

/*
 * Delete the story in row `index` of the library from the Memory Stick,
 * bookmark and all.  Asked for with START and confirmed (see handle_confirm).
 */
static void remove_story(App *a, int index)
{
    char dir[sizeof(a->lib.items[0].dir)];
    Uint32 started;
    bool gone;

    str_copy(dir, sizeof(dir), a->lib.items[index].dir);
    /* a long story is hundreds of files, which takes a moment: say so first */
    ui_toast("Removing" ELLIPSIS, a->now, 60000);
    present(a);
    ui_toast_clear();

    started = SDL_GetTicks();
    gone = library_delete_story(a->books_dir, dir);
    if (!a->script.active) a->now = SDL_GetTicks();
    app_log(a, "remove story %s: %s, %u ms", dir, gone ? "gone" : "not all of it could be deleted",
            (unsigned)(SDL_GetTicks() - started));
    if (gone) {
        library_remove(&a->lib, index);
        ui_toast("Story removed", a->now, 1500);
    } else {
        /* some of it may be gone: show what is there now */
        library_free(&a->lib);
        library_scan(&a->lib, a->books_dir);
        ui_toast("This story could not be removed", a->now, 2500);
    }
    list_reset(&a->lib_list, a->lib.count, index, LIB_ROWS);
    a->dirty = true;
}

/* The same for the catalog in row `index` of Browse.  What was asked for
 * from it stays asked for. */
static void remove_catalog(App *a, int index)
{
    char file[sizeof(a->catalogs.items[0].file)];
    bool gone;

    str_copy(file, sizeof(file), a->catalogs.items[index].file);
    gone = catalog_delete(a->catalog_dir, file);
    app_log(a, "remove catalog %s: %s", file, gone ? "gone" : "could not be deleted");
    catalog_list_free(&a->catalogs);
    catalog_list_scan(&a->catalogs, a->catalog_dir);
    list_reset(&a->cat_list, a->catalogs.count, index, LIB_ROWS);
    ui_toast(gone ? "Catalog removed" : "This catalog could not be removed", a->now, gone ? 1500 : 2500);
    a->dirty = true;
}

/* ---- input --------------------------------------------------------------- */

/* "Remove this story?": X removes, anything that means "back" keeps it. */
static void handle_confirm(App *a, const Input *in)
{
    int what = a->confirm;

    if (in->pressed & (BTN_CIRCLE | BTN_START | BTN_SELECT)) {
        a->confirm = CONFIRM_NONE;
        a->dirty = true;
        return;
    }
    if (!(in->pressed & BTN_CROSS)) return;
    a->confirm = CONFIRM_NONE;
    if (what == CONFIRM_STORY && a->lib.count > 0)
        remove_story(a, a->lib_list.sel);
    else if (what == CONFIRM_CATALOG && a->catalogs.count > 0)
        remove_catalog(a, a->cat_list.sel);
    a->dirty = true;
}

static void handle_library(App *a, const Input *in)
{
    if (list_input(&a->lib_list, in->pressed, in->repeat, LIB_ROWS)) a->dirty = true;
    if (in->pressed & BTN_SQUARE) {
        open_browse(a);
        return;
    }
    if ((in->pressed & BTN_START) && a->lib.count > 0) {
        a->confirm = CONFIRM_STORY;
        a->dirty = true;
        return;
    }
    if ((in->pressed & BTN_CROSS) && a->lib.count > 0) {
        open_story(a, a->lib_list.sel);
        a->dirty = true;
    }
}

static void handle_browse(App *a, const Input *in)
{
    if (list_input(&a->cat_list, in->pressed, in->repeat, LIB_ROWS)) a->dirty = true;
    if (in->pressed & BTN_CIRCLE) {
        catalog_list_free(&a->catalogs);
        a->screen = SCREEN_LIBRARY;
        a->dirty = true;
        return;
    }
    if ((in->pressed & BTN_START) && a->catalogs.count > 0) {
        a->confirm = CONFIRM_CATALOG;
        a->dirty = true;
        return;
    }
    if ((in->pressed & BTN_CROSS) && a->catalogs.count > 0) open_catalog(a, a->cat_list.sel);
}

static void handle_catalog(App *a, const Input *in)
{
    if (list_input(&a->work_list, in->pressed, in->repeat, LIB_ROWS)) a->dirty = true;
    if (in->pressed & BTN_CIRCLE) {
        close_catalog(a);
        return;
    }
    if (in->pressed & BTN_SQUARE) toggle_request(a, a->work_list.sel);
    if (in->pressed & BTN_CROSS) open_work(a, a->work_list.sel);
}

static void handle_work(App *a, const Input *in)
{
    Reader *r = &a->reader;
    uint32_t fresh = in->pressed;

    if (fresh & BTN_CIRCLE) {
        leave_work(a);
        return;
    }
    if (fresh & BTN_CROSS) toggle_request(a, a->work);
    if (fresh & BTN_SQUARE) {
        set_text_size(a, a->settings.text_size + 1);
        if (a->screen != SCREEN_WORK) return;       /* the page could not be laid out again */
        ui_toast(text_size_names[a->settings.text_size], a->now, 1200);
    }
    if ((fresh & BTN_RIGHT) && step_work(a, +1)) return;
    if ((fresh & BTN_LEFT) && step_work(a, -1)) return;

    if (in->repeat & BTN_DOWN) reader_step(r, +1);
    if (in->repeat & BTN_UP) reader_step(r, -1);
    if (in->repeat & BTN_R) reader_page(r, +1);
    if (in->repeat & BTN_L) reader_page(r, -1);
    reader_analog(r, in->analog_y);
}

static void handle_chapters(App *a, const Input *in)
{
    if (list_input(&a->ch_list, in->pressed, in->repeat, CH_ROWS)) a->dirty = true;
    if (in->pressed & BTN_CIRCLE) {
        close_story(a);
        a->dirty = true;
        return;
    }
    if (in->pressed & BTN_CROSS) {
        int row = a->ch_list.sel;

        if (row == 0) {
            /* continue where the bookmark is, or start at the beginning */
            if (a->has_mark)
                open_chapter(a, a->mark.chapter, a->mark.offset, false);
            else
                open_chapter(a, 0, 0, false);
        } else if (row < a->ch_special) {
            open_chapter(a, -1, 0, false);
        } else {
            int chapter = row - a->ch_special;
            bool marked = a->has_mark && a->mark.chapter == chapter;
            open_chapter(a, chapter, marked ? a->mark.offset : 0, false);
        }
    }
}

static void handle_reader(App *a, const Input *in)
{
    Reader *r = &a->reader;
    uint32_t fresh = in->pressed;
    bool moved = false;

    if (fresh & BTN_CIRCLE) {
        leave_chapter(a);
        return;
    }
    if (fresh & BTN_START) save_progress(a, true);
    if (fresh & BTN_SQUARE) {
        set_text_size(a, a->settings.text_size + 1);
        ui_toast(text_size_names[a->settings.text_size], a->now, 1200);
    }

    /* at either end of the chapter, the same buttons carry on into the next one */
    if (in->repeat & BTN_DOWN) {
        if (reader_step(r, +1)) moved = true;
        else if ((fresh & BTN_DOWN) && change_chapter(a, +1, false)) return;
    }
    if (in->repeat & BTN_UP) {
        if (reader_step(r, -1)) moved = true;
        else if ((fresh & BTN_UP) && change_chapter(a, -1, true)) return;
    }
    if (in->repeat & (BTN_R | BTN_CROSS)) {
        if (reader_page(r, +1)) moved = true;
        else if ((fresh & (BTN_R | BTN_CROSS)) && change_chapter(a, +1, false)) return;
    }
    if (in->repeat & BTN_L) {
        if (reader_page(r, -1)) moved = true;
        else if ((fresh & BTN_L) && change_chapter(a, -1, true)) return;
    }
    if ((fresh & BTN_RIGHT) && change_chapter(a, +1, false)) return;
    if ((fresh & BTN_LEFT) && change_chapter(a, -1, false)) return;

    reader_analog(r, in->analog_y);
    if (moved) a->pending_dir = 0;
}

static void handle_options(App *a, const Input *in)
{
    int dir = (in->pressed & (BTN_RIGHT | BTN_CROSS)) ? 1 : (in->pressed & BTN_LEFT) ? -1 : 0;

    if (in->pressed & (BTN_CIRCLE | BTN_SELECT | BTN_START)) {
        a->options_open = false;
        a->dirty = true;
        return;
    }
    if (in->repeat & BTN_UP) a->options_sel = (a->options_sel + 2) % 3;
    if (in->repeat & BTN_DOWN) a->options_sel = (a->options_sel + 1) % 3;
    if (dir) {
        switch (a->options_sel) {
        case 0: set_theme(a, a->settings.theme + dir); break;
        case 1: set_text_size(a, a->settings.text_size + dir); break;
        default: set_family(a, (a->settings.family + dir + FAMILY_COUNT) % FAMILY_COUNT); break;
        }
    }
    if (in->repeat) a->dirty = true;
}

static void handle_input(App *a, const Input *in)
{
    if (a->screen == SCREEN_LOADING) return;
    if (a->options_open) {
        handle_options(a, in);
        return;
    }
    if (a->confirm) {
        handle_confirm(a, in);
        return;
    }
    if (in->pressed & BTN_TRIANGLE) {
        /* there are a good few: say which one this is */
        set_theme(a, a->settings.theme + 1);
        ui_toast(theme.name, a->now, 1000);
    }
    if (in->pressed & BTN_SELECT) {
        a->options_open = true;
        a->options_sel = 0;
        a->dirty = true;
        return;
    }
    switch (a->screen) {
    case SCREEN_LIBRARY: handle_library(a, in); break;
    case SCREEN_CHAPTERS: handle_chapters(a, in); break;
    case SCREEN_READER: handle_reader(a, in); break;
    case SCREEN_BROWSE: handle_browse(a, in); break;
    case SCREEN_CATALOG: handle_catalog(a, in); break;
    case SCREEN_WORK: handle_work(a, in); break;
    default: break;
    }
}

/* ---- drawing ------------------------------------------------------------- */

/* The highlight behind the selected row of a list of tall rows. */
static void draw_row_selection(Canvas *c, int y)
{
    ui_select(c, 6, y, SCREEN_W - 14, LIB_ROW_H - 2, 8);
}

static void draw_library(App *a, Canvas *c)
{
    static const Hint hints[] = {
        {GLYPH_CROSS, "Open"}, {GLYPH_SQUARE, "Browse"}, {"START", "Remove"},
        {GLYPH_TRIANGLE, "Theme"}, {"SELECT", "Options"}, {"HOME", "Quit"},
    };
    static const Hint empty_hints[] = {
        {GLYPH_SQUARE, "Browse"}, {GLYPH_TRIANGLE, "Theme"}, {"SELECT", "Options"}, {"HOME", "Quit"},
    };
    char buf[240], count[24];

    if (a->lib.count == 0) {
        /* say where stories are kept as their owner finds it on the Memory
         * Stick: the app's own folder, whatever it is called there */
        const char *place = strstr(a->books_dir, ":/");

        snprintf(buf, sizeof(buf), "%.200s on the Memory Stick.", place ? place + 2 : a->books_dir);
        ui_header_home(c, NULL);
        ui_app_tile(c, SCREEN_W / 2 - 16, 54, 32);
        ui_message(c, "No stories yet",
                   "Connect the PSP to your computer by USB and download",
                   "stories with " APP_NAME " there. They are kept in", buf);
        ui_footer(c, empty_hints, ARRAY_LEN(empty_hints));
        return;
    }

    snprintf(buf, sizeof(buf), "%d %s", a->lib.count, a->lib.count == 1 ? "story" : "stories");
    ui_header_home(c, buf);

    for (int row = 0; row < LIB_ROWS; row++) {
        int i = a->lib_list.top + row;
        int y = LIST_TOP + row * LIB_ROW_H;
        int right = SCREEN_W - 18;
        const Story *st;
        size_t n;

        if (i >= a->lib.count) break;
        st = &a->lib.items[i];
        if (i == a->lib_list.sel) draw_row_selection(c, y);

        /* line 1: title, and how far through the story you are */
        if (st->has_mark) {
            snprintf(buf, sizeof(buf), "%d%%", st->mark.story_permille / 10);
            ui_text_right(c, FONT_UI_SMALL, right, y + 17, buf, theme.accent);
            right -= text_width(FONT_UI_SMALL, buf, -1) + 10;
        }
        ui_text_fit(c, FONT_UI_BOLD, 18, y + 17, right - 18, st->title, theme.text);

        /* line 2: author, chapters, words */
        buf[0] = '\0';
        if (st->author[0]) snprintf(buf, sizeof(buf), "%s  " GLYPH_MIDDOT "  ", st->author);
        n = strlen(buf);
        if (st->has_mark && st->chapters > 0)
            snprintf(buf + n, sizeof(buf) - n, "Chapter %d of %d", st->mark.chapter + 1, st->chapters);
        else
            snprintf(buf + n, sizeof(buf) - n, "%d %s", st->chapters, st->chapters == 1 ? "chapter" : "chapters");
        if (st->words > 0) {
            n = strlen(buf);
            ui_format_count(st->words, count, sizeof(count));
            snprintf(buf + n, sizeof(buf) - n, "  " GLYPH_MIDDOT "  %s words", count);
        }
        ui_text_fit(c, FONT_UI_SMALL, 18, y + 32, SCREEN_W - 36, buf, theme.dim);

        if (st->has_mark)
            ui_progress(c, 18, y + 36, SCREEN_W - 36, 3, st->mark.story_permille, theme.accent);
    }
    ui_scrollbar(c, LIST_TOP, LIB_ROWS * LIB_ROW_H, a->lib.count, a->lib_list.top, LIB_ROWS);
    ui_footer(c, hints, ARRAY_LEN(hints));
}

static void draw_chapters(App *a, Canvas *c)
{
    static const Hint hints[] = {
        {GLYPH_CROSS, "Read"}, {GLYPH_CIRCLE, "Library"}, {"L/R", "Page"},
        {GLYPH_TRIANGLE, "Theme"}, {"SELECT", "Options"},
    };
    char buf[240], label[200];

    ui_header(c, a->book.title, a->book.author);

    for (int row = 0; row < CH_ROWS; row++) {
        int i = a->ch_list.top + row;
        int y = LIST_TOP + row * CH_ROW_H;
        int baseline = y + 15;
        int right = SCREEN_W - 18;

        if (i >= a->ch_list.count) break;
        if (i == a->ch_list.sel) ui_select(c, 6, y, SCREEN_W - 14, CH_ROW_H - 1, 6);

        if (i == 0) {
            int x;
            if (!a->has_mark) {
                ui_text(c, FONT_UI_BOLD, 18, baseline, "Start reading", theme.accent);
                continue;
            }
            x = ui_text(c, FONT_UI_BOLD, 18, baseline, "Continue reading", theme.accent);
            book_chapter_label(&a->book, a->mark.chapter, label, sizeof(label));
            snprintf(buf, sizeof(buf), "%d%%", a->mark.chapter_permille / 10);
            ui_text_right(c, FONT_UI_SMALL, right, baseline, buf, theme.dim);
            right -= text_width(FONT_UI_SMALL, buf, -1) + 10;
            ui_text_fit(c, FONT_UI_SMALL, x + 12, baseline, right - x - 12, label, theme.dim);
        } else if (i < a->ch_special) {
            ui_text(c, FONT_UI, 18, baseline, "About this story", theme.text);
        } else {
            int chapter = i - a->ch_special;
            bool marked = a->has_mark && a->mark.chapter == chapter;

            if (marked) {
                /* a bar at the row's edge, clear of the chapter number */
                gfx_fill_rect(c, 9, y + 5, 3, CH_ROW_H - 11, theme.accent);
                snprintf(buf, sizeof(buf), "%d%%", a->mark.chapter_permille / 10);
            } else if (a->book.chapters[chapter].words > 0) {
                char count[24];
                ui_format_count(a->book.chapters[chapter].words, count, sizeof(count));
                snprintf(buf, sizeof(buf), "%s words", count);
            } else {
                buf[0] = '\0';
            }
            ui_text_right(c, FONT_UI_SMALL, right, baseline, buf, marked ? theme.accent : theme.dim);
            right -= text_width(FONT_UI_SMALL, buf, -1) + 12;
            book_chapter_label(&a->book, chapter, label, sizeof(label));
            ui_text_fit(c, FONT_UI, 18, baseline, right - 18, label, theme.text);
        }
    }
    ui_scrollbar(c, LIST_TOP, CH_ROWS * CH_ROW_H, a->ch_list.count, a->ch_list.top, CH_ROWS);
    ui_footer(c, hints, ARRAY_LEN(hints));
}

static void draw_reader(App *a, Canvas *c)
{
    char left[200], right[80], status[32];
    int top = SCREEN_H - READER_FOOTER_H;
    int baseline = SCREEN_H - 4;
    int page, total, x;

    if (a->reader.layout.count == 0)
        ui_message(c, "This chapter is empty", NULL, NULL, NULL);
    reader_draw(&a->reader, c);

    /* a quiet status line: where you are, the time, the battery */
    gfx_fill_rect(c, 0, top, SCREEN_W, READER_FOOTER_H, theme.bg);
    ui_progress(c, 0, top, SCREEN_W, 1, reader_permille(&a->reader), theme.accent);

    reader_pages(&a->reader, &page, &total);
    ui_status(status, sizeof(status));
    snprintf(right, sizeof(right), "%d / %d      %s", page, total, status);
    x = SCREEN_W - 10 - text_width(FONT_UI_SMALL, right, -1);
    ui_text(c, FONT_UI_SMALL, x, baseline, right, theme.dim);

    if (a->chapter < 0)
        str_copy(left, sizeof(left), "About this story");
    else if (a->book.count == 1)
        str_copy(left, sizeof(left), a->book.title);
    else
        book_chapter_label(&a->book, a->chapter, left, sizeof(left));
    ui_text_fit(c, FONT_UI_SMALL, 10, baseline, x - 30, left, theme.dim);
}

static void draw_browse(App *a, Canvas *c)
{
    static const Hint hints[] = {
        {GLYPH_CROSS, "Open"}, {GLYPH_CIRCLE, "Library"}, {"START", "Remove"},
        {GLYPH_TRIANGLE, "Theme"}, {"SELECT", "Options"},
    };
    static const Hint empty_hints[] = {
        {GLYPH_CIRCLE, "Library"}, {GLYPH_TRIANGLE, "Theme"}, {"SELECT", "Options"},
    };
    char buf[160], count[24], total[24];

    buf[0] = '\0';
    if (a->requests.count > 0) snprintf(buf, sizeof(buf), "%d requested", a->requests.count);
    ui_header(c, "Browse", buf);

    if (a->catalogs.count == 0) {
        ui_message(c, "No catalogs yet",
                   "In " APP_NAME " on your computer, paste the link of an AO3",
                   "tag, search or bookmarks page while the PSP is connected.",
                   "Stories you ask for here are downloaded next time.");
        ui_footer(c, empty_hints, ARRAY_LEN(empty_hints));
        return;
    }

    for (int row = 0; row < LIB_ROWS; row++) {
        int i = a->cat_list.top + row;
        int y = LIST_TOP + row * LIB_ROW_H;
        const CatalogInfo *info;
        size_t n;

        if (i >= a->catalogs.count) break;
        info = &a->catalogs.items[i];
        if (i == a->cat_list.sel) draw_row_selection(c, y);

        ui_text_fit(c, FONT_UI_BOLD, 18, y + 17, SCREEN_W - 36, info->name, theme.text);

        /* line 2: how much of the listing is here, and how fresh it is */
        ui_format_count(info->works, count, sizeof(count));
        if (info->total > info->works) {
            ui_format_count(info->total, total, sizeof(total));
            snprintf(buf, sizeof(buf), "%s of %s works", count, total);
        } else {
            snprintf(buf, sizeof(buf), "%s %s", count, info->works == 1 ? "work" : "works");
        }
        if (info->updated[0]) {
            n = strlen(buf);
            snprintf(buf + n, sizeof(buf) - n, "  " GLYPH_MIDDOT "  %s", info->updated);
        }
        ui_text_fit(c, FONT_UI_SMALL, 18, y + 32, SCREEN_W - 36, buf, theme.dim);
    }
    ui_scrollbar(c, LIST_TOP, LIB_ROWS * LIB_ROW_H, a->catalogs.count, a->cat_list.top, LIB_ROWS);
    ui_footer(c, hints, ARRAY_LEN(hints));
}

static void draw_catalog(App *a, Canvas *c)
{
    static const Hint hints[] = {
        {GLYPH_CROSS, "Details"}, {GLYPH_SQUARE, "Request"}, {GLYPH_CIRCLE, "Back"},
        {GLYPH_TRIANGLE, "Theme"}, {"SELECT", "Options"},
    };
    char buf[240], stats[96], count[24];

    snprintf(buf, sizeof(buf), "%d %s", a->catalog.count, a->catalog.count == 1 ? "work" : "works");
    ui_header(c, a->catalog.name, buf);

    for (int row = 0; row < LIB_ROWS; row++) {
        int i = a->work_list.top + row;
        int y = LIST_TOP + row * LIB_ROW_H;
        int right = SCREEN_W - 18;
        const CatalogWork *w;
        const char *state = NULL;
        bool requested;
        size_t n;

        if (i >= a->catalog.count) break;
        w = &a->catalog.works[i];
        requested = is_requested(a, w);
        if (requested) state = "Requested";
        else if (is_on_psp(a, w)) state = "On PSP";
        if (i == a->work_list.sel) draw_row_selection(c, y);

        /* line 1: title, and whether you have the story or have asked for it */
        if (state) {
            pixel_t under = i == a->work_list.sel ? theme.select : theme.bg;

            right = ui_pill(c, right, y + 17, state, requested ? theme.accent : theme.dim,
                            requested ? theme.select_line : theme.outline, under) - 8;
        }
        ui_text_fit(c, FONT_UI_BOLD, 18, y + 17, right - 18, w->title, theme.text);

        /* line 2: how long and how liked on the right, who and what in the room left */
        stats[0] = '\0';
        if (w->words > 0) {
            ui_format_count(w->words, count, sizeof(count));
            snprintf(stats, sizeof(stats), "%s words", count);
        }
        if (w->chapters[0]) {
            n = strlen(stats);
            snprintf(stats + n, sizeof(stats) - n, "%s%s ch", n ? "  " GLYPH_MIDDOT "  " : "", w->chapters);
        }
        if (w->kudos > 0) {
            n = strlen(stats);
            ui_format_count(w->kudos, count, sizeof(count));
            snprintf(stats + n, sizeof(stats) - n, "%s" GLYPH_HEART " %s", n ? "  " GLYPH_MIDDOT "  " : "", count);
        }
        right = SCREEN_W - 18;
        ui_text_right(c, FONT_UI_SMALL, right, y + 32, stats, theme.dim);
        right -= text_width(FONT_UI_SMALL, stats, -1) + 14;

        if (w->fandom[0])
            snprintf(buf, sizeof(buf), "%s  " GLYPH_MIDDOT "  %s", w->author, w->fandom);
        else
            str_copy(buf, sizeof(buf), w->author);
        ui_text_fit(c, FONT_UI_SMALL, 18, y + 32, right - 18, buf, theme.dim);
    }
    ui_scrollbar(c, LIST_TOP, LIB_ROWS * LIB_ROW_H, a->catalog.count, a->work_list.top, LIB_ROWS);
    ui_footer(c, hints, ARRAY_LEN(hints));
}

static void draw_work(App *a, Canvas *c)
{
    const CatalogWork *w = &a->catalog.works[a->work];
    bool requested = is_requested(a, w);
    Hint hints[3] = {
        {GLYPH_CROSS, requested ? "Cancel request" : is_on_psp(a, w) ? "Get it again" : "Get this story"},
        {GLYPH_LEFTRIGHT, "Other works"},
        {GLYPH_CIRCLE, "Back"},
    };
    char right[80], status[32];
    int top = SCREEN_H - READER_FOOTER_H;
    int baseline = SCREEN_H - 4;
    int x;

    if (a->reader.layout.count == 0)
        ui_message(c, "The catalog says nothing more about this work", NULL, NULL, NULL);
    reader_draw(&a->reader, c);

    /* the line under the page is drawn in full once the story is asked for */
    gfx_fill_rect(c, 0, top, SCREEN_W, READER_FOOTER_H, theme.bg);
    ui_progress(c, 0, top, SCREEN_W, 1, requested ? 1000 : 0, theme.accent);

    ui_status(status, sizeof(status));
    snprintf(right, sizeof(right), "%d / %d      %s", a->work + 1, a->catalog.count, status);
    x = SCREEN_W - 10 - text_width(FONT_UI_SMALL, right, -1);
    ui_text(c, FONT_UI_SMALL, x, baseline, right, theme.dim);
    ui_hints(c, 10, baseline, hints, ARRAY_LEN(hints));
}

static void draw_options(App *a, Canvas *c)
{
    static const char *const labels[3] = {"Theme", "Text size", "Font"};
    const char *values[3];
    char info[96];
    int w = 312, h = 172;
    int x = (SCREEN_W - w) / 2, y = (SCREEN_H - h) / 2;
    long heap = platform_heap_used();

    values[0] = theme.name;
    values[1] = text_size_names[a->settings.text_size];
    values[2] = font_family_name(a->settings.family);

    gfx_blend_rect(c, 0, 0, SCREEN_W, SCREEN_H, theme.scrim, 150);
    ui_panel(c, x, y, w, h, 12, theme.panel, theme.outline);
    ui_charm(c, ui_text(c, FONT_UI_TITLE, x + 16, y + 25, "Display", theme.text), y + 25);

    for (int i = 0; i < 3; i++) {
        int ry = y + 36 + i * 26;
        bool selected = i == a->options_sel;
        int mid = x + w - 84;

        if (selected) ui_select(c, x + 8, ry, w - 16, 24, 7);
        ui_text(c, FONT_UI, x + 18, ry + 16, labels[i], selected ? theme.text : theme.dim);
        ui_text_center(c, FONT_UI_BOLD, mid, ry + 16, values[i], theme.text);
        if (selected) {
            ui_text_center(c, FONT_UI_BOLD, mid - 62, ry + 16, GLYPH_LSAQUO, theme.accent);
            ui_text_center(c, FONT_UI_BOLD, mid + 62, ry + 16, GLYPH_RSAQUO, theme.accent);
        }
    }

    ui_text(c, FONT_UI_SMALL, x + 18, y + 131,
            GLYPH_UPDOWN " line     L / R page     " GLYPH_LEFTRIGHT " chapter     " GLYPH_SQUARE " text size",
            theme.dim);
    ui_text(c, FONT_UI_SMALL, x + 18, y + 146,
            GLYPH_TRIANGLE " theme     START save     " GLYPH_CIRCLE " back     SELECT close",
            theme.dim);
    if (heap >= 0)
        snprintf(info, sizeof(info), APP_NAME " " APP_VERSION "  " GLYPH_MIDDOT "  %ld.%ld MB in use",
                 heap / (1024 * 1024), heap % (1024 * 1024) * 10 / (1024 * 1024));
    else
        snprintf(info, sizeof(info), APP_NAME " " APP_VERSION);
    ui_text(c, FONT_UI_SMALL, x + 18, y + 163, info, theme.dim);
}

/* "Remove this story?", over the list it was asked from. */
static void draw_confirm(App *a, Canvas *c)
{
    static const Hint hints[] = {{GLYPH_CROSS, "Remove"}, {GLYPH_CIRCLE, "Keep"}};
    bool story = a->confirm == CONFIRM_STORY;
    const char *name;
    int w = 344, h = 118;
    int x = (SCREEN_W - w) / 2, y = (SCREEN_H - h) / 2;

    if (story ? a->lib.count == 0 : a->catalogs.count == 0) return;
    name = story ? a->lib.items[a->lib_list.sel].title : a->catalogs.items[a->cat_list.sel].name;

    gfx_blend_rect(c, 0, 0, SCREEN_W, SCREEN_H, theme.scrim, 150);
    ui_panel(c, x, y, w, h, 12, theme.panel, theme.outline);
    ui_text(c, FONT_UI_TITLE, x + 16, y + 25, story ? "Remove this story?" : "Remove this catalog?", theme.text);
    ui_text_fit(c, FONT_UI_BOLD, x + 16, y + 47, w - 32, name, theme.text);
    ui_text(c, FONT_UI_SMALL, x + 16, y + 65,
            story ? "It is deleted from the Memory Stick, and your bookmark with it."
                  : "It is deleted from the Memory Stick. What you asked for stays.",
            theme.dim);
    ui_text(c, FONT_UI_SMALL, x + 16, y + 79,
            story ? "Download it again to have it back." : "Make it again on your computer to have it back.",
            theme.dim);
    ui_hints(c, x + 16, y + h - 13, hints, ARRAY_LEN(hints));
}

static void draw(App *a, Canvas *c)
{
    gfx_clear(c, theme.bg);
    switch (a->screen) {
    case SCREEN_LOADING:
        ui_header_home(c, NULL);
        ui_app_tile(c, SCREEN_W / 2 - 16, 62, 32);
        ui_message(c, "Looking for stories" ELLIPSIS, NULL, NULL, NULL);
        break;
    case SCREEN_LIBRARY: draw_library(a, c); break;
    case SCREEN_CHAPTERS: draw_chapters(a, c); break;
    case SCREEN_READER: draw_reader(a, c); break;
    case SCREEN_BROWSE: draw_browse(a, c); break;
    case SCREEN_CATALOG: draw_catalog(a, c); break;
    case SCREEN_WORK: draw_work(a, c); break;
    default: break;
    }
    if (a->options_open) draw_options(a, c);
    if (a->confirm) draw_confirm(a, c);
    ui_toast_draw(c, a->now);
    a->toast_shown = ui_toast_active(a->now);
}

/* Compose a frame into the screen texture and show it. */
static void present(App *a)
{
    Canvas canvas;
    void *pixels;
    int pitch;

    a->dirty = false;
    if (SDL_LockTexture(a->texture, NULL, &pixels, &pitch) != 0) return;
    gfx_init(&canvas, pixels, pitch / (int)sizeof(pixel_t), SCREEN_W, SCREEN_H);
    draw(a, &canvas);
    if (a->script.shot[0]) save_shot(a, &canvas);
    SDL_UnlockTexture(a->texture);
    SDL_RenderCopy(a->renderer, a->texture, NULL, NULL);
    SDL_RenderPresent(a->renderer);
}

/* ---- housekeeping between frames ----------------------------------------- */

static void autosave(App *a)
{
    const Reader *r = &a->reader;

    if (a->screen != SCREEN_READER || a->chapter < 0 || !r->open) return;
    if (r->scroll != r->target || r->free_scroll) return;
    if ((int32_t)(a->now - a->last_move_ms) < AUTOSAVE_STILL_MS) return;
    if ((int32_t)(a->now - a->last_save_ms) < AUTOSAVE_EVERY_MS) return;
    save_progress(a, false);
}

static void tick(App *a)
{
    if (a->screen == SCREEN_READER || a->screen == SCREEN_WORK) {
        if (reader_animate(&a->reader)) a->dirty = true;
        if (a->reader.target != a->last_target) {
            a->last_target = a->reader.target;
            a->last_move_ms = a->now;
            a->dirty = true;
        }
        autosave(a);
        if (a->frame % 60 == 0 && (int32_t)(a->now - a->last_input_ms) < KEEP_AWAKE_MS)
            platform_keep_awake();
    }
    if (a->toast_shown && !ui_toast_active(a->now)) a->dirty = true;

    if (a->frame % 60 == 0) {
        int hour, minute;
        platform_clock(&hour, &minute);
        if (minute != a->clock_minute) {
            a->clock_minute = minute;
            a->dirty = true;
        }
    }
    /* settings are written a moment after the last change, not on every press */
    if (a->settings_dirty && (int32_t)(a->now - a->last_input_ms) > 1500) store_settings(a);
}

/* ---- start-up and shutdown ----------------------------------------------- */

static void start_video(App *a)
{
    if (SDL_Init(SDL_INIT_VIDEO) != 0) platform_fatal(SDL_GetError());
    SDL_SetHint(SDL_HINT_RENDER_SCALE_QUALITY, "0");

    a->window = SDL_CreateWindow(APP_NAME, SDL_WINDOWPOS_CENTERED, SDL_WINDOWPOS_CENTERED,
                                 SCREEN_W * WINDOW_SCALE, SCREEN_H * WINDOW_SCALE, 0);
    if (!a->window) platform_fatal(SDL_GetError());
    a->renderer = SDL_CreateRenderer(a->window, -1, SDL_RENDERER_ACCELERATED | SDL_RENDERER_PRESENTVSYNC);
    if (!a->renderer) a->renderer = SDL_CreateRenderer(a->window, -1, 0);
    if (!a->renderer) platform_fatal(SDL_GetError());
    if (WINDOW_SCALE != 1) SDL_RenderSetLogicalSize(a->renderer, SCREEN_W, SCREEN_H);

    a->texture = SDL_CreateTexture(a->renderer, PIXEL_FORMAT, SDL_TEXTUREACCESS_STREAMING,
                                   SCREEN_W, SCREEN_H);
    if (!a->texture) platform_fatal(SDL_GetError());
}

static void start_script(App *a)
{
    char dir[PATH_MAX_LEN], path[PATH_MAX_LEN];

    script_load(&a->script, platform_root());
    if (!a->script.active) return;
    path_join(dir, sizeof(dir), platform_root(), "shots/");
    platform_make_dir(dir);
    path_join(path, sizeof(path), dir, "log.txt");
    a->log = path[0] ? fopen(path, "w") : NULL;
    path_join(path, sizeof(path), dir, "states.txt");
    a->states = path[0] ? fopen(path, "w") : NULL;
    app_log(a, "%s %s autotest", APP_NAME, APP_VERSION);
}

static void finish_script(App *a)
{
    char path[PATH_MAX_LEN];
    FILE *fp;

    if (!a->script.active) return;
    app_log(a, "done after %u frames, heap %ld, glyph cache %d glyphs / %d bytes", (unsigned)a->frame,
            platform_heap_used(), fonts_cached_glyphs(), fonts_cache_bytes());
    if (a->log) fclose(a->log);
    a->log = NULL;
    if (a->states) fclose(a->states);
    a->states = NULL;
    /* tells whoever is watching that every shot has been written */
    path_join(path, sizeof(path), platform_root(), "shots/done.txt");
    fp = path[0] ? fopen(path, "w") : NULL;
    if (fp) {
        fputs("done\n", fp);
        fclose(fp);
    }
    free(a->script.text);
}

static void load_library(App *a)
{
    int selected = 0;

    path_join(a->books_dir, sizeof(a->books_dir), platform_root(), "books/");
    platform_make_dir(a->books_dir);    /* so a new user can see where stories go */
    library_scan(&a->lib, a->books_dir);
    for (int i = 0; i < a->lib.count; i++) {
        if (strcmp(a->lib.items[i].dir, a->settings.last_story) == 0) selected = i;
    }
    list_reset(&a->lib_list, a->lib.count, selected, LIB_ROWS);
    app_log(a, "library: %d stories in %s", a->lib.count, a->books_dir);
}

static void load_requests(App *a)
{
    char path[PATH_MAX_LEN];

    path_join(a->catalog_dir, sizeof(a->catalog_dir), platform_root(), "catalog/");
    platform_make_dir(a->catalog_dir);  /* so it is plain where catalogs go */
    /* a scripted run keeps its requests with its screenshots: it must not
     * ask the downloader for the stories of the test catalogs */
    path_join(path, sizeof(path), platform_root(), a->script.active ? "shots/requests.txt" : "requests.txt");
    if (a->script.active && path[0]) remove(path);      /* ... and starts with none */
    requests_load(&a->requests, path);
    app_log(a, "requests: %d in %s", a->requests.count, path);
}

int main(int argc, char **argv)
{
    App *a = &app;
    Input input;

    platform_init(argc, argv);
    SDL_SetMainReady();
    start_video(a);
    if (!fonts_init()) platform_fatal("Could not load the built-in fonts.");

    start_script(a);
    if (a->script.active)
        settings_defaults(&a->settings);    /* a scripted run always starts the same way */
    else
        settings_load(&a->settings, platform_root());
    ui_set_theme(a->settings.theme);
    if (!apply_fonts(a)) platform_fatal("Could not load the reading fonts.");
    a->clock_minute = -1;

    a->screen = SCREEN_LOADING;
    present(a);
    load_library(a);
    load_requests(a);
    a->screen = SCREEN_LIBRARY;
    a->dirty = true;

    input_init(&input);
    while (!a->quit) {
        SDL_Event event;
        uint32_t held = 0;
        int analog = 0;
        Uint32 frame_start = SDL_GetTicks();
        bool presented = false;
        int screen_before, chapter_before, work_before;

        a->now = a->script.active ? a->frame * 16u : frame_start;
        while (SDL_PollEvent(&event)) {
            if (event.type == SDL_QUIT) a->quit = true;
        }
        if (platform_quit_requested()) a->quit = true;
        if (platform_resumed()) a->dirty = true;

        if (a->script.active) {
            script_step(&a->script);
            held = a->script.held;
            if (a->script.shot[0]) a->dirty = true;
            if (a->script.finished) a->quit = true;
        } else {
            platform_read_pad(&held, &analog);
        }
        input_update(&input, held, analog, a->now);
        if (input.held || input.analog_y) a->last_input_ms = a->now;

        screen_before = a->screen;
        chapter_before = a->chapter;
        work_before = a->work;
        handle_input(a, &input);
        /* a button still down when the screen changes belongs to the old
         * screen: it must not auto-repeat in the new one (holding X on
         * "Continue reading" would page on from the bookmark) */
        if (a->screen != screen_before || a->chapter != chapter_before || a->work != work_before)
            input.armed = 0;
        tick(a);

        if (a->dirty) {
            present(a);
            presented = true;
        }
        if (!a->script.active) platform_end_frame(presented, frame_start);
        a->frame++;
    }

    /* leaving: remember the page, then give everything back */
    save_progress(a, false);
    store_settings(a);
    finish_script(a);

    reader_close(&a->reader);
    if (a->screen == SCREEN_CHAPTERS || a->screen == SCREEN_READER) book_close(&a->book);
    catalog_close(&a->catalog);
    catalog_list_free(&a->catalogs);
    requests_free(&a->requests);
    library_free(&a->lib);
    fonts_shutdown();
    SDL_DestroyTexture(a->texture);
    SDL_DestroyRenderer(a->renderer);
    SDL_DestroyWindow(a->window);
    SDL_Quit();
    platform_exit();
    return 0;
}
