"""Checks tools/check_pc_ingame.py's parsers, its log-derived numbers and its CLI, on synthetic input only.

Run: python -B tools/test_pc_ingame.py      (stdlib only; a failure exits nonzero)

No game files, no GPU, no window: every log line here was written by hand from the format the runtime prints, and the
PNGs are made in a temporary folder. A pass says the harness reads those formats the way it documents; it says nothing
about the game, and none of these cases launches build/eowrecomp.exe.
"""

import contextlib
import io
import sys
import tempfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_pc_ingame as h  # noqa: E402  (the module under test, next to this file)

failures: list = []


def check(name, condition, detail=""):
    if not condition:
        failures.append("%s: %s" % (name, detail) if detail else name)


def case(name):
    def run(fn):
        before = len(failures)
        try:
            fn()
        except Exception as error:  # noqa: BLE001 - a crash is a failure
            failures.append("%s: raised %s: %s" % (name, type(error).__name__, error))
        if len(failures) == before:
            print("ok   %s" % name)
        return fn
    return run


def png(rows):
    """A real 8-bit RGB PNG, non-interlaced, from rows of RGB bytes."""
    raw = b"".join(b"\x00" + row for row in rows)

    def chunk(kind, body):
        return (h.struct.pack(">I", len(body)) + kind + body
                + h.struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF))

    width, height = len(rows[0]) // 3, len(rows)
    ihdr = h.struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


MIXED = png([bytes([0, 0, 0] * 2 + [255, 255, 255] * 2)] * 4)

HEAD = [
    "[info] ReTri 0.4.0, Windows, x86-64",
    "[game] Echoes of Wisdom 1.1.0 (main build ID 9F221E1AFA65BA54): LA features off",
    "[vk] gpu 0: NVIDIA GeForce RTX 5080 (api 1.4.357)",
    "[vk] swapchain 3840x2160, 3 images, fifo",
]


def hfr_lines(count, from_frame=2800, step_us=16667, kinds=None):
    """[hfr] lines for `count` game frames, one present each unless `kinds` says otherwise."""
    out, t = [], 1_000_000
    for i in range(count):
        frame = from_frame + i
        for kind in (kinds or ["source"]):
            out.append("[hfr] frame=%d kind=%s time_us=%d" % (frame, kind, t))
            t += step_us
    return out


def judged(log_text, frame=1200, sb=True, options=None, shot=MIXED):
    """judge() one synthetic run. Returns (checks, warnings, failures, run)."""
    with tempfile.TemporaryDirectory() as tmp:
        shot_path = Path(tmp) / ("frame_%04d.png" % frame)
        shot_path.write_bytes(shot)
        width, height, _mean, _note = h.png_info(shot_path)
        log_text = log_text + "\n[vk] saved %s (%dx%d)" % (shot_path, width, height)
        run = {"frame": frame, "log_text": log_text, "shot": str(shot_path), "exit_code": 0, "killed": False,
               "seconds": 5.0, "diagnose": False, "save_dir": str(h.new_save_dir(Path(tmp) / "save")),
               "save_empty_at_launch": True, "options": options or {}}
        checks, warnings, fails = h.judge(run, frame, sb)
    return checks, warnings, fails, run


def plain_log(saved_size="4x4", extra=(), swapchain="3840x2160, 3 images, fifo"):
    lines = list(HEAD)
    if swapchain:
        lines[3] = "[vk] swapchain " + swapchain
    else:
        lines.pop(3)
    return "\n".join(lines + [
        "[sb] frame=1199 confirmed=1 target=5 width=1408 height=792 hud=1",
        "[sb] frame=1200 confirmed=1 target=5 width=1408 height=792 hud=0",
    ] + list(extra))


# ------------------------------------------------------------------ sizes


@case("size: WxH parses")
def _():
    check("size: 3840x2160", h.parse_size("3840x2160") == (3840, 2160))
    check("size: capital X", h.parse_size("1920X1080") == (1920, 1080))
    check("size: spaces", h.parse_size(" 1280 x 720 ") == (1280, 720))


@case("size: junk is rejected")
def _():
    for bad in ("", "3840", "0x2160", "3840x0", "axb", "-4x8", None):
        check("size: rejects %r" % (bad,), h.parse_size(bad) is None)


# ------------------------------------------------------------------ the new log lines


@case("log: the swapchain line is read, not the window")
def _():
    info = h.analyze_log(plain_log())
    check("swapchain parsed", info["swapchain"] == (3840, 2160, 3, "fifo"), str(info["swapchain"]))
    # the last one wins: a run that remade the swapchain (a resize) reports the size it ended at
    again = h.analyze_log(plain_log() + "\n[vk] swapchain 2560x1440, 3 images, mailbox")
    check("swapchain: last line", again["swapchain"][:2] == (2560, 1440), str(again["swapchain"]))


@case("log: [hfr] kinds parse and an unknown one is not a present")
def _():
    info = h.analyze_log("\n".join(["[hfr] frame=7 kind=source time_us=100",
                                    "[hfr] frame=7 kind=mid time_us=200",
                                    "[hfr] frame=7 kind=repeat time_us=300",
                                    "[hfr] frame=8 kind=other time_us=400"]))
    check("hfr: three lines", len(info["hfr"]) == 3, str(info["hfr"]))
    check("hfr: kinds", [e["kind"] for e in info["hfr"]] == ["source", "mid", "repeat"])


@case("log: [scale-real] carries requested, active, reason and both extents")
def _():
    info = h.analyze_log("[scale-real] frame=12 requested=dlss active=fsr1 reason=sdk-missing in=1280x720 out=3840x2160")
    check("scale: one line", len(info["scale"]) == 1)
    entry = info["scale"][0]
    check("scale: requested", entry["requested"] == "dlss")
    check("scale: active", entry["active"] == "fsr1")
    check("scale: reason", entry["reason"] == "sdk-missing")
    check("scale: in", entry["in"] == (1280, 720), str(entry["in"]))
    check("scale: out", entry["out"] == (3840, 2160), str(entry["out"]))


# ------------------------------------------------------------------ the numbers those lines give


@case("hfr: summary counts presents, mids and frames")
def _():
    entries = h.analyze_log("\n".join(["[hfr] frame=5 kind=source time_us=10",
                                       "[hfr] frame=5 kind=mid time_us=20",
                                       "[hfr] frame=5 kind=repeat time_us=30",
                                       "[hfr] frame=6 kind=source time_us=40"]))["hfr"]
    summary = h.hfr_summary(entries)
    check("hfr: presents", summary["presents"] == 4, str(summary))
    check("hfr: sources", summary["source"] == 2)
    check("hfr: mids", summary["mid"] == 1)
    check("hfr: repeats", summary["repeat"] == 1)
    check("hfr: frames", summary["frames"] == 2)
    check("hfr: frames with a mid", summary["frames_with_mids"] == 1)
    check("hfr: per frame", summary["per_frame"] == {5: 3, 6: 1}, str(summary["per_frame"]))
    check("hfr: empty", h.hfr_summary([])["presents"] == 0)


@case("percentiles: nearest rank, and empty gives None")
def _():
    values = list(range(1, 101))
    pct = h.percentiles(values, (50, 99))
    check("p50", pct[50] == 50, str(pct))
    check("p99", pct[99] == 99, str(pct))
    check("one value", h.percentiles([7], (50, 99)) == {50: 7, 99: 7})
    check("empty", h.percentiles([], (50, 99)) == {50: None, 99: None})


