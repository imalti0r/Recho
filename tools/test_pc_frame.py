"""Checks the offline synthetic frame-metadata checker in tools/pc_frame.py.

Run: python -B tools/test_pc_frame.py      (stdlib only; a failure exits nonzero)

The checker is not the game and nothing here is a hardware test or a game result. These pin the
rules the data contract states: one frame's colour, depth and motion carry the same uint64 frame
number, each was made at the frame's own render extent, and the motion samples are the ones
tools/pc_motion.py judges. Every case is a small synthetic document, so a document a correct
export would produce passes and a document a broken export would produce fails with its own
reason.
"""

import ast
import contextlib
import io
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pc_frame as f  # noqa: E402  (the module under test, next to this file)
import pc_motion as m  # noqa: E402  (the checker it reuses)

MODULE = Path(__file__).resolve().parent / "pc_frame.py"
failures: list = []
RENDER = [1280, 720]
OUT = [2560, 1440]
FRAME = 42
SAMPLES = [{"id": "rock", "current": [637.0, 360.25], "previous": [640.5, 360.25],
            "vector": [3.5, 0.0]}]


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


def section(number=FRAME, render=None, samples=None):
    """One input section in the shape tools/pc_frame.py documents."""
    entry = {"frame": number, "render": list(render or RENDER)}
    if samples is not None:
        entry["samples"] = samples
    return entry


ABSENT = object()  # (a section the document does not name, as opposed to one it names empty)


def doc(color=ABSENT, depth=ABSENT, motion=ABSENT, render=None, out=None, tolerance=None,
        jitter=None, **extra):
    """A frame document in the shape tools/pc_frame.py documents."""
    document = {"render": list(render or RENDER),
                "color": section() if color is ABSENT else color,
                "depth": section() if depth is ABSENT else depth,
                "motion": section(samples=SAMPLES) if motion is ABSENT else motion}
    if out is not None:
        document["out"] = list(out)
    if tolerance is not None:
        document["tolerance"] = tolerance
    if jitter is not None:
        document["jitter"] = list(jitter)
    document.update(extra)
    return document


def reasons(document):
    report = f.check(f.parse(document))
    return {v.name: v.reason for v in report.verdicts}


@case("a consistent frame passes")
def _() -> None:
    report = f.check(f.parse(doc()))
    check("valid", report.valid, str([v.detail for v in report.invalid]))
    check("valid", all(v.valid for v in report.verdicts))
    check("valid", [v.name for v in report.verdicts] == ["color", "depth", "motion"])
    check("valid", len(report.invalid_vectors) == 0)
    # (the motion verdict names the frame and the extent it judged)
    motion = report.verdicts[2]
    check("valid", (motion.frame, motion.render) == (FRAME, tuple(RENDER)),
          f"{motion.frame} {motion.render}")


@case("the uint64 frame number is accepted across its whole range")
def _() -> None:
    for number in (0, 1, 2 ** 53 + 1, (1 << 64) - 1):
        report = f.check(f.parse(doc(color=section(number), depth=section(number),
                                     motion=section(number, samples=SAMPLES))))
        check(f"uint64-{number}", report.valid, str([v.detail for v in report.invalid]))


@case("a missing input is named, never folded into one failure")
def _() -> None:
    check("no-color", reasons(doc(color=None))["color"] == f.MISSING)
    # (an absent section is the same as an explicit null)
    absent = doc()
    del absent["color"]
    check("absent-color", reasons(absent)["color"] == f.MISSING)
    document = doc()
    document["depth"] = None
    check("null-depth", reasons(document)["depth"] == f.MISSING)
    # (a section without its frame number, its extent or its samples)
    no_frame = {"render": list(RENDER)}
    no_render = {"frame": FRAME}
    check("no-frame", reasons(doc(color=no_frame))["color"] == f.MISSING)
    check("no-render", reasons(doc(depth=no_render))["depth"] == f.MISSING)
    check("no-samples", reasons(doc(motion={"frame": FRAME, "render": list(RENDER)}))["motion"]
          == f.MISSING)


