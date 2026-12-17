/*
 * Everything that differs between a PSP and a desktop computer lives behind
 * this header: the controller, power management, the clock and where the
 * app's files are.  The rest of the code is plain C + SDL2 and runs
 * unchanged on both, which is what makes the reader testable off-device.
 */
#ifndef JOURNAL_PLATFORM_H
#define JOURNAL_PLATFORM_H

#include "common.h"

enum {
    BTN_UP = 1 << 0,
    BTN_DOWN = 1 << 1,
    BTN_LEFT = 1 << 2,
    BTN_RIGHT = 1 << 3,
    BTN_CROSS = 1 << 4,
    BTN_CIRCLE = 1 << 5,
    BTN_TRIANGLE = 1 << 6,
    BTN_SQUARE = 1 << 7,
    BTN_L = 1 << 8,
    BTN_R = 1 << 9,
    BTN_START = 1 << 10,
    BTN_SELECT = 1 << 11,
    BTN_COUNT = 12
};

typedef struct {
    uint32_t held;          /* buttons that are down */
    uint32_t pressed;       /* went down this frame */
    uint32_t repeat;        /* `pressed`, plus auto-repeat while held */
    int analog_x;           /* stick, dead zone removed: negative is left ... */
    int analog_y;           /* ... and up */
    /* private */
    uint32_t armed;
    uint32_t next_repeat[BTN_COUNT];
} Input;

void input_init(Input *in);
/* Fold this frame's raw pad state into `in`. */
void input_update(Input *in, uint32_t held, int analog_x, int analog_y, uint32_t now_ms);
/* "cross", "up", "l", ... -> BTN_*; 0 if unknown.  Used by autotest scripts. */
uint32_t input_button_named(const char *name);

/* Call first.  Installs the HOME-button and power callbacks on a PSP. */
void platform_init(int argc, char **argv);
/* Return to the system menu.  Does not return on a PSP. */
void platform_exit(void);

/* Folder the app lives in, with a trailing slash:
 * "ms0:/PSP/GAME/PSPJournal/" on a memory stick. */
const char *platform_root(void);

/* The user chose "quit" from the HOME menu. */
bool platform_quit_requested(void);
/* True once after the console wakes from sleep. */
bool platform_resumed(void);

void platform_read_pad(uint32_t *held, int *analog_x, int *analog_y);

/* The flags to make SDL's renderer with, and what is to be set up once it
 * is there (see platform_frame_shown). */
uint32_t platform_renderer_flags(void);
void platform_video_started(void);
/* A frame has been drawn into the screen texture's own memory (the texture
 * is locked).  True if the texture shows it as it is and can stay locked;
 * false if it must be unlocked first.  On a PSP unlocking would have SDL
 * copy the whole texture onto itself, which takes as long as drawing the
 * frame did. */
bool platform_frame_drawn(void);
/*
 * Call after each SDL_RenderPresent().  A PSP draws its screen from the top
 * down, 60 times a second.  A frame that came on part way down would leave
 * the two parts of the screen a frame apart for an instant, which is seen
 * as a tear in whatever is moving: so a frame comes on between two
 * refreshes only (the vertical blank), and this waits until it has.  A
 * frame that took longer than a refresh to make is shown at the next one.
 */
void platform_frame_shown(void);
/* Called once per trip round the main loop: waits for the next frame.
 * `presented` says a frame was drawn (on a PSP that already waited for the
 * vertical blank); `frame_start_ms` is when this iteration began. */
void platform_end_frame(bool presented, uint32_t frame_start_ms);

/* Run the processor at full speed, for a comic's pictures, which are
 * decoded as they come up; or at its usual speed again, on which the
 * battery lasts longer. */
void platform_full_speed(bool on);
/* The processor's speed in MHz, or 0 if that is not known. */
int platform_cpu_mhz(void);
/* Tell the system the user is still there (reading means long pauses
 * between button presses; the screen must not dim mid-page). */
void platform_keep_awake(void);

/* Battery charge in percent, or -1 if there is no battery to report. */
int platform_battery(bool *charging);
void platform_clock(int *hour, int *minute);
/* Bytes of heap in use, or -1 if unknown. */
long platform_heap_used(void);

bool platform_make_dir(const char *path);
/* Show a message when the app cannot even start, then leave. */
void platform_fatal(const char *message);

#endif
