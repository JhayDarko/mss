from __future__ import annotations

from datetime import date

from core.achievements import service
from core.achievements.api import (
    _family_progress,
    get_achievement_album,
    get_achievement_catalog,
)
from core.achievements.catalog import (
    ARTIST_LEVEL_NAMES,
    CATALOG_VERSION,
    FAMILIES,
    FAMILY_BY_CODE,
    LEVEL_POINTS,
    PENDING_FAMILIES,
)
from core.achievements.metrics import refresh_metrics
from core.achievements.scoring import (
    artist_level,
    collector_level,
    rarity_for_percentage,
)
from core.achievements.unlocks import (
    _daily_threshold_dates,
    _events_for_family,
    _ordinal_dates,
    _period_dates,
    _streak_dates,
    _threshold_dates,
)
from scripts.achievements_calibrate import _percentile, _propose_thresholds


def test_catalog_has_unique_codes_and_only_calibrated_families_are_active() -> None:
    codes = [family.code for family in FAMILIES]

    assert CATALOG_VERSION == 2
    assert len(codes) == len(set(codes))
    assert all(family.tiers for family in FAMILIES)
    assert all(not family.calibration_required for family in FAMILIES)
    assert all(not family.tiers for family in PENDING_FAMILIES)
    assert {family.code for family in PENDING_FAMILIES}.isdisjoint(codes)
    assert {
        "track_crown_month",
        "track_crown_year",
        "track_year_hit",
        "album_plays",
        "album_constancy",
    } <= set(codes)


def test_catalog_preserves_documented_thresholds_points_and_nonsequential_levels() -> None:
    devotion = FAMILY_BY_CODE["artist_devotion"]
    takeoff = FAMILY_BY_CODE["artist_takeoff"]
    year_crown = FAMILY_BY_CODE["artist_year_crown"]

    assert [tier.threshold for tier in devotion.tiers] == [
        25, 100, 250, 500, 1000, 2000
    ]
    assert [tier.points for tier in devotion.tiers] == [
        10, 25, 50, 100, 200, 400
    ]
    assert takeoff.inverse
    assert [tier.threshold for tier in takeoff.tiers] == [
        365, 180, 90, 60, 30
    ]
    assert [tier.level for tier in year_crown.tiers] == [3, 4, 5]
    assert LEVEL_POINTS == (10, 25, 50, 100, 200, 400)
    assert ARTIST_LEVEL_NAMES == (
        "Oyente", "Curioso", "Aficionado", "Fan",
        "Superfán", "Devoto", "Leyenda",
    )
    assert [
        tier.threshold for tier in FAMILY_BY_CODE["track_crown_month"].tiers
    ] == [1, 3, 6, 12]
    assert [
        tier.threshold for tier in FAMILY_BY_CODE["track_crown_year"].tiers
    ] == [1, 2, 3]
    assert [
        tier.level for tier in FAMILY_BY_CODE["track_crown_year"].tiers
    ] == [3, 4, 5]
    assert [
        tier.threshold for tier in FAMILY_BY_CODE["track_year_hit"].tiers
    ] == [1, 2, 3, 4]
    assert [
        tier.threshold for tier in FAMILY_BY_CODE["album_plays"].tiers
    ] == [5, 22, 67, 181, 287, 407]
    assert [
        tier.threshold for tier in FAMILY_BY_CODE["album_constancy"].tiers
    ] == [4, 19, 48, 87, 117, 176]


def test_artist_collector_levels_and_rarity_boundaries() -> None:
    assert [artist_level(points) for points in (0, 50, 250, 600, 1200, 2400, 4500)] == list(
        range(1, 8)
    )
    assert [collector_level(points) for points in (0, 100, 400, 900, 1600, 2400)] == list(
        range(1, 7)
    )
    assert [rarity_for_percentage(pct) for pct in (30, 10, 3, 1, 0.99)] == [
        "Común", "Poco común", "Raro", "Épico", "Legendario"
    ]


def test_family_progress_handles_inverse_thresholds_and_locked_families() -> None:
    progress = _family_progress(FAMILY_BY_CODE["artist_takeoff"], 100)
    pending = _family_progress(PENDING_FAMILIES[0], 4)

    assert progress["tier"] == 2
    assert progress["next"] == {
        "tier": 3,
        "name": "Oro",
        "threshold": 90,
        "remaining": 10,
        "progress_pct": 89,
    }
    assert pending["next"] is None


def test_catalog_marks_calibration_families_without_activating_them() -> None:
    class Cursor:
        def execute(self, query: str) -> None:
            self.query = query

        def fetchall(self) -> list[dict[str, object]]:
            return []

    catalog = get_achievement_catalog(Cursor())
    pending = {
        family["code"]: family
        for family in catalog["families"]
        if family["calibration_required"]
    }

    assert "artist_comeback" in pending
    assert pending["artist_comeback"]["tiers"] == []
    assert "artist_comeback" not in FAMILY_BY_CODE


