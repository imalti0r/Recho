"""Desktop installer/launcher destination rules (tools/desktop/Engine.cs, ValidateDestination): what may be chosen
as the install folder, and what is refused and why.

Drives the real installer CLI - `Recho-Setup.exe --install --source ... --dest ... --shortcut 0` - with
RECHO_TEST_ROOT pointing at a scratch folder, so the data folder and the shortcuts stay there and nothing real is
written. A destination that must be accepted is proven by the install starting: its first `progress` line is
printed before the first byte is written, so the process is killed there and nothing is installed (a real install
unpacks several GB and builds the game code). A destination that must be refused exits on its own with an
`error <sentence>` line, which is what the case then reads.

    python tools/test_desktop_checks.py

Standard library only. The program is RECHO_SETUP_EXE, or build/delivery/Recho-Setup.exe, or a plain
`dotnet publish` build under tools/desktop/bin (a payload-less build is enough: the install is stopped before it
needs the payload). The two package cases need the player's own base NSP and 1.1.0 update NSP - RECHO_TEST_GAME (a
file, or a folder holding both) or build/nsp beside the checkout - plus prod.keys (RECHO_TEST_KEYS, or beside the
packages). Without them those two cases are skipped and the rest still runs; without the program the whole test
prints `skip: ...` and exits 0.

The source tree the other cases use is synthetic: Validate() reads only the NSO0 header of extracted/exefs/main and
the text of build/eowgame.dll.id, so a few bytes stand in for the game's own files. The installed-launcher case
hard-links a real extracted tree when one is on this machine (RECHO_TEST_TREE, or one beside the checkout) and
falls back to the same synthetic tree. No game file is copied, and the game is never started.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parent.parent

# The 1.1.0 program's build ID and the ID of the game code built from it (Engine.BuildId / Engine.GameLibId).
BUILD_ID = '9F221E1AFA65BA54'
LIB_ID = '9ba8800a504f6faf-9F221E1AFA65BA54'

# The sentence the old containment rule produced for every source: a game package and the install's own
# <install>/game are not source trees, so no case about them may see it.
OLD_REFUSAL = '不能包含源码目录'

# Refusals that name the machine rather than the rules: such a case is skipped, not failed.
ENVIRONMENT = ('磁盘空间不足', '有一个链接（符号链接或联接点）')

# A `dotnet build` has no embedded payload (package.ps1 adds it): the upgrade cases need the app inside the program.
NO_PAYLOAD = '内嵌的程序里没有游戏程序'


# ---------------------------------------------------------------- finding things

def setup_exe():
    """The installer/launcher program to drive, or None when this machine has no build of it."""
    candidates = []
    given = os.environ.get('RECHO_SETUP_EXE')
    if given:
        candidates.append(Path(given))
    candidates.append(ROOT / 'build' / 'delivery' / 'Recho-Setup.exe')
    # A plain `dotnet publish` of tools/desktop/Recho.csproj: the same program, without the embedded payload.
    candidates += sorted((ROOT / 'tools' / 'desktop' / 'bin').glob('**/Recho.exe'))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def sample_game():
    """(base package, update package, prod.keys) of the player's own game files, or (None, None, None).

    The base package is the largest file: the game is several GB, the 1.1.0 update a few hundred MB.
    """
    folders = []
    given = os.environ.get('RECHO_TEST_GAME')
    if given:
        path = Path(given)
        folders.append(path if path.is_dir() else path.parent)
    for anchor in (ROOT, ROOT.parent):
        folders += [anchor / 'build' / 'nsp', anchor / 'nsp', anchor]
    packages = []
    for folder in folders:
        try:
            if not folder.is_dir():
                continue
            found = sorted((f for f in folder.iterdir()
                            if f.is_file() and f.suffix.lower() in ('.nsp', '.nsz', '.xci', '.xcz')),
                           key=lambda f: f.stat().st_size, reverse=True)
        except OSError:
            continue
        if len(found) >= 2:
            packages = found
            break
    if len(packages) < 2:
        return None, None, None
    base, update = packages[0], packages[1]
    keys = None
    if os.environ.get('RECHO_TEST_KEYS'):
        keys = Path(os.environ['RECHO_TEST_KEYS'])
    else:
        for folder in (base.parent, base.parent.parent):
            candidate = folder / 'prod.keys'
            if candidate.is_file():
                keys = candidate
                break
    if keys is None or not keys.is_file():
        return None, None, None
    return base, update, keys


def same_volume(a, b):
    """True when two paths are on one file system, so a hard link between them is possible."""
    try:
        return os.stat(str(a)).st_dev == os.stat(str(b)).st_dev
    except OSError:
        return False


# ---------------------------------------------------------------- scratch

class Scratch:
    """Every folder this test made, removed at the end (a killed install may hold a file for a moment)."""

    def __init__(self):
        self.folders = []

    def make(self, parent=None, prefix='recho-checks-'):
        folder = Path(tempfile.mkdtemp(prefix=prefix, dir=str(parent) if parent else None))
        self.folders.append(folder)
        return folder

    def close(self):
        for folder in reversed(self.folders):
            for _ in range(10):
                shutil.rmtree(folder, ignore_errors=True)
                if not folder.exists():
                    break
                time.sleep(0.2)


def source_tree(base):
    """A source tree Validate() accepts: the NSO0 header, the built game code's ID, and an extracted/romfs."""
    main = base / 'extracted' / 'exefs' / 'main'
    main.parent.mkdir(parents=True, exist_ok=True)
    header = bytearray(0x60)
    header[0:4] = b'NSO0'
    header[0x40:0x48] = bytes.fromhex(BUILD_ID)
    main.write_bytes(bytes(header))
    (base / 'extracted' / 'romfs').mkdir(parents=True, exist_ok=True)
    (base / 'build').mkdir(parents=True, exist_ok=True)
    (base / 'build' / 'eowgame.dll').write_bytes(b'MZ')
    (base / 'build' / 'eowgame.dll.id').write_text(LIB_ID, encoding='utf-8')
    return base


