"""Mitti ki Awaaz - procedural 2D/2.5D animation renderer.

Renders each scene of the storyboard to an MP4 segment (1080x1920, 30 fps)
using skia. Run via build.sh; see README.md.
"""
import json
import math
import os
import subprocess
import sys

import numpy as np
import skia

W, H = 1080, 1920
FPS = 30
XF = 0.35  # crossfade length (seconds), each scene but the last renders this much extra

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = "/usr/share/fonts/opentype/inter"
TF_BLACK = skia.Typeface.MakeFromFile(os.path.join(FONT_DIR, "InterDisplay-Black.otf"))
TF_BOLD = skia.Typeface.MakeFromFile(os.path.join(FONT_DIR, "InterDisplay-Bold.otf"))

CONFIG = json.load(open(os.path.join(HERE, "config.json")))
LOGO_IMG = None
if CONFIG.get("logo_path") and os.path.exists(os.path.join(HERE, CONFIG["logo_path"])):
    LOGO_IMG = skia.Image.open(os.path.join(HERE, CONFIG["logo_path"]))


# ----------------------------------------------------------------- helpers
def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def lerp(a, b, t):
    return a + (b - a) * t


def seg(p, a, b):
    """Map p from [a,b] to [0,1], clamped."""
    return clamp((p - a) / (b - a)) if b > a else float(p >= b)


def smooth(t):
    t = clamp(t)
    return t * t * (3 - 2 * t)


def ease_out_back(t, s=1.70158):
    t = clamp(t) - 1
    return t * t * ((s + 1) * t + s) + 1


def ease_out(t):
    t = clamp(t)
    return 1 - (1 - t) ** 3


def lc(c1, c2, t):
    """Lerp RGB(A) tuples."""
    return tuple(lerp(a, b, t) for a, b in zip(c1, c2))


def col(c, a=None):
    if a is None:
        a = c[3] if len(c) > 3 else 255
    return skia.Color(int(clamp(c[0], 0, 255)), int(clamp(c[1], 0, 255)),
                      int(clamp(c[2], 0, 255)), int(clamp(a, 0, 255)))


def fill(c, a=None, blur=0, shader=None):
    p = skia.Paint(AntiAlias=True, Color=col(c, a))
    if blur:
        p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, blur))
    if shader is not None:
        p.setShader(shader)
    return p


def stroke(c, w, a=None, blur=0, cap=True):
    p = skia.Paint(AntiAlias=True, Color=col(c, a), Style=skia.Paint.kStroke_Style,
                   StrokeWidth=w, StrokeJoin=skia.Paint.kRound_Join)
    if cap:
        p.setStrokeCap(skia.Paint.kRound_Cap)
    if blur:
        p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, blur))
    return p


def lin(x0, y0, x1, y1, cols, pos=None):
    return skia.GradientShader.MakeLinear([skia.Point(x0, y0), skia.Point(x1, y1)],
                                          [col(c) for c in cols], pos)


def rad(x, y, r, cols, pos=None):
    return skia.GradientShader.MakeRadial(skia.Point(x, y), r, [col(c) for c in cols], pos)


def oval(cx, cy, rx, ry):
    return skia.Rect.MakeLTRB(cx - rx, cy - ry, cx + rx, cy + ry)


def poly_path(pts, close=False, smooth_=True):
    p = skia.Path()
    if not len(pts):
        return p
    p.moveTo(*pts[0])
    if smooth_ and len(pts) > 2:
        for i in range(1, len(pts) - 1):
            mx = (pts[i][0] + pts[i + 1][0]) / 2
            my = (pts[i][1] + pts[i + 1][1]) / 2
            p.quadTo(pts[i][0], pts[i][1], mx, my)
        p.lineTo(*pts[-1])
    else:
        for q in pts[1:]:
            p.lineTo(*q)
    if close:
        p.close()
    return p


