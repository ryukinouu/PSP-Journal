/*
 * The story library: finds story folders under books/ and reads their
 * meta.txt (see docs/FORMAT.md).
 *
 *   books/
 *     Some_Story/
 *       meta.txt      title, author, ... and the chapter list
 *       about.txt     optional "about this story" page
 *       ch01.txt ...  chapters
 *       save.dat      written by the reader
 *
 * A folder without meta.txt still works: every .txt file in it is listed as
 * a chapter, in name order, so plain text files can be dropped in by hand.
 *
 * Comics are on the same shelf.  They are kept beside the books:
 *
 *   comics/
 *     Some_Comic/
 *       meta.txt      kind: comic, ... and the chapter list
 *       about.txt
 *       c001.pjc ...  chapters: pictures
 *       save.dat
 */
#ifndef JOURNAL_LIBRARY_H
#define JOURNAL_LIBRARY_H

#include "common.h"
#include "save.h"

/* One entry in the library list (kept small: there may be hundreds). */
typedef struct {
    char dir[80];           /* folder name inside books/ */
    char title[120];
    char author[64];
    int chapters;
    int words;
    int pages;              /* of a comic */
    uint32_t work_id;       /* AO3's number for the work; 0 if unknown */
    bool comic;             /* it is in comics/, not in books/ */
    bool has_mark;          /* save.dat exists and is valid */
    Bookmark mark;
} Story;

typedef struct {
    Story *items;
    int count;
    int cap;                /* items allocated */
} Library;

/* `books_dir` ends with a slash.  The result is sorted by title. */
void library_scan(Library *lib, const char *books_dir);
/* Put the comics in `comics_dir` on the same shelf, each in its place by title. */
void library_add_comics(Library *lib, const char *comics_dir);
void library_free(Library *lib);
/* Index of the story that is AO3 work `work_id`, or -1. */
int library_find_work(const Library *lib, uint32_t work_id);
/*
 * Delete a story from the Memory Stick: every file in its folder (chapters,
 * meta.txt, the bookmark), then the folder.  `story_dir` is a folder name
 * inside books/, never a path.  Returns false if the folder is still there.
 */
bool library_delete_story(const char *books_dir, const char *story_dir);
/* Take item `index` off the list (its story is gone). */
void library_remove(Library *lib, int index);

typedef struct {
    char file[32];          /* file name inside the story folder */
    int words;              /* in a comic: pages */
    uint32_t title;         /* offset of the title in Book.text ("" if unnamed) */
} Chapter;

/* An opened story: everything the chapter list and the reader need. */
typedef struct {
    char dir[PATH_MAX_LEN]; /* full path of the story folder, with trailing slash */
    char title[120];
    char author[64];
    int words;              /* total (in a comic: pages) */
    Chapter *chapters;
    int count;
    char *text;             /* chapter titles, NUL separated */
    bool has_about;
    bool comic;             /* its chapters are pictures, not text */
} Book;

bool book_open(Book *book, const char *books_dir, const char *story_dir);
void book_close(Book *book);
/* "12. The Storm", or "Chapter 12" when the chapter has no title. */
void book_chapter_label(const Book *book, int index, char *out, size_t cap);
void book_chapter_path(const Book *book, int index, char *out, size_t cap);
/* How far `mark` is through the whole story, 0..1000, weighted by words. */
int book_story_permille(const Book *book, int chapter, int chapter_permille);

#endif
