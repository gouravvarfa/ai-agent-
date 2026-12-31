"""Leaves for the drawn office: big floor plants, little bushes, roof vines and the front hedges.

Plants that move are written as their own small SVG files so the app can sway them; plants that stand behind
furniture are drawn straight into the building with leaves_items().
"""
import math
import random

from svgkit import Doc, PA, E, C, R, G, n

LEAF_F = [(0, '#3f8a2b'), (.6, '#7cba45'), (1, '#a9d65e')]
LEAF_B = [(0, '#1e5219'), (.7, '#387827'), (1, '#4e9032')]
LEAF_F_N = [(0, '#3f7424'), (.6, '#6f9e36'), (1, '#8fb24c')]
LEAF_B_N = [(0, '#1d4516'), (.7, '#356324'), (1, '#4a7a2c')]


def leaf_d(L, w, b):
    return 'M0 0C%s %s %s %s %s %sC%s %s %s %s 0 0Z' % (
        n(L * .25), n(-w * 1.3 + b * .1), n(L * .62), n(-w * 1.4 + b * .5), n(L), n(b),
        n(L * .62), n(w * 1.05 + b * .5), n(L * .25), n(w * .95 + b * .1))


def leaves_items(d, seed, W, H, nl, ox=0.0, oy=0.0, dim=False):
    """A potted leafy plant whose stems start at the bottom middle of the box (ox, oy, W, H)."""
    rnd = random.Random(seed)
    lf = d.lg('lfF' + ('n' if dim else ''), LEAF_F_N if dim else LEAF_F, 0, 0, 1, 0)
    lb = d.lg('lfB' + ('n' if dim else ''), LEAF_B_N if dim else LEAF_B, 0, 0, 1, 0)
    cx, by = ox + W / 2, oy + H
    rows = []
    for i in range(nl):
        t = (i + .5) / nl
        a = -170 + 160 * t + rnd.uniform(-8, 8)
        up = max(0.0, 1 - abs(a + 90) / 90.0)
        ay = by - H * (.05 + .36 * up * rnd.uniform(.55, 1.0))
        ax = cx + rnd.uniform(-.05, .05) * W + (a + 90) / 90.0 * W * .05
        sa, ca = math.sin(math.radians(a)), math.cos(math.radians(a))
        ly = (ay - oy - 2) / max(.18, -sa)
        lx = (W / 2 - 2 - abs(ax - cx)) / max(.12, abs(ca))
        L = max(6.0, min(ly, lx) * rnd.uniform(.84, .99))
        w = L * rnd.uniform(.14, .18)
        bend = (1 - up) * L * .16 * (1 if a > -90 else -1)
        back = up > .5 and rnd.random() < .65
        rows.append((back, a, ax, ay, L, w, bend))
    out = []
    for back, a, ax, ay, L, w, bend in rows:
        out.append(PA('M%s %sQ%s %s %s %s' % (n(cx + rnd.uniform(-1.2, 1.2)), n(by), n((cx + ax) / 2), n((by + ay) / 2 + 2), n(ax), n(ay)),
                      'none', stroke='#3f6e22' if not dim else '#2c4d18', stroke_width=max(.6, W * .012), stroke_linecap='round'))
    for group in (True, False):
        for back, a, ax, ay, L, w, bend in rows:
            if back != group:
                continue
            tr = 'translate(%s %s) rotate(%s)' % (n(ax), n(ay), n(a))
            out.append(PA(leaf_d(L, w, bend), lb if back else lf, transform=tr))
            out.append(PA('M%s 0Q%s %s %s %s' % (n(L * .03), n(L * .5), n(bend * .35), n(L * .97), n(bend)), 'none',
                          stroke='#eaf6c8', stroke_opacity=.45 if not dim else .25, stroke_width=max(.3, L * .012), transform=tr))
    return out


def plant_file(path, seed, W, H, nl):
    d = Doc((0, 0, W, H))
    d.add(leaves_items(d, seed, W, H, nl))
    d.save(path)


VINE_DAY = ['#1f4a1f', '#2c6328', '#3d7d32', '#54963c', '#72b049', '#9bcb5f']
VINE_NIGHT = ['#0d1f10', '#142c17', '#1c391e', '#264727', '#325731', '#43683b']
# a heart-shaped leaf (pothos / ivy), 11 long: the stalk end is at 0,0 and the tip points along +x
HEART = '<path id="hv" d="M0 0C-.6 -2.6 2.2 -5 5.2 -4.2C7.6 -3.5 9.6 -1.6 11 0C9.6 1.6 7.6 3.5 5.2 4.2C2.2 5 -.6 2.6 0 0Z"/>'


def _leaf(x, y, a, size):
    return '<use href="#hv" transform="translate(%s %s) rotate(%d) scale(%s)"/>' % (n(x), n(y), int(round(a)), n(size / 11.0))


