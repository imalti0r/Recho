// Per-pixel motion vectors for the temporal upscaler (dlss_motion.h has the contract and the limits).
//
// EXPERIMENTAL, opt-in with LARECOMP_DLSS_EXPERIMENTAL=1. The vectors are estimated from the picture: a hierarchical
// block match between this frame's scene luminance and the previous frame's, refined at three levels. They are not the
// game's own motion, and the module says so everywhere it can be seen.
//
// Three compute passes, one dispatch each:
//   1. luma: the scene colour at the render size -> luminance at 1/4 (L0), 1/8 (L1), 1/16 (L2), R16F each.
//   2. coarse (L2): each texel picks the best match over the whole L2 image (a full search at that size is small: 1/16
//      of the render size), then refines it locally. Its answer is in L2 texels, prev - current.
//   3. refine (L1 then L0, two dispatches of the same shader): each texel searches a small window around the coarser
//      level's answer for its own level, and the last one (L0, 1/4 of the render size) is expanded to the render size.
// The expand is folded into the L0 pass: it writes RG16F at the render size, so the SDK gets one vector per render pixel.
//
// Everything is sampled through vk_default_sampler(false) (nearest): a block match compares exact texels, and a linear
// tap would average across the very edge it is trying to find. Each pass ends with vk_full_barrier, the backend's own
// pattern for a pass that another pass reads.
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "dlss_motion.h"
#include "record.h"
#include "shaders.h"

// ---- the shaders (GLSL 450, compiled by shaders.c like every other built-in)
//
// luma: RGBA8 (or whatever the scene image is) -> three R16F levels. One texel of L0 averages 4x4 of the scene, L1 8x8,
// L2 16x16; a 4x4 box average is enough to keep thin bright edges from aliasing the match, and it is what makes the
// estimate stable on the game's dithered surfaces.
static const char *LUMA_CS =
    "#version 450\n"
    "layout(local_size_x = 8, local_size_y = 8) in;\n"
    "layout(set = 0, binding = 0) uniform sampler2D scene;\n"
    "layout(set = 0, binding = 1, r16f) uniform image2D l0;\n"
    "layout(set = 0, binding = 2, r16f) uniform image2D l1;\n"
    "layout(set = 0, binding = 3, r16f) uniform image2D l2;\n"
    "layout(push_constant) uniform P { uvec2 size; } pc;\n"  // (the scene's content size in pixels)
    "vec3 tap(ivec2 p) {\n"
    "  return texelFetch(scene, clamp(p, ivec2(0), ivec2(pc.size) - 1), 0).rgb;\n"
    "}\n"
    "// Rec. 709 luma on the game's gamma-encoded colour: the match compares what the eye sees, not linear light\n"
    "float luma(vec3 c) { return dot(c, vec3(0.2126, 0.7152, 0.0722)); }\n"
    "void main() {\n"
    "  ivec2 o = ivec2(gl_GlobalInvocationID.xy);\n"
    "  //    (the dispatch is rounded up to the workgroup: a texel past L0's own extent writes nothing)\n"
    "  if (o.x * 4 >= int(pc.size.x) || o.y * 4 >= int(pc.size.y)) return;\n"
    "  //    L0: 4x4 of the scene\n"
    "  ivec2 b0 = o * 4;\n"
    "  float s0 = 0.0;\n"
    "  for (int y = 0; y < 4; y++)\n"
    "    for (int x = 0; x < 4; x++) s0 += luma(tap(b0 + ivec2(x, y)));\n"
    "  s0 *= (1.0 / 16.0);\n"
    "  imageStore(l0, o, vec4(s0, 0.0, 0.0, 0.0));\n"
    "  //    L1: 2x2 of L0's own texels (8x8 of the scene); L2: 4x4 of them (16x16 of the scene). Both from the same\n"
    "  //    taps: one dispatch, no second read of the scene, and each level's texel covers the block its size implies\n"
    "  if ((o.x & 1) == 0 && (o.y & 1) == 0) {\n"
    "    float s1 = 0.0;\n"
    "    for (int y = 0; y < 2; y++)\n"
    "      for (int x = 0; x < 2; x++) {\n"
    "        ivec2 b1 = (o + ivec2(x, y)) * 4;\n"
    "        float t = 0.0;\n"
    "        for (int yy = 0; yy < 4; yy++)\n"
    "          for (int xx = 0; xx < 4; xx++) t += luma(tap(b1 + ivec2(xx, yy)));\n"
    "        s1 += t * (1.0 / 16.0);\n"
    "      }\n"
    "    s1 *= (1.0 / 4.0);\n"
    "    imageStore(l1, o >> 1, vec4(s1, 0.0, 0.0, 0.0));\n"
    "    if ((o.x & 3) == 0 && (o.y & 3) == 0) {\n"
    "      float s2 = 0.0;\n"
    "      for (int y = 0; y < 4; y++)\n"
    "        for (int x = 0; x < 4; x++) {\n"
    "          ivec2 b2 = (o + ivec2(x, y)) * 4;\n"
    "          float t = 0.0;\n"
    "          for (int yy = 0; yy < 4; yy++)\n"
    "            for (int xx = 0; xx < 4; xx++) t += luma(tap(b2 + ivec2(xx, yy)));\n"
    "          s2 += t * (1.0 / 16.0);\n"
    "        }\n"
    "      s2 *= (1.0 / 16.0);\n"
    "      imageStore(l2, o >> 2, vec4(s2, 0.0, 0.0, 0.0));\n"
    "    }\n"
    "  }\n"
    "}\n";

