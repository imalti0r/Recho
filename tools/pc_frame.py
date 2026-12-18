"""Offline synthetic frame-metadata checker for the PC build's temporal upscaler (a proposal, executed).

STATUS: an offline check and nothing more. It reads a JSON frame document - frame numbers, extents
and motion samples that were written by hand or exported offline - and judges whether one frame's
three inputs belong to one frame at one size. It never loads an SDK, never touches a GPU, a
window, the game or `runtime/nvn/vulkan/`, and it draws no frame. Every answer comes from the
document it was given. Not a hardware measurement and not a game result.

The schema
----------
`UpInputs` in `runtime/nvn/vulkan/upscaler.h` carries one frame: the colour it upscales, that
frame's depth, that frame's motion vectors, and a frame number on each. A temporal upscaler may
only use them when all three are the same frame - the game copies the whole main depth every
frame, so one pointer holding another frame's contents is stale data - and when each was produced
at the extent the motion vectors are in. So a frame document is:

    {
      "render": [1280, 720],
      "out": [2560, 1440],
      "color":  {"frame": 42, "render": [1280, 720]},
      "depth":  {"frame": 42, "render": [1280, 720]},
      "motion": {"frame": 42, "render": [1280, 720],
                 "samples": [{"id": "rock", "current": [637.0, 360.25],
                              "previous": [640.5, 360.25], "vector": [3.5, 0.0]}]}
    }

`render` is the frame's shaded extent in whole pixels, and `out` is where it is presented
(optional: default the render extent, a native frame). Both are positive.

`color`, `depth` and `motion` are all required. Each names the frame it belongs to (`frame`, a
uint64: 0 to 2**64 - 1, an integer, never a bool) and the extent it was made at (`render`), which
must be the frame's own `render`: motion is in render pixels and colour and depth are shaded there.

`motion.samples` is the sample list `tools/pc_motion.py` checks - two independent, unjittered
positions and the vector measured for that pixel, in render pixels, `previous - current`. The
document's `tolerance` (render pixels, default 0.01) and `jitter` (the frame's phase) mean what
they mean there, and a sample may carry its own `jitter`.

Rejections
----------
One verdict per input, with one reason, the first that fits:

- `missing-input`: the section, or its `frame`, `render` or `samples`, is absent (or null);
- `malformed`: a present value of the wrong type or range - a frame number that is not a uint64,
  an extent that is not a positive whole pair, samples that are not a non-empty list;
- `size-mismatch`: the input's extent is not the frame's `render`;
- `stale-input`: the input's frame number is not the colour frame's;
- `ok`: none of those.

The motion samples are then judged by `tools/pc_motion.py` itself, so every reason it names
(`flipped-sign`, `output-scaled`, `normalized-units`, `jitter-contaminated`, `mismatch`,
`nonfinite`, `malformed`) appears here unchanged. A frame is valid only when its three inputs are
`ok` and every sample is. A document that cannot be checked at all - unreadable, not JSON, not an
object, no `render`, no input at all, a bad `out`, `tolerance` or `jitter` - is refused before any
input is judged.

Exit status: 0 when the frame is valid, 1 when it is not (`invalid-frame`), 2 when the document
or an argument was refused.

    python -B tools/pc_frame.py frame.json
    python -B tools/pc_frame.py frame.json --tolerance 0.05 --json
    python -B tools/pc_frame.py -            # the document on stdin
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from typing import Sequence

import pc_motion  # (the motion samples are its samples: one rule, one implementation)

# A frame number is a uint64. A double cannot hold one above 2**53, so a float in its place is a
# writer bug and not a formatting habit, and it is refused rather than rounded.
UINT64_MAX = (1 << 64) - 1

OK = "ok"
MISSING = "missing-input"
STALE = "stale-input"
SIZE_MISMATCH = "size-mismatch"
MALFORMED = "malformed"

# What the report says when anything was rejected.
INVALID_FRAME = "invalid-frame"

INPUTS = ("color", "depth", "motion")


class BadInput(ValueError):
    """An input that cannot be judged at all. It carries its reason, so nothing raises upward."""

    def __init__(self, reason: str, detail: str):
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


def _is_number(value) -> bool:
    """A number, and not a bool: True is an int in Python and is never a frame number."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _uint64(value, what: str) -> int:
    """A frame number in 0..2**64 - 1, or BadInput naming why not."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise BadInput(MALFORMED, f"{what} is a uint64 frame number, not {value!r}")
    if not 0 <= value <= UINT64_MAX:
        raise BadInput(MALFORMED, f"{what} is outside the uint64 range: {value!r}")
    return value


def _extent(value, what: str) -> tuple:
    """A positive whole [width, height]. A zero or negative extent is a caller bug: refuse.

    A whole-valued float is accepted, as in pc_motion: a JSON writer that stores every number as
    a double still means 1280 pixels, and refusing it would report a formatting habit as a bug.
    """
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise BadInput(MALFORMED, f"{what} is a [width, height] pair, not {value!r}")
    extent = []
    for item in value:
        if isinstance(item, bool) or not _is_number(item):
            raise BadInput(MALFORMED, f"{what} holds {item!r}, not a whole number")
        if isinstance(item, int):
            if item <= 0:
                raise BadInput(MALFORMED, f"{what} holds {item!r}, not a positive whole number")
            extent.append(item)
            continue
        number = float(item)
        if not math.isfinite(number) or number != int(number) or number <= 0:
            raise BadInput(MALFORMED, f"{what} holds {item!r}, not a positive whole number")
        extent.append(int(number))
    return (extent[0], extent[1])


def _pair(value, what: str) -> tuple:
    """Two finite floats, or BadInput naming why not."""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise BadInput(MALFORMED, f"{what} is not a pair of numbers: {value!r}")
    pair = []
    for item in value:
        if not _is_number(item):
            raise BadInput(MALFORMED, f"{what} holds {item!r}, not a number")
        try:
            number = float(item)
        except OverflowError:  # (an integer too large for a double)
            raise BadInput(MALFORMED, f"{what} holds {item!r}, not a finite number") from None
        if not math.isfinite(number):
            raise BadInput(MALFORMED, f"{what} holds {item!r}")
        pair.append(number)
    return (pair[0], pair[1])


@dataclass(frozen=True)
class Frame:
    """A parsed frame document. `color`, `depth` and `motion` are the raw sections, judged one at a
    time; None means the document did not name that input."""

    render: tuple
    out: tuple
    tolerance: float
    jitter: tuple | None
    color: object = None
    depth: object = None
    motion: object = None

    def input(self, name: str):
        return getattr(self, name)


@dataclass(frozen=True)
class Verdict:
    """One judged input."""

    name: str
    reason: str
    detail: str
    frame: int | None = None    # the frame number the input names, when it could be read
    render: tuple | None = None  # the extent it was made at, when it could be read

    @property
    def valid(self) -> bool:
        return self.reason == OK

    def as_dict(self) -> dict:
        out = {"input": self.name, "reason": self.reason, "detail": self.detail}
        if self.frame is not None:
            out["frame"] = self.frame
        if self.render is not None:
            out["render"] = list(self.render)
        return out


@dataclass(frozen=True)
class Report:
    frame: Frame
    verdicts: tuple
    vectors: object | None = None  # pc_motion.Report, when the motion samples were judged

    @property
    def invalid(self) -> tuple:
        return tuple(v for v in self.verdicts if not v.valid)

    @property
    def invalid_vectors(self) -> tuple:
        return self.vectors.invalid if self.vectors is not None else ()

    @property
    def valid(self) -> bool:
        return not self.invalid and not self.invalid_vectors

    def as_dict(self) -> dict:
        return {"render": list(self.frame.render), "out": list(self.frame.out),
                "inputs": len(self.verdicts),
                "valid_inputs": len(self.verdicts) - len(self.invalid),
                "invalid_inputs": len(self.invalid),
                "invalid_vectors": len(self.invalid_vectors),
                "invalid_frame": not self.valid,
                "verdicts": [v.as_dict() for v in self.verdicts],
                "vectors": self.vectors.as_dict() if self.vectors is not None else None}

    def format(self) -> str:
        frame = self.frame
        lines = [f"frame check: render {frame.render[0]}x{frame.render[1]}, out "
                 f"{frame.out[0]}x{frame.out[1]}, {len(self.verdicts)} inputs"]
        for verdict in self.verdicts:
            mark = "ok  " if verdict.valid else "FAIL"
            lines.append(f"  {mark} {verdict.name:<7} {verdict.reason:<15} {verdict.detail}")
        if self.vectors is not None:
            if self.invalid_vectors:
                lines.append(f"motion vectors: {len(self.invalid_vectors)} of "
                             f"{len(self.vectors.verdicts)} invalid, tolerance "
                             f"{frame.tolerance:g} render pixels")
                for verdict in self.invalid_vectors:
                    lines.append(f"  FAIL {verdict.name:<16} {verdict.reason:<20} "
                                 f"{verdict.detail}")
            else:
                lines.append(f"motion vectors: all {len(self.vectors.verdicts)} samples valid, "
                             f"tolerance {frame.tolerance:g} render pixels")
        if self.valid:
            lines.append("frame valid")
        else:
            rejected = []
            if self.invalid:
                rejected.append(f"{len(self.invalid)} of {len(self.verdicts)} inputs")
            if self.invalid_vectors:
                rejected.append(f"{len(self.invalid_vectors)} motion vectors")
            lines.append(f"{INVALID_FRAME}: {', '.join(rejected)} rejected")
        return "\n".join(lines)


def parse(document, tolerance=None) -> Frame:
    """A Frame, or ValueError with a readable message. Nothing is judged here.

    `tolerance` overrides the document's own motion tolerance, so a caller can tighten or loosen a
    run without editing the file; it is validated the same way.
    """
    if not isinstance(document, dict):
        raise ValueError(f"the document is an object with color, depth and motion, not "
                         f"{type(document).__name__}")
    if "render" not in document:
        raise ValueError("the document names no render extent")
    render = _extent(document["render"], "render")
    out = _extent(document["out"], "out") if document.get("out") is not None else render
    if tolerance is None:
        tolerance = document.get("tolerance", pc_motion.DEFAULT_TOLERANCE)
    if not _is_number(tolerance):
        raise ValueError(f"tolerance is a number of render pixels, not {tolerance!r}")
    try:
        tolerance = float(tolerance)
    except OverflowError:  # (an integer too large for a double)
        raise ValueError(f"tolerance is a number of render pixels, not {tolerance!r}") from None
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError(f"tolerance must be positive and finite, not {tolerance!r}")
    jitter = None
    if document.get("jitter") is not None:
        try:
            jitter = _pair(document["jitter"], "jitter")
        except BadInput as bad:  # (the document's own phase is not an input: refuse it here)
            raise ValueError(f"jitter: {bad.detail}") from None
    if all(document.get(name) is None for name in INPUTS):
        raise ValueError("the document names no color, depth or motion input")
    return Frame(render, out, tolerance, jitter, document.get("color"), document.get("depth"),
                 document.get("motion"))


def _read_input(name: str, raw) -> tuple:
    """(frame, render) for one input section, or BadInput naming why it cannot be read."""
    if raw is None:
        raise BadInput(MISSING, f"the document names no {name} input")
    if not isinstance(raw, dict):
        raise BadInput(MALFORMED, f"{name} is an object with frame and render, not {raw!r}")
    if "frame" not in raw:
        raise BadInput(MISSING, f"{name} names no frame number")
    number = _uint64(raw["frame"], f"{name} frame")
    if "render" not in raw:
        raise BadInput(MISSING, f"{name} names no render extent")
    render = _extent(raw["render"], f"{name} render")
    if name == "motion":
        samples = raw.get("samples")
        if samples is None:
            raise BadInput(MISSING, "motion names no samples")
        if not isinstance(samples, (list, tuple)) or not samples:
            raise BadInput(MALFORMED, f"motion samples are a non-empty list, not {samples!r}")
    return number, render


def check(frame: Frame) -> Report:
    """Judge every input and then the motion samples. Nothing raises upward."""
    verdicts: dict[str, Verdict] = {}
    read: dict[str, tuple] = {}
    for name in INPUTS:
        try:
            read[name] = _read_input(name, frame.input(name))
        except BadInput as bad:
            verdicts[name] = Verdict(name, bad.reason, bad.detail)

    # (colour is the frame the other two have to match: depth and motion carry the previous
    # frame's positions, so another frame's data cannot be used at all)
    reference = read["color"][0] if "color" in read else None
    for name in INPUTS:
        if name not in read:
            continue
        number, render = read[name]
        if render != frame.render:
            verdicts[name] = Verdict(
                name, SIZE_MISMATCH,
                f"frame {number} at {render[0]}x{render[1]}, but the frame is "
                f"{frame.render[0]}x{frame.render[1]}: motion is in render pixels and colour "
                f"and depth are shaded there", number, render)
        elif reference is not None and number != reference:
            verdicts[name] = Verdict(
                name, STALE,
                f"frame {number}, not the colour frame {reference}: another frame's data is "
                f"stale", number, render)
        else:
            verdicts[name] = Verdict(name, OK, f"frame {number}, {render[0]}x{render[1]}",
                                     number, render)

    vectors = None
    if "motion" in read:
        document = {"render": list(frame.render), "out": list(frame.out),
                    "tolerance": frame.tolerance, "samples": frame.motion["samples"]}
        if frame.jitter is not None:
            document["jitter"] = list(frame.jitter)
        try:
            vectors = pc_motion.check(pc_motion.parse(document))
        except ValueError as error:  # (everything pc_motion refuses was refused above)
            if verdicts["motion"].valid:
                verdicts["motion"] = Verdict("motion", MALFORMED, f"motion samples: {error}")

    return Report(frame, tuple(verdicts[name] for name in INPUTS), vectors)


def _load(path: str):
    if path == "-":
        return json.load(sys.stdin)
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _tolerance(text: str) -> float:
    try:
        tolerance = float(text)
    except ValueError:
        raise ValueError(f"a tolerance is a number of render pixels, not {text!r}") from None
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError(f"a tolerance is positive and finite, not {text!r}")
    return tolerance


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Offline synthetic frame-metadata checker for the PC build's temporal "
                    "upscaler. It reads a JSON frame document, judges whether the frame's colour, "
                    "depth and motion belong to one frame at one render extent, and judges the "
                    "motion samples with tools/pc_motion.py. No GPU, no window, no game.")
    parser.add_argument("document", help="the JSON frame document, or - for stdin")
    parser.add_argument("--tolerance", default=None,
                        help=f"override the document's motion tolerance, in render pixels "
                             f"(default {pc_motion.DEFAULT_TOLERANCE:g})")
    parser.add_argument("--json", action="store_true", help="the report as JSON")
    args = parser.parse_args(argv)
    try:
        raw = _load(args.document)
    except OSError as error:
        print(f"pc_frame: cannot read {args.document}: {error.strerror or error}", file=sys.stderr)
        return 2
    except UnicodeDecodeError as error:
        print(f"pc_frame: {args.document} is not UTF-8 text: {error.reason}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as error:
        print(f"pc_frame: {args.document} is not JSON: {error}", file=sys.stderr)
        return 2
    try:
        frame = parse(raw, _tolerance(args.tolerance) if args.tolerance is not None else None)
    except ValueError as error:  # (a refused document is a report, not a traceback)
        print(f"pc_frame: {error}", file=sys.stderr)
        return 2
    report = check(frame)
    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
    else:
        print("offline check: frame numbers, extents and motion samples only, not a hardware "
              "measurement and not a game result")
        print(report.format())
    return 0 if report.valid else 1


if __name__ == "__main__":
    sys.exit(main())
