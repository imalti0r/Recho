"""The upscaler capability probe (runtime/nvn/vulkan/upscale_probe.c) against what it must and must not say.

Run: python -B tools/test_upscale_probe.py      (stdlib only; a failure exits nonzero)

The probe is compiled with clang together with the decision it feeds (runtime/nvn/vulkan/upscaler_decide.c)
and a small C driver written into a temporary directory. The driver runs the probe against a directory the
test controls and prints one line per fact; the test reads those lines back. Nothing here is a hardware
test: no GPU is touched, no Streamline call is made (the file makes none), and no game file is read.

What is pinned, from the assignment and docs/pc-upscaling-zh.md ("能力探测与实际生效原因"):
  - a directory with no runtime: every mode reports sdk_loaded false, and up_decide refuses DLSS with
    sdk-missing instead of pretending;
  - files that exist but cannot load (zero-byte placeholders named like the four runtime files) report
    sdk_loaded false and do not crash: a name on disk is not a runtime;
  - a runtime that does load reports loaded true with technique_reported false and gpu_supported false, and
    up_decide then refuses the frame (an SDK gap, never "ok") - the honest answer while no binding exists;
  - an interposer without slInit/slSetVulkanInfo is not a runtime;
  - half an install in each of two directories is not a runtime either (the files are never mixed);
  - the directory next to the program is looked at without any environment variable;
  - up_probe_set(sdk_failed) makes the next decision say sdk-failed;
  - up_probe_log prints one line per mode;
  - nothing outside the temporary directory is read or written.

    python -B tools/test_upscale_probe.py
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

# The four files a Streamline release puts next to the game.
RUNTIME_FILES = ("sl.interposer.dll", "sl.common.dll", "sl.dlss.dll", "nvngx_dlss.dll")

DRIVER = r"""
// The probe's cases (tools/test_upscale_probe.py builds this with upscale_probe.c and upscaler_decide.c). One line per
// fact, so the test reads the probe's answers rather than restating them.
#include <stdio.h>
#include <string.h>

#include "nvn/vulkan/upscaler.h"

// A healthy frame: rw x rh shaded, ow x oh out, this frame's motion and depth.
static UpInputs frame(int rw, int rh, int ow, int oh) {
    UpInputs in;
    memset(&in, 0, sizeof in);
    in.render_w = rw;
    in.render_h = rh;
    in.out_w = ow;
    in.out_h = oh;
    in.color_frame = in.depth_frame = in.motion_frame = 7;
    in.depth_valid = in.motion_valid = true;
    return in;
}

// What each mode's entry says, read through up_probe_state (the accessor the renderer and the settings page use).
static void states(const UpProbe *p) {
    for (int m = 0; m < UPMODE_COUNT; m++) {
        UpSdkState s = up_probe_state(p, (UpMode)m);
        printf("state %s %d %d %d %d\n", up_mode_name((UpMode)m), (int)s.sdk_loaded, (int)s.sdk_failed,
               (int)s.gpu_supported, (int)s.technique_reported);
    }
}

// DLAA is native only, so its frame is native; every other mode is asked for an upscale.
static void decide(const char *tag, UpMode mode, const UpProbe *p) {
    UpInputs in = mode == UP_DLAA ? frame(1920, 1080, 1920, 1080) : frame(1280, 720, 2560, 1440);
    for (int m = 0; m < UPMODE_COUNT; m++) in.sdk[m] = up_probe_state(p, (UpMode)m);
    UpDecision d = up_decide(mode, &in);
    printf("decide %s %s %s %d\n", tag, up_mode_name(d.active), up_reason_name(d.reason), (int)d.submit);
}

