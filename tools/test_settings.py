"""Native settings regression checks; no game files or player settings are used."""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as directory:
    directory = Path(directory)
    exe = directory / ('settings-test.exe' if os.name == 'nt' else 'settings-test')
    subprocess.run(shlex.split(os.environ.get('CC', 'clang')) +
                   ['-std=gnu11', '-Iruntime', 'runtime/settings.c', 'runtime/cosmetic_colour.c', 'tools/test_settings.c', '-o', str(exe), '-lm'] +
                   (['-framework', 'CoreFoundation'] if sys.platform == 'darwin' else []),
                   cwd=ROOT, check=True)
    cases = [(setting, {}, code) for setting, code in
             [('zh-CN', 'zh-Hans'), ('zh-TW', 'zh-Hant'), ('zh-Hans', 'zh-Hans'),
              ('zh-Hant', 'zh-Hant'), ('en-US', 'en-US'), ('ja', 'ja'),
              ('pt-BR', 'pt-BR'), ('es-419', 'es-419'), ('fr-CA', 'fr-CA'), ('es', 'es'), ('fr', 'fr')]]
    # "unknown" (and auto) is the host's language: en-US where the system's is English, whatever it is otherwise
    host = subprocess.run([str(exe), 'lang-host'], env=dict(os.environ, LC_ALL='', LC_MESSAGES='', LANG='C'),
                          check=True, capture_output=True, text=True).stdout.strip()
    cases += [('unknown', {}, host), ('auto', {}, host)]
    if sys.platform.startswith('linux'):
        for locale in ['zh_CN.UTF-8', 'zh_SG.UTF-8', 'zh-Hans', 'zh-Hans-HK', 'zh_Hans_CN', 'zh']:
            cases.append(('auto', {'LC_ALL': locale}, 'zh-Hans'))
        for locale in ['zh_TW.UTF-8', 'zh_HK.UTF-8', 'zh_MO.UTF-8', 'zh-HK', 'zh-MO',
                       'zh-Hant', 'zh-Hant-TW', 'zh_Hant_CN', 'zh_hant', 'zh_hk.UTF-8']:
            cases.append(('auto', {'LC_ALL': locale}, 'zh-Hant'))
        cases += [('auto', {'LC_MESSAGES': 'zh_HK.UTF-8', 'LANG': 'zh_CN.UTF-8'}, 'zh-Hant'),
                  ('auto', {'LANG': 'zh_MO.UTF-8'}, 'zh-Hant'),
                  ('auto', {'LC_ALL': 'zh_CN.UTF-8', 'LC_MESSAGES': 'zh_HK.UTF-8'}, 'zh-Hans'),
                  ('auto', {'LC_ALL': 'ja_JP.UTF-8'}, 'ja'), ('auto', {'LC_ALL': 'C'}, 'en-US'),
                  ('auto', {'LC_ALL': 'pt_BR.UTF-8'}, 'pt-BR'),
                  ('auto', {'LC_ALL': 'es_ES.UTF-8'}, 'es'), ('auto', {'LC_ALL': 'es'}, 'es'),
                  ('auto', {'LC_ALL': 'es_MX.UTF-8'}, 'es-419'), ('auto', {'LC_ALL': 'es-419'}, 'es-419'),
                  ('auto', {'LC_ALL': 'fr_CA.UTF-8'}, 'fr-CA'), ('auto', {'LC_ALL': 'fr_FR.UTF-8'}, 'fr')]
    count = 0
    for newline in ['\n', '\r\n']:
        for setting, locale, code in cases:
            for seed in ['Regression seed', '']:
                ini = directory / 'test.ini'
                lines = [f'language = {setting}', 'aspect = original', 'upscaler = bilinear',
                         'prompts = xbox', 'volume = 1.25', 'volume =', 'language =', f'rando_seed = {seed}']
                ini.write_bytes((newline.join(lines) + newline).encode())
                env = dict(os.environ, LARECOMP_SETTINGS=str(ini), LC_ALL='', LC_MESSAGES='', LANG='C')
                env.update(locale)
                subprocess.run([str(exe), code, seed], env=env, check=True, capture_output=True)
                saved = ini.read_text()
                expected = 'auto' if setting in ['auto', 'unknown'] else code
                assert f'language = {expected}\n' in saved
                assert f'rando_seed = {seed}\n' in saved
                count += 1
    # the upscaler's default follows the GPU until the player picks one (settings_resolve_defaults)
    for lines, mode in [(['upscaler = auto'], 'upscaler-auto'), (['volume = 1'], 'upscaler-auto'),
                        (['upscaler = fsr1'], 'upscaler-chosen'), (['upscaler = metalfx'], 'upscaler-chosen')]:
        ini = directory / 'test.ini'
        ini.write_text('\n'.join(lines) + '\n')
        subprocess.run([str(exe), mode], env=dict(os.environ, LARECOMP_SETTINGS=str(ini)), check=True, capture_output=True)
        if mode == 'upscaler-auto':
            assert 'upscaler = auto\n' in ini.read_text()
        count += 1
    # Every upscaler word loads as its mode and saves as the word it was written with (upscaler.h has the contract's
    # names; the other OS's word means this OS's sharp one here, and stays as it was written)
    for word in ['native', 'bilinear', 'metalfx', 'fsr1', 'fsr-temporal', 'dlss', 'dlaa']:
        ini = directory / 'test.ini'
        ini.write_text(f'upscaler = {word}\n')
        subprocess.run([str(exe), 'upscaler-word', word], env=dict(os.environ, LARECOMP_SETTINGS=str(ini)),
                       check=True, capture_output=True)
        assert f'upscaler = {word}\n' in ini.read_text(), (word, ini.read_text())
        count += 1
    # an unknown word is auto, as no line would be (and saves as auto)
    for lines in [[], ['upscaler = dlss3'], ['upscaler = auto']]:
        ini = directory / 'test.ini'
        ini.write_text('\n'.join(lines) + '\n')
        subprocess.run([str(exe), 'upscaler-unknown'], env=dict(os.environ, LARECOMP_SETTINGS=str(ini)),
                       check=True, capture_output=True)
        assert 'upscaler = auto\n' in ini.read_text(), (lines, ini.read_text())
        count += 1
    # auto is never a temporal mode: those need an SDK's runtime the default cannot assume
    for lines in [[], ['upscaler = auto'], ['volume = 1']]:
        ini = directory / 'test.ini'
        ini.write_text('\n'.join(lines) + '\n')
        env = dict(os.environ, LARECOMP_SETTINGS=str(ini))
        env.pop('LARECOMP_INTEGRATED', None)
        subprocess.run([str(exe), 'defaults-not-temporal'], env=env, check=True, capture_output=True)
        assert 'upscaler = auto\n' in ini.read_text(), (lines, ini.read_text())
        count += 1
    # LARECOMP_UPSCALER: this run's mode over the file's (tools/shot.sh forces one); the file keeps its own value,
    # and an unknown word is ignored
    for saved, forced, mode in [('bilinear', 'dlss', 'upscaler-env'), ('auto', 'fsr-temporal', 'upscaler-env'),
                                ('fsr1', 'auto', 'upscaler-env-auto'), ('fsr1', 'dlss3', None)]:
        ini = directory / 'test.ini'
        ini.write_text(f'upscaler = {saved}\n')
        env = dict(os.environ, LARECOMP_SETTINGS=str(ini), LARECOMP_UPSCALER=forced)
        if mode is None:  # (not a word: the saved value stays, as if the variable weren't there)
            subprocess.run([str(exe), 'upscaler-chosen' if saved != 'auto' else 'upscaler-auto'], env=env,
                           check=True, capture_output=True)
        else:
            subprocess.run([str(exe), mode], env=env, check=True, capture_output=True)
        assert f'upscaler = {saved}\n' in ini.read_text(), (saved, forced, ini.read_text())
        count += 1
    # the renderer's decision reaches the menu through settings_set_upscaler_status (and starts empty)
    subprocess.run([str(exe), 'upscaler-status'], env=dict(os.environ, LARECOMP_SETTINGS=str(directory / 'test.ini')),
                   check=True, capture_output=True)
    count += 1
    # a mode picked in the menu ends LARECOMP_UPSCALER, and is the one saved from then on
    ini = directory / 'test.ini'
    ini.write_text('upscaler = fsr1\n')
    subprocess.run([str(exe), 'upscaler-choose'], env=dict(os.environ, LARECOMP_SETTINGS=str(ini),
                                                          LARECOMP_UPSCALER='dlss'), check=True, capture_output=True)
    assert 'upscaler = bilinear\n' in ini.read_text(), ini.read_text()
    count += 1
    # likewise the resolution: Match display until the player picks one (also on integrated GPUs); a saved one is kept
    # (an older file's 1x is the 1920x1080 tier now: the row lists concrete sizes, so it saves as that)
    for lines, mode, saved in [(['resolution = auto'], 'res-auto', 'auto'), (['volume = 1'], 'res-auto', 'auto'),
                               (['resolution = match'], 'res-chosen', 'match'), (['resolution = 1x'], 'res-chosen', '1080p'),
                               (['resolution = 2x'], 'res-chosen', '2160p'), (['resolution = 75%'], 'res-chosen', '75%'),
                               (['resolution = 1440p'], 'res-chosen', '1440p'), (['resolution = dynamic'], 'res-chosen', 'match')]:
        ini = directory / 'test.ini'
        ini.write_text('\n'.join(lines) + '\n')
        env = dict(os.environ, LARECOMP_SETTINGS=str(ini))
        env.pop('LARECOMP_INTEGRATED', None)
        subprocess.run([str(exe), mode], env=env, check=True, capture_output=True)
        assert f'resolution = {saved}\n' in ini.read_text(), (lines, ini.read_text())
        # (Dynamic was a resolution in older files: it's its own toggle now, over Match display)
        assert f'dynamic_resolution = {int(lines == ["resolution = dynamic"])}\n' in ini.read_text(), (lines, ini.read_text())
        count += 1
    # Shadows (issue #602): Default unless the file says 0.5x, 2x, 3x, 4x or off ("high" from earlier test builds is 2x)
    for lines, saved in [([], 'default'), (['shadows = default'], 'default'), (['shadows = 2x'], '2x'), (['shadows = 3x'], '3x'),
                         (['shadows = 4x'], '4x'), (['shadows = off'], 'off'), (['shadows = 0.5x'], '0.5x'), (['shadows = high'], '2x'), (['shadows = ultra'], 'default')]:
        ini = directory / 'test.ini'
        ini.write_text('\n'.join(['resolution = 1x'] + lines) + '\n')
        subprocess.run([str(exe), 'res-chosen'], env=dict(os.environ, LARECOMP_SETTINGS=str(ini)), check=True, capture_output=True)
        assert f'shadows = {saved}\n' in ini.read_text(), (lines, ini.read_text())
        count += 1
    # Power-up music stays vanilla in old files; either explicit choice survives a roundtrip.
    for lines, value in [([], 1), (['powerup_music = 0'], 0), (['powerup_music = 1'], 1)]:
        ini = directory / 'test.ini'
        ini.write_text('\n'.join(lines) + '\n')
        subprocess.run([str(exe), 'res-auto'], env=dict(os.environ, LARECOMP_SETTINGS=str(ini)),
                       check=True, capture_output=True)
        assert f'powerup_music = {value}\n' in ini.read_text()
        count += 1
    # Text speed (#681): Normal in old files and for an unknown value; Fast and Instant survive a roundtrip.
    for lines, value in [([], 'normal'), (['text_speed = fast'], 'fast'), (['text_speed = instant'], 'instant'),
                         (['text_speed = normal'], 'normal'), (['text_speed = turbo'], 'normal')]:
        ini = directory / 'test.ini'
        ini.write_text('\n'.join(lines) + '\n')
        subprocess.run([str(exe), 'res-auto'], env=dict(os.environ, LARECOMP_SETTINGS=str(ini)),
                       check=True, capture_output=True)
        assert f'text_speed = {value}\n' in ini.read_text(), (lines, ini.read_text())
        count += 1
    # Cosmetics colour rows (shared palette): older names map onto it, Custom is a hex value, unknown -> Default
    ini = directory / 'test.ini'
    # (grass and walls have no Black: an older Black there loads as Gray; other rows keep it)
    ini.write_text('tunic = Yellow\nhearts = Pink\nhair = #12ab34\nshield = Sparkly\nskin = Random\ngrass = Black\n'
                   'walls = Black\nsand = Black\n')
    subprocess.run([str(exe), 'colours'], env=dict(os.environ, LARECOMP_SETTINGS=str(ini)), check=True, capture_output=True)
    saved = ini.read_text()
    for line in ['tunic = Gold', 'hearts = Pink', 'hair = #12AB34', 'shield = Default', 'skin = Random', 'grass = Gray',
                 'walls = Gray', 'sand = Black']:
        assert line + '\n' in saved, (line, saved)
    count += 1
    # a file with the keys of LA's randomizer (removed): it loads, the other settings stay, those keys are dropped
    old = ['inv_keys = 1', 'tracker = 1', 'tracker_filters = 5', 'chaos_letters = map', 'cosmetics_seed = rando/X',
           'rando_options = 50000-00004-20000-40G20-04000-0G11R', 'rando_preset = Mine|50000|11']
    ini = directory / 'test.ini'
    ini.write_text('\n'.join(['aspect = original', *old, 'rando_seed = X']) + '\n')
    subprocess.run([str(exe), 'old-keys'], env=dict(os.environ, LARECOMP_SETTINGS=str(ini)), check=True, capture_output=True)
    saved = ini.read_text()
    assert 'aspect = original\n' in saved and 'rando_seed = X\n' in saved, saved
    for line in old:
        assert line.split(' = ')[0] + ' =' not in saved, (line, saved)
    count += 1
    # --set / LARECOMP_SET: this run only. The file keeps its lines for those keys (a key it didn't have stays out),
    # unless the setting was changed in the menu during the run; other settings save as usual
    for change, volume in [([], '0.50'), (['change'], '0.25')]:
        ini = directory / 'test.ini'
        ini.write_text('fullscreen = 0\nvolume = 0.50\nreverb = 1\n')
        env = dict(os.environ, LARECOMP_SETTINGS=str(ini), LARECOMP_SET='volume=1.5;fullscreen=1;language=de')
        subprocess.run([str(exe), 'run-settings'] + change, env=env, check=True, capture_output=True)
        saved = ini.read_text()
        for line in ['fullscreen = 0', f'volume = {volume}', 'reverb = 0']:
            assert line + '\n' in saved, (line, saved)
        assert 'language' not in saved and not (directory / 'test.ini.render').exists(), saved
        count += 1
    # Echoes of Wisdom's Windows video row (Video tab, Experimental): the DLSS toggle. Off in a file that doesn't have
    # it, and anything else - text after the number, a sign, a fraction - is off: the file is hand-edited, so the parser
    # reads the whole value, not atoi's prefix ("1abc" was 1, "-1" was -1).
    ini = directory / 'test.ini'
    ini.write_text('volume = 1\n')
    subprocess.run([str(exe), 'eow-defaults'], env=dict(os.environ, LARECOMP_SETTINGS=str(ini)),
                   check=True, capture_output=True)
    saved = ini.read_text()
    assert 'dlss_experimental = 0\n' in saved, saved
    count += 1
    for value, on in [('1', 1), ('0', 0), ('1abc', 0), ('-1', 0), ('2', 0), ('on', 0), ('true', 0), ('01', 1), (' 1 ', 1)]:
        ini = directory / 'test.ini'
        ini.write_text(f'dlss_experimental = {value}\n')
        subprocess.run([str(exe), 'dlss', value], env=dict(os.environ, LARECOMP_SETTINGS=str(ini)),
                       check=True, capture_output=True)
        assert f'dlss_experimental = {on}\n' in ini.read_text(), (value, ini.read_text())
        count += 1
    # a hand-edited file with spaces around the number
    ini = directory / 'test.ini'
    ini.write_text('dlss_experimental =  1 \n')
    subprocess.run([str(exe), 'dlss', '1'], env=dict(os.environ, LARECOMP_SETTINGS=str(ini)),
                   check=True, capture_output=True)
    saved = ini.read_text()
    assert 'dlss_experimental = 1\n' in saved, saved
    count += 1
    print(f'{count} parser, locale, upscaler / resolution default and roundtrip cases passed (LF/CRLF, empty/nonempty seeds)')
