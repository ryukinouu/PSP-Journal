/* Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE). */

/* The Pro version's screens (see app_types.inc): included by main.c once the
 * application's state is laid out. */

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
static bool keeps_time(const App *a);

static void start_timings(App *a);
static void time_frame(App *a, bool presented);
static void note_timings(App *a);
static bool open_pictures(App *a, int chapter, uint32_t offset, bool at_end);
static void set_comic_layout(App *a, int layout);
static int next_comic_layout(const ComicView *v);
static void handle_comic(App *a, const Input *in);
static void draw_comic_bar(App *a, Canvas *c, int w, int h);
static void draw_comic(App *a, Canvas *c);
static uint32_t clock_ms(void);
static uint32_t decoding_time(const App *a);

static void start_timings(App *a)
{
    Timings *t = &a->timings;
    FILE *fp;

    path_join(t->path, sizeof(t->path), platform_root(), "timings.txt");
    fp = t->path[0] ? fopen(t->path, "r") : NULL;
    if (!fp) return;
    fclose(fp);
    t->on = true;
}

/* A trip round the main loop is over: `presented` says a frame was shown. */
static void time_frame(App *a, bool presented)
{
    Timings *t = &a->timings;
    uint32_t now;

    if (!t->on) return;
    if (a->screen != SCREEN_COMIC) {
        t->in_row = false;
        return;
    }
    now = SDL_GetTicks();
    if (presented && t->in_row) {
        uint32_t gap = now - t->last_ms;

        t->frames++;
        if (gap > FRAME_MS * 3 / 2) t->late++;
        if (gap > FRAME_MS * 5 / 2) t->later++;
    }
    t->in_row = presented;
    t->last_ms = now;
}

/* The chapter of a comic that is open is about to be closed. */
static void note_timings(App *a)
{
    Timings *t = &a->timings;
    const Comic *c = &a->comic.comic;
    FILE *fp;

    if (!t->on || !c->open) return;
    fp = fopen(t->path, "a");
    if (fp) {
        fprintf(fp, "%s, %s: %u frames in a row, %u of them a refresh late and %u later than that; "
                "a frame is drawn in %u ms; %d pictures, read in %u ms and decoded in %u ms, "
                "the longest step %u ms; %d MHz\n", c->path, comic_ways[a->comic.layout],
                (unsigned)t->frames, (unsigned)(t->late - t->later), (unsigned)t->later,
                (unsigned)a->draw_ms, c->decoded, (unsigned)c->read_ms, (unsigned)c->decode_ms,
                (unsigned)c->longest_ms, platform_cpu_mhz());
        fclose(fp);
    }
    t->frames = t->late = t->later = 0;
    t->in_row = false;
}

/* Open chapter `chapter` of a comic at row `offset` of its strip. */
static bool open_pictures(App *a, int chapter, uint32_t offset, bool at_end)
{
    char path[PATH_MAX_LEN];
    Uint32 started = SDL_GetTicks();
    const Comic *c = &a->comic.comic;

    book_chapter_path(&a->book, chapter, path, sizeof(path));
    note_timings(a);            /* (of the chapter that was open) */
    if (!path[0] || !comicview_open(&a->comic, path, offset, at_end, a->settings.comic_layout)) {
        ui_toast("This chapter could not be opened", a->now, 2500);
        if (a->screen == SCREEN_COMIC) a->screen = SCREEN_CHAPTERS;
        a->dirty = true;
        return false;
    }
    app_log(a, "open %s: %d pages; %u rows in %d pictures for vertical reading, %u in %d at full width, "
            "%d whole pages; %u ms, heap %ld", path, c->page_count,
            (unsigned)c->strips[COMIC_TALL].h, c->strips[COMIC_TALL].pieces,
            (unsigned)c->strips[COMIC_WIDE].h, c->strips[COMIC_WIDE].pieces, c->whole_pieces,
            (unsigned)(SDL_GetTicks() - started), platform_heap_used());

    ui_toast_clear();           /* ("Press again for the next chapter" has been answered) */
    a->chapter = chapter;
    a->screen = SCREEN_COMIC;
    a->pending_dir = 0;
    a->last_target = (int)comicview_offset(&a->comic);
    a->last_move_ms = a->now;
    a->last_save_ms = a->now;
    a->bar_until = a->now + COMIC_BAR_MS;
    a->dirty = true;
    return true;
}

/* How comics are shown: one of the three ways of comicview.h.  A webtoon has
 * no pages to lay side by side: asked for that, it is in vertical reading. */
