"""Achievement points, levels, rarity, and family records."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from core.achievements.catalog import (
    ARTIST_LEVELS,
    COLLECTOR_LEVELS,
    FAMILIES,
    MEDAL_TIER_POINTS,
)


def level_for_points(points: int, levels: tuple[Any, ...]) -> int:
    return max(level.level for level in levels if points >= level.points)


def score_unlocks(
    unlocks: list[dict[str, Any]],
) -> list[tuple[str, int, int, int, int]]:
    entities: dict[tuple[str, int], dict[str, int]] = defaultdict(
        lambda: {"points": 0, "medals": 0, "level": 0}
    )
    for unlock in unlocks:
        entity_type = unlock["entity_type"]
        entity_id = int(unlock["entity_id"])
        tier = int(unlock["tier"])
        if not 1 <= tier <= len(MEDAL_TIER_POINTS):
            continue
        score = entities[(entity_type, entity_id)]
        score["points"] += sum(MEDAL_TIER_POINTS[:tier])
        score["medals"] += 1
        score["level"] = max(score["level"], tier)

    results = []
    for (entity_type, entity_id), score in entities.items():
        levels = (
            ARTIST_LEVELS
            if entity_type == "artist"
            else COLLECTOR_LEVELS
            if entity_type == "global"
            else ()
        )
        level = level_for_points(score["points"], levels) if levels else 0
        results.append(
            (
                entity_type,
                entity_id,
                score["points"],
                level,
                score["medals"],
            )
        )
    return sorted(results)


def rarity_for_holders(holders: int, population: int) -> tuple[float, str]:
    if population <= 0:
        return 0.0, "Legendario"
    percentage = holders * 100 / population
    if percentage >= 30:
        rarity = "Común"
    elif percentage >= 10:
        rarity = "Poco común"
    elif percentage >= 3:
        rarity = "Raro"
    elif percentage >= 1:
        rarity = "Épico"
    else:
        rarity = "Legendario"
    return percentage, rarity


def refresh_achievement_scores(cursor: Any) -> None:
    cursor.execute(
        """
        select entity_type, entity_id, tier
        from public.achievement_unlock
        where catalog_version = (
            select catalog_version from public.achievement_state where id = 1
        )
        """
    )
    score_rows = score_unlocks(list(cursor.fetchall()))

    cursor.execute("delete from public.achievement_score")
    for row in score_rows:
        cursor.execute(
            """
            insert into public.achievement_score (
                entity_type, entity_id, points, level, medals
            )
            values (%s, %s, %s, %s, %s)
            """,
            row,
        )

    cursor.execute(
        """
        select entity_type, entity_id, code, tier, value
        from public.achievement_unlock
        where catalog_version = (
            select catalog_version from public.achievement_state where id = 1
        )
        """
    )
    unlocks = list(cursor.fetchall())
    cursor.execute(
        """
        select
            (select count(*)::int from public.artist_metric) as artists,
            (select count(*)::int from public.track_metric) as tracks
        """
    )
    population_row = cursor.fetchone()
    populations = {
        "artist": int(population_row["artists"]),
        "track": int(population_row["tracks"]),
    }
    family_unlocks: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in unlocks:
        family_unlocks[row["code"]].append(row)

    cursor.execute("delete from public.achievement_stat")
    for family in FAMILIES:
        if family.entity == "global":
            continue
        population = populations[family.entity]
        for tier in family.tiers:
            achieved = [
                row
                for row in family_unlocks[family.code]
                if int(row["tier"]) == tier.level
            ]
            holders = len(achieved)
            percentage, rarity = rarity_for_holders(holders, population)
            record = max(
                achieved,
                key=lambda row: (
                    row["value"],
                    -int(row["entity_id"]),
                ),
                default=None,
            )
            cursor.execute(
                """
                insert into public.achievement_stat (
                    code, tier, holders, population, pct, rarity,
                    record_entity_id, record_value
                )
                values (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    family.code,
                    tier.level,
                    holders,
                    population,
                    percentage,
                    rarity,
                    record["entity_id"] if record else None,
                    record["value"] if record else None,
                ),
            )
