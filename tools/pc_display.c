// tools/pc_display.c - Windows x64 Vulkan offscreen probe for ReTri's 8K output path.
//
// Two independent things, and the report says which is which:
//   - display enumeration (read only): the attached monitors, the mode each runs now and every mode the OS
//     advertises for it. EnumDisplaySettingsEx never changes a mode, and this file never calls
//     ChangeDisplaySettings / SetDisplayConfig, so a test run cannot disturb the desktop.
//   - GPU measurement: a real 7680x4320 R8G8B8A8_UNORM optimal-tiling image, used as a colour attachment in a
//     render pass whose loadOp clears it to a known nonzero pattern, copied to host memory and compared byte
//     for byte against that pattern.
//
// The offscreen result is a prototype measurement of the driver and the GPU. It is not a test of a physical
// 7680x4320@240 display: no such mode is selected, and none is claimed (see physical_test=not_done).
//
// Build (MSYS2 UCRT64 clang, as the rest of tools/): see tools/test_pc_display.py.
// Options:
//   --size=WxH              image size, default 7680x4320
//   --require-tuple=WxH@HZ  exit 3 unless some display advertises that exact mode (never switches to it)
//   --corrupt-readback      flip one byte of the readback before verification (negative test)
//   --skip-copy             leave out vkCmdCopyImageToBuffer (negative test)
//   --list-modes            print every distinct mode as display.N.mode.I=WxH@HZ
//   --gpu-only              skip display enumeration (the GPU part does not need a display)
// Exit: 0 pass, 1 verification failure, 2 setup/environment failure, 3 required tuple not advertised.

#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <vulkan/vulkan.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef PC_PROBE_VERSION
#define PC_PROBE_VERSION "unknown"
#endif

#define MAX_DISPLAYS 8
#define MAX_MODES 8192
#define MAX_GPUS 16

// ---------------------------------------------------------------------------------------------------------
// report

static void say(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vprintf(fmt, ap);
    va_end(ap);
    putchar('\n');
    fflush(stdout);
}

// ---------------------------------------------------------------------------------------------------------
// displays

typedef struct {
    unsigned width, height, hz;
} Mode;

typedef struct {
    char device[64];
    char monitor[128];
    char adapter[128];
    int primary;
    long rect[4];
    unsigned current_width, current_height, current_hz;
    int have_current;
    unsigned raw_modes;
    unsigned mode_count;
    unsigned max_hz;
    unsigned count_3840x2160, max_hz_3840x2160;
    unsigned count_7680x4320, max_hz_7680x4320;
    unsigned count_240hz;
    int tuple_3840x2160_240, tuple_7680x4320_240;
    Mode *modes;
} DisplayInfo;

static HMONITOR g_monitors[MAX_DISPLAYS];
static unsigned g_monitor_count;
static DisplayInfo g_displays[MAX_DISPLAYS];
static unsigned g_display_count;

static void wide_to_utf8(const wchar_t *w, char *out, size_t size) {
    out[0] = 0;
    if (!w || !size) return;
    WideCharToMultiByte(CP_UTF8, 0, w, -1, out, (int)size, NULL, NULL);
}

static BOOL CALLBACK collect_monitor(HMONITOR monitor, HDC dc, LPRECT rect, LPARAM param) {
    (void)dc;
    (void)rect;
    (void)param;
    if (g_monitor_count == MAX_DISPLAYS) return FALSE;
    g_monitors[g_monitor_count++] = monitor;
    return TRUE;
}

static int mode_seen(const DisplayInfo *d, unsigned width, unsigned height, unsigned hz) {
    for (unsigned i = 0; i < d->mode_count; i++)
        if (d->modes[i].width == width && d->modes[i].height == height && d->modes[i].hz == hz) return 1;
    return 0;
}

static void mode_add(DisplayInfo *d, unsigned width, unsigned height, unsigned hz) {
    if (!hz) return;  // EnumDisplaySettingsEx reports 0 for "hardware default"; not a distinct mode
    if (d->mode_count == MAX_MODES || mode_seen(d, width, height, hz)) return;
    d->modes[d->mode_count].width = width;
    d->modes[d->mode_count].height = height;
    d->modes[d->mode_count].hz = hz;
    d->mode_count++;
    if (hz > d->max_hz) d->max_hz = hz;
    if (hz == 240) d->count_240hz++;
    if (width == 3840 && height == 2160) {
        d->count_3840x2160++;
        if (hz > d->max_hz_3840x2160) d->max_hz_3840x2160 = hz;
        if (hz == 240) d->tuple_3840x2160_240 = 1;
    }
    if (width == 7680 && height == 4320) {
        d->count_7680x4320++;
        if (hz > d->max_hz_7680x4320) d->max_hz_7680x4320 = hz;
        if (hz == 240) d->tuple_7680x4320_240 = 1;
    }
}

