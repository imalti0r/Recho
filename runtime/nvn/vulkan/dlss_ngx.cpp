// NVIDIA DLSS Super Resolution for the Vulkan backend (dlss_ngx.h is the ABI the renderer calls).
//
// Two builds of this file, chosen at compile time:
//
//   EOW_DLSS_NGX=1 with the official NGX SDK headers on the include path (Makefile: DLSS_NGX=<sdk dir>): the real
//   binding, written against NVIDIA's own declarations - NVSDK_NGX_VULKAN_Init_with_ProjectID,
//   GetCapabilityParameters, GetFeatureRequirements, GetScratchBufferSize, CreateFeature1, EvaluateFeature,
//   ReleaseFeature, Shutdown1, and the NVSDK_NGX_Resource_VK / NVSDK_NGX_Parameter types, so a header change is a
//   compile error here rather than a wrong call at run time.
//
//   otherwise: the fallback. It answers false and says "not built". That is every platform but Windows, and Windows
//   unless the SDK is pointed at: docs/pc-upscaling-zh.md requires that an absent SDK is never a build or run
//   failure, and that no NVIDIA file is ever vendored.
//
// Where the modules come from at run time: next to the executable, then the directory LARECOMP_UPSCALER_DIR names -
// the same two places upscale_probe.c checks, so the log and the binding agree. The driver's own install is left to
// the SDK's loader. Both of those directories go into the init path list as well (device_start): NGX searches that
// list for the feature module itself, and a module it cannot find there leaves SuperSampling.Available at 0 even
// though this binding loaded it.
//
// ---- ABI note (read before changing the parameter writes)
// NVSDK_NGX_Parameter is an MSVC C++ interface: a vtable of overloaded Set/Get. This port is built by MSYS2's clang
// (windows-gnu target), whose C++ ABI is Itanium's, and NVIDIA ships no MinGW import library; the SDK's static
// library is MSVC-built and pulls in the MSVC C++ runtime, so MSYS2's lld cannot link it either. The vtable is also
// the one place where "both ABIs order the slots by declaration" is false: MSVC orders a class's virtual functions
// by overloaded-name group and then by descending parameter size, Itanium by declaration. For NVSDK_NGX_Parameter
// that is
//
//   slot   Itanium (MinGW)            MSVC (the runtime)
//   0      Set(const char*, ull)      Set(const char*, void*)
//   1      Set(const char*, float)    Set(const char*, ID3D12Resource*)
//   2      Set(const char*, double)   Set(const char*, ID3D11Resource*)
//   3      Set(const char*, uint)     Set(const char*, int)
//   4      Set(const char*, int)      Set(const char*, uint)
//   5      Set(const char*, D3D11*)   Set(const char*, double)
//   6      Set(const char*, D3D12*)   Set(const char*, float)
//   7      Set(const char*, void*)    Set(const char*, ull)
//
// (measured with clang's -fdump-vtable-layouts on the SDK's own nvsdk_ngx_params.h, both targets). A MinGW-ABI call
// therefore handed the resource pointers to Set(ull) - the runtime stored a number where it wanted a NVSDK_NGX_
// Resource_VK* - and EvaluateFeature answered 0xbad00005, "could not find Color parameter". Reading a parameter back
// landed on the neighbouring overload and happened to work, which is why init, the capability query, GetScratchBuffer
// Size and CreateFeature1 all looked fine.
//
// So no vtable call may be made from this translation unit. The parameter interface is touched only by the MS ABI
// bridge at the top of this file: the same source, compiled a second time by the Makefile for
// x86_64-pc-windows-msvc (EOW_DLSS_NGX_MSABI), where the SDK's declarations produce the runtime's own slot order.
// The bridge exports plain C functions, so the two objects link into one executable and the x64 calling convention
// carries the arguments unchanged. Everything else here - loading, extents, jitter, reset, history, lifetime, the
// fallback status and its log line - is ABI-independent and stays in the MinGW build.
#if defined(EOW_DLSS_NGX_MSABI)
// The MS ABI bridge. Compiled for x86_64-pc-windows-msvc, where neither the runtime's headers (rt.h) nor the Windows
// SDK is available: this half includes the SDK's parameter header and nothing else, so it does not see dlss_ngx.h
// (which pulls in Vulkan) or windows.h at all.
#include <nvsdk_ngx_params.h>

// clang's MSVC target emits a reference to the CRT's float-init marker for any floating-point use. MinGW's CRT has
// no such symbol (the module is linked by lld against its own runtime), so the bridge provides it.
extern "C" {
int _fltused = 1;
}

// One entry point per overload the binding writes or reads, and the overload is named here rather than chosen by a
// slot number, so a future SDK header change is a compile error in this file instead of a wrong call at run time.
extern "C" {
void eow_ngx_set_void(void *p, const char *name, void *v) {
    if (p) ((NVSDK_NGX_Parameter *)p)->Set(name, v);
}
void eow_ngx_set_uint(void *p, const char *name, unsigned v) {
    if (p) ((NVSDK_NGX_Parameter *)p)->Set(name, v);
}
void eow_ngx_set_int(void *p, const char *name, int v) {
    if (p) ((NVSDK_NGX_Parameter *)p)->Set(name, v);
}
void eow_ngx_set_float(void *p, const char *name, float v) {
    if (p) ((NVSDK_NGX_Parameter *)p)->Set(name, v);
}
int eow_ngx_get_int(void *p, const char *name, int *out) {
    return p ? (int)((NVSDK_NGX_Parameter *)p)->Get(name, out) : (int)NVSDK_NGX_Result_Fail;
}
}

#else  // !EOW_DLSS_NGX_MSABI

#include "dlss_ngx.h"

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#ifdef _WIN32
#include <windows.h>
#endif

// The runtime's log (runtime/rt.h): one "[dlss] ..." line per state change, never per frame.
#include "../../rt.h"

#if defined(EOW_DLSS_NGX) && EOW_DLSS_NGX
#define EOW_DLSS_BUILT 1
#else
#define EOW_DLSS_BUILT 0
#endif

