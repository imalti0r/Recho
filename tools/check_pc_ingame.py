"""Local in-game acceptance harness for the Windows x64 Vulkan build: scripted runs, one window shot per frame.

It is a driver, not a judge of gameplay: it launches this checkout's freshly built `build/eowrecomp.exe` against a
copy of the player's own extracted game files, takes the Vulkan window screenshot at each requested frame, and reports
the exact log lines that prove (or fail to prove) that the frame arrived without a crash. Nothing here proves the game
is playable, and nothing here is a substitute for watching it: pause and resume have to be reviewed by a person.

    python -B tools/check_pc_ingame.py --source-root D:/Games/ReTri --output build/ingame --frames 900,1200,1500
    python -B tools/check_pc_ingame.py --source-root D:/Games/ReTri --output build/ingame --frames 1200 \
        --input "300:START:6,400:A:6"
    python -B tools/check_pc_ingame.py --source-root D:/Games/ReTri --output build/ingame --diagnose
    python -B tools/check_pc_ingame.py --self-test

--source-root is the original local tree that holds extracted/, fonts/ and build/eowgame.dll with its .dll.id. It is
read only, and only at verification time: this repository never carries game files, so the tool can't run in CI.

What is staged under --output (all writes go there, nothing else is touched):

    stage/eowrecomp.exe           a copy of this checkout's build/eowrecomp.exe
    stage/eowgame.dll (+ .id)     the game code library whose id matches the extracted exefs/main, and its id file
    stage/nvngx_dlss.dll          with --dlss-experimental --ngx-dir on Windows only: that one module, copied out of the
                                  named folder (nothing else from it, nothing overwritten, no SDK bundled)
    data/                         --data-dir: the runtime's working folder (cache/, settings); no save folder in it
    data/fonts/                   the source tree's fonts/, when it has them (the game's own text needs them)
    data/larecomp-test.ini        LARECOMP_SETTINGS: a scratch settings file, never the player's larecomp.ini
    save/run_XXXXXXXX/            that launch's LARECOMP_SAVE_DIR: a new, empty folder (tempfile.mkdtemp)
    logs/frame_NNNN.log           that run's stdout and stderr, in one file
    logs/shotat.log               the --shot-at run's stdout and stderr (one launch for the whole list)
    shots/frame_NNNN.png          LARECOMP_SHOT_PATH: the window image at that frame
    shots/shotat_NNNN.png         a --shot-at frame's game image, copied out of data/build/frames
    shots/hfr_mid_NNNN.png        the --mid-shot in-between, copied out of data/build/hfr_mid.png
    report.txt, report.json       what was found, and the lines it was found in

Each frame is its own launch: the window shot hook takes one frame and exits (runtime/nvn/vulkan/device.c,
LARECOMP_WINDOW_SHOT + LARECOMP_SHOT_PATH + LARECOMP_EXIT_AFTER_SHOT), so N frames are N runs.

Every launch gets a brand new empty save folder under <output>/save, made with tempfile.mkdtemp, and that folder is the
LARECOMP_SAVE_DIR the runtime mounts. Nothing is copied into it and no two launches share one, so an autosave written by
an earlier launch can't load the next one into a save (in-game testing showed a shared save folder sending the second
launch straight to the title instead of into the world). Folders from earlier launches and earlier passes are left
exactly as they are: the report names the folder each run used. data/ and the staged files are kept, so the cache and
fonts are reused, but the saves never are.

Evidence, and what it is worth:

    version    the log must say Echoes of Wisdom 1.1.0 (`[game] Echoes of Wisdom 1.1.0 (main build ID ...)`)
    no crash   no FATAL:, no `*** ... accessing 0x...`, no `[crash] ...`, no `exception XXXXXXXX` line
    save       the run's own folder was created by tempfile.mkdtemp and was still empty when the launch started; the
               report names it. A save carried over from another launch is what sent a second launch to the title, so
               this is checked, not assumed. Earlier folders are never copied, deleted or written to.
    frame      the shot file exists, its PNG size is the size `[vk] saved <path> (WxH)` reports, and it is that path
    sb trace   with LARECOMP_SB_TRACE=1, exactly one `[sb] frame=N ...` line per presented frame, and no frame may
               appear twice. The shot of frame N is taken on the present the trace calls N-1, so that line must be
               there exactly once: a trace with no line for N-1, or with one for N only, FAILS. N is the number this
               harness passed in, so a line naming N confirms nothing. Only `--no-sb-trace` (the trace not asked for)
               reports a warning instead of failing.

Reaching the title screen is not gameplay, and a picture is not a verdict. A run that stops at the title, a run that
sits on a menu and a run that is in the world can all produce a non-flat PNG, and nothing here looks at what the pixels
show: the flat-colour test only rejects a shot of nothing. Do not read "the frame arrived" or "the shot isn't black" as
"the game is playable", and do not infer walking, pause or resume from the image. Those are the manual review items the
report lists, and only a person watching the game can tick them.

A frame number here is the value handed to LARECOMP_WINDOW_SHOT. device.c fires that shot on the present whose own
counter is one below it (`shot = win_shot && (long)frame + 1 == win_shot`), so `--frames 4700` shoots the present the
trace calls 4699: for every `--frames N` the exact line this harness requires is `[sb] frame=N-1`, and no other line
counts. LARECOMP_SHOT_AT is a different hook that names a frame directly (the number its own counter shows), so a shot
taken that way is the frame whose trace line says `frame=N`; this harness sets it for `--shot-at` only, where each of
those frames' own `[sb]` line is required.

The screenshot is also decoded (zlib, stdlib only) to reject an empty or single-colour image: a black PNG is a shot of
nothing, not a frame of the game. Passing all of this is automated evidence only. The tool's own verdict says so.

High refresh, one long sequence and real scaling (the same driver, five more hooks):

    python -B tools/check_pc_ingame.py --source-root D:/Games/ReTri --output build/ingame \
        --window 3840x2160 --hz 160 --upscaler fsr1 --resolution 1x \
        --shot-at 3600,3850,4100,4350,4550 --mid-shot 3665

--window WxH         LARECOMP_WINDOW, the window the runtime asks SDL for. What the check reads is the log's own
                     `[vk] swapchain WxH, N images, mode` line: that is the size the driver gave, and a run whose
                     swapchain is not the requested size FAILS even when the window was asked for correctly.
--hz 30|45|60      the physical frame rate the run is paced to (fps_cap): 30 is the game's own 30 fps mode, 60 its own
                     rate. The game's world never runs faster than its 60 steps a second, and this build makes no
                     in-between images, so no rate above 60 is offered.
--upscaler fsr1|dlss LARECOMP_UPSCALER, the mode the run asks for. `[scale-real]` says which mode really ran and why;
                     a requested mode that fell back is reported, never hidden (this backend's DLSS without its SDK
                     falls back to FSR 1 with reason sdk-missing), and `--upscaler dlss` FAILS when no frame really ran
                     DLSS - a fallback, no [scale-real] line, or no DLSS frame at all is a failed request, not a note.
                     dlss runs at the scene composite, which is off without --dlss-experimental: that pairing is said
                     before the run and the run then fails on its own log, so the reason is in the report.
--dlss-experimental   LARECOMP_DLSS_EXPERIMENTAL=1: let the composite-time DLSS path run (it is off by default). The
                     `[dlss] ... ran at the composite` lines are the only evidence the SDK wrote an image - a
                     `[scale-real] active=dlss` line is the decision, not the draw - so a run with no such line is
                     reported with its refusal's reason (no-motion, sdk-missing, failed: ...) and never as a pass.
--ngx-dir PATH       The trusted folder the signed NVIDIA modules were put in by hand (nvngx_dlss.dll and the driver's
                     _nvngx.dll). It is read, never modified. On Windows with --dlss-experimental, ONLY nvngx_dlss.dll
                     is copied out of it into the staged folder, beside the staged eowrecomp.exe: in game on an RTX
                     5080 the module was found only when it sat next to the .exe, and LARECOMP_UPSCALER_DIR alone
                     reported SuperSampling.Available 0. The copy never overwrites a file that is already there (a
                     different one there is an error, not a silent replacement), nothing else from PATH is staged,
                     no SDK is bundled, and LARECOMP_UPSCALER_DIR still names PATH for the run.
--resolution WORD    the scratch settings file's `resolution` word (match, 1x..4x, 75%, 50%, 25%, 1080p, 1440p, 1800p, 2160p, auto): the internal
                     3D size the `[scale-real]` in= extent reports.
--video-ini          put --hz, --upscaler and --dlss-experimental into the scratch settings file instead of the
                     LARECOMP_* hooks: --hz 60 writes `eow_hfr = 0`, 90 `3`, 120 `4`, 144 `5`, 165 `6`, 240 `7`; --fps writes `fps_cap`, --dlss-quality `dlss_quality`; --upscaler
                     writes `upscaler = <word>`; --dlss-experimental writes `dlss_experimental = 1` (and 0 when it is
                     not given, so a value an earlier run left in the file can't leak into this one). That is the
                     video menu's own path, so a test exercises what a player's settings do; --resolution, --ngx-dir,
                     --shot-at, --mid-shot and the traces keep their own hooks. Without it every knob is a LARECOMP_*
                     hook, exactly as before. Only the scratch file under --output is written: the player's own
                     larecomp.ini is never touched.
--shot-at LIST       LARECOMP_SHOT_AT: the game image at each frame, one launch for the whole list, copied to
                     shots/shotat_NNNN.png. This hook names the frame directly, so the frame's own `[sb]` line is
                     required for each of them.
--mid-shot FRAME     LARECOMP_HFR_SHOT: the first real in-between at that game frame (or the first after it), one shot
                     a run, copied to shots/hfr_mid_NNNN.png. Needs --hz 120 or 160: at 60 no in-between is made.
--no-hfr-trace       don't set LARECOMP_HFR_TRACE=1.

The `[hfr]` lines are the only record of what was really presented, so they are read for every run: how many presents
each game frame got, how many of those were made between two frames, and the present interval's P50/P99/max over frames
2800..3499 (the steady window; a run that never reaches 3499 has too few samples and says so instead of guessing). The
`[scale-real]` lines are read the same way: requested, active, reason and the in/out extents, so "1x in, 4K out" is a
number from the log rather than something this harness assumes. None of it is a frame-time verdict: a P99 here is one
window on one machine.
"""

import argparse
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The MSYS2 UCRT64 bin the Windows build guide installs (docs/BUILD-windows.md): the runtime's SDL3 / FFmpeg DLLs and
# clang live there. Appended, never prepended: an inherited PATH always wins.
UCRT64_BIN = (
    Path("C:/msys64/ucrt64/bin"),
    Path("D:/DevEnv/msys64/ucrt64/bin"),
)

EXE_NAME = "eowrecomp.exe"
GAMELIB_NAME = "eowgame.dll"
# The one signed NVIDIA module this harness stages, and only on Windows with --dlss-experimental: the DLSS snippet the
# NGX core loads from the application's own directory. It is never taken from PATH or bundled with the repository.
NGX_MODULE_NAME = "nvngx_dlss.dll"

# The trace contract this harness reads (a build without it logs nothing, which is reported, not hidden).
SB_RE = re.compile(r"\[sb\] frame=(\d+) confirmed=([01]) target=(\d+) width=(\d+) height=(\d+) hud=([01])")
SAVED_RE = re.compile(r"\[vk\] saved (.+?) \((\d+)x(\d+)\)")
# The swapchain the driver really made (device.c create_swapchain): the size a frame is presented at, which is what
# --window is checked against - the requested window size is not evidence that the surface got it.
SWAPCHAIN_RE = re.compile(r"\[vk\] swapchain (\d+)x(\d+), (\d+) images?, (.+)$")
# One line per presented image (device.c hfr_trace): the game frame it belongs to, what it is, and when.
HFR_RE = re.compile(r"\[hfr\] frame=(\d+) kind=(source|mid|repeat) time_us=(\d+)")
# One line per presented frame (exec.c): the mode the frame was really drawn for, and the extents it drew.
SCALE_RE = re.compile(r"\[scale-real\] frame=(\d+) requested=(\S+) active=(\S+) reason=(\S+) in=(\d+)x(\d+) out=(\d+)x(\d+)")
# The experimental composite-time DLSS path's own lines (exec.c up_composite_dlss, dlss_ngx.cpp): a frame it really ran,
# and a frame it refused. The first is the only evidence that the SDK wrote the image - `active=dlss` alone is the
# decision, not the draw - so the harness requires it whenever a run asks for the path.
DLSS_RAN_RE = re.compile(r"\[dlss\] frame=(\d+): (\S+) ran at the composite, (\d+)x(\d+) -> (\d+)x(\d+)")
DLSS_REFUSED_RE = re.compile(r"\[dlss\] frame=(\d+): (?:composite path refused \((\S+)\)|(\S+) did not run \(([^)]*)\))")
DLSS_OTHER_RE = re.compile(r"\[dlss\] (.+)$")
# The P99 window: frames 2800..3499, inside the world for the scripted runs (the world starts around frame 2400).
P99_FROM, P99_TO = 2800, 3499
P99_MIN_SAMPLES = 300  # (~5 s of presents at 60 Hz: below this the window is reported as too short, not as a number)
# The words settings.c accepts for `resolution` (res_name / settings_load): the internal 3D size the run draws at.
RESOLUTION_WORDS = ("1x", "2x", "3x", "4x", "match", "75%", "50%", "25%", "auto", "1080p", "1440p", "1800p", "2160p")
GAME_RE = re.compile(r"\[game\] Echoes of Wisdom (\d+\.\d+\.\d+)")
GPU_RE = re.compile(r"\[vk\] gpu \d+: (.+?) \(api ")
FPS_RE = re.compile(r"\[vk\] t=[\d.]+ frame (\d+) ")
# A crash's own lines (runtime/rt.h FATAL, runtime/dispatch.c rt_fault_report, runtime/crash_explain.c, Windows'
# unhandled_filter). "main+0x..." alone is not one: guest symbols appear in ordinary [watch]/[input] lines.
CRASH_RES = (
    re.compile(r"^FATAL: "),
    re.compile(r"^\*\*\* .* accessing 0x"),
    re.compile(r"^\[crash\] "),
    re.compile(r"exception [0-9a-fA-F]{8}"),
)

