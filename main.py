# main.py -- "The World in One Day": Thursday 3 December 2026.
# Step 1: imports, canvas, and a from-scratch TrueType font engine.
# This program is pure Python 3 standard library, draws everything in
# code (no photos, no network), and writes one 1024x1024 PNG.
# It renders smooth text from the bundled Noto Sans subset fonts by
# parsing their TTF tables (cmap format 4/12 + glyf quadratic outlines)
# and rasterising with supersampled scanline coverage anti-aliasing.

import os
import struct
import sys
import zlib

W = 1024
H = 1024

# ---------------------------------------------------------------------------
# Step 1a: the RGB canvas and flat drawing primitives.
# ---------------------------------------------------------------------------
PAPER = (250, 246, 238)      # warm newsprint
INK = (18, 18, 20)           # near-black text
RED = (178, 34, 28)          # broadsheet red accent
NAVY = (16, 32, 54)          # dark navy header
BLUE = (36, 84, 138)
TEAL = (18, 110, 105)
GOLD = (176, 128, 28)
GREEN = (46, 110, 58)
GREY = (110, 108, 100)
LIGHT = (236, 230, 218)
WHITE = (255, 255, 255)

canvas = bytearray(PAPER[0] for _ in range(W * H * 3))
for _i in range(W * H):
    canvas[_i * 3] = PAPER[0]
    canvas[_i * 3 + 1] = PAPER[1]
    canvas[_i * 3 + 2] = PAPER[2]


def set_px(x, y, color):
    if 0 <= x < W and 0 <= y < H:
        o = (y * W + x) * 3
        canvas[o] = color[0]
        canvas[o + 1] = color[1]
        canvas[o + 2] = color[2]


def blend_px(x, y, color, alpha):
    # Step 1b: alpha-blend one pixel; alpha is 0..255 coverage.
    if alpha <= 0 or not (0 <= x < W and 0 <= y < H):
        return
    if alpha >= 255:
        set_px(x, y, color)
        return
    o = (y * W + x) * 3
    a = alpha / 255.0
    canvas[o] = int(color[0] * a + canvas[o] * (1 - a) + 0.5)
    canvas[o + 1] = int(color[1] * a + canvas[o + 1] * (1 - a) + 0.5)
    canvas[o + 2] = int(color[2] * a + canvas[o + 2] * (1 - a) + 0.5)


def rect(x, y, w, h, color):
    # Step 1c: fill an axis-aligned rectangle, clipped to the canvas.
    x0 = max(0, int(x))
    y0 = max(0, int(y))
    x1 = min(W, int(x + w))
    y1 = min(H, int(y + h))
    if x1 <= x0 or y1 <= y0:
        return
    r, g, b = color
    for yy in range(y0, y1):
        o = (yy * W + x0) * 3
        for xx in range(x0, x1):
            canvas[o] = r
            canvas[o + 1] = g
            canvas[o + 2] = b
            o += 3