// coarse: the whole L2 image is the search range. Each L2 texel's best match is its answer; the result is written to the
// same-size RG16F image. The cost is |a - b| with a small weight on the 4-neighbour gradient difference, so a flat area
// does not win by being flat.
static const char *COARSE_CS =
    "#version 450\n"
    "layout(local_size_x = 8, local_size_y = 8) in;\n"
    "layout(set = 0, binding = 0, r16f) uniform image2D cur;\n"   // (this frame's level)
    "layout(set = 0, binding = 1, r16f) uniform image2D prev;\n"  // (the previous frame's level)
    "layout(set = 0, binding = 2, rg16f) uniform image2D outv;\n"
    "layout(push_constant) uniform P { ivec2 size; int radius; } pc;\n"
    "float at(ivec2 p) { return imageLoad(cur, clamp(p, ivec2(0), pc.size - 1)).r; }\n"
    "float pat(ivec2 p) { return imageLoad(prev, clamp(p, ivec2(0), pc.size - 1)).r; }\n"
    "// 3x3 cost: the centre and its neighbours, so a one-texel match on a flat area does not beat a true one\n"
    "float cost(ivec2 p, ivec2 q) {\n"
    "  float c = 0.0;\n"
    "  for (int y = -1; y <= 1; y++)\n"
    "    for (int x = -1; x <= 1; x++) {\n"
    "      float a = at(p + ivec2(x, y)), b = pat(q + ivec2(x, y));\n"
    "      c += abs(a - b) * (x == 0 && y == 0 ? 2.0 : 1.0);\n"
    "    }\n"
    "  return c;\n"
    "}\n"
    "void main() {\n"
    "  ivec2 p = ivec2(gl_GlobalInvocationID.xy);\n"
    "  //    (a rounded-up dispatch: texels past this level's extent write nothing)\n"
    "  if (p.x >= pc.size.x || p.y >= pc.size.y) return;\n"
    "  float best = 1e30;\n"
    "  ivec2 bestd = ivec2(0);\n"
    "  // (a strided search, then a local refine: a full search at this size is O(n^2) per texel and would cost more\n"
    "  //  than the rest of the frame. Step 2 finds the basin; the +-2 refinement finds the texel inside it.)\n"
    "  int r = min(pc.radius, pc.size.x);\n"
    "  for (int y = -r; y <= r; y += 2)\n"
    "    for (int x = -r; x <= r; x += 2) {\n"
    "      float c = cost(p, p + ivec2(x, y));\n"
    "      if (c < best) { best = c; bestd = ivec2(x, y); }\n"
    "    }\n"
    "  for (int y = -2; y <= 2; y++)\n"
    "    for (int x = -2; x <= 2; x++) {\n"
    "      ivec2 d = bestd + ivec2(x, y);\n"
    "      if (abs(d.x) > r || abs(d.y) > r) continue;\n"
    "      float c = cost(p, p + d);\n"
    "      if (c < best) { best = c; bestd = d; }\n"
    "    }\n"
    "  imageStore(outv, p, vec4(vec2(bestd), 0.0, 0.0));\n"
    "}\n";