MANUAL_REVIEW = (
    "Playable: the game boots into the world and the player can walk, and the picture is the game's own (not black, "
    "not a stale frame).",
    "Pause: the pause screen opens, the scene behind it is still the world, and the HUD is not part of it.",
    "Resume: closing the pause screen returns to the same spot with no smeared or frozen frame.",
)


# ------------------------------------------------------------------ small helpers


def find_ucrt64():
    for directory in UCRT64_BIN:
        if directory.is_dir():
            return directory
    return None


def environment(ucrt64):
    """This process's environment, minus every inherited LARECOMP_* hook, plus the UCRT64 bin."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("LARECOMP_") and not k.startswith("LASRECOMP_")}
    if ucrt64:
        env["PATH"] = env.get("PATH", "") + os.pathsep + str(ucrt64)
    return env


def parse_frames(text):
    """'900,1200,1500' -> [900, 1200, 1500]. Raises ValueError with the offending piece."""
    frames = []
    for piece in str(text).split(","):
        piece = piece.strip()
        if not piece:
            raise ValueError("empty frame number in %r" % text)
        if not piece.isdigit():
            raise ValueError("%r is not a frame number (a presented frame, 1 or more)" % piece)
        frame = int(piece)
        if frame == 0:
            raise ValueError("frame 0 can't be shot: LARECOMP_WINDOW_SHOT=0 turns the shot hook off "
                             "(runtime/nvn/vulkan/device.c)")
        if frame in frames:
            continue
        frames.append(frame)
    if not frames:
        raise ValueError("no frames given")
    return frames


def parse_size(text):
    """'3840x2160' -> (3840, 2160), or None. Accepts 'X' as well as 'x'."""
    try:
        width, height = str(text).lower().replace(" ", "").split("x", 1)
        width, height = int(width), int(height)
    except (AttributeError, ValueError):
        return None
    return (width, height) if width > 0 and height > 0 else None


def nso_build_id(path):
    """The first 16 hex digits of an NSO0 program's build ID (runtime/game_addresses.c reads the same 0x40..0x60)."""
    try:
        with open(path, "rb") as f:
            head = f.read(0x60)
    except OSError:
        return None
    if len(head) < 0x60 or head[:4] != b"NSO0":
        return None
    return head[0x40:0x60].hex()[:16]


def copy_if_changed(src, dst):
    """Copy src to dst when dst is missing or differs in size or time. Returns True when it copied."""
    try:
        a, b = src.stat(), dst.stat()
        if a.st_size == b.st_size and int(a.st_mtime) == int(b.st_mtime):
            return False
    except OSError:
        pass
    shutil.copy2(src, dst)
    return True


def new_save_dir(save_root):
    """A brand new empty folder under save_root for one launch (tempfile.mkdtemp: never an existing one, never reused).

    The runtime mounts it as LARECOMP_SAVE_DIR (runtime/services/fs.c), so every launch starts with no save at all.
    Nothing is copied in: a save folder carried over from an earlier launch is what let an autosave load the next run
    straight to the title instead of into the world, and it is what the folders already in save_root still hold.
    """
    Path(save_root).mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="run_", dir=str(save_root)))


def copy_tree_missing(src, dst):
    """Copy every file of src into dst that dst doesn't have yet (fonts: hundreds of files, so no re-copy per run)."""
    copied = 0
    for item in sorted(src.rglob("*")):
        if not item.is_file():
            continue
        target = dst / item.relative_to(src)
        if target.exists() and target.stat().st_size == item.stat().st_size:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
        copied += 1
    return copied


