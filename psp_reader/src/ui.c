#include "ui.h"

#include <stdio.h>
#include <string.h>

#include "platform.h"

/* ---- themes -------------------------------------------------------------- */

static const Theme themes[THEME_COUNT] = {
    [THEME_DARK] = {
        .bg = PIX_HEX(0x000000),
        .text = PIX_HEX(0xD8D4CA),          /* off-white: easier on the eyes than pure white */
        .dim = PIX_HEX(0x8F8A80),
        .faint = PIX_HEX(0x45423D),
        .rule = PIX_HEX(0x2C2A27),
        .bar = PIX_HEX(0x121110),
        .select = PIX_HEX(0x262321),
        .accent = PIX_HEX(0xD9584E),
        .on_accent = PIX_HEX(0xFFFFFF),
        .quote = PIX_HEX(0x5C5750),
    },
    [THEME_LIGHT] = {
        .bg = PIX_HEX(0xF6F1E7),            /* warm paper */
        .text = PIX_HEX(0x1E1B17),
        .dim = PIX_HEX(0x6F695E),
        .faint = PIX_HEX(0xC4BCAD),
        .rule = PIX_HEX(0xDCD4C5),
        .bar = PIX_HEX(0xEAE3D5),
        .select = PIX_HEX(0xE3D9C8),
        .accent = PIX_HEX(0x990000),        /* the archive's red */
        .on_accent = PIX_HEX(0xFFFFFF),
        .quote = PIX_HEX(0xB5AC9C),
    },
};

Theme theme;

void ui_set_theme(int id)
{
    theme = themes[CLAMP(id, 0, THEME_COUNT - 1)];
}

/* ---- text ---------------------------------------------------------------- */

int ui_text(Canvas *c, FontId font, int x, int baseline, const char *s, pixel_t color)
{
    return text_draw(c, font, x, baseline - font_ascent(font), s, -1, color);
}

void ui_text_fit(Canvas *c, FontId font, int x, int baseline, int max_w, const char *s, pixel_t color)
{
    if (max_w > 0) text_draw_fit(c, font, x, baseline - font_ascent(font), max_w, s, color);
}

void ui_text_right(Canvas *c, FontId font, int right, int baseline, const char *s, pixel_t color)
{
    ui_text(c, font, right - text_width(font, s, -1), baseline, s, color);
}

void ui_text_center(Canvas *c, FontId font, int center, int baseline, const char *s, pixel_t color)
{
    ui_text(c, font, center - text_width(font, s, -1) / 2, baseline, s, color);
}

void ui_format_count(int n, char *out, size_t cap)
{
    char digits[16], buf[24];
    int len, o = 0;

    if (n < 0) n = 0;
    len = snprintf(digits, sizeof(digits), "%d", n);
    for (int i = 0; i < len; i++) {
        if (i > 0 && (len - i) % 3 == 0) buf[o++] = ',';
        buf[o++] = digits[i];
    }
    buf[o] = '\0';
    str_copy(out, cap, buf);
}

void ui_status(char *out, size_t cap)
{
    int hour = 0, minute = 0, battery;
    bool charging = false;

    platform_clock(&hour, &minute);
    battery = platform_battery(&charging);
    if (battery >= 0)
        snprintf(out, cap, "%02d:%02d   %d%%%s", hour, minute, battery, charging ? "+" : "");
    else
        snprintf(out, cap, "%02d:%02d", hour, minute);
}

/* ---- bars ---------------------------------------------------------------- */

void ui_header(Canvas *c, const char *title, const char *detail)
{
    char status[32];
    int baseline = UI_HEADER_H - 8;
    int right = SCREEN_W - 10;
    int x, room;

    gfx_fill_rect(c, 0, 0, SCREEN_W, UI_HEADER_H, theme.bar);
    gfx_fill_rect(c, 0, UI_HEADER_H - 1, SCREEN_W, 1, theme.rule);

    ui_status(status, sizeof(status));
    right -= text_width(FONT_UI_SMALL, status, -1);
    ui_text(c, FONT_UI_SMALL, right, baseline, status, theme.dim);

    room = right - 12 - 14;
    if (detail && detail[0]) {
        /* the detail gives way to the title: it is only shown if both fit */
        int detail_w = text_width(FONT_UI_SMALL, detail, -1);
        int title_w = text_width(FONT_UI_TITLE, title, -1);
        if (title_w + 12 + detail_w <= room) {
            x = ui_text(c, FONT_UI_TITLE, 12, baseline, title, theme.text);
            ui_text(c, FONT_UI_SMALL, x + 12, baseline, detail, theme.dim);
            return;
        }
    }
    ui_text_fit(c, FONT_UI_TITLE, 12, baseline, room, title, theme.text);
}

/* The face buttons get their PlayStation colours, toned to suit the theme. */
static pixel_t button_color(const char *button)
{
    pixel_t color;

    if (strcmp(button, GLYPH_CROSS) == 0) color = PIX_HEX(0x6C8FE0);
    else if (strcmp(button, GLYPH_CIRCLE) == 0) color = PIX_HEX(0xE0605A);
    else if (strcmp(button, GLYPH_TRIANGLE) == 0) color = PIX_HEX(0x4DB58A);
    else if (strcmp(button, GLYPH_SQUARE) == 0) color = PIX_HEX(0xD070B8);
    else return theme.text;
    /* on the light theme, darken them enough to read on paper */
    return gfx_luma(theme.bg) > 128 ? gfx_mix(color, PIX_HEX(0x000000), 96) : color;
}

