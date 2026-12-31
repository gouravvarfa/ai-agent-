"""Furniture and fittings for the drawn office: each function returns SVG pieces in building units."""
import random

from svgkit import R, E, C, PG, PA, LN, PL, TX, G, n, SERIF

DAY = dict(
    slab_top='#f6f6f7', slab_face='#dcdde1', slab_groove='#a7aab0', slab_low='#c4c6cb', slab_shadow='#7a7066',
    ceil_dk='#e8c8a6', ceil='#f1d8bd', ceil_lt='#f7e6d3', cove='#fff9ef', cove_glow='#ffe8c0',
    wall_hi='#f6e0c6', wall_mid='#eecdaa', wall_lo='#e4c09b', seam='#d2a982', seam_hi='#fbead6',
    ivory_hi='#faeedf', ivory_mid='#f3e2cc', ivory_lo='#ead3b6',
    walnut_hi='#70432a', walnut='#57331d', walnut_lo='#3b2112',
    teak_hi='#a45c28', teak='#86461b', teak_lo='#5f300f',
    base='#d6bfa2', floor_back='#e0cdb7', floor_mid='#f2e7da', floor_front='#e8d9c6',
    frame='#1b1b1e', frame_hi='#3d3d42',
    board='#2a2b2f', board_hi='#36373c', board_seam='#3d3e43',
    white='#f7f4ef', white_mid='#ece7df', white_lo='#d7d0c4',
    leather='#19191c', leather_hi='#34343a',
    beige='#e3cdb3', beige_lo='#c7ab8c', beige_hi='#f2e3d0',
    marble='#f3f1ee', marble_lo='#e2ddd6', vein='#b6b0a8',
    stone_top='#eceae6', stone='#d4d1cb', stone_lo='#b3afa7', paver='#e0dcd5', paver_lo='#cbc6bd', paver_seam='#bdb8ae',
    riser='#c9bfb2', tread='#f1ece4',
    glass_op=.09, streak_op=.16,
    gold_hi='#f8e3a0', gold='#dab25a', gold_lo='#9e7526',
    sky_through='none',
)
NIGHT = dict(DAY)
NIGHT.update(
    slab_top='#8e8a85', slab_face='#6e6b67', slab_groove='#4b4946', slab_low='#5d5b58', slab_shadow='#3a332c',
    board='#18191c', board_hi='#222327', board_seam='#2a2b2f',
    ceil_dk='#e9c49c', ceil='#f3d6b4', ceil_lt='#f9e6cc', cove='#fffaf0', cove_glow='#ffdca0',
    wall_hi='#f7dcbc', wall_mid='#efc89f', wall_lo='#e2b88e',
    stone_top='#7f7a73', stone='#69655f', stone_lo='#4f4b46', paver='#7b766e', paver_lo='#67625b', paver_seam='#56524c',
    riser='#5f5850', tread='#8f877c',
    glass_op=.06, streak_op=.08,
)


def shade(d):
    return d.rg('shd', [(0, '#000', .38), (.6, '#000', .14), (1, '#000', 0)])


def glow_grad(d):
    return d.rg('dlg', [(0, '#fffef8', 1), (.35, '#ffefcf', .8), (1, '#ffd9a0', 0)])


def downlight(d, x, y, s=1.0):
    k = 1.5 if d.night else 1.0
    return [C(x, y, 6 * s * k, glow_grad(d)), E(x, y, 2.3 * s, 1.0 * s, '#fffef9')]


def wash(d, x, y, rx, ry, op):
    g = d.rg('washg', [(0, '#fff6e6', .95), (.5, '#fff0d8', .35), (1, '#fff0d8', 0)], cx=.5, cy=0, r=.95)
    return E(x, y, rx, ry, g, opacity=op * (1.25 if d.night else 1))


def cove(d, ytop, ybot, tl, tr, bl, br):
    P = d.p
    i = 2.6
    inner = [(tl + i * 1.8, ytop + i), (tr - i * 1.8, ytop + i), (br - i, ybot - i), (bl + i, ybot - i)]
    d.blur('fb2', 2.2)
    return [PG([(tl, ytop), (tr, ytop), (br, ybot), (bl, ybot)], P['ceil_dk'], opacity=.6),
            PG(inner, P['cove']),
            PG(inner, 'none', stroke=P['cove_glow'], stroke_width=3.4 if d.night else 2.6, filter='url(#fb2)')]


