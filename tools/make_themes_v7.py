"""Седьмая волна: 10 особенно красивых тем — 5 альбомных и 5 портретных.

Фоны рисуются процедурно (шум, градиенты, свечение, боке), «матовое стекло» под карточками
запекается в картинку фона: размытие того, что под карточкой, лёгкий белый налёт, тонкая рамка
и тень. Шрифты — Manrope, Playfair Display, Unbounded (OFL, лежат в assets/fonts).

Запуск: python tools/make_themes_v7.py [ид ...] [--preview]
"""
from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "themes"
PREVIEW = "--preview" in sys.argv
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from make_themes_v3 import ALERT, ARC, BAR, ICON, RECT, T, _ids  # noqa: E402
from make_themes_v4 import F, FPS, LOW, calm, game  # noqa: E402
from turmon.theme.model import Theme  # noqa: E402
from turmon.theme.render import Renderer  # noqa: E402
from turmon.theme.sources import sample_values  # noqa: E402

XL, LT, MD, BD, XB = "Manrope-ExtraLight", "Manrope-Light", "Manrope-Medium", "Manrope-Bold", "Manrope-ExtraBold"
PF, PFB = "PlayfairDisplay-Regular", "PlayfairDisplay-Bold"
UL, UB = "Unbounded-Light", "Unbounded-Bold"
K = 2  # фоны рисуем вдвое крупнее и уменьшаем — края мягче


# ================================================================== инструменты для фонов
def grad(size, stops, vertical=True):
    """Градиент по нескольким точкам: stops = [(0..1, (r,g,b)), …]."""
    w, h = size
    n = h if vertical else w
    t = np.linspace(0, 1, n)
    col = np.zeros((n, 3))
    for i in range(3):
        col[:, i] = np.interp(t, [s[0] for s in stops], [s[1][i] for s in stops])
    arr = np.repeat(col[:, None, :], w, axis=1) if vertical else np.repeat(col[None, :, :], h, axis=0)
    return Image.fromarray(arr.clip(0, 255).astype("uint8"))


def noise(size, scale, seed, octaves=4, persistence=0.55):
    """Плавный шум 0…1 (fbm из растянутых случайных сеток)."""
    w, h = size
    rnd = np.random.default_rng(seed)
    acc = np.zeros((h, w))
    amp, tot = 1.0, 0.0
    for o in range(octaves):
        cells = max(2, int(scale * 2 ** o))
        small = Image.fromarray((rnd.random((cells, cells)) * 255).astype("uint8"))
        acc += np.asarray(small.resize((w, h), Image.BICUBIC), float) / 255 * amp
        tot += amp
        amp *= persistence
    acc /= tot
    return (acc - acc.min()) / (np.ptp(acc) or 1)


def tint(arr01, color):
    a = np.clip(arr01, 0, 1)[..., None]
    return (a * np.array(color, float)[None, None, :])


def add(img, layer_arr):
    a = np.asarray(img, float) + layer_arr
    return Image.fromarray(a.clip(0, 255).astype("uint8"))


def glow(img, xy, r, color, strength=1.0, blur=None):
    lay = Image.new("RGB", img.size)
    ImageDraw.Draw(lay).ellipse((xy[0] - r, xy[1] - r, xy[0] + r, xy[1] + r), fill=color)
    lay = lay.filter(ImageFilter.GaussianBlur(blur or r * 0.8))
    return add(img, np.asarray(lay, float) * strength)


def stars(img, n, seed, area=None, bright=255):
    d = ImageDraw.Draw(img)
    rnd = random.Random(seed)
    w, h = img.size
    x0, y0, x1, y1 = area or (0, 0, w, h)
    for _ in range(n):
        x, y = rnd.uniform(x0, x1), rnd.uniform(y0, y1)
        b = int(bright * rnd.random() ** 2.2)
        r = rnd.random()
        if r > 0.985:
            d.ellipse((x - 2.4, y - 2.4, x + 2.4, y + 2.4), fill=(b, b, min(255, b + 20)))
        else:
            d.point((x, y), fill=(b, b, min(255, b + 20)))
    return img


def rounded_mask(size, box, r):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rounded_rectangle(box, r, fill=255)
    return m


def glass(img, box, r=20, blur=22, white=24, border=70, shadow=90, top=True, dark=0):
    """«Матовое стекло»: тень, размытая подложка, белый налёт, блик сверху и тонкая рамка."""
    x0, y0, x1, y1 = [v * K for v in box]
    r *= K
    if shadow:
        sh = Image.new("L", img.size, 0)
        ImageDraw.Draw(sh).rounded_rectangle((x0, y0 + 10 * K, x1, y1 + 14 * K), r, fill=shadow)
        sh = sh.filter(ImageFilter.GaussianBlur(14 * K))
        img = Image.composite(Image.new("RGB", img.size, (0, 0, 0)), img, sh)
    m = rounded_mask(img.size, (x0, y0, x1, y1), r)
    blurred = img.filter(ImageFilter.GaussianBlur(blur * K))
    frost = Image.blend(blurred, Image.new("RGB", img.size, (255, 255, 255)), white / 255)
    if dark:
        frost = Image.blend(frost, Image.new("RGB", img.size, (0, 0, 0)), dark / 255)
    img = Image.composite(frost, img, m)
    if top:  # мягкий блик в верхней части стекла
        hl = Image.new("L", img.size, 0)
        hd = ImageDraw.Draw(hl)
        for i in range(int((y1 - y0) * 0.45)):
            a = int(26 * (1 - i / ((y1 - y0) * 0.45)) ** 2)
            hd.line((x0, y0 + i, x1, y0 + i), fill=a)
        hl = ImageChops.multiply(hl, m)
        img = Image.composite(Image.new("RGB", img.size, (255, 255, 255)), img, hl)
    bd = Image.new("L", img.size, 0)
    ImageDraw.Draw(bd).rounded_rectangle((x0, y0, x1, y1), r, outline=border, width=K)
    return Image.composite(Image.new("RGB", img.size, (255, 255, 255)), img, bd)


def finish(img, size):
    return img.resize(size, Image.LANCZOS)


def S(size):
    return size[0] * K, size[1] * K


