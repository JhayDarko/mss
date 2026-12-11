from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import psycopg
from fastapi.testclient import TestClient

from app import app
from core.stats_sql import get_top, resolve_date_range


class RecordingCursor:
    def execute(self, query: str, params: tuple[object, ...]) -> None:
        self.query = query
        self.params = params

    def fetchall(self) -> list[dict[str, object]]:
        return []


def test_custom_date_range_uses_inclusive_local_dates_across_dst() -> None:
    bounds = resolve_date_range(
        "all",
        date(2026, 3, 8),
        date(2026, 3, 8),
        "America/New_York",
    )

    assert bounds is not None
    assert bounds.start == datetime(2026, 3, 8, tzinfo=ZoneInfo("America/New_York"))
    assert bounds.end_exclusive == datetime(
        2026, 3, 9, tzinfo=ZoneInfo("America/New_York")
    )
    elapsed = bounds.end_exclusive.astimezone(UTC) - bounds.start.astimezone(UTC)
    assert elapsed == timedelta(hours=23)


def test_preset_range_uses_local_today_and_validates_reversed_dates() -> None:
    bounds = resolve_date_range(
        "7d",
        None,
        None,
        "America/Bogota",
        today=date(2026, 12, 11),
    )

    assert bounds is not None
    assert bounds.start.date() == date(2026, 12, 5)
    assert bounds.end_exclusive.date() == date(2026, 12, 12)

    try:
        resolve_date_range(
            "all",
            date(2026, 12, 12),
            date(2026, 12, 11),
            "America/Bogota",
        )
    except ValueError as error:
        assert "posterior" in str(error)
    else:
        raise AssertionError("Expected reversed dates to be rejected")


def test_current_week_starts_on_monday_in_the_configured_timezone() -> None:
    bounds = resolve_date_range(
        "week",
        None,
        None,
        "America/Bogota",
        today=date(2026, 12, 11),
    )

    assert bounds is not None
    assert bounds.start.date() == date(2026, 12, 7)
    assert bounds.end_exclusive.date() == date(2026, 12, 12)


def test_artist_ranking_applies_page_offset_after_the_limit() -> None:
    cursor = RecordingCursor()

    rows = get_top(
        cursor,
        None,
        "artist",
        limit=21,
        offset=40,
    )

    assert rows == []
    assert "limit %s\noffset %s" in cursor.query
    assert cursor.params[-2:] == (21, 40)


def test_custom_range_requires_both_dates() -> None:
    try:
        resolve_date_range(
            "all",
            date(2026, 12, 11),
            None,
            "America/Bogota",
        )
    except ValueError as error:
        assert "ambas fechas" in str(error)
    else:
        raise AssertionError("Expected a partial custom range to be rejected")


def test_protected_api_requires_a_valid_key(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")

    with TestClient(app) as client:
        missing_key = client.get("/api/summary")
        wrong_key = client.get(
            "/api/summary",
            headers={"X-API-Key": "wrong-secret"},
        )

    assert missing_key.status_code == 401
    assert wrong_key.status_code == 401


def test_protected_api_fails_closed_without_a_configured_key(monkeypatch) -> None:
    monkeypatch.delenv("APP_API_KEY", raising=False)

    with TestClient(app) as client:
        response = client.get(
            "/api/summary",
            headers={"X-API-Key": "anything"},
        )

    assert response.status_code == 503
    assert "secret" not in response.text.casefold()


def test_top_rejects_rankings_not_supported_for_the_entity(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")

    with TestClient(app) as client:
        response = client.get(
            "/api/top?entity=track&metric=albums",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 422


def test_top_rejects_offsets_outside_the_supported_range(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")

    with TestClient(app) as client:
        response = client.get(
            "/api/top?entity=artist&offset=10001",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 422


def test_report_history_rejects_unknown_periods(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")

    with TestClient(app) as client:
        response = client.get(
            "/api/report-history?period=day",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 422


def test_period_leaders_accept_only_weekly_or_monthly_periods(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")

    with TestClient(app) as client:
        response = client.get(
            "/api/period-leaders?period=year",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 422


def test_dashboard_is_served_without_exposing_statistics(monkeypatch) -> None:
    monkeypatch.delenv("APP_API_KEY", raising=False)

    with TestClient(app) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert "Tu música, en datos." in response.text


def test_health_is_public_and_database_errors_are_generic(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://private.example/secret")

    def fail_connect(*args, **kwargs):
        raise psycopg.OperationalError("private connection details")

    monkeypatch.setattr("app.psycopg.connect", fail_connect)

    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 503
    assert "private" not in response.text.casefold()
