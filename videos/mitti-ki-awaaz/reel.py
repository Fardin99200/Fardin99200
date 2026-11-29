"""Mitti ki Awaaz - fast-paced reel edit.

ElevenLabs voiceover (build/el/full.mp3 + full.json) drives the timing. Every line gets
2-3 camera shots with zoom punches, whip-pan transitions, shakes, word-by-word captions,
info chips and SFX. Run:  python3 eleven_vo.py && python3 eleven_sfx.py && python3 reel.py
"""
import json
import math
import os
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import skia

import render as R
from render import W, H, FPS, clamp, lerp, seg, smooth, ease_out, ease_out_back, fill, stroke, draw_text
from eleven_vo import LINES

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, "build")
EL = os.path.join(BUILD, "el")
OFFSET = 0.3        # voice starts after this
END_CARD = 3.0
SR = 44100

# Roman (Hinglish) captions, same word count as the Devanagari lines
CAPTIONS = [
    "Main mitti hoon...",
    "Saalon se maine aapke liye anaaj ugaya, sabziyan di, phal diye.",
    "Lekin har saal, aapne mujh par CHEMICAL daala...",
    "Aur dheere-dheere, main thakti gayi.",
    "Meri nami chali gayi. Mere andar ke keede mar gaye.",
    "Phir ek din, kisi ne mujh par VERMICOMPOST daala.",
    "Mujhe laga, jaise kisi ne mujhe phir se saans di ho.",
    "Mere andar jaan lauti, keede wapas aaye...",
    "Aur meri god, phir se HARI ho gayi!",
    "Main aapko sab kuch deti hoon... bas badle mein, thoda PYAAR chahiye.",
]
KEYWORDS = {"CHEMICAL": (140, 255, 70), "VERMICOMPOST": (120, 230, 90), "HARI": (120, 230, 90),
            "PYAAR": (255, 110, 140), "mar": (255, 90, 80), "thakti": (255, 170, 90), "saans": (150, 220, 255)}


# ------------------------------------------------------------------ timing
def load_timing():
    a = json.load(open(os.path.join(EL, "full.json")))
    st, en = a["character_start_times_seconds"], a["character_end_times_seconds"]
    lines, words = [], []
    i = 0
    for li, (L, cap) in enumerate(zip(LINES, CAPTIONS)):
        dev = L.split(" ")
        rom = cap.split(" ")
        assert len(dev) == len(rom), (li, len(dev), len(rom))
        j = i
        lw = []
        for dw, rw in zip(dev, rom):
            lw.append(dict(text=rw, t0=st[j] + OFFSET, t1=en[j + len(dw) - 1] + OFFSET, line=li))
            j += len(dw) + 1
        lines.append((st[i] + OFFSET, en[i + len(L) - 1] + OFFSET))
        words += lw
        i += len(L) + 1
    starts = [0.0] + [lines[k][0] - 0.12 for k in range(1, len(lines))]
    starts.append(lines[-1][1] + 0.7)  # end card
    total = starts[-1] + END_CARD
    durs = [b - a_ for a_, b in zip(starts, starts[1:] + [total])]
    return dict(lines=lines, words=words, starts=starts, durs=durs, total=total)


TM = load_timing()


def word_time(line, idx):
    ws = [w for w in TM["words"] if w["line"] == line]
    return ws[idx]["t0"]