def hline(x0, x1, y, color, thick=1):
    rect(x0, y - thick // 2, x1 - x0, thick, color)


def vline(x, y0, y1, color, thick=1):
    rect(x - thick // 2, y0, thick, y1 - y0, color)


def fill_poly(points, color):
    # Step 1d: even-odd scanline fill of a flat polygon (used for the
    # flat vector illustrations and the map continents).
    if len(points) < 3:
        return
    ys = [p[1] for p in points]
    y0 = max(0, int(min(ys)))
    y1 = min(H - 1, int(max(ys)) + 1)
    n = len(points)
    for y in range(y0, y1 + 1):
        yc = y + 0.5
        xs = []
        for i in range(n):
            x1, y1p = points[i]
            x2, y2p = points[(i + 1) % n]
            if (y1p <= yc < y2p) or (y2p <= yc < y1p):
                t = (yc - y1p) / (y2p - y1p)
                xs.append(x1 + t * (x2 - x1))
        xs.sort()
        for k in range(0, len(xs) - 1, 2):
            xa = max(0, int(xs[k] + 0.5))
            xb = min(W - 1, int(xs[k + 1] + 0.5))
            for x in range(xa, xb + 1):
                set_px(x, y, color)


def fill_circle(cx, cy, r, color):
    # Step 1e: filled circle via horizontal spans.
    cx = int(cx)
    cy = int(cy)
    r = int(r)
    for dy in range(-r, r + 1):
        dx = int((r * r - dy * dy) ** 0.5)
        for x in range(cx - dx, cx + dx + 1):
            set_px(x, cy + dy, color)


def ring(cx, cy, r, color, thick=2):
    cx = int(cx)
    cy = int(cy)
    r = int(r)
    for dy in range(-r, r + 1):
        dx = int((r * r - dy * dy) ** 0.5)
        for x in range(cx - dx, cx + dx + 1):
            d = (x - cx) ** 2 + dy * dy
            if d >= (r - thick) ** 2:
                set_px(x, cy + dy, color)


# ---------------------------------------------------------------------------
# Step 2: TrueType parsing -- cmap (format 4 and 12), hmtx, loca, glyf.
# ---------------------------------------------------------------------------
def _u16(b, o):
    return struct.unpack_from(">H", b, o)[0]


def _i16(b, o):
    return struct.unpack_from(">h", b, o)[0]


def _u32(b, o):
    return struct.unpack_from(">I", b, o)[0]


class Font(object):
    def __init__(self, path):
        # Step 2a: read the file and index its tables by tag.
        with open(path, "rb") as f:
            self.data = f.read()
        d = self.data
        ntab = _u16(d, 4)
        self.tables = {}
        for i in range(ntab):
            o = 12 + i * 16
            tag = d[o:o + 4].decode("latin1")
            self.tables[tag] = (_u32(d, o + 8), _u32(d, o + 12))
        head, _ = self.tables["head"]
        self.upm = _u16(d, head + 18)
        self.index_to_loc = _i16(d, head + 50)
        maxp, _ = self.tables["maxp"]
        self.num_glyphs = _u16(d, maxp + 4)
        hhea, _ = self.tables["hhea"]
        self.num_hmetrics = _u16(d, hhea + 34)
        self.ascent = _i16(d, hhea + 4)
        self.descent = _i16(d, hhea + 6)
        self._build_cmap()
        self._glyph_cache = {}
        self._outline_cache = {}

    def _build_cmap(self):
        # Step 2b: pick a Unicode cmap subtable; format 12 preferred,
        # format 4 otherwise. Build a char -> glyph id map.
        d = self.data
        off, _ = self.tables["cmap"]
        nsub = _u16(d, off + 2)
        fmt12 = None
        fmt4 = None
        for i in range(nsub):
            so = off + 4 + i * 8
            sub = off + _u32(d, so + 4)
            fmt = _u16(d, sub)
            if fmt == 12 and fmt12 is None:
                fmt12 = sub
            elif fmt == 4 and fmt4 is None:
                fmt4 = sub
        self.cmap = {}
        if fmt12 is not None:
            ngroups = _u32(d, fmt12 + 12)
            for i in range(ngroups):
                go = fmt12 + 16 + i * 12
                s, e, g = _u32(d, go), _u32(d, go + 4), _u32(d, go + 8)
                for cp in range(s, e + 1):
                    self.cmap[cp] = g + (cp - s)
        elif fmt4 is not None:
            seg2 = _u16(d, fmt4 + 6)
            seg = seg2 // 2
            end_base = fmt4 + 14
            start_base = end_base + seg * 2 + 2
            delta_base = start_base + seg * 2
            range_base = delta_base + seg * 2
            for i in range(seg):
                end = _u16(d, end_base + i * 2)
                start = _u16(d, start_base + i * 2)
                delta = _i16(d, delta_base + i * 2)
                roff = _u16(d, range_base + i * 2)
                if start == 0xFFFF and end == 0xFFFF:
                    continue
                for cp in range(start, end + 1):
                    if roff == 0:
                        gid = (cp + delta) & 0xFFFF
                    else:
                        go = range_base + i * 2 + roff + (cp - start) * 2
                        gid = _u16(d, go)
                        if gid:
                            gid = (gid + delta) & 0xFFFF
                    self.cmap[cp] = gid

    def glyph_id(self, ch):
        return self.cmap.get(ord(ch), 0)

    def advance(self, gid, size):
        # Step 2c: horizontal advance of one glyph, scaled to `size` px.
        d = self.data
        off, _ = self.tables["hmtx"]
        if gid < self.num_hmetrics:
            adv = _u16(d, off + gid * 4)
        else:
            adv = _u16(d, off + (self.num_hmetrics - 1) * 4)
        return adv * size / self.upm

    def _loca_offset(self, gid):
        d = self.data
        off, _ = self.tables["loca"]
        if self.index_to_loc == 0:
            return _u16(d, off + gid * 2) * 2, _u16(d, off + (gid + 1) * 2) * 2
        return _u32(d, off + gid * 4), _u32(d, off + (gid + 1) * 4)

    def outline(self, gid):
        # Step 2d: decode one glyph into contours of (x, y, on_curve)
        # points in font units. Handles simple and composite glyphs.
        if gid in self._outline_cache:
            return self._outline_cache[gid]
        d = self.data
        goff, _ = self.tables["glyf"]
        start, end = self._loca_offset(gid)
        contours = []
        if end <= start:
            self._outline_cache[gid] = contours
            return contours
        o = goff + start
        ncont = _i16(d, o)
        if ncont >= 0:
            contours = self._simple_outline(d, o, ncont)
        else:
            contours = self._composite_outline(d, o)
        self._outline_cache[gid] = contours
        return contours

    def _simple_outline(self, d, o, ncont):
        end_pts = [_u16(d, o + 10 + i * 2) for i in range(ncont)]
        npts = end_pts[-1] + 1 if npts_ok(end_pts) else 0
        ilen = _u16(d, o + 10 + ncont * 2)
        p = o + 10 + ncont * 2 + 2 + ilen
        flags = []
        while len(flags) < npts:
            fl = d[p]
            p += 1
            flags.append(fl)
            if fl & 0x08:
                rep = d[p]
                p += 1
                flags.extend([fl] * rep)
        xs = []
        x = 0
        for fl in flags:
            if fl & 0x02:
                dx = d[p]
                p += 1
                if not (fl & 0x10):
                    dx = -dx
                x += dx
            elif not (fl & 0x10):
                x += _i16(d, p)
                p += 2
            xs.append(x)
        ys = []
        y = 0
        for fl in flags:
            if fl & 0x04:
                dy = d[p]
                p += 1
                if not (fl & 0x20):
                    dy = -dy
                y += dy
            elif not (fl & 0x20):
                y += _i16(d, p)
                p += 2
            ys.append(y)
        contours = []
        prev = 0
        for ep in end_pts:
            pts = [(xs[i], ys[i], bool(flags[i] & 0x01))
                   for i in range(prev, ep + 1)]
            contours.append(pts)
            prev = ep + 1
        return contours

    def _composite_outline(self, d, o):
        # Step 2e: composite glyph -- gather component outlines, apply
        # each component's offset/scale/2x2 transform, merge contours.
        contours = []
        p = o + 10
        while True:
            flags = _u16(d, p)
            comp = _u16(d, p + 2)
            p += 4
            if flags & 0x0001:  # args are xy values
                arg1 = _i16(d, p)
                arg2 = _i16(d, p + 2)
                p += 4
                dx, dy = arg1, arg2
            else:
                arg1 = _u16(d, p)
                arg2 = _u16(d, p + 2)
                p += 4
                dx, dy = 0, 0  # point matching: rare in this subset; ignore
            a, b, c, e = 1.0, 0.0, 0.0, 1.0
            if flags & 0x0008:
                s = _i16(d, p) / 16384.0
                p += 2
                a, e = s, s
            elif flags & 0x0040:
                a = _i16(d, p) / 16384.0
                e = _i16(d, p + 2) / 16384.0
                p += 4
            elif flags & 0x0080:
                a = _i16(d, p) / 16384.0
                b = _i16(d, p + 2) / 16384.0
                c = _i16(d, p + 4) / 16384.0
                e = _i16(d, p + 6) / 16384.0
                p += 8
            sub = self.outline(comp)
            for pts in sub:
                contours.append([(x * a + y * c + dx, x * b + y * e + dy, on)
                                 for (x, y, on) in pts])
            if not (flags & 0x0020):
                break
        return contours


def npts_ok(end_pts):
    return len(end_pts) > 0 and end_pts[-1] >= 0


# ---------------------------------------------------------------------------
# Step 3: flatten quadratic outlines and rasterise glyphs with 4x
# supersampled scanline coverage (smooth anti-aliased text).
# ---------------------------------------------------------------------------
def _flatten_contour(pts, scale):
    # Step 3a: turn one contour into a polyline in pixel space.
    # Consecutive off-curve points imply an on-curve midpoint; each
    # quadratic segment is subdivided into short straight steps.
    if not pts:
        return []
    # Expand the contour into a cyclic list of (x, y, on) with implicit
    # midpoints inserted, then walk segment by segment.
    exp = []
    n = len(pts)
    for i in range(n):
        x, y, on = pts[i]
        exp.append((x * scale, y * scale, on))
        nx, ny, non = pts[(i + 1) % n]
        if not on and not non:
            exp.append(((x + nx) * 0.5 * scale, (y + ny) * 0.5 * scale, True))
    # Find a starting on-curve point.
    start = 0
    for i, p in enumerate(exp):
        if p[2]:
            start = i
            break
    poly = []
    m = len(exp)
    i = start
    cur = exp[i]
    poly.append((cur[0], cur[1]))
    steps = 0
    while steps < m + 2:
        steps += 1
        nxt = exp[(i + 1) % m]
        if nxt[2]:
            poly.append((nxt[0], nxt[1]))
            i = (i + 1) % m
            if i == start:
                break
        else:
            after = exp[(i + 2) % m]
            x0, y0 = cur[0], cur[1]
            x1, y1 = nxt[0], nxt[1]
            x2, y2 = after[0], after[1]
            # Quadratic Bezier, 8 subdivisions (12 for long curves).
            seg_len = abs(x2 - x0) + abs(y2 - y0)
            nsub = 12 if seg_len > 24 else 8
            for s in range(1, nsub + 1):
                t = s / nsub
                mt = 1 - t
                poly.append((mt * mt * x0 + 2 * mt * t * x1 + t * t * x2,
                             mt * mt * y0 + 2 * mt * t * y1 + t * t * y2))
            cur = after
            i = (i + 2) % m
            if i == start:
                break
    return poly


def _rasterise_poly(polys, w, h):
    # Step 3b: rasterise several contour polylines into a coverage
    # bitmap (w x h bytes, 0..255) with 4x supersampling in both axes.
    # All contours share one even-odd pass, so counters (the holes in
    # letters like O, D, e) come out empty.
    SS = 4
    sw, sh = w * SS, h * SS
    cov = bytearray(sw * sh)
    polys = [p for p in polys if len(p) >= 3]
    if not polys:
        return bytes(bytearray(w * h)), w, h
    allpts = [(x * SS, y * SS) for poly in polys for (x, y) in poly]
    n_all = []
    for poly in polys:
        n_all.append([(x * SS, y * SS) for (x, y) in poly])
    ymin = max(0, int(min(p[1] for p in allpts)))
    ymax = min(sh - 1, int(max(p[1] for p in allpts)) + 1)
    for sy in range(ymin, ymax + 1):
        yc = sy + 0.5
        xs = []
        for pts in n_all:
            n = len(pts)
            for i in range(n):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % n]
                if (y1 <= yc < y2) or (y2 <= yc < y1):
                    t = (yc - y1) / (y2 - y1)
                    xs.append(x1 + t * (x2 - x1))
        xs.sort()
        for k in range(0, len(xs) - 1, 2):
            xa = max(0, int(xs[k] + 0.5))
            xb = min(sw - 1, int(xs[k + 1] + 0.5))
            base = sy * sw
            for x in range(xa, xb + 1):
                cov[base + x] = 1
    # Box-downsample 4x4 blocks into 0..255 coverage.
    out = bytearray(w * h)
    for y in range(h):
        for x in range(w):
            s = 0
            for dy in range(SS):
                base = (y * SS + dy) * sw + x * SS
                s += sum(cov[base:base + SS])
            out[y * w + x] = (s * 255) // (SS * SS)
    return bytes(out), w, h


def _glyph_bitmap(font, gid, size):
    # Step 3c: render one glyph at `size` px; returns
    # (bitmap, width, height, bearing_x, bearing_y, advance).
    key = (gid, size)
    if key in font._glyph_cache:
        return font._glyph_cache[key]
    scale = size / font.upm
    contours = font.outline(gid)
    polys = [_flatten_contour(c, scale) for c in contours]
    polys = [p for p in polys if len(p) >= 3]
    adv = font.advance(gid, size)
    if not polys:
        res = (b"", 0, 0, 0, 0, adv)
        font._glyph_cache[key] = res
        return res
    allx = [p[0] for poly in polys for p in poly]
    ally = [p[1] for poly in polys for p in poly]
    minx = min(allx)
    maxx = max(allx)
    miny = min(ally)
    maxy = max(ally)
    bx = int(minx)
    by = int(maxy)  # top of glyph in font-up space
    gw = max(1, int(maxx) - bx + 1)
    gh = max(1, int(maxy) - int(miny) + 1)
    # One even-odd pass over every contour at once: counters stay open.
    shifted = [[(x - bx, by - y) for (x, y) in poly] for poly in polys]
    acc, _, _ = _rasterise_poly(shifted, gw, gh)
    res = (acc, gw, gh, bx, by, adv)
    font._glyph_cache[key] = res
    return res


def text_width(font, text, size):
    # Step 3d: advance width of a string at `size` px.
    w = 0.0
    for ch in text:
        w += font.advance(font.glyph_id(ch), size)
    return w


def draw_text(x, y, text, font, size, color):
    # Step 3e: draw one line of text; (x, y) is the top-left of the
    # text's em box top (baseline sits at y + ascent).
    pen = float(x)
    asc = font.ascent * size / font.upm
    base_y = y + asc
    for ch in text:
        gid = font.glyph_id(ch)
        if gid == 0 and ch != " ":
            pen += font.advance(gid, size)
            continue
        bmp, gw, gh, bx, by, adv = _glyph_bitmap(font, gid, size)
        if gw and gh:
            gx = int(pen + bx + 0.5)
            gy = int(base_y - by + 0.5)
            for yy in range(gh):
                cy = gy + yy
                if cy < 0 or cy >= H:
                    continue
                row = bmp[yy * gw:(yy + 1) * gw]
                for xx in range(gw):
                    a = row[xx]
                    if a:
                        blend_px(gx + xx, cy, color, a)
        pen += adv
    return pen - x


def wrap_text(text, font, size, max_w):
    # Step 3f: greedy word wrap; returns a list of lines that fit.
    words = text.split(" ")
    lines = []
    cur = ""
    for wd in words:
        trial = (cur + " " + wd).strip()
        if text_width(font, trial, size) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines


def draw_para(x, y, text, font, size, color, max_w, leading=None):
    # Step 3g: draw a wrapped paragraph; returns the y after the last line.
    if leading is None:
        leading = size + 3
    lines = wrap_text(text, font, size, max_w)
    for ln in lines:
        draw_text(x, y, ln, font, size, color)
        y += leading
    return y


def draw_text_centered(cx, y, text, font, size, color):
    w = text_width(font, text, size)
    draw_text(cx - w / 2, y, text, font, size, color)
    return w


def draw_text_right(x, y, text, font, size, color):
    w = text_width(font, text, size)
    draw_text(x - w, y, text, font, size, color)
    return w


def pill(x, y, text, font, size, fg, bg):
    # Step 3h: small filled label chip; returns its width.
    pad = 5
    w = text_width(font, text, size) + pad * 2
    h = size + 7
    rect(x, y, w, h, bg)
    draw_text(x + pad, y + 3, text, font, size, fg)
    return w


# ---------------------------------------------------------------------------
# Step 4: the day's news -- 39 stories, all dated 3 December 2026
# (happened, or first reported, that day in any time zone), each with a
# region, a field, a status and a source. 3 headlines + 10 cards + 26 briefs.
# ---------------------------------------------------------------------------
DATE_STR = "Thursday 3 December 2026"
HEADLINES = [
    {"n": 1, "region": "Middle East", "field": "War", "status": "REPORTED",
     "src": "Reuters", "kind": "tanker", "chip": "1 TANKER ON FIRE",
     "title": "Tanker hits mine in Strait of Hormuz",
     "body": "Iran's IRGC navy said an oil tanker exploded and caught fire "
             "after striking a sea mine while leaving the strait by a "
             "southern route it calls unauthorised, under US air cover.",
     "why": "The strait carries a fifth of the world's seaborne oil; any "
            "closure threat moves energy prices and Gulf shipping."},
    {"n": 2, "region": "North America", "field": "Politics", "status": "OFFICIAL",
     "src": "AP", "kind": "capitol", "chip": "419-4 HOUSE VOTE",
     "title": "Senate passes Epstein files bill unanimously",
     "body": "The US Senate passed the Epstein Files Transparency Act II by "
             "unanimous consent, a day after the House approved it 419-4. "
             "The bill now goes to President Trump.",
     "why": "It forces the Justice Department to release its Epstein files, "
            "ending a years-long secrecy fight in Congress."},
    {"n": 3, "region": "Global", "field": "Climate", "status": "OFFICIAL",
     "src": "WMO / Copernicus", "kind": "globe", "chip": "+2.05C NOVEMBER",
     "title": "Strongest El Nino on record; November tops 2C",
     "body": "The WMO said the current El Nino is the strongest since records "
             "began in 1950 and will last into 2027. November averaged more "
             "than 2.05C above pre-industrial levels.",
     "why": "The WMO warns it could push 49 million more people into acute "
            "food insecurity by the end of 2027."},
]

CARDS = [
    {"n": 4, "region": "Europe", "field": "War", "status": "REPORTED",
     "src": "Reuters", "kind": "kyiv", "chip": "4 KILLED",
     "title": "Russian strike hits Kyiv mall; 4 dead",
     "body": "A strike hit a shopping centre in Kyiv's Obolon district, "
             "killing four. The blast damaged the German embassy."},
    {"n": 5, "region": "North America", "field": "Technology", "status": "REPORTED",
     "src": "Reuters", "kind": "chip", "chip": "10:00 AM HEARING",
     "title": "Huang faces Senate over China chips",
     "body": "Nvidia chief Jensen Huang testified in public before the Senate "
             "Banking Committee on chips reaching China."},
    {"n": 6, "region": "Middle East", "field": "Politics", "status": "REPORTED",
     "src": "Just Security", "kind": "israel", "chip": "COALITION TALKS",
     "title": "Eisenkot bid to oust Netanyahu back on",
     "body": "Israeli PM-elect Gadi Eisenkot is back on track to unseat "
             "Benjamin Netanyahu after allied lawmakers broke ranks."},
    {"n": 7, "region": "South Asia", "field": "Disaster", "status": "OFFICIAL",
     "src": "AP", "kind": "nepal", "chip": "4,000 DEAD",
     "title": "Nepal declares 4,000 flood missing dead",
     "body": "Nepal declared nearly 4,000 people missing since the August "
             "floods legally dead."},
    {"n": 8, "region": "Africa", "field": "Migration", "status": "REPORTED",
     "src": "OneTurn", "kind": "boat", "chip": "100+ FEARED DEAD",
     "title": "100+ feared dead as migrant boat sinks",
     "body": "More than 100 people are feared dead after a migrant boat sank "
             "off the coast of Mauritania."},
    {"n": 9, "region": "North America", "field": "Cybersecurity", "status": "REPORTED",
     "src": "Morning Briefing", "kind": "cyber", "chip": "SYSTEM OFFLINE",
     "title": "Canada export system offline after AI cyberattack",
     "body": "Canada took its export-permit system offline after an AI-driven "
             "cyberattack on government systems."},
    {"n": 10, "region": "Global", "field": "Music", "status": "OFFICIAL",
     "src": "Spotify", "kind": "music", "chip": "5TH TIME",
     "title": "Bad Bunny tops Spotify Wrapped a 5th time",
     "body": "Spotify Wrapped named Bad Bunny its most-streamed artist of "
             "2026, the first act ever to top the chart five times."},
    {"n": 11, "region": "Europe", "field": "Football", "status": "OFFICIAL",
     "src": "Premier League", "kind": "football", "chip": "NEWCASTLE 2-1 MAN UTD",
     "title": "Barnes double sinks Man Utd 2-1",
     "body": "Harvey Barnes scored twice as Newcastle beat Man Utd 2-1. "
             "United sit 19th, one win in 13."},
    {"n": 12, "region": "Europe", "field": "Chess", "status": "REPORTED",
     "src": "myKhel", "kind": "chess", "chip": "4.5-2.5 SINDAROV",
     "title": "Gukesh held in chess title Game 7",
     "body": "World champion D Gukesh could not break Javokhir Sindarov's "
             "defence in a 4-hour Game 7 draw in Geneva."},
    {"n": 13, "region": "North America", "field": "Technology", "status": "OFFICIAL",
     "src": "Google", "kind": "ai", "chip": "3X FASTER",
     "title": "Google launches Gemini 4 Live",
     "body": "Google launched Gemini 4 Live, promising real-time AI three "
             "times faster."},
]

BRIEFS = [
    (14, "RIYADH", "Houthi missile debris hits office tower, 4 hurt", "Al Jazeera", "Middle East", "War"),
    (15, "KUWAIT", "Army: radars missed drone in deadly Port Shuaiba attack", "AP", "Middle East", "War"),
    (16, "ISLAMABAD", "US cuts Pakistani bank's UAE branches over Iran sanctions", "US Treasury", "South Asia", "Finance"),
    (17, "COPENHAGEN", "Denmark, France to sign nuclear deterrence pact", "Just Security", "Europe", "Defence"),
    (18, "OSLO", "Nobel Peace Prize committee chief removed", "Just Security", "Europe", "Politics"),
    (19, "WASHINGTON", "Supreme Court split on state assault-weapons bans", "Morning Briefing", "North America", "Law"),
    (20, "ADAK", "M5.7 quake strikes off Alaska's Aleutians", "USGS", "North America", "Science"),
    (21, "EASTER ISLAND", "M5.6 quake recorded SE of Easter Island", "USGS", "South America", "Science"),
    (22, "SEOUL", "Kimchi bacterium found to bind nanoplastics", "Spearnet", "East Asia", "Science"),
    (23, "NEW ORLEANS", "Lakers edge Pelicans 129-123", "NBA", "North America", "Basketball"),
    (24, "MINNEAPOLIS", "Timberwolves survive Clippers 124-122", "NBA", "North America", "Basketball"),
    (25, "PHILADELPHIA", "76ers beat Nuggets 119-103", "NBA", "North America", "Basketball"),
    (26, "PERTH", "Scorchers win WBBL qualifier in super over", "Sportradar", "Oceania", "Cricket"),
    (27, "WASHINGTON", "Nvidia chips 'trained satellite AI that eyed US bases'", "CNBC", "East Asia", "Technology"),
    (28, "SYDNEY", "Five share Australian Open lead at 5 under", "Sportradar", "Oceania", "Golf"),
    (29, "LONDON", "Chelsea score twice in stoppage time to beat Palace 2-1", "Premier League", "Europe", "Football"),
    (30, "LIVERPOOL", "Barcola's 90+5' winner sinks Sunderland 2-1", "Premier League", "Europe", "Football"),
    (31, "MANCHESTER", "Man City beat Leeds 2-0; Haaland scores", "Premier League", "Europe", "Football"),
    (32, "HONG KONG", "Kitchee beat Kuching 2-0 in AFC Champions League Two", "SportsCafe", "East Asia", "Football"),
    (33, "SAN FRANCISCO", "Salesforce outlook disappoints as AI bet wobbles", "Morning Briefing", "North America", "Business"),
    (34, "WASHINGTON", "CISA orders patch of exploited file-server flaw", "Morning Briefing", "North America", "Cybersecurity"),
    (35, "LONDON", "UK probes suspected AI cyberattack on pensions dept", "Morning Briefing", "Europe", "Cybersecurity"),
    (36, "VIRGINIA", "School district left staff unscreened, audit finds", "Morning Briefing", "North America", "Education"),
    (37, "LIMA", "Floods put Peru districts in emergency as El Nino bites", "WMO", "South America", "Disaster"),
    (38, "SEOUL", "Rare 4.5-hour 'Don Carlos' draws opera crowds", "NYT", "East Asia", "Culture"),
    (39, "SINGAPORE", "Home United rout Wofoo Tai Po 3-0", "SportsCafe", "Southeast Asia", "Football"),
]

STATS = [
    ("419-4", "House vote for the Epstein files bill"),
    ("4,000", "Nepal flood missing declared dead"),
    ("+2.05C", "November warming vs pre-industrial"),
    ("100+", "Feared dead off Mauritania"),
    ("49M", "More at food-insecurity risk by 2027"),
    ("5TH", "Bad Bunny's Wrapped No. 1 in a row"),
]

TIMELINE = [
    ("02:57 UTC", "M5.6 quake SE of Easter Island"),
    ("10:00 EST", "Huang testifies to the Senate"),
    ("10:59 UTC", "M5.7 quake off Adak, Alaska"),
    ("MORNING", "Berlin summons Russian envoy"),
    ("EVENING", "Senate passes Epstein bill"),
    ("20:00 GMT", "Spurs v Fulham tonight"),
]

EXCLUDED = [
    ("Tue Dec 1", "Iraq leaders hold national dialogue in Baghdad"),
    ("Wed Dec 2", "Abhishek Sharma smashes 140 off 52 in Nagpur"),
    ("Mon Nov 30", "Israel Antiquities Authority publishes dig report"),
]

NOT_YET = [
    "Tonight 20:00 GMT: Tottenham v Fulham kicks off",
    "Next: World Chess Championship Game 8 in Geneva",
    "This week: NATO foreign ministers meet in Brussels",
]

REGIONS = ["Middle East", "North America", "Global", "Europe", "South Asia",
           "Africa", "Oceania", "East Asia", "South America", "Southeast Asia"]
FIELDS = ["War", "Politics", "Climate", "Technology", "Cybersecurity",
          "Disaster", "Migration", "Music", "Football", "Chess", "Finance",
          "Defence", "Law", "Science", "Basketball", "Cricket", "Golf",
          "Business", "Education", "Culture"]

# ---------------------------------------------------------------------------
# Step 5: flat vector illustrations, drawn in code (no photos).
# ---------------------------------------------------------------------------
SKY = (178, 208, 224)
SEA = (24, 68, 110)
SAND = (232, 214, 176)


def draw_scene(kind, x, y, w, h):
    # Step 5a: one small flat scene per story kind.
    if kind == "tanker":
        rect(x, y, w, h, SKY)
        fill_circle(x + w - 18, y + 14, 11, (240, 200, 90))
        rect(x, y + h * 0.62, w, h * 0.38, SEA)
        rect(x + 8, y + h * 0.34, w - 40, h * 0.26, (40, 40, 44))
        rect(x + 8, y + h * 0.34, w - 40, 4, RED)
        rect(x + w - 34, y + h * 0.20, 6, h * 0.16, (90, 90, 96))
        fill_circle(x + w - 31, y + h * 0.18, 7, (200, 90, 60))
        fill_circle(x + w - 24, y + h * 0.10, 9, (220, 120, 70))
        rect(x + 14, y + h * 0.22, 10, h * 0.12, (120, 120, 126))
        hline(x, x + w, y + h * 0.72, WHITE, 2)
        hline(x + 10, x + w - 10, y + h * 0.84, WHITE, 2)
    elif kind == "capitol":
        rect(x, y, w, h, SKY)
        rect(x, y + h * 0.55, w, h * 0.45, (120, 150, 120))
        fill_circle(x + w / 2, y + h * 0.34, w * 0.20, WHITE)
        rect(x + w * 0.30, y + h * 0.34, w * 0.40, h * 0.24, WHITE)
        rect(x + w * 0.16, y + h * 0.56, w * 0.68, h * 0.06, WHITE)
        for i in range(5):
            rect(x + w * (0.20 + i * 0.13), y + h * 0.62, w * 0.05, h * 0.30, WHITE)
        rect(x + w * 0.16, y + h * 0.90, w * 0.68, h * 0.06, WHITE)
        vline(x + w / 2, y + h * 0.06, y + h * 0.16, RED, 3)
        fill_poly([(x + w / 2, y + h * 0.06), (x + w / 2 + 12, y + h * 0.10),
                   (x + w / 2, y + h * 0.14)], RED)
    elif kind == "globe":
        rect(x, y, w, h, (200, 222, 228))
        fill_circle(x + w * 0.42, y + h * 0.52, h * 0.40, TEAL)
        fill_poly([(x + w * 0.24, y + h * 0.52), (x + w * 0.34, y + h * 0.34),
                   (x + w * 0.46, y + h * 0.48), (x + w * 0.56, y + h * 0.36),
                   (x + w * 0.62, y + h * 0.52), (x + w * 0.50, y + h * 0.72),
                   (x + w * 0.36, y + h * 0.70)], (70, 160, 110))
        hline(x + w * 0.16, x + w * 0.68, y + h * 0.52, (255, 255, 255), 2)
        rect(x + w * 0.76, y + h * 0.16, 10, h * 0.68, (220, 220, 220))
        rect(x + w * 0.76, y + h * 0.16, 10, h * 0.34, RED)
        fill_circle(x + w * 0.76 + 5, y + h * 0.16, 8, RED)
    elif kind == "kyiv":
        rect(x, y, w, h, (150, 160, 175))
        rect(x + 6, y + h * 0.42, w * 0.30, h * 0.58, (70, 72, 80))
        rect(x + w * 0.40, y + h * 0.30, w * 0.34, h * 0.70, (52, 54, 62))
        rect(x + w * 0.78, y + h * 0.50, w * 0.18, h * 0.50, (88, 90, 98))
        fill_circle(x + w * 0.57, y + h * 0.26, 10, (230, 120, 50))
        fill_circle(x + w * 0.64, y + h * 0.16, 13, (200, 100, 60))
        fill_circle(x + w * 0.50, y + h * 0.10, 8, (160, 160, 160))
        for i in range(3):
            rect(x + w * (0.44 + i * 0.09), y + h * 0.40, 6, 8, (240, 210, 90))
    elif kind == "chip":
        rect(x, y, w, h, (24, 28, 40))
        rect(x + w * 0.34, y + h * 0.26, w * 0.32, h * 0.48, (60, 90, 120))
        rect(x + w * 0.40, y + h * 0.34, w * 0.20, h * 0.32, (24, 28, 40))
        for i in range(4):
            hline(x + w * 0.10, x + w * 0.34, y + h * (0.32 + i * 0.12), (120, 160, 200), 2)
            hline(x + w * 0.66, x + w * 0.90, y + h * (0.32 + i * 0.12), (120, 160, 200), 2)
    elif kind == "israel":
        rect(x, y, w, h, SKY)
        rect(x, y + h * 0.60, w, h * 0.40, (150, 170, 150))
        rect(x + w * 0.22, y + h * 0.34, w * 0.56, h * 0.30, (235, 235, 228))
        fill_poly([(x + w * 0.22, y + h * 0.34), (x + w * 0.50, y + h * 0.14),
                   (x + w * 0.78, y + h * 0.34)], (200, 60, 60))
        for i in range(4):
            rect(x + w * (0.28 + i * 0.12), y + h * 0.42, w * 0.05, h * 0.20, NAVY)
        rect(x + w * 0.44, y + h * 0.68, w * 0.12, h * 0.20, BLUE)
    elif kind == "nepal":
        rect(x, y, w, h, SKY)
        fill_poly([(x, y + h), (x + w * 0.22, y + h * 0.18),
                   (x + w * 0.44, y + h)], (90, 110, 140))
        fill_poly([(x + w * 0.34, y + h), (x + w * 0.60, y + h * 0.08),
                   (x + w * 0.86, y + h)], (60, 80, 115))
        fill_poly([(x + w * 0.52, y + h * 0.22), (x + w * 0.60, y + h * 0.08),
                   (x + w * 0.68, y + h * 0.22)], WHITE)
        rect(x, y + h * 0.82, w, h * 0.18, (70, 130, 170))
        for i in range(5):
            vline(x + w * (0.12 + i * 0.20), y + h * 0.30, y + h * 0.55, (180, 200, 220), 2)
    elif kind == "boat":
        rect(x, y, w, h, SKY)
        rect(x, y + h * 0.58, w, h * 0.42, SEA)
        fill_poly([(x + w * 0.20, y + h * 0.58), (x + w * 0.80, y + h * 0.58),
                   (x + w * 0.70, y + h * 0.74), (x + w * 0.30, y + h * 0.74)],
                  (120, 70, 40))
        vline(x + w * 0.50, y + h * 0.30, y + h * 0.58, (60, 50, 45), 3)
        fill_poly([(x + w * 0.50, y + h * 0.30), (x + w * 0.72, y + h * 0.44),
                   (x + w * 0.50, y + h * 0.44)], (200, 60, 50))
        ring(x + w * 0.82, y + h * 0.80, 9, (240, 120, 60), 4)
        hline(x, x + w, y + h * 0.84, WHITE, 2)
    elif kind == "cyber":
        rect(x, y, w, h, (20, 24, 36))
        fill_poly([(x + w * 0.50, y + h * 0.14), (x + w * 0.78, y + h * 0.26),
                   (x + w * 0.78, y + h * 0.56), (x + w * 0.50, y + h * 0.86),
                   (x + w * 0.22, y + h * 0.56), (x + w * 0.22, y + h * 0.26)],
                  (40, 90, 140))
        fill_circle(x + w * 0.50, y + h * 0.48, 9, (240, 200, 90))
        rect(x + w * 0.44, y + h * 0.48, 12, 12, (240, 200, 90))
        for i in range(6):
            fill_circle(x + w * (0.08 + i * 0.05), y + h * 0.14, 2, (120, 200, 160))
    elif kind == "music":
        rect(x, y, w, h, (26, 20, 44))
        for i, hh in enumerate([0.30, 0.55, 0.42, 0.70, 0.50, 0.34, 0.60]):
            rect(x + w * (0.10 + i * 0.12), y + h * (0.85 - hh), w * 0.06, h * hh,
                 (220, 60, 120) if i % 2 == 0 else (240, 200, 90))
        fill_circle(x + w * 0.82, y + h * 0.30, 7, WHITE)
        vline(x + w * 0.82 + 6, y + h * 0.10, y + h * 0.30, WHITE, 3)
    elif kind == "football":
        rect(x, y, w, h, (40, 130, 70))
        hline(x, x + w, y + h * 0.50, WHITE, 2)
        ring(x + w * 0.50, y + h * 0.50, 14, WHITE, 2)
        rect(x + w * 0.06, y + h * 0.18, w * 0.10, h * 0.64, WHITE)
        rect(x + w * 0.84, y + h * 0.18, w * 0.10, h * 0.64, WHITE)
        fill_circle(x + w * 0.62, y + h * 0.66, 9, WHITE)
        fill_circle(x + w * 0.62, y + h * 0.66, 9, (30, 30, 30))
        fill_circle(x + w * 0.62, y + h * 0.66, 4, WHITE)
    elif kind == "chess":
        rect(x, y, w, h, (210, 190, 160))
        sq = w / 8.0
        for r in range(4):
            for c in range(4):
                if (r + c) % 2 == 0:
                    rect(x + c * sq * 2, y + r * (h / 4.0), sq, h / 4.0, (40, 40, 44))
        fill_circle(x + w * 0.62, y + h * 0.38, 11, (20, 20, 24))
        rect(x + w * 0.58, y + h * 0.38, 8, 16, (20, 20, 24))
        fill_circle(x + w * 0.30, y + h * 0.68, 10, WHITE)
        ring(x + w * 0.30, y + h * 0.68, 10, INK, 2)
    elif kind == "ai":
        rect(x, y, w, h, (22, 26, 52))
        nodes = [(0.20, 0.30), (0.50, 0.20), (0.80, 0.32), (0.32, 0.62),
                 (0.62, 0.58), (0.85, 0.70), (0.45, 0.85)]
        for i in range(len(nodes) - 1):
            x1 = x + w * nodes[i][0]
            y1 = y + h * nodes[i][1]
            x2 = x + w * nodes[i + 1][0]
            y2 = y + h * nodes[i + 1][1]
            steps = max(abs(x2 - x1), abs(y2 - y1), 1)
            for s in range(int(steps) + 1):
                t = s / steps
                set_px(int(x1 + (x2 - x1) * t), int(y1 + (y2 - y1) * t), (90, 160, 220))
        for (nx, ny) in nodes:
            fill_circle(x + w * nx, y + h * ny, 6, (140, 200, 255))
            fill_circle(x + w * nx, y + h * ny, 3, WHITE)


# Step 5b: dotted world map, hand-drawn as rows of land cells.
MAP_ROWS = [
    "                                              ",
    "  ########  ##       ###   ##############      ",
    " ##########       #####  ################ #    ",
    "  #########        ####   #######  ####  ##    ",
    "   #######          ###    #####   ###          ",
    "    ######  #      #######  ###   ##            ",
    "     ####  ###     ########  ##   #             ",
    "      ##  #####     #######      # ##           ",
    "         ######      ######     ##              ",
    "          #####       ####       #              ",
    "          ####        ###       ####            ",
    "           ###         #        ######          ",
    "            #                     ####          ",
    "                                              ",
]
# Pin positions (map column, map row) for stories 1-13.
PINS = {1: (31, 4), 2: (6, 3), 3: (3, 8), 4: (27, 2), 5: (8, 4), 6: (29, 4),
        7: (36, 5), 8: (22, 6), 9: (7, 2), 10: (25, 1), 11: (22, 2),
        12: (24, 3), 13: (3, 4)}


# ---------------------------------------------------------------------------
# Step 6: PNG encoding (pure stdlib zlib) and the page layout.
# ---------------------------------------------------------------------------
def encode_png(rgb, w, h):
    # Step 6a: build a PNG with filter-0 scanlines; deterministic bytes.
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]
    comp = zlib.compress(bytes(raw), 6)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", comp) + chunk(b"IEND", b""))


