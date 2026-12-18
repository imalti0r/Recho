"""One runner for the Windows x64 Vulkan PC checks: the eleven scripts this checkout can run without game files.

Run from the repository root:

    python -B tools/check_pc.py            # all eleven, full 7680x4320 offscreen frame
    python -B tools/check_pc.py --quick    # all eleven, 1920x1080 offscreen frame
    python -B tools/check_pc.py --only display --only pacing

It runs, in this order, with the same interpreter that started it (`sys.executable`, no shell):

    tools/test_pc_display.py        builds tools/pc_display.c with clang and probes this machine's Vulkan driver
    tools/test_pc_upscale.py        the upscaler decision model (pure arithmetic, no compiler)
    tools/test_pc_motion.py         the offline motion-vector checker, tools/pc_motion.py (pure arithmetic)
    tools/test_pc_frame.py          the offline frame-metadata checker, tools/pc_frame.py (pure arithmetic)
    tools/test_pace.py              runtime/nvn/pace.c against tools/test_pace.c (clang, simulated frames)
    tools/test_pc_pacing.py         runtime/nvn/pace.c's 90 / 120 Hz cadence against a simulated clock (clang)
    tools/test_upscaler_decide.py   the upscaler contract's decision, runtime/nvn/vulkan/upscaler_decide.c (clang)
    tools/test_upscale_probe.py     the capability probe, runtime/nvn/vulkan/upscale_probe.c (clang)
    tools/test_settings.py          runtime/settings.c, the upscaler words and the status line (clang)
    tools/test_scene_boundary.py    the scene/HUD state machine, runtime/nvn/vulkan/scene_boundary.c (clang)
    tools/test_output_scale_8k.py   runtime/nvn/output_scale.c, its tiers and a drawable with no size (clang)

The last seven compile the production files and run them, so they need clang too, but like every step here they touch
no GPU, no window and no game file. The motion and frame steps judge hand-written or offline-exported JSON documents
only: they read no frame from the game, and passing them says nothing about the game's own vectors or its exports.
The frame step needs no compiler and no driver, so it runs the same in --quick and in the full run.

Compiler: the inherited PATH is kept as it is. When PATH has no clang, the MSYS2 UCRT64 bin directory of the
Windows build guide is appended (never prepended over an inherited PATH). CC is passed through untouched, so
`CC="clang -include runtime/platform/win_compat.h"` works as it does for the other tools. Nothing is installed,
nothing is built with make, and no file in the repository is written: the tests use their own temporary folders.

Every child's stdout and stderr are printed as they are, because only stdout may be captured by a caller. The
exit status is 0 only when every step passed.
"""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent.parent

# (name, script, what it needs, extra arguments for --quick)
STEPS = (
    ("display", "tools/test_pc_display.py", "clang + a Windows x64 Vulkan 1.3 driver", ("--quick",)),
    ("upscale", "tools/test_pc_upscale.py", "python only", ()),
    ("motion", "tools/test_pc_motion.py", "python only", ()),
    ("frame", "tools/test_pc_frame.py", "python only", ()),
    ("pace", "tools/test_pace.py", "clang", ()),
    ("pacing", "tools/test_pc_pacing.py", "clang", ()),
    ("decide", "tools/test_upscaler_decide.py", "clang", ()),
    ("probe", "tools/test_upscale_probe.py", "clang", ()),
    ("settings", "tools/test_settings.py", "clang", ()),
    ("boundary", "tools/test_scene_boundary.py", "clang", ()),
    ("8k", "tools/test_output_scale_8k.py", "clang", ()),
)

# The MSYS2 UCRT64 install the Windows build guide asks for, in the places it is normally unpacked (the guide's
# default, and a relocated install). Only used when the inherited PATH has no clang: an inherited compiler always
# wins, and PATH is never reordered.
UCRT64_BIN = (
    Path("C:/msys64/ucrt64/bin"),
    Path("D:/DevEnv/msys64/ucrt64/bin"),
)


def compiler_name():
    """The first word of CC, or clang: what has to be on PATH for the steps that compile."""
    command = os.environ.get("CC", "").strip()
    if not command:
        return "clang"
    first = command.split()[0].strip("\"'")
    return first


