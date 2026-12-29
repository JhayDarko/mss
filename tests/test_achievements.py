from __future__ import annotations

from core.achievements.api import (
    AmbiguousTrackMatch,
    get_achievement_catalog,
    get_achievement_leaders,
    get_achievement_overview,
    get_artist_achievement_profile,
    get_recent_achievement_unlocks,
    get_track_achievement_profile,
)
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
from core.achievements.metrics import (
    ARTIST_METRICS_SQL,
    TRACK_METRICS_SQL,
    refresh_achievement_metrics,
)
from core.achievements.scoring import (
    level_for_points,
    rarity_for_holders,
    score_unlocks,
)
from core.achievements.service import refresh_achievements
from core.achievements.unlocks import calculate_unlocks, refresh_achievement_unlocks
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

        def execute(self, query: str, _params: tuple[object, ...] = ()) -> None:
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


def test_score_unlocks_accumulate_tier_points_and_assign_entity_levels() -> None:
    result = score_unlocks(
        [
            {"entity_type": "artist", "entity_id": 5, "tier": 1},
            {"entity_type": "artist", "entity_id": 5, "tier": 2},
            {"entity_type": "artist", "entity_id": 5, "tier": 3},
            {"entity_type": "track", "entity_id": 8, "tier": 3},
            {"entity_type": "global", "entity_id": 0, "tier": 5},
        ]
    )

    assert result == [
        ("artist", 5, 130, 2, 3),
        ("global", 0, 385, 2, 1),
        ("track", 8, 85, 0, 1),
    ]
    assert level_for_points(2_400, COLLECTOR_LEVELS) == 6


def test_rarity_threshold_edges_match_catalog_definition() -> None:
    assert rarity_for_holders(30, 100) == (30.0, "Común")
    assert rarity_for_holders(10, 100) == (10.0, "Poco común")
    assert rarity_for_holders(3, 100) == (3.0, "Raro")
    assert rarity_for_holders(1, 100) == (1.0, "Épico")
    assert rarity_for_holders(0, 100) == (0.0, "Legendario")
    assert rarity_for_holders(1, 0) == (0.0, "Legendario")


def test_metric_refresh_uses_rollups_and_only_updates_affected_entities() -> None:
    from datetime import date

    cursor = type(
        "Cursor",
        (),
        {
            "statements": [],
            "execute": lambda self, query, params=(): self.statements.append(
                (query, params)
            ),
        },
    )()

    refresh_achievement_metrics(cursor, date(2025, 1, 1), date(2024, 12, 1))

    assert cursor.statements == [
        (
            ARTIST_METRICS_SQL,
            (
                date(2025, 1, 1),
                date(2025, 1, 1),
                date(2025, 1, 1),
                date(2024, 12, 1),
                date(2024, 12, 1),
            ),
        ),
        (
            TRACK_METRICS_SQL,
            (date(2025, 1, 1), date(2025, 1, 1), date(2024, 12, 1), date(2024, 12, 1)),
        ),
    ]
    assert "public.plays" not in ARTIST_METRICS_SQL
    assert "public.plays" not in TRACK_METRICS_SQL


class UnlockCursor:
    def __init__(self, rows: list[list[dict[str, object]]]) -> None:
        self.rows = iter(rows)
        self.statements: list[tuple[str, tuple[object, ...]]] = []

    def execute(self, query: str, _params: tuple[object, ...] = ()) -> None:
        self.statements.append((query, _params))

    def executemany(
        self,
        query: str,
        params_seq: list[tuple[object, ...]],
    ) -> None:
        self.statements.append((query, tuple(params_seq)))

    def fetchall(self) -> list[dict[str, object]]:
        return next(self.rows)

    def fetchone(self) -> dict[str, object]:
        from datetime import date

        return {"day": date(2023, 1, 1)}


