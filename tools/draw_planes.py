"""Draws the aeroplanes that fly across the sky behind the office: six colour schemes, by day and by night.

Run:  python tools/draw_planes.py
Writes pa/static/hq/vec/plane1..6-day.svg and plane1..6-night.svg.

Each one is a side view of an airliner flying to the right, 100 long, nose at x = 100, with a fading vapour trail
behind it by day. By night the body is dark, the cabin windows glow, and the red beacon and the white wing-tip strobe
blink (SMIL inside the file, so it runs in an <img>). app.js (photoPlanes) flies them across, mirrored when they go left.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svgkit import Doc, R, E, C, PG, PA, G, n

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'pa', 'static', 'hq', 'vec')
VB = (-250, -30, 356, 52)   # app.js PLANE_* uses the same numbers
# tail, stripe, engine: generic colours, no airline's livery
LIVERIES = [('#1f4fa3', '#1f4fa3', '#d9dde3'), ('#c8202f', '#c8202f', '#c8202f'), ('#f08a24', '#f08a24', '#e6e9ee'),
            ('#1d8a4e', '#1d8a4e', '#1d8a4e'), ('#5b2a86', '#d4a017', '#5b2a86'), ('#0b8fb3', '#f2c230', '#0b8fb3')]


def plane(night, tail, stripe, engine):
    d = Doc(VB, night=night)
    if night:
        body = d.lg('pb', [(0, '#3c434e'), (.55, '#2a3038'), (1, '#1b1f25')])
        tail, stripe, engine = '#1f242c', '#2a3038', '#252a32'
    else:
        body = d.lg('pb', [(0, '#ffffff'), (.5, '#f1f3f6'), (.8, '#d9dee5'), (1, '#b9c0ca')])
        d.add(PA('M8 5L-246 6.2L-246 4.6Z', d.lg('trail', [(0, '#ffffff', 0), (.7, '#ffffff', .35), (1, '#ffffff', .6)], -246, 0, 8, 0, user=True)))
    # the far wing and the far tailplane, behind the body
    d.add(PG([(52, 1), (61, 1), (47, -6), (43, -6)], '#20252c' if night else '#c3c9d1'))
    d.add(PG([(10, -2), (19, -2), (8, -7), (5, -7)], '#20252c' if night else '#c3c9d1'))
    # tail fin
    d.add(PG([(6, -3.5), (0, -24), (9, -24), (26, -3.5)], tail))
    d.add(PG([(0, -24), (9, -24), (10, -22), (1.2, -22)], '#000', opacity=.15))
    # the body: a long capsule, the tail rising at the back
    d.add(PA('M2 -2.5C4 -4.6 10 -5 18 -5L90 -5C96 -5 100 -2.6 101 .2C101.6 2.8 98 5 92 5L22 5C14 5 8 3 2 -2.5Z', body))
    d.add(PA('M24 2.2L92 2.2C95 2.2 97.5 1.6 99.4 .6L99.8 1.5C97.8 2.7 95 3.2 92 3.2L24 3.2Z', stripe))   # the cheat line
    # cabin windows: by night they glow
    win = '#ffd98a' if night else '#3a4656'
    d.add(G([R(28 + 2.6 * i, -2.3, 1.2, 1.4, win) for i in range(24)], opacity=.9 if night else .85))
    d.add(PA('M93.5 -2.4L98.2 -2.1C99.2 -1.6 99.7 -1 99.9 -.4L93.8 -.6Z', '#ffe9b0' if night else '#1c2633', opacity=.9 if night else 1))
    d.add(R(66, -3.4, .7, 5.2, '#000', opacity=.2), R(36, -3.4, .7, 5.2, '#000', opacity=.2))   # the door lines
    # the near tailplane and the near wing with its engine, in front of the body
    d.add(PG([(9, 1), (20, 1), (6, 7), (2, 7)], '#2a3038' if night else '#e3e7ec'))
    d.add(PG([(50, 2.6), (64, 2.6), (40, 14), (35, 14)], '#2f353e' if night else '#e8ebef'))
    d.add(PG([(50, 2.6), (64, 2.6), (63, 3.6), (49, 3.6)], '#000', opacity=.15))
    d.add(PA('M44 7.2C44 5.6 46 5 49 5L57 5C58.6 5 59.4 6.1 59.4 7.6C59.4 9.1 58.6 10.2 57 10.2L49 10.2C46 10.2 44 9.2 44 7.2Z', engine))
    d.add(E(58.8, 7.6, 1.1, 2.4, '#111418', opacity=.85))
    if night:   # navigation lights: steady red on the wing tip and white at the tail, a red beacon and a white strobe blinking
        d.add(C(36, 14, .9, '#ff4a3a'), C(.8, -23.6, .7, '#ffffff'))
        d.raw('pgl', '<radialGradient id="pgl"><stop offset="0" stop-color="#ff5a4a" stop-opacity=".9"/><stop offset="1" stop-color="#ff5a4a" stop-opacity="0"/></radialGradient>')
        d.raw('wgl', '<radialGradient id="wgl"><stop offset="0" stop-color="#ffffff" stop-opacity=".95"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/></radialGradient>')
        d.add('<g opacity="0"><circle cx="60" cy="-5.6" r="5" fill="url(#pgl)"/><circle cx="60" cy="-5.6" r="1.1" fill="#ff7a6a"/>'
              '<animate attributeName="opacity" values="0;1;0;0" keyTimes="0;.08;.22;1" dur="1.3s" repeatCount="indefinite"/></g>')
        d.add('<g opacity="0"><circle cx="36" cy="14" r="6" fill="url(#wgl)"/><circle cx="36" cy="14" r="1.2" fill="#ffffff"/>'
              '<animate attributeName="opacity" values="0;0;1;0;1;0;0" keyTimes="0;.5;.54;.6;.64;.7;1" dur="1.9s" repeatCount="indefinite"/></g>')
    return d


def main():
    os.makedirs(OUT, exist_ok=True)
    for i, (tail, stripe, engine) in enumerate(LIVERIES):
        for night in (False, True):
            f = os.path.join(OUT, 'plane%d-%s.svg' % (i + 1, 'night' if night else 'day'))
            plane(night, tail, stripe, engine).save(f)
    print('planes', len(LIVERIES), os.path.getsize(os.path.join(OUT, 'plane1-day.svg')), os.path.getsize(os.path.join(OUT, 'plane1-night.svg')))


if __name__ == '__main__':
    main()