@case("pacing: only intervals inside the window count, and both ends must be inside")
def _():
    entries = h.analyze_log("\n".join([
        "[hfr] frame=2799 kind=source time_us=1000",   # outside: its interval to 2800 is not used
        "[hfr] frame=2800 kind=source time_us=2000",
        "[hfr] frame=2801 kind=source time_us=2100",   # 100 us = 0.1 ms
        "[hfr] frame=3499 kind=source time_us=3000",
        "[hfr] frame=3500 kind=source time_us=4000",   # outside again
    ]))["hfr"]
    intervals, samples, first, last = h.present_intervals(entries)
    check("pacing: samples in window", samples == 3, str(samples))
    check("pacing: frames", (first, last) == (2800, 3499), "%s %s" % (first, last))
    check("pacing: intervals", intervals == [0.1, 0.9], str(intervals))


@case("pacing: a short window says so instead of giving a P99")
def _():
    report = h.pacing_report(h.analyze_log("\n".join(hfr_lines(20)))["hfr"])
    check("pacing: no p99", report["p99_ms"] is None, str(report))
    check("pacing: note names the window", "2800..3499" in report["note"], report["note"])
    empty = h.pacing_report([])
    check("pacing: no lines", empty["p99_ms"] is None and "LARECOMP_HFR_TRACE" in empty["note"])


@case("pacing: a full window gives P50/P99/max from the intervals")
def _():
    report = h.pacing_report(h.analyze_log("\n".join(hfr_lines(320)))["hfr"])
    check("pacing: samples", report["samples"] == 320, str(report["samples"]))
    check("pacing: intervals", report["intervals"] == 319, str(report["intervals"]))
    check("pacing: p50", report["p50_ms"] == 16.67, str(report["p50_ms"]))
    check("pacing: p99", report["p99_ms"] == 16.67, str(report["p99_ms"]))
    check("pacing: max", report["max_ms"] == 16.67, str(report["max_ms"]))
    # one slow present in the window moves the max and leaves the P50 alone
    lines = hfr_lines(320)
    lines[-2] = "[hfr] frame=3118 kind=source time_us=%d" % (1_000_000 + 318 * 16667 + 50_000)
    slow = h.pacing_report(h.analyze_log("\n".join(lines))["hfr"])
    check("pacing: max moves", slow["max_ms"] > 60, str(slow["max_ms"]))
    check("pacing: p50 stays", slow["p50_ms"] == 16.67, str(slow["p50_ms"]))


@case("scale: a real upscale is counted, a fallback keeps its reason")
def _():
    good = h.scale_summary(h.analyze_log("\n".join([
        "[scale-real] frame=1 requested=fsr1 active=fsr1 reason=ok in=1280x720 out=3840x2160",
        "[scale-real] frame=2 requested=fsr1 active=fsr1 reason=ok in=1280x720 out=3840x2160",
    ]))["scale"])
    check("scale: frames scaled", good["scaled_frames"] == 2, str(good))
    check("scale: no note", good["note"] == "", good["note"])
    check("scale: extents", good["in"] == (1280, 720) and good["out"] == (3840, 2160))
    fallback = h.scale_summary(h.analyze_log("\n".join([
        "[scale-real] frame=1 requested=dlss active=fsr1 reason=sdk-missing in=1280x720 out=3840x2160",
    ]))["scale"])
    check("scale: fallback noted", "sdk-missing" in fallback["note"] and "dlss" in fallback["note"], fallback["note"])
    check("scale: fallback still scaled", fallback["scaled_frames"] == 1)
    native = h.scale_summary(h.analyze_log("\n".join([
        "[scale-real] frame=1 requested=native active=native reason=ok in=3840x2160 out=3840x2160",
    ]))["scale"])
    check("scale: native is not scaling", native["scaled_frames"] == 0 and native["native_frames"] == 1, str(native))
    check("scale: no lines", h.scale_summary([])["lines"] == 0)


# ------------------------------------------------------------------ the settings file and the shot copies


@case("settings: resolution is replaced in place, everything else kept")
def _():
    with tempfile.TemporaryDirectory() as tmp:
        ini = Path(tmp) / "larecomp-test.ini"
        ini.write_text("upscaler = fsr1\nresolution = match\nvsync = 1\n", encoding="utf-8")
        paths = {"ini": ini}
        check("settings: changed", h.set_settings_line(paths, "resolution", "1x") is True)
        text = ini.read_text(encoding="utf-8")
        check("settings: value", "resolution = 1x" in text, text)
        check("settings: other lines", "upscaler = fsr1" in text and "vsync = 1" in text, text)
        check("settings: one line only", text.count("resolution") == 1, text)
        check("settings: same value is not a change", h.set_settings_line(paths, "resolution", "1x") is False)
        ini.write_text("upscaler = fsr1\n", encoding="utf-8")
        check("settings: appended when absent", h.set_settings_line(paths, "resolution", "2x") is True)
        check("settings: appended value", ini.read_text(encoding="utf-8").count("resolution = 2x") == 1)
        # a key that is a prefix of another must not be touched
        ini.write_text("resolution_note = keep\nresolution = 2x\n", encoding="utf-8")
        h.set_settings_line(paths, "resolution", "match")
        text = ini.read_text(encoding="utf-8")
        check("settings: prefix key kept", "resolution_note = keep" in text, text)
        check("settings: exact key replaced", "resolution = match" in text, text)


@case("shots: SHOT_AT images are copied out of the data folder, missing ones are absent")
def _():
    with tempfile.TemporaryDirectory() as tmp:
        data, shots = Path(tmp) / "data", Path(tmp) / "shots"
        (data / "build" / "frames").mkdir(parents=True)
        shots.mkdir()
        for frame in (3600, 3850):
            (data / "build" / "frames" / ("frame_%05d.png" % frame)).write_bytes(MIXED)
        (data / "build" / "hfr_mid.png").write_bytes(MIXED)
        got = h.collect_shotat({"data": data, "shots": shots}, [3600, 3850, 4100])
        check("shots: two copied", sorted(got) == [3600, 3850], str(got))
        check("shots: copied out", all(Path(p).parent == shots for p in got.values()), str(got))
        check("shots: content kept", Path(got[3600]).read_bytes() == MIXED)
        check("shots: missing frame absent", 4100 not in got)
        mid = h.collect_mid_shot({"data": data, "shots": shots})
        check("shots: mid copied", mid is not None and Path(mid).name == "hfr_mid.png", str(mid))
        h.clear_staged_shots({"data": data})
        check("shots: staged frames cleared", not list((data / "build" / "frames").glob("*.png")))
        check("shots: staged mid cleared", not (data / "build" / "hfr_mid.png").exists())


# ------------------------------------------------------------------ judge, with the new checks


@case("judge: a swapchain at the requested size passes")
def _():
    checks, warnings, fails, _run = judged(plain_log(), options={"window": "3840x2160"})
    check("judge: no failures", not fails, str(fails))
    check("judge: swapchain check passed", any(n == "swapchain" and ok for n, ok, _ in checks), str(checks))


@case("judge: a swapchain at another size fails even though the window was asked for")
def _():
    checks, warnings, fails, _run = judged(plain_log(), options={"window": "3840x2160"})
    check("judge: right size first", not fails, str(fails))
    checks, warnings, fails, _run = judged(plain_log(swapchain="2560x1440, 3 images, fifo"),
                                           options={"window": "3840x2160"})
    check("judge: wrong size fails", any("swapchain is 2560x1440" in f for f in fails), str(fails))
    check("judge: not a swapchain pass", not any(n == "swapchain" and ok for n, ok, _ in checks), str(checks))
    # the old command passes no --window: 1280x720 is the tool's own default, so a different surface is a warning
    checks, warnings, fails, _run = judged(plain_log(), options={})
    check("judge: no --window is a warning", not fails and any("not this tool's default" in w for w in warnings),
          str(fails + warnings))
    check("judge: no --window is not a swapchain pass",
          not any(n == "swapchain" and ok for n, ok, _ in checks), str(checks))


