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


def test_demo_wrapped_has_all_14_adaptive_slides():
    report = build_demo_wrapped()
    slide_ids = [s["id"] for s in report["slides"]]
    assert slide_ids == [
        "intro",
        "sport_dna",
        "prs",
        "sport_highlights",
        "locations",
        "rhythm",
        "heatmaps",
        "streaks",
        "steps",
        "recovery",
        "readiness",
        "quirky_awards",
        "yoy",
        "finale",
    ]
    assert report["slide_count"] == 14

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
    # 5. Location highlights (Home Turf + Vacation/Away spots, zero raw coordinates persisted)
    loc = by_id["locations"]
    assert loc["home_turf"]["name"] == "Boulder, CO"
    assert loc["places_explored"] >= 2
    assert len(loc["away_spots"]) >= 1
    assert "startLatitude" not in str(loc)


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
        assert len(payload["slides"]) == 14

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
            assert wrapped["athlete_name"] == "Jordan Trail"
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
