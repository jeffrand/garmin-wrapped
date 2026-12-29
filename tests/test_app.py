"""Automated tests for Garmin Wrapped backend, encryption vault, analyzer, MFA, and sharing."""

from __future__ import annotations

import time
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.analyzer import analyze_garmin_data, build_demo_wrapped
from app.main import create_app
from app.security import EphemeralVault


def test_ephemeral_vault_encrypts_and_pops_once():
    vault = EphemeralVault(default_ttl_seconds=60)
    vault.seal("job1", {"email": "runner@example.com", "password": "SuperSecretPassword!"})

    # Stored ciphertext must not contain plaintext password
    raw_record = vault._records["job1"]
    assert b"SuperSecretPassword!" not in raw_record.ciphertext

    # First pop decrypts cleanly
    data = vault.pop("job1")
    assert data == {"email": "runner@example.com", "password": "SuperSecretPassword!"}

    # Second pop returns None (one-time consumption)
    assert vault.pop("job1") is None
    assert not vault.has("job1")


def test_ephemeral_vault_ttl_expiration():
    vault = EphemeralVault(default_ttl_seconds=1)
    vault.seal("expiring", {"token": "abc"}, ttl_seconds=0)
    time.sleep(0.02)
    assert vault.pop("expiring") is None


def test_demo_wrapped_has_all_19_adaptive_slides():
    report = build_demo_wrapped()
    slide_ids = [s["id"] for s in report["slides"]]
    assert slide_ids == [
        "intro",
        "sport_dna",
        "prs",
        "sport_highlights",
        "locations",
        "second_home",
        "away_moments",
        "rhythm",
        "heatmaps",
        "streaks",
        "steps",
        "hr_zones",
        "pace_zones",
        "power_zones",
        "recovery",
        "readiness",
        "quirky_awards",
        "yoy",
        "finale",
    ]
    assert report["slide_count"] == 19

    by_id = {s["id"]: s for s in report["slides"]}
    # 1. Sleep score graph series
    assert len(by_id["recovery"]["sleep_score_series"]) == 12
    # 2. Training readiness analysis
    assert by_id["readiness"]["days_tracked"] == 365
    assert 0 <= by_id["readiness"]["avg_score"] <= 100
    assert len(by_id["readiness"]["monthly_series"]) == 12
    # 3. Heatmaps (daily + weekday x time-of-day)
    assert len(by_id["heatmaps"]["daily"]["cells"]) >= 365
    assert len(by_id["heatmaps"]["weekday"]["rows"]) == 7
    assert len(by_id["heatmaps"]["weekday"]["rows"][0]["cells"]) == 4
    # 4. Popular workout highlights (running, biking, swimming, rowing, etc. with >=3 sessions)
    sport_keys = [s["key"] for s in by_id["sport_highlights"]["sports"]]
    assert "running" in sport_keys
    assert "biking" in sport_keys
    assert all(s["count"] >= 3 for s in by_id["sport_highlights"]["sports"])
    # 5. Location highlights + Second Base (Summer Base in CA) + Biggest Away Moments
    loc = by_id["locations"]
    assert loc["home_turf"]["name"] == "Boulder, CO"
    assert loc["places_explored"] >= 2
    assert len(loc["away_spots"]) >= 1
    assert "startLatitude" not in str(loc)

    sh = by_id["second_home"]
    assert sh["second_base"] is not None
    assert sh["second_base"]["name"] == "CA"
    assert sh["second_base"]["season_title"] == "Your Summer Base"
    assert sh["region_count"] >= 4

    am = by_id["away_moments"]
    assert am["away_sessions"] >= 5
    assert am["total_away_km"] > 0
    assert len(am["items"]) == 4

    # 6. Time-in-Zones slides (HR 5 zones, Running Pace 5 zones, Power 7 Coggan zones Z1-Z7)
    assert len(by_id["hr_zones"]["zones"]) == 5
    assert len(by_id["pace_zones"]["zones"]) == 5
    assert len(by_id["power_zones"]["zones"]) == 7
    assert [z["zone"] for z in by_id["power_zones"]["zones"]] == ["Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Z7"]
    # 7. Demo athlete swims + bikes + runs -> Triple Threat (with stored archetype_signals)
    assert "archetype_signals" in report
    assert by_id["sport_dna"]["archetype"]["title"] == "Triple Threat"


