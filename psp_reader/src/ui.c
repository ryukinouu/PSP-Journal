#include "ui.h"

#include <stdio.h>
#include <string.h>

#include "platform.h"

/* ---- themes -------------------------------------------------------------- */

/*
 * The dark theme is Raven Suite's own look: blue-black ink, with the colour
 * this app has in the hub for what matters.  The light one is paper to read
 * on in daylight, with the same colour made deep enough to read on it.
 * The pink one is rose paper with plum ink, and hearts here and there.  Its
 * colours are ones 16-bit colour holds exactly, so the pinks stay one hue:
 * rounded to 5-6-5 bits, a pale pink otherwise drifts towards lilac.
 *
 * A toast is raised ink on the first two themes: it stands out from paper, and
 * from the page's own ink by its edge.
 *
 * Then, in the order △ goes round them:
 *
 *   Sepia      old paper, deeper and warmer than the light theme's, with brown
 *              ink and a rust accent: the e-reader classic for long sessions.
 *   Forest     pale sage, the green page reading apps offer for tired eyes,
 *              with forest-green ink and leaves.
 *   Dusk       a violet evening sky: lavender text and accent, and a pale gold
 *              crescent moon.
 *   Night      for reading in the dark.  True black, text a dim warm parchment
 *              (8.5:1, well short of white's glare), amber for what matters
 *              and nothing blue; small dim stars.  Colours from elsewhere (the
 *              buttons', authors') are toned down with it.
 *   High contrast  white on black with yellow: text, the selected row and the
 *              accent 13:1 or more, and edges that are seen rather than sensed.
 *   Monochrome  black, white and the greys between, and no colour at all:
 *              white is for what matters.  Colours from elsewhere (the
 *              buttons', the app's tile, authors') become the grey that is as
 *              bright as they are.
 *
 * In these six, text on each page, on a selected row and in a panel is 7:1 or
 * more against what it is on (Night's selected row 7.4), and secondary text
 * 4.5:1 or more.
 */

/* One of the 32 greys that 16-bit colour holds with no cast: red and blue at
 * `n` of 31, and green at the nearest of its 63. */
#define GREY(n) ((pixel_t)(((n) << 11) | ((((n) * 63 + 15) / 31) << 5) | (n)))

