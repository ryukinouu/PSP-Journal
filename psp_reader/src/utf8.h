/* Minimal, forgiving UTF-8 decoding. */
#ifndef JOURNAL_UTF8_H
#define JOURNAL_UTF8_H

#include <stdint.h>

#define UTF8_REPLACEMENT 0xFFFDu

/* Number of bytes in the sequence that starts with `lead` (1 for invalid). */
static inline int utf8_seq_len(uint8_t lead)
{
    if (lead < 0x80) return 1;
    if ((lead & 0xE0) == 0xC0) return 2;
    if ((lead & 0xF0) == 0xE0) return 3;
    if ((lead & 0xF8) == 0xF0) return 4;
    return 1;
}

/*
 * Decode one code point from [p, end).  Stores it in *cp and returns the
 * number of bytes consumed (always >= 1 when p < end).  Malformed or
 * truncated input yields U+FFFD and consumes a single byte, so a decoder
 * never gets stuck and never reads past `end`.
 */
static inline int utf8_decode(const uint8_t *p, const uint8_t *end, uint32_t *cp)
{
    uint8_t b0 = p[0];
    int n = utf8_seq_len(b0);
    uint32_t c;

    if (n == 1) {
        *cp = b0 < 0x80 ? b0 : UTF8_REPLACEMENT;
        return 1;
    }
    if (end - p < n) {
        *cp = UTF8_REPLACEMENT;
        return 1;
    }
    c = b0 & (0xFFu >> (n + 1));
    for (int i = 1; i < n; i++) {
        if ((p[i] & 0xC0) != 0x80) {
            *cp = UTF8_REPLACEMENT;
            return 1;
        }
        c = (c << 6) | (p[i] & 0x3F);
    }
    *cp = c;
    return n;
}

#endif
