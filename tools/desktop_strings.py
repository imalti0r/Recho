"""The desktop front end's text (tools/desktop): the Simplified Chinese keys the installer and launcher ask for, and
what each table (tools/desktop/lang/<code>.json, embedded in the program) still lacks.

    tools/desktop_strings.py check                 what each table lacks, has that nothing uses, or gets wrong
    tools/desktop_strings.py missing <code> [out]  the keys a table lacks, as JSON {"Chinese": ""} (to fill in)
    tools/desktop_strings.py merge <code> <json>   adds {"Chinese": "translation"} to the table (kept in key order)
    tools/desktop_strings.py keys                  every key, with where it comes from

What counts as text: `Strings.T("...")` and `Strings.F("...", ...)` literals in tools/desktop/*.cs, and
`{local:T '...'}` in tools/desktop/MainWindow.xaml. A key with no translation shows in Chinese (Strings.cs).
"""
import collections
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DESKTOP = os.path.join(ROOT, 'tools', 'desktop')
LANG_DIR = os.path.join(DESKTOP, 'lang')
SOURCE = 'zh-Hans'
CODES = ['zh-Hans', 'zh-Hant', 'en', 'ja', 'ko', 'es', 'fr', 'de', 'pt-BR', 'ru']

CALL = re.compile(r'Strings\.(?:T|F)\(\s*"((?:[^"\\\n]|\\.)*)"')
XAML = re.compile(r"\{local:T '((?:[^'\\]|\\.)*)'\}")


def unescape(text):
    out, i = [], 0
    while i < len(text):
        c = text[i]
        if c == '\\' and i + 1 < len(text):
            n = text[i + 1]
            out.append({'n': '\n', 't': '\t', 'r': '\r', '0': '\0'}.get(n, n))
            i += 2
            continue
        out.append(c)
        i += 1
    return ''.join(out)


def strip_comments(src):
    """The source without its // and /* */ comments (a string literal is kept whole, so a // inside one survives)."""
    out, i, n = [], 0, len(src)
    while i < n:
        if src.startswith('//', i):
            j = src.find('\n', i)
            i = n if j < 0 else j
        elif src.startswith('/*', i):
            j = src.find('*/', i + 2)
            i = n if j < 0 else j + 2
        elif src[i] == '"':
            j = i + 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == '\\' else 1
            out.append(src[i:j + 1])
            i = j + 1
        else:
            out.append(src[i])
            i += 1
    return ''.join(out)


def keys():
    """Every key the front end asks for, in file order: {key: [where, ...]}."""
    found = collections.OrderedDict()
    for name in sorted(os.listdir(DESKTOP)):
        path = os.path.join(DESKTOP, name)
        if name.endswith('.cs') and os.path.isfile(path):
            src = strip_comments(open(path, encoding='utf-8-sig').read())
            for m in CALL.finditer(src):
                found.setdefault(unescape(m.group(1)), []).append('%s:%d' % (name, src.count('\n', 0, m.start()) + 1))
        elif name.endswith('.xaml') and os.path.isfile(path):
            src = open(path, encoding='utf-8-sig').read()
            for m in XAML.finditer(src):
                found.setdefault(m.group(1).replace("\\'", "'"), []).append(
                    '%s:%d' % (name, src.count('\n', 0, m.start()) + 1))
    return found


def placeholders(text):
    return sorted(re.findall(r'\{(\d+)\}', text.replace('{{', '').replace('}}', '')))


def table(code):
    path = os.path.join(LANG_DIR, code + '.json')
    if not os.path.isfile(path):
        return {}
    with open(path, encoding='utf-8') as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise SystemExit('%s: not a JSON object' % path)
    return {k: v for k, v in data.items() if isinstance(v, str) and v}


def write_table(code, data, order):
    path = os.path.join(LANG_DIR, code + '.json')
    os.makedirs(LANG_DIR, exist_ok=True)
    ordered = collections.OrderedDict()
    for key in order:
        if key in data:
            ordered[key] = data[key]
    for key in data:
        if key not in ordered:
            ordered[key] = data[key]
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(ordered, f, ensure_ascii=False, indent=2)
        f.write('\n')


def check():
    wanted = keys()
    print('%d texts' % len(wanted))
    bad = 0
    for code in CODES:
        if code == SOURCE:
            continue
        data = table(code)
        missing = [k for k in wanted if k not in data]
        unused = [k for k in data if k not in wanted]
        wrong = [k for k in wanted if k in data and placeholders(k) != placeholders(data[k])]
        bad += len(missing) + len(wrong)
        print('%-8s %4d translated, %4d missing, %4d unused, %d with other placeholders than the Chinese'
              % (code, len(wanted) - len(missing), len(missing), len(unused), len(wrong)))
        for key in wrong:
            print('         %r: %s -> %s' % (key, placeholders(key), placeholders(data[key])))
    return 1 if bad else 0


def missing(code, out=None):
    wanted = keys()
    data = table(code)
    todo = collections.OrderedDict((k, '') for k in wanted if k not in data)
    text = json.dumps(todo, ensure_ascii=False, indent=2)
    if out:
        with open(out, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text + '\n')
    else:
        print(text)


def merge(code, path):
    wanted = keys()
    data = table(code)
    with open(path, encoding='utf-8') as f:
        added = json.load(f)
    if not isinstance(added, dict):
        raise SystemExit('%s: not a JSON object' % path)
    for key, value in added.items():
        if key not in wanted:
            print('not a key the front end uses, skipped: %r' % key)
            continue
        if not isinstance(value, str) or not value:
            continue
        if placeholders(key) != placeholders(value):
            print('placeholders differ from the Chinese, skipped: %r' % key)
            continue
        data[key] = value
    write_table(code, data, wanted)
    print('%s: %d translated of %d' % (code, len(data), len(wanted)))


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    if argv[1] == 'check':
        return check()
    if argv[1] == 'keys':
        for key, where in keys().items():
            print('%s\t%s' % (where[0], key.replace('\n', '\\n')))
        return 0
    if argv[1] == 'missing' and len(argv) >= 3:
        missing(argv[2], argv[3] if len(argv) > 3 else None)
        return 0
    if argv[1] == 'merge' and len(argv) == 4:
        merge(argv[2], argv[3])
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
