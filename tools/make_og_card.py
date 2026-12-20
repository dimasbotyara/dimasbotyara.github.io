#!/usr/bin/env python3
"""
make_og_card.py — рисует OG-превью сайта (assets/og-card.png) целиком кодом.

Никаких картинок-исходников и Figma: всё — прямоугольники, текст и пиксели.
Хочешь поменять подпись, цвет или пилюлю — правь константы ниже и перегенерируй.

    pip install pillow
    python3 tools/make_og_card.py             # -> assets/og-card.png (1200x630)
    python3 tools/make_og_card.py --preview   # -> og-card-preview.png в 2x (для глаз)
    python3 tools/make_og_card.py --out /tmp/card.png

Шрифты (Unbounded, Rubik, JetBrains Mono) скрипт сам скачивает из репозитория
google/fonts в tools/.fonts/ — эта папка в .gitignore. Кэш уже есть — сеть не нужна.
"""

from __future__ import annotations

import argparse
import base64
import json
import pathlib
import re
import sys
import urllib.parse
import urllib.request

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover
    sys.exit("нужен Pillow: pip install pillow")

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_JS = ROOT / "data.js"
FONT_CACHE = pathlib.Path(__file__).resolve().parent / ".fonts"

# ============================================================================
# 1. ЧТО НАПИСАНО НА КАРТИНКЕ — правь тексты тут
# ============================================================================
COPY = {
    "title": "fish 4.9.3 — dimasbotyara@archlinux",
    "langs": ("RU", "/", "EN"),
    "prompt": ">",
    "command": "open",
    "url": "https://dimasbotyara.github.io",
    "wordmark": "dimasbotyara",
    "tagline": [
        "pure pygame games, self-hosted LAN apps, linux tools,",
        "interactive fish terminal & pixel wildlife.",
    ],
    # (текст, цвет рамки и текста) — {themes} и {repos} подставятся из data.js
    "pills": [
        ("{themes} palettes", "yellow"),
        ("{repos} repos", "green"),
        ("fish terminal", "aqua"),
        ("tide crab & pals", "orange"),
    ],
    "footer": "// {themes} palettes · {repos} repos · ru / en · zero cloud, zero trackers",
    "handle": "@dimasbotyara",
    "handle_note": ["arch · gruvbox ·", "local-first"],
}

# ============================================================================
# 2. ЦВЕТА — gruvbox dark, как на самом сайте
# ============================================================================
C = {
    "bg": "#282828",
    "dot": "#3c3836",
    "window": "#32302f",
    "border": "#504945",
    "line": "#3c3836",
    "fg": "#ebdbb2",
    "fg_dim": "#bdae93",
    "title": "#a89984",
    "red": "#fb4934",
    "orange": "#fe8019",
    "yellow": "#fabd2f",
    "green": "#b8bb26",
    "aqua": "#8ec07c",
    "blue": "#83a598",
    "purple": "#d3869b",
    "card": "#3c3836",
}

# Полоса палитры внизу окна
PALETTE_STRIPE = ["red", "orange", "yellow", "green", "aqua", "blue", "purple"]

# ============================================================================
# 3. ПИКСЕЛЬНЫЕ СПРАЙТЫ — те же данные, что в data.js и favicon.svg
# ============================================================================
# data.js -> tideCrab (1 тело, 2 блик, 3 глаз, 4 тёмная метка)
TIDE_CRAB = {
    "rows": [
        "1.2...2.1",
        "222...222",
        ".1.3.3.1.",
        "..11111..",
        ".1222221.",
        "114111411",
        "11.....11",
    ],
    "colors": {"1": "#df9874", "2": "#ffc09c", "3": "#ffed79", "4": "#2c2337"},
}

# data.js -> wildlife.clover_moth
CLOVER_MOTH = {
    "rows": [
        "22.....22",
        "212...212",
        "211141112",
        ".2114112.",
        "..33333..",
        ".1141411.",
        "211.4.112",
    ],
    "colors": {"1": "#8dcf6a", "2": "#b5f792", "3": "#ffed79", "4": "#2c2337"},
}

