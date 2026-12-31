"""Trees, bushes and flowers for the drawn garden. Every function returns SVG pieces; the same seed gives the same shapes,
so the day and the night drawings line up exactly and only the colours change."""
import math
import random

from svgkit import R, E, C, PG, PA, G, n

TREE_DAY = ['#1b361b', '#264d24', '#33632c', '#447c34', '#5a953d', '#78b049', '#9fca5e', '#c6e286']
TREE_NIGHT = ['#07110d', '#0b1912', '#102318', '#162d1e', '#1d3824', '#26442b', '#305234', '#3d6140']
BARK_DAY = ['#2e2117', '#4a3526', '#6b5038', '#8f7154', '#b0937a']
BARK_NIGHT = ['#100c09', '#19130f', '#241c16', '#30261e', '#3b3026']


def clamp(v, a, b):
    return a if v < a else b if v > b else v


def dim(c, k):
    """A colour as it looks at night: darker and a little bluer."""
    c = c.lstrip('#')
    r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    r, g, b = r * k * .9, g * k * .92, b * k * 1.05
    return '#%02x%02x%02x' % (int(clamp(r, 0, 255)), int(clamp(g, 0, 255)), int(clamp(b, 0, 255)))


def mix(c1, c2, t):
    a, b = c1.lstrip('#'), c2.lstrip('#')
    v = [int(int(a[i:i + 2], 16) * (1 - t) + int(b[i:i + 2], 16) * t) for i in (0, 2, 4)]
    return '#%02x%02x%02x' % tuple(v)


def leaf_defs(d):
    """Two leaf shapes, reused everywhere with <use>: 10 long, pointed at both ends."""
    d.raw('lf', '<path id="lf" d="M0 0Q4 -3.1 10 0Q4 3.1 0 0Z"/>')
    d.raw('lf2', '<path id="lf2" d="M0 0Q3.6 -4 10 0Q3.6 4 0 0Z"/>')


def n1(v):
    s = ('%.1f' % v).rstrip('0').rstrip('.')
    return '0' if s in ('', '-0') else s


def leaf_use(x, y, ang, L, fill=None, shape='lf'):
    f = '' if fill is None else ' fill="%s"' % fill
    return '<use href="#%s"%s transform="translate(%s %s) rotate(%d) scale(%s)"/>' % (shape, f, n1(x), n1(y), int(round(ang)), n(L / 10.0))


def grouped(items):
    """(fill, shape, x, y, angle, length) leaves in drawing order -> runs of one colour inside <g fill>, which is much shorter."""
    out, run, cur = [], [], None
    for fill, shape, x, y, a, L in items:
        if fill != cur and run:
            out.append('<g fill="%s">%s</g>' % (cur, ''.join(run)))
            run = []
        cur = fill
        run.append(leaf_use(x, y, a, L, None, shape))
    if run:
        out.append('<g fill="%s">%s</g>' % (cur, ''.join(run)))
    return out


def puff_d(cx, cy, r, rnd, k=None, sq=1.0):
    """A puffy, scalloped round shape: the outline of a clump of leaves."""
    k = k or rnd.randint(7, 10)
    a0 = rnd.uniform(0, 6.283)
    pts = []
    for i in range(k):
        a = a0 + 6.283 * i / k + rnd.uniform(-.12, .12)
        rr = r * rnd.uniform(.8, 1.0)
        pts.append((cx + math.cos(a) * rr, cy + math.sin(a) * rr * sq))
    out = 'M%s %s' % (n(pts[0][0]), n(pts[0][1]))
    for i in range(k):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % k]
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        vx, vy = mx - cx, (my - cy) / max(sq, .3)
        L = math.hypot(vx, vy) or 1
        b = r * rnd.uniform(.22, .36)
        out += 'Q%s %s %s %s' % (n(mx + vx / L * b), n(my + vy / L * b * sq), n(x2), n(y2))
    return out + 'Z'