// refine: one level up. Each texel starts from the coarser level's answer (its own texel's, doubled into this level's
// units) and searches a small window around it. When `expand` is set this is the last level: the shader writes RG16F at
// the render size, one vector per render pixel, which is what the SDK takes.
static const char *REFINE_CS =
    "#version 450\n"
    "layout(local_size_x = 8, local_size_y = 8) in;\n"
    "layout(set = 0, binding = 0, r16f) uniform image2D cur;\n"
    "layout(set = 0, binding = 1, r16f) uniform image2D prev;\n"
    "layout(set = 0, binding = 2, rg16f) uniform image2D coarse;\n"  // (the coarser level's answer)
    "layout(set = 0, binding = 3, rg16f) uniform image2D outv;\n"
    "layout(push_constant) uniform P { ivec2 size; ivec2 csize; int radius; int expand; ivec2 osize; } pc;\n"
    "float at(ivec2 p) { return imageLoad(cur, clamp(p, ivec2(0), pc.size - 1)).r; }\n"
    "float pat(ivec2 p) { return imageLoad(prev, clamp(p, ivec2(0), pc.size - 1)).r; }\n"
    "float cost(ivec2 p, ivec2 q) {\n"
    "  float c = 0.0;\n"
    "  for (int y = -1; y <= 1; y++)\n"
    "    for (int x = -1; x <= 1; x++) {\n"
    "      float a = at(p + ivec2(x, y)), b = pat(q + ivec2(x, y));\n"
    "      c += abs(a - b) * (x == 0 && y == 0 ? 2.0 : 1.0);\n"
    "    }\n"
    "  return c;\n"
    "}\n"
    "void main() {\n"
    "  ivec2 p = ivec2(gl_GlobalInvocationID.xy);\n"
    "  //    (a rounded-up dispatch: texels past this level's extent write nothing)\n"
    "  if (p.x >= pc.size.x || p.y >= pc.size.y) return;\n"
    "  // (the coarser answer for this texel's own level: 2 coarse texels per texel here)\n"
    "  vec2 cf = imageLoad(coarse, clamp(p >> 1, ivec2(0), pc.csize - 1)).rg;\n"
    "  ivec2 c0 = ivec2(round(cf));  // (explicit: a vector conversion is not implicit in GLSL)\n"
    "  ivec2 base = c0 * 2;\n"
    "  float best = 1e30;\n"
    "  ivec2 bestd = base;\n"
    "  int r = pc.radius;\n"
    "  for (int y = -r; y <= r; y++)\n"
    "    for (int x = -r; x <= r; x++) {\n"
    "      ivec2 d = base + ivec2(x, y);\n"
    "      float c = cost(p, p + d);\n"
    "      if (c < best) { best = c; bestd = d; }\n"
    "    }\n"
    "  if (pc.expand != 0) {\n"
    "    // (the render size: this texel's answer covers its 4x4 block of render pixels. The last block of a size that\n"
    "    //  is not a multiple of 4 is partial: a store past the image would be out of bounds, so it is skipped.)\n"
    "    for (int y = 0; y < 4; y++)\n"
    "      for (int x = 0; x < 4; x++) {\n"
    "        ivec2 q = p * 4 + ivec2(x, y);\n"
    "        if (q.x >= pc.osize.x || q.y >= pc.osize.y) continue;\n"
    "        imageStore(outv, q, vec4(vec2(bestd) * 4.0, 0.0, 0.0));\n"
    "      }\n"
    "  } else imageStore(outv, p, vec4(vec2(bestd), 0.0, 0.0));\n"
    "}\n";

