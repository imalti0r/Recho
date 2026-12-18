"""90 / 120 Hz frame pacing (runtime/nvn/pace.c pace_other_cadence) against a simulated clock: no display, no GPU, no
game files.

Run from the repository root:

    python -B tools/test_pc_pacing.py        # every case, one process each
    python -B tools/test_pc_pacing.py -v     # the pacer's own [pace] log lines too

The driver below is written into a temporary folder and built with the production runtime/nvn/pace.c under -DPACE_TEST,
which lets a case set the Frame rate row's value (`pace_test_frame_cap`) and so the rate the cadence paces to. Each case
runs in its own process, because the cadence's grid is static. Time is simulated (plat_now_ns / plat_sleep_until_ns), as
tools/test_pace.c does for the 30 fps hold, so ten seconds of pacing take milliseconds. The clock starts at a non-zero
value (a machine that has been up for a while) so an anchor of 0 can't pass by accident.

What the cases assert, and why that is the thing to assert:

  90 / 120 for ten seconds   every frame starts on the rate's own grid: anchor + n * (1 s / rate), one frame a slot, and
                             the achieved rate is the row's. No slot skipped, none reused, and the wait is idle (the
                             pacer counts it as blocked: it isn't the game's work).
  a rate change              the first frame at the new rate starts at once (a new grid, no deadline carried over from
                             the old one) and the frames after it follow the new period; 60 hands the cadence back to
                             the emulated vsync, and 120 after it starts a new grid again.
  a stall                    the slots it runs over are let go: the frames after it return to the rate's period, no frame
                             starts before the previous one's work ended, and the frames the stall cost stay lost - no
                             catch-up burst, no debt (the grid does hand back a few frames that land mid-slot, which is
                             bounded and never recovers a slot).
  work over a slot           a machine that can't keep the rate (12 ms of work at 120) is left late, never hurried: no
                             wait at all, and no frame starts sooner than the work took.
  the old tiers              30 / 45 / 60 are the emulated vsync's cadence, not this code's grid (45's own wait is the
                             backend's, vulkan/device.c frame_cap_wait), so pace.c must leave them alone.

A pass here is arithmetic on the production cadence: not a display measurement and not a game run. Whether the game keeps
its own speed at 90 / 120 is a different claim (EoW 1.1.0 advances its world by the real frame interval) and this script
says nothing about it.
"""

import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
PACE = ROOT / "runtime" / "nvn" / "pace.c"
failures: list = []