def post(d, x0, x1, y0, y1):
    P = d.p
    return [R(x0, y0, x1 - x0, y1 - y0, P['frame']), R(x0 + .5, y0, .8, y1 - y0, P['frame_hi'])]


def glass(d, poly, streaks=()):
    P = d.p
    out = [PG(poly, '#ffffff', opacity=P['glass_op'])]
    for s in streaks:
        out.append(PG(s, '#ffffff', opacity=P['streak_op']))
    return out


def cream_wall(d, x0, y0, x1, y1, seams=(), ivory=False):
    P = d.p
    if ivory:
        g = d.lg('ivw', [(0, P['ivory_hi']), (.6, P['ivory_mid']), (1, P['ivory_lo'])])
    else:
        g = d.lg('crw', [(0, P['wall_hi']), (.6, P['wall_mid']), (1, P['wall_lo'])])
    out = [R(x0, y0, x1 - x0, y1 - y0, g)]
    for sx in seams:
        out += [R(sx - .25, y0, .5, y1 - y0, P['seam']), R(sx + .3, y0, .35, y1 - y0, P['seam_hi'], opacity=.8)]
    return out


def wood_wall(d, x0, y0, x1, y1, kind='walnut', slat=9.0, seed=1):
    P = d.p
    g = d.lg('wd_' + kind, [(0, P[kind + '_hi']), (.45, P[kind]), (1, P[kind + '_lo'])])
    out = [R(x0, y0, x1 - x0, y1 - y0, g)]
    rnd = random.Random(seed)
    x, i = x0, 0
    h = y1 - y0
    while x < x1 - .5:
        w = min(slat, x1 - x)
        if i % 2:
            out.append(R(x, y0, w, h, '#000', opacity=.07))
        out.append(R(x + w - .45, y0, .45, h, P[kind + '_lo'], opacity=.8))
        for k in range(2):
            gx = x + w * (.3 + .4 * k) + rnd.uniform(-.8, .8)
            out.append(PA('M%s %sC%s %s %s %s %s %s' % (n(gx), n(y0), n(gx + rnd.uniform(-1.4, 1.4)), n(y0 + h * .33),
                                                       n(gx + rnd.uniform(-1.4, 1.4)), n(y0 + h * .66), n(gx + rnd.uniform(-1, 1)), n(y1)),
                          'none', stroke=P[kind + '_hi'], stroke_width=.32, opacity=.4))
        x += w
        i += 1
    return out


def floor_band(d, x0, x1, yb, yf, yfront):
    P = d.p
    g = d.lg('flr', [(0, P['floor_back']), (.45, P['floor_mid']), (1, P['floor_front'])])
    return [R(x0, yb, x1 - x0, yf - yb, P['base']), R(x0, yb, x1 - x0, .5, '#b39a7e', opacity=.6),
            R(x0, yf, x1 - x0, yfront - yf, g), R(x0, yf + .5, x1 - x0, .9, '#ffffff', opacity=.45)]


def sign(d, x, y, w, h, label, size, tl):
    g = d.lg('wsign', [(0, '#3a2011'), (.35, '#5c341c'), (.7, '#4a2915'), (1, '#321b0e')], 0, 0, 1, .25)
    d.blur('fb1', 1.1)
    out = [R(x + 1.8, y + 2.6, w, h, '#2a170b', opacity=.28, filter='url(#fb1)'),
           R(x, y, w, h, g, rx=.8, stroke='#22120a', stroke_width=.6)]
    for k in range(4):
        yy = y + h * (.17 + .22 * k)
        out.append(PA('M%s %sC%s %s %s %s %s %s' % (n(x + 1), n(yy), n(x + w * .3), n(yy - .9), n(x + w * .65), n(yy + 1), n(x + w - 1), n(yy - .3)),
                      'none', stroke='#7d4c29', stroke_width=.3, opacity=.5))
    out.append(R(x + .6, y + .6, w - 1.2, .7, '#90603a', opacity=.6))
    if d.night:
        d.blur('fb1', 1.1)
        out.append(TX(x + w / 2, y + h * .5 + size * .36, label, size, '#ffe7b8', textLength=tl, lengthAdjust='spacingAndGlyphs', filter='url(#fb1)', opacity=.6))
    out.append(TX(x + w / 2, y + h * .5 + size * .36, label, size, '#fffaf1', textLength=tl, lengthAdjust='spacingAndGlyphs'))
    return out