def partial_polyline(pts, frac):
    """Return the first `frac` (0..1) of a polyline by length."""
    if frac <= 0:
        return []
    if frac >= 1:
        return list(pts)
    d = [0.0]
    for a, b in zip(pts, pts[1:]):
        d.append(d[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    target = d[-1] * frac
    out = [pts[0]]
    for i in range(1, len(pts)):
        if d[i] <= target:
            out.append(pts[i])
        else:
            t = (target - d[i - 1]) / max(1e-6, d[i] - d[i - 1])
            a, b = pts[i - 1], pts[i]
            out.append((lerp(a[0], b[0], t), lerp(a[1], b[1], t)))
            break
    return out


def draw_text(canvas, text, x, y, size, color=(255, 255, 255), outline=(60, 30, 10),
              outline_w=0.0, tf=None, align="center", alpha=255, shadow=True, spacing=0.0):
    font = skia.Font(tf or TF_BLACK, size)
    width = font.measureText(text) + spacing * (len(text) - 1)
    if align == "center":
        x0 = x - width / 2
    elif align == "right":
        x0 = x - width
    else:
        x0 = x

    def put(paint, dx=0, dy=0):
        if spacing == 0:
            canvas.drawString(text, x0 + dx, y + dy, font, paint)
        else:
            cx = x0
            for ch in text:
                canvas.drawString(ch, cx + dx, y + dy, font, paint)
                cx += font.measureText(ch) + spacing

    if shadow:
        put(fill((0, 0, 0), alpha * 0.45, blur=size * 0.08), 0, size * 0.06)
    if outline_w:
        put(stroke(outline, outline_w, alpha, cap=False))
    put(fill(color, alpha))
    return width


def pop_text(canvas, text, x, y, size, p_in, color=(255, 255, 255), outline=(70, 35, 12),
             band=None):
    """Bold screen text with a pop-in (p_in: 0..1 local appear progress)."""
    if p_in <= 0:
        return
    s = ease_out_back(seg(p_in, 0, 1), 2.2)
    a = 255 * smooth(seg(p_in, 0, 0.4))
    canvas.save()
    canvas.translate(x, y)
    canvas.scale(s, s)
    if band:
        font = skia.Font(TF_BLACK, size)
        w = font.measureText(text) + size * 0.9
        canvas.save()
        canvas.rotate(-2.5)
        r = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(-w / 2, -size * 1.02, w, size * 1.38), 18, 18)
        canvas.drawRRect(r, fill((0, 0, 0), a * 0.35, blur=14))
        canvas.drawRRect(r, fill(band, a))
        canvas.restore()
    draw_text(canvas, text, 0, 0, size, color=color, outline=outline,
              outline_w=size * 0.12, alpha=a)
    canvas.restore()


# ------------------------------------------------------------- the character
RNG = np.random.default_rng(7)


def _body_points(n=140):
    pts = []
    for i in range(n):
        th = 2 * math.pi * i / n
        r = 1 + 0.025 * math.sin(5 * th + 0.6) + 0.018 * math.sin(9 * th + 1.3)
        x = 100 * math.cos(th) * r * (1 + 0.07 * math.sin(th))
        y = 94 * math.sin(th) * r
        if y < 0:  # slightly flatter top
            y *= 0.97
        pts.append((x, y))
    return pts


BODY_PTS = _body_points()


def body_path():
    return poly_path(BODY_PTS, close=True, smooth_=False)


BODY_PATH = body_path()


def _inside(x, y, m=0.86):
    return (x / 100) ** 2 + (y / 94) ** 2 < m * m


def _gen_speckles(n=110):
    out = []
    while len(out) < n:
        x, y = RNG.uniform(-100, 100), RNG.uniform(-94, 94)
        if _inside(x, y, 0.93) and not (abs(abs(x) - 36) < 32 and -52 < y < 18):
            out.append((x, y, RNG.uniform(1.2, 3.6), RNG.choice([-1, 1]) * RNG.uniform(0.3, 1)))
    return out


def _gen_pebbles(n=9):
    out = []
    while len(out) < n:
        x, y = RNG.uniform(-95, 95), RNG.uniform(-90, 90)
        if _inside(x, y, 0.9) and not (abs(abs(x) - 36) < 36 and -56 < y < 22) and not (abs(x) < 30 and 20 < y < 60):
            out.append((x, y, RNG.uniform(3.5, 7), RNG.uniform(0, 180), RNG.uniform(0.75, 1.0)))
    return out


def _gen_cracks(n=9):
    cracks = []
    for i in range(n):
        a = 2 * math.pi * (i + RNG.uniform(-0.3, 0.3)) / n
        x, y = 104 * math.cos(a), 98 * math.sin(a)
        d = math.atan2(-y, -x) + RNG.uniform(-0.5, 0.5)
        pts = [(x, y)]
        L = RNG.uniform(45, 85)
        steps = 6
        for _ in range(steps):
            d += RNG.uniform(-0.6, 0.6)
            x += math.cos(d) * L / steps
            y += math.sin(d) * L / steps
            pts.append((x, y))
        branch = None
        if RNG.random() < 0.7:
            bi = int(RNG.integers(2, 5))
            bx, by = pts[bi]
            bd = d + RNG.choice([-1, 1]) * RNG.uniform(0.6, 1.1)
            branch = [(bx, by)]
            for _ in range(3):
                bd += RNG.uniform(-0.5, 0.5)
                bx += math.cos(bd) * 9
                by += math.sin(bd) * 9
                branch.append((bx, by))
        cracks.append((pts, branch))
    return cracks


SPECKLES = _gen_speckles()
PEBBLES = _gen_pebbles()
CRACKS = _gen_cracks()

HEALTHY = dict(base=(98, 60, 36), hi=(150, 100, 62), lo=(48, 28, 16))
DRY = dict(base=(166, 152, 136), hi=(206, 196, 182), lo=(112, 102, 92))
MID = dict(base=(140, 104, 72), hi=(186, 146, 104), lo=(88, 62, 40))


def soil_colors(h):
    """h=1 healthy dark moist soil, h=0.5 dry brown, h=0 pale grey dead soil."""
    if h >= 0.5:
        t = (h - 0.5) / 0.5
        return {k: lc(MID[k], HEALTHY[k], t) for k in HEALTHY}
    t = h / 0.5
    return {k: lc(DRY[k], MID[k], t) for k in HEALTHY}


DEFAULT_STATE = dict(health=1.0, crack=0.0, eye_open=1.0, mood=0.0, brow=0.0, arms=0.0,
                     arm_wave=0.0, breathe=0.0, sprout=0.0, look=(0.0, 0.0), squash=0.0,
                     sitting=0.0, goo=0.0, glow=0.0, mouth_open=0.0, rim=(255, 220, 160),
                     rim_a=150, sparkle_eyes=1.0, tear=0.0, t=0.0, light_dir=-1)


def draw_character(canvas, cx, cy, scale, **kw):
    st = dict(DEFAULT_STATE)
    st.update(kw)
    c = soil_colors(st["health"])
    canvas.save()
    canvas.translate(cx, cy)
    canvas.scale(scale, scale)

    sit = st["sitting"]
    sq = st["squash"]
    br = st["breathe"]
    body_dy = 18 * sit
    sx = 1 + 0.10 * sq + 0.03 * br
    sy = 1 - 0.10 * sq + 0.07 * br

    # glow behind
    if st["glow"] > 0:
        g = st["glow"]
        canvas.drawCircle(0, 0, 260, fill((0, 0, 0), shader=rad(0, 0, 260, [
            (255, 220, 120, 200 * g), (255, 200, 90, 90 * g), (255, 190, 80, 0)], [0, 0.45, 1])))

    # ground shadow
    canvas.drawOval(oval(0, 132, 118 - 10 * sit, 20), fill((0, 0, 0), 85, blur=9))

    # roots under feet
    root_c = lc((150, 120, 90), (226, 205, 170), st["health"])
    for side in (-1, 1):
        fx = side * (44 + 4 * sit)
        fy = 128
        for k, (ang, ln) in enumerate([(-0.5, 26), (0.1, 34), (0.6, 24)]):
            a = math.pi / 2 + side * ang + 0.05 * math.sin(st["t"] * 2 + k)
            pts = [(fx + side * (k - 1) * 8, fy)]
            for j in range(1, 5):
                pts.append((pts[0][0] + math.cos(a) * ln * j / 4 + side * math.sin(j * 1.7 + k) * 3,
                            fy + math.sin(a) * ln * j / 4))
            canvas.drawPath(poly_path(pts), stroke(root_c, 3.2 - j * 0.2))

    # legs + feet
    leg_c = lc(c["base"], c["lo"], 0.35)
    for side in (-1, 1):
        if sit < 0.5:
            canvas.drawLine(side * 38, 70, side * 41, 116, stroke(leg_c, 26))
            canvas.drawOval(oval(side * 46, 122, 22, 11), fill(c["lo"]))
            canvas.drawOval(oval(side * 44, 119, 19, 8), fill(leg_c))
        else:
            canvas.drawOval(oval(side * 52, 118, 28, 16), fill(c["lo"]))
            canvas.drawOval(oval(side * 50, 114, 25, 13), fill(leg_c))

    canvas.save()
    canvas.translate(0, body_dy)

    # arms (behind body)
    arm_c = lc(c["base"], c["lo"], 0.2)
    for side in (-1, 1):
        a = math.radians(22 - 8 * sit + st["arms"] * 100 + (st["arm_wave"] * 12 * math.sin(st["t"] * 7 + side)))
        sxp, syp = side * 82 * sx, 18
        ex = sxp + side * math.sin(a) * 58
        ey = syp + math.cos(a) * 58
        mx = (sxp + ex) / 2 + side * 6
        my = (syp + ey) / 2 + 4
        p = skia.Path()
        p.moveTo(sxp, syp)
        p.quadTo(mx, my, ex, ey)
        canvas.drawPath(p, stroke(arm_c, 22))
        canvas.drawCircle(ex, ey, 13.5, fill(c["base"]))
        canvas.drawCircle(ex - side * 3, ey - 3, 8, fill(c["hi"], 120))

    canvas.save()
    canvas.scale(sx, sy)
    canvas.translate(0, -94 * (sy - 1))  # keep the bottom planted
    bp = BODY_PATH
    lx = st["light_dir"] * 35
    canvas.drawPath(bp, fill(c["base"], shader=rad(lx, -40, 175, [c["hi"], c["base"], c["lo"]], [0, 0.5, 1])))

    canvas.save()
    canvas.clipPath(bp, skia.ClipOp.kIntersect, True)
    # texture: speckles + pebbles
    for (x, y, r, k) in SPECKLES:
        cc = lc(c["base"], c["lo"] if k < 0 else c["hi"], abs(k) * 0.9)
        canvas.drawCircle(x, y, r, fill(cc, 200))
    for (x, y, r, ang, sh) in PEBBLES:
        canvas.save()
        canvas.translate(x, y)
        canvas.rotate(ang)
        canvas.drawOval(oval(0, 1.2, r * 1.3, r), fill((0, 0, 0), 70))
        pc = lc((150, 140, 128), (190, 182, 170), sh)
        canvas.drawOval(oval(0, 0, r * 1.3, r), fill(pc, shader=rad(-r * 0.4, -r * 0.4, r * 1.6, [(235, 230, 220), pc, lc(pc, (90, 85, 80), 0.5)])))
        canvas.restore()
    # moisture sheen when healthy
    if st["health"] > 0.6:
        a = (st["health"] - 0.6) / 0.4
        canvas.drawOval(oval(lx * 1.2, -62, 46, 16), fill((255, 245, 225), 70 * a, blur=8))
    # cracks
    if st["crack"] > 0:
        for i, (pts, branch) in enumerate(CRACKS):
            f = clamp(st["crack"] * 1.35 - i * 0.04)
            pp = partial_polyline(pts, f)
            if len(pp) > 1:
                path = poly_path(pp, smooth_=False)
                canvas.drawPath(path, stroke(lc(c["lo"], (30, 20, 12), 0.5), 4.2, cap=True))
                path.offset(1.5, 1.8)
                canvas.drawPath(path, stroke(c["hi"], 1.6, 150))
            if branch and f > 0.6:
                bp2 = partial_polyline(branch, (f - 0.6) / 0.4)
                if len(bp2) > 1:
                    canvas.drawPath(poly_path(bp2, smooth_=False), stroke(lc(c["lo"], (30, 20, 12), 0.5), 2.8))
    # toxic goo
    if st["goo"] > 0:
        g = st["goo"]
        goo = (120, 230, 60)
        for (x, y, r, dl) in [(-40, -80, 30, 40), (10, -88, 36, 70), (55, -70, 26, 30), (-75, -45, 18, 26), (80, -30, 14, 20)]:
            canvas.drawCircle(x, y, r * g, fill(goo, 230))
            canvas.drawLine(x, y, x, y + dl * g, stroke(goo, r * 0.6 * g, 230))
            canvas.drawCircle(x, y + dl * g, r * 0.42 * g, fill(goo, 230))
            canvas.drawCircle(x - r * 0.3, y - r * 0.3, r * 0.25 * g, fill((230, 255, 200), 200))
    # rim light crescent
    shifted = skia.Path(bp)
    shifted.offset(-st["light_dir"] * 10, 9)
    rim = skia.Op(bp, shifted, skia.PathOp.kDifference_PathOp)
    if rim is not None:
        canvas.drawPath(rim, fill(st["rim"], st["rim_a"], blur=3))
    canvas.restore()  # clip

    draw_face(canvas, st, c)
    canvas.restore()  # body scale

    # sprouts on head
    if st["sprout"] > 0:
        draw_sprouts(canvas, st["sprout"], st["t"], top=-94 * sy - 94 * (sy - 1) + 4)
    canvas.restore()  # body_dy
    canvas.restore()


def draw_face(canvas, st, c):
    mood = st["mood"]
    happy = max(0.0, mood)
    sad = max(0.0, -mood)
    eo = clamp(st["eye_open"])
    lk = st["look"]
    # cheeks
    if happy > 0:
        for side in (-1, 1):
            canvas.drawOval(oval(side * 62, 22, 18, 11), fill((235, 120, 110), 110 * happy, blur=6))
    for side in (-1, 1):
        ex, ey = side * 36, -14
        rx, ry = 25, 31
        er = oval(ex, ey, rx, ry)
        # socket shadow
        canvas.drawOval(oval(ex, ey + 2, rx + 4, ry + 4), fill(c["lo"], 150, blur=3))
        canvas.save()
        ep = skia.Path()
        ep.addOval(er)
        canvas.clipPath(ep, skia.ClipOp.kIntersect, True)
        canvas.drawOval(er, fill((255, 255, 255), shader=rad(ex, ey + 8, ry * 1.2, [(255, 255, 255), (236, 232, 226), (200, 194, 186)], [0, 0.7, 1])))
        ix, iy = ex + lk[0] * 9, ey + 4 + lk[1] * 9
        canvas.drawCircle(ix, iy, 17.5, fill((0, 0, 0), shader=rad(ix, iy - 4, 19, [(150, 100, 55), (105, 62, 30), (60, 34, 16)], [0, 0.65, 1])))
        canvas.drawCircle(ix, iy, 9.5, fill((18, 10, 6)))
        se = st["sparkle_eyes"]
        canvas.drawCircle(ix - 6, iy - 7, 5.5 * se, fill((255, 255, 255), 240))
        canvas.drawCircle(ix + 5, iy + 5, 2.6 * se, fill((255, 255, 255), 220))
        # eyelid (upper) - droops when sad
        lid_y = ey - ry + (1 - eo) * 2 * ry
        canvas.save()
        lid = skia.Path()
        dx = rx + 4
        # sad: outer corner of the lid droops
        left_y, right_y = (lid_y + 0.6 * 14 * sad, lid_y) if side < 0 else (lid_y, lid_y + 0.6 * 14 * sad)
        lid.moveTo(ex - dx, ey - ry - 10)
        lid.lineTo(ex + dx, ey - ry - 10)
        lid.lineTo(ex + dx, right_y)
        lid.quadTo(ex, (left_y + right_y) / 2 + 5, ex - dx, left_y)
        lid.close()
        canvas.drawPath(lid, fill(lc(c["base"], c["lo"], 0.15)))
        edge = skia.Path()
        edge.moveTo(ex - dx, left_y)
        edge.quadTo(ex, (left_y + right_y) / 2 + 5, ex + dx, right_y)
        canvas.drawPath(edge, stroke((45, 25, 14), 3.2))
        canvas.restore()
        canvas.restore()
        canvas.drawOval(er, stroke((50, 28, 15), 2.5))
        # brows
        b = st["brow"] - sad * 0.8
        inner_x, outer_x = side * 14, side * 54
        inner_y = -58 - max(0, -b) * 9 + max(0, b) * 9 - happy * 3
        outer_y = -55 + max(0, -b) * 5 - max(0, b) * 4 - happy * 4
        bp = skia.Path()
        bp.moveTo(inner_x, inner_y)
        bp.quadTo((inner_x + outer_x) / 2, min(inner_y, outer_y) - 6, outer_x, outer_y)
        canvas.drawPath(bp, stroke((50, 28, 15), 6.5))
        # tear
        if st["tear"] > 0 and side == 1:
            tt = st["tear"]
            canvas.drawOval(oval(ex + 14, ey + ry - 2 + tt * 30, 5, 7), fill((170, 220, 255), 220 * min(1, tt * 3)))
    # mouth
    mw = 30 + 16 * happy
    my = 40
    curve = mood * 22
    if st["mouth_open"] > 0.02:
        mo = st["mouth_open"]
        p = skia.Path()
        p.moveTo(-mw / 2, my)
        p.quadTo(0, my + curve * 0.4, mw / 2, my)
        p.quadTo(0, my + curve * 0.4 + 10 + 34 * mo, -mw / 2, my)
        p.close()
        canvas.drawPath(p, fill((92, 30, 24)))
        canvas.save()
        canvas.clipPath(p, skia.ClipOp.kIntersect, True)
        canvas.drawOval(oval(0, my + curve * 0.4 + 6 + 30 * mo, mw * 0.3, 10 + 8 * mo), fill((230, 110, 110)))
        canvas.drawRect(skia.Rect.MakeLTRB(-mw / 2, my - 10, mw / 2, my + curve * 0.25 + 3), fill((250, 245, 235)))
        canvas.restore()
        canvas.drawPath(p, stroke((50, 22, 14), 3))
    else:
        p = skia.Path()
        p.moveTo(-mw / 2, my - curve * 0.15)
        p.quadTo(0, my + curve, mw / 2, my - curve * 0.15)
        canvas.drawPath(p, stroke((50, 22, 14), 5))


def leaf_path(length, width):
    p = skia.Path()
    p.moveTo(0, 0)
    p.cubicTo(length * 0.3, -width, length * 0.75, -width * 0.8, length, 0)
    p.cubicTo(length * 0.75, width * 0.8, length * 0.3, width, 0, 0)
    p.close()
    return p


def draw_leaf(canvas, x, y, length, width, angle, light=(140, 210, 80), dark=(40, 130, 40), a=255):
    canvas.save()
    canvas.translate(x, y)
    canvas.rotate(angle)
    lp = leaf_path(length, width)
    canvas.drawPath(lp, fill(light, a, shader=lin(0, -width, 0, width, [lc(light, (255, 255, 200), 0.2), light, dark])))
    canvas.drawLine(length * 0.05, 0, length * 0.9, 0, stroke(lc(dark, (20, 70, 20), 0.5), max(1, width * 0.12), a * 0.6))
    canvas.restore()


def draw_sprouts(canvas, amount, t, top):
    specs = [(-20, 44, -18, 0.0), (6, 62, 6, 0.15), (30, 38, 22, 0.3)]
    for (x, h, lean, delay) in specs:
        g = ease_out_back(seg(amount, delay, delay + 0.55), 2.0)
        if g <= 0:
            continue
        sway = math.sin(t * 2.2 + x) * 4
        tipx, tipy = x + lean * 0.5 * g + sway * g, top - h * g
        p = skia.Path()
        p.moveTo(x, top + 6)
        p.quadTo(x + lean * 0.2, top - h * 0.5 * g, tipx, tipy)
        canvas.drawPath(p, stroke((70, 150, 50), 5.5 * min(1, g + 0.2)))
        draw_leaf(canvas, tipx, tipy, 30 * g, 12 * g, -150 + lean + sway)
        draw_leaf(canvas, tipx, tipy, 30 * g, 12 * g, -30 + lean + sway)


# ------------------------------------------------------------- environment
def sky(canvas, top, bottom, y0=0, y1=H, mid=None):
    cols = [top, mid, bottom] if mid else [top, bottom]
    canvas.drawRect(skia.Rect.MakeLTRB(0, y0, W, y1), fill(top, shader=lin(0, y0, 0, y1, cols)))


def sun(canvas, x, y, r, core=(255, 255, 240), glow=(255, 220, 140), ga=200):
    canvas.drawCircle(x, y, r * 7, fill(glow, shader=rad(x, y, r * 7, [(*glow, ga), (*glow, ga * 0.35), (*glow, 0)], [0, 0.3, 1])))
    canvas.drawCircle(x, y, r, fill(core))


def vignette(canvas, strength=0.45):
    canvas.drawRect(skia.Rect.MakeWH(W, H), fill((0, 0, 0), shader=rad(W / 2, H * 0.48, H * 0.72, [(0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 255 * strength)], [0, 0.55, 1])))


def _gen_mud_tiles(rows=11, cols_=9, seed=3):
    rng = np.random.default_rng(seed)
    grid = np.zeros((rows + 1, cols_ + 1, 2))
    for i in range(rows + 1):
        for j in range(cols_ + 1):
            u = j / cols_ + (rng.uniform(-0.35, 0.35) / cols_ if 0 < j < cols_ else 0)
            v = i / rows + (rng.uniform(-0.3, 0.3) / rows if 0 < i < rows else 0)
            grid[i, j] = (u, v)
    return grid


MUD = _gen_mud_tiles()


def cracked_ground(canvas, horizon, base=(196, 156, 108), dark=(150, 108, 70), line=(92, 62, 38), dim=1.0):
    canvas.drawRect(skia.Rect.MakeLTRB(0, horizon, W, H), fill(base, shader=lin(0, horizon, 0, H, [lc(base, (230, 210, 170), 0.3), base, dark])))

    def proj(u, v):
        z = 0.04 + v ** 1.8  # perspective-ish
        y = horizon + (H - horizon) * z
        spread = 0.6 + 2.6 * z
        x = W / 2 + (u - 0.5) * W * spread
        return x, y, z

    rows, cols_ = MUD.shape[0] - 1, MUD.shape[1] - 1
    for i in range(rows + 1):
        for j in range(cols_ + 1):
            u, v = MUD[i, j]
            x, y, z = proj(u, v)
            if j < cols_:
                u2, v2 = MUD[i, j + 1]
                x2, y2, _ = proj(u2, v2)
                mx, my = (x + x2) / 2, (y + y2) / 2 + 2 * z
                p = skia.Path()
                p.moveTo(x, y)
                p.quadTo(mx, my, x2, y2)
                canvas.drawPath(p, stroke(line, 1 + 7 * z, 220 * dim))
            if i < rows:
                u2, v2 = MUD[i + 1, j]
                x2, y2, _ = proj(u2, v2)
                p = skia.Path()
                p.moveTo(x, y)
                p.quadTo((x + x2) / 2 + 4 * z, (y + y2) / 2, x2, y2)
                canvas.drawPath(p, stroke(line, 1 + 7 * z, 220 * dim))


def _gen_stalks(n=26, seed=11):
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        v = rng.uniform(0.02, 1)
        out.append((rng.uniform(-0.1, 1.1), v ** 1.6, rng.uniform(0.7, 1.2), rng.uniform(-1, 1)))
    return sorted(out, key=lambda s: s[1])


STALKS = _gen_stalks()


def dead_stalk(canvas, x, y, s, lean, t, dim=1.0):
    c1 = (150, 110, 60)
    c2 = (120, 84, 44)
    h = 150 * s
    tipx = x + lean * 40 * s + math.sin(t * 1.5 + x) * 3 * s
    p = skia.Path()
    p.moveTo(x, y)
    p.quadTo(x + lean * 10 * s, y - h * 0.6, tipx, y - h)
    canvas.drawPath(p, stroke(c2, 5 * s, 255 * dim))
    # drooping dry leaves
    for k, (fy, side) in enumerate([(0.35, -1), (0.55, 1), (0.75, -1)]):
        lx = lerp(x, tipx, fy)
        ly = y - h * fy
        leaf = skia.Path()
        leaf.moveTo(lx, ly)
        leaf.cubicTo(lx + side * 30 * s, ly - 10 * s, lx + side * 50 * s, ly + 10 * s, lx + side * 46 * s, ly + 45 * s)
        canvas.drawPath(leaf, stroke(lc(c1, (200, 170, 110), 0.3 * k), 4.5 * s, 255 * dim))
    # dead head
    canvas.drawOval(oval(tipx, y - h - 8 * s, 6 * s, 14 * s), fill(c2, 255 * dim))


def dust(canvas, t, n=60, seed=5, color=(255, 230, 190), speed=60, wind=1.0, area=(0, 0, W, H), size=(1.5, 5), alpha=140):
    rng = np.random.default_rng(seed)
    x0, y0, x1, y1 = area
    for i in range(n):
        bx, by = rng.uniform(x0, x1), rng.uniform(y0, y1)
        sp = rng.uniform(0.4, 1.3) * speed
        r = rng.uniform(*size)
        ph = rng.uniform(0, 6.28)
        x = x0 + (bx - x0 + wind * sp * t) % (x1 - x0)
        y = by + math.sin(t * 0.8 + ph) * 20 - (1 - abs(wind)) * sp * t * 0.5
        y = y0 + (y - y0) % (y1 - y0)
        a = alpha * (0.5 + 0.5 * math.sin(t * 1.3 + ph))
        canvas.drawCircle(x, y, r, fill(color, a, blur=r * 0.8))


def logo_badge(canvas, alpha=255):
    """Brand mark bottom-right on every frame."""
    if LOGO_IMG is not None:
        w = 230
        h = w * LOGO_IMG.height() / LOGO_IMG.width()
        p = skia.Paint(AntiAlias=True)
        p.setAlphaf(alpha / 255)
        canvas.drawImageRect(LOGO_IMG, skia.Rect.MakeXYWH(W - w - 30, H - h - 40, w, h), skia.SamplingOptions(skia.FilterMode.kLinear), p)
        return
    x, y = W - 36, H - 52
    font1 = skia.Font(TF_BLACK, 30)
    font2 = skia.Font(TF_BOLD, 16)
    w = max(font1.measureText("TIRUPATI"), font2.measureText("VERMICOMPOST") + 26) + 74
    r = skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(x - w, y - 62, x, y + 10), 36, 36)
    canvas.drawRRect(r, fill((0, 0, 0), alpha * 0.25, blur=8))
    canvas.drawRRect(r, fill((252, 247, 232), alpha * 0.93))
    canvas.drawCircle(x - w + 36, y - 26, 26, fill((46, 125, 50), alpha))
    draw_leaf(canvas, x - w + 24, y - 14, 30, 11, -50, light=(200, 240, 140), dark=(150, 210, 90), a=alpha)
    canvas.drawCircle(x - w + 40, y - 18, 3, fill((140, 90, 50), alpha))
    draw_text(canvas, "TIRUPATI", x - w + 72, y - 22, 30, color=(30, 100, 40), alpha=alpha, align="left", shadow=False)
    draw_text(canvas, "VERMICOMPOST", x - w + 73, y + 0, 16, color=(120, 72, 36), alpha=alpha, align="left", shadow=False, tf=TF_BOLD, spacing=1.2)


