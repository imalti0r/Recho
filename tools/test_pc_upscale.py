"""Checks the upscaler model in tools/pc_upscale.py (a proposal, executed as rules).

Run: python -B tools/test_pc_upscale.py      (stdlib only; a failure exits nonzero)

The model is not the upscaler, and nothing here is a hardware test or a game result. These pin
the rules the assignment asked for: a missing SDK, a failed SDK call, an unsupported GPU and an
unreported technique each fall back with their own reason; motion, depth, motion of another frame
and depth of another frame each block the temporal path; DLAA is native only and upscaling modes
are upscaling only; a zero or negative extent is refused rather than clamped; cuts, resizes, mode
changes and failed SDK calls invalidate history while a healthy next frame does not; and every
failure has a working restore.
"""

import ast
import contextlib
import io
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pc_upscale as m  # noqa: E402  (the module under test, next to this file)

MODULE = Path(__file__).resolve().parent / "pc_upscale.py"
failures: list = []
CAPS = m.Caps(True, True, ("dlss-sr", "dlaa", "fsr31", "fsr-new"))
UP = m.Frame((1280, 720), (2560, 1440), True, True, 7, 7)        # (a healthy upscale)
NATIVE = m.Frame((1920, 1080), (1920, 1080), True, True, 7, 7)   # (a healthy DLAA)
HIST = m.History(True, "dlss-sr", (1280, 720), (2560, 1440), 6)


def check(name: str, condition: bool, detail: str = "") -> None:
    if not condition:
        failures.append(f"{name}: {detail}" if detail else name)


def case(name):
    def run(fn):
        before = len(failures)
        try:
            fn()
        except Exception as error:  # noqa: BLE001 - a crash is a failure
            failures.append(f"{name}: raised {type(error).__name__}: {error}")
        if len(failures) == before:
            print(f"ok   {name}")
        return fn
    return run


def frame(rw=1280, rh=720, ow=2560, oh=1440, motion=True, depth=True, cf=7, df=7, cut=False,
          mf=None):
    return m.Frame((rw, rh), (ow, oh), motion, depth, cf, df, cut, mf)


def falls(name, mode, f, caps, reason):
    """A refused mode: the active one is the fallback, the reason names the gap, nothing temporal."""
    d = m.decide(mode, f, caps, m.History())
    want = "fsr1" if f.upscaling else "native"
    check(name, (d["active"], d["reason"], d["temporal"]) == (want, reason, False),
          f"{d['active']}/{d['reason']}")


@case("healthy frames run the requested mode")
def _() -> None:
    for mode, f in (("dlss-sr", UP), ("dlaa", NATIVE), ("fsr31", UP), ("fsr-new", UP)):
        # (a history left by the same mode: another mode's history is a mode change, below)
        hist = m.History(True, mode, f.render, f.out, 6)
        d = m.decide(mode, f, CAPS, hist)
        check(mode, (d["active"], d["reason"]) == (mode, m.OK), f"{d['active']}/{d['reason']}")
    d = m.decide("dlss-sr", UP, CAPS, HIST)
    check("healthy", d["temporal"] and not d["reset_history"] and d["next_history"].valid)


@case("FSR 1, bilinear and native need no SDK, motion or depth")
def _() -> None:
    bare = frame(motion=False, depth=False)
    for mode in ("fsr1", "bilinear"):
        d = m.decide(mode, bare, m.Caps(), m.History())
        check(mode, (d["active"], d["reason"], d["temporal"]) == (mode, m.OK, False), d["active"])
    check("native", m.decide("native", NATIVE, m.Caps(), m.History())["reason"] == m.OK)


@case("a missing SDK, an unsupported GPU and an unreported technique each fall back")
def _() -> None:
    falls("sdk", "dlss-sr", UP, m.Caps(False, True, ("dlss-sr",)), m.SDK_MISSING)
    falls("gpu", "dlss-sr", UP, m.Caps(True, False, ("dlss-sr",)), m.GPU_UNSUPPORTED)
    falls("technique", "dlss-sr", UP, m.Caps(True, True, ("fsr31",)), m.SDK_NO_TECHNIQUE)
    # (a newer FSR runs only when the runtime reports it: no version is assumed)
    falls("fsr-new", "fsr-new", UP, m.Caps(True, True, ("fsr31",)), m.SDK_NO_TECHNIQUE)


