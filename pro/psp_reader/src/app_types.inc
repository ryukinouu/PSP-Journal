/* Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE). */

/*
 * The Pro version's part of the application (psp_reader/src/main.c), which
 * includes three files where it is built with RAVEN_PRO: this one for what
 * has to be known before the application's state is laid out, app_fields.inc
 * for what that state has more of, and app_screens.inc for the screen of the
 * comic view, for chapters that are pictures.
 */
#include "comicview.h"

/* What the options panel says after the version: the downloader tells the two
 * versions of the reader apart by it. */
#define APP_EDITION " Pro"

/* A comic fills the screen: the line that says where you are shows for this long. */
#define COMIC_BAR_MS 2500
/* Rows of the options panel: the base version's, and "Comics". */
#define OPTION_ROWS 5
#define PRO_OPTION_LABELS "Comics",

enum {
    SCREEN_COMIC = SCREEN_MORE,                         /* a chapter of pictures */
};

/* The three ways a comic is shown (comicview.h): as a choice, and in a sentence. */
static const char *const comic_layouts[COMIC_LAYOUTS] = {"Vertical reading", "Side-by-side", "Full width"};
static const char *const comic_ways[COMIC_LAYOUTS] = {"vertical reading", "side-by-side", "full width"};

/*
 * If timings.txt sits next to the app, a line is added to it each time a
 * chapter of a comic is closed: how many of its frames were late for the
 * screen, and how long its pictures took.  For tuning on a real PSP, the
 * only place where these numbers mean anything.
 */
typedef struct {
    bool on;
    char path[PATH_MAX_LEN];
    uint32_t frames;        /* frames shown one straight after another ... */
    uint32_t late, later;   /* ... those that missed a refresh, and those that missed more */
    uint32_t last_ms;       /* when the trip before this one ended ... */
    bool in_row;            /* ... and whether it showed a frame */
} Timings;