def test_unlock_dates_use_daily_total_and_loyalty_requires_50_not_100_plays() -> None:
    from datetime import date

    cursor = UnlockCursor(
        [
            [
                {"artist_id": 1, "day": date(2023, 1, 1), "plays": 1_000},
                {"artist_id": 1, "day": date(2023, 1, 2), "plays": 1},
                {"artist_id": 2, "day": date(2023, 2, 10), "plays": 25},
                {"artist_id": 2, "day": date(2023, 2, 11), "plays": 25},
                {"artist_id": 2, "day": date(2024, 2, 10), "plays": 1},
            ],
            [
                {"group_id": 10, "day": date(2023, 1, 1), "plays": 3},
                {"group_id": 10, "day": date(2023, 1, 2), "plays": 1},
                {"group_id": 10, "day": date(2023, 1, 3), "plays": 1},
                {"group_id": 10, "day": date(2023, 1, 5), "plays": 20},
            ],
            [],
            [],
            [],
            [],
            [],
            [
                {"day": date(2023, 1, 1), "plays": 600},
                {"day": date(2023, 1, 2), "plays": 400},
                {"day": date(2023, 2, 10), "plays": 25},
                {"day": date(2023, 2, 11), "plays": 25},
                {"day": date(2024, 2, 10), "plays": 1},
            ],
            [
                {"first_day": date(2023, 1, 1)},
                {"first_day": date(2023, 2, 10)},
            ],
            [{"first_day": date(2023, 1, 1)}],
            [{"day": date(2023, 1, 1)}],
        ]
    )

    unlocks = calculate_unlocks(cursor, date(2024, 2, 12))
    by_key = {
        (
            unlock["entity_type"],
            unlock["entity_id"],
            unlock["code"],
            unlock["tier"],
        ): unlock["unlocked_on"]
        for unlock in unlocks
    }

    assert by_key[("global", 0, "global_plays", 1)] == date(2023, 1, 2)
    assert by_key[("artist", 2, "artist_loyalty", 1)] == date(2024, 2, 10)
    assert ("artist", 1, "artist_takeoff", 1) not in by_key
    assert ("artist", 1, "artist_loyalty", 1) not in by_key
    assert by_key[("track", 10, "track_loop", 1)] == date(2023, 1, 1)
    assert by_key[("track", 10, "track_streak", 1)] == date(2023, 1, 3)
    assert by_key[("track", 10, "track_certification", 1)] == date(2023, 1, 5)


def test_unlock_refresh_preserves_detection_and_seen_timestamps_on_conflict(
    monkeypatch,
) -> None:
    from datetime import date

    from core.achievements import unlocks as unlock_module

    monkeypatch.setattr(
        unlock_module,
        "calculate_unlocks",
        lambda _cursor, _today, **_kwargs: [
            {
                "entity_type": "artist",
                "entity_id": 5,
                "code": "artist_devotion",
                "tier": 1,
                "value": 25,
                "unlocked_on": date(2025, 1, 1),
                "evidence": {},
                "catalog_version": CATALOG_VERSION,
            }
        ],
    )
    cursor = UnlockCursor([])

    refresh_achievement_unlocks(cursor, date(2025, 1, 1))

    upsert_sql = next(
        query
        for query, _ in cursor.statements
        if "on conflict (entity_type, entity_id, code, tier) do update" in query
    )
    update_clause = upsert_sql.split("do update", maxsplit=1)[1]
    assert "seen_at" not in update_clause
    assert "detected_at" not in update_clause
    candidate_row = cursor.statements[1][1][0]
    assert getattr(candidate_row[6], "obj", None) == {}


def test_incremental_unlock_refresh_limits_recalculation_to_changed_entities(
    monkeypatch,
) -> None:
    from datetime import date

    from core.achievements import unlocks as unlock_module

    requested: dict[str, object] = {}

    def calculate(_cursor, _today, *, artist_ids, track_ids):
        requested["artist_ids"] = artist_ids
        requested["track_ids"] = track_ids
        return []

    monkeypatch.setattr(unlock_module, "calculate_unlocks", calculate)
    cursor = UnlockCursor(
        [
            [{"artist_id": 2}, {"artist_id": 3}],
            [{"group_id": 10}, {"group_id": 11}],
        ]
    )

    refresh_achievement_unlocks(
        cursor,
        date(2025, 1, 1),
        from_day=date(2024, 12, 31),
    )

    assert requested == {"artist_ids": [2, 3], "track_ids": [10, 11]}
    delete_sql, delete_params = cursor.statements[-1]
    assert "existing.entity_id = any(%s::bigint[])" in delete_sql
    assert delete_params == (False, [2, 3], [10, 11])