# ------------------------------------------------------------- scenes
def scene_1(c, t, d):
    """Extreme close-up, eyes slowly open in the dark."""
    p = t / d
    sky(c, (24, 16, 12), (8, 5, 4))
    c.drawCircle(W * 0.6, H * 0.32, 900, fill((0, 0, 0), shader=rad(W * 0.6, H * 0.32, 900, [(120, 70, 30, 150), (60, 30, 12, 60), (0, 0, 0, 0)], [0, 0.4, 1])))
    eo = smooth(seg(p, 0.12, 0.6))
    blink = 1 - 0.9 * math.exp(-((p - 0.8) / 0.03) ** 2)
    s = lerp(6.6, 7.6, smooth(p))
    draw_character(c, W / 2, H * 0.5 + 16 * s, s, health=0.42, crack=0.45, eye_open=eo * blink,
                   mood=-0.25, brow=-0.3, t=t, rim=(255, 190, 110), rim_a=200, light_dir=1,
                   look=(0, lerp(0.3, 0, eo)))
    dust(c, t, n=40, color=(255, 200, 140), speed=12, wind=0.3, area=(200, 200, 1000, 1400), size=(1.5, 4), alpha=110)
    vignette(c, 0.75)


def scene_2(c, t, d):
    """Alone in a huge dry cracked field, harsh sun, pull back."""
    p = t / d
    z = lerp(1.32, 1.0, ease_out(p))
    c.save()
    c.translate(W / 2, H * 0.62)
    c.scale(z, z)
    c.translate(-W / 2, -H * 0.62)
    horizon = 880
    sky(c, (250, 246, 228), (238, 205, 150), 0, horizon + 5, mid=(246, 232, 196))
    sun(c, 820, 260, 70, glow=(255, 236, 170), ga=230)
    # far hills
    hp = skia.Path()
    hp.moveTo(0, horizon)
    for i in range(13):
        x = i * W / 12
        hp.lineTo(x, horizon - 40 - 30 * math.sin(i * 1.7) - 20 * math.sin(i * 0.6))
    hp.lineTo(W, horizon)
    hp.close()
    c.drawPath(hp, fill((206, 176, 132), 200))
    cracked_ground(c, horizon)
    for (u, v, s, lean) in STALKS:
        y = horizon + (H - horizon) * (0.04 + v)
        x = W / 2 + (u - 0.5) * W * (0.6 + 2.6 * v)
        sc = 0.3 + 1.6 * v
        if abs(x - W / 2) < 150 * sc and 1150 < y < 1560:
            continue
        dead_stalk(c, x, y, sc * s, lean, t)
    draw_character(c, W / 2, 1380, 1.25, health=0.45, crack=0.35, eye_open=0.75, mood=-0.45,
                   brow=-0.4, t=t, rim=(255, 245, 210), rim_a=170, look=(0, 0.2))
    c.restore()
    dust(c, t, n=70, color=(240, 214, 170), speed=110, wind=1.0, area=(0, 700, W, H), size=(2, 7), alpha=120)
    c.drawRect(skia.Rect.MakeWH(W, H), fill((255, 240, 200), 40))  # haze
    vignette(c, 0.35)


