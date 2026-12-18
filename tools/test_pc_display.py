"""Windows x64 Vulkan offscreen 8K probe (tools/pc_display.c).

Builds the probe with clang, runs it, and checks the report: the enumerated display modes, the selected GPU,
and a real 7680x4320 R8G8B8A8_UNORM optimal-tiling colour attachment cleared, copied to host memory and
compared byte for byte. Negative cases must fail for the right reason, so a broken probe cannot pass.

The offscreen numbers are a prototype measurement of this machine's Vulkan driver and GPU. Nothing here is a
test of a physical 7680x4320@240 display, and the probe never changes a display mode.

    python -B tools/test_pc_display.py            # full: real 7680x4320 frame
    python -B tools/test_pc_display.py --quick    # smaller frame, same checks

Needs a Windows x64 Vulkan 1.3 driver and clang. stdlib only; writes only into the temporary directory.
"""

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / 'tools' / 'pc_display.c'
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()

# The compiler is taken from PATH. These are only tried when PATH has no clang: the MSYS2 UCRT64 install the
# Windows build guide asks for, in the two places it is normally unpacked.
FALLBACK_BIN = (
    Path('D:/DevEnv/msys64/ucrt64/bin'),
    Path('C:/msys64/ucrt64/bin'),
)

FULL_SIZE = (7680, 4320)


class Failure(Exception):
    pass


def find_clang():
    name = 'clang.exe' if os.name == 'nt' else 'clang'
    found = shutil.which('clang')
    if found:
        return Path(found), None
    for directory in FALLBACK_BIN:
        candidate = directory / name
        if candidate.is_file():
            return candidate, directory
    raise Failure('clang not found on PATH or in the MSYS2 UCRT64 install')


def build(clang, extra_path, out_dir):
    exe = out_dir / ('pc_display.exe' if os.name == 'nt' else 'pc_display')
    env = dict(os.environ)
    if extra_path:
        env['PATH'] = str(extra_path) + os.pathsep + env.get('PATH', '')
    command = [str(clang), '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror',
               f'-DPC_PROBE_VERSION="{VERSION}"', str(SOURCE), '-o', str(exe),
               '-lvulkan-1', '-luser32']
    run = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, env=env,
                         encoding='utf-8', errors='replace')
    if run.returncode != 0:
        raise Failure('build failed:\n' + run.stdout + run.stderr)
    if run.stderr.strip():
        raise Failure('build produced warnings:\n' + run.stderr)
    return exe


def run(exe, args, expect):
    # The probe prints UTF-8 (WideCharToMultiByte CP_UTF8), so decode explicitly: the ANSI code page of a
    # localized Windows is not UTF-8 and would mangle non-ASCII monitor and GPU names.
    result = subprocess.run([str(exe)] + args, capture_output=True, text=True, timeout=600,
                            encoding='utf-8', errors='replace')
    report = {}
    for line in result.stdout.splitlines():
        if '=' in line and not line.startswith('#'):
            key, _, value = line.partition('=')
            report[key] = value
    if result.returncode != expect:
        raise Failure(f'{args}: exit {result.returncode}, expected {expect}\n{result.stdout}{result.stderr}')
    return report, result.stdout


def number(report, key):
    if key not in report:
        raise Failure(f'report has no {key}\n' + '\n'.join(f'{k}={v}' for k, v in report.items()))
    try:
        return int(report[key])
    except ValueError:
        raise Failure(f'{key} is not a number: {report[key]!r}') from None


def text(report, key):
    if key not in report:
        raise Failure(f'report has no {key}')
    return report[key]


