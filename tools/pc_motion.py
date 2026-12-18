"""Offline motion-vector checker for the PC build's temporal upscaler (a proposal, executed).

STATUS: an offline check and nothing more. It reads a JSON sample document - positions and
vectors that were written by hand or exported offline - and judges each measured vector against
the two positions that sample names. It never loads an SDK, never touches a GPU, a window, the
game or `runtime/nvn/vulkan/`, and it draws no frame. Every number it prints comes from the
document it was given. Not a hardware measurement and not a game result.

What a motion vector has to be
------------------------------
`UpInputs` in `runtime/nvn/vulkan/upscaler.h` fixes the units and the direction: a motion vector
is in *render-resolution* pixels, it points from the current pixel to where that pixel was in the
previous frame (`previous - current`), it is never normalised and never in output pixels, and it
carries no jitter. Jitter is added once, on the scene pass's projection, and a temporal upscaler
must never see it a second time.

So a sample document names two positions and the vector that was measured for that pixel:

    {
      "render": [1280, 720],
      "out": [2560, 1440],
      "tolerance": 0.01,
      "jitter": [0.25, -0.5],
      "samples": [
        {"id": "rock", "current": [637.0, 360.25], "previous": [640.5, 360.25],
         "vector": [3.5, 0.0]}
      ]
    }

`render` is the scene's shaded extent, and it is the extent every vector is in. `out` is the
output extent; it is optional (default: the render extent, a native frame) and is only used to
recognise a vector that was scaled to output pixels. `tolerance` is absolute, per component, in
render pixels (default 0.01). `jitter` is the phase the frame used, if any; a sample may carry
its own `jitter` instead.

`current` and `previous` are independent, unjittered positions in render pixels: they are the
ground truth this check is built on, so they must not be derived from the vector being judged.
`vector` is what the export measured. The check is `vector == previous - current`, component by
component, within `tolerance`.

Rejections
----------
A sample is `ok` only when it matches. Otherwise it gets one reason, the first that fits, so the
same document always gets the same answer:

- `flipped-sign`: `current - previous`, so the direction is backwards;
- `output-scaled`: the right vector in output pixels (`out / render`), or in render pixels when
  the document is in output pixels (`render / out`);
- `normalized-units`: the right vector divided by the render extent, or by its larger side: a
  unit square instead of pixels;
- `jitter-contaminated`: `previous - current` plus this frame's jitter, so the jitter was applied
  twice;
- `mismatch`: none of those, so the vector is simply wrong;
- `nonfinite`: a NaN or an infinity in the sample;
- `malformed`: a missing field, a wrong type, or a vector that is not two numbers.

A diagnosis only counts when it differs from the expected vector by more than the tolerance: at a
pixel that did not move, every candidate is the zero vector and there is nothing to diagnose. A
document that cannot be checked at all - unreadable, not JSON, no `render`, no samples - is
refused before any sample is judged.

Exit status: 0 when every sample is valid, 1 when at least one is not (`invalid-vectors`), 2 when
the document or an argument was refused.

    python -B tools/pc_motion.py samples.json
    python -B tools/pc_motion.py samples.json --tolerance 0.05 --json
    python -B tools/pc_motion.py -            # the document on stdin
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from typing import Sequence

# Absolute, per component, in render pixels. A vector exported in floating point is exact to
# within a rounding error of the positions it came from; a whole pixel is not a rounding error.
DEFAULT_TOLERANCE = 0.01

OK = "ok"
FLIPPED_SIGN = "flipped-sign"
OUTPUT_SCALED = "output-scaled"
NORMALIZED_UNITS = "normalized-units"
JITTER_CONTAMINATED = "jitter-contaminated"
MISMATCH = "mismatch"
NONFINITE = "nonfinite"
MALFORMED = "malformed"

# What the report says when anything was rejected.
INVALID_VECTORS = "invalid-vectors"


class BadSample(ValueError):
    """A sample that cannot be judged at all. It carries its reason, so nothing raises upward."""

    def __init__(self, reason: str, detail: str):
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


def _is_number(value) -> bool:
    """A number, and not a bool: True is an int in Python and is never a coordinate."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _pair(value, what: str) -> tuple:
    """Two finite floats, or BadSample naming why not."""
    if not isinstance(value, (list, tuple)):
        raise BadSample(MALFORMED, f"{what} is not a pair of numbers: {value!r}")
    if len(value) != 2:
        raise BadSample(MALFORMED, f"{what} has {len(value)} value(s), not 2: {value!r}")
    pair = []
    for item in value:
        if not _is_number(item):
            raise BadSample(MALFORMED, f"{what} holds {item!r}, not a number")
        number = float(item)
        if not math.isfinite(number):
            raise BadSample(NONFINITE, f"{what} holds {item!r}")
        pair.append(number)
    return (pair[0], pair[1])