static void enumerate_display(unsigned index, HMONITOR monitor) {
    DisplayInfo *d = &g_displays[index];
    memset(d, 0, sizeof *d);
    MONITORINFOEXW info;
    memset(&info, 0, sizeof info);
    info.cbSize = sizeof info;
    if (!GetMonitorInfoW(monitor, (MONITORINFO *)&info)) return;
    wide_to_utf8(info.szDevice, d->device, sizeof d->device);
    d->primary = (info.dwFlags & MONITORINFOF_PRIMARY) != 0;
    d->rect[0] = info.rcMonitor.left;
    d->rect[1] = info.rcMonitor.top;
    d->rect[2] = info.rcMonitor.right - info.rcMonitor.left;
    d->rect[3] = info.rcMonitor.bottom - info.rcMonitor.top;

    DISPLAY_DEVICEW device;
    memset(&device, 0, sizeof device);
    device.cb = sizeof device;
    if (EnumDisplayDevicesW(info.szDevice, 0, &device, 0))
        wide_to_utf8(device.DeviceString, d->monitor, sizeof d->monitor);

    // The adapter entry whose DeviceName is this monitor's device is the card driving it.
    for (DWORD i = 0; i < 16; i++) {
        DISPLAY_DEVICEW adapter;
        memset(&adapter, 0, sizeof adapter);
        adapter.cb = sizeof adapter;
        if (!EnumDisplayDevicesW(NULL, i, &adapter, 0)) break;
        if (wcscmp(adapter.DeviceName, info.szDevice)) continue;
        wide_to_utf8(adapter.DeviceString, d->adapter, sizeof d->adapter);
        break;
    }

    DEVMODEW mode;
    memset(&mode, 0, sizeof mode);
    mode.dmSize = sizeof mode;
    if (EnumDisplaySettingsExW(info.szDevice, ENUM_CURRENT_SETTINGS, &mode, 0)) {
        d->current_width = (unsigned)mode.dmPelsWidth;
        d->current_height = (unsigned)mode.dmPelsHeight;
        d->current_hz = (unsigned)mode.dmDisplayFrequency;
        d->have_current = 1;
    }

    d->modes = (Mode *)calloc(MAX_MODES, sizeof(Mode));
    if (!d->modes) return;
    for (DWORD i = 0; i < 4096; i++) {
        memset(&mode, 0, sizeof mode);
        mode.dmSize = sizeof mode;
        if (!EnumDisplaySettingsExW(info.szDevice, i, &mode, 0)) break;
        d->raw_modes++;
        mode_add(d, (unsigned)mode.dmPelsWidth, (unsigned)mode.dmPelsHeight, (unsigned)mode.dmDisplayFrequency);
    }
}

static int display_has_tuple(unsigned width, unsigned height, unsigned hz) {
    for (unsigned i = 0; i < g_display_count; i++) {
        DisplayInfo *d = &g_displays[i];
        for (unsigned m = 0; m < d->mode_count; m++)
            if (d->modes[m].width == width && d->modes[m].height == height && d->modes[m].hz == hz) return 1;
    }
    return 0;
}

static void enumerate_displays(int list_modes) {
    EnumDisplayMonitors(NULL, NULL, collect_monitor, 0);
    g_display_count = g_monitor_count;
    for (unsigned i = 0; i < g_display_count; i++) enumerate_display(i, g_monitors[i]);

    say("# display.* is enumerated by the OS (EnumDisplaySettingsEx); this probe never changes a mode.");
    say("display.source=enumerated");
    say("display.measured=0");
    say("display.enumerated=%u", g_display_count);
    unsigned devices = 0;
    for (DWORD i = 0; i < 16; i++) {
        DISPLAY_DEVICEW adapter;
        memset(&adapter, 0, sizeof adapter);
        adapter.cb = sizeof adapter;
        if (!EnumDisplayDevicesW(NULL, i, &adapter, 0)) break;
        if (!(adapter.StateFlags & DISPLAY_DEVICE_ATTACHED_TO_DESKTOP)) continue;
        devices++;
    }
    say("display.devices=%u", devices);
    for (unsigned i = 0; i < g_display_count; i++) {
        DisplayInfo *d = &g_displays[i];
        say("display.%u.device=%s", i, d->device);
        say("display.%u.monitor=%s", i, d->monitor[0] ? d->monitor : "unknown");
        say("display.%u.adapter=%s", i, d->adapter[0] ? d->adapter : "unknown");
        say("display.%u.primary=%d", i, d->primary);
        say("display.%u.rect=%ld,%ld,%ld,%ld", i, d->rect[0], d->rect[1], d->rect[2], d->rect[3]);
        if (d->have_current)
            say("display.%u.current=%ux%u@%u", i, d->current_width, d->current_height, d->current_hz);
        else
            say("display.%u.current=none", i);
        say("display.%u.current.source=os-reported-active-mode", i);
        say("display.%u.current.measured=0", i);
        say("display.%u.modes.enumerated=%u", i, d->mode_count);
        say("display.%u.modes.raw=%u", i, d->raw_modes);
        say("display.%u.modes.maxhz=%u", i, d->max_hz);
        say("display.%u.modes.3840x2160.count=%u", i, d->count_3840x2160);
        say("display.%u.modes.3840x2160.maxhz=%u", i, d->max_hz_3840x2160);
        say("display.%u.modes.7680x4320.count=%u", i, d->count_7680x4320);
        say("display.%u.modes.7680x4320.maxhz=%u", i, d->max_hz_7680x4320);
        say("display.%u.modes.hz240.count=%u", i, d->count_240hz);
        say("display.%u.tuple.3840x2160@240=%s", i, d->tuple_3840x2160_240 ? "present" : "absent");
        say("display.%u.tuple.7680x4320@240=%s", i, d->tuple_7680x4320_240 ? "present" : "absent");
        if (list_modes)
            for (unsigned m = 0; m < d->mode_count; m++)
                say("display.%u.mode.%u=%ux%u@%u", i, m, d->modes[m].width, d->modes[m].height, d->modes[m].hz);
    }
}

// ---------------------------------------------------------------------------------------------------------
// Vulkan

