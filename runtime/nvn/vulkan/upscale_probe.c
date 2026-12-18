// The upscaler capability probe (upscaler.h declares it; upscaler_decide.c is the decision it feeds).
//
// What this answers: which upscaler runtimes this machine has next to the executable, and what they say about
// themselves. The second half has no implementation in this build - no Streamline header is vendored (the project
// takes MIT/CC0 code only and the SDK's own licence is not that), so nothing from it may be called - which is why a
// runtime that is present is reported as loaded with technique_reported false. up_decide then refuses DLSS and DLAA
// with a reason instead of drawing a scaled image that claims to be DLSS. Nothing here calls slInit, creates a
// Streamline object or touches a GPU: the probe runs before the device exists (docs/pc-upscaling-zh.md, "能力探测与
// 实际生效原因"), and nothing that is drawn changes.
//
// Never a vendor or driver allow-list: a list of names misses new cards and misreads updated drivers. The only facts
// recorded here are what the files and the modules themselves say, and a missing file means "not installed", never
// "this GPU cannot": only the SDK's own query may say that, and this round makes none.
//
// Where it looks: the directory the executable sits in (a portable install keeps the runtime next to the .exe, and
// nothing has to be passed in for that), then the directory named by LARECOMP_UPSCALER_DIR (a player pointing at an
// install elsewhere, and the tests). The header keeps up_probe_run's signature free of paths on purpose: the probe is
// the only thing that needs to know, and the UI may ask before any path is set up.
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../../rt.h"
#include "upscaler.h"

#ifdef _WIN32
#include <windows.h>
#else
#include <dlfcn.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

#ifdef _WIN32
#define UP_SEP "\\"
#else
#define UP_SEP "/"
#endif

// The Streamline runtime, as its own releases lay it out: the interposer is the entry point a game links against, and
// the DLSS plugin with the NGX payload is what runs the technique. sl.common.dll is what those two load in turn.
// (The names are the Windows ones everywhere: this is the Windows x64 Vulkan backend's probe, and the POSIX branch
// below exists so the file compiles on Linux and Android, where it finds nothing and reports nothing.)
enum { UP_FILE_INTERPOSER, UP_FILE_COMMON, UP_FILE_DLSS, UP_FILE_NGX, UP_FILE_COUNT };
static const char *const g_files[UP_FILE_COUNT] = {
    "sl.interposer.dll", "sl.common.dll", "sl.dlss.dll", "nvngx_dlss.dll",
};

// One lock for the whole probe, and it is coarse on purpose. up_probe_run runs on the render thread before the first
// frame while the settings page reads the entries on the UI thread; every accessor goes through this lock, so a reader
// never sees half a run's table (a mode "loaded" next to another still saying "nothing known" reads as a bug in the
// log). Runs are rare and the table is six entries, so nothing here needs to be finer.
static pthread_mutex_t g_lock = PTHREAD_MUTEX_INITIALIZER;

// What the last run found in the directory it settled on, for the one line that explains a runtime which is present
// but unusable. Guarded by g_lock, like the entries: the entries alone cannot say which file was missing.
static bool g_found[UP_FILE_COUNT];   // the file exists in that directory
static bool g_loaded[UP_FILE_COUNT];  // the module loaded (a zero-byte or truncated file does not)
static bool g_exports;                // sl.interposer.dll exports slInit and slSetVulkanInfo

// Mirrors up_decide's temporal set (upscaler_decide.c): only these read their entry, so only these are worth a line.
static bool up_needs_sdk(UpMode mode) {
    return mode == UP_FSR_TEMPORAL || mode == UP_DLSS || mode == UP_DLAA;
}

static void up_append(char *out, size_t n, const char *s) {
    size_t k = strlen(out);
    if (k >= n) return;
    snprintf(out + k, n - k, k ? ", %s" : "%s", s);
}

// A full path for one runtime file in dir. False when the two do not fit: a truncated path would look at another file.
static bool up_join(char *out, size_t n, const char *dir, const char *name) {
    int k = snprintf(out, n, "%s" UP_SEP "%s", dir, name);
    return k > 0 && (size_t)k < n;
}

// The directory the executable sits in. paths.c keeps its own copy for the resources it ships; the probe needs it
// before anything else has run, so it asks the platform directly.
static bool up_exe_dir(char *out, size_t n) {
#ifdef _WIN32
    wchar_t w[1100];
    DWORD k = GetModuleFileNameW(NULL, w, 1100);
    if (!k || k >= 1100) return false;
    wchar_t *slash = wcsrchr(w, L'\\');
    if (slash) *slash = 0;
    else return false;
    return WideCharToMultiByte(CP_UTF8, 0, w, -1, out, (int)n, NULL, NULL) > 0;
#else
    // /proc/self/exe on Linux and Android (bionic has it); elsewhere there is no answer, and the environment's
    // directory is the only place left.
    char buf[4096];
    ssize_t k = readlink("/proc/self/exe", buf, sizeof buf - 1);
    if (k <= 0) return false;
    buf[k] = 0;
    char *slash = strrchr(buf, '/');
    if (slash) *slash = 0;
    snprintf(out, n, "%s", buf);
    return true;
#endif
}