# ================================================================== АЛЬБОМНЫЕ
def bg_aurora(size):
    w, h = S(size)
    img = grad((w, h), [(0, (6, 10, 30)), (0.55, (10, 30, 60)), (1, (14, 40, 58))])
    stars(img, 380, 4, (0, 0, w, h * 0.7), 230)
    # завесы сияния: полосы шума по горизонтали, вытянутые по вертикали
    n = noise((w, h), 3, 11, 5)
    bands = noise((w, 8), 6, 12, 3)
    curtain = np.repeat(np.asarray(Image.fromarray((bands * 255).astype("uint8")).resize((w, h), Image.BICUBIC),
                                   float)[..., None], 1, axis=2)[..., 0] / 255
    yy = np.linspace(0, 1, h)[:, None]
    center = 0.26 + 0.10 * np.sin(np.linspace(0, 5, w))[None, :]
    shape = np.exp(-((yy - center) ** 2) / 0.03) * np.clip((yy - center + 0.25) * 3, 0, 1)
    a = np.clip(curtain ** 1.6 * 2.6 * shape * (0.55 + 0.7 * n), 0, 1.4)
    green = tint(a, (40, 255, 170)) * 1.1
    top = np.exp(-((yy - center + 0.12) ** 2) / 0.02)
    violet = tint(np.clip(top * curtain ** 2 * (0.4 + np.roll(n, 80, axis=1)), 0, 1) * 1.3, (170, 80, 255)) * 0.8
    img = add(img, green + violet)
    img = img.filter(ImageFilter.GaussianBlur(1.2 * K))
    # горы: два силуэта
    d = ImageDraw.Draw(img)
    rnd = random.Random(5)
    for layer, (col, base, amp) in enumerate((((16, 26, 40), 0.70, 0.12), ((6, 10, 18), 0.82, 0.10))):
        pts = [(0, h)]
        x = 0
        y = h * base
        while x <= w:
            pts.append((x, y))
            x += rnd.uniform(18, 46) * K
            y = h * base - h * amp * (0.4 + 0.6 * abs(math.sin(x / (90 * K) + layer)))
        pts += [(w, h)]
        d.polygon(pts, fill=col)
    img = finish(img, size)
    img = img.resize(S(size), Image.BICUBIC)
    img = glass(img, (16, 100, 236, 304), 22)
    img = glass(img, (244, 100, 464, 304), 22)
    return finish(img, size)


def l_aurora():
    wht, soft, acc = "#FFFFFF", "#CFE9F2", "#5CFFC0"
    w = [T(18, 4, "{time.hm}", 60, wht, XL, shadow=True, shadow_color="#00000066"),
         T(22, 74, "{date.weekday}, {date.long}", 12, soft, MD),
         T(462, 18, "{weather.temp:.0f}°", 30, wht, LT, "right"),
         T(462, 56, "{weather.city}", 11, soft, MD, "right")]
    for x, lbl, t, l, extra, mem, memsrc, memv in (
            (16, "ПРОЦЕССОР", "cpu.temp", "cpu.load", "{cpu.freq:.1f} ГГц", "ПАМЯТЬ", "ram.load", "{ram.load:.0f}% · {ram.used:.1f} ГБ"),
            (244, "ВИДЕОКАРТА", "gpu.temp", "gpu.load", "{gpu.power:.0f} Вт", "ВИДЕОПАМЯТЬ", "gpu.mem_load", "{gpu.mem_load:.0f}% · {gpu.mem_used:.1f} ГБ")):
        w += [T(x + 18, 114, lbl, 11, soft, XB),
              T(x + 202, 114, extra, 11, soft, MD, "right"),
              T(x + 12, 124, "{%s:.0f}°" % t, 72, wht, XL, **ALERT(85, "#FF8A80")),
              T(x + 18, 214, "загрузка", 11, soft, MD), T(x + 202, 210, "{%s:.0f}%%" % l, 15, wht, BD, "right", **ALERT(90, "#FF8A80")),
              BAR(x + 18, 234, 184, 5, l, acc, "#FFFFFF22", "#7CC8FF", radius=3, **ALERT(90, "#FF8A80"))]
        items = [T(x + 18, 252, mem, 11, soft, MD), T(x + 202, 248, memv, 13, wht, BD, "right", **ALERT(90, "#FF8A80")),
                 BAR(x + 18, 272, 184, 5, memsrc, "#B08CFF", "#FFFFFF22", "#FF8AD8", radius=3, **ALERT(90, "#FF8A80"))]
        if memsrc == "gpu.mem_load":
            items = [calm(i) for i in items] + [game(T(x + 18, 252, "FPS в игре", 11, soft, MD)),
                                                game(T(x + 202, 248, F + " · 1% " + LOW, 13, wht, BD, "right")),
                                                game(BAR(x + 18, 272, 184, 5, FPS, "#FFD580", "#FFFFFF22", "#FF8AD8",
                                                         radius=3, max=144.0))]
        w += items
    return w


def bg_liquid(size):
    w, h = S(size)
    img = Image.new("RGB", (w, h), (28, 10, 52))
    for (x, y, r, col, s) in ((0.15, 0.2, 0.45, (255, 60, 160), 0.9), (0.85, 0.15, 0.40, (255, 150, 60), 0.85),
                              (0.7, 0.85, 0.5, (60, 120, 255), 0.9), (0.25, 0.9, 0.35, (150, 60, 255), 0.9),
                              (0.5, 0.5, 0.25, (255, 90, 120), 0.5)):
        img = glow(img, (x * w, y * h), r * w * 0.5, col, s, blur=r * w * 0.35)
    n = noise((w, h), 2, 21, 3)
    img = add(img, tint(n, (40, 20, 60)) - 20)
    img = finish(img, size).resize(S(size), Image.BICUBIC)
    for box in ((16, 72, 236, 188), (244, 72, 464, 188), (16, 196, 236, 312), (244, 196, 464, 312)):
        img = glass(img, box, 22, white=30)
    return finish(img, size)