# ------------------------------------------------------------------ camera
# shot: (start_frac, z0, z1, (fx0, fy0), (fx1, fy1), rot0, rot1)
SHOTS = {
    0: [(0.0, 2.1, 1.75, (540, 975), (540, 975), 0, 0), (0.5, 1.15, 1.0, (540, 960), (540, 960), -3, 0)],
    1: [(0.0, 1.0, 1.06, (540, 960), (540, 960), 0, 1), (0.36, 2.5, 2.3, (540, 1330), (540, 1310), 4, 2),
        (0.68, 1.45, 1.3, (380, 1150), (700, 1150), -2, -1)],
    2: [(0.0, 1.8, 1.6, (700, 700), (690, 760), -7, -4), (0.42, 1.12, 1.0, (520, 1100), (540, 1000), 2, 0)],
    3: [(0.0, 1.1, 1.3, (540, 1200), (540, 1250), 0, 0), (0.5, 2.3, 2.5, (540, 1300), (540, 1300), 0, 0)],
    4: [(0.0, 1.0, 1.05, (540, 960), (540, 960), 0, 0), (0.55, 1.8, 1.9, (420, 1200), (420, 860), 3, 3)],
    5: [(0.0, 1.7, 1.5, (720, 420), (660, 620), 3, 1), (0.42, 1.2, 1.4, (540, 1200), (540, 1220), 0, 0)],
    6: [(0.0, 2.4, 2.1, (540, 1323), (540, 1323), 0, 0), (0.38, 1.05, 1.12, (540, 1150), (540, 1150), 0, 2)],
    7: [(0.0, 1.0, 1.12, (540, 960), (540, 900), 0, 0), (0.5, 1.8, 1.9, (560, 860), (520, 840), -3, -3)],
    8: [(0.0, 1.0, 1.1, (540, 960), (540, 1000), -2, 2), (0.45, 1.65, 1.8, (540, 1260), (540, 1240), -2, 0)],
    9: [(0.0, 1.0, 1.16, (540, 1000), (540, 1050), 0, 0)],
    10: [(0.0, 1.0, 1.0, (540, 960), (540, 960), 0, 0)],
}
# (scene, local time) for impact shakes
SHAKES = []


def camera(idx, t, d):
    shots = SHOTS[idx]
    p = t / d
    k = 0
    for i, s in enumerate(shots):
        if p >= s[0]:
            k = i
    s = shots[k]
    s_end = shots[k + 1][0] if k + 1 < len(shots) else 1.0
    u = smooth(seg(p, s[0], s_end))
    z = lerp(s[1], s[2], u)
    fx = lerp(s[3][0], s[4][0], u)
    fy = lerp(s[3][1], s[4][1], u)
    rot = lerp(s[5], s[6], u)
    since = t - s[0] * d
    z *= 1 + 0.09 * math.exp(-since / 0.09)  # zoom punch on every cut
    z = max(z, 1.0 + abs(rot) * 0.03)
    hw, hh = W / (2 * z), H / (2 * z)
    fx = clamp(fx, hw, W - hw)
    fy = clamp(fy, hh, H - hh)
    return z, fx, fy, rot


def shake_at(gt):
    dx = dy = 0.0
    for (t0, amp) in SHAKE_EVENTS:
        dt = gt - t0
        if 0 <= dt < 0.6:
            e = amp * math.exp(-dt / 0.12)
            dx += e * math.sin(dt * 90)
            dy += e * math.cos(dt * 77)
    return dx, dy


S = TM["starts"]
D = TM["durs"]
SHAKE_EVENTS = [(OFFSET, 26), (S[2] + D[2] * 0.47, 34), (S[3] + 0.55, 20), (S[5] + D[5] * 0.55, 12),
                (S[6] + D[6] * 0.4, 14), (S[9] + 1.2, 16), (S[8] + D[8] * 0.3, 10)]
WHIPS = {2, 4, 7, 8}       # whip-pan into these scenes
FLASH = {5: (255, 250, 230), 10: (255, 255, 255), 2: (180, 255, 120)}
WHIP_T = 0.12


