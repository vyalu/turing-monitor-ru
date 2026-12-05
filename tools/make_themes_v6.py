"""Шестая волна: 5 альбомных тем (480×320): радиоприёмник, BIOS, неоновая вывеска, киберпанк,
спортивное табло. Крупные температуры CPU/GPU, загрузка ОЗУ и видеокарты, FPS в игре.

Запуск: python tools/make_themes_v6.py [ид ...] [--preview]
"""
from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "themes"
PREVIEW = "--preview" in sys.argv
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from make_themes_v3 import ALERT, ARC, BAR, CIRC, RECT, T, W, _ids, bg_vignette  # noqa: E402
from make_themes_v4 import BLACK, BOLD, F, FPS, LOW, MED, MONO, MONOB, calm, game, ticks  # noqa: E402
from make_themes_v5 import NEEDLE, bg_noise, blur  # noqa: E402
from turmon.theme.model import Theme  # noqa: E402
from turmon.theme.render import Renderer  # noqa: E402
from turmon.theme.sources import sample_values  # noqa: E402

# ------------------------------------------------------------------ радиоприёмник
# Стрелка шкалы настройки — элемент «Стрелка» с осью далеко под экраном: кончик ходит почти
# горизонтально, как бегунок настоящего приёмника.
R_CX, R_CY, R_LEN = 240, 1300, 1235
R_SPAN = 205  # от центра до краёв шкалы, точек
R_ANG = math.degrees(math.asin(R_SPAN / R_LEN))


def radio_x(f: float) -> float:
    """Точка шкалы для доли 0…1 (там же, где окажется кончик стрелки)."""
    a = math.radians(-R_ANG + 2 * R_ANG * f)
    return R_CX + R_LEN * math.sin(a)