def link_tree(tree, game):
    """The parts of a source tree Validate() looks at: hard links for the files, folders for the folders."""
    for relative in ('extracted/exefs/main', 'extracted/romfs', 'build/eowgame.dll', 'build/eowgame.dll.id'):
        source = tree / relative
        if not source.exists():
            continue
        target = game / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            # Validate() only requires the folder to exist; a hard link cannot stand in for a directory.
            target.mkdir(parents=True, exist_ok=True)
            continue
        try:
            os.link(str(source), str(target))
        except OSError:
            shutil.copy2(str(source), str(target))
    return game


def installed_layout(base, tree=None):
    """A folder that looks like an install the launcher lives in: the marker, and the game it unpacked into game/.

    <tree> is a real source tree whose extracted program and built game code are hard-linked into game/ (nothing is
    copied); without one, a stand-in with the same shape is written instead.
    """
    base.mkdir(parents=True, exist_ok=True)
    game = base / 'game'
    if tree is not None:
        link_tree(tree, game)
    else:
        source_tree(game)
    (base / 'recho-install.json').write_text(json.dumps({
        'app': 'Recho',
        'version': 'test',
        'source': str(game),
        'payload': [],
        'extracted': True,
        'package': '',
    }), encoding='utf-8')
    return base


def real_tree():
    """A real extracted tree (the player's own game files) beside the checkout, or None."""
    candidates = []
    if os.environ.get('RECHO_TEST_TREE'):
        candidates.append(Path(os.environ['RECHO_TEST_TREE']))
    for anchor in (ROOT, ROOT.parent):
        candidates += [anchor, anchor / 'Recho', anchor.parent / 'Recho']
    for candidate in candidates:
        try:
            if (candidate / 'extracted' / 'exefs' / 'main').is_file() and \
                    (candidate / 'build' / 'eowgame.dll').is_file():
                return candidate
        except OSError:
            continue
    return None


# ---------------------------------------------------------------- running the installer

def run_install(exe, source, dest, root, extra=(), timeout=240):
    """Runs the installer CLI once: ('allowed', ...) when validation passed, ('refused', ...) when it said no.

    A source of None runs the upgrade form (`--install --dest ...`, no --source): an earlier install in the
    destination is reused, which is what the upgrade cases are about.
    """
    root.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env['RECHO_TEST_ROOT'] = str(root)
    # The refusals below are read in the source language (the front end follows the system's language otherwise):
    # --lang pins it, so the words the cases look for are the same on every machine.
    args = [str(exe), '--install', '--dest', str(dest), '--shortcut', '0', '--lang', 'zh-Hans']
    if source is not None:
        args += ['--source', str(source)]
    args += [str(value) for value in extra]

    lines = []
    state = {'allowed': False, 'timeout': False}
    process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=str(root), env=env,
                               text=True, encoding='utf-8', errors='replace')

    def stop():
        state['timeout'] = True
        try:
            process.kill()
        except OSError:
            pass

    timer = threading.Timer(timeout, stop)
    timer.start()
    try:
        while True:
            line = process.stdout.readline()
            if not line:
                break
            line = line.rstrip('\r\n')
            if not line:
                continue
            lines.append(line)
            if line.startswith('progress '):
                # Nothing has been written yet: the accepted destination is proven, the install is not run.
                state['allowed'] = True
                process.kill()
                break
        try:
            process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=30)
    finally:
        timer.cancel()
        try:
            process.stdout.close()
        except OSError:
            pass

    error = next((line[6:].strip() for line in lines if line.startswith('error ')), '')
    if state['allowed'] or process.returncode == 0:
        return 'allowed', error, lines
    if state['timeout']:
        return 'timeout', error, lines
    return 'refused', error, lines


