from __future__ import annotations

from core.achievements.catalog import (
    ARTIST_FAMILIES,
    ARTIST_LEVELS,
    CATALOG_VERSION,
    COLLECTOR_LEVELS,
    FAMILIES,
    FAMILIES_BY_CODE,
    GLOBAL_FAMILIES,
    MEDAL_TIER_NAMES,
    MEDAL_TIER_POINTS,
    PENDING_CALIBRATION,
    TRACK_FAMILIES,
    validate_catalog,
)
from scripts.achievements_calibrate import (
    _full_years_between,
    _quantile,
    collect_metrics,
    rarity_label,
    summarize_family,
)


def test_catalog_has_unique_codes_and_monotonic_tiers() -> None:
    validate_catalog()

    assert CATALOG_VERSION == 1
    assert len(FAMILIES) == 27
    assert len(FAMILIES_BY_CODE) == len(FAMILIES)
    assert len(ARTIST_FAMILIES) == 14
    assert len(TRACK_FAMILIES) == 5
    assert len(GLOBAL_FAMILIES) == 8
    assert MEDAL_TIER_NAMES == (
        "Bronce",
        "Plata",
        "Oro",
        "Platino",
        "Diamante",
        "Leyenda",
    )
    assert MEDAL_TIER_POINTS == (10, 25, 50, 100, 200, 400)


def test_catalog_preserves_sparse_year_crown_levels_and_reverse_thresholds() -> None:
    year_crown = FAMILIES_BY_CODE["artist_year_crown"]
    takeoff = FAMILIES_BY_CODE["artist_takeoff"]

    assert [(tier.level, tier.threshold) for tier in year_crown.tiers] == [
        (3, 1),
        (4, 2),
        (5, 3),
    ]
    assert takeoff.direction == "down"
    assert [tier.threshold for tier in takeoff.tiers] == [365, 180, 90, 60, 30]
    assert [level.name for level in ARTIST_LEVELS] == [
        "Oyente",
        "Curioso",
        "Aficionado",
        "Fan",
        "Superfán",
        "Devoto",
        "Leyenda",
    ]
    assert [level.points for level in COLLECTOR_LEVELS] == [
        0,
        100,
        400,
        900,
        1_600,
        2_400,
    ]


def test_pending_calibration_is_explicit_and_does_not_invent_thresholds() -> None:
    codes = {entry.code for entry in PENDING_CALIBRATION}

    assert {
        "artist_comeback",
        "track_crown_month",
        "track_crown_year",
        "track_year_hit",
        "tag_early_bird",
        "tag_afternoon",
        "tag_night_owl",
        "tag_weekend",
        "secret_first_listen",
        "secret_year_opener",
        "secret_year_closer",
        "secret_day_soundtrack",
    } <= codes


def test_calibration_reports_holders_rarity_and_downward_thresholds() -> None:
    family = FAMILIES_BY_CODE["artist_takeoff"]

    report = summarize_family(family, [10, 30, 90, 180, 365, 500])

    assert [row["holders"] for row in report] == [5, 4, 3, 2, 2]
    assert [row["rarity"] for row in report] == [
        "Común",
        "Común",
        "Común",
        "Común",
        "Común",
    ]
    assert rarity_label(30) == "Común"
    assert rarity_label(10) == "Poco común"
    assert rarity_label(3) == "Raro"
    assert rarity_label(1) == "Épico"
    assert rarity_label(0.99) == "Legendario"


def test_full_years_between_counts_only_completed_calendar_years() -> None:
    from datetime import date

    assert _full_years_between(date(2023, 4, 15), date(2025, 4, 14)) == 1
    assert _full_years_between(date(2023, 4, 15), date(2025, 4, 15)) == 2
    assert _quantile([1, 2, 3, 4, 5], 0.95) == 5


def test_calibrator_uses_rollups_and_applies_discovery_guard() -> None:
    from datetime import date

    from scripts.achievements_calibrate import (
        ARTIST_METRICS_SQL,
        COMEBACK_METRICS_SQL,
        DAY_SOUNDTRACK_SQL,
        GLOBAL_METRICS_SQL,
        TRACK_METRICS_SQL,
        WEEKEND_RATIO_SQL,
    )

    class Cursor:
        def __init__(self) -> None:
            self.statements: list[str] = []
            self.results = iter(
                [
                    [
                        {
                            "artist_id": 1,
                            "plays": 100,
                            "active_days": 20,
                            "active_months": 8,
                            "first_day": date(2023, 1, 1),
                            "last_day": date(2025, 4, 15),
                            "days_to_100": 30,
                            "longest_streak": 5,
                            "peak_day_plays": 8,
                            "tracks": 10,
                            "hit_tracks": 2,
                            "collaborators": 3,
                            "week_wins": 1,
                            "month_wins": 1,
                            "year_top10": 1,
                            "year_wins": 1,
                        },
                        {
                            "artist_id": 2,
                            "plays": 250,
                            "active_days": 60,
                            "active_months": 24,
                            "first_day": date(2023, 2, 1),
                            "last_day": date(2025, 4, 15),
                            "days_to_100": 15,
                            "longest_streak": 14,
                            "peak_day_plays": 20,
                            "tracks": 20,
                            "hit_tracks": 5,
                            "collaborators": 10,
                            "week_wins": 3,
                            "month_wins": 2,
                            "year_top10": 2,
                            "year_wins": 2,
                        },
                    ],
                    [
                        {
                            "plays": 50,
                            "active_days": 20,
                            "active_months": 12,
                            "peak_day_plays": 5,
                            "longest_streak": 3,
                            "month_wins": 1,
                            "year_wins": 1,
                            "year_top10": 2,
                        }
                    ],
                    [{"comebacks": 2}],
                    [{"relative_share": 1.5}],
                    [{"days": 4}],
                ]
            )
            self.global_metrics = {
                "plays": 108_932,
                "artists": 2_753,
                "tracks": 9_728,
                "active_days": 1_321,
                "longest_streak": 747,
                "peak_day_plays": 276,
                "years": 4,
                "devotees": 354,
            }

        def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
            self.statements.append(query)

        def fetchall(self):
            return next(self.results)

        def fetchone(self):
            return self.global_metrics

    cursor = Cursor()
    metrics = collect_metrics(cursor, date(2025, 4, 15))

    assert metrics["artist_takeoff"] == [15]
    assert metrics["artist_loyalty"] == [2]
    assert metrics["artist_devotion"] == [100, 250]
    assert metrics["track_crown_month"] == [1]
    assert metrics["track_year_hit"] == [2]
    assert metrics["artist_comeback"] == [2]
    assert metrics["tag_weekend"] == [1.5]
    assert metrics["secret_day_soundtrack"] == [4]
    assert metrics["global_plays"] == [108_932]
    assert len(cursor.statements) == 6
    assert "public.plays" not in " ".join(cursor.statements)
    assert all(
        statement in " ".join(cursor.statements)
        for statement in (
            ARTIST_METRICS_SQL,
            TRACK_METRICS_SQL,
            COMEBACK_METRICS_SQL,
            WEEKEND_RATIO_SQL,
            DAY_SOUNDTRACK_SQL,
            GLOBAL_METRICS_SQL,
        )
    )