def pot(d, cx, top, bot, wtop, wbot, kind='white'):
    if kind == 'gold':
        g = d.lg('potg', [(0, '#a5772a'), (.4, '#e6c670'), (1, '#966b22')], 0, 0, 1, 0)
        rim = '#caa44e'
    elif kind == 'dark':
        g = d.lg('potd', [(0, '#2b2b2e'), (.35, '#4a4a50'), (1, '#1f1f22')], 0, 0, 1, 0)
        rim = '#55555b'
    else:
        g = d.lg('potw', [(0, '#d3d1cb'), (.3, '#ffffff'), (.7, '#f0efeb'), (1, '#c6c4bd')], 0, 0, 1, 0)
        rim = '#f9f8f4'
    return [E(cx, bot, wbot * .8, max(1.4, wbot * .09), shade(d)),
            PA('M%s %sL%s %sL%s %sL%s %sZ' % (n(cx - wtop / 2), n(top), n(cx + wtop / 2), n(top), n(cx + wbot / 2), n(bot), n(cx - wbot / 2), n(bot)), g),
            R(cx - wtop / 2 - .5, top - 1.1, wtop + 1, 2.1, rim, rx=.6)]


def office_chair(d, cx, by, H, back=False):
    """Black mesh office chair on five wheels; H is its full height, by the floor line."""
    P = d.p
    s = H / 79.0
    c, hi = P['leather'], P['leather_hi']
    base = [E(cx, by - .6 * s, 31 * s, 3.2 * s, shade(d)),
            PA('M%s %sL%s %sL%s %s' % (n(cx - 26 * s), n(by - 4 * s), n(cx), n(by - 11 * s), n(cx + 26 * s), n(by - 4 * s)), 'none',
               stroke=c, stroke_width=3 * s, stroke_linecap='round', stroke_linejoin='round'),
            LN(cx, by - 11 * s, cx, by - 3 * s, c, 3 * s)]
    for wx in (cx - 26 * s, cx, cx + 26 * s):
        base.append(C(wx, by - 2.3 * s, 2.4 * s, '#101012'))
    lift = [R(cx - 2 * s, by - 35 * s, 4 * s, 25 * s, '#2b2b2f'), R(cx - .7 * s, by - 35 * s, .9 * s, 25 * s, '#5c5c63')]
    seat = [R(cx - 24 * s, by - 43 * s, 48 * s, 9 * s, c, rx=4 * s), R(cx - 22 * s, by - 42.5 * s, 44 * s, 1.4 * s, hi, rx=.7 * s, opacity=.8)]
    backrest = [PA('M%s %sQ%s %s %s %sL%s %sQ%s %s %s %sL%s %sQ%s %s %s %sL%s %sQ%s %s %s %sZ' % (
        n(cx - 21 * s), n(by - 72 * s), n(cx - 21 * s), n(by - 79 * s), n(cx - 13 * s), n(by - 79 * s),
        n(cx + 13 * s), n(by - 79 * s), n(cx + 21 * s), n(by - 79 * s), n(cx + 21 * s), n(by - 72 * s),
        n(cx + 18 * s), n(by - 47 * s), n(cx + 17 * s), n(by - 43 * s), n(cx + 10 * s), n(by - 43 * s),
        n(cx - 10 * s), n(by - 43 * s), n(cx - 17 * s), n(by - 43 * s), n(cx - 18 * s), n(by - 47 * s)), c)]
    for k in range(5):
        yy = by - (73 - k * 6.5) * s
        backrest.append(LN(cx - 17 * s, yy, cx + 17 * s, yy, hi, .5 * s, opacity=.55))
    backrest.append(PA('M%s %sQ%s %s %s %s' % (n(cx - 16 * s), n(by - 76 * s), n(cx), n(by - 78.5 * s), n(cx + 16 * s), n(by - 76 * s)), 'none', stroke='#55555c', stroke_width=.8 * s))
    arms = []
    for k in (-1, 1):
        arms += [R(cx + k * 25 * s - 1.6 * s, by - 56 * s, 3.2 * s, 14 * s, c, rx=1.2 * s), R(cx + k * 25 * s - 5 * s, by - 58 * s, 10 * s, 3 * s, c, rx=1.5 * s)]
    if back:
        return base + lift + seat + arms + backrest
    return base + lift + backrest + arms + seat


