// The scene/HUD boundary (runtime/nvn/vulkan/scene_boundary.c) against the rules it follows: no Vulkan, no GPU, no
// game files. Build + run: tools/test_scene_boundary.py (prints one line per case, exits non-zero when one fails).
//
// Each case is a frame the game draws, written down as sb_note_draw calls: the composite into the window image, the
// HUD on top of it, and the frames that must not be taken for a scene. Nothing here is a hardware test or a game
// result: the module is state, and these are the states the renderer will hand it.
#include <stdio.h>

#include "nvn/vulkan/scene_boundary.h"

static int g_fail, g_before;
static const char *g_case;

static void case_begin(const char *name) {
    g_case = name;
    g_before = g_fail;
    sb_reset();
}

static void case_end(void) {
    if (g_fail == g_before) printf("ok   %s\n", g_case);
    else printf("FAIL %s\n", g_case);
}

static void check(int condition, const char *what) {
    if (condition) return;
    printf("     %s: %s\n", g_case, what);
    g_fail++;
}

// The window image: 1920x1080, presented, drawn into with texture id 10.
#define WINDOW 10
#define WINDOW_W 1920
#define WINDOW_H 1080
// The scene image: 1920x1080 (or the dynamic resolution's 1280x720), texture id 20.
#define SCENE 20
// The pause screen's blurred backdrop: 192x108, texture id 30.
#define BACKDROP 30
// A full-screen effect's own target, texture id 40.
#define EFFECT 40

// The game's composite: unblended, full-screen, sampling the presented scene image into the window image.
static void composite(uint32_t sw, uint32_t sh) {
    sb_note_draw(WINDOW, WINDOW_W, WINDOW_H, SCENE, sw, sh, true, true, false);
}

// A HUD draw: blended, into the window image, of some other texture.
static void hud(void) {
    sb_note_draw(WINDOW, WINDOW_W, WINDOW_H, 0, 0, 0, false, false, true);
}

// A full-screen unblended effect into its own target, sampling its own scratch image (not the presented one).
static void effect(uint64_t target, uint32_t w, uint32_t h, uint64_t sampled, uint32_t sw, uint32_t sh) {
    sb_note_draw(target, w, h, sampled, sw, sh, true, false, false);
}

// This frame's inputs, all of it: colour, depth and motion of `frame`.
static void inputs(uint64_t frame) {
    sb_note_frame_inputs(frame, frame, frame, true, true);
}

static void scene_size(void) {
    // (the window image, its own size and a dynamic-resolution one)
    check(sb_scene_size(1920, 1080, 1920, 1080), "the window's own size");
    check(sb_scene_size(1280, 720, 1920, 1080), "dynamic resolution's 1280x720");
    check(sb_scene_size(1536, 864, 1920, 1080), "dynamic resolution's 1536x864");
    check(sb_scene_size(960, 540, 1920, 1080), "exactly half the width");
    // (the pause screen's blurred backdrop, the scratch draws' quarter size, and anything wider or taller than the
    // target)
    check(!sb_scene_size(192, 108, 1920, 1080), "the 192x108 backdrop");
    check(!sb_scene_size(480, 270, 1920, 1080), "a quarter of the width");
    check(!sb_scene_size(1920, 1080, 1280, 720), "wider than the target");
    check(!sb_scene_size(1280, 1080, 1920, 1080), "taller than the target");
    // (1%: 1280x720 into 1920x1080 is exact, 1280x722 is 0.2% off, 1280x731 is 1.02% off)
    check(sb_scene_size(1280, 722, 1920, 1080), "an aspect under 1% off");
    check(!sb_scene_size(1280, 731, 1920, 1080), "an aspect over 1% off");
    // (a draw with no image is never the scene)
    check(!sb_scene_size(0, 0, 1920, 1080), "a zero sampled extent");
    check(!sb_scene_size(1920, 1080, 0, 0), "a zero target extent");
}