def l_liquid():
    wht, soft = "#FFFFFF", "#FFE3F3"
    w = [T(18, 8, "{time.hm}", 46, wht, UL), T(464, 14, "{date.weekday}", 13, wht, BD, "right"),
         T(464, 34, "{date.long} · {weather.temp:.0f}°", 12, soft, MD, "right")]
    tiles = (((16, 72), "ПРОЦЕССОР", "cpu.load", "{cpu.temp:.0f}°", "cpu.temp", "загрузка {cpu.load:.0f}%", "#FF6FB5", "#FFB347", 85),
             ((244, 72), "ВИДЕОКАРТА", "gpu.load", "{gpu.temp:.0f}°", "gpu.temp", "загрузка {gpu.load:.0f}%", "#FFB347", "#FF6F6F", 85),
             ((16, 196), "ПАМЯТЬ", "ram.load", "{ram.used:.1f}", "ram.load", "ГБ из {ram.total:.0f}", "#7CB8FF", "#C38BFF", 1e9),
             ((244, 196), "ВИДЕОПАМЯТЬ", "gpu.mem_load", "{gpu.mem_used:.1f}", "gpu.mem_load", "ГБ занято", "#C38BFF", "#FF6FB5", 1e9))
    for (x, y), lbl, ring, big, bsrc, sub, c1, c2, al in tiles:
        items = [ARC(x + 16, y + 14, 88, ring, c1, th=9, start=-135, sweep=270, bg="#FFFFFF26", color2=c2,
                     **ALERT(90, "#FF4D4D")),
                 T(x + 60, y + 44, "{%s:.0f}%%" % ring, 15, wht, BD, "center"),
                 T(x + 118, y + 16, lbl, 10, soft, XB),
                 T(x + 114, y + 30, big, 40, wht, LT, **(ALERT(al, "#FFE14D") if al < 1e8 else {})),
                 T(x + 118, y + 86, sub, 11, soft, MD, width=96, clip=True)]
        if ring == "gpu.mem_load":
            items = [calm(i) for i in items] + [
                game(ARC(x + 16, y + 14, 88, FPS, "#FFE14D", th=9, start=-135, sweep=270, bg="#FFFFFF26", color2="#FF6FB5", max=144.0)),
                game(T(x + 60, y + 44, "FPS", 13, wht, BD, "center")), game(T(x + 118, y + 16, "ИГРА", 10, soft, XB)),
                game(T(x + 114, y + 30, F, 40, wht, LT)), game(T(x + 118, y + 86, "1% low " + LOW, 11, soft, MD))]
        w += items
    return w


def bg_marble(size):
    w, h = S(size)
    xx = np.linspace(0, 1, w)[None, :]
    yy = np.linspace(0, 1, h)[:, None]
    warp1 = noise((w, h), 1.2, 31, 2, 0.5)
    warp2 = noise((w, h), 2.2, 34, 3, 0.5)
    smoke = noise((w, h), 1.4, 32, 5, 0.6)
    grain = noise((w, h), 30, 35, 1)
    # 3 длинные главные жилы по диагонали + тонкие ответвления
    ph = (xx * 1.3 + yy * 0.8) * 2 + warp1 * 1.6 + warp2 * 0.35
    d_main = np.minimum(ph % 1.0, 1 - ph % 1.0)        # расстояние до жилы
    vein = np.exp(-(d_main ** 2) / 0.00025) * (0.55 + 0.45 * warp2) + np.exp(-(d_main ** 2) / 0.004) * 0.18
    ph2 = (xx * 3.1 - yy * 1.7) * 2 + warp2 * 2.2 + smoke * 0.8
    d2 = np.minimum(ph2 % 1.0, 1 - ph2 % 1.0)
    vein += np.exp(-(d2 ** 2) / 0.00006) * 0.32 * (smoke > 0.42)
    base = 8 + smoke * 18 + grain * 4
    arr = np.stack([base + vein * 120, base + vein * 114, base * 1.05 + vein * 104], -1)
    img = Image.fromarray(arr.clip(0, 255).astype("uint8")).filter(ImageFilter.GaussianBlur(0.7 * K))
    d = ImageDraw.Draw(img)
    gold = (214, 178, 110)
    for inset, wd in ((12, 2), (18, 1)):
        d.rounded_rectangle((inset * K, inset * K, w - inset * K, h - inset * K), 6 * K, outline=gold, width=wd * K)
    d.line((240 * K, 96 * K, 240 * K, 214 * K), fill=gold, width=K)
    for x in (150, 330):  # ромбики-орнамент
        cx, cy = x * K, 64 * K
        d.polygon([(cx, cy - 4 * K), (cx + 4 * K, cy), (cx, cy + 4 * K), (cx - 4 * K, cy)], fill=gold)
    d.line((60 * K, 64 * K, 140 * K, 64 * K), fill=gold, width=K)
    d.line((340 * K, 64 * K, 420 * K, 64 * K), fill=gold, width=K)
    shade = Image.new("L", img.size, 0)
    ImageDraw.Draw(shade).ellipse((60 * K, 60 * K, 420 * K, 260 * K), fill=110)
    img = Image.composite(Image.new("RGB", img.size, (6, 5, 4)), img, shade.filter(ImageFilter.GaussianBlur(50 * K)))
    img = glow(img, (240 * K, 150 * K), 200 * K, (40, 30, 10), 0.4)
    return finish(img, size)


def l_marble():
    gold, champ, ivory = "#D9B56E", "#F1DDB0", "#EFE8DA"
    w = [T(240, 34, "{time.hm}", 40, champ, PF, "center", shadow=True, shadow_color="#00000099"),
         T(240, 80, "{date.weekday} · {date.long}", 11, gold, MD, "center")]
    for cx, lbl, t, l in ((132, "ПРОЦЕССОР", "cpu.temp", "cpu.load"), (348, "ВИДЕОКАРТА", "gpu.temp", "gpu.load")):
        w += [T(cx, 100, lbl, 11, gold, XB, "center"),
              T(cx, 112, "{%s:.0f}°" % t, 70, ivory, PF, "center", shadow=True, shadow_color="#000000AA",
                **ALERT(85, "#FF8A6B")),
              T(cx, 198, "нагрузка {%s:.0f}%%" % l, 12, champ, MD, "center", **ALERT(90, "#FF8A6B"))]
    rows = (("ПАМЯТЬ", "ram.load", "{ram.load:.0f}%"), ("ВИДЕОПАМЯТЬ", "gpu.mem_load", "{gpu.mem_load:.0f}%"))
    for i, (lbl, src, v) in enumerate(rows):
        x = 40 + i * 212
        items = [T(x, 236, lbl, 10, gold, XB), T(x + 188, 232, v, 15, ivory, PFB, "right", **ALERT(90, "#FF8A6B")),
                 BAR(x, 258, 188, 3, src, gold, "#FFFFFF1A", "#F7E2B0", **ALERT(90, "#FF8A6B"))]
        if src == "gpu.mem_load":
            items = [calm(it) for it in items] + [game(T(x, 236, "КАДРЫ В СЕКУНДУ", 10, gold, XB)),
                                                  game(T(x + 188, 232, F, 15, ivory, PFB, "right")),
                                                  game(BAR(x, 258, 188, 3, FPS, gold, "#FFFFFF1A", "#F7E2B0", max=144.0))]
        w += items
    w.append(T(240, 278, "{weather.city} · {weather.temp:.0f}°", 10, gold + "CC", MD, "center"))
    return w