def draw_bottle(c, x, y, angle, t, p):
    """CHEM-X villain bottle, origin at its center; returns mouth position (world)."""
    c.save()
    c.translate(x, y)
    c.rotate(angle)
    bw, bh = 400, 560
    # body
    body = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(-bw / 2, -bh / 2 + 60, bw, bh), 80, 80)
    c.drawRRect(body, fill((0, 0, 0), 120, blur=30))
    c.drawRRect(body, fill((60, 50, 80), shader=lin(-bw / 2, 0, bw / 2, 0, [(40, 32, 58), (96, 82, 124), (52, 42, 72)], [0, 0.35, 1])))
    # shoulder + neck
    sh = skia.Path()
    sh.moveTo(-bw / 2 + 30, -bh / 2 + 110)
    sh.quadTo(-bw / 2 + 40, -bh / 2 - 10, -60, -bh / 2 - 30)
    sh.lineTo(60, -bh / 2 - 30)
    sh.quadTo(bw / 2 - 40, -bh / 2 - 10, bw / 2 - 30, -bh / 2 + 110)
    sh.close()
    c.drawPath(sh, fill((70, 60, 95), shader=lin(-bw / 2, 0, bw / 2, 0, [(44, 36, 62), (100, 86, 130), (56, 46, 78)], [0, 0.35, 1])))
    c.drawRect(skia.Rect.MakeLTRB(-60, -bh / 2 - 70, 60, -bh / 2 - 25), fill((80, 70, 105)))
    c.drawRRect(skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(-72, -bh / 2 - 120, 72, -bh / 2 - 66), 12, 12), fill((200, 40, 40), shader=lin(-72, 0, 72, 0, [(150, 20, 20), (235, 70, 60), (140, 20, 20)])))
    # handle
    hp = skia.Path()
    hp.addRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(bw / 2 - 30, -bh / 2 + 70, 90, 200), 45, 45))
    c.drawPath(hp, stroke((56, 46, 76), 26))
    # label
    lr = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(-bw / 2 + 40, 60, bw - 80, 200), 20, 20)
    c.drawRRect(lr, fill((150, 235, 60), shader=lin(0, 60, 0, 260, [(180, 250, 90), (110, 200, 40)])))
    c.drawRRect(lr, stroke((40, 60, 20), 6))
    draw_text(c, "CHEM-X", 0, 160, 76, color=(25, 30, 20), outline=(25, 30, 20), shadow=False)
    # skull mark
    c.drawCircle(0, 212, 20, fill((25, 30, 20)))
    c.drawRect(skia.Rect.MakeLTRB(-12, 222, 12, 240), fill((25, 30, 20)))
    c.drawCircle(-7, 210, 5, fill((150, 235, 60)))
    c.drawCircle(7, 210, 5, fill((150, 235, 60)))
    # angry face
    for side in (-1, 1):
        ex, ey = side * 80, -60
        c.drawOval(oval(ex, ey, 46, 40), fill((255, 240, 200), shader=rad(ex, ey, 50, [(255, 250, 220), (255, 200, 120), (230, 90, 40)], [0, 0.6, 1])))
        c.drawCircle(ex - side * 8, ey + 6, 18, fill((180, 20, 20)))
        c.drawCircle(ex - side * 8, ey + 6, 8, fill((10, 0, 0)))
        lid = skia.Path()
        lid.moveTo(ex - 60, ey - 50)
        lid.lineTo(ex + 60, ey - 50)
        lid.lineTo(ex + side * 60, ey - 50 + 40)
        lid.lineTo(ex - side * 60, ey - 50 + 4)
        lid.close()
        c.save()
        ep = skia.Path()
        ep.addOval(oval(ex, ey, 46, 40))
        c.clipPath(ep, skia.ClipOp.kIntersect, True)
        c.drawPath(lid, fill((60, 50, 80)))
        c.restore()
        c.drawLine(ex - side * 64, ey - 50, ex + side * 50, ey - 10, stroke((20, 10, 25), 18))
    # mean grin
    gp = skia.Path()
    gp.moveTo(-90, 10)
    gp.quadTo(0, 50, 90, 0)
    gp.quadTo(0, 80, -90, 10)
    gp.close()
    c.drawPath(gp, fill((30, 10, 20)))
    for k in range(-3, 4):
        c.drawRect(skia.Rect.MakeXYWH(k * 24 - 9, 18 + abs(k) * -3 + 3, 18, 18), fill((240, 240, 220)))
    m = skia.Matrix.Translate(x, y)
    m.preRotate(angle)
    mp_ = m.mapXY(-50, -bh / 2 - 110)
    mouth = (mp_.x(), mp_.y())
    c.restore()
    return mouth