def vine_items(d, seed, W, H, top, night=False):
    """Trailing plants on the roof sign: a leafy mass along its top edge and strands of heart-shaped leaves hanging
    down it, the leaves smaller towards the tips. Leaves of one colour are drawn together (smaller file)."""
    rnd = random.Random(seed)
    cols = VINE_NIGHT if night else VINE_DAY
    stem = '#3a6623' if not night else '#20361a'
    d.raw('hv', HEART)
    out, leaves = [], []
    for k in range(17):
        x0 = W * (.05 + .9 * k / 16) + rnd.uniform(-5, 5)
        L = (H - top - 4) * rnd.uniform(.28, 1.0)
        x, y = x0, top - 3
        drift, ph = rnd.uniform(-.09, .09), rnd.uniform(0, 6.28)
        pts = []
        i = 0
        while y < top + L:
            pts.append((x, y))
            y += 3.3
            x += drift * 3.3 + math.sin(ph + i * .33) * .45
            i += 1
        if len(pts) < 3:
            continue
        out.append(PA('M' + ' L'.join('%s %s' % (n(a), n(b)) for a, b in pts), 'none', stroke=stem, stroke_width=.65, stroke_linecap='round'))
        for j, (a, b) in enumerate(pts[1:], 1):
            t = j / len(pts)
            side = 1 if j % 2 else -1
            size = rnd.uniform(5.4, 7.2) * (1 - .42 * t)
            ang = 90 - side * rnd.uniform(38, 72)
            tone = int(max(0, min(5, 3 + rnd.uniform(-1.6, 1.4) - t * .8 + (.6 if side < 0 else 0))))
            leaves.append((tone, a, b, ang, size))
    for i in range(int(W / 1.7)):   # the mass along the top edge, lit from above
        x = rnd.uniform(W * .03, W * .97)
        y = top + rnd.uniform(-15, 5)
        up = (top + 5 - y) / 20.0
        ang = rnd.uniform(-165, -15) if rnd.random() < .6 else rnd.uniform(15, 165)
        tone = int(max(0, min(5, 1.5 + up * 3.2 + rnd.uniform(-1.2, 1.2))))
        leaves.append((tone, x, y, ang, rnd.uniform(6, 9)))
    leaves.sort(key=lambda q: q[0])
    for tone in range(6):
        run = [_leaf(x, y, a, sz) for t, x, y, a, sz in leaves if t == tone]
        if run:
            out.append('<g fill="%s">%s</g>' % (cols[tone], ''.join(run)))
    return out


def vine_file(path, seed, W, H, top, night=False):
    d = Doc((0, 0, W, H))
    d.add(vine_items(d, seed, W, H, top, night))
    d.save(path)


HEDGE_DAY = ['#2f6b2a', '#3b7d31', '#4c9238', '#5fa646', '#295f25']
HEDGE_NIGHT = ['#18361a', '#1f421f', '#294f25', '#34602d', '#142e16']


def hedge_items(d, seed, W, H, night=False, warm=None):
    rnd = random.Random(seed)
    cols = HEDGE_NIGHT if night else HEDGE_DAY
    out = [PA('M0 %sQ%s %s %s %sQ%s %s %s %sV%sH0Z' % (n(H * .3), n(W * .25), n(H * .12), n(W * .5), n(H * .25), n(W * .75), n(H * .1), n(W), n(H * .3), n(H)),
              cols[4])]
    for i in range(int(W * H / 12)):
        x = rnd.uniform(0, W)
        bump = H * (.1 + .12 * (1 + math.sin(x / W * 6.28 * 2.2 + seed)) / 2)
        y = rnd.uniform(bump, H)
        depth = (y - bump) / max(1, H - bump)
        c = cols[min(4, int(rnd.uniform(0, 3.2) + depth * 1.6))] if rnd.random() < .85 else cols[3]
        rx = rnd.uniform(3.2, 5.0)
        out.append(E(x, y, rx, rx * .6, c, transform='rotate(%s %s %s)' % (n(rnd.uniform(-60, 60)), n(x), n(y))))
    for i in range(int(W / 8)):
        x = rnd.uniform(2, W - 2)
        y = rnd.uniform(H * .14, H * .55)
        out.append(C(x, y, rnd.uniform(.9, 1.5), '#9b59c9' if not night else '#4d2f66', opacity=.9))
    if warm:
        for wx in warm:
            out.append(E(wx, H * .45, 34, 22, d.rg('hwarm', [(0, '#ffd27a', .5), (1, '#ffd27a', 0)])))
    return out


def hedge_file(path, seed, W, H, night=False, warm=None):
    d = Doc((0, 0, W, H))
    d.add(hedge_items(d, seed, W, H, night, warm))
    d.save(path)