# ------------------------------------------------------------------ overlays
def caption(c, gt):
    ws = TM["words"]
    cur = None
    for i, w in enumerate(ws):
        if w["t0"] - 0.05 <= gt:
            cur = i
    if cur is None or gt > ws[-1]["t1"] + 0.5:
        return
    line = ws[cur]["line"]
    # group words of this line into chunks of <=3, breaking after punctuation
    lw = [i for i, w in enumerate(ws) if w["line"] == line]
    groups, g = [], []
    for i in lw:
        g.append(i)
        if len(g) == 3 or ws[i]["text"][-1] in ",.!" or ws[i]["text"].endswith("..."):
            groups.append(g)
            g = []
    if g:
        groups.append(g)
    grp = next(gg for gg in groups if cur in gg)
    size = 84
    font = skia.Font(R.TF_BLACK, size)
    texts = [ws[i]["text"].upper().rstrip(",.!") for i in grp]
    gap = 22
    widths = [font.measureText(tx) for tx in texts]
    total = sum(widths) + gap * (len(texts) - 1)
    scale = min(1.0, 980 / total)
    x = W / 2 - total * scale / 2
    y = 1545
    gstart = ws[grp[0]]["t0"] - 0.05
    pin = ease_out_back(seg(gt, gstart, gstart + 0.14), 2.0)
    c.save()
    c.translate(W / 2, y)
    c.scale(scale * (0.85 + 0.15 * pin), scale * (0.85 + 0.15 * pin))
    c.translate(-W / 2, -y)
    x = W / 2 - total / 2
    for k, i in enumerate(grp):
        tx = texts[k]
        active = i == cur
        spoken = ws[i]["t0"] - 0.05 <= gt
        kw = KEYWORDS.get(ws[i]["text"].rstrip(",.!"), None)
        colr = kw if kw else ((255, 226, 60) if active else (255, 255, 255))
        if not spoken:
            colr = (255, 255, 255)
        a = 255 if spoken else 150
        sc = 1.0 + (0.12 * (1 - seg(gt, ws[i]["t0"], ws[i]["t0"] + 0.15)) if active else 0)
        c.save()
        c.translate(x + widths[k] / 2, y)
        c.scale(sc, sc)
        draw_text(c, tx, 0, 0, size, color=colr, outline=(15, 10, 5), outline_w=16, alpha=a)
        c.restore()
        x += widths[k] + gap
    c.restore()


def chip(c, x, y, text, p_in, bg=(200, 40, 40), fg=(255, 255, 255), icon=None):
    if p_in <= 0:
        return
    s = ease_out_back(seg(p_in, 0, 1), 2.4)
    font = skia.Font(R.TF_BLACK, 46)
    w = font.measureText(text) + 70
    c.save()
    c.translate(x, y)
    c.scale(s, s)
    c.rotate(-3)
    r = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(-w / 2, -40, w, 80), 40, 40)
    c.drawRRect(r, fill((0, 0, 0), 110, blur=12))
    c.drawRRect(r, fill(bg))
    c.drawRRect(r, stroke((255, 255, 255), 5))
    draw_text(c, text, 0, 16, 46, color=fg, shadow=False)
    c.restore()


def icon_wheat(c, x, y, s):
    c.save(); c.translate(x, y); c.scale(s, s)
    for k in (-1, 0, 1):
        c.save(); c.rotate(k * 14)
        c.drawLine(0, 60, 0, -50, stroke((200, 150, 50), 6))
        for j in range(5):
            for side in (-1, 1):
                c.save(); c.translate(0, -40 + j * 16); c.rotate(side * 35)
                c.drawOval(R.oval(side * 9, 0, 9, 5), fill((240, 190, 70)))
                c.restore()
        c.restore()
    c.restore()


