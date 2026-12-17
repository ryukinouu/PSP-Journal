#include "platform.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

#include <SDL.h>

static char root_dir[PATH_MAX_LEN];

/* ---- input (shared) ------------------------------------------------------ */

#define REPEAT_DELAY_MS 350
#define REPEAT_RATE_MS  70
#define ANALOG_DEAD     40

void input_init(Input *in)
{
    memset(in, 0, sizeof(*in));
    /* Whatever is down when the app starts (the X that launched it, most
     * likely) has to be released before it counts as a press. */
    in->held = ~0u;
}

static int past_dead_zone(int analog)
{
    if (analog > -ANALOG_DEAD && analog < ANALOG_DEAD) return 0;
    return analog > 0 ? analog - ANALOG_DEAD : analog + ANALOG_DEAD;
}

void input_update(Input *in, uint32_t held, int analog_x, int analog_y, uint32_t now_ms)
{
    uint32_t prev = in->held;

    in->held = held;
    in->pressed = held & ~prev;
    in->armed = (in->armed | in->pressed) & held;
    in->repeat = in->pressed;
    for (int i = 0; i < BTN_COUNT; i++) {
        uint32_t bit = 1u << i;
        if (in->pressed & bit) {
            in->next_repeat[i] = now_ms + REPEAT_DELAY_MS;
        } else if ((in->armed & bit) && (int32_t)(now_ms - in->next_repeat[i]) >= 0) {
            in->repeat |= bit;
            in->next_repeat[i] = now_ms + REPEAT_RATE_MS;
        }
    }

    in->analog_x = past_dead_zone(analog_x);
    in->analog_y = past_dead_zone(analog_y);
}

uint32_t input_button_named(const char *name)
{
    static const struct { const char *name; uint32_t bit; } table[] = {
        {"up", BTN_UP}, {"down", BTN_DOWN}, {"left", BTN_LEFT}, {"right", BTN_RIGHT},
        {"cross", BTN_CROSS}, {"circle", BTN_CIRCLE}, {"triangle", BTN_TRIANGLE},
        {"square", BTN_SQUARE}, {"l", BTN_L}, {"r", BTN_R}, {"start", BTN_START},
        {"select", BTN_SELECT},
    };
    for (int i = 0; i < ARRAY_LEN(table); i++) {
        if (strcmp(name, table[i].name) == 0) return table[i].bit;
    }
    return 0;
}

static void strip_trailing_slash(char *dst, size_t cap, const char *path)
{
    size_t n;
    str_copy(dst, cap, path);
    n = strlen(dst);
    while (n > 1 && (dst[n - 1] == '/' || dst[n - 1] == '\\') && dst[n - 2] != ':') dst[--n] = '\0';
}

const char *platform_root(void)
{
    return root_dir;
}

#ifdef __PSP__
/* ======================================================================== */
/*  PlayStation Portable                                                    */
/* ======================================================================== */

#include <malloc.h>

#include <pspctrl.h>
#include <pspdebug.h>
#include <pspdisplay.h>
#include <pspgu.h>
#include <pspkernel.h>
#include <psppower.h>
#include <psprtc.h>

/*
 * We provide main() ourselves (SDL_MAIN_HANDLED) instead of using SDL's PSP
 * entry point.  SDL's version leaves the app the moment HOME > Quit is
 * confirmed; ours raises a flag, so the main loop can save the reading
 * position first.
 */
PSP_MODULE_INFO("PSPJournal", PSP_MODULE_USER, 1, 0);
PSP_MAIN_THREAD_ATTR(PSP_THREAD_ATTR_USER | PSP_THREAD_ATTR_VFPU);
PSP_MAIN_THREAD_STACK_SIZE_KB(256);
/* Take the user memory there is, minus 2 MB left to the system for thread
 * stacks.  The reader itself stays far below what even a PSP-1000 offers. */
PSP_HEAP_SIZE_KB(-2048);

static volatile int quit_flag;
static volatile int resume_flag;

static int exit_callback(int arg1, int arg2, void *common)
{
    (void)arg1;
    (void)arg2;
    (void)common;
    quit_flag = 1;
    return 0;
}

static int power_callback(int unknown, int flags, void *common)
{
    (void)unknown;
    (void)common;
    if (flags & PSP_POWER_CB_RESUME_COMPLETE) resume_flag = 1;
    return 0;
}

static int callback_thread(SceSize args, void *argp)
{
    int id;

    (void)args;
    (void)argp;
    id = sceKernelCreateCallback("exit", exit_callback, NULL);
    if (id >= 0) sceKernelRegisterExitCallback(id);
    id = sceKernelCreateCallback("power", power_callback, NULL);
    if (id >= 0) scePowerRegisterCallback(0, id);
    sceKernelSleepThreadCB();
    return 0;
}