def check_display(report):
    """Enumerated modes: the numbers come from the OS, so only their internal consistency is checked."""
    if report.get('probe.physical_test') != 'not_done':
        raise Failure('the probe must say the physical test was not done')
    if 'offscreen' not in text(report, 'probe.physical_test.reason'):
        raise Failure('the physical test reason must say the test is offscreen')
    if text(report, 'display.source') != 'enumerated' or number(report, 'display.measured') != 0:
        raise Failure('display facts must be marked enumerated, not measured')
    displays = number(report, 'display.enumerated')
    if displays < 1:
        raise Failure('no display enumerated')
    if number(report, 'display.devices') < 1:
        raise Failure('no display adapter is attached to the desktop')
    for i in range(displays):
        for key in ('device', 'monitor', 'adapter', 'primary', 'rect'):
            text(report, f'display.{i}.{key}')
        if text(report, f'display.{i}.current.source') != 'os-reported-active-mode':
            raise Failure(f'display {i}: current mode must be reported as the OS active mode')
        if number(report, f'display.{i}.current.measured') != 0:
            raise Failure(f'display {i}: the active mode is not measured by this probe')
        current = report.get(f'display.{i}.current', '')
        if current != 'none':
            width, height_hz = current.split('x')
            height, hz = height_hz.split('@')
            if not (width.isdigit() and height.isdigit() and hz.isdigit()):
                raise Failure(f'display {i}: malformed current mode {current!r}')
        modes = number(report, f'display.{i}.modes.enumerated')
        raw = number(report, f'display.{i}.modes.raw')
        if raw < modes:
            raise Failure(f'display {i}: {raw} raw modes but {modes} distinct')
        if modes == 0:
            raise Failure(f'display {i}: no modes enumerated')
        max_hz = number(report, f'display.{i}.modes.maxhz')
        if max_hz < 1:
            raise Failure(f'display {i}: no refresh rate enumerated')
        for size, key in ((3840, 2160), (7680, 4320)):
            count = number(report, f'display.{i}.modes.{size}x{key}.count')
            top = number(report, f'display.{i}.modes.{size}x{key}.maxhz')
            if count == 0 and top != 0:
                raise Failure(f'display {i}: {size}x{key} max hz {top} with no mode')
            if count and not 0 < top <= max_hz:
                raise Failure(f'display {i}: {size}x{key} max hz {top} above {max_hz}')
            if top == 240 and count == 0:
                raise Failure(f'display {i}: 240 Hz claimed without a mode')
        hz240 = number(report, f'display.{i}.modes.hz240.count')
        if hz240 and max_hz < 240:
            raise Failure(f'display {i}: 240 Hz modes below the maximum')
        for tuple_size in ('3840x2160@240', '7680x4320@240'):
            state = text(report, f'display.{i}.tuple.{tuple_size}')
            if state not in ('present', 'absent'):
                raise Failure(f'display {i}: tuple {tuple_size} is {state!r}')
        present_8k = text(report, f'display.{i}.tuple.7680x4320@240') == 'present'
        if present_8k and number(report, f'display.{i}.modes.7680x4320.maxhz') < 240:
            raise Failure(f'display {i}: 8K 240 Hz tuple present but max hz below 240')


def check_gpu(report, width, height):
    if not text(report, 'gpu.selected.name'):
        raise Failure('empty GPU name')
    kind = text(report, 'gpu.selected.type')
    if kind not in ('discrete', 'integrated', 'virtual', 'cpu', 'other'):
        raise Failure(f'unknown GPU type {kind!r}')
    api = text(report, 'gpu.selected.api').split('.')
    if len(api) != 3 or not all(part.isdigit() for part in api):
        raise Failure(f'malformed API version {report["gpu.selected.api"]!r}')
    if number(report, 'gpu.selected.maxImageDimension2D') < max(width, height):
        raise Failure('selected GPU cannot hold the frame')
    # A discrete GPU is preferred; when one is present the highest scoring one must be the selection, and an
    # RTX must outrank an otherwise equal discrete card.
    count = number(report, 'gpu.count')
    chosen = number(report, 'gpu.selected')
    scores = {i: number(report, f'gpu.{i}.score') for i in range(count)}
    if scores[chosen] != max(scores.values()):
        raise Failure('the highest scoring GPU was not selected')
    discrete = [i for i in range(count) if report.get(f'gpu.{i}.type') == 'discrete']
    if discrete and report.get(f'gpu.{chosen}.type') != 'discrete':
        raise Failure('a discrete GPU is present but was not selected')
    rtx = [i for i in discrete if 'RTX' in report.get(f'gpu.{i}.name', '')]
    if rtx and 'RTX' not in report.get(f'gpu.{chosen}.name', ''):
        if max(scores[i] for i in rtx) > scores[chosen]:
            raise Failure('an RTX GPU was available and not preferred')