static void set_comic_layout(App *a, int layout)
{
    a->settings.comic_layout = layout;
    a->settings_dirty = true;
    a->dirty = true;
    if (a->screen != SCREEN_COMIC) return;
    if (!comicview_set_layout(&a->comic, layout)) comicview_set_layout(&a->comic, COMIC_VERTICAL);
    a->last_target = (int)comicview_offset(&a->comic);
    a->bar_until = a->now + COMIC_BAR_MS;
}

/* The way Square changes to: the next of the three; of the two, in a webtoon. */
static int next_comic_layout(const ComicView *v)
{
    int next = (v->layout + 1) % COMIC_LAYOUTS;

    if (next == COMIC_SIDE && !comicview_can_side(v)) next = (next + 1) % COMIC_LAYOUTS;
    return next;
}

static void handle_comic(App *a, const Input *in)
{
    ComicView *v = &a->comic;
    uint32_t fresh = in->pressed;
    bool moved = false;

    if (fresh & BTN_CIRCLE) {
        leave_chapter(a);
        return;
    }
    if (fresh & BTN_START) save_progress(a, true);
    if (fresh & BTN_SQUARE) {
        set_comic_layout(a, next_comic_layout(v));
        ui_toast(comic_layouts[v->layout], a->now, 1200);
    }

    if (v->layout == COMIC_SIDE) {
        /* two pages at a time.  Left and right turn the way the book opens:
         * in a manga the next pages are to the left */
        bool rtl = comicview_right_to_left(v);
        uint32_t on = BTN_R | BTN_CROSS | BTN_DOWN | (rtl ? BTN_LEFT : BTN_RIGHT);
        uint32_t back = BTN_L | BTN_UP | (rtl ? BTN_RIGHT : BTN_LEFT);

        int from = v->page;

        if (in->repeat & on) {
            if (comicview_page(v, +1)) moved = true;
            else if ((fresh & on) && change_chapter(a, +1, false)) return;
        }
        if (in->repeat & back) {
            if (comicview_page(v, -1)) moved = true;
            else if ((fresh & back) && change_chapter(a, -1, true)) return;
        }
        /* a press turns the page as a leaf is turned; a button held down
         * leafs through, too quickly for that */
        if (moved && (fresh & (on | back))) comicview_turn(v, from, a->now);
    } else {
        /* Vertical reading is held sideways, the PSP's left end down.  Held
         * so, Left is the arrow that points down and Right the one that
         * points up; Up and Down point left and right; L is the lower of
         * the two shoulder buttons; and the stick's down is its left.  At
         * full width the PSP is held as usual. */
        bool sideways = v->layout == COMIC_VERTICAL;
        uint32_t down = sideways ? BTN_LEFT : BTN_DOWN, up = sideways ? BTN_RIGHT : BTN_UP;
        uint32_t next = sideways ? BTN_DOWN : BTN_RIGHT, prev = sideways ? BTN_UP : BTN_LEFT;
        uint32_t on = (sideways ? BTN_L : BTN_R) | BTN_CROSS, back = sideways ? BTN_R : BTN_L;

        /* as in a chapter of text: at either end, the same buttons carry on
         * into the next chapter */
        if (in->repeat & down) {
            if (comicview_step(v, +1)) moved = true;
            else if ((fresh & down) && change_chapter(a, +1, false)) return;
        }
        if (in->repeat & up) {
            if (comicview_step(v, -1)) moved = true;
            else if ((fresh & up) && change_chapter(a, -1, true)) return;
        }
        if (in->repeat & on) {
            if (comicview_page(v, +1)) moved = true;
            else if ((fresh & on) && change_chapter(a, +1, false)) return;
        }
        if (in->repeat & back) {
            if (comicview_page(v, -1)) moved = true;
            else if ((fresh & back) && change_chapter(a, -1, true)) return;
        }
        if ((fresh & next) && change_chapter(a, +1, false)) return;
        if ((fresh & prev) && change_chapter(a, -1, false)) return;
        comicview_analog(v, sideways ? -in->analog_x : in->analog_y);
    }
    if (moved) {
        a->pending_dir = 0;
        a->dirty = true;
    }
}

/* Where you are in a chapter of a comic: a line along the bottom edge of the
 * top left `w` x `h` of the canvas, over the picture. */