#if EOW_DLSS_BUILT
// The official SDK headers as NVIDIA ships them (github.com/NVIDIA/DLSS, include/). Only the Vulkan half is used.
#include <nvsdk_ngx.h>
#include <nvsdk_ngx_vk.h>
#include <nvsdk_ngx_helpers_vk.h>

// The MS ABI bridge (EOW_DLSS_NGX_MSABI, above, in this same source). Every parameter write and read goes through it:
// see the ABI note at the top for why a call from this file would land on the wrong overload.
extern "C" {
void eow_ngx_set_void(void *p, const char *name, void *v);
void eow_ngx_set_uint(void *p, const char *name, unsigned v);
void eow_ngx_set_int(void *p, const char *name, int v);
void eow_ngx_set_float(void *p, const char *name, float v);
int eow_ngx_get_int(void *p, const char *name, int *out);
}
#endif

// ---- status
// One line, written by whichever path ran last. Fixed storage: the menu and the log both read it, and neither may
// allocate (the log line is printed from the render thread).
static char g_status[192] = "not built";
// The last status printed, so the log gets a line when the state changes and not once per frame.
static char g_logged[192] = "";

static void status_set(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void status_set(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(g_status, sizeof g_status, fmt, ap);
    va_end(ap);
    // One line per change: the reason "DLSS is on but the image is unchanged" has to be in the log, and a per-frame
    // line would drown it (the same rule exec.c's up_decide_present follows).
    if (strcmp(g_status, g_logged) != 0) {
        snprintf(g_logged, sizeof g_logged, "%s", g_status);
        LOG("[dlss] %s\n", g_status);
    }
}

const char *eow_dlss_status(void) { return g_status; }

#if !EOW_DLSS_BUILT
// ---- fallback (every platform but Windows, and Windows built without DLSS_NGX)
// Nothing is loaded and nothing is called: the probe's "no sdk" answer stays honest, and up_decide refuses DLSS/DLAA
// with sdk-missing rather than drawing a scaled image that claims to be DLSS.
bool eow_dlss_evaluate(const EowDlssFrame *f) {
    (void)f;
    status_set("not built");
    return false;
}

void eow_dlss_shutdown(void) { status_set("not built"); }

#else  // EOW_DLSS_BUILT
// ================================================================== the real binding
//
// One device, one feature, one parameter map. DLSS SR is created for the extents it runs at and recreated when they
// or the formats change (a resize, a dynamic-resolution step), which is also when the history has to start over.
//
// The sequence is the SDK's own (nvsdk_ngx_vk.h, "HOW TO USE"), in this order:
//   Init_with_ProjectID -> GetCapabilityParameters -> GetFeatureRequirements -> Set(width/height/out/quality/flags)
//   -> GetScratchBufferSize (0 for DLSS SR) -> CreateFeature1 -> EvaluateFeature per frame -> ReleaseFeature
//   -> Shutdown1.

// A project id has to be GUID-like; the engine is CUSTOM because this port is not Unreal, Unity or Omniverse. It is
// fixed rather than random per run: a stable id is what makes the driver's per-application settings (and NVIDIA's
// overrides) land on this port instead of on a new unknown application every launch. It is this port's own id,
// never a game's application id, which would be someone else's identity.
static const char kProjectId[] = "6f2a1d4c-8b3e-4c57-9a01-2e5f7b9c4d18";
static const char kEngineVersion[] = "0.1.0";

// Module names as NVIDIA ships them: the NGX core is the driver's (_nvngx.dll since driver 471.11, nvngx.dll before
// that), the DLSS snippet is the module that carries the technique.
static const wchar_t *const kCoreNames[] = {L"_nvngx.dll", L"nvngx.dll"};
static const wchar_t *const kSnippetNames[] = {L"nvngx_dlss.dll"};

// The SDK's entry points, resolved once. Every one is required: a partial binding would fail mid-frame instead of at
// start, and "DLSS is on but the image is unchanged" would have no answer in the log.
// The init entry point, in the SDK wrapper's shape (the core's Init_ProjectID is cast to it and flagged with
// core_init, since the two differ only by the two proc-addr pointers).
typedef NVSDK_NGX_Result (*NgxInitFn)(const char *, NVSDK_NGX_EngineType, const char *, const wchar_t *, VkInstance,
                                      VkPhysicalDevice, VkDevice, PFN_vkGetInstanceProcAddr, PFN_vkGetDeviceProcAddr,
                                      const NVSDK_NGX_FeatureCommonInfo *, NVSDK_NGX_Version);

typedef struct NgxApi {
    HMODULE core, snippet;
    NgxInitFn init_project_id;
    NVSDK_NGX_Result (*get_capability_parameters)(NVSDK_NGX_Parameter **out);
    NVSDK_NGX_Result (*get_feature_requirements)(const VkInstance instance, const VkPhysicalDevice physical,
                                                 const NVSDK_NGX_FeatureDiscoveryInfo *info,
                                                 NVSDK_NGX_FeatureRequirement *out);
    NVSDK_NGX_Result (*get_scratch_size)(NVSDK_NGX_Feature feature, const NVSDK_NGX_Parameter *params, size_t *out);
    NVSDK_NGX_Result (*create_feature1)(VkDevice device, VkCommandBuffer cmd, NVSDK_NGX_Feature feature,
                                        const NVSDK_NGX_Parameter *params, NVSDK_NGX_Handle **out);
    NVSDK_NGX_Result (*evaluate)(VkCommandBuffer cmd, const NVSDK_NGX_Handle *handle, const NVSDK_NGX_Parameter *params,
                                 PFN_NVSDK_NGX_ProgressCallback_C callback);
    NVSDK_NGX_Result (*release_feature)(NVSDK_NGX_Handle *handle);
    NVSDK_NGX_Result (*destroy_parameters)(NVSDK_NGX_Parameter *params);
    NVSDK_NGX_Result (*shutdown1)(VkDevice device);
    NVSDK_NGX_Result (*shutdown_all)(void);  // deprecated NVSDK_NGX_VULKAN_Shutdown: the only teardown 621.40 survives
    bool core_init;  // init_project_id holds the driver core's Init_ProjectID (no proc-addr pointers)
    bool loaded;
} NgxApi;

static NgxApi g_api;

// What the binding has open. A feature belongs to one device and one set of extents; `device` is kept so a second
// device (an in-place reset) is detected instead of reused.
typedef struct NgxState {
    VkInstance instance;
    VkPhysicalDevice physical;
    VkDevice device;
    NVSDK_NGX_Parameter *caps;    // capability map: what the SDK says about this GPU and the technique
    NVSDK_NGX_Parameter *params;  // this feature's map: extents, flags, and each frame's resources
    NVSDK_NGX_Handle *feature;
    // The resource structs the parameter map holds pointers to. They must outlive the map's entry, not the call that
    // wrote it: Set(void*) stores the pointer, and the SDK dereferences it again in ReleaseFeature and Shutdown1 -
    // stack temporaries here read freed memory inside _nvngx.dll (0xC0000005 at process exit, measured on 621.40).
    NVSDK_NGX_Resource_VK color, depth, motion, output;
    // The session's own state: the init path list and the discovery info NGX keeps reading after device_start
    // returns (CreateFeature1 reads the paths). Same reason as the resources above - it must not be on a stack.
    wchar_t data_dir[MAX_PATH];
    // The second path entry (LARECOMP_UPSCALER_DIR) lives here for the same reason: NGX keeps the pointers.
    wchar_t env_dir[MAX_PATH];
    const wchar_t *path_list[2];
    NVSDK_NGX_FeatureCommonInfo feature_info;
    uint32_t width, height, out_width, out_height;
    VkFormat color_format, depth_format, motion_format, output_format;
    int quality;     // the DLSSQ_* the feature was created for (a change recreates it)
    uint64_t last_frame;
    bool started;    // init succeeded on this device
} NgxState;

static NgxState g_ngx;

// ---- parameter writes
// Through the MS ABI bridge (EOW_DLSS_NGX_MSABI, above). The overload is chosen inside that translation unit, where
// the SDK's own declarations put it on the slot the runtime uses; nothing here may call the interface directly.
static void pset_void(NVSDK_NGX_Parameter *p, const char *name, void *v) { eow_ngx_set_void(p, name, v); }
static void pset_uint(NVSDK_NGX_Parameter *p, const char *name, unsigned v) { eow_ngx_set_uint(p, name, v); }
static void pset_int(NVSDK_NGX_Parameter *p, const char *name, int v) { eow_ngx_set_int(p, name, v); }
static void pset_float(NVSDK_NGX_Parameter *p, const char *name, float v) { eow_ngx_set_float(p, name, v); }

// ---- loading
// Loads one module by bare name from the directory the executable sits in, then from LARECOMP_UPSCALER_DIR. A bare
// LoadLibraryW would search PATH, which is how a stray copy from another install gets picked up.
static HMODULE load_beside(const wchar_t *name) {
    wchar_t dir[MAX_PATH];
    DWORD n = GetModuleFileNameW(NULL, dir, MAX_PATH);
    if (n && n < MAX_PATH) {
        wchar_t *slash = wcsrchr(dir, L'\\');
        if (slash) {
            *slash = 0;
            wchar_t path[MAX_PATH];
            if (swprintf(path, MAX_PATH, L"%s\\%s", dir, name) > 0) {
                HMODULE m = LoadLibraryExW(path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
                if (m) return m;
            }
        }
    }
    const char *env = getenv("LARECOMP_UPSCALER_DIR");
    if (env && *env) {
        wchar_t wide[MAX_PATH];
        if (MultiByteToWideChar(CP_UTF8, 0, env, -1, wide, MAX_PATH) > 0) {
            wchar_t path[MAX_PATH];
            if (swprintf(path, MAX_PATH, L"%s\\%s", wide, name) > 0) {
                HMODULE m = LoadLibraryExW(path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
                if (m) return m;
            }
        }
    }
    return NULL;
}

// The directory NGX may write its logs and shader cache to: next to the executable (a portable install keeps its
// files there). A path the process cannot write is a failed init the SDK reports, not something to guess around.
static void app_data_path(wchar_t *out, size_t count) {
    DWORD n = GetModuleFileNameW(NULL, out, (DWORD)count);
    if (!n || n >= count) {
        wcscpy(out, L".");
        return;
    }
    wchar_t *slash = wcsrchr(out, L'\\');
    if (slash) *slash = 0;
    else wcscpy(out, L".");
}

static void *sym(HMODULE m, const char *name) { return m ? (void *)GetProcAddress(m, name) : NULL; }

// The directory LARECOMP_UPSCALER_DIR names, as a full path, when it is one and it exists. False otherwise, and the
// caller then leaves it out of the path list rather than handing NGX a relative or missing directory: a path list is
// searched by NGX itself, and a bad entry there is what makes the capability query answer 0.
static bool env_dir_path(wchar_t *out, size_t count) {
    const char *env = getenv("LARECOMP_UPSCALER_DIR");
    if (!env || !*env) return false;
    wchar_t wide[MAX_PATH];
    if (MultiByteToWideChar(CP_UTF8, 0, env, -1, wide, MAX_PATH) <= 0) return false;
    DWORD n = GetFullPathNameW(wide, (DWORD)count, out, NULL);
    if (!n || n >= count) return false;
    DWORD a = GetFileAttributesW(out);
    return a != INVALID_FILE_ATTRIBUTES && (a & FILE_ATTRIBUTE_DIRECTORY);
}

// Is a module file there, in the executable's directory or in LARECOMP_UPSCALER_DIR? (A file check, not a load: the
// core loads the snippet itself, and loading it here as well would run the snippet's bootstrap twice.)
static bool file_beside(const wchar_t *name) {
    wchar_t dir[MAX_PATH];
    DWORD n = GetModuleFileNameW(NULL, dir, MAX_PATH);
    if (n && n < MAX_PATH) {
        wchar_t *slash = wcsrchr(dir, L'\\');
        if (slash) {
            *slash = 0;
            wchar_t path[MAX_PATH];
            if (swprintf(path, MAX_PATH, L"%s\\%s", dir, name) > 0) {
                DWORD a = GetFileAttributesW(path);
                if (a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY)) return true;
            }
        }
    }
    const char *env = getenv("LARECOMP_UPSCALER_DIR");
    if (env && *env) {
        wchar_t wide[MAX_PATH];
        if (MultiByteToWideChar(CP_UTF8, 0, env, -1, wide, MAX_PATH) > 0) {
            wchar_t path[MAX_PATH];
            if (swprintf(path, MAX_PATH, L"%s\\%s", wide, name) > 0) {
                DWORD a = GetFileAttributesW(path);
                if (a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY)) return true;
            }
        }
    }
    return false;
}

// The NGX core's install directory, as the driver's installer records it. This is the same lookup NVIDIA's own
// loader (nvsdk_ngx_loader.h, NGXLoadCoreLibrary) does: the DCH location first, then the legacy one Proton uses.
// Returns false when neither key exists, which is a machine without an NVIDIA driver.
static bool core_dir(wchar_t *out, size_t count) {
    static const wchar_t *const keys[] = {
        L"SOFTWARE\\NVIDIA Corporation\\Global\\NGXCore",
        L"System\\CurrentControlSet\\Services\\nvlddmkm\\Parameters\\NGXCore",
    };
    static const wchar_t *const values[] = {L"FullPath", L"NGXPath"};
    for (size_t k = 0; k < sizeof keys / sizeof keys[0]; k++) {
        DWORD bytes = (DWORD)(count * sizeof(wchar_t));
        if (RegGetValueW(HKEY_LOCAL_MACHINE, keys[k], values[k], RRF_RT_REG_SZ, NULL, out, &bytes) == ERROR_SUCCESS &&
            out[0])
            return true;
    }
    return false;
}

// Loads the NGX core: next to the executable, then LARECOMP_UPSCALER_DIR, then the driver's own install. The core is
// what holds the capability query and the parameter maps; the snippet is the technique. A core the snippet already
// loaded is found by its module handle instead of a second LoadLibrary.
static HMODULE load_core(void) {
    HMODULE m = GetModuleHandleW(L"_nvngx.dll");
    if (m) return m;
    m = GetModuleHandleW(L"nvngx.dll");
    if (m) return m;
    for (size_t i = 0; i < sizeof kCoreNames / sizeof kCoreNames[0] && !m; i++) m = load_beside(kCoreNames[i]);
    if (m) return m;
    wchar_t dir[MAX_PATH];
    if (core_dir(dir, MAX_PATH)) {
        for (size_t i = 0; i < sizeof kCoreNames / sizeof kCoreNames[0] && !m; i++) {
            wchar_t path[MAX_PATH];
            if (swprintf(path, MAX_PATH, L"%s\\%s", dir, kCoreNames[i]) > 0)
                m = LoadLibraryExW(path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
        }
    }
    return m;
}

// Resolves the whole binding once. False leaves g_api.loaded false and the status naming what was missing.
static bool api_load(void) {
    if (g_api.loaded) return true;
    memset(&g_api, 0, sizeof g_api);

    // The core is the module that holds every entry point this binding calls (init, capability query, create,
    // evaluate, release, shutdown), and it loads the DLSS snippet itself from the application data directory when a
    // feature is created. Loading the snippet here as well is unnecessary, and calling its bootstrap directly faults,
    // so it is only checked for: its absence is what the caller has to be told about, because the core would then
    // fail at CreateFeature1 with a generic error instead of a reason.
    g_api.core = load_core();
    if (!g_api.core) {
        status_set("no runtime: the NGX core (_nvngx.dll) was not found");
        return false;
    }
    bool snippet_there = false;
    for (size_t i = 0; i < sizeof kSnippetNames / sizeof kSnippetNames[0] && !snippet_there; i++)
        snippet_there = file_beside(kSnippetNames[i]);
    if (!snippet_there) {
        status_set("no runtime: nvngx_dlss.dll is not next to the executable or in LARECOMP_UPSCALER_DIR");
        return false;
    }

    // Every entry point is required. The snippet forwards to the core and exports the same names; either module
    // answering is enough.
    HMODULE mods[2] = {g_api.snippet, g_api.core};
    struct {
        void **slot;
        const char *name;
    } wants[] = {
        {(void **)&g_api.get_capability_parameters, "NVSDK_NGX_VULKAN_GetCapabilityParameters"},
        {(void **)&g_api.get_scratch_size, "NVSDK_NGX_VULKAN_GetScratchBufferSize"},
        {(void **)&g_api.create_feature1, "NVSDK_NGX_VULKAN_CreateFeature1"},
        {(void **)&g_api.evaluate, "NVSDK_NGX_VULKAN_EvaluateFeature"},
        {(void **)&g_api.release_feature, "NVSDK_NGX_VULKAN_ReleaseFeature"},
        {(void **)&g_api.destroy_parameters, "NVSDK_NGX_VULKAN_DestroyParameters"},
        {(void **)&g_api.shutdown1, "NVSDK_NGX_VULKAN_Shutdown1"},
    };
    for (size_t w = 0; w < sizeof wants / sizeof wants[0]; w++) {
        for (size_t m = 0; m < 2 && !*wants[w].slot; m++) *wants[w].slot = sym(mods[m], wants[w].name);
        if (!*wants[w].slot) {
            status_set("no runtime: %s is not exported by the NGX modules", wants[w].name);
            return false;
        }
    }
    // The deprecated no-argument Shutdown. Optional: it is the entry point this driver's core survives (see
    // sdk_shutdown), and a module that does not export it leaves the session to the process's own exit.
    for (size_t m = 0; m < 2 && !g_api.shutdown_all; m++)
        g_api.shutdown_all = (NVSDK_NGX_Result (*)(void))(void *)sym(mods[m], "NVSDK_NGX_VULKAN_Shutdown");

    // The per-feature requirements query. Its argument list has changed between SDK revisions; this build uses the    // current form (instance, physical device), which this machine answers successfully. It is not required for the
    // binding to work - the capability map's answer and CreateFeature1 are the checks that matter - so a module that
    // does not export it leaves it NULL and the code below simply skips the sharper reason.
    for (size_t m = 0; m < 2 && !g_api.get_feature_requirements; m++)
        g_api.get_feature_requirements = (NVSDK_NGX_Result (*)(const VkInstance, const VkPhysicalDevice,
                                                              const NVSDK_NGX_FeatureDiscoveryInfo *,
                                                              NVSDK_NGX_FeatureRequirement *))(void *)sym(
            mods[m], "NVSDK_NGX_VULKAN_GetFeatureRequirements");

    // Init: the driver core's Init_ProjectID first (its own signature, verified on this machine), then the SDK
    // wrapper's Init_with_ProjectID where a module exports it. The snippet's own Init entry point is deliberately not
    // used: it is the feature library's bootstrap, meant to be called by the SDK wrapper, and called directly here it
    // faults inside the snippet.
    g_api.init_project_id = (NgxInitFn)(void *)sym(g_api.core, "NVSDK_NGX_VULKAN_Init_ProjectID");
    g_api.core_init = g_api.init_project_id != NULL;
    for (size_t m = 0; m < 2 && !g_api.init_project_id; m++)
        g_api.init_project_id = (NgxInitFn)(void *)sym(mods[m], "NVSDK_NGX_VULKAN_Init_with_ProjectID");
    if (!g_api.init_project_id) {
        status_set("no runtime: neither Init_ProjectID nor Init_with_ProjectID is exported");
        return false;
    }
    g_api.loaded = true;
    return true;
}

// ---- lifetime
// Releasing a feature. Called on a real teardown and on a create that must be replaced (a resize). It is always
// released, including after an evaluate that failed: with the parameter writes on the right ABI, ReleaseFeature on a
// feature this SDK created returns Success (measured on RTX 5080, driver 621.40), and skipping it is what used to
// leave the SDK's worker threads alive past vkDestroyDevice and crash the process at exit.
static void feature_release(void) {
    if (!g_ngx.feature) return;
    if (g_api.release_feature) g_api.release_feature(g_ngx.feature);
    g_ngx.feature = NULL;
}

// Ends the SDK's session. Called on a real teardown, and before a device that is going away is destroyed: the core
// keeps worker threads and per-device state, so a session left open faults (0xC0000005) when the process exits.
//
// This driver's core (621.40) faults inside NVSDK_NGX_VULKAN_Shutdown1 for a session opened through the core's own
// Init_ProjectID - at _nvngx.dll+0x46694, even for an init with no feature and no parameter map, and also for
// Shutdown1(NULL), so it is NVIDIA's module and not a call this binding gets wrong. The deprecated no-argument
// NVSDK_NGX_VULKAN_Shutdown is the entry point that survives that session: it answers Success and the exit stays
// clean (both measured on this machine). It shuts down every session, which is right here - this binding opens one,
// for the one device the renderer has. Shutdown1 is still preferred when the session came from the SDK wrapper's
// Init_with_ProjectID, where it has no such fault.
static void sdk_shutdown(VkDevice device) {
    if (!g_ngx.started) return;
    g_ngx.started = false;  // (once)
    if (g_api.core_init) {
        if (g_api.shutdown_all) g_api.shutdown_all();
        return;
    }
    if (g_api.shutdown1 && device) g_api.shutdown1(device);
}

void eow_dlss_shutdown(void) {
    // The feature first, then the SDK session, then the parameter maps. All of it wants the device alive but idle,
    // which is the caller's half of the contract (device.c: after its idle wait, before vkDestroyDevice).
    feature_release();
    // The session goes before the maps: Shutdown1 still walks the per-device parameter state, and a map destroyed
    // under it faults inside _nvngx.dll (0xC0000005, measured on 621.40).
    sdk_shutdown(g_ngx.device);
    // Both maps were handed out by GetCapabilityParameters, so both are the application's to destroy
    // (nvsdk_ngx_vk.h: "must NOT be freed using the free/delete operator" - DestroyParameters is the one way). A map
    // left alive faults inside _nvngx.dll when the device goes away.
    if (g_api.destroy_parameters) {
        if (g_ngx.params) g_api.destroy_parameters(g_ngx.params);
        if (g_ngx.caps) g_api.destroy_parameters(g_ngx.caps);
    }
    g_ngx.params = NULL;
    g_ngx.caps = NULL;
    g_ngx.started = false;
    g_ngx.device = VK_NULL_HANDLE;
    g_ngx.physical = VK_NULL_HANDLE;
    g_ngx.instance = VK_NULL_HANDLE;
    g_ngx.width = g_ngx.height = g_ngx.out_width = g_ngx.out_height = 0;
    // The status is left alone: a failure that made the caller shut down ("failed: ...") is the reason worth keeping,
    // and overwriting it with "shut down" would erase it from the log and the menu.
}

// Starts the SDK on one device. The capability map is created here too: the technique's support is a property of
// the device, not of a frame.
static bool device_start(const EowDlssFrame *f) {
    if (g_ngx.started && g_ngx.device == f->device) return true;
    // Another device (an in-place reset): what the old one held went with it.
    eow_dlss_shutdown();
    if (!api_load()) return false;

    // The path list and its strings live in the binding's own storage, not on this stack: NGX keeps the
    // NVSDK_NGX_FeatureCommonInfo pointer for the life of the session and reads the paths again in CreateFeature1,
    // so a stack array here is a use-after-return inside _nvngx.dll (0xC0000005 at +0xe341, measured on 621.40).
    //
    // The application data directory stays the executable's own: it is what NGX writes its logs and shader cache to,
    // and it must not follow LARECOMP_UPSCALER_DIR (a read-only or driver-owned directory there fails the init).
    // LARECOMP_UPSCALER_DIR is added as a second *search* path, which is what NGX uses to find the feature module:
    // with only the executable's directory listed, a module that lives in that env directory was loaded by this
    // binding but not found by the SDK, and the capability query answered SuperSampling.Available = 0.
    app_data_path(g_ngx.data_dir, MAX_PATH);
    unsigned paths = 1;
    g_ngx.path_list[0] = g_ngx.data_dir;
    if (env_dir_path(g_ngx.env_dir, MAX_PATH) && _wcsicmp(g_ngx.env_dir, g_ngx.data_dir) != 0)
        g_ngx.path_list[paths++] = g_ngx.env_dir;
    memset(&g_ngx.feature_info, 0, sizeof g_ngx.feature_info);
    g_ngx.feature_info.PathListInfo.Path = g_ngx.path_list;
    g_ngx.feature_info.PathListInfo.Length = paths;
    NVSDK_NGX_FeatureCommonInfo &info = g_ngx.feature_info;

    NVSDK_NGX_Result r;
    if (g_api.core_init) {
        typedef NVSDK_NGX_Result (*CoreInit)(const char *, NVSDK_NGX_EngineType, const char *, const wchar_t *,
                                            VkInstance, VkPhysicalDevice, VkDevice, NVSDK_NGX_Version,
                                            const NVSDK_NGX_FeatureCommonInfo *);
        r = ((CoreInit)g_api.init_project_id)(kProjectId, NVSDK_NGX_ENGINE_TYPE_CUSTOM, kEngineVersion,
                                              g_ngx.data_dir, f->instance, f->physical, f->device,
                                              NVSDK_NGX_Version_API, &info);
    } else {
        r = g_api.init_project_id(kProjectId, NVSDK_NGX_ENGINE_TYPE_CUSTOM, kEngineVersion, g_ngx.data_dir,
                                  f->instance, f->physical, f->device, vkGetInstanceProcAddr, vkGetDeviceProcAddr,
                                  &info, NVSDK_NGX_Version_API);
    }
    if (r != NVSDK_NGX_Result_Success) {
        status_set("failed: init 0x%x", (unsigned)r);
        return false;
    }
    g_ngx.instance = f->instance;
    g_ngx.physical = f->physical;
    g_ngx.device = f->device;
    g_ngx.started = true;

    r = g_api.get_capability_parameters(&g_ngx.caps);
    if (r != NVSDK_NGX_Result_Success || !g_ngx.caps) {
        status_set("failed: GetCapabilityParameters 0x%x", (unsigned)r);
        eow_dlss_shutdown();
        return false;
    }
    // The capability map's own verdict on the technique. A map that will not answer is not treated as "no": feature
    // creation below is the authoritative check, and refusing on a missing answer would hide a working GPU.
    int available = 0;
    if (eow_ngx_get_int(g_ngx.caps, NVSDK_NGX_Parameter_SuperSampling_Available, &available) ==
            NVSDK_NGX_Result_Success &&
        !available) {
        status_set("unsupported: SuperSampling.Available is 0");
        eow_dlss_shutdown();
        return false;
    }

    // Does this GPU and driver run DLSS SR? The SDK's own answer, never a card list: a new card is covered the day
    // its driver is, and a driver that drops the technique is refused the same day. The capability map is asked first
    // (a stable interface); the requirements query sharpens the reason where this build can call it safely.
    if (g_api.get_feature_requirements) {
        NVSDK_NGX_FeatureRequirement req;
        memset(&req, 0, sizeof req);
        NVSDK_NGX_FeatureDiscoveryInfo discovery;
        memset(&discovery, 0, sizeof discovery);
        discovery.SDKVersion = NVSDK_NGX_Version_API;
        discovery.FeatureID = NVSDK_NGX_Feature_SuperSampling;
        discovery.Identifier.IdentifierType = NVSDK_NGX_Application_Identifier_Type_Project_Id;
        discovery.Identifier.v.ProjectDesc.ProjectId = kProjectId;
        discovery.Identifier.v.ProjectDesc.EngineType = NVSDK_NGX_ENGINE_TYPE_CUSTOM;
        discovery.Identifier.v.ProjectDesc.EngineVersion = kEngineVersion;
        discovery.ApplicationDataPath = g_ngx.data_dir;
        discovery.FeatureInfo = &info;
        r = g_api.get_feature_requirements(f->instance, f->physical, &discovery, &req);
        if (r == NVSDK_NGX_Result_Success && req.FeatureSupported != NVSDK_NGX_FeatureSupportResult_Supported) {
            // DriverVersionUnsupported, AdapterUnsupported, OSVersionBelowMinimumSupported, CheckNotPresent: all "this
            // machine cannot", and the number says which.
            status_set("unsupported: FeatureSupported %d", (int)req.FeatureSupported);
            eow_dlss_shutdown();
            return false;
        }
    }
    return true;
}

// Creates the feature for one set of extents. Called on the first frame and whenever the extents or formats change.
static bool feature_create(const EowDlssFrame *f) {
    feature_release();
    if (!g_ngx.params) {
        // A map of this feature's own: the capability map is the SDK's, and writing resources into it would mix
        // "what this GPU can do" with "what this frame has".
        NVSDK_NGX_Result r = g_api.get_capability_parameters(&g_ngx.params);
        if (r != NVSDK_NGX_Result_Success || !g_ngx.params) {
            status_set("failed: parameter map 0x%x", (unsigned)r);
            return false;
        }
    }
    NVSDK_NGX_Parameter *p = g_ngx.params;

    // The quality value: the player's choice when the Video tab's DLSS row names one (DLSSQ_*), else the ratio the
    // caller's extents imply - the render size is whatever the scene was drawn at, so the SDK is told the ratio it is
    // handed rather than a name for it. A 1:1 request is DLAA's native mode, which up_decide only lets through for the
    // DLAA row. The value is creation-time: another choice recreates the feature below.
    const float ratio = (float)f->out_width / (float)f->width;
    NVSDK_NGX_PerfQuality_Value quality;
    switch (f->quality) {
    case 1: quality = NVSDK_NGX_PerfQuality_Value_DLAA; break;              // DLSSQ_DLAA
    case 2: quality = NVSDK_NGX_PerfQuality_Value_MaxQuality; break;         // DLSSQ_QUALITY
    case 3: quality = NVSDK_NGX_PerfQuality_Value_Balanced; break;           // DLSSQ_BALANCED
    case 4: quality = NVSDK_NGX_PerfQuality_Value_MaxPerf; break;            // DLSSQ_PERFORMANCE
    case 5: quality = NVSDK_NGX_PerfQuality_Value_UltraPerformance; break;   // DLSSQ_ULTRA_PERFORMANCE
    default:
        if (ratio >= 2.4f) quality = NVSDK_NGX_PerfQuality_Value_MaxPerf;
        else if (ratio >= 1.9f) quality = NVSDK_NGX_PerfQuality_Value_Balanced;
        else if (ratio >= 1.35f) quality = NVSDK_NGX_PerfQuality_Value_MaxQuality;
        else quality = NVSDK_NGX_PerfQuality_Value_UltraQuality;
        break;
    }

    // Motion is at render size, not dilated to the output. Depth is inverted when the game's projection maps near to
    // 1.0 (the caller says which); both flags are creation-time, so a frame that disagrees recreates the feature.
    int flags = NVSDK_NGX_DLSS_Feature_Flags_MVLowRes;
    if (f->depth_inverted) flags |= NVSDK_NGX_DLSS_Feature_Flags_DepthInverted;

    pset_uint(p, NVSDK_NGX_Parameter_CreationNodeMask, 1u);
    pset_uint(p, NVSDK_NGX_Parameter_VisibilityNodeMask, 1u);
    pset_uint(p, NVSDK_NGX_Parameter_Width, f->width);
    pset_uint(p, NVSDK_NGX_Parameter_Height, f->height);
    pset_uint(p, NVSDK_NGX_Parameter_OutWidth, f->out_width);
    pset_uint(p, NVSDK_NGX_Parameter_OutHeight, f->out_height);
    pset_int(p, NVSDK_NGX_Parameter_PerfQualityValue, (int)quality);
    pset_int(p, NVSDK_NGX_Parameter_DLSS_Feature_Create_Flags, flags);

    // A scratch buffer is asked for only where the runtime answers; DLSS SR normally reports 0. A runtime that refuses
    // the query is not a failure: the size is a hint for the caller's own allocation, and refusing here would turn a
    // working technique into "failed".
    size_t scratch = 0;
    NVSDK_NGX_Result r = g_api.get_scratch_size(NVSDK_NGX_Feature_SuperSampling, p, &scratch);
    if (r == NVSDK_NGX_Result_Success && scratch != 0) {
        // A build that ever needs one is refused rather than given a buffer this binding does not allocate: a reason
        // beats a wrong image.
        status_set("failed: DLSS asked for a %zu-byte scratch buffer", scratch);
        return false;
    }

    r = g_api.create_feature1(f->device, f->cmd, NVSDK_NGX_Feature_SuperSampling, p, &g_ngx.feature);
    if (r != NVSDK_NGX_Result_Success || !g_ngx.feature) {
        g_ngx.feature = NULL;
        status_set("failed: CreateFeature1 0x%x", (unsigned)r);
        return false;
    }
    g_ngx.width = f->width;
    g_ngx.height = f->height;
    g_ngx.out_width = f->out_width;
    g_ngx.out_height = f->out_height;
    g_ngx.color_format = f->color_format;
    g_ngx.depth_format = f->depth_format;
    g_ngx.motion_format = f->motion_format;
    g_ngx.output_format = f->output_format;
    g_ngx.quality = f->quality;
    g_ngx.last_frame = f->frame;
    return true;
}

// Is this a real Vulkan depth format? The game's scene depth is often a *colour* image holding depth values
// (R32_SFLOAT), and its view is a colour view; only an image whose format is a depth format has a depth aspect, and
// a resource whose aspect disagrees with its view is rejected by the SDK. Written out rather than a range test, so
// S8_UINT (between the depth formats in the enum) is not mistaken for one.
static bool format_is_depth(VkFormat f) {
    switch (f) {
    case VK_FORMAT_D16_UNORM:
    case VK_FORMAT_X8_D24_UNORM_PACK32:
    case VK_FORMAT_D32_SFLOAT:
    case VK_FORMAT_D16_UNORM_S8_UINT:
    case VK_FORMAT_D24_UNORM_S8_UINT:
    case VK_FORMAT_D32_SFLOAT_S8_UINT: return true;
    default: return false;
    }
}

// One resource as the SDK wants it: the view, the image it belongs to, the range the view covers and the size the
// caller says it has. DLSS reads colour, depth and motion, and writes the output (readWrite).
static NVSDK_NGX_Resource_VK make_resource(VkImageView view, VkImage image, VkFormat format, uint32_t w, uint32_t h,
                                           bool read_write) {
    VkImageSubresourceRange range;
    memset(&range, 0, sizeof range);
    // The range has to name the same aspect the view was made with (exec.c: vk_view uses the depth aspect for a depth
    // image, the colour aspect for the R32_SFLOAT depth the game's scene pass writes).
    range.aspectMask = format_is_depth(format) ? VK_IMAGE_ASPECT_DEPTH_BIT : VK_IMAGE_ASPECT_COLOR_BIT;
    range.levelCount = 1;
    range.layerCount = 1;
    return NVSDK_NGX_Create_ImageView_Resource_VK(view, image, range, format, w, h, read_write);
}

bool eow_dlss_evaluate(const EowDlssFrame *f) {
    if (!f) {
        status_set("no frame");
        return false;
    }
    // The caller's own guards (up_decide already refused anything but an upscaling frame); repeating them here keeps
    // a direct caller from handing the SDK an extent it rejects with an error code mid-frame.
    if (f->width == 0 || f->height == 0 || f->out_width == 0 || f->out_height == 0) {
        status_set("extents-invalid: %ux%u -> %ux%u", f->width, f->height, f->out_width, f->out_height);
        return false;
    }
    if (f->out_width <= f->width && f->out_height <= f->height) {
        status_set("extents-not-upscaling: %ux%u -> %ux%u", f->width, f->height, f->out_width, f->out_height);
        return false;
    }
    if (!f->cmd || !f->color_view || !f->depth_view || !f->motion_view || !f->output_view) {
        status_set("missing input: a view or the command buffer is null");
        return false;
    }
    if (!device_start(f)) return false;

    // The feature belongs to one shape. A resize, a dynamic-resolution step or a format change drops the history: the
    // old targets are gone, so the next frame must not accumulate onto them.
    const bool shape_changed = !g_ngx.feature || g_ngx.width != f->width || g_ngx.height != f->height ||
                               g_ngx.out_width != f->out_width || g_ngx.out_height != f->out_height ||
                               g_ngx.color_format != f->color_format || g_ngx.depth_format != f->depth_format ||
                               g_ngx.motion_format != f->motion_format || g_ngx.output_format != f->output_format ||
                               g_ngx.quality != f->quality;
    if (shape_changed && !feature_create(f)) return false;

    // History resets: the caller's own reset, a frame number that does not follow the last one (a cut, a load, a warp
    // the caller flagged), and the frame that created the feature. Anything else accumulates.
    const bool reset = f->reset || shape_changed || f->frame <= g_ngx.last_frame;

    NVSDK_NGX_Parameter *p = g_ngx.params;
    // Written into the binding's own storage, not into locals: the map keeps the pointer (see NgxState).
    g_ngx.color = make_resource(f->color_view, f->color, f->color_format, f->width, f->height, false);
    g_ngx.depth = make_resource(f->depth_view, f->depth, f->depth_format, f->width, f->height, false);
    g_ngx.motion = make_resource(f->motion_view, f->motion, f->motion_format, f->width, f->height, false);
    g_ngx.output = make_resource(f->output_view, f->output, f->output_format, f->out_width, f->out_height, true);

    pset_void(p, NVSDK_NGX_Parameter_Color, &g_ngx.color);
    pset_void(p, NVSDK_NGX_Parameter_Output, &g_ngx.output);
    pset_void(p, NVSDK_NGX_Parameter_Depth, &g_ngx.depth);
    pset_void(p, NVSDK_NGX_Parameter_MotionVectors, &g_ngx.motion);
    // Jitter: render pixels, the phase the projection carried this frame. Handed over once, here, so the SDK can
    // subtract it from the history; passing 0 while the projection is jittered is what smears an image.
    pset_float(p, NVSDK_NGX_Parameter_Jitter_Offset_X, f->jitter_x);
    pset_float(p, NVSDK_NGX_Parameter_Jitter_Offset_Y, f->jitter_y);
    pset_int(p, NVSDK_NGX_Parameter_Reset, reset ? 1 : 0);
    // The vectors are already in render pixels, previous minus current: no scale, and 1.0 rather than 0.0 (0.0 is not
    // "no scaling" to the SDK, it is a value it has to correct for).
    pset_float(p, NVSDK_NGX_Parameter_MV_Scale_X, 1.0f);
    pset_float(p, NVSDK_NGX_Parameter_MV_Scale_Y, 1.0f);
    // No exposure texture is handed over, so the SDK estimates exposure itself; 1.0 here means "no pre-exposure was
    // applied", not "assume 1.0 as the scene's exposure".
    pset_float(p, NVSDK_NGX_Parameter_DLSS_Pre_Exposure, 1.0f);
    pset_float(p, NVSDK_NGX_Parameter_DLSS_Exposure_Scale, 1.0f);
    pset_float(p, NVSDK_NGX_Parameter_Sharpness, 0.0f);
    pset_uint(p, NVSDK_NGX_Parameter_DLSS_Render_Subrect_Dimensions_Width, f->width);
    pset_uint(p, NVSDK_NGX_Parameter_DLSS_Render_Subrect_Dimensions_Height, f->height);
    // The whole image is the subrect: every base is 0, and the output starts at the output's own origin.
    pset_uint(p, NVSDK_NGX_Parameter_DLSS_Input_Color_Subrect_Base_X, 0u);
    pset_uint(p, NVSDK_NGX_Parameter_DLSS_Input_Color_Subrect_Base_Y, 0u);
    pset_uint(p, NVSDK_NGX_Parameter_DLSS_Input_Depth_Subrect_Base_X, 0u);
    pset_uint(p, NVSDK_NGX_Parameter_DLSS_Input_Depth_Subrect_Base_Y, 0u);
    pset_uint(p, NVSDK_NGX_Parameter_DLSS_Input_MV_SubrectBase_X, 0u);
    pset_uint(p, NVSDK_NGX_Parameter_DLSS_Input_MV_SubrectBase_Y, 0u);
    pset_uint(p, NVSDK_NGX_Parameter_DLSS_Output_Subrect_Base_X, 0u);
    pset_uint(p, NVSDK_NGX_Parameter_DLSS_Output_Subrect_Base_Y, 0u);

    NVSDK_NGX_Result r = g_api.evaluate(f->cmd, g_ngx.feature, p, NULL);
    if (r != NVSDK_NGX_Result_Success) {
        // A failed evaluate leaves the history unusable, but the feature itself is still valid: dropping it would mean
        // a full create every frame while the SDK is failing, which is expensive and hides the reason. The next frame
        // starts its history over instead, and the status keeps the error code for the log and the menu.
        g_ngx.last_frame = f->frame;
        status_set("failed: EvaluateFeature 0x%x", (unsigned)r);
        return false;
    }
    g_ngx.last_frame = f->frame;
    static const char *const qnames[] = {"auto", "dlaa", "quality", "balanced", "performance", "ultra"};
    status_set("ready: %ux%u -> %ux%u, %s%s", f->width, f->height, f->out_width, f->out_height,
               f->quality >= 0 && f->quality < 6 ? qnames[f->quality] : "auto", reset ? " (reset)" : "");
    return true;
}

#endif  // EOW_DLSS_BUILT

#endif  // EOW_DLSS_NGX_MSABI