def scene_3(c, t, d):
    """Chemical bottle villain pours toxic liquid on the soil character."""
    p = t / d
    horizon = 980
    sky(c, (40, 46, 38), (120, 116, 78), 0, horizon + 5, mid=(78, 84, 60))
    c.drawCircle(W * 0.7, 300, 700, fill((0, 0, 0), shader=rad(W * 0.7, 300, 700, [(150, 255, 90, 70), (0, 0, 0, 0)])))
    cracked_ground(c, horizon, base=(150, 130, 98), dark=(96, 82, 60), line=(60, 48, 34), dim=0.9)
    tilt = -62 * smooth(seg(p, 0.1, 0.42)) + 2 * math.sin(t * 3)
    bx, by = 690 + 20 * math.sin(t * 1.4), 760 - 40 * smooth(seg(p, 0.0, 0.3))
    # shadow of bottle
    c.drawOval(oval(bx - 60, 1540, 300, 50), fill((0, 0, 0), 90, blur=30))
    mouth = draw_bottle(c, bx, by, tilt, t, p)
    cx, cy, cs = 330, 1430, 1.45
    head = (cx, cy - 100 * cs)
    pour = seg(p, 0.35, 0.5)
    goo = smooth(seg(p, 0.45, 0.8))
    flinch = smooth(seg(p, 0.42, 0.52))
    draw_character(c, cx, cy, cs, health=lerp(0.42, 0.3, goo), crack=lerp(0.4, 0.6, goo),
                   eye_open=lerp(0.85, 0.12, flinch), mood=lerp(-0.4, -0.9, flinch),
                   brow=-0.6, squash=flinch * (0.9 + 0.1 * math.sin(t * 30)), goo=goo, t=t,
                   rim=(170, 255, 110), rim_a=150, look=(0.6, -0.6))
    if pour > 0:
        mx, my = mouth
        steps = 30
        pts = []
        for i in range(steps + 1):
            u = i / steps * pour
            x = lerp(mx, head[0] + 20, u) + math.sin(u * 9 + t * 12) * 10 * u
            y = lerp(my, head[1], u) - math.sin(u * math.pi) * 120
            pts.append((x, y))
        path = poly_path(pts)
        c.drawPath(path, stroke((140, 255, 70), 54, 90, blur=16))
        c.drawPath(path, stroke((110, 220, 50), 32))
        c.drawPath(path, stroke((210, 255, 160), 9, 200))
        if pour >= 1:
            rng = np.random.default_rng(int(t * 10))
            for i in range(18):
                a = rng.uniform(-math.pi, 0)
                r = rng.uniform(40, 150) * ((t * 3) % 1)
                c.drawCircle(head[0] + math.cos(a) * r, head[1] + 10 + math.sin(a) * r * 0.6, rng.uniform(5, 13), fill((130, 240, 60), 220))
    # drips from bottle
    for k in range(4):
        dy = ((t * 1.1 + k * 0.25) % 1)
        c.drawCircle(mouth[0] + k * 14 - 20, mouth[1] + dy * 400, 9 * (1 - dy * 0.5), fill((130, 240, 60), 220 * (1 - dy)))
    vignette(c, 0.6)


def scene_4(c, t, d):
    """Tired and sad, cracks spread, colour drains."""
    p = t / d
    sky(c, (92, 86, 80), (40, 36, 34))
    c.drawCircle(W / 2, 900, 900, fill((0, 0, 0), shader=rad(W / 2, 900, 900, [(200, 180, 150, 90), (0, 0, 0, 0)])))
    cracked_ground(c, 1250, base=(130, 118, 104), dark=(70, 62, 54), line=(50, 42, 34), dim=0.8)
    drain = smooth(seg(p, 0.05, 0.85))
    sigh = math.sin(clamp(seg(p, 0.35, 0.75)) * math.pi)
    draw_character(c, W / 2, 1300 + 20 * sigh, 2.2, health=lerp(0.32, 0.04, drain),
                   crack=lerp(0.55, 1.0, drain), eye_open=lerp(0.6, 0.4, sigh), mood=-0.85,
                   brow=-0.8, sitting=1.0, breathe=-0.6 * sigh, t=t, rim=(220, 220, 230),
                   rim_a=110, look=(0, 0.6), tear=seg(p, 0.55, 1.0))
    dust(c, t, n=30, color=(220, 210, 200), speed=20, wind=0.4, size=(1.5, 4), alpha=80)
    vignette(c, 0.65)



def _gen_root_tree(seed, x, y, length, depth, angle=90.0, spread=34, thickness=10, t0=0.0, dur=1.0):
    rng = np.random.default_rng(seed)
    segs = []

    def grow(x, y, ang, ln, th, d, tb):
        n = 4
        pts = [(x, y)]
        a = ang
        for _ in range(n):
            a += rng.uniform(-14, 14)
            x += math.cos(math.radians(a)) * ln / n
            y += math.sin(math.radians(a)) * ln / n
            pts.append((x, y))
        te = tb + dur * (0.55 ** (depth - d)) * 0.9
        segs.append((pts, th, tb, te))
        if d > 0:
            for k in range(int(rng.integers(2, 4))):
                idx = int(rng.integers(1, n + 1))
                bx, by = pts[idx]
                frac = idx / n
                grow(bx, by, a + rng.choice([-1, 1]) * rng.uniform(spread * 0.6, spread * 1.4),
                     ln * rng.uniform(0.45, 0.7), th * 0.55, d - 1, lerp(tb, te, frac))

    grow(x, y, angle, length, thickness, depth, t0)
    return segs


