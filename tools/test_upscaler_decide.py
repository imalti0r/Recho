"""The upscaler decision contract (runtime/nvn/vulkan/upscaler_decide.c) against the rules it follows.

Run: python -B tools/test_upscaler_decide.py      (stdlib only; a failure exits nonzero)

The file under test is compiled with clang together with a small C driver written into a temporary
directory, and the driver prints one line per case. Nothing here is a hardware test or a game result:
no SDK is loaded, no GPU is touched, and the decision is a pure function of the frame it is handed.
These pin the rules from docs/pc-upscaling-zh.md: a missing SDK, a failed SDK call, an unsupported GPU
and an unreported technique each fall back with their own reason; motion, depth, motion of another
frame and depth of another frame each block the temporal path; DLAA is native only and upscaling modes
are upscaling only; a zero or negative extent is refused rather than clamped; the first frame and a cut
reset history while the frame after recovers; a fallback never submits and ends at native at native
size; and the names are the lowercase-hyphenated ones the log and the settings file use.

    python -B tools/test_upscaler_decide.py
"""

import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent

# The MSYS2 UCRT64 install the Windows build guide asks for, in its default place. Only tried when PATH has no
# compiler named by CC.
UCRT64_BIN = (Path("C:/msys64/ucrt64/bin"),)

