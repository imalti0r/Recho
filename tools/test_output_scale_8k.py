"""The 8K and 240 Hz claims of runtime/nvn/output_scale.c, checked on this machine: no display, no GPU, no game files.

Run: python -B tools/test_output_scale_8k.py      (stdlib only; a failure exits nonzero)

This compiles the production scale code (runtime/nvn/output_scale.c) with a driver it writes into a temporary folder
and asks it, for a 16:9, a 21:9 and a 32:9 window, what each resolution tier 1x..8x asks the GPU for: no tier may
exceed the 16384-pixel texture limit on either axis, a tier that is cut has to come back as the largest target that
fits and say so in the log (it used to be cut silently), and the 4x tier at 16:9 has to be the 7680x4320 the 8K claim
is about. It also checks Dynamic resolution's
floor and ceiling (the factor stays within them, every size positive), and that a drawable with no size is refused
rather than divided by (a 0 height used to make the scale a NaN).

A pass here is arithmetic on the production code: not a hardware measurement, not a game result and not a picture. No
display, driver or console has shown 7680x4320 at 240 Hz, and nothing here claims one has.
"""

import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
SCALE = ROOT / "runtime" / "nvn" / "output_scale.c"
failures: list = []

DRIVER = r"""
// Output resolution's 8K / 240 Hz claims (runtime/nvn/output_scale.c), driven here: no display, no GPU, no game files.
// Written into a temporary folder by tools/test_output_scale_8k.py, which runs each case in its own process (the scale
// code's state is static), prints one line per case and exits non-zero when one fails.
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "settings.h"
#include "nvn/output_scale.h"

Settings g_settings = {.res_mode = RES_MATCH, .dyn_res = false, .dyn_min = 540};
bool g_gpu_integrated;
// (settings.c's own, which output_scale.c now asks for the DLSS quality's share of the output; Auto here, so every case
// keeps the size it drew before the quality row existed)
double settings_dlss_ratio(int quality) { (void)quality; return 0.0; }
void pace_hitch(const char *why) { (void)why; }               // (output_scale.c's render scale changes: nvn/pace.c)
void pace_settings_changed(const char *what) { (void)what; }  // (output_scale.c's setting watch: nvn/pace.c)
bool pace_target_30(void) { return false; }
bool pace_is_slow(void) { return false; }
void pace_try_60(void) {}
bool menu_is_open(void) { return false; }                     // (output_scale.c holds Dynamic while the menu is open)
int pace_cpu_frames(void) { return 0; }
const char *game_other(void) { return "eow"; }                // (EoW's 1408x792 3D: runtime/game_addresses.c)
float widescreen_factor(void) { return 1; }                   // (runtime/hle/widescreen.c)

#define MAX_TEX @MAX_TEX@         // (output_scale.c's, taken from it: the Python substitutes it)
#define GAME_3D (1080.0 / 792.0)  // (EoW draws its 3D at 792 of the frame's 1080 lines: output_scale.c alloc_scale)

static int failed;

static void check(const char *name, int ok, const char *detail) {
    printf("%s %-28s %s\n", ok ? "ok  " : "FAIL", name, detail);
    if (!ok) failed = 1;
}

// One frame at dw x dh in resolution mode `mode` (a tier, or RES_MATCH): the render size it asks for. `reshape`: the
// camera widens to fill the window (Aspect ratio Unlocked: a window wider than 16:9 gets wider render targets).
static void frame(double dw, double dh, int mode, bool reshape, OutScale *s, int *w, int *h) {
    g_settings.dyn_res = false, g_settings.res_mode = mode;
    output_scale(dw, dh, reshape, 1.0, -1, -1, s);
    output_scale_render_size(w, h);
}

// Tiers 1x..`last` in a window of this shape: every one fits the texture limit on both axes, and none is zero,
// negative or not a number. A tier whose nominal targets are over the limit has to come back as the largest that fits
// (the cap applied to both axes), and the line ends with the number of distinct cut sizes - each of which alloc_scale
// logs once, which the Python checks against the log.
static void tiers(const char *name, double dw, double dh, int last) {
    char line[640];
    double cut[8][2];
    double shape = (dw / dh) / (16.0 / 9.0);  // (reshape: the camera widens to the window, output_scale.c window_shape)
    int o = 0, ok = 1, ncut = 0;
    if (fabs(shape - 1.0) <= 0.005) shape = 1.0;
    for (int t = 1; t <= last; t++) {
        OutScale s;
        int w, h;
        frame(dw, dh, t, true, &s, &w, &h);
        double nom_w = 1920.0 * t * GAME_3D * shape, nom_h = 1080.0 * t * GAME_3D;  // (alloc_scale's, before the cap)
        double cap = fmin(MAX_TEX / nom_w, MAX_TEX / nom_h), want_w = nom_w, want_h = nom_h;
        if (cap < 1.0) want_w *= cap, want_h *= cap;
        double tex_w = 1920.0 * s.ax, tex_h = 1080.0 * s.ay;  // (the render targets' own size: ax x ay of 1920x1080)
        ok = ok && isfinite(tex_w) && isfinite(tex_h) && w > 0 && h > 0 && w <= MAX_TEX && h <= MAX_TEX &&
             tex_w <= MAX_TEX + 0.5 && tex_h <= MAX_TEX + 0.5 && s.sx > 0 && s.sy > 0 && fabs(tex_w - want_w) < 0.5 &&
             fabs(tex_h - want_h) < 0.5;
        if (cap < 1.0) {  // (over the limit: this tier is cut, and has to say so)
            int seen = 0;
            for (int i = 0; i < ncut; i++)
                seen = seen || (fabs(cut[i][0] - tex_w) < 0.5 && fabs(cut[i][1] - tex_h) < 0.5);
            if (!seen && ncut < 8) cut[ncut][0] = tex_w, cut[ncut][1] = tex_h, ncut++;
        }
        o += snprintf(line + o, sizeof line - (size_t)o, "%s%d:%.0fx%.0f", t > 1 ? " " : "", t, (double)w, (double)h);
    }
    snprintf(line + o, sizeof line - (size_t)o, " | %d cut", ncut);
    check(name, ok, line);
}

// The 8K claim: 4x of the Switch's 1080 lines at 16:9 is 7680x4320, in any 16:9 window.
static void eight_k(void) {
    char line[300];
    int o = 0, ok = 1;
    for (int i = 0; i < 3; i++) {
        double dh = i == 0 ? 2160 : i == 1 ? 4320 : 1440, dw = dh * 16 / 9;  // (4K, 8K and a 1440p window)
        OutScale s;
        int w, h;
        frame(dw, dh, 4, false, &s, &w, &h);
        ok = ok && w == 7680 && h == 4320;
        o += snprintf(line + o, sizeof line - (size_t)o, "%s%.0fx%.0f: %dx%d", i ? " " : "", dw, dh, w, h);
    }
    check("4x at 16:9 is 7680x4320", ok, line);
}

// A drawable with no size (a window minimized, a surface still 0x0): refused, not divided by. The scale is the last
// frame's (nothing is drawn at no size), and positive even before any frame has been drawn. `reshape`: the camera may
// widen to the window (Aspect ratio Unlocked): its shape is the window's aspect, which a 0 height made infinite - the
// cap then multiplied that by 0, a NaN scale.
static void refuse(const char *name, double dw, double dh, bool reshape, int w_keep, int h_keep) {
    char line[320];
    OutScale s;
    int w, h;
    output_scale(dw, dh, reshape, 1.0, -1, -1, &s);
    output_scale_render_size(&w, &h);
    int ok = isfinite(s.sx) && isfinite(s.sy) && isfinite(s.ax) && isfinite(s.ay) && s.sx > 0 && s.sy > 0 && s.ax > 0 &&
             s.ay > 0 && s.vw >= 0 && s.vh >= 0 && w > 0 && h > 0;
    if (w_keep && ok) ok = w == w_keep && h == h_keep;  // (the last frame's scale, not a new one)
    snprintf(line, sizeof line, "%.0fx%.0f%s -> %.3fx%.3f, %dx%d%s", dw, dh, reshape ? " (reshaped)" : "", s.sx, s.sy,
             w, h, w_keep ? " (the last frame's)" : "");
    check(name, ok, line);
}

// Dynamic resolution against a simulated GPU: G = a + b f^2 (the game's part, by area), W the window step's; frames
// wait for the display (fifo, whole 16.7 ms). The scene is heavy (b = bh) until heavy_s, then light (b = bl): the
// factor has to stay in [floor, 1] the whole time and every size has to be positive. `want`: 0 the floor is reached
// (a GPU too slow for 60 anywhere), 1 it steps down and comes back to 1.00, 2 it stays at 1.00 (room throughout).
// The floor is Minimum resolution's lines over the 3D's lines of the window (output_scale.c dyn_set_floor, dyn_update).
static void dynamic(const char *name, double dh, int min_lines, double a, double bh, double bl, double heavy_s,
                    double secs, int want) {
    char line[400];
    double dw = dh * 16 / 9, now = 1.0, floor = fmin(1.0, min_lines / (dh * GAME_3D));
    double f_lo = 2, f_hi = 0, h_lo = 1e9, h_hi = 0, f_end = 0;
    int ok = 1;
    g_settings.dyn_res = true, g_settings.dyn_min = min_lines;
    while (now < secs) {
        double f = output_scale_dynamic_factor();
        double g = a + (now < heavy_s ? bh : bl) * f * f, win = 2.0, gw = g + win;
        double p = ceil(gw / 16.667 - 1e-9) * 16.667;  // (fifo: the frame lasts the next refresh)
        OutScale s;
        int w, h;
        output_scale(dw, dh, false, now, g, win, &s);
        output_scale_render_size(&w, &h);
        f = output_scale_dynamic_factor();
        f_lo = fmin(f_lo, f), f_hi = fmax(f_hi, f), f_end = f;
        h_lo = fmin(h_lo, (double)h), h_hi = fmax(h_hi, (double)h);
        ok = ok && f >= floor - 1e-6 && f <= 1.0 + 1e-6 && w > 0 && h > 0;
        now += p / 1000.0;
    }
    if (want == 0) ok = ok && f_lo <= floor + 0.01;              // (the floor was reached: not vacuous)
    else if (want == 1) ok = ok && f_lo < 0.9 && f_end >= 0.99;  // (down and back up)
    else ok = ok && f_lo >= 0.99;                                // (room throughout: never stepped down)
    snprintf(line, sizeof line, "%.0f lines, floor %.3f: factor %.2f-%.2f end %.2f, render %.0f-%.0f lines", dh, floor,
             f_lo, f_hi, f_end, h_lo, h_hi);
    check(name, ok, line);
    g_settings.dyn_res = false;
}

// (a 1080p frame: the scale the next case's refused drawable keeps)
static void first(void) {
    OutScale s;
    int w, h;
    frame(1920, 1080, RES_MATCH, false, &s, &w, &h);
}

// ---- the cases, each in its own process (the scale code's state is static)
// (a drawable with no size, before any frame: a nominal 1080p 16:9 scale, EoW's 3D at 1408x792)
static void case_refuse_cold(void) { refuse("no drawable, no frame yet", 0, 0, false, 1408, 792); }
static void case_tiers_16_9(void) { tiers("tiers at 16:9", 3840, 2160, 8); }
static void case_tiers_21_9(void) { tiers("tiers at 21:9", 3440, 1440, 8); }
static void case_tiers_32_9(void) { tiers("tiers at 32:9", 7680, 2160, 8); }
// (a 16:9 window whose tiers all fit: the cap must not log anything)
static void case_uncut(void) { tiers("tiers 1x-6x fit uncut", 3840, 2160, 6); }
static void case_eight_k(void) { eight_k(); }
// (after a frame: the scale that frame had, unchanged)
static void case_refuse_after(void) {
    OutScale s;
    int w, h;
    frame(1920, 1080, RES_MATCH, false, &s, &w, &h);
    refuse("no drawable, after a frame", 0, 0, false, w, h);
}
// (each after a 1080p frame: the scale that frame had, unchanged - and a 0 height with the camera widening, which is
// what divided by it: the window's shape is its aspect, and the cap multiplied its infinite target by 0)
static void case_negative_w(void) { first(); refuse("negative width", -1920, 1080, false, 1920, 1080); }
static void case_negative_h(void) { first(); refuse("negative height", 1920, -1080, false, 1920, 1080); }
static void case_zero_w(void) { first(); refuse("zero width", 0, 1080, false, 1920, 1080); }
static void case_zero_h(void) { first(); refuse("zero height", 1920, 0, false, 1920, 1080); }
static void case_zero_h_wide(void) { first(); refuse("zero height, reshaped", 1920, 0, true, 1920, 1080); }
static void case_zero_w_wide(void) { first(); refuse("zero width, reshaped", 0, 1080, true, 1920, 1080); }
static void case_nan(void) { first(); refuse("not a number", 0.0 / 0.0, 1080, false, 1920, 1080); }
static void case_inf(void) { first(); refuse("infinite", 1920, 1.0 / 0.0, false, 1920, 1080); }
// (a frame over 250 ms is a load or a stall, not the GPU's steady state: dynamic() keeps the loads under that)
static void case_dyn_4k(void) { dynamic("dynamic at 4K, 540p floor", 2160, 540, 3, 200, 3, 20, 60, 1); }
static void case_dyn_8k(void) { dynamic("dynamic at 8K, 540p floor", 4320, 540, 3, 60, 3, 20, 60, 1); }
static void case_dyn_4k_720(void) { dynamic("dynamic at 4K, 720p floor", 2160, 720, 3, 200, 3, 20, 60, 1); }
static void case_dyn_720(void) { dynamic("dynamic at 720 lines, 720p floor", 720, 720, 3, 200, 3, 20, 60, 1); }
static void case_dyn_calm(void) { dynamic("dynamic at 1080p, no load", 1080, 540, 3, 1, 1, 0, 30, 2); }
static void case_dyn_floor(void) { dynamic("dynamic at 4K, floor held", 2160, 540, 3, 200, 200, 0, 60, 0); }
// (the floor the setting implies, at 720 lines: 360p is 0.37 of it, so the controller can be driven down to it - a
// load that would reach 0.12 at 4K is over the 250 ms a decision ignores, and its frames would never be measured)
static void case_dyn_360(void) { dynamic("dynamic at 720 lines, 360p floor", 720, 360, 3, 200, 200, 0, 60, 0); }
static const struct { const char *name; void (*fn)(void); } cases[] = {
    {"no drawable, no frame yet", case_refuse_cold},   {"tiers at 16:9", case_tiers_16_9},
    {"tiers at 21:9", case_tiers_21_9},                {"tiers at 32:9", case_tiers_32_9},
    {"tiers 1x-6x fit uncut", case_uncut},             {"4x at 16:9 is 7680x4320", case_eight_k},
    {"no drawable, after a frame", case_refuse_after}, {"negative width", case_negative_w},
    {"negative height", case_negative_h},              {"zero width", case_zero_w},
    {"zero height", case_zero_h},                      {"zero height, reshaped", case_zero_h_wide},
    {"zero width, reshaped", case_zero_w_wide},        {"not a number", case_nan},
    {"infinite", case_inf},                            {"dynamic at 4K, 540p floor", case_dyn_4k},
    {"dynamic at 8K, 540p floor", case_dyn_8k},        {"dynamic at 4K, 720p floor", case_dyn_4k_720},
    {"dynamic at 720 lines, 720p floor", case_dyn_720}, {"dynamic at 1080p, no load", case_dyn_calm},
    {"dynamic at 4K, floor held", case_dyn_floor},     {"dynamic at 720 lines, 360p floor", case_dyn_360},
};

int main(int argc, char **argv) {
    int n = (int)(sizeof cases / sizeof *cases);
    if (argc < 2) {  // (the runner: the number of cases, then each one in a process of its own)
        printf("%d\n", n);
        return 0;
    }
    int i = atoi(argv[1]);
    if (i < 0 || i >= n) return 2;
    cases[i].fn();
    return failed;
}
"""