def check_frame(report, width, height):
    if text(report, 'vk.size') != f'{width}x{height}':
        raise Failure(f'frame size {report["vk.size"]} is not {width}x{height}')
    if text(report, 'vk.format') != 'VK_FORMAT_R8G8B8A8_UNORM':
        raise Failure('unexpected format ' + report['vk.format'])
    if text(report, 'vk.image.tiling') != 'optimal':
        raise Failure('the image is not optimal tiling')
    usage = text(report, 'vk.image.usage')
    for bit in ('color_attachment', 'transfer_src'):
        if bit not in usage:
            raise Failure(f'image usage lacks {bit}')
    pixels = width * height
    max_extent = text(report, 'vk.maxExtent').split('x')
    if len(max_extent) != 2 or not all(part.isdigit() for part in max_extent):
        raise Failure('malformed vk.maxExtent')
    if int(max_extent[0]) < width or int(max_extent[1]) < height:
        raise Failure('the format cannot hold the frame extent')
    if number(report, 'vk.verified.total') != pixels:
        raise Failure('verified pixel count is not the whole frame')
    if number(report, 'vk.verified.mismatches') != 0:
        raise Failure('the readback does not match the clear value')
    if number(report, 'vk.verified.pixels') != pixels:
        raise Failure('verified pixels are fewer than the frame')
    if text(report, 'vk.verified.first_mismatch') != 'none':
        raise Failure('a mismatch position was reported with no mismatches')
    if number(report, 'vk.verified.corners') != 4:
        raise Failure('corners do not match')
    if number(report, 'vk.verified.corners.total') != 4:
        raise Failure('the corner total is not 4')
    if number(report, 'vk.verified.center') != 1:
        raise Failure('centre does not match')
    if number(report, 'vk.verified.full') != 1:
        raise Failure('full frame verification did not pass')
    if text(report, 'vk.readback') != 'measured':
        raise Failure('the readback is not measured')
    if text(report, 'vk.readback.source') != 'gpu_cmd_copy_image_to_buffer_then_host_map':
        raise Failure('the readback does not come from a GPU copy into host memory')
    if number(report, 'vk.readback.bytes') != pixels * 4:
        raise Failure('readback byte count is not the frame')
    if text(report, 'vk.fence') != 'signaled':
        raise Failure('the fence did not signal')
    if number(report, 'vk.poison.replaced') != 1:
        raise Failure('the staging buffer still holds poisoned bytes')
    if number(report, 'vk.verified.pixels') == 0:
        raise Failure('no pixels verified')
    clear = text(report, 'vk.clear.rgba8').split('/')
    if len(clear) != 4 or not all(part.isdigit() for part in clear):
        raise Failure('malformed clear value')
    if all(part == '0' for part in clear):
        raise Failure('the clear pattern must be nonzero')
    if text(report, 'result') != 'PASS':
        raise Failure('result is not PASS')
    if text(report, 'vk.cleanup') != 'ok':
        raise Failure('cleanup did not run')