@case("missing or mismatched motion and depth block the temporal path")
def _() -> None:
    falls("motion", "dlss-sr", frame(motion=False), CAPS, m.NO_MOTION)
    falls("depth", "dlss-sr", frame(depth=False), CAPS, m.NO_DEPTH)
    # (a whole-frame depth copy leaves the same pointer holding another frame's contents)
    falls("depth-frame", "dlss-sr", frame(df=6), CAPS, m.DEPTH_FRAME_MISMATCH)
    falls("dlaa-motion", "dlaa", frame(1920, 1080, 1920, 1080, motion=False), CAPS, m.NO_MOTION)


@case("motion of another frame is stale and blocks every temporal mode")
def _() -> None:
    for mode, f in (("dlss-sr", frame(mf=6)), ("fsr31", frame(mf=6)), ("fsr-new", frame(mf=6)),
                    ("dlaa", frame(1920, 1080, 1920, 1080, mf=6))):
        falls(f"{mode}-motion-frame", mode, f, CAPS, m.MOTION_FRAME_MISMATCH)
    # (None keeps the old meaning: the motion belongs to the colour frame)
    d = m.decide("dlss-sr", frame(mf=None), CAPS, HIST)
    check("motion-frame-default", (d["active"], d["reason"]) == ("dlss-sr", m.OK), d["reason"])
    d = m.decide("dlss-sr", frame(mf=7), CAPS, HIST)
    check("motion-frame-same", (d["active"], d["reason"]) == ("dlss-sr", m.OK), d["reason"])
    # (both inputs are required, so a missing one is still reported before the frame check)
    falls("motion-frame-no-motion", "dlss-sr", frame(motion=False, mf=6), CAPS, m.NO_MOTION)


@case("a failed SDK call falls back and clears the temporal history")
def _() -> None:
    failed = m.Caps(True, True, ("dlss-sr", "dlaa", "fsr31"), True)
    falls("sdk-failed", "dlss-sr", UP, failed, m.SDK_FAILED)
    falls("sdk-failed-fsr31", "fsr31", UP, failed, m.SDK_FAILED)
    falls("sdk-failed-dlaa", "dlaa", NATIVE, failed, m.SDK_FAILED)
    # (a failure drops the history, and one healthy frame rebuilds it exactly once)
    bad = m.decide("dlss-sr", UP, failed, HIST)
    check("sdk-failed", bad["reset_history"] and not bad["next_history"].valid, "history kept")
    good = m.decide("dlss-sr", UP, CAPS, bad["next_history"])
    check("sdk-failed", (good["reason"], good["reset_history"]) == (m.FIRST_FRAME, True),
          f"{good['reason']}/{good['reset_history']}")
    after = m.decide("dlss-sr", UP, CAPS, good["next_history"])
    check("sdk-failed", (after["reason"], after["reset_history"]) == (m.OK, False),
          f"{after['reason']}/{after['reset_history']}")
    # (the SDK-less and failed flags are separate reasons)
    falls("sdk-missing-first", "dlss-sr", UP, m.Caps(False, True, ("dlss-sr",), True),
          m.SDK_MISSING)


@case("a zero or negative extent is refused, never clamped")
def _() -> None:
    for name, bad in (("zero-render", m.Frame((0, 0), (2560, 1440))),
                      ("zero-width", m.Frame((0, 720), (2560, 1440))),
                      ("negative", m.Frame((-1280, 720), (2560, 1440))),
                      ("zero-out", m.Frame((1280, 720), (0, 0))),
                      ("negative-out", m.Frame((1280, 720), (-2560, 1440)))):
        try:
            m.decide("dlss-sr", bad, CAPS, HIST)
        except ValueError:
            pass
        else:
            check(name, False, "a bad extent was accepted")
    check("zero-extents", True)