# ---------------------------------------------------------------- the cases

def main():
    exe = setup_exe()
    if exe is None:
        print('skip: no Recho-Setup.exe (set RECHO_SETUP_EXE, or build it with tools/desktop/package.ps1)')
        return 0

    print('installer: ' + str(exe))
    scratch = Scratch()
    passed, failed, skipped = [], [], []

    def report(name, status, detail=''):
        if status == 'SKIP':
            print('skip: ' + name + (': ' + detail if detail else ''))
        else:
            print(status + ' ' + name + (': ' + detail if detail else ''))
        {'PASS': passed, 'FAIL': failed, 'SKIP': skipped}[status].append(name)

    def accepted(name, source, dest, extra=()):
        """A destination that must not be refused: the install has to begin."""
        verdict, error, lines = run_install(exe, source, dest, scratch.make(), extra)
        text = '\n'.join(lines)
        if verdict == 'allowed':
            if OLD_REFUSAL in text:
                report(name, 'FAIL', 'accepted, but said ' + OLD_REFUSAL)
            else:
                report(name, 'PASS', 'accepted (the install began, and was stopped there)')
            return
        if verdict == 'timeout':
            report(name, 'FAIL', 'the installer did not answer in time')
        elif NO_PAYLOAD in error:
            # A plain `dotnet build` has no payload: an upgrade needs the app inside it to build the game code.
            report(name, 'SKIP', 'this program has no embedded payload: ' + error)
        elif any(word in error for word in ENVIRONMENT):
            report(name, 'SKIP', 'this machine: ' + error)
        else:
            report(name, 'FAIL', 'refused: ' + (error or '(no message)'))

    def refused(name, source, dest, words=(), any_of=(), extra=()):
        """A destination that must be refused, with a short Chinese sentence naming the rule."""
        verdict, error, _ = run_install(exe, source, dest, scratch.make(), extra)
        if verdict == 'allowed':
            report(name, 'FAIL', 'accepted, but this destination must be refused')
            return
        if verdict == 'timeout':
            report(name, 'FAIL', 'the installer did not answer in time')
            return
        if not error:
            report(name, 'FAIL', 'refused without a message')
            return
        missing = [word for word in words if word not in error]
        if missing:
            report(name, 'FAIL', 'refused, but the message does not say ' + ' / '.join(missing) + ': ' + error)
            return
        if any_of and not any(word in error for word in any_of):
            report(name, 'FAIL', 'refused, but the message does not say ' + ' / '.join(any_of) + ': ' + error)
            return
        report(name, 'PASS', error)

    try:
        # (a), (b): a game package is one file the install only reads, so the folder holding it and the folder above
        # it are the player's own. They are hard links in a scratch folder on the packages' own disk, so an accepted
        # destination never points at the player's real game folder and nothing is ever unpacked there.
        base, update, keys = sample_game()
        if base is None:
            report('(a) package: dest = the NSP\'s own folder', 'SKIP',
                   'no sample game package (set RECHO_TEST_GAME and RECHO_TEST_KEYS)')
            report('(b) package: dest = the folder above it', 'SKIP', 'no sample game package')
        else:
            # A hard link needs one file system: the system temp folder, then the package's own disk (a scratch folder
            # at its root, never inside the player's folders), then - last - a folder beside the packages.
            beside = None
            for parent in (None, Path(base.anchor), base.parent):
                try:
                    candidate = scratch.make(parent)
                except OSError:
                    continue
                if same_volume(candidate, base):
                    beside = candidate
                    break
            if beside is None:
                report('(a) package: dest = the NSP\'s own folder', 'SKIP',
                       'no scratch folder on the packages\' disk (they are hard-linked there)')
                report('(b) package: dest = the folder above it', 'SKIP', 'no scratch folder on the packages\' disk')
            else:
                folder = beside / 'nsp'
                folder.mkdir(parents=True, exist_ok=True)
                # Another file in the way: the folder holding the package is still installable (the install only
                # writes app/ and game/ beside it), which is the rule these two cases are about.
                (folder / 'notes.txt').write_text('the player\'s own notes', encoding='utf-8')
                try:
                    os.link(str(base), str(folder / base.name))
                    os.link(str(update), str(folder / update.name))
                except OSError as error:
                    report('(a) package: dest = the NSP\'s own folder', 'SKIP',
                           'cannot hard-link the packages: ' + str(error))
                    report('(b) package: dest = the folder above it', 'SKIP',
                           'cannot hard-link the packages: ' + str(error))
                else:
                    extra = ('--update', folder / update.name, '--keys', keys)
                    accepted('(a) package: dest = the NSP\'s own folder', folder / base.name, folder, extra)
                    accepted('(b) package: dest = the folder above it', folder / base.name, beside, extra)

        # (c): the installed launcher reads its own <install>/game, which sits inside the destination <install>. The
        # game files are hard links to the player's real extracted tree when one is on this machine (nothing is
        # copied, nothing is installed); a stand-in with the same shape is used otherwise.
        tree_files = real_tree()
        parent = None
        if tree_files is not None:
            for candidate in (None, Path(tree_files.anchor)):
                try:
                    probe = scratch.make(candidate)
                except OSError:
                    continue
                if same_volume(probe, tree_files):
                    parent = probe
                    break
            if parent is None:
                tree_files = None
        home = parent or scratch.make()
        installed = installed_layout(home / 'installed', tree_files)
        print('note: case (c) game files: ' + ('hard links to ' + str(tree_files) if tree_files is not None
                                               else 'a stand-in tree (no real extracted tree found)'))
        accepted('(c) installed launcher: source <install>\\game, dest <install>', installed / 'game', installed)

        # (d)-(g): a source tree is the player's own and is refused on both sides; the other rules are unchanged.
        # The wording is read loosely: any sentence naming the containment rule is enough (the point is that a source
        # tree's parent and inside are refused, with a reason and a usable folder, not silently accepted).
        tree = source_tree(scratch.make() / 'source')
        refused('(d) source tree: dest = its parent', tree, tree.parent,
                any_of=('源码目录', '上一级', '游戏目录'))
        refused('(e) source tree: dest inside it', tree, tree / 'install', any_of=('源码目录', '游戏目录'))
        refused('(f) dest = the disk root', tree, Path(tree.anchor), words=('磁盘根目录',))
        unrelated = scratch.make() / 'unrelated'
        unrelated.mkdir(parents=True, exist_ok=True)
        (unrelated / 'holiday.jpg').write_bytes(b'not ours')
        refused('(g) dest = a non-empty unrelated folder', tree, unrelated, words=('已经有其他文件',))

        # (h)-(j): an upgrade. A destination holding an earlier install keeps its game files and only builds the game
        # code again, so no source is chosen at all; a folder that looks installed but has no usable game files, and a
        # plain folder, are both refused with a sentence saying to choose the game files.
        upgrade_home = parent or scratch.make()
        earlier = installed_layout(upgrade_home / 'upgrade', tree_files)
        accepted('(h) upgrade: dest = an earlier install, no source', None, earlier)

        broken = upgrade_home / 'broken'
        (broken / 'game').mkdir(parents=True, exist_ok=True)
        (broken / 'recho-install.json').write_text(json.dumps({'app': 'Recho', 'version': 'test'}), encoding='utf-8')
        refused('(i) upgrade: the earlier install has no game files', None, broken,
                any_of=('游戏文件不完整', '没有已安装的 Recho'))

        refused('(j) upgrade: a plain folder is not an install', None, scratch.make() / 'plain',
                words=('没有已安装的 Recho',))
    finally:
        scratch.close()

    print()
    if failed:
        print(str(len(failed)) + ' of ' + str(len(passed) + len(failed) + len(skipped)) + ' checks failed')
        return 1
    if passed:
        print('all ' + str(len(passed)) + ' destination checks passed' +
              (' (' + str(len(skipped)) + ' skipped)' if skipped else ''))
        return 0
    print('skip: none of the destination checks could run here')
    return 0


if __name__ == '__main__':
    sys.exit(main())