void platform_init(int argc, char **argv)
{
    const char *slash;
    int thread = sceKernelCreateThread("callbacks", callback_thread, 0x11, 0xFA0, 0, NULL);

    if (thread >= 0) sceKernelStartThread(thread, 0, NULL);

    sceCtrlSetSamplingCycle(0);
    sceCtrlSetSamplingMode(PSP_CTRL_MODE_ANALOG);

    /* argv[0] is the path of EBOOT.PBP: ms0:/... on a memory stick, ef0:/...
     * on a PSP Go's internal storage. */
    str_copy(root_dir, sizeof(root_dir), "ms0:/PSP/GAME/PSPJournal/");
    slash = (argc > 0 && argv && argv[0]) ? strrchr(argv[0], '/') : NULL;
    if (slash && (size_t)(slash - argv[0]) + 2 <= sizeof(root_dir)) {
        size_t n = (size_t)(slash - argv[0]) + 1;
        memcpy(root_dir, argv[0], n);
        root_dir[n] = '\0';
    }
}

void platform_exit(void)
{
    sceKernelExitGame();
}

bool platform_quit_requested(void)
{
    return quit_flag != 0;
}

bool platform_resumed(void)
{
    if (!resume_flag) return false;
    resume_flag = 0;
    return true;
}

void platform_read_pad(uint32_t *held, int *analog_x, int *analog_y)
{
    static const struct { unsigned int psp; uint32_t bit; } map[] = {
        {PSP_CTRL_UP, BTN_UP}, {PSP_CTRL_DOWN, BTN_DOWN}, {PSP_CTRL_LEFT, BTN_LEFT},
        {PSP_CTRL_RIGHT, BTN_RIGHT}, {PSP_CTRL_CROSS, BTN_CROSS}, {PSP_CTRL_CIRCLE, BTN_CIRCLE},
        {PSP_CTRL_TRIANGLE, BTN_TRIANGLE}, {PSP_CTRL_SQUARE, BTN_SQUARE},
        {PSP_CTRL_LTRIGGER, BTN_L}, {PSP_CTRL_RTRIGGER, BTN_R}, {PSP_CTRL_START, BTN_START},
        {PSP_CTRL_SELECT, BTN_SELECT},
    };
    SceCtrlData pad;
    uint32_t bits = 0;

    memset(&pad, 0, sizeof(pad));
    pad.Lx = 128;
    pad.Ly = 128;
    sceCtrlPeekBufferPositive(&pad, 1);
    for (int i = 0; i < ARRAY_LEN(map); i++) {
        if (pad.Buttons & map[i].psp) bits |= map[i].bit;
    }
    *held = bits;
    *analog_x = (int)pad.Lx - 128;
    *analog_y = (int)pad.Ly - 128;
}

uint32_t platform_renderer_flags(void)
{
    /* (without SDL_RENDERER_PRESENTVSYNC: see platform_video_started) */
    return SDL_RENDERER_ACCELERATED;
}

void platform_video_started(void)
{
    /* Asked to keep to the screen, SDL waits for the vertical blank and
     * shows the frame then; but a frame that is late for one it shows at
     * once, wherever the screen is being drawn at that moment.  So SDL is
     * not asked: the system changes the picture itself, at the first blank
     * after the frame is ready, and platform_frame_shown waits for it. */
    guSwapBuffersBehaviour(PSP_DISPLAY_SETBUF_NEXTVSYNC);
}

bool platform_frame_drawn(void)
{
    /* the graphics chip reads the texture from memory, past the
     * processor's cache: what was drawn has to be there */
    sceKernelDcacheWritebackAll();
    return true;
}

void platform_frame_shown(void)
{
    sceDisplayWaitVblankStart();
}

void platform_end_frame(bool presented, uint32_t frame_start_ms)
{
    (void)frame_start_ms;
    if (!presented) sceDisplayWaitVblankStart();
}

static bool sped_up;
static int usual_cpu, usual_bus;        /* MHz, as the system had them */

void platform_full_speed(bool on)
{
    if (on == sped_up) return;
    sped_up = on;
    if (on) {
        usual_cpu = scePowerGetCpuClockFrequency();
        usual_bus = scePowerGetBusClockFrequency();
        scePowerSetClockFrequency(333, 333, 166);
    } else if (usual_cpu <= 0 || scePowerSetClockFrequency(usual_cpu, usual_cpu, usual_bus) < 0) {
        scePowerSetClockFrequency(222, 222, 111);
    }
}

int platform_cpu_mhz(void)
{
    return scePowerGetCpuClockFrequency();
}

void platform_keep_awake(void)
{
    scePowerTick(PSP_POWER_TICK_ALL);
}

int platform_battery(bool *charging)
{
    int percent;

    *charging = false;
    if (!scePowerIsBatteryExist()) return -1;
    percent = scePowerGetBatteryLifePercent();
    *charging = scePowerIsBatteryCharging() > 0;
    return percent < 0 ? -1 : MIN(percent, 100);
}

void platform_clock(int *hour, int *minute)
{
    ScePspDateTime now;

    memset(&now, 0, sizeof(now));
    sceRtcGetCurrentClockLocalTime(&now);
    *hour = now.hour;
    *minute = now.minute;
}

long platform_heap_used(void)
{
    struct mallinfo info = mallinfo();
    return (long)info.uordblks;
}