DRIVER = r"""
// The decision's cases (tools/test_upscaler_decide.py builds this with upscaler_decide.c). No SDK, no GPU: every
// answer is up_decide's own.
#include <stdio.h>
#include <string.h>

#include "nvn/vulkan/upscaler.h"

static int g_fail, g_before;
static const char *g_case;

static void case_begin(const char *name) {
    g_case = name;
    g_before = g_fail;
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

static const UpSdkState GOOD = {true, false, true, true};

// A healthy frame: rw x rh shaded, ow x oh out, this frame's motion and depth, every SDK entry reporting.
static UpInputs frame(int rw, int rh, int ow, int oh) {
    UpInputs in;
    memset(&in, 0, sizeof in);
    in.render_w = rw;
    in.render_h = rh;
    in.out_w = ow;
    in.out_h = oh;
    in.color_frame = 7;
    in.depth_frame = 7;
    in.motion_frame = 7;
    in.depth_valid = true;
    in.motion_valid = true;
    for (int m = 0; m < UPMODE_COUNT; m++) in.sdk[m] = GOOD;
    return in;
}

// 1280x720 -> 2560x1440: an upscale.
static UpInputs up(void) { return frame(1280, 720, 2560, 1440); }
// 1920x1080 -> 1920x1080: native.
static UpInputs native(void) { return frame(1920, 1080, 1920, 1080); }

static void expect(const char *what, UpDecision d, UpMode active, UpReason reason, int submit) {
    char buf[160];
    snprintf(buf, sizeof buf, "%s: got %s / %s / submit %d", what, up_mode_name(d.active), up_reason_name(d.reason),
             (int)d.submit);
    check(d.active == active && d.reason == reason && d.submit == submit, buf);
}

static void healthy(void) {
    static const UpMode modes[] = {UP_NATIVE, UP_BILINEAR, UP_FSR1, UP_FSR_TEMPORAL, UP_DLSS, UP_DLAA};
    for (unsigned i = 0; i < sizeof modes / sizeof modes[0]; i++) {
        UpMode m = modes[i];
        int temporal = m == UP_FSR_TEMPORAL || m == UP_DLSS || m == UP_DLAA;
        // DLAA is native only; the rest are upscalers, and native takes anything.
        UpInputs in = m == UP_DLAA ? native() : m == UP_NATIVE ? native() : up();
        UpDecision d = up_decide(m, &in);
        char what[64];
        snprintf(what, sizeof what, "%s", up_mode_name(m));
        expect(what, d, m, UP_REASON_OK, 1);
        check(d.temporal == (temporal != 0), "temporal flag");
        check(d.history_valid == (temporal != 0) && !d.history_reset, "history on a healthy frame");
    }
    // (no motion, depth, SDK or exposure needed by the spatial modes)
    UpInputs bare = up();
    bare.motion_valid = bare.depth_valid = false;
    memset(bare.sdk, 0, sizeof bare.sdk);
    expect("fsr1 bare", up_decide(UP_FSR1, &bare), UP_FSR1, UP_REASON_OK, 1);
    expect("bilinear bare", up_decide(UP_BILINEAR, &bare), UP_BILINEAR, UP_REASON_OK, 1);
    expect("native bare", up_decide(UP_NATIVE, &bare), UP_NATIVE, UP_REASON_OK, 1);
}

static void sdk_gaps(void) {
    UpInputs in = up();
    in.sdk[UP_DLSS].sdk_loaded = false;
    expect("missing sdk", up_decide(UP_DLSS, &in), UP_FSR1, UP_REASON_SDK_MISSING, 0);
    in = up();
    in.sdk[UP_DLSS].sdk_failed = true;
    expect("sdk failed", up_decide(UP_DLSS, &in), UP_FSR1, UP_REASON_SDK_FAILED, 0);
    in = up();
    in.sdk[UP_DLSS].technique_reported = false;
    expect("no technique", up_decide(UP_DLSS, &in), UP_FSR1, UP_REASON_SDK_NO_TECHNIQUE, 0);
    in = up();
    in.sdk[UP_DLSS].gpu_supported = false;
    expect("gpu unsupported", up_decide(UP_DLSS, &in), UP_FSR1, UP_REASON_GPU_UNSUPPORTED, 0);
    // (the FSR temporal mode and DLAA answer for their own entry, never another mode's)
    in = up();
    in.sdk[UP_FSR_TEMPORAL].technique_reported = false;
    expect("fsr no technique", up_decide(UP_FSR_TEMPORAL, &in), UP_FSR1, UP_REASON_SDK_NO_TECHNIQUE, 0);
    in = native();
    in.sdk[UP_DLAA].sdk_loaded = false;
    expect("dlaa no sdk", up_decide(UP_DLAA, &in), UP_NATIVE, UP_REASON_SDK_MISSING, 0);
}

static void extents(void) {
    // DLAA is native only: an upscaled frame is refused, never demoted to DLSS.
    UpInputs in = up();
    expect("dlaa upscaled", up_decide(UP_DLAA, &in), UP_FSR1, UP_REASON_EXTENTS_NOT_NATIVE, 0);
    // Every upscaling mode at native extents, and one that would downscale.
    static const UpMode modes[] = {UP_BILINEAR, UP_FSR1, UP_FSR_TEMPORAL, UP_DLSS};
    for (unsigned i = 0; i < sizeof modes / sizeof modes[0]; i++) {
        in = native();
        char what[64];
        snprintf(what, sizeof what, "%s at native", up_mode_name(modes[i]));
        expect(what, up_decide(modes[i], &in), UP_NATIVE, UP_REASON_EXTENTS_NOT_UPSCALING, 0);
    }
    in = frame(2560, 1440, 1280, 720);
    expect("fsr1 downscale", up_decide(UP_FSR1, &in), UP_NATIVE, UP_REASON_EXTENTS_NOT_UPSCALING, 0);
    // Native ignores the extents: it is the fallback's last stop.
    in = up();
    expect("native at upscaled", up_decide(UP_NATIVE, &in), UP_NATIVE, UP_REASON_OK, 1);
}

static void bad_extents(void) {
    static const int bad[][4] = {
        {0, 0, 2560, 1440}, {0, 720, 2560, 1440}, {-1280, 720, 2560, 1440},
        {1280, 720, 0, 0}, {1280, 720, -2560, 1440}, {1280, -720, 2560, 1440},
    };
    for (unsigned i = 0; i < sizeof bad / sizeof bad[0]; i++) {
        UpInputs in = frame(bad[i][0], bad[i][1], bad[i][2], bad[i][3]);
        UpDecision d = up_decide(UP_DLSS, &in);
        char what[96];
        snprintf(what, sizeof what, "case %u %dx%d -> %dx%d", i, bad[i][0], bad[i][1], bad[i][2], bad[i][3]);
        expect(what, d, UP_NATIVE, UP_REASON_EXTENTS_INVALID, 0);
        check(!d.temporal && !d.history_valid, "a refused extent keeps no history");
    }
}

static void inputs(void) {
    UpInputs in = up();
    in.motion_valid = false;
    expect("no motion", up_decide(UP_DLSS, &in), UP_FSR1, UP_REASON_NO_MOTION, 0);
    in = up();
    in.depth_valid = false;
    expect("no depth", up_decide(UP_DLSS, &in), UP_FSR1, UP_REASON_NO_DEPTH, 0);
    in = up();
    in.depth_frame = 6;
    expect("depth of another frame", up_decide(UP_DLSS, &in), UP_FSR1, UP_REASON_DEPTH_FRAME_MISMATCH, 0);
    in = up();
    in.motion_frame = 6;
    expect("motion of another frame", up_decide(UP_DLSS, &in), UP_FSR1, UP_REASON_MOTION_FRAME_MISMATCH, 0);
    // (motion is checked first, so a frame missing both names motion)
    in = up();
    in.motion_valid = false;
    in.depth_valid = false;
    expect("motion before depth", up_decide(UP_DLSS, &in), UP_FSR1, UP_REASON_NO_MOTION, 0);
    // (the same rules hold for DLAA at native extents)
    in = native();
    in.motion_frame = 6;
    expect("dlaa stale motion", up_decide(UP_DLAA, &in), UP_NATIVE, UP_REASON_MOTION_FRAME_MISMATCH, 0);
}

static void history(void) {
    UpInputs in = up();
    in.first_frame = true;
    UpDecision first = up_decide(UP_DLSS, &in);
    expect("first frame", first, UP_DLSS, UP_REASON_OK, 1);
    check(first.history_reset && !first.history_valid, "the first frame starts the history over");
    in.first_frame = false;
    in.color_frame = in.depth_frame = in.motion_frame = 8;
    UpDecision second = up_decide(UP_DLSS, &in);
    expect("next frame", second, UP_DLSS, UP_REASON_OK, 1);
    check(!second.history_reset && second.history_valid, "a healthy next frame keeps the history");
    in.cut = true;
    UpDecision cut = up_decide(UP_DLSS, &in);
    check(cut.history_reset && !cut.history_valid, "a cut resets the history");
    expect("cut", cut, UP_DLSS, UP_REASON_OK, 1);
    in.cut = false;
    UpDecision after = up_decide(UP_DLSS, &in);
    check(!after.history_reset && after.history_valid, "the frame after a cut recovers");
    // (the caller's own reset, and a fallback, both start over)
    in.history_reset = true;
    check(up_decide(UP_DLSS, &in).history_reset, "the caller's reset");
    in = up();
    in.sdk[UP_DLSS].sdk_loaded = false;
    UpDecision fallback = up_decide(UP_DLSS, &in);
    check(fallback.history_reset && !fallback.history_valid, "a fallback drops the history");
    // (a non-temporal frame never carries a valid history)
    in = up();
    UpDecision spatial = up_decide(UP_FSR1, &in);
    check(!spatial.temporal && !spatial.history_valid, "no history on a spatial mode");
}

static void fallbacks(void) {
    // Every refusal: the fallback runs, the reason names the requested mode's gap, nothing is submitted.
    UpInputs in = up();
    in.sdk[UP_DLSS].sdk_loaded = false;
    UpDecision d = up_decide(UP_DLSS, &in);
    check(!d.submit, "a fallback frame submits nothing");
    check(d.active == UP_FSR1, "temporal falls back to fsr1 while the frame upscales");
    // At native extents there is nothing for FSR 1 to do: the chain ends at native. The extents are checked before the
    // SDK's facts, so that is the reason even with no SDK.
    in = native();
    in.sdk[UP_DLSS].sdk_loaded = false;
    d = up_decide(UP_DLSS, &in);
    expect("native fallback", d, UP_NATIVE, UP_REASON_EXTENTS_NOT_UPSCALING, 0);
    // (DLAA refused for its SDK at native extents lands on native too: there is nothing to upscale)
    in = native();
    in.sdk[UP_DLAA].sdk_loaded = false;
    expect("dlaa native fallback", up_decide(UP_DLAA, &in), UP_NATIVE, UP_REASON_SDK_MISSING, 0);
    in = native();
    d = up_decide(UP_FSR_TEMPORAL, &in);
    expect("fsr-temporal native fallback", d, UP_NATIVE, UP_REASON_EXTENTS_NOT_UPSCALING, 0);
    // (the fallback's own reason never replaces the requested mode's)
    in = up();
    in.sdk[UP_DLSS].gpu_supported = false;
    in.depth_valid = false;
    expect("reason is the refusal", up_decide(UP_DLSS, &in), UP_FSR1, UP_REASON_GPU_UNSUPPORTED, 0);
}

static void names(void) {
    static const char *const modes[] = {"native", "bilinear", "fsr1", "fsr-temporal", "dlss", "dlaa"};
    static const char *const reasons[] = {
        "ok", "sdk-missing", "sdk-failed", "sdk-no-technique", "gpu-unsupported", "extents-not-upscaling",
        "extents-not-native", "extents-invalid", "no-motion", "no-depth", "depth-frame-mismatch",
        "motion-frame-mismatch", "history-reset",
    };
    for (int m = 0; m < UPMODE_COUNT; m++) check(!strcmp(up_mode_name((UpMode)m), modes[m]), modes[m]);
    for (int r = 0; r < UPREASON_COUNT; r++) check(!strcmp(up_reason_name((UpReason)r), reasons[r]), reasons[r]);
    check(!strcmp(up_mode_name((UpMode)UPMODE_COUNT), "unknown"), "an out-of-range mode");
    check(!strcmp(up_reason_name((UpReason)UPREASON_COUNT), "unknown"), "an out-of-range reason");
    // (the vtable: one row per mode, its own name and mode, and no hook in this build)
    for (int m = 0; m < UPMODE_COUNT; m++) {
        const UpBackend *b = up_backend_for((UpMode)m);
        check(b && !strcmp(b->name, modes[m]) && b->mode == (UpMode)m, "a backend row per mode");
        check(b && !b->init && !b->shutdown && !b->resize && !b->evaluate && !b->reset_history, "no hook yet");
    }
    check(up_backend_for((UpMode)UPMODE_COUNT) == NULL, "an out-of-range mode has no backend");
}

static void probe(void) {
    UpProbe p;
    up_probe_reset(&p);
    check(!p.ran, "a reset probe has not run");
    // (no SDK is linked: the probe reports none, and a temporal mode then says sdk-missing)
    check(!up_probe_run(&p) && p.ran, "this build reports no SDK");
    UpSdkState s = up_probe_state(&p, UP_DLSS);
    check(!s.sdk_loaded && !s.sdk_failed && !s.gpu_supported && !s.technique_reported, "nothing known");
    up_probe_set(&p, UP_DLSS, GOOD);
    check(up_probe_state(&p, UP_DLSS).technique_reported, "a set entry reads back");
    UpInputs in = up();
    in.sdk[UP_DLSS] = up_probe_state(&p, UP_DLSS);
    expect("a probed entry decides", up_decide(UP_DLSS, &in), UP_DLSS, UP_REASON_OK, 1);
    // (an out-of-range mode reads as nothing known)
    s = up_probe_state(&p, (UpMode)UPMODE_COUNT);
    check(!s.sdk_loaded, "an out-of-range probe entry");
    up_probe_log(&p);
}

int main(void) {
    case_begin("healthy frames run the requested mode");
    healthy();
    case_end();
    case_begin("a missing SDK, a failed call, an unsupported GPU and an unreported technique fall back");
    sdk_gaps();
    case_end();
    case_begin("DLAA is native only and upscaling modes are upscaling only");
    extents();
    case_end();
    case_begin("a zero or negative extent is refused, never clamped");
    bad_extents();
    case_end();
    case_begin("missing or stale motion and depth block the temporal path");
    inputs();
    case_end();
    case_begin("the first frame and a cut reset history, the frame after recovers");
    history();
    case_end();
    case_begin("a fallback never submits and the chain ends at native at native size");
    fallbacks();
    case_end();
    case_begin("the names are the lowercase-hyphenated ones and every mode has a backend row");
    names();
    case_end();
    case_begin("the probe reports nothing in this build and a set entry decides");
    probe();
    case_end();
    if (g_fail) printf("%d failure(s)\n", g_fail);
    else printf("all cases passed\n");
    return g_fail ? 1 : 0;
}
"""


