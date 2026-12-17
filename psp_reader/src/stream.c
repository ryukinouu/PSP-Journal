#include "stream.h"

#include <stdlib.h>
#include <string.h>

#include "utf8.h"

/* ---- Stream ------------------------------------------------------------ */

bool stream_open(Stream *s, const char *path)
{
    return stream_open_range(s, path, 0, 0);
}

bool stream_open_range(Stream *s, const char *path, uint32_t start, uint32_t end)
{
    s->fp = fopen(path, "rb");
    s->base = start;
    s->limit = end;
    s->len = 0;
    s->pos = 0;
    s->eof = false;
    if (!s->fp) {
        s->eof = true;
        return false;
    }
    /* We do our own buffering; a second buffer inside stdio would only cost
     * memory and an extra copy. */
    setvbuf(s->fp, NULL, _IONBF, 0);

    if (start > 0) {
        if (fseek(s->fp, (long)start, SEEK_SET) != 0) s->eof = true;
    } else if (stream_ensure(s, 3) >= 3 && s->buf[0] == 0xEF && s->buf[1] == 0xBB && s->buf[2] == 0xBF) {
        /* Skip a UTF-8 byte order mark so hand-made text files work too. */
        s->pos = 3;
    }
    return true;
}

void stream_close(Stream *s)
{
    if (s->fp) fclose(s->fp);
    s->fp = NULL;
}

int stream_ensure(Stream *s, int n)
{
    int avail = s->len - s->pos;

    if (avail >= n || s->eof) return avail;

    /* Slide the unread tail to the front and top the buffer up. */
    if (s->pos > 0) {
        memmove(s->buf, s->buf + s->pos, (size_t)avail);
        s->base += (uint32_t)s->pos;
        s->pos = 0;
        s->len = avail;
    }
    while (s->len < STREAM_BUF_SIZE) {
        size_t want = (size_t)(STREAM_BUF_SIZE - s->len), got;

        if (s->limit) {
            /* a range of the file: it ends where the range does */
            uint32_t at = s->base + (uint32_t)s->len;

            if (at >= s->limit) {
                s->eof = true;
                break;
            }
            if (want > s->limit - at) want = s->limit - at;
        }
        got = fread(s->buf + s->len, 1, want, s->fp);
        if (got == 0) {
            s->eof = true;
            break;
        }
        s->len += (int)got;
    }
    return s->len - s->pos;
}

bool stream_read_line(Stream *s, char *buf, int cap)
{
    int n = 0, ch, tail;
    bool any = false;

    while ((ch = stream_peek(s)) >= 0) {
        any = true;
        stream_skip(s, 1);
        if (ch == '\n') break;
        if (ch == '\r') continue;
        if (n < cap - 1) buf[n++] = (char)ch;
    }
    /* drop a multi-byte character that was cut in half */
    tail = n;
    while (tail > 0 && ((uint8_t)buf[tail - 1] & 0xC0) == 0x80) tail--;
    if (tail > 0 && utf8_seq_len((uint8_t)buf[tail - 1]) > n - tail + 1) n = tail - 1;
    buf[n] = '\0';
    return any;
}

/* ---- Window ------------------------------------------------------------ */

bool window_open(Window *w, const char *path)
{
    FILE *fp;
    long size;

    memset(w, 0, sizeof(*w));
    str_copy(w->path, sizeof(w->path), path);
    fp = fopen(path, "rb");
    if (!fp) return false;
    fseek(fp, 0, SEEK_END);
    size = ftell(fp);
    fclose(fp);
    if (size < 0) return false;
    w->file_size = (uint32_t)size;
    w->data = malloc(WINDOW_SIZE);
    return w->data != NULL;
}

void window_close(Window *w)
{
    free(w->data);
    w->data = NULL;
    w->len = 0;
}

const uint8_t *window_get(Window *w, uint32_t off, uint32_t len)
{
    FILE *fp;
    uint32_t start;
    size_t got;

    if (!w->data || len > WINDOW_SIZE || off > w->file_size || len > w->file_size - off)
        return NULL;
    if (off >= w->start && off + len <= w->start + w->len)
        return w->data + (off - w->start);

    /* Refill centred on the request, so scrolling a little in either
     * direction stays inside the buffer. */
    start = off > (WINDOW_SIZE - len) / 2 ? off - (WINDOW_SIZE - len) / 2 : 0;
    if (start + WINDOW_SIZE > w->file_size)
        start = w->file_size > WINDOW_SIZE ? w->file_size - WINDOW_SIZE : 0;

    fp = fopen(w->path, "rb");
    if (!fp) return NULL;
    setvbuf(fp, NULL, _IONBF, 0);
    w->len = 0;
    if (fseek(fp, (long)start, SEEK_SET) == 0) {
        got = fread(w->data, 1, WINDOW_SIZE, fp);
        w->start = start;
        w->len = (uint32_t)got;
    }
    fclose(fp);

    if (off >= w->start && off + len <= w->start + w->len)
        return w->data + (off - w->start);
    return NULL;
}