bool platform_make_dir(const char *path)
{
    char tmp[PATH_MAX_LEN];
    strip_trailing_slash(tmp, sizeof(tmp), path);
    return mkdir(tmp, 0777) == 0;
}

void platform_fatal(const char *message)
{
    pspDebugScreenInit();
    pspDebugScreenPrintf("\n  %s\n\n  %s\n\n  Returning to the menu...\n", APP_NAME, message);
    sceKernelDelayThread(6 * 1000 * 1000);
    sceKernelExitGame();
}

#else
/* ======================================================================== */
/*  Desktop (development and tests)                                         */
/*                                                                          */
/*  arrows = D-pad    Z / Enter = Cross      X / Backspace / Esc = Circle   */
/*  T = Triangle      S = Square             A / PageUp = L                 */
/*  D / PageDown = R  Space = Start          Tab = Select                   */
/*  [ and ] = analog stick up / down                                        */
/* ======================================================================== */

#ifdef _WIN32
#include <direct.h>
#endif

void platform_init(int argc, char **argv)
{
    /* optional argument: the PSPJournal folder to use instead of the
     * current directory */
    root_dir[0] = '\0';
    if (argc > 1 && argv[1][0]) {
        size_t n;
        str_copy(root_dir, sizeof(root_dir) - 1, argv[1]);
        n = strlen(root_dir);
        if (root_dir[n - 1] != '/' && root_dir[n - 1] != '\\') {
            root_dir[n] = '/';
            root_dir[n + 1] = '\0';
        }
    }
}

void platform_exit(void)
{
}

bool platform_quit_requested(void)
{
    return false;       /* the window's close button arrives as SDL_QUIT */
}

bool platform_resumed(void)
{
    return false;
}

void platform_read_pad(uint32_t *held, int *analog_x, int *analog_y)
{
    static const struct { SDL_Scancode key; uint32_t bit; } map[] = {
        {SDL_SCANCODE_UP, BTN_UP}, {SDL_SCANCODE_DOWN, BTN_DOWN},
        {SDL_SCANCODE_LEFT, BTN_LEFT}, {SDL_SCANCODE_RIGHT, BTN_RIGHT},
        {SDL_SCANCODE_Z, BTN_CROSS}, {SDL_SCANCODE_RETURN, BTN_CROSS},
        {SDL_SCANCODE_X, BTN_CIRCLE}, {SDL_SCANCODE_BACKSPACE, BTN_CIRCLE},
        {SDL_SCANCODE_ESCAPE, BTN_CIRCLE},
        {SDL_SCANCODE_T, BTN_TRIANGLE}, {SDL_SCANCODE_S, BTN_SQUARE},
        {SDL_SCANCODE_A, BTN_L}, {SDL_SCANCODE_PAGEUP, BTN_L},
        {SDL_SCANCODE_D, BTN_R}, {SDL_SCANCODE_PAGEDOWN, BTN_R},
        {SDL_SCANCODE_SPACE, BTN_START}, {SDL_SCANCODE_TAB, BTN_SELECT},
    };
    const Uint8 *keys = SDL_GetKeyboardState(NULL);
    uint32_t bits = 0;

    for (int i = 0; i < ARRAY_LEN(map); i++) {
        if (keys[map[i].key]) bits |= map[i].bit;
    }
    *held = bits;
    *analog_x = keys[SDL_SCANCODE_APOSTROPHE] ? 110 : keys[SDL_SCANCODE_SEMICOLON] ? -110 : 0;
    *analog_y = keys[SDL_SCANCODE_RIGHTBRACKET] ? 110 : keys[SDL_SCANCODE_LEFTBRACKET] ? -110 : 0;
}

uint32_t platform_renderer_flags(void)
{
    return SDL_RENDERER_ACCELERATED | SDL_RENDERER_PRESENTVSYNC;
}

void platform_video_started(void)
{
}

bool platform_frame_drawn(void)
{
    return false;
}

void platform_frame_shown(void)
{
}

void platform_end_frame(bool presented, uint32_t frame_start_ms)
{
    Uint32 spent = SDL_GetTicks() - frame_start_ms;

    (void)presented;
    if (spent < 16) SDL_Delay(16 - spent);
}

void platform_full_speed(bool on)
{
    (void)on;
}

int platform_cpu_mhz(void)
{
    return 0;
}

void platform_keep_awake(void)
{
}

int platform_battery(bool *charging)
{
    *charging = false;
    return -1;
}

void platform_clock(int *hour, int *minute)
{
    time_t now = time(NULL);
    struct tm *local = localtime(&now);

    *hour = local ? local->tm_hour : 0;
    *minute = local ? local->tm_min : 0;
}

long platform_heap_used(void)
{
    return -1;
}

bool platform_make_dir(const char *path)
{
    char tmp[PATH_MAX_LEN];
    strip_trailing_slash(tmp, sizeof(tmp), path);
#ifdef _WIN32
    return _mkdir(tmp) == 0;
#else
    return mkdir(tmp, 0777) == 0;
#endif
}

void platform_fatal(const char *message)
{
    fprintf(stderr, "%s: %s\n", APP_NAME, message);
    SDL_Quit();
    exit(1);
}

#endif
