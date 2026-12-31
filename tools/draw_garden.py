"""Draws the garden around the office in code: sky, city, trees, lawn, paths, flowers, lamps, the footpath and the road.

Run:  python tools/draw_garden.py
Writes pa/static/hq/vec/garden-day.svg, garden-night.svg, sky-day.svg, sky-night.svg, cloud1..8.svg, tree-l.svg and tree-r.svg.

The sky and the clouds are their own drawings: the page lays the sky first, then the clouds, which it drifts slowly
across (app.js photoClouds), then the garden, whose sky is left clear, so the clouds pass behind the city and the trees.

The garden is 1672 x 941, laid out like the old garden photo, so the cars, the walkers on the footpath and the
strollers on the two side paths keep their places (app.js: G_W, G_H, G_GROUND, G_ROAD, G_PATHS).
Day and night use the same seeds, so the two drawings line up exactly and the evening fade only changes the light.
"""
import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svgkit import Doc, R, E, C, PG, PA, LN, G, n, pts
from garden_parts import (tree_items, tree_row_items, flower_bush_items, lily_items, leaf_defs, leaf_use, puff_d, grouped,
                          TREE_DAY, TREE_NIGHT, clamp, ashoka_defs, ashoka_items)

GW, GH = 1672, 941
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'pa', 'static', 'hq', 'vec')
LEFT_PATH = [(430, 614), (400, 622), (300, 648), (240, 676), (205, 712), (170, 770), (150, 800)]
RIGHT_PATH = [(1185, 622), (1210, 630), (1260, 652), (1330, 672), (1450, 688), (1560, 700), (1700, 712)]
TOWERS = [(300, 362, 472), (380, 452, 430), (468, 562, 406), (563, 652, 436), (672, 734, 466), (731, 790, 442),
          (826, 948, 444), (980, 1060, 400), (1077, 1160, 405), (1182, 1236, 452), (1248, 1300, 478)]
SKY_BASE = 540
CLOUDS = [(1110, 92, 1.25), (430, 236, 1.0), (760, 146, .8), (985, 292, .9), (612, 338, .62), (205, 112, .78),
          (1460, 168, .85), (868, 392, .5), (1322, 326, .56), (118, 300, .6), (1580, 58, .7), (560, 70, .55)]


def catmull(points, k=8):
    out = []
    P = [points[0]] + list(points) + [points[-1]]
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for j in range(k):
            t = j / k
            t2, t3 = t * t, t * t * t
            out.append(tuple(.5 * ((2 * p1[c]) + (-p0[c] + p2[c]) * t + (2 * p0[c] - 5 * p1[c] + 4 * p2[c] - p3[c]) * t2
                                   + (-p0[c] + 3 * p1[c] - 3 * p2[c] + p3[c]) * t3) for c in (0, 1)))
    out.append(points[-1])
    return out