def load_fonts():
    # Step 6b: fonts live in assets/ beside this file.
    here = os.path.dirname(os.path.abspath(__file__))
    reg = Font(os.path.join(here, "assets", "news-sans-regular.ttf"))
    bold = Font(os.path.join(here, "assets", "news-sans-bold.ttf"))
    return reg, bold


REGION_COLORS = [(178, 34, 28), (36, 84, 138), (18, 110, 105), (176, 128, 28),
                 (90, 60, 140), (46, 110, 58), (200, 90, 40), (110, 60, 90),
                 (60, 120, 160), (150, 40, 80)]

STATUS_BG = {"OFFICIAL": (46, 110, 58), "REPORTED": NAVY,
             "CONFIRMED": BLUE, "CLAIM": (176, 128, 28)}


def region_counts():
    # Step 6c: count stories per region across headlines, cards, briefs.
    counts = {r: 0 for r in REGIONS}
    for s in HEADLINES + CARDS:
        counts[s["region"]] += 1
    for b in BRIEFS:
        counts[b[4]] += 1
    return counts


def field_count():
    fields = set()
    for s in HEADLINES + CARDS:
        fields.add(s["field"])
    for b in BRIEFS:
        fields.add(b[5])
    return len(fields)


def badge(x, y, num, size=17):
    # Step 6d: numbered circle badge.
    r = size // 2
    fill_circle(x + r, y + r, r, RED)
    t = str(num)
    tw = text_width(BOLD, t, 11)
    draw_text(x + r - tw / 2, y + r - 6, t, BOLD, 11, WHITE)