@case("a mode change names itself rather than ok")
def _() -> None:
    changed = m.decide("fsr31", UP, CAPS, HIST)  # (the history was made by dlss-sr)
    check("mode-change", (changed["reset_history"], changed["reason"]) == (True, m.MODE_CHANGE),
          changed["reason"])
    check("mode-change", changed["next_history"].mode == "fsr31", changed["next_history"].mode)
    same = m.decide("dlss-sr", UP, CAPS, HIST)
    check("mode-change", same["reason"] == m.OK, same["reason"])


@case("DLAA is native only, upscaling modes are upscaling only, nothing downscales")
def _() -> None:
    falls("dlaa-extent", "dlaa", UP, CAPS, m.EXTENTS_NOT_NATIVE)
    for mode in ("dlss-sr", "fsr31", "fsr-new", "fsr1", "bilinear"):
        falls(f"{mode}-extent", mode, NATIVE, CAPS, m.EXTENTS_NOT_UPSCALING)
    falls("downscale", "fsr1", frame(2560, 1440, 1280, 720), CAPS, m.EXTENTS_NOT_UPSCALING)


@case("the first frame resets history and the next healthy frame does not")
def _() -> None:
    first = m.decide("dlss-sr", UP, CAPS, m.History())
    check("first", (first["reset_history"], first["reason"]) == (True, m.FIRST_FRAME),
          first["reason"])
    second = m.decide("dlss-sr", UP, CAPS, first["next_history"])
    check("next", (second["reset_history"], second["reason"]) == (False, m.OK), second["reason"])
    check("next", second["next_history"].frame == 7)


@case("a cut resets history and the frame after it recovers")
def _() -> None:
    cut = m.decide("dlss-sr", frame(cf=8, df=8, cut=True), CAPS, HIST)
    check("cut", (cut["reset_history"], cut["reason"]) == (True, m.CUT), cut["reason"])
    after = m.decide("dlss-sr", frame(cf=9, df=9), CAPS, cut["next_history"])
    check("cut", (after["reset_history"], after["reason"]) == (False, m.OK), after["reason"])


@case("a render or output resize and a mode change invalidate history")
def _() -> None:
    resized = m.decide("dlss-sr", frame(1600, 900), CAPS, HIST)
    check("resize", (resized["reset_history"], resized["reason"]) == (True, m.RESIZE),
          resized["reason"])
    check("resize", resized["next_history"].render == (1600, 900), "wrong history extent")
    out = m.decide("dlss-sr", frame(ow=1920, oh=1080), CAPS, HIST)
    check("out-resize", (out["reset_history"], out["reason"]) == (True, m.RESIZE), out["reason"])
    mode = m.decide("fsr31", UP, CAPS, HIST)  # (the history was made by dlss-sr)
    check("mode-change", mode["reset_history"] and mode["next_history"].mode == "fsr31")


@case("leaving the temporal path drops the history")
def _() -> None:
    d = m.decide("dlss-sr", UP, m.Caps(), HIST)  # (falls back to fsr1)
    check("leave", d["reset_history"] and not d["next_history"].valid)


@case("a failure is followed by a working restore")
def _() -> None:
    bad = m.decide("dlss-sr", frame(motion=False), CAPS, HIST)
    check("restore", bad["active"] == "fsr1", bad["active"])
    good = m.decide("dlss-sr", UP, CAPS, bad["next_history"])
    check("restore", (good["active"], good["reset_history"]) == ("dlss-sr", True), good["active"])


@case("an unknown mode is refused")
def _() -> None:
    try:
        m.decide("magic", UP, CAPS, HIST)
    except ValueError:
        return
    check("unknown-mode", False, "an unknown mode was accepted")


