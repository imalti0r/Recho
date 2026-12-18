// The upscaler contract of the Vulkan backend (Windows, Linux, Android): which mode may run on a frame, why it could
// not, and the vtable a mode's own backend fills in. The decision itself is upscaler_decide.c: a function of the
// frame's inputs alone (no SDK, no GPU, no state), so tools/test_upscaler_decide.py can pin the rules on the host.
//
// Today the backend draws two ways of scaling: UPSCALE_BILINEAR and UPSCALE_FSR1 (exec.c post_process). Every temporal
// mode here is contract, not code, and this round changes nothing that is drawn: the probe says what it knows (no SDK
// is linked, so nothing is), and a decision is only logged.
//
// The rules (docs/pc-upscaling-zh.md, "各模式的分工" and "能力探测与实际生效原因"):
//   - a zero or negative extent is the caller's bug: refused, never clamped to some other size;
//   - DLAA is native only (out == render) and is never demoted to DLSS; an upscaling mode needs out > render;
//   - a temporal mode needs its SDK entry (loaded, no failed call, GPU supported, technique reported) and this frame's
//     motion vectors and depth, both of the colour frame;
//   - the fallback chain is temporal -> FSR 1 while the frame upscales -> native, and the frame's reason names why the
//     requested mode was refused, not the fallback's;
//   - history is dropped on the first frame, a cut, the caller's reset and a mode change; a refused or fallback frame
//     submits nothing.
#pragma once
#include <stdbool.h>
#include <stdint.h>
#ifdef __ANDROID__
#include <volk.h>  // (every Vulkan function through volk: Android's loader exports 1.1 only before API 33)
#else
#include <vulkan/vulkan.h>
#endif

// The modes, in the order the Video tab offers them. A temporal mode keeps a history across frames and needs motion
// vectors, depth and a jitter phase; the others are one pass over the colour image.
typedef enum {
    UP_NATIVE = 0,     // "native": the scene drawn at the output's size, no scaler
    UP_BILINEAR,       // "bilinear": the present's bilinear tap (UPSCALE_BILINEAR)
    UP_FSR1,           // "fsr1": AMD FSR 1, EASU + RCAS (exec.c post_process; UPSCALE_FSR1)
    UP_FSR_TEMPORAL,   // "fsr-temporal": a temporal FSR (3.1 and later; what the runtime reports, no version assumed)
    UP_DLSS,           // "dlss": DLSS super resolution through Streamline
    UP_DLAA,           // "dlaa": DLSS's native mode: out == render, never a 1x DLSS
    UPMODE_COUNT
} UpMode;

// Why the requested mode did or did not run. The strings (up_reason_name) are what the log and the settings page show,
// so a frame that looks wrong can be named: "DLSS is on but the image is unchanged" is one of these.
typedef enum {
    UP_REASON_OK = 0,              // "ok": the requested mode ran
    UP_REASON_SDK_MISSING,         // "sdk-missing": the SDK's runtime is not loaded (or its version is not one we call)
    UP_REASON_SDK_FAILED,          // "sdk-failed": loaded, but a call on it failed
    UP_REASON_SDK_NO_TECHNIQUE,    // "sdk-no-technique": loaded, but it does not report this technique at runtime
    UP_REASON_GPU_UNSUPPORTED,     // "gpu-unsupported": the SDK's query says this GPU and driver cannot run it
    UP_REASON_EXTENTS_NOT_UPSCALING,  // "extents-not-upscaling": an upscaling mode asked for out == render or less
    UP_REASON_EXTENTS_NOT_NATIVE,  // "extents-not-native": DLAA asked for out != render
    UP_REASON_EXTENTS_INVALID,     // "extents-invalid": a zero or negative extent
    UP_REASON_NO_MOTION,           // "no-motion": no trusted motion vectors this frame
    UP_REASON_NO_DEPTH,            // "no-depth": no trusted depth this frame
    UP_REASON_DEPTH_FRAME_MISMATCH,   // "depth-frame-mismatch": the depth belongs to another frame
    UP_REASON_MOTION_FRAME_MISMATCH,  // "motion-frame-mismatch": the motion vectors belong to another frame
    UP_REASON_HISTORY_RESET,       // "history-reset": the frame ran, with its history starting over
    UPREASON_COUNT
} UpReason;

// What the capability probe found for one mode. Four separate facts rather than one verdict, so the log says which one
// is missing. A mode that needs no SDK (native, bilinear, FSR 1) ignores its entry.
typedef struct {
    bool sdk_loaded;          // the SDK's runtime loaded, at a version this build can call
    bool sdk_failed;          // loaded, but a call on it failed (a failed evaluate included)
    bool gpu_supported;       // the SDK's own query says this GPU and driver run the technique
    bool technique_reported;  // the SDK reports the technique at runtime; never inferred from a version number
} UpSdkState;