static const Theme themes[THEME_COUNT] = {
    [THEME_DARK] = {
        .name = "Dark",
        .bg = PIX_HEX(0x0B0D13),
        .text = PIX_HEX(0xDDE1EC),          /* a little under white: easier on the eyes */
        .dim = PIX_HEX(0x9CA3B5),
        .faint = PIX_HEX(0x2A3040),
        .rule = PIX_HEX(0x1E2129),
        .outline = PIX_HEX(0x363B49),
        .bar = PIX_HEX(0x080810),            /* ink-0, as near as 16-bit colour gets without a green cast */
        .panel = PIX_HEX(0x161A24),
        .select = PIX_HEX(0x2B1E24),        /* a tenth of the accent over ink ... */
        .select_line = PIX_HEX(0x7A4042),   /* ... and four tenths */
        .accent = PIX_HEX(0xF0716A),
        .on_accent = PIX_HEX(0x07080C),
        .quote = PIX_HEX(0x3A4152),
        .scrim = PIX_HEX(0x000008),         /* black, as near as 16-bit colour gets without a green cast */
        .toast = PIX_HEX(0x1E2330),
        .toast_line = PIX_HEX(0x474E61),
        .toast_text = PIX_HEX(0xEEF0F6),
    },
    [THEME_LIGHT] = {
        .name = "Light",
        .bg = PIX_HEX(0xF5F2EA),            /* paper */
        .text = PIX_HEX(0x1B1D25),
        .dim = PIX_HEX(0x646A7A),
        .faint = PIX_HEX(0xCFCBC1),
        .rule = PIX_HEX(0xDFDBD1),
        .outline = PIX_HEX(0xBDB9B0),
        .bar = PIX_HEX(0xEAE6DC),
        .panel = PIX_HEX(0xFBF9F4),
        .select = PIX_HEX(0xF2DDD6),
        .select_line = PIX_HEX(0xDD9D94),
        .accent = PIX_HEX(0xC9483F),
        .on_accent = PIX_HEX(0xFFFFFF),
        .quote = PIX_HEX(0xB9B4A9),
        .scrim = PIX_HEX(0x000008),
        .toast = PIX_HEX(0x1E2330),
        .toast_line = PIX_HEX(0x474E61),
        .toast_text = PIX_HEX(0xEEF0F6),
    },
    [THEME_PINK] = {
        .name = "Pink",
        .bg = PIX_HEX(0xFFE7EF),            /* rose paper */
        .text = PIX_HEX(0x422039),          /* plum */
        .dim = PIX_HEX(0x84556B),
        .faint = PIX_HEX(0xF7C7D6),
        .rule = PIX_HEX(0xF7CFDE),
        .outline = PIX_HEX(0xEFAAC6),
        .bar = PIX_HEX(0xFFDBE7),
        .panel = PIX_HEX(0xFFF3F7),
        .select = PIX_HEX(0xFFCFDE),
        .select_line = PIX_HEX(0xF78EB5),
        .accent = PIX_HEX(0xCE246B),        /* raspberry: deep enough for small text on the paper */
        .on_accent = PIX_HEX(0xFFFFFF),
        .quote = PIX_HEX(0xEFA2BD),
        .scrim = PIX_HEX(0x391831),         /* plum: the page behind the panel stays rosy */
        .toast = PIX_HEX(0x4A2042),         /* plum, edged in pink */
        .toast_line = PIX_HEX(0xF78EB5),
        .toast_text = PIX_HEX(0xFFF3F7),
        .charm = PIX_HEX(0xEF518C),         /* the hearts: brighter than the accent */
        .motif = MOTIF_HEARTS,
    },
    [THEME_SEPIA] = {
        .name = "Sepia",
        .bg = PIX_HEX(0xF4E6CB),            /* old paper */
        .text = PIX_HEX(0x3B2A1A),          /* brown ink */
        .dim = PIX_HEX(0x6E5843),
        .faint = PIX_HEX(0xDCC9A9),
        .rule = PIX_HEX(0xDFCDAA),
        .outline = PIX_HEX(0xCDB794),
        .bar = PIX_HEX(0xEBDBBC),
        .panel = PIX_HEX(0xFAF1E0),
        .select = PIX_HEX(0xF0D6B8),
        .select_line = PIX_HEX(0xCF9C70),
        .accent = PIX_HEX(0xA34A1C),        /* rust */
        .on_accent = PIX_HEX(0xFFFFFF),
        .quote = PIX_HEX(0xCDB18A),
        .scrim = PIX_HEX(0x2A1A0C),         /* brown: the page behind the panel stays warm */
        .toast = PIX_HEX(0x3B2A1A),         /* the ink, raised */
        .toast_line = PIX_HEX(0x9A7550),
        .toast_text = PIX_HEX(0xF8EEDC),
    },
    [THEME_FOREST] = {
        .name = "Forest",
        .bg = PIX_HEX(0xDCE8D2),            /* sage */
        .text = PIX_HEX(0x1C3022),          /* forest green, all but black */
        .dim = PIX_HEX(0x466250),
        .faint = PIX_HEX(0xBACDB0),
        .rule = PIX_HEX(0xC8D9BE),
        .outline = PIX_HEX(0xA6BD9B),
        .bar = PIX_HEX(0xD0E0C4),
        .panel = PIX_HEX(0xEAF2E3),
        .select = PIX_HEX(0xC6DDB9),
        .select_line = PIX_HEX(0x80B286),
        .accent = PIX_HEX(0x24703C),        /* fern */
        .on_accent = PIX_HEX(0xFFFFFF),
        .quote = PIX_HEX(0x98B78C),
        .scrim = PIX_HEX(0x0E2416),
        .toast = PIX_HEX(0x1D3826),
        .toast_line = PIX_HEX(0x6AAE78),
        .toast_text = PIX_HEX(0xEEF6EA),
        .charm = PIX_HEX(0x3E8E52),         /* the leaves */
        .motif = MOTIF_LEAVES,
    },
    [THEME_DUSK] = {
        .name = "Dusk",
        .bg = PIX_HEX(0x221D30),            /* violet, after sunset */
        .text = PIX_HEX(0xE9E1F3),
        .dim = PIX_HEX(0xA99CC0),
        .faint = PIX_HEX(0x3D3552),
        .rule = PIX_HEX(0x312A43),
        .outline = PIX_HEX(0x4C4366),
        .bar = PIX_HEX(0x1A1626),
        .panel = PIX_HEX(0x2C2640),
        .select = PIX_HEX(0x352C4D),
        .select_line = PIX_HEX(0x7C68A8),
        .accent = PIX_HEX(0xC4A5F2),        /* lavender */
        .on_accent = PIX_HEX(0x1A1626),
        .quote = PIX_HEX(0x574C75),
        .scrim = PIX_HEX(0x0A0612),
        .toast = PIX_HEX(0x342C4A),
        .toast_line = PIX_HEX(0x8E78C0),
        .toast_text = PIX_HEX(0xF3EEFA),
        .charm = PIX_HEX(0xE6CC8A),         /* a pale gold moon */
        .motif = MOTIF_MOON,
    },
    [THEME_NIGHT] = {
        .name = "Night",
        .bg = PIX_HEX(0x000000),            /* true black, bars and all */
        .text = PIX_HEX(0xB3A086),          /* dim, warm parchment */
        .dim = PIX_HEX(0x92826C),
        .faint = PIX_HEX(0x2A241C),
        .rule = PIX_HEX(0x1C1812),
        .outline = PIX_HEX(0x3A3227),
        .bar = PIX_HEX(0x000000),
        .panel = PIX_HEX(0x12100A),
        .select = PIX_HEX(0x1E160A),
        .select_line = PIX_HEX(0x5E4520),
        .accent = PIX_HEX(0xBC8436),        /* amber */
        .on_accent = PIX_HEX(0x000000),
        .quote = PIX_HEX(0x3A3127),
        .scrim = PIX_HEX(0x000000),
        .toast = PIX_HEX(0x14110C),
        .toast_line = PIX_HEX(0x4A3E2E),
        .toast_text = PIX_HEX(0xC2B095),
        .charm = PIX_HEX(0x8A7346),         /* stars, faint gold */
        .motif = MOTIF_STARS,
        .mute = 100,
    },
    [THEME_CONTRAST] = {
        .name = "High contrast",
        .bg = PIX_HEX(0x000000),
        .text = PIX_HEX(0xFFFFFF),
        .dim = PIX_HEX(0xCCCCCC),           /* a grey 16-bit colour holds exactly */
        .faint = PIX_HEX(0x4A494A),
        .rule = PIX_HEX(0x737173),
        .outline = PIX_HEX(0xC6C3C6),
        .bar = PIX_HEX(0x000000),
        .panel = PIX_HEX(0x000000),
        .select = PIX_HEX(0x302C00),
        .select_line = PIX_HEX(0xFFD60A),   /* the selected row is outlined in yellow */
        .accent = PIX_HEX(0xFFD60A),
        .on_accent = PIX_HEX(0x000000),
        .quote = PIX_HEX(0xC6C3C6),
        .scrim = PIX_HEX(0x000000),
        .toast = PIX_HEX(0x000000),
        .toast_line = PIX_HEX(0xFFD60A),
        .toast_text = PIX_HEX(0xFFFFFF),
    },
    [THEME_MONO] = {
        .name = "Monochrome",
        .bg = GREY(2),                      /* 0x101010 */
        .text = GREY(27),                   /* 0xDEDFDE: a little under white, as in Dark */
        .dim = GREY(19),                    /* 0x9C9E9C */
        .faint = GREY(6),
        .rule = GREY(4),
        .outline = GREY(8),
        .bar = GREY(1),
        .panel = GREY(3),
        .select = GREY(5),                  /* 0x292829 */
        .select_line = GREY(13),
        .accent = GREY(31),                 /* white */
        .on_accent = GREY(1),
        .quote = GREY(9),
        .scrim = GREY(0),
        .toast = GREY(6),
        .toast_line = GREY(12),
        .toast_text = GREY(30),
        .grey = 1,
    },
};

