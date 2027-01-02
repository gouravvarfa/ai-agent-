"""Give the office page a new version number.

The open page asks for version.json every 15 seconds and reloads itself when the number changes; the page's own
files and the drawings (building, garden, trees, cars, plants) carry the number in their addresses, so after a
bump the browser fetches every one of them fresh instead of showing an old copy it kept.

Usage: python tools/bump_version.py
"""
import json
import pathlib

STATIC = pathlib.Path(__file__).resolve().parent.parent / 'pa' / 'static'


def main():
    vj = STATIC / 'version.json'
    old = str(json.loads(vj.read_text(encoding='utf-8'))['version'])
    new = str(int(old) + 1)
    for name in ('index.html', 'office.html', 'chat.html', 'engineering.html', 'app.css'):
        p = STATIC / name
        b = p.read_bytes()
        tag = ('?v=' + old).encode()
        if tag not in b:
            raise SystemExit('%s does not carry ?v=%s' % (name, old))
        p.write_bytes(b.replace(tag, ('?v=' + new).encode()))
    vj.write_text(json.dumps({'version': new}), encoding='utf-8')
    print('version %s -> %s' % (old, new))


if __name__ == '__main__':
    main()