// One frame, as the renderer knows it before the upscaler runs. Everything is in render pixels unless the name says
// otherwise; the colour frame is the finished scene before the game's HUD.
typedef struct {
    int32_t render_w, render_h;  // (signed: a zero or negative extent is refused, not clamped)
    int32_t out_w, out_h;
    float jitter_x, jitter_y;  // render pixels, not normalised: added once to the scene pass's projection
    bool has_exposure;         // false: the SDK's own auto exposure, never a hard-coded 1.0
    float exposure;
    uint64_t color_frame;      // the frame the colour image belongs to
    uint64_t depth_frame;      // (a whole-frame depth copy leaves one pointer holding another frame's contents)
    uint64_t motion_frame;
    bool depth_valid;          // the depth is this frame's and the barriers cover it
    bool motion_valid;         // unit, sign and scale of the vectors are the SDK's
    bool reactive_per_pixel;   // a real per-pixel R8_UNORM mask: false passes none, never a constant 1
    bool cut;                  // a level change, warp or hard camera cut: the history is not the same scene
    bool first_frame;          // nothing has been drawn by this backend yet
    bool history_reset;        // the caller dropped its targets: whatever the history holds is gone
    UpSdkState sdk[UPMODE_COUNT];
} UpInputs;

// What a frame does. `active` is the mode that really runs (the requested one, or the fallback), `reason` says why the
// requested one did not. `submit` is false on a refused or fallback frame: nothing may be handed to a backend then.
typedef struct {
    UpMode active;
    UpReason reason;
    bool temporal;       // the active mode keeps a history
    bool history_reset;  // this frame starts the history over
    bool history_valid;  // the next frame may accumulate onto this one's
    bool submit;         // the active backend is asked to run
} UpDecision;

UpDecision up_decide(UpMode requested, const UpInputs *in);

// "native", "fsr1", "sdk-missing", ...: the lowercase-hyphenated names the log and larecomp.ini use. A value outside
// the enum answers "unknown" (never NULL: they go straight into a format string).
const char *up_mode_name(UpMode mode);
const char *up_reason_name(UpReason reason);

// ---- capability probe
// State the caller owns (device.c holds one): the decision has to stay a function of its arguments, so nothing here
// is global. Run the probe before the device's first frame, log it once, then copy the entries into UpInputs.sdk.
typedef struct {
    UpSdkState mode[UPMODE_COUNT];
    bool ran;  // up_probe_run has filled the entries (before that they read as "nothing known")
} UpProbe;

void up_probe_reset(UpProbe *p);  // every entry "nothing known": each mode then reports sdk-missing
// Probe this machine. Returns true when at least one temporal mode's SDK reports its technique, so the caller can skip
// the log. No SDK is linked in this build, so it reports none; a linked runtime fills the entries from its own queries.
bool up_probe_run(UpProbe *p);
UpSdkState up_probe_state(const UpProbe *p, UpMode mode);  // (out of range: nothing known)
void up_probe_set(UpProbe *p, UpMode mode, UpSdkState state);
void up_probe_log(const UpProbe *p);  // one "[upscaler] ..." line per temporal mode

// ---- backends
// What a mode's implementation reads and writes. Layouts are per resource because the SDKs' contracts differ: colour
// and depth are read, motion and reactive are read, the output is written (docs: "资源、布局与同步").
typedef struct {
    VkImageView color, depth, motion, reactive, output;
    VkImageLayout color_layout, depth_layout, motion_layout, reactive_layout, output_layout;
} UpTargets;

// One frame's outcome from a backend. `reason` is UP_REASON_OK when it ran; otherwise the gap it hit (sdk-failed for a
// failed SDK call, which drops the history).
typedef struct {
    bool ran;
    bool reset_history;
    UpReason reason;
} UpResult;

// A mode's implementation. NULL hooks mean "not in this build": this round registers none, so up_backend_for hands out
// the mode's row with every hook NULL and the caller logs what it would have run.
typedef struct UpBackend {
    const char *name;
    UpMode mode;
    bool (*init)(void);  // false: this GPU, driver or build cannot run it
    void (*shutdown)(void);
    bool (*resize)(int32_t render_w, int32_t render_h, int32_t out_w, int32_t out_h);  // its targets are gone
    UpResult (*evaluate)(VkCommandBuffer cb, const UpInputs *in, const UpTargets *t);  // only where submit is true
    void (*reset_history)(void);
} UpBackend;

const UpBackend *up_backend_for(UpMode mode);  // NULL: not a mode

// ---- where a frame's motion vectors come from (the render side fills this in, exec.c)
// Only UP_MOTION_NONE leaves UpInputs.motion_valid false. The others are this frame's own per-pixel vectors, of the
// depth image's pixels and prev - current, and the name is what the log prints: a picture that smears a moving actor
// then has a source to blame ("camera" vectors carry the camera's motion only) instead of the SDK.
typedef enum {
    UP_MOTION_NONE = 0,  // "none": no vectors this frame
    UP_MOTION_CAMERA,    // "camera": reprojected from this frame's depth and the camera's motion alone
    UP_MOTION_OBJECT,    // "object": per-object vectors from the game's own velocity source
} UpMotionSource;

const char *up_motion_source_name(UpMotionSource source);