def check(name: str, condition: bool, detail: str = "") -> None:
    if not condition:
        failures.append(f"{name}: {detail}" if detail else name)


def build(directory: Path, max_tex: str) -> Path:
    driver = directory / "test_output_scale_8k.c"
    driver.write_text(DRIVER.replace("@MAX_TEX@", max_tex), encoding="utf-8", newline="\n")
    exe = directory / ("output-scale-test.exe" if os.name == "nt" else "output-scale-test")
    # (tools/test_pace.py's flags for pace.c; output_scale.c needs settings.h from -Iruntime and -lm for lround / fmin)
    subprocess.run(shlex.split(os.environ.get("CC", "clang")) +
                   ["-std=gnu11", "-O1", "-Iruntime", "runtime/nvn/output_scale.c", str(driver), "-lm",
                    "-o", str(exe)], cwd=ROOT, check=True)
    return exe


def run(exe: Path, arg: str = "") -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("LARECOMP_")}  # (no test override may change it)
    return subprocess.run([str(exe)] + ([arg] if arg else []), capture_output=True, text=True, env=env)


def source_checks() -> str:
    """The constants the driver is built with, taken from the production sources so the two can't drift."""
    scale = SCALE.read_text(encoding="utf-8")
    max_tex = re.search(r"#define MAX_TEX (\d+(?:\.\d+)?)", scale)
    check("source: MAX_TEX", max_tex is not None and float(max_tex.group(1)) == 16384.0,
          "runtime/nvn/output_scale.c")
    return max_tex.group(1) if max_tex else "16384.0"


