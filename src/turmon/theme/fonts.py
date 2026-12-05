"""Поиск шрифтов: встроенные (Roboto, DejaVu) и системные шрифты Windows."""
from __future__ import annotations

import functools
import os
from pathlib import Path

from PIL import ImageFont

from ..paths import ASSETS

BUNDLED = ASSETS / "fonts"
DEFAULT = "Roboto-Regular"

# понятные имена для частых шрифтов Windows
WINDOWS_ALIASES = {
    "Bahnschrift": "bahnschrift.ttf",
    "Segoe UI": "segoeui.ttf",
    "Segoe UI Bold": "segoeuib.ttf",
    "Segoe UI Semibold": "seguisb.ttf",
    "Segoe UI Light": "segoeuil.ttf",
    "Segoe UI Black": "seguibl.ttf",
    "Arial": "arial.ttf",
    "Arial Bold": "arialbd.ttf",
    "Consolas": "consola.ttf",
    "Consolas Bold": "consolab.ttf",
    "Impact": "impact.ttf",
    "Verdana": "verdana.ttf",
    "Tahoma": "tahoma.ttf",
    "Calibri": "calibri.ttf",
    "Calibri Bold": "calibrib.ttf",
}


def windows_fonts_dirs() -> list[Path]:
    dirs = []
    win = os.environ.get("WINDIR")
    if win:
        dirs.append(Path(win) / "Fonts")
    local = os.environ.get("LOCALAPPDATA")
    if local:
        dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    return [d for d in dirs if d.is_dir()]


@functools.lru_cache(maxsize=1)
def available() -> dict[str, Path]:
    """Имя шрифта -> файл. Встроенные идут первыми."""
    out: dict[str, Path] = {}
    for p in sorted(BUNDLED.glob("*.[ot]tf")):
        out[p.stem] = p
    sys_files: dict[str, Path] = {}
    for d in windows_fonts_dirs():
        for p in d.iterdir():
            if p.suffix.lower() in (".ttf", ".otf", ".ttc"):
                sys_files[p.name.lower()] = p
    for alias, fname in WINDOWS_ALIASES.items():
        if fname in sys_files:
            out[alias] = sys_files[fname]
    for name, p in sorted(sys_files.items()):
        out.setdefault(p.stem, p)
    return out


def resolve(name: str) -> Path:
    if name:
        p = Path(name)
        if p.is_absolute() and p.exists():
            return p
        fonts = available()
        if name in fonts:
            return fonts[name]
        low = name.lower()
        for k, v in fonts.items():
            if k.lower() == low:
                return v
    return BUNDLED / f"{DEFAULT}.ttf"


FALLBACK = BUNDLED / "DejaVuSans.ttf"

# Запасные шрифты Windows по порядку: иероглифы (китайский, японский, корейский), символы,
# индийские письменности. Названия треков бывают на любом языке — без этого вместо них «квадратики».
SYSTEM_FALLBACKS = ("msyh.ttc", "msyh.ttf", "msjh.ttc", "simsun.ttc", "yugothm.ttc", "meiryo.ttc", "msgothic.ttc",
                    "malgun.ttf", "seguisym.ttf", "nirmala.ttf", "ebrima.ttf", "segoeui.ttf", "arialuni.ttf")
SYSTEM_FALLBACKS_BOLD = ("msyhbd.ttc", "msyhbd.ttf", "msjhbd.ttc", "yugothb.ttc", "meiryob.ttc", "malgunbd.ttf",
                         "seguisym.ttf", "nirmalab.ttf", "ebrimabd.ttf", "segoeuib.ttf")
# на Linux (проверки и разработка) — Noto, если установлен
LINUX_FALLBACKS = ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                   "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
                   "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc")


@functools.lru_cache(maxsize=4)
def fallback_chain(bold: bool) -> tuple[str, ...]:
    """Запасные шрифты, которые есть на этом компьютере (сначала встроенный DejaVu)."""
    files: dict[str, Path] = {}
    for d in windows_fonts_dirs():
        try:
            for p in d.iterdir():
                files[p.name.lower()] = p
        except OSError:
            continue
    chain = [str(FALLBACK)]
    for name in (SYSTEM_FALLBACKS_BOLD + SYSTEM_FALLBACKS) if bold else SYSTEM_FALLBACKS:
        p = files.get(name)
        if p is not None and str(p) not in chain:
            chain.append(str(p))
    chain += [x for x in LINUX_FALLBACKS if Path(x).exists()]
    return tuple(chain)


@functools.lru_cache(maxsize=64)
def coverage(path: str) -> frozenset[int] | None:
    """Набор символов шрифта (None = неизвестно, считаем что есть всё)."""
    try:
        from fontTools.ttLib import TTCollection, TTFont

        if path.lower().endswith(".ttc"):
            f = TTCollection(path, lazy=True).fonts[0]
        else:
            f = TTFont(path, lazy=True)
        cmap = f.getBestCmap() or {}
        return frozenset(cmap.keys())
    except Exception:  # noqa: BLE001
        return None


def runs(text: str, name: str, size: int) -> list[tuple[str, ImageFont.FreeTypeFont]]:
    """Разбить строку на куски: основной шрифт и запасной для недостающих символов."""
    main_path = str(resolve(name))
    cov = coverage(main_path)
    main = get(name, size)
    if cov is None:
        return [(text, main)]
    chain = None
    out: list[tuple[str, ImageFont.FreeTypeFont]] = []
    cur, cur_font = "", main
    for ch in text:
        if ord(ch) in cov or ch.isspace():
            f = main
        else:
            if chain is None:
                chain = fallback_chain(any(w in name for w in ("Bold", "Black", "Semibold", "Medium")))
            f = _fallback_for(ord(ch), chain, size)
        if f is not cur_font and cur:
            out.append((cur, cur_font))
            cur = ""
        cur_font = f
        cur += ch
    if cur:
        out.append((cur, cur_font))
    return out


def _fallback_for(cp: int, chain: tuple[str, ...], size: int) -> ImageFont.FreeTypeFont:
    for path in chain:
        cov = coverage(path)
        if cov is None or cp in cov:
            return get(path, size)
    return get(str(FALLBACK), size)


@functools.lru_cache(maxsize=256)
def get(name: str, size: int) -> ImageFont.FreeTypeFont:
    size = max(1, int(size))
    try:
        return ImageFont.truetype(str(resolve(name)), size)
    except OSError:
        return ImageFont.truetype(str(BUNDLED / f"{DEFAULT}.ttf"), size)