@case("malformed metadata is refused with its own reason")
def _() -> None:
    bad_frames = [(-1, "negative"), (1.0, "float"), ("42", "text"), (True, "bool"),
                  (None, "null"), (1 << 64, "over-uint64")]
    for number, name in bad_frames:
        got = reasons(doc(depth=section(number)))["depth"]
        check(f"frame-{name}", got == f.MALFORMED, f"{name}: {got}")
    bad_extents = [([1280], "short"), ([1280, 720, 1], "long"), ([0, 720], "zero"),
                   ([-1280, 720], "negative"), ([1280.5, 720], "fractional"),
                   (["1280", 720], "text"), ([True, 720], "bool"), ("1280x720", "string"),
                   ([math.inf, 720], "inf")]
    for extent, name in bad_extents:
        got = reasons(doc(depth=section(render=extent)))["depth"]
        check(f"extent-{name}", got == f.MALFORMED, f"{name}: {got}")
    for samples, name in (([], "empty"), ({"a": 1}, "object"), ("samples", "text")):
        got = reasons(doc(motion=section(samples=samples)))["motion"]
        check(f"samples-{name}", got == f.MALFORMED, f"{name}: {got}")
    for raw, name in (("color", "string"), ([1, 2], "list"), (42, "number")):
        got = reasons(doc(color=raw))["color"]
        check(f"section-{name}", got == f.MALFORMED, f"{name}: {got}")


@case("depth or motion from another frame is stale")
def _() -> None:
    got = reasons(doc(depth=section(FRAME + 1)))
    check("depth-stale", got["depth"] == f.STALE, got["depth"])
    check("depth-stale", got["color"] == f.OK and got["motion"] == f.OK, str(got))
    got = reasons(doc(motion=section(FRAME - 1, samples=SAMPLES)))
    check("motion-stale", got["motion"] == f.STALE, got["motion"])
    check("motion-stale", got["color"] == f.OK and got["depth"] == f.OK, str(got))
    # (the colour frame is the reference, so a colour frame alone cannot be stale)
    got = reasons(doc(color=section(FRAME + 7), depth=section(FRAME + 7),
                      motion=section(FRAME + 7, samples=SAMPLES)))
    check("all-moved", all(reason == f.OK for reason in got.values()), str(got))
    # (the detail names both frames, so the report is usable without the document)
    verdict = [v for v in f.check(f.parse(doc(depth=section(FRAME + 1)))).verdicts
               if v.name == "depth"][0]
    check("stale-detail", f"{FRAME + 1}" in verdict.detail and f"{FRAME}" in verdict.detail,
          verdict.detail)


@case("an input made at another extent is a size mismatch")
def _() -> None:
    got = reasons(doc(depth=section(render=[1920, 1080])))
    check("depth-size", got["depth"] == f.SIZE_MISMATCH, got["depth"])
    got = reasons(doc(motion=section(render=[640, 360], samples=SAMPLES)))
    check("motion-size", got["motion"] == f.SIZE_MISMATCH, got["motion"])
    # (the output extent is not the render extent: motion stays in render pixels)
    got = reasons(doc(render=RENDER, out=OUT, color=section(render=OUT),
                      depth=section(render=OUT), motion=section(render=OUT, samples=SAMPLES)))
    check("output-is-not-render", all(r == f.SIZE_MISMATCH for r in got.values()), str(got))
    # (a size mismatch is named before the frame numbers are compared)
    got = reasons(doc(depth=section(FRAME + 1, render=[1920, 1080])))
    check("size-first", got["depth"] == f.SIZE_MISMATCH, got["depth"])