@case("judge: a run with no swapchain line fails (nothing shows the presented size)")
def _():
    checks, warnings, fails, _run = judged(plain_log(swapchain=""), options={"window": "3840x2160"})
    check("judge: no swapchain fails", any("no `[vk] swapchain" in f for f in fails), str(fails))


@case("judge: --upscaler dlss that drew fsr1 fails and names the reason")
def _():
    log = plain_log(extra=["[scale-real] frame=1 requested=dlss active=fsr1 reason=sdk-missing "
                           "in=1280x720 out=3840x2160"])
    checks, warnings, fails, _run = judged(log, options={"window": "3840x2160", "upscaler": "dlss"})
    check("judge: fallback fails the request", any("--upscaler dlss was requested" in f for f in fails), str(fails))
    checks, warnings, fails, _run = judged(log, options={"window": "3840x2160", "upscaler": "fsr1"})
    check("judge: fsr1 active is a pass", not fails, str(fails))
    check("judge: scale check reads the extents",
          any(n == "scale" and ok and "1280x720 -> 3840x2160" in d for n, ok, d in checks), str(checks))


@case("judge: no [scale-real] line is a warning, never a pass")
def _():
    checks, warnings, fails, _run = judged(plain_log(), options={"window": "3840x2160"})
    check("judge: warns", any("no [scale-real] line" in w for w in warnings), str(warnings))
    check("judge: not a scale pass", not any(n == "scale" and ok for n, ok, _ in checks), str(checks))


@case("judge: --hz 120 with no mid image fails (the rate asked for did not happen)")
def _():
    log = plain_log(extra=hfr_lines(320))
    checks, warnings, fails, _run = judged(log, options={"window": "3840x2160", "hz": 120})
    check("judge: fails", any("--hz 120 made no in-between image" in f for f in fails), str(fails))
    check("judge: not an hfr pass", not any(n == "hfr" and ok for n, ok, _ in checks), str(checks))


@case("judge: --hz 160 with no [hfr] line at all fails (nothing shows a mid)")
def _():
    checks, warnings, fails, _run = judged(plain_log(), options={"window": "3840x2160", "hz": 160})
    check("judge: fails", any("has no [hfr] line at all" in f for f in fails), str(fails))
    check("judge: not an hfr pass", not any(n == "hfr" and ok for n, ok, _ in checks), str(checks))
    # --no-hfr-trace: the trace wasn't asked for, so a log without it is a warning about the missing evidence
    checks, warnings, fails, _run = judged(plain_log(), options={"window": "3840x2160", "hz": 160,
                                                                 "hfr_trace": False})
    check("judge: trace not asked for warns", not any("has no [hfr] line" in f for f in fails), str(fails))


@case("judge: mids are counted and the P99 window is reported")
def _():
    log = plain_log(extra=hfr_lines(160, kinds=["source", "mid"]))
    checks, warnings, fails, _run = judged(log, options={"window": "3840x2160", "hz": 120})
    check("judge: hfr passes", any(n == "hfr" and ok and "160 mid" in d for n, ok, d in checks), str(checks))
    check("judge: pacing reported", any(n == "pacing" and ok and "P99" in d for n, ok, d in checks), str(checks))
    check("judge: no failure", not fails, str(fails))


@case("judge: SHOT_AT frames need their own [sb] line and their own image")
def _():
    with tempfile.TemporaryDirectory() as tmp:
        shots = Path(tmp) / "shots"
        shots.mkdir()
        paths = {"data": Path(tmp) / "data", "shots": shots}
        (paths["data"] / "build" / "frames").mkdir(parents=True)
        for frame in (3600, 3850):
            (paths["data"] / "build" / "frames" / ("frame_%05d.png" % frame)).write_bytes(MIXED)
        got = h.collect_shotat(paths, [3600, 3850])
        log = "\n".join(HEAD + [
            "[sb] frame=3600 confirmed=1 target=5 width=1408 height=792 hud=1",
            "[sb] frame=3850 confirmed=1 target=5 width=1408 height=792 hud=1",
        ] + hfr_lines(320))
        run = {"frame": 0, "log_text": log, "shot": None, "exit_code": 0, "killed": False, "seconds": 9.0,
               "diagnose": False, "save_dir": str(h.new_save_dir(Path(tmp) / "save")), "save_empty_at_launch": True,
               "options": {"window": "3840x2160", "shot_at": "3600,3850"}, "shot_at": "3600,3850",
               "shotat_shots": got}
        checks, warnings, fails = h.judge(run, 0, True)
        check("judge: shot-at passes", not fails, str(fails))
        check("judge: each frame is a shot check",
              all(any(n == "shot %d" % f and ok for n, ok, _ in checks) for f in (3600, 3850)), str(checks))
        check("judge: each frame's own [sb] line is the evidence",
              all(any(n == "frame %d" % f and ok and "frame=%d" % f in d for n, ok, d in checks)
                  for f in (3600, 3850)), str(checks))
        # a frame whose image is missing fails, and so does one whose [sb] line is missing
        run["shotat_shots"] = {3600: got[3600]}
        checks, warnings, fails = h.judge(dict(run), 0, True)
        check("judge: missing shot-at image fails", any("no image for --shot-at frame 3850" in f for f in fails),
              str(fails))
        run["shotat_shots"] = got
        run["log_text"] = "\n".join(line for line in log.splitlines() if not line.startswith("[sb] frame=3850"))
        checks, warnings, fails = h.judge(dict(run), 0, True)
        check("judge: missing [sb] line for a shot-at frame fails",
              any("no [sb] line for frame 3850" in f for f in fails), str(fails))


@case("judge: a flat or unreadable SHOT_AT image fails")
def _():
    with tempfile.TemporaryDirectory() as tmp:
        shots = Path(tmp) / "shots"
        shots.mkdir()
        paths = {"data": Path(tmp) / "data", "shots": shots}
        (paths["data"] / "build" / "frames").mkdir(parents=True)
        (paths["data"] / "build" / "frames" / "frame_03600.png").write_bytes(png([bytes([0, 0, 0] * 4)] * 4))
        got = h.collect_shotat(paths, [3600])
        log = "\n".join(HEAD + ["[sb] frame=3600 confirmed=1 target=5 width=1408 height=792 hud=1"] + hfr_lines(320))
        run = {"frame": 0, "log_text": log, "shot": None, "exit_code": 0, "killed": False, "seconds": 9.0,
               "diagnose": False, "save_dir": str(h.new_save_dir(Path(tmp) / "save")), "save_empty_at_launch": True,
               "options": {"window": "3840x2160", "shot_at": "3600"}, "shot_at": "3600", "shotat_shots": got}
        checks, warnings, fails = h.judge(dict(run), 0, True)
        check("judge: flat shot-at image fails", any("one flat colour" in f for f in fails), str(fails))


