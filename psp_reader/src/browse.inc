/*
 * Browsing: the catalogs the downloader makes of pages that list works, the
 * works of one, a work's page, and the stories asked for there
 * (requests.txt).  main.c includes this once the application's state is laid
 * out.
 */

/* (the application's own, which come further down in main.c) */
static void app_log(App *a, const char *fmt, ...);
static void appendf(char *out, size_t cap, const char *fmt, ...);
static void append_name(char *out, size_t cap, const char *name);
static void describe_position(const App *a, bool exact, char *out, size_t cap);
static void configure_reader(App *a, bool hints);
static void save_progress(App *a, bool announce);
static bool open_chapter(App *a, int chapter, uint32_t offset, bool at_end);
static void leave_chapter(App *a);
static bool change_chapter(App *a, int dir, bool land_at_end);
static void set_text_size(App *a, int size);
static void draw_row_selection(Canvas *c, int y);
static Canvas *upright_canvas(Canvas *up);
static void put_upright(App *a, Canvas *screen, Canvas *up);
static void page_message(Canvas *c, const char *line, const char *first, const char *second);
static void autosave(App *a);

static bool is_requested(const App *a, const CatalogWork *w);
static bool is_on_psp(const App *a, const CatalogWork *w);
static const char *work_state(const App *a, const CatalogWork *w);
static void open_browse(App *a);
static bool open_catalog(App *a, int index);
static void close_catalog(App *a);
static bool open_work(App *a, int index);
static void leave_work(App *a);
static bool step_work(App *a, int dir);
static void toggle_request(App *a, int index);
static void remove_catalog(App *a, int index);
static void handle_browse(App *a, const Input *in);
static void handle_catalog(App *a, const Input *in);
static void handle_work(App *a, const Input *in);
static void draw_browse(App *a, Canvas *c);
static void draw_catalog(App *a, Canvas *c);
static void draw_work(App *a, Canvas *screen);
static void load_requests(App *a);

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
    configure_reader(a, true);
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
    /* in vertical reading the PSP is held sideways: see handle_reader */
    bool sideways = a->settings.story_vertical;
    uint32_t down = sideways ? BTN_LEFT : BTN_DOWN, up = sideways ? BTN_RIGHT : BTN_UP;
    uint32_t next = sideways ? BTN_DOWN : BTN_RIGHT, prev = sideways ? BTN_UP : BTN_LEFT;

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
    if ((fresh & next) && step_work(a, +1)) return;
    if ((fresh & prev) && step_work(a, -1)) return;

    if (in->repeat & down) reader_step(r, +1);
    if (in->repeat & up) reader_step(r, -1);
    if (in->repeat & (sideways ? BTN_L : BTN_R)) reader_page(r, +1);
    if (in->repeat & (sideways ? BTN_R : BTN_L)) reader_page(r, -1);
    reader_analog(r, sideways ? -in->analog_x : in->analog_y);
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