def exec_chair_top(d, x0, x1, y0, y1):
    P = d.p
    w = x1 - x0
    cx = (x0 + x1) / 2
    g = d.lg('lth', [(0, '#2f2f34'), (.5, '#1b1b1f'), (1, '#0f0f12')], 0, 0, 1, 0)
    out = [PA('M%s %sQ%s %s %s %sQ%s %s %s %sL%s %sL%s %sZ' % (n(x0 + w * .06), n(y1), n(x0), n(y0 + 8), n(cx), n(y0), n(x1), n(y0 + 8), n(x1 - w * .06), n(y1), n(x1 - w * .06), n(y1), n(x0 + w * .06), n(y1)), g)]
    for k in (1, 2, 3):
        xx = x0 + w * k / 4
        out.append(LN(xx, y0 + 6, xx, y1, '#3a3a40', .7, opacity=.8))
    out.append(PA('M%s %sQ%s %s %s %s' % (n(x0 + w * .15), n(y0 + 14), n(cx), n(y0 + 10), n(x1 - w * .15), n(y0 + 14)), 'none', stroke='#3f3f46', stroke_width=.8))
    out.append(PA('M%s %sQ%s %s %s %s' % (n(x0 + w * .22), n(y0 + 3.5), n(cx), n(y0 + 1), n(x1 - w * .22), n(y0 + 3.5)), 'none', stroke='#5a5a62', stroke_width=.9, opacity=.8))
    return out


def meet_chair(d, cx, by, H, turn=0):
    """Beige leather meeting chair seen from behind (it faces the table)."""
    P = d.p
    s = H / 70.0
    c, lo, hi = P['beige'], P['beige_lo'], P['beige_hi']
    chrome = '#c9ccd1'
    out = [E(cx, by - .6 * s, 25 * s, 2.8 * s, shade(d)),
           PA('M%s %sL%s %sL%s %s' % (n(cx - 22 * s), n(by - 3.5 * s), n(cx), n(by - 10 * s), n(cx + 22 * s), n(by - 3.5 * s)), 'none',
              stroke=chrome, stroke_width=2.4 * s, stroke_linecap='round', stroke_linejoin='round'),
           LN(cx, by - 10 * s, cx, by - 2.5 * s, chrome, 2.4 * s)]
    for wx in (cx - 22 * s, cx, cx + 22 * s):
        out.append(C(wx, by - 2 * s, 2 * s, '#2a2a2e'))
    out += [R(cx - 1.8 * s, by - 30 * s, 3.6 * s, 21 * s, chrome), R(cx - 20 * s, by - 36 * s, 40 * s, 7 * s, lo, rx=3 * s)]
    g = d.lg('beigeg', [(0, hi), (.55, c), (1, lo)], 0, 0, 1, 0)
    body = [PA('M%s %sQ%s %s %s %sQ%s %s %s %sL%s %sQ%s %s %s %sZ' % (
        n(cx - 19 * s), n(by - 33 * s), n(cx - 21 * s), n(by - 70 * s), n(cx), n(by - 70 * s), n(cx + 21 * s), n(by - 70 * s), n(cx + 19 * s), n(by - 33 * s),
        n(cx + 15 * s), n(by - 30 * s), n(cx), n(by - 30 * s), n(cx - 15 * s), n(by - 30 * s)), g)]
    body.append(PA('M%s %sQ%s %s %s %s' % (n(cx - 15 * s), n(by - 64 * s), n(cx), n(by - 67 * s), n(cx + 15 * s), n(by - 64 * s)), 'none', stroke=hi, stroke_width=.8 * s, opacity=.9))
    body.append(LN(cx, by - 66 * s, cx, by - 33 * s, lo, .5 * s, opacity=.6))
    for k in (-1, 1):
        body.append(R(cx + k * 20.5 * s - 2.2 * s, by - 45 * s, 4.4 * s, 13 * s, lo, rx=1.8 * s))
    if turn:
        return [G(out + body, transform='rotate(%s %s %s)' % (n(turn), n(cx), n(by)))]
    return out + body


