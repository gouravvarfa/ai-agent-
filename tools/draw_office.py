#!/usr/bin/env python3
"""Draws the Agent Office in code, with no pictures: the building by day and by night, the plants that sway,
the roof vines and the front hedges.

    python tools/draw_office.py

writes pa/static/hq/vec/*.svg and prints the plant list the app uses (P_PLANTS in app.js).
The building keeps the coordinates of the old photo (1585 x 992), so the people, TV screens, code screens,
the deity picture and the diya glows that the app draws on top stay exactly where they were.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svgkit import Doc, R, E, C, PG, PA, LN, PL, TX, G, n, SERIF, SANS, arc_pts  # noqa: E402
from office_parts import (DAY, NIGHT, shade, downlight, wash, cove, post, glass, cream_wall, wood_wall, floor_band, sign,  # noqa: E402
                          pot, office_chair, exec_chair_top, meet_chair, desk_white, laptop_back, tv, monitor, armchair, books,
                          gold_horse, globe_lamp, floor_lamp, pendant, round_table, cafe_chair, bar_stool, bollard, small_plant)
from office_plants import leaves_items, plant_file, vine_file, hedge_file, hedge_items  # noqa: E402
from garden_parts import tree_items, tree_row_items, flower_bush_items, leaf_defs, ashoka_defs, ashoka_items  # noqa: E402

OUT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'pa', 'static', 'hq', 'vec'))
PW, PH = 1585, 992
TOP = dict(c0=161, w0=212, b=400, f=405, front=410)
MID = dict(c0=431, w0=458, b=627, f=632, front=643)
GND = dict(c0=667, w0=681, b=836, f=843, front=868)

# plants that sway: file, base x, base y (top of the pot), width, height, mirrored
PLANTS = [
    ('plant-a', 116, 367, 84, 118, 0),
    ('plant-b', 520, 378, 54, 72, 1),
    ('plant-c', 626, 364, 56, 84, 0),
    ('plant-a', 918, 369, 60, 94, 1),
    ('plant-b', 1006, 377, 72, 90, 0),
    ('plant-c', 1436, 374, 94, 106, 1),
    ('plant-a', 120, 600, 80, 100, 1),
    ('plant-s', 945, 574, 20, 34, 0),
    ('plant-b', 1197, 601, 58, 68, 0),
    ('plant-c', 118, 810, 66, 82, 0),
    ('plant-a', 535, 816, 58, 100, 1),
    ('plant-b', 1005, 793, 62, 88, 1),
]
VINES = [('vine-a', 371.5, 16, 263, 122, 29), ('vine-b', 1216, 16, 262, 122, 29)]   # file, centre x, top y, w, h, board edge in the file
HEDGE_L = (80, 501)
HEDGE_R = (1081, 1515)
HEDGE_Y0, HEDGE_Y1 = 861, 907


def hedge_segments():
    segs = []
    for side, (a, b), k in (('l', HEDGE_L, 5), ('r', HEDGE_R, 5)):
        w = (b - a) / k
        for i in range(k):
            segs.append(('hedge-%s%d' % (side, i), a + w * i - 3, w + 6))
    return segs


# ---------------------------------------------------------------- structure: roof sign, slabs, posts, glass
def roof(d):
    P = d.p
    d.blur('fb3', 3.2)
    d.add(PA('M155 51Q155 45 161 45H1426Q1432 45 1432 51V138H155Z', d.lg('boardg', [(0, P['board_hi']), (1, P['board'])])))
    for x in range(213, 1432, 58):
        d.add(R(x, 46, .7, 91, P['board_seam'], opacity=.7))
    d.add(R(155, 45, 1277, 1.2, '#4a4b50', opacity=.8))
    for x0, x1 in ((437, 540), (1060, 1161)):
        d.add(R(x0 - 8, 92, x1 - x0 + 16, 15, '#ffc966', rx=7, opacity=.5 if d.night else .28, filter='url(#fb3)'))
        d.add(R(x0, 97.6, x1 - x0, 4.2, d.lg('barg', [(0, '#fff8de'), (1, '#ffc35c')]), rx=2.1))
    gold = d.lg('goldtx', [(0, '#fff1c4'), (.55, '#f1cf7c'), (1, '#c99a3e')])
    if d.night:
        d.add(R(586, 56, 86, 68, 'none', rx=10, stroke='#ffcf6e', stroke_width=6, opacity=.45, filter='url(#fb3)'))
        d.add(TX(734, 92, 'Agent Office', 46, '#ffcf6e', anchor='start', weight='700', textLength=288, lengthAdjust='spacingAndGlyphs', opacity=.55, filter='url(#fb3)'))
    d.add(R(586, 56, 86, 68, 'none', rx=10, stroke=gold, stroke_width=3.6))
    d.add(TX(629, 106.5, 'AO', 42, gold, weight='700', textLength=62, lengthAdjust='spacingAndGlyphs'))
    d.add(R(702, 59, 3, 63, gold))
    d.add(TX(734, 92, 'Agent Office', 46, gold, anchor='start', weight='700', textLength=288, lengthAdjust='spacingAndGlyphs'))
    d.add(TX(757, 121.5, 'AI AGENT COMPANY', 15.5, '#f4ecdc', anchor='start', weight='600', family=SANS, textLength=246, lengthAdjust='spacing'))


def slab(d, y, top, face, low, x0=42, x1=1546):
    P = d.p
    g = d.lg('slabf', [(0, P['slab_face']), (1, P['slab_low'])])
    d.add(R(x0, y, x1 - x0, top, P['slab_top']), R(x0, y, x1 - x0, .8, '#ffffff', opacity=.6 if not d.night else .2),
          R(x0, y + top, x1 - x0, .9, P['slab_groove']), R(x0, y + top + .9, x1 - x0, face, g),
          R(x0, y + top + .9 + face, x1 - x0, low, P['slab_low']), R(x0, y + top + .9 + face + low, x1 - x0, 1.6, P['slab_shadow'], opacity=.85),
          R(x0 - .5, y, 1.5, top + face + low + 1, P['slab_groove'], opacity=.6), R(x1 - 1, y, 1.5, top + face + low + 1, P['slab_groove'], opacity=.6))


def ceiling(d, x0, x1, F, key):
    P = d.p
    return R(x0, F['c0'], x1 - x0, F['w0'] - F['c0'], d.lg('ceil' + key, [(0, P['ceil_dk']), (.3, P['ceil']), (1, P['ceil_lt'])]))


def side_glass(d, x0, x1, ytop0, ytop1, ybot, posts, ceil_top):
    """An outer glass corner seen through: ceiling above the slanted top frame, clear glass below it."""
    P = d.p
    out = [PG([(x0, ceil_top), (x1, ceil_top), (x1, ytop1), (x0, ytop0)], d.lg('ceilS', [(0, P['ceil_dk']), (1, P['ceil'])]))]
    out += glass(d, [(x0, ytop0), (x1, ytop1), (x1, ybot), (x0, ybot)],
                 [[(x0 + (x1 - x0) * .18, ytop0 + 8), (x0 + (x1 - x0) * .26, ytop0 + 6), (x0 + (x1 - x0) * .14, ybot), (x0 + (x1 - x0) * .06, ybot)],
                  [(x0 + (x1 - x0) * .6, ytop0 + 18), (x0 + (x1 - x0) * .64, ytop0 + 16), (x0 + (x1 - x0) * .56, ybot), (x0 + (x1 - x0) * .52, ybot)]])
    out.append(PG([(x0, ytop0 - 1.4), (x1, ytop1 - 1.4), (x1, ytop1 + 1.4), (x0, ytop0 + 1.4)], P['frame']))
    for a, b, full in posts:
        if full:
            out += post(d, a, b, ceil_top, ybot)
        else:
            k = ((a + b) / 2 - x0) / (x1 - x0)
            out += post(d, a, b, ytop0 + (ytop1 - ytop0) * k, ybot)
    return out


def partition(d, x0, x1, top0, top1, bot, frames, behind='cream'):
    """A glass wall between rooms: a side wall seen through it, glass, thin frames, a slanted top frame."""
    P = d.p
    if behind == 'wood':
        back = wood_wall(d, x0, min(top0, top1), x1, bot, 'walnut', 7, seed=int(x0))
    else:
        back = [R(x0, min(top0, top1), x1 - x0, bot - min(top0, top1), d.lg('sidew', [(0, P['wall_mid']), (1, P['wall_lo'])], 0, 0, 1, 0))]
    out = back + glass(d, [(x0, top0), (x1, top1), (x1, bot), (x0, bot)],
                       [[(x0 + (x1 - x0) * .15, top0 + 10), (x0 + (x1 - x0) * .3, top0 + 6), (x0 + (x1 - x0) * .22, bot), (x0 + (x1 - x0) * .08, bot)],
                        [(x0 + (x1 - x0) * .62, top0 + 8), (x0 + (x1 - x0) * .7, top0 + 6), (x0 + (x1 - x0) * .64, bot), (x0 + (x1 - x0) * .56, bot)]])
    for a, b in frames:
        k = ((a + b) / 2 - x0) / max(1, (x1 - x0))
        out += post(d, a, b, top0 + (top1 - top0) * k, bot)
    out.append(PG([(x0, top0 - 1.2), (x1, top1 - 1.2), (x1, top1 + 1.2), (x0, top0 + 1.2)], P['frame']))
    return out


# ---------------------------------------------------------------- top floor: CEO cabin, meeting room, operations
def top_floor(d):
    P = d.p
    F = TOP
    d.add(ceiling(d, 216, 1407, F, 'T'))
    d.add(side_glass(d, 55, 216, 164, 212, F['front'], [(76, 85, True), (123, 131, True), (147, 152, False), (176, 181, False), (202, 208, False)], F['c0']))
    d.add(PG([(1407, F['c0']), (1532, F['c0']), (1532, 164), (1526, 164), (1407, 212)], d.lg('ceilS', [(0, P['ceil_dk']), (1, P['ceil'])])))
    d.add(glass(d, [(1466, 188), (1526, 164), (1526, F['front']), (1466, F['front'])], [[(1478, 190), (1484, 188), (1476, F['front']), (1470, F['front'])]]))
    d.add(PG([(1466, 186.6), (1526, 162.6), (1526, 165.4), (1466, 189.4)], P['frame']))
    d.add(cove(d, 169, 203, 194, 509, 212, 494), cove(d, 169, 203, 612, 930, 630, 905), cove(d, 169, 203, 1026, 1429, 1040, 1380))
    for x, y in ((244, 168), (514, 168), (300, 208), (375, 208), (450, 208), (640, 170), (900, 170), (680, 208), (780, 208), (870, 208),
                 (1000, 170), (1430, 170), (1060, 208), (1140, 208), (1220, 208), (1300, 208), (1370, 208)):
        d.add(downlight(d, x, y))
    ceo(d, F)
    meeting(d, F)
    ops(d, F)
    d.add(post(d, 55, 62, F['c0'], F['front']), post(d, 544, 556, F['c0'], F['front']), post(d, 572, 578, F['c0'], F['front']),
          post(d, 938, 949, F['c0'], F['front']), post(d, 963, 972, F['c0'], F['front']), post(d, 984, 992, F['c0'], F['front']),
          post(d, 1457, 1465, F['c0'], F['front']), post(d, 1500, 1507, 175, F['front']), post(d, 1526, 1532, F['c0'], F['front']))


def ceo(d, F):
    P = d.p
    d.add(R(216, F['w0'], 3.5, F['b'] - F['w0'], P['walnut_lo']))
    d.add(wood_wall(d, 219, F['w0'], 544, F['b'], 'walnut', 9, seed=11))
    for x0, x1 in ((252, 311), (458, 523)):
        g = d.lg('niche', [(0, '#ffcf7e'), (.5, '#e7a456'), (1, '#b9772f')])
        d.add(R(x0, 214, x1 - x0, 134, g), R(x0, 214, 2.2, 134, '#000', opacity=.25), R(x1 - 2.2, 214, 2.2, 134, '#000', opacity=.25))
        for y in (214, 259, 303, 344):
            d.add(R(x0, y, x1 - x0, 3, '#4a2a16'), R(x0 + 1, y + 3, x1 - x0 - 2, 1.6, '#fff1c8', opacity=.95), E((x0 + x1) / 2, y + 9, (x1 - x0) * .5, 8, '#ffe7b0', opacity=.35))
    d.add(globe_lamp(d, 268, 259, 7.5), books(286, 259, [(2.6, 18, '#f1ede6'), (2.2, 16, '#ece6dc'), (2.8, 19, '#2b2b2e'), (2.2, 15, '#f4efe7')]),
          gold_horse(d, 283, 303, 1.25), R(262, 291, 4, 12, '#2d2d30'), E(264, 291, 2, .9, '#4a4a4f'),
          R(287, 330, 3.2, 14, d.p['gold']), C(288.6, 328, 3.2, d.p['gold_hi']), books(302, 344, [(2.2, 9, '#f2ece2'), (2.2, 11, '#d8c9b4')]),
          books(463, 259, [(2.4, 18, '#f3efe8'), (2.6, 19, '#ece4d8'), (2.4, 17, '#f6f2ea'), (2.6, 18, '#ddd2c3')]),
          gold_horse(d, 501, 259, 1.35), books(481, 303, [(2.4, 18, '#f3efe8'), (2.4, 16, '#2b2b2e'), (2.6, 19, '#ece4d8'), (2.4, 17, '#f6f2ea'), (2.2, 15, '#d8cbb8')]),
          R(466, 291, 5, 12, '#f1ece4'), E(468.5, 291, 2.5, 1, '#d7cfc3'), small_plant(d, 478, 344, .95, 'white', seed=5),
          R(503, 333, 6, 11, '#2b2b2e'))
    d.add(sign(d, 331, 222, 107, 30, 'CEO CABIN', 15.5, 86))
    d.add(floor_band(d, 216, 544, F['b'], F['f'], F['front']))
    d.add(exec_chair_top(d, 359, 416, 302, 352))
    d.add(floor_lamp(d, 242, 291, 322, 405, 30, 40))
    top, bot = 350, 409
    wg = d.lg('deskw', [(0, '#7a4a2a'), (.5, '#5d361d'), (1, '#43260f')])
    d.add(E(376, bot, 130, 3.4, shade(d)), R(256, top + 5, 241, bot - top - 5, wg),
          R(256, top, 241, 5.5, d.lg('deskt2', [(0, '#946039'), (1, '#6e4224')])), R(256, top + 5.5, 241, .8, '#2e190b', opacity=.7))
    for a, b in ((262, 315), (322, 432), (438, 492)):
        d.add(R(a, top + 12, b - a, bot - top - 18, '#000', opacity=.12), R(a, top + 12, b - a, .7, '#a06c43', opacity=.6), R(a, bot - 6.6, b - a, .7, '#24130a', opacity=.6))
    d.add(R(256, bot - 2.5, 241, 2.5, '#2e190b'))
    d.add(laptop_back(d, 354, 394, 327, 351), R(292, 344, 7, 6.5, d.p['gold_lo']), PA('M295.5 344c-2-4 -1-9 0-12c1 3 2 8 0 12z', d.p['gold']),
          C(295.5, 330, 2, d.p['gold_hi']), R(445, 338, 4, 12.5, '#1d1d20'), R(462, 347.5, 16, 2.5, '#efe9df'))
    d.add(pot(d, 116, 367, 410, 32, 26), pot(d, 520, 378, 409, 22, 18))


def meeting(d, F):
    P = d.p
    d.add(partition(d, 556, 609, 212, 190, F['b'], [(589, 592)]))
    d.add(cream_wall(d, 609, F['w0'], 938, F['b'], seams=(661, 913)))
    clipw = d.clip('cwM', R(609, F['w0'], 329, F['b'] - F['w0'], '#000'))
    d.add(G([wash(d, 660, 212, 28, 70, .5), wash(d, 775, 212, 34, 70, .45), wash(d, 890, 212, 28, 70, .5)], clip_path=clipw))
    d.add(sign(d, 700, 219, 146, 25, 'MEETING ROOM', 13.5, 122))
    d.add(tv(d, 700, 255, 845, 329))
    d.add(floor_band(d, 556, 938, F['b'], F['f'], F['front']))
    tg = d.lg('mtable', [(0, '#6b3f22'), (1, '#3e2312')])
    d.add(E(760, 405, 115, 3.5, shade(d)), R(660, 357, 200, 46, tg), R(660, 350, 200, 7, d.lg('mtop', [(0, '#8a5732'), (1, '#5c361c')])),
          R(660, 356.5, 200, .8, '#2a160a', opacity=.6), R(664, 400, 192, 4, '#2a160a'))
    d.add(R(771, 340, 8, 11, '#f4f1ec'), R(771, 340, 8, 1.4, '#d9d3c9'))
    for (x, y, r, c) in ((767, 336, 3.2, '#f2a7bd'), (773, 333, 3.6, '#f6b9cb'), (779, 336, 3.2, '#ee98b2'), (770, 331, 2.6, '#fbd0dc'), (777, 330, 2.8, '#f4adc2'),
                         (764, 339, 2.2, '#7fae4a'), (782, 339, 2.2, '#6d9e3d')):
        d.add(C(x, y, r, c))
    for cx, turn in ((655, -6), (715, 0), (773, 0), (830, 0), (887, 6)):
        d.add(meet_chair(d, cx, 409, 70, turn))
    d.add(pot(d, 626, 364, 406, 21, 17), pot(d, 918, 369, 406, 22, 18))


def ops(d, F):
    P = d.p
    d.add(partition(d, 949, 1004, 212, 190, F['b'], [(975, 978)], behind='wood'))
    d.add(wood_wall(d, 1004, F['w0'], 1407, F['b'], 'teak', 6.5, seed=21))
    clipw = d.clip('cwO', R(1004, F['w0'], 403, F['b'] - F['w0'], '#000'))
    d.add(G([wash(d, x, 212, 30, 80, .42) for x in (1060, 1140, 1220, 1300, 1370)], clip_path=clipw))
    d.add(sign(d, 1149, 219, 122, 26, 'OPERATIONS', 14, 100))
    for x0, x1 in ((1035, 1147), (1152, 1269), (1272, 1386)):
        d.add(tv(d, x0, 256, x1, 326))
    d.add(floor_band(d, 1004, 1407, F['b'], F['f'], F['front']))
    d.add(office_chair(d, 1127, 409, 79), office_chair(d, 1336, 409, 79))
    d.add(desk_white(d, 1054, 1217, 364, 409, legs=(1212,), drawer=(1063, 1097)), desk_white(d, 1257, 1421, 364, 409, legs=(1416,), drawer=(1272, 1307)))
    d.add(laptop_back(d, 1119, 1159, 341, 364.5), laptop_back(d, 1332, 1374, 341, 364.5))
    for x in (1068, 1281):
        d.add(R(x, 352, 6, 12, '#d9b98c'), R(x + 7, 354, 5, 10, '#e8d2ad'), LN(x + 2, 352, x + 1, 346, '#2b2b2e', .8), LN(x + 4, 352, x + 5, 347, '#c0392b', .8))
    d.add(small_plant(d, 1187, 364, 1.05, 'white', seed=8), small_plant(d, 1393, 364, 1.05, 'white', seed=9))
    d.add(partition(d, 1407, 1457, 212, 188, F['b'], [(1430, 1433)]))
    d.add(pot(d, 1006, 377, 409, 24, 19), pot(d, 1436, 374, 409, 30, 24))


# ---------------------------------------------------------------- middle floor: front office, mandir, engineering, business
def mid_floor(d):
    P = d.p
    F = MID
    d.add(ceiling(d, 158, 1500, F, 'M'))
    d.add(side_glass(d, 55, 158, 437, 457, F['front'], [(75, 84, True), (125, 131, True)], F['c0']))
    d.add(cove(d, 434, 450, 150, 462, 168, 440), cove(d, 437, 453, 972, 1172, 984, 1160), cove(d, 437, 453, 1226, 1466, 1240, 1450))
    for x, y in ((128, 441), (481, 441), (205, 455), (300, 455), (395, 455), (961, 440), (951, 449), (983, 457), (1067, 457), (1129, 457),
                 (1260, 456), (1340, 456), (1420, 456)):
        d.add(downlight(d, x, y))
    front_office(d, F)
    mandir(d, F)
    engineering(d, F)
    business(d, F)
    d.add(glass(d, [(1482, 446), (1500, 440), (1500, F['front']), (1482, F['front'])]), glass(d, [(1508, 440), (1525, 436), (1525, F['front']), (1508, F['front'])]))
    d.add(post(d, 55, 62, F['c0'], F['front']), post(d, 153, 158, F['c0'], F['front']), post(d, 516, 526, F['c0'], F['front']),
          post(d, 931, 939, F['c0'], F['front']), post(d, 1216, 1224, F['c0'], F['front']), post(d, 1500, 1508, F['c0'], F['front']),
          post(d, 1525, 1532, F['c0'], F['front']))


def front_office(d, F):
    P = d.p
    d.add(R(158, F['w0'], 23, F['b'] - F['w0'], d.lg('sidew2', [(0, P['wall_lo']), (1, P['wall_mid'])], 0, 0, 1, 0)))
    d.add(cream_wall(d, 181, F['w0'], 219, F['b']))
    d.add(wood_wall(d, 219, F['w0'], 406, F['b'], 'walnut', 8, seed=31), wood_wall(d, 464, F['w0'], 519, F['b'], 'walnut', 8, seed=32))
    mg = d.lg('marblew', [(0, '#f6f4f1'), (1, '#e6e1da')])
    d.add(R(406, F['w0'], 58, F['b'] - F['w0'], mg))
    for vv in ('M408 470C420 500 430 520 452 560', 'M440 460C446 490 438 530 462 600', 'M410 560C425 580 440 590 462 598', 'M420 610C430 600 448 600 462 612'):
        d.add(PA(vv, 'none', stroke=P['vein'], stroke_width=.6, opacity=.55))
    d.add(R(519, F['w0'], 7, F['b'] - F['w0'], P['walnut_lo']))
    d.add(sign(d, 256, 470, 128, 27, 'FRONT OFFICE', 14, 108))
    d.add(floor_band(d, 158, 526, F['b'], F['f'], F['front']))
    d.add(leaves_items(d, 41, 46, 46, 13, 167, 534), leaves_items(d, 42, 44, 58, 13, 419, 530), leaves_items(d, 43, 46, 72, 14, 471, 509))
    d.add(armchair(d, 169, 211, 570, 631), armchair(d, 131, 186, 571, 632), armchair(d, 450, 504, 578, 633))
    d.add(exec_chair_top(d, 309, 359, 549, 581))
    g = d.lg('rdesk', [(0, '#fbfaf8'), (1, '#e9e5df')])
    d.add(E(336, 641, 110, 3, shade(d)), R(232, 585, 207, 51, g), R(232, 579, 207, 6.5, d.lg('rtop', [(0, '#ffffff'), (1, '#eeebe6')])),
          R(232, 585, 207, .8, '#cfc9c0'))
    for vv in ('M240 600C270 590 300 620 340 610S400 600 436 615', 'M236 625C270 612 320 630 380 622S420 628 438 626', 'M300 588C320 600 350 598 380 606'):
        d.add(PA(vv, 'none', stroke=P['vein'], stroke_width=.6, opacity=.6))
    d.add(R(232, 636, 207, 5, d.lg('rlit', [(0, '#ffe3a1'), (1, '#ffbf5c')])), E(336, 640, 104, 4, '#ffd38a', opacity=.45 if not d.night else .8))
    d.add(PA('M248 578L249 560H259L260 578Z', '#d8e7d6', opacity=.85), R(248, 559.5, 12, 1.4, '#bcd3bb'))
    for (x, y, r, c) in ((236, 545, 5, '#f3a6c0'), (246, 536, 5.6, '#f7bcd0'), (258, 532, 5.4, '#ef9ab6'), (270, 538, 5, '#f8c7d6'), (278, 548, 4.6, '#f1a1bb'),
                         (252, 548, 4.6, '#fbd7e2'), (264, 550, 4.6, '#f4b1c6'), (229, 553, 3.4, '#6f9f3c'), (284, 556, 3.4, '#5f8f35'), (244, 556, 3, '#7fae4a')):
        d.add(C(x, y, r, c), C(x, y, r * .28, '#c2185b', opacity=.7))
    d.add(R(391, 566, 26, 13.5, '#f1f2f4', rx=1, stroke='#c6c9ce', stroke_width=.4), R(400, 579, 8, 1.5, '#c6c9ce'))
    d.add(pot(d, 120, 600, 644, 33, 27))


def carved(d):
    return d.raw('carve', '<pattern id="carve" width="11" height="11" patternUnits="userSpaceOnUse">'
                 '<rect width="11" height="11" fill="#f7eee2"/>'
                 '<circle cx="5.5" cy="5.5" r="1.3" fill="none" stroke="#dcc7aa" stroke-width=".5"/>'
                 '<path d="M5.5 1.6Q7 3.4 5.5 4.2Q4 3.4 5.5 1.6ZM5.5 9.4Q7 7.6 5.5 6.8Q4 7.6 5.5 9.4ZM1.6 5.5Q3.4 4 4.2 5.5Q3.4 7 1.6 5.5ZM9.4 5.5Q7.6 4 6.8 5.5Q7.6 7 9.4 5.5Z" fill="#e6d4bb"/>'
                 '<circle cx="0" cy="0" r=".7" fill="#e2cfb4"/><circle cx="11" cy="11" r=".7" fill="#e2cfb4"/>'
                 '</pattern>')


def carved_panel(d, x0, y0, x1, y1):
    return [R(x0, y0, x1 - x0, y1 - y0, carved(d)), R(x0, y0, x1 - x0, y1 - y0, 'none', stroke='#e2cfb2', stroke_width=1.4),
            R(x0 + 2.2, y0 + 2.2, x1 - x0 - 4.4, y1 - y0 - 4.4, 'none', stroke='#ffffff', stroke_width=.6, opacity=.8)]


def pillar(d, x0, x1, y0, y1):
    w = x1 - x0
    g = d.lg('pill', [(0, '#e7d8c3'), (.4, '#fffaf2'), (1, '#dcc9ae')], 0, 0, 1, 0)
    out = [R(x0, y0, w, y1 - y0, g)]
    for k in (.3, .5, .7):
        out.append(R(x0 + w * k - .3, y0 + 14, .6, y1 - y0 - 28, '#d9c5a8'))
    for yy in (y0 + 6, y0 + 62, y1 - 14):
        out += [R(x0 - 2, yy, w + 4, 6, g), R(x0 - 2, yy + 6, w + 4, .8, '#d1bb9b')]
    return out


def arch_path(x0, x1, ybase, ytop, cusp=True):
    cx = (x0 + x1) / 2
    h = ybase - ytop
    return 'M%s %sV%sC%s %s %s %s %s %sC%s %s %s %s %s %sV%sZ' % (
        n(x0), n(ybase + h * 2), n(ybase), n(x0), n(ybase - h * .55), n(cx - (x1 - x0) * .18), n(ytop + h * .12), n(cx), n(ytop),
        n(cx + (x1 - x0) * .18), n(ytop + h * .12), n(x1), n(ybase - h * .55), n(x1), n(ybase), n(ybase + h * 2))


def pichwai(d, x0, x1, ytop, ybot, flip=False):
    cx = (x0 + x1) / 2
    w = x1 - x0
    g = d.lg('pichg', [(0, '#f9c95d'), (.6, '#f0a33a'), (1, '#dc7d22')])
    cp = d.clip('pich%d' % int(x0), PA('M%s %sV%sQ%s %s %s %sQ%s %s %s %sV%sZ' % (n(x0), n(ybot), n(ytop + w * .45), n(x0), n(ytop), n(cx), n(ytop), n(x1), n(ytop), n(x1), n(ytop + w * .45), n(ybot)), '#000'))
    tree = [R(x0, ytop, w, ybot - ytop, g), R(x0, ybot - 14, w, 14, '#8bb04a'), R(cx - 1.2, ytop + 30, 2.4, ybot - ytop - 40, '#6b3d1c')]
    for (dx, dy, r) in ((0, 22, 9), (-8, 30, 7), (8, 30, 7), (-5, 40, 6), (6, 41, 6), (0, 34, 7)):
        tree.append(C(cx + dx, ytop + dy, r, '#3f8a3a'))
        tree.append(C(cx + dx - r * .3, ytop + dy - r * .3, r * .45, '#5fae4e'))
    for k in (-1, 1):
        px = cx + k * w * .27
        tree += [E(px, ybot - 15, 3.6, 2.6, '#1e6fa8'), C(px + k * 1.8, ybot - 19, 1.4, '#1e6fa8'), PA('M%s %sl%s 4l%s -1z' % (n(px - k * 2), n(ybot - 15), n(-k * 7), n(k * 2)), '#2e8b57')]
    tree += [E(cx, ybot - 9, 5, 3, '#f6efe4'), C(cx + 4, ybot - 11, 1.6, '#f6efe4')]
    return [G(tree, clip_path=cp), PA('M%s %sV%sQ%s %s %s %sQ%s %s %s %sV%sZ' % (n(x0), n(ybot), n(ytop + w * .45), n(x0), n(ytop), n(cx), n(ytop), n(x1), n(ytop), n(x1), n(ytop + w * .45), n(ybot)),
                                          'none', stroke='#c9962f', stroke_width=1.6)]


def samai(d, cx, base, top):
    g = d.lg('brass', [(0, '#9a6d1e'), (.35, '#f3d27a'), (.6, '#d4a540'), (1, '#8a5f17')], 0, 0, 1, 0)
    h = base - top
    out = [E(cx, base, 16, 2.4, shade(d)), E(cx, base - 2, 14, 3, g), PA('M%s %sQ%s %s %s %sL%s %sQ%s %s %s %sZ' % (
        n(cx - 12), n(base - 2), n(cx - 9), n(base - 10), n(cx - 2), n(base - 12), n(cx + 2), n(base - 12), n(cx + 9), n(base - 10), n(cx + 12), n(base - 2)), g),
        R(cx - 1.8, top + 10, 3.6, h - 20, g)]
    for f in (.25, .5, .75):
        yy = top + 10 + (h - 20) * f
        out.append(E(cx, yy, 3.6, 2.2, g))
    out += [E(cx, top + 30, 8, 2, g), E(cx, top + 10, 12, 2.6, g), PA('M%s %sQ%s %s %s %s' % (n(cx - 12), n(top + 10), n(cx), n(top + 16), n(cx + 12), n(top + 10)), g),
            E(cx, top + 6, 3.2, 2, g)]
    fl = d.rg('flame', [(0, '#fffbe3'), (.45, '#ffd24a'), (1, '#ff8a00', 0)], cx=.5, cy=.7, r=.6)
    out += [PA('M%s %sQ%s %s %s %sQ%s %s %s %sZ' % (n(cx), n(top - 6), n(cx + 3.6), n(top + 1), n(cx), n(top + 4), n(cx - 3.6), n(top + 1), n(cx), n(top - 6)), fl)]
    return out


def bell(d, x, ytop, ybot):
    g = d.lg('bellg', [(0, '#8f6418'), (.4, '#f4d47c'), (1, '#8a5f17')], 0, 0, 1, 0)
    out = [LN(x, ytop, x, ybot - 26, '#b88a2c', 1.1, stroke_dasharray='2 1.2')]
    out += [E(x, ybot - 26, 2.2, 1.6, g), PA('M%s %sQ%s %s %s %sQ%s %s %s %sQ%s %s %s %sZ' % (
        n(x - 3), n(ybot - 24), n(x - 4), n(ybot - 14), n(x - 9.5), n(ybot - 4), n(x), n(ybot - 3.4), n(x + 9.5), n(ybot - 4),
        n(x + 4), n(ybot - 14), n(x + 3), n(ybot - 24)), g), E(x, ybot - 3.8, 9.6, 1.6, '#a87a26'), C(x, ybot - 1.4, 1.6, '#8a5f17')]
    return out


def roses(d, cx, cy, w=40, h=26, seed=1):
    import random
    rnd = random.Random(seed)
    out = []
    for i in range(10):
        out.append(E(cx + rnd.uniform(-w * .5, w * .5), cy + rnd.uniform(-h * .1, h * .5), 4, 2.4, '#4f8a2f', transform='rotate(%s %s %s)' % (n(rnd.uniform(-40, 40)), n(cx), n(cy))))
    for i in range(16):
        x = cx + rnd.uniform(-w * .42, w * .42)
        y = cy + rnd.uniform(-h * .45, h * .3)
        r = rnd.uniform(3.2, 4.4)
        out += [C(x, y, r, rnd.choice(['#c8102e', '#d81b3b', '#e0283f', '#b80f2a'])), C(x - r * .2, y - r * .2, r * .55, '#e94457', opacity=.8),
                PA('M%s %sq%s %s %s %s' % (n(x - r * .5), n(y), n(r * .5), n(-r * .4), n(r), n(0)), 'none', stroke='#8a0b20', stroke_width=.5)]
    return out


def urn(d, cx, top, bot, w):
    g = d.lg('urng', [(0, '#9a6d1e'), (.35, '#f6da86'), (.65, '#d6a843'), (1, '#8a5f17')], 0, 0, 1, 0)
    h = bot - top
    return [E(cx, bot, w * .7, 2, shade(d)), PA('M%s %sQ%s %s %s %sL%s %sL%s %sL%s %sL%s %sL%s %sQ%s %s %s %sZ' % (
        n(cx - w * .32), n(top), n(cx - w * .62), n(top + h * .45), n(cx - w * .22), n(top + h * .78), n(cx - w * .2), n(top + h * .85), n(cx - w * .3), n(bot),
        n(cx + w * .3), n(bot), n(cx + w * .2), n(top + h * .85), n(cx + w * .22), n(top + h * .78), n(cx + w * .62), n(top + h * .45), n(cx + w * .32), n(top)), g),
        E(cx, top, w * .36, 1.6, '#f6da86')]


def mandir(d, F):
    P = d.p
    d.add(R(526, 437, 405, F['b'] - 437, d.lg('ivw', [(0, P['ivory_hi']), (.6, P['ivory_mid']), (1, P['ivory_lo'])])))
    d.add(R(526, 431, 405, 6.5, P['ceil_lt']))
    for x in (560, 690, 830, 890):
        d.add(downlight(d, x, 434, .9))
    d.add(carved_panel(d, 557, 440, 603, 502), carved_panel(d, 781, 440, 826, 502), carved_panel(d, 561, 596, 603, 631), carved_panel(d, 781, 596, 823, 631))
    d.add(R(557, 503, 46, 92, '#f6ecdf'), R(781, 503, 45, 92, '#f6ecdf'))
    d.add(pichwai(d, 566, 603, 507, 589), pichwai(d, 783, 820, 509, 591))
    d.add(carved_panel(d, 619, 439, 766, 459))
    gold = d.rg('archg', [(0, '#fff4c6'), (.45, '#f7cf5a'), (.8, '#e3a12a'), (1, '#c57d14')], cx=.5, cy=.55, r=.62)
    d.add(PA(arch_path(624, 764, 520, 459), gold))
    goldpat = d.raw('gpat', '<pattern id="gpat" width="9" height="9" patternUnits="userSpaceOnUse"><circle cx="4.5" cy="4.5" r="1.6" fill="none" stroke="#c98a1e" stroke-width=".55" opacity=".55"/>'
                    '<path d="M4.5 0.6V2.4M4.5 6.6V8.4M0.6 4.5H2.4M6.6 4.5H8.4" stroke="#fff2b5" stroke-width=".5" opacity=".6"/></pattern>')
    d.add(PA(arch_path(624, 764, 520, 459), goldpat), PA(arch_path(624, 764, 520, 459), 'none', stroke='#b77714', stroke_width=1.8))
    d.add(R(619, 588, 150, 6, '#f4ead9'))
    for t in [i / 20.0 for i in range(21)]:
        import math
        a = math.pi * (1 - t)
        x = 694 + 66 * math.cos(a)
        y = 522 - 56 * math.sin(a) ** .8
        d.add(C(x, y, 3.2, '#f9d76b', stroke='#c4831a', stroke_width=.6))
    niche = 'M656 583V506Q656 476 693.5 475Q731 476 731 506V583Z'
    d.add(PA(niche, d.lg('nicheg', [(0, '#5a0b10'), (.5, '#8e1a20'), (1, '#4c090d')], 0, 0, 1, 0)))
    for i in range(34):
        t = i / 33.0
        if t < .25:
            x, y = 656, 583 - (583 - 506) * t / .25
        elif t > .75:
            x, y = 731, 506 + (583 - 506) * (t - .75) / .25
        else:
            import math
            a = math.pi * (1 - (t - .25) / .5)
            x, y = 693.5 + 37.5 * math.cos(a), 506 - 30 * math.sin(a)
        d.add(C(x, y, 2.2, '#e8262f' if i % 2 else '#f7c843'))
    d.add(PA(niche, 'none', stroke='#f3cf6a', stroke_width=1))
    d.add(C(694, 447, 3, '#f7d36a'), LN(694, 437, 694, 444, '#b88a2c', .8), PA('M691 450h6l-3 7z', '#e8b33e'))
    d.add(R(640, 594, 107, 4, '#ffffff'), R(642, 598, 103, 28, carved(d)), R(642, 598, 103, 28, 'none', stroke='#e0cdb0', stroke_width=1),
          R(636, 626, 115, 5, '#f8f2ea'), R(636, 626, 115, .8, '#d9c7ad'))
    d.add(urn(d, 631.5, 594, 628, 22), urn(d, 756.5, 594, 628, 21))
    d.add(roses(d, 630, 584, 40, 24, seed=4), roses(d, 756, 584, 38, 24, seed=7))
    dg = d.lg('brass', [(0, '#9a6d1e'), (.35, '#f3d27a'), (.6, '#d4a540'), (1, '#8a5f17')], 0, 0, 1, 0)
    d.add(E(692, 628, 12, 2, shade(d)), PA('M684 627h16l-3 -5h-10z', dg), R(690.6, 612, 2.8, 10, dg), PA('M683 612Q692 619 701 612L699 609H685Z', dg),
          PA('M692 600Q694.6 606 692 609Q689.4 606 692 600Z', d.rg('flame', [(0, '#fffbe3'), (.45, '#ffd24a'), (1, '#ff8a00', 0)], cx=.5, cy=.7, r=.6)))
    d.add(samai(d, 553, 641, 559), samai(d, 827, 641, 559))
    d.add(bell(d, 547, 437, 505), bell(d, 821, 437, 503))
    d.add(floor_band(d, 526, 931, F['b'], F['f'], F['front']))
    d.add(R(526, F['f'], 405, 1, '#ffffff', opacity=.6))
    for rx, ry, c in ((44, 5.4, '#e8262f'), (36, 4.4, '#f6892a'), (27, 3.4, '#f7c843'), (17, 2.2, '#e8262f'), (8, 1.2, '#ffffff')):
        d.add(E(693.5, 638.5, rx, ry, c))
    for i in range(16):
        import math
        a = i / 16.0 * 2 * math.pi
        d.add(E(693.5 + 40 * math.cos(a), 638.5 + 4.8 * math.sin(a), 2.6, 1.1, '#fff1c2' if i % 2 else '#f6892a'))
    lotus = '#5b3a22'
    for (rot, s) in ((-60, .8), (-30, .95), (0, 1.1), (30, .95), (60, .8)):
        d.add(PA('M0 0C-3.6 -5 -3 -11 0 -15C3 -11 3.6 -5 0 0Z', 'none', stroke=lotus, stroke_width=1.1, transform='translate(881 501) rotate(%s) scale(%s)' % (rot, s)))
    d.add(PA('M868 502Q881 507 894 502', 'none', stroke=lotus, stroke_width=1.1))
    d.add(TX(882, 524, 'SHREENATHJI', 13.2, '#4b2e1b', textLength=88, lengthAdjust='spacingAndGlyphs'),
          TX(882, 541.5, 'MANDIR', 13.2, '#4b2e1b', textLength=56, lengthAdjust='spacingAndGlyphs'))
    d.add(pillar(d, 603, 619, 439, 637), pillar(d, 766, 782, 439, 637))


def engineering(d, F):
    P = d.p
    d.add(cream_wall(d, 939, F['w0'], 1157, F['b'] + 2, seams=(957, 1009, 1055, 1101, 1148)))
    clipw = d.clip('cwE', R(939, F['w0'], 218, F['b'] - F['w0'], '#000'))
    d.add(G([wash(d, 983, 459, 24, 62, .55), wash(d, 1067, 459, 27, 64, .55), wash(d, 1129, 459, 24, 60, .5)], clip_path=clipw))
    d.add(sign(d, 996, 470, 121, 26, 'ENGINEERING', 13.4, 98))
    d.add(PG([(1157, 458), (1216, 432), (1216, 633), (1157, 631)], '#f3e3d0'))
    d.add(C(1188, 482, 3.5, '#ffe7b8', opacity=.8))
    d.add(glass(d, [(1157, 458), (1216, 432), (1216, 633), (1157, 631)],
                [[(1162, 482), (1170, 478), (1166, 623), (1158, 625)], [(1182, 460), (1185.5, 458.5), (1181.5, 627), (1178, 627.5)], [(1204, 446), (1209, 444), (1207, 630), (1202, 631)]]))
    d.add(post(d, 1157, 1159, 458, 632), post(d, 1174.5, 1177, 451, 632), post(d, 1199, 1202, 440, 633), PG([(1157, 457), (1216, 431), (1216, 433.6), (1157, 459.6)], P['frame']))
    d.add(floor_band(d, 939, 1216, 629, 633, F['front']))
    d.add(R(1119, 526, 44, 107, '#5a3f28', opacity=.22), PG([(1117, 523), (1129, 523), (1129, 631), (1117, 631)], d.lg('side', [(0, '#4a4038'), (1, '#2c2622')], 0, 0, 1, 0)),
          R(1129, 523, 32, 108, '#141518'), R(1117, 521.8, 44, 1.6, '#4b433c'))
    for i, y in enumerate((527, 538.5, 550, 561, 571.5, 582, 592, 603, 614)):
        lit = i < 5
        d.add(R(1131.5, y, 27, 7.5 if i != 5 else 7, '#0c0d10' if lit else '#101114', rx=.4, stroke='#2a2c31', stroke_width=.3))
        if lit:
            w = (11, 8, 11, 9, 11)[i]
            d.add(R(1133, y + 2, w + 1, 3, '#3b7bff', opacity=.6), R(1133.5, y + 2.6, w, 1.8, '#4c8bff', rx=.3), C(1154.5, y + 4, .45, '#7fb4ff'))
        else:
            d.add(R(1133.5, y + 3, 5 + i % 2, .6, '#4c8bff'))
    d.add(desk_white(d, 941, 1127.5, 586.6, 638, legs=(), thick=6.6))
    for x, c in ((947.3, '#26262a'), (954.7, '#efede8'), (1116.2, '#26262a'), (1122.8, '#efede8')):
        d.add(R(x - 1.8, 593, 3.6, 45, c))
    d.add(monitor(d, 961.5, 543, 68, 40, 995.5, 585), monitor(d, 1031.5, 543, 66, 40, 1064.5, 585))
    d.add(R(976, 585.6, 36, 1.3, '#2b2c31', rx=.5), E(1019, 586.2, 1.9, .9, '#2b2c31'), R(1048, 585.6, 37, 1.3, '#2b2c31', rx=.5), E(1091, 586.2, 1.9, .9, '#2b2c31'))
    d.add(pot(d, 945, 574, 587, 8.8, 6.4, 'gold'), pot(d, 1197, 601, 642, 26, 22.8))


def business(d, F):
    P = d.p
    d.add(cream_wall(d, 1224, F['w0'], 1448, F['b'], seams=(1250, 1290, 1410)))
    clipw = d.clip('cwB', R(1224, F['w0'], 224, F['b'] - F['w0'], '#000'))
    d.add(G([wash(d, x, 459, 26, 62, .5) for x in (1260, 1340, 1420)], clip_path=clipw))
    d.add(sign(d, 1297, 469, 104, 25, 'BUSINESS', 13.5, 82))
    d.add(R(1290, 504, 85, 50, '#000', opacity=.12), R(1288, 502, 85, 50, d.lg('frameg', [(0, '#e9c46a'), (1, '#b88a2c')])), R(1291.5, 505.5, 78, 43, '#f7f1e6'))
    sky = d.lg('paintsky', [(0, '#f6d7a7'), (1, '#f2b46e')])
    d.add(R(1294, 508, 73, 38, sky), PG([(1294, 534), (1310, 520), (1322, 528), (1338, 514), (1354, 526), (1367, 522), (1367, 546), (1294, 546)], '#8a6a4a'),
          PG([(1294, 538), (1316, 530), (1340, 536), (1367, 530), (1367, 546), (1294, 546)], '#5e7a6a'), R(1294, 540, 73, 6, '#a9c6c9', opacity=.85), C(1350, 516, 3, '#fff1c8'))
    d.add(partition(d, 1448, 1482, 458, 446, F['b'], [(1464, 1467)]))
    d.add(floor_band(d, 1224, 1500, F['b'], F['f'], F['front']))
    d.add(desk_white(d, 1226, 1494, 587, 641, legs=(1232, 1290, 1350, 1410, 1470, 1489), thick=6))
    for i, x in enumerate((1240, 1301, 1362, 1421)):
        d.add(small_plant(d, x, 588, 1.05, 'white', seed=60 + i))
    d.add(small_plant(d, 1472, 588, 1.35, 'white', seed=66))
    for cx in (1266, 1327, 1388, 1449):
        d.add(office_chair(d, cx, 641, 66, back=True))


# ---------------------------------------------------------------- ground floor: cafeteria, lobby, pantry, lift
def gnd_floor(d):
    P = d.p
    F = GND
    d.add(ceiling(d, 191, 1476, F, 'G'))
    d.add(side_glass(d, 55, 191, 668, 684, F['front'], [(78, 86, True), (122, 128, True), (142, 149, False), (169, 175, False), (184, 191, False)], F['c0']))
    cafe(d, F)
    lobby(d, F)
    pantry(d, F)
    lift(d, F)
    d.add(glass(d, [(1482, 672), (1500, 670), (1500, F['front']), (1482, F['front'])]), glass(d, [(1508, 670), (1526, 668), (1526, F['front']), (1508, F['front'])]))
    d.add(post(d, 55, 62, F['c0'], F['front']), post(d, 550, 566, F['c0'], F['front']), post(d, 960, 971, F['c0'], F['front']),
          post(d, 1285, 1293, F['c0'], F['front']), post(d, 1300, 1310, F['c0'], F['front']), post(d, 1476, 1482, F['c0'], F['front']),
          post(d, 1500, 1508, F['c0'], F['front']), post(d, 1526, 1532, F['c0'], F['front']))


def cafe(d, F):
    P = d.p
    d.add(R(191, 667, 359, 17, P['ceil_lt']))
    d.add(wood_wall(d, 194, 684, 544, F['b'], 'walnut', 8, seed=41), R(191, 684, 3, F['b'] - 684, P['walnut_lo']), R(544, 684, 6, F['b'] - 684, P['wall_lo']))
    d.add(sign(d, 246, 679, 117, 25, 'CAFETERIA', 14, 96))
    g = d.lg('cniche', [(0, '#ffd38a'), (.6, '#f0b066'), (1, '#d69048')])
    d.add(R(291, 706, 118, 70, g), R(291, 706, 118, 2, '#3b2112'), R(291, 734, 118, 3, '#4a2a16'), R(292, 737, 116, 1.6, '#fff1c8'), E(350, 746, 60, 10, '#ffe7b0', opacity=.4))
    for i, x in enumerate(range(296, 405, 9)):
        d.add(R(x, 724 + (i % 2), 5, 10 - (i % 2), '#f6f1e8' if i % 3 else '#e9dcc6', rx=.8))
    d.add(floor_band(d, 191, 550, F['b'], F['f'], F['front']))
    d.add(R(278, 776, 175, 5, d.lg('ctop', [(0, '#ffffff'), (1, '#e8e3dc')])), R(278, 781, 175, 55, d.lg('cfront', [(0, '#6a4026'), (1, '#4a2b16')])),
          R(278, 781, 175, .8, '#2a160a', opacity=.6))
    for x0, x1, y0 in ((287, 316, 749), (384, 403, 754), (408, 425, 752)):
        d.add(R(x0, y0, x1 - x0, 776 - y0, '#1f1f22', rx=1), R(x0 + 2, y0 + 3, x1 - x0 - 4, 5, '#3a3a40', rx=.6), R(x0 + (x1 - x0) / 2 - 2, 776 - 9, 4, 6, '#c9ccd1'))
    for x, y in ((330, 771), (338, 772), (362, 771)):
        d.add(R(x, y, 5, 5, '#f4efe6', rx=.8))
    d.add(leaves_items(d, 51, 44, 54, 13, 197, 722), leaves_items(d, 52, 40, 58, 12, 420, 718))
    for x in (220, 388, 472):
        d.add(pendant(d, x, 667, 699, 36, 20))
    for cx, top, base in ((219, 793, 843), (357, 798, 846), (466, 793, 843)):
        d.add(cafe_chair(d, cx, base - 8, 44, 0))
        d.add(round_table(d, cx, top, base, 30))
        d.add(cafe_chair(d, cx - 38, base, 48, 1), cafe_chair(d, cx + 38, base, 48, -1))
        d.add(small_plant(d, cx, top + .6, .62, 'white', seed=int(cx)))
    d.add(pot(d, 118, 810, 852, 30, 25), pot(d, 535, 816, 849, 23, 19))


def back_garden(d, x0, y0, x1, y1):
    """What you see through the door at the far end of the lobby: the garden behind the office, with a stone path
    leading away from the door, flower beds, two lamps and trees; the sky above. By night the same, dark and lit."""
    night = d.night
    W, H = x1 - x0, y1 - y0
    hz = y0 + H * .54   # eye level: where the corridor lines meet
    cx = (x0 + x1) / 2
    leaf_defs(d)
    clip = d.clip('bgClip', R(x0, y0, W, H, '#000'))
    out = [R(x0, y0, W, hz - y0 + 2, d.lg('bgSky', [(0, '#0a1531'), (1, '#22386a')] if night else [(0, '#6fb2ec'), (1, '#d8eefb')], 0, y0, 0, hz, user=True))]
    if night:
        for (sx, sy, r) in ((x0 + 14, y0 + 6, .5), (x0 + 37, y0 + 11, .6), (x0 + 63, y0 + 5, .5), (x0 + 88, y0 + 13, .55), (x0 + 51, y0 + 17, .45)):
            out.append(C(sx, sy, r, '#ffffff', opacity=.85))
    else:
        out += [E(x0 + W * .28, y0 + 8, 13, 3, '#ffffff', opacity=.85), E(x0 + W * .33, y0 + 6.5, 7, 3, '#ffffff', opacity=.9),
                E(x0 + W * .78, y0 + 13, 9, 2.2, '#ffffff', opacity=.7)]
    out += tree_row_items(d, 611, x0 - 8, x1 + 8, hz + 1, 15, 24, night, gap=.5, tone_shift=1.3, trunks=False)
    if not night:
        out.append(R(x0, hz - 9, W, 10, d.lg('bgHaze', [(0, '#d8eefb', 0), (1, '#d8eefb', .55)], 0, hz - 9, 0, hz + 1, user=True)))
    out.append(R(x0, hz, W, y1 - hz, d.lg('bgLawn', [(0, '#22412b'), (1, '#142c1b')] if night else [(0, '#98d067'), (1, '#68ad3f')], 0, hz, 0, y1, user=True)))
    for k in range(-3, 4):   # mowing stripes running away from the door
        out.append(PG([(cx + k * 15, y1), (cx + k * 15 + 7.5, y1), (cx + (k * 15 + 7.5) * .1, hz), (cx + k * 15 * .1, hz)], '#ffffff', opacity=.03 if night else .06))
    pc = '#4f4e51' if night else '#e6dfd2'
    out.append(PG([(cx - 21, y1), (cx + 21, y1), (cx + 2.4, hz), (cx - 2.4, hz)], pc))
    for k in range(1, 7):   # paving joints, closer together towards the far end
        t = (k / 7.0) ** 1.6
        y = y1 - (y1 - hz) * t
        hw = 21 - (21 - 2.4) * t
        out.append(LN(cx - hw, y, cx + hw, y, '#3f3e41' if night else '#cbc2b3', .45))
    out += [LN(cx - 21, y1, cx - 2.4, hz, '#3a393c' if night else '#bdb3a3', .7), LN(cx + 21, y1, cx + 2.4, hz, '#3a393c' if night else '#bdb3a3', .7)]
    ashoka_defs(d)   # Ashoka trees line the path, as in front of the office: one small drawing, used six times
    d.raw('bgash', '<g id="bgash">%s</g>' % ''.join(ashoka_items(d, 640, 0, 0, 50, night, gid='bga', density=.3, leaf_k=1.5, shadow=False)))
    for ax_, by_, h_ in ((x0 + 25, hz + 3, 30), (x1 - 25, hz + 3, 30), (x0 + 15, hz + 7, 40), (x1 - 15, hz + 7, 40),
                         (x0 + 4, hz + 12, 50), (x1 - 4, hz + 12, 50)):
        out.append('<use href="#bgash" transform="translate(%s %s) scale(%s)"/>' % (n(ax_), n(by_), n(h_ / 50.0)))
    for lx in (cx - 15, cx + 15):   # two small lamps beside the path
        out += [R(lx - .5, hz + 3, 1, 9, '#202226'), R(lx - 1.6, hz + 1.6, 3.2, 2, '#ffe9b0' if night else '#efe6cf'), R(lx - 2, hz + 1, 4, .9, '#1b1c1f')]
        if night:
            out.append(C(lx, hz + 2.6, 7, d.rg('bgLamp', [(0, '#ffd98a', .7), (1, '#ffd98a', 0)])))
    out += flower_bush_items(d, 612, x0 - 2, y1 - 17, 34, 17, night, bloom=1.2)
    out += flower_bush_items(d, 613, x1 - 32, y1 - 17, 34, 17, night, bloom=1.2)
    if night:
        out.append(E(cx, y1, 34, 7, d.rg('bgSpill', [(0, '#ffe2a8', .45), (1, '#ffe2a8', 0)])))
    d.add(G(out, clip_path=clip))
    if not night:   # bright daylight outside the door
        d.add(R(x0, y0, W, H, d.rg('bgBloom', [(0, '#ffffff', 0), (.75, '#ffffff', .08), (1, '#ffffff', .35)]), clip_path=clip))


def lobby(d, F):
    P = d.p
    d.add(cream_wall(d, 566, F['c0'], 656, F['b']), floor_band(d, 566, 656, F['b'], F['f'], F['front']))
    clipw = d.clip('cwL', R(566, F['c0'], 90, F['b'] - F['c0'], '#000'))
    d.add(G([wash(d, 612, 668, 30, 90, .6)], clip_path=clipw), downlight(d, 612, 670))
    bott = d.lg('bottle', [(0, '#2f7fd3'), (.4, '#7cc0f5'), (1, '#1f5fae')], 0, 0, 1, 0)
    d.add(E(612.5, 846, 20, 2.4, shade(d)), R(595, 765, 35, 80, d.lg('disp', [(0, '#fdfdfd'), (1, '#dcdcdc')], 0, 0, 1, 0), rx=1.2), R(600, 780, 25, 16, '#e9e9e9', rx=1),
          R(609, 784, 7, 4, '#9aa3ad'), R(597, 765, 31, 2.4, '#cfd3d8'),
          PA('M600 765V733Q600 723 612.5 722Q625 723 625 733V765Z', bott), R(606, 718, 13, 5, '#2462ad', rx=1),
          R(603, 735, 19, .8, '#ffffff', opacity=.6), R(603, 750, 19, .8, '#ffffff', opacity=.6))
    vx0, vx1, vy0, vy1 = 741, 845, 713, 785
    d.add(PG([(656, 667), (930, 667), (vx1, vy0), (vx0, vy0)], d.lg('lceil', [(0, P['ceil']), (1, P['ceil_lt'])])))
    for k in range(5):
        t = (k + 1) / 6.0
        y = 667 + (vy0 - 667) * t
        xl = 656 + (vx0 - 656) * t
        xr = 930 - (930 - vx1) * t
        d.add(R(xl + 8, y - .6, xr - xl - 16, 1.4 + (1 - t) * 1.2, '#fff6df', opacity=.9))
    d.add(PL([(690, 667), (vx0 + 10, vy0)], '#fff3d6', 1.6, opacity=.8), PL([(895, 667), (vx1 - 10, vy0)], '#fff3d6', 1.6, opacity=.8))
    for side in (-1, 1):
        x_near = 656 if side < 0 else 930
        x_far = vx0 if side < 0 else vx1
        d.add(PG([(x_near, 667), (x_far, vy0), (x_far, vy1), (x_near, F['front'])], d.lg('lwall', [(0, P['wall_mid']), (1, P['wall_lo'])], 0, 0, 1, 0)))
        d.add(PG([(x_near, 667), (x_far, vy0), (x_far, vy1), (x_near, F['front'])], '#ffffff', opacity=P['glass_op'] * 1.6))
        for k in range(8):
            t = 1 - (1 - k / 8.0) ** 1.7
            x = x_near + (x_far - x_near) * t
            y0 = 667 + (vy0 - 667) * t
            y1 = F['front'] + (vy1 - F['front']) * t
            w = 5.5 * (1 - t) + 1.2
            d.add(R(x - w / 2, y0, w, y1 - y0, P['frame']))
    fl = d.lg('lfloor', [(0, '#e6d5c2'), (.5, '#f3e8db'), (1, '#efe2d3')])
    d.add(PG([(656, F['front']), (930, F['front']), (vx1, vy1), (vx0, vy1)], fl))
    for k in range(7):
        t = k / 6.0
        d.add(LN(vx0 + (vx1 - vx0) * t, vy1, 656 + (930 - 656) * t, F['front'], '#d6c3ad', .5, opacity=.7))
    for k in range(4):
        t = (k + 1) / 5.0
        y = vy1 + (F['front'] - vy1) * t ** 1.5
        d.add(LN(vx0 - (vx0 - 656) * t ** 1.5, y, vx1 + (930 - vx1) * t ** 1.5, y, '#d6c3ad', .5, opacity=.6))
    d.add(PG([(780, vy1), (806, vy1), (836, F['front']), (750, F['front'])], '#ffffff', opacity=.22))
    back_garden(d, vx0, vy0, vx1, vy1)   # the garden behind the office, seen through the back door
    d.add(R(vx0, vy0, vx1 - vx0, 2, P['frame']), R(vx0 - 1, vy0, 2, vy1 - vy0, P['frame']), R(vx1 - 1, vy0, 2, vy1 - vy0, P['frame']))
    for side, plants in ((-1, ((712, 808, 1.0), (726, 796, .78), (736, 789, .6))), (1, ((876, 808, 1.0), (861, 796, .78), (851, 789, .6)))):
        for (x, base, s) in reversed(plants):
            d.add(leaves_items(d, int(x * 3 + base), 40 * s, 52 * s, 12, x - 20 * s, base - 14 * s - 52 * s), pot(d, x, base - 14 * s, base, 13 * s, 10.5 * s))
    d.add(R(930, F['c0'], 30, F['b'] - F['c0'], d.lg('lwall2', [(0, P['wall_lo']), (1, P['wall_mid'])], 0, 0, 1, 0)), floor_band(d, 930, 960, F['b'], F['f'], F['front']))


def pantry(d, F):
    P = d.p
    d.add(cream_wall(d, 971, F['c0'], 1285, F['b'], seams=(1026, 1085, 1130, 1240)))
    clipw = d.clip('cwP', R(971, F['c0'], 314, F['b'] - F['c0'], '#000'))
    d.add(G([wash(d, x, 668, 26, 70, .5) for x in (1000, 1060, 1180, 1250)], clip_path=clipw))
    for x in (1000, 1060, 1180, 1250):
        d.add(downlight(d, x, 669, .9))
    d.add(sign(d, 1071, 676, 103, 28, 'PANTRY', 15, 84))
    mg = d.lg('psplash', [(0, '#fff5e4'), (.3, '#f6efe6'), (1, '#ece5dc')])
    d.add(R(1026, 734, 190, 43, mg), R(1026, 734, 190, 3, '#fff2cf'), E(1121, 738, 98, 10, '#ffe6b5', opacity=.55 if not d.night else .9))
    for vv in ('M1030 760C1060 745 1090 770 1130 752S1190 760 1214 748', 'M1040 775C1080 765 1120 775 1170 765'):
        d.add(PA(vv, 'none', stroke=P['vein'], stroke_width=.6, opacity=.5))
    d.add(floor_band(d, 971, 1285, F['b'], F['f'], F['front']))
    d.add(R(985, 779, 100, 58, d.lg('cab', [(0, '#fbf8f3'), (1, '#e6e0d6')])))
    for x in (1010, 1035, 1060):
        d.add(R(x, 779, .6, 58, '#d2cabd'))
    for x in (997, 1022, 1047, 1072):
        d.add(R(x, 786, 4, .9, '#b5aca0'))
    d.add(R(985, 774, 237, 5, d.lg('ctop2', [(0, '#ffffff'), (1, '#e9e4dd')])))
    d.add(E(1153, 846, 72, 2.6, shade(d)), R(1085, 779, 137, 67, d.lg('isl', [(0, '#fbf8f3'), (1, '#e9e3da')])), R(1085, 779, 137, 4, '#ffe9bd', opacity=.8),
          E(1153, 786, 68, 6, '#ffe2a6', opacity=.4 if not d.night else .75))
    d.add(R(1047, 747, 30, 28, '#1d1d20', rx=1.2), R(1050, 751, 24, 6, '#3d3d44', rx=.6), R(1058, 764, 8, 9, '#c9ccd1'), C(1070, 760, 1, '#7fd4ff'))
    d.add(R(1095, 762, 12, 13, '#c9ccd1', rx=2), R(1098, 759, 6, 3, '#9aa0a8'), R(1110, 766, 9, 9, '#d8dbe0', rx=1.5))
    d.add(PA('M1122 774V759Q1122 755 1127 755H1130', 'none', stroke='#c9ccd1', stroke_width=1.6), R(1117, 773, 18, 1.5, '#b9bec5'))
    d.add(small_plant(d, 1170, 775, 1.1, 'white', seed=71), small_plant(d, 1195, 775, 1.1, 'white', seed=72))
    d.add(bar_stool(d, 1149, 849, 50), bar_stool(d, 1191, 849, 50))
    fg = d.lg('fridge', [(0, '#8d939a'), (.25, '#e3e6ea'), (.55, '#b9bec5'), (1, '#7d838a')], 0, 0, 1, 0)
    d.add(E(1249, 840, 32, 2.4, shade(d)), R(1221, 718, 56, 121, fg, rx=1.5), R(1221, 776, 56, 1.4, '#6d737a'), R(1249, 720, .8, 55, '#6d737a'),
          R(1244, 732, 1.6, 34, '#d9dde2'), R(1253, 732, 1.6, 34, '#d9dde2'), R(1247, 784, 1.6, 30, '#d9dde2'))
    d.add(pot(d, 1005, 793, 841, 28, 22))


def lift(d, F):
    P = d.p
    d.add(cream_wall(d, 1310, F['c0'], 1476, F['b'], seams=(1330, 1460)))
    clipw = d.clip('cwLi', R(1310, F['c0'], 166, F['b'] - F['c0'], '#000'))
    d.add(G([wash(d, x, 668, 24, 70, .55) for x in (1340, 1398, 1456)], clip_path=clipw))
    for x in (1340, 1398, 1456):
        d.add(downlight(d, x, 669, .9))
    d.add(sign(d, 1367, 674, 60, 21, 'LIFT', 13.5, 38))
    d.add(floor_band(d, 1310, 1476, F['b'], F['f'], F['front']))
    fr = d.lg('liftfr', [(0, '#6e655c'), (.5, '#9a9086'), (1, '#5e564e')], 0, 0, 1, 0)
    dg = d.lg('liftd', [(0, '#7d7369'), (.3, '#c2b8ad'), (.5, '#9d9389'), (.8, '#c7bdb2'), (1, '#7a7066')], 0, 0, 1, 0)
    d.add(R(1351, 697, 95, 144, fr), R(1355, 702, 83, 139, '#3b352f'), R(1356, 703, 40, 138, dg), R(1397, 703, 40, 138, dg),
          R(1396, 703, 1, 138, '#2e2924'), R(1356, 703, 81, 1.2, '#e4dbd0', opacity=.6))
    d.add(R(1326, 749, 13, 28, '#1b1c1f', rx=1.2), C(1332.5, 758, 1.8, '#7fd4ff'), C(1332.5, 767, 1.8, '#d9dde2'), R(1458, 765, 4, 6, '#f4f1ec', stroke='#cfc7bb', stroke_width=.4))


# ---------------------------------------------------------------- front: steps, planters, hedge ends, bollards, platform
def front(d):
    P = d.p
    pv = d.lg('paver', [(0, P['paver']), (1, P['paver_lo'])])
    d.add(PG([(16, 922), (1578, 922), (1578, 948), (16, 948)], pv))
    for x in range(40, 1578, 52):
        d.add(LN(x, 922, x - 4, 948, P['paver_seam'], .5, opacity=.8))
    d.add(LN(16, 935, 1578, 935, P['paver_seam'], .5, opacity=.7), R(16, 922, 1562, .8, '#ffffff', opacity=.5 if not d.night else .15))
    d.add(R(16, 948, 1562, 10, d.lg('platf', [(0, P['stone']), (1, P['stone_lo'])])), R(16, 948, 1562, .8, P['stone_top']))
    for x in range(60, 1578, 104):
        d.add(R(x, 948, .6, 10, P['stone_lo']))
    steps = [(868, 878, 884), (884, 892, 896), (896, 904, 911), (911, 919, 922.5)]
    for (r0, r1, t1) in steps:
        d.add(R(540, r0, 501, r1 - r0, P['riser']), R(540, r1, 501, t1 - r1, P['tread']), R(540, r1, 501, .7, '#ffffff', opacity=.7 if not d.night else .25))
        if d.night:
            d.add(R(540, r1 - 1.4, 501, 1.4, '#ffd690', opacity=.6))
    for (a, b) in ((39, 541), (1038, 1551)):
        d.add(R(a, 868, b - a, 36, '#24351f' if not d.night else '#0f1a0e'))
        d.add(R(a, 904, b - a, 2.2, P['stone_top']), R(a, 906.2, b - a, 14.6, d.lg('hbox', [(0, P['stone']), (1, P['stone_lo'])])),
              R(a, 920.8, b - a, 1.4, P['stone_lo']))
        for x in range(a + 40, b, 80):
            d.add(R(x, 906.2, .6, 14.6, P['stone_lo'], opacity=.8))
    for a, b, seed in ((44, 82, 81), (499, 550, 82), (1035, 1083, 83), (1513, 1545, 84)):
        d.add(G(hedge_items(d, seed, b - a, HEDGE_Y1 - HEDGE_Y0, d.night), transform='translate(%s %s)' % (n(a), n(HEDGE_Y0))))
    for x0, x1 in ((58, 78), (503, 522), (1060, 1079), (1517, 1536)):
        d.add(bollard(d, x0, x1, 849, 932))


def building(night):
    d = Doc((0, 0, PW, PH), NIGHT if night else DAY, night)
    roof(d)
    top_floor(d)
    mid_floor(d)
    gnd_floor(d)
    slab(d, 137, 4.6, 12, 4)
    slab(d, 410, 6, 8, 4)
    slab(d, 643, 8, 9, 4)
    front(d)
    return d


def main():
    os.makedirs(OUT, exist_ok=True)
    for night in (False, True):
        building(night).save(os.path.join(OUT, 'building-%s.svg' % ('night' if night else 'day')))
    plant_file(os.path.join(OUT, 'plant-a.svg'), 101, 84, 118, 17)
    plant_file(os.path.join(OUT, 'plant-b.svg'), 202, 60, 80, 15)
    plant_file(os.path.join(OUT, 'plant-c.svg'), 303, 80, 96, 16)
    plant_file(os.path.join(OUT, 'plant-s.svg'), 404, 20, 34, 10)
    for name, cx, top, w, h, edge in VINES:
        for night in (False, True):
            vine_file(os.path.join(OUT, '%s%s.svg' % (name, '-n' if night else '')), sum(map(ord, name)) + 7, w, h, edge, night)
    bols = (68, 512.5, 1069.5, 1526.5)
    for name, x, w in hedge_segments():
        for night in (False, True):
            warm = [b - x for b in bols if -40 < b - x < w + 40] if night else None
            hedge_file(os.path.join(OUT, '%s%s.svg' % (name, '-n' if night else '')), int(x) + 5, w, HEDGE_Y1 - HEDGE_Y0, night, warm)
    js = ['  var P_PLANTS = [   // drawn plants that sway: file, base x, base y (top of the pot), width, height, mirrored']
    js.append('    ' + ', '.join("['%s', %s, %s, %s, %s, %d]" % (f, n(x), n(y), n(w), n(h), m) for f, x, y, w, h, m in PLANTS))
    js.append('  ];')
    js.append('  var P_VINES = [' + ', '.join("['%s', %s, %s, %s, %s, %s]" % (f, n(cx), n(t), n(w), n(h), n(e)) for f, cx, t, w, h, e in VINES) + '];   // file, centre x, top y, width, height, board edge')
    js.append('  var P_HEDGES = [' + ', '.join("['%s', %s, %s]" % (f, n(x), n(w)) for f, x, w in hedge_segments()) + '];   // file, x, width (y %d to %d)' % (HEDGE_Y0, HEDGE_Y1))
    print('\n'.join(js))


if __name__ == '__main__':
    main()
