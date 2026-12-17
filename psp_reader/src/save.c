#include "save.h"

#include <stdio.h>
#include <string.h>

#include "ui.h"

/*
 * save.dat (32 bytes)                 settings.dat (104 bytes)
 *    0  "AO3S"                           0  "AO3C"
 *    4  u16 version = 1                  4  u16 version = 1
 *    6  u16 reserved                     6  u8  theme
 *    8  u32 chapter                      7  u8  text size
 *   12  u32 offset                       8  u8  font family
 *   16  u16 chapter permille             9  u8  comics side by side (1) or not
 *   18  u16 story permille              10  u8  the last story is a comic (1)
 *   20  u8[8] reserved                  11  u8[9] reserved
 *   28  u32 checksum                    20  char[80] last story (NUL padded)
 *                                      100  u32 checksum
 *
 * The checksum is FNV-1a over all preceding bytes.  In a comic's save.dat the
 * offset is a row of the chapter's strip, not a byte of its file.
 */
#define SAVE_SIZE     32
#define SETTINGS_SIZE 104
#define FILE_VERSION  1

static void put_u16(uint8_t *p, unsigned v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
}

static void put_u32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

static unsigned get_u16(const uint8_t *p)
{
    return (unsigned)p[0] | ((unsigned)p[1] << 8);
}

static uint32_t get_u32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint32_t fnv1a(const uint8_t *p, size_t n)
{
    uint32_t h = 2166136261u;
    for (size_t i = 0; i < n; i++) h = (h ^ p[i]) * 16777619u;
    return h;
}

/* Read a record of exactly `size` bytes and check magic, version, checksum. */
static bool read_record(const char *path, const char *magic, uint8_t *buf, size_t size)
{
    FILE *fp = fopen(path, "rb");
    size_t got;

    if (!fp) return false;
    got = fread(buf, 1, size, fp);
    fclose(fp);
    return got == size && memcmp(buf, magic, 4) == 0 && get_u16(buf + 4) == FILE_VERSION
        && get_u32(buf + size - 4) == fnv1a(buf, size - 4);
}

static bool write_record(const char *path, const char *magic, uint8_t *buf, size_t size)
{
    FILE *fp;
    bool ok;

    memcpy(buf, magic, 4);
    put_u16(buf + 4, FILE_VERSION);
    put_u32(buf + size - 4, fnv1a(buf, size - 4));
    fp = fopen(path, "wb");
    if (!fp) return false;
    ok = fwrite(buf, 1, size, fp) == size;
    return fclose(fp) == 0 && ok;
}

bool save_read(const char *story_dir, Bookmark *out)
{
    char path[PATH_MAX_LEN];
    uint8_t buf[SAVE_SIZE];

    path_join(path, sizeof(path), story_dir, "save.dat");
    if (!path[0] || !read_record(path, "AO3S", buf, sizeof(buf))) return false;
    out->chapter = (int)get_u32(buf + 8);
    out->offset = get_u32(buf + 12);
    out->chapter_permille = (int)MIN(get_u16(buf + 16), 1000u);
    out->story_permille = (int)MIN(get_u16(buf + 18), 1000u);
    return out->chapter >= 0;
}

bool save_write(const char *story_dir, const Bookmark *mark)
{
    char path[PATH_MAX_LEN];
    uint8_t buf[SAVE_SIZE] = {0};

    path_join(path, sizeof(path), story_dir, "save.dat");
    if (!path[0]) return false;
    put_u32(buf + 8, (uint32_t)mark->chapter);
    put_u32(buf + 12, mark->offset);
    put_u16(buf + 16, (unsigned)CLAMP(mark->chapter_permille, 0, 1000));
    put_u16(buf + 18, (unsigned)CLAMP(mark->story_permille, 0, 1000));
    return write_record(path, "AO3S", buf, sizeof(buf));
}

void settings_defaults(Settings *s)
{
    memset(s, 0, sizeof(*s));
    s->theme = THEME_DARK;
    s->text_size = 1;       /* medium */
    s->family = FAMILY_SERIF;
}

void settings_load(Settings *s, const char *root)
{
    char path[PATH_MAX_LEN];
    uint8_t buf[SETTINGS_SIZE];

    settings_defaults(s);
    path_join(path, sizeof(path), root, "settings.dat");
    if (!path[0] || !read_record(path, "AO3C", buf, sizeof(buf))) return;
    /* 0 was dark and anything else light before there were more themes: a number
     * from a later build than this one still reads as light */
    s->theme = buf[6] < THEME_COUNT ? buf[6] : THEME_LIGHT;
    s->text_size = MIN(buf[7], TEXT_SIZE_COUNT - 1);
    /* likewise a font family: 0 was serif and anything else sans */
    s->family = buf[8] < FAMILY_COUNT ? buf[8] : FAMILY_SANS;
    /* (a number a later build may write reads as vertical reading) */
    s->comic_layout = buf[9] < COMIC_LAYOUTS ? buf[9] : COMIC_VERTICAL;
    s->last_comic = buf[10] == 1;
    s->story_vertical = buf[11] == 1;
    memcpy(s->last_story, buf + 20, sizeof(s->last_story));
    s->last_story[sizeof(s->last_story) - 1] = '\0';
}

bool settings_save(const Settings *s, const char *root)
{
    char path[PATH_MAX_LEN];
    uint8_t buf[SETTINGS_SIZE] = {0};

    path_join(path, sizeof(path), root, "settings.dat");
    if (!path[0]) return false;
    buf[6] = (uint8_t)CLAMP(s->theme, 0, THEME_COUNT - 1);
    buf[7] = (uint8_t)s->text_size;
    buf[8] = (uint8_t)CLAMP(s->family, 0, FAMILY_COUNT - 1);
    buf[9] = (uint8_t)CLAMP(s->comic_layout, 0, COMIC_LAYOUTS - 1);
    buf[10] = s->last_comic ? 1 : 0;
    buf[11] = s->story_vertical ? 1 : 0;
    memcpy(buf + 20, s->last_story, strlen(s->last_story));
    return write_record(path, "AO3C", buf, sizeof(buf));
}
