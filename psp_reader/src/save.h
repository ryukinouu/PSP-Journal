/*
 * Persistent state.
 *
 *   books/<story>/save.dat   where the reader is in that story
 *   settings.dat             theme, text size, font, last story (next to EBOOT.PBP)
 *
 * Both are tiny fixed-size little-endian records with a magic number, a
 * version and a checksum.  A file that fails any of those checks is ignored,
 * so a write cut short by a dying battery costs a bookmark, never a crash.
 */
#ifndef JOURNAL_SAVE_H
#define JOURNAL_SAVE_H

#include "common.h"

typedef struct {
    int chapter;            /* index into the story's chapter list, from 0 */
    uint32_t offset;        /* byte offset, in that chapter's file, of the top line on screen */
    int chapter_permille;   /* how far through the chapter, 0..1000 */
    int story_permille;     /* how far through the whole story, 0..1000 */
} Bookmark;

/* `story_dir` ends with a slash. */
bool save_read(const char *story_dir, Bookmark *out);
bool save_write(const char *story_dir, const Bookmark *mark);

#define TEXT_SIZE_COUNT 4

/* The ways a comic is shown.  The Pro version's comic view goes by them; the
 * choice is one of the settings, and is kept as it is. */
enum {
    COMIC_VERTICAL,
    COMIC_SIDE,
    COMIC_FULL,
    COMIC_LAYOUTS
};

typedef struct {
    int theme;              /* THEME_DARK, THEME_LIGHT, ... (ui.h) */
    int text_size;          /* 0 .. TEXT_SIZE_COUNT - 1 */
    int family;             /* FAMILY_SERIF, FAMILY_SANS, ... (fonts.h) */
    bool story_vertical;    /* stories are in vertical reading: the PSP held sideways */
    int comic_layout;       /* comics: COMIC_VERTICAL, COMIC_SIDE or COMIC_FULL */
    bool last_comic;        /* the story opened last is a comic (it is in comics/) */
    char last_story[80];    /* folder name of the story opened last */
} Settings;

void settings_defaults(Settings *s);
/* Loads settings.dat from `root`; falls back to the defaults. */
void settings_load(Settings *s, const char *root);
bool settings_save(const Settings *s, const char *root);

#endif
