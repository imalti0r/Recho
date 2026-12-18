// Which crashes the dialog blames on the graphics driver (runtime/crash_explain.c, #648): no game, no driver.
// Build + run: clang -std=gnu11 -O1 tools/test_crash_explain.c -o build/test-crash-explain && build/test-crash-explain
#include "../runtime/crash_explain.c"

static const char *g_module;  // what the crash's pc belongs to

bool plat_module_name(uint64_t pc, char *out, size_t n) {
    (void)pc;
    snprintf(out, n, "%s", g_module);
    return true;
}
// The game code is the one module the dialog also knows by address.
const char *rt_host_fn_name(uint64_t pc, uint64_t *offset) {
    (void)pc, (void)offset;
    return strstr(g_module, "eowgame") ? "game_fn" : NULL;
}
static const GameVersion *g_version;  // NULL: LA's; &eow_v1_0_0: EoW 1.0.0 (the "two versions" case)
static const GameVersion eow_v1_0_0 = {.key = "v1_0_0"};
const GameVersion *game_version(void) { return g_version; }
const char *game_other_release_of(const GameVersion *v) { return v == &eow_v1_0_0 ? "1.0.0" : NULL; }
uint64_t game_romfs_bytes(const GameVersion *v) { (void)v; return 0; }
int game_romfs_files(const GameVersion *v) { (void)v; return 3836; }  // (LA's: the counts below)

static const char *const drivers[] = {
    "/usr/lib/x86_64-linux-gnu/libvulkan_radeon.so",
    "/usr/lib/aarch64-linux-gnu/libvulkan_panfrost.so",
    "/usr/lib/aarch64-linux-gnu/libvulkan_freedreno.so",
    "/usr/lib/aarch64-linux-gnu/libvulkan_broadcom.so",
    "/usr/lib/aarch64-linux-gnu/libvulkan_asahi.so",
    "/usr/lib/aarch64-linux-gnu/libmali.so",
    "/vendor/lib64/egl/libGLES_mali.so",
    "/vendor/lib64/hw/vulkan.adreno.so",
    "/vendor/lib64/hw/vulkan.mali.so",
    "C:\\Windows\\System32\\DriverStore\\FileRepository\\iigd_dch.inf_amd64\\igd12umd64.dll",
    "C:\\Windows\\System32\\nvoglv64.dll",
    "/System/Library/Extensions/AGXMetalG13X.bundle/Contents/MacOS/AGXMetalG13X",
};
static const char *const not_drivers[] = {
    "C:\\Users\\Rigdon\\Desktop\\ReTri\\extracted\\eowgame.dll",
    "D:\\Games\\BigDrive\\ReTri\\extracted\\eowgame.dll",
    "/home/rigdon/libvulkan_builds/eowgame.so",
    "/mnt/vulkan.games/eowgame.so",
    "C:\\Users\\Sam\\Desktop\\ReTri\\extracted\\eowgame.dll",
    "/home/rigdon/ReTri/eowrecomp",
    "/usr/lib/libvulkan.so.1",           // the Vulkan loader, not a driver
    "/system/lib64/libvulkan.so",
    "C:\\Windows\\System32\\vulkan-1.dll",
};

static int fails;

static bool driver_crash(const char *module, char *dialog, size_t n) {
    g_module = module;
    g_line[0] = 0, g_pc = 0;
    rt_crash_fault("signal 11", 0x10, 0x1234);
    rt_crash_explain(dialog, n, NULL);
    return rt_fatal_is_driver();
}

static void check(const char *module, bool driver) {
    char dialog[1600];
    bool got = driver_crash(module, dialog, sizeof dialog);
    bool says = !strncmp(dialog, "Your graphics driver crashed", 28);
    if (got != driver || says != driver) {
        fails++;
        printf("FAIL %s: rt_fatal_is_driver %d, dialog \"%.40s\", expected driver %d\n", module, got, dialog, driver);
    }
}

int main(void) {
    for (size_t i = 0; i < sizeof drivers / sizeof *drivers; i++) check(drivers[i], true);
    for (size_t i = 0; i < sizeof not_drivers / sizeof *not_drivers; i++) check(not_drivers[i], false);
    char dialog[1600];
    driver_crash("C:\\Users\\Rigdon\\ReTri\\extracted\\eowgame.dll", dialog, sizeof dialog);
    if (strncmp(dialog, "The game crashed", 16)) fails++, printf("FAIL game code under Rigdon: \"%.40s\"\n", dialog);
    // 1.0.0's exefs with 1.1.0's romfs (#138): any crash in the game's code is put down to that
    g_version = &eow_v1_0_0, rt_romfs_other = "1.1.0";
    driver_crash("C:\\Users\\Rigdon\\ReTri\\extracted\\eowgame.dll", dialog, sizeof dialog);
    if (strncmp(dialog, "Your game files are of two versions", 35) ||
        !strstr(dialog, "version 1.0.0, but its romfs is version 1.1.0"))
        fails++, printf("FAIL two versions: \"%.80s\"\n", dialog);
    g_version = &eow_v1_0_0, rt_romfs_other = NULL;  // the same program with its own romfs: not blamed
    driver_crash("C:\\Users\\Rigdon\\ReTri\\extracted\\eowgame.dll", dialog, sizeof dialog);
    if (strncmp(dialog, "The game crashed", 16)) fails++, printf("FAIL one version: \"%.40s\"\n", dialog);
    g_version = NULL;
    // a GPU reset (#169): the driver dialog, not the generic one
    static const char *const lost[] = {"vkQueuePresentKHR: device lost\n", "vkWaitSemaphores: -4 (device lost)\n",
                                       "vkQueueSubmit2(g_vk.queue, 1, &si, fence) failed: -4 (exec.c:300)\n"};
    for (size_t i = 0; i < sizeof lost / sizeof *lost; i++) {
        g_line[0] = 0, g_pc = 0;
        rt_fatal_msg("%s", lost[i]);
        rt_crash_explain(dialog, sizeof dialog, NULL);
        if (strncmp(dialog, "Your graphics driver stopped responding", 39) || !rt_fatal_is_driver())
            fails++, printf("FAIL device lost (%s): \"%.40s\"\n", lost[i], dialog);
    }
    g_line[0] = 0, g_pc = 0;  // (another VK_CHECK error is not a reset)
    rt_fatal_msg("vkCreateBuffer(g_vk.dev, &bi, NULL, &b) failed: -2 (exec.c:300)\n");
    rt_crash_explain(dialog, sizeof dialog, NULL);
    if (!strncmp(dialog, "Your graphics driver stopped responding", 39))
        fails++, printf("FAIL out of memory taken for a reset\n");
    printf("%s\n", fails ? "crash explain: FAILED" : "crash explain: all passed");
    return fails != 0;
}
