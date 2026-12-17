/*
 * Catalogs: works to browse that are not on the PSP, and the list of the
 * ones its owner asked for (see docs/FORMAT.md).
 *
 *   catalog/
 *     Works_in_Some_Tag.txt    one file per AO3 listing, made by the downloader
 *   requests.txt               written here; the downloader fetches what it lists
 *
 * A catalog file holds, for every work, a few "key: value" lines for the
 * list and a page of text in the chapter markup.  Opening a catalog reads the
 * file once and keeps the list in memory; a work's page is never loaded, the
 * reading view shows that part of the file where it lies.
 */
#ifndef JOURNAL_CATALOG_H
#define JOURNAL_CATALOG_H

#include "common.h"

#define CATALOG_MAX_FILES 100
#define CATALOG_MAX_WORKS 2000
#define REQUESTS_MAX      500

/* A catalog file, as far as its first lines describe it. */
typedef struct {
    char file[64];          /* file name inside catalog/ */
    char name[96];
    char updated[16];       /* the day it was made, as written */
    int works;              /* works in the file */
    int total;              /* works in the whole listing on AO3 */
} CatalogInfo;

typedef struct {
    CatalogInfo *items;
    int count;
} CatalogList;

/* `dir` ends with a slash.  The result is sorted by name. */
void catalog_list_scan(CatalogList *list, const char *dir);
void catalog_list_free(CatalogList *list);
/* Delete a catalog file from the Memory Stick; `file` is a name inside `dir`. */
bool catalog_delete(const char *dir, const char *file);

/* One work of an open catalog (kept small: there may be a couple of thousand). */
typedef struct {
    uint32_t id;            /* AO3's number for the work */
    uint32_t page_start;    /* its page is bytes [page_start, page_end) of the file */
    uint32_t page_end;
    int words;
    int kudos;
    char chapters[12];      /* "3/10", "7/?" */
    char title[96];
    char author[48];
    char fandom[48];
} CatalogWork;

typedef struct {
    char path[PATH_MAX_LEN];
    char name[96];
    CatalogWork *works;
    int count;
} Catalog;

/* Returns false only if the file cannot be opened. */
bool catalog_open(Catalog *cat, const char *dir, const char *file);
void catalog_close(Catalog *cat);

typedef struct {
    uint32_t id;
    char title[84];         /* only for whoever reads requests.txt */
} Request;

typedef struct {
    char path[PATH_MAX_LEN];
    Request *items;         /* room for REQUESTS_MAX */
    int count;
} Requests;

/* Read requests.txt; a missing file is an empty list. */
void requests_load(Requests *rq, const char *path);
void requests_free(Requests *rq);
/* Index of the request for work `id`, or -1. */
int requests_find(const Requests *rq, uint32_t id);
/* Ask for a work, or stop asking for it.  Returns +1 if it was added, -1 if
 * it was removed, 0 if the list is full. */
int requests_toggle(Requests *rq, uint32_t id, const char *title);
/* Write the list back to its file. */
bool requests_save(const Requests *rq);

#endif