class Failure(Exception):
    pass


def compiler():
    command = shlex.split(os.environ.get("CC", "clang"))
    if not command:
        raise Failure("CC is empty")
    found = shutil.which(command[0])
    if found:
        return command
    for directory in UCRT64_BIN:
        candidate = directory / (command[0] + (".exe" if os.name == "nt" else ""))
        if candidate.is_file():
            return [str(candidate)] + command[1:]
    raise Failure(f"{command[0]} not found on PATH or in the MSYS2 UCRT64 install")


def vulkan_include(cc):
    """The directory holding vulkan/vulkan.h, as the compiler itself finds it (its own include search)."""
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "vkprobe.c"
        probe.write_text("#include <vulkan/vulkan.h>\n", encoding="utf-8")
        # -H prints every header the preprocessor opens, each one a full path.
        run = subprocess.run(cc + ["-std=gnu11", "-E", "-H", str(probe), "-o", os.devnull],
                             capture_output=True, text=True)
        for line in run.stderr.splitlines():
            line = line.strip()
            if not line.endswith(("vulkan/vulkan.h", "vulkan\\vulkan.h")):
                continue
            header = Path(line)
            if header.is_file():
                return header.parent.parent
    # (a compiler that cannot see the headers yet: ask the SDK's own layout)
    sdk = os.environ.get("VULKAN_SDK")
    if sdk and (Path(sdk) / "include" / "vulkan" / "vulkan.h").is_file():
        return Path(sdk) / "include"
    raise Failure("vulkan/vulkan.h not found through the compiler or VULKAN_SDK")


def main():
    try:
        cc = compiler()
        include = vulkan_include(cc)
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            driver = directory / "upscaler_driver.c"
            driver.write_text(DRIVER, encoding="utf-8")
            exe = directory / ("upscaler-decide.exe" if os.name == "nt" else "upscaler-decide")
            build = cc + ["-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
                          "-I", str(ROOT / "runtime"), "-I", str(ROOT / "runtime" / "nvn"),
                          "-I", str(include), str(ROOT / "runtime" / "nvn" / "vulkan" / "upscaler_decide.c"),
                          str(ROOT / "runtime" / "nvn" / "vulkan" / "upscale_probe.c"),
                          str(driver), "-o", str(exe)]
            built = subprocess.run(build, cwd=ROOT, capture_output=True, text=True)
            if built.returncode != 0:
                print(built.stdout, end="")
                print(built.stderr, end="")
                raise Failure("the decision did not compile")
            run = subprocess.run([str(exe)], capture_output=True, text=True)
    except Failure as error:
        print(f"test_upscaler_decide: {error}", file=sys.stderr)
        return 2
    print(run.stdout, end="")
    # (the driver's own log lines, and anything it printed on stderr, are shown but do not decide the result)
    print(run.stderr, end="")
    return 0 if run.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