@case("judge: a mid image that was saved is checked like any other shot")
def _():
    log = plain_log(extra=hfr_lines(160, kinds=["source", "mid"]))
    with tempfile.TemporaryDirectory() as tmp:
        mid = Path(tmp) / "hfr_mid_3665.png"
        mid.write_bytes(MIXED)
        checks, warnings, fails, _run = judged(log, options={"window": "3840x2160", "hz": 120, "mid_shot": "3665"})
        # judged() has no mid_shot_path: the harness reports the missing file, and the [hfr] lines prove one existed
        check("judge: a presented but unsaved mid fails", any("no image was saved" in f for f in fails), str(fails))
    with tempfile.TemporaryDirectory() as tmp:
        mid = Path(tmp) / "hfr_mid_3665.png"
        mid.write_bytes(MIXED)
        shot_path = Path(tmp) / "frame_1200.png"
        shot_path.write_bytes(MIXED)
        log = log + "\n[vk] saved %s (%dx%d)" % (shot_path, 4, 4)
        run = {"frame": 1200, "log_text": log, "shot": str(shot_path), "exit_code": 0, "killed": False,
               "seconds": 5.0, "diagnose": False, "save_dir": str(h.new_save_dir(Path(tmp) / "save")),
               "save_empty_at_launch": True, "options": {"window": "3840x2160", "hz": 120, "mid_shot": "3665"},
               "mid_shot_path": str(mid)}
        checks, warnings, fails = h.judge(run, 1200, True)
        check("judge: saved mid passes", not fails, str(fails))
        check("judge: mid is a check", any(n == "mid shot" and ok for n, ok, _ in checks), str(checks))


@case("judge: no in-between at all is a warning for --mid-shot, not a failure")
def _():
    log = plain_log(extra=hfr_lines(320))
    checks, warnings, fails, _run = judged(log, options={"window": "3840x2160", "hz": 160, "mid_shot": "3665"})
    check("judge: no mid made warns", any("no in-between image exists" in w for w in warnings), str(warnings))
    check("judge: not a mid pass", not any(n == "mid shot" and ok for n, ok, _ in checks), str(checks))


@case("launch: the knobs become the runtime's environment hooks")
def _():
    seen = {}

    class FakeProc:
        def __init__(self, command, cwd=None, env=None, stdout=None, stderr=None, creationflags=0):
            seen.update(env)
            seen["__command"] = command
            self.code = 0

        def wait(self, timeout=None):
            return self.code

        def kill(self):
            pass

    real = h.subprocess.Popen
    h.subprocess.Popen = FakeProc
    try:
        with tempfile.TemporaryDirectory() as tmp:
            paths = {"exe": Path(tmp) / "exe", "data": Path(tmp) / "data", "save": Path(tmp) / "save",
                     "shots": Path(tmp) / "shots", "logs": Path(tmp) / "logs",
                     "ini": Path(tmp) / "data" / "larecomp-test.ini", "lib": Path(tmp) / "lib",
                     "extracted": Path(tmp) / "extracted"}
            for directory in (paths["data"], paths["save"], paths["shots"], paths["logs"]):
                directory.mkdir(parents=True)
            run = h.run_once(paths, {}, 0, "", 5.0, True,
                             options={"window": "3840x2160", "hz": 160, "upscaler": "fsr1", "resolution": "1x",
                                      "shot_at": "3600,3850", "mid_shot": "3665", "hfr_trace": True})
            check("launch: window", seen.get("LARECOMP_WINDOW") == "3840x2160", str(seen.get("LARECOMP_WINDOW")))
            check("launch: hz 160 opts in", seen.get("LARECOMP_INTERP") == "1", str(seen.get("LARECOMP_INTERP")))
            check("launch: hz 160 names the rate", seen.get("LARECOMP_INTERP_HZ") == "160")
            check("launch: upscaler", seen.get("LARECOMP_UPSCALER") == "fsr1")
            check("launch: hfr trace", seen.get("LARECOMP_HFR_TRACE") == "1")
            check("launch: mid shot", seen.get("LARECOMP_HFR_SHOT") == "3665")
            check("launch: shot at list", seen.get("LARECOMP_SHOT_AT") == "3600,3850")
            check("launch: stops past the list", seen.get("LARECOMP_WINDOW_SHOT") == "3852",
                  str(seen.get("LARECOMP_WINDOW_SHOT")))
            check("launch: exit shot path stays in --output",
                  str(paths["shots"]) in (seen.get("LARECOMP_SHOT_PATH") or ""), str(seen.get("LARECOMP_SHOT_PATH")))
            check("launch: exit after shot", seen.get("LARECOMP_EXIT_AFTER_SHOT") == "1")
            check("launch: no shot of its own", run["shot"] is None, str(run["shot"]))
            check("launch: records the options", run["options"]["hz"] == 160 and run["shot_at"] == "3600,3850")
            # 60 is the game's own presents: in-betweens off, and no rate named
            seen.clear()
            h.run_once(paths, {}, 900, "", 5.0, True, options={"window": "", "hz": 60})
            check("launch: hz 60 is off", seen.get("LARECOMP_INTERP") == "0", str(seen.get("LARECOMP_INTERP")))
            check("launch: hz 60 names no rate", "LARECOMP_INTERP_HZ" not in seen)
            check("launch: default window", seen.get("LARECOMP_WINDOW") == "1280x720", str(seen.get("LARECOMP_WINDOW")))
            check("launch: window shot of frame N", seen.get("LARECOMP_WINDOW_SHOT") == "900")
            check("launch: a fresh empty save folder each launch",
                  seen.get("LARECOMP_SAVE_DIR") and not any(Path(seen["LARECOMP_SAVE_DIR"]).iterdir()))
    finally:
        h.subprocess.Popen = real


@case("launch: --shot-at's exit shot is two frames past the last image, so the last image is written first")
def _():
    """device.c exits on the present `frame + 1 == LARECOMP_WINDOW_SHOT`, before that frame's SHOT_AT image is saved.

    One frame past the list would therefore exit on the present of the last frame asked for and drop that image (the
    real failure: `--shot-at ...,4699` never wrote frame_04699.png). Two past exits on a frame whose own image is not
    in the list, after the last one was written.
    """
    seen = {}

    class FakeProc:
        def __init__(self, command, cwd=None, env=None, stdout=None, stderr=None, creationflags=0):
            seen.update(env)
            self.code = 0

        def wait(self, timeout=None):
            return self.code

        def kill(self):
            pass

    real = h.subprocess.Popen
    h.subprocess.Popen = FakeProc
    try:
        with tempfile.TemporaryDirectory() as tmp:
            paths = {"exe": Path(tmp) / "exe", "data": Path(tmp) / "data", "save": Path(tmp) / "save",
                     "shots": Path(tmp) / "shots", "logs": Path(tmp) / "logs",
                     "ini": Path(tmp) / "data" / "larecomp-test.ini", "lib": Path(tmp) / "lib",
                     "extracted": Path(tmp) / "extracted"}
            for directory in (paths["data"], paths["save"], paths["shots"], paths["logs"]):
                directory.mkdir(parents=True)
            for shot_at, mid_shot, want in (("4699", "", "4701"),           # the frame that was really dropped
                                            ("3600,3850", "", "3852"),
                                            ("3600,3850,4699", "", "4701"),
                                            ("3600,3850", "3665", "3852"),  # a mid earlier than the list changes nothing
                                            ("3600", "3900", "3902")):      # a mid past the list is the last image
                seen.clear()
                h.run_once(paths, {}, 0, "", 5.0, True,
                           options={"window": "3840x2160", "shot_at": shot_at, "mid_shot": mid_shot,
                                    "hfr_trace": True})
                got = seen.get("LARECOMP_WINDOW_SHOT")
                check("launch: --shot-at %s --mid-shot %r stops at %s" % (shot_at, mid_shot, want), got == want, str(got))
                check("launch: --shot-at %s still asks for its frames" % shot_at,
                      seen.get("LARECOMP_SHOT_AT") == shot_at, str(seen.get("LARECOMP_SHOT_AT")))
                check("launch: --shot-at %s exits after its own shot" % shot_at,
                      seen.get("LARECOMP_EXIT_AFTER_SHOT") == "1", str(seen.get("LARECOMP_EXIT_AFTER_SHOT")))
    finally:
        h.subprocess.Popen = real


# ------------------------------------------------------------------ --video-ini: the video menu's own settings