def test_achievement_service_marks_first_refresh_as_initial_fill(monkeypatch) -> None:
    from datetime import date

    from core.achievements import service

    class StateCursor:
        def __init__(self) -> None:
            self.state = None
            self.statements: list[str] = []

        def execute(self, query: str, _params: tuple[object, ...] = ()) -> None:
            self.statements.append(query)

        def fetchone(self):
            return self.state

    calls: list[tuple[str, object]] = []
    monkeypatch.setattr(
        service,
        "refresh_achievement_metrics",
        lambda _cursor, _today, from_day: calls.append(("metrics", from_day)),
    )
    monkeypatch.setattr(
        service,
        "refresh_achievement_unlocks",
        lambda _cursor, _today, *, initial_fill, from_day: calls.append(
            ("unlocks", (initial_fill, from_day))
        ),
    )
    monkeypatch.setattr(
        service,
        "refresh_achievement_scores",
        lambda _cursor: calls.append(("scores", None)),
    )

    cursor = StateCursor()
    refresh_achievements(cursor, date(2025, 1, 1))

    assert calls == [
        ("metrics", None),
        ("unlocks", (True, None)),
        ("scores", None),
    ]
    assert len(cursor.statements) == 3


def test_achievement_service_keeps_incremental_refresh_for_current_catalog(
    monkeypatch,
) -> None:
    from datetime import date

    from core.achievements import service

    class StateCursor:
        def __init__(self) -> None:
            self.statements: list[str] = []

        def execute(self, query: str, _params: tuple[object, ...] = ()) -> None:
            self.statements.append(query)

        def fetchone(self):
            return {"catalog_version": CATALOG_VERSION}

    from_day = date(2024, 12, 31)
    calls: list[tuple[str, object]] = []
    monkeypatch.setattr(
        service,
        "refresh_achievement_metrics",
        lambda _cursor, _today, changed_since: calls.append(("metrics", changed_since)),
    )
    monkeypatch.setattr(
        service,
        "refresh_achievement_unlocks",
        lambda _cursor, _today, *, initial_fill, from_day: calls.append(
            ("unlocks", (initial_fill, from_day))
        ),
    )
    monkeypatch.setattr(
        service,
        "refresh_achievement_scores",
        lambda _cursor: calls.append(("scores", None)),
    )

    refresh_achievements(StateCursor(), date(2025, 1, 1), from_day=from_day)

    assert calls == [
        ("metrics", from_day),
        ("unlocks", (False, from_day)),
        ("scores", None),
    ]


def test_incremental_rollup_refresh_runs_achievements_after_rollups(
    monkeypatch,
) -> None:
    from datetime import date

    from core import rollups

    calls: list[tuple[str, object]] = []

    class Cursor:
        def execute(self, query: str, params: tuple[object, ...]) -> None:
            calls.append(("rollup", (query, params)))

    monkeypatch.setattr(
        rollups,
        "refresh_achievements",
        lambda _cursor, today, *, from_day=None: calls.append(
            ("achievements", (today, from_day))
        ),
    )
    from_day = date(2024, 12, 31)

    rollups.refresh_days(Cursor(), from_day, "UTC")

    assert calls[0] == (
        "rollup",
        ("select public.refresh_days(%s, %s)", (from_day, "UTC")),
    )
    today, refreshed_from = calls[1][1]
    assert isinstance(today, date)
    assert refreshed_from == from_day


def test_artist_achievement_api_returns_progress_and_unlock_history() -> None:
    from datetime import date

    artist = {
        "artist_id": 5,
        "name": "Artista",
        "plays": 950,
        "active_days": 200,
        "active_months": 30,
        "first_day": date(2023, 2, 10),
        "last_day": date(2024, 2, 9),
        "days_to_100": 20,
        "longest_streak": 14,
        "peak_day_plays": 20,
        "tracks": 40,
        "hit_tracks": 5,
        "collaborators": 15,
        "week_wins": 3,
        "month_wins": 2,
        "year_top10": 1,
        "year_wins": 1,
        "points": 2030,
        "level": 5,
        "medals": 31,
    }
    unlocked_devotion = [
        {
            "code": "artist_devotion",
            "tier": tier,
            "value": threshold,
            "unlocked_on": date(2023, 3, tier),
            "evidence": {},
        }
        for tier, threshold in enumerate((25, 100, 250, 500), start=1)
    ]

    class Cursor:
        def __init__(self) -> None:
            self.results = iter(
                [
                    artist,
                    unlocked_devotion,
                    [
                        {
                            "code": "artist_devotion",
                            "tier": 4,
                            "pct": 3.7,
                            "rarity": "Raro",
                            "record_entity_id": 8,
                            "record_value": 2_000,
                        }
                    ],
                    {"history_start": date(2023, 1, 1)},
                ]
            )
            self.statements: list[str] = []

        def execute(self, query: str, _params: tuple[object, ...] = ()) -> None:
            self.statements.append(query)

        def fetchone(self):
            return next(self.results)

        def fetchall(self):
            return next(self.results)

    cursor = Cursor()
    profile = get_artist_achievement_profile(
        cursor,
        artist_id=5,
        artist_name_key=None,
        today=date(2026, 12, 27),
    )

    assert profile is not None
    assert profile["artist"] == {"id": 5, "name": "Artista"}
    assert profile["level"]["name"] == "Superfán"
    assert profile["level"]["next"] == {
        "name": "Devoto",
        "at": 2_400,
        "remaining": 370,
    }
    assert profile["families_with_medals"] == 1
    devotion = next(
        family for family in profile["families"] if family["code"] == "artist_devotion"
    )
    assert devotion["tier"] == 4
    assert devotion["next"] == {
        "tier": 5,
        "name": "Diamante",
        "threshold": 1_000,
        "remaining": 50,
        "progress_pct": 90,
    }
    assert devotion["rarity"] == {"label": "Raro", "pct": 3.7}
    assert len(devotion["unlocked"]) == 4
    assert "public.plays" not in " ".join(cursor.statements)