def bg_radio(size):
    w, h = size
    im = Image.new("RGB", size)
    d = ImageDraw.Draw(im)
    rnd = random.Random(7)
    for y in range(h):  # орех
        v = int(16 * math.sin(y / 6 + math.sin(y / 33) * 2.5) + rnd.randint(-4, 4))
        d.line((0, y, w, y), fill=(96 + v, 52 + v // 2, 26 + v // 3))
    im = blur(im, 0.7)
    d = ImageDraw.Draw(im)
    # ткань динамика
    d.rounded_rectangle((20, 196, 300, 306), 10, fill=(196, 170, 120))
    for x in range(24, 298, 4):
        d.line((x, 198, x, 304), fill=(176, 150, 104))
    for y in range(200, 304, 4):
        d.line((22, y, 298, y), fill=(182, 156, 110))
    # стекло шкалы
    d.rounded_rectangle((16, 30, 464, 180), 14, fill=(42, 28, 16))
    g = Image.new("L", size, 0)
    ImageDraw.Draw(g).rounded_rectangle((24, 38, 456, 172), 10, fill=255)
    glass = Image.new("RGB", size)
    gd = ImageDraw.Draw(glass)
    for y in range(38, 173):
        t = (y - 38) / 134
        gd.line((24, y, 456, y), fill=(int(246 - 30 * t), int(226 - 34 * t), int(170 - 40 * t)))
    im.paste(glass, (0, 0), g)
    return im


def l_radio():
    ink, red, brass = "#3A2414", "#C8281E", "#E8C27A"
    w = [T(40, 44, "ЦП · °C", 10, ink, BOLD), T(440, 44, "{time.hm}", 12, ink, BOLD, "right")]
    for i in range(41):
        f = i / 40
        x = radio_x(f)
        major = i % 5 == 0
        w.append(RECT(int(round(x)), 64 if major else 70, 1 if not major else 2, 14 if major else 8, ink))
        if major:
            w.append(T(int(round(x)), 82, str(20 + 2 * i), 11, red if 20 + 2 * i >= 85 else ink, BOLD, "center"))
    w += [RECT(36, 100, 408, 1, ink + "66"),
          T(40, 108, "ГП · °C", 10, ink, BOLD)]
    for i in range(41):  # вторая шкала — видеокарта: своя красная метка-«пип» над делениями
        f = i / 40
        x = radio_x(f)
        if i % 5 == 0:
            w.append(T(int(round(x)), 122, str(20 + 2 * i), 10, ink + "AA", MED, "center"))
    # бегунок видеокарты: полоса-«засветка» от левого края шкалы
    w += [BAR(int(radio_x(0)), 140, int(radio_x(1) - radio_x(0)), 6, "gpu.temp", "#E8862A", ink + "22", radius=3,
              min=20.0, max=100.0, **ALERT(85, red)),
          T(40, 150, "загрузка ЦП {cpu.load:.0f}% · ГП {gpu.load:.0f}%", 11, ink, MED),
          T(440, 146, "ГП {gpu.temp:.0f}°", 14, ink, BLACK, "right", **ALERT(85, red)),
          NEEDLE(R_CX, R_CY, R_LEN * 2 + 40, "cpu.temp", red, 20.0, 100.0, start=-R_ANG, sweep=2 * R_ANG,
                 length=int(round(R_LEN / (R_LEN + 20) * 100)), tail=0, width=3.0, hub=0, shadow=True, taper=False),
          # стрелка длинная (ось под экраном) — ниже и выше стекла её закрывают куски фона
          W("image", x=0, y=172, path="assets/lower.png", w=480, h=148, opacity=100),
          W("image", x=0, y=0, path="assets/upper.png", w=480, h=38, opacity=100),
          ]
    # «магический глаз» и ручки справа
    w += [CIRC(318, 196, 52, "#1A140C", brass, 3),
          ARC(324, 202, 40, "ram.load", "#5CFF8A", th=14, start=0, sweep=360, bg="#0E3A1C", rnd=False, **ALERT(90, "#FFE14D")),
          CIRC(336, 214, 16, "#0A0A06"),
          T(344, 252, "ОЗУ {ram.load:.0f}%", 10, brass, BOLD, "center")]
    w += [CIRC(398, 196, 52, "#1A140C", brass, 3)]
    w += calm_game(
        [ARC(404, 202, 40, "gpu.mem_load", "#5CFF8A", th=14, start=0, sweep=360, bg="#0E3A1C", rnd=False),
         CIRC(416, 214, 16, "#0A0A06"), T(424, 252, "VRAM {gpu.mem_load:.0f}%", 10, brass, BOLD, "center")],
        [ARC(404, 202, 40, FPS, "#FFD54A", th=14, start=0, sweep=360, bg="#3A2E0E", rnd=False, max=144.0),
         CIRC(416, 214, 16, "#0A0A06"), T(424, 252, "FPS " + F, 10, brass, BOLD, "center")])
    w += [CIRC(326, 270, 34, "#2A1A10", brass, 2), CIRC(406, 270, 34, "#2A1A10", brass, 2),
          RECT(342, 274, 2, 12, brass), RECT(422, 274, 2, 12, brass),
          T(160, 236, "{cpu.temp:.0f}°", 40, "#2A1A10", BLACK, "center", **ALERT(85, red)),
          T(160, 282, "ПРОЦЕССОР", 10, "#5A4026", BOLD, "center")]
    return w


def calm_game(c, g):
    return [calm(x) for x in c] + [game(x) for x in g]


# ------------------------------------------------------------------ BIOS
def bg_bios(size):
    im = Image.new("RGB", size, (0, 0, 170))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 480, 18), fill=(170, 170, 170))
    for box in ((8, 26, 300, 290), (308, 26, 472, 290)):
        d.rectangle(box, outline=(190, 190, 190), width=1)
        d.rectangle((box[0] + 3, box[1] + 3, box[2] - 3, box[3] - 3), outline=(190, 190, 190), width=1)
    d.rectangle((0, 298, 480, 320), fill=(0, 0, 170))
    return im


def l_bios():
    wht, yel, cy, gry = "#FFFFFF", "#FFFF55", "#55FFFF", "#AAAAAA"
    w = [T(240, 2, "CMOS Setup Utility — Turing Monitor RU", 12, "#0000AA", MONOB, "center"),
         T(20, 34, "PC Health Status", 13, cy, MONOB)]
    rows = (("CPU Temperature", "[{cpu.temp:3.0f}°C]", "cpu.temp", 85), ("GPU Temperature", "[{gpu.temp:3.0f}°C]", "gpu.temp", 85),
            ("CPU Usage", "[{cpu.load:3.0f}%]", "cpu.load", 90), ("GPU Usage", "[{gpu.load:3.0f}%]", "gpu.load", 90),
            ("Memory Usage", "[{ram.load:3.0f}%]", "ram.load", 90), ("VRAM Usage", "[{gpu.mem_load:3.0f}%]", "gpu.mem_load", 90),
            ("Disk Temperature", "[{disk.temp:3.0f}°C]", "disk.temp", 68))
    for i, (lbl, v, src, al) in enumerate(rows):
        y = 58 + i * 30
        items = [T(20, y + 2, lbl, 13, wht, MONO), T(290, y - 2, v, 18, yel, MONOB, "right", **ALERT(al, "#FF5555"))]
        if src == "disk.temp":
            items = calm_game(items, [T(20, y + 2, "Frames / sec", 13, wht, MONO),
                                      T(290, y - 2, "[" + "{fps.value:3.0f}" + "]", 18, yel, MONOB, "right")])
        w += items
    w += [T(20, 270, "System Time  [{time.hms}]", 12, gry, MONO),
          T(390, 34, "Item Help", 12, cy, MONOB, "center"),
          RECT(316, 54, 148, 1, gry)]
    for i, (lbl, src) in enumerate((("CPU", "cpu.load"), ("GPU", "gpu.load"), ("RAM", "ram.load"), ("VRAM", "gpu.mem_load"))):
        y = 66 + i * 50
        w += [T(320, y, lbl, 12, wht, MONOB), T(460, y, "{%s:.0f}%%" % src, 12, yel, MONOB, "right"),
              BAR(320, y + 20, 140, 14, src, "#55FFFF", "#000080", segments=14, gap=2, **ALERT(90, "#FF5555"))]
    w += [T(320, 270, "{cpu.name}", 10, gry, MONO, width=144, clip=True),
          T(8, 302, "↑↓→←:Move  Enter:Select  +/-:Value  F10:Save  ESC:Exit", 11, wht, MONO)]
    return w