# favicon.svg -> тот самый пиксельный лягух (x, y, w, h, color)
FROG_RECTS = [
    (2, 2, 4, 4, "#b8bb26"),
    (10, 2, 4, 4, "#b8bb26"),
    (3, 3, 2, 2, "#fbf1c7"),
    (11, 3, 2, 2, "#fbf1c7"),
    (4, 3, 1, 1, "#1d2021"),
    (12, 3, 1, 1, "#1d2021"),
    (1, 5, 14, 7, "#b8bb26"),
    (2, 12, 12, 2, "#98971a"),
    (2, 8, 2, 1, "#fb4934"),
    (12, 8, 2, 1, "#fb4934"),
    (5, 9, 6, 1, "#1d2021"),
    (4, 8, 1, 1, "#1d2021"),
    (11, 8, 1, 1, "#1d2021"),
]
FROG_BG = "#282828"

# ============================================================================
# 4. ГЕОМЕТРИЯ — 1200x630, всё в «дизайнерских» пикселях
# ============================================================================
CANVAS = (1200, 630)
SS = 3  # суперсэмплинг: рисуем в 3x и сжимаем, чтобы края были гладкими

WINDOW = (24, 20, 1176, 610)
WINDOW_RADIUS = 20
TITLEBAR_H = 46
STRIPE_H = 22

LEFT = 76          # левый отступ контента
RIGHT_COL = 840    # x правой колонки с карточками
RIGHT_W = 264

FONTS = {
    # имя: (путь в google/fonts, ось веса или None)
    "display": ("ofl/unbounded/Unbounded[wght].ttf", 800),
    "body": ("ofl/rubik/Rubik[wght].ttf", 400),
    "mono": ("ofl/jetbrainsmono/JetBrainsMono[wght].ttf", 500),
    "mono_bold": ("ofl/jetbrainsmono/JetBrainsMono[wght].ttf", 700),
}


# ============================================================================
# ЖИВЫЕ ДАННЫЕ ИЗ data.js — чтобы «61 repos» и «5 palettes» не устаревали
# ============================================================================
def read_site_data() -> dict:
    """Достаём пару чисел из data.js без запуска JS. Не вышло — берём дефолт."""
    data = {"repos": 61, "themes": 5}
    try:
        src = DATA_JS.read_text(encoding="utf-8")
    except OSError:
        return data
    m = re.search(r"totalRepos:\s*(\d+)", src)
    if m:
        data["repos"] = int(m.group(1))
    m = re.search(r"themes:\s*\[(.*?)\n  \],", src, re.S)
    if m:
        ids = re.findall(r"\bid:\s*\"", m.group(1))
        if ids:
            data["themes"] = len(ids)
    return data


# ============================================================================
# ШРИФТЫ
# ============================================================================
def fetch_font(rel_path: str) -> pathlib.Path:
    """Качаем TTF из google/fonts через GitHub API (или берём из кэша)."""
    local = FONT_CACHE / rel_path.replace("/", "__")
    if local.exists() and local.stat().st_size > 1000:
        return local
    FONT_CACHE.mkdir(parents=True, exist_ok=True)
    url = "https://api.github.com/repos/google/fonts/contents/" + urllib.parse.quote(rel_path)
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github.raw",
            "User-Agent": "dimasbotyara-og-card",
        },
    )
    print(f"  · качаю шрифт {rel_path}")
    with urllib.request.urlopen(req, timeout=60) as resp:
        blob = resp.read()
    if blob[:1] == b"{":  # API отдал JSON (например, rate limit)
        payload = json.loads(blob)
        if "content" not in payload:
            raise RuntimeError(f"не удалось скачать {rel_path}: {payload.get('message')}")
        blob = base64.b64decode(payload["content"])
    local.write_bytes(blob)
    return local


class Fonts:
    def __init__(self, scale: int):
        self.scale = scale
        self._cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}

    def __call__(self, name: str, size: int) -> ImageFont.FreeTypeFont:
        key = (name, size)
        if key in self._cache:
            return self._cache[key]
        rel, weight = FONTS[name]
        font = ImageFont.truetype(str(fetch_font(rel)), size * self.scale)
        if weight is not None:
            try:
                font.set_variation_by_axes([weight])
            except Exception:  # старый FreeType без вариативных осей
                pass
        self._cache[key] = font
        return font


# ============================================================================
# МЕЛОЧИ ДЛЯ РИСОВАНИЯ
# ============================================================================
def px(v: float) -> int:
    return round(v * SS)


def rect(d: ImageDraw.ImageDraw, box, color, radius=0):
    x0, y0, x1, y1 = (px(v) for v in box)
    if radius:
        d.rounded_rectangle([x0, y0, x1, y1], radius=px(radius), fill=color)
    else:
        d.rectangle([x0, y0, x1, y1], fill=color)