def _extent(value, what: str) -> tuple:
    """A positive whole [width, height]. A zero or negative extent is a caller bug: refuse.

    A whole-valued float is accepted: a JSON writer that stores every number as a double still
    means 1280 pixels, and refusing it would report a formatting habit as a bad document.
    """
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"{what} is a [width, height] pair, not {value!r}")
    extent = []
    for item in value:
        if isinstance(item, bool) or not _is_number(item):
            raise ValueError(f"{what} holds {item!r}, not a whole number")
        number = float(item)
        if not math.isfinite(number) or number != int(number) or number <= 0:
            raise ValueError(f"{what} holds {item!r}, not a positive whole number")
        extent.append(int(number))
    return (extent[0], extent[1])


@dataclass(frozen=True)
class Document:
    """A parsed sample document. `samples` are the raw entries, judged one at a time."""

    render: tuple
    out: tuple
    tolerance: float
    jitter: tuple | None
    samples: tuple


@dataclass(frozen=True)
class Verdict:
    """One judged sample."""

    name: str
    reason: str
    detail: str
    expected: tuple | None = None   # previous - current, when the positions could be read
    vector: tuple | None = None     # what the sample measured, when it could be read

    @property
    def valid(self) -> bool:
        return self.reason == OK

    def as_dict(self) -> dict:
        out = {"id": self.name, "reason": self.reason, "detail": self.detail}
        if self.expected is not None:
            out["expected"] = list(self.expected)
        if self.vector is not None:
            out["vector"] = list(self.vector)
        return out


@dataclass(frozen=True)
class Report:
    document: Document
    verdicts: tuple

    @property
    def invalid(self) -> tuple:
        return tuple(v for v in self.verdicts if not v.valid)

    @property
    def valid(self) -> int:
        return len(self.verdicts) - len(self.invalid)

    def as_dict(self) -> dict:
        return {"render": list(self.document.render), "out": list(self.document.out),
                "tolerance": self.document.tolerance, "samples": len(self.verdicts),
                "valid": self.valid, "invalid": len(self.invalid),
                "invalid_vectors": bool(self.invalid),
                "verdicts": [v.as_dict() for v in self.verdicts]}

    def format(self) -> str:
        render = self.document.render
        lines = [f"motion check: {len(self.verdicts)} samples, tolerance "
                 f"{self.document.tolerance:g} render pixels, vectors in render pixels "
                 f"({render[0]}x{render[1]})"]
        for verdict in self.verdicts:
            mark = "ok  " if verdict.valid else "FAIL"
            lines.append(f"  {mark} {verdict.name:<16} {verdict.reason:<20} {verdict.detail}")
        if self.invalid:
            lines.append(f"{INVALID_VECTORS} {len(self.invalid)} of {len(self.verdicts)}")
        else:
            lines.append(f"all {len(self.verdicts)} samples valid")
        return "\n".join(lines)


def parse(document, tolerance=None) -> Document:
    """A Document, or ValueError with a readable message. Nothing is judged here.

    `tolerance` overrides the document's own, so a caller can tighten or loosen a run without
    editing the file; it is validated the same way.
    """
    if not isinstance(document, dict):
        raise ValueError(f"the document is an object with samples, not {type(document).__name__}")
    if "render" not in document:
        raise ValueError("the document names no render extent")
    render = _extent(document["render"], "render")
    out = _extent(document["out"], "out") if document.get("out") is not None else render
    if tolerance is None:
        tolerance = document.get("tolerance", DEFAULT_TOLERANCE)
    if not _is_number(tolerance):
        raise ValueError(f"tolerance is a number of render pixels, not {tolerance!r}")
    tolerance = float(tolerance)
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError(f"tolerance must be positive and finite, not {tolerance!r}")
    jitter = None
    if document.get("jitter") is not None:
        try:
            jitter = _pair(document["jitter"], "jitter")
        except BadSample as bad:  # (the document's own phase is not a sample: refuse it here)
            raise ValueError(f"jitter: {bad.detail}") from None
    samples = document.get("samples")
    if not isinstance(samples, (list, tuple)) or not samples:
        raise ValueError("the document has no samples")
    return Document(render, out, tolerance, jitter, tuple(samples))


def _near(a: tuple, b: tuple, tolerance: float) -> bool:
    return abs(a[0] - b[0]) <= tolerance and abs(a[1] - b[1]) <= tolerance


def _distinct(a: tuple, b: tuple, tolerance: float) -> bool:
    """A diagnosis only says something when it is not the expected vector again."""
    return not _near(a, b, tolerance)


def _scale(vector: tuple, factor: tuple) -> tuple:
    return (vector[0] * factor[0], vector[1] * factor[1])