def desk_white(d, x0, x1, top, bot, legs=(), drawer=None, thick=5.0):
    P = d.p
    out = [E((x0 + x1) / 2, bot - .5, (x1 - x0) * .5, 2.4, shade(d))]
    if drawer:
        a, b = drawer
        out += [R(a, top + thick, b - a, bot - top - thick, P['white_mid']), R(a, top + thick, .7, bot - top - thick, P['white_lo']),
                R(b - .7, top + thick, .7, bot - top - thick, P['white_lo'])]
        dh = (bot - top - thick) / 3
        for k in (1, 2):
            out.append(R(a + 1, top + thick + dh * k, b - a - 2, .5, P['white_lo']))
        for k in range(3):
            out.append(R((a + b) / 2 - 3, top + thick + dh * k + dh * .45, 6, .8, '#b8b0a3'))
    for lx in legs:
        out += [R(lx - 1.6, top + thick, 3.2, bot - top - thick, P['white_mid']), R(lx + .6, top + thick, 1, bot - top - thick, P['white_lo'])]
    g = d.lg('deskt', [(0, '#fdfbf8'), (1, P['white_mid'])])
    out += [R(x0, top, x1 - x0, thick * .45, g), R(x0, top + thick * .45, x1 - x0, thick * .55, P['white_lo']), R(x0, top + thick - .5, x1 - x0, .5, '#b9b0a2')]
    return out


def laptop_back(d, x0, x1, y0, y1):
    g = d.lg('lid', [(0, '#f1f2f4'), (.5, '#d9dbdf'), (1, '#c3c6cb')], 0, 0, 1, 1)
    w = x1 - x0
    return [R(x0, y0, w, y1 - y0 - 1.4, g, rx=1.2, stroke='#aeb2b8', stroke_width=.4),
            C((x0 + x1) / 2, y0 + (y1 - y0) * .42, min(w, y1 - y0) * .09, '#eef0f2', stroke='#b9bdc3', stroke_width=.35),
            R(x0 - 1.2, y1 - 1.6, w + 2.4, 1.6, '#a9adb3', rx=.6)]


def tv(d, x0, y0, x1, y1):
    g = d.lg('tvs', [(0, '#1d2026'), (.5, '#0a0b0e'), (1, '#15171b')], 0, 0, 1, 1)
    return [R(x0 + 1, y0 + 2, x1 - x0, y1 - y0, '#000', opacity=.18),
            R(x0, y0, x1 - x0, y1 - y0, '#111214', rx=.8), R(x0 + 1, y0 + 1, x1 - x0 - 2, y1 - y0 - 2, g),
            PG([(x0 + 1, y0 + 1), (x0 + (x1 - x0) * .42, y0 + 1), (x0 + (x1 - x0) * .2, y1 - 1), (x0 + 1, y1 - 1)], '#ffffff', opacity=.035)]


def monitor(d, x0, y0, w, h, stand_x, base_y):
    g = d.lg('scr', [(0, '#1d2026'), (.5, '#0a0b0e'), (1, '#15171b')], 0, 0, 1, 1)
    sx = stand_x
    return [PA('M%s %sh6l1 %sh-8z' % (n(sx - 3), n(y0 + h), n(base_y - y0 - h)), '#2a2b30'),
            R(sx - 11, base_y - .2, 22, 1.8, '#1f2024', rx=.9),
            R(x0, y0, w, h, '#1c1d21', rx=.9), R(x0 + .9, y0 + .9, w - 1.8, h - 2.8, g),
            PG([(x0 + .9, y0 + .9), (x0 + w * .45, y0 + .9), (x0 + w * .2, y0 + h - 1.9), (x0 + .9, y0 + h - 1.9)], '#ffffff', opacity=.035)]


