"""Garmin Connect activity & daily health analyzer + realistic Demo dataset generator.

Transforms raw Garmin Connect activities and optional daily wellness metrics (steps,
resting HR, sleep scores, Training Readiness, Body Battery) into an adaptive
multi-slide Garmin Wrapped report.
"""

from __future__ import annotations

import math
import random
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Any

SPORT_LABELS: dict[str, tuple[str, str, str]] = {
    "running": ("Running", "🏃", "#007CC3"),
    "trail_running": ("Trail Running", "🏔️", "#00A8E8"),
    "treadmill_running": ("Treadmill", "👟", "#0096D6"),
    "cycling": ("Cycling", "🚴", "#00D4AA"),
    "road_biking": ("Road Cycling", "🚴", "#00D4AA"),
    "mountain_biking": ("Mountain Biking", "🚵", "#10B981"),
    "indoor_cycling": ("Indoor Cycling", "🚲", "#06B6D4"),
    "hiking": ("Hiking", "🥾", "#F59E0B"),
    "walking": ("Walking", "🚶", "#38BDF8"),
    "strength_training": ("Strength", "🏋️", "#8B5CF6"),
    "lap_swimming": ("Swimming", "🏊", "#0EA5E9"),
    "open_water_swimming": ("Open Water Swim", "🌊", "#0284C7"),
    "yoga": ("Yoga & Mobility", "🧘", "#EC4899"),
    "rowing": ("Rowing", "🚣", "#14B8A6"),
    "indoor_rowing": ("Rowing", "🚣", "#14B8A6"),
    "resort_skiing": ("Skiing", "⛷️", "#6366F1"),
    "backcountry_skiing": ("Backcountry Ski", "🎿", "#4F46E5"),
    "hiit": ("HIIT", "⚡", "#F97316"),
    "other": ("Active Session", "🔥", "#007CC3"),
}

# Canonical sport families for "Popular Sport Highlights"
SPORT_FAMILY_MAP: dict[str, tuple[str, str, str]] = {
    "running": ("running", "Running", "🏃"),
    "trail_running": ("running", "Running", "🏃"),
    "treadmill_running": ("running", "Running", "🏃"),
    "cycling": ("biking", "Biking", "🚴"),
    "road_biking": ("biking", "Biking", "🚴"),
    "mountain_biking": ("biking", "Biking", "🚴"),
    "indoor_cycling": ("biking", "Biking", "🚴"),
    "lap_swimming": ("swimming", "Swimming", "🏊"),
    "open_water_swimming": ("swimming", "Swimming", "🏊"),
    "rowing": ("rowing", "Rowing", "🚣"),
    "indoor_rowing": ("rowing", "Rowing", "🚣"),
    "hiking": ("hiking", "Hiking", "🥾"),
    "strength_training": ("strength", "Strength", "🏋️"),
    "walking": ("walking", "Walking", "🚶"),
    "yoga": ("yoga", "Yoga & Mobility", "🧘"),
    "resort_skiing": ("skiing", "Skiing", "⛷️"),
    "backcountry_skiing": ("skiing", "Skiing", "⛷️"),
    "hiit": ("hiit", "HIIT", "⚡"),
}

MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
WEEKDAY_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
TIME_SLOT_LABELS = ["Morning", "Midday", "Evening", "Night"]


def _sport_meta(type_key: str) -> tuple[str, str, str]:
    key = (type_key or "other").lower().strip()
    if key in SPORT_LABELS:
        return SPORT_LABELS[key]
    for candidate, meta in SPORT_LABELS.items():
        if candidate in key or key in candidate:
            return meta
    pretty = key.replace("_", " ").title() or "Active Session"
    return (pretty, "🏅", "#007CC3")


def _sport_family(type_key: str) -> tuple[str, str, str]:
    key = (type_key or "other").lower().strip()
    if key in SPORT_FAMILY_MAP:
        return SPORT_FAMILY_MAP[key]
    for candidate, fam in SPORT_FAMILY_MAP.items():
        if candidate in key:
            return fam
    label, emoji, _ = _sport_meta(key)
    return (key, label, emoji)


def _parse_local_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f"):
        try:
            return datetime.strptime(raw[:19], fmt[: len(raw[:19])])
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _distance_comparison(total_km: float) -> str:
    marathons = total_km / 42.195
    if total_km >= 3500:
        return f"Further than coast-to-coast across the US ({marathons:.0f} marathons)"
    if total_km >= 1500:
        return f"Like traveling from San Francisco to Denver ({marathons:.0f} marathons)"
    if total_km >= 600:
        return f"Longer than San Francisco to Los Angeles ({marathons:.0f} marathons)"
    if total_km >= 150:
        return f"That's {marathons:.1f} full marathons under your belt"
    if total_km >= 42:
        return f"Equal to {marathons:.1f} marathons of pure grit"
    return "Every kilometer counted — momentum built!"


def _elevation_comparison(total_elev_m: float) -> str:
    everests = total_elev_m / 8848.86
    if everests >= 1.0:
        return f"{everests:.1f}× the height of Mt. Everest"
    empire_states = total_elev_m / 443.2
    if empire_states >= 2.0:
        return f"{empire_states:.0f}× the Empire State Building"
    return f"{total_elev_m:,.0f} m of vertical grit"


def compute_archetype_from_signals(signals: dict[str, Any]) -> dict[str, str]:
    """Derive Athlete Archetype dynamically from compact aggregate signals.

    Because this runs purely on lightweight numeric signals (never raw Garmin data),
    we can tune or add categories on the fly without re-syncing from Garmin.
    """
    fam_counts: dict[str, int] = dict(signals.get("sport_family_counts") or {})
    total_activities = max(int(signals.get("total_activities") or sum(fam_counts.values()) or 0), 1)
    total_elev_m = float(signals.get("total_elev_m") or 0.0)
    outdoor_count = max(int(signals.get("outdoor_count") or 0), 1)
    avg_outdoor_elev = total_elev_m / outdoor_count

    long_runs_6mi = int(signals.get("long_runs_6mi") or 0)
    total_runs = int(signals.get("total_runs") or fam_counts.get("running") or 0)

    early_ratio = float(signals.get("early_ratio") or 0.0)
    night_ratio = float(signals.get("night_ratio") or 0.0)
    longest_streak = int(signals.get("longest_streak") or 0)
    places_explored = int(signals.get("places_explored") or 0)
    max_away_km = float(signals.get("max_away_km") or 0.0)

    swim_c = fam_counts.get("swimming", 0)
    bike_c = fam_counts.get("biking", 0)
    run_c = fam_counts.get("running", 0)
    row_c = fam_counts.get("rowing", 0)
    strength_hiit_c = fam_counts.get("strength", 0) + fam_counts.get("hiit", 0)

    sorted_fams = sorted(fam_counts.items(), key=lambda kv: kv[1], reverse=True)
    top_fam = sorted_fams[0][0] if sorted_fams else "other"
    top_fam_share = (sorted_fams[0][1] / total_activities) if sorted_fams else 0.0
    distinct_fams = sum(1 for _, c in fam_counts.items() if c >= 2)

    # 1. Triple Threat (Triathlete: Swim + Bike + Run)
    if swim_c >= 3 and bike_c >= 3 and run_c >= 3 and (swim_c + bike_c + run_c) / total_activities >= 0.50:
        return {
            "title": "Triple Threat",
            "emoji": "🏊🚴🏃",
            "tagline": "Water, wheels, and pavement — you're built for all three.",
        }

    # 2. Vertical Hunter (high total climb AND genuinely mountainous sessions)
    if total_elev_m >= 18000 and avg_outdoor_elev >= 150:
        return {
            "title": "Vertical Hunter",
            "emoji": "🏔️",
            "tagline": "Flat routes bore you. If there's a ridge, you're climbing it.",
        }

    # 3. Long-Haul Runner (lots of 6+ mile / 9.65+ km runs)
    if long_runs_6mi >= 15 or (long_runs_6mi >= 8 and total_runs > 0 and (long_runs_6mi / total_runs) >= 0.40):
        return {
            "title": "Long-Haul Runner",
            "emoji": "🏃",
            "tagline": "Anything under 6 miles is just your warm-up.",
        }

    # 4. Erg & Oar Machine (Rowing specialist)
    if top_fam == "rowing" or row_c >= 25:
        return {
            "title": "Erg & Oar Machine",
            "emoji": "🚣",
            "tagline": "Stroke by stroke, meter by meter — pure flywheel grit.",
        }

    # 5. Water Engine (Swimming specialist)
    if top_fam == "swimming" or swim_c >= 25:
        return {
            "title": "Water Engine",
            "emoji": "🏊",
            "tagline": "More comfortable chasing the black line than dry land.",
        }

    # 6. Iron & Sweat (Strength / HIIT focus)
    if strength_hiit_c / total_activities >= 0.40:
        return {
            "title": "Iron & Sweat",
            "emoji": "🏋️",
            "tagline": "Heavy lifts, high output, zero shortcuts.",
        }

    # 7. Cadence Captain (Cycling focus)
    if top_fam == "biking" and bike_c / total_activities >= 0.35:
        return {
            "title": "Cadence Captain",
            "emoji": "🚴",
            "tagline": "Two wheels, big watts, and endless horizon ahead.",
        }

    # 8. Streak Machine (30+ day unbroken streak)
    if longest_streak >= 30:
        return {
            "title": "Streak Machine",
            "emoji": "🔥",
            "tagline": "Rest days are optional — consistency is your superpower.",
        }

    # 9. Jet-Set Athlete (frequent traveler)
    if places_explored >= 4 and max_away_km >= 500:
        return {
            "title": "Jet-Set Athlete",
            "emoji": "✈️",
            "tagline": "Passport stamped, running shoes always packed.",
        }

    # 10. Dawn Patrol Legend
    if early_ratio >= 0.50:
        return {
            "title": "Dawn Patrol Legend",
            "emoji": "🌅",
            "tagline": "You're logging miles before most people hit snooze.",
        }

    # 11. After-Hours Mover
    if night_ratio >= 0.40:
        return {
            "title": "After-Hours Mover",
            "emoji": "🌙",
            "tagline": "While the city winds down, your heart rate ramps up.",
        }

    # 12. True Hybrid Athlete (4+ sport families, balanced — no single sport > 40%)
    if distinct_fams >= 4 and top_fam_share <= 0.40:
        return {
            "title": "True Hybrid Athlete",
            "emoji": "⚡",
            "tagline": "No weak links — you train evenly across every discipline.",
        }

    # 13. Endurance Engine (Running primary)
    if top_fam == "running":
        return {
            "title": "Endurance Engine",
            "emoji": "🏃",
            "tagline": "Consistent cadence, relentless stride, unstoppable year.",
        }

    # 14. All-Season Explorer (fallback)
    return {
        "title": "All-Season Explorer",
        "emoji": "🧭",
        "tagline": "Showing up week after week and making every session count.",
    }