static void draw_comic_bar(App *a, Canvas *c, int w, int h)
{
    char left[200], right[96], status[32];
    int top = h - READER_FOOTER_H;
    int baseline = h - 4;
    int first, last, total, x;

    gfx_blend_rect(c, 0, top, w, READER_FOOTER_H, theme.bg, 235);
    ui_progress(c, 0, top, w, 1, comicview_permille(&a->comic), theme.accent);

    comicview_pages(&a->comic, &first, &last, &total);
    ui_status(status, sizeof(status));
    if (last > first)
        snprintf(right, sizeof(right), "%d-%d / %d      %s", first, last, total, status);
    else
        snprintf(right, sizeof(right), "%d / %d      %s", first, total, status);
    x = w - 10 - text_width(FONT_UI_SMALL, right, -1);
    ui_text(c, FONT_UI_SMALL, x, baseline, right, theme.dim);

    if (a->book.count == 1)
        str_copy(left, sizeof(left), a->book.title);
    else
        book_chapter_label(&a->book, a->chapter, left, sizeof(left));
    ui_text_fit(c, FONT_UI_SMALL, 10, baseline, x - 30, left, theme.dim);
}

/* In vertical reading the PSP is held sideways.  What is said over the
 * picture (where you are, a toast) is then drawn the right way up for the
 * eye, on the foot of the picture as it is held: so many of its rows. */
#define SIDEWAYS_ROWS 64

/* A chapter of a comic: the picture has the whole screen.  Where you are
 * shows along the bottom edge for a moment, over the picture. */
static void draw_comic(App *a, Canvas *c)
{
    static pixel_t foot[SCREEN_H * SIDEWAYS_ROWS];
    bool sideways = a->comic.comic.open && a->comic.layout == COMIC_VERTICAL && !a->options_open && !a->confirm;

    comicview_draw(&a->comic, c);
    a->bar_shown = (int32_t)(a->bar_until - a->now) > 0;
    a->toast_sideways = sideways;
    if (!sideways) {
        if (a->bar_shown) draw_comic_bar(a, c, SCREEN_W, SCREEN_H);
    } else if (a->bar_shown || ui_toast_active(a->now)) {
        Canvas up;

        gfx_init(&up, foot, SCREEN_H, SCREEN_H, SIDEWAYS_ROWS);
        gfx_sideways_get(&up, c, SCREEN_W - SIDEWAYS_ROWS);
        if (a->bar_shown) draw_comic_bar(a, &up, SCREEN_H, SIDEWAYS_ROWS);
        ui_toast_draw_in(&up, a->now, SCREEN_H, SIDEWAYS_ROWS);
        gfx_sideways_put(c, &up, SCREEN_W - SIDEWAYS_ROWS);
    }
}

static uint32_t clock_ms(void)
{
    return SDL_GetTicks();
}

static uint32_t decoding_time(const App *a)
{
    uint32_t spent = clock_ms() - a->frame_ms;
    uint32_t rest = a->dirty ? a->draw_ms + 3 : 2;

    return spent + rest + 2 <= FRAME_MS ? FRAME_MS - spent - rest : 2;
}

/* ---- what the application asks (the hooks in main.c) ---------------------- */

/* The reading position of the open chapter of pictures, for save_progress. */
static bool pro_place(App *a, Bookmark *m, bool announce)
{
    if (!a->comic.comic.open) return false;
    m->offset = comicview_offset(&a->comic);
    m->chapter_permille = comicview_permille(&a->comic);
    if (announce) a->bar_until = a->now + COMIC_BAR_MS;
    return true;
}

/* The chapter of pictures that is open is left. */
static void close_pictures(App *a)
{
    note_timings(a);
    comicview_close(&a->comic);
}

/* Is the open chapter of pictures at rest (for the quiet bookmark saves)? */
static bool pro_still(const App *a)
{
    return a->comic.comic.open && a->comic.scroll == a->comic.target;
}

/* describe_screen for the screens here; false for any other. */
static bool pro_describe_screen(const App *a, bool exact, char *out, size_t cap)
{
    switch (a->screen) {
    case SCREEN_COMIC: {
        int first, last, total;

        comicview_pages(&a->comic, &first, &last, &total);
        appendf(out, cap, "chapter %d, %s", a->chapter + 1, comic_ways[a->comic.layout]);
        if (last > first) appendf(out, cap, ", pages %d-%d of %d", first, last, total);
        else appendf(out, cap, ", page %d of %d", first, total);
        appendf(out, cap, ", %s", comicview_at_start(&a->comic) ? "start"
                                  : comicview_at_end(&a->comic) ? "end" : "middle");
        if (exact) appendf(out, cap, ", row %u", (unsigned)comicview_offset(&a->comic));
        if (a->comic.turning) appendf(out, cap, ", turning the page");
        if (!comicview_ready(&a->comic)) appendf(out, cap, ", still drawing");
        return true;
    }
    default:
        return false;
    }
}