def test_dynamic_archetypes_and_on_the_fly_recomputation():
    from app.analyzer import compute_archetype_from_signals, refresh_report_archetype

    # Long-Haul Runner (16 runs of 6+ miles)
    arch_lr = compute_archetype_from_signals(
        {"sport_family_counts": {"running": 30}, "total_activities": 30, "long_runs_6mi": 16, "total_runs": 30}
    )
    assert arch_lr["title"] == "Long-Haul Runner"

    # Triple Threat (Swim + Bike + Run + Rowing/Strength mixed in)
    arch_tri = compute_archetype_from_signals(
        {
            "sport_family_counts": {"running": 40, "biking": 30, "swimming": 18, "rowing": 10, "strength": 12},
            "total_activities": 110,
        }
    )
    assert arch_tri["title"] == "Triple Threat"

    # True Hybrid Athlete (4+ balanced sports, none > 40%)
    arch_hyb = compute_archetype_from_signals(
        {
            "sport_family_counts": {"running": 20, "strength": 20, "rowing": 20, "hiking": 20},
            "total_activities": 80,
        }
    )
    assert arch_hyb["title"] == "True Hybrid Athlete"

    # On-the-fly recomputation overwrites stale stored archetype without re-syncing
    stale_report = {
        "athlete_name": "Sam",
        "archetype_signals": {
            "sport_family_counts": {"running": 25},
            "total_activities": 25,
            "long_runs_6mi": 18,
            "total_runs": 25,
        },
        "slides": [
            {"id": "sport_dna", "title": "Old Hybrid Machine", "archetype": {"title": "Old Hybrid Machine"}},
            {"id": "finale", "archetype": {"title": "Old Hybrid Machine"}},
        ],
    }
    refreshed = refresh_report_archetype(stale_report)
    assert refreshed["slides"][0]["archetype"]["title"] == "Long-Haul Runner"
    assert refreshed["slides"][1]["archetype"]["title"] == "Long-Haul Runner"


def test_farthest_location_enriches_state_or_country():
    acts = [
        {
            "activityName": "Local Run",
            "activityType": {"typeKey": "running"},
            "startTimeLocal": "2026-05-01 07:00:00",
            "distance": 8000.0,
            "duration": 2400.0,
            "locationName": "Boulder",
            "startLatitude": 40.015,
            "startLongitude": -105.2705,
        },
        {
            "activityName": "Local Run 2",
            "activityType": {"typeKey": "running"},
            "startTimeLocal": "2026-05-03 07:00:00",
            "distance": 8000.0,
            "duration": 2400.0,
            "locationName": "Boulder",
            "startLatitude": 40.015,
            "startLongitude": -105.2705,
        },
        {
            "activityName": "Red Rock Trail",
            "activityType": {"typeKey": "trail_running"},
            "startTimeLocal": "2026-06-10 08:00:00",
            "distance": 12000.0,
            "duration": 4200.0,
            "locationName": "Moab",
            "startLatitude": 38.5733,
            "startLongitude": -109.5498,
        },
        {
            "activityName": "Alpine Pass",
            "activityType": {"typeKey": "trail_running"},
            "startTimeLocal": "2026-07-12 08:00:00",
            "distance": 15000.0,
            "duration": 5400.0,
            "locationName": "Chamonix",
            "startLatitude": 45.9237,
            "startLongitude": 6.8694,
        },
    ]

    def fake_geocode(lat: float, lon: float) -> dict[str, str]:
        if lon > 0:
            return {"city": "Chamonix", "state": "Auvergne-Rhône-Alpes", "country": "France", "country_code": "fr"}
        if lat < 39.0:
            return {"city": "Moab", "state": "Utah", "country": "United States", "country_code": "us"}
        return {"city": "Boulder", "state": "Colorado", "country": "United States", "country_code": "us"}

    report = analyze_garmin_data(acts, reverse_geocode_fn=fake_geocode)
    loc = next(s for s in report["slides"] if s["id"] == "locations")
    assert loc["home_turf"]["name"] == "Boulder, Colorado"
    assert loc["farthest_spot"]["name"] == "Chamonix, France"
    assert loc["farthest_spot"]["region"] == "France"
    away_names = [s["name"] for s in loc["away_spots"]]
    assert "Chamonix, France" in away_names
    assert "Moab, Utah" in away_names