def test_achievement_catalog_includes_fixed_definitions_and_pending_entries() -> None:
    class Cursor:
        def execute(self, query: str, params: tuple[object, ...]) -> None:
            self.params = params

        def fetchall(self):
            return [
                {
                    "code": "artist_devotion",
                    "tier": 1,
                    "holders": 811,
                    "population": 3454,
                    "pct": 23.48,
                    "rarity": "Poco común",
                    "record_entity_id": 5,
                    "record_value": 5000,
                }
            ]

    catalog = get_achievement_catalog(Cursor(), "artist")
    devotion = next(
        family for family in catalog["families"] if family["code"] == "artist_devotion"
    )

    assert devotion["tiers"][0] == {
        "level": 1,
        "threshold": 25,
        "holders": 811,
        "population": 3454,
        "pct": 23.48,
        "rarity": "Poco común",
        "record": {"entity_id": 5, "value": 5000},
    }
    assert any(item["code"] == "artist_comeback" for item in catalog["pending"])


def test_track_achievement_api_returns_group_medals_and_rejects_ambiguous_titles() -> (
    None
):
    from datetime import date

    track = {"id": 8, "title": "Song", "artist_names": ["Artist"]}
    metrics = {
        "plays": 50,
        "active_days": 20,
        "active_months": 12,
        "longest_streak": 5,
        "peak_day_plays": 4,
        "first_day": date(2023, 1, 1),
        "last_day": date(2024, 1, 1),
        "points": 10,
        "medals": 1,
    }
    unlocked = [
        {
            "code": "track_certification",
            "tier": 3,
            "value": 50,
            "unlocked_on": date(2023, 2, 1),
            "evidence": {},
        }
    ]
    rarity = [
        {
            "code": "track_certification",
            "tier": 3,
            "pct": 3.0,
            "rarity": "Raro",
            "record_entity_id": 8,
            "record_value": 100,
        }
    ]

    class Cursor:
        def __init__(self, results: list[object]) -> None:
            self.results = iter(results)

        def execute(self, _query: str, _params: tuple[object, ...] = ()) -> None:
            pass

        def fetchall(self):
            return next(self.results)

        def fetchone(self):
            return next(self.results)

    result = get_track_achievement_profile(
        Cursor([[track], metrics, unlocked, rarity]),
        title="Song",
        artists=["Artist"],
    )
    assert result is not None
    assert result["track"] == {"id": 8, "title": "Song", "artists": ["Artist"]}
    certification = next(
        family
        for family in result["families"]
        if family["code"] == "track_certification"
    )
    assert certification["tier"] == 3
    assert certification["next"]["threshold"] == 75

    try:
        get_track_achievement_profile(
            Cursor([[track, {**track, "id": 9}], metrics, unlocked, rarity]),
            title="Song",
            artists=[],
        )
    except AmbiguousTrackMatch:
        pass
    else:
        raise AssertionError("Ambiguous titles must require an artist filter.")


def test_recent_achievement_api_returns_cursor_and_total() -> None:
    class Cursor:
        def execute(self, _query: str, params: tuple[object, ...]) -> None:
            self.params = params

        def fetchall(self):
            return [
                {"code": "artist_devotion", "total": 3},
                {"code": "artist_streak", "total": 3},
                {"code": "artist_hits", "total": 3},
            ]

    result = get_recent_achievement_unlocks(
        Cursor(),
        limit=2,
        offset=4,
        entity="artist",
    )
    assert [item["code"] for item in result["items"]] == [
        "artist_devotion",
        "artist_streak",
    ]
    assert result["total"] == 3
    assert result["next_cursor"] == "6"


