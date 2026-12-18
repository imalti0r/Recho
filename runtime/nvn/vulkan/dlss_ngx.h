// NVIDIA DLSS Super Resolution through NGX, for the Vulkan backend (Windows).
//
// This is the small C ABI between the renderer and the DLSS binding: one struct in, one verdict out, plus a status
// string for the log and the settings page. The binding (dlss_ngx.cpp) is optional - a build without the NGX SDK
// compiles a fallback that answers "no" and says why - so the caller never needs to know which one it got.
//
// Contracts the caller keeps (docs/pc-upscaling-zh.md, "资源、布局与同步"):
//   - inputs are sampled in VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL, depth in DEPTH_STENCIL_READ_ONLY_OPTIMAL (or
//     SHADER_READ_ONLY_OPTIMAL for a depth format with no stencil aspect), the output is GENERAL with storage usage;
//   - the caller does the transitions and the barriers; this file records work into `cmd` and nothing else;
//   - motion is in render pixels, previous minus current, not normalised and not output-scaled;
//   - jitter is in render pixels and is handed to the SDK exactly once (the projection already carries it).
//
// Everything here runs on the render thread; eow_dlss_shutdown is the one call that wants the device idle.
#pragma once
#include <stdbool.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
#include <vulkan/vulkan.h>

// One frame's inputs. `frame` identifies the colour frame: the binding drops its history when the extents change,
// when `reset` is set, or when the caller's frame number does not follow the last one it saw.
typedef struct EowDlssFrame {
    VkInstance instance;
    VkPhysicalDevice physical;
    VkDevice device;
    VkCommandBuffer cmd;
    VkImage color, depth, motion, output;
    VkImageView color_view, depth_view, motion_view, output_view;
    VkFormat color_format, depth_format, motion_format, output_format;
    uint32_t width, height, out_width, out_height;
    uint64_t frame;
    float jitter_x, jitter_y;
    bool reset, depth_inverted;
    // The DLSS quality the player chose (settings.h DLSSQ_*: 0 auto - the extents' ratio decides; 1 DLAA; 2 quality;
    // 3 balanced; 4 performance; 5 ultra performance). Creation-time: a change recreates the feature.
    int quality;
} EowDlssFrame;

// Runs one frame through DLSS SR. True when DLSS wrote `output`; false when it did not, and eow_dlss_status() names
// the input, dependency or capability that was missing. Safe with a NULL frame, and safe to call every frame.
bool eow_dlss_evaluate(const EowDlssFrame *f);

// Releases the feature, the parameter maps and the SDK. Call with the device idle, before the device is destroyed.
// Safe to call more than once, and safe in a build without the SDK.
void eow_dlss_shutdown(void);

// One line for the log and the menu: "ready", "not built", "no runtime", "unsupported", "failed: ...". Never NULL
// (it goes straight into a format string), and valid until the next call on this thread.
const char *eow_dlss_status(void);

#ifdef __cplusplus
}
#endif