def bg_nebula(size):
    w, h = S(size)
    img = Image.new("RGB", (w, h), (3, 3, 10))
    n1, n2, n3 = noise((w, h), 2, 41, 6, 0.6), noise((w, h), 3, 42, 5), noise((w, h), 1.5, 43, 5)
    cloud = np.clip((n1 - 0.35) * 2.2, 0, 1) ** 1.6
    layer = tint(cloud * n2, (210, 60, 200)) + tint(cloud * (1 - n2), (40, 110, 255)) + tint(np.clip(n3 - 0.55, 0, 1) * 2.4, (40, 220, 210)) * 0.6
    img = add(img, layer * 0.85)
    img = img.filter(ImageFilter.GaussianBlur(1.5 * K))
    stars(img, 700, 7, None, 255)
    for (x, y) in ((0.62, 0.22), (0.18, 0.62), (0.9, 0.5)):
        img = glow(img, (x * w, y * h), 18 * K, (200, 220, 255), 0.9)
        img = glow(img, (x * w, y * h), 3 * K, (255, 255, 255), 1.0, blur=2 * K)
    # планета справа внизу с атмосферой
    px, py, pr = 0.86 * w, 1.18 * h, 0.42 * h
    img = glow(img, (px, py), pr * 1.08, (60, 140, 255), 0.9, blur=24 * K)
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).ellipse((px - pr, py - pr, px + pr, py + pr), fill=255)
    planet = grad((w, h), [(0, (20, 40, 90)), (0.75, (10, 16, 40)), (1, (6, 8, 20))])
    pn = noise((w, h), 6, 44, 3)
    planet = add(planet, tint(pn, (30, 50, 90)) * 0.5)
    img = Image.composite(planet, img, m)
    rim = Image.new("L", (w, h), 0)
    ImageDraw.Draw(rim).ellipse((px - pr, py - pr, px + pr, py + pr), outline=255, width=3 * K)
    img = Image.composite(Image.new("RGB", (w, h), (140, 200, 255)), img, rim.filter(ImageFilter.GaussianBlur(2 * K)))
    return finish(img, size)


def l_nebula():
    wht, soft, cy = "#FFFFFF", "#C9D6FF", "#8FD8FF"
    sh = dict(shadow=True, shadow_color="#5A7CFF99")
    w = [T(24, 18, "ПРОЦЕССОР", 11, soft, XB), T(20, 30, "{cpu.temp:.0f}°", 84, wht, XL, **sh, **ALERT(85, "#FF9AA8")),
         T(24, 128, "нагрузка {cpu.load:.0f}% · {cpu.freq:.1f} ГГц", 12, soft, MD),
         T(220, 18, "ВИДЕОКАРТА", 11, soft, XB), T(216, 30, "{gpu.temp:.0f}°", 84, wht, XL, **sh, **ALERT(85, "#FF9AA8")),
         T(220, 128, "нагрузка {gpu.load:.0f}% · {gpu.power:.0f} Вт", 12, soft, MD)]
    rows = (("ПАМЯТЬ", "ram.load", "{ram.load:.0f}% · {ram.used:.1f} ГБ", "#D78BFF"),
            ("ВИДЕОПАМЯТЬ", "gpu.mem_load", "{gpu.mem_load:.0f}% · {gpu.mem_used:.1f} ГБ", cy))
    for i, (lbl, src, v, col) in enumerate(rows):
        y = 186 + i * 50
        items = [T(24, y, lbl, 10, soft, XB), T(300, y - 2, v, 13, wht, BD, "right", **ALERT(90, "#FF9AA8")),
                 BAR(24, y + 20, 276, 4, src, col, "#FFFFFF1C", "#FFFFFF", radius=2, **ALERT(90, "#FF9AA8"))]
        if src == "gpu.mem_load":
            items = [calm(it) for it in items] + [game(T(24, y, "FPS В ИГРЕ", 10, soft, XB)),
                                                  game(T(300, y - 2, F + " · 1% " + LOW, 13, wht, BD, "right")),
                                                  game(BAR(24, y + 20, 276, 4, FPS, "#FFD580", "#FFFFFF1C", "#FFFFFF", radius=2, max=144.0))]
        w += items
    w += [T(452, 236, "{time.hm}", 34, wht, LT, "right", **sh), T(452, 278, "{date.weekday_short}, {date.short}", 11, soft, MD, "right")]
    return w


def bg_bokeh(size):
    w, h = S(size)
    img = grad((w, h), [(0, (14, 10, 34)), (0.6, (28, 14, 52)), (1, (10, 8, 22))])
    rnd = random.Random(9)
    lay = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(lay)
    for _ in range(70):
        x, y = rnd.uniform(0, w), rnd.uniform(0.15 * h, 0.75 * h)
        r = rnd.uniform(6, 26) * K
        col = rnd.choice(((255, 170, 80), (255, 110, 150), (110, 170, 255), (255, 220, 140), (190, 120, 255)))
        a = rnd.uniform(0.25, 0.7)
        c = tuple(int(v * a) for v in col)
        d.ellipse((x - r, y - r, x + r, y + r), fill=c)
        d.ellipse((x - r, y - r, x + r, y + r), outline=tuple(min(255, int(v * a * 1.4)) for v in col), width=max(1, int(r / 10)))
    lay = lay.filter(ImageFilter.GaussianBlur(2.5 * K))
    img = add(img, np.asarray(lay, float))
    img = glow(img, (w * 0.5, h * 0.95), w * 0.5, (60, 30, 90), 0.8)
    img = finish(img, size).resize(S(size), Image.BICUBIC)
    img = glass(img, (16, 196, 464, 306), 24, white=20, dark=40)
    return finish(img, size)