def draw_roots(c, segs, g, color, hi=None):
    for (pts, th, tb, te) in segs:
        f = seg(g, tb, te)
        if f <= 0:
            continue
        pp = partial_polyline(pts, f)
        if len(pp) < 2:
            continue
        path = poly_path(pp)
        c.drawPath(path, stroke(color, th))
        if hi:
            path.offset(-th * 0.2, -th * 0.2)
            c.drawPath(path, stroke(hi, th * 0.35, 160))


def worm(c, pts, thick, body=(222, 120, 128), dead=False, t=0.0):
    path = poly_path(pts)
    c.drawPath(path, stroke((0, 0, 0), thick + 6, 70, blur=5))
    c.drawPath(path, stroke(lc(body, (0, 0, 0), 0.25), thick))
    c.drawPath(path, stroke(body, thick * 0.78))
    p2 = poly_path([(x - thick * 0.15, y - thick * 0.18) for x, y in pts])
    c.drawPath(p2, stroke(lc(body, (255, 255, 255), 0.45), thick * 0.22, 170))
    # rings
    for i in range(2, len(pts) - 2, 2):
        (x0, y0), (x1, y1) = pts[i - 1], pts[i + 1]
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy) or 1
        nx, ny = -dy / L, dx / L
        x, y = pts[i]
        c.drawLine(x - nx * thick * 0.38, y - ny * thick * 0.38, x + nx * thick * 0.38, y + ny * thick * 0.38,
                   stroke(lc(body, (0, 0, 0), 0.3), 2, 150))
    # face at the head (pts[-1])
    (x0, y0), (x1, y1) = pts[-3], pts[-1]
    ang = math.atan2(y1 - y0, x1 - x0)
    c.save()
    c.translate(x1, y1)
    c.rotate(math.degrees(ang))
    for s in (-1, 1):
        ex, ey = -thick * 0.15, s * thick * 0.2
        if dead:
            r = thick * 0.12
            c.drawLine(ex - r, ey - r, ex + r, ey + r, stroke((60, 50, 45), 2.5))
            c.drawLine(ex - r, ey + r, ex + r, ey - r, stroke((60, 50, 45), 2.5))
        else:
            c.drawCircle(ex, ey, thick * 0.16, fill((255, 255, 255)))
            c.drawCircle(ex + thick * 0.04, ey, thick * 0.09, fill((20, 10, 10)))
    c.restore()


def worm_path(x, y, length, ang, t, amp, waves=1.5, n=22, speed=4.0, curl=0.0):
    pts = []
    ca, sa = math.cos(ang), math.sin(ang)
    for i in range(n):
        u = i / (n - 1)
        along = u * length
        off = math.sin(u * waves * 2 * math.pi - t * speed) * amp + curl * (u - 0.5) ** 2 * length
        pts.append((x + ca * along - sa * off, y + sa * along + ca * off))
    return pts


def _gen_stones(n, seed, y0, y1):
    rng = np.random.default_rng(seed)
    return [(rng.uniform(0, W), rng.uniform(y0, y1), rng.uniform(14, 46), rng.uniform(0.55, 0.9), rng.uniform(0, 180)) for _ in range(n)]


STONES = _gen_stones(26, 21, 300, 2900)
DRY_ROOTS = [_gen_root_tree(40 + i, x, 250, 420, 2, angle=90 + a, thickness=6, spread=30)
             for i, (x, a) in enumerate([(200, 8), (520, -4), (850, -10)])]
GOOD_ROOTS = [_gen_root_tree(60 + i, x, 330, 640, 3, angle=90 + a, thickness=16, spread=36, t0=0.0, dur=1.0)
              for i, (x, a) in enumerate([(300, 10), (560, -3), (820, -12)])]


def soil_section(c, y_top, cols_, stones=True, stone_cols=((150, 142, 130), (110, 102, 92)), depth=3000):
    c.drawRect(skia.Rect.MakeLTRB(0, y_top, W, depth), fill(cols_[0], shader=lin(0, y_top, 0, depth, list(cols_))))
    # layer bands
    for k, yy in enumerate([700, 1300, 2000]):
        bp = skia.Path()
        bp.moveTo(0, yy)
        for i in range(1, 13):
            bp.lineTo(i * W / 12, yy + 22 * math.sin(i * 1.3 + k))
        bp.lineTo(W, yy + 80)
        bp.lineTo(0, yy + 80)
        bp.close()
        c.drawPath(bp, fill((0, 0, 0), 30, blur=20))
    if stones:
        for (x, y, r, sh, ang) in STONES:
            c.save()
            c.translate(x, y)
            c.rotate(ang)
            c.drawOval(oval(3, 5, r * 1.3, r), fill((0, 0, 0), 80, blur=5))
            c.drawOval(oval(0, 0, r * 1.3, r), fill(stone_cols[0], shader=rad(-r * 0.5, -r * 0.5, r * 2, [lc(stone_cols[0], (255, 255, 255), 0.35), stone_cols[0], stone_cols[1]])))
            c.restore()


def scene_5(c, t, d):
    """Dry dead soil cross-section, pan down."""
    p = t / d
    off = lerp(0, 1050, smooth(p))
    c.save()
    c.translate(0, -off)
    sky(c, (232, 214, 180), (240, 220, 180), 0, 260)
    soil_section(c, 240, [(176, 160, 140), (150, 138, 124), (122, 112, 102), (100, 92, 86)])
    # surface strip with dead stubble
    c.drawRect(skia.Rect.MakeLTRB(0, 230, W, 262), fill((160, 130, 96)))
    for i in range(30):
        x = i * 37 + 10
        c.drawLine(x, 236, x + 8 * math.sin(i), 196 + 10 * math.sin(i * 2.1), stroke((150, 118, 70), 4))
    # cracks through soil
    rng = np.random.default_rng(9)
    for _ in range(14):
        x, y = rng.uniform(0, W), rng.uniform(300, 2900)
        pts = [(x, y)]
        for _ in range(6):
            x += rng.uniform(-30, 30)
            y += rng.uniform(15, 45)
            pts.append((x, y))
        c.drawPath(poly_path(pts, smooth_=False), stroke((70, 62, 54), 5))
    for segs in DRY_ROOTS:
        draw_roots(c, segs, 1.0, (214, 200, 176))
    # dead worms
    for (x, y, L, ang, cu) in [(240, 900, 220, 0.3, 0.9), (700, 1350, 260, -0.2, -0.8), (380, 1850, 240, 0.1, 1.1), (760, 2350, 200, 2.9, 0.7)]:
        worm(c, worm_path(x, y, L, ang, 0, 6, waves=0.8, curl=cu), 28, body=(160, 150, 140), dead=True)
    c.restore()
    c.drawRect(skia.Rect.MakeWH(W, H), fill((120, 120, 120), 40))  # desaturating wash
    vignette(c, 0.6)


def farmer_hand(c, x, y, ang, t):
    c.save()
    c.translate(x, y)
    c.rotate(ang)
    skin = (196, 132, 88)
    skin_d = (150, 92, 58)
    # forearm + sleeve
    c.drawLine(0, -700, 0, -60, stroke(skin_d, 120))
    c.drawLine(0, -700, 0, -60, stroke(skin, 104))
    sl = skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(-90, -800, 90, -300), 40, 40)
    c.drawRRect(sl, fill((246, 238, 214), shader=lin(-90, 0, 90, 0, [(220, 210, 186), (252, 248, 232), (214, 204, 180)])))
    c.drawLine(-88, -310, 88, -310, stroke((200, 186, 160), 6))
    # palm
    c.drawOval(oval(0, 10, 82, 92), fill(skin, shader=rad(-20, -10, 120, [lc(skin, (255, 220, 190), 0.25), skin, skin_d])))
    # fingers pointing down, slightly rubbing
    for k, fx in enumerate([-48, -16, 16, 46]):
        wig = math.sin(t * 9 + k * 1.3) * 5
        L = [70, 84, 80, 64][k]
        c.drawLine(fx, 40, fx + wig, 40 + L, stroke(skin_d, 34))
        c.drawLine(fx, 40, fx + wig, 40 + L, stroke(skin, 28))
        c.drawCircle(fx + wig, 40 + L, 4, fill((240, 200, 180), 160))
    # thumb
    c.drawLine(-70, -10, -96, 60 + math.sin(t * 9) * 6, stroke(skin_d, 38))
    c.drawLine(-70, -10, -96, 60 + math.sin(t * 9) * 6, stroke(skin, 31))
    m = skia.Matrix.Translate(x, y)
    m.preRotate(ang)
    tp_ = m.mapXY(0, 120)
    tip = (tp_.x(), tp_.y())
    c.restore()
    return tip