# ------------------------------------------------------------------ неоновая вывеска
def bg_bricks(size):
    w, h = size
    im = Image.new("RGB", size, (38, 26, 24))
    d = ImageDraw.Draw(im)
    rnd = random.Random(3)
    bh, bw = 20, 46
    for row in range(h // bh + 1):
        off = (row % 2) * bw // 2
        for col in range(-1, w // bw + 2):
            x0, y0 = col * bw + off, row * bh
            c = rnd.randint(-10, 10)
            d.rectangle((x0 + 2, y0 + 2, x0 + bw - 2, y0 + bh - 2), fill=(92 + c, 44 + c // 2, 36 + c // 2))
    im = blur(im, 0.8)
    vig = bg_vignette(size, (255, 255, 255), (0, 0, 0)).convert("L")
    im = Image.composite(im, Image.new("RGB", size, (8, 4, 4)), vig.point(lambda p: 40 + p * 150 // 255))
    # свечение трубок на стене
    glow = Image.new("RGB", size, (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for box, col in (((20, 60, 230, 170), (255, 40, 160)), ((250, 60, 460, 170), (40, 180, 255)),
                     ((20, 190, 230, 300), (60, 255, 140)), ((250, 190, 460, 300), (255, 210, 60))):
        gd.rounded_rectangle(box, 18, fill=tuple(c // 3 for c in col))
    glow = blur(glow, 26)
    return Image.fromarray(__import__("numpy").clip(__import__("numpy").asarray(im, dtype=int) +
                                                  __import__("numpy").asarray(glow, dtype=int), 0, 255).astype("uint8"))


def neon_box(x, y, w, h, col):
    return [RECT(x - 3, y - 3, w + 6, h + 6, "", 20, col + "33", 6),
            RECT(x, y, w, h, "", 18, col + "AA", 3),
            RECT(x + 1, y + 1, w - 2, h - 2, "", 17, "#FFFFFF55", 1)]


def l_vyveska():
    w = [T(240, 10, "OPEN · {time.hm}", 26, "#FFF2F8", BLACK, "center", shadow=True, shadow_color="#FF2EA0CC")]
    panels = ((30, 64, "#FF3DB4", "ПРОЦЕССОР", "{cpu.temp:.0f}°", "загрузка {cpu.load:.0f}%", "cpu.temp", 85),
              (260, 64, "#3DC8FF", "ВИДЕОКАРТА", "{gpu.temp:.0f}°", "загрузка {gpu.load:.0f}%", "gpu.temp", 85),
              (30, 194, "#4DFF9A", "ПАМЯТЬ", "{ram.load:.0f}%", "{ram.used:.1f} из {ram.total:.0f} ГБ", "ram.load", 90),
              (260, 194, "#FFD84D", "ВИДЕОПАМЯТЬ", "{gpu.mem_load:.0f}%", "{gpu.mem_used:.1f} ГБ", "gpu.mem_load", 90))
    for x, y, col, lbl, big, sub, src, al in panels:
        items = neon_box(x, y, 190, 100, col) + [
            T(x + 95, y + 8, lbl, 12, col, BLACK, "center", shadow=True, shadow_color=col + "88"),
            T(x + 95, y + 24, big, 44, "#FFFFFF", BLACK, "center", shadow=True, shadow_color=col + "DD", **ALERT(al, "#FF4040")),
            T(x + 95, y + 78, sub, 11, col, BOLD, "center")]
        if src == "gpu.mem_load":
            items = calm_game(items, neon_box(x, y, 190, 100, col) + [
                T(x + 95, y + 8, "FPS", 12, col, BLACK, "center", shadow=True, shadow_color=col + "88"),
                T(x + 95, y + 24, F, 44, "#FFFFFF", BLACK, "center", shadow=True, shadow_color=col + "DD"),
                T(x + 95, y + 78, "1% low " + LOW, 11, col, BOLD, "center")])
        w += items
    return w


# ------------------------------------------------------------------ киберпанк
def bg_cyber(size):
    w, h = size
    im = Image.new("RGB", size, (252, 238, 10))
    d = ImageDraw.Draw(im)
    for y in range(0, h, 4):  # мелкая растровая сетка
        d.line((0, y, w, y), fill=(240, 226, 8))
    rnd = random.Random(2077)
    for _ in range(9):  # «глитч»-полосы — под панелями, чтобы не лезли на цифры
        y = rnd.randint(0, h)
        d.rectangle((rnd.randint(0, 300), y, rnd.randint(300, 480), y + rnd.randint(1, 3)), fill=(0, 240, 255))
    # панели со срезанными углами
    for x0, y0, x1, y1 in ((14, 40, 236, 196), (244, 40, 466, 196)):
        d.polygon([(x0 + 18, y0), (x1, y0), (x1, y1 - 18), (x1 - 18, y1), (x0, y1), (x0, y0 + 18)], fill=(14, 14, 16))
    d.polygon([(14, 206), (466, 206), (466, 290), (448, 306), (14, 306)], fill=(14, 14, 16))
    d.rectangle((0, 0, 480, 30), fill=(14, 14, 16))
    return im


def l_cyber():
    yel, cy, red = "#FCEE0A", "#00F0FF", "#FF003C"
    w = [T(14, 6, "SYS//MONITOR · NC_2077", 13, yel, MONOB), T(466, 5, "{time.hms}", 15, cy, MONOB, "right")]
    for x, lbl, src, load, extra in ((14, "ПРОЦЕССОР", "cpu.temp", "cpu.load", "{cpu.freq:.1f} ГГц"),
                                     (244, "ВИДЕОКАРТА", "gpu.temp", "gpu.load", "{gpu.power:.0f} Вт")):
        w += [T(x + 26, 50, lbl, 13, yel, BLACK),
              T(x + 210, 50, extra, 11, cy, MONOB, "right"),
              T(x + 22, 66, "{%s:.0f}" % src, 88, yel, BLACK, **ALERT(85, red)),
              T(x + 210, 92, "°C", 20, yel, BLACK, "right"),
              T(x + 210, 128, "LOAD {%s:.0f}%%" % load, 14, cy, MONOB, "right", **ALERT(90, red)),
              BAR(x + 22, 178, 190, 8, load, cy, "#FFFFFF14", red, segments=20, gap=2, **ALERT(90, red))]
    rows = (("RAM", "ram.load", "{ram.load:.0f}% · {ram.used:.1f} GB"), ("VRAM", "gpu.mem_load", "{gpu.mem_load:.0f}% · {gpu.mem_used:.1f} GB"))
    for i, (lbl, src, v) in enumerate(rows):
        y = 216 + i * 40
        items = [T(28, y, lbl, 14, yel, BLACK), BAR(96, y + 4, 230, 14, src, yel, "#FFFFFF14", red, segments=23, gap=2,
                                                           **ALERT(90, red)),
                 T(452, y + 1, v, 13, cy, MONOB, "right", **ALERT(90, red))]
        if src == "gpu.mem_load":
            items = calm_game(items, [T(28, y, "FPS", 14, yel, BLACK),
                                      BAR(96, y + 4, 230, 14, FPS, cy, "#FFFFFF14", segments=23, gap=2, max=144.0),
                                      T(452, y + 1, F + " · 1% " + LOW, 13, cy, MONOB, "right")])
        w += items
    w += [T(240, 294, "// {weather.city} {weather.temp:.0f}°", 10, "#111111", MONOB, "center")]
    return w


# ------------------------------------------------------------------ спортивное табло
def bg_score(size):
    im = bg_vignette(size, (24, 24, 28), (6, 6, 8))
    d = ImageDraw.Draw(im, "RGBA")
    for x in range(0, 480, 4):  # «светодиодная» матрица
        for y in range(0, 320, 4):
            d.point((x, y), fill=(255, 255, 255, 10))
    return im


def led_box(x, y, w, h):
    return RECT(x, y, w, h, "#050505", 4, "#3A3A40", 2)


def l_score():
    amb, red, grn, wht = "#FFB000", "#FF3B2F", "#3BFF6E", "#F2F2F2"
    w = [T(120, 10, "ХОЗЯЕВА", 13, wht, BLACK, "center"), T(360, 10, "ГОСТИ", 13, wht, BLACK, "center"),
         T(120, 28, "ПРОЦЕССОР", 11, amb, MONOB, "center"), T(360, 28, "ВИДЕОКАРТА", 11, amb, MONOB, "center"),
         led_box(50, 46, 140, 92), led_box(290, 46, 140, 92),
         T(120, 54, "{cpu.temp:.0f}", 64, red, MONOB, "center", **ALERT(85, "#FFFFFF")),
         T(360, 54, "{gpu.temp:.0f}", 64, red, MONOB, "center", **ALERT(85, "#FFFFFF")),
         led_box(200, 40, 80, 46), T(240, 48, "{time.hm}", 22, grn, MONOB, "center"),
         T(240, 94, "ПЕРИОД", 9, wht, BOLD, "center"), led_box(220, 108, 40, 30),
         T(240, 112, "{date.weekday_short}", 14, amb, MONOB, "center"),
         T(120, 142, "°C", 10, "#9A9A9A", BOLD, "center"), T(360, 142, "°C", 10, "#9A9A9A", BOLD, "center")]
    stats = (("ЗАГРУЗКА", "{cpu.load:.0f}%", "cpu.load", "{gpu.load:.0f}%", "gpu.load"),
             ("ОЗУ · VRAM", "{ram.load:.0f}%", "ram.load", "{gpu.mem_load:.0f}%", "gpu.mem_load"))
    for i, (lbl, lv, ls, rv, rs) in enumerate(stats):
        y = 170 + i * 52
        w += [T(240, y + 10, lbl, 11, wht, BLACK, "center"),
              led_box(60, y, 120, 40), T(120, y + 5, lv, 24, amb, MONOB, "center", **ALERT(90, red)),
              led_box(300, y, 120, 40), T(360, y + 5, rv, 24, amb, MONOB, "center", **ALERT(90, red))]
    w += calm_game([T(240, 284, "↓ {net.down:speed}  ↑ {net.up:speed}", 12, "#9A9A9A", MONO, "center")],
                   [T(240, 278, "FPS " + F + "  ·  1% " + LOW, 18, grn, MONOB, "center")])
    return w


THEMES = [
    ("lnd_radio", "Радиоприёмник", "#5A3018", bg_radio, l_radio,
     "Ламповый приёмник: бегунок шкалы настройки — температура процессора, «магические глаза» — память."),
    ("lnd_bios", "BIOS", "#0000AA", bg_bios, l_bios,
     "Синий экран настройки BIOS: «PC Health Status» с температурами и загрузкой."),
    ("lnd_vyveska", "Неоновая вывеска", "#26140F", bg_bricks, l_vyveska,
     "Неоновые трубки на кирпичной стене: четыре вывески с температурами и памятью."),
    ("lnd_cyber", "Киберпанк", "#FCEE0A", bg_cyber, l_cyber,
     "Жёлтый интерфейс со срезанными углами и голубыми акцентами, огромные температуры."),
    ("lnd_tablo_sport", "Спортивное табло", "#101012", bg_score, l_score,
     "Табло матча: «счёт» — температуры процессора и видеокарты, ниже загрузка и память."),
]


def build(only=None):
    from make_themes_v4 import fake_history

    vals, hist = sample_values(), fake_history()
    for tid, name, bg, bgf, lay, desc in THEMES:
        if only and tid not in only:
            continue
        _ids.clear()
        folder = OUT / tid
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "assets").mkdir(exist_ok=True)
        bg_img = bgf((480, 320))
        bg_img.save(folder / "assets" / "bg.png", optimize=True)
        if tid == "lnd_radio":
            bg_img.crop((0, 172, 480, 320)).save(folder / "assets" / "lower.png", optimize=True)
            bg_img.crop((0, 0, 480, 38)).save(folder / "assets" / "upper.png", optimize=True)
        t = Theme(name=name, author="Turing Monitor RU", landscape=True, background=bg,
                  background_image="assets/bg.png", widgets=lay())
        t.folder = folder
        (folder / "theme.json").write_text(json.dumps(t.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        if PREVIEW:
            Renderer(t).render(vals, hist).save(folder / "preview.png", optimize=True)
    print("готово")


if __name__ == "__main__":
    build([a for a in sys.argv[1:] if not a.startswith("--")] or None)