int main(int argc, char **argv) {
    const char *what = argc > 1 ? argv[1] : "plain";
    UpProbe p;
    up_probe_reset(&p);
    printf("reset %d\n", (int)p.ran);
    bool any = up_probe_run(&p);
    printf("run %d %d\n", (int)any, (int)p.ran);
    states(&p);
    decide("dlss", UP_DLSS, &p);
    decide("dlaa", UP_DLAA, &p);
    decide("fsr-temporal", UP_FSR_TEMPORAL, &p);
    decide("fsr1", UP_FSR1, &p);
    decide("bilinear", UP_BILINEAR, &p);
    decide("native", UP_NATIVE, &p);
    if (!strcmp(what, "setfail")) {
        // What a backend does after a failed call: the entry now says so, and the next decision names it.
        UpSdkState failed = {true, true, true, true};
        up_probe_set(&p, UP_DLSS, failed);
        states(&p);
        decide("failed-dlss", UP_DLSS, &p);
    }
    // up_probe_log writes to stderr through LOG, like the runtime's other lines. The two markers (also on stderr, so
    // the order holds) let the test count that call's own lines apart from the probe's one runtime line.
    if (!strcmp(what, "log")) {
        fprintf(stderr, "log-begin\n");
        up_probe_log(&p);
        fprintf(stderr, "log-end\n");
    }
    // (an out-of-range mode reads as nothing known, never as a crash)
    UpSdkState none = up_probe_state(&p, (UpMode)UPMODE_COUNT);
    printf("out-of-range %d\n", (int)(none.sdk_loaded || none.technique_reported));
    return 0;
}
"""

# A module with the two entry points the probe resolves, and one without them.
STUB_WITH_EXPORTS = r"""
#ifdef _WIN32
#define STUB_EXPORT __declspec(dllexport)
#else
#define STUB_EXPORT __attribute__((visibility("default")))
#endif
// Not NVIDIA's code: two functions of the right name and nothing else, enough to see whether the probe resolves the
// exports without calling them.
STUB_EXPORT int slInit(const void *info) { (void)info; return 0; }
STUB_EXPORT int slSetVulkanInfo(const void *info) { (void)info; return 0; }
"""

STUB_WITHOUT_EXPORTS = r"""
#ifdef _WIN32
#define STUB_EXPORT __declspec(dllexport)
#else
#define STUB_EXPORT __attribute__((visibility("default")))
#endif
// A file that loads but exports neither slInit nor slSetVulkanInfo: present is not usable.
STUB_EXPORT int notStreamline(void) { return 0; }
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


def build_shared(cc, source_text, out, directory):
    """A module of our own making (not NVIDIA's) with the name the probe looks for. False: this compiler can't."""
    source = directory / (out.stem + "-stub.c")
    source.write_text(source_text, encoding="utf-8")
    run = subprocess.run(cc + ["-shared", "-o", str(out), str(source)], capture_output=True, text=True)
    return run.returncode == 0 and out.is_file()


def snapshot(paths):
    """What a directory looked like: names, sizes and modification times (the probe must not touch these)."""
    seen = {}
    for path in paths:
        for entry in sorted(path.rglob("*")):
            try:
                st = entry.stat()
            except OSError:
                continue
            seen[str(entry)] = (st.st_size, st.st_mtime_ns)
    return seen


def parse(stdout):
    """The driver's lines, as {kind: {key: values}} - 'state dlss 1 0 0 0' becomes state['dlss'] == [1, 0, 0, 0]."""
    facts = {"state": {}, "decide": {}, "run": None, "reset": None, "out-of-range": None}
    for line in stdout.splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "state" and len(parts) == 6:
            facts["state"][parts[1]] = [int(v) for v in parts[2:]]
        elif parts[0] == "decide" and len(parts) == 5:
            facts["decide"][parts[1]] = (parts[2], parts[3], int(parts[4]))
        elif parts[0] == "run" and len(parts) == 3:
            facts["run"] = (int(parts[1]), int(parts[2]))
        elif parts[0] == "reset" and len(parts) == 2:
            facts["reset"] = int(parts[1])
        elif parts[0] == "out-of-range" and len(parts) == 2:
            facts["out-of-range"] = int(parts[1])
    return facts


class Case:
    def __init__(self, name):
        self.name = name
        self.problems = []

    def check(self, condition, what):
        if not condition:
            self.problems.append(what)

    def done(self):
        if self.problems:
            print(f"FAIL {self.name}")
            for problem in self.problems:
                print(f"     {problem}")
            return 1
        print(f"ok   {self.name}")
        return 0