def l_bokeh():
    wht, soft, warm = "#FFFFFF", "#F2DCEB", "#FFC27A"
    sh = dict(shadow=True, shadow_color="#00000088")
    w = [T(22, 14, "{time.hm} · {date.weekday_short}", 13, soft, BD),
         T(458, 14, "{weather.temp:.0f}° {weather.city}", 13, soft, MD, "right"),
         T(120, 44, "{cpu.temp:.0f}°", 74, wht, UL, "center", **sh, **ALERT(85, "#FF8A8A")),
         T(120, 146, "ПРОЦЕССОР", 11, warm, XB, "center"),
         T(360, 44, "{gpu.temp:.0f}°", 74, wht, UL, "center", **sh, **ALERT(85, "#FF8A8A")),
         T(360, 146, "ВИДЕОКАРТА", 11, warm, XB, "center")]
    cols = (("ЦП", "cpu.load", "{cpu.load:.0f}%"), ("ГП", "gpu.load", "{gpu.load:.0f}%"),
            ("ОЗУ", "ram.load", "{ram.load:.0f}%"), ("VRAM", "gpu.mem_load", "{gpu.mem_load:.0f}%"))
    for i, (lbl, src, v) in enumerate(cols):
        x = 36 + i * 108
        items = [T(x, 210, lbl, 11, soft, XB), T(x, 226, v, 30, wht, LT, **ALERT(90, "#FF8A8A")),
                 BAR(x, 278, 84, 4, src, warm, "#FFFFFF22", "#FF7AB8", radius=2, **ALERT(90, "#FF8A8A"))]
        if src == "gpu.mem_load":
            items = [calm(it) for it in items] + [game(T(x, 210, "FPS", 11, soft, XB)), game(T(x, 226, F, 30, wht, LT)),
                                                  game(BAR(x, 278, 84, 4, FPS, warm, "#FFFFFF22", "#FF7AB8", radius=2, max=144.0))]
        w += items
    return w


# ================================================================== ПОРТРЕТНЫЕ
def bg_sunset(size):
    w, h = S(size)
    img = grad((w, h), [(0, (40, 20, 80)), (0.32, (190, 70, 120)), (0.5, (255, 140, 90)), (0.56, (255, 190, 120)),
                        (0.57, (60, 40, 90)), (1, (16, 12, 40))])
    img = glow(img, (w * 0.5, h * 0.53), 58 * K, (255, 210, 140), 1.0, blur=48 * K)
    d = ImageDraw.Draw(img)
    cx, cy, r = w * 0.5, h * 0.53, 46 * K
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 226, 170))
    d.rectangle((0, h * 0.565, w, h), fill=(40, 26, 70))
    sea = grad((w, int(h * 0.435) + 1), [(0, (120, 60, 110)), (0.35, (54, 34, 86)), (1, (14, 10, 34))])
    img.paste(sea, (0, int(h * 0.565)))
    rnd = random.Random(3)
    d = ImageDraw.Draw(img)
    for i in range(46):  # дорожка солнца на воде
        y = h * 0.57 + i * i * 0.09 * K
        if y > h:
            break
        hw = (18 + i * 1.5 + rnd.uniform(-6, 6)) * K
        d.line((cx - hw, y, cx + hw, y), fill=(255, 200, 140), width=max(1, int(K * (1.2 - i / 60))))
    img = img.filter(ImageFilter.GaussianBlur(0.8 * K))
    img = finish(img, size).resize(S(size), Image.BICUBIC)
    img = glass(img, (16, 132, 304, 300), 24, white=22)
    img = glass(img, (16, 312, 304, 466), 24, white=18, dark=30)
    return finish(img, size)


def p_sunset():
    wht, soft = "#FFFFFF", "#FFE6D8"
    w = [T(160, 12, "{time.hm}", 54, wht, UL, "center", shadow=True, shadow_color="#5A1E5088"),
         T(160, 86, "{date.weekday}, {date.long}", 12, soft, MD, "center")]
    for x, lbl, t, l in ((34, "ПРОЦЕССОР", "cpu.temp", "cpu.load"), (172, "ВИДЕОКАРТА", "gpu.temp", "gpu.load")):
        w += [T(x, 146, lbl, 10, soft, XB), T(x - 4, 158, "{%s:.0f}°" % t, 58, wht, XL, **ALERT(85, "#FFE14D")),
              T(x, 236, "нагрузка {%s:.0f}%%" % l, 11, soft, MD, **ALERT(90, "#FFE14D")),
              BAR(x, 258, 116, 4, l, "#FFD3A0", "#FFFFFF2A", "#FF8AA8", radius=2, **ALERT(90, "#FFE14D"))]
    w.append(RECT(160, 150, 1, 120, "#FFFFFF33"))
    for x, lbl, src, sub in ((34, "ПАМЯТЬ", "ram.load", "{ram.used:.1f} ГБ"), (172, "VRAM", "gpu.mem_load", "{gpu.mem_used:.1f} ГБ")):
        items = [ARC(x, 328, 70, src, "#FFB38A", th=7, start=0, sweep=360, bg="#FFFFFF22", color2="#FF7AA8", **ALERT(90, "#FFE14D")),
                 T(x + 35, 352, "{%s:.0f}%%" % src, 15, wht, BD, "center"),
                 T(x + 82, 340, lbl, 10, soft, XB, width=56), T(x + 82, 372, sub, 11, wht, MD)]
        items[2]["width"] = 0
        if src == "gpu.mem_load":
            items = [calm(it) for it in items] + [
                game(ARC(x, 328, 70, FPS, "#FFE14D", th=7, start=0, sweep=360, bg="#FFFFFF22", color2="#FF7AA8", max=144.0)),
                game(T(x + 35, 352, F, 15, wht, BD, "center")), game(T(x + 82, 340, "FPS", 10, soft, XB)),
                game(T(x + 82, 372, "1% " + LOW, 11, wht, MD))]
        w += items
    w += [T(34, 420, "↓ {net.down:speed}   ↑ {net.up:speed}", 11, soft, MD),
          T(286, 418, "{weather.temp:.0f}°", 22, wht, LT, "right"), T(34, 440, "{weather.city}", 11, soft, MD)]
    return w