static void normal_frame(void) {
    sb_begin_frame(7);
    composite(1920, 1080);
    check(sb_scene_composite_confirmed(), "the composite is confirmed");
    SbComposite c = sb_composite();
    check(c.confirmed && c.frame == 7 && c.texture == SCENE && c.width == 1920 && c.height == 1080 &&
          c.target == WINDOW, "the composite's texture, size, target and frame");
    check(!sb_hud_started(), "the HUD has not started before its first draw");
    check(!sb_frame_valid_for_temporal(), "no inputs noted yet: not valid");
    inputs(7);
    check(sb_frame_valid_for_temporal(), "a composite and this frame's inputs: valid");
    hud();
    hud();
    check(sb_hud_started(), "the first draw after the composite opens the HUD");
    check(sb_scene_composite_confirmed(), "the composite stands");
    check(sb_frame_valid_for_temporal(), "the HUD does not make the frame's data invalid");
    check(sb_composite().texture == SCENE && sb_composite().frame == 7, "the composite is still the scene's");
}

static void no_composite(void) {
    sb_begin_frame(8);
    hud();
    hud();
    check(!sb_scene_composite_confirmed(), "a frame of HUD only has no composite");
    check(!sb_hud_started(), "and no HUD window: nothing to follow");
    inputs(8);
    check(!sb_frame_valid_for_temporal(), "a frame with no composite is never valid for temporal");
    check(!sb_composite().confirmed && sb_composite().texture == 0, "the empty composite");
}

static void backdrop(void) {
    // The pause screen: its blurred 192x108 copy of the scene over the whole window is not the composite.
    sb_begin_frame(9);
    sb_note_draw(WINDOW, WINDOW_W, WINDOW_H, BACKDROP, 192, 108, true, true, false);
    check(!sb_scene_composite_confirmed(), "the pause backdrop does not confirm a composite");
    inputs(9);
    check(!sb_frame_valid_for_temporal(), "the pause screen is not a temporal frame");
    // (a blurred backdrop that is blended is refused twice over, and one sampled from a texture that is not presented
    // is no scene either)
    sb_begin_frame(10);
    sb_note_draw(WINDOW, WINDOW_W, WINDOW_H, BACKDROP, 960, 540, true, true, true);
    check(!sb_scene_composite_confirmed(), "a blended full-screen draw is not a composite");
    sb_note_draw(WINDOW, WINDOW_W, WINDOW_H, BACKDROP, 960, 540, true, false, false);
    check(!sb_scene_composite_confirmed(), "a sample of a texture that is not presented is not a composite");
    sb_note_draw(WINDOW, WINDOW_W, WINDOW_H, BACKDROP, 960, 540, false, true, false);
    check(!sb_scene_composite_confirmed(), "a draw that does not cover the target is not a composite");
    // (an untextured full-screen unblended draw has no image to be the scene; a draw with no target teaches nothing)
    sb_note_draw(WINDOW, WINDOW_W, WINDOW_H, 0, 0, 0, true, true, false);
    check(!sb_scene_composite_confirmed(), "an untextured full-screen draw is not a composite");
    sb_note_draw(0, WINDOW_W, WINDOW_H, SCENE, 1920, 1080, true, true, false);
    check(!sb_scene_composite_confirmed(), "a draw with no target is not a composite");
}

static void dynamic_resolution(void) {
    // Dynamic resolution: the scene image is smaller than the window image it is composited into.
    sb_begin_frame(11);
    composite(1280, 720);
    check(sb_scene_composite_confirmed(), "a smaller scene image into the window image is the composite");
    check(sb_composite().width == 1280 && sb_composite().height == 720, "the scene's own size, not the target's");
    inputs(11);
    check(sb_frame_valid_for_temporal(), "valid at the dynamic resolution's size");
    hud();
    check(sb_hud_started(), "the HUD follows it as ever");
}

static void effect_after_hud(void) {
    // A full-screen effect after the HUD that has a composite's own shape (unblended, into the window image, sampling
    // the presented scene image): still not a second composite.
    sb_begin_frame(12);
    composite(1920, 1080);
    hud();
    check(sb_hud_started(), "the HUD window is open");
    composite(1920, 1080);
    check(sb_hud_started(), "a composite-shaped draw after the HUD is HUD");
    check(sb_composite().texture == SCENE && sb_composite().target == WINDOW, "and does not re-confirm a composite");
    // (an effect into its own target, before or after the HUD: its sample is not the presented image, so it is no
    // scene - and it does not open the HUD window either, which is the composite's target's)
    sb_begin_frame(13);
    effect(EFFECT, WINDOW_W, WINDOW_H, SCENE, 1920, 1080);
    check(!sb_scene_composite_confirmed() && !sb_hud_started(), "an effect into its own target is not the composite");
    composite(1920, 1080);
    check(!sb_hud_started(), "a draw into another target does not open the HUD window");
    effect(EFFECT, WINDOW_W, WINDOW_H, SCENE, 1920, 1080);
    check(sb_scene_composite_confirmed() && !sb_hud_started(), "nor does one after the composite, into its own target");
    check(sb_composite().target == WINDOW, "the confirmed composite is still the window image's");
    hud();
    check(sb_hud_started(), "the HUD's own draw opens it");
}