def band(curve, wfun):
    L, Rt = [], []
    for i, (x, y) in enumerate(curve):
        a, b = curve[max(0, i - 1)], curve[min(len(curve) - 1, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        m = math.hypot(dx, dy) or 1
        nx, ny = -dy / m, dx / m
        w = wfun(y) / 2
        L.append((x + nx * w, y + ny * w))
        Rt.append((x - nx * w, y - ny * w))
    return L, Rt


def poly_d(p):
    return 'M' + ' L'.join('%s %s' % (n(x), n(y)) for x, y in p)


# ------------------------------------------------------------------ the sky and the city
def sky(d):
    if d.night:
        g = d.lg('sky', [(0, '#030817'), (.45, '#07112a'), (.8, '#0f1f44'), (1, '#1c3159')], 0, 0, 0, 640, user=True)
    else:
        g = d.lg('sky', [(0, '#2a7fdf'), (.35, '#4b9ceb'), (.68, '#8cc4f2'), (.88, '#c4e2f8'), (1, '#e0f0fb')], 0, 0, 0, 640, user=True)
    d.add(R(0, 0, GW, 640, g))


def stars(d):
    rnd = random.Random(77)
    out = []
    for i in range(190):
        x, y = rnd.uniform(0, GW), 480 * rnd.random() ** 1.35
        out.append(C(x, y, rnd.choice((.45, .55, .65, .8, .95, 1.15)), '#ffffff', opacity=n(rnd.uniform(.3, .95) * (1 - y / 620))))
    glow = d.rg('starg', [(0, '#dbe7ff', .8), (.3, '#b9cdfa', .25), (1, '#b9cdfa', 0)])
    for i in range(10):
        x, y = rnd.uniform(40, GW - 40), rnd.uniform(15, 300)
        out += [C(x, y, 4.2, glow), C(x, y, 1.35, '#ffffff')]
    d.add(G(out))


def cloud(d, rnd, cx, cy, s):
    w = 150 * s
    k = rnd.randint(5, 7)
    bumps = []
    for i in range(k):
        t = (i + .5) / k
        x = cx - w / 2 + t * w + rnd.uniform(-6, 6) * s
        r = (13 + 22 * math.sin(math.pi * t) + rnd.uniform(-4, 4)) * s
        bumps.append((x, cy - r * .42 + rnd.uniform(-3, 3) * s, r))
    if d.night:
        return G([E(cx, cy, w * .6, 9 * s, '#18284d', opacity=.55), E(cx + w * .15, cy - 5 * s, w * .35, 6 * s, '#1d2f57', opacity=.45)],
                 filter=d.blur('nblur', 3.2))
    under = [C(x, y + 5 * s, r, '#d3e1ef', opacity=.85) for x, y, r in bumps] + [E(cx, cy + 4 * s, w * .56, 10 * s, '#d3e1ef', opacity=.85)]
    top = [C(x - 2 * s, y - 1.5 * s, r * .95, '#ffffff', opacity=.92) for x, y, r in bumps] + [E(cx - 2 * s, cy + .5 * s, w * .53, 8.5 * s, '#f6f9fd', opacity=.9)]
    hi = [C(x - r * .28, y - r * .32, r * .45, '#ffffff') for x, y, r in bumps[1:-1]]
    return G(under + top + hi, filter=d.blur('cblur', 2.6), opacity=.95)


def clouds(d):
    rnd = random.Random(19)
    d.add([cloud(d, rnd, x, y, s) for x, y, s in CLOUDS])


CLOUD_VB = (-110, -72, 220, 116)   # one cloud at size 1 around (0, 0); app.js places them with the same numbers (CLOUD_*)
CLOUD_SHAPES = 8


def cloud_file(path_out, i):
    d = Doc(CLOUD_VB)
    d.add(cloud(d, random.Random(19 + 7 * i), 0, 0, 1))   # drawn in daylight colours: the page dims them at night
    d.save(path_out)


def sky_doc(night):
    d = Doc((0, 0, GW, GH), night=night)
    sky(d)
    if night:
        stars(d)
    return d


# Big-city towers further back, tallest at the sides where they show beside the office and between the Ashoka trees
# (x0, x1, top, kind). Drawn before the nearer, lower towers (TOWERS), so those stand in front.
CITY = [(-10, 56, 214, 'glass'), (64, 124, 288, 'grid'), (132, 204, 150, 'spire'), (214, 284, 312, 'step'),
        (300, 356, 352, 'slant'), (520, 584, 330, 'glass'), (606, 652, 372, 'grid'), (1004, 1066, 318, 'step'),
        (1090, 1142, 360, 'glass'), (1298, 1364, 300, 'grid'), (1376, 1444, 176, 'spire'), (1456, 1532, 238, 'step'),
        (1544, 1606, 132, 'glass'), (1616, 1684, 262, 'slant')]
CITY_DAY = {'glass': ('#a9cbec', '#7399c4', '#6787b0'), 'grid': ('#ccd5df', '#a9b7c7', '#93a3b6'),
            'spire': ('#a3cadf', '#6e9cbc', '#62869f'), 'step': ('#d3d9e0', '#b0bccb', '#98a6b8'), 'slant': ('#8fb0d6', '#5f82ad', '#577699')}


def city_tower(d, rnd, x0, x1, top, kind):
    night = d.night
    w, base = x1 - x0, SKY_BASE
    sw = max(6, w * .14)
    if night:
        face, side = d.lg('cwn', [(0, '#1c2747'), (1, '#111a31')]), '#0a1125'
    else:
        c0, c1, side = CITY_DAY[kind]
        face = d.lg('cw' + kind, [(0, c0), (1, c1)])
    out = []
    boxes = [(x0, x1, top)]
    if kind == 'step':   # setbacks: narrower blocks on top of each other
        h = base - top
        boxes = [(x0, x1, top + h * .3), (x0 + w * .13, x1 - w * .13, top + h * .12), (x0 + w * .27, x1 - w * .27, top)]
    for (a, b, t) in boxes:
        bw = b - a
        out.append(PG([(b, t + 3), (b + sw * bw / w, t + 7), (b + sw * bw / w, base), (b, base)], side))
        if kind == 'slant' and (a, b, t) == boxes[0]:
            shape = [(a, t + bw * .42), (b, t), (b, base), (a, base)]
        else:
            shape = [(a, t), (b, t), (b, base), (a, base)]
        out.append(PG(shape, face))
        if night:
            cols, rows = max(3, int(bw / 7)), int((base - t - 6) / 8)
            for r in range(rows):
                for c in range(cols):
                    y = t + 5 + r * 8
                    if kind == 'slant' and y < t + bw * .42 * (1 - (c + .5) / cols) + 4:
                        continue
                    if rnd.random() < .24:
                        warm = rnd.random() < .7
                        out.append(R(a + 2 + c * bw / cols, y, bw / cols - 2.6, 4.2, '#ffd98a' if warm else '#bfd6ff', opacity=n(rnd.uniform(.5, .95))))
        else:
            out.append(PG(shape, 'url(#tgrid)' if kind in ('grid', 'step') else 'url(#twin)'))
            out.append(PG([(a + bw * .12, shape[0][1] + 2), (a + bw * .36, shape[0][1] + 2), (a + bw * .1, base), (a, base), (a, shape[0][1] + bw * .5)],
                          '#ffffff', opacity=.12))
            if kind != 'slant':
                out.append(R(a, t, bw, 2, '#eef5fc', opacity=.75))
    ct = boxes[-1]
    cx = (ct[0] + ct[1]) / 2
    if kind == 'spire':   # a tapered crown and a mast
        cw = ct[1] - ct[0]
        out.append(PG([(ct[0] + cw * .1, top), (cx, top - cw * .55), (ct[1] - cw * .1, top)], face))
        out.append(R(cx - .9, top - cw * .55 - 46, 1.8, 46, '#0f1730' if night else '#5d7896'))
        light_y = top - cw * .55 - 47
    elif kind == 'slant':
        light_y = top - 1
        cx = ct[1] - 4
    else:   # a plant room on the roof and an aerial
        out.append(R(cx - w * .16, top - 9, w * .32, 9, side))
        out.append(R(cx + w * .05, top - 34, 1.6, 26, '#0f1730' if night else '#5d7896'))
        cx, light_y = cx + w * .05 + .8, top - 35
    if night:
        out += [C(cx, light_y, 5.5, d.rg('red', [(0, '#ff5a4a', .9), (1, '#ff5a4a', 0)])), C(cx, light_y, 1.5, '#ff8a7a')]
        if kind in ('glass', 'spire'):
            out.append(R(ct[0], ct[2], ct[1] - ct[0], 1.6, '#8fb8ff', opacity=.55))   # a lit crown line
    return out


def city(d):
    rnd = random.Random(37)
    if not d.night:
        d.raw('twin', '<pattern id="twin" width="7" height="8" patternUnits="userSpaceOnUse">'
                      '<rect x="0" y="6.6" width="7" height="1" fill="#ffffff" opacity=".5"/>'
                      '<rect x="6" y="0" width=".9" height="8" fill="#4f6f98" opacity=".45"/></pattern>')
        d.raw('tgrid', '<pattern id="tgrid" width="8" height="9" patternUnits="userSpaceOnUse">'
                       '<rect x="1.6" y="2" width="4.8" height="5" fill="#6f87a3" opacity=".5"/></pattern>')
    out = []
    for (x0, x1, top, kind) in CITY:
        out += city_tower(d, rnd, x0, x1, top, kind)
    d.add(out)
    if not d.night:   # they are far away: a light haze over them
        d.add(R(-10, 120, GW + 20, SKY_BASE - 120, d.lg('chaze', [(0, '#d6ebf9', 0), (1, '#d6ebf9', .3)], 0, 120, 0, SKY_BASE, user=True)))


def skyline(d):
    city(d)
    rnd = random.Random(31)
    night = d.night
    if night:
        face = d.lg('twf', [(0, '#1d2846'), (1, '#111930')])
        side = '#0b1124'
    else:
        face = d.lg('twf', [(0, '#b4cfea'), (.5, '#93b5da'), (1, '#7ea2ca')])
        side = '#6d8db5'
        d.raw('twin', '<pattern id="twin" width="7" height="8" patternUnits="userSpaceOnUse">'
                      '<rect x="0" y="6.6" width="7" height="1" fill="#ffffff" opacity=".5"/>'
                      '<rect x="6" y="0" width=".9" height="8" fill="#4f6f98" opacity=".45"/></pattern>')
    out = []
    for (x0, x1, top) in TOWERS:
        w = x1 - x0
        sw = max(5, w * .13)
        out.append(PG([(x1, top + 3), (x1 + sw, top + 7), (x1 + sw, SKY_BASE), (x1, SKY_BASE)], side))
        out.append(R(x0, top, w, SKY_BASE - top, face))
        if not night:
            out.append(R(x0, top, w, SKY_BASE - top, 'url(#twin)'))
            out.append(PG([(x0 + w * .15, top), (x0 + w * .42, top), (x0 + w * .05, SKY_BASE), (x0, SKY_BASE), (x0, top + w * .9)], '#ffffff', opacity=.13))
            out.append(R(x0, top, w, 2.2, '#e8f2fb', opacity=.8))
        else:
            cols, rows = max(3, int(w / 7)), int((SKY_BASE - top - 6) / 8)
            for r in range(rows):
                for c in range(cols):
                    if rnd.random() < .27:
                        warm = rnd.random() < .72
                        out.append(R(x0 + 2 + c * w / cols, top + 5 + r * 8, w / cols - 2.6, 4.2, '#ffd98a' if warm else '#bfd6ff',
                                     opacity=n(rnd.uniform(.55, .95))))
            out.append(R(x0, top, w, 1.6, '#2b3961'))
        if w > 70 and rnd.random() < .7:
            bw = w * rnd.uniform(.22, .35)
            out.append(R(x0 + w * .5 - bw / 2, top - 7, bw, 7, side if not night else '#0f1730'))
        if top < 420:
            ax = x0 + w * rnd.uniform(.3, .7)
            out.append(R(ax - .8, top - 26, 1.6, 22, side if not night else '#141c34'))
            if night:
                out += [C(ax, top - 27, 5, d.rg('red', [(0, '#ff5a4a', .9), (1, '#ff5a4a', 0)])), C(ax, top - 27, 1.4, '#ff8a7a')]
    d.add(out)
    if night:
        d.add(R(0, 430, GW, SKY_BASE - 430, d.lg('cglow', [(0, '#2a3d6b', 0), (1, '#3a4f80', .35)], 0, 430, 0, SKY_BASE, user=True)))
    else:
        d.add(R(0, 380, GW, SKY_BASE - 370, d.lg('haze', [(0, '#dceefa', 0), (.6, '#dceefa', .22), (1, '#e6f3fb', .55)], 0, 380, 0, SKY_BASE + 10, user=True)))


# ------------------------------------------------------------------ the far trees, the lawn and the paths
def far_trees(d):
    d.add(tree_row_items(d, 401, -40, 1712, 604, 92, 132, d.night, gap=.42, tone_shift=1.0))
    if not d.night:
        d.add(R(0, 470, GW, 140, d.lg('fhaze', [(0, '#d8ecf8', .4), (1, '#d8ecf8', .04)], 0, 470, 0, 610, user=True)))
    d.add(tree_row_items(d, 402, -30, 1702, 611, 70, 104, d.night, gap=.5, tone_shift=.2))


def border(d):
    """The low flowering hedge along the back of the lawn."""
    rnd = random.Random(404)
    tones = TREE_NIGHT if d.night else TREE_DAY
    x0, x1, y0, y1 = 225, 1450, 597, 619
    top = []
    x = x0
    while x <= x1:
        top.append((x, y0 + 3 + 2.5 * math.sin(x * .09) + rnd.uniform(-1.5, 1.5)))
        x += 9
    out = [PA(poly_d(top + [(x1, y1), (x0, y1)]) + 'Z', tones[2])]
    for i in range(int((x1 - x0) / 4.5)):
        x = rnd.uniform(x0, x1)
        y = rnd.uniform(y0 + 2, y1 - 2)
        out.append(E(x, y, rnd.uniform(2, 3.4), rnd.uniform(1.2, 2), tones[rnd.randrange(3, 6)]))
    fl = ('#ff7fb3', '#ffffff', '#ffd24a', '#f2559a', '#fff3f8') if not d.night else ('#6b3d58', '#7c8296', '#7d6a3a', '#5e2f4a', '#80869a')
    for i in range(int((x1 - x0) / 6)):
        out.append(C(rnd.uniform(x0, x1), rnd.uniform(y0 + 1, y0 + 11), rnd.uniform(1, 1.7), fl[rnd.randrange(5)]))
    d.add(out)


def lawn(d):
    night = d.night
    g = d.lg('lawn', [(0, '#22412a'), (.55, '#183421'), (1, '#112a19')] if night else [(0, '#89ca52'), (.5, '#6fb740'), (1, '#57a434')],
             0, 604, 0, 774, user=True)
    out = [R(0, 604, GW, 172, g)]
    vx, vy = 836, 560
    for i in range(-9, 10):
        xa, xb = vx + i * 130, vx + i * 130 + 65
        k = (606 - vy) / (734 - vy)
        out.append(PG([(vx + (xa - vx) * k, 606), (vx + (xb - vx) * k, 606), (xb, 734), (xa, 734)], '#ffffff', opacity=.035 if night else .055))
    if not night:
        out.append(E(1060, 652, 270, 20, '#1d4a14', opacity=.14, filter=d.blur('lsh', 9)))
        out.append(E(560, 640, 190, 14, '#1d4a14', opacity=.1, filter=d.blur('lsh', 9)))
    d.add(out)


def path(d, points, w0, wk, y_start):
    curve = catmull(points, 7)
    L, Rt = band(curve, lambda y: w0 + max(0, y - y_start) * wk)
    night = d.night
    fill = d.lg('pathg', [(0, '#5a595c'), (1, '#4a494c')] if night else [(0, '#e2ddd3'), (1, '#d2cbbf')], 0, 610, 0, 800, user=True)
    edge = '#39383b' if night else '#b3ab9d'
    joint = '#403f42' if night else '#c2baad'
    out = [PA(poly_d(L + Rt[::-1]) + 'Z', fill)]
    for i in range(2, len(curve) - 1, 2):
        out.append(LN(L[i][0], L[i][1], Rt[i][0], Rt[i][1], joint, .8, opacity=.8))
    out.append(PA(poly_d(L), 'none', stroke=edge, stroke_width=1.6, stroke_linejoin='round'))
    out.append(PA(poly_d(Rt), 'none', stroke=edge, stroke_width=1.6, stroke_linejoin='round'))
    d.add(out)


# ------------------------------------------------------------------ lamps, rock, bollards
def lamp(d, x, top, base, s):
    night = d.night
    pole = d.lg('pole', [(0, '#5a5e65'), (.4, '#2e3136'), (1, '#16171a')], 0, 0, 1, 0)
    out = []
    if night:
        out.append(E(x, base + 2, 70 * s, 13 * s, d.rg('pool', [(0, '#ffcf7a', .42), (.6, '#ffcf7a', .12), (1, '#ffcf7a', 0)])))
    else:
        out.append(E(x + 4 * s, base, 12 * s, 2.6 * s, '#000', opacity=.25))
    out += [R(x - 6.5 * s, base - 13 * s, 13 * s, 13 * s, '#23252a'), R(x - 8 * s, base - 3.5 * s, 16 * s, 3.5 * s, '#18191c'),
            R(x - 6.5 * s, base - 13 * s, 3 * s, 13 * s, '#3d4046'),
            R(x - 2.7 * s, top + 24 * s, 5.4 * s, base - 13 * s - top - 24 * s, pole),
            R(x - 5 * s, top + 19 * s, 10 * s, 6 * s, '#222429')]
    out.append(PG([(x - 9.5 * s, top + 8 * s), (x + 9.5 * s, top + 8 * s), (x + 6 * s, top + 19.5 * s), (x - 6 * s, top + 19.5 * s)],
                  '#fff3cc' if night else '#ece3cc'))
    if not night:
        out.append(PG([(x + 3 * s, top + 8 * s), (x + 9.5 * s, top + 8 * s), (x + 6 * s, top + 19.5 * s), (x + 2 * s, top + 19.5 * s)], '#cfc4aa'))
    out.append(PG([(x - 15 * s, top + 8.5 * s), (x + 15 * s, top + 8.5 * s), (x + 8.5 * s, top), (x - 8.5 * s, top)], '#1d1f23'))
    out.append(R(x - 15 * s, top + 7.6 * s, 30 * s, 1.6 * s, '#393c42'))
    if night:
        out += [C(x, top + 14 * s, 55 * s, d.rg('lglow', [(0, '#ffe4a6', .55), (.35, '#ffcf7a', .22), (1, '#ffcf7a', 0)])),
                E(x, top + 14 * s, 9 * s, 6 * s, '#fffaf0')]
    d.add(out)


def bollard(d, x, top, base):
    night = d.night
    out = []
    if night:
        out.append(E(x, base, 46, 9, d.rg('bpool', [(0, '#ffd27a', .4), (1, '#ffd27a', 0)])))
    out += [R(x - 12, top, 24, base - top, '#24262b'), R(x - 12, top, 4, base - top, '#3a3d43'), R(x - 13.5, top - 3, 27, 4, '#1a1b1e'),
            R(x - 9, top + 5, 18, 15, '#ffe6a8' if night else '#efe5cc'), R(x - 14, base - 4, 28, 4, '#18191c')]
    if night:
        out.append(C(x, top + 12, 34, d.rg('bglow', [(0, '#ffe1a0', .5), (1, '#ffe1a0', 0)])))
    d.add(out)


def rock(d, x0, y0, w, h):
    night = d.night
    g = d.lg('rockg', [(0, '#585c63'), (1, '#3a3d42')] if night else [(0, '#d9dadc'), (.5, '#b6b8bc'), (1, '#8d9096')], 0, 0, .4, 1)
    shape = [(x0 + w * .02, y0 + h), (x0 + w * .05, y0 + h * .55), (x0 + w * .2, y0 + h * .22), (x0 + w * .45, y0 + h * .05), (x0 + w * .72, y0 + h * .12),
             (x0 + w * .92, y0 + h * .45), (x0 + w, y0 + h)]
    d.add(E(x0 + w * .5, y0 + h, w * .55, h * .1, '#000', opacity=.25), PG(shape, g),
          PA('M%s %sQ%s %s %s %s' % (n(x0 + w * .22), n(y0 + h * .3), n(x0 + w * .4), n(y0 + h * .08), n(x0 + w * .62), n(y0 + h * .14)), 'none',
             stroke='#ffffff' if not night else '#6b6f77', stroke_width=2.2, stroke_opacity=.55, stroke_linecap='round'))


def tufts(d, seed, x0, x1, y, h, k):
    rnd = random.Random(seed)
    tones = TREE_NIGHT if d.night else TREE_DAY
    d.add([leaf_use(rnd.uniform(x0, x1), y + rnd.uniform(-2, 2), rnd.uniform(-160, -20), h * rnd.uniform(.6, 1.1), tones[rnd.randrange(3, 6)])
           for i in range(k)])


# ------------------------------------------------------------------ the front: hedge, footpath, kerb, road
def front_hedge(d):
    rnd = random.Random(505)
    tones = TREE_NIGHT if d.night else TREE_DAY
    x0, x1, y0, y1 = 247, 1547, 717, 774
    top = []
    x = x0
    while x <= x1:
        top.append((x, y0 + 4 + 3 * math.sin(x * .05) + rnd.uniform(-2, 2)))
        x += 11
    out = [E((x0 + x1) / 2, y1, (x1 - x0) * .52, 6, '#000', opacity=.22), PA(poly_d([(x0, y1)] + top + [(x1, y1)]) + 'Z', tones[2])]
    lv = []
    for i in range(int((x1 - x0) / 2.1)):
        x = rnd.uniform(x0 + 2, x1 - 2)
        y = rnd.uniform(y0 + 3, y1 - 3)
        up = 1 - (y - y0) / (y1 - y0)
        lv.append((int(clamp(2.5 + up * 3 + rnd.uniform(-1, 1), 1, 7)), x, y, rnd.uniform(-170, -10), rnd.uniform(7, 11)))
    lv.sort()
    out.extend(grouped([(tones[k], 'lf2', x, y, a, L) for k, x, y, a, L in lv]))
    wc = ('#ffffff', '#fffbe9', '#ffe98a') if not d.night else ('#7d8396', '#727789', '#7a6c3c')
    for i in range(130):
        x = rnd.uniform(x0 + 4, x1 - 4)
        y = rnd.uniform(y0 + 3, y0 + 18)
        out.append(C(x, y, rnd.uniform(1.3, 2.1), wc[rnd.randrange(3)]))
    d.add(out)


def footpath(d):
    night = d.night
    g = d.lg('fp', [(0, '#5f5c59'), (1, '#4f4c49')] if night else [(0, '#e7e1d7'), (1, '#d8d1c5')], 0, 772, 0, 832, user=True)
    joint = '#45423f' if night else '#c3bbae'
    out = [R(0, 772, GW, 60, g)]
    rows = (772, 790, 810, 832)
    for i in range(3):
        a, b = rows[i], rows[i + 1]
        if i:
            out.append(LN(0, a, GW, a, joint, 1))
        x = (i % 2) * 46 - 20
        while x < GW:
            out.append(LN(x, a, x, b, joint, .9))
            x += 92
    out.append(R(0, 772, GW, 7, d.lg('fps', [(0, '#000', .2), (1, '#000', 0)], 0, 772, 0, 779, user=True)))
    d.add(out)


def road(d):
    night = d.night
    out = [R(0, 832, GW, 5, '#77736d' if night else '#d8d3cb'), R(0, 837, GW, 11, '#57544f' if night else '#a9a49c')]
    for x in range(40, GW, 84):
        out.append(LN(x, 837, x, 848, '#45423e' if night else '#8f8a82', 1))
    out.append(R(0, 848, GW, 4, '#141518' if night else '#2a2c30'))
    g = d.lg('asph', [(0, '#24262a'), (1, '#18191c')] if night else [(0, '#4b4e53'), (1, '#35383c')], 0, 852, 0, 941, user=True)
    out.append(R(0, 852, GW, 89, g))
    rnd = random.Random(808)
    dots = ''.join('<circle cx="%s" cy="%s" r="%s" fill="%s" opacity="%s"/>' % (n(rnd.uniform(0, 26)), n(rnd.uniform(0, 18)), n(rnd.uniform(.35, .7)),
                   '#ffffff' if rnd.random() < .5 else '#000000', n(rnd.uniform(.08, .2))) for i in range(9))
    d.raw('grit', '<pattern id="grit" width="26" height="18" patternUnits="userSpaceOnUse">%s</pattern>' % dots)
    out.append(R(0, 852, GW, 89, 'url(#grit)'))
    out.append(R(0, 856.5, GW, 2.2, '#e9e7e2', opacity=.3 if night else .55))
    for a, b in ((-60, 205), (470, 735), (1000, 1265), (1530, 1795)):
        out.append(R(a, 899, b - a, 5.5, '#d8d6d0' if night else '#f3f2ee', opacity=.6 if night else .92))
    d.add(out)


def dapple(d):
    """Soft shade of the trees on the footpath and the road (day), pools of lamp light (night)."""
    if d.night:
        warm = d.rg('wpool', [(0, '#ffcc70', .32), (.5, '#ffcc70', .1), (1, '#ffcc70', 0)])
        d.add(E(1556, 800, 120, 30, warm), E(289, 812, 70, 20, warm), E(1386, 812, 70, 20, warm),
              E(1556, 905, 26, 36, '#ffcf7a', opacity=.16, filter=d.blur('refl', 6)),
              E(300, 905, 18, 30, '#ffcf7a', opacity=.12, filter=d.blur('refl', 6)), E(1380, 905, 18, 30, '#ffcf7a', opacity=.12, filter=d.blur('refl', 6)))
        return
    return


# ------------------------------------------------------------------ the whole garden
def ashoka_row(d):
    """Two Ashoka drawings, each used several times at different sizes: along the back boundary in the corners, and one
    nearer on each side that shows between the two front trees."""
    ashoka_defs(d)
    for k, seed in (('ashA', 91), ('ashB', 92)):
        d.raw(k, '<g id="%s">%s</g>' % (k, ''.join(ashoka_items(d, seed, 0, 0, 1000, d.night, gid=k, density=.6, shadow=False))))
    out = []
    for gid, x, by, H in (('ashB', 14, 606, 236), ('ashA', 58, 608, 252), ('ashB', 1614, 608, 250), ('ashA', 1658, 606, 240),   # far row
                          ('ashA', 96, 641, 470), ('ashB', 1576, 641, 476)):                                              # nearer
        out.append(E(x, by, H * .125, H * .02, '#000', opacity=.3 if d.night else .2))
        out.append('<use href="#%s" transform="translate(%s %s) scale(%s)"/>' % (gid, n(x), n(by), n(H / 1000.0)))
    d.add(out)


def garden(night):
    d = Doc((0, 0, GW, GH), night=night)
    leaf_defs(d)
    skyline(d)   # no sky here: the sky and the drifting clouds are layers behind the garden (sky-*.svg, cloud*.svg)
    far_trees(d)
    border(d)
    lawn(d)
    path(d, LEFT_PATH, 12, .62, 615)
    path(d, RIGHT_PATH, 10, .45, 625)
    tufts(d, 1, 120, 260, 730, 9, 40)
    ashoka_row(d)   # rows of Ashoka trees at both sides (the front pair of each side is tree-l / tree-r)
    lamp(d, 433, 485, 635, .62)
    lamp(d, 1163, 495, 635, .6)
    d.add(flower_bush_items(d, 52, 255, 532, 100, 60, night, bloom=1.3))
    d.add(flower_bush_items(d, 51, -12, 425, 178, 205, night, bloom=1.5))
    d.add(flower_bush_items(d, 53, 1380, 452, 300, 180, night, bloom=1.5))
    d.add(lily_items(d, 61, 66, 595, 136, 58, night), lily_items(d, 62, 1372, 597, 190, 38, night))
    rock(d, 13, 637, 114, 56)
    d.add(flower_bush_items(d, 55, -14, 664, 150, 112, night, petals=('#ff6b8b', '#e8355e', '#ff9bb0', '#b81f45', '#ffc6d3'), bloom=1.4))
    lamp(d, 304, 405, 680, 1.0)
    front_hedge(d)
    bollard(d, 289, 684, 797)
    bollard(d, 1386, 684, 797)
    d.add(flower_bush_items(d, 54, 1556, 636, 124, 140, night, bloom=1.4))
    lamp(d, 1556, 315, 760, 1.25)
    footpath(d)
    road(d)
    dapple(d)
    if night:   # the lamps light the leaves around them
        warm = d.rg('tglow', [(0, '#ffcf7a', .2), (1, '#ffcf7a', 0)])
        d.add(C(304, 420, 120, warm), C(1556, 335, 150, warm), C(433, 495, 70, warm), C(1163, 505, 70, warm))
    return d


def front_tree(path_out, seed, W, H, x_near, x_far, gid):
    """The front trees beside the building: two Ashoka trees. The near one stands at the building's corner; the other,
    a little smaller, is the same tree again further out (it is often half off the screen)."""
    d = Doc((0, 0, W, H))
    ashoka_defs(d)
    d.raw(gid, '<g id="%s">%s</g>' % (gid, ''.join(ashoka_items(d, seed, 0, 0, H - 8, False, gid=gid, density=.85, shadow=False))))
    d.add('<use href="#%s" transform="translate(%s %s) scale(.93)"/>' % (gid, n(x_far), n(H - 4)),
          '<use href="#%s" transform="translate(%s %s)"/>' % (gid, n(x_near), n(H - 4)))
    d.save(path_out)


def main():
    os.makedirs(OUT, exist_ok=True)
    for night in (False, True):
        garden(night).save(os.path.join(OUT, 'garden-%s.svg' % ('night' if night else 'day')))
        sky_doc(night).save(os.path.join(OUT, 'sky-%s.svg' % ('night' if night else 'day')))
    for i in range(CLOUD_SHAPES):
        cloud_file(os.path.join(OUT, 'cloud%d.svg' % (i + 1)), i)
    front_tree(os.path.join(OUT, 'tree-l.svg'), 81, 380, 900, 303, 65, 'fl')   # app.js puts the right edge at the building's corner
    front_tree(os.path.join(OUT, 'tree-r.svg'), 82, 380, 900, 77, 315, 'fr')    # and this one's left edge
    for f in ('garden-day.svg', 'garden-night.svg', 'sky-day.svg', 'sky-night.svg', 'cloud1.svg', 'tree-l.svg', 'tree-r.svg'):
        print(f, os.path.getsize(os.path.join(OUT, f)))


if __name__ == '__main__':
    main()