def bg_sakura(size):
    w, h = S(size)
    img = grad((w, h), [(0, (252, 214, 228)), (0.5, (246, 230, 242)), (1, (214, 226, 250))])
    rnd = random.Random(14)
    lay = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(lay)
    for _ in range(60):  # лепестки-боке
        x, y = rnd.uniform(0, w), rnd.uniform(0, h)
        r = rnd.uniform(4, 18) * K
        c = rnd.choice(((255, 160, 196), (255, 196, 220), (255, 255, 255), (230, 170, 255)))
        a = rnd.uniform(0.25, 0.6)
        d.ellipse((x - r, y - r * 0.8, x + r, y + r * 0.8), fill=tuple(int(v * a) for v in c))
    lay = lay.filter(ImageFilter.GaussianBlur(3 * K))
    img = Image.fromarray(np.clip(np.asarray(img, float) * 0.86 + np.asarray(lay, float) * 0.5, 0, 255).astype("uint8"))
    # ветка сакуры сверху справа
    d = ImageDraw.Draw(img)
    pts = [(w * 1.02, h * 0.02), (w * 0.8, h * 0.06), (w * 0.62, h * 0.05), (w * 0.5, h * 0.09)]
    d.line(pts, fill=(110, 70, 80), width=4 * K, joint="curve")
    for i in range(26):
        t = rnd.random()
        x = w * (1.0 - 0.5 * t) + rnd.uniform(-16, 16) * K
        y = h * (0.03 + 0.06 * t) + rnd.uniform(-12, 14) * K
        r = rnd.uniform(4, 8) * K
        d.ellipse((x - r, y - r, x + r, y + r), fill=rnd.choice(((255, 182, 206), (255, 206, 222), (250, 160, 190))))
        d.ellipse((x - r * 0.25, y - r * 0.25, x + r * 0.25, y + r * 0.25), fill=(230, 110, 150))
    img = img.filter(ImageFilter.GaussianBlur(0.5 * K))
    img = finish(img, size).resize(S(size), Image.BICUBIC)
    for box in ((16, 112, 156, 278), (164, 112, 304, 278), (16, 290, 304, 466)):
        img = glass(img, box, 22, white=110, border=140, shadow=40)
    return finish(img, size)


def p_sakura():
    ink, soft, rose = "#4A2A3C", "#8A6378", "#E0507E"
    w = [T(22, 14, "{time.hm}", 56, ink, XL), T(24, 86, "{date.weekday}, {date.long}", 12, soft, MD)]
    for x, lbl, t, l in ((16, "ПРОЦЕССОР", "cpu.temp", "cpu.load"), (164, "ВИДЕОКАРТА", "gpu.temp", "gpu.load")):
        w += [T(x + 16, 126, lbl, 10, soft, XB), T(x + 12, 138, "{%s:.0f}°" % t, 54, ink, LT, **ALERT(85, rose)),
              T(x + 16, 216, "нагрузка", 11, soft, MD), T(x + 124, 212, "{%s:.0f}%%" % l, 15, ink, BD, "right", **ALERT(90, rose)),
              BAR(x + 16, 238, 108, 5, l, rose, "#4A2A3C14", "#B07CFF", radius=3, **ALERT(90, "#C2185B"))]
    rows = (("ПАМЯТЬ", "ram.load", "{ram.load:.0f}% · {ram.used:.1f} ГБ"), ("ВИДЕОПАМЯТЬ", "gpu.mem_load", "{gpu.mem_load:.0f}% · {gpu.mem_used:.1f} ГБ"),
            ("ДИСК", "disk.temp", "{disk.temp:.0f}°"))
    for i, (lbl, src, v) in enumerate(rows):
        y = 306 + i * 52
        rng = dict(min=20.0, max=80.0) if src == "disk.temp" else {}
        al = 68 if src == "disk.temp" else 90
        items = [T(34, y, lbl, 10, soft, XB), T(286, y - 2, v, 13, ink, BD, "right", **ALERT(al, rose)),
                 BAR(34, y + 20, 252, 5, src, "#F08AB0", "#4A2A3C14", "#B07CFF", radius=3, **rng, **ALERT(al, "#C2185B"))]
        if src == "disk.temp":
            items = [calm(it) for it in items] + [game(T(34, y, "FPS В ИГРЕ", 10, soft, XB)),
                                                  game(T(286, y - 2, F + " · 1% " + LOW, 13, ink, BD, "right")),
                                                  game(BAR(34, y + 20, 252, 5, FPS, "#F08AB0", "#4A2A3C14", "#B07CFF", radius=3, max=144.0))]
        w += items
    return w


def bg_ocean(size):
    w, h = S(size)
    img = grad((w, h), [(0, (20, 120, 150)), (0.35, (10, 70, 110)), (1, (4, 16, 40))])
    # лучи света сверху
    lay = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(lay)
    rnd = random.Random(6)
    for _ in range(9):
        x = rnd.uniform(-0.2, 1.1) * w
        wd = rnd.uniform(14, 40) * K
        d.polygon([(x, 0), (x + wd, 0), (x + wd * 3 + h * 0.25, h), (x + h * 0.25, h)], fill=rnd.randint(18, 46))
    lay = lay.filter(ImageFilter.GaussianBlur(10 * K))
    fade = Image.fromarray((np.linspace(1, 0, h)[:, None].repeat(w, 1) ** 1.3 * 255).astype("uint8"))
    lay = ImageChops.multiply(lay, fade)
    img = Image.composite(Image.new("RGB", (w, h), (170, 240, 255)), img, lay)
    # каустика у поверхности
    n = noise((w, h), 9, 61, 2)
    ridges = (1 - np.abs(n - 0.5) * 2) ** 30
    ridges *= (np.clip(1 - np.linspace(0, 1, h) / 0.3, 0, 1)[:, None] ** 2)
    img = add(img, tint(ridges, (150, 240, 255)) * 0.45)
    stars(img, 140, 62, (0, h * 0.2, w, h), 150)  # взвесь
    for _ in range(18):  # пузырьки
        x, y, r = rnd.uniform(0, w), rnd.uniform(h * 0.3, h), rnd.uniform(2, 7) * K
        ImageDraw.Draw(img).ellipse((x - r, y - r, x + r, y + r), outline=(170, 230, 255), width=K)
    img = finish(img, size).resize(S(size), Image.BICUBIC)
    img = glass(img, (16, 150, 304, 318), 24, white=26)
    img = glass(img, (16, 330, 304, 466), 24, white=18, dark=24)
    return finish(img, size)


