"""The scene/HUD boundary (runtime/nvn/vulkan/scene_boundary.c) against the rules it follows.

Run: python -B tools/test_scene_boundary.py      (stdlib only; a failure exits nonzero)

The module is compiled with clang from PATH together with tools/test_scene_boundary.c, and the driver prints one line
per case. Nothing here is a hardware test or a game result: no Vulkan, no GPU, no game files. The module is state, and
these are the states the renderer hands it: a normal frame (composite, then HUD), a frame with no composite, the pause
screen's 192x108 backdrop, a dynamic-resolution target smaller than the window, a full-screen effect after the HUD, a
depth or a motion image of another frame, a stale frame number after sb_begin_frame, and sb_reset.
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


def main():
    try:
        cc = compiler()
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory) / ("scene-boundary.exe" if os.name == "nt" else "scene-boundary")
            build = cc + ["-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
                          "-I", str(ROOT / "runtime"), "-I", str(ROOT / "runtime" / "nvn"),
                          str(ROOT / "runtime" / "nvn" / "vulkan" / "scene_boundary.c"),
                          str(ROOT / "tools" / "test_scene_boundary.c"), "-o", str(exe)]
            built = subprocess.run(build, cwd=ROOT, capture_output=True, text=True)
            if built.returncode != 0:
                print(built.stdout, end="")
                print(built.stderr, end="")
                raise Failure("the boundary did not compile")
            run = subprocess.run([str(exe)], capture_output=True, text=True)
    except Failure as error:
        print(f"test_scene_boundary: {error}", file=sys.stderr)
        return 2
    print(run.stdout, end="")
    # (anything the driver printed on stderr is shown but does not decide the result)
    print(run.stderr, end="")
    return 0 if run.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