def icon_veg(c, x, y, s):
    c.save(); c.translate(x, y); c.scale(s, s)
    # tomato + carrot
    c.save(); c.rotate(-30)
    p = skia.Path(); p.moveTo(-14, -40); p.lineTo(14, -40); p.lineTo(0, 55); p.close()
    c.drawPath(p, fill((245, 130, 30)))
    R.draw_leaf(c, 0, -40, 34, 10, -110, light=(110, 200, 70), dark=(40, 130, 40))
    R.draw_leaf(c, 0, -40, 30, 9, -70, light=(110, 200, 70), dark=(40, 130, 40))
    c.restore()
    c.drawCircle(22, 18, 34, fill((230, 50, 40), shader=R.rad(12, 6, 44, [(255, 120, 100), (230, 50, 40), (170, 20, 20)])))
    R.draw_leaf(c, 22, -14, 22, 7, -160, light=(110, 200, 70), dark=(40, 130, 40))
    R.draw_leaf(c, 22, -14, 22, 7, -20, light=(110, 200, 70), dark=(40, 130, 40))
    c.restore()


def icon_fruit(c, x, y, s):
    c.save(); c.translate(x, y); c.scale(s, s); c.rotate(20)
    c.drawOval(R.oval(0, 8, 38, 48), fill((250, 180, 40), shader=R.rad(-12, -8, 60, [(255, 230, 120), (250, 180, 40), (220, 110, 20)])))
    c.drawLine(0, -38, 4, -54, stroke((110, 70, 30), 6))
    R.draw_leaf(c, 4, -50, 40, 13, -20, light=(110, 200, 70), dark=(40, 130, 40))
    c.restore()


def bubble(c, x, y, p_in, draw_icon, label):
    if p_in <= 0:
        return
    s = ease_out_back(seg(p_in, 0, 1), 2.6)
    c.save(); c.translate(x, y); c.scale(s, s)
    c.drawCircle(0, 6, 112, fill((0, 0, 0), 90, blur=14))
    c.drawCircle(0, 0, 112, fill((255, 250, 235)))
    c.drawCircle(0, 0, 112, stroke((120, 80, 40), 7))
    draw_icon(c, 0, -14, 1.15)
    draw_text(c, label, 0, 82, 30, color=(90, 55, 25), shadow=False)
    c.restore()


def overlays(c, idx, t, d, gt):
    if idx == 0:
        chip(c, W / 2, 300, "SOUND ON", seg(t, 0.05, 0.3), bg=(20, 20, 20))
    if idx == 1:
        for k, (wi, ic, lab, x) in enumerate([(5, icon_wheat, "ANAAJ", 220), (7, icon_veg, "SABZIYAN", 540), (9, icon_fruit, "PHAL", 860)]):
            t0 = word_time(1, wi) - S[1] - 0.05
            bubble(c, x, 470, seg(t, t0, t0 + 0.3), ic, lab)
    if idx == 3:
        R.pop_text(c, "MITTI THAK GAYI", W / 2, 360, 100, seg(t, 0.3, 0.75), outline=(50, 40, 34), band=(160, 40, 30))
    if idx == 4:
        chip(c, 300, 330, "NAMI: 0%", seg(t, 0.25, 0.5))
        chip(c, 760, 450, "KEEDE: 0", seg(t, word_time(4, 6) - S[4], word_time(4, 6) - S[4] + 0.25))
    if idx == 7:
        chip(c, 300, 330, "NAMI: 100%", seg(t, 0.15, 0.4), bg=(40, 150, 60))
        chip(c, 760, 450, "KEEDE: WAPAS!", seg(t, word_time(7, 4) - S[7], word_time(7, 4) - S[7] + 0.25), bg=(40, 150, 60))
    if idx == 9:
        R.pop_text(c, "MITTI KO", W / 2, 330, 104, seg(t, 0.25, 0.6), outline=(30, 80, 30))
        tp = word_time(9, 9) - S[9] - 0.1
        R.pop_text(c, "PYAAR DO", W / 2, 470, 128, seg(t, tp, tp + 0.4), color=(255, 236, 120), outline=(30, 80, 30))
        hp = seg(t, tp + 0.25, tp + 0.6)
        if hp > 0:
            R.heart(c, W / 2 + 350, 250, ease_out_back(hp, 2.5) * (1 + 0.08 * math.sin(t * 8)))