typedef struct {
    VkInstance instance;
    VkPhysicalDevice physical;
    VkPhysicalDeviceProperties props;
    VkPhysicalDeviceMemoryProperties memory;
    uint32_t api;
    VkDevice device;
    VkQueue queue;
    uint32_t family;
    VkImage image;
    VkDeviceMemory image_memory;
    VkImageView view;
    VkRenderPass render_pass;
    VkFramebuffer framebuffer;
    VkBuffer buffer;
    VkDeviceMemory buffer_memory;
    VkCommandPool pool;
    VkCommandBuffer commands;
    VkFence fence;
    void *mapped;
} Gpu;

static void gpu_destroy(Gpu *g) {
    // Objects before the memory they are bound to, and memory before the device that owns it.
    if (g->mapped) vkUnmapMemory(g->device, g->buffer_memory);
    if (g->fence) vkDestroyFence(g->device, g->fence, NULL);
    if (g->pool) vkDestroyCommandPool(g->device, g->pool, NULL);
    if (g->framebuffer) vkDestroyFramebuffer(g->device, g->framebuffer, NULL);
    if (g->view) vkDestroyImageView(g->device, g->view, NULL);
    if (g->render_pass) vkDestroyRenderPass(g->device, g->render_pass, NULL);
    if (g->buffer) vkDestroyBuffer(g->device, g->buffer, NULL);
    if (g->image) vkDestroyImage(g->device, g->image, NULL);
    if (g->buffer_memory) vkFreeMemory(g->device, g->buffer_memory, NULL);
    if (g->image_memory) vkFreeMemory(g->device, g->image_memory, NULL);
    if (g->device) vkDestroyDevice(g->device, NULL);
    if (g->instance) vkDestroyInstance(g->instance, NULL);
    memset(g, 0, sizeof *g);
}

static int vk_ok(VkResult result, const char *what) {
    if (result == VK_SUCCESS) return 1;
    say("vk.error=%s", what);
    say("vk.error.result=%d", (int)result);
    return 0;
}

static const char *device_type_name(VkPhysicalDeviceType type) {
    switch (type) {
        case VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU: return "discrete";
        case VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU: return "integrated";
        case VK_PHYSICAL_DEVICE_TYPE_VIRTUAL_GPU: return "virtual";
        case VK_PHYSICAL_DEVICE_TYPE_CPU: return "cpu";
        default: return "other";
    }
}

static uint32_t find_memory_type(const Gpu *g, uint32_t bits, VkMemoryPropertyFlags want, VkMemoryPropertyFlags avoid) {
    for (uint32_t i = 0; i < g->memory.memoryTypeCount; i++)
        if ((bits & (1u << i)) && (g->memory.memoryTypes[i].propertyFlags & want) == want &&
            !(g->memory.memoryTypes[i].propertyFlags & avoid))
            return i;
    return UINT32_MAX;
}

static int create_instance(Gpu *g) {
    VkApplicationInfo app;
    memset(&app, 0, sizeof app);
    app.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO;
    app.pApplicationName = "retri-pc-display-probe";
    app.applicationVersion = 1;
    app.pEngineName = "retri";
    app.engineVersion = 1;
    app.apiVersion = VK_API_VERSION_1_3;

    VkInstanceCreateInfo info;
    memset(&info, 0, sizeof info);
    info.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO;
    info.pApplicationInfo = &app;
    VkResult result = vkCreateInstance(&info, NULL, &g->instance);
    if (result == VK_ERROR_INCOMPATIBLE_DRIVER) {  // an older loader: ask for 1.0 and try again
        app.apiVersion = VK_API_VERSION_1_0;
        result = vkCreateInstance(&info, NULL, &g->instance);
    }
    if (!vk_ok(result, "vkCreateInstance")) return 0;
    g->api = app.apiVersion;
    say("instance.api.requested=%u.%u.%u", VK_API_VERSION_MAJOR(app.apiVersion),
        VK_API_VERSION_MINOR(app.apiVersion), VK_API_VERSION_PATCH(app.apiVersion));
    return 1;
}

static int select_gpu(Gpu *g) {
    uint32_t count = 0;
    if (!vk_ok(vkEnumeratePhysicalDevices(g->instance, &count, NULL), "vkEnumeratePhysicalDevices")) return 0;
    if (!count) {
        say("gpu.count=0");
        return 0;
    }
    if (count > MAX_GPUS) count = MAX_GPUS;
    VkPhysicalDevice devices[MAX_GPUS];
    if (!vk_ok(vkEnumeratePhysicalDevices(g->instance, &count, devices), "vkEnumeratePhysicalDevices")) return 0;

    int best = -1, best_score = -1;
    say("gpu.count=%u", count);
    for (uint32_t i = 0; i < count; i++) {
        VkPhysicalDeviceProperties props;
        vkGetPhysicalDeviceProperties(devices[i], &props);
        int score = 50;
        if (props.deviceType == VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU) score = 300;
        else if (props.deviceType == VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU) score = 200;
        else if (props.deviceType == VK_PHYSICAL_DEVICE_TYPE_VIRTUAL_GPU) score = 150;
        else if (props.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU) score = 100;
        if (strstr(props.deviceName, "RTX")) score += 40;  // prefer an RTX among equals
        if (props.vendorID == 0x10DE) score += 10;
        say("gpu.%u.name=%s", i, props.deviceName);
        say("gpu.%u.type=%s", i, device_type_name(props.deviceType));
        say("gpu.%u.vendor=0x%04x", i, props.vendorID);
        say("gpu.%u.device=0x%04x", i, props.deviceID);
        say("gpu.%u.api=%u.%u.%u", i, VK_API_VERSION_MAJOR(props.apiVersion),
            VK_API_VERSION_MINOR(props.apiVersion), VK_API_VERSION_PATCH(props.apiVersion));
        say("gpu.%u.maxImageDimension2D=%u", i, props.limits.maxImageDimension2D);
        say("gpu.%u.score=%d", i, score);
        if (score > best_score) {
            best_score = score;
            best = (int)i;
        }
    }
    if (best < 0) return 0;
    g->physical = devices[best];
    vkGetPhysicalDeviceProperties(g->physical, &g->props);
    vkGetPhysicalDeviceMemoryProperties(g->physical, &g->memory);
    say("gpu.selected=%d", best);
    say("gpu.selected.name=%s", g->props.deviceName);
    say("gpu.selected.type=%s", device_type_name(g->props.deviceType));
    say("gpu.selected.api=%u.%u.%u", VK_API_VERSION_MAJOR(g->props.apiVersion),
        VK_API_VERSION_MINOR(g->props.apiVersion), VK_API_VERSION_PATCH(g->props.apiVersion));
    say("gpu.selected.maxImageDimension2D=%u", g->props.limits.maxImageDimension2D);
    say("gpu.selected.maxImageDimension3D=%u", g->props.limits.maxImageDimension3D);
    return 1;
}