def test_analyzer_adapts_for_activities_only():
    acts = [
        {
            "activityName": "Morning Run",
            "activityType": {"typeKey": "running"},
            "startTimeLocal": "2026-04-12 07:15:00",
            "distance": 8200.0,
            "duration": 2400.0,
            "elevationGain": 110.0,
            "calories": 520.0,
            "averageSpeed": 3.4,
        }
    ]
    report = analyze_garmin_data(acts, athlete_name="Pat")
    slide_ids = [s["id"] for s in report["slides"]]
    assert "steps" not in slide_ids
    assert "recovery" not in slide_ids
    assert "readiness" not in slide_ids
    assert "sport_highlights" not in slide_ids  # Only 1 session (< 3 threshold)
    assert "yoy" not in slide_ids
    assert slide_ids == ["intro", "sport_dna", "prs", "rhythm", "heatmaps", "streaks", "quirky_awards", "finale"]


def test_demo_endpoint_and_shareable_url(tmp_path: Path):
    app = create_app(db_path=tmp_path / "test.db")
    with TestClient(app) as client:
        res = client.post("/api/demo")
        assert res.status_code == 200
        job_id = res.json()["job_id"]

        # Wait briefly for background demo job to complete
        status = None
        for _ in range(40):
            poll = client.get(f"/api/jobs/{job_id}").json()
            status = poll["status"]
            if status == "ready":
                wrapped_id = poll["wrapped_id"]
                break
            time.sleep(0.1)

        assert status == "ready"
        wrapped = client.get(f"/api/wrapped/{wrapped_id}")
        assert wrapped.status_code == 200
        payload = wrapped.json()
        assert payload["is_demo"] is True
        assert payload["share_id"] == wrapped_id
        assert len(payload["slides"]) == 19

        # Shareable page serves HTML shell
        page = client.get(f"/w/{wrapped_id}")
        assert page.status_code == 200
        assert "Garmin Wrapped" in page.text