# ------------------------------------------------------------------ frame
def scene_at(gt):
    k = 0
    for i, s in enumerate(S):
        if gt >= s:
            k = i
    return k, gt - S[k]


def draw_scene(c, idx, t, gt, blur=0.0, slide=0.0):
    d = D[idx]
    c.save()
    if blur > 0:
        c.saveLayer(None, skia.Paint(ImageFilter=skia.ImageFilters.Blur(blur, blur * 0.08)))
    c.translate(slide, 0)
    if idx < 10:
        z, fx, fy, rot = camera(idx, t, d)
        sx, sy = shake_at(gt)
        c.translate(W / 2 + sx, H / 2 + sy)
        c.rotate(rot)
        c.scale(z, z)
        c.translate(-fx, -fy)
    R.SCENES[idx](c, t, d)
    c.restore()
    if blur > 0:
        c.restore()


def render_frame(gt, arr):
    surf = skia.Surface(arr)
    idx, t = scene_at(gt)
    with surf as c:
        c.clear(skia.ColorBLACK)
        blur = slide = 0.0
        if idx + 1 < len(S) and (idx + 1) in WHIPS and S[idx + 1] - gt < WHIP_T:
            u = 1 - (S[idx + 1] - gt) / WHIP_T
            blur, slide = 70 * u, -260 * u * u
        if idx in WHIPS and t < WHIP_T:
            u = 1 - t / WHIP_T
            blur, slide = 70 * u, 260 * u * u
        draw_scene(c, idx, t, gt, blur, slide)
        if idx in FLASH and t < 0.28:
            c.drawRect(skia.Rect.MakeWH(W, H), fill(FLASH[idx], 255 * (1 - t / 0.28) ** 1.5))
        if idx < 10:
            overlays(c, idx, t, D[idx], gt)
            caption(c, gt)
            R.logo_badge(c)
        # fade out at the very end
        if gt > TM["total"] - 0.3:
            c.drawRect(skia.Rect.MakeWH(W, H), fill((0, 0, 0), 255 * seg(gt, TM["total"] - 0.3, TM["total"])))
    return arr


def render_chunk(args):
    f0, f1, out = args
    proc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}",
                             "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "slow", "-crf", "18",
                             "-pix_fmt", "yuv420p", out], stdin=subprocess.PIPE)
    arr = np.zeros((H, W, 4), dtype=np.uint8)
    for f in range(f0, f1):
        render_frame(f / FPS, arr)
        proc.stdin.write(arr.tobytes())
    proc.stdin.close()
    proc.wait()
    return out


# ------------------------------------------------------------------ audio
def load_audio(path):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).astype(np.float64)


def add(buf, sig, at, gain=1.0):
    i = int(at * SR)
    if i < 0:
        sig, i = sig[-i:], 0
    j = min(len(buf), i + len(sig))
    if j > i:
        buf[i:j] += sig[: j - i] * gain


def kick(vel=1.0):
    n = int(SR * 0.45)
    t = np.arange(n) / SR
    f = 45 + 110 * np.exp(-t * 28)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 7) * vel


def clap(vel=1.0, seed=0):
    n = int(SR * 0.25)
    t = np.arange(n) / SR
    rng = np.random.default_rng(seed)
    x = rng.normal(0, 1, n)
    x = x - np.convolve(x, np.ones(8) / 8, mode="same")  # crude high-pass
    env = np.exp(-t * 22) + 0.6 * np.exp(-np.maximum(0, t - 0.012) * 30) * (t > 0.012)
    return x * env * 0.35 * vel


def hat(vel=1.0, seed=0):
    n = int(SR * 0.06)
    rng = np.random.default_rng(seed + 99)
    x = rng.normal(0, 1, n)
    x = x - np.convolve(x, np.ones(4) / 4, mode="same")
    return x * np.exp(-np.arange(n) / SR * 70) * 0.18 * vel


