// The scene/HUD boundary a temporal upscaler runs on: where the game composites its finished scene into the window
// image, and where its HUD starts on top of it. A temporal upscaler has to run between the two - handed the HUD, it
// smears it; with no confirmed composite, the frame has no scene image to upscale at all.
//
// The renderer guesses that composite today: mirror_scene_size() (runtime/hle/mirror.c) plus the test in exec.c's
// draw_. The guess is good enough to mirror the world and wrong often enough to cost a picture: the pause screen's
// blurred 192x108 backdrop, a dynamic-resolution target of another size and an unblended full-screen effect each hit
// or miss it. So the boundary is explicit state, learned from the draws themselves:
//
//   sb_begin_frame(frame)             once per frame, before its draws
//   sb_note_draw(...)                 once per draw
//   sb_note_frame_inputs(...)         once per frame: the colour, depth and motion frame numbers
//   sb_scene_composite_confirmed()    after the draws: was a composite confirmed, and of what (sb_composite)
//   sb_hud_started()                  after the draws: has the first HUD draw happened
//   sb_frame_valid_for_temporal()     after the draws: may a temporal upscaler run on this frame
//   sb_reset()                        a resize, a render-scale change or a mode change
//
// The rules (docs/pc-upscaling-zh.md, "场景合成与 HUD 的边界"):
//   - a composite is one full-screen unblended draw whose sampled texture is the presented one and whose size is the
//     scene's: sb_scene_size, the rule mirror_scene_size() has always used, kept here so both call sites agree;
//   - the first draw into the composite's target after it is HUD, and no later draw in the frame confirms a composite
//     (a second full-screen effect after the HUD is not a scene);
//   - a frame with no confirmed composite is never valid for temporal;
//   - every fact carries the frame it was learned in, and a fact of another frame is stale and makes the frame invalid.
//
// The state is one struct in scene_boundary.c: no Vulkan, no allocation, no thread of its own. It is written and read
// only by the render thread (the one that translates a frame's command lists, runtime/nvn/rqueue.c). This round only
// observes and reports; nothing here changes what is drawn.
#pragma once
#include <stdbool.h>
#include <stdint.h>

// Could an image of sw x sh be the scene, composited into a w x h target? At least half the target's width, no wider
// or taller than it, and its aspect within 1% (the game's dynamic resolution rendered busy scenes at 1536x864 and
// 1280x720 into a 1920x1080 image; the scratch draws into the window image sample a quarter of it or less).
// A zero extent is never the scene: it is a draw with no image, whatever its other flags say.
bool sb_scene_size(uint32_t sw, uint32_t sh, uint32_t w, uint32_t h);

// Begin the frame whose draws follow. Call it once, before the frame's draws: every call starts the frame over, so a
// second call for the same number clears what the first one's draws taught (that frame then has no composite, which
// costs it the upscale rather than letting another frame's composite pass for its own).
void sb_begin_frame(uint64_t frame);

// One draw, as the renderer knows it before it is recorded. target: the texture drawn into (the caller's identity for
// it, e.g. the guest texture id); target_w/h: its size. sampled: the texture the draw's first fragment texture slot
// samples, when the draw is one full-screen sample of it (0 when there is none); sampled_w/h: that texture's size.
// fullscreen: the draw covers the whole target unclipped. sampled_presented: the sampled texture is the image being
// presented to the window (exec.c's renderer_texture_presented), which is what makes a sample of it the scene rather
// than a scratch effect. blended: blending or depth testing is on, so the draw is not a plain overwrite. Draws before
// sb_begin_frame are ignored: they belong to no frame.
void sb_note_draw(uint64_t target, uint32_t target_w, uint32_t target_h,
                  uint64_t sampled, uint32_t sampled_w, uint32_t sampled_h,
                  bool fullscreen, bool sampled_presented, bool blended);

// This frame's inputs, once per frame (the last call wins). color_frame is the frame the finished scene image belongs
// to and has to be the frame sb_begin_frame began for the frame to be valid; depth_frame/motion_frame are the frame
// numbers of the depth and motion images the caller would hand an upscaler, and depth_valid/motion_valid say whether
// they are trusted at all (barriers, unit and sign of the vectors). Before sb_begin_frame they belong to no frame and
// are ignored, as a draw is.
void sb_note_frame_inputs(uint64_t color_frame, uint64_t depth_frame, uint64_t motion_frame,
                          bool depth_valid, bool motion_valid);

// The composite confirmed in this frame: which texture was composited, its size, the frame it was learned in, and the
// target it went into. All zero when this frame has none.
typedef struct {
    bool confirmed;
    uint64_t frame;    // the frame number it was learned in
    uint64_t texture;  // the sampled scene image's identity
    uint32_t width, height;
    uint64_t target;   // the texture the composite was drawn into
} SbComposite;

SbComposite sb_composite(void);
bool sb_scene_composite_confirmed(void);  // (sb_composite().confirmed)

// Has the first draw into the composite's target happened this frame? That draw and everything after it is HUD, so the
// upscaler's window (confirmed composite, HUD not yet drawn) has closed: a caller that submits at the boundary itself
// submits before this is true.
bool sb_hud_started(void);

// May a temporal upscaler run on this frame? True only with a composite confirmed in this frame, inputs noted for it,
// and this frame's depth and motion: valid, and both of the colour image's frame number. A frame with no confirmed
// composite, a frame with no inputs noted, or a fact of another frame is never valid. (The HUD's start is
// sb_hud_started's answer, not this one: this says whether the frame's data is usable, that says whether the window to
// submit in is still open.)
bool sb_frame_valid_for_temporal(void);

// Forget everything: a resize, a render-scale change or an upscaler mode change. The next frame starts over.
void sb_reset(void);
