/* Part of PSP-Journal Pro. Copyright (C) 2026 Mahir Hassan. Licensed under GPL-3.0-or-later (see LICENSE). */

    /* (inside the application's state, see app_types.inc) */
    ComicView comic;        /* a chapter of a comic (a->chapter says which) */
    uint32_t bar_until;     /* its line of "where you are" shows until then */
    bool bar_shown;         /* the last frame drawn had that line on it */

    Timings timings;