def riser(dur):
    n = int(SR * dur)
    t = np.arange(n) / SR
    rng = np.random.default_rng(3)
    x = rng.normal(0, 1, n)
    k = np.linspace(40, 3, n).astype(int)
    out = np.empty(n)
    cs = np.cumsum(np.concatenate([[0], x]))
    for i in range(n):  # moving average with shrinking window = rising filter
        a = max(0, i - k[i])
        out[i] = (cs[i + 1] - cs[a]) / (i + 1 - a)
    tone = np.sin(2 * np.pi * np.cumsum(np.linspace(200, 900, n)) / SR) * 0.15
    return (out * 0.5 + tone) * (t / dur) ** 2


def make_music(total):
    from build_music import piano, pad, note_freq, reverb, flute
    buf = np.zeros(int(SR * (total + 3)))
    hope = S[5]
    # --- tension (sad) part: heartbeat-style kicks + low drone + sparse minor piano
    bpm = 92
    beat = 60 / bpm
    t = 0.0
    sad = [["A2", "E3", "C4"], ["F2", "C3", "A3"], ["C3", "G3", "E4"], ["E2", "B2", "G3"]]
    bar = 0
    while t < hope - 1.6:
        ch = sad[bar % 4]
        add(buf, pad([note_freq(n) for n in ch], beat * 4 + 1.0, 0.55), t)
        for k in range(4):
            add(buf, piano(note_freq(ch[k % 3]) * 2, 2.5, 0.28), t + k * beat)
        add(buf, kick(0.7), t)
        add(buf, kick(0.45), t + beat * 0.35)
        add(buf, kick(0.7), t + beat * 2)
        add(buf, kick(0.45), t + beat * 2.35)
        t += beat * 4
        bar += 1
    add(buf, riser(1.6), hope - 1.6, 0.5)
    # --- hope part: driving piano eighths + kick/clap/hats
    bpm = 104
    beat = 60 / bpm
    prog = [["C3", "G3", "C4", "E4"], ["G2", "D3", "B3", "D4"], ["A2", "E3", "C4", "E4"], ["F2", "C3", "A3", "C4"]]
    t = hope
    bar = 0
    end_at = S[10]
    while t < end_at:
        ch = prog[bar % 4]
        add(buf, pad([note_freq(n) for n in ch[1:]], beat * 4 + 1.0, 0.6), t)
        add(buf, piano(note_freq(ch[0]), 3.0, 0.5), t)
        for e in range(8):
            n = ch[1:][e % 3]
            add(buf, piano(note_freq(n) * (2 if e % 2 else 1), 1.5, 0.22), t + e * beat / 2)
        for b in range(4):
            add(buf, kick(0.9), t + b * beat)
            if b % 2:
                add(buf, clap(0.8, seed=bar * 4 + b), t + b * beat)
            add(buf, hat(1.0, seed=bar * 8 + b), t + b * beat + beat / 2)
        t += beat * 4
        bar += 1
    # flute hook over the happy part
    mel = [("E5", 1), ("G5", 1), ("A5", 1.5), ("G5", 0.5), ("E5", 1), ("D5", 1), ("C5", 1), ("D5", 1), ("E5", 2), ("G5", 2)]
    ft = S[7]
    for n, ln in mel:
        if ft > end_at:
            break
        add(buf, flute(note_freq(n), ln * beat * 1.05, 0.13), ft)
        ft += ln * beat
    for k, n in enumerate(["C3", "G3", "C4", "E4", "G4", "C5"]):
        add(buf, piano(note_freq(n), 3.5, 0.4), end_at + 0.05 + k * 0.06)
    buf = reverb(buf, secs=1.6, mix=0.22)[: int(SR * total)]
    buf[: int(SR * 0.05)] *= np.linspace(0, 1, int(SR * 0.05))
    return buf / (np.max(np.abs(buf)) + 1e-9)


