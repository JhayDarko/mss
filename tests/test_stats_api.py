from __future__ import annotations

import base64
import hashlib
import json
import re
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

import app as app_module
from app import app
from core.normalize import load_rules
from core.stats_sql import (
    _get_artist_achievements,
    get_activity,
    get_album_profile,
    get_artist_lifecycle,
    get_artist_marathons,
    get_comparison_ranges,
    get_data_quality,
    get_inactive_artists,
    get_obsessions,
    get_period_leader_wins,
    get_period_reports,
    get_records,
    get_sessions,
    get_streaks,
    get_summary,
    get_timeline,
    get_top,
    get_track_profile,
    get_yearly_highlights,
    get_yearly_recap,
    resolve_date_range,
)

PUBLIC_DIR = Path(__file__).resolve().parents[1] / "public"


def test_achievement_cache_keys_change_when_catalog_version_changes(monkeypatch) -> None:
    def request(path: str) -> Request:
        return Request(
            {
                "type": "http",
                "http_version": "1.1",
                "method": "GET",
                "scheme": "http",
                "path": path,
                "raw_path": path.encode("ascii"),
                "query_string": b"",
                "headers": [],
                "client": ("testclient", 80),
                "server": ("testserver", 80),
            }
        )

    original_achievements_key = app_module._cache_context(
        request("/api/achievements/catalog")
    )["cache_key"]
    original_summary_key = app_module._cache_context(
        request("/api/summary")
    )["cache_key"]

    monkeypatch.setattr(app_module, "CATALOG_VERSION", 999)

    assert app_module._cache_context(request("/api/achievements/catalog"))[
        "cache_key"
    ] != original_achievements_key
    assert app_module._cache_context(request("/api/summary"))[
        "cache_key"
    ] == original_summary_key


def _dashboard_module_source(client: TestClient) -> str:
    sources = []
    for path in sorted((PUBLIC_DIR / "js").rglob("*.js")):
        asset_path = path.relative_to(PUBLIC_DIR).as_posix()
        response = client.get(f"/{asset_path}")
        assert response.status_code == 200
        sources.append(response.text)
    return "\n".join(sources)


class RecordingCursor:
    def __init__(self) -> None:
        self.statements: list[tuple[str, tuple[object, ...]]] = []

    def execute(
        self,
        query: str,
        params: tuple[object, ...] = (),
    ) -> None:
        self.query = query
        self.params = params
        self.statements.append((query, params))

    def fetchall(self) -> list[dict[str, object]]:
        return []

    def fetchone(self) -> None:
        return None


class ResultCursor:
    def __init__(self, results: list[object]) -> None:
        self.results = iter(results)
        self.statements: list[tuple[str, tuple[object, ...]]] = []

    def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
        self.statements.append((query, params))

    def fetchone(self):
        return next(self.results)

    def fetchall(self):
        return next(self.results)


def test_track_profile_includes_current_positions_and_historical_number_one_periods() -> None:
    cursor = ResultCursor(
        [
            {
                "title": "CELL",
                "artists": ["Nko"],
                "album": "Test",
                "plays": 25,
                "active_days": 12,
                "first_play": None,
                "last_play": None,
            },
            [],
            {"all_time": 3, "year": 1},
            [
                {"period": "month", "period_start": date(2025, 4, 1), "plays": 15},
                {"period": "year", "period_start": date(2024, 1, 1), "plays": 90},
            ],
        ]
    )

    profile = get_track_profile(cursor, None, "CELL", ["Nko"], "America/Bogota")

    assert profile["achievements"] == {
        "current_ranks": {"all_time": 3, "year": 1},
        "top_song_wins": {
            "month": {
                "count": 1,
                "periods": [{"start": date(2025, 4, 1), "plays": 15}],
            },
            "year": {
                "count": 1,
                "periods": [{"start": date(2024, 1, 1), "plays": 90}],
            },
        },
    }
    rank_query, rank_params = cursor.statements[2]
    assert "public.total_group" in rank_query
    assert "public.daily_group" in rank_query
    assert "row_number()" in rank_query
    assert rank_params[:2] == ("CELL", ["nko"])
    win_query, win_params = cursor.statements[3]
    assert "public.period_report" in win_query
    assert win_params[:2] == ("CELL", ["nko"])


def test_track_profile_without_matching_scrobbles_returns_empty_achievements() -> None:
    cursor = ResultCursor([None])

    profile = get_track_profile(cursor, None, "Unknown", [], "America/Bogota")

    assert profile["achievements"]["current_ranks"] == {
        "all_time": None,
        "year": None,
    }
    assert profile["achievements"]["top_song_wins"]["month"]["count"] == 0
    assert len(cursor.statements) == 1


def test_artist_achievements_count_ranks_wins_and_track_certifications() -> None:
    cursor = ResultCursor(
        [
            [
                {"period": "all_time", "position": 12},
                {"period": "week", "position": 2},
            ],
            [
                {"period": "week", "period_start": date(2025, 1, 3), "plays": 10},
                {"period": "week", "period_start": date(2025, 1, 10), "plays": 12},
                {"period": "year", "period_start": date(2024, 1, 1), "plays": 80},
            ],
            [
                {
                    "period": "month",
                    "period_start": date(2024, 5, 1),
                    "title": "Tema mensual",
                    "artists": ["Artista"],
                    "plays": 20,
                }
            ],
            [
                {"year": 2024, "position": 1, "plays": 100},
                {"year": 2023, "position": 8, "plays": 80},
                {"year": 2022, "position": 101, "plays": 50},
            ],
            [
                {
                    "year": 2024,
                    "position": 3,
                    "title": "Tema anual",
                    "artists": ["Artista"],
                    "plays": 70,
                },
                {
                    "year": 2023,
                    "position": 100,
                    "title": "Otro tema",
                    "artists": ["Artista"],
                    "plays": 55,
                },
            ],
            [
                {"position": 1, "title": "Diamante", "artists": ["Artista"], "plays": 120},
                {"position": 3, "title": "Platino", "artists": ["Artista"], "plays": 80},
                {"position": 201, "title": "Oro", "artists": ["Artista"], "plays": 55},
            ],
        ]
    )

    achievements = _get_artist_achievements(cursor, 7, "UTC")

    assert achievements["current_ranks"] == {"all_time": 12, "week": 2}
    assert achievements["period_leader_wins"]["week"]["count"] == 2
    assert achievements["period_leader_wins"]["year"]["count"] == 1
    assert achievements["top_track_wins"]["month"]["count"] == 1
    assert achievements["yearly_artist_counts"] == {
        "top_5": 1,
        "top_10": 2,
        "top_50": 2,
        "top_100": 2,
    }
    assert achievements["yearly_track_counts"]["top_100"] == 2
    assert achievements["all_time_track_counts"] == {
        "top_5": 2,
        "top_10": 2,
        "top_50": 2,
        "top_100": 2,
        "top_200": 2,
    }
    assert achievements["certifications"] == {
        "gold": 3,
        "platinum": 2,
        "diamond": 1,
        "tracks": [
            {"position": 1, "title": "Diamante", "artists": ["Artista"], "plays": 120},
            {"position": 3, "title": "Platino", "artists": ["Artista"], "plays": 80},
            {"position": 201, "title": "Oro", "artists": ["Artista"], "plays": 55},
        ],
    }