def p_ocean():
    wht, soft, aq = "#FFFFFF", "#CFF4FF", "#7CF0FF"
    w = [T(160, 22, "{time.hm}", 58, wht, XL, "center", shadow=True, shadow_color="#00304899"),
         T(160, 98, "{date.weekday}, {date.long}", 12, soft, MD, "center"),
         T(20, 118, "{weather.temp:.0f}° · {weather.desc}", 11, soft, MD, "center", width=280, clip=True)]
    for x, lbl, t, l in ((34, "ПРОЦЕССОР", "cpu.temp", "cpu.load"), (172, "ВИДЕОКАРТА", "gpu.temp", "gpu.load")):
        w += [T(x, 166, lbl, 10, soft, XB), T(x - 4, 178, "{%s:.0f}°" % t, 60, wht, XL, **ALERT(85, "#FFB3A0")),
              ARC(x + 70, 262, 40, l, aq, th=5, start=0, sweep=360, bg="#FFFFFF22", color2="#7CA8FF", **ALERT(90, "#FFB3A0")),
              T(x, 264, "нагрузка", 10, soft, MD), T(x, 280, "{%s:.0f}%%" % l, 15, wht, BD, **ALERT(90, "#FFB3A0"))]
    w.append(RECT(160, 168, 1, 132, "#FFFFFF30"))
    rows = (("ПАМЯТЬ", "ram.load", "{ram.load:.0f}% · {ram.used:.1f} ГБ"), ("ВИДЕОПАМЯТЬ", "gpu.mem_load", "{gpu.mem_load:.0f}% · {gpu.mem_used:.1f} ГБ"))
    for i, (lbl, src, v) in enumerate(rows):
        y = 348 + i * 54
        items = [T(34, y, lbl, 10, soft, XB), T(286, y - 2, v, 13, wht, BD, "right", **ALERT(90, "#FFB3A0")),
                 BAR(34, y + 20, 252, 5, src, aq, "#FFFFFF22", "#7CA8FF", radius=3, **ALERT(90, "#FFB3A0"))]
        if src == "gpu.mem_load":
            items = [calm(it) for it in items] + [game(T(34, y, "FPS В ИГРЕ", 10, soft, XB)),
                                                  game(T(286, y - 2, F + " · 1% " + LOW, 13, wht, BD, "right")),
                                                  game(BAR(34, y + 20, 252, 5, FPS, "#FFE08A", "#FFFFFF22", "#7CA8FF", radius=3, max=144.0))]
        w += items
    return w


def bg_ribbons(size):
    w, h = S(size)
    img = grad((w, h), [(0, (6, 6, 14)), (1, (10, 6, 20))])
    lay = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(lay)
    for k in range(26):
        t = k / 25
        col = (int(40 + 215 * t), int(220 - 160 * t), int(255 - 30 * t))
        pts = []
        for i in range(0, w + 4, 4):
            x = i
            y = h * 0.52 + math.sin(i / (60 * K) + k * 0.16) * h * 0.09 + math.sin(i / (23 * K) - k * 0.3) * h * 0.02 \
                + (k - 12) * 2.2 * K
            pts.append((x, y))
        d.line(pts, fill=col, width=K)
    glow_l = lay.filter(ImageFilter.GaussianBlur(10 * K))
    img = add(img, np.asarray(glow_l, float) * 1.6 + np.asarray(lay, float) * 0.8)
    img = glow(img, (w * 0.5, h * 0.52), w * 0.6, (40, 10, 70), 0.5)
    return finish(img, size)


def p_ribbons():
    wht, soft, cy, mg = "#FFFFFF", "#B8C0DA", "#5CE1FF", "#FF5CC8"
    w = [T(160, 14, "{time.hm} · {date.weekday_short}", 13, soft, BD, "center"),
         T(24, 42, "ПРОЦЕССОР", 10, cy, XB), T(18, 54, "{cpu.temp:.0f}°", 88, wht, XL, **ALERT(85, "#FF8A8A")),
         T(24, 156, "нагрузка {cpu.load:.0f}% · {cpu.freq:.1f} ГГц", 11, soft, MD),
         T(296, 318, "ВИДЕОКАРТА", 10, mg, XB, "right"),
         T(302, 326, "{gpu.temp:.0f}°", 76, wht, XL, "right", **ALERT(85, "#FF8A8A")),
         T(296, 414, "нагрузка {gpu.load:.0f}% · {gpu.power:.0f} Вт", 11, soft, MD, "right")]
    items = [T(24, 440, "ОЗУ {ram.load:.0f}%", 12, wht, BD, **ALERT(90, "#FF8A8A")),
             BAR(24, 462, 126, 3, "ram.load", cy, "#FFFFFF1A", mg, radius=2, **ALERT(90, "#FF8A8A")),
             T(296, 440, "VRAM {gpu.mem_load:.0f}%", 12, wht, BD, "right", **ALERT(90, "#FF8A8A")),
             BAR(170, 462, 126, 3, "gpu.mem_load", mg, "#FFFFFF1A", cy, radius=2, **ALERT(90, "#FF8A8A"))]
    w += items[:2] + [calm(x) for x in items[2:]] + [game(T(296, 440, "FPS " + F, 12, "#FFD580", BD, "right")),
                                                     game(BAR(170, 462, 126, 3, FPS, "#FFD580", "#FFFFFF1A", mg, radius=2, max=144.0))]
    return w