def test_live_sync_with_mfa_flow(tmp_path: Path):
    app = create_app(db_path=tmp_path / "mfa.db")

    mock_client_initial = MagicMock()
    mock_client_initial.login.return_value = ("needs_mfa", {"session": "opaque-mfa-cookie"})

    mock_client_resumed = MagicMock()
    mock_client_resumed.full_name = "Jordan Trail"
    mock_client_resumed.get_activities_by_date.side_effect = [
        [
            {
                "activityName": "Ridge Loop",
                "activityType": {"typeKey": "trail_running"},
                "startTimeLocal": "2026-06-01 06:30:00",
                "distance": 12500.0,
                "duration": 3900.0,
                "elevationGain": 480.0,
                "calories": 780.0,
                "averageSpeed": 3.2,
                "maxHR": 178,
            }
        ],
        [],
    ]
    mock_client_resumed.get_daily_steps.return_value = []
    mock_client_resumed.get_weekly_heart_rate_stats.return_value = []
    mock_client_resumed.get_sleep_scores_weekly.return_value = []
    mock_client_resumed.get_training_readiness_range.return_value = []
    mock_client_resumed.get_body_battery.return_value = []

    with patch("app.garmin_sync.Garmin", side_effect=[mock_client_initial, mock_client_resumed]):
        with TestClient(app) as client:
            res = client.post("/api/sync", json={"email": "jordan@example.com", "password": "MySecretPassword"})
            assert res.status_code == 200
            job_id = res.json()["job_id"]

            # Wait for mfa_required state
            for _ in range(30):
                poll = client.get(f"/api/jobs/{job_id}").json()
                if poll["status"] == "mfa_required":
                    break
                time.sleep(0.05)
            assert poll["status"] == "mfa_required"

            # Credentials must already be popped from vault; only encrypted MFA state remains
            assert not app.state.vault.has(f"cred:{job_id}")
            assert app.state.vault.has(f"mfa:{job_id}")

            # Submit MFA code
            mfa_res = client.post(f"/api/sync/{job_id}/mfa", json={"code": "654321"})
            assert mfa_res.status_code == 200

            for _ in range(30):
                poll = client.get(f"/api/jobs/{job_id}").json()
                if poll["status"] == "ready":
                    break
                time.sleep(0.05)

            assert poll["status"] == "ready"
            assert not app.state.vault.has(f"mfa:{job_id}")

            wrapped = client.get(f"/api/wrapped/{poll['wrapped_id']}").json()
            assert wrapped["athlete_name"] == "Jordan"
            assert "Jordan Trail" not in str(wrapped)
            assert wrapped["is_demo"] is False
            # Ensure password never appears in stored report
            assert "MySecretPassword" not in str(wrapped)

            # 2nd sign-in with same email (different case) + password hits salted scrypt cache without calling Garmin!
            cached_res = client.post(
                "/api/sync",
                json={"email": "JORDAN@example.com", "password": "MySecretPassword"},
            )
            assert cached_res.status_code == 200
            cached_body = cached_res.json()
            assert cached_body["cached"] is True
            assert cached_body["status"] == "ready"
            assert cached_body["wrapped_id"] == poll["wrapped_id"]

            # Wrong password must NOT return cached Wrapped
            wrong_res = client.post(
                "/api/sync",
                json={"email": "jordan@example.com", "password": "WrongPassword!"},
            )
            assert wrong_res.status_code == 200
            assert wrong_res.json()["cached"] is False

            # force_refresh=True bypasses cache even with correct password
            force_res = client.post(
                "/api/sync",
                json={"email": "jordan@example.com", "password": "MySecretPassword", "force_refresh": True},
            )
            assert force_res.status_code == 200
            assert force_res.json()["cached"] is False

            # Confirm raw SQLite file never contains plaintext email or password
            raw_db_bytes = (tmp_path / "mfa.db").read_bytes()
            assert b"MySecretPassword" not in raw_db_bytes
            assert b"jordan@example.com" not in raw_db_bytes