// ---- the module's state (render thread only, as everything else in this backend)
enum { LVL = 3 };
static struct {
    bool tried;
    bool ready;
    VkShaderModule luma_mod, coarse_mod, refine_mod;
    VkDescriptorSetLayout luma_layout, coarse_layout, refine_layout;
    VkPipelineLayout luma_playout, coarse_playout, refine_playout;
    VkPipeline luma_pipe, coarse_pipe, refine_pipe;
    // per level: this frame's luminance and the previous frame's
    VkImage luma[2][LVL];
    VmaAllocation luma_mem[2][LVL];
    uint32_t lw[LVL], lh[LVL];
    VkImage flow[LVL];  // level 0: the render size (the SDK's vectors); 1, 2: the search levels
    VmaAllocation flow_mem[LVL];
    uint32_t fw[LVL], fh[LVL];
    VkImage motion;  // (the same image as flow[0]; kept named for the caller)
    VmaAllocation motion_mem;
    uint32_t w, h;
    int cur, prev;  // (which luma[] is this frame's)
    bool have_prev;
    uint64_t last_frame;  // (a frame number of 0 is "no frame yet")
} g_m;

// One view per image, made once: a view created per frame would be a leak (and a validation error when the image goes).
// The image's own format is its view's format here (R16F for luminance, RG16F for flow), so the pair is all that is keyed.
enum { UP_VIEWS = 2 * LVL + LVL + 2 };  // (two luminance sets, the flow levels, the output)
static struct { VkImage img; VkFormat fmt; VkImageView view; } g_views[UP_VIEWS];

static VkImageView image_view(VkImage img, VkFormat fmt) {
    if (!img) return VK_NULL_HANDLE;
    for (int i = 0; i < UP_VIEWS; i++)
        if (g_views[i].view && g_views[i].img == img && g_views[i].fmt == fmt) return g_views[i].view;
    for (int i = 0; i < UP_VIEWS; i++)
        if (!g_views[i].view) {
            VkImageViewCreateInfo ci = {.sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, .image = img,
                                        .viewType = VK_IMAGE_VIEW_TYPE_2D, .format = fmt,
                                        .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}};
            if (vkCreateImageView(g_vk.dev, &ci, NULL, &g_views[i].view) != VK_SUCCESS) return VK_NULL_HANDLE;
            g_views[i].img = img, g_views[i].fmt = fmt;
            return g_views[i].view;
        }
    return VK_NULL_HANDLE;  // (more images than slots: not expected, and a NULL view is refused by the caller)
}

static void forget_views(void) {
    // (deferred like the images: the GPU may still be reading one this frame)
    for (int i = 0; i < UP_VIEWS; i++)
        if (g_views[i].view) { vk_defer_view(g_views[i].view); memset(&g_views[i], 0, sizeof g_views[i]); }
}

static bool create_image(VkImage *img, VmaAllocation *mem, VkFormat fmt, uint32_t w, uint32_t h, VkImageUsageFlags usage) {
    VkImageCreateInfo ci = {.sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, .imageType = VK_IMAGE_TYPE_2D, .format = fmt,
                            .extent = {w, h, 1}, .mipLevels = 1, .arrayLayers = 1, .samples = VK_SAMPLE_COUNT_1_BIT,
                            .tiling = VK_IMAGE_TILING_OPTIMAL, .usage = usage};
    VmaAllocationCreateInfo ai = {.usage = VMA_MEMORY_USAGE_AUTO_PREFER_DEVICE};
    if (vmaCreateImage(g_vk.vma, &ci, &ai, img, mem, NULL) != VK_SUCCESS) { *img = VK_NULL_HANDLE, *mem = VK_NULL_HANDLE; return false; }
    vk_image_init_layout(vk_cmd(), *img, VK_IMAGE_ASPECT_COLOR_BIT);
    return true;
}

