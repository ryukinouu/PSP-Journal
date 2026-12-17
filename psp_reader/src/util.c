#include "common.h"

#include <stdio.h>
#include <string.h>

void str_copy(char *dst, size_t cap, const char *src)
{
    size_t n;

    if (cap == 0) return;
    n = strlen(src);
    if (n >= cap) {
        n = cap - 1;
        /* do not cut a UTF-8 sequence in half */
        while (n > 0 && ((unsigned char)src[n] & 0xC0) == 0x80) n--;
    }
    memcpy(dst, src, n);
    dst[n] = '\0';
}

void path_join(char *dst, size_t cap, const char *a, const char *b)
{
    size_t la = strlen(a), lb = strlen(b);

    if (cap == 0) return;
    if (la + lb >= cap) {               /* too long to be a real path: fail closed */
        dst[0] = '\0';
        return;
    }
    memcpy(dst, a, la);
    memcpy(dst + la, b, lb + 1);
}
