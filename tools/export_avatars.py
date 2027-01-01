"""Save the drawn portraits on the login page as small SVGs, so it needn't load the office to show them.

The faces are drawn by app.js (LOOKS), which stays the only place they are described. Open the office in a
browser, save the finished page, and give it to this tool:

    msedge --headless=new --virtual-time-budget=4000 --dump-dom http://127.0.0.1:8000/office > page.html
    python tools/export_avatars.py page.html
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pa.office import AGENTS  # noqa: E402

ON_LOGIN = ('pa', 'watchman', 'incident', 'developer', 'tester')
OUT = ROOT / 'pa' / 'static' / 'avatars'


def tint(color):
    """The office's own background for a portrait: the agent's colour, 84% of the way to white."""
    return '#' + ''.join('%02x' % round(c + (255 - c) * 0.84) for c in bytes.fromhex(color[1:]))


def main():
    page = pathlib.Path(sys.argv[1]).read_text(encoding='utf-8')
    tints = {a.id: tint(a.color) for a in AGENTS if a.id in ON_LOGIN}
    OUT.mkdir(exist_ok=True)
    for who, back in tints.items():
        m = re.search(r'<symbol id="pf-%s" viewBox="-32 -101 64 64">(.*?)</symbol>' % who, page, re.S)
        if not m:
            raise SystemExit('no portrait of %s in the page' % who)
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
               'viewBox="-32 -101 64 64"><rect x="-32" y="-101" width="64" height="64" fill="%s"/>%s</svg>\n'
               % (back, m.group(1)))
        if 'url(#' in svg:
            raise SystemExit('the portrait of %s uses a drawing from elsewhere on the page' % who)
        (OUT / (who + '.svg')).write_text(svg, encoding='utf-8', newline='\n')
    print('%d portraits saved' % len(tints))


if __name__ == '__main__':
    main()