def golden_bg(c, t, bright=0.0):
    sky(c, lc((255, 200, 130), (255, 222, 160), bright), lc((150, 110, 60), (190, 150, 90), bright), mid=lc((255, 226, 170), (255, 240, 200), bright))
    sun(c, 180, 360, 80, core=(255, 252, 230), glow=(255, 214, 130), ga=230)
    # soft distant field
    hp = skia.Path()
    hp.moveTo(0, 1180)
    for i in range(1, 13):
        hp.lineTo(i * W / 12, 1150 + 20 * math.sin(i * 1.1))
    hp.lineTo(W, H)
    hp.lineTo(0, H)
    hp.close()
    c.drawPath(hp, fill((140, 110, 70), shader=lin(0, 1150, 0, H, [lc((176, 140, 90), (150, 150, 80), bright), (110, 80, 50)])))
    # light rays
    for k in range(6):
        a = 0.35 + k * 0.12 + 0.02 * math.sin(t * 0.7 + k)
        p = skia.Path()
        p.moveTo(180, 360)
        p.lineTo(180 + math.cos(a) * 2600, 360 + math.sin(a) * 2600)
        p.lineTo(180 + math.cos(a + 0.05) * 2600, 360 + math.sin(a + 0.05) * 2600)
        p.close()
        c.drawPath(p, fill((255, 240, 200), 30 + 15 * bright, blur=20))


_gr = np.random.default_rng(4)
GRANULES = [(_gr.uniform(0, 1), _gr.uniform(-40, 40), _gr.uniform(-30, 30), _gr.uniform(4, 10)) for _ in range(170)]


def scene_6(c, t, d):
    """A farmer's hand sprinkles vermicompost - slow motion."""
    p = t / d
    golden_bg(c, t)
    cx, cy, cs = W / 2, 1400, 2.0
    head_y = cy - 100 * cs
    glow = smooth(seg(p, 0.45, 1.0))
    draw_character(c, cx, cy, cs, health=lerp(0.06, 0.16, glow), crack=1.0, eye_open=lerp(0.45, 0.8, glow),
                   mood=lerp(-0.7, -0.2, glow), brow=-0.5, look=(0.25, -0.9), glow=glow * 0.9, t=t,
                   rim=(255, 220, 150), rim_a=200, light_dir=-1)
    hx = lerp(860, 700, ease_out(seg(p, 0, 0.3)))
    hy = lerp(80, 420, ease_out(seg(p, 0, 0.3)))
    tip = farmer_hand(c, hx, hy, 18, t)
    # vermicompost granules falling in slow motion
    spawn_t0 = 0.22 * d
    for (bu, vx, jx, r0) in GRANULES:
        birth = spawn_t0 + bu * d * 0.8
        age = t - birth
        if age < 0:
            continue
        x = tip[0] + jx + vx * age - 30 * age
        y = tip[1] + 260 * age + 160 * age * age
        land = head_y + 20 + abs(x - cx) * 0.35
        r = r0
        if y > land and abs(x - cx) < 180:
            y = land
        if y > H:
            continue
        c.drawCircle(x, y, r, fill((48, 30, 18)))
        c.drawCircle(x - r * 0.3, y - r * 0.3, r * 0.35, fill((120, 84, 56), 200))
    dust(c, t, n=50, color=(255, 236, 170), speed=15, wind=0.2, size=(2, 6), alpha=160)
    vignette(c, 0.4)


def heart(c, x, y, hs, a=255):
    c.save()
    c.translate(x, y)
    c.scale(hs, hs)
    hp = skia.Path()
    hp.moveTo(0, 30)
    hp.cubicTo(-70, -20, -40, -70, 0, -35)
    hp.cubicTo(40, -70, 70, -20, 0, 30)
    hp.close()
    c.drawPath(hp, fill((0, 0, 0), 0.35 * a, blur=8))
    c.drawPath(hp, fill((230, 50, 70), a))
    c.drawPath(hp, stroke((255, 255, 255), 6, a))
    c.restore()


def sparkle(c, x, y, s, a=255, color=(255, 250, 210)):
    p = skia.Path()
    p.moveTo(x, y - s)
    p.quadTo(x, y, x + s, y)
    p.quadTo(x, y, x, y + s)
    p.quadTo(x, y, x - s, y)
    p.quadTo(x, y, x, y - s)
    p.close()
    c.drawCircle(x, y, s * 0.9, fill(color, a * 0.5, blur=s * 0.4))
    c.drawPath(p, fill(color, a))


def scene_7(c, t, d):
    """Deep breath - cracks heal, colour returns."""
    p = t / d
    heal = smooth(seg(p, 0.25, 0.8))
    golden_bg(c, t, bright=heal)
    inhale = math.sin(clamp(seg(p, 0.05, 0.75)) * math.pi)
    s = lerp(2.5, 2.75, smooth(p))
    draw_character(c, W / 2, 1360, s, health=lerp(0.16, 1.0, heal), crack=lerp(1.0, 0.0, heal),
                   eye_open=lerp(0.6, 1.08, smooth(seg(p, 0.2, 0.45))), mood=lerp(-0.2, 0.55, heal),
                   brow=lerp(-0.3, 0.0, heal), breathe=inhale * 1.2, glow=lerp(0.9, 0.5, heal),
                   mouth_open=0.35 * inhale * (1 - heal), t=t, rim=(255, 230, 170), rim_a=210,
                   look=(0, -0.2), sparkle_eyes=1 + 0.3 * heal)
    rng = np.random.default_rng(12)
    for i in range(22):
        st = rng.uniform(0.55, 0.95)
        lp = seg(p, st, st + 0.18)
        if 0 < lp < 1:
            ang = rng.uniform(0, 2 * math.pi)
            r = rng.uniform(230, 380)
            sparkle(c, W / 2 + math.cos(ang) * r, 1300 + math.sin(ang) * r * 1.1, 26 * math.sin(lp * math.pi), 255)
    dust(c, t, n=50, color=(255, 240, 180), speed=20, wind=0.2, size=(2, 6), alpha=170)
    vignette(c, 0.35)


WORMS_OK = [(150, 820, 260, 0.2, 0.0), (620, 1150, 300, 2.8, 1.2), (240, 1500, 280, -0.15, 2.4), (700, 1820, 240, 3.3, 3.1), (420, 2150, 260, 0.1, 4.0)]
_dr = np.random.default_rng(31)
DROPS = [(_dr.uniform(30, W - 30), _dr.uniform(420, 2400)) for _ in range(46)]


def scene_8(c, t, d):
    """Healthy living soil: worms wriggle, roots grow (time-lapse)."""
    p = t / d
    off = lerp(120, 380, smooth(p))
    c.save()
    c.translate(0, -off)
    sky(c, (255, 214, 150), (255, 236, 190), 0, 340)
    soil_section(c, 320, [(96, 62, 38), (70, 44, 26), (52, 32, 18), (40, 24, 14)],
                 stone_cols=((130, 112, 96), (82, 68, 56)))
    # surface + healthy plants
    c.drawRect(skia.Rect.MakeLTRB(0, 312, W, 344), fill((84, 54, 32)))
    for x in (300, 560, 820):
        g = ease_out_back(seg(p, 0.1, 0.7), 1.6)
        if g > 0:
            c.drawLine(x, 330, x, 330 - 150 * g, stroke((70, 150, 50), 9))
            draw_leaf(c, x, 330 - 90 * g, 90 * g, 32 * g, -150)
            draw_leaf(c, x, 330 - 120 * g, 80 * g, 28 * g, -30)
            draw_leaf(c, x, 330 - 150 * g, 60 * g, 22 * g, -95)
    for segs in GOOD_ROOTS:
        draw_roots(c, segs, smooth(seg(p, 0.0, 0.9)) * 1.05, (246, 240, 226), hi=(255, 255, 255))
    for (x, y) in DROPS:
        c.drawOval(oval(x, y, 7, 9), fill((150, 200, 255), 150))
        c.drawCircle(x - 2, y - 3, 2.5, fill((255, 255, 255), 220))
    for i, (x, y, L, ang, ph) in enumerate(WORMS_OK):
        dx = math.cos(ang) * 40 * t
        dy = math.sin(ang) * 40 * t
        worm(c, worm_path(x + dx, y + dy, L, ang, t + ph, 16, waves=1.2, speed=5), 32, t=t)
    c.restore()
    vignette(c, 0.5)


def _gen_crops(rows=9, seed=17):
    rng = np.random.default_rng(seed)
    out = []
    for r in range(rows):
        v = (r + 1) / rows
        n = int(5 + r * 1.5)
        for k in range(n):
            u = (k + 0.5 + rng.uniform(-0.25, 0.25)) / n
            out.append((u, v, rng.uniform(0.85, 1.15), rng.uniform(0, 6.28)))
    return sorted(out, key=lambda s: s[1])


CROPS = _gen_crops()


def crop_plant(c, x, y, s, t, ph):
    sway = math.sin(t * 1.8 + ph) * 6 * s
    for k, (ang, L) in enumerate([(-125, 1.0), (-55, 1.0), (-100, 1.25), (-80, 1.2), (-145, 0.8), (-35, 0.8)]):
        draw_leaf(c, x, y, 70 * L * s, 15 * s, ang + sway * 0.6, light=(120, 200, 70), dark=(30, 110, 40))