def test_calibration_report_uses_read_only_distribution_thresholds() -> None:
    assert _percentile([0, 10], 0.25) == 2.5
    assert _propose_thresholds(list(range(1, 101))) == [51, 76, 89, 95, 98, 100]
    assert _propose_thresholds([]) == [None] * 6


def test_metric_refresh_binds_every_placeholder_without_mutating_source_tables() -> None:
    class Cursor:
        def __init__(self) -> None:
            self.statements: list[tuple[str, tuple[object, ...]]] = []

        def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
            self.statements.append((query, params))

        def fetchall(self) -> list[dict[str, object]]:
            return []

    cursor = Cursor()
    scope = refresh_metrics(cursor, today=date(2026, 12, 27))

    assert scope.full
    assert len(cursor.statements) == 8
    for query, params in cursor.statements:
        assert query.count("%s") == len(params)
        assert "public.plays" not in query
    track_metric_query = " ".join(cursor.statements[1][0].lower().split())
    assert (
        "join public.track_group on track_group.id = totals.group_id"
        in track_metric_query
    )
    assert "month_wins" in track_metric_query
    assert "year_top10" in track_metric_query
    album_metric_query = " ".join(cursor.statements[2][0].lower().split())
    assert "insert into public.album_metric" in album_metric_query


def test_album_achievement_profile_returns_progress_and_unlocks() -> None:
    class Cursor:
        def __init__(self) -> None:
            self.one_rows = [
                {"album_id": 7, "album_name": "Álbum"},
                {"album_id": 7, "plays": 5, "active_days": 4},
            ]
            self.many_rows = [
                [
                    {
                        "code": "album_plays",
                        "tier": 1,
                        "unlocked_on": date(2024, 1, 2),
                        "value": 5,
                        "evidence": {},
                    }
                ],
                [],
            ]

        def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
            pass

        def fetchone(self) -> dict[str, object]:
            return self.one_rows.pop(0)

        def fetchall(self) -> list[dict[str, object]]:
            return self.many_rows.pop(0)

    profile = get_achievement_album(Cursor(), name="Álbum")

    assert profile["album"] == {"id": 7, "name": "Álbum"}
    assert [family["code"] for family in profile["families"]] == [
        "album_plays",
        "album_constancy",
    ]
    assert profile["families"][0]["tier"] == 1
    assert profile["families"][0]["unlocked"][0]["tier"] == 1
    assert profile["families"][1]["tier"] == 1


def test_first_achievement_refresh_forces_a_full_backfill(monkeypatch) -> None:
    class Cursor:
        def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
            self.query = query

        def fetchone(self) -> None:
            return None

    refresh_args: dict[str, object] = {}
    monkeypatch.setattr(
        service,
        "refresh_metrics",
        lambda cursor, *, today, from_day: (
            refresh_args.update({"from_day": from_day}) or object()
        ),
    )
    monkeypatch.setattr(service, "build_desired_unlocks", lambda *args, **kwargs: [])
    monkeypatch.setattr(service, "_sync_unlock_diff", lambda *args, **kwargs: None)
    monkeypatch.setattr(service, "refresh_scoring", lambda cursor: None)

    service.refresh_achievements(Cursor(), from_day=date(2026, 12, 1))

    assert refresh_args["from_day"] is None


def test_unlock_event_dates_use_the_actual_crossing_and_nth_event() -> None:
    series = [
        (date(2024, 1, 1), 2),
        (date(2024, 1, 3), 3),
        (date(2024, 1, 4), 7),
    ]

    assert _threshold_dates(series, {5, 10}) == {
        5: (date(2024, 1, 3), {}),
        10: (date(2024, 1, 4), {}),
    }
    assert _daily_threshold_dates(series, {5, 10}) == {
        5: (date(2024, 1, 4), {}),
    }
    assert _ordinal_dates(
        [date(2024, 1, 1), date(2024, 1, 9)],
        {1, 2, 3},
    ) == {
        1: (date(2024, 1, 1), {}),
        2: (date(2024, 1, 9), {}),
    }


def test_active_day_unlocks_store_calendar_dates_not_daily_rows() -> None:
    days = [(date(2024, 1, day), 1) for day in range(1, 16)]

    assert _events_for_family(
        FAMILY_BY_CODE["artist_constancy"],
        {},
        days,
        extra={},
    ) == {15: (date(2024, 1, 15), {})}


def test_streak_and_active_month_unlocks_preserve_calendar_dates() -> None:
    assert _streak_dates(
        [date(2024, 2, 27), date(2024, 2, 28), date(2024, 2, 29),
         date(2024, 3, 2)],
        {3, 4},
    ) == {
        3: (
            date(2024, 2, 29),
            {"streak_start": "2024-02-27", "streak_end": "2024-02-29"},
        )
    }
    assert _period_dates(
        [date(2024, 1, 4), date(2024, 1, 20), date(2024, 3, 1)],
        {1, 2, 3},
        period="month",
    ) == {
        1: (date(2024, 1, 4), {}),
        2: (date(2024, 3, 1), {}),
    }