Theme theme;

void ui_set_theme(int id)
{
    theme = themes[CLAMP(id, 0, THEME_COUNT - 1)];
}

pixel_t ui_shade(pixel_t color)
{
    return theme.grey ? GREY((gfx_luma(color) * 31 + 127) / 255) : color;
}

pixel_t ui_muted(pixel_t color)
{
    color = ui_shade(color);
    return theme.mute ? gfx_mix(color, theme.bg, theme.mute) : color;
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

/* ---- shapes -------------------------------------------------------------- */

void ui_panel(Canvas *c, int x, int y, int w, int h, int radius, pixel_t fill, pixel_t line)
{
    gfx_round_rect(c, x, y, w, h, radius, line, CORNERS_ALL);
    gfx_round_rect(c, x + 1, y + 1, w - 2, h - 2, radius - 1, fill, CORNERS_ALL);
}

void ui_select(Canvas *c, int x, int y, int w, int h, int radius)
{
    ui_panel(c, x, y, w, h, radius, theme.select, theme.select_line);
}

int ui_pill(Canvas *c, int right, int baseline, const char *text, pixel_t color, pixel_t line, pixel_t fill)
{
    int w = text_width(FONT_UI_SMALL, text, -1) + 14;
    int x = right - w;

    ui_panel(c, x, baseline - 11, w, 15, 7, fill, line);
    ui_text(c, FONT_UI_SMALL, x + 7, baseline, text, color);
    return x;
}

/*
 * The app's tile, as Raven Suite draws it: an open book, in ink, on a rounded
 * square of the app's colour that runs from light at the top to deep at the
 * bottom.  The book is laid out on a 16 x 16 grid and scaled to `size`.
 */
void ui_app_tile(Canvas *c, int x, int y, int size)
{
    static const struct { uint8_t x, y, w, h; } strokes[] = {
        {3, 4, 4, 1}, {3, 4, 1, 7}, {3, 10, 4, 1},          /* the left page */
        {9, 4, 4, 1}, {12, 4, 1, 7}, {9, 10, 4, 1},         /* the right page */
        {7, 5, 2, 7},                                       /* the fold between them */
    };
    const pixel_t light = ui_muted(PIX_HEX(0xF4938E)), deep = ui_muted(PIX_HEX(0xB2544E));
    const pixel_t ink = ui_shade(PIX_HEX(0x07080C));
    Canvas saved = *c;
    int k = MAX(size / 16, 1);

    size = k * 16;
    for (int row = 0; row < size; row++) {
        /* one line of the tile at a time, each a shade deeper */
        int x0 = MAX(x, saved.cx0), x1 = MIN(x + size, saved.cx1);
        if (y + row < saved.cy0 || y + row >= saved.cy1 || x1 <= x0) continue;
        gfx_set_clip(c, x0, y + row, x1 - x0, 1);
        gfx_round_rect(c, x, y, size, size, size * 28 / 100, gfx_mix(light, deep, row * 256 / size),
                       CORNERS_ALL);
    }
    c->cx0 = saved.cx0;
    c->cy0 = saved.cy0;
    c->cx1 = saved.cx1;
    c->cy1 = saved.cy1;
    for (int i = 0; i < ARRAY_LEN(strokes); i++)
        gfx_fill_rect(c, x + strokes[i].x * k, y + strokes[i].y * k, strokes[i].w * k, strokes[i].h * k, ink);
}

/* ---- the theme's ornament ------------------------------------------------ */

#define CHARM_W   9     /* every ornament is this wide (a small one 7) ... */
#define CHARM_H   8     /* ... and about this high */
#define CHARM_GAP 7     /* between a word and the ornament after it */

/* The ornaments, as coverage (0..255) of each pixel.  The hearts are drawn by
 * hand; the others were drawn from their shapes at 16 x 16 samples a pixel. */
static const uint8_t heart[CHARM_W * CHARM_H] = {
      0, 150, 222, 150,   0, 150, 222, 150,   0,
    150, 255, 255, 255, 130, 255, 255, 255, 150,
    222, 255, 255, 255, 255, 255, 255, 255, 222,
    190, 255, 255, 255, 255, 255, 255, 255, 190,
     80, 255, 255, 255, 255, 255, 255, 255,  80,
      0, 150, 255, 255, 255, 255, 255, 150,   0,
      0,   0, 140, 255, 255, 255, 140,   0,   0,
      0,   0,   0,  60, 190,  60,   0,   0,   0,
};
static const uint8_t small_heart[7 * 6] = {
     40, 210, 190,   0, 190, 210,  40,
    210, 255, 255, 150, 255, 255, 210,
    210, 255, 255, 255, 255, 255, 210,
     90, 255, 255, 255, 255, 255,  90,
      0, 130, 255, 255, 255, 130,   0,
      0,   0,  70, 200,  70,   0,   0,
};
/* a leaf on its stem, with a vein down the middle */
static const uint8_t leaf[9 * 8] = {
      0,   0,   0,   0,   0,  12,  44,  25,   0,
      0,   0,   0,  26, 166, 250, 232, 199,  61,
      0,   0,  30, 227, 255, 199,  79, 223,  31,
      0,   0, 176, 255, 148, 104, 247, 201,   0,
      0,  22, 243, 101, 154, 255, 245,  53,   0,
      0,  91, 177, 202, 255, 218,  58,   0,   0,
     81, 213,  90,  94,  59,   2,   0,   0,   0,
     16,  14,   0,   0,   0,   0,   0,   0,   0,
};
static const uint8_t small_leaf[7 * 6] = {
      0,   0,   0,   7,  66,  74,  15,
      0,   0,  64, 229, 255, 255,  89,
      0,  25, 240, 255, 255, 253,  33,
      0, 114, 255, 255, 255, 140,   0,
     42, 215, 233, 207, 108,   1,   0,
    146,  66,   0,   0,   0,   0,   0,
};
/* a crescent moon */
static const uint8_t moon[9 * 9] = {
      0,   0,  75, 171,  78,   0,   0,   0,   0,
      0, 142, 255, 180,   0,   0,   0,   0,   0,
     75, 255, 255,  93,   0,   0,   0,   0,   0,
    171, 255, 255,  87,   0,   0,   0,   0,   0,
    203, 255, 255, 154,   0,   0,   0,   0,   0,
    171, 255, 255, 251,  79,   0,   0,   0,   0,
     75, 255, 255, 255, 253, 169, 107, 125,  40,
      0, 142, 255, 255, 255, 255, 255, 142,   0,
      0,   0,  75, 171, 203, 171,  75,   0,   0,
};
static const uint8_t small_moon[7 * 7] = {
      0,  63, 187,  65,   0,   0,   0,
     63, 249, 184,   0,   0,   0,   0,
    188, 255, 145,   0,   0,   0,   0,
    223, 255, 202,   1,   0,   0,   0,
    188, 255, 255, 142,   9,   0,   8,
     63, 249, 255, 255, 243, 219,  61,
      0,  63, 188, 223, 188,  63,   0,
};
/* a four-pointed star, the kind that twinkles */
static const uint8_t star[9 * 9] = {
      0,   0,   0,   0,  46,   0,   0,   0,   0,
      0,   0,   0,   9, 209,   9,   0,   0,   0,
      0,   0,   0, 148, 255, 148,   0,   0,   0,
      0,   9, 148, 255, 255, 255, 148,   9,   0,
     46, 209, 255, 255, 255, 255, 255, 209,  46,
      0,   9, 148, 255, 255, 255, 148,   9,   0,
      0,   0,   0, 148, 255, 148,   0,   0,   0,
      0,   0,   0,   9, 209,   9,   0,   0,   0,
      0,   0,   0,   0,  46,   0,   0,   0,   0,
};
static const uint8_t small_star[7 * 7] = {
      0,   0,   0,  74,   0,   0,   0,
      0,   0,  46, 243,  46,   0,   0,
      0,  46, 227, 255, 227,  46,   0,
     74, 243, 255, 255, 255, 243,  74,
      0,  46, 227, 255, 227,  46,   0,
      0,   0,  46, 243,  46,   0,   0,
      0,   0,   0,  74,   0,   0,   0,
};

typedef struct {
    const uint8_t *alpha;
    uint8_t w, h;
} Ornament;

static const Ornament ornaments[MOTIF_COUNT][2] = {     /* full size, small */
    [MOTIF_HEARTS] = {{heart, 9, 8}, {small_heart, 7, 6}},
    [MOTIF_LEAVES] = {{leaf, 9, 8}, {small_leaf, 7, 6}},
    [MOTIF_MOON] = {{moon, 9, 9}, {small_moon, 7, 7}},
    [MOTIF_STARS] = {{star, 9, 9}, {small_star, 7, 7}},
};

void ui_charm_at(Canvas *c, int cx, int cy, bool small, pixel_t color)
{
    const Ornament *o;

    if (theme.motif == MOTIF_NONE || theme.motif >= MOTIF_COUNT) return;
    o = &ornaments[theme.motif][small ? 1 : 0];
    gfx_blit_alpha(c, cx - o->w / 2, cy - o->h / 2, o->alpha, o->w, o->h, color);
}

int ui_charm_width(void)
{
    return theme.motif == MOTIF_NONE ? 0 : CHARM_GAP + CHARM_W;
}

int ui_charm(Canvas *c, int x, int baseline)
{
    if (theme.motif == MOTIF_NONE) return x;
    /* it sits on the baseline, about as tall as a capital letter */
    ui_charm_at(c, x + CHARM_GAP + CHARM_W / 2, baseline - CHARM_H / 2, false, theme.charm);
    return x + CHARM_GAP + CHARM_W;
}

void ui_rule(Canvas *c, int x, int y, int w, int h)
{
    int mid = y + h / 2;
    int gap = CHARM_W / 2 + 6;

    if (theme.motif == MOTIF_NONE || h < CHARM_H || w < 8 * gap) {
        gfx_fill_rect(c, x, mid, w, 1, theme.faint);
        return;
    }
    /* the line parts around the ornament */
    gfx_fill_rect(c, x, mid, w / 2 - gap, 1, theme.faint);
    gfx_fill_rect(c, x + w / 2 + gap, mid, w - w / 2 - gap, 1, theme.faint);
    ui_charm_at(c, x + w / 2, mid + 1, false, theme.charm);
}

/* ---- bars ---------------------------------------------------------------- */

/* The bar itself, with the clock and battery; then the title from `x` on. */
static void header(Canvas *c, int x, const char *title, const char *detail)
{
    char status[32];
    int baseline = UI_HEADER_H - 8;
    int right = SCREEN_W - 10;
    int charm_w = ui_charm_width();
    int room, title_w;

    ui_status(status, sizeof(status));
    right -= text_width(FONT_UI_SMALL, status, -1);
    ui_text(c, FONT_UI_SMALL, right, baseline, status, theme.dim);

    room = right - x - 14;
    title_w = text_width(FONT_UI_TITLE, title, -1);
    if (detail && detail[0]) {
        /* the detail gives way to the title: it is only shown if both fit */
        int detail_w = text_width(FONT_UI_SMALL, detail, -1);
        int gap = charm_w ? 8 : 12;
        if (title_w + charm_w + gap + detail_w <= room) {
            x = ui_text(c, FONT_UI_TITLE, x, baseline, title, theme.text);
            x = ui_charm(c, x, baseline);
            ui_text(c, FONT_UI_SMALL, x + gap, baseline, detail, theme.dim);
            return;
        }
    }
    if (charm_w && title_w + charm_w <= room) {
        /* the ornament too gives way to the title */
        x = ui_text(c, FONT_UI_TITLE, x, baseline, title, theme.text);
        ui_charm(c, x, baseline);
        return;
    }
    ui_text_fit(c, FONT_UI_TITLE, x, baseline, room, title, theme.text);
}

static void header_bar(Canvas *c)
{
    gfx_fill_rect(c, 0, 0, SCREEN_W, UI_HEADER_H, theme.bar);
    gfx_fill_rect(c, 0, UI_HEADER_H - 1, SCREEN_W, 1, theme.rule);
}

void ui_header(Canvas *c, const char *title, const char *detail)
{
    header_bar(c);
    header(c, 12, title, detail);
}

void ui_header_home(Canvas *c, const char *detail)
{
    header_bar(c);
    ui_app_tile(c, 10, (UI_HEADER_H - 1 - 16) / 2, 16);
    header(c, 33, APP_TITLE, detail);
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
    /* on the light themes, darken them enough to read on paper */
    if (gfx_luma(theme.bg) > 128) color = gfx_mix(color, PIX_HEX(0x000000), 96);
    return ui_muted(color);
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
        const char *button = hints[i].button;

        if ((unsigned char)button[0] < 0x80) {
            /* a button with its name on it (SELECT, L/R): drawn as a key */
            int w = text_width(FONT_UI_SMALL, button, -1) + 8;
            gfx_round_rect(c, x, baseline - 10, w, 13, 3, theme.outline, CORNERS_ALL);
            gfx_round_rect(c, x + 1, baseline - 9, w - 2, 11, 2, theme.bar, CORNERS_ALL);
            ui_text(c, FONT_UI_SMALL, x + 4, baseline, button, theme.dim);
            x += w;
        } else {
            x = ui_text(c, FONT_UI_SMALL, x, baseline, button, button_color(button));
        }
        x = ui_text(c, FONT_UI_SMALL, x + 4, baseline, hints[i].label, theme.dim);
        x += 12;
    }
    return x;
}