def main() -> int:
    if not SCALE.is_file():
        print(f"output_scale_8k: {SCALE} is missing", file=sys.stderr)
        return 2
    max_tex = source_checks()

    with tempfile.TemporaryDirectory() as directory:
        exe = build(Path(directory), max_tex)
        count = run(exe)
        if count.returncode != 0:
            print(count.stderr, file=sys.stderr)
            return 2
        n = int(count.stdout.strip())
        mark = "texture limit"  # (alloc_scale's line when a tier is cut)
        for i in range(n):
            result = run(exe, str(i))
            line = result.stdout.strip()
            print(line)
            # (a cut size the driver printed has to have its own [scale] line: silent clamping is what this catches)
            cut = re.search(r"\| (\d+) cut$", line)
            logged = result.stderr.count(mark)
            if cut:
                check(f"case {i}: cut is logged", logged == int(cut.group(1)),
                      f"{logged} [scale] line(s) for {cut.group(1)} cut size(s)")
            else:
                check(f"case {i}: nothing cut, nothing logged", logged == 0, f"{logged} [scale] line(s)")
            if result.returncode != 0:
                failures.append(f"case {i} exited {result.returncode}")
                print(result.stderr.strip(), file=sys.stderr)

    print(f"{len(failures)} failure(s)" if failures else "all cases passed")
    for failure in failures:
        print(f"  {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
