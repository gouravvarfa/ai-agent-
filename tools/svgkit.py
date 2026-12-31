"""Small helpers for writing SVG by hand in Python: numbers, shapes, gradients, one document."""
import math

SERIF = "Georgia,'Times New Roman',serif"
SANS = "'Segoe UI',Helvetica,Arial,sans-serif"


def n(v):
    s = ('%.2f' % v).rstrip('0').rstrip('.')
    return '0' if s in ('', '-0') else s


def pth(*a):
    """Path data from tokens: letters stay, numbers are written short. pth('M', 1, 2, 'L', 3, 4, 'Z')"""
    return ' '.join(t if isinstance(t, str) else n(t) for t in a)


def pts(p):
    return ' '.join('%s,%s' % (n(x), n(y)) for x, y in p)


def att(kw):
    out = ''
    for k, v in kw.items():
        if v is None:
            continue
        k = k.rstrip('_').replace('__', ':').replace('_', '-')
        out += ' %s="%s"' % (k, n(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
    return out


def R(x, y, w, h, fill, **kw):
    return '<rect x="%s" y="%s" width="%s" height="%s" fill="%s"%s/>' % (n(x), n(y), n(max(w, 0)), n(max(h, 0)), fill, att(kw))


def E(cx, cy, rx, ry, fill, **kw):
    return '<ellipse cx="%s" cy="%s" rx="%s" ry="%s" fill="%s"%s/>' % (n(cx), n(cy), n(rx), n(ry), fill, att(kw))


def C(cx, cy, r, fill, **kw):
    return '<circle cx="%s" cy="%s" r="%s" fill="%s"%s/>' % (n(cx), n(cy), n(r), fill, att(kw))


def PG(p, fill, **kw):
    return '<polygon points="%s" fill="%s"%s/>' % (pts(p), fill, att(kw))


def PA(d, fill, **kw):
    return '<path d="%s" fill="%s"%s/>' % (d, fill, att(kw))


def LN(x1, y1, x2, y2, stroke, w, **kw):
    return '<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" stroke-width="%s"%s/>' % (n(x1), n(y1), n(x2), n(y2), stroke, n(w), att(kw))


def PL(p, stroke, w, **kw):
    kw.setdefault('fill', 'none')
    return '<polyline points="%s" stroke="%s" stroke-width="%s"%s/>' % (pts(p), stroke, n(w), att(kw))


def TX(x, y, s, size, fill, anchor='middle', family=SERIF, weight='600', **kw):
    return '<text x="%s" y="%s" font-family="%s" font-size="%s" font-weight="%s" text-anchor="%s" fill="%s"%s>%s</text>' % (
        n(x), n(y), family, n(size), weight, anchor, fill, att(kw), s)


def G(items, **kw):
    return '<g%s>%s</g>' % (att(kw), ''.join(flat(items)))


def flat(items):
    out = []
    for it in items:
        if isinstance(it, (list, tuple)):
            out.extend(flat(it))
        elif it:
            out.append(it)
    return out


def stops_xml(stops):
    out = ''
    for s in stops:
        o, c = s[0], s[1]
        a = s[2] if len(s) > 2 else None
        out += '<stop offset="%s" stop-color="%s"%s/>' % (n(o), c, '' if a is None else ' stop-opacity="%s"' % n(a))
    return out


def arc_pts(cx, cy, rx, ry, a0, a1, k=24):
    return [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * i / k)), cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / k))) for i in range(k + 1)]


class Doc:
    def __init__(self, vb, palette=None, night=False):
        self.vb = vb
        self.p = palette or {}
        self.night = night
        self.defs = []
        self.body = []
        self.ids = set()

    def add(self, *items):
        self.body.extend(flat(items))

    def raw(self, gid, xml):
        if gid not in self.ids:
            self.ids.add(gid)
            self.defs.append(xml)
        return 'url(#%s)' % gid

    def lg(self, gid, stops, x1=0, y1=0, x2=0, y2=1, user=False):
        return self.raw(gid, '<linearGradient id="%s" x1="%s" y1="%s" x2="%s" y2="%s"%s>%s</linearGradient>' % (
            gid, n(x1), n(y1), n(x2), n(y2), ' gradientUnits="userSpaceOnUse"' if user else '', stops_xml(stops)))

    def rg(self, gid, stops, cx=.5, cy=.5, r=.5, fx=None, fy=None, user=False):
        f = '' if fx is None else ' fx="%s" fy="%s"' % (n(fx), n(fy))
        return self.raw(gid, '<radialGradient id="%s" cx="%s" cy="%s" r="%s"%s%s>%s</radialGradient>' % (
            gid, n(cx), n(cy), n(r), f, ' gradientUnits="userSpaceOnUse"' if user else '', stops_xml(stops)))

    def blur(self, gid, sd, pad=60):
        return self.raw(gid, '<filter id="%s" x="-%d%%" y="-%d%%" width="%d%%" height="%d%%"><feGaussianBlur stdDeviation="%s"/></filter>' % (
            gid, pad, pad * 4, 100 + 2 * pad, 100 + 8 * pad, n(sd)))

    def clip(self, cid, shape):
        self.raw(cid, '<clipPath id="%s">%s</clipPath>' % (cid, shape))
        return 'url(#%s)' % cid

    def svg(self):
        x, y, w, h = self.vb
        return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="%s %s %s %s" width="%s" height="%s">'
                '<defs>%s</defs>%s</svg>\n') % (n(x), n(y), n(w), n(h), n(w), n(h), ''.join(self.defs), ''.join(self.body))

    def save(self, path):
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(self.svg())