static int create_device(Gpu *g) {
    uint32_t families = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(g->physical, &families, NULL);
    if (!families) {
        say("vk.queue.family=none");
        return 0;
    }
    VkQueueFamilyProperties props[64];
    if (families > 64) families = 64;
    vkGetPhysicalDeviceQueueFamilyProperties(g->physical, &families, props);
    int chosen = -1, fallback = -1;
    for (uint32_t i = 0; i < families; i++) {
        if (!(props[i].queueFlags & VK_QUEUE_GRAPHICS_BIT)) continue;
        if (props[i].queueFlags & VK_QUEUE_TRANSFER_BIT) {
            chosen = (int)i;
            break;
        }
        if (fallback < 0) fallback = (int)i;
    }
    if (chosen < 0) chosen = fallback;  // a graphics queue may be used for transfer commands too
    if (chosen < 0) {
        say("vk.queue.family=none");
        return 0;
    }
    g->family = (uint32_t)chosen;
    say("vk.queue.family=%u", g->family);
    say("vk.queue.flags=%s%s%s", (props[chosen].queueFlags & VK_QUEUE_GRAPHICS_BIT) ? "graphics" : "",
        (props[chosen].queueFlags & VK_QUEUE_COMPUTE_BIT) ? ",compute" : "",
        (props[chosen].queueFlags & VK_QUEUE_TRANSFER_BIT) ? ",transfer" : "");
    say("vk.queue.count=%u", props[chosen].queueCount);

    float priority = 1.0f;
    VkDeviceQueueCreateInfo queue;
    memset(&queue, 0, sizeof queue);
    queue.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO;
    queue.queueFamilyIndex = g->family;
    queue.queueCount = 1;
    queue.pQueuePriorities = &priority;

    VkPhysicalDeviceFeatures features;
    memset(&features, 0, sizeof features);
    VkDeviceCreateInfo info;
    memset(&info, 0, sizeof info);
    info.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO;
    info.queueCreateInfoCount = 1;
    info.pQueueCreateInfos = &queue;
    info.pEnabledFeatures = &features;
    if (!vk_ok(vkCreateDevice(g->physical, &info, NULL, &g->device), "vkCreateDevice")) return 0;
    vkGetDeviceQueue(g->device, g->family, 0, &g->queue);
    return 1;
}

// ---------------------------------------------------------------------------------------------------------
// probe

typedef struct {
    unsigned width, height;
    int corrupt_readback;
    int skip_copy;
    int require_tuple;
    unsigned require_width, require_height, require_hz;
    int list_modes;
    int gpu_only;
} Options;

static int verify_frame(const uint8_t *data, unsigned width, unsigned height, const uint8_t expected[4],
                        size_t *mismatches_out, size_t *first_out, uint64_t *hash_out) {
    size_t pixels = (size_t)width * height;
    size_t mismatches = 0;
    size_t first = (size_t)-1;
    for (size_t i = 0; i < pixels; i++) {
        if (memcmp(data + i * 4, expected, 4)) {
            if (!mismatches) first = i;
            mismatches++;
        }
    }
    uint64_t hash = 0xcbf29ce484222325ull;  // FNV-1a over the whole frame: a stable fingerprint of the readback
    for (size_t i = 0; i < pixels * 4; i++) {
        hash ^= data[i];
        hash *= 0x100000001b3ull;
    }
    *mismatches_out = mismatches;
    *first_out = first;
    *hash_out = hash;
    return mismatches == 0;
}

static void print_pixel(const char *what, const uint8_t *pixel) {
    say("vk.verified.%s=%u/%u/%u/%u", what, pixel[0], pixel[1], pixel[2], pixel[3]);
}