static void frame_inputs(void) {
    // The depth of another frame: the frame is not valid, whatever the composite says.
    sb_begin_frame(14);
    composite(1920, 1080);
    sb_note_frame_inputs(14, 13, 14, true, true);
    check(!sb_frame_valid_for_temporal(), "depth of another frame");
    // (the motion's turn)
    sb_begin_frame(15);
    composite(1920, 1080);
    sb_note_frame_inputs(15, 15, 14, true, true);
    check(!sb_frame_valid_for_temporal(), "motion of another frame");
    // (the colour image's own frame has to be this frame's)
    sb_begin_frame(16);
    composite(1920, 1080);
    sb_note_frame_inputs(15, 15, 15, true, true);
    check(!sb_frame_valid_for_temporal(), "colour of another frame");
    // (an untrusted depth or motion, even of the right frame number)
    sb_begin_frame(17);
    composite(1920, 1080);
    sb_note_frame_inputs(17, 17, 17, false, true);
    check(!sb_frame_valid_for_temporal(), "an invalid depth");
    sb_begin_frame(18);
    composite(1920, 1080);
    sb_note_frame_inputs(18, 18, 18, true, false);
    check(!sb_frame_valid_for_temporal(), "invalid motion");
    // (nothing noted at all)
    sb_begin_frame(19);
    composite(1920, 1080);
    check(!sb_frame_valid_for_temporal(), "no inputs noted");
}

static void inputs_last_wins(void) {
    // A frame's inputs are noted more than once: the last call is the one the frame is judged by. A stale note in the
    // middle of the frame must not stick, and a stale one noted last must not be rescued by the good note before it.
    sb_begin_frame(40);
    composite(1920, 1080);
    inputs(40);
    check(sb_frame_valid_for_temporal(), "the frame is valid with its own inputs");
    sb_note_frame_inputs(39, 39, 39, true, true);
    check(!sb_frame_valid_for_temporal(), "a later note of another frame's inputs is the one that counts");
    inputs(40);
    check(sb_frame_valid_for_temporal(), "and the last note of this frame's inputs restores it");
    // (one fact at a time: the last note's depth and motion decide, whatever an earlier note said)
    sb_note_frame_inputs(40, 39, 39, true, true);
    check(!sb_frame_valid_for_temporal(), "the last note's depth and motion decide, not an earlier note's");
    sb_note_frame_inputs(40, 40, 39, true, true);
    check(!sb_frame_valid_for_temporal(), "motion of the frame before, noted last");
    sb_note_frame_inputs(40, 39, 40, true, true);
    check(!sb_frame_valid_for_temporal(), "depth of the frame before, noted last");
    inputs(40);
    check(sb_frame_valid_for_temporal(), "the frame's own inputs again");
    // (an untrusted pair noted last, then a trusted one: the frame has the trusted pair, and only it)
    sb_note_frame_inputs(40, 40, 40, false, false);
    check(!sb_frame_valid_for_temporal(), "untrusted depth and motion noted last");
    inputs(40);
    check(sb_frame_valid_for_temporal(), "trusted depth and motion noted last");
    // (the composite is not re-learned by any of this: the inputs are the frame's, the composite stays the one it was)
    check(sb_composite().frame == 40 && sb_composite().texture == SCENE, "the composite is still the frame's own");
}