def png_info(path):
    """(width, height, mean_luma 0..255 or None, note). Decodes 8-bit RGB/RGBA, non-interlaced PNGs (SDL_SavePNG's)."""
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        return None, None, None, "can't read it: %s" % exc
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None, None, None, "not a PNG"
    pos, ihdr, idat = 8, None, []
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    if not ihdr:
        return None, None, None, "no IHDR"
    width, height, depth, colour, _, _, interlace = ihdr
    if depth != 8 or colour not in (2, 6) or interlace != 0:
        return width, height, None, "size only (depth %d, colour type %d, interlace %d)" % (depth, colour, interlace)
    bpp = 4 if colour == 6 else 3
    try:
        raw = zlib.decompress(b"".join(idat))
    except zlib.error as exc:
        return width, height, None, "IDAT doesn't decompress: %s" % exc
    stride = width * bpp
    if len(raw) < (stride + 1) * height:
        return width, height, None, "IDAT is %d bytes, a %dx%d image needs %d" % (len(raw), width, height,
                                                                                 (stride + 1) * height)
    prev = bytearray(stride)
    total = 0
    counted = 0
    # Filters chain row to row, so rows decode in order. Only the top strip is measured: a flat image is flat there
    # too, and a 4K window image would otherwise cost two seconds per shot. The size check above still uses every row.
    for y in range(min(height, 256)):
        start = y * (stride + 1)
        kind = raw[start]
        line = bytearray(raw[start + 1:start + 1 + stride])
        if kind == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif kind == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif kind == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif kind == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                line[i] = (line[i] + pred) & 0xFF
        elif kind != 0:
            return width, height, None, "unknown filter %d on row %d" % (kind, y)
        prev = line
        # a bounded sample grid is plenty for "is this one flat colour"
        if y % max(1, height // 64):
            continue
        for x in range(0, width, max(1, width // 64)):
            o = x * bpp
            total += (line[o] * 299 + line[o + 1] * 587 + line[o + 2] * 114) // 1000
            counted += 1
    mean = (total / counted) if counted else None
    return width, height, mean, ""


def analyze_log(text):
    """What the log proves. Every field is a fact read from a line, never an inference about the picture."""
    info = {
        "version": None,
        "crash": [],
        "saved": None,       # (path, width, height) of the last [vk] saved line
        "sb": [],            # parsed [sb] lines, in log order
        "sb_duplicate_frames": [],
        "last_presented": None,
        "build_for_another_version": [],
        "gpu": None,         # the "[vk] gpu N: <name> (api a.b.c)" line: this run drew with Vulkan
        "device_fault": [],
        "swapchain": None,   # (width, height, images, mode) of the last "[vk] swapchain" line
        "hfr": [],           # parsed [hfr] lines, in log order
        "scale": [],         # parsed [scale-real] lines, in log order
        "dlss_ran": [],      # parsed "[dlss] ... ran at the composite" lines (the SDK really wrote an image)
        "dlss_refused": [],  # parsed "[dlss] ... refused/did not run" lines (the composite fell back)
        "dlss_notes": [],    # every other "[dlss] ..." line (the backend's own verdicts, in log order)
    }
    seen_frames = set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if info["version"] is None:
            m = GAME_RE.search(line)
            if m:
                info["version"] = m.group(1)
        for pattern in CRASH_RES:
            if pattern.search(line):
                info["crash"].append(line)
                break
        if info["gpu"] is None:
            m = GPU_RE.search(line)
            if m:
                info["gpu"] = m.group(1).strip()
        if "device fault" in line or "device lost" in line:
            info["device_fault"].append(line)
        m = SAVED_RE.search(line)
        if m:
            info["saved"] = (m.group(1), int(m.group(2)), int(m.group(3)))
        m = SWAPCHAIN_RE.search(line)
        if m:
            info["swapchain"] = (int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4).strip())
        m = HFR_RE.search(line)
        if m:
            info["hfr"].append({"frame": int(m.group(1)), "kind": m.group(2), "time_us": int(m.group(3)),
                                "line": line})
        m = SCALE_RE.search(line)
        if m:
            info["scale"].append({"frame": int(m.group(1)), "requested": m.group(2), "active": m.group(3),
                                  "reason": m.group(4), "in": (int(m.group(5)), int(m.group(6))),
                                  "out": (int(m.group(7)), int(m.group(8))), "line": line})
        m = DLSS_RAN_RE.search(line)
        if m:
            info["dlss_ran"].append({"frame": int(m.group(1)), "mode": m.group(2), "in": (int(m.group(3)), int(m.group(4))),
                                     "out": (int(m.group(5)), int(m.group(6))), "line": line})
        else:
            m = DLSS_REFUSED_RE.search(line)
            if m:
                info["dlss_refused"].append({"frame": int(m.group(1)),
                                             "reason": m.group(2) or ("sdk-failed" if m.group(3) else "unknown"),
                                             "status": m.group(4) or "", "line": line})
            else:
                m = DLSS_OTHER_RE.search(line)
                if m:
                    info["dlss_notes"].append({"text": m.group(1).strip(), "line": line})
        m = SB_RE.fullmatch(line)
        if m:
            entry = {
                "frame": int(m.group(1)),
                "confirmed": int(m.group(2)),
                "target": int(m.group(3)),
                "width": int(m.group(4)),
                "height": int(m.group(5)),
                "hud": int(m.group(6)),
                "line": line,
            }
            if entry["frame"] in seen_frames:
                info["sb_duplicate_frames"].append(entry["frame"])
            seen_frames.add(entry["frame"])
            info["sb"].append(entry)
        m = FPS_RE.search(line)
        if m:
            info["last_presented"] = int(m.group(1))
        if "was built for another version" in line:
            info["build_for_another_version"].append(line)
    return info


# ------------------------------------------------------------------ high refresh and scaling, read from the log


def hfr_summary(entries):
    """(presents, sources, mids, repeats, frames, frames_with_mids) from [hfr] lines. Counts, never a rate."""
    kinds = {"source": 0, "mid": 0, "repeat": 0}
    frames = {}
    for entry in entries:
        kinds[entry["kind"]] = kinds.get(entry["kind"], 0) + 1
        frames.setdefault(entry["frame"], []).append(entry["kind"])
    with_mids = sum(1 for kinds_of in frames.values() if "mid" in kinds_of)
    return {
        "presents": len(entries),
        "source": kinds["source"],
        "mid": kinds["mid"],
        "repeat": kinds["repeat"],
        "frames": len(frames),
        "frames_with_mids": with_mids,
        "per_frame": {frame: len(kinds_of) for frame, kinds_of in frames.items()},
    }


def percentiles(values, points=(50, 99)):
    """Nearest-rank percentiles of a sorted copy. Empty input gives None for each point.

    Nearest rank is `ceil(p/100 * n)` (the smallest sample at or above that share), so P99 of 100 samples is the 99th
    sample, not the 100th: the largest value alone is not the 99th percentile.
    """
    if not values:
        return {point: None for point in points}
    ordered = sorted(values)
    out = {}
    for point in points:
        rank = max(1, min(len(ordered), int(math.ceil(point / 100.0 * len(ordered)))))
        out[point] = ordered[rank - 1]
    return out


def present_intervals(entries, low=P99_FROM, high=P99_TO):
    """(intervals_ms in [low, high], samples_used, first_frame, last_frame) from [hfr] lines.

    An interval is between two presents whose game frames are both inside the window: the boundary between the window
    and its neighbour is left out, so a jump in or out of the window never counts as a slow present.
    """
    inside = [entry for entry in entries if low <= entry["frame"] <= high]
    intervals = []
    for prev, cur in zip(inside, inside[1:]):
        delta = cur["time_us"] - prev["time_us"]
        if delta > 0:  # (a repeat can share a frame; a non-positive delta is not a measurement)
            intervals.append(delta / 1000.0)
    return intervals, len(inside), (inside[0]["frame"] if inside else None), (inside[-1]["frame"] if inside else None)


def pacing_report(entries):
    """The P99 window's numbers, or why there are none. Never a verdict about the game's speed."""
    intervals, samples, first, last = present_intervals(entries)
    report = {"from": P99_FROM, "to": P99_TO, "samples": samples, "first_frame": first, "last_frame": last,
              "intervals": len(intervals), "p50_ms": None, "p99_ms": None, "max_ms": None, "note": ""}
    if samples < 2:
        report["note"] = ("the run has no [hfr] lines in frames %d..%d: pacing needs LARECOMP_HFR_TRACE=1 and a run "
                          "that reaches them" % (P99_FROM, P99_TO))
        return report
    if len(intervals) < P99_MIN_SAMPLES:
        report["note"] = ("only %d present intervals in frames %d..%d (frames %s..%s): too short for a P99, so none is "
                          "given" % (len(intervals), P99_FROM, P99_TO, first, last))
        return report
    pct = percentiles(intervals, (50, 99))
    report["p50_ms"] = round(pct[50], 2)
    report["p99_ms"] = round(pct[99], 2)
    report["max_ms"] = round(max(intervals), 2)
    report["note"] = "%d present intervals, nearest-rank percentiles" % len(intervals)
    return report


def scale_summary(entries):
    """What the [scale-real] lines say: the modes seen and whether the frames really scaled.

    "real scaling" is `out` larger than `in` on a frame whose active mode is not native/bilinear: a mode that fell
    back still names its reason, so a run asking for dlss and drawing fsr1 is reported as that, not as dlss.
    """
    if not entries:
        return {"lines": 0, "requested": [], "active": [], "reasons": [], "in": None, "out": None,
                "scaled_frames": 0, "native_frames": 0, "note": "no [scale-real] line: the build has no per-frame "
                                                               "scaling report (or LARECOMP_HFR_TRACE=1 was off)"}
    requested, active, reasons = [], [], []
    for entry in entries:
        if entry["requested"] not in requested:
            requested.append(entry["requested"])
        if entry["active"] not in active:
            active.append(entry["active"])
        if entry["reason"] not in reasons:
            reasons.append(entry["reason"])
    last = entries[-1]
    scaled = sum(1 for entry in entries
                 if entry["out"][0] > entry["in"][0] and entry["out"][1] > entry["in"][1]
                 and entry["active"] not in ("native", "bilinear"))
    native = len(entries) - scaled
    note = ""
    if requested != active:
        note = "requested %s but the frames drew %s (reason %s): a fallback, not the requested mode" % (
            "/".join(requested), "/".join(active), "/".join(reasons))
    return {"lines": len(entries), "requested": requested, "active": active, "reasons": reasons,
            "in": last["in"], "out": last["out"], "scaled_frames": scaled, "native_frames": native, "note": note}


def dlss_summary(ran, refused, notes):
    """What the [dlss] lines say about the composite-time path: how many frames it really ran, and why the rest did not.

    `ran` is the only evidence the SDK wrote an image (exec.c's "ran at the composite" line, printed after
    eow_dlss_evaluate returned true). A refusal keeps the reason the decision gave (no-motion, sdk-missing, ...) or the
    binding's own status when the SDK call failed, so a run that asked for the path and got none is reported with the
    reason instead of a claim.
    """
    reasons = []
    for entry in refused:
        if entry["reason"] not in reasons:
            reasons.append(entry["reason"])
    for entry in notes:
        text = entry["text"]
        if text.startswith("failed:") and "sdk-failed" not in reasons:
            reasons.append("sdk-failed")
    return {"ran": len(ran), "refused": len(refused), "reasons": reasons,
            "modes": sorted({entry["mode"] for entry in ran}), "notes": [entry["line"] for entry in notes],
            "last_ran": ran[-1]["line"] if ran else None,
            "last_refused": refused[-1]["line"] if refused else None}


# ------------------------------------------------------------------ staging


def pick_gamelib(source, explicit, build_id16):
    """(library, id file, why, id text) whose id belongs to these game files. None when nothing matches."""
    candidates = []
    if explicit:
        candidates.append((Path(explicit), "given with --game-lib"))
    candidates.append((source / "build" / GAMELIB_NAME, "the source tree's build/"))
    candidates.append((ROOT / "build" / GAMELIB_NAME, "this checkout's build/"))
    tried = []
    for lib, why in candidates:
        idfile = Path(str(lib) + ".id")
        if not lib.is_file() or not idfile.is_file():
            tried.append("%s (%s): no %s or its .id" % (lib, why, GAMELIB_NAME))
            continue
        idtext = idfile.read_text(errors="replace").strip()
        suffix = idtext.rsplit("-", 1)[-1] if "-" in idtext else ""
        if build_id16 and suffix and suffix.lower() != build_id16.lower():
            tried.append("%s (%s): id %s is for main build ID %s, not %s" % (lib, why, idtext, suffix, build_id16))
            continue
        return lib, idfile, why, idtext, tried
    return None, None, None, None, tried


def set_settings_line(paths, key, value):
    """Set `key = value` in the scratch settings file, keeping every other line. Returns True when it changed.

    Only the scratch copy under --output is written (LARECOMP_SETTINGS): the player's own larecomp.ini is never
    touched, and it is copied here once, by stage().
    """
    ini = Path(paths["ini"])
    try:
        lines = ini.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    wanted = "%s = %s" % (key, value)
    out, replaced = [], False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(key) and "=" in stripped and stripped.split("=", 1)[0].strip() == key:
            if not replaced:
                out.append(wanted)
                replaced = True
            continue
        out.append(line)
    if not replaced:
        out.append(wanted)
    text = "\n".join(out) + "\n"
    if text == "\n".join(lines) + "\n" and replaced:
        return False
    ini.write_text(text, encoding="utf-8")
    return True


def video_ini_values(options):
    """The (key, value) pairs --video-ini writes into the scratch settings file for the knobs it covers.

    eow_hfr is the menu's refresh rate; `upscaler` is the same word the menu writes; dlss_experimental is always
    written (0 when the switch wasn't asked for) so a value an earlier run left in the file can't leak into this one.
    """
    pairs = []
    if options.get("upscaler"):
        pairs.append(("upscaler", options["upscaler"]))
    hz = options.get("hz")
    if hz is not None:
        pairs.append(("fps_cap", str(int(hz))))
    elif options.get("fps_cap") is not None:
        pairs.append(("fps_cap", str(int(options["fps_cap"]))))
    if options.get("dlss_quality") is not None:
        pairs.append(("dlss_quality", str(int(options["dlss_quality"]))))
    pairs.append(("dlss_experimental", "1" if options.get("dlss_experimental") else "0"))
    return pairs


def stage_ngx_module(stage_dir, ngx_dir):
    """Copy nvngx_dlss.dll out of the trusted --ngx-dir into stage_dir. Returns a record of what happened.

    Why a copy at all: in game on an RTX 5080 the NGX binding found the snippet only when it sat beside eowrecomp.exe,
    and with LARECOMP_UPSCALER_DIR alone the SDK's own capability query answered SuperSampling.Available 0. So the
    module is staged beside the .exe, in the stage/ folder this harness already made from scratch for the run.

    What is guaranteed here:
      * one file only (nvngx_dlss.dll): the driver's _nvngx.dll stays where the driver installed it, and nothing else
        from the folder is touched, so no SDK is bundled and no other module is taken from an untrusted place;
      * the source is the explicit directory the caller named - never PATH, never the checkout, never a game file;
      * nothing is overwritten: a file already in stage/ is either the same bytes (kept as it is) or a different file,
        which is an error naming both paths rather than a silent replacement;
      * the copy is written to a temporary name first and renamed, so a half-written module can never be loaded.

    Returns {"staged": path or None, "source": path or None, "copied": bool, "reason": str}.
    """
    record = {"staged": None, "source": None, "copied": False, "reason": ""}
    if not ngx_dir:
        record["reason"] = "no --ngx-dir given"
        return record
    source = Path(ngx_dir).expanduser()
    if not source.is_dir():
        record["reason"] = "%s is not a directory" % source
        return record
    source = source / NGX_MODULE_NAME
    record["source"] = str(source)
    if not source.is_file():
        record["reason"] = "%s has no %s" % (source.parent, NGX_MODULE_NAME)
        return record
    target = Path(stage_dir) / NGX_MODULE_NAME
    record["staged"] = str(target)
    if target.exists():
        # Never replace what is already beside the staged executable: identical bytes need no copy, and a different
        # file is somebody's deliberate install - an error the caller has to see, not something to overwrite.
        try:
            same = target.stat().st_size == source.stat().st_size and target.read_bytes() == source.read_bytes()
        except OSError as exc:
            record["reason"] = "can't compare the existing %s: %s" % (target, exc)
            return record
        if same:
            record["reason"] = "already beside the staged exe (same bytes, not copied again)"
            return record
        record["reason"] = ("%s already exists and is a different file: not overwriting it (remove it, or point "
                            "--ngx-dir at a folder holding that build)" % target)
        record["staged"] = None
        return record
    partial = target.with_name(target.name + ".partial")
    try:
        shutil.copyfile(source, partial)
        os.replace(partial, target)
    except OSError as exc:
        try:
            partial.unlink()
        except OSError:
            pass
        record["staged"] = None
        record["reason"] = "copy failed: %s" % exc
        return record
    record["copied"] = True
    record["reason"] = "staged beside the executable"
    return record


def collect_shotat(paths, frames):
    """{frame: shots/shotat_NNNN.png} copied from the run's build/frames/frame_NNNNN.png. Missing ones are absent."""
    out = {}
    frames_dir = Path(paths["data"]) / "build" / "frames"
    for frame in frames:
        source = frames_dir / ("frame_%05d.png" % frame)
        if not source.is_file():
            continue
        target = Path(paths["shots"]) / ("shotat_%04d.png" % frame)
        shutil.copy2(source, target)
        out[frame] = str(target)
    return out


def collect_mid_shot(paths, frame=None):
    """shots/hfr_mid_NNNN.png (hfr_mid.png when no frame is named) from data/build/hfr_mid.png, else None."""
    source = Path(paths["data"]) / "build" / "hfr_mid.png"
    if not source.is_file():
        return None
    name = "hfr_mid.png" if frame is None else ("hfr_mid_%04d.png" % frame)
    target = Path(paths["shots"]) / name
    shutil.copy2(source, target)
    return str(target)


def clear_staged_shots(paths):
    """Remove the per-run images an earlier launch left under data/build: a stale one must not pass for this run's."""
    for name in ("hfr_mid.png",):
        path = Path(paths["data"]) / "build" / name
        if path.is_file():
            path.unlink()
    frames_dir = Path(paths["data"]) / "build" / "frames"
    if frames_dir.is_dir():
        for path in frames_dir.glob("frame_*.png"):
            path.unlink()


def stage(source, output, exe, game_lib_arg):
    """Copy what the run needs under output. Returns a dict of paths, or raises SystemExit with why not."""
    extracted = source / "extracted"
    if not (extracted / "exefs" / "main").is_file():
        raise SystemExit("error: %s has no exefs/main: --source-root must be the tree with the player's own extracted "
                         "game files" % extracted)
    if not exe.is_file():
        raise SystemExit("error: %s is missing: build it first (make -j4 GEN=generated-eow)" % exe)
    build_id16 = nso_build_id(extracted / "exefs" / "main")
    if not build_id16:
        raise SystemExit("error: %s isn't an NSO0 program (the runtime refuses it the same way: \"the game files' "
                         "exefs/main isn't a program (no NSO0 header)\")" % (extracted / "exefs" / "main"))
    lib, idfile, why, idtext, tried = pick_gamelib(source, game_lib_arg, build_id16)
    if lib is None:
        raise SystemExit("error: no %s whose .id matches the extracted exefs/main (build ID %s):\n  %s\n"
                         "The library is built from the generator and headers the game code is compiled against, so a "
                         "library built by another checkout or another generator is refused. Rebuild it in %s, or pass "
                         "--game-lib with a matching pair." % (GAMELIB_NAME, build_id16 or "unreadable",
                                                               "\n  ".join(tried) or "nothing to try", source))

    stage_dir = output / "stage"
    data = output / "data"
    save = output / "save"
    shots = output / "shots"
    logs = output / "logs"
    for directory in (stage_dir, data, save, shots, logs):
        directory.mkdir(parents=True, exist_ok=True)

    staged_exe = stage_dir / EXE_NAME
    copied_exe = copy_if_changed(exe, staged_exe)
    staged_lib = stage_dir / GAMELIB_NAME
    copied_lib = copy_if_changed(lib, staged_lib)
    copy_if_changed(idfile, Path(str(staged_lib) + ".id"))

    fonts = source / "fonts"
    font_files = copy_tree_missing(fonts, data / "fonts") if fonts.is_dir() else 0

    ini = data / "larecomp-test.ini"
    if not ini.exists():
        player_ini = source / "larecomp.ini"
        if player_ini.is_file():
            shutil.copy2(player_ini, ini)  # (a scratch copy of the player's settings, as tools/game_slot.sh does)
        else:
            ini.write_text("", encoding="utf-8")

    return {
        "extracted": extracted,
        "stage": stage_dir,
        "exe": staged_exe,
        "lib": staged_lib,
        "lib_id": idtext,
        "lib_why": why,
        "data": data,
        "save": save,
        "shots": shots,
        "logs": logs,
        "ini": ini,
        "build_id": build_id16,
        "copied_exe": copied_exe,
        "copied_lib": copied_lib,
        "font_files": font_files,
    }


# ------------------------------------------------------------------ one run


def run_once(paths, env, frame, input_script, timeout, sb_trace, diagnose=False, options=None):
    """One launch. Returns the run's record: exit code, log path, shot path, save folder, timings.

    `options` carries the high-refresh / scaling knobs (window, hz, upscaler, resolution, shot_at, mid_shot,
    hfr_trace); a run without it is the plain one-frame shot this tool always made.
    """
    options = options or {}
    if diagnose:
        log_path = paths["logs"] / "diagnose.log"
        shot_path = None
    elif options.get("shot_at"):
        # SHOT_AT is one launch for the whole list: its own log name, and no WINDOW_SHOT shot.
        log_path = paths["logs"] / "shotat.log"
        shot_path = None
    else:
        log_path = paths["logs"] / ("frame_%04d.log" % frame)
        shot_path = paths["shots"] / ("frame_%04d.png" % frame)
        if shot_path.exists():
            shot_path.unlink()  # (a shot from an earlier pass would otherwise pass for this one)

    # A new empty folder for this launch alone: no save from this or an earlier pass can be seen or loaded by it.
    save_dir = new_save_dir(paths["save"])
    save_empty = not any(save_dir.iterdir())  # (mkdtemp's own promise, recorded rather than assumed)

    run_env = dict(env)
    run_env["LARECOMP_DATA_ROOT"] = str(paths["data"])
    run_env["LARECOMP_SAVE_DIR"] = str(save_dir)
    run_env["LARECOMP_SETTINGS"] = str(paths["ini"])
    run_env["LARECOMP_GAME_LIB"] = str(paths["lib"])
    run_env["LARECOMP_NO_AUDIO"] = "1"
    run_env["LARECOMP_NO_MOVIE_AUDIO"] = "1"
    run_env["LARECOMP_NO_UPDATE_CHECK"] = "1"
    run_env["LARECOMP_NO_LAUNCHER"] = "1"
    run_env["LARECOMP_NO_USER_INPUT"] = "1"
    run_env["LARECOMP_WINDOW"] = options.get("window") or "1280x720"
    # The refresh rate the run is asked for: 60 is the game's own presents (in-betweens off), 120/160 opts into them.
    # --video-ini puts these in the scratch settings file instead (video_ini_values), which is the video menu's path.
    video_ini = bool(options.get("video_ini"))
    if video_ini:
        for key, value in video_ini_values(options):
            set_settings_line(paths, key, value)
    if options.get("upscaler") and not video_ini:
        run_env["LARECOMP_UPSCALER"] = options["upscaler"]
    if options.get("dlss_experimental") and not video_ini:
        # The composite-time temporal path (exec.c up_composite_dlss): off by default, and this is the only thing that
        # turns it on. It is separate from LARECOMP_UPSCALER, which picks the mode the decision asks for.
        run_env["LARECOMP_DLSS_EXPERIMENTAL"] = "1"
    if options.get("ngx_dir"):
        # Where the signed NVIDIA modules live (nvngx_dlss.dll and the driver's _nvngx.dll): the binding and the probe
        # both read this, so a run can use them without copying them next to the executable.
        run_env["LARECOMP_UPSCALER_DIR"] = options["ngx_dir"]
    if options.get("hfr_trace"):
        run_env["LARECOMP_HFR_TRACE"] = "1"
    if options.get("mid_shot"):
        run_env["LARECOMP_HFR_SHOT"] = str(options["mid_shot"])
    if options.get("shot_at"):
        run_env["LARECOMP_SHOT_AT"] = options["shot_at"]
    if sb_trace:
        run_env["LARECOMP_SB_TRACE"] = "1"
    if input_script:
        run_env["LARECOMP_INPUT"] = input_script
    if shot_path is not None:
        run_env["LARECOMP_WINDOW_SHOT"] = str(frame)
        run_env["LARECOMP_SHOT_PATH"] = str(shot_path)
        run_env["LARECOMP_EXIT_AFTER_SHOT"] = "1"
    elif options.get("shot_at"):
        # The run ends after the last image asked for: SHOT_AT itself doesn't stop the process, so a WINDOW_SHOT is set
        # past the list (and past --mid-shot, when that names a later frame), and its own image is discarded (the list's
        # frames are the evidence). Its path stays inside --output, so a run writes nothing outside it.
        #
        # Two frames past, not one: device.c fires WINDOW_SHOT on the present whose own counter is one below the value
        # (`shot = win_shot && (long)frame + 1 == win_shot`) and exits there, but it writes that frame's SHOT_AT image
        # later in the same iteration. One past would therefore exit on the present of the last frame asked for, before
        # that frame's image was saved, and the last image of every list was missing.
        last = max(parse_frames(options["shot_at"]))
        if options.get("mid_shot"):
            last = max(last, int(options["mid_shot"]))
        run_env["LARECOMP_WINDOW_SHOT"] = str(last + 2)
        run_env["LARECOMP_SHOT_PATH"] = str(Path(paths["shots"]) / "shotat_exit.png")
        run_env["LARECOMP_EXIT_AFTER_SHOT"] = "1"

    command = [str(paths["exe"]), "--data-dir", str(paths["data"]), "--windowed", "--no-update-check",
               str(paths["extracted"])]
    started = time.monotonic()
    killed = False
    with open(log_path, "wb") as log:
        creation = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        proc = subprocess.Popen(command, cwd=str(paths["data"]), env=run_env, stdout=log,
                                stderr=subprocess.STDOUT, creationflags=creation)
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            killed = True
            proc.kill()
            try:
                code = proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                code = None
    elapsed = time.monotonic() - started
    text = log_path.read_text(errors="replace")
    return {
        "frame": None if diagnose else frame,
        "command": command,
        "log": str(log_path),
        "shot": str(shot_path) if shot_path else None,
        "save_dir": str(save_dir),
        "save_empty_at_launch": save_empty,
        "exit_code": code,
        "killed": killed,
        "seconds": round(elapsed, 1),
        "log_text": text,
        "diagnose": diagnose,
        "options": dict(options),
        "shot_at": options.get("shot_at") or None,
    }


# ------------------------------------------------------------------ judging one run


def judge(run, requested_frame, sb_trace_requested):
    """(checks, warnings, failures) for one run. A check is (name, ok, detail)."""
    checks, warnings, failures = [], [], []
    options = run.get("options") or {}
    info = analyze_log(run["log_text"])
    run["version"] = info["version"]
    run["sb"] = info["sb"]
    run["saved"] = info["saved"]
    run["crash_lines"] = info["crash"]
    run["last_presented"] = info["last_presented"]

    if info["version"] is None:
        failures.append("the log has no `[game] Echoes of Wisdom <version>` line: the game never got to its version gate")
        checks.append(("version", False, "no version line"))
    elif info["version"] != "1.1.0":
        failures.append("game version %s: this harness requires 1.1.0" % info["version"])
        checks.append(("version", False, info["version"]))
    else:
        checks.append(("version", True, info["version"]))

    if info["crash"]:
        failures.append("crash: %s" % info["crash"][0])
        checks.append(("no crash", False, "%d crash line(s)" % len(info["crash"])))
    else:
        checks.append(("no crash", True, "no FATAL / fault / crash line"))
    if info["build_for_another_version"]:
        failures.append("the game code library doesn't match these game files: %s" % info["build_for_another_version"][0])
    if info["device_fault"]:
        failures.append("the Vulkan device failed: %s" % info["device_fault"][0])
        checks.append(("vulkan", False, info["device_fault"][0]))
    elif info["gpu"]:
        checks.append(("vulkan", True, info["gpu"]))
    else:
        # No [vk] gpu line: the run never made a Vulkan device, so a shot (if any) isn't a Vulkan frame.
        warnings.append("the log has no `[vk] gpu <N>: ... (api ...)` line: no Vulkan device was made in this run")
        checks.append(("vulkan", None, "no [vk] gpu line"))

    # the save folder this launch was given: its own, and empty when the run started. A save left over from an earlier
    # launch is what loaded a second launch straight to the title, so an empty folder is evidence, not housekeeping.
    save_dir = run.get("save_dir")
    if not save_dir:
        warnings.append("this run has no recorded save folder: it can't be shown that the launch started without a "
                        "save")
        checks.append(("save", None, "no save folder recorded"))
    elif not Path(save_dir).is_dir():
        failures.append("the save folder %s is gone: nothing shows what this launch was given" % save_dir)
        checks.append(("save", False, "missing"))
    elif not run.get("save_empty_at_launch"):
        failures.append("the save folder %s was not empty when this launch started: an earlier save could load it"
                        % save_dir)
        checks.append(("save", False, "not empty at launch"))
    else:
        checks.append(("save", True, "%s (new, empty at launch)" % save_dir))

    # the window the run asked for against the swapchain the driver really made: the requested size is not evidence
    # that the surface got it (a surface caps, a display scales, a resize lands late), so the log's own line is read.
    requested_window = options.get("window") or "1280x720"
    try:
        want = tuple(int(v) for v in requested_window.lower().split("x", 1))
    except ValueError:
        want = None
        warnings.append("--window %r is not WxH: the swapchain size can't be compared with it" % requested_window)
    run["window_requested"] = requested_window
    run["swapchain"] = info["swapchain"]
    if info["swapchain"] is None:
        if run["diagnose"] or not options.get("window"):
            # A diagnostic run is stopped at --timeout, and a run that never asked for a size has nothing to compare:
            # both say what they got instead of failing (an old command keeps its verdict).
            warnings.append("the log has no `[vk] swapchain WxH, N images, mode` line: this run never made a swapchain")
            checks.append(("swapchain", None, "no [vk] swapchain line"))
        else:
            failures.append("the log has no `[vk] swapchain WxH, N images, mode` line: the run never made a swapchain, "
                            "so nothing shows what size it presented at")
            checks.append(("swapchain", False, "no [vk] swapchain line"))
    elif want and (info["swapchain"][0], info["swapchain"][1]) != want:
        if options.get("window"):
            failures.append("the swapchain is %dx%d but the run asked for %s: the presents were not at the requested size"
                            % (info["swapchain"][0], info["swapchain"][1], requested_window))
            checks.append(("swapchain", False, "%dx%d, asked for %s" % (info["swapchain"][0], info["swapchain"][1],
                                                                       requested_window)))
        else:
            # No --window: 1280x720 is this tool's own default, not something the caller asked for, so a surface that
            # reports another size is said rather than failed (an old command keeps its verdict).
            warnings.append("the swapchain is %dx%d, not this tool's default %s: pass --window to check a size"
                            % (info["swapchain"][0], info["swapchain"][1], requested_window))
            checks.append(("swapchain", None, "%dx%d (no --window given)" % (info["swapchain"][0],
                                                                            info["swapchain"][1])))
    else:
        checks.append(("swapchain", True, "%dx%d, %d images, %s" % (info["swapchain"][0], info["swapchain"][1],
                                                                   info["swapchain"][2], info["swapchain"][3])))

    # what the frames really scaled from and to, and which mode ran. A requested mode that fell back keeps its reason.
    scaling = scale_summary(info["scale"])
    run["scale"] = scaling
    run["scale_lines"] = [entry["line"] for entry in info["scale"]]
    if not info["scale"]:
        # No per-frame line: the build has no scaling report, or LARECOMP_HFR_TRACE=1 wasn't set. That is not a pass.
        warnings.append(scaling["note"])
        checks.append(("scale", None, "no [scale-real] line"))
    elif options.get("upscaler") and options["upscaler"] not in scaling["active"]:
        failures.append("--upscaler %s was requested but every frame drew %s (reason %s): the request was not honoured"
                        % (options["upscaler"], "/".join(scaling["active"]), "/".join(scaling["reasons"])))
        checks.append(("scale", False, "active %s, not %s" % ("/".join(scaling["active"]), options["upscaler"])))
    else:
        checks.append(("scale", True, "requested %s active %s reason %s, %dx%d -> %dx%d, %d frame(s) scaled"
                       % ("/".join(scaling["requested"]), "/".join(scaling["active"]), "/".join(scaling["reasons"]),
                          scaling["in"][0], scaling["in"][1], scaling["out"][0], scaling["out"][1],
                          scaling["scaled_frames"])))

    # the composite-time DLSS path (--dlss-experimental): its own [dlss] lines are the only evidence the SDK wrote an
    # image. `active=dlss` in a [scale-real] line is the decision, not the draw, so a run that asked for the path and
    # has no "ran at the composite" line is reported with the refusal's reason, never as a pass.
    dlss = dlss_summary(info["dlss_ran"], info["dlss_refused"], info["dlss_notes"])
    run["dlss"] = dlss
    # The NGX snippet the run was given, when --ngx-dir asked for one: a module that was not staged is part of the
    # reason a DLSS request failed, so it is a check of its own and the failure below names it.
    ngx_stage = options.get("ngx_stage") or {}
    if ngx_stage:
        staged_ok = bool(ngx_stage.get("staged")) and Path(ngx_stage["staged"]).is_file()
        run["ngx"] = ngx_stage
        if staged_ok:
            checks.append(("ngx", True, "%s beside the staged exe (%s)" % (Path(ngx_stage["staged"]).name,
                                                                          ngx_stage.get("reason") or "staged")))
        else:
            checks.append(("ngx", None, "not staged: %s" % (ngx_stage.get("reason") or "unknown")))
    wants_dlss = options.get("upscaler") == "dlss"
    if wants_dlss:
        # `--upscaler dlss` is a request for the real thing: a `[scale-real] active=dlss` line is the decision, and a
        # decision is not a draw. Only a `[dlss] ... ran at the composite` line says the SDK wrote the image, so a run
        # with none of those FAILS the request and names why - a fallback, a refusal, a build with no [dlss] line, or
        # the composite path never having been switched on.
        if dlss["ran"]:
            last = info["dlss_ran"][-1]
            checks.append(("dlss", True, "%d frame(s) ran %s at the composite, %dx%d -> %dx%d; %d refused (%s)"
                           % (dlss["ran"], "/".join(dlss["modes"]), last["in"][0], last["in"][1], last["out"][0],
                              last["out"][1], dlss["refused"], "/".join(dlss["reasons"]) or "none")))
        else:
            if dlss["reasons"]:
                why = "/".join(dlss["reasons"])
            elif not info["dlss_ran"] and not info["dlss_refused"] and not info["dlss_notes"]:
                why = "the log has no [dlss] line at all"
            else:
                why = "the backend never reached a frame it could draw"
            hint = ("" if options.get("dlss_experimental")
                    else "; --dlss-experimental is off, so the composite-time path never ran")
            if ngx_stage and not (ngx_stage.get("staged") and Path(ngx_stage["staged"]).is_file()):
                hint += "; nvngx_dlss.dll was not staged (%s)" % (ngx_stage.get("reason") or "unknown")
            failures.append("--upscaler dlss drew no DLSS frame (%s)%s. Only a `[dlss] ... ran at the composite` line "
                            "is a real DLSS image" % (why, hint))
            checks.append(("dlss", False, "no frame ran (%s)" % why))
    elif options.get("dlss_experimental"):
        if dlss["ran"]:
            last = info["dlss_ran"][-1]
            checks.append(("dlss", True, "%d frame(s) ran %s at the composite, %dx%d -> %dx%d; %d refused (%s)"
                           % (dlss["ran"], "/".join(dlss["modes"]), last["in"][0], last["in"][1], last["out"][0],
                              last["out"][1], dlss["refused"], "/".join(dlss["reasons"]) or "none")))
        elif dlss["refused"]:
            # A refusal is a real answer about this run: the path was asked for and the log names why it did not draw.
            # It fails the request only when DLSS was also the mode asked for (above); --upscaler fsr1 with the switch
            # on is a probe of the path and reports the reason as a warning.
            reason = "/".join(dlss["reasons"]) or "unknown"
            warnings.append("--dlss-experimental: no DLSS frame ran (%s)" % reason)
            checks.append(("dlss", None, "no frame ran (%s)" % reason))
        else:
            # No [dlss] line at all: the switch was set but the composite path never reached its first check (a build
            # without the backend, a frame with no composite, or the switch not compiled in). Not a pass.
            warnings.append("--dlss-experimental was set and the log has no [dlss] line: the composite path never ran "
                            "(the build's own [dlss] lines are the evidence)")
            checks.append(("dlss", None, "no [dlss] line"))

    # high refresh: what was really presented, and the present interval's P99 over the steady window
    hfr = hfr_summary(info["hfr"])
    pacing = pacing_report(info["hfr"])
    run["hfr"] = hfr
    run["pacing"] = pacing
    hz = options.get("hz")
    if not info["hfr"]:
        if hz and int(hz) > 60 and options.get("hfr_trace", True):
            # No [hfr] line at all is no present recorded, so certainly no in-between: the refresh rate asked for has
            # nothing in the log to support it. Not a pass.
            failures.append("--hz %d has no [hfr] line at all: nothing shows an in-between was presented, so the "
                            "refresh rate asked for is unproven" % int(hz))
            checks.append(("hfr", False, "no [hfr] line"))
        else:
            checks.append(("hfr", None, "no [hfr] line (this build makes none: frame interpolation is gone)"))
    elif hz and int(hz) > 60 and hfr["mid"] == 0:
        # Asked for 120/160 and no in-between was made: the rate asked for did not happen, so this FAILS. In-betweens are
        # only made for a frame the replay reproduced whole, and that is the reason, not an excuse: a run at 60 presents
        # is a 60 Hz run whatever LARECOMP_INTERP_HZ said.
        failures.append("--hz %d made no in-between image: %d presents, all the game's own, so the run stayed at the "
                        "game's rate and the refresh rate asked for did not happen"
                        % (int(hz), hfr["presents"]))
        checks.append(("hfr", False, "%d presents, no mid" % hfr["presents"]))
    else:
        checks.append(("hfr", True, "%d presents: %d source, %d mid, %d repeat over %d frames"
                       % (hfr["presents"], hfr["source"], hfr["mid"], hfr["repeat"], hfr["frames"])))
    if pacing["p99_ms"] is not None:
        checks.append(("pacing", True, "frames %d..%d: P50 %.2f ms, P99 %.2f ms, max %.2f ms (%d intervals)"
                       % (pacing["first_frame"], pacing["last_frame"], pacing["p50_ms"], pacing["p99_ms"],
                          pacing["max_ms"], pacing["intervals"])))
    else:
        checks.append(("pacing", None, pacing["note"]))

    # the mid image: --mid-shot asks for one, device.c writes build/hfr_mid.png for the frame's first real in-between.
    # A file that isn't there is a failure only when the [hfr] lines say an in-between really was presented.
    if options.get("mid_shot"):
        mid_path = run.get("mid_shot_path")
        if mid_path and Path(mid_path).is_file():
            width, height, mean, note = png_info(mid_path)
            if not width:
                failures.append("the mid image %s is not a readable PNG: %s" % (mid_path, note))
                checks.append(("mid shot", False, "unreadable PNG"))
            elif mean is not None and (mean < 1.0 or mean > 254.0):
                failures.append("the mid image %s is one flat colour (mean luma %.1f): a shot of nothing"
                                % (mid_path, mean))
                checks.append(("mid shot", False, "flat colour"))
            else:
                checks.append(("mid shot", True, "%s %dx%d mean luma %s"
                               % (Path(mid_path).name, width, height, "?" if mean is None else round(mean, 1))))
        elif hfr["mid"]:
            failures.append("--mid-shot %s asked for an in-between image and %d were presented, but no image was saved"
                            % (options["mid_shot"], hfr["mid"]))
            checks.append(("mid shot", False, "presented, not saved"))
        else:
            warnings.append("--mid-shot %s: no in-between image exists for this run (no frame's replay was complete "
                            "enough to make one)" % options["mid_shot"])
            checks.append(("mid shot", None, "no in-between made"))

    if run["diagnose"]:
        if run["killed"]:
            checks.append(("ran", True, "stopped by the harness after %.0f s (diagnostic run)" % run["seconds"]))
        else:
            checks.append(("ran", True, "exited %s" % run["exit_code"]))
        if info["sb"]:
            frames = [entry["frame"] for entry in info["sb"]]
            confirmed = sum(1 for entry in info["sb"] if entry["confirmed"])
            checks.append(("sb", True, "%d [sb] lines, frames %d..%d, %d with a confirmed composite"
                           % (len(frames), frames[0], frames[-1], confirmed)))
        return checks, warnings, failures

    if run["exit_code"] != 0:
        failures.append("exit code %s%s (a shot run ends with LARECOMP_EXIT_AFTER_SHOT: 0)"
                        % (run["exit_code"], " after the harness stopped it" if run["killed"] else ""))
        checks.append(("exit", False, str(run["exit_code"])))
    else:
        checks.append(("exit", True, "0"))

    # the shot itself: the file, its own size, and the log line that wrote it
    if run.get("shot_at"):
        # A SHOT_AT launch writes build/frames/frame_NNNNN.png (device.c) for each frame in the list, into the data
        # folder; collect_shotat copies them to shots/ so the evidence lives with the report.
        shot_frames = parse_frames(run["shot_at"])
        shots = run.get("shotat_shots") or {}
        for frame in shot_frames:
            path = shots.get(frame)
            if not path or not Path(path).is_file():
                failures.append("no image for --shot-at frame %d: the hook writes build/frames/frame_%05d.png under the "
                                "data folder, and it isn't there" % (frame, frame))
                checks.append(("shot %d" % frame, False, "missing"))
                continue
            width, height, mean, note = png_info(path)
            if not width:
                failures.append("the image for --shot-at frame %d is not a readable PNG: %s" % (frame, note))
                checks.append(("shot %d" % frame, False, "unreadable PNG"))
            elif mean is not None and (mean < 1.0 or mean > 254.0):
                failures.append("the image for --shot-at frame %d is one flat colour (mean luma %.1f): a shot of "
                                "nothing" % (frame, mean))
                checks.append(("shot %d" % frame, False, "flat colour"))
            else:
                checks.append(("shot %d" % frame, True, "%s %dx%d mean luma %s"
                               % (Path(path).name, width, height, "?" if mean is None else round(mean, 1))))
            # SHOT_AT names the frame directly (device.c: `frame == at`), so the frame's own [sb] line is the evidence
            # here - unlike WINDOW_SHOT, which shoots the present the trace calls N-1.
            named = [entry for entry in info["sb"] if entry["frame"] == frame]
            if not sb_trace_requested:
                checks.append(("frame %d" % frame, None, "no [sb] trace requested"))
            elif not info["sb"]:
                failures.append("LARECOMP_SB_TRACE=1 produced no [sb] line: nothing names the frame --shot-at %d took"
                                % frame)
                checks.append(("frame %d" % frame, False, "no [sb] trace"))
            elif not named:
                failures.append("no [sb] line for frame %d, the frame --shot-at asked for (the trace has %d frames, "
                                "%s..%s)" % (frame, len(info["sb"]), info["sb"][0]["frame"], info["sb"][-1]["frame"]))
                checks.append(("frame %d" % frame, False, "no [sb] line for %d" % frame))
            else:
                checks.append(("frame %d" % frame, True, named[0]["line"]))
        if info["sb_duplicate_frames"]:
            failures.append("[sb] frame %d appears more than once: the contract is one line per presented frame"
                            % info["sb_duplicate_frames"][0])
        return checks, warnings, failures

    shot = Path(run["shot"])
    if not shot.is_file():
        failures.append("no screenshot at %s" % shot)
        checks.append(("shot", False, "missing"))
    else:
        width, height, mean, note = png_info(shot)
        run["png"] = {"width": width, "height": height, "mean_luma": None if mean is None else round(mean, 1),
                      "note": note}
        if not width:
            failures.append("the screenshot is not a readable PNG: %s" % note)
            checks.append(("shot", False, "unreadable PNG"))
        elif info["saved"] is None:
            failures.append("the log has no `[vk] saved <path> (WxH)` line: the shot wasn't written by the runtime")
            checks.append(("shot", False, "no [vk] saved line"))
        elif (info["saved"][1], info["saved"][2]) != (width, height):
            failures.append("the log says %dx%d but the PNG is %dx%d: the file isn't the one this run wrote"
                            % (info["saved"][1], info["saved"][2], width, height))
            checks.append(("shot", False, "%dx%d vs log %dx%d" % (width, height, info["saved"][1], info["saved"][2])))
        elif Path(info["saved"][0]).resolve() != shot.resolve():
            failures.append("the runtime saved %s, not %s: the run wasn't isolated to this output"
                            % (info["saved"][0], shot))
            checks.append(("shot", False, "saved to another path"))
        elif mean is not None and (mean < 1.0 or mean > 254.0):
            failures.append("the screenshot is one flat colour (mean luma %.1f): a shot of nothing" % mean)
            checks.append(("shot", False, "flat colour"))
        else:
            checks.append(("shot", True, "%dx%d mean luma %s" % (width, height, "?" if mean is None else round(mean, 1))))

    # the frame number: the trace's, when the build has it. device.c shoots on the present whose counter is one below
    # LARECOMP_WINDOW_SHOT (`shot = win_shot && (long)frame + 1 == win_shot`), so the shot of N is the frame the trace
    # calls N-1 and that line is the only evidence. N itself is the value this harness set, so a trace naming N proves
    # nothing about which present was shot.
    shot_frame = requested_frame - 1
    if sb_trace_requested and not info["sb"]:
        failures.append("LARECOMP_SB_TRACE=1 produced no [sb] line: the shot of frame %d is the present the trace calls "
                        "%d, and nothing in the log names it" % (requested_frame, shot_frame))
        checks.append(("frame", False, "no [sb] trace"))
        warnings.append("this build has no scene/HUD trace: the shot hook's own number is the only frame number in "
                        "the log, and it is the one this harness set")
    elif info["sb"]:
        if info["sb_duplicate_frames"]:
            failures.append("[sb] frame %d appears more than once: the contract is one line per presented frame"
                            % info["sb_duplicate_frames"][0])
            checks.append(("frame", False, "duplicate [sb] lines"))
        else:
            # The one line that passes is frame=N-1 (4700 -> frame=4699). A trace that names only N is a different
            # frame's line and is reported as such: it would pass for any shot, which is exactly what this rules out.
            match = [entry for entry in info["sb"] if entry["frame"] == shot_frame]
            named_shot = [] if match else [entry for entry in info["sb"] if entry["frame"] == requested_frame]
            if match:
                checks.append(("frame", True, match[0]["line"]))
            elif named_shot:
                failures.append("the trace has no [sb] line for frame %d, the present the shot of %d was taken on: it "
                                "has %d instead (%s), which is the number this harness passed in, not a frame's"
                                % (shot_frame, requested_frame, requested_frame, named_shot[0]["line"]))
                checks.append(("frame", False, "only frame %d, not the shot's frame %d"
                               % (requested_frame, shot_frame)))
            else:
                failures.append("no [sb] line for frame %d, the present the shot of %d was taken on (the trace has %d "
                                "frames, %s..%s)" % (shot_frame, requested_frame, len(info["sb"]),
                                                     info["sb"][0]["frame"], info["sb"][-1]["frame"]))
                checks.append(("frame", False, "no [sb] line for %d" % shot_frame))
    else:
        # No trace asked for: the shot hook fired at the frame it was given (device.c: shot when frame + 1 == N), and
        # the [vk] saved line proves a shot was written, but nothing in the log repeats that frame number. Say so
        # instead of calling it confirmed.
        warnings.append("no [sb] trace was requested: the shot of frame %d is the present the trace calls %d, but the "
                        "log doesn't repeat the frame number independently"
                        % (requested_frame, requested_frame - 1))
        checks.append(("frame", None, "shot hook only, no [sb] trace"))
    return checks, warnings, failures


# ------------------------------------------------------------------ report


def write_report(output, report):
    lines = []
    headline = {"pass": "AUTOMATED CHECKS PASSED (manual review pending)",
                "warn": "AUTOMATED CHECKS PASSED WITH WARNINGS (manual review pending)",
                "fail": "AUTOMATED CHECKS FAILED"}[report["verdict"]]
    lines.append("in-game acceptance harness: %s" % headline)
    lines.append("source root: %s" % report["source_root"])
    lines.append("output:      %s" % report["output"])
    lines.append("exe:         %s" % report["exe"])
    lines.append("game code:   %s (%s)" % (report["game_lib"], report["game_lib_why"]))
    lines.append("game code id: %s" % report["game_lib_id"])
    lines.append("extracted:   %s (main build ID %s)" % (report["extracted"], report["build_id"]))
    lines.append("input:       %s" % (report["input"] or "(none: the game boots as it would for a player)"))
    if report.get("window"):
        lines.append("window:      %s requested (the [vk] swapchain line is the size really presented at)"
                     % report["window"])
    video_ini = bool(report.get("video_ini"))
    if report.get("hz"):
        lines.append("frame rate:  %s fps (%s)" % (report["hz"], "settings `fps_cap`" if video_ini
                                                   else "the scratch settings file"))
    if report.get("upscaler"):
        lines.append("upscaler:    %s requested (%s)" % (report["upscaler"],
                                                         "settings `upscaler`" if video_ini else "LARECOMP_UPSCALER"))
    if report.get("dlss_experimental"):
        lines.append("dlss:        experimental composite-time path on (%s)%s"
                     % ("settings `dlss_experimental = 1`" if video_ini else "LARECOMP_DLSS_EXPERIMENTAL=1",
                        ", modules from %s" % report["ngx_dir"] if report.get("ngx_dir") else ""))
    if video_ini:
        lines.append("video ini:   the knobs above are the video menu's own settings in the scratch settings file "
                     "(--output/data/larecomp-test.ini), never the player's larecomp.ini")
    ngx = report.get("ngx")
    if ngx:
        lines.append("ngx module:  %s (%s)" % (ngx.get("staged") or "not staged", ngx.get("reason") or "?"))
    if report.get("resolution"):
        lines.append("resolution:  %s (the scratch settings file's `resolution`)" % report["resolution"])
    if report.get("shot_at"):
        lines.append("shot-at:     %s (LARECOMP_SHOT_AT: the game image at each of those frames)" % report["shot_at"])
    if report.get("mid_shot"):
        lines.append("mid-shot:    frame %s (LARECOMP_HFR_SHOT: the first real in-between at or after it)"
                     % report["mid_shot"])
    lines.append("manual review: pending (this harness can't see the game)")
    lines.append("")
    for run in report["runs"]:
        label = "diagnose" if run["diagnose"] else ("shot-at %s" % run["shot_at"] if run.get("shot_at")
                                                   else "frame %d" % run["frame"])
        lines.append("%s: exit %s, %s s, log %s" % (label, run["exit_code"], run["seconds"], run["log"]))
        if run.get("save_dir"):
            lines.append("  save: %s (new, empty at launch)" % run["save_dir"])
        if run.get("shot"):
            lines.append("  shot: %s" % run["shot"])
        for frame, path in sorted((run.get("shotat_shots") or {}).items()):
            lines.append("  shot %d: %s" % (frame, path))
        if run.get("mid_shot_path"):
            lines.append("  mid shot: %s" % run["mid_shot_path"])
        for name, ok, detail in run["checks"]:
            mark = "PASS" if ok else ("WARN" if ok is None else "FAIL")
            lines.append("  %-9s %-9s %s" % (mark, name, detail))
        # the exact trace lines around the run's frame: what the report is read against, never a paraphrase
        trace = run.get("sb") or []
        if trace and not run.get("shot_at"):
            near = [entry for entry in trace
                    if run["frame"] is None or abs(entry["frame"] - run["frame"]) <= 2]
            for entry in near[:6]:
                lines.append("  trace     %s" % entry["line"])
            if run["frame"] is not None and not near:
                lines.append("  trace     %s" % trace[-1]["line"])
        if len(trace) > 64:
            lines.append("  note      %d [sb] lines in the log; report.json keeps the first and last 16"
                         % len(trace))
        scale = run.get("scale") or {}
        if scale.get("lines"):
            # the last [scale-real] line: the exact extents and mode the run ended drawing
            last = (run.get("scale_lines") or [None])[-1]
            if last:
                lines.append("  scale     %s" % last)
        dlss = run.get("dlss") or {}
        if dlss.get("ran") or dlss.get("refused"):
            lines.append("  dlss      %d frame(s) ran the composite path, %d refused (%s)"
                         % (dlss.get("ran", 0), dlss.get("refused", 0),
                            "/".join(dlss.get("reasons") or []) or "none"))
            if dlss.get("last_ran"):
                lines.append("  dlss      %s" % dlss["last_ran"])
            if dlss.get("last_refused"):
                lines.append("  dlss      %s" % dlss["last_refused"])
        pacing = run.get("pacing") or {}
        if pacing.get("p99_ms") is not None:
            lines.append("  pacing    frames %d..%d: P50 %.2f ms, P99 %.2f ms, max %.2f ms over %d present intervals "
                         "(one window, one machine)" % (pacing["first_frame"], pacing["last_frame"], pacing["p50_ms"],
                                                        pacing["p99_ms"], pacing["max_ms"], pacing["intervals"]))
        elif pacing.get("note"):
            lines.append("  pacing    %s" % pacing["note"])
        for warning in run.get("warnings", []):
            lines.append("  WARN      %s" % warning)
        for failure in run.get("failures", []):
            lines.append("  FAIL      %s" % failure)
        if run.get("failures") or run.get("warnings"):
            lines.append("  last log lines:")
            for line in run["log_text"].splitlines()[-12:]:
                lines.append("    %s" % line)
        lines.append("")
    lines.append("manual review still required (this harness cannot see the game):")
    for item in MANUAL_REVIEW:
        lines.append("  - %s" % item)
    lines.append("")
    lines.append("A clean run here is automated evidence only: the version gate, no crash, a new empty save folder for "
                 "each launch, a swapchain at the requested size, and a window shot at each requested frame N with the "
                 "[sb] line of frame N-1, the present that shot was taken on. Gameplay, pause and resume are not "
                 "checked here and are still pending a person watching the game.")
    lines.append("")
    lines.append("The [hfr] and [scale-real] lines are counts and intervals from one run on one machine: a P99 here is "
                 "that window's, not a baseline, and a mid image proves an in-between was made and saved, not that it "
                 "looked right. Nothing above says the game is playable, that Link can walk, or that a save loaded.")
    lines.append("")
    lines.append("Reaching the title is not gameplay: a title screen, a menu and the world all make a non-flat picture, "
                 "and this harness never looks at what a picture shows. Nothing above says the game is playable, that "
                 "Link can walk, or that a save loaded: those are the manual review items.")
    text = "\n".join(lines) + "\n"
    (output / "report.txt").write_text(text, encoding="utf-8")
    return text


def strip_log_text(report):
    """report.json has the findings; the log is on disk, so it isn't repeated in the JSON."""
    for run in report["runs"]:
        run.pop("log_text", None)
        run.pop("scale_lines", None)  # (one line per frame: the summary in run["scale"] is the finding)
        if isinstance(run.get("hfr"), dict):
            run["hfr"].pop("per_frame", None)  # (one entry per game frame: the counts are the finding)
        # every [sb] line is in the log: the JSON keeps the ones a reader needs, not thousands of them
        if isinstance(run.get("sb"), list) and len(run["sb"]) > 64:
            run["sb_note"] = "%d [sb] lines in the log; the first and last 16 are kept here" % len(run["sb"])
            run["sb"] = run["sb"][:16] + run["sb"][-16:]
    return report


# ------------------------------------------------------------------ self-test


def self_test():
    """Synthetic cases only: no game files, no GPU, no window. Exits non-zero when one fails."""
    failures = []

    def check(name, condition, detail=""):
        print("%s  %s%s" % ("PASS" if condition else "FAIL", name, (": " + detail) if detail and not condition else ""))
        if not condition:
            failures.append(name)

    check("frames: list", parse_frames("900,1200,1500") == [900, 1200, 1500])
    check("frames: single", parse_frames(" 900 ") == [900])
    check("frames: duplicates dropped", parse_frames("5,5,7") == [5, 7])
    check("frames: frame 1 allowed", parse_frames("1") == [1])
    for bad in ("", "900,", "a", "-1", "1.5", ",", "0"):
        try:
            parse_frames(bad)
        except ValueError:
            check("frames: rejects %r" % bad, True)
        else:
            check("frames: rejects %r" % bad, False)

    good_sb = "[sb] frame=1200 confirmed=1 target=42 width=1920 height=1080 hud=0"
    m = SB_RE.fullmatch(good_sb)
    check("sb: a contract line parses", bool(m) and m.group(1) == "1200" and m.group(2) == "1"
          and m.group(4) == "1920" and m.group(6) == "0")
    for bad in ("[sb] frame=1200 confirmed=2 target=42 width=1920 height=1080 hud=0",
                "[sb] frame=1200 confirmed=1 target=42 width=1920 height=1080",
                "[sb] frame=1200 confirmed=1 target=42 width=1920 height=1080 hud=0 extra=1",
                "[sb] frame=12a0 confirmed=1 target=42 width=1920 height=1080 hud=0"):
        check("sb: rejects %r" % bad[:40], SB_RE.fullmatch(bad) is None)

    log = "\n".join([
        "[info] ReTri 0.4.0, Windows, x86-64",
        "[game] Echoes of Wisdom 1.1.0 (main build ID 9F221E1AFA65BA54): LA features off, sdk at 7008000000",
        "[gamelib] eowgame.dll (12000 + 900 functions)",
        "[vk] gpu 0: NVIDIA GeForce RTX 5080 (api 1.4.357)",
        "[vk] swapchain 1280x720, 3 images, fifo",
        "[vk] t=2.0 frame 1198 60.0 fps max 20ms level Field",
        "[sb] frame=1199 confirmed=1 target=7 width=1920 height=1080 hud=1",
        "[sb] frame=1200 confirmed=1 target=7 width=1920 height=1080 hud=0",
        "[vk] saved C:\\out\\shots\\frame_1200.png (1280x720)",
    ])
    # A log with the high-refresh and scaling reports too: a steady window of presents at 16.67 ms, plus one frame that
    # asked for dlss and drew fsr1. Used by the clean-run case, so "no warnings" means every new check ran and passed.
    def hfr_block(count, from_frame=2800, step_us=16667):
        return ["[hfr] frame=%d kind=source time_us=%d" % (from_frame + i, 1_000_000 + i * step_us)
                for i in range(count)]
    rich_log = "\n".join(hfr_block(320) + [
        "[scale-real] frame=2810 requested=fsr1 active=fsr1 reason=ok in=1280x720 out=1920x1080",
        "[scale-real] frame=2820 requested=dlss active=fsr1 reason=sdk-missing in=1280x720 out=1920x1080",
    ])
    info = analyze_log(log)
    check("log: version", info["version"] == "1.1.0", str(info["version"]))
    check("log: no crash", not info["crash"])
    check("log: two sb lines", len(info["sb"]) == 2)
    check("log: sb frame 1200 hud 0", info["sb"][1]["frame"] == 1200 and info["sb"][1]["hud"] == 0)
    check("log: saved line", info["saved"] == ("C:\\out\\shots\\frame_1200.png", 1280, 720), str(info["saved"]))
    check("log: last presented", info["last_presented"] == 1198)
    check("log: gpu line", info["gpu"] == "NVIDIA GeForce RTX 5080", str(info["gpu"]))
    check("log: no device fault", not info["device_fault"])
    check("log: device fault noted", bool(analyze_log(log + "\n[vk] device fault: lost\n")["device_fault"]))

    crash_log = log + "\nFATAL: the game files' exefs/main is missing or unreadable\n"
    check("log: FATAL is a crash", bool(analyze_log(crash_log)["crash"]))
    fault_log = log + "\n*** exception 0000000c accessing 0x10\n    host pc 1400 (main+0x1a2b3c)\n"
    check("log: fault is a crash", bool(analyze_log(fault_log)["crash"]))
    plain_main = "[watch] +0x10 by main+0x1a2b3c\n"
    check("log: main+0x alone is not a crash", not analyze_log(plain_main)["crash"])
    other_lib = log + "\nFATAL: C:\\x\\eowgame.dll was built for another version\n"
    check("log: library mismatch noted", bool(analyze_log(other_lib)["build_for_another_version"]))

    dup = log + "\n[sb] frame=1200 confirmed=1 target=7 width=1920 height=1080 hud=0\n"
    check("log: duplicate sb frame", analyze_log(dup)["sb_duplicate_frames"] == [1200])

    # a real 4x4 PNG: two colours, so the flat-colour test has something to say
    def png(rows):
        raw = b"".join(b"\x00" + row for row in rows)
        def chunk(kind, body):
            return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
        ihdr = struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) +
                chunk(b"IEND", b""))

    with tempfile.TemporaryDirectory() as tmp:
        mixed = Path(tmp) / "mixed.png"
        mixed.write_bytes(png([bytes([0, 0, 0] * 2 + [255, 255, 255] * 2)] * 4))
        width, height, mean, note = png_info(mixed)
        check("png: size", (width, height) == (4, 4), note)
        check("png: mean between black and white", mean is not None and 0 < mean < 255, str(mean))
        flat = Path(tmp) / "flat.png"
        flat.write_bytes(png([bytes([0, 0, 0] * 4)] * 4))
        _, _, flat_mean, _ = png_info(flat)
        check("png: flat black detected", flat_mean is not None and flat_mean < 1.0, str(flat_mean))
        junk = Path(tmp) / "junk.png"
        junk.write_bytes(b"not a png")
        check("png: junk rejected", png_info(junk)[0] is None)

        # a run record judged end to end: a pass, then the same run with a missing shot
        run_save = new_save_dir(Path(tmp) / "save")
        good_run = {"frame": 1200, "log_text": (log + "\n" + rich_log).replace("C:\\out\\shots", str(Path(tmp) / "shots"))
                                                      .replace("(1280x720)", "(4x4)"),
                    "shot": str(Path(tmp) / "shots" / "frame_1200.png"), "exit_code": 0, "killed": False,
                    "seconds": 12.0, "diagnose": False, "save_dir": str(run_save),
                    "save_empty_at_launch": True, "options": {"window": "1280x720"}}
        Path(tmp, "shots").mkdir()
        Path(good_run["shot"]).write_bytes(png([bytes([0, 0, 0] * 2 + [255, 255, 255] * 2)] * 2 +
                                               [bytes([255, 255, 255] * 4)] * 2))
        checks, warnings, fails = judge(dict(good_run), 1200, True)
        check("judge: clean run passes", not fails and not warnings, str(fails + warnings))
        check("judge: frame check is the shot's frame N-1", any(name == "frame" and ok and "frame=1199" in detail
                                                               for name, ok, detail in checks), str(checks))
        missing = dict(good_run)
        missing["shot"] = str(Path(tmp) / "shots" / "nope.png")
        checks, warnings, fails = judge(missing, 1200, True)
        check("judge: missing shot fails", any("no screenshot" in f for f in fails), str(fails))
        off_frame = dict(good_run)
        checks, warnings, fails = judge(off_frame, 1500, True)
        check("judge: wrong frame fails", any("no [sb] line for frame 1499" in f for f in fails), str(fails))
        # device.c shoots frame N on the present the trace calls N-1, so N's own line is not the evidence: a log with
        # only frame=1200 must fail for --frames 1200.
        named_log = "\n".join(line for line in good_run["log_text"].splitlines()
                              if not line.startswith("[sb] frame=1199"))
        named = dict(good_run)
        named["log_text"] = named_log
        checks, warnings, fails = judge(named, 1200, True)
        check("judge: only the requested number fails",
              any("no [sb] line for frame 1199" in f for f in fails), str(fails + warnings))
        check("judge: only the requested number is not a frame pass",
              not any(name == "frame" and ok for name, ok, _ in checks), str(checks))
        # and the other way: the shot's frame without the requested number's line still passes
        only_shot = dict(good_run)
        only_shot["log_text"] = "\n".join(line for line in good_run["log_text"].splitlines()
                                          if not line.startswith("[sb] frame=1200"))
        checks, warnings, fails = judge(only_shot, 1200, True)
        check("judge: the shot's frame alone passes", not fails, str(fails + warnings))
        # the same rule at a larger number (4700 -> 4699)
        far_log = "\n".join([
            "[info] ReTri 0.4.0, Windows, x86-64",
            "[game] Echoes of Wisdom 1.1.0 (main build ID 9F221E1AFA65BA54)",
            "[vk] gpu 0: NVIDIA GeForce RTX 5080 (api 1.4.357)",
            "[vk] swapchain 1280x720, 3 images, fifo",
            "[sb] frame=4699 confirmed=1 target=7 width=1920 height=1080 hud=1",
            "[vk] saved %s (4x4)" % (Path(tmp) / "shots" / "frame_4700.png"),
        ] + hfr_block(320))
        far = dict(good_run)
        far["frame"] = 4700
        far["log_text"] = far_log
        far["shot"] = str(Path(tmp) / "shots" / "frame_4700.png")
        Path(far["shot"]).write_bytes(png([bytes([0, 0, 0] * 2 + [255, 255, 255] * 2)] * 4))
        checks, warnings, fails = judge(dict(far), 4700, True)
        check("judge: 4700 passes on frame=4699", not fails, str(fails + warnings))
        far_named = dict(far)
        far_named["log_text"] = far_log.replace("frame=4699", "frame=4700")
        checks, warnings, fails = judge(far_named, 4700, True)
        check("judge: 4700 fails on frame=4700 only",
              any("no [sb] line for frame 4699" in f for f in fails), str(fails + warnings))
        # a duplicated shot frame fails too: one line per presented frame
        dup_shot = dict(good_run)
        dup_shot["log_text"] = good_run["log_text"] + "\n[sb] frame=1199 confirmed=1 target=7 width=1920 height=1080 " \
                                                       "hud=1"
        checks, warnings, fails = judge(dup_shot, 1200, True)
        check("judge: duplicate shot frame fails", any("appears more than once" in f for f in fails), str(fails))
        no_trace = dict(good_run)
        no_trace["log_text"] = "\n".join(line for line in good_run["log_text"].splitlines()
                                         if not line.startswith("[sb]"))
        checks, warnings, fails = judge(no_trace, 1200, True)
        check("judge: absent trace fails", any("no [sb] line" in f for f in fails), str(fails + warnings))
        check("judge: absent trace is not a frame pass",
              not any(name == "frame" and ok for name, ok, _ in checks), str(checks))
        # --no-sb-trace: the trace wasn't asked for, so a log without it is a warning, never a pass
        no_trace_asked = dict(good_run)
        no_trace_asked["log_text"] = no_trace["log_text"]
        checks, warnings, fails = judge(no_trace_asked, 1200, False)
        check("judge: trace not requested warns",
              not fails and any("no [sb] trace was requested" in w for w in warnings), str(fails + warnings))
        check("judge: trace not requested is not a frame pass",
              not any(name == "frame" and ok for name, ok, _ in checks), str(checks))

        # the save folder: a synthetic "second launch" must get a different empty folder, and a carried-over save fails
        save_root = Path(tmp) / "save"
        first = new_save_dir(save_root)
        check("save: first launch folder is empty", first.is_dir() and not any(first.iterdir()), str(first))
        # a save the first launch left behind (an autosave), exactly what used to load the next launch at the title
        (first / "save_0").mkdir()
        (first / "save_0" / "save.meta").write_text("synthetic", encoding="utf-8")
        second = new_save_dir(save_root)
        check("save: second launch gets another folder", second != first, "%s vs %s" % (first, second))
        check("save: second launch folder is empty", second.is_dir() and not any(second.iterdir()), str(second))
        check("save: first launch folder left alone",
              (first / "save_0" / "save.meta").read_text(encoding="utf-8") == "synthetic")
        check("save: folders are siblings of one root",
              first.parent == save_root and second.parent == save_root, "%s %s" % (first.parent, second.parent))
        third = new_save_dir(save_root)
        check("save: three launches, three folders", len({first, second, third}) == 3)

        # judge: a run whose folder is not empty at launch, one with no folder, one whose folder is gone
        dirty = dict(good_run)
        dirty["save_empty_at_launch"] = False
        checks, warnings, fails = judge(dirty, 1200, True)
        check("judge: save not empty at launch fails", any("not empty when this launch started" in f for f in fails),
              str(fails))
        check("judge: save not empty is not a save pass",
              not any(name == "save" and ok for name, ok, _ in checks), str(checks))
        no_save = dict(good_run)
        no_save["save_dir"] = ""
        checks, warnings, fails = judge(no_save, 1200, True)
        check("judge: no save folder recorded warns",
              not fails and any("no recorded save folder" in w for w in warnings), str(fails + warnings))
        gone = dict(good_run)
        gone["save_dir"] = str(Path(tmp) / "save" / "gone")
        checks, warnings, fails = judge(gone, 1200, True)
        check("judge: a missing save folder fails", any("is gone" in f for f in fails), str(fails))
        checks, warnings, fails = judge(dict(good_run), 1200, True)
        check("judge: the save folder is a check",
              any(name == "save" and ok for name, ok, _ in checks), str(checks))

        # two real launches through run_once (a stand-in program, so no game files): each must be handed its own new
        # empty save folder, and the first launch's folder must be exactly as it was left.
        launch = Path(tmp) / "launch"
        launch_paths = {"exe": Path(sys.executable), "data": launch / "data", "save": launch / "save",
                        "shots": launch / "shots", "logs": launch / "logs", "ini": launch / "data" / "ini",
                        "extracted": launch / "extracted", "lib": launch / "lib"}
        for directory in (launch_paths["data"], launch_paths["save"], launch_paths["shots"], launch_paths["logs"]):
            directory.mkdir(parents=True, exist_ok=True)
        first_launch = run_once(launch_paths, {}, 900, "", 60.0, True)
        (Path(first_launch["save_dir"]) / "save_0").mkdir()
        (Path(first_launch["save_dir"]) / "save_0" / "save.meta").write_text("synthetic autosave", encoding="utf-8")
        second_launch = run_once(launch_paths, {}, 1200, "", 60.0, True)
        check("launch: consecutive launches get different save folders",
              first_launch["save_dir"] != second_launch["save_dir"],
              "%s vs %s" % (first_launch["save_dir"], second_launch["save_dir"]))
        check("launch: both folders are under the save root",
              Path(first_launch["save_dir"]).parent == launch_paths["save"]
              and Path(second_launch["save_dir"]).parent == launch_paths["save"])
        check("launch: the second folder started empty",
              second_launch["save_empty_at_launch"] and not any(Path(second_launch["save_dir"]).iterdir()))
        check("launch: the first launch's save was not copied or removed",
              (Path(first_launch["save_dir"]) / "save_0" / "save.meta").read_text(encoding="utf-8")
              == "synthetic autosave" and not any(Path(second_launch["save_dir"]).iterdir()))
        check("launch: each run records its folder",
              bool(first_launch.get("save_dir")) and bool(second_launch.get("save_dir")))
        checks, warnings, fails = judge(dict(second_launch, log_text=good_run["log_text"],
                                             shot=good_run["shot"]), 1200, True)
        check("launch: a judged launch keeps its own save folder",
              any(name == "save" and ok and second_launch["save_dir"] in detail
                  for name, ok, detail in checks), str(checks))

    print()
    if failures:
        print("%d self-test case(s) failed: %s" % (len(failures), ", ".join(failures)))
        return 1
    print("self-test: all cases passed (synthetic logs and PNGs only; no game files were read)")
    return 0