DRIVER = r"""
// 90 / 120 Hz pacing (runtime/nvn/pace.c pace_other_cadence) against a simulated monotonic clock. Written into a
// temporary folder by tools/test_pc_pacing.py; one case per process (pace.c's cadence grid is static).
//
// A frame: the game takes its next window texture (pace_other_cadence: the rate's wait), does `work` ms of work, then
// presents (pace_frame: the measurements). Nothing here draws anything.
#include <math.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "nvn/pace.h"

#define VSYNC_NS 16666667ull

// ---- what pace.c reads
static uint64_t t_ns, cpu_ns, slept_ns;  // (the clock, this thread's CPU time, what the pacer slept)
__thread uint64_t g_blocked_ns, g_rq_wait_ns, g_rq_lock_ns, g_submit_ns, g_gpu_wait_ns, g_present_ns, g_hooks_ns;
volatile uint64_t g_vsync_count, g_vsync_ns;
uint64_t pace_test_game_mgr;
extern int pace_test_frame_cap;  // (pace.c under PACE_TEST: the Frame rate row's value)
static const char *other = "eow";  // (EoW: pace_frame's LA hold is not its path)

static void vsyncs(void) { g_vsync_count = t_ns / VSYNC_NS, g_vsync_ns = g_vsync_count * VSYNC_NS; }
uint64_t plat_now_ns(void) { return t_ns; }
void plat_sleep_until_ns(uint64_t at) {
    if (at > t_ns) slept_ns += at - t_ns, t_ns = at;
    vsyncs();
}
uint64_t plat_thread_cpu_ns(void) { return cpu_ns; }
uint64_t rq_render_cpu_ns(void) { return 0; }
int64_t pace_gpu_ns(void) { return -1; }  // (no GPU timer: the cadence is what is under test)
int game_in_play(void) { return 1; }
bool world_on_screen(void) { return true; }
const char *game_level_name(void) { return "Field"; }
uint64_t game_camera_zone(void) { return 0; }
const char *game_other(void) { return other; }
int g_nvn_present_interval = 1;  // (runtime/nvn/objects.c: the game's own present interval)
void slow_frame_present(uint64_t now, uint64_t gcpu) { (void)now, (void)gcpu; }
int output_scale_dynamic_state(void) { return 0; }

// ---- the run
#define MAX_STARTS 8192
static uint64_t start[MAX_STARTS];  // (each frame's start: plat_now_ns just after the acquire)
static int nstart, anchor = -1;     // (anchor: the frame whose start is the grid's first slot)
static int stalled = -1;            // (the frame whose work was the stall, -1: none)
static int failed;
static uint8_t game_mgr[0x500];

static void check(const char *name, int ok, const char *fmt, ...) {
    va_list ap;
    char b[512];
    va_start(ap, fmt);
    vsnprintf(b, sizeof b, fmt, ap);
    va_end(ap);
    printf("%s %-46s %s\n", ok ? "ok  " : "FAIL", name, b);
    if (!ok) failed = 1;
}

static void begin(double base_s, int cap, int interval) {
    t_ns = (uint64_t)(base_s * 1e9), cpu_ns = slept_ns = 0, g_blocked_ns = 0, nstart = 0, anchor = -1, stalled = -1;
    memset(game_mgr, 0, sizeof game_mgr);
    game_mgr[0x4e3] = 1;  // (the game allows its 30 fps mode, as its frame controller has it)
    pace_test_game_mgr = (uint64_t)(uintptr_t)game_mgr;
    pace_test_frame_cap = cap, g_nvn_present_interval = interval;
    vsyncs();
}

// One frame: the acquire (the cadence), the work, the present.
static void frame(double work) {
    pace_other_cadence();
    if (anchor < 0) anchor = nstart;
    if (nstart < MAX_STARTS) start[nstart] = t_ns;
    nstart++;
    uint64_t ns = (uint64_t)(work * 1e6);
    cpu_ns += ns, t_ns += ns;
    pace_frame();
}

// `secs` of frames at `work` ms, with one frame of `stall` ms once `at` s in (0: no stall).
static void run(double secs, double work, double stall, double at) {
    uint64_t t0 = t_ns;
    while ((t_ns - t0) < (uint64_t)(secs * 1e9)) {
        double w = work;
        if (stall > 0 && stalled < 0 && (t_ns - t0) / 1e9 >= at) stalled = nstart, w = stall;
        frame(w);
    }
}

// The grid slot a frame started in, from the anchor's start; and where pace.c put that slot (its own integer arithmetic).
static int64_t slot_of(int i, int rate) {
    return (int64_t)llround((double)(start[i] - start[anchor]) * rate / 1e9);
}
static uint64_t slot_ns(int64_t slot, int rate) {
    return start[anchor] + (uint64_t)((unsigned __int128)slot * 1000000000ull / (uint64_t)rate);
}
static double fps_of(int from, int to) { return (to - from) * 1e9 / (double)(start[to] - start[from]); }

// Every frame of [from, to] starts exactly where its slot is (within 1 us: the pacer's own deadline), and no frame reuses
// the slot of the one before it - one frame a slot, never two in one and never one catching up on a missed one.
static int grid_ok(int rate, int from, int to, char *why, size_t n) {
    for (int i = from; i <= to; i++) {
        int64_t s = slot_of(i, rate);
        uint64_t want = slot_ns(s, rate);
        if (i > from && s <= slot_of(i - 1, rate)) {
            snprintf(why, n, "frame %d reused slot %lld (no catch-up: one frame a slot)", i, (long long)s);
            return 0;
        }
        if (start[i] > want ? start[i] - want > 1000 : want - start[i] > 1000) {
            snprintf(why, n, "frame %d at %+.3f ms off slot %lld", i, (double)((int64_t)start[i] - (int64_t)want) / 1e6,
                     (long long)s);
            return 0;
        }
    }
    return 1;
}

// ---- the cases
// 90 and 120 for ten seconds: the row's rate, every frame on its grid, and the wait counted as idle (blocked).
static void case_rate(int rate, double base) {
    char why[256] = "", detail[256];
    begin(base, rate, 1);
    run(10, 5, 0, 0);
    int ok = grid_ok(rate, 1, nstart - 1, why, sizeof why);
    double fps = fps_of(0, nstart - 1);
    if (fabs(fps - rate) > rate * 0.005) ok = 0, snprintf(why, sizeof why, "%.3f fps over %d frames", fps, nstart);
    if (nstart < (int)(10 * rate) || nstart > (int)(10 * rate) + 1) ok = 0;
    if (g_blocked_ns != slept_ns || !slept_ns) ok = 0, snprintf(why, sizeof why, "%.3f s slept, %.3f s counted blocked",
                                                               slept_ns / 1e9, g_blocked_ns / 1e9);
    if (game_mgr[0x4e2] != 0 || pace_is_slow()) ok = 0, snprintf(why, sizeof why, "the game's 30 fps mode was asked for");
    snprintf(detail, sizeof detail, "%.3f fps, %d frames, %.2f ms a slot, %.2f s blocked", fps, nstart,
             (start[nstart - 1] - start[0]) / 1e6 / (nstart - 1), g_blocked_ns / 1e9);
    char name[64];
    snprintf(name, sizeof name, "%d Hz, ten seconds", rate);
    check(name, ok, "%s%s", detail, why[0] ? why : "");
}

// A rate change mid-run: the first frame at the new rate starts at once (a new grid, no deadline carried), the frames
// after it follow the new period, and 60 hands the cadence back to the emulated vsync.
static void case_switch(void) {
    static const struct { int cap; double secs; } phase[] = {{120, 3}, {90, 3}, {60, 3}, {120, 2}};
    int ok = 1;
    char why[320] = "", detail[320] = "";
    begin(1700.0, 120, 1);
    for (int p = 0; p < 4; p++) {
        uint64_t at = t_ns;
        pace_test_frame_cap = phase[p].cap, g_nvn_present_interval = 1;
        int first = nstart;
        run(phase[p].secs, 5, 0, 0);
        char d[96];
        if (start[first] != at) {  // (the new grid's first slot is now: nothing is left of the old rate's)
            ok = 0, snprintf(why, sizeof why, "at %d Hz the first frame waited %.3f ms", phase[p].cap,
                             (double)((int64_t)start[first] - (int64_t)at) / 1e6);
        }
        if (phase[p].cap > 60) {
            anchor = first;  // (this phase's own grid)
            if (!grid_ok(phase[p].cap, first + 1, nstart - 1, why, sizeof why)) ok = 0;
            double fps = fps_of(first, nstart - 1);
            if (fabs(fps - phase[p].cap) > phase[p].cap * 0.01) {
                ok = 0, snprintf(why, sizeof why, "%.2f fps at %d Hz", fps, phase[p].cap);
            }
            snprintf(d, sizeof d, "%d: %.2f fps ", phase[p].cap, fps);
        } else {  // (the vsync: 16.667 ms a frame; the first frame after a change takes the next one, so from first+2)
            double lo = 1e9, hi = 0;
            for (int i = first + 2; i < nstart; i++) {
                double gap = (double)(start[i] - start[i - 1]) / 1e6;
                lo = fmin(lo, gap), hi = fmax(hi, gap);
                if (fabs(gap - 16.666667) > 0.05) {
                    ok = 0, snprintf(why, sizeof why, "at 60 a frame came %.3f ms after the one before", gap);
                    break;
                }
            }
            snprintf(d, sizeof d, "60: %.2f fps (%.2f-%.2f ms) ", fps_of(first + 2, nstart - 1), lo, hi);
        }
        strncat(detail, d, sizeof detail - strlen(detail) - 1);
    }
    check("120 -> 90 -> 60 -> 120", ok, "%s%s", detail, why[0] ? why : "");
}

// A stall: the slots it runs over are let go - the frames after it are on the grid again at the row's rate, one a slot,
// and no frame starts before the previous frame's work ended. The grid does hand back at most a couple of frames: a
// frame that lands mid-slot starts at once and takes the next slot, so a few gaps right after the stall are short. Those
// are bounded (they can't accumulate: they never recover the missed slots) - from the fifth frame after the stall on,
// every gap is the rate's period again, and the stall's frames stay lost.
static void case_hitch(int rate, double stall_ms, double base) {
    char why[256] = "", detail[256];
    begin(base, rate, 1);
    run(8, 5, stall_ms, 3);
    int ok = 1;
    int64_t skipped = stalled >= 0 ? slot_of(stalled + 1, rate) - slot_of(stalled, rate) : -1;
    double period = 1e9 / rate, shortest = 1e9;
    if (stalled < 0 || skipped < 2) {
        ok = 0, snprintf(why, sizeof why, "the stall's frame took %lld slot(s)", (long long)skipped);
    }
    for (int i = stalled + 1; ok && i < nstart; i++) {
        double gap = (double)(start[i] - start[i - 1]) / 1e6;
        shortest = fmin(shortest, gap);
        if (gap < 5 - 0.001) {  // (a frame can't start before the previous one's work is done)
            ok = 0, snprintf(why, sizeof why, "frame %d came %.3f ms after the one before: a burst", i, gap);
        }
    }
    // (settled: from the fifth frame on, the period exactly - a catch-up would keep running at the work time)
    for (int i = stalled + 5; ok && i < nstart; i++) {
        double gap = (double)(start[i] - start[i - 1]) / 1e6;
        if (fabs(gap - period / 1e6) > 0.05) {
            ok = 0, snprintf(why, sizeof why, "frame %d came %.3f ms after the one before, not %.3f: catching up", i, gap,
                             period / 1e6);
        }
    }
    // (the slots it ran over are not recovered: the frames it cost stay lost)
    int ideal = (int)(8 * rate);
    if (ok && nstart > ideal - skipped + 3) {
        ok = 0, snprintf(why, sizeof why, "%d frames in 8 s (%d wanted, %lld lost): the stall was made up", nstart, ideal,
                         (long long)(skipped - 1));
    }
    snprintf(detail, sizeof detail, "%d frames, %lld slot(s) let go, shortest gap %.2f ms, %.2f fps after", nstart,
             (long long)(skipped - 1), shortest, fps_of(stalled + 5, nstart - 1));
    char name[96];
    snprintf(name, sizeof name, "%d Hz, a %.0f ms stall", rate, stall_ms);
    check(name, ok, "%s%s%s", detail, why[0] ? " - " : "", why);
}

// A machine that can't keep the rate (12 ms of work at 120): left late, never hurried - no wait, and no frame starts
// sooner than the work took (a catch-up would be a short gap).
static void case_too_slow(int rate, double work) {
    char why[256] = "", detail[256];
    begin(1700.0, rate, 1);
    run(6, work, 0, 0);
    int ok = 1;
    double lo = 1e9, hi = 0;
    for (int i = 1; i < nstart; i++) {
        double gap = (double)(start[i] - start[i - 1]) / 1e6;
        lo = fmin(lo, gap), hi = fmax(hi, gap);
        if (gap < work - 0.001) ok = 0, snprintf(why, sizeof why, "frame %d came %.3f ms after the one before", i, gap);
    }
    for (int i = 1; ok && i < nstart; i++) {  // (the slots still only move forward: nothing is owed)
        int64_t d = (int64_t)floor((double)(start[i] - start[0]) * rate / 1e9) -
                    (int64_t)floor((double)(start[i - 1] - start[0]) * rate / 1e9);
        if (d < 1) ok = 0, snprintf(why, sizeof why, "frame %d moved %lld slot(s)", i, (long long)d);
    }
    if (slept_ns) ok = 0, snprintf(why, sizeof why, "the pacer slept %.3f ms on a machine that can't keep the rate",
                                   slept_ns / 1e6);
    snprintf(detail, sizeof detail, "%d frames, gaps %.3f-%.3f ms (%.2f fps), nothing waited", nstart, lo, hi,
             fps_of(0, nstart - 1));
    char name[96];
    snprintf(name, sizeof name, "%d Hz with %.0f ms of work a frame", rate, work);
    check(name, ok, "%s%s", detail, why[0] ? why : "");
}

// The old tiers: 30 / 45 / 60 are the emulated vsync's cadence, not this code's grid (45's own wait is the backend's,
// vulkan/device.c frame_cap_wait), so pace.c must leave them alone: the gaps are the vsync's period exactly. The first
// frames after the grid is dropped take the next vsync from wherever the case started, so the gaps are compared from
// the fourth frame on.
static void case_old(int cap, int interval, double expect_ms, const char *note) {
    char why[256] = "";
    begin(1700.0, cap, interval);
    run(5, 5, 0, 0);
    int ok = 1;
    double lo = 1e9, hi = 0;
    for (int i = 4; i < nstart; i++) {
        double gap = (double)(start[i] - start[i - 1]) / 1e6;
        lo = fmin(lo, gap), hi = fmax(hi, gap);
        if (fabs(gap - expect_ms) > 0.05) ok = 0;
    }
    if (!ok) snprintf(why, sizeof why, "gaps %.3f-%.3f ms, not the vsync's %.3f: ", lo, hi, expect_ms);
    char name[96];
    snprintf(name, sizeof name, "the old tier %d%s", cap, note);
    check(name, ok, "%s%d frames, %.2f fps, %.3f-%.3f ms a frame", why, nstart, fps_of(4, nstart - 1), lo, hi);
}

static void case_120(void) { case_rate(120, 1700.0); }
static void case_90(void) { case_rate(90, 86400.0); }
static void case_hitch_120(void) { case_hitch(120, 50, 1700.0); }
static void case_hitch_90(void) { case_hitch(90, 20, 1700.0); }
static void case_slow_120(void) { case_too_slow(120, 12); }
static void case_tier_60(void) { case_old(60, 1, 16.666667, ""); }
static void case_tier_45(void) { case_old(45, 1, 16.666667, " (left to the backend's own wait)"); }
static void case_tier_30(void) { case_old(30, 2, 33.333333, " (present interval 2)"); }

int main(int argc, char **argv) {
    static const struct { const char *name; void (*fn)(void); } cases[] = {
        {"120 Hz, ten seconds", case_120},
        {"90 Hz, ten seconds", case_90},
        {"120 -> 90 -> 60 -> 120", case_switch},
        {"120 Hz, a 50 ms stall", case_hitch_120},
        {"90 Hz, a 20 ms stall", case_hitch_90},
        {"120 Hz with 12 ms of work a frame", case_slow_120},
        {"the old tier 60", case_tier_60},
        {"the old tier 45", case_tier_45},
        {"the old tier 30 (present interval 2)", case_tier_30},
    };
    int n = (int)(sizeof cases / sizeof *cases);
    if (argc < 2) { printf("%d\n", n); return 0; }  // (the runner: each case in its own process)
    int i = atoi(argv[1]);
    if (i < 0 || i >= n) return 2;
    (void)cases[i].name;
    cases[i].fn();
    return failed;
}
"""