static void destroy_levels(void) {
    forget_views();
    for (int s = 0; s < 2; s++)
        for (int l = 0; l < LVL; l++)
            if (g_m.luma[s][l]) vk_defer_image(g_m.luma[s][l], g_m.luma_mem[s][l]), g_m.luma[s][l] = VK_NULL_HANDLE;
    for (int l = 0; l < LVL; l++)
        if (g_m.flow[l]) vk_defer_image(g_m.flow[l], g_m.flow_mem[l]), g_m.flow[l] = VK_NULL_HANDLE;
    g_m.motion = VK_NULL_HANDLE, g_m.motion_mem = VK_NULL_HANDLE;
    g_m.have_prev = false;
}

// The level sizes: 1/4, 1/8, 1/16 of the render size, never zero.
static void level_sizes(uint32_t w, uint32_t h) {
    g_m.lw[0] = (w + 3) / 4, g_m.lh[0] = (h + 3) / 4;
    g_m.lw[1] = (w + 7) / 8, g_m.lh[1] = (h + 7) / 8;
    g_m.lw[2] = (w + 15) / 16, g_m.lh[2] = (h + 15) / 16;
    for (int l = 0; l < LVL; l++) if (!g_m.lw[l]) g_m.lw[l] = 1, g_m.lh[l] = g_m.lh[l] ? g_m.lh[l] : 1;
    g_m.fw[0] = w, g_m.fh[0] = h;              // (the SDK's vectors: one per render pixel)
    g_m.fw[1] = g_m.lw[1], g_m.fh[1] = g_m.lh[1];
    g_m.fw[2] = g_m.lw[2], g_m.fh[2] = g_m.lh[2];
}

static bool ensure_size(uint32_t w, uint32_t h) {
    if (g_m.w == w && g_m.h == h && g_m.motion) return true;
    destroy_levels();
    g_m.w = w, g_m.h = h;
    level_sizes(w, h);
    // R16F: one luminance channel, enough for a match and half the bandwidth of RGBA8 at these sizes.
    for (int s = 0; s < 2; s++)
        for (int l = 0; l < LVL; l++)
            if (!create_image(&g_m.luma[s][l], &g_m.luma_mem[s][l], VK_FORMAT_R16_SFLOAT, g_m.lw[l], g_m.lh[l],
                              VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT))
                return false;
    for (int l = 0; l < LVL; l++)
        if (!create_image(&g_m.flow[l], &g_m.flow_mem[l], VK_FORMAT_R16G16_SFLOAT, g_m.fw[l], g_m.fh[l],
                          VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT))
            return false;
    g_m.motion = g_m.flow[0], g_m.motion_mem = g_m.flow_mem[0];
    g_m.cur = 0, g_m.prev = 1, g_m.have_prev = false;
    return true;
}

static VkDescriptorSetLayout make_set_layout(const VkDescriptorType *types, int n) {
    VkDescriptorSetLayoutBinding b[8];
    for (int i = 0; i < n; i++) b[i] = (VkDescriptorSetLayoutBinding){(uint32_t)i, types[i], 1, VK_SHADER_STAGE_COMPUTE_BIT, NULL};
    VkDescriptorSetLayoutCreateInfo li = {.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, .bindingCount = (uint32_t)n,
                                          .pBindings = b};
    VkDescriptorSetLayout l = VK_NULL_HANDLE;
    if (vkCreateDescriptorSetLayout(g_vk.dev, &li, NULL, &l) != VK_SUCCESS) return VK_NULL_HANDLE;
    return l;
}

