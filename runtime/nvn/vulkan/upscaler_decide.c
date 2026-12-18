// The upscaler decision (upscaler.h has the contract and the rules it follows): a pure function of one frame's inputs.
// No SDK, no GPU, no state of its own - every answer is the same for the same arguments, which is what
// tools/test_upscaler_decide.py checks against the rules in docs/pc-upscaling-zh.md.
//
// The probe below is the other half: it records what a machine reports, and this build reports nothing, because no SDK
// is linked (M0 of the doc's milestones: probe and log, the image unchanged).
#include <string.h>

#include "../../rt.h"
#include "upscaler.h"

static const char *const g_mode_names[UPMODE_COUNT] = {
    "native", "bilinear", "fsr1", "fsr-temporal", "dlss", "dlaa",
};

static const char *const g_reason_names[UPREASON_COUNT] = {
    "ok", "sdk-missing", "sdk-failed", "sdk-no-technique", "gpu-unsupported", "extents-not-upscaling",
    "extents-not-native", "extents-invalid", "no-motion", "no-depth", "depth-frame-mismatch",
    "motion-frame-mismatch", "history-reset",
};

const char *up_mode_name(UpMode mode) {
    return (unsigned)mode < (unsigned)UPMODE_COUNT ? g_mode_names[mode] : "unknown";
}

const char *up_reason_name(UpReason reason) {
    return (unsigned)reason < (unsigned)UPREASON_COUNT ? g_reason_names[reason] : "unknown";
}

static const char *const g_motion_names[] = {"none", "camera", "object"};

const char *up_motion_source_name(UpMotionSource source) {
    return (unsigned)source < sizeof g_motion_names / sizeof g_motion_names[0] ? g_motion_names[source] : "unknown";
}

// A temporal mode keeps a history across frames; the others are one pass over this frame's colour image.
static bool up_temporal(UpMode mode) {
    return mode == UP_FSR_TEMPORAL || mode == UP_DLSS || mode == UP_DLAA;
}

// Both sides strictly larger. One axis larger and the other equal is neither an upscale nor native, and no mode here
// takes it (a scaler that stretches one axis only would change the image's shape).
static bool up_upscaling(const UpInputs *in) {
    return in->out_w > in->render_w && in->out_h > in->render_h;
}

static bool up_native_extents(const UpInputs *in) {
    return in->out_w == in->render_w && in->out_h == in->render_h;
}

// Why the requested mode may not run, or UP_REASON_OK. Extents first (a wrong size is the caller's error, whatever the
// SDK can do), then the SDK's four facts, then this frame's inputs: motion before depth, as the SDKs take them.
static UpReason up_refusal(UpMode mode, const UpInputs *in) {
    if (!up_temporal(mode)) {
        // Native always works. Bilinear and FSR 1 are upscalers: at or below the output's size they have nothing to do,
        // and drawing them anyway would spend a pass for the same image.
        if ((mode == UP_BILINEAR || mode == UP_FSR1) && !up_upscaling(in)) return UP_REASON_EXTENTS_NOT_UPSCALING;
        return UP_REASON_OK;
    }
    // DLAA is native only: it is not DLSS at 1x, and asking it for an upscale fails in the SDK rather than here.
    if (mode == UP_DLAA ? !up_native_extents(in) : !up_upscaling(in))
        return mode == UP_DLAA ? UP_REASON_EXTENTS_NOT_NATIVE : UP_REASON_EXTENTS_NOT_UPSCALING;
    const UpSdkState *s = &in->sdk[mode];
    if (!s->sdk_loaded) return UP_REASON_SDK_MISSING;
    if (s->sdk_failed) return UP_REASON_SDK_FAILED;  // (a failed call this frame: retried on the next one)
    if (!s->gpu_supported) return UP_REASON_GPU_UNSUPPORTED;
    if (!s->technique_reported) return UP_REASON_SDK_NO_TECHNIQUE;
    // Motion vectors are the current pixel's offset to the previous frame: another frame's are stale, and the same
    // pointer can hold them (a whole-frame copy between frames).
    if (!in->motion_valid) return UP_REASON_NO_MOTION;
    if (in->motion_frame != in->color_frame) return UP_REASON_MOTION_FRAME_MISMATCH;
    if (!in->depth_valid) return UP_REASON_NO_DEPTH;
    if (in->depth_frame != in->color_frame) return UP_REASON_DEPTH_FRAME_MISMATCH;
    return UP_REASON_OK;
}

UpDecision up_decide(UpMode requested, const UpInputs *in) {
    UpDecision d;
    memset(&d, 0, sizeof d);
    // An out-of-range value is a caller bug; native always works, so that is what runs (the log names it "unknown").
    if ((unsigned)requested >= (unsigned)UPMODE_COUNT) requested = UP_NATIVE;

    UpReason refusal;
    if (in->render_w <= 0 || in->render_h <= 0 || in->out_w <= 0 || in->out_h <= 0) {
        // Refused, never clamped: 0 or a negative extent means the caller computed a size wrongly, and picking one for
        // it would hide that behind a picture.
        refusal = UP_REASON_EXTENTS_INVALID;
        d.active = UP_NATIVE;
    } else {
        refusal = up_refusal(requested, in);
        d.active = refusal == UP_REASON_OK ? requested : up_upscaling(in) ? UP_FSR1 : UP_NATIVE;
    }
    d.reason = refusal;
    // Nothing is handed to a backend on a refused or fallback frame: a fallback is drawn by the pass that already
    // exists (the present's bilinear tap, or post_process's FSR 1), and a temporal backend left mid-frame would keep a
    // history of an image it never finished.
    d.submit = refusal == UP_REASON_OK;
    d.temporal = up_temporal(d.active);
    // A mode change resets too: the history holds another scaler's idea of the scene.
    d.history_reset = in->first_frame || in->cut || in->history_reset || d.active != requested;
    d.history_valid = d.temporal && !d.history_reset;
    return d;
}

// ---- backends
// This round registers no implementation: the hooks are what a later round fills in, and the caller logs the row it
// would have called. up_backend_for never returns NULL for a mode in range.
static const UpBackend g_backends[UPMODE_COUNT] = {
    [UP_NATIVE] = {"native", UP_NATIVE, NULL, NULL, NULL, NULL, NULL},
    [UP_BILINEAR] = {"bilinear", UP_BILINEAR, NULL, NULL, NULL, NULL, NULL},
    [UP_FSR1] = {"fsr1", UP_FSR1, NULL, NULL, NULL, NULL, NULL},
    [UP_FSR_TEMPORAL] = {"fsr-temporal", UP_FSR_TEMPORAL, NULL, NULL, NULL, NULL, NULL},
    [UP_DLSS] = {"dlss", UP_DLSS, NULL, NULL, NULL, NULL, NULL},
    [UP_DLAA] = {"dlaa", UP_DLAA, NULL, NULL, NULL, NULL, NULL},
};

const UpBackend *up_backend_for(UpMode mode) {
    return (unsigned)mode < (unsigned)UPMODE_COUNT ? &g_backends[mode] : NULL;
}