def test_og_meta_tags_and_dynamic_png_cards(tmp_path: Path):
    import io
    import re
    from PIL import Image
    from app.og_image import _convert_stat_imperial, render_wrapped_og_png

    # 1. Unit tests for _convert_stat_imperial
    assert _convert_stat_imperial("4,384 km") == "2,724 mi"
    assert _convert_stat_imperial("74,183 m") == "243,383 ft"
    assert _convert_stat_imperial("214") == "214"
    assert _convert_stat_imperial("303.2h") == "303.2h"
    assert _convert_stat_imperial("Running") == "Running"

    demo = build_demo_wrapped()
    app = create_app(db_path=tmp_path / "og.db")
    share_id = app.state.store.save(demo, is_demo=True)

    # 2. Rendered metric vs imperial OG PNGs must both be 1200x630 and have distinct pixels
    png_metric_direct = render_wrapped_og_png(demo, units="metric")
    png_imperial_direct = render_wrapped_og_png(demo, units="imperial")
    assert png_metric_direct != png_imperial_direct

    with TestClient(app) as client:
        # 3. Landing page OG meta tags + cache-busted static assets
        home = client.get("/", headers={"x-forwarded-proto": "https", "host": "wrapped.randshift.com"})
        assert home.status_code == 200
        assert 'property="og:image" content="https://wrapped.randshift.com/og/default.png"' in home.text
        assert 'name="twitter:card" content="summary_large_image"' in home.text
        assert re.search(r'/static/app\.js\?v=[0-9a-f]{10}', home.text)
        assert re.search(r'/static/styles\.css\?v=[0-9a-f]{10}', home.text)
        assert re.search(r'/static/card-export\.js\?v=[0-9a-f]{10}', home.text)

        # 4. Default (Imperial) shared page OG meta tags (Discord & X preview)
        shared = client.get(
            f"/w/{share_id}",
            headers={"x-forwarded-proto": "https", "host": "wrapped.randshift.com", "user-agent": "Discordbot/2.0"},
        )
        assert shared.status_code == 200
        assert f'property="og:image" content="https://wrapped.randshift.com/og/{share_id}.png"' in shared.text
        assert " mi •" in shared.text
        assert "Alex's" in shared.text or "Alex&#x27;s" in shared.text
        assert "Mercer" not in shared.text
        assert 'property="og:image:width" content="1200"' in shared.text

        # 5. Metric shared page OG meta tags (?units=metric)
        shared_met = client.get(
            f"/w/{share_id}?units=metric",
            headers={"x-forwarded-proto": "https", "host": "wrapped.randshift.com"},
        )
        assert shared_met.status_code == 200
        assert f'property="og:image" content="https://wrapped.randshift.com/og/{share_id}.png?units=metric"' in shared_met.text
        assert f'property="og:url" content="https://wrapped.randshift.com/w/{share_id}?units=metric"' in shared_met.text
        assert " km •" in shared_met.text

        # 6. Dynamic PNG endpoints return valid 1200x630 PNGs & separate cache entries for imperial (default) vs metric
        default_resp = client.get("/og/default.png")
        imperial_resp = client.get(f"/og/{share_id}.png")
        metric_resp = client.get(f"/og/{share_id}.png?units=metric")
        for resp in (default_resp, metric_resp, imperial_resp):
            assert resp.status_code == 200
            assert resp.headers["content-type"] == "image/png"
            img = Image.open(io.BytesIO(resp.content))
            assert img.size == (1200, 630)
        assert metric_resp.content != imperial_resp.content

        # 7. Per-slide shareable deep links & slide-specific OG PNG previews
        slide_page = client.get(
            f"/w/{share_id}?slide=power_zones&units=metric",
            headers={"x-forwarded-proto": "https", "host": "wrapped.randshift.com"},
        )
        assert slide_page.status_code == 200
        assert (
            f'property="og:image" content="https://wrapped.randshift.com/og/{share_id}.png?slide=power_zones&amp;units=metric"'
            in slide_page.text
        )
        assert "Wattage" in slide_page.text

        pz_png = client.get(f"/og/{share_id}.png?slide=power_zones")
        sh_png = client.get(f"/og/{share_id}.png?slide=second_home&units=metric")
        for r in (pz_png, sh_png):
            assert r.status_code == 200
            assert r.headers["content-type"] == "image/png"
            assert Image.open(io.BytesIO(r.content)).size == (1200, 630)
        assert pz_png.content != imperial_resp.content
        assert sh_png.content != pz_png.content