@case("the motion samples are judged by tools/pc_motion.py, with its own reasons")
def _() -> None:
    cases = [
        ("flipped", {"id": "a", "current": [640.0, 360.0], "previous": [637.0, 360.0],
                     "vector": [3.0, 0.0]}, m.FLIPPED_SIGN),
        ("scaled", {"id": "b", "current": [640.0, 360.0], "previous": [637.0, 360.0],
                    "vector": [-6.0, 0.0]}, m.OUTPUT_SCALED),
        ("normalized", {"id": "c", "current": [640.0, 360.0], "previous": [636.5, 360.0],
                        "vector": [-3.5 / 1280, 0.0]}, m.NORMALIZED_UNITS),
        ("mismatch", {"id": "d", "current": [640.0, 360.0], "previous": [637.0, 360.0],
                      "vector": [7.5, 1.0]}, m.MISMATCH),
        ("nan", {"id": "e", "current": [640.0, 360.0], "previous": [637.0, 360.0],
                 "vector": [math.nan, 0.0]}, m.NONFINITE),
        ("broken", {"id": "f"}, m.MALFORMED),
    ]
    for name, sample, expected in cases:
        report = f.check(f.parse(doc(motion=section(samples=[sample]), out=OUT)))
        got = [v.reason for v in report.invalid_vectors]
        check(name, got == [expected], f"{name}: {got}")
        check(name, not report.valid, f"{name}: the frame passed with a bad vector")
        check(name, all(v.valid for v in report.verdicts), f"{name}: an input was blamed")
    # (a good vector next to a bad one does not hide the good one)
    report = f.check(f.parse(doc(motion=section(samples=[
        SAMPLES[0], {"id": "bad", "current": [1.0, 2.0], "previous": [4.0, 2.0],
                     "vector": [-3.0, 0.0]}]))))
    check("mixed", [v.reason for v in report.invalid_vectors] == [m.FLIPPED_SIGN],
          str([v.reason for v in report.invalid_vectors]))
    # (the document's jitter reaches the samples: the phase was applied twice)
    report = f.check(f.parse(doc(jitter=[0.25, -0.5], motion=section(samples=[
        {"id": "j", "current": [640.0, 360.0], "previous": [637.0, 360.0],
         "vector": [-2.75, -0.5]}]))))
    check("jitter", [v.reason for v in report.invalid_vectors] == [m.JITTER_CONTAMINATED],
          str([v.reason for v in report.invalid_vectors]))
    # (a motion section with no frame is blamed before its samples are judged)
    report = f.check(f.parse(doc(motion={"render": list(RENDER), "samples": [
        {"id": "a", "current": [1.0, 2.0], "previous": [4.0, 2.0], "vector": [3.0, 0.0]}]})))
    check("motion-no-frame", [v.reason for v in report.verdicts]
          == [f.OK, f.OK, f.MISSING], str([v.reason for v in report.verdicts]))


@case("the tolerance is honoured, and it is the document's or the caller's")
def _() -> None:
    sloppy = {"id": "sloppy", "current": [10.0, 10.0], "previous": [13.0, 10.0],
              "vector": [3.005, 0.0]}
    check("default", f.check(f.parse(doc(motion=section(samples=[sloppy])))).valid)
    report = f.check(f.parse(doc(motion=section(samples=[sloppy]), tolerance=0.001)))
    check("tight", not report.valid and report.invalid_vectors[0].reason == m.MISMATCH,
          str([v.reason for v in report.invalid_vectors]))
    # (the caller's tolerance reaches parse as well as the CLI, and it wins over the document's)
    document = doc(motion=section(samples=[sloppy]), tolerance=0.001)
    check("parse-override", f.check(f.parse(document, 0.5)).valid)
    check("parse-document", not f.check(f.parse(document)).valid)
    for bad in (0, -1, math.inf, "loose", True):
        try:
            f.parse(document, bad)
        except ValueError:
            continue
        check("parse-bad-tolerance", False, f"{bad!r} was accepted")


@case("a document that cannot be checked at all is refused")
def _() -> None:
    refused = [
        ("not-object", [1, 2, 3]),
        ("no-render", {"color": section(), "depth": section(),
                       "motion": section(samples=SAMPLES)}),
        ("no-inputs", {"render": RENDER}),
        ("zero-render", dict(doc(), render=[0, 720])),
        ("fractional-render", dict(doc(), render=[1280.5, 720])),
        ("render-not-pair", dict(doc(), render=[1280])),
        ("zero-out", dict(doc(), out=[0, 0])),
        ("out-not-pair", dict(doc(), out=[2560])),
        ("zero-tolerance", doc(tolerance=0)),
        ("negative-tolerance", doc(tolerance=-1)),
        ("text-tolerance", doc(tolerance="loose")),
        ("bad-jitter", doc(jitter=[0.5])),
        ("nan-jitter", doc(jitter=[math.nan, 0.0])),
        ("text-jitter", doc(jitter="0,0")),
    ]
    for name, document in refused:
        try:
            f.parse(document)
        except ValueError:
            continue
        check(name, False, "a bad document was accepted")
    # (a JSON writer that stores extents as doubles still means 1280 pixels)
    parsed = f.parse(dict(doc(), render=[1280.0, 720.0], out=[2560.0, 1440.0]))
    check("float-extent", (parsed.render, parsed.out) == (tuple(RENDER), tuple(OUT)),
          f"{parsed.render} {parsed.out}")