def outline(d: ImageDraw.ImageDraw, box, color, radius=0, width=2):
    x0, y0, x1, y1 = (px(v) for v in box)
    d.rounded_rectangle(
        [x0, y0, x1, y1], radius=px(radius), outline=color, width=px(width)
    )


def text_width(d: ImageDraw.ImageDraw, s: str, font) -> float:
    return d.textlength(s, font=font) / SS


def text(d: ImageDraw.ImageDraw, xy, s, font, color, anchor=None):
    d.text((px(xy[0]), px(xy[1])), s, font=font, fill=color, anchor=anchor)


def sprite(d: ImageDraw.ImageDraw, spec, origin, cell: int):
    """Пиксельный спрайт: строки символов + карта цветов -> квадратики."""
    ox, oy = origin
    for y, row in enumerate(spec["rows"]):
        for x, ch in enumerate(row):
            if ch == ".":
                continue
            color = spec["colors"].get(ch)
            if not color:
                continue
            rect(
                d,
                (ox + x * cell, oy + y * cell, ox + (x + 1) * cell, oy + (y + 1) * cell),
                color,
            )


def frog(d: ImageDraw.ImageDraw, origin, cell: int, radius: int = 3):
    """Лягух из favicon.svg: фон + набор прямоугольников."""
    ox, oy = origin
    rect(d, (ox, oy, ox + 16 * cell, oy + 16 * cell), FROG_BG, radius=radius)
    for x, y, w, h, color in FROG_RECTS:
        rect(
            d,
            (ox + x * cell, oy + y * cell, ox + (x + w) * cell, oy + (y + h) * cell),
            color,
        )


