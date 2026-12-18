// A fatal error, explained to the player: the crash dialog (plat_fatal_notice) says what went wrong in plain words
// and what to do about it; the technical lines (FATAL / signal, backtrace, registers) stay in the log for bug reports.
// Known causes are recognised from what the runtime knows when it stops: the fatal line, where the crash was (the
// game code, ReTri itself, the graphics driver), and the game files.
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <ctype.h>

#include "game_addresses.h"
#include "platform.h"
#include "rt.h"

static char g_line[512];   // the first fatal line (FATAL message / "signal 11 accessing 0x10")
static uint64_t g_pc;      // a crash's host pc (0: a FATAL)
int rt_romfs_files = -1;   // the game's own RomFS files (runtime/services/fs.c; -1: not read yet)
uint64_t rt_romfs_bytes;   // their sizes summed (issue #391: one damaged file, every file there)
int rt_romfs_missing;      // the game's files not found by name and size (#391: a renamed file keeps count and bytes)
const char *rt_romfs_other;  // the romfs's release when it isn't the program's (game_romfs_other_release, #138)

void rt_fatal_msg(const char *fmt, ...) {
    char b[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(b, sizeof b, fmt, ap);
    va_end(ap);
    fprintf(stderr, "FATAL: %s", b);
    if (!g_line[0]) snprintf(g_line, sizeof g_line, "%s", b);
}

void rt_crash_fault(const char *what, uint64_t fa, uint64_t pc) {
    if (!g_line[0]) snprintf(g_line, sizeof g_line, "%s accessing %#llx", what, (unsigned long long)fa);
    if (!g_pc) g_pc = pc;
}

static bool has(const char *s) { return strstr(g_line, s) != NULL; }
// The driver reset the GPU (VK_ERROR_DEVICE_LOST, -4): from the present (record.c), a fence wait (exec.c) or any
// VK_CHECK (vk.h). Issue #169 showed the generic "stopped because of an error" for it.
static bool device_lost(void) { return has("device lost") || has("failed: -4 ("); }


const char *rt_host_fn_name(uint64_t pc, uint64_t *offset);  // runtime/dispatch.c: inside the game code?

static bool contains_nocase(const char *hay, const char *needle) {  // (no strcasestr on Windows)
    for (; *hay; hay++) {
        size_t i = 0;
        while (needle[i] && tolower((unsigned char)hay[i]) == tolower((unsigned char)needle[i])) i++;
        if (!needle[i]) return true;
    }
    return false;
}

// The graphics driver's own code (the crash was inside it, not in ReTri): Vulkan drivers on Windows / Linux,
// Apple's Metal driver, ARM Linux and Android drivers. Only the file name counts (#648: "igd" matched a folder called
// Rigdon, so a crash in the game code read as a driver crash).
static bool in_gpu_driver(uint64_t pc) {
    char m[512];
    if (!pc || !plat_module_name(pc, m, sizeof m)) return false;
    const char *file = m;
    for (const char *p = m; *p; p++)
        if (*p == '/' || *p == '\\') file = p + 1;
    // (Android's vendor drivers are vulkan.<soc>.so; only as a prefix, or libvulkan.so, the loader, would match too)
    if (!strncmp(file, "vulkan.", 7)) return true;
    static const char *const drivers[] = {"nvoglv", "nvgpucomp", "nvwgf", "libnvidia", "amdvlk", "amdxc", "atiumd",
                                          "atig6", "igvk", "igc64", "igd", "libvulkan_", "libmali", "libGLES_mali",
                                          "AGXMetal", "MTLCompiler", "libLLVM", "radeonsi"};
    for (size_t i = 0; i < sizeof drivers / sizeof *drivers; i++)
        if (contains_nocase(file, drivers[i])) return true;
    return false;
}

// The error is the graphics driver's: it crashed, or Vulkan failed (Android's driver error dialog: platform/linux.c)
bool rt_fatal_is_driver(void) { return in_gpu_driver(g_pc) || has("VK_") || has("Vulkan") || device_lost(); }

void rt_crash_explain(char *out, size_t n, const char *log_path) {
    static const char *const report = "Please report it as a GitHub issue and attach the log file below. "
                                      "Your progress up to your last save or autosave is safe.";
    char head[160], what[400];
    const int want_files = game_romfs_files(game_version());  // (runtime/ui/launcher.mm counts the same)
    if (rt_romfs_files >= 0 && rt_romfs_files < want_files) {
        snprintf(head, sizeof head, "Your game files are incomplete");
        snprintf(what, sizeof what, "ReTri found %d of the game's %d files, and the game stopped when it needed "
                 "one that's missing. Copy your game files again so none are missing, then set them up again on the "
                 "start screen (System).", rt_romfs_files, want_files);
    } else if (rt_romfs_other && game_other_release_of(game_version())) {
        snprintf(head, sizeof head, "Your game files are of two versions");
        snprintf(what, sizeof what, "The game's program (exefs) is version %s, but its romfs is version %s, and the "
                 "game stopped where they differ. Extract both from the same version, then set them up again on the "
                 "start screen (System).", game_other_release_of(game_version()), rt_romfs_other);
    } else if (has("doesn't fit its language")) {
        snprintf(head, sizeof head, "Your game files' text has been changed");
        snprintf(what, sizeof what, "The game's text for this language comes from another language (a translation "
                 "patch), and the game stopped at a question it can't show that way. Set up unmodified game files on "
                 "the start screen (System). To play in another language, pick it in Settings (Language).");
    } else if (has("built for another version")) {
        snprintf(head, sizeof head, "The game code was built for other game files or another version of ReTri");
        snprintf(what, sizeof what, "Start ReTri again: the start screen rebuilds the game code for these game "
                 "files by itself.");
    } else if (has("unsupported version of the game")) {
        snprintf(head, sizeof head, "Wrong version of the game");
        snprintf(what, sizeof what, "ReTri needs version 1.0.0, 1.0.1, 1.0.2 or 1.1.0 of the game. Set up those game "
                 "files on the start screen (System).");
    } else if (has("no font for the game's text")) {
        snprintf(head, sizeof head, "No font for the game's text");
        snprintf(what, sizeof what, "Import the Switch fonts in Settings (Game font), or reinstall ReTri - it "
                 "comes with a font of its own.");
    } else if (rt_romfs_files >= want_files &&
               (rt_romfs_missing > 0 ||
                (game_romfs_bytes(game_version()) && rt_romfs_bytes != game_romfs_bytes(game_version())))) {
        snprintf(head, sizeof head, "Your game files are damaged or changed");
        snprintf(what, sizeof what, "All of the game's files are there, but some don't match the game, and the game "
                 "stopped when it needed one of them. Copy your game files again, then set them up again on the start "
                 "screen (System).");
    } else if (has("get_terminate") || has("uncaught C++ exception")) {  // (the game threw: recompiled code can't
                                                                         // unwind; runtime/hle/warp.c rt_cxa_throw)
        snprintf(head, sizeof head, "The game ran into an error it couldn't recover from");
        snprintf(what, sizeof what, "This is a bug in ReTri, not a problem with your game files or PC. %s", report);
    } else if (has("GPU did not finish") || device_lost()) {  // (runtime/nvn/vulkan/exec.c: the GPU hung or faulted)
        snprintf(head, sizeof head, "Your graphics driver stopped responding");
#ifdef __ANDROID__
        extern bool vk_qualcomm_driver(void);  // runtime/nvn/vulkan/device.c
        if (vk_qualcomm_driver())
            snprintf(what, sizeof what, "The phone's own Adreno driver can't run the game. Use a Turnip driver "
                     "package: on the start screen, Settings > System > Vulkan driver.");
        else
            snprintf(what, sizeof what, "Try another driver package, or the phone's own driver. If it keeps happening, "
                     "please report it with the log file below.");
#else
        snprintf(what, sizeof what, "Update your graphics driver (NVIDIA, AMD or Intel) and try again. If it keeps "
                 "happening, please report it with the log file below.");
#endif
    } else if (in_gpu_driver(g_pc)) {
        snprintf(head, sizeof head, "Your graphics driver crashed");
#ifdef __ANDROID__
        snprintf(what, sizeof what, "Try another driver package, or the phone's own driver. If it keeps happening, please "
                 "report it with the log file below.");
#else
        snprintf(what, sizeof what, "Update your graphics driver (NVIDIA, AMD or Intel) and try again. If it keeps "
                 "happening, please report it with the log file below.");
#endif
    } else if (has("VK_") || has("Vulkan")) {
        snprintf(head, sizeof head, "Graphics driver error");
#ifdef __ANDROID__
        snprintf(what, sizeof what, "ReTri needs a graphics driver with Vulkan 1.3. On Adreno GPUs a Turnip driver "
                 "package can give it. If it keeps happening, please report it with the log file below.");
#else
        snprintf(what, sizeof what, "ReTri needs a graphics driver with Vulkan 1.3: install the latest driver for "
                 "your GPU (NVIDIA, AMD or Intel). If it keeps happening, please report it with the log file below.");
#endif
    } else if (has("out of memory") || has("cannot allocate") || has("alloc failed")) {
        snprintf(head, sizeof head, "Out of memory");
        snprintf(what, sizeof what, "Close other programs and try again.");
    } else if (g_pc && rt_host_fn_name(g_pc, NULL)) {
        snprintf(head, sizeof head, "The game crashed");
        snprintf(what, sizeof what, "This is a bug in ReTri, not a problem with your game files or PC. %s", report);
    } else {
        snprintf(head, sizeof head, "ReTri stopped because of an error");
        snprintf(what, sizeof what, "%s", report);
    }
    fprintf(stderr, "[crash] %s\n", head);
    if (log_path && *log_path) snprintf(out, n, "%s\n\n%s\n\nLog file:\n%s", head, what, log_path);
    else snprintf(out, n, "%s\n\n%s", head, what);
}