def check(name: str, condition: bool, detail: str = "") -> None:
    if not condition:
        failures.append(f"{name}: {detail}" if detail else name)


def source_checks() -> None:
    """The production facts the cases rest on, read from pace.c so the two can't drift apart."""
    text = PACE.read_text(encoding="utf-8")
    high = re.search(r"static int high_rate_of\(int cap\) \{ return ([^;]+); \}", text)
    check("source: the high rates are 90 and 120", high is not None and "90" in high.group(1) and "120" in high.group(1),
          "runtime/nvn/pace.c high_rate_of")
    check("source: the high rate's cushion", re.search(r"#define PACE_HIGH_MIN_GAP_NS \d+", text) is not None,
          "runtime/nvn/pace.c PACE_HIGH_MIN_GAP_NS")
    check("source: the rate is read under PACE_TEST", re.search(r"int pace_test_frame_cap;", text) is not None,
          "runtime/nvn/pace.c pace_test_frame_cap")
    # (the cadence is what the presenting thread calls as it takes the window texture: runtime/nvn/objects.c)
    objects = (ROOT / "runtime" / "nvn" / "objects.c").read_text(encoding="utf-8")
    check("source: the acquire calls the cadence", objects.count("pace_other_cadence();") >= 2,
          "runtime/nvn/objects.c nvnWindowAcquireTexture / nvnQueueAcquireTexture")