def lush_field(c, t, horizon=900):
    sky(c, (255, 176, 96), (255, 226, 160), 0, horizon + 5, mid=(255, 200, 120))
    sun(c, 760, horizon - 60, 90, core=(255, 250, 220), glow=(255, 190, 90), ga=255)
    tp = skia.Path()
    tp.moveTo(0, horizon)
    for i in range(25):
        x = i * W / 24
        tp.lineTo(x, horizon - 40 - 25 * abs(math.sin(i * 1.9)) - 15 * math.sin(i * 0.7))
    tp.lineTo(W, horizon)
    tp.close()
    c.drawPath(tp, fill((60, 90, 50), 230))
    c.drawRect(skia.Rect.MakeLTRB(0, horizon, W, H), fill((0, 0, 0), shader=lin(0, horizon, 0, H, [(150, 170, 70), (80, 140, 50), (50, 100, 36)])))
    for (u, v, s, ph) in CROPS:
        z = 0.03 + v ** 1.7
        y = horizon + (H - horizon) * z
        x = W / 2 + (u - 0.5) * W * (0.7 + 2.4 * z)
        crop_plant(c, x, y, 0.35 + 1.4 * z * s, t, ph)
    c.drawRect(skia.Rect.MakeWH(W, horizon + 300), fill((255, 200, 120), shader=lin(0, horizon - 200, 0, horizon + 300, [(255, 200, 120, 0), (255, 210, 140, 70), (255, 200, 120, 0)])))


def scene_9(c, t, d):
    """Happy in a lush green field at golden hour, sprouts pop."""
    p = t / d
    lush_field(c, t)
    bounce = abs(math.sin(t * 3.2)) * 18 * smooth(seg(p, 0.3, 0.5))
    open_ = smooth(seg(p, 0.15, 0.45))
    draw_character(c, W / 2, 1380 - bounce, 2.3, health=1.0, crack=0.0, eye_open=1.0 - 0.6 * open_ * 0.0,
                   mood=lerp(0.5, 1.0, open_), brow=0.0, arms=open_, arm_wave=0.3 * open_,
                   sprout=seg(p, 0.08, 0.7), mouth_open=0.6 * open_, t=t, rim=(255, 210, 140), rim_a=230,
                   light_dir=1)
    dust(c, t, n=40, color=(255, 230, 160), speed=18, wind=0.3, size=(2, 6), alpha=170)
    vignette(c, 0.35)


def scene_10(c, t, d):
    """Close-up, warm soft smile, bokeh."""
    p = t / d
    sky(c, (90, 140, 60), (40, 80, 30), mid=(150, 170, 80))
    rng = np.random.default_rng(8)
    for i in range(26):
        x = rng.uniform(-100, W + 100) + math.sin(t * 0.4 + i) * 30
        y = rng.uniform(-100, H * 0.75)
        r = rng.uniform(40, 130)
        cc = [(255, 220, 140), (200, 240, 140), (255, 240, 200)][i % 3]
        c.drawCircle(x, y, r, fill(cc, rng.uniform(40, 110), blur=r * 0.25))
    s = lerp(4.4, 5.0, smooth(p))
    blink = 1 - 0.95 * math.exp(-((p - 0.55) / 0.025) ** 2)
    draw_character(c, W / 2, H * 0.58 + 10 * s, s, health=1.0, eye_open=blink, mood=0.75, brow=0.1,
                   sprout=1.0, t=t, rim=(255, 220, 150), rim_a=230, light_dir=1, look=(0, 0))
    vignette(c, 0.45)



LEAVES = [(np.random.default_rng(50 + i).uniform(0, 1, 6)) for i in range(26)]


def scene_11(c, t, d):
    """End card: cream background, flying leaves, logo, phone numbers."""
    p = t / d
    c.drawRect(skia.Rect.MakeWH(W, H), fill((251, 245, 230), shader=rad(W / 2, H * 0.45, H * 0.8, [(255, 252, 242), (246, 236, 214)])))
    for i, r in enumerate(LEAVES):
        side = -1 if r[0] < 0.5 else 1
        prog = (t * (0.18 + r[1] * 0.2) + r[2]) % 1.4
        x = W / 2 + side * (-200 + prog * 900) * (0.6 + r[3])
        y = H * (0.05 + r[4] * 0.9) + math.sin(t * 1.5 + i) * 60 - prog * 200
        ang = t * (40 + 60 * r[5]) * side + i * 40
        sz = 50 + 60 * r[3]
        draw_leaf(c, x, y, sz, sz * 0.38, ang, light=(120, 200, 70), dark=(40, 120, 40), a=230)
    la = smooth(seg(t, 0.2, 0.9))
    ls = lerp(0.85, 1.0, ease_out_back(seg(t, 0.2, 1.0)))
    c.save()
    c.translate(W / 2, 760)
    c.scale(ls, ls)
    if LOGO_IMG is not None:
        w = 700
        h = w * LOGO_IMG.height() / LOGO_IMG.width()
        pp = skia.Paint(AntiAlias=True)
        pp.setAlphaf(la)
        c.drawImageRect(LOGO_IMG, skia.Rect.MakeXYWH(-w / 2, -h / 2, w, h), skia.SamplingOptions(skia.FilterMode.kLinear), pp)
    else:
        c.drawCircle(0, -120, 190, fill((0, 0, 0), 60 * la, blur=20))
        c.drawCircle(0, -130, 190, fill((46, 125, 50), 255 * la, shader=rad(-50, -190, 260, [(90, 170, 80, 255 * la), (46, 125, 50, 255 * la), (28, 90, 34, 255 * la)])))
        c.drawCircle(0, -130, 170, stroke((255, 255, 255), 6, 220 * la))
        # soil mound + sprout emblem
        mp = skia.Path()
        mp.moveTo(-120, -60)
        mp.quadTo(0, -150, 120, -60)
        mp.close()
        c.drawPath(mp, fill((110, 70, 40), 255 * la))
        c.drawLine(0, -100, 0, -210, stroke((210, 250, 160), 10, 255 * la))
        draw_leaf(c, 0, -190, 110, 40, -160, light=(210, 250, 150), dark=(160, 220, 100), a=255 * la)
        draw_leaf(c, 0, -210, 100, 36, -25, light=(210, 250, 150), dark=(160, 220, 100), a=255 * la)
        draw_text(c, "TIRUPATI", 0, 200, 150, color=(30, 100, 40), outline=(255, 255, 255), outline_w=0, alpha=255 * la, shadow=False)
        draw_text(c, "VERMICOMPOST", 0, 280, 64, color=(120, 72, 36), alpha=255 * la, shadow=False, tf=TF_BOLD, spacing=6)
    c.restore()
    ta = smooth(seg(t, 0.9, 1.5))
    draw_text(c, CONFIG.get("tagline", ""), W / 2, 1190, 54, color=(60, 110, 40), alpha=255 * ta, shadow=False, tf=TF_BOLD)
    for k, num in enumerate(CONFIG.get("phones", [])):
        pa = smooth(seg(t, 1.3 + 0.25 * k, 1.9 + 0.25 * k))
        y = 1380 + k * 130
        r = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(W / 2 - 330, y - 70, 660, 100), 50, 50)
        c.drawRRect(r, fill((46, 125, 50), 255 * pa))
        # phone glyph
        c.drawCircle(W / 2 - 270, y - 20, 32, fill((255, 255, 255), 255 * pa))
        ph = skia.Path()
        ph.addRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(W / 2 - 284, y - 44, 28, 48), 6, 6))
        c.drawPath(ph, fill((46, 125, 50), 255 * pa))
        c.drawCircle(W / 2 - 270, y - 2, 3, fill((255, 255, 255), 255 * pa))
        draw_text(c, num, W / 2 + 40, y + 2, 52, color=(255, 255, 255), alpha=255 * pa, shadow=False, tf=TF_BLACK)


SCENES = [scene_1, scene_2, scene_3, scene_4, scene_5, scene_6, scene_7, scene_8, scene_9, scene_10, scene_11]


def render_frame(idx, t, d, arr=None):
    if arr is None:
        arr = np.zeros((H, W, 4), dtype=np.uint8)
    surf = skia.Surface(arr)
    with surf as c:
        c.clear(skia.ColorBLACK)
        SCENES[idx](c, t, d)
        if idx != len(SCENES) - 1:
            logo_badge(c)
    return arr


def render_scene(idx, d, extra, out):
    n = int(round((d + extra) * FPS))
    proc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba",
                             "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "medium",
                             "-crf", "17", "-pix_fmt", "yuv420p", out], stdin=subprocess.PIPE)
    arr = np.zeros((H, W, 4), dtype=np.uint8)
    for f in range(n):
        render_frame(idx, f / FPS, d, arr)
        proc.stdin.write(arr.tobytes())
    proc.stdin.close()
    proc.wait()
    return out


def still(idx, t, d, out):
    from PIL import Image
    arr = render_frame(idx, t, d)
    Image.fromarray(arr[:, :, :3]).save(out)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "still":
        still(int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]), sys.argv[5])
    elif cmd == "scene":
        render_scene(int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]), sys.argv[5])