def refresh_report_archetype(report: dict[str, Any]) -> dict[str, Any]:
    """Recompute Athlete Archetype on read from stored signals (or legacy slide data)."""
    signals = report.get("archetype_signals")
    if not isinstance(signals, dict):
        # Backfill signals from legacy saved reports so older /w/<id> links also benefit
        slides = {s.get("id"): s for s in (report.get("slides") or []) if isinstance(s, dict)}
        intro = slides.get("intro") or {}
        dna = slides.get("sport_dna") or {}
        prs = slides.get("prs") or {}
        rhythm = slides.get("rhythm") or {}
        streaks = slides.get("streaks") or {}
        locs = slides.get("locations") or {}

        fam_counts: Counter[str] = Counter()
        for item in dna.get("breakdown") or []:
            fam_key, _, _ = _sport_family(str(item.get("key") or "other"))
            fam_counts[fam_key] += int(item.get("count") or 0)

        tod = rhythm.get("time_of_day") or {}
        total_act = max(int(intro.get("total_activities") or sum(fam_counts.values()) or 0), 1)
        outdoor_c = fam_counts.get("running", 0) + fam_counts.get("biking", 0) + fam_counts.get("hiking", 0)
        farthest = locs.get("farthest_spot") or {}
        signals = {
            "sport_family_counts": dict(fam_counts),
            "total_activities": total_act,
            "total_elev_m": float(prs.get("total_elevation_m") or 0),
            "outdoor_count": max(outdoor_c, 1),
            "long_runs_6mi": 0,
            "total_runs": fam_counts.get("running", 0),
            "early_ratio": float(tod.get("morning") or 0) / total_act,
            "night_ratio": (float(tod.get("evening") or 0) + float(tod.get("night") or 0)) / total_act,
            "longest_streak": int(streaks.get("longest_streak") or 0),
            "places_explored": int(locs.get("places_explored") or 0),
            "max_away_km": float(farthest.get("distance_from_home_km") or 0),
            "total_hours": float(intro.get("total_hours") or 0),
        }

    fresh_arch = compute_archetype_from_signals(signals)
    for slide in report.get("slides") or []:
        if not isinstance(slide, dict):
            continue
        if slide.get("id") == "sport_dna":
            slide["title"] = fresh_arch["title"]
            slide["archetype"] = fresh_arch
        elif slide.get("id") == "finale":
            slide["archetype"] = fresh_arch
    return report