def tag_line(x, y, region, field, status, font_size=10):
    # Step 6e: "REGION | FIELD" in red + status pill on the right.
    draw_text(x, y, region.upper() + " | " + field.upper(), BOLD, font_size, RED)
    return y


def draw_headline(s, x, y, w):
    # Step 6f: one headline column.
    badge(x, y, s["n"])
    tag_line(x + 24, y + 3, s["region"], s["field"], s["status"], 10)
    pw = pill(x + w - 74, y, s["status"], BOLD, 9, WHITE, STATUS_BG[s["status"]])
    y += 24
    draw_scene(s["kind"], x, y, w, 64)
    pill(x + 6, y + 64 - 20, s["chip"], BOLD, 10, WHITE, (18, 18, 20))
    y += 70
    ty = y
    lines = wrap_text(s["title"], BOLD, 16, w)
    for ln in lines[:2]:
        draw_text(x, ty, ln, BOLD, 16, INK)
        ty += 20
    y = ty + 2
    y = draw_para(x, y, s["body"], REG, 11, INK, w, 13)
    y += 2
    why = "WHY IT MATTERS: " + s["why"]
    lines = wrap_text(why, REG, 10, w)
    for ln in lines[:2]:
        draw_text(x, y, ln, REG, 10, RED)
        y += 12
    y += 2
    draw_text(x, y, "Source: " + s["src"], REG, 9, GREY)
    return y


