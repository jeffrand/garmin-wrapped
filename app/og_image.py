"""Dynamic 1200x630 Open Graph / Discord / Twitter preview card PNG generator.

Uses Pillow (PIL) with zero external browser dependencies to render bright,
Garmin-inspired share cards for both individual /w/<share_id> reports and the
main landing page.
"""

from __future__ import annotations

import io
import os
import re
from functools import lru_cache
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from app.analyzer import first_name_only

OG_WIDTH = 1200
OG_HEIGHT = 630

# Strip emoji/non-BMP chars for clean cross-platform Pillow TrueType rendering
_NON_BMP_RE = re.compile(r"[^\x00-\xFF]+")

_BOLD_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
)
_REG_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
)


def _clean_text(text: str) -> str:
    cleaned = _NON_BMP_RE.sub("", str(text or "")).strip()
    return re.sub(r"\s{2,}", " ", cleaned)


@lru_cache(maxsize=32)
def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = _BOLD_FONT_CANDIDATES if bold else _REG_FONT_CANDIDATES
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _make_gradient_bg(
    width: int,
    height: int,
    c1: tuple[int, int, int],
    c2: tuple[int, int, int],
    c3: tuple[int, int, int],
) -> Image.Image:
    """Fast 3-stop diagonal gradient background."""
    img = Image.new("RGB", (width, height))
    pixels = img.load()
    denom = float(width + height)
    for y in range(height):
        for x in range(width):
            t = (x + y) / denom
            if t < 0.5:
                u = t * 2.0
                r = int(c1[0] + (c2[0] - c1[0]) * u)
                g = int(c1[1] + (c2[1] - c1[1]) * u)
                b = int(c1[2] + (c2[2] - c1[2]) * u)
            else:
                u = (t - 0.5) * 2.0
                r = int(c2[0] + (c3[0] - c2[0]) * u)
                g = int(c2[1] + (c3[1] - c2[1]) * u)
                b = int(c2[2] + (c3[2] - c2[2]) * u)
            pixels[x, y] = (r, g, b)
    return img


def _draw_contour_waves(draw: ImageDraw.ImageDraw) -> None:
    """Subtle Garmin-inspired topographic / GPS route lines."""
    for idx, y_off in enumerate((420, 475, 530)):
        pts = [
            (-20, y_off + 20),
            (260, y_off - 45 + idx * 8),
            (580, y_off + 35 - idx * 6),
            (920, y_off - 50 + idx * 10),
            (1220, y_off - 15),
        ]
        draw.line(pts, fill=(255, 255, 255, 36), width=4)


def _draw_delta_badge(draw: ImageDraw.ImageDraw, x: int, y: int, label: str) -> None:
    font = _load_font(22, bold=True)
    bbox = draw.textbbox((0, 0), label, font=font)
    tw = bbox[2] - bbox[0]
    pad_x = 24
    box_w = tw + pad_x * 2 + 24
    draw.rounded_rectangle([x, y, x + box_w, y + 48], radius=24, fill=(255, 255, 255, 48))
    # Iconic Garmin-inspired triangle mark
    tri = [(x + 22, y + 32), (x + 31, y + 15), (x + 40, y + 32)]
    draw.polygon(tri, fill=(255, 255, 255, 245))
    draw.text((x + 52, y + 11), label, font=font, fill=(255, 255, 255, 255))


