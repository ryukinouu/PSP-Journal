#include "markup.h"

#include <string.h>

static int hex_digit(uint8_t c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    return -1;
}

/* Parse exactly six hex digits into a pixel.  Returns false if malformed. */
static bool parse_color(const uint8_t *p, int len, pixel_t *out)
{
    uint32_t rgb = 0;
    if (len != 6) return false;
    for (int i = 0; i < 6; i++) {
        int d = hex_digit(p[i]);
        if (d < 0) return false;
        rgb = (rgb << 4) | (uint32_t)d;
    }
    *out = PIX_HEX(rgb);
    return true;
}

static bool name_is(const uint8_t *p, int len, const char *name)
{
    return (int)strlen(name) == len && memcmp(p, name, (size_t)len) == 0;
}

int markup_parse_tag(const uint8_t *p, int avail, Tag *out)
{
    static const struct { const char *name; TagId id; } inline_tags[] = {
        {"b", TAG_BOLD}, {"i", TAG_ITALIC}, {"u", TAG_UNDERLINE}, {"s", TAG_STRIKE},
        {"m", TAG_MONO}, {"sm", TAG_SMALL}, {"fg", TAG_FG}, {"bg", TAG_BG},
    };
    static const struct { const char *name; TagId id; } block_tags[] = {
        {"h1", TAG_H1}, {"h2", TAG_H2}, {"h3", TAG_H3}, {"center", TAG_CENTER},
        {"right", TAG_RIGHT}, {"dim", TAG_DIM}, {"hr", TAG_HR}, {"gap", TAG_GAP},
    };
    const uint8_t *name, *value = NULL;
    int close = -1, name_len, value_len = 0;
    bool closing = false;

    memset(out, 0, sizeof(*out));
    if (avail < 2 || p[0] != '{') return 0;
    if (p[1] == '{') {
        out->id = TAG_LBRACE;
        return 2;
    }

    /* find the closing brace; tags never contain spaces or control bytes */
    for (int i = 1; i < avail && i < MARKUP_MAX_TAG; i++) {
        if (p[i] == '}') { close = i; break; }
        if (p[i] <= ' ' || p[i] == '{' || p[i] >= 0x7F) return 0;
    }
    if (close < 2) return 0;

    name = p + 1;
    name_len = close - 1;
    if (name[0] == '/') {
        closing = true;
        name++;
        name_len--;
    }
    for (int i = 0; i < name_len; i++) {
        if (name[i] == '=') {
            value = name + i + 1;
            value_len = name_len - i - 1;
            name_len = i;
            break;
        }
    }
    if (name_len <= 0) return 0;

    for (int i = 0; i < ARRAY_LEN(inline_tags); i++) {
        if (!name_is(name, name_len, inline_tags[i].name)) continue;
        out->id = inline_tags[i].id;
        out->on = !closing;
        if (out->id == TAG_FG || out->id == TAG_BG) {
            /* {fg=RRGGBB} opens, {/fg} closes; nothing else is valid */
            if (closing ? value != NULL : !(value && parse_color(value, value_len, &out->color)))
                return 0;
        } else if (value) {
            return 0;
        }
        return close + 1;
    }
    if (closing) return 0;

    for (int i = 0; i < ARRAY_LEN(block_tags); i++) {
        if (name_is(name, name_len, block_tags[i].name)) {
            if (value) return 0;
            out->id = block_tags[i].id;
            return close + 1;
        }
    }
    if (name_is(name, name_len, "quote") || name_is(name, name_len, "indent")) {
        out->id = name[0] == 'q' ? TAG_QUOTE : TAG_INDENT;
        out->value = 1;
        if (value) {
            if (value_len != 1 || value[0] < '0' || value[0] > '9') return 0;
            out->value = value[0] - '0';
        } else if (out->id == TAG_INDENT) {
            return 0;
        }
        return close + 1;
    }
    if (name_is(name, name_len, "bubble")) {
        /* S:RRGGBB:RRGGBB */
        if (!value || value_len != 15 || value[1] != ':' || value[8] != ':') return 0;
        if (value[0] != 'L' && value[0] != 'R' && value[0] != 'C' && value[0] != 'F') return 0;
        if (!parse_color(value + 2, 6, &out->color) || !parse_color(value + 9, 6, &out->color2))
            return 0;
        out->id = TAG_BUBBLE;
        out->side = (char)value[0];
        return close + 1;
    }
    return 0;
}

void markup_apply(InlineState *st, const Tag *tag)
{
    uint8_t bit;

    switch (tag->id) {
    case TAG_BOLD:      bit = ST_BOLD; break;
    case TAG_ITALIC:    bit = ST_ITALIC; break;
    case TAG_UNDERLINE: bit = ST_UNDERLINE; break;
    case TAG_STRIKE:    bit = ST_STRIKE; break;
    case TAG_MONO:      bit = ST_MONO; break;
    case TAG_SMALL:     bit = ST_SMALL; break;
    case TAG_FG:
        bit = ST_FG;
        if (tag->on) st->fg = tag->color;
        break;
    case TAG_BG:
        bit = ST_BG;
        if (tag->on) st->bg = tag->color;
        break;
    default:
        return;
    }
    if (tag->on)
        st->style |= bit;
    else
        st->style &= (uint8_t)~bit;
}