static int run_probe(const Options *opt) {
    Gpu g;
    memset(&g, 0, sizeof g);

    if (!create_instance(&g)) {
        gpu_destroy(&g);
        return 2;
    }
    say("instance.api=%u.%u.%u", VK_API_VERSION_MAJOR(g.api), VK_API_VERSION_MINOR(g.api),
        VK_API_VERSION_PATCH(g.api));
    if (!select_gpu(&g) || !create_device(&g)) {
        gpu_destroy(&g);
        return 2;
    }

    const VkFormat format = VK_FORMAT_R8G8B8A8_UNORM;
    const VkImageUsageFlags usage =
        VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    say("vk.format=VK_FORMAT_R8G8B8A8_UNORM");
    say("vk.size=%ux%u", opt->width, opt->height);
    say("vk.image.usage=color_attachment,transfer_src,transfer_dst");
    say("vk.image.tiling=optimal");

    if (opt->width > g.props.limits.maxImageDimension2D || opt->height > g.props.limits.maxImageDimension2D) {
        say("vk.image=unsupported");
        say("vk.image.reason=size_exceeds_maxImageDimension2D");
        gpu_destroy(&g);
        return 2;
    }

    VkFormatProperties format_props;
    vkGetPhysicalDeviceFormatProperties(g.physical, format, &format_props);
    const VkFormatFeatureFlags needed =
        VK_FORMAT_FEATURE_COLOR_ATTACHMENT_BIT | VK_FORMAT_FEATURE_TRANSFER_SRC_BIT | VK_FORMAT_FEATURE_TRANSFER_DST_BIT;
    if ((format_props.optimalTilingFeatures & needed) != needed) {
        say("vk.format.optimal=0x%x", format_props.optimalTilingFeatures);
        say("vk.image=unsupported");
        say("vk.image.reason=format_lacks_optimal_color_attachment_or_transfer");
        gpu_destroy(&g);
        return 2;
    }
    say("vk.format.optimal=color_attachment,transfer_src,transfer_dst");

    VkImageFormatProperties image_props;
    if (!vk_ok(vkGetPhysicalDeviceImageFormatProperties(g.physical, format, VK_IMAGE_TYPE_2D,
                                                        VK_IMAGE_TILING_OPTIMAL, usage, 0, &image_props),
               "vkGetPhysicalDeviceImageFormatProperties")) {
        say("vk.image=unsupported");
        gpu_destroy(&g);
        return 2;
    }
    say("vk.maxResourceSize=%llu", (unsigned long long)image_props.maxResourceSize);
    say("vk.maxMipLevels=%u", image_props.maxMipLevels);
    say("vk.maxExtent=%ux%u", image_props.maxExtent.width, image_props.maxExtent.height);
    if (opt->width > image_props.maxExtent.width || opt->height > image_props.maxExtent.height) {
        say("vk.image=unsupported");
        say("vk.image.reason=size_exceeds_format_maxExtent");
        gpu_destroy(&g);
        return 2;
    }

    const VkDeviceSize bytes = (VkDeviceSize)opt->width * opt->height * 4;
    say("vk.image.bytes=%llu", (unsigned long long)bytes);
    say("vk.staging.size=%llu", (unsigned long long)bytes);

    VkImageCreateInfo image_info;
    memset(&image_info, 0, sizeof image_info);
    image_info.sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO;
    image_info.imageType = VK_IMAGE_TYPE_2D;
    image_info.format = format;
    image_info.extent.width = opt->width;
    image_info.extent.height = opt->height;
    image_info.extent.depth = 1;
    image_info.mipLevels = 1;
    image_info.arrayLayers = 1;
    image_info.samples = VK_SAMPLE_COUNT_1_BIT;
    image_info.tiling = VK_IMAGE_TILING_OPTIMAL;
    image_info.usage = usage;
    image_info.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    image_info.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
    if (!vk_ok(vkCreateImage(g.device, &image_info, NULL, &g.image), "vkCreateImage")) {
        gpu_destroy(&g);
        return 2;
    }

    VkMemoryRequirements image_requirements;
    vkGetImageMemoryRequirements(g.device, g.image, &image_requirements);
    uint32_t image_type = find_memory_type(&g, image_requirements.memoryTypeBits, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,
                                           VK_MEMORY_PROPERTY_LAZILY_ALLOCATED_BIT);
    if (image_type == UINT32_MAX) {
        say("vk.image=unsupported");
        say("vk.image.reason=no_device_local_memory_type");
        gpu_destroy(&g);
        return 2;
    }
    VkMemoryAllocateInfo allocation;
    memset(&allocation, 0, sizeof allocation);
    allocation.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;
    allocation.allocationSize = image_requirements.size;
    allocation.memoryTypeIndex = image_type;
    if (!vk_ok(vkAllocateMemory(g.device, &allocation, NULL, &g.image_memory), "vkAllocateMemory(image)")) {
        gpu_destroy(&g);
        return 2;
    }
    if (!vk_ok(vkBindImageMemory(g.device, g.image, g.image_memory, 0), "vkBindImageMemory")) {
        gpu_destroy(&g);
        return 2;
    }
    say("vk.image.memory.type=%u", image_type);
    say("vk.image.memory.size=%llu", (unsigned long long)image_requirements.size);
    say("vk.image.memory.heap=%llu",
        (unsigned long long)g.memory.memoryHeaps[g.memory.memoryTypes[image_type].heapIndex].size);

    VkImageViewCreateInfo view_info;
    memset(&view_info, 0, sizeof view_info);
    view_info.sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO;
    view_info.image = g.image;
    view_info.viewType = VK_IMAGE_VIEW_TYPE_2D;
    view_info.format = format;
    view_info.subresourceRange.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT;
    view_info.subresourceRange.levelCount = 1;
    view_info.subresourceRange.layerCount = 1;
    if (!vk_ok(vkCreateImageView(g.device, &view_info, NULL, &g.view), "vkCreateImageView")) {
        gpu_destroy(&g);
        return 2;
    }

    // A render pass clear is the colour-attachment path a real 8K frame takes, not a transfer-only clear.
    VkAttachmentDescription attachment;
    memset(&attachment, 0, sizeof attachment);
    attachment.format = format;
    attachment.samples = VK_SAMPLE_COUNT_1_BIT;
    attachment.loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR;
    attachment.storeOp = VK_ATTACHMENT_STORE_OP_STORE;
    attachment.stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE;
    attachment.stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;
    attachment.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
    attachment.finalLayout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL;

    VkAttachmentReference reference;
    memset(&reference, 0, sizeof reference);
    reference.attachment = 0;
    reference.layout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL;

    VkSubpassDescription subpass;
    memset(&subpass, 0, sizeof subpass);
    subpass.pipelineBindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS;
    subpass.colorAttachmentCount = 1;
    subpass.pColorAttachments = &reference;

    VkRenderPassCreateInfo pass_info;
    memset(&pass_info, 0, sizeof pass_info);
    pass_info.sType = VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO;
    pass_info.attachmentCount = 1;
    pass_info.pAttachments = &attachment;
    pass_info.subpassCount = 1;
    pass_info.pSubpasses = &subpass;
    if (!vk_ok(vkCreateRenderPass(g.device, &pass_info, NULL, &g.render_pass), "vkCreateRenderPass")) {
        gpu_destroy(&g);
        return 2;
    }

    VkFramebufferCreateInfo framebuffer_info;
    memset(&framebuffer_info, 0, sizeof framebuffer_info);
    framebuffer_info.sType = VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO;
    framebuffer_info.renderPass = g.render_pass;
    framebuffer_info.attachmentCount = 1;
    framebuffer_info.pAttachments = &g.view;
    framebuffer_info.width = opt->width;
    framebuffer_info.height = opt->height;
    framebuffer_info.layers = 1;
    if (!vk_ok(vkCreateFramebuffer(g.device, &framebuffer_info, NULL, &g.framebuffer), "vkCreateFramebuffer")) {
        gpu_destroy(&g);
        return 2;
    }
    say("vk.renderpass=%ux%u", opt->width, opt->height);
    say("vk.renderpass.loadOp=CLEAR");
    say("vk.renderpass.storeOp=STORE");

    VkBufferCreateInfo buffer_info;
    memset(&buffer_info, 0, sizeof buffer_info);
    buffer_info.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
    buffer_info.size = bytes;
    buffer_info.usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT;
    buffer_info.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    if (!vk_ok(vkCreateBuffer(g.device, &buffer_info, NULL, &g.buffer), "vkCreateBuffer")) {
        gpu_destroy(&g);
        return 2;
    }

    VkMemoryRequirements buffer_requirements;
    vkGetBufferMemoryRequirements(g.device, g.buffer, &buffer_requirements);
    uint32_t buffer_type = find_memory_type(&g, buffer_requirements.memoryTypeBits,
                                            VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, 0);
    int coherent = 1;
    if (buffer_type == UINT32_MAX) {  // no coherent type: map, flush and invalidate around the copy instead
        buffer_type = find_memory_type(&g, buffer_requirements.memoryTypeBits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT, 0);
        coherent = 0;
    }
    if (buffer_type == UINT32_MAX) {
        say("vk.staging=unsupported");
        say("vk.staging.reason=no_host_visible_memory_type");
        gpu_destroy(&g);
        return 2;
    }
    memset(&allocation, 0, sizeof allocation);
    allocation.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;
    allocation.allocationSize = buffer_requirements.size;
    allocation.memoryTypeIndex = buffer_type;
    if (!vk_ok(vkAllocateMemory(g.device, &allocation, NULL, &g.buffer_memory), "vkAllocateMemory(staging)")) {
        gpu_destroy(&g);
        return 2;
    }
    if (!vk_ok(vkBindBufferMemory(g.device, g.buffer, g.buffer_memory, 0), "vkBindBufferMemory")) {
        gpu_destroy(&g);
        return 2;
    }
    say("vk.staging.memory.type=%u", buffer_type);
    say("vk.staging.memory.size=%llu", (unsigned long long)buffer_requirements.size);
    say("vk.staging.coherent=%d", coherent);
    say("vk.staging.row_pitch=%u", opt->width * 4);
    if (!vk_ok(vkMapMemory(g.device, g.buffer_memory, 0, bytes, 0, &g.mapped), "vkMapMemory")) {
        gpu_destroy(&g);
        return 2;
    }

    VkCommandPoolCreateInfo pool_info;
    memset(&pool_info, 0, sizeof pool_info);
    pool_info.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO;
    pool_info.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
    pool_info.queueFamilyIndex = g.family;
    if (!vk_ok(vkCreateCommandPool(g.device, &pool_info, NULL, &g.pool), "vkCreateCommandPool")) {
        gpu_destroy(&g);
        return 2;
    }
    VkCommandBufferAllocateInfo command_info;
    memset(&command_info, 0, sizeof command_info);
    command_info.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO;
    command_info.commandPool = g.pool;
    command_info.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
    command_info.commandBufferCount = 1;
    if (!vk_ok(vkAllocateCommandBuffers(g.device, &command_info, &g.commands), "vkAllocateCommandBuffers")) {
        gpu_destroy(&g);
        return 2;
    }
    VkFenceCreateInfo fence_info;
    memset(&fence_info, 0, sizeof fence_info);
    fence_info.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO;
    if (!vk_ok(vkCreateFence(g.device, &fence_info, NULL, &g.fence), "vkCreateFence")) {
        gpu_destroy(&g);
        return 2;
    }

    // Poison the staging buffer first: a byte that survives is a byte the GPU never wrote.
    const uint8_t poison = 0xcd;
    memset(g.mapped, poison, (size_t)bytes);
    say("vk.poison.byte=0x%02x", poison);

    // 255, 128 and 64 out of 255 are exact UNORM codes, so the float clear value has one byte per channel.
    const float clear[4] = {1.0f, 128.0f / 255.0f, 64.0f / 255.0f, 1.0f};
    const uint8_t expected[4] = {255, 128, 64, 255};
    say("vk.clear.rgba8=%u/%u/%u/%u", expected[0], expected[1], expected[2], expected[3]);

    VkCommandBufferBeginInfo begin;
    memset(&begin, 0, sizeof begin);
    begin.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO;
    begin.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
    if (!vk_ok(vkBeginCommandBuffer(g.commands, &begin), "vkBeginCommandBuffer")) {
        gpu_destroy(&g);
        return 2;
    }

    VkClearValue clear_value;
    memset(&clear_value, 0, sizeof clear_value);
    clear_value.color.float32[0] = clear[0];
    clear_value.color.float32[1] = clear[1];
    clear_value.color.float32[2] = clear[2];
    clear_value.color.float32[3] = clear[3];

    VkRenderPassBeginInfo pass_begin;
    memset(&pass_begin, 0, sizeof pass_begin);
    pass_begin.sType = VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO;
    pass_begin.renderPass = g.render_pass;
    pass_begin.framebuffer = g.framebuffer;
    pass_begin.renderArea.extent.width = opt->width;
    pass_begin.renderArea.extent.height = opt->height;
    pass_begin.clearValueCount = 1;
    pass_begin.pClearValues = &clear_value;
    vkCmdBeginRenderPass(g.commands, &pass_begin, VK_SUBPASS_CONTENTS_INLINE);
    vkCmdEndRenderPass(g.commands);

    // The clear wrote as a colour attachment; the copy reads as a transfer source. Both directions named.
    VkImageMemoryBarrier to_transfer;
    memset(&to_transfer, 0, sizeof to_transfer);
    to_transfer.sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
    to_transfer.oldLayout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL;
    to_transfer.newLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
    to_transfer.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    to_transfer.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    to_transfer.image = g.image;
    to_transfer.subresourceRange.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT;
    to_transfer.subresourceRange.levelCount = 1;
    to_transfer.subresourceRange.layerCount = 1;
    to_transfer.srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
    to_transfer.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
    vkCmdPipelineBarrier(g.commands, VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0,
                         NULL, 0, NULL, 1, &to_transfer);
    say("vk.barrier.render_to_transfer=1");

    if (!opt->skip_copy) {
        VkBufferImageCopy region;
        memset(&region, 0, sizeof region);
        region.bufferOffset = 0;
        region.bufferRowLength = 0;    // 0: tightly packed, so the host sees width*4 bytes per row
        region.bufferImageHeight = 0;
        region.imageSubresource.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT;
        region.imageSubresource.mipLevel = 0;
        region.imageSubresource.baseArrayLayer = 0;
        region.imageSubresource.layerCount = 1;
        region.imageExtent.width = opt->width;
        region.imageExtent.height = opt->height;
        region.imageExtent.depth = 1;
        vkCmdCopyImageToBuffer(g.commands, g.image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, g.buffer, 1, &region);
        say("vk.copy=image_to_buffer");
    } else {
        say("vk.copy=skipped_by_option");
    }

    VkBufferMemoryBarrier to_host;
    memset(&to_host, 0, sizeof to_host);
    to_host.sType = VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER;
    to_host.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    to_host.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
    to_host.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    to_host.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    to_host.buffer = g.buffer;
    to_host.offset = 0;
    to_host.size = bytes;
    vkCmdPipelineBarrier(g.commands, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_HOST_BIT, 0, 0, NULL, 1, &to_host,
                         0, NULL);
    say("vk.barrier.transfer_to_host=1");

    if (!vk_ok(vkEndCommandBuffer(g.commands), "vkEndCommandBuffer")) {
        gpu_destroy(&g);
        return 2;
    }

    VkMappedMemoryRange range;
    memset(&range, 0, sizeof range);
    range.sType = VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE;
    range.memory = g.buffer_memory;
    range.offset = 0;
    range.size = bytes;
    if (!coherent) {
        if (!vk_ok(vkFlushMappedMemoryRanges(g.device, 1, &range), "vkFlushMappedMemoryRanges")) {
            gpu_destroy(&g);
            return 2;
        }
    }
    say("vk.staging.flush=%s", coherent ? "not_needed" : "done");

    VkSubmitInfo submit;
    memset(&submit, 0, sizeof submit);
    submit.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO;
    submit.commandBufferCount = 1;
    submit.pCommandBuffers = &g.commands;
    if (!vk_ok(vkQueueSubmit(g.queue, 1, &submit, g.fence), "vkQueueSubmit")) {
        gpu_destroy(&g);
        return 2;
    }
    say("vk.submit=fence");
    VkResult waited = vkWaitForFences(g.device, 1, &g.fence, VK_TRUE, 60000000000ull);
    if (waited != VK_SUCCESS) {
        say("vk.fence=%s", waited == VK_TIMEOUT ? "timeout" : "error");
        gpu_destroy(&g);
        return 2;
    }
    say("vk.fence=signaled");

    if (!coherent) {
        if (!vk_ok(vkInvalidateMappedMemoryRanges(g.device, 1, &range), "vkInvalidateMappedMemoryRanges")) {
            gpu_destroy(&g);
            return 2;
        }
    }
    say("vk.staging.invalidate=%s", coherent ? "not_needed" : "done");

    uint8_t *host = (uint8_t *)g.mapped;
    if (opt->corrupt_readback) {
        host[bytes / 2] ^= 0xff;
        say("vk.corrupt=one_byte_flipped_at_%llu", (unsigned long long)(bytes / 2));
    }

    size_t mismatches = 0, first = (size_t)-1;
    uint64_t hash = 0;
    int whole = verify_frame(host, opt->width, opt->height, expected, &mismatches, &first, &hash);
    size_t pixels = (size_t)opt->width * opt->height;
    say("vk.readback=measured");
    say("vk.readback.source=gpu_cmd_copy_image_to_buffer_then_host_map");
    say("vk.readback.bytes=%llu", (unsigned long long)bytes);
    say("vk.readback.hash=0x%016llx", (unsigned long long)hash);
    say("vk.verified.total=%llu", (unsigned long long)pixels);
    say("vk.verified.pixels=%llu", (unsigned long long)(pixels - mismatches));
    say("vk.verified.mismatches=%llu", (unsigned long long)mismatches);
    if (first != (size_t)-1) {
        size_t x = first % opt->width, y = first / opt->width;
        const uint8_t *pixel = host + first * 4;
        say("vk.verified.first_mismatch=%llu,%llu", (unsigned long long)x, (unsigned long long)y);
        say("vk.verified.first_mismatch.rgba8=%u/%u/%u/%u", pixel[0], pixel[1], pixel[2], pixel[3]);
    } else {
        say("vk.verified.first_mismatch=none");
    }
    size_t poison_left = 0;
    for (size_t i = 0; i < (size_t)bytes; i++)
        if (host[i] == poison) poison_left++;
    say("vk.poison.remaining=%llu", (unsigned long long)poison_left);
    say("vk.poison.replaced=%d", poison_left == 0);

    const unsigned corners[4][2] = {{0, 0}, {opt->width - 1, 0}, {0, opt->height - 1},
                                    {opt->width - 1, opt->height - 1}};
    unsigned corner_ok = 0;
    for (unsigned i = 0; i < 4; i++) {
        const uint8_t *pixel = host + ((size_t)corners[i][1] * opt->width + corners[i][0]) * 4;
        if (!memcmp(pixel, expected, 4)) {
            corner_ok++;
        } else {
            char name[16];
            snprintf(name, sizeof name, "corner%u", i);
            print_pixel(name, pixel);
        }
    }
    say("vk.verified.corners=%u", corner_ok);
    say("vk.verified.corners.total=4");
    const uint8_t *center = host + ((size_t)(opt->height / 2) * opt->width + opt->width / 2) * 4;
    int center_ok = !memcmp(center, expected, 4);
    if (!center_ok) print_pixel("center", center);
    say("vk.verified.center=%d", center_ok);
    say("vk.verified.full=%d", whole);

    gpu_destroy(&g);
    say("vk.cleanup=ok");

    if (!whole || corner_ok != 4 || !center_ok) {
        say("result=FAIL");
        return 1;
    }
    return 0;
}