@case("the CLI reports the decision, emits JSON and refuses a bad extent")
def _() -> None:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = m.main(["--mode", "dlss-sr", "--sdk", "--render", "1280x720", "--out",
                       "2560x1440", "--motion", "--depth", "--history", "valid"])
    text = out.getvalue()
    check("cli", code == 0 and "active dlss-sr" in text, text)
    check("cli", "not a hardware measurement" in text)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        m.main(["--mode", "dlaa", "--render", "1920x1080", "--out", "1920x1080", "--json"])
    data = json.loads(out.getvalue())
    check("cli-json", (data["active"], data["reason"]) == ("native", m.SDK_MISSING), str(data))
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        check("cli-bad", m.main(["--render", "1280by720"]) == 2)
    check("cli-bad", "pc_upscale:" in err.getvalue())


@case("the CLI refuses a zero or negative extent with exit 2 and no traceback")
def _() -> None:
    for args in (["--render", "0x0"], ["--render", "0x720"], ["--out", "0x0"],
                 ["--render", "-1280x720"], ["--out", "-2560x1440"]):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = m.main(["--mode", "dlss-sr", "--sdk", "--motion", "--depth", "--json"]
                          + args)
        check("cli-zero", code == 2, f"{args} -> {code}")
        check("cli-zero", "pc_upscale:" in err.getvalue(), err.getvalue())
        check("cli-zero", "Traceback" not in err.getvalue(), "a traceback escaped")


@case("the CLI carries a stale motion frame and a failed SDK call")
def _() -> None:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        m.main(["--mode", "dlss-sr", "--sdk", "--render", "1280x720", "--out", "2560x1440",
                "--motion", "--depth", "--frame", "7", "--motion-frame", "6", "--json"])
    data = json.loads(out.getvalue())
    check("cli-motion-frame", (data["active"], data["reason"])
          == ("fsr1", m.MOTION_FRAME_MISMATCH), str(data))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        m.main(["--mode", "dlss-sr", "--sdk", "--sdk-failed", "--render", "1280x720", "--out",
                "2560x1440", "--motion", "--depth", "--json"])
    data = json.loads(out.getvalue())
    check("cli-sdk-failed", (data["active"], data["reason"]) == ("fsr1", m.SDK_FAILED), str(data))
    # (the motion frame defaults to the colour frame, as --depth-frame always did)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        m.main(["--mode", "dlss-sr", "--sdk", "--render", "1280x720", "--out", "2560x1440",
                "--motion", "--depth", "--frame", "7", "--json"])
    data = json.loads(out.getvalue())
    check("cli-motion-default", data["active"] == "dlss-sr", str(data))


@case("a real CLI run exits 2 on a zero extent and 0 on a good one")
def _() -> None:
    base = [sys.executable, "-B", str(MODULE)]
    good = subprocess.run(base + ["--mode", "dlss-sr", "--sdk", "--render", "1280x720",
                                  "--out", "2560x1440", "--motion", "--depth", "--json"],
                          capture_output=True, text=True)
    check("process-good", good.returncode == 0, good.stderr)
    check("process-good", json.loads(good.stdout)["active"] == "dlss-sr", good.stdout)
    bad = subprocess.run(base + ["--mode", "dlss-sr", "--sdk", "--render", "0x0", "--out",
                                 "7680x4320", "--motion", "--depth", "--sdk", "--json"],
                         capture_output=True, text=True)
    check("process-bad", bad.returncode == 2, str(bad.returncode))
    check("process-bad", "pc_upscale:" in bad.stderr, bad.stderr)
    check("process-bad", "Traceback" not in bad.stderr, bad.stderr)
    check("process-bad", bad.stdout.strip() == "", bad.stdout)


@case("the module imports only the standard library and says what it is")
def _() -> None:
    used = set()
    for node in ast.walk(ast.parse(MODULE.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            used.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            check("imports", node.level == 0, "a relative import")
            used.add((node.module or "").split(".")[0])
    allowed = {"__future__", "argparse", "dataclasses", "json", "sys"}
    check("imports", used <= allowed, f"unexpected imports: {sorted(used - allowed)}")
    doc = (m.__doc__ or "").lower()
    check("imports", "never loads an sdk" in doc, "no SDK disclaimer")
    check("imports", "not a hardware measurement" in doc, "no measurement disclaimer")


def main() -> int:
    print(f"{len(failures)} failure(s)" if failures else "all cases passed")
    for failure in failures:
        print(f"  {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