def _build_hr_zones_slide(activities: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Aggregate time spent in Garmin Heart Rate Zones 1-5."""
    zone_secs = [0.0] * 5
    has_native = False

    for act in activities:
        z_vals = [float(act.get(f"hrTimeInZone_{i}") or 0.0) for i in range(1, 6)]
        if sum(z_vals) > 0:
            has_native = True
            for i in range(5):
                zone_secs[i] += z_vals[i]

    # Fallback: if no native hrTimeInZone fields exist, estimate from activity averageHR
    if not has_native:
        max_seen_hr = max((int(a.get("maxHR") or 0) for a in activities), default=0)
        est_max = max(max_seen_hr, 185) if max_seen_hr > 120 else 185
        for act in activities:
            avg_hr = float(act.get("averageHR") or 0.0)
            dur = float(act.get("duration") or 0.0)
            if avg_hr <= 40 or dur <= 0:
                continue
            pct = avg_hr / est_max
            idx = 0 if pct < 0.60 else 1 if pct < 0.70 else 2 if pct < 0.80 else 3 if pct < 0.90 else 4
            zone_secs[idx] += dur

    total_secs = sum(zone_secs)
    if total_secs < 300:  # Need at least 5 mins of HR data
        return None

    meta = [
        ("Z1", "Warm-Up & Recovery", "#94A3B8"),
        ("Z2", "Easy Aerobic Base", "#38BDF8"),
        ("Z3", "Tempo & Aerobic", "#34D399"),
        ("Z4", "Lactate Threshold", "#FBBF24"),
        ("Z5", "Peak VO2 / Max", "#FB7185"),
    ]
    zones = []
    for i, (code, name, color) in enumerate(meta):
        hrs = round(zone_secs[i] / 3600.0, 1)
        pct = int(round((zone_secs[i] / total_secs) * 100))
        zones.append({"zone": code, "name": name, "color": color, "hours": hrs, "pct": pct})

    dominant = max(zones, key=lambda z: z["pct"])
    easy_pct = zones[0]["pct"] + zones[1]["pct"]
    hard_pct = zones[3]["pct"] + zones[4]["pct"]
    if easy_pct >= 65:
        insight = f"Classic endurance engine: {easy_pct}% of your heart-rate time was spent building aerobic base (Z1–Z2)."
    elif hard_pct >= 35:
        insight = f"High-octane year: {hard_pct}% of your time was in Threshold & Max zones (Z4–Z5)."
    else:
        insight = f"Balanced motor: your biggest share ({dominant['pct']}%) was in {dominant['zone']} ({dominant['name']})."

    return {
        "id": "hr_zones",
        "kicker": "HEART RATE ZONES",
        "title": f"Most Time in {dominant['zone']} — {dominant['name']}",
        "total_hours": round(total_secs / 3600.0, 1),
        "source": "garmin_zones" if has_native else "estimated_hr",
        "zones": zones,
        "insight": insight,
    }


def _build_pace_zones_slide(activities: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Aggregate running time & distance across 5 intuitive Running Pace Zones."""
    # Speed thresholds in m/s corresponding to /mi & /km bands:
    # Z1 Easy: > 10:00/mi (> 6:13/km) => < 2.682 m/s
    # Z2 Base: 8:30-10:00/mi (5:17-6:13/km) => 2.682 - 3.155 m/s
    # Z3 Tempo: 7:30-8:30/mi (4:40-5:17/km) => 3.155 - 3.576 m/s
    # Z4 Threshold: 6:30-7:30/mi (4:02-4:40/km) => 3.576 - 4.126 m/s
    # Z5 Speed: < 6:30/mi (< 4:02/km) => >= 4.126 m/s
    zone_secs = [0.0] * 5
    zone_km = [0.0] * 5
    run_count = 0

    for act in activities:
        atype = ((act.get("activityType") or {}).get("typeKey") or act.get("typeKey") or "").lower()
        if "running" not in atype:
            continue
        spd = float(act.get("averageSpeed") or 0.0)
        dur = float(act.get("duration") or 0.0)
        dist = float(act.get("distance") or 0.0)
        if spd <= 0.5 or dur <= 60:
            continue
        run_count += 1
        if spd < 2.682:
            idx = 0
        elif spd < 3.155:
            idx = 1
        elif spd < 3.576:
            idx = 2
        elif spd < 4.126:
            idx = 3
        else:
            idx = 4
        zone_secs[idx] += dur
        zone_km[idx] += dist / 1000.0

    total_secs = sum(zone_secs)
    if run_count < 3 or total_secs < 600:
        return None

    meta = [
        ("Z1", "Easy / Recovery", "> 6:13 /km", "> 10:00 /mi", "#94A3B8"),
        ("Z2", "Aerobic Base", "5:17–6:13 /km", "8:30–10:00 /mi", "#38BDF8"),
        ("Z3", "Steady / Tempo", "4:40–5:17 /km", "7:30–8:30 /mi", "#34D399"),
        ("Z4", "Threshold", "4:02–4:40 /km", "6:30–7:30 /mi", "#FBBF24"),
        ("Z5", "Speed / Race", "< 4:02 /km", "< 6:30 /mi", "#FB7185"),
    ]
    zones = []
    for i, (code, name, range_km, range_mi, color) in enumerate(meta):
        hrs = round(zone_secs[i] / 3600.0, 1)
        pct = int(round((zone_secs[i] / total_secs) * 100))
        zones.append(
            {
                "zone": code,
                "name": name,
                "range_metric": range_km,
                "range_imperial": range_mi,
                "color": color,
                "hours": hrs,
                "km": round(zone_km[i], 1),
                "pct": pct,
            }
        )

    dominant = max(zones, key=lambda z: z["pct"])
    return {
        "id": "pace_zones",
        "kicker": "RUNNING PACE ZONES",
        "title": f"Cruising Pace: {dominant['name']}",
        "total_hours": round(total_secs / 3600.0, 1),
        "run_count": run_count,
        "zones": zones,
        "insight": f"Across {run_count} runs, {dominant['pct']}% of your running time was in {dominant['zone']} ({dominant['name']}).",
    }


def _build_power_zones_slide(activities: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Aggregate time spent in Garmin Power Zones (Cycling & Running Power)."""
    zone_secs = [0.0] * 5
    power_activities = 0

    for act in activities:
        z1 = float(act.get("powerTimeInZone_1") or 0.0)
        z2 = float(act.get("powerTimeInZone_2") or 0.0)
        z3 = float(act.get("powerTimeInZone_3") or 0.0)
        z4 = float(act.get("powerTimeInZone_4") or 0.0)
        z5 = (
            float(act.get("powerTimeInZone_5") or 0.0)
            + float(act.get("powerTimeInZone_6") or 0.0)
            + float(act.get("powerTimeInZone_7") or 0.0)
        )
        s = z1 + z2 + z3 + z4 + z5
        if s > 0:
            power_activities += 1
            zone_secs[0] += z1
            zone_secs[1] += z2
            zone_secs[2] += z3
            zone_secs[3] += z4
            zone_secs[4] += z5

    total_secs = sum(zone_secs)
    if total_secs < 300:
        return None

    meta = [
        ("Z1", "Active Recovery", "#94A3B8"),
        ("Z2", "Endurance", "#38BDF8"),
        ("Z3", "Tempo", "#34D399"),
        ("Z4", "Threshold (FTP)", "#FBBF24"),
        ("Z5+", "VO2 / Anaerobic", "#FB7185"),
    ]
    zones = []
    for i, (code, name, color) in enumerate(meta):
        hrs = round(zone_secs[i] / 3600.0, 1)
        pct = int(round((zone_secs[i] / total_secs) * 100))
        zones.append({"zone": code, "name": name, "color": color, "hours": hrs, "pct": pct})

    dominant = max(zones, key=lambda z: z["pct"])
    ftp_plus_hrs = round((zone_secs[3] + zone_secs[4]) / 3600.0, 1)
    return {
        "id": "power_zones",
        "kicker": "POWER ZONES",
        "title": f"{round(total_secs / 3600.0, 1)} hrs of Wattage",
        "total_hours": round(total_secs / 3600.0, 1),
        "power_activities": power_activities,
        "zones": zones,
        "insight": f"You logged {ftp_plus_hrs} hrs at Threshold (Z4) or above across {power_activities} power-tracked sessions.",
    }


def _longest_streak(active_dates: set[date]) -> tuple[int, str | None, str | None]:
    if not active_dates:
        return 0, None, None
    sorted_days = sorted(active_dates)
    best_len = 1
    best_start = sorted_days[0]
    best_end = sorted_days[0]
    cur_len = 1
    cur_start = sorted_days[0]
    for i in range(1, len(sorted_days)):
        if (sorted_days[i] - sorted_days[i - 1]).days == 1:
            cur_len += 1
        else:
            if cur_len > best_len:
                best_len = cur_len
                best_start = cur_start
                best_end = sorted_days[i - 1]
            cur_len = 1
            cur_start = sorted_days[i]
    if cur_len > best_len:
        best_len = cur_len
        best_start = cur_start
        best_end = sorted_days[-1]
    return best_len, best_start.strftime("%b %d"), best_end.strftime("%b %d")


def _pct_delta(curr: float, prev: float) -> float | None:
    if prev <= 0:
        return None
    return round(((curr - prev) / prev) * 100.0, 1)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _format_location_with_region(
    base_name: str,
    centroid: tuple[float, float] | None,
    reverse_geocode_fn: Any | None = None,
) -> tuple[str, str | None]:
    """Ensure a location string includes state or country when possible.

    Returns (display_name, region) where region is the state or country.
    """
    if "," in base_name:
        parts = [p.strip() for p in base_name.split(",") if p.strip()]
        if len(parts) >= 2:
            return base_name, parts[-1]

    if centroid is not None and reverse_geocode_fn is not None:
        try:
            geo = reverse_geocode_fn(round(centroid[0], 2), round(centroid[1], 2))
            if isinstance(geo, dict):
                country_code = str(geo.get("country_code") or "").lower()
                state = (geo.get("state") or "").strip()
                country = (geo.get("country") or "").strip()
                city = (geo.get("city") or "").strip()
                # Prefer State for US/CA/AU, otherwise Country (or "State, Country")
                region = state if (country_code in ("us", "ca", "au") and state) else (country or state)
                label = base_name
                if label.startswith("Area (") and city:
                    label = city
                if region and region.lower() not in label.lower():
                    return f"{label}, {region}", region
                return label, (region or None)
        except Exception:
            pass

    return base_name, None


def _season_label_from_months(months: list[int]) -> tuple[str, str]:
    """Return (season_title, month_window_str) for a list of 1-based month ints."""
    if not months:
        return "Second Base", ""
    unique_m = sorted(set(months))
    if len(unique_m) == 1:
        window = MONTH_NAMES[unique_m[0] - 1]
    else:
        window = f"{MONTH_NAMES[unique_m[0] - 1]} – {MONTH_NAMES[unique_m[-1] - 1]}"
    if all(m in (6, 7, 8) for m in unique_m):
        return "Your Summer Base", window
    if all(m in (12, 1, 2) for m in unique_m):
        return "Your Winter Escape", window
    if all(m in (3, 4, 5) for m in unique_m):
        return "Your Spring Base", window
    if all(m in (9, 10, 11) for m in unique_m):
        return "Your Fall Getaway", window
    return "Your Home Away From Home", window


def _build_travel_slides(
    activities: list[dict[str, Any]],
    reverse_geocode_fn: Any | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]:
    """Build (locations, second_home, away_moments) slides without storing raw GPS coordinates."""
    loc_counts: Counter[str] = Counter()
    loc_km: defaultdict[str, float] = defaultdict(float)
    loc_hours: defaultdict[str, float] = defaultdict(float)
    loc_coords: defaultdict[str, list[tuple[float, float]]] = defaultdict(list)
    loc_best_act: dict[str, dict[str, Any]] = {}
    loc_acts: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    gps_total = 0

    for act in activities:
        raw_loc = (act.get("locationName") or "").strip()
        lat = act.get("startLatitude")
        lon = act.get("startLongitude")
        has_coords = isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and (lat != 0 or lon != 0)

        if not raw_loc and not has_coords:
            continue

        loc_name = raw_loc if raw_loc else f"Area ({lat:.1f}°, {lon:.1f}°)"
        gps_total += 1
        loc_counts[loc_name] += 1
        loc_km[loc_name] += float(act.get("distance") or 0.0) / 1000.0
        loc_hours[loc_name] += float(act.get("duration") or 0.0) / 3600.0
        loc_acts[loc_name].append(act)
        if has_coords:
            loc_coords[loc_name].append((float(lat), float(lon)))

        prev_best = loc_best_act.get(loc_name)
        if prev_best is None or float(act.get("duration") or 0) > float(prev_best.get("duration") or 0):
            loc_best_act[loc_name] = act

    if gps_total == 0 or not loc_counts:
        return None, None, None

    home_raw, home_count = loc_counts.most_common(1)[0]
    home_pct = int(round((home_count / gps_total) * 100))
    home_km = round(loc_km[home_raw], 1)

    home_centroid: tuple[float, float] | None = None
    if loc_coords[home_raw]:
        pts = loc_coords[home_raw]
        home_centroid = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))

    # Cache (display, region) per unique location cluster (limit geocoding to top 10 clusters for speed)
    resolved_loc: dict[str, tuple[str, str | None]] = {}
    home_display, home_region = _format_location_with_region(home_raw, home_centroid, reverse_geocode_fn)
    resolved_loc[home_raw] = (home_display, home_region)

    away_spots = []
    farthest_spot = None
    top_names = [n for n, _ in loc_counts.most_common(10)]
    for name, count in loc_counts.most_common():
        if name == home_raw:
            continue
        centroid: tuple[float, float] | None = None
        dist_from_home_km = None
        if loc_coords[name]:
            pts = loc_coords[name]
            centroid = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
            if home_centroid:
                dist_from_home_km = int(round(_haversine_km(home_centroid[0], home_centroid[1], centroid[0], centroid[1])))

        geo_fn = reverse_geocode_fn if name in top_names else None
        display, region = _format_location_with_region(name, centroid, geo_fn)
        resolved_loc[name] = (display, region)

        best = loc_best_act[name]
        atype = (best.get("activityType") or {}).get("typeKey") or best.get("typeKey") or "other"
        _, emoji, _ = _sport_meta(atype)
        spot = {
            "raw_name": name,
            "name": display,
            "region": region,
            "count": count,
            "km": round(loc_km[name], 1),
            "hours": round(loc_hours[name], 1),
            "distance_from_home_km": dist_from_home_km,
            "highlight_activity": best.get("activityName") or _sport_meta(atype)[0],
            "emoji": emoji,
        }
        away_spots.append(spot)
        if dist_from_home_km is not None:
            if farthest_spot is None or dist_from_home_km > (farthest_spot["distance_from_home_km"] or 0):
                farthest_spot = spot

    # Ensure farthest_spot is geocoded even if it wasn't in top 10 by frequency
    if farthest_spot is not None and farthest_spot["region"] is None and reverse_geocode_fn is not None:
        raw_f = farthest_spot["raw_name"]
        if loc_coords[raw_f]:
            pts = loc_coords[raw_f]
            c = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
            display, region = _format_location_with_region(raw_f, c, reverse_geocode_fn)
            farthest_spot["name"] = display
            farthest_spot["region"] = region
            resolved_loc[raw_f] = (display, region)

    away_spots_by_dist = sorted(
        away_spots, key=lambda s: (s["distance_from_home_km"] or 0, s["count"]), reverse=True
    )

    def _clean_spot(s: dict[str, Any] | None) -> dict[str, Any] | None:
        if s is None:
            return None
        return {k: v for k, v in s.items() if k != "raw_name"}

    locations_slide = {
        "id": "locations",
        "kicker": "WHERE YOU MOVED",
        "title": "Home Turf & Away Adventures",
        "places_explored": len(loc_counts),
        "home_turf": {
            "name": home_display,
            "region": home_region,
            "count": home_count,
            "pct": home_pct,
            "km": home_km,
        },
        "farthest_spot": _clean_spot(farthest_spot),
        "away_spots": [_clean_spot(s) for s in away_spots_by_dist[:4]],
    }

    # --- Slide B: Home Away From Home (Second Base + State/Country Passport) ---
    second_home_slide = None
    region_counts: Counter[str] = Counter()
    region_acts: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    region_dists: defaultdict[str, list[int]] = defaultdict(list)
    for raw_name, acts_list in loc_acts.items():
        disp, reg = resolved_loc.get(raw_name, (raw_name, None))
        bucket = reg or disp
        region_counts[bucket] += len(acts_list)
        region_acts[bucket].extend(acts_list)
        if raw_name != home_raw and home_centroid and loc_coords[raw_name]:
            pts = loc_coords[raw_name]
            c = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
            region_dists[bucket].append(int(round(_haversine_km(home_centroid[0], home_centroid[1], c[0], c[1]))))

    home_bucket = home_region or home_display
    passport = [
        {"region": reg, "count": cnt, "is_home": (reg == home_bucket)}
        for reg, cnt in region_counts.most_common(8)
    ]

    # Pick #1 most-visited away region (or #1 most-visited away spot if all in same region)
    away_region_candidates = [(reg, cnt) for reg, cnt in region_counts.most_common() if reg != home_bucket and cnt >= 2]
    second_base = None
    if away_region_candidates:
        sb_name, sb_count = away_region_candidates[0]
        sb_acts = region_acts[sb_name]
        sb_dist_away = int(round(sum(region_dists[sb_name]) / len(region_dists[sb_name]))) if region_dists[sb_name] else None
    else:
        away_spot_candidates = sorted([s for s in away_spots if s["count"] >= 2], key=lambda s: s["count"], reverse=True)
        if away_spot_candidates:
            top_s = away_spot_candidates[0]
            sb_name = top_s["name"]
            sb_count = top_s["count"]
            sb_acts = loc_acts[top_s["raw_name"]]
            sb_dist_away = top_s["distance_from_home_km"]
        else:
            sb_acts = []
            sb_name = ""
            sb_count = 0
            sb_dist_away = None

    if sb_acts and sb_count >= 2:
        sb_months = []
        sb_sports: Counter[str] = Counter()
        sb_km = 0.0
        sb_hrs = 0.0
        for a in sb_acts:
            dt = _parse_local_dt(a.get("startTimeLocal") or a.get("startTimeGMT"))
            if dt:
                sb_months.append(dt.month)
            atype = (a.get("activityType") or {}).get("typeKey") or a.get("typeKey") or "other"
            sb_sports[atype] += 1
            sb_km += float(a.get("distance") or 0.0) / 1000.0
            sb_hrs += float(a.get("duration") or 0.0) / 3600.0
        season_title, month_window = _season_label_from_months(sb_months)
        top_sb_key = sb_sports.most_common(1)[0][0]
        sb_sport_lbl, sb_sport_emoji, _ = _sport_meta(top_sb_key)
        second_base = {
            "name": sb_name,
            "season_title": season_title,
            "month_window": month_window,
            "count": sb_count,
            "km": round(sb_km, 1),
            "hours": round(sb_hrs, 1),
            "distance_from_home_km": sb_dist_away,
            "top_sport": f"{sb_sport_emoji} {sb_sport_lbl}",
        }

    if second_base or len(passport) >= 2:
        second_home_slide = {
            "id": "second_home",
            "kicker": "HOME AWAY FROM HOME",
            "title": second_base["season_title"] if second_base else f"{len(passport)} Regions Explored",
            "second_base": second_base,
            "passport": passport,
            "region_count": len(region_counts),
        }

    # --- Slide C: Biggest Away Moments (Travel Superlatives) ---
    away_moments_slide = None
    away_acts_all: list[tuple[dict[str, Any], str, int | None]] = []
    away_month_counts: Counter[int] = Counter()
    total_away_km = 0.0
    for s in away_spots:
        raw_n = s["raw_name"]
        disp_n = s["name"]
        d_home = s["distance_from_home_km"]
        for a in loc_acts[raw_n]:
            away_acts_all.append((a, disp_n, d_home))
            total_away_km += float(a.get("distance") or 0.0) / 1000.0
            dt = _parse_local_dt(a.get("startTimeLocal") or a.get("startTimeGMT"))
            if dt:
                away_month_counts[dt.month] += 1

    if away_acts_all:
        items = []
        if farthest_spot and farthest_spot.get("distance_from_home_km"):
            items.append(
                {
                    "emoji": "🌍",
                    "label": "Farthest From Home",
                    "value": f"{farthest_spot['distance_from_home_km']:,} km",
                    "sub": f"{farthest_spot['name']} • {farthest_spot['highlight_activity']}",
                }
            )
        longest_away_dist = max(away_acts_all, key=lambda t: float(t[0].get("distance") or 0.0))
        if float(longest_away_dist[0].get("distance") or 0.0) > 0:
            ld_km = round(float(longest_away_dist[0]["distance"]) / 1000.0, 1)
            items.append(
                {
                    "emoji": "🗺️",
                    "label": "Longest Away Workout",
                    "value": f"{ld_km} km",
                    "sub": f"{longest_away_dist[1]} • {longest_away_dist[0].get('activityName') or 'Away Session'}",
                }
            )
        biggest_away_climb = max(away_acts_all, key=lambda t: float(t[0].get("elevationGain") or 0.0))
        if float(biggest_away_climb[0].get("elevationGain") or 0.0) >= 100:
            el_m = int(round(float(biggest_away_climb[0]["elevationGain"])))
            items.append(
                {
                    "emoji": "⛰️",
                    "label": "Biggest Away Climb",
                    "value": f"{el_m:,} m",
                    "sub": f"{biggest_away_climb[1]} • {biggest_away_climb[0].get('activityName') or 'Mountain Effort'}",
                }
            )
        else:
            longest_away_dur = max(away_acts_all, key=lambda t: float(t[0].get("duration") or 0.0))
            mins = int(round(float(longest_away_dur[0].get("duration") or 0.0) / 60.0))
            hrs, rem = divmod(mins, 60)
            items.append(
                {
                    "emoji": "⏱️",
                    "label": "Longest Away Grind",
                    "value": f"{hrs}h {rem}m" if hrs else f"{rem}m",
                    "sub": f"{longest_away_dur[1]} • {longest_away_dur[0].get('activityName') or 'Away Session'}",
                }
            )
        if away_month_counts:
            top_m, top_m_cnt = away_month_counts.most_common(1)[0]
            items.append(
                {
                    "emoji": "📅",
                    "label": "Most Traveled Month",
                    "value": MONTH_NAMES[top_m - 1],
                    "sub": f"{top_m_cnt} away workout{'s' if top_m_cnt != 1 else ''}",
                }
            )

        away_moments_slide = {
            "id": "away_moments",
            "kicker": "TRAVEL SUPERLATIVES",
            "title": "Biggest Away Moments",
            "away_sessions": len(away_acts_all),
            "total_away_km": round(total_away_km, 1),
            "items": items[:4],
        }

    return locations_slide, second_home_slide, away_moments_slide


def _quantize_level(val: float, max_val: float) -> int:
    if val <= 0 or max_val <= 0:
        return 0
    ratio = val / max_val
    if ratio <= 0.25:
        return 1
    if ratio <= 0.50:
        return 2
    if ratio <= 0.75:
        return 3
    return 4


def _build_heatmaps_slide(
    day_minutes: dict[date, float],
    weekday_slot_minutes: list[list[float]],
    weekday_slot_counts: list[list[int]],
    end_date: date,
) -> dict[str, Any] | None:
    """Build both (a) 365-day daily workout-time calendar heatmap and (b) day-of-week × time-slot heatmap."""
    if not day_minutes:
        return None

    # Align calendar start to the Monday ~52 weeks ago so rows are Mon..Sun
    raw_start = end_date - timedelta(days=364)
    start_monday = raw_start - timedelta(days=raw_start.weekday())
    total_days = (end_date - start_monday).days + 1
    max_day_min = max(day_minutes.values(), default=0.0)
    # Cap normalization at p95-ish or max so one 8-hour epic doesn't wash out normal days
    sorted_nonzero = sorted(m for m in day_minutes.values() if m > 0)
    scale_cap = sorted_nonzero[int(len(sorted_nonzero) * 0.92)] if len(sorted_nonzero) >= 10 else max_day_min
    scale_cap = max(scale_cap, 30.0)

    calendar_cells = []
    for i in range(total_days):
        d = start_monday + timedelta(days=i)
        mins = round(day_minutes.get(d, 0.0))
        calendar_cells.append(
            {
                "date": d.isoformat(),
                "mins": mins,
                "level": _quantize_level(mins, scale_cap),
            }
        )

    best_day, best_mins = max(day_minutes.items(), key=lambda kv: kv[1])
    avg_active_mins = int(round(sum(day_minutes.values()) / max(len(day_minutes), 1)))

    # Weekday x Time-of-Day matrix
    max_cell = max((m for row in weekday_slot_minutes for m in row), default=0.0)
    weekday_totals = [round(sum(row) / 60.0, 1) for row in weekday_slot_minutes]
    max_wd_hrs = max(weekday_totals, default=1.0)
    weekday_rows = []
    best_combo = (0, 0, -1.0)
    for wd in range(7):
        cells = []
        for slot in range(4):
            mins = round(weekday_slot_minutes[wd][slot])
            cnt = weekday_slot_counts[wd][slot]
            if mins > best_combo[2]:
                best_combo = (wd, slot, float(mins))
            cells.append(
                {
                    "slot": TIME_SLOT_LABELS[slot],
                    "mins": mins,
                    "count": cnt,
                    "level": _quantize_level(mins, max_cell),
                }
            )
        weekday_rows.append(
            {
                "day": WEEKDAY_SHORT[wd],
                "full_day": WEEKDAY_NAMES[wd],
                "total_hours": weekday_totals[wd],
                "pct": int(round((weekday_totals[wd] / max(max_wd_hrs, 0.1)) * 100)),
                "cells": cells,
            }
        )

    return {
        "id": "heatmaps",
        "kicker": "WORKOUT HEATMAPS",
        "title": "When & How Long You Trained",
        "daily": {
            "cells": calendar_cells,
            "best_day_date": best_day.strftime("%b %d"),
            "best_day_mins": int(round(best_mins)),
            "avg_active_mins": avg_active_mins,
        },
        "weekday": {
            "slots": TIME_SLOT_LABELS,
            "rows": weekday_rows,
            "sweet_spot": f"{WEEKDAY_NAMES[best_combo[0]]} {TIME_SLOT_LABELS[best_combo[1]]}",
        },
    }


def _build_sport_highlights_slide(
    activities: list[dict[str, Any]], min_sessions: int = 3
) -> dict[str, Any] | None:
    """Build tailored highlights for each popular sport with >= min_sessions exercises."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    family_meta: dict[str, tuple[str, str]] = {}

    for act in activities:
        atype = (act.get("activityType") or {}).get("typeKey") or act.get("typeKey") or "other"
        fam_key, fam_label, fam_emoji = _sport_family(atype)
        grouped[fam_key].append(act)
        family_meta[fam_key] = (fam_label, fam_emoji)

    qualifying = [
        (fam_key, acts)
        for fam_key, acts in grouped.items()
        if len(acts) >= min_sessions
    ]
    if not qualifying:
        return None

    qualifying.sort(key=lambda kv: len(kv[1]), reverse=True)
    sports_out = []

    for fam_key, acts in qualifying[:5]:
        label, emoji = family_meta[fam_key]
        count = len(acts)
        total_km = round(sum(float(a.get("distance") or 0) for a in acts) / 1000.0, 1)
        total_hrs = round(sum(float(a.get("duration") or 0) for a in acts) / 3600.0, 1)
        total_elev = int(round(sum(float(a.get("elevationGain") or 0) for a in acts)))

        longest_dist_act = max(acts, key=lambda a: float(a.get("distance") or 0))
        longest_dur_act = max(acts, key=lambda a: float(a.get("duration") or 0))
        biggest_climb_act = max(acts, key=lambda a: float(a.get("elevationGain") or 0))
        biggest_cal_act = max(acts, key=lambda a: float(a.get("calories") or 0))

        highlights = []
        if fam_key == "running":
            max_km = round(float(longest_dist_act.get("distance") or 0) / 1000.0, 1)
            highlights.append({"label": "Longest Run", "value": f"{max_km} km", "sub": longest_dist_act.get("activityName") or "Distance PR"})
            speed_cands = [a for a in acts if float(a.get("distance") or 0) >= 1000 and float(a.get("averageSpeed") or 0) > 0]
            if speed_cands:
                fastest = max(speed_cands, key=lambda a: float(a["averageSpeed"]))
                p_sec = int(round(1000.0 / float(fastest["averageSpeed"])))
                pm, ps = divmod(p_sec, 60)
                highlights.append({"label": "Fastest Pace", "value": f"{pm}:{ps:02d} /km", "sub": fastest.get("activityName") or "Speed PR"})
            highlights.append({"label": "Total Distance", "value": f"{total_km:,.1f} km", "sub": f"Across {count} runs"})
            if total_elev > 0:
                highlights.append({"label": "Total Vertical", "value": f"{total_elev:,} m", "sub": "Cumulative climb"})

        elif fam_key == "biking":
            max_km = round(float(longest_dist_act.get("distance") or 0) / 1000.0, 1)
            highlights.append({"label": "Longest Ride", "value": f"{max_km} km", "sub": longest_dist_act.get("activityName") or "Epic Ride"})
            speed_cands = [a for a in acts if float(a.get("averageSpeed") or 0) > 0]
            if speed_cands:
                fastest = max(speed_cands, key=lambda a: float(a["averageSpeed"]))
                kmh = round(float(fastest["averageSpeed"]) * 3.6, 1)
                highlights.append({"label": "Fastest Avg Speed", "value": f"{kmh} km/h", "sub": fastest.get("activityName") or "Fast Ride"})
            max_el = int(round(float(biggest_climb_act.get("elevationGain") or 0)))
            if max_el > 0:
                highlights.append({"label": "Biggest Ride Climb", "value": f"{max_el:,} m", "sub": biggest_climb_act.get("activityName") or "Climb PR"})
            highlights.append({"label": "Total Saddle Time", "value": f"{total_hrs} hrs", "sub": f"{total_km:,.0f} km ridden"})

        elif fam_key in ("swimming", "rowing"):
            max_m = int(round(float(longest_dist_act.get("distance") or 0)))
            total_m = int(round(total_km * 1000))
            unit_word = "Swim" if fam_key == "swimming" else "Row"
            if max_m > 0:
                highlights.append({"label": f"Longest {unit_word}", "value": f"{max_m:,} m", "sub": longest_dist_act.get("activityName") or f"Best {unit_word}"})
                highlights.append({"label": "Total Distance", "value": f"{total_m:,} m" if total_m < 25000 else f"{total_km:,.1f} km", "sub": f"Across {count} sessions"})
            dur_mins = int(round(float(longest_dur_act.get("duration") or 0) / 60.0))
            highlights.append({"label": "Longest Session", "value": f"{dur_mins} min", "sub": longest_dur_act.get("activityName") or "Endurance Set"})
            highlights.append({"label": "Total Time", "value": f"{total_hrs} hrs", "sub": f"{count} sessions logged"})

        elif fam_key == "hiking":
            max_el = int(round(float(biggest_climb_act.get("elevationGain") or 0)))
            max_km = round(float(longest_dist_act.get("distance") or 0) / 1000.0, 1)
            highlights.append({"label": "Biggest Summit Climb", "value": f"{max_el:,} m", "sub": biggest_climb_act.get("activityName") or "Summit PR"})
            highlights.append({"label": "Longest Hike", "value": f"{max_km} km", "sub": longest_dist_act.get("activityName") or "Trail Day"})
            highlights.append({"label": "Total Elevation", "value": f"{total_elev:,} m", "sub": f"Across {count} hikes"})
            highlights.append({"label": "Trail Time", "value": f"{total_hrs} hrs", "sub": f"{total_km:,.1f} km hiked"})

        else:
            dur_mins = int(round(float(longest_dur_act.get("duration") or 0) / 60.0))
            max_cal = int(round(float(biggest_cal_act.get("calories") or 0)))
            highlights.append({"label": "Total Sessions", "value": f"{count}", "sub": f"{total_hrs} total hours"})
            highlights.append({"label": "Longest Session", "value": f"{dur_mins} min", "sub": longest_dur_act.get("activityName") or label})
            if max_cal > 0:
                highlights.append({"label": "Peak Burn", "value": f"{max_cal:,} kcal", "sub": biggest_cal_act.get("activityName") or "Max Effort"})
            if total_km > 0:
                highlights.append({"label": "Total Distance", "value": f"{total_km:,.1f} km", "sub": "Cumulative distance"})

        sports_out.append(
            {
                "key": fam_key,
                "label": label,
                "emoji": emoji,
                "count": count,
                "total_hours": total_hrs,
                "total_km": total_km,
                "highlights": highlights[:4],
            }
        )

    return {
        "id": "sport_highlights",
        "kicker": "POPULAR WORKOUTS",
        "title": "Highlights by Sport",
        "subtitle": f"Your top achievements across sports with {min_sessions}+ sessions.",
        "sports": sports_out,
    }


def _build_readiness_slide(
    readiness_records: list[dict[str, Any]] | None,
    active_dates: set[date],
) -> dict[str, Any] | None:
    """Analyze Garmin Training Readiness scores & levels when available."""
    if not readiness_records:
        return None

    # Deduplicate to one representative (morning/highest) score per calendarDate
    by_day: dict[str, int] = {}
    for rec in readiness_records:
        if not isinstance(rec, dict):
            continue
        score = rec.get("score")
        cal = rec.get("calendarDate") or (str(rec.get("timestampLocal") or "")[:10])
        if not cal or not isinstance(score, (int, float)):
            continue
        s_int = int(round(float(score)))
        if 0 <= s_int <= 100:
            # Prefer morning reading or highest reading of the day
            if cal not in by_day or rec.get("inputContext") == "AFTER_WAKEUP_RESET" or s_int > by_day[cal]:
                by_day[cal] = s_int

    if not by_day:
        return None

    scores = list(by_day.values())
    avg_score = int(round(sum(scores) / len(scores)))
    prime_days = sum(1 for s in scores if s >= 95)
    high_days = sum(1 for s in scores if 75 <= s < 95)
    moderate_days = sum(1 for s in scores if 50 <= s < 75)
    low_days = sum(1 for s in scores if s < 50)

    # Monthly averages for trend sparkline
    month_buckets: list[list[int]] = [[] for _ in range(12)]
    workout_day_scores: list[int] = []
    rest_day_scores: list[int] = []

    for cal, sc in by_day.items():
        try:
            d = date.fromisoformat(cal[:10])
        except ValueError:
            continue
        month_buckets[d.month - 1].append(sc)
        if d in active_dates:
            workout_day_scores.append(sc)
        else:
            rest_day_scores.append(sc)

    monthly_series = [
        {
            "month": MONTH_NAMES[i],
            "score": int(round(sum(month_buckets[i]) / len(month_buckets[i]))) if month_buckets[i] else None,
        }
        for i in range(12)
    ]

    avg_workout_ready = int(round(sum(workout_day_scores) / len(workout_day_scores))) if workout_day_scores else None
    avg_rest_ready = int(round(sum(rest_day_scores) / len(rest_day_scores))) if rest_day_scores else None
    high_or_prime_workout_pct = (
        int(round((sum(1 for s in workout_day_scores if s >= 75) / len(workout_day_scores)) * 100))
        if workout_day_scores
        else None
    )

    if high_or_prime_workout_pct is not None and high_or_prime_workout_pct >= 55:
        insight = f"Smart timing: {high_or_prime_workout_pct}% of your workouts happened on High or Prime readiness days."
    elif avg_score >= 72:
        insight = "Strong recovery balance — you stayed primed and ready to train all year."
    else:
        insight = "You trained through fatigue like a pro — consider extra recovery blocks next year!"

    return {
        "id": "readiness",
        "kicker": "TRAINING READINESS",
        "title": f"{avg_score}/100 Avg Readiness",
        "avg_score": avg_score,
        "days_tracked": len(by_day),
        "distribution": {
            "prime": prime_days,
            "high": high_days,
            "moderate": moderate_days,
            "low": low_days,
        },
        "avg_workout_day": avg_workout_ready,
        "avg_rest_day": avg_rest_ready,
        "monthly_series": monthly_series,
        "insight": insight,
    }


def first_name_only(name: str | None) -> str:
    """Return only the athlete's first name for privacy (never expose last names)."""
    cleaned = str(name or "").strip()
    if not cleaned or cleaned.lower() == "garmin athlete":
        return "Garmin Athlete"
    return cleaned.split()[0]


def analyze_garmin_data(
    activities: list[dict[str, Any]],
    *,
    prev_year_activities: list[dict[str, Any]] | None = None,
    daily_steps: list[dict[str, Any]] | None = None,
    wellness: dict[str, Any] | None = None,
    readiness_records: list[dict[str, Any]] | None = None,
    reverse_geocode_fn: Any | None = None,
    athlete_name: str = "Garmin Athlete",
    period_label: str | None = None,
    year: int | None = None,
) -> dict[str, Any]:
    """Build the full adaptive Garmin Wrapped JSON payload."""
    athlete_name = first_name_only(athlete_name)
    today = date.today()
    report_year = year or today.year
    label = period_label or f"Last 365 Days ({report_year})"

    total_activities = len(activities)
    total_distance_m = 0.0
    total_duration_s = 0.0
    total_elevation_m = 0.0
    total_calories = 0.0

    sport_counts: Counter[str] = Counter()
    sport_duration: defaultdict[str, float] = defaultdict(float)
    sport_distance: defaultdict[str, float] = defaultdict(float)

    month_hours: list[float] = [0.0] * 12
    month_counts: list[int] = [0] * 12
    weekday_counts: list[int] = [0] * 7
    time_buckets = {"morning": 0, "midday": 0, "evening": 0, "night": 0}
    active_dates: set[date] = set()
    week_counts: Counter[tuple[int, int]] = Counter()
    day_minutes: defaultdict[date, float] = defaultdict(float)
    weekday_slot_minutes: list[list[float]] = [[0.0] * 4 for _ in range(7)]
    weekday_slot_counts: list[list[int]] = [[0] * 4 for _ in range(7)]

    longest_act: dict[str, Any] | None = None
    farthest_act: dict[str, Any] | None = None
    highest_elev_act: dict[str, Any] | None = None
    highest_cal_act: dict[str, Any] | None = None
    fastest_run_act: dict[str, Any] | None = None
    shortest_act: dict[str, Any] | None = None
    earliest_act: tuple[int, dict[str, Any]] | None = None
    latest_act: tuple[int, dict[str, Any]] | None = None
    coldest_act: tuple[float, dict[str, Any]] | None = None
    hottest_act: tuple[float, dict[str, Any]] | None = None
    peak_hr = 0
    peak_hr_act_name = ""

    for act in activities:
        atype = (act.get("activityType") or {}).get("typeKey") or act.get("typeKey") or "other"
        dist = float(act.get("distance") or 0.0)
        dur = float(act.get("duration") or 0.0)
        elev = float(act.get("elevationGain") or 0.0)
        cals = float(act.get("calories") or 0.0)
        max_hr = int(act.get("maxHR") or 0)
        avg_speed = float(act.get("averageSpeed") or 0.0)
        name = act.get("activityName") or _sport_meta(atype)[0]

        total_distance_m += dist
        total_duration_s += dur
        total_elevation_m += elev
        total_calories += cals

        sport_counts[atype] += 1
        sport_duration[atype] += dur
        sport_distance[atype] += dist

        dt = _parse_local_dt(act.get("startTimeLocal") or act.get("startTimeGMT"))
        if dt is not None:
            month_hours[dt.month - 1] += dur / 3600.0
            month_counts[dt.month - 1] += 1
            weekday_counts[dt.weekday()] += 1
            active_dates.add(dt.date())
            day_minutes[dt.date()] += dur / 60.0
            iso = dt.isocalendar()
            week_counts[(iso[0], iso[1])] += 1

            mins_of_day = dt.hour * 60 + dt.minute
            if 4 <= dt.hour < 10:
                time_buckets["morning"] += 1
                slot_idx = 0
            elif 10 <= dt.hour < 16:
                time_buckets["midday"] += 1
                slot_idx = 1
            elif 16 <= dt.hour < 21:
                time_buckets["evening"] += 1
                slot_idx = 2
            else:
                time_buckets["night"] += 1
                slot_idx = 3

            weekday_slot_minutes[dt.weekday()][slot_idx] += dur / 60.0
            weekday_slot_counts[dt.weekday()][slot_idx] += 1

            if dt.hour >= 4 and (earliest_act is None or mins_of_day < earliest_act[0]):
                earliest_act = (mins_of_day, {"name": name, "time": dt.strftime("%I:%M %p").lstrip("0"), "date": dt.strftime("%b %d")})
            if latest_act is None or mins_of_day > latest_act[0]:
                latest_act = (mins_of_day, {"name": name, "time": dt.strftime("%I:%M %p").lstrip("0"), "date": dt.strftime("%b %d")})

        if dur > 0 and (longest_act is None or dur > float(longest_act.get("duration") or 0)):
            longest_act = act
        if dist > 0 and (farthest_act is None or dist > float(farthest_act.get("distance") or 0)):
            farthest_act = act
        if elev > 0 and (highest_elev_act is None or elev > float(highest_elev_act.get("elevationGain") or 0)):
            highest_elev_act = act
        if cals > 0 and (highest_cal_act is None or cals > float(highest_cal_act.get("calories") or 0)):
            highest_cal_act = act
        if dur >= 60 and (shortest_act is None or dur < float(shortest_act.get("duration") or 1e9)):
            shortest_act = act
        if "running" in atype.lower() and dist >= 1000 and avg_speed > 0:
            if fastest_run_act is None or avg_speed > float(fastest_run_act.get("averageSpeed") or 0):
                fastest_run_act = act
        if max_hr > peak_hr:
            peak_hr = max_hr
            peak_hr_act_name = name

        min_temp = act.get("minTemperature")
        if isinstance(min_temp, (int, float)):
            if coldest_act is None or float(min_temp) < coldest_act[0]:
                coldest_act = (float(min_temp), {"name": name, "temp_c": round(float(min_temp), 1)})
        max_temp = act.get("maxTemperature")
        if isinstance(max_temp, (int, float)):
            if hottest_act is None or float(max_temp) > hottest_act[0]:
                hottest_act = (float(max_temp), {"name": name, "temp_c": round(float(max_temp), 1)})

    total_km = round(total_distance_m / 1000.0, 1)
    total_miles = round(total_km * 0.621371, 1)
    total_hours = round(total_duration_s / 3600.0, 1)
    total_elev_m = round(total_elevation_m)

    # Sport DNA breakdown
    sport_breakdown = []
    for key, count in sport_counts.most_common(6):
        slabel, emoji, color = _sport_meta(key)
        pct = round((count / total_activities) * 100) if total_activities else 0
        sport_breakdown.append(
            {
                "key": key,
                "label": slabel,
                "emoji": emoji,
                "color": color,
                "count": count,
                "pct": pct,
                "hours": round(sport_duration[key] / 3600.0, 1),
                "km": round(sport_distance[key] / 1000.0, 1),
            }
        )
    top_sport_key = sport_breakdown[0]["key"] if sport_breakdown else "other"
    top_sport = sport_breakdown[0] if sport_breakdown else {"label": "Movement", "emoji": "🔥", "count": 0, "pct": 100, "color": "#007CC3"}

    early_ratio = time_buckets["morning"] / max(total_activities, 1)
    night_ratio = (time_buckets["evening"] + time_buckets["night"]) / max(total_activities, 1)

    # Compute compact archetype signals (stored so categories can be re-evaluated on the fly)
    fam_counts: Counter[str] = Counter()
    long_runs_6mi = 0
    total_runs = 0
    outdoor_count = 0
    for act in activities:
        atype = (act.get("activityType") or {}).get("typeKey") or act.get("typeKey") or "other"
        fam_key, _, _ = _sport_family(atype)
        fam_counts[fam_key] += 1
        if fam_key == "running":
            total_runs += 1
            if float(act.get("distance") or 0.0) >= 9656.0:  # >= 6.0 miles
                long_runs_6mi += 1
        if fam_key in ("running", "biking", "hiking", "walking", "skiing"):
            outdoor_count += 1

    # PRs
    prs_items = []
    if farthest_act:
        f_km = round(float(farthest_act.get("distance", 0)) / 1000.0, 1)
        prs_items.append(
            {
                "label": "Farthest Session",
                "value": f"{f_km} km",
                "sub": f"{round(f_km * 0.621371, 1)} mi • {farthest_act.get('activityName') or 'Epic Distance'}",
                "emoji": "🗺️",
            }
        )
    if longest_act:
        mins = int(round(float(longest_act.get("duration", 0)) / 60.0))
        hrs, rem = divmod(mins, 60)
        prs_items.append(
            {
                "label": "Longest Grind",
                "value": f"{hrs}h {rem}m" if hrs else f"{rem}m",
                "sub": longest_act.get("activityName") or "Endurance Session",
                "emoji": "⏱️",
            }
        )
    if highest_elev_act:
        el = int(round(float(highest_elev_act.get("elevationGain", 0))))
        prs_items.append(
            {
                "label": "Biggest Climb",
                "value": f"{el:,} m",
                "sub": highest_elev_act.get("activityName") or "Mountain Effort",
                "emoji": "⛰️",
            }
        )
    if fastest_run_act:
        spd = float(fastest_run_act.get("averageSpeed", 0))
        pace_sec = int(round(1000.0 / spd)) if spd > 0 else 0
        p_min, p_sec = divmod(pace_sec, 60)
        prs_items.append(
            {
                "label": "Fastest Run Pace",
                "value": f"{p_min}:{p_sec:02d} /km",
                "sub": fastest_run_act.get("activityName") or "Speed Session",
                "emoji": "⚡",
            }
        )
    if highest_cal_act:
        c = int(round(float(highest_cal_act.get("calories", 0))))
        prs_items.append(
            {
                "label": "Peak Calorie Burn",
                "value": f"{c:,} kcal",
                "sub": highest_cal_act.get("activityName") or "All-Out Effort",
                "emoji": "🔥",
            }
        )

    # Rhythm
    peak_month_idx = max(range(12), key=lambda i: month_hours[i]) if total_activities else 0
    nonzero_months = [i for i in range(12) if month_hours[i] > 0]
    chill_month_idx = min(nonzero_months, key=lambda i: month_hours[i]) if nonzero_months else 0
    fav_day_idx = max(range(7), key=lambda i: weekday_counts[i]) if total_activities else 5
    chronotype = (
        "Early Bird 🌅"
        if time_buckets["morning"] >= max(time_buckets["midday"], time_buckets["evening"], time_buckets["night"])
        else "Midday Mover ☀️"
        if time_buckets["midday"] >= max(time_buckets["evening"], time_buckets["night"])
        else "Sunset Chaser 🌇"
        if time_buckets["evening"] >= time_buckets["night"]
        else "Night Owl 🌙"
    )

    # Streaks
    streak_days, streak_start, streak_end = _longest_streak(active_dates)
    best_week_sessions = max(week_counts.values()) if week_counts else 0
    active_days_count = len(active_dates)

    # Quirky awards
    awards = []
    if earliest_act:
        awards.append(
            {
                "badge": "First Light Award",
                "emoji": "🐓",
                "stat": earliest_act[1]["time"],
                "detail": f"Earliest start on {earliest_act[1]['date']} ({earliest_act[1]['name']})",
            }
        )
    if shortest_act:
        s_mins = max(1, int(round(float(shortest_act.get("duration", 0)) / 60.0)))
        awards.append(
            {
                "badge": "Micro-Dose Mover",
                "emoji": "⚡",
                "stat": f"{s_mins} min",
                "detail": f"Shortest logged effort: {shortest_act.get('activityName') or 'Quick Hit'}",
            }
        )
    if coldest_act:
        temp_c = coldest_act[1]["temp_c"]
        temp_f = round(temp_c * 9 / 5 + 32)
        awards.append(
            {
                "badge": "Sub-Zero Grit",
                "emoji": "🥶",
                "stat": f"{temp_c}°C ({temp_f}°F)",
                "detail": f"Coldest workout: {coldest_act[1]['name']}",
            }
        )
    elif hottest_act:
        temp_c = hottest_act[1]["temp_c"]
        temp_f = round(temp_c * 9 / 5 + 32)
        awards.append(
            {
                "badge": "Solar Powered",
                "emoji": "🥵",
                "stat": f"{temp_c}°C ({temp_f}°F)",
                "detail": f"Hottest workout: {hottest_act[1]['name']}",
            }
        )
    if total_activities > 0:
        awards.append(
            {
                "badge": "Most Chaotic Month",
                "emoji": "🌪️",
                "stat": f"{MONTH_NAMES[peak_month_idx]} ({month_counts[peak_month_idx]} sessions)",
                "detail": f"Logged {round(month_hours[peak_month_idx], 1)} hours — you couldn't be stopped.",
            }
        )
    if total_calories > 0:
        pizzas = int(round(total_calories / 285.0))
        awards.append(
            {
                "badge": "Fuel Furnace",
                "emoji": "🍕",
                "stat": f"{pizzas:,} pizza slices",
                "detail": f"Burned {int(total_calories):,} active calories across the year.",
            }
        )

    # New: Popular Workout Highlights
    sport_highlights_slide = _build_sport_highlights_slide(activities, min_sessions=3)

    # New: Location Highlights (Home Turf + Second Base + Biggest Away Moments)
    locations_slide, second_home_slide, away_moments_slide = _build_travel_slides(
        activities, reverse_geocode_fn=reverse_geocode_fn
    )

    # New: Workout Heatmaps (daily calendar + weekday x time-of-day)
    end_ref = max(active_dates) if active_dates else today
    heatmaps_slide = _build_heatmaps_slide(day_minutes, weekday_slot_minutes, weekday_slot_counts, end_ref)

    # New: Time-in-Zones slides (Heart Rate, Running Pace, Power)
    hr_zones_slide = _build_hr_zones_slide(activities)
    pace_zones_slide = _build_pace_zones_slide(activities)
    power_zones_slide = _build_power_zones_slide(activities)

    # Assemble archetype signals & compute archetype dynamically
    farthest_km = float(((locations_slide or {}).get("farthest_spot") or {}).get("distance_from_home_km") or 0.0)
    archetype_signals: dict[str, Any] = {
        "sport_family_counts": dict(fam_counts),
        "total_activities": total_activities,
        "total_elev_m": total_elev_m,
        "outdoor_count": outdoor_count,
        "long_runs_6mi": long_runs_6mi,
        "total_runs": total_runs,
        "early_ratio": round(early_ratio, 3),
        "night_ratio": round(night_ratio, 3),
        "longest_streak": streak_days,
        "places_explored": int((locations_slide or {}).get("places_explored") or 0),
        "max_away_km": farthest_km,
        "total_hours": total_hours,
    }
    archetype = compute_archetype_from_signals(archetype_signals)

    # Optional: Steps slide
    steps_slide = None
    valid_steps = [d for d in (daily_steps or []) if int(d.get("totalSteps") or 0) > 0]
    if valid_steps:
        total_steps = sum(int(d["totalSteps"]) for d in valid_steps)
        avg_steps = int(round(total_steps / len(valid_steps)))
        best_step_day = max(valid_steps, key=lambda d: int(d["totalSteps"]))
        earth_pct = round((total_steps * 0.00076 / 40075.0) * 100.0, 1)
        steps_slide = {
            "id": "steps",
            "kicker": "DAILY MOVEMENT",
            "title": "Every Step Stacked Up",
            "total_steps": total_steps,
            "avg_steps": avg_steps,
            "days_tracked": len(valid_steps),
            "best_day_steps": int(best_step_day["totalSteps"]),
            "best_day_date": str(best_step_day.get("calendarDate") or ""),
            "fun_fact": f"You walked roughly {earth_pct}% of the way around Earth.",
        }

    # Optional: Recovery, Heart & Sleep Score Graph slide
    recovery_slide = None
    w = wellness or {}
    rhr = w.get("avg_resting_hr")
    sleep_hrs = w.get("avg_sleep_hours")
    sleep_score = w.get("avg_sleep_score")
    sleep_series = w.get("sleep_score_series") or []
    bb_high = w.get("avg_body_battery_high")
    bb_low = w.get("avg_body_battery_low")
    if any(v is not None for v in (rhr, sleep_hrs, sleep_score, bb_high)) or sleep_series or peak_hr > 0:
        best_sleep = max((p for p in sleep_series if p.get("score") is not None), key=lambda p: p["score"], default=None)
        low_sleep = min((p for p in sleep_series if p.get("score") is not None), key=lambda p: p["score"], default=None)
        recovery_slide = {
            "id": "recovery",
            "kicker": "HEART, SLEEP & RECOVERY",
            "title": "Engine Under the Hood",
            "avg_resting_hr": rhr,
            "peak_hr": peak_hr if peak_hr > 0 else None,
            "peak_hr_activity": peak_hr_act_name or None,
            "avg_sleep_hours": sleep_hrs,
            "avg_sleep_score": sleep_score,
            "sleep_score_series": sleep_series,
            "best_sleep_point": best_sleep,
            "low_sleep_point": low_sleep,
            "avg_body_battery_high": bb_high,
            "avg_body_battery_low": bb_low,
        }

    # Optional: Training Readiness slide
    readiness_slide = _build_readiness_slide(readiness_records, active_dates)

    # Optional: Year-over-Year slide
    yoy_slide = None
    if prev_year_activities:
        prev_count = len(prev_year_activities)
        prev_km = round(sum(float(a.get("distance") or 0) for a in prev_year_activities) / 1000.0, 1)
        prev_hours = round(sum(float(a.get("duration") or 0) for a in prev_year_activities) / 3600.0, 1)
        prev_elev = round(sum(float(a.get("elevationGain") or 0) for a in prev_year_activities))
        act_delta = _pct_delta(total_activities, prev_count)
        km_delta = _pct_delta(total_km, prev_km)
        hr_delta = _pct_delta(total_hours, prev_hours)
        el_delta = _pct_delta(total_elev_m, prev_elev)
        headline = (
            "Level-Up Year 📈"
            if (hr_delta is not None and hr_delta >= 10)
            else "Locked-In Consistency 🎯"
            if (hr_delta is not None and hr_delta >= -10)
            else "Smart Recovery & Rebase 🔋"
        )
        yoy_slide = {
            "id": "yoy",
            "kicker": "YEAR OVER YEAR",
            "title": headline,
            "prev_year": report_year - 1,
            "curr_year": report_year,
            "metrics": [
                {"label": "Activities", "curr": total_activities, "prev": prev_count, "delta_pct": act_delta, "unit": ""},
                {"label": "Active Hours", "curr": total_hours, "prev": prev_hours, "delta_pct": hr_delta, "unit": "hrs"},
                {"label": "Distance", "curr": total_km, "prev": prev_km, "delta_pct": km_delta, "unit": "km"},
                {"label": "Elevation", "curr": total_elev_m, "prev": prev_elev, "delta_pct": el_delta, "unit": "m"},
            ],
        }

    slides: list[dict[str, Any]] = [
        {
            "id": "intro",
            "kicker": f"GARMIN WRAPPED • {report_year}",
            "title": "Your Year in Motion",
            "athlete_name": athlete_name,
            "period_label": label,
            "total_activities": total_activities,
            "total_hours": total_hours,
            "total_km": total_km,
            "total_miles": total_miles,
            "active_days": active_days_count,
            "comparison": _distance_comparison(total_km),
        },
        {
            "id": "sport_dna",
            "kicker": "YOUR SPORT DNA",
            "title": archetype["title"],
            "archetype": archetype,
            "top_sport": top_sport,
            "breakdown": sport_breakdown,
        },
        {
            "id": "prs",
            "kicker": "PEAK MOMENTS",
            "title": "Your Biggest Highlights",
            "total_elevation_m": total_elev_m,
            "elevation_comparison": _elevation_comparison(total_elev_m),
            "items": prs_items[:4],
        },
    ]

    if sport_highlights_slide:
        slides.append(sport_highlights_slide)
    if locations_slide:
        slides.append(locations_slide)
    if second_home_slide:
        slides.append(second_home_slide)
    if away_moments_slide:
        slides.append(away_moments_slide)

    slides.append(
        {
            "id": "rhythm",
            "kicker": "TRAINING RHYTHM",
            "title": chronotype,
            "peak_month": MONTH_NAMES[peak_month_idx],
            "peak_month_hours": round(month_hours[peak_month_idx], 1),
            "chill_month": MONTH_NAMES[chill_month_idx],
            "favorite_day": WEEKDAY_NAMES[fav_day_idx],
            "months": [
                {"month": MONTH_NAMES[i], "hours": round(month_hours[i], 1), "count": month_counts[i]}
                for i in range(12)
            ],
            "time_of_day": time_buckets,
        }
    )

    if heatmaps_slide:
        slides.append(heatmaps_slide)

    slides.append(
        {
            "id": "streaks",
            "kicker": "CONSISTENCY",
            "title": f"{active_days_count} Days You Showed Up",
            "active_days": active_days_count,
            "pct_of_year": round((active_days_count / 365.0) * 100),
            "longest_streak": streak_days,
            "streak_window": f"{streak_start} – {streak_end}" if streak_start and streak_end else "Steady all year",
            "best_week_sessions": best_week_sessions,
        }
    )

    if steps_slide:
        slides.append(steps_slide)
    if hr_zones_slide:
        slides.append(hr_zones_slide)
    if pace_zones_slide:
        slides.append(pace_zones_slide)
    if power_zones_slide:
        slides.append(power_zones_slide)
    if recovery_slide:
        slides.append(recovery_slide)
    if readiness_slide:
        slides.append(readiness_slide)

    slides.append(
        {
            "id": "quirky_awards",
            "kicker": "QUIRKY AWARDS",
            "title": "Your Unofficial Trophies",
            "awards": awards[:4],
        }
    )

    if yoy_slide:
        slides.append(yoy_slide)

    slides.append(
        {
            "id": "finale",
            "kicker": f"GARMIN WRAPPED {report_year}",
            "title": "Share Your Year",
            "athlete_name": athlete_name,
            "archetype": archetype,
            "headline_stats": [
                {"label": "Activities", "value": f"{total_activities}"},
                {"label": "Active Hours", "value": f"{total_hours}h"},
                {"label": "Distance", "value": f"{total_km:,.0f} km"},
                {"label": "Vertical", "value": f"{total_elev_m:,} m"},
                {"label": "Top Sport", "value": f"{top_sport['emoji']} {top_sport['label']}"},
            ],
            "longest_streak": streak_days,
            "total_steps": steps_slide["total_steps"] if steps_slide else None,
        }
    )

    return {
        "year": report_year,
        "period_label": label,
        "athlete_name": athlete_name,
        "archetype_signals": archetype_signals,
        "slide_count": len(slides),
        "slides": slides,
    }


def build_demo_wrapped() -> dict[str, Any]:
    """Generate a vibrant, realistic 2-year Garmin dataset and run the real analyzer."""
    rng = random.Random(2026)
    today = date.today()
    start_curr = today - timedelta(days=364)
    start_prev = today - timedelta(days=729)

    sport_pool = [
        ("running", 0.34, "Morning Tempo Run", (5500, 18500), (1800, 6200), (45, 290), 3.35),
        ("cycling", 0.21, "Coastal Ridge Ride", (22000, 74000), (3600, 11400), (240, 1280), 7.8),
        ("trail_running", 0.11, "Summit Trail Loop", (7500, 21000), (2700, 8100), (260, 940), 2.75),
        ("strength_training", 0.12, "Kettlebell & Core", (0, 0), (2100, 3900), (0, 0), 0.0),
        ("lap_swimming", 0.08, "Pool Endurance Set", (1500, 3400), (2100, 3900), (0, 0), 1.18),
        ("rowing", 0.08, "Erg 5K Intervals", (4000, 10000), (1500, 3300), (0, 0), 3.8),
        ("hiking", 0.06, "Alpine Ridge Hike", (6000, 17500), (4200, 14500), (320, 1340), 1.3),
    ]
    weights = [s[1] for s in sport_pool]

    def _gen_year(start_d: date, count: int, scale: float) -> list[dict[str, Any]]:
        acts: list[dict[str, Any]] = []
        streak_anchor = start_d + timedelta(days=190)
        chosen_days: list[date] = [streak_anchor + timedelta(days=i) for i in range(19)]
        while len(chosen_days) < count:
            offset = rng.randint(0, 363)
            cand = start_d + timedelta(days=offset)
            if cand.month in (5, 6, 7, 8, 9) or rng.random() < 0.72:
                chosen_days.append(cand)

        for idx, d in enumerate(sorted(chosen_days)):
            sport = rng.choices(sport_pool, weights=weights, k=1)[0]
            key, _, title, dist_r, dur_r, elev_r, base_spd = sport
            hour = rng.choices([6, 7, 8, 12, 17, 18, 20], weights=[24, 26, 14, 8, 14, 10, 4], k=1)[0]
            minute = rng.randint(0, 55)
            dist = rng.uniform(*dist_r) * scale if dist_r[1] > 0 else 0.0
            dur = rng.uniform(*dur_r) * scale
            elev = rng.uniform(*elev_r) * scale if elev_r[1] > 0 else 0.0
            cals = dur * rng.uniform(0.14, 0.22)
            spd = base_spd * rng.uniform(0.88, 1.15) if base_spd > 0 else 0.0
            max_hr = rng.randint(158, 189)
            temp_c = round(14 + 10 * math.sin((d.timetuple().tm_yday - 80) / 365 * 2 * math.pi) + rng.uniform(-5, 5), 1)
            is_outdoor = key in ("running", "cycling", "trail_running", "hiking")
            loc_name = None
            lat = None
            lon = None
            if is_outdoor:
                # Realistic Home Turf (Boulder, CO) + Summer Base (Lake Tahoe, CA) + vacation trips
                if d.month == 3 and 10 <= d.day <= 18:
                    loc_name, lat, lon = "Moab, UT", 38.5733, -109.5498
                    title = "Red Rock Slickrock Trail"
                elif d.month == 7 and 4 <= d.day <= 14:
                    loc_name, lat, lon = "Chamonix, France", 45.9237, 6.8694
                    title = "Alpine Valley Pass Run"
                elif (d.month == 6 and 12 <= d.day <= 28) or (d.month == 8 and 1 <= d.day <= 22):
                    loc_name, lat, lon = "Lake Tahoe, CA", 39.0968, -120.0324
                    title = "Emerald Bay Rim Ride"
                elif d.month == 11 and 22 <= d.day <= 29:
                    loc_name, lat, lon = "Maui, HI", 20.7984, -156.3319
                    title = "Sunrise Coastal Run"
                else:
                    loc_name, lat, lon = "Boulder, CO", 40.0150, -105.2705
            act_obj: dict[str, Any] = {
                "activityId": 100000 + idx,
                "activityName": title,
                "activityType": {"typeKey": key},
                "startTimeLocal": f"{d.isoformat()} {hour:02d}:{minute:02d}:00",
                "distance": round(dist, 1),
                "duration": round(dur, 1),
                "elevationGain": round(elev, 1),
                "calories": round(cals, 1),
                "averageSpeed": round(spd, 2),
                "averageHR": max_hr - rng.randint(15, 28),
                "maxHR": max_hr,
                "minTemperature": temp_c,
                "maxTemperature": temp_c + 3.0,
                # Realistic Garmin HR zone distribution (seconds)
                "hrTimeInZone_1": round(dur * rng.uniform(0.10, 0.18), 1),
                "hrTimeInZone_2": round(dur * rng.uniform(0.36, 0.48), 1),
                "hrTimeInZone_3": round(dur * rng.uniform(0.18, 0.28), 1),
                "hrTimeInZone_4": round(dur * rng.uniform(0.08, 0.16), 1),
                "hrTimeInZone_5": round(dur * rng.uniform(0.02, 0.06), 1),
            }
            if key in ("cycling", "running", "trail_running"):
                act_obj["powerTimeInZone_1"] = round(dur * rng.uniform(0.12, 0.22), 1)
                act_obj["powerTimeInZone_2"] = round(dur * rng.uniform(0.32, 0.44), 1)
                act_obj["powerTimeInZone_3"] = round(dur * rng.uniform(0.18, 0.26), 1)
                act_obj["powerTimeInZone_4"] = round(dur * rng.uniform(0.09, 0.16), 1)
                act_obj["powerTimeInZone_5"] = round(dur * rng.uniform(0.03, 0.08), 1)
            if loc_name:
                act_obj["locationName"] = loc_name
                act_obj["startLatitude"] = lat
                act_obj["startLongitude"] = lon
            acts.append(act_obj)
        acts[0]["startTimeLocal"] = f"{(start_d + timedelta(days=42)).isoformat()} 05:14:00"
        acts[0]["activityName"] = "Dawn Patrol 10K"
        acts[0]["minTemperature"] = 1.5
        acts[-1]["duration"] = 540.0
        acts[-1]["activityName"] = "9-Minute Core Finisher"
        return acts

    curr_acts = _gen_year(start_curr, 214, 1.0)
    prev_acts = _gen_year(start_prev, 178, 0.88)

    daily_steps = []
    for i in range(365):
        d = start_curr + timedelta(days=i)
        steps = int(rng.gauss(10450, 3100))
        steps = max(3200, min(28400, steps))
        if i == 202:
            steps = 29840
        daily_steps.append({"calendarDate": d.isoformat(), "totalSteps": steps})

    # Realistic 12-month sleep score trend
    base_sleep = [78, 79, 81, 83, 85, 84, 82, 80, 84, 86, 81, 77]
    sleep_series = [
        {"month": MONTH_NAMES[i], "score": base_sleep[i]}
        for i in range(12)
    ]

    # Realistic 365-day Training Readiness dataset
    active_iso = {a["startTimeLocal"][:10] for a in curr_acts}
    readiness_records = []
    for i in range(365):
        d = start_curr + timedelta(days=i)
        iso = d.isoformat()
        # Slightly higher readiness on workout days (smart training) with seasonal wave
        seasonal = 5 * math.sin((i - 60) / 365 * 2 * math.pi)
        mean_sc = (80 if iso in active_iso else 73) + seasonal
        sc = int(max(22, min(99, round(rng.gauss(mean_sc, 13)))))
        readiness_records.append(
            {
                "calendarDate": iso,
                "score": sc,
                "inputContext": "AFTER_WAKEUP_RESET",
            }
        )

    wellness = {
        "avg_resting_hr": 51,
        "avg_sleep_hours": 7.4,
        "avg_sleep_score": int(round(sum(base_sleep) / len(base_sleep))),
        "sleep_score_series": sleep_series,
        "avg_body_battery_high": 88,
        "avg_body_battery_low": 24,
    }

    return analyze_garmin_data(
        curr_acts,
        prev_year_activities=prev_acts,
        daily_steps=daily_steps,
        wellness=wellness,
        readiness_records=readiness_records,
        athlete_name="Alex Mercer",
        period_label=f"Last 365 Days ({today.year})",
        year=today.year,
    )
