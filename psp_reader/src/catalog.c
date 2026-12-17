#include "catalog.h"

#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "stream.h"

#define LINE_CAP 512

/* ---- small helpers ------------------------------------------------------- */

/* The decimal number at p, or 0 if there is none or it is too large to be a
 * work id.  *end is left after the digits. */
static uint32_t read_id(const char *p, const char **end)
{
    unsigned long long v = 0;

    while (*p >= '0' && *p <= '9') {
        if (v <= 0xFFFFFFFFull) v = v * 10 + (unsigned)(*p - '0');
        p++;
    }
    *end = p;
    return v <= 0xFFFFFFFFull ? (uint32_t)v : 0;
}

static bool only_spaces(const char *p)
{
    while (*p == ' ') p++;
    return *p == '\0';
}

/*
 * "{work=12345}" on a line of its own starts a work; returns its id, or 0
 * for any other line.  No line of a page can look like this: the downloader
 * writes a brace in text as "{{".
 */
static uint32_t work_tag(const char *line)
{
    const char *end;
    uint32_t id;

    if (strncmp(line, "{work=", 6) != 0) return 0;
    id = read_id(line + 6, &end);
    return (*end == '}' && only_spaces(end + 1)) ? id : 0;
}

/* Split "key: value" in place.  Returns the value, or NULL for other lines. */
static char *split_field(char *line)
{
    char *sep = strstr(line, ": ");

    if (!sep) return NULL;
    *sep = '\0';
    return sep + 2;
}

/* File names are slugs ("Works_in_Fluff.txt"); make one presentable. */
static void name_from_file(char *out, size_t cap, const char *file)
{
    size_t n;

    str_copy(out, cap, file);
    n = strlen(out);
    if (n > 4 && strcasecmp(out + n - 4, ".txt") == 0) out[n - 4] = '\0';
    for (char *p = out; *p; p++) {
        if (*p == '_') *p = ' ';
    }
}

static DIR *open_dir(const char *path)
{
    char tmp[PATH_MAX_LEN];
    size_t n;

    /* some firmware versions dislike a trailing slash here */
    str_copy(tmp, sizeof(tmp), path);
    n = strlen(tmp);
    if (n > 1 && tmp[n - 1] == '/' && tmp[n - 2] != ':') tmp[n - 1] = '\0';
    return opendir(tmp);
}

/* ---- the list of catalogs ------------------------------------------------ */

/* The "key: value" lines before the first work. */
static void read_info(Stream *s, CatalogInfo *info)
{
    char line[LINE_CAP];
    int budget = 40;        /* a header is a handful of lines; never read a whole file for it */

    while (budget-- > 0 && stream_read_line(s, line, sizeof(line))) {
        char *value;

        if (work_tag(line)) break;
        value = split_field(line);
        if (!value) continue;
        if (strcmp(line, "name") == 0) str_copy(info->name, sizeof(info->name), value);
        else if (strcmp(line, "updated") == 0) str_copy(info->updated, sizeof(info->updated), value);
        else if (strcmp(line, "works") == 0) info->works = MAX(atoi(value), 0);
        else if (strcmp(line, "total") == 0) info->total = MAX(atoi(value), 0);
    }
}

static int compare_infos(const void *a, const void *b)
{
    const CatalogInfo *x = a, *y = b;
    int c = strcasecmp(x->name, y->name);
    return c ? c : strcmp(x->file, y->file);
}

void catalog_list_scan(CatalogList *list, const char *dir)
{
    DIR *d;
    struct dirent *e;
    Stream *s;
    int cap = 0;

    list->items = NULL;
    list->count = 0;
    d = open_dir(dir);
    if (!d) return;
    s = malloc(sizeof(*s));
    if (!s) {
        closedir(d);
        return;
    }

    while ((e = readdir(d)) != NULL && list->count < CATALOG_MAX_FILES) {
        char path[PATH_MAX_LEN];
        size_t n = strlen(e->d_name);
        CatalogInfo *info;

        if (e->d_name[0] == '.' || n <= 4 || n >= sizeof(((CatalogInfo *)0)->file)
            || strcasecmp(e->d_name + n - 4, ".txt") != 0)
            continue;
        if (list->count == cap) {
            int grown_cap = cap ? cap * 2 : 8;
            CatalogInfo *grown = realloc(list->items, (size_t)grown_cap * sizeof(CatalogInfo));
            if (!grown) break;
            list->items = grown;
            cap = grown_cap;
        }
        info = &list->items[list->count];
        memset(info, 0, sizeof(*info));
        str_copy(info->file, sizeof(info->file), e->d_name);
        path_join(path, sizeof(path), dir, info->file);
        if (!path[0] || !stream_open(s, path)) continue;
        read_info(s, info);
        stream_close(s);
        if (!info->name[0]) name_from_file(info->name, sizeof(info->name), info->file);
        list->count++;
    }
    closedir(d);
    free(s);
    if (list->count > 1) qsort(list->items, (size_t)list->count, sizeof(CatalogInfo), compare_infos);
}

void catalog_list_free(CatalogList *list)
{
    free(list->items);
    list->items = NULL;
    list->count = 0;
}

bool catalog_delete(const char *dir, const char *file)
{
    char path[PATH_MAX_LEN];
    size_t n = strlen(file);

    /* one .txt file inside catalog/, by name: nothing that could lead elsewhere */
    if (!dir[0] || file[0] == '.' || strpbrk(file, "/\\:")) return false;
    if (n <= 4 || strcasecmp(file + n - 4, ".txt") != 0) return false;
    path_join(path, sizeof(path), dir, file);
    return path[0] && remove(path) == 0;
}

/* ---- one catalog --------------------------------------------------------- */

