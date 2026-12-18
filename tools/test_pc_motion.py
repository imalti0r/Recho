"""Checks the offline motion-vector checker in tools/pc_motion.py.

Run: python -B tools/test_pc_motion.py      (stdlib only; a failure exits nonzero)

The checker is not the game and nothing here is a hardware test or a game result. These pin the
rules the contract states: a motion vector is `previous - current` in render-resolution pixels,
and every way of getting that wrong is named rather than folded into one failure. Each case is a
small synthetic document - two independent, unjittered positions and a measured vector - so a
document that a correct export would produce passes, and a document that a broken export would
produce fails with its own reason.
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
import pc_motion as m  # noqa: E402  (the module under test, next to this file)

MODULE = Path(__file__).resolve().parent / "pc_motion.py"
failures: list = []
RENDER = [1280, 720]
OUT = [2560, 1440]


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


def doc(samples, render=None, out=None, tolerance=None, jitter=None):
    """A document in the shape tools/pc_motion.py documents."""
    document = {"render": list(render or RENDER), "samples": samples}
    if out is not None:
        document["out"] = list(out)
    if tolerance is not None:
        document["tolerance"] = tolerance
    if jitter is not None:
        document["jitter"] = list(jitter)
    return document


def sample(name, current, previous, vector, **extra):
    entry = {"id": name, "current": list(current), "previous": list(previous),
             "vector": list(vector)}
    entry.update(extra)
    return entry


def one(document):
    verdicts = m.check(m.parse(document)).verdicts
    check("one", len(verdicts) == 1, f"{len(verdicts)} verdicts")
    return verdicts[0].reason


@case("a consistent document passes")
def _() -> None:
    # (positions a real camera move would produce, including a half-pixel and a zero move)
    samples = [
        # (the pixel is now at current and was at previous last frame, so the vector is
        # previous - current: a pixel that moved left has a positive vector)
        sample("moved-left", (637.0, 360.25), (640.5, 360.25), (3.5, 0.0)),
        sample("moved-right-up", (100.0, 200.0), (96.5, 197.25), (-3.5, -2.75)),
        sample("still", (512.0, 512.0), (512.0, 512.0), (0.0, 0.0)),
        sample("subpixel", (10.25, 20.75), (10.2, 20.7), (-0.05, -0.05)),
    ]
    report = m.check(m.parse(doc(samples)))
    check("valid", report.valid == 4 and not report.invalid,
          str([v.detail for v in report.invalid]))
    check("valid", all(v.valid for v in report.verdicts))


@case("the tolerance is honoured, and it is the document's or the caller's")
def _() -> None:
    # (off by 0.005: inside 0.01, outside 0.001)
    sloppy = doc([sample("sloppy", (10.0, 10.0), (13.0, 10.0), (3.005, 0.0))])
    check("default", one(sloppy) == m.OK)
    check("tight", one(doc([sample("sloppy", (10.0, 10.0), (13.0, 10.0), (3.005, 0.0))],
                           tolerance=0.001)) == m.MISMATCH)
    check("loose", one(doc([sample("sloppy", (10.0, 10.0), (13.0, 10.0), (3.4, 0.0))],
                           tolerance=0.5)) == m.OK)
    # (the caller's tolerance reaches parse as well as the CLI, and it wins over the document's)
    document = doc([sample("sloppy", (10.0, 10.0), (13.0, 10.0), (3.4, 0.0))], tolerance=0.001)
    check("parse-override", m.check(m.parse(document, 0.5)).verdicts[0].valid)
    check("parse-document", not m.check(m.parse(document)).verdicts[0].valid)
    for bad in (0, -1, math.inf, "loose", True):
        try:
            m.parse(document, bad)
        except ValueError:
            continue
        check("parse-bad-tolerance", False, f"{bad!r} was accepted")


@case("a flipped sign is named rather than folded into a mismatch")
def _() -> None:
    reason = one(doc([sample("flipped", (640.0, 360.0), (637.0, 360.0), (3.0, 0.0))]))
    check("flipped", reason == m.FLIPPED_SIGN, reason)
    # (current - previous is what a shader that reads the frames backwards writes)
    reason = one(doc([sample("flipped-y", (10.0, 10.0), (10.0, 14.0), (0.0, -4.0))]))
    check("flipped-y", reason == m.FLIPPED_SIGN, reason)


@case("a vector in output pixels is named, in either direction of the ratio")
def _() -> None:
    # (render 1280x720 presented at 2560x1440: motion taken in the output is twice as large)
    reason = one(doc([sample("scaled", (640.0, 360.0), (637.0, 360.0), (-6.0, 0.0))],
                     out=OUT))
    check("scaled", reason == m.OUTPUT_SCALED, reason)
    # (and a vector divided by the ratio when it should have been multiplied)
    reason = one(doc([sample("scaled-down", (640.0, 360.0), (632.0, 356.0), (-4.0, -2.0))],
                     out=OUT))
    check("scaled-down", reason == m.OUTPUT_SCALED, reason)
    # (a native frame has no ratio to get wrong, so a doubled vector is just wrong)
    reason = one(doc([sample("native-doubled", (640.0, 360.0), (637.0, 360.0), (-6.0, 0.0))]))
    check("native-doubled", reason == m.MISMATCH, reason)


@case("a normalised vector is named")
def _() -> None:
    # (3.5 render pixels of 1280 is 0.002734375 of the width)
    reason = one(doc([sample("unit-square", (640.0, 360.0), (636.5, 360.0),
                             (-3.5 / 1280, 0.0))]))
    check("unit-square", reason == m.NORMALIZED_UNITS, reason)
    # (divided by the larger side only: a 100-pixel vertical move separates the two divisors,
    # 100/720 against 100/1280)
    reason = one(doc([sample("unit-side", (640.0, 360.0), (640.0, 260.0),
                             (0.0, -100.0 / 1280))]))
    check("unit-side", reason == m.NORMALIZED_UNITS, reason)
    # (the same move divided by the height is the other normalisation, and it is still named)
    reason = one(doc([sample("unit-height", (640.0, 360.0), (640.0, 260.0),
                             (0.0, -100.0 / 720))]))
    check("unit-height", reason == m.NORMALIZED_UNITS, reason)


@case("jitter that reached the vectors is named")
def _() -> None:
    jitter = [0.25, -0.5]
    reason = one(doc([sample("jittered", (640.0, 360.0), (637.0, 360.0), (-2.75, -0.5))],
                     jitter=jitter))
    check("jitter", reason == m.JITTER_CONTAMINATED, reason)
    # (a sample may carry its own phase, and a document without one cannot see this mistake)
    reason = one(doc([sample("own-jitter", (640.0, 360.0), (637.0, 360.0), (-2.75, -0.5),
                             jitter=jitter)]))
    check("own-jitter", reason == m.JITTER_CONTAMINATED, reason)
    reason = one(doc([sample("unjittered", (640.0, 360.0), (637.0, 360.0), (-2.75, -0.5))]))
    check("unjittered", reason == m.MISMATCH, reason)
    # (a pixel that did not move, with the jitter added twice)
    reason = one(doc([sample("still-jittered", (640.0, 360.0), (640.0, 360.0),
                             (0.25, -0.5))], jitter=jitter))
    check("still-jittered", reason == m.JITTER_CONTAMINATED, reason)
    # (a frame with a jitter phase whose vectors are clean is still a clean frame)
    reason = one(doc([sample("clean-with-jitter", (640.0, 360.0), (637.0, 360.0),
                             (-3.0, 0.0))], jitter=jitter))
    check("clean-with-jitter", reason == m.OK, reason)


@case("a wrong vector that is none of those is a plain mismatch")
def _() -> None:
    reason = one(doc([sample("wrong", (640.0, 360.0), (637.0, 360.0), (7.5, 1.0))]))
    check("mismatch", reason == m.MISMATCH, reason)
    # (the detail names how far off it is, so the report is usable without the document)
    verdict = m.check(m.parse(doc([sample("wrong", (640.0, 360.0), (637.0, 360.0),
                                        (7.5, 1.0))]))).verdicts[0]
    check("mismatch-detail", "off by 10.5" in verdict.detail, verdict.detail)
    # (a pixel that did not move has no sign to flip, so a non-zero vector there is just wrong
    # rather than a diagnosis that says nothing)
    reason = one(doc([sample("still-wrong", (640.0, 360.0), (640.0, 360.0), (2.0, 0.0))]))
    check("still-wrong", reason == m.MISMATCH, reason)


@case("a non-finite number is refused, not compared")
def _() -> None:
    for name, vector in (("nan", [math.nan, 0.0]), ("inf", [math.inf, 0.0]),
                         ("neg-inf", [0.0, -math.inf])):
        check(name, one(doc([sample(name, (640.0, 360.0), (637.0, 360.0), vector)]))
              == m.NONFINITE, name)
    # (a NaN in a position, too: it is not a position)
    check("nan-current", one(doc([sample("nan-current", (math.nan, 360.0), (637.0, 360.0),
                                          (-3.0, 0.0))])) == m.NONFINITE)
    # (JSON's NaN literal is the same thing, and it is read, not crashed on)
    text = json.loads('{"render": [1280, 720], "samples": [{"id": "j", "current": [1, 2], '
                      '"previous": [4, 2], "vector": [NaN, 0]}]}')
    check("json-nan", m.check(m.parse(text)).verdicts[0].reason == m.NONFINITE)


@case("a malformed sample is reported with its own reason")
def _() -> None:
    bad = [
        ("no-vector", {"id": "no-vector", "current": [1, 2], "previous": [4, 2]}),
        ("no-current", {"id": "no-current", "previous": [4, 2], "vector": [3, 0]}),
        ("no-previous", {"id": "no-previous", "current": [1, 2], "vector": [3, 0]}),
        ("short", sample("short", (1, 2), (4, 2), [3])),
        ("long", sample("long", (1, 2), (4, 2), [3, 0, 0])),
        ("string", sample("string", (1, 2), (4, 2), "3,0")),
        ("bool", sample("bool", (1, 2), (4, 2), [True, 0])),
        ("null", sample("null", (1, 2), (4, 2), [None, 0])),
        ("not-object", "a sample"),
        ("list", [1, 2, 3]),
    ]
    for name, entry in bad:
        reason = m.check(m.parse(doc([entry]))).verdicts[0].reason
        check(name, reason == m.MALFORMED, f"{name}: {reason}")
    # (a sample's own phase is read like the document's, so a bad one is that sample's problem)
    reason = m.check(m.parse(doc([sample("bad-jitter", (1, 2), (4, 2), (3, 0),
                                          jitter=[0.5])]))).verdicts[0].reason
    check("bad-sample-jitter", reason == m.MALFORMED, reason)
    # (a sample without an id is still judged, and named by its position)
    verdict = m.check(m.parse(doc([{"current": [1, 2], "previous": [4, 2],
                                    "vector": [3, 0]}]))).verdicts[0]
    check("no-id", verdict.valid and verdict.name == "sample 0", verdict.name)


@case("a document that cannot be checked at all is refused")
def _() -> None:
    refused = [
        ("not-object", [1, 2, 3]),
        ("no-render", {"samples": [sample("s", (1, 2), (4, 2), (3, 0))]}),
        ("no-samples", {"render": RENDER}),
        ("empty-samples", {"render": RENDER, "samples": []}),
        ("samples-not-list", {"render": RENDER, "samples": {"a": 1}}),
        ("zero-render", {"render": [0, 720], "samples": [sample("s", (1, 2), (4, 2), (3, 0))]}),
        ("negative-render", {"render": [-1280, 720],
                             "samples": [sample("s", (1, 2), (4, 2), (3, 0))]}),
        ("render-not-pair", {"render": [1280], "samples": [sample("s", (1, 2), (4, 2), (3, 0))]}),
        ("fractional-render", {"render": [1280.5, 720],
                               "samples": [sample("s", (1, 2), (4, 2), (3, 0))]}),
        ("zero-out", {"render": RENDER, "out": [0, 0],
                      "samples": [sample("s", (1, 2), (4, 2), (3, 0))]}),
        ("zero-tolerance", {"render": RENDER, "tolerance": 0,
                            "samples": [sample("s", (1, 2), (4, 2), (3, 0))]}),
        ("negative-tolerance", {"render": RENDER, "tolerance": -1,
                                "samples": [sample("s", (1, 2), (4, 2), (3, 0))]}),
        ("text-tolerance", {"render": RENDER, "tolerance": "loose",
                            "samples": [sample("s", (1, 2), (4, 2), (3, 0))]}),
        ("bad-jitter", {"render": RENDER, "jitter": [0.5],
                        "samples": [sample("s", (1, 2), (4, 2), (3, 0))]}),
        ("nan-jitter", {"render": RENDER, "jitter": [math.nan, 0.0],
                        "samples": [sample("s", (1, 2), (4, 2), (3, 0))]}),
    ]
    for name, document in refused:
        try:
            m.parse(document)
        except ValueError:
            continue
        check(name, False, "a bad document was accepted")
    # (a JSON writer that stores extents as doubles still means 1280 pixels)
    parsed = m.parse({"render": [1280.0, 720.0], "out": [2560.0, 1440.0],
                      "samples": [sample("s", (1, 2), (4, 2), (3, 0))]})
    check("float-extent", (parsed.render, parsed.out) == (tuple(RENDER), tuple(OUT)),
          f"{parsed.render} {parsed.out}")


@case("every sample is judged, so one bad sample does not hide the rest")
def _() -> None:
    document = doc([
        sample("good", (640.0, 360.0), (637.0, 360.0), (-3.0, 0.0)),
        sample("flipped", (640.0, 360.0), (637.0, 360.0), (3.0, 0.0)),
        sample("good-again", (10.0, 10.0), (12.0, 11.0), (2.0, 1.0)),
        {"id": "broken"},
    ])
    report = m.check(m.parse(document))
    check("all", len(report.verdicts) == 4, str(len(report.verdicts)))
    check("all", [v.reason for v in report.verdicts]
          == [m.OK, m.FLIPPED_SIGN, m.OK, m.MALFORMED], str([v.reason for v in report.verdicts]))
    check("all", report.valid == 2 and len(report.invalid) == 2)
    check("all", report.as_dict()["invalid_vectors"] is True)


@case("the same document always gets the same answers")
def _() -> None:
    document = doc([sample("a", (640.0, 360.0), (637.0, 360.0), (-3.0, 0.0)),
                    sample("b", (640.0, 360.0), (637.0, 360.0), (3.0, 0.0))])
    first = [v.reason for v in m.check(m.parse(document)).verdicts]
    second = [v.reason for v in m.check(m.parse(document)).verdicts]
    check("repeat", first == second, f"{first} != {second}")
    # (parse does not judge, and check does not change the document)
    parsed = m.parse(document)
    m.check(parsed)
    check("pure", parsed.samples == tuple(document["samples"]))


@case("the CLI passes a good document, reports a bad one and exits 1")
def _() -> None:
    with tempfile.TemporaryDirectory() as folder:
        good = Path(folder) / "good.json"
        good.write_text(json.dumps(doc([sample("ok", (640.0, 360.0), (637.0, 360.0),
                                               (-3.0, 0.0))])), encoding="utf-8")
        bad = Path(folder) / "bad.json"
        bad.write_text(json.dumps(doc([sample("flipped", (640.0, 360.0), (637.0, 360.0),
                                              (3.0, 0.0))])), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = m.main([str(good)])
        text = out.getvalue()
        check("cli-good", code == 0, f"exit {code}")
        check("cli-good", "all 1 samples valid" in text, text)
        check("cli-good", "not a hardware measurement" in text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = m.main([str(bad)])
        text = out.getvalue()
        check("cli-bad", code == 1, f"exit {code}")
        check("cli-bad", m.INVALID_VECTORS in text, text)
        check("cli-bad", m.FLIPPED_SIGN in text, text)


@case("the CLI emits JSON with every verdict")
def _() -> None:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "mixed.json"
        path.write_text(json.dumps(doc([
            sample("good", (640.0, 360.0), (637.0, 360.0), (-3.0, 0.0)),
            sample("scaled", (640.0, 360.0), (637.0, 360.0), (-6.0, 0.0)),
        ], out=OUT)), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = m.main([str(path), "--json"])
        data = json.loads(out.getvalue())
        check("json-exit", code == 1, f"exit {code}")
        check("json", data["render"] == RENDER and data["out"] == OUT, str(data))
        check("json", (data["samples"], data["valid"], data["invalid"]) == (2, 1, 1), str(data))
        check("json", [v["reason"] for v in data["verdicts"]] == [m.OK, m.OUTPUT_SCALED], str(data))
        check("json", data["verdicts"][0]["expected"] == [-3.0, 0.0], str(data["verdicts"][0]))


@case("the CLI refuses an unreadable or non-JSON document with exit 2 and no traceback")
def _() -> None:
    with tempfile.TemporaryDirectory() as folder:
        missing = Path(folder) / "absent.json"
        broken = Path(folder) / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        refused = Path(folder) / "refused.json"
        refused.write_text(json.dumps({"samples": []}), encoding="utf-8")
        binary = Path(folder) / "binary.json"
        binary.write_bytes(b"\xff\xfe\x00\x01")
        for name, argv in (("missing", [str(missing)]), ("broken", [str(broken)]),
                           ("refused", [str(refused)]), ("binary", [str(binary)]),
                           ("tolerance", [str(refused), "--tolerance", "0"]),
                           ("tolerance-text", [str(refused), "--tolerance", "loose"])):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = m.main(argv)
            check(name, code == 2, f"{name}: exit {code}")
            check(name, "pc_motion:" in err.getvalue(), err.getvalue())
            check(name, "Traceback" not in err.getvalue(), "a traceback escaped")
            check(name, err.getvalue().startswith("pc_motion:"), err.getvalue())


@case("the CLI's --tolerance override changes the verdict")
def _() -> None:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "sloppy.json"
        path.write_text(json.dumps(doc([sample("sloppy", (10.0, 10.0), (13.0, 10.0),
                                               (3.4, 0.0))])), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = m.main([str(path), "--tolerance", "0.5"])
        check("override", code == 0, f"exit {code}: {out.getvalue()}")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = m.main([str(path), "--tolerance", "0.001"])
        check("override", code == 1, f"exit {code}: {out.getvalue()}")
        check("override", "0.001 render pixels" in out.getvalue(), out.getvalue())


@case("the CLI reads the document on stdin")
def _() -> None:
    text = json.dumps(doc([sample("ok", (640.0, 360.0), (637.0, 360.0), (-3.0, 0.0))]))
    stdin, sys.stdin = sys.stdin, io.StringIO(text)
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = m.main(["-"])
    finally:
        sys.stdin = stdin
    check("stdin", code == 0, f"exit {code}")
    check("stdin", "all 1 samples valid" in out.getvalue(), out.getvalue())


@case("a real CLI run exits 0 on a good document and 1 on a bad one")
def _() -> None:
    base = [sys.executable, "-B", str(MODULE)]
    with tempfile.TemporaryDirectory() as folder:
        good = Path(folder) / "good.json"
        good.write_text(json.dumps(doc([sample("ok", (640.0, 360.0), (637.0, 360.0),
                                               (-3.0, 0.0))])), encoding="utf-8")
        bad = Path(folder) / "bad.json"
        bad.write_text(json.dumps(doc([sample("wrong", (640.0, 360.0), (637.0, 360.0),
                                              (9.0, 0.0))])), encoding="utf-8")
        done = subprocess.run(base + [str(good), "--json"], capture_output=True, text=True)
        check("process-good", done.returncode == 0, done.stderr)
        check("process-good", json.loads(done.stdout)["invalid"] == 0, done.stdout)
        done = subprocess.run(base + [str(bad)], capture_output=True, text=True)
        check("process-bad", done.returncode == 1, str(done.returncode))
        check("process-bad", m.INVALID_VECTORS in done.stdout, done.stdout)
        check("process-bad", "Traceback" not in done.stderr, done.stderr)
        done = subprocess.run(base + [str(Path(folder) / "absent.json")], capture_output=True,
                              text=True)
        check("process-missing", done.returncode == 2, str(done.returncode))
        check("process-missing", "pc_motion:" in done.stderr, done.stderr)
        check("process-missing", done.stdout.strip() == "", done.stdout)


@case("the module imports only the standard library and says what it is")
def _() -> None:
    used = set()
    for node in ast.walk(ast.parse(MODULE.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            used.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            check("imports", node.level == 0, "a relative import")
            used.add((node.module or "").split(".")[0])
    allowed = {"__future__", "argparse", "dataclasses", "json", "math", "sys", "typing"}
    check("imports", used <= allowed, f"unexpected imports: {sorted(used - allowed)}")
    docstring = (m.__doc__ or "").lower()
    check("imports", "never loads an sdk" in docstring, "no SDK disclaimer")
    check("imports", "not a hardware measurement" in docstring, "no measurement disclaimer")
    check("imports", "render-resolution" in docstring, "no units statement")
    check("imports", "previous - current" in docstring, "no direction statement")


@case("the example document in the module's own docstring passes")
def _() -> None:
    # (the documentation must not teach a vector with the wrong sign, which is exactly the
    # mistake this checker exists to catch)
    lines = (m.__doc__ or "").splitlines()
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
    report = m.check(m.parse(example))
    check("docstring", not report.invalid,
          str([f"{v.name}: {v.reason}" for v in report.invalid]))


def main() -> int:
    print(f"{len(failures)} failure(s)" if failures else "all cases passed")
    for failure in failures:
        print(f"  {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