def test_frontend_metric_to_imperial_js_converter():
    """Verify static/app.js convertUnitText handles km, m, yd, /km, km/h, and °C/°F without false positives."""
    import shutil
    import subprocess

    node_bin = shutil.which("node")
    if not node_bin:
        return

    app_js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
    # Extract convertUnitText + constants and run assertions in Node
    script = """
    const KM_TO_MI = 0.621371;
    const M_TO_FT = 3.28084;
    const M_TO_YD = 1.09361;
    let unitSystem = "imperial";
    const isImperial = () => unitSystem === "imperial";
    """
    start = app_js.index("function convertUnitText(")
    end = app_js.index("window.convertGarminUnitText", start)
    fn_src = app_js[start:end]

    assertions = """
    const assert = require("assert");
    // Pace
    assert.strictEqual(convertUnitText("4:52 /km"), "7:50 /mi");
    assert.strictEqual(convertUnitText("5:00 /km"), "8:03 /mi");
    // Speed
    assert.strictEqual(convertUnitText("32.3 km/h"), "20.1 mph");
    // Distance
    assert.strictEqual(convertUnitText("73.6 km"), "45.7 mi");
    assert.strictEqual(convertUnitText("4,086 km"), "2,539 mi");
    // Elevation vs swim/row meters
    assert.strictEqual(convertUnitText("1,261 m"), "4,137 ft");
    assert.strictEqual(convertUnitText("9,924 m", { isWaterOrRow: true }), "10,853 yd");
    // Temperature
    assert.strictEqual(convertUnitText("1.5°C (35°F)"), "35°F (1.5°C)");
    // Non-matching strings must stay untouched
    assert.strictEqual(convertUnitText("55 min"), "55 min");
    assert.strictEqual(convertUnitText("189 bpm"), "189 bpm");
    assert.strictEqual(convertUnitText("214"), "214");
    // Metric mode returns input unchanged
    unitSystem = "metric";
    assert.strictEqual(convertUnitText("73.6 km"), "73.6 km");
    assert.strictEqual(convertUnitText("4:52 /km"), "4:52 /km");
    console.log("ALL_JS_UNIT_TESTS_PASSED");
    """
    res = subprocess.run([node_bin, "-e", script + fn_src + assertions], capture_output=True, text=True, check=False)
    assert res.returncode == 0, f"Node unit test failed: {res.stderr}"
    assert "ALL_JS_UNIT_TESTS_PASSED" in res.stdout


def test_metrics_tracking_shared_only_viewers_and_admin_auth(tmp_path: Path, monkeypatch):
    app = create_app(db_path=tmp_path / "metrics.db")
    share_id = app.state.store.save(build_demo_wrapped(), is_demo=False)

    with TestClient(app) as client:
        # 1. Bot previewing /w/{share_id} must NOT be counted
        client.get(f"/w/{share_id}", headers={"user-agent": "Discordbot/2.0", "cf-ipcountry": "US"})

        # 2. Visitor A: views shared link ONLY (from Denver, CO, US on iPhone via Discord)
        client.cookies.set("gw_vid", "visitor_shared_only_1")
        client.get(
            f"/w/{share_id}",
            headers={
                "user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)",
                "cf-ipcountry": "US",
                "cf-region": "Colorado",
                "cf-ipcity": "Denver",
                "referer": "https://discord.com/channels/123",
            },
        )

        # 3. Visitor B: views shared link, then shares it & runs demo (creator conversion)
        client.cookies.set("gw_vid", "visitor_creator_2")
        client.get(
            f"/w/{share_id}",
            headers={"cf-ipcountry": "CA", "cf-region": "Ontario", "cf-ipcity": "Toronto"},
        )
        client.post("/api/events", json={"event_type": "share_link", "share_id": share_id})
        client.post("/api/events", json={"event_type": "share_png", "share_id": share_id})
        demo_job = client.post("/api/demo").json()["job_id"]
        for _ in range(40):
            if client.get(f"/api/jobs/{demo_job}").json()["status"] == "ready":
                break
            time.sleep(0.1)

        # Enforce ADMIN_TOKEN when configured
        monkeypatch.setenv("ADMIN_TOKEN", "top-secret-token")
        assert client.get("/api/admin/metrics").status_code == 401
        assert client.get("/admin/metrics?token=wrong").status_code == 401

        res = client.get("/api/admin/metrics?token=top-secret-token")
        assert res.status_code == 200
        m = res.json()
        ov = m["overview"]
        assert ov["unique_visitors"] == 2
        assert ov["mobile_visitors"] == 1
        assert ov["shared_viewers_total"] == 2
        assert ov["shared_only_viewers"] == 1
        assert ov["shared_to_creator_conversions"] == 1
        assert ov["total_shares"] == 2
        assert ov["share_link_count"] == 1
        assert ov["share_png_count"] == 1

        countries = {loc["country"] for loc in m["locations"]}
        assert "US" in countries and "CA" in countries
        refs = {r["referrer_host"] for r in m["referrers"]}
        assert "discord.com" in refs

        # HTML dashboard renders cleanly including All Created Wrappeds table
        assert len(m["all_reports"]) >= 2
        assert any(r["share_id"] == share_id for r in m["all_reports"])
        html_res = client.get("/admin/metrics?token=top-secret-token")
        assert html_res.status_code == 200
        assert "Shared-Only Viewers" in html_res.text
        assert "All Created Wrappeds" in html_res.text
        assert "Denver, Colorado, US" in html_res.text