# ------------------------------------------------------------------ main


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source-root", metavar="PATH",
                        help="the original local tree: extracted/, fonts/, build/eowgame.dll and its .dll.id")
    parser.add_argument("--output", metavar="PATH", default="build/ingame",
                        help="where the staged copy, the data folder, the per-launch save folders, logs and shots go "
                             "(default build/ingame)")
    parser.add_argument("--input", metavar="SCRIPT", default="",
                        help='LARECOMP_INPUT script, e.g. "300:START:6,400:A:6" (default: none)')
    parser.add_argument("--frames", metavar="LIST", default="",
                        help="frames to shoot, e.g. 900,1200,1500: one launch per frame, and each launch gets its own "
                             "new empty save folder; each N is shot on the present the trace calls N-1, so the [sb] line "
                             "required is frame=N-1 (default 900)")
    parser.add_argument("--diagnose", action="store_true",
                        help="no shot: one run, stopped after --timeout, and report what its log says")
    parser.add_argument("--exe", metavar="PATH", default=str(ROOT / "build" / EXE_NAME),
                        help="the runtime to test (default build/eowrecomp.exe of this checkout)")
    parser.add_argument("--game-lib", metavar="PATH", default="",
                        help="eowgame.dll to use instead of the source tree's (its .id must match the game files)")
    parser.add_argument("--timeout", type=float, default=240.0, metavar="SECONDS",
                        help="per-launch limit (default 240; a diagnostic run is stopped at it)")
    parser.add_argument("--no-sb-trace", action="store_true",
                        help="don't set LARECOMP_SB_TRACE=1 (the trace is read when the build has it)")
    parser.add_argument("--window", metavar="WxH", default="",
                        help="LARECOMP_WINDOW, the window to ask for, e.g. 3840x2160 (default 1280x720); the check is "
                             "the log's own `[vk] swapchain WxH` line, so a surface that didn't get the size fails")
    parser.add_argument("--hz", type=int, choices=(30, 45, 60), default=None,
                        help="the physical frame rate the run is paced to, written as fps_cap: 30 is the game's own "
                             "30 fps mode, 60 its own rate (the world never runs faster than its 60 steps a second)")
    parser.add_argument("--upscaler", choices=("fsr1", "dlss"), default=None,
                        help="LARECOMP_UPSCALER: the mode the run asks for; `[scale-real]` says which one really ran")
    parser.add_argument("--dlss-experimental", action="store_true",
                        help="LARECOMP_DLSS_EXPERIMENTAL=1: let the composite-time DLSS path run (off by default). Its "
                             "own `[dlss] ... ran at the composite` lines are the evidence; a run with none is reported "
                             "with the refusal's reason, never as a pass")
    parser.add_argument("--ngx-dir", metavar="PATH", default="",
                        help="the trusted folder the signed NVIDIA modules were put in by hand (nvngx_dlss.dll and the "
                             "driver's _nvngx.dll), read and never modified. With --dlss-experimental on Windows, only "
                             "nvngx_dlss.dll is copied out of it into the staged folder beside eowrecomp.exe (in game on "
                             "an RTX 5080 the module was found only there; LARECOMP_UPSCALER_DIR alone reported "
                             "SuperSampling.Available 0). Nothing already there is overwritten, no SDK is bundled, and "
                             "LARECOMP_UPSCALER_DIR still names PATH for the run")
    parser.add_argument("--resolution", default=None, metavar="WORD",
                        help="the scratch settings file's `resolution`: 1x..4x, match, 75%%, 50%%, 25%%, 1080p, 1440p, "
                             "1800p, 2160p, auto (the internal 3D size `[scale-real]` reports as in=)")
    parser.add_argument("--fps", type=int, default=None, metavar="RATE",
                        help="the physical frame rate cap (30..240, 0 unlimited) written as fps_cap")
    parser.add_argument("--dlss-quality", type=int, default=None, metavar="N",
                        help="the DLSS quality the run asks for (0 auto, 1 DLAA, 2 quality, 3 balanced, 4 performance, "
                             "5 ultra performance) written as dlss_quality")
    parser.add_argument("--shot-at", metavar="LIST", default="",
                        help="LARECOMP_SHOT_AT: the game image at each of those frames, one launch for the whole list "
                             "(e.g. 3600,3850,4100,4350,4550); each frame's own [sb] line is required")
    parser.add_argument("--mid-shot", metavar="FRAME", default="",
                        help="no longer used: this build makes no in-between images (frame interpolation is gone), so "
                             "a run reports that none was made instead of failing")
    parser.add_argument("--no-hfr-trace", action="store_true",
                        help="don't set LARECOMP_HFR_TRACE=1 (the [scale-real] lines are then missing, which "
                             "the report says instead of passing them)")
    parser.add_argument("--video-ini", action="store_true",
                        help="put --hz (fps_cap), --upscaler (upscaler = word) and --dlss-experimental "
                             "(dlss_experimental = 1) in the scratch settings file instead of LARECOMP_INTERP, "
                             "LARECOMP_INTERP_HZ, LARECOMP_UPSCALER and LARECOMP_DLSS_EXPERIMENTAL: the video menu's "
                             "own path. --resolution, --ngx-dir, --shot-at and the traces keep their hooks; without "
                             "this flag every knob is an env hook, as before")
    parser.add_argument("--self-test", action="store_true", help="check the parsers on synthetic input and exit")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()
    if not args.source_root:
        parser.error("--source-root is required (or --self-test)")
    if args.diagnose and args.frames:
        parser.error("--diagnose takes no --frames: it makes no shots")
    if args.window and not parse_size(args.window):
        parser.error("--window %r is not WxH (e.g. 3840x2160)" % args.window)
    if args.mid_shot and not args.mid_shot.isdigit():
        parser.error("--mid-shot %r is not a frame number" % args.mid_shot)
    if args.mid_shot and args.hz == 60:
        parser.error("--mid-shot needs --hz 120 or 160: at 60 no in-between image is made")
    if args.resolution and args.resolution not in RESOLUTION_WORDS:
        parser.error("--resolution %r is not one of %s" % (args.resolution, ", ".join(RESOLUTION_WORDS)))
    if args.upscaler == "dlss" and not args.dlss_experimental:
        # The DLSS mode only ever runs at the composite, and that path is off unless the switch is set. The run is still
        # made (so its log says what really happened), and the judge fails it; this line says why before it starts.
        print("note: --upscaler dlss without --dlss-experimental: DLSS runs at the scene composite and that path is off, "
              "so every frame can only fall back to FSR 1 and the run will fail")
    try:
        frames = parse_frames(args.frames or "900")
        shot_at = parse_frames(args.shot_at) if args.shot_at else []
    except ValueError as exc:
        parser.error(str(exc))
    if shot_at and args.frames:
        parser.error("--shot-at and --frames are two different shot hooks: pick one")
    if args.diagnose and shot_at:
        parser.error("--diagnose makes no shots: it takes no --shot-at")
    if args.mid_shot and not shot_at and int(args.mid_shot) >= max(frames):
        # Each --frames launch stops at its own frame: an in-between asked for later than that never happens.
        parser.error("--mid-shot %s is not before frame %d: that launch stops at frame %d, so no in-between of it can "
                     "be saved" % (args.mid_shot, max(frames), max(frames) - 1))

    source = Path(args.source_root).expanduser().resolve()
    output = Path(args.output).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    ucrt64 = find_ucrt64()
    if ucrt64 is None:
        print("warning: no MSYS2 UCRT64 bin found (%s): the runtime's SDL3 / FFmpeg DLLs must be on PATH already"
              % ", ".join(str(d) for d in UCRT64_BIN))
    paths = stage(source, output, Path(args.exe).expanduser().resolve(), args.game_lib or None)
    # The DLSS snippet beside the staged .exe: only on Windows, only when the experimental path is asked for, and only
    # from the folder the caller named. A failure here is reported by the judge (a run that drew no DLSS frame fails
    # when --upscaler dlss was asked for), so it never passes for a staged module.
    ngx = None
    if args.ngx_dir and args.dlss_experimental and os.name == "nt":
        ngx = stage_ngx_module(paths["stage"], args.ngx_dir)
        if ngx["staged"] and Path(ngx["staged"]).is_file():
            print("ngx module: %s -> %s (%s)" % (ngx["source"], ngx["staged"], ngx["reason"]))
        else:
            print("warning: ngx module not staged: %s" % ngx["reason"])
    elif args.ngx_dir and args.dlss_experimental:
        print("warning: --ngx-dir is not staged on this platform: %s sits beside the .exe on Windows only" %
              NGX_MODULE_NAME)
    elif args.ngx_dir:
        # The module is staged for the composite-time path, which is the only caller of the NGX binding: without the
        # switch nothing would load it, so it is left where it is and the run is told so.
        print("note: --ngx-dir %s is not staged: the module is only copied beside the .exe with --dlss-experimental "
              "(LARECOMP_UPSCALER_DIR still names it for the run)" % args.ngx_dir)
    env = environment(ucrt64)
    if args.resolution:
        # The internal 3D size is a settings value, not an env hook: it goes in the scratch file stage() made.
        changed = set_settings_line(paths, "resolution", args.resolution)
        print("resolution %s: %s in %s" % (args.resolution, "set" if changed else "already set", paths["ini"]))
    options = {"window": args.window or "", "hz": args.hz, "upscaler": args.upscaler or "",
               "resolution": args.resolution or "", "shot_at": ",".join(str(f) for f in shot_at),
               "mid_shot": args.mid_shot or "", "hfr_trace": not args.no_hfr_trace,
               "dlss_experimental": args.dlss_experimental, "ngx_dir": args.ngx_dir or "",
               "ngx_stage": ngx or {}, "video_ini": args.video_ini,
               "fps_cap": args.fps, "dlss_quality": args.dlss_quality}

    print("staged %s%s, %s (%s)%s" % (paths["exe"], " (copied)" if paths["copied_exe"] else "",
                                      paths["lib"], paths["lib_why"],
                                      " (copied)" if paths["copied_lib"] else ""))
    print("data %s, fonts %d file(s)" % (paths["data"], paths["font_files"]))
    print("save root %s: each launch gets a new empty folder here (tempfile.mkdtemp); earlier folders are kept as they "
          "are" % paths["save"])
    kept = sorted(p.name for p in paths["save"].iterdir() if p.is_dir())
    if kept:
        print("save folders from earlier launches left untouched: %d (%s)" % (len(kept), ", ".join(kept[:4])))

    report = {
        "source_root": str(source),
        "output": str(output),
        "exe": str(paths["exe"]),
        "game_lib": str(paths["lib"]),
        "game_lib_why": paths["lib_why"],
        "game_lib_id": paths["lib_id"],
        "extracted": str(paths["extracted"]),
        "build_id": paths["build_id"],
        "input": args.input,
        "sb_trace": not args.no_sb_trace,
        "window": args.window or "1280x720",
        "hz": args.hz,
        "upscaler": args.upscaler or "",
        "resolution": args.resolution or "",
        "dlss_experimental": args.dlss_experimental,
        "ngx_dir": args.ngx_dir or "",
        "video_ini": args.video_ini,
        "ngx": ngx or {},
        "shot_at": options["shot_at"],
        "mid_shot": args.mid_shot or "",
        "hfr_trace": not args.no_hfr_trace,
        "runs": [],
        "failures": [],
        "warnings": [],
        "manual_review": list(MANUAL_REVIEW),
    }

    if args.diagnose:
        run = run_once(paths, env, 0, args.input, args.timeout, not args.no_sb_trace, diagnose=True, options=options)
        checks, warnings, failures = judge(run, 0, not args.no_sb_trace)
        run["checks"], run["warnings"], run["failures"] = checks, warnings, failures
        report["runs"].append(run)
        report["failures"] += failures
        report["warnings"] += warnings
    elif shot_at:
        # One launch for the whole SHOT_AT list (device.c writes the game image at each of those frames). It is
        # stopped by a WINDOW_SHOT two frames past the list, whose own image is discarded.
        clear_staged_shots(paths)
        print("shot-at %s: running (up to %.0f s) ..." % (options["shot_at"], args.timeout), flush=True)
        run = run_once(paths, env, 0, args.input, args.timeout, not args.no_sb_trace, options=options)
        run["shotat_shots"] = collect_shotat(paths, shot_at)
        if options["mid_shot"]:
            run["mid_shot_path"] = collect_mid_shot(paths, int(args.mid_shot))
        checks, warnings, failures = judge(run, 0, not args.no_sb_trace)
        run["checks"], run["warnings"], run["failures"] = checks, warnings, failures
        report["runs"].append(run)
        report["failures"] += failures
        report["warnings"] += warnings
        if failures:
            print("shot-at: failed (%s)" % failures[0], flush=True)
        else:
            print("shot-at: evidence captured (%d image(s), log %s, save %s); gameplay not checked"
                  % (len(run["shotat_shots"]), run["log"], run["save_dir"]), flush=True)
    else:
        for frame in frames:
            print("frame %d: running (up to %.0f s) ..." % (frame, args.timeout), flush=True)
            clear_staged_shots(paths)
            run = run_once(paths, env, frame, args.input, args.timeout, not args.no_sb_trace, options=options)
            if options["mid_shot"]:
                run["mid_shot_path"] = collect_mid_shot(paths, frame)
            checks, warnings, failures = judge(run, frame, not args.no_sb_trace)
            run["checks"], run["warnings"], run["failures"] = checks, warnings, failures
            report["runs"].append(run)
            report["failures"] += ["frame %d: %s" % (frame, f) for f in failures]
            report["warnings"] += ["frame %d: %s" % (frame, w) for w in warnings]
            # "evidence captured" is what this says: the shot, the log lines and the save folder exist. It does not say
            # the frame shows gameplay, and a run can be entirely a title screen and still read this way.
            if failures:
                print("frame %d: failed (%s)" % (frame, failures[0]), flush=True)
            else:
                print("frame %d: evidence captured (shot %s, log %s, save %s); gameplay not checked"
                      % (frame, run["shot"], run["log"], run["save_dir"]), flush=True)

    report["verdict"] = "fail" if report["failures"] else ("warn" if report["warnings"] else "pass")
    text = write_report(output, report)
    strip_log_text(report)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print()
    print(text, end="")
    if report["verdict"] == "fail":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