@case("parse does not judge, and check does not change the document")
def _() -> None:
    document = doc()
    parsed = f.parse(document)
    check("pure", parsed.motion["samples"] == document["motion"]["samples"])
    first = reasons(document)
    second = reasons(document)
    check("repeat", first == second, f"{first} != {second}")
    check("pure", document["motion"]["samples"] == SAMPLES)


@case("every input is judged, so one bad input does not hide the rest")
def _() -> None:
    report = f.check(f.parse(doc(depth=section(FRAME + 1),
                                 motion=section(render=[640, 360], samples=SAMPLES))))
    check("all", len(report.verdicts) == 3, str(len(report.verdicts)))
    check("all", [v.reason for v in report.verdicts] == [f.OK, f.STALE, f.SIZE_MISMATCH],
          str([v.reason for v in report.verdicts]))
    check("all", report.as_dict()["invalid_frame"] is True)
    check("all", (report.as_dict()["invalid_inputs"], report.as_dict()["valid_inputs"]) == (2, 1),
          str(report.as_dict()))


@case("the CLI passes a good frame, reports a bad one and exits 1")
def _() -> None:
    with tempfile.TemporaryDirectory() as folder:
        good = Path(folder) / "good.json"
        good.write_text(json.dumps(doc()), encoding="utf-8")
        bad = Path(folder) / "bad.json"
        bad.write_text(json.dumps(doc(depth=section(FRAME + 1))), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = f.main([str(good)])
        text = out.getvalue()
        check("cli-good", code == 0, f"exit {code}: {text}")
        check("cli-good", "frame valid" in text, text)
        check("cli-good", "not a hardware measurement" in text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = f.main([str(bad)])
        text = out.getvalue()
        check("cli-bad", code == 1, f"exit {code}: {text}")
        check("cli-bad", f.INVALID_FRAME in text, text)
        check("cli-bad", f.STALE in text, text)


@case("the CLI emits JSON with every verdict")
def _() -> None:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "mixed.json"
        path.write_text(json.dumps(doc(depth=section(FRAME + 1), motion=section(samples=[
            SAMPLES[0], {"id": "bad", "current": [640.0, 360.0], "previous": [637.0, 360.0],
                         "vector": [-6.0, 0.0]}]), out=OUT)), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = f.main([str(path), "--json"])
        data = json.loads(out.getvalue())
        check("json-exit", code == 1, f"exit {code}")
        check("json", data["render"] == RENDER and data["out"] == OUT, str(data))
        check("json", (data["inputs"], data["invalid_inputs"]) == (3, 1), str(data))
        check("json", [v["reason"] for v in data["verdicts"]]
              == [f.OK, f.STALE, f.OK], str(data["verdicts"]))
        check("json", data["invalid_vectors"] == 1, str(data))
        check("json", data["vectors"]["verdicts"][1]["reason"] == m.OUTPUT_SCALED, str(data))
        check("json", data["invalid_frame"] is True)


@case("the CLI refuses an unreadable or non-JSON document with exit 2 and no traceback")
def _() -> None:
    with tempfile.TemporaryDirectory() as folder:
        missing = Path(folder) / "absent.json"
        broken = Path(folder) / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        refused = Path(folder) / "refused.json"
        refused.write_text(json.dumps({"render": RENDER}), encoding="utf-8")
        binary = Path(folder) / "binary.json"
        binary.write_bytes(b"\xff\xfe\x00\x01")
        for name, argv in (("missing", [str(missing)]), ("broken", [str(broken)]),
                           ("refused", [str(refused)]), ("binary", [str(binary)]),
                           ("tolerance", [str(refused), "--tolerance", "0"]),
                           ("tolerance-text", [str(refused), "--tolerance", "loose"])):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = f.main(argv)
            check(name, code == 2, f"{name}: exit {code}")
            check(name, "pc_frame:" in err.getvalue(), err.getvalue())
            check(name, "Traceback" not in err.getvalue(), "a traceback escaped")
            check(name, err.getvalue().startswith("pc_frame:"), err.getvalue())


@case("the CLI's --tolerance override changes the verdict")
def _() -> None:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "sloppy.json"
        path.write_text(json.dumps(doc(motion=section(samples=[
            {"id": "sloppy", "current": [10.0, 10.0], "previous": [13.0, 10.0],
             "vector": [3.4, 0.0]}]))), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = f.main([str(path), "--tolerance", "0.5"])
        check("override", code == 0, f"exit {code}: {out.getvalue()}")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = f.main([str(path), "--tolerance", "0.001"])
        check("override", code == 1, f"exit {code}: {out.getvalue()}")
        check("override", "0.001 render pixels" in out.getvalue(), out.getvalue())


@case("the CLI reads the document on stdin")
def _() -> None:
    text = json.dumps(doc())
    stdin, sys.stdin = sys.stdin, io.StringIO(text)
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = f.main(["-"])
    finally:
        sys.stdin = stdin
    check("stdin", code == 0, f"exit {code}: {out.getvalue()}")
    check("stdin", "frame valid" in out.getvalue(), out.getvalue())


@case("a real CLI run exits 0 on a good frame and 1 on a bad one")
def _() -> None:
    base = [sys.executable, "-B", str(MODULE)]
    with tempfile.TemporaryDirectory() as folder:
        good = Path(folder) / "good.json"
        good.write_text(json.dumps(doc()), encoding="utf-8")
        bad = Path(folder) / "bad.json"
        bad.write_text(json.dumps(doc(motion=section(samples=[
            {"id": "wrong", "current": [640.0, 360.0], "previous": [637.0, 360.0],
             "vector": [9.0, 0.0]}]), out=OUT)), encoding="utf-8")
        done = subprocess.run(base + [str(good), "--json"], capture_output=True, text=True)
        check("process-good", done.returncode == 0, done.stderr)
        check("process-good", json.loads(done.stdout)["invalid_frame"] is False, done.stdout)
        done = subprocess.run(base + [str(bad)], capture_output=True, text=True)
        check("process-bad", done.returncode == 1, str(done.returncode))
        check("process-bad", f.INVALID_FRAME in done.stdout, done.stdout)
        check("process-bad", "Traceback" not in done.stderr, done.stderr)
        done = subprocess.run(base + [str(Path(folder) / "absent.json")], capture_output=True,
                              text=True)
        check("process-missing", done.returncode == 2, str(done.returncode))
        check("process-missing", "pc_frame:" in done.stderr, done.stderr)
        check("process-missing", done.stdout.strip() == "", done.stdout)


@case("the module imports the standard library and the motion checker only, and says what it is")
def _() -> None:
    used = set()
    for node in ast.walk(ast.parse(MODULE.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            used.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            check("imports", node.level == 0, "a relative import")
            used.add((node.module or "").split(".")[0])
    allowed = {"__future__", "argparse", "dataclasses", "json", "math", "pc_motion", "sys",
               "typing"}
    check("imports", used <= allowed, f"unexpected imports: {sorted(used - allowed)}")
    check("imports", "pc_motion" in used, "the motion checker is not reused")
    docstring = (f.__doc__ or "").lower()
    check("imports", "never loads an sdk" in docstring, "no SDK disclaimer")
    check("imports", "not a hardware measurement" in docstring, "no measurement disclaimer")
    check("imports", "uint64" in docstring, "no frame-number statement")
    check("imports", "render" in docstring, "no extent statement")


@case("the example document in the module's own docstring passes")
def _() -> None:
    lines = (f.__doc__ or "").splitlines()
    render = next((i for i, line in enumerate(lines) if '"render"' in line), None)
    check("docstring", render is not None, "no example document")
    if render is None:
        return
    start = next((i for i in range(render, -1, -1) if lines[i].strip() == "{"), None)
    end = next((i for i in range(render, len(lines)) if lines[i].strip() == "}"), None)
    check("docstring", start is not None and end is not None, "the example is not closed")
    if start is None or end is None:
        return
    example = json.loads("\n".join(lines[start:end + 1]))
    report = f.check(f.parse(example))
    check("docstring", report.valid,
          str([f"{v.name}: {v.reason}" for v in report.invalid]
              + [f"vector {v.name}: {v.reason}" for v in report.invalid_vectors]))


def main() -> int:
    print(f"{len(failures)} failure(s)" if failures else "all cases passed")
    for failure in failures:
        print(f"  {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
