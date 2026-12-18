// Per-pixel motion vectors for the temporal upscaler, estimated on the GPU from the game's own scene images
// (runtime/nvn/vulkan/dlss_motion.c). EXPERIMENTAL: only reached with LARECOMP_DLSS_EXPERIMENTAL=1.
//
// What this is, and what it is not. The game's NVN stream has no velocity source, so the vectors here are an estimate:
// a hierarchical block match between this frame's scene luminance and the previous frame's, refined at three levels.
// They are this frame's own vectors of this frame's pixels, in render pixels, prev - current, which is the contract
// dlss_ngx.h asks for - but they are an estimate from the picture, not the game's own motion. Fast rotation, thin
// geometry, large flat areas and disocclusion all produce errors, and a temporal upscaler will show them as smearing
// where the match was wrong. That is why the whole path is opt-in and off by default.
//
// The levels: luminance at 1/4 (L0), 1/8 (L1) and 1/16 (L2) of the render size. L2 is searched over its whole range,
// L1 and L0 only around the coarse answer, so the cost stays bounded and large motion still resolves. The result is
// written at the render size for the SDK.
//
// History: the previous frame's luminance pyramid is kept in this module. A reset (first frame, a cut, a resize, a mode
// change) throws it away, and the next frame reports "no history" so the caller does not submit a frame whose vectors
// would be measured against the wrong image.
#pragma once
#include <stdbool.h>
#include <stdint.h>

#include "vk.h"

// Is the motion estimator usable on this device (the storage formats it needs)? False: the caller never claims vectors.
bool eow_motion_ready(void);

// Record this frame's luminance and flow. scene: this frame's scene colour (the pre-HUD composite's source), sampled.
// w x h: its content size in pixels (the render size). reset: throw the previous frame away and report no history.
// Returns true when `motion` holds this frame's vectors (both frames were available); false on the first frame after a
// reset or when the images could not be made.
bool eow_motion_record(VkCommandBuffer cb, VkImageView scene, VkFormat scene_format, uint32_t w, uint32_t h, bool reset);

// This frame's vectors: RG16F at the render size, in render pixels, prev - current. Valid after eow_motion_record
// returned true; the image is in VK_IMAGE_LAYOUT_GENERAL.
VkImageView eow_motion_view(void);
VkImage eow_motion_image(void);  // (the image behind that view: the SDK's struct wants both)
uint32_t eow_motion_width(void);
uint32_t eow_motion_height(void);

// Forget the previous frame's luminance (a resize, a mode change, a device loss). The next record reports no history.
void eow_motion_reset(void);

// Drop every image and pipeline (the device is going away; call with the device idle).
void eow_motion_release(void);
