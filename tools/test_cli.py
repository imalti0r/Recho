"""The command line for launchers (runtime/main.c, docs/debug-hooks.md "Command line") and, on Linux, the data folder
rules for the tarball and the AppImage's portable folder (runtime/paths.c). Runs the built app (build/eowrecomp, or
LARECOMP_EXE) with --list-settings, which needs no window, GPU or game files; scratch folders only.
--prepare and --play need the game files and a GPU: they are tested by hand (docs/debug-hooks.md)."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
EXE = Path(os.environ.get('LARECOMP_EXE') or ROOT / 'build' / ('eowrecomp.exe' if os.name == 'nt' else 'eowrecomp'))
failures = []


def check(what, ok, detail=''):
    print(('ok: ' if ok else 'FAIL: ') + what + (f' ({detail})' if detail and not ok else ''))
    if not ok:
        failures.append(what)


with tempfile.TemporaryDirectory() as t:
    t = Path(t).resolve()
    home, xdg = t / 'home', t / 'xdg'
    home.mkdir()
    base = {k: v for k, v in os.environ.items()
            if not k.startswith(('LARECOMP_', 'RECOMPLAUNCHER', 'APPIMAGE', 'APPDIR', 'LASRECOMP_'))}
    base.update(HOME=str(home), XDG_DATA_HOME=str(xdg), LARECOMP_DATA_HOME=str(t / 'platform-home'))

    def run(args, env=None, exe=EXE, cwd=None):
        e = dict(base, **(env or {}))
        return subprocess.run([str(exe)] + args, env=e, cwd=cwd or t, capture_output=True, text=True, timeout=120)

    def data_of(args, env=None, exe=EXE):
        """The data folder a run used: its "[paths] data:" line (stderr, or the data folder's log without one)"""
        for log in list(t.rglob('eowrecomp*.log')):  # (earlier runs' logs: only this run's line counts)
            log.unlink()
        r = run(args + ['--list-settings'], env, exe)
        lines = r.stderr.splitlines()
        for log in list(t.rglob('eowrecomp.log')):
            lines += log.read_text(errors='replace').splitlines()
            log.unlink()
        found = [line[len('[paths] data: '):] for line in lines if line.startswith('[paths] data: ')]
        return found[-1] if found else None, r

    def same(folder, path):
        """The app's folder is the expected one (Windows: either slash, any case, as the OS compares paths)"""
        return folder is not None and os.path.normcase(os.path.normpath(folder)) == os.path.normcase(os.path.normpath(str(path)))

    def settings(stdout):
        out = {}
        for line in stdout.splitlines():
            if '=' in line and not line.startswith('#'):
                k, v = line.split('=', 1)
                out[k.strip()] = v.strip()
        return out

    r = run(['--version'])
    check('--version prints the version', r.returncode == 0 and r.stdout.startswith('ReTri '), r.stdout + r.stderr)
    r = run(['--help'])
    check('--help lists the options', r.returncode == 0 and all(o in r.stdout for o in
          ['--data-dir', '--game-files', '--prepare', '--set', '--list-settings', '--no-update-check']))
    # the RecompLauncher profile we ship (tools/recomplauncher.json): JSON, and only options this app knows
    import json
    profile = json.loads((ROOT / 'tools' / 'recomplauncher.json').read_text())
    used = {a for part in ('start', 'prepare') for a in profile[part]['args'] if a.startswith('--')}
    used |= {a for row in profile.get('settings', []) for c in row.get('choices', []) for a in c.get('args', [])
             if a.startswith('--')}
    help_text = run(['--help']).stdout
    check('the RecompLauncher profile uses known options', all(a in help_text for a in used),
          sorted(a for a in used if a not in help_text))
    r = run(['--set'])
    check('an option without its value fails', r.returncode == 2)

    d = t / 'data'
    d.mkdir()
    ini = d / 'larecomp.ini'
    ini.write_text('fullscreen = 0\nvolume = 0.50\nresolution = 2\n')
    before = ini.read_bytes()
    folder, r = data_of(['--data-dir', str(d), '--fullscreen', '--set', 'volume=1.5', '--set', 'bogus=1'])
    s = settings(r.stdout)
    check('--data-dir is the data folder', same(folder, d), f'{folder!r}, not {str(d)!r}')
    check('--fullscreen and --set apply', s.get('fullscreen') == '1' and s.get('volume') == '1.50', s)
    check('the file keeps its own values', ini.read_bytes() == before)
    check('the rest comes from the file', s.get('resolution') == '2x', s)
    s = settings(run(['--list-settings'], {'LARECOMP_DATA_ROOT': str(d), 'LARECOMP_SET': 'volume=0.75; fullscreen = 1'}).stdout)
    check('LARECOMP_DATA_ROOT and LARECOMP_SET', s.get('volume') == '0.75' and s.get('fullscreen') == '1', s)
    s = settings(run(['--data-dir', str(d), '--set', 'volume=0.6', '--set', 'volume=0.7', '--list-settings']).stdout)
    check('the last --set of a key wins', s.get('volume') == '0.70', s)
    rl = {'RECOMPLAUNCHER': '1', 'RECOMPLAUNCHER_MODE': 'bigpicture'}
    s = settings(run(['--data-dir', str(d), '--list-settings'], rl).stdout)
    check('RecompLauncher Big Picture: fullscreen', s.get('fullscreen') == '1', s)
    s = settings(run(['--data-dir', str(d), '--windowed', '--list-settings'], rl).stdout)
    check('... unless --windowed', s.get('fullscreen') == '0', s)
    s = settings(run(['--data-dir', str(d), '--list-settings'], dict(rl, RECOMPLAUNCHER_MODE='desktop')).stdout)
    check('RecompLauncher desktop: the file\'s setting', s.get('fullscreen') == '0', s)

    # RecompLauncher keeps our stderr as its game output: the log is still written (Windows: next to the exe; Linux:
    # the data folder), and every line of it reaches that stream too. (macOS: only the .app writes a log; RecompLauncher
    # has no macOS build.)
    # The Windows log is named after the process that writes it. When Windows has put something in the guest's
    # address range, the app starts itself again (main.c reserve_guest_space) before it opens the log, so the log
    # carries the new process's id, not p.pid: take the log that this run added. The second run forces that restart.
    # (A "-0" log is not this run's: keep_legacy_log's copy of an eowrecomp.log whose session log was deleted, as
    # the first run's is here.)
    if sys.platform != 'darwin':
        for name, extra in (('', {}), (' (started again)', {'LARECOMP_REEXEC_FORCE': '1'})):
            before = set(EXE.parent.glob('eowrecomp-backup-*.log')) if os.name == 'nt' else set()
            p = subprocess.Popen([str(EXE), '--data-dir', str(d), '--list-settings'],
                                 env=dict(base, RECOMPLAUNCHER='1', **extra),
                                 cwd=t, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            out, err = p.communicate(timeout=120)
            added = sorted(set(EXE.parent.glob('eowrecomp-backup-*.log')) - before) if os.name == 'nt' else []
            logs = [l for l in added if not l.name.endswith('-0.log')] if os.name == 'nt' else [d / 'eowrecomp.log']
            text = logs[0].read_text(errors='replace') if len(logs) == 1 and logs[0].exists() else ''
            check('RecompLauncher' + name + ': the log is written', '[paths] data: ' in text, [str(l) for l in logs])
            check('... and the launcher gets the same lines', err == text, err[-300:] + ' / ' + text[-300:])
            for log in added + logs:
                log.unlink(missing_ok=True)

    # --new-data-dir (RecompLauncher's profile): a new player's data goes there; a player with data already keeps it
    normal, new = t / 'platform-home', t / 'new'
    folder, _ = data_of(['--new-data-dir', str(new)])
    check('--new-data-dir: nothing anywhere yet -> the new folder', same(folder, new), f'{folder!r}, not {str(new)!r}')
    shutil.rmtree(new)
    normal.mkdir(exist_ok=True)
    (normal / 'larecomp.ini').write_text('volume = 0.50\n')
    folder, _ = data_of(['--new-data-dir', str(new)])
    check('--new-data-dir: data in the usual folder -> kept there', same(folder, normal) and not (new / 'larecomp.ini').exists(), f'{folder!r}, not {str(normal)!r}')
    new.mkdir(exist_ok=True)
    (new / 'save').mkdir()
    folder, _ = data_of(['--new-data-dir', str(new)])
    check('--new-data-dir: set up there before -> the new folder', same(folder, new), f'{folder!r}, not {str(new)!r}')

    if sys.platform.startswith('linux'):
        # the tarball: <folder>/usr/bin/eowrecomp with <folder>/portable.txt (an unpacked AppImage the same)
        tb = t / 'ReTri'
        (tb / 'usr' / 'bin').mkdir(parents=True)
        exe = tb / 'usr' / 'bin' / 'eowrecomp'
        shutil.copy2(EXE, exe)
        (tb / 'portable.txt').write_text('portable\n')
        nohome = {'LARECOMP_DATA_HOME': ''}  # (the platform's own folder: the rules under test)
        folder, _ = data_of([], nohome, exe=exe)
        check('tarball: its own folder', folder == str(tb), folder)
        folder, _ = data_of([], dict(nohome, APPDIR=str(tb)), exe=exe)
        check('an AppImage a launcher unpacked (APPDIR, no APPIMAGE): its own folder', folder == str(tb), folder)
        folder, _ = data_of([], dict(nohome, APPDIR=str(tb), APPIMAGE=str(t / 'x.AppImage')), exe=exe)
        check('a mounted AppImage never writes into itself', folder != str(tb), folder)
        folder, _ = data_of(['--data-dir', str(d)], exe=exe)
        check('tarball --data-dir', same(folder, d), f'{folder!r}, not {str(d)!r}')
        (tb / 'portable.txt').unlink()
        folder, _ = data_of([], {'LARECOMP_DATA_HOME': ''}, exe=exe)
        check('tarball without portable.txt: XDG_DATA_HOME', folder == str(xdg / 'retri'), folder)
        # the AppImage's portable folder: <file>.AppImage.home next to it ($APPIMAGE names the file)
        ai = t / 'game.AppImage'
        ai.write_bytes(b'')
        (t / 'game.AppImage.home').mkdir()
        folder, _ = data_of([], {'APPIMAGE': str(ai), 'LARECOMP_DATA_HOME': ''})
        check('AppImage with .home', folder == str(t / 'game.AppImage.home' / '.local' / 'share' / 'retri'), folder)
        shutil.rmtree(t / 'game.AppImage.home')
        folder, _ = data_of([], {'APPIMAGE': str(ai), 'LARECOMP_DATA_HOME': ''})
        check('AppImage without .home: XDG_DATA_HOME', folder == str(xdg / 'retri'), folder)

if failures:
    sys.exit(f'{len(failures)} command line check(s) failed')
print('command line: all checks passed')