def test_garmin_oauth_pkce_callback_webhook_and_logo_assets(tmp_path: Path, monkeypatch):
    from urllib.parse import parse_qs, urlparse

    app = create_app(db_path=tmp_path / "oauth.db")
    # Keep unit test fast while verifying default production wait is 300s (5 minutes)
    assert app.state.sync_manager.oauth_max_wait_seconds == 300.0
    app.state.sync_manager.oauth_max_wait_seconds = 2.0
    app.state.sync_manager.oauth_settle_seconds = 0.1
    app.state.sync_manager.oauth_poll_interval = 0.05
    with TestClient(app) as client:
        # Unconfigured OAuth reports disabled
        monkeypatch.delenv("GARMIN_CLIENT_ID", raising=False)
        monkeypatch.delenv("GARMIN_CLIENT_SECRET", raising=False)
        assert client.get("/api/config").json() == {"oauth_enabled": False}

        # Logo & favicon assets serve cleanly and are wired into HTML
        home = client.get("/")
        assert "/static/favicon.svg" in home.text
        assert "/static/apple-touch-icon.png" in home.text
        assert "/static/logo.svg" in home.text
        for asset in ("/static/logo.svg", "/static/favicon.svg", "/static/favicon-32.png", "/static/apple-touch-icon.png"):
            assert client.get(asset).status_code == 200

        # Configure OAuth2 PKCE credentials (remains hidden until ENABLE_GARMIN_OAUTH=true)
        monkeypatch.setenv("GARMIN_CLIENT_ID", "test-client-id")
        monkeypatch.setenv("GARMIN_CLIENT_SECRET", "test-client-secret")
        monkeypatch.delenv("ENABLE_GARMIN_OAUTH", raising=False)
        assert client.get("/api/config").json() == {"oauth_enabled": False}

        monkeypatch.setenv("ENABLE_GARMIN_OAUTH", "true")
        assert client.get("/api/config").json() == {"oauth_enabled": True}

        # Step 1: /auth/garmin redirects to Garmin OAuth2 PKCE authorize URL
        start = client.get(
            "/auth/garmin",
            headers={"x-forwarded-proto": "https", "host": "wrapped.randshift.com"},
            follow_redirects=False,
        )
        assert start.status_code == 302
        loc = start.headers["location"]
        parsed = urlparse(loc)
        qs = parse_qs(parsed.query)
        assert parsed.netloc == "connect.garmin.com"
        assert parsed.path == "/oauth2Confirm"
        assert qs["client_id"] == ["test-client-id"]
        assert qs["code_challenge_method"] == ["S256"]
        assert qs["redirect_uri"] == ["https://wrapped.randshift.com/auth/garmin/callback"]
        state = qs["state"][0]

        # Pre-populate webhook buffer as if Garmin pushed a backfilled activity
        wh = client.post(
            "/api/garmin/webhook",
            json={
                "activities": [
                    {
                        "userId": "garmin-user-42",
                        "activityId": 99901,
                        "activityName": "OAuth Morning Run",
                        "activityType": "RUNNING",
                        "startTimeInSeconds": 1780000000,
                        "startTimeOffsetInSeconds": -14400,
                        "distanceInMeters": 10000.0,
                        "durationInSeconds": 3000.0,
                        "totalElevationGainInMeters": 120.0,
                        "activeKilocalories": 620.0,
                        "averageSpeedInMetersPerSecond": 3.33,
                    }
                ]
            },
        )
        assert wh.status_code == 200
        assert wh.json()["ingested"] == 1

        # Step 2: /auth/garmin/callback exchanges code and starts OAuth sync job
        with (
            patch("app.main.exchange_code_for_token", return_value={"access_token": "tok-123"}),
            patch("app.garmin_sync.fetch_garmin_user_id", return_value="garmin-user-42"),
            patch("app.garmin_sync.trigger_garmin_backfill", return_value=None),
            patch("app.garmin_sync.pull_recent_oauth_activities", return_value=[]),
        ):
            cb = client.get(f"/auth/garmin/callback?code=auth-code-xyz&state={state}", follow_redirects=False)
            assert cb.status_code == 302
            assert cb.headers["location"].startswith("/?oauth_job=")
            job_id = cb.headers["location"].split("oauth_job=", 1)[1]

            for _ in range(30):
                poll = client.get(f"/api/jobs/{job_id}").json()
                if poll["status"] == "ready":
                    break
                time.sleep(0.05)
            assert poll["status"] == "ready"
            wrapped = client.get(f"/api/wrapped/{poll['wrapped_id']}").json()
            assert wrapped["slides"][0]["total_activities"] == 1

        # Deregistration endpoint returns 200 OK
        dereg = client.post("/api/garmin/deregister", json={"deregistrations": [{"userId": "garmin-user-42"}]})
        assert dereg.status_code == 200
        assert dereg.json() == {"status": "ok"}