def armchair(d, x0, x1, y0, y1):
    P = d.p
    w, h = x1 - x0, y1 - y0
    g = d.lg('armg', [(0, P['beige_hi']), (.6, P['beige']), (1, P['beige_lo'])])
    out = [E((x0 + x1) / 2, y1 - .3, w * .55, 2.3, shade(d))]
    for lx in (x0 + w * .14, x1 - w * .14):
        out.append(R(lx - 1, y1 - h * .14, 2, h * .14, '#5b3a22'))
    out += [R(x0 + w * .1, y0, w * .8, h * .62, g, rx=w * .12),
            R(x0, y0 + h * .32, w * .2, h * .56, g, rx=w * .08), R(x1 - w * .2, y0 + h * .32, w * .2, h * .56, g, rx=w * .08),
            R(x0 + w * .16, y0 + h * .55, w * .68, h * .3, P['beige'], rx=w * .07),
            R(x0 + w * .18, y0 + h * .56, w * .64, h * .05, P['beige_hi'], rx=w * .03, opacity=.9)]
    return out


def books(x, ybot, spec):
    out = []
    for w, h, c in spec:
        out.append(R(x, ybot - h, w, h, c))
        out.append(R(x, ybot - h + h * .15, w, .5, '#000', opacity=.15))
        x += w + .25
    return out


def gold_horse(d, x, ybot, s=1.0):
    """A small gold trophy cup on a dark base (it replaced a horse figure that did not read at this size)."""
    g = d.lg('goldg', [(0, d.p['gold_hi']), (.45, d.p['gold']), (1, d.p['gold_lo'])], 0, 0, 1, 0)
    k = s
    return [R(x - 5 * k, ybot - 3 * k, 10 * k, 3 * k, '#2b2b2e'), R(x - 5 * k, ybot - 3 * k, 10 * k, .7 * k, '#4a4a4f'),
            R(x - 3.2 * k, ybot - 4.4 * k, 6.4 * k, 1.4 * k, d.p['gold_lo']), R(x - .9 * k, ybot - 8 * k, 1.8 * k, 3.6 * k, g),
            PA('M%s %sC%s %s %s %s %s %sL%s %sC%s %s %s %s %s %sZ' % (n(x - 5.2 * k), n(ybot - 17 * k), n(x - 5.2 * k), n(ybot - 10 * k), n(x - 2 * k), n(ybot - 8 * k),
                                                         n(x), n(ybot - 8 * k), n(x), n(ybot - 8 * k), n(x + 2 * k), n(ybot - 8 * k), n(x + 5.2 * k), n(ybot - 10 * k),
                                                         n(x + 5.2 * k), n(ybot - 17 * k)), g),
            PA('M%s %sq%s %s %s %s' % (n(x - 5 * k), n(ybot - 15.5 * k), n(-3.2 * k), n(.4 * k), n(-.6 * k), n(4 * k)), 'none', stroke=d.p['gold'], stroke_width=.9 * k),
            PA('M%s %sq%s %s %s %s' % (n(x + 5 * k), n(ybot - 15.5 * k), n(3.2 * k), n(.4 * k), n(.6 * k), n(4 * k)), 'none', stroke=d.p['gold'], stroke_width=.9 * k),
            E(x, ybot - 17 * k, 5.2 * k, 1.1 * k, d.p['gold_lo']), R(x - 3 * k, ybot - 16 * k, 1.3 * k, 6 * k, '#fff6cf', opacity=.6, rx=.6 * k)]