/* A comic: how bright the picture is, left and right of the middle, from 0
 * (black) to 7 (white).  The sample's pages each have a shade of their own,
 * so this says which page is where.  (Held sideways, that row is the middle
 * of the page from top to foot, where the samples are drawn on: a row a
 * quarter of the way in is looked at) */
static void pro_describe_shot(const App *a, const Canvas *c, char *what, size_t cap)
{
    if (a->screen == SCREEN_COMIC && !a->options_open && !a->confirm) {
        int row = a->comic.layout == COMIC_VERTICAL ? SCREEN_H / 4 : SCREEN_H / 2;

        appendf(what, cap, ", shades %d %d",
                gfx_luma(c->px[row * c->pitch + SCREEN_W / 4]) >> 5,
                gfx_luma(c->px[row * c->pitch + SCREEN_W * 3 / 4]) >> 5);
    }
}

/* A row of the options panel below the base version's was changed. */
static void pro_option(App *a, int row, int dir)
{
    (void)row;
    set_comic_layout(a, (a->settings.comic_layout + dir + COMIC_LAYOUTS) % COMIC_LAYOUTS);
}

/* What those rows say, and whether what is open is held sideways. */
static void pro_option_values(const App *a, const char **values, bool *sideways)
{
    values[4] = comic_layouts[a->settings.comic_layout];
    if (a->screen == SCREEN_COMIC) *sideways = a->comic.layout == COMIC_VERTICAL;
}

/* What the buttons do in a comic, for the options panel; false anywhere else. */
static bool pro_option_keys(const App *a, bool sideways, char *keys, size_t cap)
{
    const char *next;

    if (a->screen != SCREEN_COMIC) return false;
    next = comic_ways[next_comic_layout(&a->comic)];
    if (a->comic.layout == COMIC_SIDE)
        snprintf(keys, cap, "L / R  " GLYPH_LEFTRIGHT " pages     " GLYPH_SQUARE " %s", next);
    else
        snprintf(keys, cap, "%s scroll     L / R page     %s chapter     " GLYPH_SQUARE " %s",
                 sideways ? GLYPH_LEFTRIGHT : GLYPH_UPDOWN, sideways ? GLYPH_UPDOWN : GLYPH_LEFTRIGHT, next);
    return true;
}

static void pro_handle_input(App *a, const Input *in)
{
    switch (a->screen) {
    case SCREEN_COMIC: handle_comic(a, in); break;
    default: break;
    }
}

static void pro_draw(App *a, Canvas *c)
{
    a->bar_shown = false;
    switch (a->screen) {
    case SCREEN_COMIC: draw_comic(a, c); break;
    default: break;
    }
}

/* Between frames: a comic's pictures, and the PSP at full speed for them. */
static void pro_tick(App *a)
{
    platform_full_speed(a->screen == SCREEN_COMIC);
    if (a->screen == SCREEN_COMIC) {
        int at;

        if (comicview_animate(&a->comic, a->now)) a->dirty = true;
        /* make the pictures around the page ready, a little each frame: for
         * longer while there is nothing to draw.  A scripted run does not
         * wait for the clock: what it photographs is always complete */
        if (comicview_work(&a->comic, keeps_time(a) ? clock_ms : NULL, decoding_time(a))) a->dirty = true;
        at = (int)comicview_offset(&a->comic);
        if (at != a->last_target) {
            a->last_target = at;
            a->last_move_ms = a->now;
            a->dirty = true;
        }
        autosave(a);
        if (a->frame % 60 == 0 && (int32_t)(a->now - a->last_input_ms) < KEEP_AWAKE_MS)
            platform_keep_awake();
        if (a->bar_shown && (int32_t)(a->bar_until - a->now) <= 0) a->dirty = true;
    }
}

/* Leaving: everything here is given back. */
static void pro_shutdown(App *a)
{
    note_timings(a);
    comicview_close(&a->comic);
    if (a->screen == SCREEN_CHAPTERS || a->screen == SCREEN_READER || a->screen == SCREEN_COMIC)
        book_close(&a->book);
}