def draw_card(s, x, y, w, row_h):
    # Step 6g: one numbered card: illustration strip, tag, title, body.
    draw_scene(s["kind"], x, y, w, 26)
    badge(x + 3, y + 5, s["n"], 15)
    pill(x + 24, y + 5, s["chip"], BOLD, 9, WHITE, (18, 18, 20))
    y += 30
    tag_line(x, y, s["region"], s["field"], s["status"], 9)
    y += 13
    lines = wrap_text(s["title"], BOLD, 11, w)
    for ln in lines[:2]:
        draw_text(x, y, ln, BOLD, 11, INK)
        y += 14
    lines = wrap_text(s["body"], REG, 10, w)
    for ln in lines[:3]:
        draw_text(x, y, ln, REG, 10, INK)
        y += 13
    draw_text(x, y + 1, "Source: " + s["src"], REG, 9, GREY)
    return y


def draw_map(x, y, w):
    # Step 6h: dotted world map with numbered pins 1-13.
    draw_text(x, y, "WHERE IT HAPPENED", BOLD, 12, INK)
    y += 16
    cell = 6
    cols = max(len(r) for r in MAP_ROWS)
    rows = len(MAP_ROWS)
    mx = x + (w - cols * cell) // 2
    for r, row in enumerate(MAP_ROWS):
        for c, ch in enumerate(row):
            if ch == "#":
                fill_circle(mx + c * cell + 3, y + r * cell + 3, 2, (90, 110, 130))
    for num, (c, r) in sorted(PINS.items()):
        px = mx + c * cell + 3
        py = y + r * cell + 3
        fill_circle(px, py, 8, RED)
        ring(px, py, 8, WHITE, 1)
        t = str(num)
        tw = text_width(BOLD, t, 9)
        draw_text(px - tw / 2, py - 5, t, BOLD, 9, WHITE)
    y += rows * cell + 8
    draw_text(x, y, "Pins 1-3: headlines. 4-13: cards.", REG, 9, GREY)
    y += 13
    draw_text(x, y, "HOW SURE: OFFICIAL = official record;", REG, 9, GREY)
    y += 13
    draw_text(x, y, "REPORTED = wire reports; CLAIM = one source.", REG, 9, GREY)
    return y