def globe_lamp(d, x, ybot, r=8.0):
    g = d.rg('globeg', [(0, '#fff3c4'), (.5, '#e9c25a'), (1, '#a77a1f')], cx=.4, cy=.35, r=.7)
    return [R(x - 4, ybot - 1.2, 8, 1.2, d.p['gold_lo']), R(x - .7, ybot - 5, 1.4, 4, d.p['gold']), C(x, ybot - 5 - r, r, g),
            PA('M%s %sQ%s %s %s %s' % (n(x - r), n(ybot - 5 - r), n(x), n(ybot - 5 - r + 3), n(x + r), n(ybot - 5 - r)), 'none', stroke='#8a6318', stroke_width=.5, opacity=.7)]


def floor_lamp(d, x, shade_top, shade_bot, base_y, wt=32.0, wb=40.0):
    g = d.lg('lshade', [(0, '#fff6dc'), (.6, '#fde9be'), (1, '#f4d39a')])
    out = [E(x, base_y, 10, 1.6, shade(d)), E(x, base_y - .8, 7, 1.4, d.p['gold_lo']), R(x - .9, shade_bot, 1.8, base_y - shade_bot - 1, d.p['gold']),
           R(x - .3, shade_bot, .5, base_y - shade_bot - 1, d.p['gold_hi'])]
    out.append(E(x, shade_bot + 6, wb * .9, 14, d.rg('lampglow', [(0, '#ffe6b0', .55), (1, '#ffe6b0', 0)]), opacity=1.3 if d.night else .8))
    out.append(PG([(x - wt / 2, shade_top), (x + wt / 2, shade_top), (x + wb / 2, shade_bot), (x - wb / 2, shade_bot)], g))
    out.append(R(x - wb / 2, shade_bot - .8, wb, .8, '#f1c97f', opacity=.8))
    return out


def pendant(d, x, ytop, ydome, w=38.0, h=20.0):
    g = d.lg('pend', [(0, '#fdf3dd'), (.7, '#f3dfb9'), (1, '#e9cc96')])
    out = [LN(x, ytop, x, ydome, '#2a2a2e', .6),
           E(x, ydome + h + 6, w * .9, 16, d.rg('pglow', [(0, '#ffe3a6', .6), (1, '#ffe3a6', 0)]), opacity=1.3 if d.night else .85),
           PA('M%s %sQ%s %s %s %sZ' % (n(x - w / 2), n(ydome + h), n(x), n(ydome - h * .35), n(x + w / 2), n(ydome + h)), g),
           E(x, ydome + h, w / 2, 2.2, '#fff8e6'), E(x, ydome + h + .3, w * .3, 1.3, '#fffdf5')]
    return out


def round_table(d, cx, top, base_y, r=30.0, color='#f6f3ee'):
    return [E(cx, base_y, r * .55, 2.2, shade(d)), E(cx, base_y - .8, r * .28, 1.4, '#3a3a3e'), R(cx - 1.3, top + 2, 2.6, base_y - top - 2.5, '#3a3a3e'),
            E(cx, top + 2.2, r, 3.4, '#d9d2c6'), E(cx, top + 1.2, r, 3.4, color)]


def cafe_chair(d, cx, by, H=48.0, face=0):
    """Upholstered cafe chair: face -1 looks left, 1 looks right, 0 shows its back."""
    P = d.p
    s = H / 48.0
    c, lo, hi = '#cbbcae', '#a8968a', '#ddd1c5'
    leg = '#5b3d27'
    out = [E(cx, by - .3, 15 * s, 2 * s, shade(d))]
    if face == 0:
        out += [LN(cx - 11 * s, by - 20 * s, cx - 13 * s, by, leg, 1.4 * s), LN(cx + 11 * s, by - 20 * s, cx + 13 * s, by, leg, 1.4 * s),
                R(cx - 14 * s, by - 24 * s, 28 * s, 5 * s, lo, rx=2 * s),
                PA('M%s %sQ%s %s %s %sQ%s %s %s %sZ' % (n(cx - 14 * s), n(by - 21 * s), n(cx - 15 * s), n(by - 48 * s), n(cx), n(by - 48 * s),
                                                        n(cx + 15 * s), n(by - 48 * s), n(cx + 14 * s), n(by - 21 * s)), d.lg('cafeg', [(0, hi), (.6, c), (1, lo)], 0, 0, 1, 0))]
        return out
    k = face
    bx = cx - k * 10 * s
    out += [LN(cx - 9 * s, by - 20 * s, cx - 11 * s, by, leg, 1.4 * s), LN(cx + 9 * s, by - 20 * s, cx + 11 * s, by, leg, 1.4 * s),
            R(cx - 12 * s, by - 25 * s, 24 * s, 6 * s, c, rx=2.5 * s),
            PA('M%s %sQ%s %s %s %sL%s %sZ' % (n(bx - 3 * s * k), n(by - 22 * s), n(bx - 4 * s * k), n(by - 46 * s), n(bx + 3 * s * k), n(by - 47 * s),
                                              n(bx + 4 * s * k), n(by - 22 * s)), d.lg('cafeg', [(0, hi), (.6, c), (1, lo)], 0, 0, 1, 0)),
            R(cx - 11 * s, by - 24.5 * s, 22 * s, 1.2 * s, hi, rx=.6 * s, opacity=.9)]
    return out


