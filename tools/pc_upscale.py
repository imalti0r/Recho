"""Eligibility and history model for the Windows Vulkan upscaler (a proposal, executed).

STATUS: a model. It never loads an SDK and never touches a GPU, a window, the game or
`runtime/nvn/vulkan/exec.c`; every answer is a rule from `docs/pc-upscaling-zh.md` applied to
numbers on the command line. Not a hardware measurement and not a game result.

`post_process()` (exec.c:9175) has bilinear and FSR 1 only (`runtime/settings.h:10`). A temporal
upscaler needs the finished scene before the HUD, that pass's depth, motion vectors and a jitter
phase - none of which the NVN stream carries. So this answers, per frame: may the requested mode
run, what actually ran, and why.

Rules: (1) a mode runs only if the SDK loaded, the SDK call itself did not fail, the GPU is
supported and the SDK reports the technique at runtime; requested and active are separate and
`reason` names the gap; (2) temporal modes need valid motion, valid depth, motion of the colour
frame and depth of the colour frame (a whole-frame copy leaves the same pointer holding another
frame's contents); (3) DLAA is native only and upscaling modes are upscaling only, a wrong or
non-positive extent is refused, not clamped; (4) FSR 1 and bilinear are upscaling only, native
always works; (5) a first frame, a cut, a render or output resize, a mode change and a failed SDK
call invalidate history, a healthy next frame does not; (6) fallback is a chain, never a crash:
temporal -> FSR 1 -> native; (7) frame generation is orthogonal.

    python -B tools/pc_upscale.py --mode dlss-sr --sdk --render 1280x720 \\
        --out 2560x1440 --motion --depth
"""

import argparse
import json
import sys
from dataclasses import dataclass, replace

MODES = ("native", "bilinear", "fsr1", "fsr31", "fsr-new", "dlss-sr", "dlaa")
TEMPORAL = frozenset(("fsr31", "fsr-new", "dlss-sr", "dlaa"))
UPSCALING = frozenset(("bilinear", "fsr1", "fsr31", "fsr-new", "dlss-sr"))
OK, SDK_MISSING, GPU_UNSUPPORTED = "ok", "sdk-missing", "gpu-unsupported"
SDK_NO_TECHNIQUE, SDK_FAILED = "sdk-no-technique", "sdk-failed"
EXTENTS_NOT_UPSCALING, EXTENTS_NOT_NATIVE = "extents-not-upscaling", "extents-not-native"
NO_MOTION, NO_DEPTH = "no-motion", "no-depth"
MOTION_FRAME_MISMATCH, DEPTH_FRAME_MISMATCH = "motion-frame-mismatch", "depth-frame-mismatch"
HISTORY_RESET, FIRST_FRAME, CUT, RESIZE = "history-reset", "first-frame", "cut", "resize"
MODE_CHANGE = "mode-change"


@dataclass(frozen=True)
class Caps:  # (what device.c create_device() found)
    sdk: bool = False
    gpu: bool = False
    techniques: tuple = ()  # what the SDK reports at runtime; never assumed
    sdk_failed: bool = False  # (the SDK is present but a call on it failed)


@dataclass(frozen=True)
class Frame:  # (the scene composite, before the HUD)
    render: tuple = (0, 0)
    out: tuple = (0, 0)
    motion: bool = False
    depth: bool = False
    colour_frame: int = 0
    depth_frame: int = 0
    cut: bool = False
    motion_frame: int = None  # (appended: None means the motion belongs to colour_frame)

    @property
    def upscaling(self) -> bool:
        return self.out[0] > self.render[0] and self.out[1] > self.render[1]

    @property
    def native(self) -> bool:
        return self.out == self.render

    @property
    def motion_of_colour_frame(self) -> bool:
        """Motion vectors carry the previous frame's positions: another frame's data is stale."""
        return self.motion and (self.motion_frame is None
                                or self.motion_frame == self.colour_frame)


@dataclass(frozen=True)
class History:
    valid: bool = False
    mode: str = ""
    render: tuple = (0, 0)
    out: tuple = (0, 0)
    frame: int = 0


def _why(mode: str, f: Frame, c: Caps):
    """Why the requested mode may not run, or None. Extents first, then the inputs."""
    if mode not in TEMPORAL:
        return EXTENTS_NOT_UPSCALING if mode in UPSCALING and not f.upscaling else None
    if mode == "dlaa" and not f.native:
        return EXTENTS_NOT_NATIVE
    if mode != "dlaa" and not f.upscaling:
        return EXTENTS_NOT_UPSCALING
    for ok, reason in ((c.sdk, SDK_MISSING), (not c.sdk_failed, SDK_FAILED),
                       (c.gpu, GPU_UNSUPPORTED),
                       (mode in c.techniques, SDK_NO_TECHNIQUE),
                       (f.motion, NO_MOTION), (f.depth, NO_DEPTH),
                       (f.motion_of_colour_frame, MOTION_FRAME_MISMATCH),
                       (f.depth_frame == f.colour_frame, DEPTH_FRAME_MISMATCH)):
        if not ok:
            return reason
    return None


