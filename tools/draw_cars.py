"""The cars on the road in front of the office, drawn in code (side view, front to the right, 220 tall).

Run:  python tools/draw_cars.py   -> pa/static/hq/vec/car1..7-day.svg and -night.svg
Same sizes as the old car photos, so app.js places them the same way: car1-4 saloons, car5 the black Defender-style
4x4, car6 the city bus, car7 the black Thar-style 4x4. The wheels turn (SVG animation inside the picture).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svgkit import Doc, R, E, C, PG, PA, LN, G, n

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'pa', 'static', 'hq', 'vec')
GROUND = 214


def shade(c, k):
    c = c.lstrip('#')
    v = [int(c[i:i + 2], 16) for i in (0, 2, 4)]
    if k >= 1:
        v = [x + (255 - x) * (k - 1) for x in v]
    else:
        v = [x * k for x in v]
    return '#%02x%02x%02x' % tuple(max(0, min(255, int(x))) for x in v)


def night_col(c):
    c = c.lstrip('#')
    r, g, b = [int(c[i:i + 2], 16) for i in (0, 2, 4)]
    return '#%02x%02x%02x' % (int(r * .36), int(g * .37), min(255, int(b * .4 + 4)))


def arch(cx, cy, r, y):
    """End points of a wheel arch of radius r around (cx, cy), where it meets the sill at height y."""
    dy = y - cy
    dx = (r * r - dy * dy) ** .5
    return cx + dx, cx - dx


def wheel(d, cx, cy, rt, rr, rim='silver', night=False, spokes=5, dur=.5):
    tire = '#141416' if not night else '#0a0a0c'
    out = [C(cx, cy, rt, tire), C(cx, cy, rt - 3, 'none', stroke='#2a2a2d' if not night else '#141416', stroke_width=2)]
    if rim == 'silver':
        rg = d.rg('rimS' + ('n' if night else ''), [(0, '#f4f6f8' if not night else '#6d727a'), (.6, '#b9bec6' if not night else '#4d5158'),
                                                     (1, '#7d838c' if not night else '#30333a')], cx=.4, cy=.35, r=.75)
        disc = '#4a4d52' if not night else '#26282c'
        sp = '#d9dde2' if not night else '#5b6068'
    else:
        rg = d.rg('rimB' + ('n' if night else ''), [(0, '#4a4c51' if not night else '#26272a'), (1, '#1c1d20' if not night else '#0f1012')], cx=.4, cy=.35, r=.75)
        disc = '#101113'
        sp = '#3b3d42' if not night else '#1e1f22'
    out.append(C(cx, cy, rr, rg))
    out.append(C(cx, cy, rr * .82, disc))
    spk = []
    for i in range(spokes):
        a = 360.0 / spokes * i
        w = rr * (.17 if rim == 'silver' else .26)
        spk.append(PG([(-w * .55, 0), (w * .55, 0), (w, -rr * .86), (-w, -rr * .86)], sp, transform='rotate(%s)' % n(a)))
    spk.append(C(0, 0, rr * .24, sp))
    spk.append(C(0, 0, rr * .1, '#8d939b' if not night else '#3d4046'))
    anim = '<animateTransform attributeName="transform" type="rotate" from="0" to="360" dur="%ss" repeatCount="indefinite" additive="sum"/>' % n(dur)
    out.append('<g transform="translate(%s %s)"><g>%s%s</g></g>' % (n(cx), n(cy), ''.join(spk), anim))
    out.append(C(cx, cy, rr, 'none', stroke='#ffffff' if not night else '#555a62', stroke_width=1.2, stroke_opacity=.35))
    return out


def ground_shadow(d, x0, x1):
    return E((x0 + x1) / 2, GROUND + 1, (x1 - x0) / 2, 6, d.rg('gshd', [(0, '#000', .3), (.7, '#000', .12), (1, '#000', 0)]))


def wells(d, W, sill, centers, r):
    clip = d.clip('well', R(0, 0, W, sill, '#000'))
    return G([C(cx, cy, r, '#0e0e10') for cx, cy in centers], clip_path=clip)


def glass_fill(d, night):
    if night:
        return d.lg('glassN', [(0, '#1a2234'), (.6, '#0c111c'), (1, '#090c14')])
    return d.lg('glass', [(0, '#9fb6cc'), (.35, '#5f7890'), (.7, '#2c3a4a'), (1, '#1d2732')])


# ------------------------------------------------------------------ a saloon
def saloon(body, night):
    W = 673
    d = Doc((0, 0, W, 220), night=night)
    base = night_col(body) if night else body
    hi, lo = shade(base, 1.28), shade(base, .58)
    # car paint: the top reflects the sky, a crisp horizon line at the shoulder, the bottom reflects the road
    paint = d.lg('paint', [(0, hi), (.4, shade(base, 1.08)), (.5, base), (.505, shade(base, .86)), (.8, shade(base, .74)), (1, lo)])
    wc = [(150, 172), (530, 172)]
    fr1, fr0 = arch(530, 172, 50, 188)
    rr1, rr0 = arch(150, 172, 50, 188)
    out = [ground_shadow(d, 20, 662), wells(d, W, 188, wc, 48)]
    out.append(PA('M18 186L12 166C8 150 10 134 24 124L44 114C90 106 130 104 166 102C196 78 226 56 262 48C300 40 350 38 386 42'
                  'C420 50 452 76 486 98C536 106 596 112 628 118C652 122 664 130 668 142L669 162C669 174 664 184 652 188'
                  'L%s 188A50 50 0 1 0 %s 188L%s 188A50 50 0 1 0 %s 188Z' % (n(fr1), n(fr0), n(rr1), n(rr0)), paint))
    out.append(PA('M176 102C204 80 232 59 264 52C302 44 350 43 382 46C412 54 440 76 466 97Z', glass_fill(d, night)))
    out.append(PG([(252, 54), (268, 51), (250, 101), (236, 102)], shade(base, .95)))   # rear pillar
    out.append(PG([(344, 43), (358, 43), (356, 99), (344, 99)], shade(base, .9)))   # middle pillar
    if not night:
        out.append(PA('M272 52C306 45 336 44 356 44L310 99L276 100Z', '#ffffff', opacity=.14))
    out.append(PA('M176 102C204 80 232 59 264 52C302 44 350 43 382 46C412 54 440 76 466 97', 'none', stroke=shade(base, .5), stroke_width=2.2))
    out.append(PA('M170 104L470 99', 'none', stroke='#d8dde3' if not night else '#4a4e56', stroke_width=1.6, stroke_opacity=.8))   # chrome line
    out.append(PA('M60 158C200 156 420 156 600 160', 'none', stroke=lo, stroke_width=1.6, stroke_opacity=.55))
    for (x0, y0, x1, y1) in ((256, 102, 258, 186), (352, 100, 354, 188), (466, 98, 480, 186)):
        out.append(LN(x0, y0, x1, y1, shade(base, .48), 1.4, opacity=.8))
    out += [R(300, 124, 20, 4.5, shade(base, .68), rx=2), R(404, 124, 20, 4.5, shade(base, .68), rx=2)]
    out.append(PA('M462 96L484 94C490 96 490 106 484 108L466 108Z', shade(base, .78)))
    head = '#fff6da' if night else '#e3e9f0'
    out.append(PA('M612 121L652 125C661 127 666 133 666 137L622 135C614 131 612 126 612 121Z', head))
    out.append(PA('M618 130L662 134', 'none', stroke='#ffffff', stroke_width=1.6, stroke_opacity=.9))
    out.append(PA('M14 122L48 114L50 126L18 134Z', '#b3121b' if not night else '#ff2a36'))
    out.append(PA('M626 164L667 164C667 174 663 182 652 186L630 186Z', '#1a1b1e' if not night else '#0b0b0d'))
    out.append(PA('M16 170L74 174L72 182L20 182Z', shade(base, .5), opacity=.6))
    for cx, cy in wc:
        out.extend(wheel(d, cx, cy, 43, 29, 'silver', night))
    if night:
        out.append(C(660, 132, 46, d.rg('hl', [(0, '#fff3c4', .85), (.3, '#ffe9a8', .35), (1, '#ffe9a8', 0)])))
        out.append(C(26, 124, 26, d.rg('tl', [(0, '#ff3b3b', .7), (1, '#ff3b3b', 0)])))
    d.add(out)
    return d


# ------------------------------------------------------------------ the big black 4x4 (car5)
def defender(night):
    W = 513
    d = Doc((0, 0, W, 220), night=night)
    base = '#1d1e21' if not night else '#0d0e10'
    paint = d.lg('paint', [(0, '#4a4c52' if not night else '#1f2024'), (.3, base), (1, '#0e0f11' if not night else '#060607')])
    wc = [(112, 168), (402, 168)]
    f1, f0 = arch(402, 168, 58, 184)
    r1, r0 = arch(112, 168, 58, 184)
    out = [ground_shadow(d, 10, 505), wells(d, W, 184, wc, 56)]
    out.append(PA('M14 184L10 172L10 40C10 34 14 30 20 30L390 26C396 26 400 28 402 32L422 76L492 80C500 80 504 84 505 92L508 150'
                  'C509 160 508 176 500 184L%s 184A58 58 0 1 0 %s 184L%s 184A58 58 0 1 0 %s 184Z' % (n(f1), n(f0), n(r1), n(r0)), paint))
    out.append(R(10, 28, 392, 6, '#2c2e33' if not night else '#141518'))
    g = glass_fill(d, night)
    out += [PA('M28 44L150 42L150 100L28 102Z', g), PA('M164 42L272 40L272 100L164 100Z', g), PA('M286 40L384 38L400 76L398 100L286 100Z', g)]
    out.append(PA('M392 36L402 34L420 76L408 78Z', g))
    if not night:
        out += [PA('M40 44L90 43L50 101L28 101Z', '#ffffff', opacity=.1), PA('M180 42L222 41L190 100L166 100Z', '#ffffff', opacity=.1)]
    out.append(PA('M10 150L508 150L508 166C508 176 506 182 500 184L%s 184A58 58 0 0 0 %s 184L%s 184A58 58 0 0 0 %s 184L14 184L10 172Z' %
                  (n(f1), n(f0), n(r1), n(r0)), '#2b2c30' if not night else '#121315'))
    for (x0, x1) in ((40, 184), (330, 474)):
        out.append(PA('M%s 150C%s 104 %s 104 %s 150' % (n(x0), n(x0 + 20), n(x1 - 20), n(x1)), 'none', stroke='#101113', stroke_width=7, stroke_linecap='round'))
    for x in (158, 280):
        out.append(LN(x, 36, x, 182, '#0b0b0c', 1.6, opacity=.9))
    out += [R(214, 108, 22, 5, '#3a3c41', rx=2), R(330, 108, 22, 5, '#3a3c41', rx=2)]
    out.append(R(398, 70, 18, 16, '#26272b', rx=3))
    out.append(R(494, 90, 12, 22, '#fff6da' if night else '#d8dee6', rx=3))
    out.append(R(4, 56, 8, 52, '#8f1019' if not night else '#ff2a36', rx=2))
    out.append(R(0, 64, 14, 90, '#141518', rx=5))
    for cx, cy in wc:
        out.extend(wheel(d, cx, cy, 46, 29, 'black', night, spokes=6, dur=.6))
    if night:
        out.append(C(500, 100, 44, d.rg('hl', [(0, '#fff3c4', .85), (.3, '#ffe9a8', .35), (1, '#ffe9a8', 0)])))
        out.append(C(8, 80, 26, d.rg('tl', [(0, '#ff3b3b', .7), (1, '#ff3b3b', 0)])))
    d.add(out)
    return d


# ------------------------------------------------------------------ the city bus (car6)
def bus(night):
    W = 865
    d = Doc((0, 0, W, 220), night=night)
    white = '#f5f6f8' if not night else '#4a4e57'
    paint = d.lg('paint', [(0, '#ffffff' if not night else '#555a64'), (.6, white), (1, '#d9dde3' if not night else '#363a42')])
    blue, blue2 = ('#1757b8', '#3a8ae6') if not night else ('#0d2a59', '#173f7a')
    wc = [(176, 180), (706, 180)]
    f1, f0 = arch(706, 180, 46, 194)
    r1, r0 = arch(176, 180, 46, 194)
    out = [ground_shadow(d, 10, 858), wells(d, W, 194, wc, 44)]
    out.append(PA('M20 18L826 18C846 18 856 30 858 48L860 182C860 190 856 194 848 194L%s 194A46 46 0 1 0 %s 194L%s 194A46 46 0 1 0 %s 194'
                  'L18 194C10 194 6 190 6 182L6 32C6 24 12 18 20 18Z' % (n(f1), n(f0), n(r1), n(r0)), paint))
    out.append(R(300, 9, 230, 10, '#d9dde3' if not night else '#3b3f47', rx=3))
    out.append(PA('M6 150C200 150 420 128 860 92L860 128C520 150 300 176 6 180Z', blue))
    out.append(PA('M6 140C220 140 430 118 860 82L860 90C430 126 220 148 6 148Z', blue2))
    glass = glass_fill(d, night)
    lit = d.lg('lit', [(0, '#fff4d6'), (1, '#f1d9a2')]) if night else None
    panes = []
    x = 26
    while x < 760:
        w = 84
        if 404 <= x <= 470:
            x = 470
            continue
        panes.append((x, w))
        x += w + 6
    for (x0, w) in panes:
        if x0 + w > 742:
            w = 742 - x0
        if w < 20:
            continue
        out.append(R(x0, 44, w, 70, lit if night else glass, rx=3))
        if night:
            out.append(R(x0 + 6, 80, w - 12, 34, '#c9a96a', opacity=.35))
        else:
            out.append(PG([(x0 + w * .2, 44), (x0 + w * .45, 44), (x0 + w * .15, 114), (x0 + 2, 114)], '#ffffff', opacity=.12))
    out.append(R(406, 44, 60, 140, lit if night else glass, rx=3))
    out.append(LN(436, 46, 436, 182, '#9aa3ad' if not night else '#7f6a45', 2))
    out.append(R(748, 44, 56, 140, lit if night else glass, rx=3))
    out.append(LN(776, 46, 776, 182, '#9aa3ad' if not night else '#7f6a45', 2))
    out.append(PA('M812 30L846 30C852 30 856 38 856 46L858 132L812 132Z', glass))
    out.append(R(20, 26, 784, 10, '#1b1d21' if not night else '#0c0d10', rx=3))
    for x in (120, 300, 560):
        out.append(R(x, 27, 130, 8, '#ffb000' if not night else '#ff9f1a', rx=2, opacity=.95))
    out.append(R(846, 150, 12, 18, '#fff6da' if night else '#e8edf2', rx=3))
    out.append(R(6, 120, 8, 40, '#b3121b' if not night else '#ff2a36', rx=2))
    for cx, cy in wc:
        out.extend(wheel(d, cx, cy, 34, 22, 'silver', night, spokes=8, dur=.55))
    if night:
        out.append(C(854, 158, 46, d.rg('hl', [(0, '#fff3c4', .85), (.3, '#ffe9a8', .35), (1, '#ffe9a8', 0)])))
        out.append(C(10, 140, 26, d.rg('tl', [(0, '#ff3b3b', .7), (1, '#ff3b3b', 0)])))
    d.add(out)
    return d


# ------------------------------------------------------------------ the small black 4x4 (car7)
def thar(night):
    W = 476
    d = Doc((0, 0, W, 220), night=night)
    base = '#222326' if not night else '#0e0f11'
    paint = d.lg('paint', [(0, '#53565c' if not night else '#232428'), (.32, base), (1, '#0f1012' if not night else '#060607')])
    wc = [(104, 168), (372, 168)]
    f1, f0 = arch(372, 168, 58, 182)
    r1, r0 = arch(104, 168, 58, 182)
    out = [ground_shadow(d, 8, 472), wells(d, W, 182, wc, 56)]
    out.append(PA('M30 182L26 170L26 38C26 32 30 28 36 28L326 26C332 26 334 30 336 34L354 84L458 88C466 88 470 92 470 100L472 150'
                  'C472 164 470 176 464 182L%s 182A58 58 0 1 0 %s 182L%s 182A58 58 0 1 0 %s 182Z' % (n(f1), n(f0), n(r1), n(r0)), paint))
    out.append(R(26, 26, 300, 7, '#161719' if not night else '#090a0b'))
    g = glass_fill(d, night)
    out += [PA('M42 42L150 41L150 94L42 96Z', g), PA('M166 41L318 39L334 82L334 94L166 94Z', g), PA('M330 34L338 33L352 82L342 84Z', g)]
    if not night:
        out.append(PA('M190 41L236 40L200 94L172 94Z', '#ffffff', opacity=.1))
    for (x0, x1) in ((34, 174), (302, 442)):
        out.append(PA('M%s 160C%s 98 %s 98 %s 160' % (n(x0), n(x0 + 16), n(x1 - 16), n(x1)), 'none', stroke='#121315', stroke_width=12, stroke_linecap='round'))
    out.append(R(26, 150, 446, 10, '#141517', rx=3))
    out.append(LN(160, 36, 160, 172, '#0a0a0b', 1.6))
    out.append(R(260, 102, 22, 5, '#3c3e43', rx=2))
    out.append(R(338, 80, 16, 14, '#2a2b2f', rx=3))
    out.append(C(460, 112, 9, '#fff6da' if night else '#dfe5ec'))
    out.append(R(26, 60, 6, 40, '#8f1019' if not night else '#ff2a36', rx=2))
    out.append(C(14, 118, 44, '#141416'))
    out.append(C(14, 118, 28, '#2a2b2f'))
    out.append(C(14, 118, 8, '#3f4146'))
    for cx, cy in wc:
        out.extend(wheel(d, cx, cy, 46, 28, 'black', night, spokes=6, dur=.6))
    if night:
        out.append(C(462, 112, 42, d.rg('hl', [(0, '#fff3c4', .85), (.3, '#ffe9a8', .35), (1, '#ffe9a8', 0)])))
        out.append(C(28, 80, 24, d.rg('tl', [(0, '#ff3b3b', .7), (1, '#ff3b3b', 0)])))
    d.add(out)
    return d


SALOONS = ['#eef0f3', '#c3c8cf', '#4b4f56', '#1f4fa3']


def main():
    os.makedirs(OUT, exist_ok=True)
    for night in (False, True):
        tag = 'night' if night else 'day'
        for k, col in enumerate(SALOONS, 1):
            saloon(col, night).save(os.path.join(OUT, 'car%d-%s.svg' % (k, tag)))
        defender(night).save(os.path.join(OUT, 'car5-%s.svg' % tag))
        bus(night).save(os.path.join(OUT, 'car6-%s.svg' % tag))
        thar(night).save(os.path.join(OUT, 'car7-%s.svg' % tag))
    print('cars written to', os.path.normpath(OUT))


if __name__ == '__main__':
    main()