static void frame_identity(void) {
    // The frame number is 64 bits wide. Two frames whose low 32 bits agree are still two frames: comparing only the
    // low half would take one frame's inputs for the other's, and hand the upscaler a frame's worth of the wrong data.
    const uint64_t frame = 0x0000000100000007ULL, other = 0x0000000200000007ULL;
    sb_begin_frame(frame);
    composite(1920, 1080);
    check(sb_composite().frame == frame, "the composite carries the whole 64-bit frame");
    check(sb_composite().texture == SCENE && sb_composite().target == WINDOW, "and the composite's own facts");
    // (the other frame's inputs, equal in their low 32 bits)
    sb_note_frame_inputs(other, other, other, true, true);
    check(!sb_frame_valid_for_temporal(), "inputs of a frame that agrees in the low 32 bits are another frame's");
    // (this frame's colour, the other frame's depth, then its motion)
    sb_note_frame_inputs(frame, other, frame, true, true);
    check(!sb_frame_valid_for_temporal(), "a depth of the frame that agrees in the low 32 bits");
    sb_note_frame_inputs(frame, frame, other, true, true);
    check(!sb_frame_valid_for_temporal(), "a motion of the frame that agrees in the low 32 bits");
    inputs(frame);
    check(sb_frame_valid_for_temporal(), "the whole 64-bit frame's own inputs");
    // (agreeing in the high 32 bits and differing in the low is no more this frame than the other way round)
    sb_note_frame_inputs(frame + 1, frame + 1, frame + 1, true, true);
    check(!sb_frame_valid_for_temporal(), "inputs one frame later are another frame's");
    inputs(frame);
    check(sb_frame_valid_for_temporal(), "and this frame's own inputs again");
    // (a frame number with its top bit set is a number, not a negative one)
    sb_begin_frame(0x8000000000000003ULL);
    composite(1920, 1080);
    sb_note_frame_inputs(0x8000000000000003ULL, 0x8000000000000003ULL, 0x8000000000000003ULL, true, true);
    check(sb_frame_valid_for_temporal(), "a frame number above 2^63");
    sb_note_frame_inputs(0x0000000000000003ULL, 0x0000000000000003ULL, 0x0000000000000003ULL, true, true);
    check(!sb_frame_valid_for_temporal(), "and its low half alone is another frame's");
}

static void stale(void) {
    // Frame 20 was valid; frame 21 has not drawn its composite yet.
    sb_begin_frame(20);
    composite(1920, 1080);
    inputs(20);
    check(sb_frame_valid_for_temporal(), "frame 20 is valid");
    sb_begin_frame(21);
    check(!sb_scene_composite_confirmed(), "the new frame has no composite");
    check(!sb_hud_started(), "and no HUD");
    check(!sb_frame_valid_for_temporal(), "frame 21 is not valid before its composite");
    // (frame 20's inputs are stale now: noting a new frame's inputs does not revive the old composite)
    inputs(21);
    check(!sb_frame_valid_for_temporal(), "frame 20's composite is not frame 21's");
    composite(1920, 1080);
    check(sb_frame_valid_for_temporal(), "frame 21's own composite and inputs are valid");
    // (beginning the same frame number again starts it over: nothing of it has been drawn yet, so its composite is gone
    // rather than kept - the stale facts it would otherwise carry are the ones that matter)
    sb_begin_frame(21);
    check(!sb_scene_composite_confirmed(), "a repeated sb_begin_frame clears the frame");
    check(!sb_frame_valid_for_temporal(), "and its validity");
    // (a draw or inputs before any frame are ignored)
    sb_reset();
    composite(1920, 1080);
    inputs(1);
    check(!sb_scene_composite_confirmed() && !sb_frame_valid_for_temporal(), "a draw before sb_begin_frame is ignored");
}

static void reset(void) {
    sb_begin_frame(30);
    composite(1920, 1080);
    hud();
    inputs(30);
    check(sb_scene_composite_confirmed() && sb_hud_started() && sb_frame_valid_for_temporal(), "everything is set");
    sb_reset();
    check(!sb_scene_composite_confirmed(), "a reset clears the composite");
    check(!sb_hud_started(), "and the HUD");
    check(!sb_frame_valid_for_temporal(), "and the frame's validity");
    check(sb_composite().frame == 0 && sb_composite().target == 0, "and the composite's facts");
    // (the frame after a reset starts over, at its own number: a resize does not reuse the last frame)
    sb_begin_frame(31);
    check(!sb_scene_composite_confirmed() && !sb_frame_valid_for_temporal(), "the frame after a reset");
    composite(1920, 1080);
    inputs(31);
    check(sb_frame_valid_for_temporal(), "and it recovers with its own composite");
}

