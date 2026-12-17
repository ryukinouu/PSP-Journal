/*
 * PSP-Journal - an offline e-reader for the PlayStation Portable.
 *
 * This file is the application: the screens for reading (library, chapter
 * list, reader), an options panel, and the loop that ties them to the pad.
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
/* How a story is read: the PSP held as usual, or in vertical reading */
static const char *const story_ways[2] = {"Horizontal", "Vertical reading"};

enum {
    SCREEN_LOADING,
    SCREEN_LIBRARY, SCREEN_CHAPTERS, SCREEN_READER,     /* the stories on the PSP */
    SCREEN_BROWSE, SCREEN_CATALOG, SCREEN_WORK,         /* catalogs of stories that are not on the PSP */
    SCREEN_MORE,                                        /* (the Pro version's screens start here) */
};

/* A question laid over a list, waiting for its answer. */
enum { CONFIRM_NONE, CONFIRM_STORY, CONFIRM_CATALOG, CONFIRM_MORE };

/* Comics come with Raven Suite Pro, in the Pro version: here they are on the
 * shelf, and are not opened. */
#define PRO_LINE "Comics come with Raven Suite Pro"

#ifdef RAVEN_PRO
#include "app_types.inc"
#define LOCKED(st) false
#else
#define LOCKED(st) ((st)->comic)
#define APP_EDITION ""          /* (the Pro version says " Pro" after its number) */
#endif

/* Rows of the options panel. */
#ifndef OPTION_ROWS
#define OPTION_ROWS 4
#endif

/* A scripted run: buttons and screenshots from autotest.txt (see below). */
typedef struct {
    char *text;
    char *next;             /* the next line to run */
    uint32_t held;
    int hold, release;      /* frames left with the buttons down, then up */
    char shot[40];          /* screenshot to take this frame */
    bool active, finished;
    bool live;              /* it keeps time, as in somebody's hands (see `live`) */
} Script;

#define FRAME_MS 16         /* the screen is drawn anew 60 times a second */

typedef struct {
    SDL_Window *window;
    SDL_Renderer *renderer;
    SDL_Texture *texture;
    void *frame_px;         /* the texture's memory while it is locked, to draw a frame into ... */
    int frame_pitch;        /* ... and how many bytes its rows are apart */

    char books_dir[PATH_MAX_LEN];
    char comics_dir[PATH_MAX_LEN];
    Settings settings;
    bool settings_dirty;

    int screen;
    bool dirty;             /* the screen needs redrawing */
    bool quit;
    bool toast_shown;       /* the last frame drawn had a toast on it */
    uint32_t now;           /* this frame's time, ms */
    uint32_t frame_ms;      /* ... and when it began by the clock, which a scripted run does not go by */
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

    bool toast_sideways;    /* the last frame's toast was drawn with the page, turned */

    /* browsing: catalogs made by the downloader, and what was asked for */
    char catalog_dir[PATH_MAX_LEN];
    CatalogList catalogs;
    List cat_list;
    Catalog catalog;        /* the open one */
    List work_list;
    int work;               /* index of the work whose page is open */
    Requests requests;      /* requests.txt */


#ifdef RAVEN_PRO
#include "app_fields.inc"
#endif

    bool options_open;
    int options_sel;
    int confirm;            /* CONFIRM_*: "Remove this story?" about the selected row */

    uint32_t draw_ms;       /* how long a frame takes to draw, of late */

    Script script;
    FILE *log;              /* scripted runs: shots/log.txt, everything that happened */
    FILE *states;           /* scripted runs: shots/states.txt, the screen at each shot */
} App;

static App app;

static void present(App *a);