def _check_extents(f: Frame) -> None:
    """A zero or negative extent is a caller bug, not a mode choice: refuse, never clamp."""
    for name, extent in (("render", f.render), ("out", f.out)):
        if len(extent) != 2:
            raise ValueError(f"{name} extent wants WxH, not {extent!r}")
        if extent[0] <= 0 or extent[1] <= 0:
            raise ValueError(f"{name} extent must be positive, not {extent[0]}x{extent[1]}")


def decide(mode: str, f: Frame, caps: Caps, hist: History) -> dict:
    """One frame. Pure: the same inputs always give the same decision."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    _check_extents(f)
    why = _why(mode, f, caps)
    active = ("fsr1" if f.upscaling else "native") if why else mode
    temporal = active in TEMPORAL
    reset, reason = True, why or OK
    if why is None:
        if not temporal:
            reset, reason = hist.valid, HISTORY_RESET if hist.valid else OK
        elif not hist.valid:
            reason = FIRST_FRAME
        elif hist.mode != active:
            reason = MODE_CHANGE
        elif (hist.render, hist.out) != (f.render, f.out):
            reason = RESIZE
        elif f.cut:
            reason = CUT
        else:
            reset = False
    nxt = (History(True, active, f.render, f.out, f.colour_frame) if reset and temporal
           else History() if reset else replace(hist, frame=f.colour_frame))
    return {"requested": mode, "active": active, "reason": reason, "reset_history": reset,
            "temporal": temporal, "next_history": nxt}


def _extent(text: str) -> tuple:
    w, _, h = text.lower().partition("x")
    try:
        extent = int(w), int(h)
    except ValueError:
        raise ValueError(f"want WxH, not {text!r}") from None
    if extent[0] <= 0 or extent[1] <= 0:
        raise ValueError(f"want a positive WxH, not {text!r}")
    return extent


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Upscaler eligibility and history model for the PC "
                                             "build. Model output only: no SDK, no GPU, no game.")
    p.add_argument("--mode", default="dlss-sr", choices=MODES, help="the mode asked for")
    p.add_argument("--sdk", action="store_true", help="the SDK loaded")
    p.add_argument("--sdk-failed", action="store_true",
                   help="the SDK is present but a call on it failed this frame")
    p.add_argument("--gpu", default="ok", choices=("ok", "unsupported"), help="the GPU probe")
    p.add_argument("--techniques", default="dlss-sr,dlaa,fsr31",
                   help="what the SDK reports at runtime (comma separated)")
    p.add_argument("--render", default="1280x720", help="the scene's shaded extent")
    p.add_argument("--out", default="2560x1440", help="the target extent")
    p.add_argument("--motion", action="store_true", help="motion vectors this frame are valid")
    p.add_argument("--depth", action="store_true", help="depth this frame is valid")
    p.add_argument("--motion-frame", type=int, default=None,
                   help="the frame the motion vectors belong to (default: the colour frame)")
    p.add_argument("--depth-frame", type=int, default=None,
                   help="the frame the depth belongs to (default: the colour frame)")
    p.add_argument("--frame", type=int, default=1, help="the colour frame's number")
    p.add_argument("--cut", action="store_true", help="a level change, warp or camera cut")
    p.add_argument("--history", default="none", choices=("none", "valid", "other-size"),
                   help="the history the previous frame left")
    p.add_argument("--json", action="store_true", help="the decision as JSON")
    a = p.parse_args(argv)
    try:
        render, out = _extent(a.render), _extent(a.out)
    except ValueError as error:
        print(f"pc_upscale: {error}", file=sys.stderr)
        return 2
    caps = Caps(a.sdk, a.gpu == "ok",
                tuple(t.strip() for t in a.techniques.split(",") if t.strip()), a.sdk_failed)
    f = Frame(render, out, a.motion, a.depth, a.frame,
              a.frame if a.depth_frame is None else a.depth_frame, a.cut,
              a.motion_frame)  # (None: the motion belongs to the colour frame)
    hist = History()
    if a.history != "none":
        size = render if a.history == "valid" else (render[0] // 2, render[1] // 2)
        hist = History(True, a.mode, size, out, a.frame - 1)
    try:
        d = decide(a.mode, f, caps, hist)
    except ValueError as error:  # (a refused input is a report, not a traceback)
        print(f"pc_upscale: {error}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps({k: v for k, v in d.items() if k != "next_history"}, indent=2))
        return 0
    print("model output: rules only, not a hardware measurement and not a game result")
    print(f"  requested {d['requested']}  active {d['active']}  reason {d['reason']}")
    print(f"  temporal {d['temporal']}  history reset {d['reset_history']}  "
          f"history valid {d['next_history'].valid}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