def limb_pts(x0, y0, x1, y1, cx, cy, w0, w1, steps=9):
    """A tapering branch along a curve, as the outline of a filled shape."""
    L, Rt = [], []
    for i in range(steps + 1):
        t = i / steps
        x = (1 - t) ** 2 * x0 + 2 * (1 - t) * t * cx + t * t * x1
        y = (1 - t) ** 2 * y0 + 2 * (1 - t) * t * cy + t * t * y1
        dx = 2 * (1 - t) * (cx - x0) + 2 * t * (x1 - cx)
        dy = 2 * (1 - t) * (cy - y0) + 2 * t * (y1 - cy)
        m = math.hypot(dx, dy) or 1
        nx, ny = -dy / m, dx / m
        w = (w0 + (w1 - w0) * t) / 2
        L.append((x + nx * w, y + ny * w))
        Rt.append((x - nx * w, y - ny * w))
    return L + Rt[::-1]


def tree_items(d, seed, x, by, H, W, night=False, lean=0.0, leaves=20, leaf_k=1.0, gid='t', clumps_n=44, crown_y=.64,
               crown_ry=.33, fork=.42, shadow=True, cluster_k=1.0, back_share=.3, inner=True, limbs_n=4):
    """A broadleaf tree standing at (x, by), H tall and W wide. The clumps of leaves are spread through the crown
    first, then the trunk forks into a few limbs and every clump gets a branch from the nearest limb, so the
    branches show between the clumps the way they do on a real tree. Lit from the upper left."""
    rnd = random.Random(seed)
    tones = TREE_NIGHT if night else TREE_DAY
    bark = BARK_NIGHT if night else BARK_DAY
    nt = len(tones)
    out = []
    if shadow:
        out.append(E(x + W * .04, by, W * .44, H * .028, d.rg('tshd', [(0, '#000', .34 if not night else .5), (.65, '#000', .13), (1, '#000', 0)])))
    tw = W * .075
    cx0, cy0 = x + lean * H * .22, by - H * crown_y
    crx, cry = W * .47, H * crown_ry
    fx, fy = x + lean * H * .08, by - H * fork
    # 1. where the clumps sit
    pts = []
    mind = W * .075 * cluster_k
    tries = 0
    while len(pts) < clumps_n and tries < 8000:
        tries += 1
        a = rnd.uniform(0, 6.283)
        r = math.sqrt(rnd.random()) ** .7
        px, py = cx0 + math.cos(a) * r * crx, cy0 + math.sin(a) * r * cry
        if py > cy0 + cry * .45 and abs(px - fx) < crx * (.25 + .5 * (py - cy0) / cry):
            continue   # leave the fork and the trunk below it open
        if any(math.hypot(px - q[0], (py - q[1]) * 1.15) < mind for q in pts):
            continue
        pts.append((px, py))
    # 2. limbs: from the fork out towards groups of clumps (split by angle around the fork)
    ang = lambda p: math.atan2(p[1] - fy, p[0] - fx)
    pts.sort(key=ang)
    groups = [pts[i * len(pts) // limbs_n:(i + 1) * len(pts) // limbs_n] for i in range(limbs_n)]
    bg = d.lg('bark' + gid, [(0, bark[4]), (.3, bark[3]), (.62, bark[2]), (1, bark[0])], x - W * .35, 0, x + W * .35, 0, user=True)
    branches = []
    bend = W * .035 * (1 if rnd.random() < .5 else -1)
    tcx, tcy = x + (fx - x) * .3 + lean * H * .03 + bend, (by + fy) / 2
    tg = d.lg('trunk' + gid, [(0, bark[4]), (.25, bark[3]), (.6, bark[2]), (1, bark[0])], x - tw * 1.1, 0, x + tw * 1.1, 0, user=True)
    trunk = [PG(limb_pts(x, by + 2, fx, fy, tcx, tcy, tw * 1.3, tw * .95, 12), tg)]
    for off, op in ((-.28, .5), (-.05, .35), (.18, .45), (.36, .3)):   # bark: a few dark lines along the trunk
        line = []
        for i in range(9):
            t = .05 + .8 * i / 8
            bx = (1 - t) ** 2 * x + 2 * (1 - t) * t * tcx + t * t * fx
            byy = (1 - t) ** 2 * (by + 2) + 2 * (1 - t) * t * tcy + t * t * fy
            line.append('%s %s' % (n(bx + off * tw * (1.3 - .35 * t)), n(byy)))
        trunk.append(PA('M' + ' L'.join(line), 'none', stroke=bark[0], stroke_width=max(.5, tw * .045), stroke_opacity=op, stroke_linecap='round'))
    roots = [PG(limb_pts(x - tw * .1, by + 1, x - tw * 1.4, by + 3, x - tw * .8, by - 2, tw * .6, tw * .1, 5), bg),
             PG(limb_pts(x + tw * .1, by + 1, x + tw * 1.35, by + 3, x + tw * .85, by - 1, tw * .6, tw * .1, 5), bg)]
    for gpts in groups:
        if not gpts:
            continue
        gx = sum(p[0] for p in gpts) / len(gpts)
        gy = sum(p[1] for p in gpts) / len(gpts)
        lx, ly = fx + (gx - fx) * .72, fy + (gy - fy) * .72
        mx, my = (fx + lx) / 2 + rnd.uniform(-W * .04, W * .04), (fy + ly) / 2 + H * .03
        branches.append((fx, fy + tw * .3, lx, ly, mx, my, tw * .62, tw * .3, 8))
        for (px, py) in gpts:
            t = rnd.uniform(.35, .85)   # each clump hangs off a point along the limb
            sx = (1 - t) ** 2 * fx + 2 * (1 - t) * t * mx + t * t * lx
            sy = (1 - t) ** 2 * fy + 2 * (1 - t) * t * my + t * t * ly
            if math.hypot(px - lx, py - ly) < math.hypot(px - sx, py - sy):
                sx, sy = lx, ly
            if rnd.random() < .35:
                continue   # its branch is hidden in the leaves
            qx, qy = (sx + px) / 2 + rnd.uniform(-W * .03, W * .03), (sy + py) / 2 + rnd.uniform(0, H * .025)
            branches.append((sx, sy, px, py, qx, qy, tw * rnd.uniform(.16, .24), tw * .05, 5))
    # 3. the clumps, darkest first
    clumps = []
    for (px, py) in pts:
        cr = W * rnd.uniform(.068, .095) * cluster_k
        u, v = (px - cx0) / crx, (py - cy0) / cry
        lit = .5 - .46 * v - .26 * u + rnd.uniform(-.13, .13)
        back = rnd.random() < back_share
        clumps.append((lit - (.3 if back else 0), back, px, py, cr))

    def clump(lit, back, px, py, cr):
        res = []
        base = clamp(lit * (nt - 2.5) + .7, .5, nt - 1.5)
        res.append(PA(puff_d(px + cr * .06, py + cr * .1, cr * .72, rnd), tones[int(clamp(base - 1.5, 0, nt - 1))]))
        lv = []
        for j in range(int(leaves * (.7 if back else 1))):
            a = rnd.uniform(0, 6.283)
            rr = cr * math.sqrt(rnd.uniform(.0, 1.0)) * .82
            qx, qy = px + math.cos(a) * rr, py + math.sin(a) * rr * .9
            loc = -(math.cos(a) * .5 + math.sin(a) * .9) * rr / cr
            t = clamp(base + loc * 1.6 + rnd.uniform(-.8, .8), 0, nt - 1)
            lv.append((t, qx, qy, math.degrees(a) + rnd.uniform(-30, 30) + 8, cr * rnd.uniform(.42, .7) * leaf_k))
        lv.sort()
        res.extend(grouped([(tones[int(min(nt - 1, t + .5))], 'lf' if rnd.random() < .6 else 'lf2', qx, qy, a2, Ll) for t, qx, qy, a2, Ll in lv]))
        return res
    out.extend(roots)
    if inner:   # the deep shade inside the crown, behind the clumps
        for i in range(6):
            a = rnd.uniform(0, 6.283)
            r = math.sqrt(rnd.random()) * .42
            out.append(PA(puff_d(cx0 + math.cos(a) * r * crx, cy0 - cry * .05 + math.sin(a) * r * cry, W * rnd.uniform(.12, .16), rnd), tones[rnd.randrange(2)]))
    for c in sorted([c for c in clumps if c[1]]):
        out.extend(clump(*c))
    out.extend(trunk)
    for b in branches:
        out.append(PG(limb_pts(*b), bg))
    for c in sorted([c for c in clumps if not c[1]]):
        out.extend(clump(*c))
    return out


def tree_row_items(d, seed, x0, x1, by, hmin, hmax, night=False, gap=.42, tone_shift=0, trunks=True):
    """A row of trees far away, crowns touching: each a short trunk and a round crown of soft clumps."""
    rnd = random.Random(seed)
    tones = TREE_NIGHT if night else TREE_DAY
    bark = (BARK_NIGHT if night else BARK_DAY)[1]
    trees = []
    x = x0
    while x < x1:
        h = rnd.uniform(hmin, hmax)
        trees.append((x, h))
        x += h * rnd.uniform(gap * .75, gap * 1.25)
    out = []
    if trunks:
        for (tx, h) in trees:
            out.append(PG(limb_pts(tx, by, tx + rnd.uniform(-2, 2), by - h * .45, tx, by - h * .22, h * .06, h * .04, 4), bark))
    for (tx, h) in sorted(trees, key=lambda t: t[1]):
        cx, cy, rx, ry = tx, by - h * .64, h * .48, h * .42
        lumps = []
        for i in range(6):
            a = rnd.uniform(0, 6.283)
            r = math.sqrt(rnd.random()) * .58
            lumps.append((cx + math.cos(a) * r * rx, cy + math.sin(a) * r * ry, rx * rnd.uniform(.46, .6)))
        lumps.sort(key=lambda q: -q[1])
        for (px, py, cr) in lumps:
            lit = .5 - (py - cy) / ry * .35 - (px - cx) / rx * .18
            k = int(clamp(1.5 + lit * 3.5 + tone_shift, 0, 6))
            out.append(PA(puff_d(px, py, cr, rnd, k=6, sq=.95), tones[k]))
            if py < cy:
                out.append(PA(puff_d(px - cr * .2, py - cr * .24, cr * .55, rnd, k=6, sq=.95), tones[min(7, k + 1)]))
    return out


def flower_bush_items(d, seed, x0, y0, W, H, night=False, petals=('#ff7cb6', '#f04d93', '#ffa6cd', '#c92c71', '#ffd0e4'), green=True, bloom=1.0):
    """A flowering bush (bougainvillea-like): a leafy mass with clusters of small pink bracts over the top of it."""
    rnd = random.Random(seed)
    tones = TREE_NIGHT if night else TREE_DAY
    if night:
        petals = tuple(dim(c, .36) for c in petals)
    out = []
    lumps = []
    for i in range(max(5, int(W * H / 1800))):
        px = x0 + rnd.uniform(.06, .94) * W
        top = y0 + H * (.18 + .16 * math.sin((px - x0) / W * 3.1 + seed))
        py = rnd.uniform(top, y0 + H * .82)
        lumps.append((px, py, rnd.uniform(.13, .21) * min(W, H * 1.5)))
    lumps.sort(key=lambda q: q[1])
    for (px, py, cr) in lumps:
        if green:
            out.append(PA(puff_d(px, py + cr * .2, cr * 1.05, rnd), tones[1]))
            out.append(PA(puff_d(px - cr * .1, py, cr * .8, rnd), tones[3]))
            out.extend(grouped([(tones[3 + j % 3], 'lf2', px + math.cos(a) * cr * .7, py + math.sin(a) * cr * .6, math.degrees(a) + rnd.uniform(-30, 30),
                                 cr * rnd.uniform(.35, .5)) for j, a in enumerate(rnd.uniform(0, 6.283) for _ in range(3))]))
        if rnd.random() > .85 * bloom:
            continue
        out.append(PA(puff_d(px - cr * .04, py - cr * .12, cr * .66, rnd), petals[3]))
        out.append(PA(puff_d(px - cr * .14, py - cr * .24, cr * .4, rnd), petals[1]))
        fl = []
        for j in range(int(12 * bloom)):
            a = rnd.uniform(0, 6.283)
            rr = cr * math.sqrt(rnd.random()) * .95
            qx, qy = px + math.cos(a) * rr, py + math.sin(a) * rr * .85 - cr * .12
            up = -(math.cos(a) * .4 + math.sin(a) * .9) * rr / cr
            k = clamp(2 + up * 1.8 + rnd.uniform(-.9, .9), 0, 4)
            fl.append((k, qx, qy, rnd.uniform(0, 360), cr * rnd.uniform(.16, .26)))
        fl.sort()
        shade = [petals[3], petals[1], petals[0], petals[2], petals[4]]
        out.extend(grouped([(shade[int(k + .5) if k + .5 < 5 else 4], 'lf2', qx, qy, a2, L) for k, qx, qy, a2, L in fl]))
    return out


def lily_items(d, seed, x0, y0, W, H, night=False):
    """White flowering plants with long leaves, low down beside a path."""
    rnd = random.Random(seed)
    tones = TREE_NIGHT if night else TREE_DAY
    out = []
    for i in range(int(W / 4)):
        bx = x0 + rnd.uniform(0, W)
        by = y0 + H
        L = H * rnd.uniform(.5, 1.0)
        a = rnd.uniform(-150, -30)
        out.append(leaf_use(bx, by, a, L, tones[int(rnd.uniform(2, 6))], 'lf'))
    wc = ('#ffffff', '#f6f3e8', '#fff8d6') if not night else ('#9aa1b3', '#8a90a1', '#a49f86')
    for i in range(int(W / 7)):
        fx = x0 + rnd.uniform(.05, .95) * W
        fy = y0 + rnd.uniform(.05, .5) * H
        for k in range(5):
            a = k * 72 + rnd.uniform(-10, 10)
            out.append(leaf_use(fx, fy, a, rnd.uniform(4, 6), wc[k % 3], 'lf2'))
        out.append(C(fx, fy, 1, '#f4c430' if not night else '#6b5a2a'))
    return out


# ------------------------------------------------------------------ the Ashoka (false Ashoka, Polyalthia longifolia 'Pendula')
# A tall, narrow column with a pointed top. Its short branches droop, so long, thin, wavy-edged leaves hang down like a
# curtain and hide the trunk, which shows only at the foot. Glossy dark green; the new leaves at the top are copper.
ASH_DAY = ['#0b220f', '#112d15', '#173a1b', '#1f4821', '#275626', '#30652d', '#3c7536', '#4c8741', '#62994f', '#86b46a']
ASH_NEW = ['#7d5a2a', '#96713c', '#8fb35c', '#aacb73']   # copper and pale lime: the new leaves


def ashoka_defs(d):
    """Three Ashoka leaves, 26 long: straight, wavy and curling at the tip."""
    d.raw('al1', '<path id="al1" d="M0 0Q8 -2.5 26 0Q8 2.5 0 0Z"/>')
    d.raw('al2', '<path id="al2" d="M0 0C5 -2.7 11 -.5 16 -1.3C20 -1.9 23 -.7 26 0C23 1 20 .4 16 1.2C11 2.1 5 2.1 0 0Z"/>')
    d.raw('al3', '<path id="al3" d="M0 0Q11 -3 26 2.6Q11 1.4 0 0Z"/>')


def ashoka_items(d, seed, x, by, H, night=False, W=None, lean=0.0, gid='as', shadow=True, density=1.0, leaf_k=1.0):
    """One Ashoka standing on (x, by), H tall. Returns svg items; call ashoka_defs(d) once first."""
    rnd = random.Random(seed)
    W = W or H / 5.0
    pal = [dim(c, .33) for c in ASH_DAY] if night else ASH_DAY
    newc = [dim(c, .3) for c in ASH_NEW] if night else ASH_NEW
    bark = BARK_NIGHT if night else BARK_DAY
    top, bot = by - H, by - H * .075
    CH = bot - top

    def hw(t):   # half the width of the column, t = 0 at the tip, 1 at the lowest branches
        if t <= .7:
            return W / 2 * math.sin(t / .7 * math.pi / 2) ** .85
        return W / 2 * (1 - .22 * ((t - .7) / .3) ** 1.6)

    def ax(t):   # the stem, bending a little if the tree leans
        return x + lean * H * .06 * (1 - t) ** 2

    out = []
    if shadow:
        out.append(E(x, by, W * .62, max(2, W * .085), '#000', opacity=.3 if night else .22))
    tw = max(2.4, W * .075)
    out.append(PG([(x - tw / 2, by), (x + tw / 2, by), (ax(.6) + tw * .18, top + CH * .6), (ax(.6) - tw * .18, top + CH * .6)],
                  d.lg('atr' + gid, [(0, bark[1]), (.45, bark[3]), (1, bark[0])], 0, 0, 1, 0)))
    def cw(t):   # the dark core is a little narrower, and rounds off above the lowest leaves
        return hw(t) * .74 * (1 - max(0.0, (t - .8) / .2) ** 2)
    core = [(ax(i / 40.0) - cw(i / 40.0), top + CH * i / 40.0) for i in range(41)]
    core += [(ax(i / 40.0) + cw(i / 40.0), top + CH * i / 40.0) for i in range(40, -1, -1)]
    out.append(PG(core, pal[2]))   # a dark core, so no sky shows through the middle of the column

    layers = ([], [], [])   # back, middle, front: inside each, darker leaves first and the lit ones on top
    tiers = max(8, int(58 * density))
    for i in range(tiers):
        t = (i + rnd.uniform(.15, .85)) / tiers
        y = top + CH * t
        h = hw(t)
        nb = max(2, int(round((1.5 + 7.5 * h / (W / 2)) * density ** .5)))
        for b in range(nb):
            u = rnd.uniform(-1, 1)
            u = math.copysign(abs(u) ** .8, u)   # a few more at the edges: they draw the drooping outline
            bx, by2 = ax(t) + u * h * .92, y + rnd.uniform(-.6, .6) * CH / tiers
            z = math.sqrt(max(0.0, 1 - u * u)) * rnd.uniform(.45, 1.0)   # the middle of the column faces us
            layer = layers[0 if z < .33 else 1 if z < .7 else 2]
            nl = rnd.randint(5, 8)
            for k in range(nl):
                L = W * .3 * rnd.uniform(.72, 1.15) * leaf_k * (.55 + .45 * min(1.0, t * 3.5))
                if t > .9:
                    L *= .8
                ang = 90 - u * rnd.uniform(24, 50) + rnd.uniform(-15, 15) + (k - nl / 2.0) * 6   # hanging, out at the sides
                lx, ly = bx + rnd.uniform(-1, 1) * W * .045, by2 + rnd.uniform(-1, 1) * W * .03
                lit = .44 - .36 * u + .24 * (1 - t) + .3 * (z - .5) + rnd.uniform(-.22, .22)
                if (t < .14 and rnd.random() < .17) or (k == nl - 1 and rnd.random() < .025):
                    col = newc[int(clamp(lit, 0, .999) * len(newc))]   # copper new leaves
                else:
                    col = pal[int(clamp(lit, 0, .999) * len(pal))]
                layer.append((col, rnd.choice(('al1', 'al1', 'al2', 'al3')), lx, ly, ang, L))
    for k in range(rnd.randint(3, 4)):   # the leader shoot at the very top points up
        layers[2].append((newc[rnd.randint(2, 3)], 'al1', ax(0) + rnd.uniform(-1, 1) * W * .02, top + rnd.uniform(0, .02) * CH,
                          -90 + rnd.uniform(-34, 34), W * .2 * rnd.uniform(.7, 1.1)))
    for layer in layers:
        order = pal + newc
        layer.sort(key=lambda it: order.index(it[0]) if it[0] in order else 0)
        out += grouped([(c, s, lx, ly, a, L * 10 / 26.0) for c, s, lx, ly, a, L in layer])
    return out