def _fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    start_size: int,
    min_size: int = 18,
    bold: bool = True,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for size in range(start_size, min_size - 1, -2):
        font = _load_font(size, bold=bold)
        bbox = draw.textbbox((0, 0), text, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            return font
    return _load_font(min_size, bold=bold)


def render_default_og_png() -> bytes:
    """Render the 1200x630 social preview card for the main landing page."""
    base = _make_gradient_bg(OG_WIDTH, OG_HEIGHT, (0, 78, 137), (0, 124, 195), (0, 200, 150)).convert("RGBA")
    overlay = Image.new("RGBA", (OG_WIDTH, OG_HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    _draw_contour_waves(draw)
    _draw_delta_badge(draw, 64, 56, "GARMIN WRAPPED")

    f_hero = _load_font(66, bold=True)
    f_sub = _load_font(30, bold=False)
    f_tile_lbl = _load_font(20, bold=True)
    f_foot = _load_font(22, bold=True)

    draw.text((64, 140), "Your Last 365 Days,", font=f_hero, fill=(255, 255, 255, 255))
    draw.text((64, 218), "Turned Into a Story.", font=f_hero, fill=(255, 209, 102, 255))
    draw.text(
        (64, 312),
        "Activities, Sport DNA, Heatmaps, Sleep Trends & Shareable Posters.",
        font=f_sub,
        fill=(235, 248, 255, 240),
    )

    tiles = [
        ("14 SLIDES", "Adaptive Story"),
        ("HEATMAPS", "Daily & Weekday"),
        ("SPORT DNA", "Athlete Archetype"),
        ("1-CLICK SHARE", "Link + PNG Card"),
    ]
    tx = 64
    ty = 398
    tw = 252
    th = 128
    gap = 20
    for val, lbl in tiles:
        draw.rounded_rectangle(
            [tx, ty, tx + tw, ty + th],
            radius=20,
            fill=(255, 255, 255, 38),
            outline=(255, 255, 255, 72),
            width=2,
        )
        v_font = _fit_font(draw, val, tw - 44, start_size=34, min_size=22, bold=True)
        draw.text((tx + 22, ty + 28), val, font=v_font, fill=(255, 255, 255, 255))
        draw.text((tx + 22, ty + 82), lbl, font=f_tile_lbl, fill=(225, 245, 255, 230))
        tx += tw + gap

    draw.text((64, 562), "wrapped.randshift.com", font=f_foot, fill=(255, 255, 255, 215))

    out = Image.alpha_composite(base, overlay).convert("RGB")
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


KM_TO_MI = 0.621371
M_TO_FT = 3.28084


def _convert_stat_imperial(val: str) -> str:
    """Convert metric stat strings (e.g. '4,384 km', '74,183 m') to imperial ('2,724 mi', '243,383 ft')."""
    out = re.sub(
        r"([\d,]+(?:\.\d+)?)\s*km\b",
        lambda m: f"{round(float(m.group(1).replace(',', '')) * KM_TO_MI):,} mi",
        val,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"([\d,]+(?:\.\d+)?)\s*m\b(?!i)",
        lambda m: f"{round(float(m.group(1).replace(',', '')) * M_TO_FT):,} ft",
        out,
        flags=re.IGNORECASE,
    )
    return out


def render_wrapped_og_png(report: dict[str, Any], *, units: str = "metric") -> bytes:
    """Render a personalized 1200x630 Discord/Twitter/iMessage preview PNG for a Wrapped report."""
    imperial = str(units or "metric").lower() == "imperial"
    base = _make_gradient_bg(OG_WIDTH, OG_HEIGHT, (0, 68, 124), (0, 124, 195), (0, 200, 150)).convert("RGBA")
    overlay = Image.new("RGBA", (OG_WIDTH, OG_HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    _draw_contour_waves(draw)

    year = report.get("year", 2026)
    slides = report.get("slides") or []
    finale = next((s for s in slides if s.get("id") == "finale"), {})
    intro = next((s for s in slides if s.get("id") == "intro"), {})
    arch = finale.get("archetype") or {"title": "All-Season Explorer", "tagline": "A full year in motion."}

    athlete = _clean_text(first_name_only(report.get("athlete_name") or finale.get("athlete_name") or "Garmin Athlete"))
    arch_title = _clean_text(arch.get("title") or "All-Season Explorer")
    tagline = _clean_text(arch.get("tagline") or intro.get("comparison") or "A full year in motion.")

    _draw_delta_badge(draw, 64, 52, f"GARMIN WRAPPED {year}")

    f_name = _load_font(28, bold=True)
    f_arch = _load_font(64, bold=True)
    f_tag = _load_font(26, bold=False)
    f_stat_val = _load_font(44, bold=True)
    f_stat_lbl = _load_font(20, bold=True)
    f_foot = _load_font(22, bold=True)

    draw.text((64, 128), f"{athlete.upper()}'S YEAR IN MOTION", font=f_name, fill=(255, 209, 102, 255))
    draw.text((64, 168), arch_title[:28], font=f_arch, fill=(255, 255, 255, 255))
    draw.text((64, 250), tagline[:72], font=f_tag, fill=(230, 246, 255, 238))

    # 4 crisp stat tiles
    stats = finale.get("headline_stats") or []
    display_stats = [
        (
            _convert_stat_imperial(_clean_text(s.get("value", ""))) if imperial else _clean_text(s.get("value", "")),
            _clean_text(s.get("label", "")),
        )
        for s in stats[:4]
    ]
    if not display_stats:
        dist_km = float(intro.get("total_km", 0) or 0)
        dist_str = f"{round(dist_km * KM_TO_MI):,} mi" if imperial else f"{round(dist_km):,} km"
        display_stats = [
            (f"{intro.get('total_activities', 0)}", "ACTIVITIES"),
            (f"{intro.get('total_hours', 0)}h", "ACTIVE TIME"),
            (dist_str, "DISTANCE"),
            (f"{finale.get('longest_streak', 0)}d", "BEST STREAK"),
        ]

    tx = 64
    ty = 336
    tw = 252
    th = 166
    gap = 20
    for val, lbl in display_stats:
        draw.rounded_rectangle(
            [tx, ty, tx + tw, ty + th],
            radius=22,
            fill=(255, 255, 255, 38),
            outline=(255, 255, 255, 76),
            width=2,
        )
        draw.text((tx + 24, ty + 24), lbl.upper(), font=f_stat_lbl, fill=(220, 244, 255, 230))
        v_font = _fit_font(draw, val, tw - 48, start_size=44, min_size=24, bold=True)
        draw.text((tx + 24, ty + 74), val, font=v_font, fill=(255, 255, 255, 255))
        tx += tw + gap

    streak = finale.get("longest_streak")
    footer_left = f"Longest Streak: {streak} days  •  Make yours at wrapped.randshift.com" if streak else "Make yours at wrapped.randshift.com"
    draw.text((64, 548), footer_left, font=f_foot, fill=(255, 255, 255, 225))

    out = Image.alpha_composite(base, overlay).convert("RGB")
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