class PanoLogCursor:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self.rows = rows
        self.query = ""

    def execute(self, query: str) -> None:
        self.query = query

    def fetchall(self) -> list[dict[str, object]]:
        return self.rows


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


@pytest.mark.parametrize(
    ("today", "expected_start"),
    [
        (date(2026, 12, 10), date(2026, 12, 4)),
        (date(2026, 12, 11), date(2026, 12, 11)),
        (date(2026, 12, 13), date(2026, 12, 11)),
    ],
)
def test_current_week_starts_on_friday_in_the_configured_timezone(
    today: date,
    expected_start: date,
) -> None:
    bounds = resolve_date_range(
        "week",
        None,
        None,
        "America/Bogota",
        today=today,
    )

    assert bounds is not None
    assert bounds.start.date() == expected_start
    assert bounds.end_exclusive.date() == today + timedelta(days=1)


def test_weekly_report_reads_precomputed_rollups() -> None:
    cursor = RecordingCursor()

    get_period_reports(cursor, "America/Bogota", "week", 20)

    assert "from public.period_report" in cursor.query
    assert "where pr.period = %s" in cursor.query
    assert "order by pr.period_start desc" in cursor.query
    assert cursor.params == ("week", 20, 0)


def test_yearly_recap_reads_precomputed_period_reports() -> None:
    cursor = RecordingCursor()

    assert get_yearly_recap(cursor, None, "America/Bogota") == []

    assert "from public.period_report as pr" in cursor.query
    assert "where pr.period = 'year'" in cursor.query
    assert cursor.params == ()


def test_yearly_highlights_include_new_items_growth_words_and_moments() -> None:
    date_range = resolve_date_range(
        "all",
        date(2025, 1, 1),
        date(2025, 12, 31),
        "UTC",
    )
    assert date_range is not None
    expected = {
        "year": 2025,
        "new_artists": [{"name": "Artista nuevo", "plays": 12}],
        "growing_artists": [
            {
                "name": "Artista en crecimiento",
                "plays": 30,
                "previous_plays": 22,
                "increase": 8,
                "growth_percent": 36.4,
            }
        ],
        "top_growth_percent": [
            {
                "name": f"Artista porcentaje {rank}",
                "plays": rank + 5,
                "previous_plays": rank,
                "increase": 5,
                "growth_percent": round(500.0 / rank, 1),
            }
            for rank in range(1, 6)
        ],
        "new_tracks": [{"title": "Canción nueva", "plays": 7}],
        "title_words": [{"word": "noche", "tracks": 3}],
        "moments": {"longest_streak": 4},
    }
    growth_rows = [
        {
            **expected["growing_artists"][0],
            "absolute_rank": 1,
            "percentage_rank": 6,
        },
        *[
            {
                **artist,
                "absolute_rank": 11 - rank,
                "percentage_rank": rank,
            }
            for rank, artist in enumerate(expected["top_growth_percent"], start=1)
        ],
    ]
    growth_rows.sort(key=lambda row: row["absolute_rank"])
    cursor = ResultCursor(
        [
            expected["new_artists"],
            growth_rows,
            expected["new_tracks"],
            expected["title_words"],
            expected["moments"],
        ]
    )

    assert get_yearly_highlights(cursor, date_range) == expected

    assert len(cursor.statements) == 5
    growth_query, growth_params = cursor.statements[1]
    assert "where years.previous_plays > 0" in growth_query
    assert "order by growth_percent desc" in growth_query
    assert "where absolute_rank <= 5 or percentage_rank <= 5" in growth_query
    assert growth_params == (
        date(2024, 1, 1),
        date(2025, 1, 1),
        date(2025, 1, 1),
        date(2026, 1, 1),
        date(2024, 1, 1),
        date(2026, 1, 1),
    )
    moments_query, moments_params = cursor.statements[-1]
    assert "longest_streak" in moments_query
    assert moments_params == (
        date_range.start,
        date_range.end_exclusive,
        date_range.start,
        date_range.end_exclusive,
        date(2025, 1, 1),
        date(2026, 1, 1),
        date(2025, 1, 1),
        date(2026, 1, 1),
        date(2025, 1, 1),
        date(2026, 1, 1),
        date(2025, 1, 1),
        date(2026, 1, 1),
        date(2025, 1, 1),
        date(2026, 1, 1),
    )


def test_season_reports_keep_astronomical_date_windows() -> None:
    cursor = ResultCursor([{"min_year": 2025, "max_year": 2025}, []])

    assert get_period_reports(cursor, "America/Bogota", "season", 20) == []

    query, params = cursor.statements[1]
    assert "season_windows" in query
    assert params[-2:] == (20, 0)


def test_weekly_leader_streaks_use_friday_week_boundaries() -> None:
    cursor = RecordingCursor()

    get_period_leader_wins(cursor, "America/Bogota", "week")

    assert "from public.period_report" in cursor.query
    assert "period_start < %s" in cursor.query
    assert cursor.params[0] == "week"
    today = datetime.now(ZoneInfo("America/Bogota")).date()
    assert cursor.params[1] == today - timedelta(days=(today.weekday() - 4) % 7)


def test_weekly_timeline_uses_friday_week_boundaries() -> None:
    cursor = RecordingCursor()

    get_timeline(cursor, None, "America/Bogota", "week")

    assert "date_trunc('week', d.day::timestamp - interval '4 days')" in cursor.query
    assert "from public.daily_total as d" in cursor.query
    assert cursor.params == ()