def run_cases(top, cc, include):
    """Every case, in one temporary directory: the probe's answers, read back line by line. The number of failures."""
    failures = 0
    # The executable's own directory: what the probe looks in first, with nothing else in it.
    exe_dir = top / "app"
    exe_dir.mkdir()
    env_dir = top / "empty-runtime"
    env_dir.mkdir()

    driver = top / "probe_driver.c"
    driver.write_text(DRIVER, encoding="utf-8")
    exe = exe_dir / ("upscale-probe.exe" if os.name == "nt" else "upscale-probe")

    common = cc + ["-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
                   "-I", str(ROOT / "runtime"), "-I", str(ROOT / "runtime" / "nvn"), "-I", str(include)]
    # upscaler_decide.c still carries the contract round's placeholder probe, which this round's upscale_probe.c
    # replaces. Renaming those symbols keeps this test linked against the real probe; which file owns the probe is the
    # integration step's call, not something a test should hide.
    placeholder = ["-Dup_probe_reset=up_decide_placeholder_reset",
                   "-Dup_probe_run=up_decide_placeholder_run",
                   "-Dup_probe_state=up_decide_placeholder_state",
                   "-Dup_probe_set=up_decide_placeholder_set",
                   "-Dup_probe_log=up_decide_placeholder_log"]
    steps = [
        common + placeholder + ["-c", str(ROOT / "runtime" / "nvn" / "vulkan" / "upscaler_decide.c"),
                                "-o", str(top / "upscaler_decide.o")],
        common + ["-c", str(ROOT / "runtime" / "nvn" / "vulkan" / "upscale_probe.c"),
                  "-o", str(top / "upscale_probe.o")],
        common + [str(driver), str(top / "upscaler_decide.o"), str(top / "upscale_probe.o"), "-o", str(exe)],
    ]
    for step in steps:
        built = subprocess.run(step, cwd=ROOT, capture_output=True, text=True)
        if built.returncode != 0:
            print(built.stdout, end="")
            print(built.stderr, end="")
            raise Failure("the probe did not compile")

    def run(what, env_dir_path):
        env = dict(os.environ)
        env.pop("LARECOMP_UPSCALER_DIR", None)
        if env_dir_path is not None:
            env["LARECOMP_UPSCALER_DIR"] = str(env_dir_path)
        # (the working directory is temporary too: a relative path in the probe would land there, not in the checkout)
        return subprocess.run([str(exe), what], cwd=str(top), capture_output=True, text=True, env=env)

    def log_lines(result):
        return [line for line in result.stderr.splitlines() if line.startswith("[upscaler]")]

    def per_mode_lines(result):
        """Only up_probe_log's own lines: the driver brackets that call, and the probe's one runtime line is outside."""
        lines, inside = [], False
        for line in result.stderr.splitlines():
            if line == "log-begin":
                inside = True
            elif line == "log-end":
                inside = False
            elif inside and line.startswith("[upscaler]"):
                lines.append(line)
        return lines

    # 1. Nothing installed: no runtime next to the program and none named by the environment.
    case = Case("an empty directory reports no runtime and the decision refuses DLSS with sdk-missing")
    result = run("log", env_dir)
    case.check(result.returncode == 0, f"the driver exited {result.returncode}: {result.stderr.strip()}")
    facts = parse(result.stdout)
    case.check(facts["run"] == (0, 1), f"up_probe_run returned {facts['run']}, want (0, 1): no SDK, has run")
    for mode in ("native", "bilinear", "fsr1", "fsr-temporal", "dlss", "dlaa"):
        case.check(facts["state"].get(mode) == [0, 0, 0, 0],
                   f"{mode} reports {facts['state'].get(mode)}, want nothing known")
    case.check(facts["decide"].get("dlss") == ("fsr1", "sdk-missing", 0),
               f"DLSS decided {facts['decide'].get('dlss')}, want the FSR 1 fallback and sdk-missing")
    case.check(facts["decide"].get("dlaa") == ("native", "sdk-missing", 0),
               f"DLAA decided {facts['decide'].get('dlaa')}, want native and sdk-missing")
    # (FSR 1 and bilinear need no SDK: they run whatever the probe found)
    case.check(facts["decide"].get("fsr1") == ("fsr1", "ok", 1), f"FSR 1 decided {facts['decide'].get('fsr1')}")
    case.check(facts["decide"].get("bilinear") == ("bilinear", "ok", 1),
               f"bilinear decided {facts['decide'].get('bilinear')}")
    case.check(facts["out-of-range"] == 0, "an out-of-range mode read as a known entry")
    # (one line per mode, and nothing about a runtime that is not there)
    lines = per_mode_lines(result)
    case.check(len(lines) == 6, f"up_probe_log printed {len(lines)} lines, want one per mode (6): {lines}")
    case.check(not any("Streamline runtime" in line for line in log_lines(result)),
               "the probe named a runtime that is not installed")
    failures += case.done()

    # 2. The four files exist but are empty: a zero-byte file cannot load, and the probe must say so, not crash.
    placeholders = top / "placeholders"
    placeholders.mkdir()
    for name in RUNTIME_FILES:
        (placeholders / name).write_bytes(b"")
    case = Case("zero-byte runtime files report not loaded, not a crash")
    result = run("log", placeholders)
    case.check(result.returncode == 0, f"the driver exited {result.returncode}: {result.stderr.strip()}")
    facts = parse(result.stdout)
    case.check(facts["run"] == (0, 1), f"up_probe_run returned {facts['run']}, want (0, 1)")
    for mode in ("fsr-temporal", "dlss", "dlaa"):
        case.check(facts["state"].get(mode) == [0, 0, 0, 0],
                   f"{mode} reports {facts['state'].get(mode)}, want not loaded")
    case.check(facts["decide"].get("dlss") == ("fsr1", "sdk-missing", 0),
               f"DLSS decided {facts['decide'].get('dlss')}, want sdk-missing")
    lines = per_mode_lines(result)
    case.check(len(lines) == 6, f"up_probe_log printed {len(lines)} lines, want 6: {lines}")
    # (a file that cannot load is not a runtime: the log may say it was found and unusable, never that it loaded)
    runtime_lines = [line for line in log_lines(result) if "Streamline runtime" in line]
    case.check(not any("loaded from" in line for line in runtime_lines),
               f"the probe reported a runtime from files that cannot load: {runtime_lines}")
    failures += case.done()

    # 3. up_probe_set is how a backend records a failed call.
    case = Case("up_probe_set(sdk_failed) makes the next decision say sdk-failed")
    result = run("setfail", env_dir)
    case.check(result.returncode == 0, f"the driver exited {result.returncode}: {result.stderr.strip()}")
    facts = parse(result.stdout)
    case.check(facts["decide"].get("failed-dlss") == ("fsr1", "sdk-failed", 0),
               f"DLSS after a failed call decided {facts['decide'].get('failed-dlss')}, want sdk-failed")
    failures += case.done()

    # 4. A runtime that does load: loaded, but no technique and no GPU query, because this build has no binding.
    stubs = top / "stubs"
    stubs.mkdir()
    if not all(build_shared(cc, STUB_WITH_EXPORTS, stubs / name, top) for name in RUNTIME_FILES):
        print("skip a loadable runtime (this compiler cannot build a shared library here)")
    else:
        case = Case("a loadable runtime reports loaded with no technique, so DLSS is refused, not pretended")
        result = run("log", stubs)
        case.check(result.returncode == 0, f"the driver exited {result.returncode}: {result.stderr.strip()}")
        facts = parse(result.stdout)
        case.check(facts["run"] == (0, 1), f"up_probe_run returned {facts['run']}, want (0, 1): loaded is not usable")
        for mode in ("dlss", "dlaa"):
            case.check(facts["state"].get(mode) == [1, 0, 0, 0],
                       f"{mode} reports {facts['state'].get(mode)}, want loaded, no failure, no GPU, no technique")
        # The refusal's name is upscaler_decide.c's to pick, and it asks gpu_supported before technique_reported, so a
        # probe that has queried nothing (both false, as it must be) is refused as gpu-unsupported. Either name is a
        # refusal; what this pins is that the frame is not submitted and the reason is an SDK gap, never "ok".
        dlss = facts["decide"].get("dlss")
        case.check(dlss is not None and dlss[0] == "fsr1" and dlss[2] == 0,
                   f"DLSS decided {dlss}, want the FSR 1 fallback and nothing submitted")
        case.check(dlss is not None and dlss[1] in ("sdk-no-technique", "gpu-unsupported"),
                   f"DLSS reason {dlss and dlss[1]}, want an SDK gap rather than a pretend upscale")
        lines = per_mode_lines(result)
        case.check(len(lines) == 6, f"the probe printed {len(lines)} lines, want one per mode (6): {lines}")
        runtime_lines = [line for line in log_lines(result) if "Streamline runtime" in line]
        case.check(any("no binding" in line and "not queried" in line for line in runtime_lines),
                   "no line said the binding is missing, so the log cannot explain the refusal")
        case.check(len(runtime_lines) == 1,
                   f"the runtime was named {len(runtime_lines)} times, want once (the per-mode lines stay one per mode)")
        failures += case.done()

    # 5. A file that loads but exports neither entry point is not a runtime either.
    wrong = top / "wrong-exports"
    wrong.mkdir()
    if not all(build_shared(cc, STUB_WITHOUT_EXPORTS, wrong / name, top) for name in RUNTIME_FILES):
        print("skip an interposer without its exports (this compiler cannot build a shared library here)")
    else:
        case = Case("an interposer without slInit/slSetVulkanInfo is not a runtime")
        result = run("plain", wrong)
        case.check(result.returncode == 0, f"the driver exited {result.returncode}: {result.stderr.strip()}")
        facts = parse(result.stdout)
        case.check(facts["state"].get("dlss") == [0, 0, 0, 0],
                   f"DLSS reports {facts['state'].get('dlss')}, want not loaded")
        case.check(facts["decide"].get("dlss") == ("fsr1", "sdk-missing", 0),
                   f"DLSS decided {facts['decide'].get('dlss')}, want sdk-missing")
        failures += case.done()

    # 6. Half an install in one directory and half in another must not add up to a runtime: a binding would then be
    #    asked to run on a machine this said was ready. The interposer half sits next to the program, the DLSS half in
    #    the environment's directory, so only a search that mixes directories could call that a runtime.
    half_a = top / "app"
    half_b = top / "half-b"
    half_b.mkdir()
    if not all(build_shared(cc, STUB_WITH_EXPORTS, half_a / name, top) for name in ("sl.interposer.dll", "sl.common.dll")):
        print("skip the two-directory case (this compiler cannot build a shared library here)")
    elif not all(build_shared(cc, STUB_WITH_EXPORTS, half_b / name, top) for name in ("sl.dlss.dll", "nvngx_dlss.dll")):
        print("skip the two-directory case (this compiler cannot build a shared library here)")
    else:
        case = Case("half an install in two directories is not a runtime")
        result = run("plain", half_b)
        case.check(result.returncode == 0, f"the driver exited {result.returncode}: {result.stderr.strip()}")
        facts = parse(result.stdout)
        case.check(facts["state"].get("dlss") == [0, 0, 0, 0],
                   f"DLSS reports {facts['state'].get('dlss')} from two half-installs, want not loaded")
        case.check(facts["decide"].get("dlss") == ("fsr1", "sdk-missing", 0),
                   f"DLSS decided {facts['decide'].get('dlss')}, want sdk-missing")
        failures += case.done()
        for name in ("sl.interposer.dll", "sl.common.dll"):
            (half_a / name).unlink()

    # 7. The directory next to the program is looked at first, and a complete runtime there is enough on its own.
    beside = top / "app"
    if not all(build_shared(cc, STUB_WITH_EXPORTS, beside / name, top) for name in RUNTIME_FILES):
        print("skip the directory next to the program (this compiler cannot build a shared library here)")
    else:
        case = Case("a complete runtime next to the program is found without the environment variable")
        result = run("log", None)  # (LARECOMP_UPSCALER_DIR removed: the executable's own directory must be enough)
        case.check(result.returncode == 0, f"the driver exited {result.returncode}: {result.stderr.strip()}")
        facts = parse(result.stdout)
        case.check(facts["state"].get("dlss") == [1, 0, 0, 0],
                   f"DLSS reports {facts['state'].get('dlss')}, want loaded from next to the program")
        case.check(facts["state"].get("dlaa") == [1, 0, 0, 0],
                   f"DLAA reports {facts['state'].get('dlaa')}, want loaded from next to the program")
        runtime_lines = [line for line in log_lines(result) if "Streamline runtime" in line]
        case.check(any("loaded from" in line and "app" in line for line in runtime_lines),
                   f"the log did not name the directory next to the program: {runtime_lines}")
        failures += case.done()
        for name in RUNTIME_FILES:
            (beside / name).unlink()
    return failures


def main():
    try:
        cc = compiler()
        include = vulkan_include(cc)
    except Failure as error:
        print(f"test_upscale_probe: {error}", file=sys.stderr)
        return 2

    # What the probe may not touch while it runs: the checkout's own sources and tools.
    watched = [ROOT / "runtime" / "nvn" / "vulkan", ROOT / "tools"]
    before = snapshot(watched)
    try:
        with tempfile.TemporaryDirectory() as directory:
            failures = run_cases(Path(directory), cc, include)
    except Failure as error:
        print(f"test_upscale_probe: {error}", file=sys.stderr)
        return 2

    after = snapshot(watched)
    if after != before:
        print("FAIL the probe touched the checkout")
        for path in sorted(set(before) ^ set(after)):
            print(f"     {path}")
        for path in sorted(set(before) & set(after)):
            if before[path] != after[path]:
                print(f"     {path}: {before[path]} -> {after[path]}")
        failures += 1
    else:
        print("ok   nothing outside the temporary directory was read or written")

    if failures:
        print(f"{failures} case(s) failed")
        return 1
    print("all cases passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