/* The work being read ends at file offset `at`. */
static void end_work(CatalogWork *w, bool in_head, uint32_t at)
{
    if (!w) return;
    w->page_end = at;
    if (in_head) w->page_start = at;        /* its details ran on to the end: no page */
    if (!w->title[0]) snprintf(w->title, sizeof(w->title), "Work %u", (unsigned)w->id);
}

bool catalog_open(Catalog *cat, const char *dir, const char *file)
{
    char line[LINE_CAP];
    Stream *s;
    CatalogWork *w = NULL;  /* the work whose lines are being read */
    bool in_head = false;   /* ... and whether they are still its "key: value" lines */
    int cap = 0;

    memset(cat, 0, sizeof(*cat));
    path_join(cat->path, sizeof(cat->path), dir, file);
    if (!cat->path[0]) return false;
    s = malloc(sizeof(*s));
    if (!s) return false;
    if (!stream_open(s, cat->path)) {
        free(s);
        return false;
    }

    for (;;) {
        uint32_t at = stream_tell(s), id;
        char *value;

        if (!stream_read_line(s, line, sizeof(line))) {
            end_work(w, in_head, stream_tell(s));
            break;
        }
        id = work_tag(line);
        if (id) {
            end_work(w, in_head, at);
            w = NULL;
            if (cat->count >= CATALOG_MAX_WORKS) break;
            if (cat->count == cap) {
                int grown_cap = cap ? cap * 2 : 64;
                CatalogWork *grown = realloc(cat->works, (size_t)grown_cap * sizeof(CatalogWork));
                if (!grown) break;
                cat->works = grown;
                cap = grown_cap;
            }
            w = &cat->works[cat->count++];
            memset(w, 0, sizeof(*w));
            w->id = id;
            in_head = true;
            continue;
        }
        if (w && !in_head) continue;        /* a line of the work's page */
        if (w && only_spaces(line)) {
            /* the empty line after its details: the page starts on the next one */
            in_head = false;
            w->page_start = stream_tell(s);
            continue;
        }
        value = split_field(line);
        if (!value) continue;
        if (!w) {
            if (strcmp(line, "name") == 0) str_copy(cat->name, sizeof(cat->name), value);
        } else if (strcmp(line, "title") == 0) {
            str_copy(w->title, sizeof(w->title), value);
        } else if (strcmp(line, "author") == 0) {
            str_copy(w->author, sizeof(w->author), value);
        } else if (strcmp(line, "fandom") == 0) {
            str_copy(w->fandom, sizeof(w->fandom), value);
        } else if (strcmp(line, "chapters") == 0) {
            str_copy(w->chapters, sizeof(w->chapters), value);
        } else if (strcmp(line, "words") == 0) {
            w->words = MAX(atoi(value), 0);
        } else if (strcmp(line, "kudos") == 0) {
            w->kudos = MAX(atoi(value), 0);
        }
    }
    stream_close(s);
    free(s);
    if (!cat->name[0]) name_from_file(cat->name, sizeof(cat->name), file);
    return true;
}

void catalog_close(Catalog *cat)
{
    free(cat->works);
    memset(cat, 0, sizeof(*cat));
}

/* ---- requests ------------------------------------------------------------ */

/*
 * requests.txt: one work to a line, "id<TAB>title".  The title is there for
 * people; only the number counts.
 */
void requests_load(Requests *rq, const char *path)
{
    char line[160];
    Stream *s;

    memset(rq, 0, sizeof(*rq));
    str_copy(rq->path, sizeof(rq->path), path);
    rq->items = malloc(REQUESTS_MAX * sizeof(Request));
    s = malloc(sizeof(*s));
    if (!rq->items || !s || !path[0] || !stream_open(s, path)) {
        free(s);
        return;
    }
    while (rq->count < REQUESTS_MAX && stream_read_line(s, line, sizeof(line))) {
        char *title = strchr(line, '\t');
        const char *end;
        uint32_t id;

        if (title) *title++ = '\0';
        id = read_id(line, &end);
        if (id == 0 || !only_spaces(end) || requests_find(rq, id) >= 0) continue;
        rq->items[rq->count].id = id;
        str_copy(rq->items[rq->count].title, sizeof(rq->items[rq->count].title), title ? title : "");
        rq->count++;
    }
    stream_close(s);
    free(s);
}

void requests_free(Requests *rq)
{
    free(rq->items);
    rq->items = NULL;
    rq->count = 0;
}

int requests_find(const Requests *rq, uint32_t id)
{
    for (int i = 0; i < rq->count; i++) {
        if (rq->items[i].id == id) return i;
    }
    return -1;
}

int requests_toggle(Requests *rq, uint32_t id, const char *title)
{
    int i = requests_find(rq, id);

    if (i >= 0) {
        memmove(&rq->items[i], &rq->items[i + 1], (size_t)(rq->count - i - 1) * sizeof(Request));
        rq->count--;
        return -1;
    }
    if (!rq->items || id == 0 || rq->count >= REQUESTS_MAX) return 0;
    rq->items[rq->count].id = id;
    str_copy(rq->items[rq->count].title, sizeof(rq->items[rq->count].title), title);
    rq->count++;
    return 1;
}

bool requests_save(const Requests *rq)
{
    FILE *fp = rq->path[0] ? fopen(rq->path, "wb") : NULL;
    bool ok = true;

    if (!fp) return false;
    for (int i = 0; i < rq->count && ok; i++) {
        const Request *r = &rq->items[i];

        if (r->title[0])
            ok = fprintf(fp, "%u\t%s\n", (unsigned)r->id, r->title) > 0;
        else
            ok = fprintf(fp, "%u\n", (unsigned)r->id) > 0;
    }
    return fclose(fp) == 0 && ok;
}