void ui_progress(Canvas *c, int x, int y, int w, int h, int permille, pixel_t fill)
{
    int done = w * CLAMP(permille, 0, 1000) / 1000;

    gfx_round_rect(c, x, y, w, h, h / 2, theme.faint, CORNERS_ALL);
    if (permille > 0 && done < h) done = MAX(h, 2);     /* started: show at least a sliver */
    gfx_round_rect(c, x, y, MIN(done, w), h, h / 2, fill, CORNERS_ALL);
    /* a bar thick enough to carry one ends in the theme's ornament */
    if (permille > 0 && h >= 3 && w >= 16)
        ui_charm_at(c, CLAMP(x + done, x + 3, x + w - 4), y + h / 2 + 1, true, fill);
}

void ui_scrollbar(Canvas *c, int y, int h, int count, int top, int visible)
{
    int thumb_h, thumb_y;

    if (count <= visible || h <= 0) return;
    thumb_h = MAX(12, h * visible / count);
    thumb_y = y + (h - thumb_h) * top / (count - visible);
    gfx_fill_rect(c, SCREEN_W - 4, thumb_y, 2, thumb_h, theme.outline);
    ui_charm_at(c, SCREEN_W - 4, thumb_y + thumb_h / 2, true, theme.charm);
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
    ui_toast_draw_in(c, now_ms, SCREEN_W, SCREEN_H);
}

void ui_toast_draw_in(Canvas *c, uint32_t now_ms, int area_w, int area_h)
{
    int w, x, y = area_h - 58, h = 26;
    int charm_w = theme.motif == MOTIF_NONE ? 0 : CHARM_W + 6;     /* the ornament comes first */

    if (!ui_toast_active(now_ms)) return;
    w = MIN(text_width(FONT_UI, toast.text, -1) + 28 + charm_w, area_w - (area_w < SCREEN_W ? 12 : 24));
    x = (area_w - w) / 2;
    ui_panel(c, x, y, w, h, 12, theme.toast, theme.toast_line);
    ui_charm_at(c, x + 14 + CHARM_W / 2, y + h / 2, false, theme.toast_line);
    ui_text_fit(c, FONT_UI, x + 14 + charm_w, y + 17, w - 28 - charm_w, toast.text, theme.toast_text);
}