def bg_forest(size):
    w, h = S(size)
    img = grad((w, h), [(0, (200, 214, 206)), (0.45, (150, 176, 170)), (1, (30, 50, 50))])
    img = glow(img, (w * 0.7, h * 0.22), 90 * K, (255, 236, 200), 0.7)
    rnd = random.Random(8)
    layers = 6
    for L in range(layers):
        t = L / (layers - 1)
        col = tuple(int(c * (1 - t) + d * t) for c, d in zip((176, 196, 190), (14, 26, 26)))
        base = h * (0.50 + 0.085 * L)
        lay = Image.new("L", (w, h), 0)
        d = ImageDraw.Draw(lay)
        x = -20 * K
        while x < w + 20 * K:
            th = rnd.uniform(40, 90) * K * (0.6 + 0.6 * t)
            tw = th * rnd.uniform(0.26, 0.36)
            y = base + rnd.uniform(-10, 10) * K
            for k in range(5):  # ярусы ели
                yy = y - th * (k / 5)
                ww = tw * (1 - k / 6)
                d.polygon([(x, yy - th / 4.5), (x - ww, yy + th / 7), (x + ww, yy + th / 7)], fill=255)
            d.rectangle((x - 2 * K, y, x + 2 * K, h), fill=255)
            x += tw * rnd.uniform(0.9, 1.6)
        d.rectangle((0, base + 12 * K, w, h), fill=255)
        img = Image.composite(Image.new("RGB", (w, h), col), img, lay)
        if L < layers - 1:  # туман между слоями
            fog = Image.fromarray((np.clip((np.linspace(0, 1, h) - (base / h - 0.06)) * 6, 0, 1)[:, None].repeat(w, 1) *
                                   np.clip(1 - (np.linspace(0, 1, h) - base / h) * 4, 0, 1)[:, None] * 90).astype("uint8"))
            img = Image.composite(Image.new("RGB", (w, h), (214, 226, 220)), img, fog)
    img = finish(img, size).resize(S(size), Image.BICUBIC)
    img = glass(img, (16, 346, 304, 466), 24, white=16, dark=30)
    return finish(img, size)


def p_forest():
    ink, inks, wht, soft = "#1E3330", "#3E5A55", "#FFFFFF", "#D7E6E2"
    w = [T(24, 18, "{time.hm}", 60, ink, XL), T(26, 94, "{date.weekday}, {date.long}", 12, inks, MD),
         T(296, 24, "{weather.temp:.0f}°", 26, ink, LT, "right"), T(296, 58, "{weather.city}", 11, inks, MD, "right"),
         T(24, 128, "ПРОЦЕССОР", 10, ink, XB), T(20, 138, "{cpu.temp:.0f}°", 64, ink, LT, **ALERT(85, "#B3261E")),
         T(24, 216, "нагрузка {cpu.load:.0f}%", 11, inks, MD),
         T(176, 128, "ВИДЕОКАРТА", 10, ink, XB), T(172, 138, "{gpu.temp:.0f}°", 64, ink, LT, **ALERT(85, "#B3261E")),
         T(176, 216, "нагрузка {gpu.load:.0f}%", 11, inks, MD)]
    rows = (("ПАМЯТЬ", "ram.load", "{ram.load:.0f}% · {ram.used:.1f} ГБ"), ("ВИДЕОПАМЯТЬ", "gpu.mem_load", "{gpu.mem_load:.0f}% · {gpu.mem_used:.1f} ГБ"))
    for i, (lbl, src, v) in enumerate(rows):
        y = 362 + i * 50
        items = [T(34, y, lbl, 10, soft, XB), T(286, y - 2, v, 13, wht, BD, "right", **ALERT(90, "#FFB3A0")),
                 BAR(34, y + 20, 252, 4, src, "#CFE8C8", "#FFFFFF22", "#FFE0A8", radius=2, **ALERT(90, "#FFB3A0"))]
        if src == "gpu.mem_load":
            items = [calm(it) for it in items] + [game(T(34, y, "FPS В ИГРЕ", 10, soft, XB)),
                                                  game(T(286, y - 2, F + " · 1% " + LOW, 13, wht, BD, "right")),
                                                  game(BAR(34, y + 20, 252, 4, FPS, "#FFE0A8", "#FFFFFF22", "#CFE8C8", radius=2, max=144.0))]
        w += items
    return w


THEMES = [
    ("pro_avrora", "Северное сияние", True, "#0A1A30", bg_aurora, l_aurora,
     "Сияние над горами, звёзды и карточки из матового стекла с крупными температурами."),
    ("pro_steklo", "Жидкое стекло", True, "#2A0F40", bg_liquid, l_liquid,
     "Яркие цветные переливы под четырьмя стеклянными плитками с кольцами загрузки."),
    ("pro_mramor", "Мрамор и золото", True, "#141414", bg_marble, l_marble,
     "Чёрный мрамор с золотой рамкой, температуры шрифтом с засечками."),
    ("pro_tumannost", "Туманность", True, "#06060F", bg_nebula, l_nebula,
     "Космическая туманность, яркие звёзды и планета с атмосферой; тонкие светлые цифры."),
    ("pro_boke", "Огни города", True, "#1A1030", bg_bokeh, l_bokeh,
     "Размытые огни ночного города, большие температуры и стеклянная панель с загрузкой."),
    ("pro_zakat", "Закат над морем", False, "#3A1A50", bg_sunset, p_sunset,
     "Солнце садится в море, дорожка на воде, стеклянные карточки с температурами и кольцами памяти."),
    ("pro_sakura", "Сакура", False, "#F6E2EC", bg_sakura, p_sakura,
     "Светлая тема: розовые лепестки, ветка сакуры и белые матовые карточки."),
    ("pro_okean", "Океан", False, "#0A3A5A", bg_ocean, p_ocean,
     "Глубина океана: лучи света, каустика у поверхности и пузырьки под стеклом."),
    ("pro_lenty", "Неоновые ленты", False, "#08060F", bg_ribbons, p_ribbons,
     "Светящиеся ленты голубого и розового цвета, очень крупные тонкие цифры."),
    ("pro_les", "Лес в тумане", False, "#97ADA8", bg_forest, p_forest,
     "Слои еловых лесов в утреннем тумане, тёмные тонкие цифры и матовая панель памяти."),
]


def fake_history():
    from make_themes_v4 import fake_history as fh
    return fh()


def build(only=None):
    vals, hist = sample_values(), fake_history()
    for tid, name, land, bg, bgf, lay, desc in THEMES:
        if only and tid not in only:
            continue
        _ids.clear()
        folder = OUT / tid
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "assets").mkdir(exist_ok=True)
        size = (480, 320) if land else (320, 480)
        bgf(size).save(folder / "assets" / "bg.png", optimize=True)
        t = Theme(name=name, author="Turing Monitor RU", landscape=land, background=bg,
                  background_image="assets/bg.png", widgets=lay())
        t.folder = folder
        (folder / "theme.json").write_text(json.dumps(t.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        if PREVIEW:
            Renderer(t).render(vals, hist).save(folder / "preview.png", optimize=True)
    print("готово")


if __name__ == "__main__":
    build([a for a in sys.argv[1:] if not a.startswith("--")] or None)