def draw_briefs(x, y, w):
    # Step 6i: ALSO briefs in three columns, numbered 14-39.
    draw_text(x, y, "ALSO ON 3 DECEMBER", BOLD, 12, INK)
    draw_text_right(x + w, y + 1, "every item sourced", REG, 9, GREY)
    y += 17
    col_w = (w - 16) // 3
    per_col = 9
    bottom = y
    for ci in range(3):
        cx = x + ci * (col_w + 8)
        cy = y
        for b in BRIEFS[ci * per_col:(ci + 1) * per_col]:
            n, place, title, src, region, field = b
            head = str(n) + ". " + place + ": "
            full = title + " (" + src + ")"
            lines = wrap_text(head + full, REG, 9, col_w)
            # First line carries the bold number+place prefix.
            first = lines[0]
            pre = str(n) + ". " + place + ": "
            draw_text(cx, cy, pre, BOLD, 9, RED)
            rest = first[len(pre):]
            draw_text(cx + text_width(BOLD, pre, 9), cy, rest, REG, 9, INK)
            cy += 11
            for ln in lines[1:2]:
                draw_text(cx, cy, ln, REG, 9, INK)
                cy += 11
            cy += 1
        bottom = max(bottom, cy)
    return bottom + 4


def build_page():
    # Step 7: assemble the whole front page, top to bottom.
    global REG, BOLD
    REG, BOLD = load_fonts()
    total = len(HEADLINES) + len(CARDS) + len(BRIEFS)
    counts = region_counts()
    nfields = field_count()

    # Top black bar.
    rect(0, 0, W, 30, NAVY)
    draw_text(24, 8, "THE WORLD IN ONE DAY", BOLD, 14, WHITE)
    right = "%d DATED STORIES | %d REGIONS | %d FIELDS | ALL FROM THU 3 DEC 2026" % (
        total, len(REGIONS), nfields)
    draw_text_right(W - 24, 8, right, BOLD, 12, (220, 210, 190))

    # Big date title.
    y = 38
    draw_text(24, y, DATE_STR, BOLD, 40, INK)
    draw_text_right(W - 24, y + 14, "ONE DAY. ONE PICTURE.", BOLD, 12, RED)
    y += 52
    hline(24, W - 24, y, RED, 3)
    y += 8
    # Red summary line.
    summary = ("Tanker blast in Hormuz  |  Epstein files bill passes  |  "
               "Strongest El Nino on record")
    draw_text(24, y, summary, BOLD, 13, RED)
    y += 24

    # Big-number stats band.
    rect(24, y, W - 48, 46, LIGHT)
    sw = (W - 48) // len(STATS)
    for i, (num, label) in enumerate(STATS):
        cx = 24 + i * sw
        if i:
            vline(cx, y + 8, y + 38, (200, 192, 176), 1)
        draw_text(cx + 12, y + 5, num, BOLD, 24, RED)
        lab_lines = wrap_text(label, REG, 9, sw - 24)
        ly = y + 30
        for ln in lab_lines[:2]:
            draw_text(cx + 12, ly, ln, REG, 9, INK)
            ly += 11
    y += 54

    # Region count bar.
    short = {"Middle East": "M. East", "North America": "N. America",
             "Global": "Global", "Europe": "Europe", "South Asia": "S. Asia",
             "Africa": "Africa", "Oceania": "Oceania", "East Asia": "E. Asia",
             "South America": "S. America", "Southeast Asia": "SE Asia"}
    bx = 24
    bw_total = W - 48
    for i, r in enumerate(REGIONS):
        seg = int(bw_total * counts[r] / total)
        rect(bx, y, seg, 22, REGION_COLORS[i])
        lab = short[r] + " " + str(counts[r])
        if text_width(BOLD, lab, 9) <= seg - 6:
            draw_text(bx + 4, y + 7, lab, BOLD, 9, WHITE)
        else:
            draw_text(bx + 3, y + 7, str(counts[r]), BOLD, 9, WHITE)
        bx += seg
    y += 26

    # UTC timeline.
    draw_text(24, y, "THE DAY IN TIME", BOLD, 11, INK)
    tx = 150
    step = (W - 24 - 150) // len(TIMELINE)
    for i, (t, phrase) in enumerate(TIMELINE):
        draw_text(tx + i * step, y, t, BOLD, 10, RED)
        draw_text(tx + i * step, y + 12, phrase, REG, 9, INK)
    y += 30

    # Headlines: three columns.
    col_w = (W - 48 - 24) // 3
    hy = y
    for i, s in enumerate(HEADLINES):
        draw_headline(s, 24 + i * (col_w + 12), hy, col_w)
    y = hy + 212

    # Cards: two rows of five.
    cw = (W - 48 - 40) // 5
    for row in range(2):
        for col in range(5):
            s = CARDS[row * 5 + col]
            draw_card(s, 24 + col * (cw + 10), y, cw, 108)
        y += 106

    # Bottom: map left, briefs right.
    my = draw_map(24, y + 4, 300)
    by = draw_briefs(340, y + 4, W - 24 - 340)
    y = max(my, by) + 6

    # DATE CHECK footer box.
    rect(24, y, W - 48, 64, (255, 240, 235))
    rect(24, y, W - 48, 2, RED)
    rect(24, y + 62, W - 48, 2, RED)
    rect(24, y, 2, 64, RED)
    rect(24 + W - 50, y, 2, 64, RED)
    draw_text(32, y + 5, "DATE CHECK - ONLY 3 DECEMBER NEWS", BOLD, 11, RED)
    ly = y + 20
    draw_text(32, ly, "LEFT OUT (not 3 Dec):", BOLD, 9, INK)
    ly += 11
    for d, item in EXCLUDED:
        draw_text(32, ly, d + ": " + item, REG, 9, INK)
        ly += 11
    ry = y + 20
    draw_text(520, ry, "NOT YET HAPPENED:", BOLD, 9, INK)
    ry += 11
    for item in NOT_YET:
        draw_text(520, ry, "- " + item, REG, 9, INK)
        ry += 11
    y += 70

    # Footer sources line.
    draw_text(24, y, "Sources: Reuters, AP, WMO, Copernicus, USGS, Spotify, "
                     "Premier League, NYT, CNBC, Google, Just Security.",
              REG, 9, GREY)
    y += 14
    draw_text(24, y, "Drawn in code - not a photograph. All 39 stories "
                     "happened, or were first reported, on 3 December 2026.",
              REG, 9, GREY)
    return y


def main():
    # Step 8: build the page, encode it, and write the PNG to the
    # output directory (MAKEFUN_OUTPUT_DIR, else /output/entry.png).
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "entry.png")
    build_page()
    png = encode_png(bytes(canvas), W, H)
    with open(out_path, "wb") as f:
        f.write(png)
    os.chmod(out_path, 0o644)
    import hashlib
    print("wrote %s (%d bytes, sha256 %s)" % (
        out_path, len(png), hashlib.sha256(png).hexdigest()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