def test_webhook_callback_ssrf_allowlist_and_rate_limiting(tmp_path: Path):
    from app.garmin_oauth import is_allowed_garmin_callback_url

    # Only HTTPS *.garmin.com URLs are allowed
    assert is_allowed_garmin_callback_url("https://apis.garmin.com/wellness-api/rest/activities?id=1")
    assert is_allowed_garmin_callback_url("https://garmin.com/callback")
    assert not is_allowed_garmin_callback_url("http://apis.garmin.com/wellness-api/rest/activities")
    assert not is_allowed_garmin_callback_url("https://garmin.com.evil.com/steal")
    assert not is_allowed_garmin_callback_url("https://169.254.169.254/latest/meta-data/")
    assert not is_allowed_garmin_callback_url("https://user:pass@apis.garmin.com/test")

    # Rate limiter blocks >10 /api/demo requests from the same IP with 429
    app = create_app(db_path=tmp_path / "rl.db")
    with TestClient(app) as client:
        for _ in range(10):
            r = client.post("/api/demo", headers={"cf-connecting-ip": "203.0.113.10"})
            assert r.status_code == 200
        blocked = client.post("/api/demo", headers={"cf-connecting-ip": "203.0.113.10"})
        assert blocked.status_code == 429
        # Different IP is unaffected
        other = client.post("/api/demo", headers={"cf-connecting-ip": "203.0.113.11"})
        assert other.status_code == 200

        # Standard HTTP security headers present
        home = client.get("/")
        assert home.headers["x-content-type-options"] == "nosniff"
        assert home.headers["x-frame-options"] == "DENY"
        assert home.headers["referrer-policy"] == "strict-origin-when-cross-origin"