def test_achievement_overview_summarizes_collection_and_next_trophies() -> None:
    from datetime import date

    class Cursor:
        def __init__(self) -> None:
            self.results = iter(
                [
                    {
                        "plays": 1_050,
                        "artists": 250,
                        "tracks": 900,
                        "active_days": 2,
                        "active_years": 3,
                        "peak_day": 100,
                        "devotees": 10,
                    },
                    [
                        {"day": date(2025, 1, 1)},
                        {"day": date(2025, 1, 2)},
                    ],
                    {"points": 100, "level": 2, "medals": 1},
                    [{"code": "global_plays", "tier": 1}],
                    {
                        "code": "artist_devotion",
                        "tier": 6,
                        "pct": 0.1,
                        "rarity": "Legendario",
                    },
                    [{"code": "artist_devotion", "total": 1}],
                ]
            )

        def execute(self, _query: str, _params: tuple[object, ...] = ()) -> None:
            pass

        def fetchone(self):
            return next(self.results)

        def fetchall(self):
            return next(self.results)

    overview = get_achievement_overview(Cursor(), date(2025, 1, 3))
    assert overview["level"]["name"] == "Melómano"
    assert overview["medals"] == 1
    assert overview["best_streak"] == 2
    assert len(overview["next"]) == 6
    assert {"code", "threshold", "remaining"} <= overview["next"][0].keys()
    assert overview["recent"] == [{"code": "artist_devotion"}]
    assert overview["rarest"]["rarity"] == "Legendario"


def test_achievement_leaders_choose_highest_tier_and_best_directional_value() -> None:
    from datetime import date

    class Cursor:
        def execute(self, _query: str, _params: tuple[object, ...]) -> None:
            pass

        def fetchall(self):
            return [
                {
                    "entity_type": "artist",
                    "entity_id": 5,
                    "code": "artist_takeoff",
                    "tier": 4,
                    "value": 50,
                    "unlocked_on": date(2024, 1, 1),
                    "entity_name": "Artist A",
                },
                {
                    "entity_type": "artist",
                    "entity_id": 6,
                    "code": "artist_takeoff",
                    "tier": 4,
                    "value": 45,
                    "unlocked_on": date(2024, 1, 2),
                    "entity_name": "Artist B",
                },
                {
                    "entity_type": "artist",
                    "entity_id": 7,
                    "code": "artist_takeoff",
                    "tier": 3,
                    "value": 10,
                    "unlocked_on": date(2024, 1, 3),
                    "entity_name": "Artist C",
                },
            ]

    leaders = get_achievement_leaders(Cursor(), code="artist_takeoff", limit=1)
    assert leaders == [
        {
            "code": "artist_takeoff",
            "name": "Despegue",
            "entity_type": "artist",
            "entity_id": 6,
            "entity_name": "Artist B",
            "tier": 4,
            "value": 45,
            "unlocked_on": "2024-01-02",
        }
    ]


def test_artist_achievement_endpoint_validates_lookup_and_uses_data_cache(
    monkeypatch,
) -> None:
    from fastapi.testclient import TestClient
    from starlette.requests import Request

    import app as application

    monkeypatch.setattr(
        application,
        "_query_database",
        lambda operation: operation(object()),
    )
    monkeypatch.setattr(
        application,
        "get_artist_achievement_profile",
        lambda _cursor, **_kwargs: {"artist": {"id": 5, "name": "Artista"}},
    )
    client = TestClient(application.app)

    response = client.get("/api/achievements/artist?name=Artista")
    assert response.status_code == 200
    assert response.json() == {"artist": {"id": 5, "name": "Artista"}}
    assert client.get("/api/achievements/artist").status_code == 422

    request = Request(
        {
            "type": "http",
            "method": "GET",
            "scheme": "http",
            "server": ("test", 80),
            "client": ("test", 80),
            "root_path": "",
            "path": "/api/achievements/artist",
            "raw_path": b"/api/achievements/artist",
            "query_string": b"artist_id=5",
            "headers": [],
        }
    )
    cache = application._cache_context(request)
    assert cache is not None
    assert cache["scope"] == "data"
    assert cache["cache_key"].startswith("achievements/artist:")