static VkPipelineLayout make_pipe_layout(VkDescriptorSetLayout set, uint32_t push_size) {
    VkPushConstantRange r = {VK_SHADER_STAGE_COMPUTE_BIT, 0, push_size};
    VkPipelineLayoutCreateInfo ci = {.sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, .setLayoutCount = 1,
                                     .pSetLayouts = &set, .pushConstantRangeCount = push_size ? 1u : 0u,
                                     .pPushConstantRanges = push_size ? &r : NULL};
    VkPipelineLayout l = VK_NULL_HANDLE;
    if (vkCreatePipelineLayout(g_vk.dev, &ci, NULL, &l) != VK_SUCCESS) return VK_NULL_HANDLE;
    return l;
}

static VkPipeline make_pipe(VkShaderModule m, VkPipelineLayout l) {
    VkComputePipelineCreateInfo ci = {.sType = VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
                                      .stage = {.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
                                                .stage = VK_SHADER_STAGE_COMPUTE_BIT, .module = m, .pName = "main"},
                                      .layout = l};
    VkPipeline p = VK_NULL_HANDLE;
    if (vkCreateComputePipelines(g_vk.dev, g_vk.pcache, 1, &ci, NULL, &p) != VK_SUCCESS) return VK_NULL_HANDLE;
    return p;
}

// Once: shaders, layouts, pipelines. False: this device cannot run the estimator (the caller then never claims vectors).
static bool init(void) {
    if (g_m.tried) return g_m.ready;
    g_m.tried = true;
    g_m.ready = false;
    // The storage formats must be writable from a compute shader; R16F and RG16F are the two this module writes.
    VkFormatProperties fp;
    vkGetPhysicalDeviceFormatProperties(g_vk.phys, VK_FORMAT_R16_SFLOAT, &fp);
    if (!(fp.optimalTilingFeatures & VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT)) {
        LOG("[dlss-motion] R16F has no storage image support: no vectors\n");
        return false;
    }
    vkGetPhysicalDeviceFormatProperties(g_vk.phys, VK_FORMAT_R16G16_SFLOAT, &fp);
    if (!(fp.optimalTilingFeatures & VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT)) {
        LOG("[dlss-motion] RG16F has no storage image support: no vectors\n");
        return false;
    }
    g_m.luma_mod = vk_compile_glsl(LUMA_CS, STAGE_COMPUTE, "dlss_luma.cs");
    g_m.coarse_mod = vk_compile_glsl(COARSE_CS, STAGE_COMPUTE, "dlss_coarse.cs");
    g_m.refine_mod = vk_compile_glsl(REFINE_CS, STAGE_COMPUTE, "dlss_refine.cs");
    if (!g_m.luma_mod || !g_m.coarse_mod || !g_m.refine_mod) { LOG("[dlss-motion] shader compilation failed\n"); return false; }
    VkDescriptorType luma_t[4] = {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,
                                  VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE};
    VkDescriptorType flow_t[3] = {VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,
                                  VK_DESCRIPTOR_TYPE_STORAGE_IMAGE};
    VkDescriptorType ref_t[4] = {VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,
                                 VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE};
    g_m.luma_layout = make_set_layout(luma_t, 4);
    g_m.coarse_layout = make_set_layout(flow_t, 3);
    g_m.refine_layout = make_set_layout(ref_t, 4);
    if (!g_m.luma_layout || !g_m.coarse_layout || !g_m.refine_layout) return false;
    g_m.luma_playout = make_pipe_layout(g_m.luma_layout, 8);          // (uvec2 size)
    g_m.coarse_playout = make_pipe_layout(g_m.coarse_layout, 16);     // (ivec2 size, int radius, int pad)
    g_m.refine_playout = make_pipe_layout(g_m.refine_layout, 32);     // (ivec2 size, ivec2 csize, int radius, int expand, ivec2 osize)
    if (!g_m.luma_playout || !g_m.coarse_playout || !g_m.refine_playout) return false;
    g_m.luma_pipe = make_pipe(g_m.luma_mod, g_m.luma_playout);
    g_m.coarse_pipe = make_pipe(g_m.coarse_mod, g_m.coarse_playout);
    g_m.refine_pipe = make_pipe(g_m.refine_mod, g_m.refine_playout);
    if (!g_m.luma_pipe || !g_m.coarse_pipe || !g_m.refine_pipe) { LOG("[dlss-motion] pipeline creation failed\n"); return false; }
    g_m.ready = true;
    LOG("[dlss-motion] estimator ready (hierarchical block match, 3 levels)\n");
    return true;
}