int main(int argc, char **argv) {
    Options opt;
    memset(&opt, 0, sizeof opt);
    opt.width = 7680;
    opt.height = 4320;
    for (int i = 1; i < argc; i++) {
        if (!strncmp(argv[i], "--size=", 7)) {
            unsigned w = 0, h = 0;
            if (sscanf(argv[i] + 7, "%ux%u", &w, &h) != 2 || !w || !h) {
                say("usage.error=--size=WxH");
                return 2;
            }
            opt.width = w;
            opt.height = h;
        } else if (!strcmp(argv[i], "--corrupt-readback")) {
            opt.corrupt_readback = 1;
        } else if (!strcmp(argv[i], "--skip-copy")) {
            opt.skip_copy = 1;
        } else if (!strncmp(argv[i], "--require-tuple=", 16)) {
            unsigned w = 0, h = 0, hz = 0;
            if (sscanf(argv[i] + 16, "%ux%u@%u", &w, &h, &hz) != 3 || !w || !h || !hz) {
                say("usage.error=--require-tuple=WxH@HZ");
                return 2;
            }
            opt.require_tuple = 1;
            opt.require_width = w;
            opt.require_height = h;
            opt.require_hz = hz;
        } else if (!strcmp(argv[i], "--list-modes")) {
            opt.list_modes = 1;
        } else if (!strcmp(argv[i], "--gpu-only")) {
            opt.gpu_only = 1;
        } else if (!strcmp(argv[i], "--help") || !strcmp(argv[i], "-h")) {
            say("usage: pc_display [--size=WxH] [--require-tuple=WxH@HZ] [--corrupt-readback] [--skip-copy] "
                "[--list-modes] [--gpu-only]");
            return 0;
        } else {
            say("usage.error=unknown_argument:%s", argv[i]);
            return 2;
        }
    }

    say("# pc_display probe, ReTri %s", PC_PROBE_VERSION);
    say("probe=pc_display");
    say("probe.version=%s", PC_PROBE_VERSION);
    say("probe.kind=prototype-offscreen-readback");
    say("probe.os=windows-x64");
    say("probe.physical_test=not_done");
    say("probe.physical_test.reason=offscreen-only;no_mode_switch;no_7680x4320@240_output_claimed");

    if (opt.gpu_only) {
        say("display.enumerated=skipped_by_option");
    } else {
        enumerate_displays(opt.list_modes);
    }

    if (opt.require_tuple) {
        if (opt.gpu_only) {
            say("usage.error=--require-tuple needs display enumeration");
            return 2;
        }
        int present = display_has_tuple(opt.require_width, opt.require_height, opt.require_hz);
        say("display.required.tuple=%ux%u@%u", opt.require_width, opt.require_height, opt.require_hz);
        say("display.required.present=%d", present);
        say("display.required.source=enumerated");
        if (!present) {
            say("result=UNSUPPORTED_TUPLE");
            return 3;
        }
    }

    int status = run_probe(&opt);
    if (status == 0) say("result=PASS");
    else if (status == 1) say("result=FAIL");
    else say("result=SETUP_FAILED");
    return status;
}
