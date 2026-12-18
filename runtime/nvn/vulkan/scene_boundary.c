// The scene/HUD boundary (scene_boundary.h has the API and the rules): the state a temporal upscaler reads to know
// where the finished scene ends and the game's HUD begins. No Vulkan, no allocation and no thread of its own: one
// struct, written and read by the render thread alone (the thread that translates a frame's command lists,
// runtime/nvn/rqueue.c), so nothing here takes a lock.
//
// The state is only ever learned from draws. A composite is one full-screen unblended draw whose sampled texture is
// the presented image and whose size is the scene's (sb_scene_size); the first draw into that composite's target
// afterwards is HUD. Everything carries the frame number it was learned in, and a fact of another frame is stale.
#include <string.h>

#include "scene_boundary.h"

static struct {
    bool begun;          // sb_begin_frame has run at least once
    uint64_t frame;      // the frame the facts below belong to
    SbComposite composite;
    bool hud_started;    // the first draw into composite.target after it
    struct {
        bool noted;
        uint64_t frame;  // the frame they were noted in (another frame's are stale)
        uint64_t color, depth, motion;
        bool depth_valid, motion_valid;
    } in;
} g_sb;

// Could an image of sw x sh be the scene, composited into a w x h target? The same rule mirror_scene_size() applies
// for mirror mode, kept here so the two call sites cannot drift: at least half the target's width, no wider or taller
// than it, and the aspect within 1%. The game's dynamic resolution drew busy scenes at 1536x864 and 1280x720 into a
// 1920x1080 image, so the target's own size cannot be required; the scratch draws into the window image sample a
// quarter of it or less, so half the width keeps them out. A zero extent is a draw with no image and never matches.
bool sb_scene_size(uint32_t sw, uint32_t sh, uint32_t w, uint32_t h) {
    if (!sw || !sh || !w || !h) return false;
    uint64_t a = (uint64_t)sw * h, b = (uint64_t)sh * w;
    return (uint64_t)sw * 2 >= w && sw <= w && sh <= h && (a > b ? a - b : b - a) * 100 <= (uint64_t)w * h;
}

void sb_reset(void) {
    memset(&g_sb, 0, sizeof g_sb);
}

// Every call starts the frame over: the facts learned in the last one are another frame's and must not be read as this
// one's. A caller that begins the same number twice has therefore drawn nothing of it yet (begin once, before the
// frame's draws): the second call clears the frame it began, which costs that frame's upscale rather than letting a
// stale composite pass for a fresh one.
void sb_begin_frame(uint64_t frame) {
    memset(&g_sb, 0, sizeof g_sb);
    g_sb.begun = true;
    g_sb.frame = frame;
}

void sb_note_draw(uint64_t target, uint32_t target_w, uint32_t target_h,
                  uint64_t sampled, uint32_t sampled_w, uint32_t sampled_h,
                  bool fullscreen, bool sampled_presented, bool blended) {
    if (!g_sb.begun || !target) return;  // (no frame: the draw belongs to none; no target: nothing to learn from it)
    if (g_sb.composite.confirmed) {
        // The first draw into the composite's target after it opens the HUD window: that draw and everything after it
        // is HUD, and nothing later in this frame confirms a composite again - a second full-screen effect after the
        // HUD is not the scene, and taking it for one would hand the upscaler the HUD itself.
        if (target == g_sb.composite.target) g_sb.hud_started = true;
        return;
    }
    if (blended || !fullscreen || !sampled || !sampled_presented) return;
    if (!sb_scene_size(sampled_w, sampled_h, target_w, target_h)) return;
    // The first qualifying draw of the frame is the composite. A second one is not needed: it would be into the same
    // presented target, which is the draw that opens the HUD window below.
    g_sb.composite.confirmed = true;
    g_sb.composite.frame = g_sb.frame;
    g_sb.composite.texture = sampled;
    g_sb.composite.width = sampled_w;
    g_sb.composite.height = sampled_h;
    g_sb.composite.target = target;
}

void sb_note_frame_inputs(uint64_t color_frame, uint64_t depth_frame, uint64_t motion_frame,
                          bool depth_valid, bool motion_valid) {
    if (!g_sb.begun) return;  // (inputs before any frame belong to no frame: ignored, as a draw is)
    g_sb.in.noted = true;
    g_sb.in.frame = g_sb.frame;
    g_sb.in.color = color_frame;
    g_sb.in.depth = depth_frame;
    g_sb.in.motion = motion_frame;
    g_sb.in.depth_valid = depth_valid;
    g_sb.in.motion_valid = motion_valid;
}

SbComposite sb_composite(void) {
    SbComposite c;
    memset(&c, 0, sizeof c);
    // A composite of another frame is not this frame's: sb_begin_frame clears it, and this guard keeps a caller that
    // reads before beginning a frame from seeing the last frame's scene as this one's.
    if (g_sb.begun && g_sb.composite.confirmed && g_sb.composite.frame == g_sb.frame) c = g_sb.composite;
    return c;
}

bool sb_scene_composite_confirmed(void) {
    return sb_composite().confirmed;
}

bool sb_hud_started(void) {
    // HUD can only follow a composite of this frame, and sb_begin_frame clears both together.
    return sb_scene_composite_confirmed() && g_sb.hud_started;
}

// The frame's data is usable: a composite of this frame, inputs noted for it, and depth and motion that are this
// frame's own. Every fact carries its frame, so a frame begun after the facts were learned reads as stale rather than
// reusing them - the same mistake a whole-frame depth copy makes when its pointer outlives its contents.
bool sb_frame_valid_for_temporal(void) {
    if (!g_sb.begun || !g_sb.composite.confirmed || g_sb.composite.frame != g_sb.frame) return false;
    if (!g_sb.in.noted || g_sb.in.frame != g_sb.frame) return false;
    if (g_sb.in.color != g_sb.frame) return false;  // (the scene image is this frame's, not the one before it)
    if (!g_sb.in.depth_valid || g_sb.in.depth != g_sb.in.color) return false;
    if (!g_sb.in.motion_valid || g_sb.in.motion != g_sb.in.color) return false;
    return true;
}