static void hud_and_reset(void) {
    // The HUD window and the frame's validity are two answers about one frame, and neither one decides the other. The
    // HUD opening does not invalidate the frame's data, and nothing that invalidates the data closes the HUD window:
    // that is the caller's business, the boundary only reports both.
    sb_begin_frame(50);
    composite(1920, 1080);
    inputs(50);
    hud();
    check(sb_hud_started() && sb_frame_valid_for_temporal(), "the HUD's start and a valid frame together");
    sb_note_frame_inputs(50, 49, 50, true, true);
    check(!sb_frame_valid_for_temporal(), "a frame invalidated after the HUD stays HUD-started");
    check(sb_hud_started(), "the HUD window is not the validity's to close");
    check(sb_scene_composite_confirmed(), "nor does the validity's loss take the composite away");
    inputs(50);
    check(sb_frame_valid_for_temporal() && sb_hud_started(), "and the frame is valid again, still past its HUD");
    // (the HUD is the composite's target's: a draw into another target neither opens it nor closes it)
    sb_begin_frame(51);
    composite(1920, 1080);
    effect(EFFECT, WINDOW_W, WINDOW_H, SCENE, 1920, 1080);
    check(!sb_hud_started(), "a draw into another target does not open the HUD window");
    inputs(51);
    check(sb_frame_valid_for_temporal() && !sb_hud_started(), "the frame is valid with the HUD window still open");
    hud();
    check(sb_hud_started(), "the HUD's own draw opens it");
    effect(EFFECT, WINDOW_W, WINDOW_H, SCENE, 1920, 1080);
    check(sb_hud_started(), "and a later draw into another target leaves it open");
    // (a reset is not the HUD's: it clears the HUD window with everything else, whether or not the HUD had started,
    // and the same frame number begun after it has nothing of the frame before)
    sb_reset();
    check(!sb_hud_started() && !sb_scene_composite_confirmed() && !sb_frame_valid_for_temporal(),
          "a reset clears the HUD window with the rest");
    sb_begin_frame(51);
    check(!sb_hud_started(), "the same frame number after a reset has no HUD");
    composite(1920, 1080);
    inputs(51);
    check(!sb_hud_started() && sb_frame_valid_for_temporal(), "and its own composite reopens the window");
    // (a reset before the frame's draws, then the frame: nothing of the reset's frame survives)
    sb_reset();
    sb_begin_frame(52);
    composite(1920, 1080);
    inputs(52);
    hud();
    sb_reset();
    sb_begin_frame(52);
    check(!sb_scene_composite_confirmed() && !sb_hud_started() && !sb_frame_valid_for_temporal(),
          "a frame begun after a reset starts over at its own number");
    composite(1920, 1080);
    inputs(52);
    hud();
    check(sb_hud_started() && sb_frame_valid_for_temporal(), "and recovers with its own draws");
}

int main(void) {
    case_begin("the size rule: the scene's size into the window image, never the backdrop or a scratch draw");
    scene_size();
    case_end();
    case_begin("a normal frame: the composite, then the HUD, is valid and its HUD window opens");
    normal_frame();
    case_end();
    case_begin("a frame with no composite is never valid for temporal");
    no_composite();
    case_end();
    case_begin("the pause screen's 192x108 backdrop misses the size rule");
    backdrop();
    case_end();
    case_begin("a dynamic-resolution target smaller than the window is still the composite");
    dynamic_resolution();
    case_end();
    case_begin("a full-screen effect after the HUD does not confirm a second composite");
    effect_after_hud();
    case_end();
    case_begin("depth or motion of another frame, an untrusted one, or none blocks the frame");
    frame_inputs();
    case_end();
    case_begin("a new frame number makes the last frame's facts stale");
    stale();
    case_end();
    case_begin("the last inputs noted in a frame are the ones it is judged by");
    inputs_last_wins();
    case_end();
    case_begin("the frame number is 64 bits: frames equal in their low half are still two frames");
    frame_identity();
    case_end();
    case_begin("the HUD window and the frame's validity are independent, and a reset clears both");
    hud_and_reset();
    case_end();
    case_begin("sb_reset clears everything and the next frame recovers");
    reset();
    case_end();
    if (g_fail) printf("%d failure(s)\n", g_fail);
    else printf("all cases passed\n");
    return g_fail ? 1 : 0;
}