#include "browse.inc"
#ifdef RAVEN_PRO
#include "app_screens.inc"
#endif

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
 *     live               from here on, as in somebody's hands (see below)
 *     live off           ... and as a scripted run again
 *     quit               leave (also happens at the end of the file)
 *
 * Time is simulated (16 ms per frame) so runs are repeatable.  This is how
 * the screenshots in the README are made, on an emulator and in CI alike.
 *
 * A scripted run does not wait for the screen.  After `live` it waits for
 * the screen, as the reader does in use.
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
        if (strcmp(cmd, "live") == 0) {
            sc->live = strcmp(arg, "off") != 0;
            continue;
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
        if (a->settings.story_vertical) appendf(out, cap, ", vertical reading");
        break;
    default:
        if (browse_describe_screen(a, exact, out, cap)) break;
#ifdef RAVEN_PRO
        if (pro_describe_screen(a, exact, out, cap)) break;
#endif
        appendf(out, cap, "loading");
        break;
    }
    append_name(out, cap, theme.name);
    if (a->options_open) appendf(out, cap, ", options open");
    if (a->confirm == CONFIRM_STORY)
        appendf(out, cap, ", asking to remove the %s",
                a->lib.count > 0 && a->lib.items[a->lib_list.sel].comic ? "comic" : "story");
    browse_describe_confirm(a, out, cap);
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
        int coloured = theme.grey ? gfx_count_colour(c) : 0;

        describe_screen(a, false, what, sizeof(what));
        /* a theme of greys alone shows no colour, whatever is on the page */
        if (coloured) appendf(what, sizeof(what), ", %d pixels in colour", coloured);
#ifdef RAVEN_PRO
        pro_describe_shot(a, c, what, sizeof(what));
#endif
        fprintf(a->states, "%s: %s\n", a->script.shot, what);
        fflush(a->states);
    }
}

/* ---- settings ------------------------------------------------------------ */

/* The view a page of text is laid out for: the screen; or, in vertical
 * reading, the screen as it is with the PSP held sideways.  With `hints` the
 * page then ends a line higher, for a line of its own that says what the
 * buttons do. */
static void configure_reader(App *a, bool hints)
{
    if (a->settings.story_vertical)
        reader_configure(&a->reader, SCREEN_H, SCREEN_W - (hints ? READER_FOOTER_H : 0));
    else
        reader_configure(&a->reader, SCREEN_W, SCREEN_H);
}

/* Is a page of text on screen? */
static bool shows_text(const App *a)
{
    if (browse_shows_text(a)) return true;
    return a->screen == SCREEN_READER;
}

/* Which page of some other kind than a chapter is open, for the main loop to
 * tell a change of page by; 0 where there is no such kind. */
static int other_page(const App *a)
{
    return browse_page(a);
}

/* Is the page on screen one with such a line? */
static bool has_hints(const App *a)
{
    return browse_has_hints(a);
}