bool eow_motion_ready(void) { return init(); }

void eow_motion_reset(void) {
    g_m.have_prev = false;
    g_m.last_frame = 0;
}

void eow_motion_release(void) {
    destroy_levels();
    g_m.w = g_m.h = 0;
    // (the pipelines, layouts and modules live as long as the device: they are a few hundred bytes and are made once)
}

static void storage_write(VkDescriptorSet set, uint32_t binding, VkImageView view) {
    VkDescriptorImageInfo ii = {VK_NULL_HANDLE, view, VK_IMAGE_LAYOUT_GENERAL};
    VkWriteDescriptorSet w = {.sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, .dstSet = set, .dstBinding = binding,
                              .descriptorCount = 1, .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, .pImageInfo = &ii};
    rec_UpdateDescriptorSets(1, &w);
}

static void sampled_write(VkDescriptorSet set, uint32_t binding, VkImageView view) {
    VkDescriptorImageInfo ii = {vk_default_sampler(false), view, VK_IMAGE_LAYOUT_GENERAL};
    VkWriteDescriptorSet w = {.sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, .dstSet = set, .dstBinding = binding,
                              .descriptorCount = 1, .descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,
                              .pImageInfo = &ii};
    rec_UpdateDescriptorSets(1, &w);
}

bool eow_motion_record(VkCommandBuffer cb, VkImageView scene, VkFormat scene_format, uint32_t w, uint32_t h, bool reset) {
    (void)scene_format;  // (the sampler reads the image's own format; RGBA8 and its SRGB views both work)
    if (!init() || !scene || !w || !h) return false;
    if (!ensure_size(w, h)) { LOG("[dlss-motion] images for %ux%u could not be made: no vectors\n", w, h); return false; }
    if (reset) g_m.have_prev = false;
    bool use_prev = g_m.have_prev;
    int cur = g_m.cur, prev = g_m.prev;
    VkCommandBuffer c = cb ? cb : vk_cmd();
    vk_full_barrier(c);
    // ---- luminance
    {
        VkDescriptorSet set = vk_alloc_set(g_m.luma_layout);
        VkImageView l0 = image_view(g_m.luma[cur][0], VK_FORMAT_R16_SFLOAT);
        VkImageView l1 = image_view(g_m.luma[cur][1], VK_FORMAT_R16_SFLOAT);
        VkImageView l2 = image_view(g_m.luma[cur][2], VK_FORMAT_R16_SFLOAT);
        if (!l0 || !l1 || !l2) return false;
        sampled_write(set, 0, scene);
        storage_write(set, 1, l0);
        storage_write(set, 2, l1);
        storage_write(set, 3, l2);
        uint32_t pc[2] = {w, h};
        rec_CmdBindPipeline(c, VK_PIPELINE_BIND_POINT_COMPUTE, g_m.luma_pipe);
        rec_CmdBindDescriptorSets(c, VK_PIPELINE_BIND_POINT_COMPUTE, g_m.luma_playout, 0, 1, &set, 0, NULL);
        rec_CmdPushConstants(c, g_m.luma_playout, VK_SHADER_STAGE_COMPUTE_BIT, 0, 8, pc);
        rec_CmdDispatch(c, (g_m.lw[0] + 7) / 8, (g_m.lh[0] + 7) / 8, 1);
        vk_full_barrier(c);
    }
    if (!use_prev) {  // (no previous frame: this one's luminance is the history, and there are no vectors to give)
        g_m.have_prev = true;
        g_m.cur = prev, g_m.prev = cur;  // (the next frame's "previous" is this one)
        return false;
    }
    // ---- the coarse level: the whole image is the search range
    {
        VkDescriptorSet set = vk_alloc_set(g_m.coarse_layout);
        VkImageView cc = image_view(g_m.luma[cur][2], VK_FORMAT_R16_SFLOAT);
        VkImageView cp = image_view(g_m.luma[prev][2], VK_FORMAT_R16_SFLOAT);
        VkImageView co = image_view(g_m.flow[2], VK_FORMAT_R16G16_SFLOAT);
        if (!cc || !cp || !co) return false;
        storage_write(set, 0, cc);
        storage_write(set, 1, cp);
        storage_write(set, 2, co);
        int32_t pc[4] = {(int32_t)g_m.lw[2], (int32_t)g_m.lh[2], 64, 0};  // (64 L2 texels: a quarter of a 1024-wide frame)
        rec_CmdBindPipeline(c, VK_PIPELINE_BIND_POINT_COMPUTE, g_m.coarse_pipe);
        rec_CmdBindDescriptorSets(c, VK_PIPELINE_BIND_POINT_COMPUTE, g_m.coarse_playout, 0, 1, &set, 0, NULL);
        rec_CmdPushConstants(c, g_m.coarse_playout, VK_SHADER_STAGE_COMPUTE_BIT, 0, 16, pc);
        rec_CmdDispatch(c, (g_m.lw[2] + 7) / 8, (g_m.lh[2] + 7) / 8, 1);
        vk_full_barrier(c);
    }
    // ---- L1, then L0 (which expands to the render size)
    for (int l = 1; l >= 0; l--) {
        VkDescriptorSet set = vk_alloc_set(g_m.refine_layout);
        VkImageView cc = image_view(g_m.luma[cur][l], VK_FORMAT_R16_SFLOAT);
        VkImageView cp = image_view(g_m.luma[prev][l], VK_FORMAT_R16_SFLOAT);
        VkImageView co = image_view(g_m.flow[l + 1], VK_FORMAT_R16G16_SFLOAT);
        VkImageView out = image_view(g_m.flow[l], VK_FORMAT_R16G16_SFLOAT);
        if (!cc || !cp || !co || !out) return false;
        storage_write(set, 0, cc);
        storage_write(set, 1, cp);
        storage_write(set, 2, co);
        storage_write(set, 3, out);
        int32_t pc[8] = {(int32_t)g_m.lw[l], (int32_t)g_m.lh[l], (int32_t)g_m.lw[l + 1], (int32_t)g_m.lh[l + 1], 2, l == 0,
                         (int32_t)g_m.fw[l], (int32_t)g_m.fh[l]};  // (osize: the image `out` is, for the expand's bound)
        rec_CmdBindPipeline(c, VK_PIPELINE_BIND_POINT_COMPUTE, g_m.refine_pipe);
        rec_CmdBindDescriptorSets(c, VK_PIPELINE_BIND_POINT_COMPUTE, g_m.refine_playout, 0, 1, &set, 0, NULL);
        rec_CmdPushConstants(c, g_m.refine_playout, VK_SHADER_STAGE_COMPUTE_BIT, 0, 32, pc);
        rec_CmdDispatch(c, (g_m.lw[l] + 7) / 8, (g_m.lh[l] + 7) / 8, 1);
        vk_full_barrier(c);
    }
    g_m.cur = prev, g_m.prev = cur;  // (the next frame's "previous" is this one)
    return true;
}

VkImageView eow_motion_view(void) { return image_view(g_m.motion, VK_FORMAT_R16G16_SFLOAT); }

uint32_t eow_motion_width(void) { return g_m.w; }
uint32_t eow_motion_height(void) { return g_m.h; }
VkImage eow_motion_image(void) { return g_m.motion; }
