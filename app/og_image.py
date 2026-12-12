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


_SLIDE_GRADIENTS: dict[str, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = {
    "intro": ((0, 102, 178), (0, 168, 232), (0, 212, 170)),
    "sport_dna": ((0, 95, 153), (0, 150, 199), (72, 202, 228)),
    "prs": ((230, 74, 46), (255, 140, 66), (245, 176, 15)),
    "sport_highlights": ((0, 119, 182), (0, 180, 216), (0, 200, 150)),
    "locations": ((0, 119, 182), (0, 168, 150), (2, 195, 154)),
    "second_home": ((2, 132, 199), (13, 148, 136), (245, 158, 11)),
    "away_moments": ((29, 78, 216), (2, 132, 199), (249, 115, 22)),
    "rhythm": ((0, 119, 182), (0, 180, 216), (56, 189, 248)),
    "heatmaps": ((0, 95, 115), (10, 147, 150), (0, 180, 216)),
    "streaks": ((0, 168, 120), (0, 200, 150), (0, 180, 216)),
    "steps": ((2, 132, 199), (56, 189, 248), (52, 211, 153)),
    "hr_zones": ((190, 18, 60), (244, 63, 94), (251, 146, 60)),
    "pace_zones": ((3, 105, 161), (2, 132, 199), (6, 182, 212)),
    "power_zones": ((67, 56, 202), (124, 58, 237), (245, 158, 11)),
    "recovery": ((37, 99, 235), (99, 102, 241), (6, 182, 212)),
    "readiness": ((15, 118, 110), (2, 132, 199), (79, 70, 229)),
    "quirky_awards": ((219, 39, 119), (249, 115, 22), (245, 158, 11)),
    "yoy": ((13, 148, 136), (2, 132, 199), (59, 130, 246)),
    "finale": ((0, 68, 124), (0, 124, 195), (0, 200, 150)),
}


def _extract_slide_preview(
    report: dict[str, Any], slide_id: str | None, *, imperial: bool
) -> tuple[str, str, str, list[tuple[str, str]], str]:
    """Return (kicker, headline, subtitle, stat_tiles[(val, label)], footer) for any slide."""
    slides = report.get("slides") or []
    slide = next((s for s in slides if isinstance(s, dict) and s.get("id") == slide_id), None) if slide_id else None
    if slide is None or slide.get("id") == "finale":
        return ("", "", "", [], "")

    def _u(s: str) -> str:
        return _convert_stat_imperial(_clean_text(s)) if imperial else _clean_text(s)

    def _dist(km: float) -> str:
        if imperial:
            return f"{round(float(km or 0) * KM_TO_MI):,} mi"
        return f"{round(float(km or 0)):,} km"

    sid = slide.get("id")
    kicker = _clean_text(slide.get("kicker") or "GARMIN WRAPPED")
    title = _clean_text(slide.get("title") or "Garmin Wrapped")
    sub = ""
    tiles: list[tuple[str, str]] = []

    if sid == "intro":
        sub = _clean_text(slide.get("comparison") or "")
        tiles = [
            (f"{slide.get('total_activities', 0)}", "ACTIVITIES"),
            (f"{slide.get('total_hours', 0)}h", "ACTIVE TIME"),
            (_dist(slide.get("total_km", 0)), "DISTANCE"),
            (f"{slide.get('active_days', 0)}d", "ACTIVE DAYS"),
        ]
    elif sid == "sport_dna":
        arch = slide.get("archetype") or {}
        title = _clean_text(arch.get("title") or title)
        sub = _clean_text(arch.get("tagline") or "")
        tiles = [
            (f"{s.get('count', 0)} ({s.get('pct', 0)}%)", _clean_text(s.get("label", "")))
            for s in (slide.get("breakdown") or [])[:4]
        ]
    elif sid == "prs":
        elev_str = f"{slide.get('total_elevation_m', 0):,} m"
        sub = f"Total climb: {_u(elev_str)} - {_clean_text(slide.get('elevation_comparison') or '')}"
        tiles = [(_u(it.get("value", "")), _clean_text(it.get("label", ""))) for it in (slide.get("items") or [])[:4]]
    elif sid == "sport_highlights":
        sports = slide.get("sports") or []
        sub = f"Top sports: {', '.join(_clean_text(s.get('label', '')) for s in sports[:4])}"
        tiles = [
            (f"{s.get('count', 0)}x / {s.get('total_hours', 0)}h", _clean_text(s.get("label", "")))
            for s in sports[:4]
        ]
    elif sid == "locations":
        home = slide.get("home_turf") or {}
        far = slide.get("farthest_spot") or {}
        sub = f"Home Turf: {_clean_text(home.get('name', ''))} ({home.get('pct', 0)}% of GPS workouts)"
        tiles = [
            (f"{slide.get('places_explored', 0)}", "PLACES"),
            (_dist(home.get("km", 0)), "HOME TURF"),
        ]
        if far and far.get("distance_from_home_km"):
            tiles.append((_dist(far["distance_from_home_km"]), "FARTHEST AWAY"))
            tiles.append((_clean_text(far.get("name", ""))[:18], "FARTHEST SPOT"))
    elif sid == "second_home":
        sb = slide.get("second_base") or {}
        if sb:
            sub = f"Second Base: {_clean_text(sb.get('name', ''))} ({_clean_text(sb.get('month_window', ''))})"
            tiles = [
                (_clean_text(sb.get("name", ""))[:18], "SECOND BASE"),
                (f"{sb.get('count', 0)}", "WORKOUTS"),
                (_dist(sb.get("km", 0)), "DISTANCE"),
                (f"{slide.get('region_count', 0)}", "REGIONS"),
            ]
        else:
            tiles = [(f"{slide.get('region_count', 0)}", "REGIONS")]
    elif sid == "away_moments":
        sub = f"{slide.get('away_sessions', 0)} away workouts totaling {_dist(slide.get('total_away_km', 0))}"
        tiles = [(_u(it.get("value", "")), _clean_text(it.get("label", ""))) for it in (slide.get("items") or [])[:4]]
    elif sid == "rhythm":
        sub = f"Peak month: {slide.get('peak_month', '')} ({slide.get('peak_month_hours', 0)}h) - Favorite day: {slide.get('favorite_day', '')}"
        tiles = [
            (_clean_text(slide.get("peak_month", "")), "PEAK MONTH"),
            (f"{slide.get('peak_month_hours', 0)}h", "PEAK HOURS"),
            (_clean_text(slide.get("favorite_day", "")), "FAVORITE DAY"),
            (_clean_text(slide.get("chill_month", "")), "CHILLEST MONTH"),
        ]
    elif sid == "heatmaps":
        d = slide.get("daily") or {}
        wd = slide.get("weekday") or {}
        sub = f"Training sweet spot: {_clean_text(wd.get('sweet_spot', ''))}"
        tiles = [
            (f"{d.get('best_day_mins', 0)}m", "PEAK DAY"),
            (_clean_text(d.get("best_day_date", "")), "BIGGEST DATE"),
            (f"{d.get('avg_active_mins', 0)}m", "AVG ACTIVE DAY"),
            (_clean_text(wd.get("sweet_spot", ""))[:16], "SWEET SPOT"),
        ]
    elif sid == "streaks":
        sub = f"Longest unbroken streak: {_clean_text(slide.get('streak_window', ''))}"
        tiles = [
            (f"{slide.get('longest_streak', 0)}d", "BEST STREAK"),
            (f"{slide.get('active_days', 0)}d", "ACTIVE DAYS"),
            (f"{slide.get('pct_of_year', 0)}%", "OF THE YEAR"),
            (f"{slide.get('best_week_sessions', 0)}", "BEST WEEK"),
        ]
    elif sid == "steps":
        sub = _clean_text(slide.get("fun_fact") or "")
        tiles = [
            (f"{(slide.get('total_steps', 0) / 1e6):.2f}M", "TOTAL STEPS"),
            (f"{slide.get('avg_steps', 0):,}", "DAILY AVG"),
            (f"{slide.get('best_day_steps', 0):,}", "BEST DAY"),
            (f"{slide.get('days_tracked', 0)}d", "DAYS TRACKED"),
        ]
    elif sid in ("hr_zones", "pace_zones", "power_zones"):
        sub = _clean_text(slide.get("insight") or "")
        zones = sorted(slide.get("zones") or [], key=lambda z: z.get("pct", 0), reverse=True)
        tiles = [
            (f"{z.get('pct', 0)}% ({z.get('hours', 0)}h)", f"{z.get('zone', '')} {_clean_text(z.get('name', ''))[:14]}")
            for z in zones[:4]
        ]
    elif sid == "recovery":
        sub = "Heart rate, sleep score, and Body Battery trends."
        if slide.get("avg_resting_hr") is not None:
            tiles.append((f"{slide['avg_resting_hr']} bpm", "RESTING HR"))
        if slide.get("peak_hr") is not None:
            tiles.append((f"{slide['peak_hr']} bpm", "PEAK HR"))
        if slide.get("avg_sleep_score") is not None:
            tiles.append((f"{slide['avg_sleep_score']}/100", "SLEEP SCORE"))
        if slide.get("avg_body_battery_high") is not None:
            tiles.append((f"{slide['avg_body_battery_high']}/100", "BODY BATTERY"))
    elif sid == "readiness":
        dist = slide.get("distribution") or {}
        sub = _clean_text(slide.get("insight") or "")
        tiles = [
            (f"{slide.get('avg_score', 0)}/100", "AVG READINESS"),
            (f"{dist.get('prime', 0)}d", "PRIME DAYS"),
            (f"{dist.get('high', 0)}d", "HIGH DAYS"),
            (f"{slide.get('avg_workout_day') or '-'}", "WORKOUT DAY AVG"),
        ]
    elif sid == "quirky_awards":
        sub = "Unofficial trophies earned over the last 365 days."
        tiles = [(_u(a.get("stat", "")), _clean_text(a.get("badge", ""))) for a in (slide.get("awards") or [])[:4]]
    elif sid == "yoy":
        sub = f"Comparing {slide.get('curr_year', '')} vs {slide.get('prev_year', '')}"
        for m in (slide.get("metrics") or [])[:4]:
            raw_v = f"{m.get('curr', 0):,} {m.get('unit', '')}".strip()
            tiles.append((_u(raw_v), _clean_text(m.get("label", ""))))

    return (kicker, title, sub, tiles[:4], "Make yours at wrapped.randshift.com")


def render_wrapped_og_png(
    report: dict[str, Any], *, units: str = "imperial", slide_id: str | None = None
) -> bytes:
    """Render a personalized 1200x630 Discord/Twitter/iMessage preview PNG (whole Wrapped or specific slide)."""
    imperial = str(units or "imperial").lower() != "metric"
    c1, c2, c3 = _SLIDE_GRADIENTS.get(slide_id or "finale", _SLIDE_GRADIENTS["finale"])
    base = _make_gradient_bg(OG_WIDTH, OG_HEIGHT, c1, c2, c3).convert("RGBA")
    overlay = Image.new("RGBA", (OG_WIDTH, OG_HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    _draw_contour_waves(draw)

    year = report.get("year", 2026)
    slides = report.get("slides") or []
    finale = next((s for s in slides if s.get("id") == "finale"), {})
    intro = next((s for s in slides if s.get("id") == "intro"), {})
    arch = finale.get("archetype") or {"title": "All-Season Explorer", "tagline": "A full year in motion."}
    athlete = _clean_text(first_name_only(report.get("athlete_name") or finale.get("athlete_name") or "Garmin Athlete"))

    slide_kicker, slide_title, slide_sub, slide_tiles, slide_footer = _extract_slide_preview(
        report, slide_id, imperial=imperial
    )

    if slide_title:
        badge_text = f"GARMIN WRAPPED {year}  |  {slide_kicker}"[:38]
        top_label = f"{athlete.upper()}'S WRAPPED"
        headline = slide_title
        subtitle = slide_sub or "A full year in motion."
        display_stats = slide_tiles
        footer_left = slide_footer
    else:
        badge_text = f"GARMIN WRAPPED {year}"
        top_label = f"{athlete.upper()}'S YEAR IN MOTION"
        headline = _clean_text(arch.get("title") or "All-Season Explorer")
        subtitle = _clean_text(arch.get("tagline") or intro.get("comparison") or "A full year in motion.")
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
        streak = finale.get("longest_streak")
        footer_left = f"Longest Streak: {streak} days  •  Make yours at wrapped.randshift.com" if streak else "Make yours at wrapped.randshift.com"

    _draw_delta_badge(draw, 64, 52, badge_text)

    f_name = _load_font(28, bold=True)
    f_arch = _fit_font(draw, headline[:36], OG_WIDTH - 128, start_size=62, min_size=38, bold=True)
    f_tag = _load_font(26, bold=False)
    f_stat_lbl = _load_font(19, bold=True)
    f_foot = _load_font(22, bold=True)

    draw.text((64, 128), top_label, font=f_name, fill=(255, 209, 102, 255))
    draw.text((64, 170), headline[:36], font=f_arch, fill=(255, 255, 255, 255))
    draw.text((64, 252), subtitle[:76], font=f_tag, fill=(230, 246, 255, 238))

    tx = 64
    ty = 336
    count = max(1, len(display_stats))
    gap = 20
    tw = min(340, (OG_WIDTH - 128 - gap * (count - 1)) // count)
    th = 166
    for val, lbl in display_stats:
        draw.rounded_rectangle(
            [tx, ty, tx + tw, ty + th],
            radius=22,
            fill=(255, 255, 255, 38),
            outline=(255, 255, 255, 76),
            width=2,
        )
        l_font = _fit_font(draw, lbl.upper(), tw - 40, start_size=19, min_size=14, bold=True)
        draw.text((tx + 20, ty + 24), lbl.upper(), font=l_font, fill=(220, 244, 255, 230))
        v_font = _fit_font(draw, val, tw - 40, start_size=42, min_size=22, bold=True)
        draw.text((tx + 20, ty + 74), val, font=v_font, fill=(255, 255, 255, 255))
        tx += tw + gap

    draw.text((64, 548), footer_left, font=f_foot, fill=(255, 255, 255, 225))

    out = Image.alpha_composite(base, overlay).convert("RGB")
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