static bool up_file_exists(const char *path) {
#ifdef _WIN32
    wchar_t w[1100];
    if (MultiByteToWideChar(CP_UTF8, 0, path, -1, w, 1100) <= 0) return false;
    DWORD a = GetFileAttributesW(w);
    return a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY);
#else
    struct stat st;
    return stat(path, &st) == 0 && S_ISREG(st.st_mode);
#endif
}

static void *up_load(const char *path) {
#ifdef _WIN32
    wchar_t w[1100], full[1100];
    if (MultiByteToWideChar(CP_UTF8, 0, path, -1, w, 1100) <= 0) return NULL;
    // LOAD_WITH_ALTERED_SEARCH_PATH puts the DLL's own directory first for its dependencies (sl.dlss.dll loads
    // sl.common.dll from next to it); the flag wants an absolute path, so make one first.
    if (!GetFullPathNameW(w, 1100, full, NULL)) return NULL;
    return (void *)LoadLibraryExW(full, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
#else
    return dlopen(path, RTLD_NOW | RTLD_LOCAL);
#endif
}

// The probe only asks whether the module loads, so it lets go of it again: nothing in this round calls into it, and
// leaving another project's code mapped in the process would be a promise this build does not keep. A binding loads
// it once, for the device's lifetime.
static void up_unload(void *h) {
#ifdef _WIN32
    if (h) FreeLibrary((HMODULE)h);
#else
    if (h) dlclose(h);
#endif
}

static void *up_symbol(void *h, const char *name) {
    if (!h) return NULL;
#ifdef _WIN32
    return (void *)GetProcAddress((HMODULE)h, name);
#else
    return dlsym(h, name);
#endif
}

// One directory: does each file exist, does it load, and does the interposer export the two entry points. A file that
// exists but does not load (zero bytes, another architecture, a missing dependency) is recorded as not loaded.
static void up_probe_dir(const char *dir) {
    for (int f = 0; f < UP_FILE_COUNT; f++) {
        char path[1100];
        if (!up_join(path, sizeof path, dir, g_files[f])) continue;
        if (!up_file_exists(path)) continue;
        g_found[f] = true;
        void *h = up_load(path);
        g_loaded[f] = h != NULL;
        if (!h) continue;
        if (f == UP_FILE_INTERPOSER) {
            // Resolving an export is not calling it: no slInit, no slSetVulkanInfo, no Streamline object. The two names
            // are the documented entry points a game links against; the addresses are not kept, since nothing calls
            // them in this round.
            g_exports = up_symbol(h, "slInit") && up_symbol(h, "slSetVulkanInfo");
        }
        up_unload(h);
    }
}

// One directory's whole answer. The files are never mixed between directories: two half-installs next to each other
// would otherwise add up to a runtime that no single install provides, and the binding that followed would fail on the
// machine this said was ready. why: which facts are missing, for the log ("" when the directory has none of the files
// at all - "nothing installed" needs no explanation, the per-mode lines say it).
static bool up_probe_place(const char *dir, char *why, size_t wn) {
    memset(g_found, 0, sizeof g_found);
    memset(g_loaded, 0, sizeof g_loaded);
    g_exports = false;
    up_probe_dir(dir);
    why[0] = 0;
    // The interposer, its DLSS plugin and the NGX payload that plugin drives: all three, or the runtime a binding would
    // call is not there. (sl.common.dll is a dependency of those, not something this build loads itself.)
    if (g_loaded[UP_FILE_INTERPOSER] && g_exports && g_loaded[UP_FILE_DLSS] && g_loaded[UP_FILE_NGX]) return true;
    bool any_found = false;
    for (int f = 0; f < UP_FILE_COUNT; f++) any_found = any_found || g_found[f];
    if (!any_found) return false;
    if (!g_found[UP_FILE_INTERPOSER]) up_append(why, wn, "sl.interposer.dll is not there");
    else if (!g_loaded[UP_FILE_INTERPOSER]) up_append(why, wn, "sl.interposer.dll did not load");
    else if (!g_exports) up_append(why, wn, "slInit/slSetVulkanInfo did not resolve");
    if (!g_found[UP_FILE_DLSS]) up_append(why, wn, "sl.dlss.dll is not there");
    else if (!g_loaded[UP_FILE_DLSS]) up_append(why, wn, "sl.dlss.dll did not load");
    if (!g_found[UP_FILE_NGX]) up_append(why, wn, "nvngx_dlss.dll is not there");
    else if (!g_loaded[UP_FILE_NGX]) up_append(why, wn, "nvngx_dlss.dll did not load");
    return false;
}

void up_probe_reset(UpProbe *p) {
    if (!p) return;
    pthread_mutex_lock(&g_lock);
    memset(p, 0, sizeof *p);
    pthread_mutex_unlock(&g_lock);
}

bool up_probe_run(UpProbe *p) {
    if (!p) return false;
    char exe[1024];
    bool have_exe = up_exe_dir(exe, sizeof exe);
    const char *env_dir = getenv("LARECOMP_UPSCALER_DIR");

    // Next to the executable first (a portable install keeps the runtime there), then LARECOMP_UPSCALER_DIR (a player
    // pointing elsewhere, and the tests). The first place that has the whole runtime wins; the first place that had
    // some of the files but not a working set is the one the log explains.
    const char *places[2];
    unsigned count = 0;
    if (have_exe) places[count++] = exe;
    if (env_dir && *env_dir) places[count++] = env_dir;

    const char *from = NULL;
    char why[500] = "", bad_where[600] = "", bad_why[500] = "";
    pthread_mutex_lock(&g_lock);
    for (unsigned i = 0; i < count && !from; i++) {
        if (up_probe_place(places[i], why, sizeof why)) {
            from = places[i];
        } else if (why[0] && !bad_why[0]) {
            snprintf(bad_why, sizeof bad_why, "%s", why);
            snprintf(bad_where, sizeof bad_where, "%s", places[i]);
        }
    }
    bool streamline = from != NULL;
    memset(p, 0, sizeof *p);
    for (unsigned m = 0; m < (unsigned)UPMODE_COUNT; m++)
        if (m == UP_DLSS || m == UP_DLAA) p->mode[m].sdk_loaded = streamline;
    // A loaded runtime reports no technique here: this build has no binding, so it never called slInit and never asked
    // the SDK about this GPU or the technique. Both facts stay false, which is the honest answer and what makes
    // up_decide refuse the mode. Native, bilinear and FSR 1 need no SDK: their entries stay "nothing known" and
    // up_decide never reads them.
    p->ran = true;

    bool any = false;
    for (unsigned m = 0; m < (unsigned)UPMODE_COUNT; m++) {
        const UpSdkState *s = &p->mode[m];
        if (up_needs_sdk((UpMode)m) && s->sdk_loaded && s->gpu_supported && s->technique_reported) any = true;
    }
    pthread_mutex_unlock(&g_lock);

    // The one line about the runtime as a whole, kept out of up_probe_log so that stays one line per mode. A runtime
    // that is absent says nothing here: the per-mode lines already say "no sdk". Outside the lock, so a blocked stderr
    // write cannot hold up a reader of the table.
    if (streamline)
        LOG("[upscaler] Streamline runtime loaded from %s; this build has no binding, so the technique and the GPU are "
            "not queried and DLSS/DLAA are refused\n", from);
    else if (bad_why[0])
        LOG("[upscaler] Streamline runtime in %s is not usable: %s\n", bad_where, bad_why);
    return any;
}

UpSdkState up_probe_state(const UpProbe *p, UpMode mode) {
    UpSdkState none;
    memset(&none, 0, sizeof none);
    if (!p || (unsigned)mode >= (unsigned)UPMODE_COUNT) return none;
    pthread_mutex_lock(&g_lock);
    none = p->mode[mode];
    pthread_mutex_unlock(&g_lock);
    return none;
}

// A backend records a failure of its own here (a failed evaluate included), so the next decision says sdk-failed
// instead of running the mode again. An out-of-range mode is a caller bug and changes nothing.
void up_probe_set(UpProbe *p, UpMode mode, UpSdkState state) {
    if (!p || (unsigned)mode >= (unsigned)UPMODE_COUNT) return;
    pthread_mutex_lock(&g_lock);
    p->mode[mode] = state;
    pthread_mutex_unlock(&g_lock);
}

// One line per mode, at start and after a failed call: without it "DLSS is on but the image is unchanged" has no
// answer in the log. The three modes that need no SDK say so, because their entry says nothing and that is correct.
void up_probe_log(const UpProbe *p) {
    if (!p) return;
    // (a copy under the lock, the printing outside it: a blocked stderr write must not hold up a reader of the table)
    UpSdkState snapshot[UPMODE_COUNT];
    pthread_mutex_lock(&g_lock);
    memcpy(snapshot, p->mode, sizeof snapshot);
    pthread_mutex_unlock(&g_lock);
    for (unsigned m = 0; m < (unsigned)UPMODE_COUNT; m++) {
        if (!up_needs_sdk((UpMode)m)) {
            LOG("[upscaler] %s: needs no sdk\n", up_mode_name((UpMode)m));
            continue;
        }
        const UpSdkState *s = &snapshot[m];
        LOG("[upscaler] %s: %s, gpu %s, technique %s\n", up_mode_name((UpMode)m),
            !s->sdk_loaded ? "no sdk" : s->sdk_failed ? "sdk failed" : "sdk loaded",
            s->gpu_supported ? "supported" : "not supported", s->technique_reported ? "reported" : "not reported");
    }
}