def test_activity_and_records_read_from_daily_rollups() -> None:
    cursor = RecordingCursor()

    activity = get_activity(cursor, None, "America/Bogota")
    assert activity == {
        "by_hour": [],
        "by_weekday": [],
        "heatmap": [],
        "weekday_comparison": [],
    }
    activity_queries = [query for query, _ in cursor.statements]
    assert "public.daily_hour" in activity_queries[0]
    assert "public.daily_total" in activity_queries[1]
    assert "public.daily_hour" in activity_queries[2]
    assert "public.daily_total" in activity_queries[3]

    records_cursor = RecordingCursor()
    get_records(records_cursor, None, "America/Bogota")
    assert len(records_cursor.statements) == 6
    assert all(
        "public.daily_" in query
        for query, _ in records_cursor.statements
    )


def test_365_day_range_includes_today_and_the_previous_364_days() -> None:
    bounds = resolve_date_range(
        "365d",
        None,
        None,
        "America/Bogota",
        today=date(2026, 12, 11),
    )

    assert bounds is not None
    assert bounds.start.date() == date(2025, 12, 12)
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


def test_all_time_artist_search_is_accent_and_case_insensitive() -> None:
    cursor = RecordingCursor()

    get_top(cursor, None, "artist", search_term="Róndodasosa")

    assert "position(%s in a.name_key) > 0" in cursor.query
    assert cursor.params == ("all", "rondodasosa", 10, 0)


def test_filtered_artist_search_keeps_role_and_date_parameters() -> None:
    date_range = resolve_date_range(
        "all",
        date(2026, 1, 1),
        date(2026, 1, 31),
        "UTC",
    )
    assert date_range is not None
    cursor = RecordingCursor()

    get_top(
        cursor,
        date_range,
        "artist",
        role="featuring",
        search_term="Recycled J",
    )

    assert "position(%s in a.name_key) > 0" in cursor.query
    assert cursor.params[-6:] == (
        date(2026, 1, 1),
        date(2026, 2, 1),
        "featuring",
        "recycled j",
        10,
        0,
    )


def test_album_ranking_uses_the_most_credited_primary_artist() -> None:
    cursor = RecordingCursor()

    assert get_top(cursor, None, "album", limit=11) == []

    assert "album_artist_names as" in cursor.query
    assert "count(distinct lower(btrim(t.title))) as track_count" in cursor.query
    assert "ta.role = 'primary'" in cursor.query
    assert "rank() over" in cursor.query
    assert "an.artists" in cursor.query
    assert cursor.params[-2:] == (11, 0)


def test_album_profile_artist_summary_uses_album_lead_artist() -> None:
    cursor = RecordingCursor()

    profile = get_album_profile(cursor, None, "Me Muevo Con Dios", "America/Bogota")

    assert profile["artists"] == []
    assert "count(distinct lower(btrim(mt.title))) as track_count" in cursor.query
    assert "ta.role = 'primary'" in cursor.query
    assert "rank() over (order by track_count desc)" in cursor.query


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


def test_read_only_api_is_public_without_a_configured_key(monkeypatch) -> None:
    monkeypatch.delenv("APP_API_KEY", raising=False)
    monkeypatch.setattr("app._query_database", lambda operation: {"plays": 7})

    with TestClient(app) as client:
        response = client.get("/api/summary")

    assert response.status_code == 200
    assert response.json() == {"plays": 7}