def build(directory: Path) -> Path:
    driver = directory / "test_pc_pacing.c"
    driver.write_text(DRIVER, encoding="utf-8", newline="\n")
    exe = directory / ("pc-pacing-test.exe" if os.name == "nt" else "pc-pacing-test")
    # (tools/test_pace.py's flags: the production pace.c with PACE_TEST, settings.h from -Iruntime, -lm for llround)
    subprocess.run(shlex.split(os.environ.get("CC", "clang")) +
                   ["-std=gnu11", "-O1", "-DPACE_TEST", "-Iruntime", "runtime/nvn/pace.c", str(driver), "-lm",
                    "-o", str(exe)], cwd=ROOT, check=True)
    return exe


def main() -> int:
    verbose = "-v" in sys.argv
    if not PACE.is_file():
        print(f"pc_pacing: {PACE} is missing", file=sys.stderr)
        return 2
    source_checks()
    with tempfile.TemporaryDirectory() as directory:
        exe = build(Path(directory))
        count = subprocess.run([str(exe)], capture_output=True, text=True)
        if count.returncode != 0:
            print(count.stderr, file=sys.stderr)
            return 2
        n = int(count.stdout.strip())
        passed = 0
        for i in range(n):
            env = {k: v for k, v in os.environ.items() if not k.startswith("LARECOMP_")}
            r = subprocess.run([str(exe), str(i)], capture_output=True, text=True, env=env)
            print(r.stdout, end="")
            if verbose:
                for line in r.stderr.splitlines():
                    if line.startswith("[pace]"):
                        print("   ", line)
            if r.returncode == 0:
                passed += 1
            else:
                for line in r.stderr.splitlines():
                    print("   ", line)
    print(f"{passed} of {n} 90 / 120 Hz pacing cases passed")
    for failure in failures:
        print(f"  {failure}")
    return 0 if passed == n and not failures else 1


if __name__ == "__main__":
    sys.exit(main())