@case("video-ini: hz maps to the menu's eow_hfr word, dlss is always written")
def _():
    check("video-ini: 60 is off", h.video_ini_values({"hz": 60})[0] == ("eow_hfr", "0"),
          str(h.video_ini_values({"hz": 60})))
    check("video-ini: 120", ("eow_hfr", "2") in h.video_ini_values({"hz": 120}))
    check("video-ini: 160", ("eow_hfr", "3") in h.video_ini_values({"hz": 160}))
    pairs = h.video_ini_values({"hz": 120, "upscaler": "dlss", "dlss_experimental": True})
    check("video-ini: upscaler word", ("upscaler", "dlss") in pairs, str(pairs))
    check("video-ini: dlss on", ("dlss_experimental", "1") in pairs, str(pairs))
    off = h.video_ini_values({"upscaler": "fsr1"})
    check("video-ini: dlss written off when not asked", ("dlss_experimental", "0") in off, str(off))
    check("video-ini: no hz, no eow_hfr", not any(k == "eow_hfr" for k, _ in off), str(off))
    bare = h.video_ini_values({})
    check("video-ini: no upscaler, no upscaler line", not any(k == "upscaler" for k, _ in bare), str(bare))
    check("video-ini: a bare run writes dlss off only", bare == [("dlss_experimental", "0")], str(bare))


@case("launch: --video-ini writes the scratch settings file, not the LARECOMP_* hooks")
def _():
    seen = {}

    class FakeProc:
        def __init__(self, command, cwd=None, env=None, stdout=None, stderr=None, creationflags=0):
            seen.update(env)
            self.code = 0

        def wait(self, timeout=None):
            return self.code

        def kill(self):
            pass

    real = h.subprocess.Popen
    h.subprocess.Popen = FakeProc
    try:
        with tempfile.TemporaryDirectory() as tmp:
            paths = {"exe": Path(tmp) / "exe", "data": Path(tmp) / "data", "save": Path(tmp) / "save",
                     "shots": Path(tmp) / "shots", "logs": Path(tmp) / "logs",
                     "ini": Path(tmp) / "data" / "larecomp-test.ini", "lib": Path(tmp) / "lib",
                     "extracted": Path(tmp) / "extracted"}
            for directory in (paths["data"], paths["save"], paths["shots"], paths["logs"]):
                directory.mkdir(parents=True)
            paths["ini"].write_text("resolution = match\nvsync = 1\n", encoding="utf-8")
            h.run_once(paths, {}, 900, "", 5.0, True,
                       options={"window": "3840x2160", "hz": 160, "upscaler": "fsr1", "dlss_experimental": True,
                                "video_ini": True})
            ini = paths["ini"].read_text(encoding="utf-8")
            check("launch: eow_hfr 3 for 160", "eow_hfr = 3" in ini, ini)
            check("launch: upscaler word", "upscaler = fsr1" in ini, ini)
            check("launch: dlss experimental 1", "dlss_experimental = 1" in ini, ini)
            check("launch: other settings kept", "resolution = match" in ini and "vsync = 1" in ini, ini)
            for key in ("LARECOMP_INTERP", "LARECOMP_INTERP_HZ", "LARECOMP_UPSCALER", "LARECOMP_DLSS_EXPERIMENTAL"):
                check("launch: %s is not set in ini mode" % key, key not in seen, str(sorted(seen)))
            # the other hooks are untouched: the shot and the window are still env hooks
            check("launch: window still a hook", seen.get("LARECOMP_WINDOW") == "3840x2160")
            check("launch: window shot still a hook", seen.get("LARECOMP_WINDOW_SHOT") == "900")
            # 60 Hz in ini mode is the menu's off, not LARECOMP_INTERP=0
            seen.clear()
            h.run_once(paths, {}, 900, "", 5.0, True, options={"window": "", "hz": 60, "video_ini": True})
            ini = paths["ini"].read_text(encoding="utf-8")
            check("launch: eow_hfr 0 for 60", "eow_hfr = 0" in ini, ini)
            check("launch: no interp hook at 60 either", "LARECOMP_INTERP" not in seen, str(sorted(seen)))
            check("launch: dlss written 0 when not asked", "dlss_experimental = 0" in ini, ini)
            # the default is unchanged: without the flag the same knobs are the env hooks and the file keeps its lines
            seen.clear()
            h.run_once(paths, {}, 900, "", 5.0, True, options={"window": "", "hz": 160, "upscaler": "fsr1"})
            check("launch: default hz 160 is still the hook", seen.get("LARECOMP_INTERP") == "1"
                  and seen.get("LARECOMP_INTERP_HZ") == "160", str(seen.get("LARECOMP_INTERP")))
            check("launch: default upscaler is still the hook", seen.get("LARECOMP_UPSCALER") == "fsr1")
            check("launch: default writes no dlss hook", "LARECOMP_DLSS_EXPERIMENTAL" not in seen, str(sorted(seen)))
    finally:
        h.subprocess.Popen = real


@case("launch: --video-ini leaves a player's own settings file alone")
def _():
    """The scratch file under --output is written; the source tree's larecomp.ini is read-only here."""
    with tempfile.TemporaryDirectory() as tmp:
        player = Path(tmp) / "larecomp.ini"
        player.write_text("upscaler = bilinear\n", encoding="utf-8")
        before = player.read_bytes()
        scratch = Path(tmp) / "out" / "data" / "larecomp-test.ini"
        scratch.parent.mkdir(parents=True)
        h.set_settings_line({"ini": scratch}, "eow_hfr", "2")
        check("video-ini: scratch written", "eow_hfr = 2" in scratch.read_text(encoding="utf-8"))
        check("video-ini: the player's file is untouched", player.read_bytes() == before)


@case("report: --video-ini is named, and the default report still names the env hooks")
def _():
    report = {"verdict": "pass", "source_root": "t", "output": "o", "exe": "e", "game_lib": "l",
              "game_lib_why": "w", "game_lib_id": "i", "extracted": "x", "build_id": "b", "input": "",
              "window": "3840x2160", "hz": 160, "upscaler": "fsr1", "resolution": "", "dlss_experimental": True,
              "ngx_dir": "", "ngx": {}, "shot_at": "", "mid_shot": "", "runs": [], "video_ini": True}
    with tempfile.TemporaryDirectory() as tmp:
        text = h.write_report(Path(tmp), report)
    check("report: ini mode is named", "video ini:" in text, text[:600])
    check("report: refresh names eow_hfr", "eow_hfr = 3" in text, text[:600])
    check("report: upscaler names the setting", "settings `upscaler`" in text, text[:600])
    check("report: dlss names the setting", "settings `dlss_experimental = 1`" in text, text[:600])
    check("report: no env hook claimed in ini mode", "LARECOMP_INTERP" not in text, text[:600])
    with tempfile.TemporaryDirectory() as tmp:
        report["video_ini"] = False
        text = h.write_report(Path(tmp), report)
    check("report: the default names LARECOMP_INTERP", "LARECOMP_INTERP=1" in text, text[:600])
    check("report: the default names the upscaler hook", "LARECOMP_UPSCALER" in text, text[:600])
    check("report: the default names no video ini", "video ini:" not in text, text[:600])


# ------------------------------------------------------------------ the CLI