# ============================================================================
# СБОРКА КАРТИНКИ
# ============================================================================
def build_card() -> Image.Image:
    site = read_site_data()
    W, H = CANVAS
    img = Image.new("RGB", (W * SS, H * SS), C["bg"])
    d = ImageDraw.Draw(img)
    fonts = Fonts(SS)

    # --- фон: точки-сетка ---------------------------------------------------
    step = 30
    for y in range(10, H, step):
        for x in range(10, W, step):
            rect(d, (x, y, x + 2, y + 2), C["dot"])

    # --- окно терминала -----------------------------------------------------
    wx0, wy0, wx1, wy1 = WINDOW
    rect(d, WINDOW, C["window"], radius=WINDOW_RADIUS)
    outline(d, WINDOW, C["border"], radius=WINDOW_RADIUS, width=2)

    # полоса палитры снизу (обрезаем по скруглению окна)
    stripe = Image.new("RGB", (W * SS, H * SS), C["bg"])
    sd = ImageDraw.Draw(stripe)
    seg_w = (wx1 - wx0) / len(PALETTE_STRIPE)
    for i, name in enumerate(PALETTE_STRIPE):
        x0 = wx0 + i * seg_w
        rect(sd, (x0, wy1 - STRIPE_H, x0 + seg_w + 0.6, wy1), C[name])
    mask = Image.new("L", (W * SS, H * SS), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle(
        [px(wx0), px(wy0), px(wx1), px(wy1)],
        radius=px(WINDOW_RADIUS),
        fill=255,
    )
    md.rectangle([0, 0, W * SS, px(wy1 - STRIPE_H)], fill=0)
    img.paste(stripe, (0, 0), mask)
    d = ImageDraw.Draw(img)

    # --- шапка окна ---------------------------------------------------------
    cy = wy0 + TITLEBAR_H / 2
    for i, name in enumerate(("red", "yellow", "green")):
        cx = wx0 + 28 + i * 20
        rect(d, (cx, cy - 7, cx + 14, cy + 7), C[name], radius=7)
    title_font = fonts("mono", 19)
    text(d, ((wx0 + wx1) / 2, cy), COPY["title"], title_font, C["title"], anchor="mm")
    lang_font = fonts("mono_bold", 18)
    ru, slash, en = COPY["langs"]
    sep = f" {slash} "
    en_w = text_width(d, en, lang_font)
    sep_w = text_width(d, sep, lang_font)
    x_right = wx1 - 34
    text(d, (x_right, cy), en, lang_font, C["orange"], anchor="rm")
    text(d, (x_right - en_w, cy), sep, lang_font, C["title"], anchor="rm")
    text(d, (x_right - en_w - sep_w, cy), ru, lang_font, C["yellow"], anchor="rm")

    # тонкая линия под шапкой
    d.line(
        [(px(wx0 + 1), px(wy0 + TITLEBAR_H)), (px(wx1 - 1), px(wy0 + TITLEBAR_H))],
        fill=C["line"],
        width=px(1),
    )

    # --- промпт-строка ------------------------------------------------------
    prompt_font = fonts("mono", 21)
    y_prompt = 106
    parts = [
        (COPY["prompt"] + " ", C["green"]),
        (COPY["command"] + " ", C["aqua"]),
        (COPY["url"], C["yellow"]),
    ]
    x = LEFT
    for chunk, color in parts:
        text(d, (x, y_prompt), chunk, prompt_font, color)
        x += text_width(d, chunk, prompt_font)
    # курсор-блок после ссылки
    rect(d, (x + 6, y_prompt + 3, x + 15, y_prompt + 25), C["fg_dim"])

    # --- вайрмарк -----------------------------------------------------------
    wm_font = fonts("display", 71)
    text(d, (LEFT - 3, 148), COPY["wordmark"], wm_font, C["fg"])

    # --- подзаголовок -------------------------------------------------------
    tag_font = fonts("body", 26)
    for i, line in enumerate(COPY["tagline"]):
        text(d, (LEFT, 288 + i * 38), line, tag_font, C["fg_dim"])

    # --- пилюли -------------------------------------------------------------
    pill_font = fonts("mono", 19)
    pill_h = 44
    pill_y = 386
    x = LEFT
    for label, accent in COPY["pills"]:
        label = label.format(**site)
        w = text_width(d, label, pill_font) + 44
        outline(d, (x, pill_y, x + w, pill_y + pill_h), C[accent], radius=9, width=2)
        text(d, (x + w / 2, pill_y + pill_h / 2 + 1), label, pill_font, C[accent], anchor="mm")
        x += w + 14

    # --- правая колонка: профиль -------------------------------------------
    card1 = (RIGHT_COL, 146, RIGHT_COL + RIGHT_W, 272)
    rect(d, card1, C["card"], radius=14)
    outline(d, card1, C["border"], radius=14, width=2)
    frog(d, (card1[0] + 16, card1[1] + 26), cell=4, radius=10)
    handle_font = fonts("mono_bold", 19)
    note_font = fonts("mono", 16)
    text(d, (card1[0] + 100, card1[1] + 32), COPY["handle"], handle_font, C["yellow"])
    for i, line in enumerate(COPY["handle_note"]):
        text(d, (card1[0] + 100, card1[1] + 62 + i * 22), line, note_font, C["fg_dim"])

    # --- правая колонка: краб и мотылёк ------------------------------------
    card2 = (RIGHT_COL, 290, RIGHT_COL + RIGHT_W, 512)
    rect(d, card2, "#2f3b26", radius=14)
    # вертикальные полосы «сцены»
    stripe_w = 16
    x = card2[0] + 2
    while x < card2[2] - 2:
        rect(d, (x, card2[1] + 2, min(x + stripe_w / 2, card2[2] - 2), card2[3] - 2), "#37432b")
        x += stripe_w
    # земля-пунктир
    for gx in range(int(card2[0]) + 14, int(card2[2]) - 10, 14):
        rect(d, (gx, card2[3] - 26, gx + 6, card2[3] - 22), "#4b5a37")
    outline(d, card2, C["border"], radius=14, width=2)

    sprite(d, CLOVER_MOTH, (card2[0] + 158, card2[1] + 26), cell=9)
    sprite(d, TIDE_CRAB, (card2[0] + 36, card2[3] - 34 - 7 * 15), cell=15)

    # --- строка-подпись внизу ----------------------------------------------
    footer_font = fonts("mono", 18)
    text(d, (LEFT, 510), COPY["footer"].format(**site), footer_font, C["title"])

    # --- финальный ресайз ---------------------------------------------------
    return img.resize(CANVAS, Image.LANCZOS)


def main() -> None:
    ap = argparse.ArgumentParser(description="Сгенерировать OG-карточку сайта")
    ap.add_argument("--out", default=str(ROOT / "assets" / "og-card.png"))
    ap.add_argument("--preview", action="store_true", help="2x превью рядом со скриптом")
    args = ap.parse_args()

    card = build_card()

    if args.preview:  # просто «посмотреть поближе», ассет не трогаем
        out = pathlib.Path(__file__).parent / "og-card-preview.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        card.resize((card.width * 2, card.height * 2), Image.LANCZOS).save(out)
        print(f"✓ превью 2x: {out.name}")
        return

    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    card.save(out, optimize=True)
    rel = out.relative_to(ROOT) if out.is_relative_to(ROOT) else out
    print(f"✓ {rel} ({card.width}x{card.height}, {out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