def make_audio(total):
    voice = np.zeros(int(SR * total))
    vo = load_audio(os.path.join(EL, "full.mp3"))
    add(voice, vo, OFFSET)
    music = make_music(total)
    sfx = np.zeros_like(voice)

    def fx(name, at, g):
        add(sfx, load_audio(os.path.join(EL, f"sfx_{name}.mp3")), at, g)

    fx("boom", 0.02, 0.9)
    fx("heartbeat", S[3] + 0.1, 0.6)
    for i in WHIPS:
        fx("whoosh", S[i] - 0.25, 0.55)
    fx("whoosh", S[1] - 0.15, 0.35)
    for wi in (5, 7, 9):
        fx("pop", word_time(1, wi) - 0.05, 0.6)
    fx("pour", S[2] + D[2] * 0.36, 0.7)
    fx("boom", S[2] + D[2] * 0.46, 0.45)
    fx("thud", S[3] + 0.3, 0.8)
    fx("pop", S[4] + 0.25, 0.4)
    fx("pop", word_time(4, 6) - 0.02, 0.4)
    fx("shimmer", S[5] - 0.05, 0.5)
    fx("sprinkle", S[5] + D[5] * 0.3, 0.7)
    fx("shimmer", S[6] + D[6] * 0.35, 0.65)
    fx("pop", S[7] + 0.15, 0.4)
    fx("pop", word_time(7, 4) - 0.02, 0.4)
    for k in range(3):
        fx("pop", S[8] + D[8] * (0.1 + k * 0.12), 0.55)
    fx("thud", S[9] + 0.25, 0.6)
    fx("pop", word_time(9, 9) - 0.1, 0.6)
    fx("whoosh", S[10] - 0.2, 0.5)
    fx("shimmer", S[10] + 0.1, 0.45)

    env = np.abs(voice)
    k = int(SR * 0.08)
    env = np.convolve(env, np.ones(k) / k, mode="same")
    duck = np.clip(env / 0.05, 0, 1)
    k2 = int(SR * 0.25)
    duck = np.convolve(duck, np.ones(k2) / k2, mode="same")
    tl = np.arange(len(voice)) / SR
    mbase = np.where(tl < S[5], 0.30, 0.40)
    mix = voice * 1.0 + music * mbase * (1 - 0.5 * duck) + sfx * 0.6
    mix /= max(1.0, np.max(np.abs(mix)) / 0.97)
    out = os.path.join(BUILD, "reel_mix.wav")
    import soundfile as sf
    sf.write(out, mix, SR)
    return out


def main():
    total = TM["total"]
    print("scene starts:", [round(s, 2) for s in S], "total", round(total, 2))
    nf = int(round(total * FPS))
    workers = os.cpu_count() or 4
    step = math.ceil(nf / workers)
    jobs = [(a, min(nf, a + step), os.path.join(BUILD, f"chunk_{i:02d}.mp4")) for i, a in enumerate(range(0, nf, step))]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        list(ex.map(render_chunk, jobs))
    lst = os.path.join(BUILD, "chunks.txt")
    open(lst, "w").write("".join(f"file '{j[2]}'\n" for j in jobs))
    silent = os.path.join(BUILD, "reel_silent.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", silent], check=True)
    wav = make_audio(total)
    final = os.path.join(HERE, "Mitti_ki_Awaaz_FAST_9x16.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", silent, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "192k", "-af", "loudnorm=I=-14:TP=-1.0:LRA=9", "-ar", "48000", "-shortest",
                    "-movflags", "+faststart", final], check=True)
    print("done:", final)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "still":
        from PIL import Image
        arr = np.zeros((H, W, 4), dtype=np.uint8)
        for gt in sys.argv[3:]:
            render_frame(float(gt), arr)
            Image.fromarray(arr[:, :, :3].copy()).save(os.path.join(sys.argv[2], f"g{float(gt):05.2f}.png"))
    else:
        main()