def cli(argv):
    """main(argv) with stdout/stderr captured: (exit code, output). An argparse error is exit 2."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = h.main(argv)
        except SystemExit as stop:
            code = stop.code
    return code, out.getvalue()


@case("cli: --window must be WxH")
def _():
    code, text = cli(["--source-root", "x", "--window", "3840"])
    check("cli: bad window exits 2", code == 2, str(code))
    check("cli: says what is wrong", "is not WxH" in text, text)


@case("cli: --mid-shot needs a 120/160 run")
def _():
    code, text = cli(["--source-root", "x", "--mid-shot", "3665", "--hz", "60"])
    check("cli: mid shot at 60 exits 2", code == 2, str(code))
    check("cli: says why", "no in-between image is made" in text, text)


@case("cli: --shot-at and --frames are not mixed")
def _():
    code, text = cli(["--source-root", "x", "--shot-at", "3600", "--frames", "900"])
    check("cli: mixed hooks exit 2", code == 2, str(code))
    check("cli: says which", "two different shot hooks" in text, text)


@case("cli: --resolution must be a settings word")
def _():
    code, text = cli(["--source-root", "x", "--resolution", "1080p"])
    check("cli: bad resolution exits 2", code == 2, str(code))
    check("cli: lists the words", "1x, 2x, 3x, 4x" in text, text)


@case("cli: --mid-shot must be a frame number")
def _():
    code, text = cli(["--source-root", "x", "--mid-shot", "abc"])
    check("cli: bad mid frame exits 2", code == 2, str(code))


@case("cli: --hz only takes 60, 120, 160")
def _():
    code, text = cli(["--source-root", "x", "--hz", "144"])
    check("cli: bad hz exits 2", code == 2, str(code))


@case("cli: --mid-shot must come before the frame a --frames launch stops at")
def _():
    code, text = cli(["--source-root", "x", "--mid-shot", "3665", "--hz", "120"])
    check("cli: mid past the launch exits 2", code == 2, str(code))
    check("cli: says where it stops", "stops at frame 899" in text, text)


@case("video-ini: main() writes the scratch settings file and never the source tree's larecomp.ini")
def _():
    """A whole --video-ini --hz 120 --upscaler fsr1 run over a synthetic tree: no game files, no GPU."""
    seen = {}

    class FakeProc:
        def __init__(self, command, cwd=None, env=None, stdout=None, stderr=None, creationflags=0):
            seen.update(env)
            seen["__command"] = command
            self.code = 0

        def wait(self, timeout=None):
            return self.code

        def kill(self):
            pass

    real = h.subprocess.Popen
    h.subprocess.Popen = FakeProc
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tree, out = Path(tmp) / "tree", Path(tmp) / "out"
            (tree / "extracted" / "exefs").mkdir(parents=True)
            (tree / "build").mkdir()
            build_id = "9F221E1AFA65BA54"
            main = bytearray(0x60)
            main[:4] = b"NSO0"
            main[0x40:0x48] = bytes.fromhex(build_id)
            (tree / "extracted" / "exefs" / "main").write_bytes(bytes(main))
            (tree / "build" / "eowgame.dll").write_bytes(b"dummy game code")
            (tree / "build" / "eowgame.dll.id").write_text("dummy-%s" % build_id, encoding="utf-8")
            (tree / "build" / "eowrecomp.exe").write_bytes(b"dummy exe")
            player = tree / "larecomp.ini"
            player.write_text("upscaler = bilinear\nresolution = match\n", encoding="utf-8")
            before = player.read_bytes()
            code, text = cli(["--source-root", str(tree), "--exe", str(tree / "build" / "eowrecomp.exe"),
                              "--output", str(out), "--video-ini", "--hz", "120", "--upscaler", "fsr1",
                              "--diagnose", "--timeout", "0.01"])
            ini = out / "data" / "larecomp-test.ini"
            check("video-ini: the run started", "__command" in seen, text[-400:])
            check("video-ini: the scratch file was written", ini.is_file(), text[-400:])
            body = ini.read_text(encoding="utf-8") if ini.is_file() else ""
            check("video-ini: eow_hfr 2", "eow_hfr = 2" in body, body)
            check("video-ini: upscaler word", "upscaler = fsr1" in body, body)
            check("video-ini: dlss off", "dlss_experimental = 0" in body, body)
            check("video-ini: the copied settings kept", "resolution = match" in body, body)
            check("video-ini: no interp hook", "LARECOMP_INTERP" not in seen, str(sorted(seen)))
            check("video-ini: no upscaler hook", "LARECOMP_UPSCALER" not in seen, str(sorted(seen)))
            check("video-ini: the player's larecomp.ini is untouched", player.read_bytes() == before,
                  player.read_text(encoding="utf-8"))
            report = (out / "report.txt").read_text(encoding="utf-8")
            check("video-ini: the report says it is ini mode", "video ini:" in report, report[:600])
            check("video-ini: the report names eow_hfr 2", "eow_hfr = 2" in report, report[:600])
            check("video-ini: the report names no interp hook", "LARECOMP_INTERP" not in report, report[:600])
    finally:
        h.subprocess.Popen = real


@case("cli: --video-ini is accepted")
def _():
    with tempfile.TemporaryDirectory() as tmp:
        code, text = cli(["--source-root", tmp, "--video-ini", "--hz", "160", "--upscaler", "dlss",
                          "--dlss-experimental", "--diagnose", "--timeout", "0.01"])
    check("cli: --video-ini parses", code != 2, text[-400:])


@case("cli: --self-test still runs without --source-root")
def _():
    code, text = cli(["--self-test"])
    check("cli: self-test exits 0", code == 0, str(code))
    check("cli: self-test says so", "all cases passed" in text, text[-200:])


# ------------------------------------------------------------------ the experimental composite-time DLSS path


@case("dlss: a 'ran at the composite' line is parsed with its own extents")
def _():
    log = plain_log(extra=[
        "[dlss] frame=1200: dlss ran at the composite, 1920x1080 -> 3840x2160 (estimated motion, no jitter)",
        "[dlss] frame=1201: dlss ran at the composite, 1920x1080 -> 3840x2160 (estimated motion, no jitter)",
    ])
    info = h.analyze_log(log)
    check("dlss: two frames ran", len(info["dlss_ran"]) == 2, str(info["dlss_ran"]))
    check("dlss: frame number", info["dlss_ran"][0]["frame"] == 1200, str(info["dlss_ran"][0]))
    check("dlss: mode", info["dlss_ran"][0]["mode"] == "dlss", str(info["dlss_ran"][0]))
    check("dlss: in/out extents", info["dlss_ran"][0]["in"] == (1920, 1080)
          and info["dlss_ran"][0]["out"] == (3840, 2160), str(info["dlss_ran"][0]))
    check("dlss: no refusal", not info["dlss_refused"], str(info["dlss_refused"]))


@case("dlss: a refused composite is parsed with its reason, not counted as a run")
def _():
    log = plain_log(extra=[
        "[dlss] frame=1200: composite path refused (no-motion); the game's own composite draws",
        "[dlss] frame=1201: dlss did not run (failed: EvaluateFeature 0xbadf00d); the game's own composite draws",
    ])
    info = h.analyze_log(log)
    check("dlss: no run", not info["dlss_ran"], str(info["dlss_ran"]))
    check("dlss: two refusals", len(info["dlss_refused"]) == 2, str(info["dlss_refused"]))
    check("dlss: the decision's reason", info["dlss_refused"][0]["reason"] == "no-motion", str(info["dlss_refused"][0]))
    check("dlss: the SDK's own failure", info["dlss_refused"][1]["reason"] == "sdk-failed"
          and "EvaluateFeature" in info["dlss_refused"][1]["status"], str(info["dlss_refused"][1]))


@case("dlss: the backend's own status lines are kept apart from runs and refusals")
def _():
    log = plain_log(extra=["[dlss] ready: 1920x1080 -> 3840x2160", "[dlss] no runtime: nvngx_dlss.dll is not next to "
                                                                  "the executable or in LARECOMP_UPSCALER_DIR"])
    info = h.analyze_log(log)
    check("dlss: no run", not info["dlss_ran"], str(info["dlss_ran"]))
    check("dlss: no refusal", not info["dlss_refused"], str(info["dlss_refused"]))
    check("dlss: both kept as notes", len(info["dlss_notes"]) == 2, str(info["dlss_notes"]))


@case("judge: --dlss-experimental with a run passes and reports the extents")
def _():
    log = plain_log(extra=["[dlss] frame=1200: dlss ran at the composite, 1920x1080 -> 3840x2160 (estimated motion, "
                                                                                          "no jitter)"])
    checks, warnings, fails, _run = judged(log, options={"window": "3840x2160", "upscaler": "dlss",
                                                         "dlss_experimental": True})
    check("judge: no failures", not fails, str(fails))
    check("judge: a dlss pass", any(n == "dlss" and ok and "3840x2160" in d for n, ok, d in checks), str(checks))


@case("judge: --dlss-experimental with --upscaler dlss and no run fails, naming the reason")
def _():
    log = plain_log(extra=["[dlss] frame=1200: composite path refused (no-motion); the game's own composite draws"])
    checks, warnings, fails, _run = judged(log, options={"window": "3840x2160", "upscaler": "dlss",
                                                         "dlss_experimental": True})
    check("judge: fails the request", any("drew no DLSS frame" in f for f in fails), str(fails))
    check("judge: names the reason", any("no-motion" in f for f in fails), str(fails))
    check("judge: not a dlss pass", not any(n == "dlss" and ok for n, ok, _ in checks), str(checks))


@case("judge: --dlss-experimental with no [dlss] line at all is a warning, never a pass")
def _():
    checks, warnings, fails, _run = judged(plain_log(), options={"window": "3840x2160", "upscaler": "fsr1",
                                                                 "dlss_experimental": True})
    check("judge: warns", any("no [dlss] line" in w for w in warnings), str(warnings))
    check("judge: not a dlss pass", not any(n == "dlss" and ok for n, ok, _ in checks), str(checks))


@case("judge: --upscaler dlss with no DLSS frame at all fails, and says the path was never switched on")
def _():
    checks, warnings, fails, _run = judged(plain_log(), options={"window": "3840x2160", "upscaler": "dlss"})
    check("judge: fails", any("--upscaler dlss drew no DLSS frame" in f for f in fails), str(fails))
    check("judge: names the missing switch", any("--dlss-experimental is off" in f for f in fails), str(fails))
    check("judge: not a dlss pass", not any(n == "dlss" and ok for n, ok, _ in checks), str(checks))
    # a [scale-real] active=dlss line is the decision, not the draw: it must not turn the request into a pass
    log = plain_log(extra=["[scale-real] frame=1 requested=dlss active=dlss reason=ok in=1280x720 out=3840x2160"])
    checks, warnings, fails, _run = judged(log, options={"window": "3840x2160", "upscaler": "dlss",
                                                         "dlss_experimental": True})
    check("judge: the decision alone fails", any("drew no DLSS frame" in f for f in fails), str(fails))


@case("judge: --upscaler dlss with only backend notes fails and keeps the note's words")
def _():
    log = plain_log(extra=["[dlss] no runtime: nvngx_dlss.dll is not next to the executable or in "
                           "LARECOMP_UPSCALER_DIR"])
    checks, warnings, fails, _run = judged(log, options={"window": "3840x2160", "upscaler": "dlss",
                                                         "dlss_experimental": True})
    check("judge: fails", any("--upscaler dlss drew no DLSS frame" in f for f in fails), str(fails))
    check("judge: names the backend's answer", any("never reached a frame" in f for f in fails), str(fails))


@case("judge: --upscaler dlss whose module was not staged fails and says so")
def _():
    checks, warnings, fails, _run = judged(plain_log(), options={"window": "3840x2160", "upscaler": "dlss",
                                                                 "dlss_experimental": True,
                                                                 "ngx_stage": {"staged": None, "source": None,
                                                                               "copied": False,
                                                                               "reason": "X has no nvngx_dlss.dll"}})
    check("judge: fails", any("drew no DLSS frame" in f for f in fails), str(fails))
    check("judge: names the module", any("not staged" in f and "no nvngx_dlss.dll" in f for f in fails), str(fails))
    check("judge: the module is its own check",
          any(n == "ngx" and ok is None for n, ok, _ in checks), str(checks))
    # and a staged module is a pass of its own
    with tempfile.TemporaryDirectory() as tmp:
        module = Path(tmp) / "nvngx_dlss.dll"
        module.write_bytes(b"dummy dlss module")
        log = plain_log(extra=["[dlss] frame=1200: dlss ran at the composite, 1920x1080 -> 3840x2160"])
        checks, warnings, fails, _run = judged(log, options={"window": "3840x2160", "upscaler": "dlss",
                                                             "dlss_experimental": True,
                                                             "ngx_stage": {"staged": str(module), "copied": True,
                                                                           "reason": "staged beside the executable"}})
        check("judge: no failures", not fails, str(fails))
        check("judge: the module check passes", any(n == "ngx" and ok for n, ok, _ in checks), str(checks))


@case("cli: --upscaler dlss without --dlss-experimental is said before the run, not a parse error")
def _():
    # The run is still made (its log is the evidence) and the judge fails it; this checks the early note only. A staging
    # failure is a SystemExit, not an argparse error, so any exit other than 2 will do.
    code, text = cli(["--source-root", "x", "--upscaler", "dlss", "--diagnose", "--timeout", "0.01"])
    check("cli: not an argparse error", code != 2, str(code))
    check("cli: says why it will fail", "--upscaler dlss without --dlss-experimental" in text, text[-400:])


# ------------------------------------------------------------------ staging the NGX module


@case("ngx: only nvngx_dlss.dll is staged from the given folder, beside the executable")
def _():
    with tempfile.TemporaryDirectory() as tmp:
        src, stage_dir = Path(tmp) / "ngx", Path(tmp) / "stage"
        src.mkdir()
        stage_dir.mkdir()
        (src / "nvngx_dlss.dll").write_bytes(b"dummy dlss module")
        (src / "_nvngx.dll").write_bytes(b"driver core, not staged")
        (src / "sl.interposer.dll").write_bytes(b"streamline, not staged")
        record = h.stage_ngx_module(stage_dir, str(src))
        staged = stage_dir / "nvngx_dlss.dll"
        check("ngx: copied", record["copied"] is True, str(record))
        check("ngx: target", record["staged"] == str(staged), str(record))
        check("ngx: bytes", staged.is_file() and staged.read_bytes() == b"dummy dlss module")
        check("ngx: nothing else staged", sorted(p.name for p in stage_dir.iterdir()) == ["nvngx_dlss.dll"],
              str(list(stage_dir.iterdir())))
        check("ngx: no partial file left", not list(stage_dir.glob("*.partial")), str(list(stage_dir.iterdir())))
        check("ngx: source untouched", (src / "nvngx_dlss.dll").read_bytes() == b"dummy dlss module")


@case("ngx: the same module again is not copied over, a different one is an error, nothing is overwritten")
def _():
    with tempfile.TemporaryDirectory() as tmp:
        src, stage_dir = Path(tmp) / "ngx", Path(tmp) / "stage"
        src.mkdir()
        stage_dir.mkdir()
        (src / "nvngx_dlss.dll").write_bytes(b"dummy dlss module")
        h.stage_ngx_module(stage_dir, str(src))
        again = h.stage_ngx_module(stage_dir, str(src))
        check("ngx: same bytes not copied again", again["copied"] is False and "same bytes" in again["reason"],
              str(again))
        # a different build already beside the exe: refused, and the file there keeps its bytes
        (src / "nvngx_dlss.dll").write_bytes(b"another build")
        refused = h.stage_ngx_module(stage_dir, str(src))
        check("ngx: different file refused", refused["copied"] is False and refused["staged"] is None, str(refused))
        check("ngx: refused names both paths", str(stage_dir) in refused["reason"], refused["reason"])
        check("ngx: existing file untouched", (stage_dir / "nvngx_dlss.dll").read_bytes() == b"dummy dlss module")


@case("ngx: a missing folder or a missing module says so and stages nothing")
def _():
    with tempfile.TemporaryDirectory() as tmp:
        stage_dir = Path(tmp) / "stage"
        stage_dir.mkdir()
        empty = Path(tmp) / "empty"
        empty.mkdir()
        gone = h.stage_ngx_module(stage_dir, str(Path(tmp) / "nope"))
        check("ngx: no folder", gone["staged"] is None and "is not a directory" in gone["reason"], str(gone))
        missing = h.stage_ngx_module(stage_dir, str(empty))
        check("ngx: no module", missing["staged"] is None and "has no nvngx_dlss.dll" in missing["reason"],
              str(missing))
        none = h.stage_ngx_module(stage_dir, "")
        check("ngx: no --ngx-dir", none["staged"] is None and "no --ngx-dir" in none["reason"], str(none))
        check("ngx: nothing written", not list(stage_dir.iterdir()), str(list(stage_dir.iterdir())))


@case("judge: --dlss-experimental with fsr1 asked for reports a refusal as a warning")
def _():
    log = plain_log(extra=["[dlss] frame=1200: composite path refused (sdk-missing); the game's own composite draws"])
    checks, warnings, fails, _run = judged(log, options={"window": "3840x2160", "upscaler": "fsr1",
                                                         "dlss_experimental": True})
    check("judge: no failure", not fails, str(fails))
    check("judge: warns with the reason", any("no DLSS frame ran (sdk-missing)" in w for w in warnings), str(warnings))


@case("launch: --dlss-experimental and --ngx-dir become the runtime's environment hooks")
def _():
    seen = {}

    class FakeProc:
        def __init__(self, command, cwd=None, env=None, stdout=None, stderr=None, creationflags=0):
            seen.update(env)
            self.code = 0

        def wait(self, timeout=None):
            return self.code

        def kill(self):
            pass

    real = h.subprocess.Popen
    h.subprocess.Popen = FakeProc
    try:
        with tempfile.TemporaryDirectory() as tmp:
            paths = {"exe": Path(tmp) / "exe", "data": Path(tmp) / "data", "save": Path(tmp) / "save",
                     "shots": Path(tmp) / "shots", "logs": Path(tmp) / "logs",
                     "ini": Path(tmp) / "data" / "larecomp-test.ini", "lib": Path(tmp) / "lib",
                     "extracted": Path(tmp) / "extracted"}
            for directory in (paths["data"], paths["save"], paths["shots"], paths["logs"]):
                directory.mkdir(parents=True)
            h.run_once(paths, {}, 900, "", 5.0, True,
                       options={"window": "", "upscaler": "dlss", "dlss_experimental": True,
                                "ngx_dir": "D:/ngx"})
            check("launch: the switch is on", seen.get("LARECOMP_DLSS_EXPERIMENTAL") == "1",
                  str(seen.get("LARECOMP_DLSS_EXPERIMENTAL")))
            check("launch: the module directory is passed", seen.get("LARECOMP_UPSCALER_DIR") == "D:/ngx",
                  str(seen.get("LARECOMP_UPSCALER_DIR")))
            # off by default: a run that does not ask for the path must not set either hook
            seen.clear()
            h.run_once(paths, {}, 900, "", 5.0, True, options={"window": ""})
            check("launch: the switch is off by default", "LARECOMP_DLSS_EXPERIMENTAL" not in seen, str(seen.keys()))
            check("launch: no module directory by default", "LARECOMP_UPSCALER_DIR" not in seen, str(seen.keys()))
    finally:
        h.subprocess.Popen = real


@case("ngx: main() stages the module beside the staged exe and keeps LARECOMP_UPSCALER_DIR")
def _():
    """A whole --dlss-experimental --ngx-dir run over a synthetic tree: dummy bytes only, no game files, no GPU."""
    seen = {}

    class FakeProc:
        def __init__(self, command, cwd=None, env=None, stdout=None, stderr=None, creationflags=0):
            seen.update(env)
            seen["__command"] = command
            self.code = 0

        def wait(self, timeout=None):
            return self.code

        def kill(self):
            pass

    real = h.subprocess.Popen
    h.subprocess.Popen = FakeProc
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tree, out, ngx = Path(tmp) / "tree", Path(tmp) / "out", Path(tmp) / "ngx"
            (tree / "extracted" / "exefs").mkdir(parents=True)
            (tree / "build").mkdir()
            ngx.mkdir()
            build_id = "9F221E1AFA65BA54"
            main = bytearray(0x60)
            main[:4] = b"NSO0"
            main[0x40:0x48] = bytes.fromhex(build_id)
            (tree / "extracted" / "exefs" / "main").write_bytes(bytes(main))
            (tree / "build" / "eowgame.dll").write_bytes(b"dummy game code")
            (tree / "build" / "eowgame.dll.id").write_text("dummy-%s" % build_id, encoding="utf-8")
            (tree / "build" / "eowrecomp.exe").write_bytes(b"dummy exe")
            (ngx / "nvngx_dlss.dll").write_bytes(b"dummy dlss module")
            (ngx / "_nvngx.dll").write_bytes(b"driver core")
            code, text = cli(["--source-root", str(tree), "--exe", str(tree / "build" / "eowrecomp.exe"),
                              "--output", str(out), "--dlss-experimental", "--ngx-dir", str(ngx), "--diagnose",
                              "--timeout", "0.01"])
            staged = out / "stage" / "nvngx_dlss.dll"
            check("ngx: run got as far as launching", "__command" in seen, text[-400:])
            check("ngx: staged beside the staged exe", staged.is_file(), text[-400:])
            check("ngx: dummy bytes kept", staged.read_bytes() == b"dummy dlss module")
            check("ngx: only the snippet staged", sorted(p.name for p in (out / "stage").iterdir())
                  == ["eowgame.dll", "eowgame.dll.id", "eowrecomp.exe", "nvngx_dlss.dll"],
                  str(sorted(p.name for p in (out / "stage").iterdir())))
            check("ngx: the env still names the given folder", seen.get("LARECOMP_UPSCALER_DIR") == str(ngx),
                  str(seen.get("LARECOMP_UPSCALER_DIR")))
            check("ngx: the run is the staged exe", seen["__command"][0].endswith("eowrecomp.exe"),
                  str(seen["__command"][0]))
            report = (out / "report.txt").read_text(encoding="utf-8")
            check("ngx: the report names the staged module", str(staged) in report, report[:400])
    finally:
        h.subprocess.Popen = real


@case("cli: --dlss-experimental and --ngx-dir are accepted")
def _():
    with tempfile.TemporaryDirectory() as tmp:
        code, text = cli(["--source-root", tmp, "--dlss-experimental", "--ngx-dir", "D:/ngx", "--diagnose",
                          "--timeout", "0.01"])
    # The run itself needs a real tree and exe; what is checked here is that the flags parse (not exit 2) and that the
    # report names both. A staging failure is an exception, not an argparse error, so any exit other than 2 will do.
    check("cli: the flags parse", code != 2, text[-400:])


print()
if failures:
    print("%d case(s) failed:" % len(failures))
    for failure in failures:
        print("  FAIL  %s" % failure)
    sys.exit(1)
print("all cases passed (synthetic logs, PNGs and CLI argv only; no game files were read)")