def judge(current, previous, vector, *, render, out, tolerance, jitter=None) -> tuple:
    """(reason, detail) for one sample. Pure: the same inputs always give the same answer."""
    expected = (previous[0] - current[0], previous[1] - current[1])
    if _near(vector, expected, tolerance):
        return OK, f"vector {vector} is previous - current ({expected})"
    flipped = (-expected[0], -expected[1])
    if _distinct(flipped, expected, tolerance) and _near(vector, flipped, tolerance):
        return FLIPPED_SIGN, (f"vector {vector} is current - previous, not previous - current "
                              f"({expected})")
    if out != render:
        # (the scene was shaded at one extent and presented at another: a vector taken in the
        # wrong one is off by exactly that ratio, in either direction)
        for factor, name in (((out[0] / render[0], out[1] / render[1]), "out / render"),
                             ((render[0] / out[0], render[1] / out[1]), "render / out")):
            scaled = _scale(expected, factor)
            if _distinct(scaled, expected, tolerance) and _near(vector, scaled, tolerance):
                return OUTPUT_SCALED, (f"vector {vector} is {expected} times {name}: motion is "
                                       f"in render pixels ({render[0]}x{render[1]}), not output "
                                       f"pixels")
    for divisor, name in ((render, "the render extent"),
                          ((max(render), max(render)), "the render extent's larger side")):
        normalized = (expected[0] / divisor[0], expected[1] / divisor[1])
        if _distinct(normalized, expected, tolerance) and _near(vector, normalized, tolerance):
            return NORMALIZED_UNITS, (f"vector {vector} is {expected} divided by {name}: motion "
                                      f"is never normalised")
    if jitter is not None:
        contaminated = (expected[0] + jitter[0], expected[1] + jitter[1])
        if _distinct(contaminated, expected, tolerance) and _near(vector, contaminated, tolerance):
            return JITTER_CONTAMINATED, (f"vector {vector} is {expected} plus jitter {jitter}: "
                                         f"jitter is added once, on the projection, and never "
                                         f"reaches the motion vectors")
    residual = max(abs(vector[0] - expected[0]), abs(vector[1] - expected[1]))
    return MISMATCH, (f"vector {vector} is not previous - current ({expected}): off by "
                      f"{residual:g}")


def check(document: Document) -> Report:
    """Judge every sample. A sample that cannot be read is reported, never raised."""
    verdicts = []
    for index, raw in enumerate(document.samples):
        name = f"sample {index}"
        if isinstance(raw, dict) and isinstance(raw.get("id"), str) and raw["id"]:
            name = raw["id"]
        if not isinstance(raw, dict):
            verdicts.append(Verdict(name, MALFORMED, f"a sample is an object, not {raw!r}"))
            continue
        try:
            for key in ("current", "previous", "vector"):
                if key not in raw:
                    raise BadSample(MALFORMED, f"no {key!r}")
            current = _pair(raw["current"], "current")
            previous = _pair(raw["previous"], "previous")
            vector = _pair(raw["vector"], "vector")
            jitter = document.jitter
            if raw.get("jitter") is not None:
                jitter = _pair(raw["jitter"], "jitter")
        except BadSample as bad:
            verdicts.append(Verdict(name, bad.reason, bad.detail))
            continue
        reason, detail = judge(current, previous, vector, render=document.render,
                               out=document.out, tolerance=document.tolerance, jitter=jitter)
        expected = (previous[0] - current[0], previous[1] - current[1])
        verdicts.append(Verdict(name, reason, detail, expected, vector))
    return Report(document, tuple(verdicts))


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
        description="Offline motion-vector checker for the PC build's temporal upscaler. It "
                    "reads a JSON sample document and compares each measured vector with the "
                    "two positions that sample names. No GPU, no window, no game.")
    parser.add_argument("document", help="the JSON sample document, or - for stdin")
    parser.add_argument("--tolerance", default=None,
                        help=f"override the document's tolerance, in render pixels (default "
                             f"{DEFAULT_TOLERANCE:g})")
    parser.add_argument("--json", action="store_true", help="the report as JSON")
    args = parser.parse_args(argv)
    try:
        raw = _load(args.document)
    except OSError as error:
        print(f"pc_motion: cannot read {args.document}: {error.strerror or error}",
              file=sys.stderr)
        return 2
    except UnicodeDecodeError as error:
        print(f"pc_motion: {args.document} is not UTF-8 text: {error.reason}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as error:
        print(f"pc_motion: {args.document} is not JSON: {error}", file=sys.stderr)
        return 2
    try:
        document = parse(raw, _tolerance(args.tolerance) if args.tolerance is not None else None)
    except ValueError as error:  # (a refused document is a report, not a traceback)
        print(f"pc_motion: {error}", file=sys.stderr)
        return 2
    report = check(document)
    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
    else:
        print("offline check: positions and vectors only, not a hardware measurement and not a "
              "game result")
        print(report.format())
    return 1 if report.invalid else 0


if __name__ == "__main__":
    sys.exit(main())