void ui_footer(Canvas *c, const Hint *hints, int count)
{
    int top = SCREEN_H - UI_FOOTER_H;
    int baseline = SCREEN_H - 5;
    int x = 10;

    gfx_fill_rect(c, 0, top, SCREEN_W, UI_FOOTER_H, theme.bar);
    gfx_fill_rect(c, 0, top, SCREEN_W, 1, theme.rule);
    ui_hints(c, x, baseline, hints, count);
}

int ui_hints(Canvas *c, int x, int baseline, const Hint *hints, int count)
{
    for (int i = 0; i < count; i++) {
        x = ui_text(c, FONT_UI_SMALL, x, baseline, hints[i].button, button_color(hints[i].button));
        x = ui_text(c, FONT_UI_SMALL, x + 4, baseline, hints[i].label, theme.dim);
        x += 13;
    }
    return x;
}

void ui_progress(Canvas *c, int x, int y, int w, int h, int permille, pixel_t fill)
{
    int done = w * CLAMP(permille, 0, 1000) / 1000;

    gfx_fill_rect(c, x, y, w, h, theme.faint);
    if (permille > 0 && done < 2) done = 2;         /* started: show at least a sliver */
    gfx_fill_rect(c, x, y, MIN(done, w), h, fill);
}

void ui_scrollbar(Canvas *c, int y, int h, int count, int top, int visible)
{
    int thumb_h, thumb_y;

    if (count <= visible || h <= 0) return;
    thumb_h = MAX(12, h * visible / count);
    thumb_y = y + (h - thumb_h) * top / (count - visible);
    gfx_fill_rect(c, SCREEN_W - 4, thumb_y, 2, thumb_h, theme.faint);
}

void ui_message(Canvas *c, const char *title, const char *line1, const char *line2, const char *line3)
{
    const char *lines[3] = {line1, line2, line3};
    int y = SCREEN_H / 2 - 22;

    ui_text_center(c, FONT_UI_TITLE, SCREEN_W / 2, y, title, theme.text);
    y += 8;
    for (int i = 0; i < 3; i++) {
        if (!lines[i]) continue;
        y += 17;
        ui_text_center(c, FONT_UI, SCREEN_W / 2, y, lines[i], theme.dim);
    }
}

/* ---- lists --------------------------------------------------------------- */

static void list_keep_visible(List *l, int visible)
{
    int max_top = MAX(0, l->count - visible);

    if (l->sel < l->top) l->top = l->sel;
    if (l->sel >= l->top + visible) l->top = l->sel - visible + 1;
    l->top = CLAMP(l->top, 0, max_top);
}

void list_reset(List *l, int count, int sel, int visible)
{
    l->count = MAX(count, 0);
    l->sel = l->count ? CLAMP(sel, 0, l->count - 1) : 0;
    /* open with the selection a couple of rows down, so there is context above */
    l->top = MAX(0, l->sel - visible / 3);
    list_keep_visible(l, visible);
}

bool list_input(List *l, uint32_t pressed, uint32_t repeat, int visible)
{
    int before = l->sel;

    if (l->count <= 0) return false;
    if (repeat & BTN_UP) {
        if (l->sel > 0) l->sel--;
        else if (pressed & BTN_UP) l->sel = l->count - 1;       /* wrap only on a fresh press */
    }
    if (repeat & BTN_DOWN) {
        if (l->sel < l->count - 1) l->sel++;
        else if (pressed & BTN_DOWN) l->sel = 0;
    }
    if (repeat & BTN_L) l->sel = MAX(0, l->sel - visible);
    if (repeat & BTN_R) l->sel = MIN(l->count - 1, l->sel + visible);
    list_keep_visible(l, visible);
    return l->sel != before;
}

/* ---- toasts -------------------------------------------------------------- */

static struct {
    char text[96];
    uint32_t until;
    bool active;
} toast;

void ui_toast(const char *text, uint32_t now_ms, uint32_t duration_ms)
{
    str_copy(toast.text, sizeof(toast.text), text);
    toast.until = now_ms + duration_ms;
    toast.active = true;
}

bool ui_toast_active(uint32_t now_ms)
{
    if (toast.active && (int32_t)(now_ms - toast.until) >= 0) toast.active = false;
    return toast.active;
}

const char *ui_toast_text(uint32_t now_ms)
{
    return ui_toast_active(now_ms) ? toast.text : NULL;
}

void ui_toast_clear(void)
{
    toast.active = false;
}

void ui_toast_draw(Canvas *c, uint32_t now_ms)
{
    int w, x, y = SCREEN_H - 58, h = 26;
    bool dark;

    if (!ui_toast_active(now_ms)) return;
    w = MIN(text_width(FONT_UI, toast.text, -1) + 28, SCREEN_W - 24);
    x = (SCREEN_W - w) / 2;
    /* the toast inverts the theme so it stands out from the page */
    dark = gfx_luma(theme.bg) < 128;
    gfx_round_rect(c, x, y, w, h, 12, dark ? PIX_HEX(0xE9E5DC) : PIX_HEX(0x26231F), CORNERS_ALL);
    ui_text_fit(c, FONT_UI, x + 14, y + 17, w - 28, toast.text, dark ? PIX_HEX(0x1A1815) : PIX_HEX(0xF2EEE6));
}
