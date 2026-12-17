#include "library.h"

#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <unistd.h>

#include "stream.h"

#define MAX_STORIES  1000
#define MAX_CHAPTERS 5000

/* ---- small helpers ------------------------------------------------------- */

static bool file_exists(const char *path)
{
    FILE *fp = path[0] ? fopen(path, "rb") : NULL;
    if (!fp) return false;
    fclose(fp);
    return true;
}

static bool ends_with_txt(const char *name)
{
    size_t n = strlen(name);
    return n > 4 && strcasecmp(name + n - 4, ".txt") == 0;
}

/* A chapter file name we are willing to open: no path tricks, sane length. */
static bool safe_file_name(const char *name)
{
    size_t n = strlen(name);
    if (n == 0 || n >= sizeof(((Chapter *)0)->file) || name[0] == '.') return false;
    return strpbrk(name, "/\\:") == NULL;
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

/* ---- meta.txt ------------------------------------------------------------ */

typedef struct {
    char title[120];
    char author[64];
    int format;
    int words;
    int pages;
    int chapters;
    uint32_t work_id;
    bool comic;             /* kind: comic */
    bool has_chapter_table;
} MetaHead;

/* Read "key: value" lines up to the [chapters] marker or the end of file. */
static void read_meta_head(Stream *s, MetaHead *m)
{
    char line[512];

    memset(m, 0, sizeof(*m));
    while (stream_read_line(s, line, sizeof(line))) {
        char *sep, *value;

        if (strcmp(line, "[chapters]") == 0) {
            m->has_chapter_table = true;
            return;
        }
        sep = strstr(line, ": ");
        if (!sep) continue;
        *sep = '\0';
        value = sep + 2;
        if (strcmp(line, "title") == 0) str_copy(m->title, sizeof(m->title), value);
        else if (strcmp(line, "author") == 0) str_copy(m->author, sizeof(m->author), value);
        else if (strcmp(line, "format") == 0) m->format = atoi(value);
        else if (strcmp(line, "words") == 0) m->words = atoi(value);
        else if (strcmp(line, "pages") == 0) m->pages = atoi(value);
        else if (strcmp(line, "kind") == 0) m->comic = strcmp(value, "comic") == 0;
        else if (strcmp(line, "chapters") == 0) m->chapters = atoi(value);
        else if (strcmp(line, "work_id") == 0) m->work_id = (uint32_t)strtoul(value, NULL, 10);
    }
}

/* Folder names are slugs ("The_Long_Road"); make one presentable as a title. */
static void title_from_dir(char *out, size_t cap, const char *dir)
{
    str_copy(out, cap, dir);
    for (char *p = out; *p; p++) {
        if (*p == '_') *p = ' ';
    }
}

/* Count the .txt files in a folder that has no meta.txt. */
static int count_text_files(const char *story_path)
{
    DIR *d = open_dir(story_path);
    struct dirent *e;
    int n = 0;

    if (!d) return 0;
    while ((e = readdir(d)) != NULL) {
        if (safe_file_name(e->d_name) && ends_with_txt(e->d_name)
            && strcasecmp(e->d_name, "about.txt") != 0)
            n++;
    }
    closedir(d);
    return n;
}

/* ---- library ------------------------------------------------------------- */

static int compare_stories(const void *a, const void *b)
{
    const Story *x = a, *y = b;
    int c = strcasecmp(x->title, y->title);
    return c ? c : strcmp(x->dir, y->dir);
}

static bool load_story(Story *st, Stream *s, const char *books_dir, const char *name, bool comics)
{
    char story_path[PATH_MAX_LEN], path[PATH_MAX_LEN];
    MetaHead meta;

    memset(st, 0, sizeof(*st));
    if (strlen(name) >= sizeof(st->dir)) return false;
    str_copy(st->dir, sizeof(st->dir), name);
    name = st->dir;         /* readdir's buffer may be reused by the nested scan below */

    path_join(path, sizeof(path), books_dir, name);
    if (!path[0]) return false;             /* too long: "" + "/" would be the root */
    path_join(story_path, sizeof(story_path), path, "/");
    path_join(path, sizeof(path), story_path, "meta.txt");
    if (!story_path[0] || !path[0]) return false;

    if (stream_open(s, path)) {
        read_meta_head(s, &meta);
        stream_close(s);
        if (meta.comic != comics) return false;     /* a comic is in comics/, a story in books/ */
        str_copy(st->title, sizeof(st->title), meta.title);
        str_copy(st->author, sizeof(st->author), meta.author);
        st->chapters = meta.chapters;
        st->words = meta.words;
        st->pages = meta.pages;
        st->work_id = meta.work_id;
        st->comic = comics;
    } else {
        if (comics) return false;                   /* pictures cannot be dropped in by hand */
        st->chapters = count_text_files(story_path);
        if (st->chapters == 0) return false;        /* not a story folder */
    }
    if (!st->title[0]) title_from_dir(st->title, sizeof(st->title), name);
    st->has_mark = save_read(story_path, &st->mark);
    return true;
}

static void scan_folder(Library *lib, const char *books_dir, bool comics)
{
    DIR *d;
    struct dirent *e;
    Stream *s;

    d = open_dir(books_dir);
    if (!d) return;
    s = malloc(sizeof(*s));
    if (!s) {
        closedir(d);
        return;
    }

    while ((e = readdir(d)) != NULL && lib->count < MAX_STORIES) {
        if (e->d_name[0] == '.') continue;
        if (lib->count == lib->cap) {
            int grown_cap = lib->cap ? lib->cap * 2 : 16;
            Story *grown = realloc(lib->items, (size_t)grown_cap * sizeof(Story));
            if (!grown) break;
            lib->items = grown;
            lib->cap = grown_cap;
        }
        if (load_story(&lib->items[lib->count], s, books_dir, e->d_name, comics)) lib->count++;
    }
    closedir(d);
    free(s);
    if (lib->count > 1) qsort(lib->items, (size_t)lib->count, sizeof(Story), compare_stories);
}

void library_scan(Library *lib, const char *books_dir)
{
    lib->items = NULL;
    lib->count = 0;
    lib->cap = 0;
    scan_folder(lib, books_dir, false);
}

void library_add_comics(Library *lib, const char *comics_dir)
{
    scan_folder(lib, comics_dir, true);
}

void library_free(Library *lib)
{
    free(lib->items);
    lib->items = NULL;
    lib->count = 0;
    lib->cap = 0;
}

int library_find_work(const Library *lib, uint32_t work_id)
{
    if (work_id == 0) return -1;            /* 0: the story did not come from AO3 */
    for (int i = 0; i < lib->count; i++) {
        if (lib->items[i].work_id == work_id) return i;
    }
    return -1;
}

/* ---- removing a story ---------------------------------------------------- */

/* The names in a folder, one after the other, each ending with NUL. */
typedef struct {
    char *text;
    size_t len, cap;
    int count;
} Names;

static bool add_name(Names *names, const char *name)
{
    size_t need = strlen(name) + 1;

    if (names->len + need > names->cap) {
        size_t cap = names->cap ? names->cap * 2 : 1024;
        char *grown;
        while (cap < names->len + need) cap *= 2;
        grown = realloc(names->text, cap);
        if (!grown) return false;
        names->text = grown;
        names->cap = cap;
    }
    memcpy(names->text + names->len, name, need);
    names->len += need;
    names->count++;
    return true;
}

bool library_delete_story(const char *books_dir, const char *story_dir)
{
    char dir[PATH_MAX_LEN], path[PATH_MAX_LEN];
    Names names = {NULL, 0, 0, 0};
    struct dirent *e;
    const char *name;
    bool listed = true;
    size_t n;
    DIR *d;

    /* one folder inside books/, by name: nothing that could lead elsewhere */
    if (!books_dir[0] || !story_dir[0] || story_dir[0] == '.' || strpbrk(story_dir, "/\\:")) return false;
    path_join(path, sizeof(path), books_dir, story_dir);
    if (!path[0]) return false;             /* too long: "" + "/" would be the root */
    path_join(dir, sizeof(dir), path, "/");
    if (!dir[0]) return false;

    /* list the folder first, then delete: a folder that changes while it is
     * being read can skip entries */
    d = open_dir(dir);
    if (!d) return false;
    while ((e = readdir(d)) != NULL) {
        if (strcmp(e->d_name, ".") == 0 || strcmp(e->d_name, "..") == 0) continue;
        if (!add_name(&names, e->d_name)) {
            listed = false;
            break;
        }
    }
    closedir(d);

    /* meta.txt goes last: until then the story keeps its name in the library,
     * should the PSP be switched off half-way */
    name = names.text;
    for (int i = 0; i < names.count; i++, name += strlen(name) + 1) {
        if (strcasecmp(name, "meta.txt") == 0) continue;
        path_join(path, sizeof(path), dir, name);
        if (path[0]) remove(path);
    }
    free(names.text);
    if (!listed) return false;
    path_join(path, sizeof(path), dir, "meta.txt");
    if (path[0]) remove(path);

    /* the folder itself; it stays if something in it could not be deleted */
    n = strlen(dir);
    dir[n - 1] = '\0';
    return rmdir(dir) == 0;
}

void library_remove(Library *lib, int index)
{
    if (index < 0 || index >= lib->count) return;
    memmove(&lib->items[index], &lib->items[index + 1], (size_t)(lib->count - index - 1) * sizeof(Story));
    lib->count--;
}

/* ---- book ---------------------------------------------------------------- */

typedef struct {
    Book *book;
    int cap;                /* chapters allocated */
    size_t text_len, text_cap;
} BookBuilder;

static bool add_chapter(BookBuilder *bb, const char *file, int words, const char *title)
{
    Book *b = bb->book;
    size_t need = strlen(title) + 1;
    Chapter *ch;

    if (!safe_file_name(file) || b->count >= MAX_CHAPTERS) return false;
    if (b->count == bb->cap) {
        int cap = bb->cap ? bb->cap * 2 : 64;
        Chapter *grown = realloc(b->chapters, (size_t)cap * sizeof(Chapter));
        if (!grown) return false;
        b->chapters = grown;
        bb->cap = cap;
    }
    if (bb->text_len + need > bb->text_cap) {
        size_t cap = bb->text_cap ? bb->text_cap * 2 : 2048;
        char *grown;
        while (cap < bb->text_len + need) cap *= 2;
        grown = realloc(b->text, cap);
        if (!grown) return false;
        b->text = grown;
        bb->text_cap = cap;
    }
    ch = &b->chapters[b->count++];
    str_copy(ch->file, sizeof(ch->file), file);
    ch->words = MAX(words, 0);
    ch->title = (uint32_t)bb->text_len;
    memcpy(b->text + bb->text_len, title, need);
    bb->text_len += need;
    return true;
}

/* Rows of the [chapters] table: file <TAB> words <TAB> title */
static void read_chapter_table(Stream *s, BookBuilder *bb)
{
    char line[400];

    while (stream_read_line(s, line, sizeof(line))) {
        char *words, *title;

        if (!line[0]) continue;
        words = strchr(line, '\t');
        if (!words) continue;
        *words++ = '\0';
        title = strchr(words, '\t');
        if (title) *title++ = '\0';
        add_chapter(bb, line, atoi(words), title ? title : "");
    }
}

static int compare_names(const void *a, const void *b)
{
    return strcmp(((const Chapter *)a)->file, ((const Chapter *)b)->file);
}

/* No chapter table: list the folder's .txt files in name order. */
static void scan_text_files(BookBuilder *bb)
{
    Book *b = bb->book;
    DIR *d = open_dir(b->dir);
    struct dirent *e;

    if (!d) return;
    while ((e = readdir(d)) != NULL) {
        if (ends_with_txt(e->d_name) && strcasecmp(e->d_name, "about.txt") != 0
            && strcasecmp(e->d_name, "meta.txt") != 0)
            add_chapter(bb, e->d_name, 0, "");
    }
    closedir(d);
    if (b->count > 1) qsort(b->chapters, (size_t)b->count, sizeof(Chapter), compare_names);
}

bool book_open(Book *book, const char *books_dir, const char *story_dir)
{
    char path[PATH_MAX_LEN];
    BookBuilder bb = {book, 0, 0, 0};
    MetaHead meta;
    Stream *s;

    memset(book, 0, sizeof(*book));
    path_join(path, sizeof(path), books_dir, story_dir);
    if (!path[0]) return false;
    path_join(book->dir, sizeof(book->dir), path, "/");
    if (!book->dir[0]) return false;

    memset(&meta, 0, sizeof(meta));
    s = malloc(sizeof(*s));
    if (!s) return false;
    path_join(path, sizeof(path), book->dir, "meta.txt");
    if (path[0] && stream_open(s, path)) {
        read_meta_head(s, &meta);
        if (meta.has_chapter_table) read_chapter_table(s, &bb);
        stream_close(s);
    }
    free(s);
    book->comic = meta.comic;
    if (book->count == 0 && !book->comic) scan_text_files(&bb);
    if (book->count == 0) {
        book_close(book);
        return false;
    }

    str_copy(book->title, sizeof(book->title), meta.title);
    str_copy(book->author, sizeof(book->author), meta.author);
    if (!book->title[0]) title_from_dir(book->title, sizeof(book->title), story_dir);
    for (int i = 0; i < book->count; i++) book->words += book->chapters[i].words;
    if (book->words == 0) book->words = meta.words;

    path_join(path, sizeof(path), book->dir, "about.txt");
    book->has_about = file_exists(path);
    return true;
}

void book_close(Book *book)
{
    free(book->chapters);
    free(book->text);
    memset(book, 0, sizeof(*book));
}

void book_chapter_label(const Book *book, int index, char *out, size_t cap)
{
    const char *title = book->text + book->chapters[index].title;

    if (title[0])
        snprintf(out, cap, "%d. %s", index + 1, title);
    else
        snprintf(out, cap, "Chapter %d", index + 1);
}

void book_chapter_path(const Book *book, int index, char *out, size_t cap)
{
    path_join(out, cap, book->dir, book->chapters[index].file);
}

int book_story_permille(const Book *book, int chapter, int chapter_permille)
{
    long long before = 0, total = 0, here;

    if (book->count <= 0) return 0;
    chapter = CLAMP(chapter, 0, book->count - 1);
    for (int i = 0; i < book->count; i++) {
        /* count every chapter as at least one word so empty ones still move the bar */
        long long w = MAX(book->chapters[i].words, 1);
        if (i < chapter) before += w;
        total += w;
    }
    here = MAX(book->chapters[chapter].words, 1);
    return (int)CLAMP((before * 1000 + here * chapter_permille) / total, 0, 1000);
}