def find_toolchain():
    """Returns (directory appended to PATH or None, note). The inherited PATH is never reordered."""
    name = compiler_name()
    # An absolute or relative path in CC names the compiler itself.
    if os.sep in name or (os.altsep and os.altsep in name):
        candidate = Path(name)
        if candidate.is_file():
            return candidate.parent, f"{candidate.name}: {candidate} (from CC, appended to PATH)"
        return None, f"{name}: named by CC but not a file"
    found = shutil.which(name)
    if found:
        return None, f"{name}: {found} (inherited PATH)"
    # CC may name a compiler that is not on PATH but that a UCRT64 bin holds (clang.exe, gcc.exe).
    for directory in UCRT64_BIN:
        for candidate in (directory / name, directory / (name + ".exe")):
            if candidate.is_file():
                return directory, f"{name}: {candidate} (appended to PATH, inherited PATH unchanged)"
    return None, f"{name}: not found on PATH or in the MSYS2 UCRT64 install"


def environment(extra_path):
    env = dict(os.environ)
    # The tests strip LARECOMP_* themselves where that matters; a caller's settings are left alone here.
    if extra_path:
        env["PATH"] = env.get("PATH", "") + os.pathsep + str(extra_path)
    return env


def run_step(name, script, args, env, timeout):
    """Runs one script and prints its real output. Returns (ok, elapsed_seconds, detail)."""
    path = ROOT / script
    if not path.is_file():
        print(f"{name}: missing {script}")
        return False, 0.0, "missing script"
    command = [sys.executable, "-B", str(path)] + list(args)
    print(f"$ {' '.join(command)}")
    started = time.monotonic()
    try:
        done = subprocess.run(command, cwd=str(ROOT), env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as expired:
        elapsed = time.monotonic() - started
        for text in (expired.stdout, expired.stderr):
            if text:
                print(text if isinstance(text, str) else text.decode("utf-8", "replace"), end="")
        print(f"{name}: timed out after {timeout:g} s")
        return False, elapsed, f"timeout after {timeout:g} s"
    elapsed = time.monotonic() - started

    # Relay keeps stdout only, so both streams are printed to stdout, stderr marked as such.
    if done.stdout:
        print(done.stdout, end="" if done.stdout.endswith("\n") else "\n")
    if done.stderr:
        print("--- stderr ---")
        print(done.stderr, end="" if done.stderr.endswith("\n") else "\n")
    ok = done.returncode == 0
    print(f"{name}: {'PASS' if ok else 'FAIL'} (exit {done.returncode}, {elapsed:.1f} s)")
    print()
    return ok, elapsed, f"exit {done.returncode}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--quick", action="store_true",
                        help="run the display probe on a 1920x1080 frame instead of 7680x4320")
    parser.add_argument("--only", action="append", default=[], metavar="NAME",
                        help="run only this step (display, pacing, upscale, motion, frame, pace, decide, probe, "
                             "settings, boundary, 8k); repeatable")
    parser.add_argument("--timeout", type=float, default=900.0, metavar="SECONDS",
                        help="per-step timeout, default 900")
    args = parser.parse_args(argv)

    known = {name for name, _, _, _ in STEPS}
    unknown = [name for name in args.only if name not in known]
    if unknown:
        parser.error(f"unknown step(s) {', '.join(unknown)}; choose from {', '.join(sorted(known))}")
    chosen = [step for step in STEPS if not args.only or step[0] in args.only]

    extra_path, note = find_toolchain()
    env = environment(extra_path)
    print(f"root: {ROOT}")
    print(f"python: {sys.executable} ({sys.version.split()[0]})")
    print(f"compiler: {note}")
    if os.environ.get("CC"):
        print(f"CC: {os.environ['CC']} (passed through)")
    print(f"steps: {', '.join(name for name, _, _, _ in chosen)}")
    print()

    results = []
    for name, script, needs, quick_args in chosen:
        step_args = list(quick_args) if (args.quick and quick_args) else []
        ok, elapsed, detail = run_step(name, script, step_args, env, args.timeout)
        results.append((name, ok, elapsed, detail, needs))

    print("summary")
    for name, ok, elapsed, detail, needs in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name:<8} {elapsed:6.1f} s  {detail}  ({needs})")
    failed = [name for name, ok, _, _, _ in results if not ok]
    passed = len(results) - len(failed)
    print(f"{passed} of {len(results)} checks passed")
    if failed:
        print("failed: " + ", ".join(failed))
        return 1
    print("These checks are a model and an offscreen probe. They are not a game run, not a physical display test "
          "and not a performance measurement of the runtime.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