def test_now_playing_api_returns_the_latest_fresh_pano_track(monkeypatch) -> None:
    cursor = PanoLogCursor(
        [{
            "listen_type": "playing_now",
            "artist_name": "Artist",
            "track_name": "Song",
            "release_name": "Album",
            "received_at": datetime.now(UTC) - timedelta(seconds=30),
        }]
    )
    monkeypatch.setattr("app._query_database", lambda operation: operation(cursor))
    with TestClient(app) as client:
        response = client.get(
            "/api/now-playing",
        )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, max-age=5"
    assert response.json() == {
        "playing": True,
        "artist": "Artist",
        "track": "Song",
        "album": "Album",
    }
    assert "auth_valid = true" in cursor.query
    assert "latest_playing" in cursor.query
    assert "latest_completed" in cursor.query
    assert "auth_valid = true" in cursor.query


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [{
            "listen_type": "playing_now",
            "artist_name": "Artist",
            "track_name": "Song",
            "release_name": None,
            "received_at": datetime.now(UTC) - timedelta(minutes=11),
        }],
        [{
            "listen_type": "single",
            "artist_name": "Artist",
            "track_name": "Song",
            "release_name": None,
            "received_at": datetime.now(UTC),
        }],
    ],
)
def test_now_playing_api_hides_empty_expired_or_superseded_tracks(
    monkeypatch,
    rows: list[dict[str, object]],
) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")
    cursor = PanoLogCursor(rows)
    monkeypatch.setattr("app._query_database", lambda operation: operation(cursor))

    with TestClient(app) as client:
        response = client.get(
            "/api/now-playing",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 200
    assert response.json() == {"playing": False}


def test_now_playing_remains_active_when_pano_scrobbles_the_same_track(
    monkeypatch,
) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")
    now = datetime.now(UTC)
    cursor = PanoLogCursor(
        [
            {
                "listen_type": "playing_now",
                "artist_name": "MVRK",
                "track_name": "Otro Hotel",
                "release_name": None,
                "received_at": now - timedelta(minutes=4),
            },
            {
                "listen_type": "single",
                "artist_name": "mvrk y Quevedo",
                "track_name": "Otro Hotel",
                "release_name": None,
                "received_at": now - timedelta(seconds=5),
            },
        ]
    )
    monkeypatch.setattr("app._query_database", lambda operation: operation(cursor))
    monkeypatch.setattr("app.load_active_rules", lambda active_cursor: load_rules())

    with TestClient(app) as client:
        response = client.get(
            "/api/now-playing",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 200
    assert response.json() == {
        "playing": True,
        "artist": "MVRK",
        "track": "Otro Hotel",
        "album": None,
    }


def test_now_playing_clears_when_a_different_track_is_scrobbled(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")
    now = datetime.now(UTC)
    cursor = PanoLogCursor(
        [
            {
                "listen_type": "playing_now",
                "artist_name": "Artist",
                "track_name": "Current song",
                "release_name": None,
                "received_at": now - timedelta(minutes=4),
            },
            {
                "listen_type": "single",
                "artist_name": "Artist",
                "track_name": "Next song",
                "release_name": None,
                "received_at": now - timedelta(seconds=5),
            },
        ]
    )
    monkeypatch.setattr("app._query_database", lambda operation: operation(cursor))
    monkeypatch.setattr("app.load_active_rules", lambda active_cursor: load_rules())

    with TestClient(app) as client:
        response = client.get(
            "/api/now-playing",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 200
    assert response.json() == {"playing": False}


def test_top_rejects_rankings_not_supported_for_the_entity(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")

    with TestClient(app) as client:
        response = client.get(
            "/api/top?entity=track&metric=albums",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 422


def test_top_artist_search_passes_query_and_rejects_other_entities(monkeypatch) -> None:
    import app as application

    monkeypatch.setenv("APP_API_KEY", "expected-secret")
    monkeypatch.setattr(application, "_timezone_name", lambda: "UTC")
    cursor = RecordingCursor()
    monkeypatch.setattr(
        application,
        "_query_database",
        lambda operation: operation(cursor),
    )

    with TestClient(app) as client:
        response = client.get(
            "/api/top?entity=artist&search=R%C3%B3ndodasosa",
            headers={"X-API-Key": "expected-secret"},
        )
        invalid = client.get(
            "/api/top?entity=track&search=Rondodasosa",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 200
    assert cursor.params == ("all", "rondodasosa", 10, 0)
    assert invalid.status_code == 422


def test_top_rejects_offsets_outside_the_supported_range(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")

    with TestClient(app) as client:
        response = client.get(
            "/api/top?entity=artist&offset=1000001",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 422


def test_top_accepts_large_offsets_for_complete_rankings(monkeypatch) -> None:
    import app as application

    monkeypatch.setenv("APP_API_KEY", "expected-secret")
    monkeypatch.setattr(application, "_timezone_name", lambda: "UTC")
    cursor = RecordingCursor()
    monkeypatch.setattr(
        application,
        "_query_database",
        lambda operation: operation(cursor),
    )

    with TestClient(app) as client:
        response = client.get(
            "/api/top?entity=track&limit=101&offset=10100",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 200
    assert cursor.params == (101, 10100)


def test_report_history_rejects_unknown_periods(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")

    with TestClient(app) as client:
        response = client.get(
            "/api/report-history?period=day",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 422


def test_report_history_rejects_oversized_pages(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")

    with TestClient(app) as client:
        response = client.get(
            "/api/report-history?period=month&limit=121",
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


def test_report_history_supports_quarterly_periods() -> None:
    cursor = RecordingCursor()

    assert get_period_reports(cursor, "America/Bogota", "quarter", 20) == []
    assert "when 1 then 'Invierno'" in cursor.query
    assert "when 10 then 'Otoño'" in cursor.query
    assert "from public.period_report as pr" in cursor.query
    assert "where pr.period = %s" in cursor.query
    assert "limit %s\noffset %s" in cursor.query
    assert cursor.params == ("quarter", 20, 0)


def test_report_history_supports_server_side_offsets() -> None:
    cursor = RecordingCursor()

    assert get_period_reports(cursor, "America/Bogota", "month", 120, 240) == []

    assert cursor.params == ("month", 120, 240)


@pytest.mark.parametrize("period", ["week", "month", "year"])
def test_report_history_ctes_are_separated_for_database_parser(period: str) -> None:
    cursor = RecordingCursor()

    get_period_reports(cursor, "America/Bogota", period, 20)

    assert "from public.period_report as pr" in cursor.query


def test_report_history_supports_astronomical_season_boundaries() -> None:
    cursor = ResultCursor([{"min_year": 2025, "max_year": 2026}, []])

    assert (
        get_period_reports(cursor, "America/Bogota", "season", 20)
        == []
    )

    assert len(cursor.statements) == 2
    query, params = cursor.statements[1]
    assert "season_windows" in query
    assert "period_label" in query
    assert "Verano 2024/25" in params
    assert params[-2:] == (20, 0)


def test_southern_astronomical_summer_uses_solstice_and_equinox() -> None:
    cursor = ResultCursor([{"min_year": 2025, "max_year": 2025}, []])

    get_period_reports(
        cursor,
        "America/Bogota",
        "season",
        20,
    )

    params = cursor.statements[1][1]
    window_params = params[:-3]
    summer = next(
        tuple(window_params[index : index + 4])
        for index in range(0, len(window_params), 4)
        if window_params[index + 3] == "Verano 2024/25"
    )
    timezone = ZoneInfo("America/Bogota")
    assert summer[0].astimezone(timezone).date() == date(2024, 12, 21)
    assert summer[1].astimezone(timezone).date() == date(2025, 3, 20)


@pytest.mark.parametrize(
    ("period", "days"),
    [("7d", 7), ("30d", 30), ("365d", 365)],
)
def test_obsessions_find_best_historical_window(period: str, days: int) -> None:
    cursor = RecordingCursor()

    assert (
        get_obsessions(
            cursor,
            "America/Bogota",
            10,
            period,
        )
        == []
    )

    query = " ".join(cursor.query.lower().split())
    assert "public.daily_group as d" in query
    assert f"range between interval '{days - 1} days' preceding" in query
    assert "row_number() over" in query
    assert "partition by group_id order by plays desc, end_day desc" in query
    assert f"end_day - {days - 1} as start_day" in query
    assert "as start_day" in query
    assert "as end_day" in query
    assert "date_trunc" not in cursor.query
    assert cursor.params == (10,)


def test_obsessions_today_aggregates_track_repeats_without_period_grouping() -> None:
    cursor = RecordingCursor()
    today = date(2026, 12, 19)

    get_obsessions(
        cursor,
        "America/Bogota",
        10,
        "day",
        today=today,
    )

    assert cursor.params == (today, 10)
    assert "as start_day" in cursor.query
    assert "as end_day" in cursor.query
    assert "public.daily_group as d" in cursor.query
    assert "select min(d.title) as title" in cursor.query


def test_report_history_accepts_astronomical_seasons(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")
    monkeypatch.setattr("app._query_database", lambda operation: [])

    with TestClient(app) as client:
        response = client.get(
            "/api/report-history?period=season",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize("period", ["7d", "30d", "365d"])
def test_obsessions_api_accepts_rolling_windows(
    monkeypatch,
    period: str,
) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")
    monkeypatch.setattr("app._query_database", lambda operation: [])

    with TestClient(app) as client:
        response = client.get(
            f"/api/obsessions?period={period}",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 200
    assert response.json() == []


def test_statistics_api_accepts_365_day_range(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")
    monkeypatch.setattr("app._query_database", lambda operation: {"test": "ok"})

    with TestClient(app) as client:
        response = client.get(
            "/api/summary?range=365d",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 200


def test_dashboard_exposes_complete_range_and_season_controls() -> None:
    with TestClient(app) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert 'data-range="week"' in response.text
    assert 'data-range="365d"' in response.text
    assert '<option value="365d">' in response.text
    assert '<option value="month">Mensual</option>' in response.text
    assert '<option value="year">Anual</option>' in response.text
    assert '<option value="quarter">Trimestral</option>' in response.text
    assert '<option value="season">Estacional · hemisferio sur</option>' in response.text
    assert 'id="report-season-system"' not in response.text
    assert "temporadas de anime" not in response.text.lower()
    assert '<option value="day">Hoy</option>' in response.text
    assert '<option value="7d">Mejor tramo de 7 días</option>' in response.text
    assert '<option value="30d">Mejor tramo de 30 días</option>' in response.text
    assert '<option value="365d">Mejor tramo de 365 días</option>' in response.text
    chips = response.text.split('<div class="period-chips"', 1)[1].split("</div>", 1)[0]
    assert re.findall(r'data-range="([^"]+)"', chips) == [
        "today",
        "week",
        "7d",
        "month",
        "30d",
        "year",
        "365d",
        "all",
    ]


def test_comparison_ranges_clamp_to_prior_month_and_year_lengths() -> None:
    ranges = get_comparison_ranges(
        date(2026, 3, 31),
        "America/Bogota",
    )

    assert ranges["month"]["current"].start.date() == date(2026, 3, 1)
    assert ranges["month"]["current"].end_exclusive.date() == date(2026, 4, 1)
    assert ranges["month"]["previous"].start.date() == date(2026, 2, 1)
    assert ranges["month"]["previous"].end_exclusive.date() == date(2026, 3, 1)
    assert ranges["year"]["current"].end_exclusive.date() == date(2026, 4, 1)
    assert ranges["year"]["previous"].end_exclusive.date() == date(2025, 4, 1)


def test_sessions_use_the_configured_inactivity_gap_and_report_start_hours() -> None:
    cursor = ResultCursor(
        [
            {"sessions": 2, "average_plays": 3.5, "longest_plays": 5},
            {
                "started_at": datetime(2026, 12, 10, 23, tzinfo=UTC),
                "ended_at": datetime(2026, 12, 11, 0, tzinfo=UTC),
                "plays": 5,
                "span_seconds": 3600,
            },
            [{"hour": 18, "sessions": 2}],
        ]
    )

    result = get_sessions(cursor, None, "America/Bogota")

    assert result["sessions"] == 2
    assert result["longest"]["span_seconds"] == 3600
    assert result["start_hours"] == [{"hour": 18, "sessions": 2}]
    assert all("public.play_session" in query for query, _ in cursor.statements)
    assert cursor.statements[2][1] == ("America/Bogota",)


def test_artist_returns_use_the_selected_thirty_day_gap() -> None:
    cursor = RecordingCursor()

    assert get_artist_lifecycle(cursor, "America/Bogota", 30) == []

    assert "from public.daily_artist" in cursor.query
    assert "gap_days >= %s" in cursor.query
    assert cursor.params == (
        30,
        30,
        datetime.now(ZoneInfo("America/Bogota")).date(),
        100,
    )


def test_artist_marathons_are_runs_of_consecutive_scrobbles() -> None:
    cursor = RecordingCursor()

    assert get_artist_marathons(cursor, None) == []

    assert "row_number() over (order by p.played_at, p.id)" in cursor.query
    assert "having count(*) > 1" in cursor.query


def test_inactive_artist_alert_uses_the_configured_local_day_threshold() -> None:
    cursor = RecordingCursor()

    assert get_inactive_artists(cursor, "America/Bogota", 90, 50) == []

    assert "alp.last_day <= %s::date - %s" in cursor.query
    today = datetime.now(ZoneInfo("America/Bogota")).date()
    assert cursor.params == (today, today, 90, 50)


def test_album_ranking_includes_distinct_song_count() -> None:
    cursor = RecordingCursor()

    assert get_top(cursor, None, "album") == []

    assert "from public.total_album as totals" in cursor.query
    assert "totals.tracks" in cursor.query


def test_summary_reports_discovery_and_top_ten_concentration() -> None:
    cursor = ResultCursor(
        [
            {
                "total_plays": 100,
                "unique_tracks": 40,
                "unique_artists": 20,
                "unique_albums": 10,
                "active_days": 10,
                "first_play": None,
                "last_play": None,
                "_discovery_plays": 10,
                "_top10_artist_plays": 80,
                "_single_track_artists": 8,
                "_median_plays_per_active_day": 10,
            },
            {"day": date(2026, 12, 10), "plays": 20},
            [{"name": "Artist", "plays": 20}],
            [{"title": "Song", "artists": ["Artist"], "plays": 10}],
            [{"album": "Album", "plays": 5}],
        ]
    )

    summary = get_summary(cursor, None, "America/Bogota")

    assert summary["discovery_share_percent"] == 10
    assert summary["repeat_artist_plays"] == 90
    assert summary["top10_artist_share_percent"] == 80
    assert summary["single_track_artists"] == 8


def test_streak_summary_counts_inactive_days_between_scrobbles() -> None:
    cursor = ResultCursor(
        [
            {
                "longest_days": 1,
                "started_at": date(2026, 12, 1),
                "ended_at": date(2026, 12, 1),
            },
            {"days": [date(2026, 12, 1), date(2026, 12, 4)]},
            [],
        ]
    )

    result = get_streaks(cursor, None, "America/Bogota")

    assert result["overall"]["active_days"] == 2
    assert result["overall"]["inactive_days"] == 2
    assert result["overall"]["longest_inactive_days"] == 2


def test_quality_report_counts_aliases_only_when_database_has_canonical_name() -> None:
    cursor = ResultCursor(
        [
            {
                "unique_tracks": 2,
                "tracks_needing_review": 1,
                "plays_needing_review": 3,
            },
            [
                {
                    "raw_artist": "Digital Astro",
                    "normalized_artists": ["Astro"],
                },
                {
                    "raw_artist": "Machine Gun Kelly",
                    "normalized_artists": ["Machine Gun Kelly"],
                },
            ],
        ]
    )

    result = get_data_quality(cursor, load_rules())

    assert result["tracks_needing_review"] == 1
    assert result["alias_applied_tracks"] == 1
    assert result["aliases_applied"] == [
        {"alias": "Digital Astro", "canonical": "Astro", "tracks": 1}
    ]


def test_obsessions_reject_unsupported_period(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")

    with TestClient(app) as client:
        response = client.get(
            "/api/obsessions?period=quarter",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 422


def test_new_analytics_routes_are_public(monkeypatch) -> None:
    monkeypatch.delenv("APP_API_KEY", raising=False)
    monkeypatch.setattr("app._query_database", lambda operation: {"public": True})

    with TestClient(app) as client:
        responses = [
            client.get("/api/sessions"),
            client.get("/api/comparisons"),
            client.get("/api/milestones"),
            client.get("/api/data-quality"),
            client.get("/api/achievements/overview"),
            client.get("/api/achievements/catalog?entity=artist"),
            client.get("/api/achievements/catalog?entity=album"),
            client.get("/api/achievements/artist?name=Yung%20Beef"),
            client.get("/api/achievements/track?title=CELL&artists=Nko"),
            client.get("/api/achievements/album?name=Álbum"),
            client.get("/api/achievements/recent?limit=10"),
        ]
        monkeypatch.setattr(
            "app._run_database_operation",
            lambda operation, use_cache: {
                "available": True,
                "computed": False,
                "catalog_version": None,
                "current_catalog_version": 2,
                "computed_for_data_version": None,
                "current_data_version": 2,
                "computed_at": None,
            },
        )
        status = client.get("/api/achievements/status")
        monkeypatch.setattr("app._query_database", lambda operation: [])
        leaders = client.get("/api/achievements/leaders?code=artist_devotion")

    assert [response.status_code for response in responses] == [200] * 11
    assert status.status_code == 200
    assert status.json()["computed"] is False
    assert leaders.status_code == 200
    assert leaders.json() == []


def test_achievement_seen_accepts_unlock_ids_and_rejects_invalid_payload(monkeypatch) -> None:
    class SeenCursor:
        rowcount = 1

        def __init__(self) -> None:
            self.statements = []

        def execute(self, query, params=()) -> None:
            self.statements.append((query, params))

    cursor = SeenCursor()
    monkeypatch.setattr("app._write_database", lambda operation: operation(cursor))

    with TestClient(app) as client:
        response = client.post(
            "/api/achievements/seen",
            json={
                "ids": [
                    {
                        "entity_type": "artist",
                        "entity_id": 12,
                        "code": "artist_devotion",
                        "tier": 2,
                    },
                    {
                        "entity_type": "album",
                        "entity_id": 7,
                        "code": "album_plays",
                        "tier": 1,
                    },
                ]
            },
        )
        invalid = client.post("/api/achievements/seen", json={"ids": [[]]})

    assert response.status_code == 200
    assert response.json() == {"marked": 2}
    assert "update public.achievement_unlock" in cursor.statements[0][0].lower()
    assert cursor.statements[1][1][0] == "album"
    assert invalid.status_code == 422


def test_achievement_recalculation_requires_admin_key(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")

    with TestClient(app) as client:
        response = client.post("/api/achievements/recalculate")

    assert response.status_code == 401


def test_enrichment_route_is_public(monkeypatch) -> None:
    monkeypatch.delenv("APP_API_KEY", raising=False)
    monkeypatch.setattr("app._query_database", lambda operation: {"public": True})

    with TestClient(app) as client:
        response = client.get("/api/enrichment")

    assert response.status_code == 200


def test_entity_profile_routes_are_public(monkeypatch) -> None:
    monkeypatch.delenv("APP_API_KEY", raising=False)
    monkeypatch.setattr("app._query_database", lambda operation: {"public": True})

    with TestClient(app) as client:
        responses = [
            client.get("/api/artist-profile?name=Rose%20Villain"),
            client.get("/api/track-profile?title=CELL&artists=Nko"),
            client.get("/api/album-profile?name=Trenches%20Baby"),
        ]

    assert [response.status_code for response in responses] == [200, 200, 200]


def test_dashboard_is_served_without_a_login_gate(monkeypatch) -> None:
    monkeypatch.delenv("APP_API_KEY", raising=False)

    with TestClient(app) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert "Tu música, en datos." in response.text
    assert 'id="key-gate"' not in response.text
    assert 'id="settings-admin-key"' in response.text


def test_dashboard_element_ids_are_unique(monkeypatch) -> None:
    monkeypatch.delenv("APP_API_KEY", raising=False)

    with TestClient(app) as client:
        response = client.get("/")

    ids = re.findall(r'\bid="([^"]+)"', response.text)
    duplicates = sorted(
        element_id
        for element_id, count in Counter(ids).items()
        if count > 1
    )

    assert duplicates == []


def test_dashboard_phase1_visual_fixes(monkeypatch) -> None:
    monkeypatch.delenv("APP_API_KEY", raising=False)

    with TestClient(app) as client:
        response = client.get("/")

        styles = client.get("/styles.v1.css")
        script = client.get("/app.v1.js")
        modules = _dashboard_module_source(client)

    html = response.text + styles.text + script.text + modules
    assert '.heat-cell[data-level="4"]' in html
    assert 'td { overflow-wrap: anywhere; vertical-align: middle; }' in html
    assert ".entity-link { display: flex; align-items: center; width: 100%; appearance: none; border: 0; min-height: 44px;" in html
    assert 'useGrouping: "always"' in html
    assert '--muted: #56665d;' in html
    assert 'var(--overlay)' in html
    assert 'id="entity-profile-page"' in html
    assert 'id="profile-back"' in html
    assert 'id="profile-home"' in html
    assert 'id="profile-range-select"' in html
    assert 'th.scope = "col"' in html
    assert 'caption.className = "sr-only"' in html
    assert "No disponible en el CSV" not in html
    assert 'id="profile-achievements"' in html
    assert "Discos de Oro, Platino y Diamante" in html
    assert 'id="tab-achievements"' in html
    assert 'id="profile-achievements"' in html
    assert 'id="achievement-tab-albums"' in html
    assert 'id="achievement-pane-albums"' in html
    assert 'id="achievements-album-leaders"' in html
    assert "renderAchievementCard(family)" in html
    assert "profile-achievement-history" in html
    assert "achievement-tier-ladder" in html


def test_dashboard_phase2_navigation_and_scope(monkeypatch) -> None:
    monkeypatch.delenv("APP_API_KEY", raising=False)

    with TestClient(app) as client:
        response = client.get("/")

        styles = client.get("/styles.v1.css")
        script = client.get("/app.v1.js")
        modules = _dashboard_module_source(client)

    html = response.text + styles.text + script.text + modules
    assert 'class="period-chip"' in html
    assert 'data-scope="all"' in html
    assert 'data-scope="filtered"' in html
    assert 'data-scope="mixed"' not in html
    assert 'id="settings-button"' in html
    assert 'id="tab-summary"' in html
    assert 'id="tab-insights"' not in html
    assert 'function tabFromHash()' in html
    assert 'history.replaceState(null, "", `#${tabKey}`)' in html
    assert 'document.body.dataset.scope = scope;' in html
    assert 'scope-badge' in html
    assert 'class="more-metrics"' in html
    assert "overview-grid--secondary" in html
    assert "overview-grid .metric-card:nth-child(n+6)" not in html
    assert 'position: fixed;' in html
    assert 'env(safe-area-inset-bottom)' in html


def test_dashboard_phase3_chart_rankings_and_report_controls(monkeypatch) -> None:
    monkeypatch.delenv("APP_API_KEY", raising=False)

    with TestClient(app) as client:
        response = client.get("/")

        styles = client.get("/styles.v1.css")
        script = client.get("/app.v1.js")
        modules = _dashboard_module_source(client)

    html = response.text + styles.text + script.text + modules
    assert 'id="timeline-metric"' in html
    assert "function formatPeriodLabel(value, unit)" in html
    assert 'role="tablist" aria-label="Tipo de ranking"' in html
    assert 'id="ranking-year"' not in html
    assert 'id="recap-year"' in html
    assert 'id="annual-ranking-tabs"' in html
    assert 'data-annual-ranking="track"' in html
    assert "const annualRankingPageSize = 10;" in html
    assert "loadAnnualRankingPage(year)" in html
    assert '"Artistas con mayor crecimiento porcentual"' in html
    assert "history-details-grid" in html
    assert 'id="retry-load"' in html
    assert "year-bar-value-labels" in html
    assert "reportHistoryPageSize = 120" in html
    assert "loadMoreReportHistory(button)" in html
    assert "document.querySelectorAll('.section-nav [role=\"tab\"]')" in html
    assert "document.querySelector('.section-nav [role=\"tab\"][aria-selected=\"true\"]')" in html
    assert ".rank-table { max-height:" not in html
    assert "function renderRankList(" in html
    assert 'list.className = "rank-list"' in html
    assert 'card.className = "stat-card"' in html
    assert "function showPanelEmpty(panelId)" in html
    assert "function showPanelError(panelId, message, onRetry)" in html
    assert "panel-skeleton" in html
    assert ".rank-row { grid-template-columns: 2.5ch minmax(0, 1fr) 8ch" in html


def test_dashboard_phase4_mobile_and_accessibility_support(monkeypatch) -> None:
    monkeypatch.delenv("APP_API_KEY", raising=False)

    with TestClient(app) as client:
        response = client.get("/")

        styles = client.get("/styles.v1.css")
        script = client.get("/app.v1.js")
        modules = _dashboard_module_source(client)

    html = response.text + styles.text + script.text + modules
    assert html.count('class="tab-icon"') == 6
    assert 'id="tab-achievements"' in html
    assert ".table-wrap tbody tr { display: grid;" in html
    assert "height: 100dvh" in html
    assert "grid-template-rows: repeat(7, 14px)" in html
    assert 'id="activity-calendar-data"' in html
    assert 'id="listening-heatmap" role="img"' in html
    assert "top: auto;" in html
    assert "Ver datos del gráfico" in html
    assert "animation-iteration-count: 1 !important" in html
    assert "setPanelBusy(activeTab, true)" in html
    assert 'id="key-gate"' not in html
    assert "setDashboardInert(true);" not in html
    assert "max-width: var(--content-max)" in styles.text
    assert "Tu año en scrobbles" not in response.text
    assert "scrobble" not in response.text.casefold()
    assert 'id="first-play"' not in response.text
    assert 'id="enrichment-genres-chart"' in response.text
    assert "function renderEnrichmentChart(" in modules
    assert "enrichment-genres-table" not in html
    assert 'data-history-panel="artists"' in response.text
    assert 'key: "first_period"' not in modules


def test_dashboard_assets_are_served_separately() -> None:
    with TestClient(app) as client:
        response = client.get("/")
        styles = client.get("/css/main.css?v=6.31")
        script = client.get("/js/main.js?v=6.33")

    assert 'href="/css/main.css?v=6.31"' in response.text
    assert 'src="/js/main.js?v=6.33"' in response.text
    assert 'id="artist-search" type="search"' in response.text
    assert styles.headers["content-type"].startswith("text/css")
    assert "javascript" in script.headers["content-type"]
    assert 'integrity="sha384-T/4KgSWuZEPozpPz7rnnp/5lDSnpY1VPJCojf1S81uTHS1E38qgLfMgVsAeRCWc4"' in response.text


def test_dashboard_exposes_a_live_now_playing_card(monkeypatch) -> None:
    monkeypatch.delenv("APP_API_KEY", raising=False)

    with TestClient(app) as client:
        response = client.get("/")
        styles = client.get("/styles.v1.css")
        script = client.get("/app.v1.js")
        modules = _dashboard_module_source(client)

    html = response.text + styles.text + script.text + modules
    assert 'id="now-playing-card"' in html
    assert 'id="now-playing-track"' in html
    assert 'id="now-playing-artist"' in html
    assert 'request("now-playing"' in html
    assert "NOW_PLAYING_INTERVAL_MS = 1_000" in html
    assert "setInterval(() => void loadNowPlaying(), 1000)" not in html


def test_dashboard_assets_are_versioned_and_chart_js_is_served_locally() -> None:
    with TestClient(app) as client:
        response = client.get("/")
        styles = client.get("/css/main.css?v=6.31")
        script = client.get("/js/main.js?v=6.33")
        chart = client.get("/vendor/chart.umd.min.js")

    assert 'href="/css/main.css?v=6.31"' in response.text
    assert 'src="/js/main.js?v=6.33"' in response.text
    assert 'src="/vendor/chart.umd.min.js"' in response.text
    assert styles.status_code == 200
    assert script.status_code == 200
    assert chart.status_code == 200
    assert len(chart.content) > 100_000
    expected_integrity = (
        "sha384-"
        + base64.b64encode(hashlib.sha384(chart.content).digest()).decode("ascii")
    )
    assert f'integrity="{expected_integrity}"' in response.text
    assert (
        Path(__file__).resolve().parents[1]
        / "public"
        / "vendor"
        / "CHARTJS-LICENSE.md"
    ).is_file()


def test_dashboard_css_modules_are_served() -> None:
    with TestClient(app) as client:
        main_css = client.get("/css/main.css?v=6.31")
        css_modules = [
            client.get(f"/css/{name}?v=6.2")
            for name in (
                "tokens.css",
                "base.css",
                "layout.css",
                "components.css",
                "tabs.css",
            )
        ]

    assert main_css.status_code == 200
    assert all(response.status_code == 200 for response in css_modules)
    assert all(response.headers["content-type"].startswith("text/css") for response in css_modules)
    assert '@import url("/css/tokens.css?v=6.2")' in main_css.text
    assert '@import url("/css/components.css?v=6.26")' in main_css.text
    assert "body.profile-page-active #entity-profile-page { display: block; }" in css_modules[3].text


def test_vercel_uses_rewrites_and_versioned_asset_cache_headers() -> None:
    config = json.loads(
        (Path(__file__).resolve().parents[1] / "vercel.json").read_text(
            encoding="utf-8"
        )
    )

    assert "routes" not in config
    assert {rule["source"] for rule in config["rewrites"]} == {
        "/api/(.*)",
        "/1/(.*)",
        "/",
        "/(.*)",
    }
    assert config["crons"] == [
        {
            "path": "/api/cron/pano-ingest-retention",
            "schedule": "0 3 * * *",
        }
    ]
    asset_headers = next(
        rule["headers"]
        for rule in config["headers"]
        if rule["source"] == r"/(styles|app)\.v1\.(css|js)"
    )
    assert asset_headers == [
        {
            "key": "Cache-Control",
            "value": "public, max-age=31536000, immutable",
        }
    ]
    module_headers = {
        rule["source"]: rule["headers"]
        for rule in config["headers"]
        if rule["source"] in {"/js/:path*", "/css/:path*"}
    }
    assert module_headers == {
        "/js/:path*": asset_headers,
        "/css/:path*": asset_headers,
    }


def test_health_includes_server_timing() -> None:
    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert "total;dur=" in response.headers["server-timing"]


def test_gzip_compresses_large_responses() -> None:
    with TestClient(app) as client:
        response = client.get("/", headers={"Accept-Encoding": "gzip"})

    assert response.status_code == 200
    assert response.headers["content-encoding"] == "gzip"


def test_health_is_public_and_database_errors_are_generic(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://private.example/secret")
    monkeypatch.setenv("APP_API_KEY", "test-key")

    class FailingPool:
        def connection(self):
            raise psycopg.OperationalError("private connection details")

    monkeypatch.setattr("app._get_database_pool", lambda: FailingPool())
    with TestClient(app) as client:
        response = client.get("/api/summary", headers={"X-API-Key": "test-key"})

    assert response.status_code == 503
    assert "private" not in response.text.casefold()


@pytest.mark.parametrize(
    ("view", "query", "expected_keys"),
    [
        ("summary", "?range=30d&by=week", {"summary", "timeline", "artists", "tracks", "albums", "recent"}),
        ("habits", "?range=30d", {"summary", "activity", "records", "recap", "calendar", "streaks", "sessions", "marathons"}),
        ("history", "?period=week&leader_period=month", {"summary", "recap", "yearHighlights", "overallSummary", "comparisons", "milestones", "marathons", "quality", "inactiveArtists", "lifecycle", "periodLeaders", "report"}),
    ],
)
def test_bootstrap_view_batches_reads_into_one_database_operation(
    monkeypatch, view, query, expected_keys
) -> None:
    import app as application

    monkeypatch.setenv("APP_API_KEY", "test-key")
    monkeypatch.setattr(application, "_timezone_name", lambda: "UTC")
    monkeypatch.setattr(application, "load_active_rules", lambda cursor: {})
    monkeypatch.setattr(application, "get_summary", lambda *args: {"total_plays": 1})
    monkeypatch.setattr(application, "get_yearly_recap", lambda *args: [{"year": 2025}])
    monkeypatch.setattr(application, "get_yearly_highlights", lambda *args: {})
    monkeypatch.setattr(application, "get_data_quality", lambda *args: {})
    monkeypatch.setattr(application, "get_comparisons", lambda *args: {})
    monkeypatch.setattr(application, "get_milestones", lambda *args: {})
    for name in (
        "get_timeline",
        "get_top",
        "get_recent",
        "get_activity",
        "get_records",
        "get_streaks",
        "get_sessions",
        "get_artist_marathons",
        "get_inactive_artists",
        "get_artist_lifecycle",
        "get_period_leader_wins",
        "get_period_reports",
    ):
        monkeypatch.setattr(application, name, lambda *args, **kwargs: [])

    calls = []

    def run_query(operation):
        calls.append(operation)
        return operation(object())

    monkeypatch.setattr(application, "_query_database", run_query)
    with TestClient(app) as client:
        response = client.get(
            f"/api/bootstrap/{view}{query}",
            headers={"X-API-Key": "test-key"},
        )

    assert response.status_code == 200
    assert expected_keys <= response.json().keys()
    assert len(calls) == 1


def test_yearly_highlights_endpoint_requires_a_full_year(monkeypatch) -> None:
    import app as application

    monkeypatch.setenv("APP_API_KEY", "test-key")
    monkeypatch.setattr(application, "_timezone_name", lambda: "UTC")
    monkeypatch.setattr(
        application,
        "_query_database",
        lambda operation: operation(object()),
    )
    requested_ranges = []

    def highlights(cursor, date_range):
        requested_ranges.append(date_range)
        return {"year": date_range.start.year}

    monkeypatch.setattr(application, "get_yearly_highlights", highlights)
    with TestClient(app) as client:
        incomplete = client.get(
            "/api/yearly-highlights?from=2025-02-01&to=2025-12-31",
            headers={"X-API-Key": "test-key"},
        )
        complete = client.get(
            "/api/yearly-highlights?from=2025-01-01&to=2025-12-31",
            headers={"X-API-Key": "test-key"},
        )

    assert incomplete.status_code == 422
    assert complete.status_code == 200
    assert complete.json() == {"year": 2025}
    assert len(requested_ranges) == 1