static bool apply_fonts(App *a)
{
    uint32_t started = SDL_GetTicks(), opened;
    bool ok = fonts_set_reading(a->settings.family, text_sizes[a->settings.text_size]);

    opened = SDL_GetTicks();
    configure_reader(a, has_hints(a));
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

/* Laying the open chapter out again reads its file, which can fail (the
 * Memory Stick was pulled): then there is no chapter to show any more. */
static void chapter_lost(App *a)
{
    if (a->screen == SCREEN_READER) {
        a->screen = SCREEN_CHAPTERS;
        a->options_open = false;
        ui_toast("This chapter could not be opened", a->now, 2500);
    }
    browse_page_lost(a);
}

/* Apply a change of text size or font to the open chapter. */
static void refresh_fonts(App *a)
{
    a->settings_dirty = true;
    a->dirty = true;
    if (apply_fonts(a) || a->reader.open) return;
    chapter_lost(a);
}

/* Stories in vertical reading, or with the PSP held as usual.  The open
 * chapter is laid out again for the other width, and stays at its place. */
static void set_story_vertical(App *a, bool on)
{
    a->settings.story_vertical = on;
    a->settings_dirty = true;
    a->dirty = true;
    configure_reader(a, has_hints(a));
    if (!a->reader.open) return;
    if (reader_relayout(&a->reader)) a->last_target = a->reader.target;
    else chapter_lost(a);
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

#ifdef RAVEN_PRO
    if (a->screen == SCREEN_COMIC) {
        if (!pro_place(a, &m, announce)) return;
    } else
#endif
    {
        if (a->screen != SCREEN_READER || !a->reader.open) return;
        if (a->chapter < 0) {
            if (announce) ui_toast("Bookmarks are kept for chapters", a->now, 1800);
            a->dirty = true;
            return;
        }
        m.offset = reader_offset(&a->reader);
        m.chapter_permille = reader_permille(&a->reader);
    }
    m.chapter = a->chapter;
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

    if (LOCKED(st)) {
        ui_toast(PRO_LINE, a->now, 2500);
        return false;
    }
    if (!book_open(&a->book, st->comic ? a->comics_dir : a->books_dir, st->dir)) {
        ui_toast(st->comic ? "This comic could not be opened" : "This story could not be opened", a->now, 2500);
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
    if (strcmp(a->settings.last_story, st->dir) != 0 || a->settings.last_comic != st->comic) {
        str_copy(a->settings.last_story, sizeof(a->settings.last_story), st->dir);
        a->settings.last_comic = st->comic;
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

#ifdef RAVEN_PRO
    if (a->book.comic && chapter >= 0) return open_pictures(a, chapter, offset, at_end);
#else
    if (a->book.comic) return false;
#endif
    if (chapter < 0)
        path_join(path, sizeof(path), a->book.dir, "about.txt");
    else
        book_chapter_path(&a->book, chapter, path, sizeof(path));

    /* indexing a long chapter takes a moment on real hardware: say so first */
    ui_toast("Opening" ELLIPSIS, a->now, 60000);
    present(a);
    ui_toast_clear();

    started = SDL_GetTicks();
    configure_reader(a, false);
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
#ifdef RAVEN_PRO
    if (a->screen == SCREEN_COMIC) close_pictures(a);
    else
#endif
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
        ui_toast(dir < 0 ? "This is the first chapter"
                 : a->book.comic ? "You have reached the end of the comic"
                 : "You have reached the end of the story", a->now, 1800);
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

/* ---- removing ------------------------------------------------------------ */

/* The shelf: the stories in books/ and the comics in comics/, by title. */
static void scan_library(App *a)
{
    library_scan(&a->lib, a->books_dir);
    library_add_comics(&a->lib, a->comics_dir);
}

/*
 * Delete the story in row `index` of the library from the Memory Stick,
 * bookmark and all.  Asked for with START and confirmed (see handle_confirm).
 */
static void remove_story(App *a, int index)
{
    char dir[sizeof(a->lib.items[0].dir)];
    bool comic = a->lib.items[index].comic;
    Uint32 started;
    bool gone;

    str_copy(dir, sizeof(dir), a->lib.items[index].dir);
    /* a long story is hundreds of files, which takes a moment: say so first */
    ui_toast("Removing" ELLIPSIS, a->now, 60000);
    present(a);
    ui_toast_clear();

    started = SDL_GetTicks();
    gone = library_delete_story(comic ? a->comics_dir : a->books_dir, dir);
    if (!a->script.active) a->now = SDL_GetTicks();
    app_log(a, "remove %s %s: %s, %u ms", comic ? "comic" : "story", dir,
            gone ? "gone" : "not all of it could be deleted", (unsigned)(SDL_GetTicks() - started));
    if (gone) {
        library_remove(&a->lib, index);
        ui_toast(comic ? "Comic removed" : "Story removed", a->now, 1500);
    } else {
        /* some of it may be gone: show what is there now */
        library_free(&a->lib);
        scan_library(a);
        ui_toast(comic ? "This comic could not be removed" : "This story could not be removed", a->now, 2500);
    }
    list_reset(&a->lib_list, a->lib.count, index, LIB_ROWS);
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
    else
        browse_confirmed(a, what);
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
        if (LOCKED(&a->lib.items[a->lib_list.sel]))
            ui_toast(PRO_LINE, a->now, 2500);
        else
            a->confirm = CONFIRM_STORY;
        a->dirty = true;
        return;
    }
    if ((in->pressed & BTN_CROSS) && a->lib.count > 0) {
        open_story(a, a->lib_list.sel);
        a->dirty = true;
    }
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
    /* Vertical reading is held sideways, the PSP's left end down.  Held so,
     * Left is the arrow that points down and Right the one that points up;
     * Up and Down point left and right; L is the lower of the two shoulder
     * buttons; and the stick's down is its left. */
    bool sideways = a->settings.story_vertical;
    uint32_t down = sideways ? BTN_LEFT : BTN_DOWN, up = sideways ? BTN_RIGHT : BTN_UP;
    uint32_t next = sideways ? BTN_DOWN : BTN_RIGHT, prev = sideways ? BTN_UP : BTN_LEFT;
    uint32_t on = (sideways ? BTN_L : BTN_R) | BTN_CROSS, back = sideways ? BTN_R : BTN_L;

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
    if (in->repeat & down) {
        if (reader_step(r, +1)) moved = true;
        else if ((fresh & down) && change_chapter(a, +1, false)) return;
    }
    if (in->repeat & up) {
        if (reader_step(r, -1)) moved = true;
        else if ((fresh & up) && change_chapter(a, -1, true)) return;
    }
    if (in->repeat & on) {
        if (reader_page(r, +1)) moved = true;
        else if ((fresh & on) && change_chapter(a, +1, false)) return;
    }
    if (in->repeat & back) {
        if (reader_page(r, -1)) moved = true;
        else if ((fresh & back) && change_chapter(a, -1, true)) return;
    }
    if ((fresh & next) && change_chapter(a, +1, false)) return;
    if ((fresh & prev) && change_chapter(a, -1, false)) return;

    reader_analog(r, sideways ? -in->analog_x : in->analog_y);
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
    if (in->repeat & BTN_UP) a->options_sel = (a->options_sel + OPTION_ROWS - 1) % OPTION_ROWS;
    if (in->repeat & BTN_DOWN) a->options_sel = (a->options_sel + 1) % OPTION_ROWS;
    if (dir) {
        switch (a->options_sel) {
        case 0: set_theme(a, a->settings.theme + dir); break;
        case 1: set_text_size(a, a->settings.text_size + dir); break;
        case 2: set_family(a, (a->settings.family + dir + FAMILY_COUNT) % FAMILY_COUNT); break;
        case 3: set_story_vertical(a, !a->settings.story_vertical); break;
        default:
#ifdef RAVEN_PRO
            pro_option(a, a->options_sel, dir);
#endif
            break;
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
    default:
        browse_handle_input(a, in);
#ifdef RAVEN_PRO
        pro_handle_input(a, in);
#endif
        break;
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
        {GLYPH_CROSS, "Open"},
        {GLYPH_SQUARE, "Browse"},
        {"START", "Remove"}, {GLYPH_TRIANGLE, "Theme"}, {"SELECT", "Options"}, {"HOME", "Quit"},
    };
    static const Hint empty_hints[] = {
        {GLYPH_SQUARE, "Browse"},
        {GLYPH_TRIANGLE, "Theme"}, {"SELECT", "Options"}, {"HOME", "Quit"},
    };
    char buf[240], count[24];
    int comics = 0, stories;

    if (a->lib.count == 0) {
        /* say where they are kept as their owner finds it on the Memory
         * Stick: the app's own folder, whatever it is called there */
        const char *root = platform_root(), *place = strstr(root, ":/");

        snprintf(buf, sizeof(buf), "They are kept in %.180s on the Memory Stick.", place ? place + 2 : root);
        ui_header_home(c, NULL);
        ui_app_tile(c, SCREEN_W / 2 - 16, 54, 32);
#ifdef RAVEN_PRO
        ui_message(c, "Nothing to read yet",
                   "Connect the PSP to your computer by USB and add books,",
                   "comics and stories with " APP_NAME " there.", buf);
#else
        ui_message(c, "Nothing to read yet",
                   "Connect the PSP to your computer by USB and add books",
                   "and stories with " APP_NAME " there.", buf);
#endif
        ui_footer(c, empty_hints, ARRAY_LEN(empty_hints));
        return;
    }

    for (int i = 0; i < a->lib.count; i++) comics += a->lib.items[i].comic;
    stories = a->lib.count - comics;
    buf[0] = '\0';
    if (stories || !comics) snprintf(buf, sizeof(buf), "%d %s", stories, stories == 1 ? "story" : "stories");
    if (comics) {
        size_t n = strlen(buf);
        snprintf(buf + n, sizeof(buf) - n, "%s%d %s", n ? ", " : "", comics, comics == 1 ? "comic" : "comics");
    }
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

        if (LOCKED(st)) {
            /* listed, dimmed, and not opened */
            ui_text_fit(c, FONT_UI_BOLD, 18, y + 17, right - 18, st->title, theme.dim);
            ui_text_fit(c, FONT_UI_SMALL, 18, y + 32, SCREEN_W - 36,
                        "Comic  " GLYPH_MIDDOT "  Raven Suite Pro", theme.dim);
            continue;
        }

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
        if (st->comic ? st->pages > 0 : st->words > 0) {
            n = strlen(buf);
            ui_format_count(st->comic ? st->pages : st->words, count, sizeof(count));
            snprintf(buf + n, sizeof(buf) - n, "  " GLYPH_MIDDOT "  %s %s", count,
                     !st->comic ? "words" : st->pages == 1 ? "page" : "pages");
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
            ui_text(c, FONT_UI, 18, baseline, a->book.comic ? "About this comic" : "About this story", theme.text);
        } else {
            int chapter = i - a->ch_special;
            bool marked = a->has_mark && a->mark.chapter == chapter;

            if (marked) {
                /* a bar at the row's edge, clear of the chapter number */
                gfx_fill_rect(c, 9, y + 5, 3, CH_ROW_H - 11, theme.accent);
                snprintf(buf, sizeof(buf), "%d%%", a->mark.chapter_permille / 10);
            } else if (a->book.chapters[chapter].words > 0) {
                char count[24];
                int words = a->book.chapters[chapter].words;
                ui_format_count(words, count, sizeof(count));
                snprintf(buf, sizeof(buf), "%s %s", count,
                         !a->book.comic ? "words" : words == 1 ? "page" : "pages");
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

/*
 * Vertical reading of a story.  The PSP is held sideways, its left end down:
 * the page is drawn on a canvas that is the screen as it is held then, 272
 * wide and 480 high, and the canvas is turned onto the screen.
 */
static pixel_t upright_px[SCREEN_W * SCREEN_H];

static Canvas *upright_canvas(Canvas *up)
{
    gfx_init(up, upright_px, SCREEN_H, SCREEN_H, SCREEN_W);
    gfx_clear(up, theme.bg);
    return up;
}

/* A message goes with the page, turned as it is; unless a panel is open:
 * those are drawn for the PSP held as usual, and so is what is said then. */
static void put_upright(App *a, Canvas *screen, Canvas *up)
{
    if (!a->options_open && !a->confirm) {
        ui_toast_draw_in(up, a->now, up->w, up->h);
        a->toast_sideways = true;
    }
    gfx_sideways_put(screen, up, 0);
}

/* What is said on a page with no text: on one line where the canvas is the
 * screen, and on two where it is the screen held sideways. */
static void page_message(Canvas *c, const char *line, const char *first, const char *second)
{
    if (c->w >= SCREEN_W) {
        ui_message(c, line, NULL, NULL, NULL);
        return;
    }
    ui_text_center(c, FONT_UI_TITLE, c->w / 2, c->h / 2 - 22, first, theme.text);
    if (second) ui_text_center(c, FONT_UI_TITLE, c->w / 2, c->h / 2, second, theme.text);
}

static void draw_reader(App *a, Canvas *screen)
{
    char left[200], right[80], status[32];
    bool sideways = a->settings.story_vertical;
    Canvas up, *c = sideways ? upright_canvas(&up) : screen;
    int top = c->h - READER_FOOTER_H;
    int baseline = c->h - 4;
    int page, total, x;

    if (a->reader.layout.count == 0)
        page_message(c, "This chapter is empty", "This chapter is empty", NULL);
    reader_draw(&a->reader, c);

    /* a quiet status line: where you are, the time, the battery */
    gfx_fill_rect(c, 0, top, c->w, READER_FOOTER_H, theme.bg);
    ui_progress(c, 0, top, c->w, 1, reader_permille(&a->reader), theme.accent);

    reader_pages(&a->reader, &page, &total);
    ui_status(status, sizeof(status));
    snprintf(right, sizeof(right), "%d / %d      %s", page, total, status);
    x = c->w - 10 - text_width(FONT_UI_SMALL, right, -1);
    ui_text(c, FONT_UI_SMALL, x, baseline, right, theme.dim);

    if (a->chapter < 0)
        str_copy(left, sizeof(left), a->book.comic ? "About this comic" : "About this story");
    else if (a->book.count == 1)
        str_copy(left, sizeof(left), a->book.title);
    else
        book_chapter_label(&a->book, a->chapter, left, sizeof(left));
    ui_text_fit(c, FONT_UI_SMALL, 10, baseline, x - 30, left, theme.dim);
    if (sideways) put_upright(a, screen, &up);
}

static void draw_options(App *a, Canvas *c)
{
    static const char *const labels[OPTION_ROWS] = {
        "Theme", "Text size", "Font", "Stories",
#ifdef RAVEN_PRO
        PRO_OPTION_LABELS
#endif
    };
    const char *values[OPTION_ROWS];
    /* is what is open in vertical reading?  Then it is the other arrows that scroll */
    bool sideways = shows_text(a) && a->settings.story_vertical;
    char keys[160], info[96];
    int w = 312, h = 109 + OPTION_ROWS * 26;
    int x = (SCREEN_W - w) / 2, y = (SCREEN_H - h) / 2;
    long heap = platform_heap_used();

    values[0] = theme.name;
    values[1] = text_size_names[a->settings.text_size];
    values[2] = font_family_name(a->settings.family);
    values[3] = story_ways[a->settings.story_vertical ? 1 : 0];
#ifdef RAVEN_PRO
    pro_option_values(a, values, &sideways);
#endif

    gfx_blend_rect(c, 0, 0, SCREEN_W, SCREEN_H, theme.scrim, 150);
    ui_panel(c, x, y, w, h, 12, theme.panel, theme.outline);
    ui_charm(c, ui_text(c, FONT_UI_TITLE, x + 16, y + 25, "Display", theme.text), y + 25);

    for (int i = 0; i < OPTION_ROWS; i++) {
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

    /* what the buttons do where this was opened from */
#ifdef RAVEN_PRO
    if (!pro_option_keys(a, sideways, keys, sizeof(keys)))
#endif
    {
        /* (held sideways, it is the other pair of arrows that points up and down) */
        snprintf(keys, sizeof(keys), "%s line     L / R page     %s chapter     " GLYPH_SQUARE " text size",
                 sideways ? GLYPH_LEFTRIGHT : GLYPH_UPDOWN, sideways ? GLYPH_UPDOWN : GLYPH_LEFTRIGHT);
    }
    ui_text(c, FONT_UI_SMALL, x + 18, y + h - 56, "Vertical reading: hold the PSP sideways, left end down",
            theme.dim);
    ui_text(c, FONT_UI_SMALL, x + 18, y + h - 41, keys, theme.dim);
    ui_text(c, FONT_UI_SMALL, x + 18, y + h - 26,
            GLYPH_TRIANGLE " theme     START save     " GLYPH_CIRCLE " back     SELECT close",
            theme.dim);
    if (heap >= 0)
        snprintf(info, sizeof(info), APP_NAME " " APP_VERSION APP_EDITION "  " GLYPH_MIDDOT "  %ld.%ld MB in use",
                 heap / (1024 * 1024), heap % (1024 * 1024) * 10 / (1024 * 1024));
    else
        snprintf(info, sizeof(info), APP_NAME " " APP_VERSION APP_EDITION);
    ui_text(c, FONT_UI_SMALL, x + 18, y + h - 9, info, theme.dim);
}

/* "Remove this story?", over the list it was asked from. */
static void draw_confirm(App *a, Canvas *c)
{
    static const Hint hints[] = {{GLYPH_CROSS, "Remove"}, {GLYPH_CIRCLE, "Keep"}};
    const char *title, *name, *first, *second;
    int w = 344, h = 118;
    int x = (SCREEN_W - w) / 2, y = (SCREEN_H - h) / 2;

    if (a->confirm == CONFIRM_STORY) {
        bool comic;

        if (a->lib.count == 0) return;
        name = a->lib.items[a->lib_list.sel].title;
        comic = a->lib.items[a->lib_list.sel].comic;
        title = comic ? "Remove this comic?" : "Remove this story?";
        first = "It is deleted from the Memory Stick, and your bookmark with it.";
        second = comic ? "Add it again on your computer to have it back." : "Download it again to have it back.";
    } else {
        if (!browse_confirm_text(a, &title, &name, &first, &second)) return;
    }

    gfx_blend_rect(c, 0, 0, SCREEN_W, SCREEN_H, theme.scrim, 150);
    ui_panel(c, x, y, w, h, 12, theme.panel, theme.outline);
    ui_text(c, FONT_UI_TITLE, x + 16, y + 25, title, theme.text);
    ui_text_fit(c, FONT_UI_BOLD, x + 16, y + 47, w - 32, name, theme.text);
    ui_text(c, FONT_UI_SMALL, x + 16, y + 65, first, theme.dim);
    ui_text(c, FONT_UI_SMALL, x + 16, y + 79, second, theme.dim);
    ui_hints(c, x + 16, y + h - 13, hints, ARRAY_LEN(hints));
}

static void draw(App *a, Canvas *c)
{
    gfx_clear(c, theme.bg);
    a->toast_sideways = false;
    switch (a->screen) {
    case SCREEN_LOADING:
        ui_header_home(c, NULL);
        ui_app_tile(c, SCREEN_W / 2 - 16, 62, 32);
        ui_message(c, "Looking for stories" ELLIPSIS, NULL, NULL, NULL);
        break;
    case SCREEN_LIBRARY: draw_library(a, c); break;
    case SCREEN_CHAPTERS: draw_chapters(a, c); break;
    case SCREEN_READER: draw_reader(a, c); break;
    default: break;
    }
    browse_draw(a, c);
#ifdef RAVEN_PRO
    pro_draw(a, c);
#endif
    if (a->options_open) draw_options(a, c);
    if (a->confirm) draw_confirm(a, c);
    if (!a->toast_sideways) ui_toast_draw(c, a->now);
    a->toast_shown = ui_toast_active(a->now);
}

/* Compose a frame into the screen texture and show it. */
static void present(App *a)
{
    Canvas canvas;
    Uint32 started = SDL_GetTicks(), took;

    a->dirty = false;
    if (!a->frame_px && SDL_LockTexture(a->texture, NULL, &a->frame_px, &a->frame_pitch) != 0) {
        a->frame_px = NULL;
        return;
    }
    gfx_init(&canvas, a->frame_px, a->frame_pitch / (int)sizeof(pixel_t), SCREEN_W, SCREEN_H);
    draw(a, &canvas);
    took = SDL_GetTicks() - started;
    if (a->script.shot[0]) save_shot(a, &canvas);
    started = SDL_GetTicks();
    if (!platform_frame_drawn()) {
        SDL_UnlockTexture(a->texture);
        a->frame_px = NULL;
    }
    SDL_RenderCopy(a->renderer, a->texture, NULL, NULL);
    /* how long drawing takes: at once if it grows, little by little if it
     * shrinks (a screenshot is left out, and so is showing the frame: a
     * computer waits for its screen there) */
    took = MIN(took + (SDL_GetTicks() - started), FRAME_MS);
    a->draw_ms = took > a->draw_ms ? took : (a->draw_ms * 7 + took) / 8;
    SDL_RenderPresent(a->renderer);
    platform_frame_shown();
}

/* ---- housekeeping between frames ----------------------------------------- */

static void autosave(App *a)
{
    const Reader *r = &a->reader;

#ifdef RAVEN_PRO
    if (a->screen == SCREEN_COMIC) {
        if (!pro_still(a)) return;
    } else
#endif
    {
        if (a->screen != SCREEN_READER || a->chapter < 0 || !r->open) return;
        if (r->scroll != r->target || r->free_scroll) return;
    }
    if ((int32_t)(a->now - a->last_move_ms) < AUTOSAVE_STILL_MS) return;
    if ((int32_t)(a->now - a->last_save_ms) < AUTOSAVE_EVERY_MS) return;
    save_progress(a, false);
}

/* The reader is in somebody's hands, or a scripted run behaves for a while
 * as if it were. */
static bool keeps_time(const App *a)
{
    return !a->script.active || a->script.live;
}

static void tick(App *a)
{
    if (shows_text(a)) {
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
#ifdef RAVEN_PRO
    pro_tick(a);
#endif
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
    a->renderer = SDL_CreateRenderer(a->window, -1, platform_renderer_flags());
    if (!a->renderer) a->renderer = SDL_CreateRenderer(a->window, -1, 0);
    if (!a->renderer) platform_fatal(SDL_GetError());
    platform_video_started();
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
    path_join(a->comics_dir, sizeof(a->comics_dir), platform_root(), "comics/");
    scan_library(a);
    for (int i = 0; i < a->lib.count; i++) {
        if (strcmp(a->lib.items[i].dir, a->settings.last_story) == 0
            && a->lib.items[i].comic == a->settings.last_comic)
            selected = i;
    }
    list_reset(&a->lib_list, a->lib.count, selected, LIB_ROWS);
    app_log(a, "library: %d stories and comics in %s and %s", a->lib.count, a->books_dir, a->comics_dir);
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
#ifdef RAVEN_PRO
    start_timings(a);
#endif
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
        int analog_x = 0, analog_y = 0;
        Uint32 frame_start = SDL_GetTicks();
        bool presented = false;
        int screen_before, chapter_before, page_before;

        a->now = a->script.active ? a->frame * 16u : frame_start;
        a->frame_ms = frame_start;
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
            platform_read_pad(&held, &analog_x, &analog_y);
        }
        input_update(&input, held, analog_x, analog_y, a->now);
        if (input.held || input.analog_x || input.analog_y) a->last_input_ms = a->now;

        screen_before = a->screen;
        chapter_before = a->chapter;
        page_before = other_page(a);
        handle_input(a, &input);
        /* a button still down when the screen changes belongs to the old
         * screen: it must not auto-repeat in the new one (holding X on
         * "Continue reading" would page on from the bookmark) */
        if (a->screen != screen_before || a->chapter != chapter_before || other_page(a) != page_before)
            input.armed = 0;
        tick(a);

        if (a->dirty) {
            present(a);
            presented = true;
        }
        if (keeps_time(a)) platform_end_frame(presented, frame_start);
#ifdef RAVEN_PRO
        time_frame(a, presented);
#endif
        a->frame++;
    }

    /* leaving: remember the page, then give everything back */
    save_progress(a, false);
    store_settings(a);
    finish_script(a);

    reader_close(&a->reader);
#ifdef RAVEN_PRO
    pro_shutdown(a);
#else
    if (a->screen == SCREEN_CHAPTERS || a->screen == SCREEN_READER) book_close(&a->book);
#endif
    browse_shutdown(a);
    library_free(&a->lib);
    fonts_shutdown();
    SDL_DestroyTexture(a->texture);
    SDL_DestroyRenderer(a->renderer);
    SDL_DestroyWindow(a->window);
    SDL_Quit();
    platform_exit();
    return 0;
}