def bar_stool(d, cx, by, H=50.0):
    s = H / 50.0
    wood = '#9a6a3f'
    return [E(cx, by - .3, 13 * s, 1.8 * s, shade(d)),
            LN(cx - 4 * s, by - 44 * s, cx - 10 * s, by, wood, 1.8 * s), LN(cx + 4 * s, by - 44 * s, cx + 10 * s, by, wood, 1.8 * s),
            LN(cx, by - 44 * s, cx, by, '#7d5330', 1.5 * s), LN(cx - 8.5 * s, by - 14 * s, cx + 8.5 * s, by - 14 * s, '#8a8f96', 1.2 * s),
            E(cx, by - 46 * s, 13 * s, 3.4 * s, '#7a4f2c'), E(cx, by - 47.2 * s, 13 * s, 3 * s, '#b07a49')]


def bollard(d, x0, x1, y0, y1):
    g = d.lg('bol', [(0, '#1c1c1f'), (.5, '#38383d'), (1, '#141416')], 0, 0, 1, 0)
    w = x1 - x0
    lit = d.lg('bollit', [(0, '#fff6d2'), (1, '#ffc766')])
    out = [E((x0 + x1) / 2, y1, w * 1.1, 2.4, shade(d)), R(x0, y0, w, y1 - y0, g, rx=1.2), R(x0 + 2, y0 + 3, w - 4, 18, lit, rx=.8)]
    k = 1.0 if d.night else .55
    out.append(E((x0 + x1) / 2, y0 + 12, w * 1.9, 22, d.rg('bolglow', [(0, '#ffd98c', .55), (1, '#ffd98c', 0)]), opacity=k))
    if d.night:
        out.append(E((x0 + x1) / 2, y1 + 1, w * 3.2, 7, d.rg('bolpool', [(0, '#ffcf7a', .45), (1, '#ffcf7a', 0)])))
    return out


def small_plant(d, cx, base, s=1.0, pot_kind='white', seed=3):
    """A little potted plant drawn into the building (desks, shelves, counters): it does not move."""
    rnd = random.Random(seed)
    out = []
    lf = d.lg('lfF', [(0, '#5ea233'), (.6, '#9dd04a'), (1, '#c2e46a')])
    lb = d.lg('lfB', [(0, '#2c6420'), (.7, '#4f8f2c'), (1, '#6aa83a')])
    for i in range(9):
        a = -160 + i * 17.5 + rnd.uniform(-6, 6)
        L = (8 + rnd.uniform(0, 4)) * s * (1.2 if -120 < a < -60 else 1)
        out.append(PA('M0 0C%s %s %s %s %s 0C%s %s %s %s 0 0Z' % (n(L * .25), n(-L * .2), n(L * .62), n(-L * .24), n(L), n(L * .62), n(L * .17), n(L * .25), n(L * .16)),
                      lb if i % 2 else lf, transform='translate(%s %s) rotate(%s)' % (n(cx + rnd.uniform(-1, 1) * s), n(base - 6 * s), n(a))))
    out += pot(d, cx, base - 6.5 * s, base, 8 * s, 6.5 * s, pot_kind)
    return out