def check_source_is_read_only():
    """The probe must not be able to change a mode: no switching API called anywhere in its code."""
    source = SOURCE.read_text(encoding='utf-8')
    code = re.sub(r'/\*.*?\*/', '', source, flags=re.S)      # block comments
    code = re.sub(r'//[^\n]*', '', code)                     # line comments
    for forbidden in ('ChangeDisplaySettings', 'SetDisplayConfig', 'SetDisplayMode',
                      'DispChangeDisplaySettings', 'ResetDisplaySettings'):
        if forbidden in code:
            raise Failure(f'{SOURCE.name} calls {forbidden}; the probe must never change a mode')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--quick', action='store_true', help='use a 1920x1080 frame for the first run instead of 7680x4320')
    parser.add_argument('--keep', action='store_true', help='keep the build directory')
    args = parser.parse_args()

    check_source_is_read_only()
    frame = (1920, 1080) if args.quick else FULL_SIZE
    frame_args = [] if not args.quick else [f'--size={frame[0]}x{frame[1]}']

    clang, extra_path = find_clang()
    build_dir = Path(tempfile.mkdtemp(prefix='pc-display-'))
    print(f'clang: {clang}')
    print(f'build: {build_dir}')
    try:
        exe = build(clang, extra_path, build_dir)

        # 1. The frame, whole-frame byte verification.
        report, _ = run(exe, frame_args, 0)
        check_display(report)
        check_gpu(report, *frame)
        check_frame(report, *frame)
        primary = next((i for i in range(number(report, 'display.enumerated'))
                        if report.get(f'display.{i}.primary') == '1'), 0)
        print(f'display: {report["display.enumerated"]} attached, primary display {primary} '
              f'({report.get(f"display.{primary}.device")}) {report[f"display.{primary}.current"]}, '
              f'{report[f"display.{primary}.modes.enumerated"]} distinct modes, '
              f'4K modes {report[f"display.{primary}.modes.3840x2160.count"]} '
              f'(max {report[f"display.{primary}.modes.3840x2160.maxhz"]} Hz), '
              f'8K modes {report[f"display.{primary}.modes.7680x4320.count"]}')
        print(f'gpu: {report["gpu.selected.name"]} ({report["gpu.selected.type"]}, '
              f'api {report["gpu.selected.api"]}, max 2D {report["gpu.selected.maxImageDimension2D"]})')
        print(f'offscreen: {report["vk.size"]} {report["vk.format"]}, '
              f'{report["vk.verified.pixels"]} pixels verified, '
              f'{report["vk.verified.mismatches"]} mismatches, hash {report["vk.readback.hash"]}')
        print(f'physical test: {report["probe.physical_test"]} ({report["probe.physical_test.reason"]})')

        # 2. The 240 Hz tuples are reported, never selected. The tuple check is display-only, so the frame is
        # small here: the 8K frame was measured above.
        for tuple_ in ('3840x2160@240', '7680x4320@240'):
            present = any(report.get(f'display.{i}.tuple.{tuple_}') == 'present'
                          for i in range(number(report, 'display.enumerated')))
            tuple_report, _ = run(exe, ['--size=320x240', f'--require-tuple={tuple_}'], 0 if present else 3)
            if present:
                if tuple_report.get('display.required.present') != '1':
                    raise Failure(f'{tuple_}: the display reports it but the requirement failed')
                if tuple_report.get('result') != 'PASS':
                    raise Failure(f'{tuple_}: present tuple did not pass')
                print(f'tuple {tuple_}: advertised by the display; offscreen frame still passed')
            else:
                if tuple_report.get('display.required.present') != '0':
                    raise Failure(f'{tuple_}: reported absent but the requirement passed')
                if tuple_report.get('result') != 'UNSUPPORTED_TUPLE':
                    raise Failure(f'{tuple_}: absent tuple must report UNSUPPORTED_TUPLE')
                print(f'tuple {tuple_}: not advertised (exit 3, UNSUPPORTED_TUPLE, no mode change)')

        # 3. Negative cases on a small frame: a broken readback or a missing copy must fail.
        small = '--size=320x240'
        small_size = (320, 240)
        clean, _ = run(exe, [small], 0)
        check_frame(clean, *small_size)
        corrupt, _ = run(exe, [small, '--corrupt-readback'], 1)
        if corrupt.get('result') != 'FAIL':
            raise Failure('a corrupted readback reported PASS')
        if number(corrupt, 'vk.verified.mismatches') < 1:
            raise Failure('a corrupted readback counted no mismatches')
        if corrupt.get('vk.verified.full') != '0':
            raise Failure('a corrupted readback still verified the full frame')
        if corrupt.get('vk.verified.first_mismatch') in (None, 'none'):
            raise Failure('a corrupted readback named no mismatch position')
        skipped, _ = run(exe, [small, '--skip-copy'], 1)
        if skipped.get('result') != 'FAIL':
            raise Failure('a skipped copy reported PASS')
        if skipped.get('vk.poison.replaced') != '0':
            raise Failure('a skipped copy left no poisoned bytes')
        if number(skipped, 'vk.verified.pixels') >= 320 * 240:
            raise Failure('a skipped copy verified every pixel')
        if skipped.get('vk.copy') != 'skipped_by_option':
            raise Failure('the skipped copy is not reported')
        print(f'negative: corrupt readback {corrupt["vk.verified.mismatches"]} mismatches, '
              f'skipped copy {skipped["vk.verified.pixels"]}/{320 * 240} pixels verified')

        # 4. An absent tuple must be refused before any GPU work. The tuple is picked from the display's own
        # mode list, so the case holds on any machine: a refresh rate the display does not advertise.
        listing, _ = run(exe, ['--list-modes', '--size=320x240'], 0)
        advertised = {listing[key] for key in listing if '.mode.' in key}
        absent = next((f'320x240@{hz}' for hz in range(1, 1000) if f'320x240@{hz}' not in advertised), None)
        if absent is None:
            raise Failure('every 320x240 refresh rate up to 999 Hz is advertised; no absent tuple to test')
        unsupported, _ = run(exe, ['--size=320x240', f'--require-tuple={absent}'], 3)
        if unsupported.get('result') != 'UNSUPPORTED_TUPLE':
            raise Failure(f'{absent}: an unadvertised tuple did not report UNSUPPORTED_TUPLE')
        if unsupported.get('display.required.present') != '0':
            raise Failure(f'{absent}: an unadvertised tuple reported present')
        if 'vk.size' in unsupported:
            raise Failure(f'{absent}: an unadvertised tuple still ran the GPU probe')
        print(f'absent tuple {absent}: refused before the GPU probe (exit 3)')

        # 5. Bad arguments and a size the GPU cannot hold are setup failures, not passes.
        run(exe, ['--size=0x0'], 2)
        run(exe, ['--require-tuple=640x480'], 2)
        run(exe, ['--bogus'], 2)
        huge = number(report, 'gpu.selected.maxImageDimension2D') + 1
        too_big, _ = run(exe, [f'--size={huge}x16'], 2)
        if too_big.get('vk.image') != 'unsupported':
            raise Failure('an oversized image is not reported as unsupported')
        if too_big.get('result') != 'SETUP_FAILED':
            raise Failure('an oversized image did not report SETUP_FAILED')
        print('arguments: bad size, bad tuple, unknown option and an oversized image exit 2')

        print(f'PASS: {report["vk.size"]} offscreen clear/readback verified byte for byte; displays enumerated '
              f'without a mode change; negative cases fail')
        return 0
    except Failure as failure:
        print(f'FAIL: {failure}', file=sys.stderr)
        return 1
    finally:
        if not args.keep:
            shutil.rmtree(build_dir, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