static void draw_work(App *a, Canvas *screen)
{
    const CatalogWork *w = &a->catalog.works[a->work];
    bool requested = is_requested(a, w);
    bool sideways = a->settings.story_vertical;
    Hint hints[3] = {
        {GLYPH_CROSS, requested ? "Cancel request" : is_on_psp(a, w) ? "Get it again" : "Get this story"},
        /* (held sideways, it is the other pair of arrows that points left and right) */
        {sideways ? GLYPH_UPDOWN : GLYPH_LEFTRIGHT, "Other works"},
        {GLYPH_CIRCLE, "Back"},
    };
    Canvas up, *c = sideways ? upright_canvas(&up) : screen;
    char right[80], status[32];
    int top = c->h - READER_FOOTER_H;
    int baseline = c->h - 4;
    int x;

    if (a->reader.layout.count == 0)
        page_message(c, "The catalog says nothing more about this work",
                     "The catalog says nothing", "more about this work");
    reader_draw(&a->reader, c);

    /* held sideways, what the buttons do has the line above (configure_reader) */
    if (sideways) {
        gfx_fill_rect(c, 0, top - READER_FOOTER_H, c->w, READER_FOOTER_H, theme.bg);
        ui_hints(c, 10, baseline - READER_FOOTER_H, hints, ARRAY_LEN(hints));
    }
    /* the line under the page is drawn in full once the story is asked for */
    gfx_fill_rect(c, 0, top, c->w, READER_FOOTER_H, theme.bg);
    ui_progress(c, 0, top, c->w, 1, requested ? 1000 : 0, theme.accent);

    ui_status(status, sizeof(status));
    snprintf(right, sizeof(right), "%d / %d      %s", a->work + 1, a->catalog.count, status);
    x = c->w - 10 - text_width(FONT_UI_SMALL, right, -1);
    ui_text(c, FONT_UI_SMALL, x, baseline, right, theme.dim);
    if (sideways) put_upright(a, screen, &up);
    else ui_hints(c, 10, baseline, hints, ARRAY_LEN(hints));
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

/* ---- what the application asks (the hooks in main.c) ---------------------- */

/* A work's page is text, like a chapter ... */
static bool browse_shows_text(const App *a)
{
    return a->screen == SCREEN_WORK;
}

/* ... which work's, for the main loop to tell a change of page by ... */
static int browse_page(const App *a)
{
    return a->work;
}

/* ... and it ends a line higher in vertical reading: what the buttons do
 * there is too much to share one line of that width with the clock, and has
 * a line of its own. */
static bool browse_has_hints(const App *a)
{
    return a->screen == SCREEN_WORK;
}

/* Laying the open page out again failed (see chapter_lost). */
static void browse_page_lost(App *a)
{
    if (a->screen != SCREEN_WORK) return;
    a->screen = SCREEN_CATALOG;
    a->options_open = false;
    ui_toast("This page could not be opened", a->now, 2500);
}

/* describe_screen for the screens here; false for any other. */
static bool browse_describe_screen(const App *a, bool exact, char *out, size_t cap)
{
    switch (a->screen) {
    case SCREEN_BROWSE:
        if (a->catalogs.count == 0)
            appendf(out, cap, "browse, no catalogs");
        else
            appendf(out, cap, "browse, row %d of %d", a->cat_list.sel + 1, a->cat_list.count);
        appendf(out, cap, ", %d requested", a->requests.count);
        return true;
    case SCREEN_CATALOG:
        appendf(out, cap, "catalog, row %d of %d (%s), %d requested", a->work_list.sel + 1,
                a->work_list.count, work_state(a, &a->catalog.works[a->work_list.sel]),
                a->requests.count);
        return true;
    case SCREEN_WORK:
        appendf(out, cap, "work %d of %d (%s)", a->work + 1, a->catalog.count,
                work_state(a, &a->catalog.works[a->work]));
        describe_position(a, exact, out, cap);
        appendf(out, cap, ", %d px", text_sizes[a->settings.text_size]);
        append_name(out, cap, font_family_name(a->settings.family));
        if (a->settings.story_vertical) appendf(out, cap, ", vertical reading");
        return true;
    default:
        return false;
    }
}

static void browse_describe_confirm(const App *a, char *out, size_t cap)
{
    if (a->confirm == CONFIRM_CATALOG) appendf(out, cap, ", asking to remove the catalog");
}

/* "Remove this catalog?" was answered with yes. */
static void browse_confirmed(App *a, int what)
{
    if (what == CONFIRM_CATALOG && a->catalogs.count > 0)
        remove_catalog(a, a->cat_list.sel);
}

/* ... and what it says while it is asked; false if there is nothing to ask about. */
static bool browse_confirm_text(const App *a, const char **title, const char **name,
                             const char **first, const char **second)
{
    if (a->confirm != CONFIRM_CATALOG || a->catalogs.count == 0) return false;
    *name = a->catalogs.items[a->cat_list.sel].name;
    *title = "Remove this catalog?";
    *first = "It is deleted from the Memory Stick. What you asked for stays.";
    *second = "Make it again on your computer to have it back.";
    return true;
}

static void browse_handle_input(App *a, const Input *in)
{
    switch (a->screen) {
    case SCREEN_BROWSE: handle_browse(a, in); break;
    case SCREEN_CATALOG: handle_catalog(a, in); break;
    case SCREEN_WORK: handle_work(a, in); break;
    default: break;
    }
}

static void browse_draw(App *a, Canvas *c)
{
    switch (a->screen) {
    case SCREEN_BROWSE: draw_browse(a, c); break;
    case SCREEN_CATALOG: draw_catalog(a, c); break;
    case SCREEN_WORK: draw_work(a, c); break;
    default: break;
    }
}

/* Leaving: everything here is given back. */
static void browse_shutdown(App *a)
{
    catalog_close(&a->catalog);
    catalog_list_free(&a->catalogs);
    requests_free(&a->requests);
}
