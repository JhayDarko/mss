"""Compute achievement points, levels, rarity, and family records."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from core.achievements.catalog import (
    ARTIST_LEVEL_CUTS,
    ARTIST_LEVEL_NAMES,
    COLLECTOR_LEVELS,
    FAMILIES,
    LEVEL_POINTS,
)


def rarity_for_percentage(pct: float) -> str:
    if pct >= 30:
        return "Común"
    if pct >= 10:
        return "Poco común"
    if pct >= 3:
        return "Raro"
    if pct >= 1:
        return "Épico"
    return "Legendario"


def _level_for_points(points: int, thresholds: tuple[int, ...]) -> int:
    return max(
        level
        for level, threshold in enumerate(thresholds, start=1)
        if points >= threshold
    )


def artist_level(points: int) -> int:
    return _level_for_points(points, ARTIST_LEVEL_CUTS)


def collector_level(points: int) -> int:
    return _level_for_points(
        points,
        tuple(threshold for threshold, _ in COLLECTOR_LEVELS),
    )


def _family_stats(cursor: Any) -> list[tuple[Any, ...]]:
    queries: list[str] = []
    for family in FAMILIES:
        if family.entity == "global":
            continue
        table, entity_column = {
            "artist": ("artist_metric", "artist_id"),
            "track": ("track_metric", "group_id"),
            "album": ("album_metric", "album_id"),
        }[family.entity]
        for tier in family.tiers:
            ordering = "asc" if family.inverse else "desc"
            queries.append(
                f"""
                select '{family.code}'::text as code,
                       {tier.level}::smallint as tier,
                       count(distinct unlock.entity_id)::integer as holders,
                       count(metric.{entity_column})::integer as population,
                       (array_agg(metric.{entity_column}
                           order by metric.{family.metric} {ordering},
                                    metric.{entity_column}))[1] as record_entity_id,
                       (array_agg(metric.{family.metric}
                           order by metric.{family.metric} {ordering},
                                    metric.{entity_column}))[1] as record_value
                from public.{table} metric
                left join public.achievement_unlock unlock
                  on unlock.entity_type = '{family.entity}'
                 and unlock.entity_id = metric.{entity_column}
                 and unlock.code = '{family.code}'
                 and unlock.tier = {tier.level}
                where metric.{family.metric} is not null
                """
            )
    if not queries:
        return []
    cursor.execute(" union all ".join(queries))
    stats = []
    for row in cursor.fetchall():
        population = int(row["population"])
        if population == 0:
            continue
        holder_count = int(row["holders"])
        pct = float(
            (Decimal(holder_count) * Decimal(100) / Decimal(population)).quantize(
                Decimal("0.001"),
                rounding=ROUND_HALF_UP,
            )
        )
        stats.append(
            (
                row["code"],
                int(row["tier"]),
                holder_count,
                population,
                pct,
                rarity_for_percentage(pct),
                row["record_entity_id"],
                row["record_value"],
            )
        )
    return stats


def refresh_scoring(cursor: Any) -> None:
    cursor.execute(
        """
        insert into public.achievement_score (
            entity_type, entity_id, points, level, medals
        )
        select entity_type, entity_id, points,
               case
                   when entity_type = 'artist' then
                       case
                           when points >= 4500 then 7
                           when points >= 2400 then 6
                           when points >= 1200 then 5
                           when points >= 600 then 4
                           when points >= 250 then 3
                           when points >= 50 then 2
                           else 1
                       end
                   when entity_type = 'global' then
                       case
                           when points >= 2400 then 6
                           when points >= 1600 then 5
                           when points >= 900 then 4
                           when points >= 400 then 3
                           when points >= 100 then 2
                           else 1
                       end
                   else highest_tier
               end::smallint as level,
               medals
        from (
            select entity_type, entity_id,
                   sum(case tier
                       when 1 then %s when 2 then %s when 3 then %s
                       when 4 then %s when 5 then %s when 6 then %s
                       else 0 end)::integer as points,
                   count(*)::integer as medals,
                   max(tier)::integer as highest_tier
            from public.achievement_unlock
            group by entity_type, entity_id
        ) scores
        on conflict (entity_type, entity_id) do update set
            points = excluded.points,
            level = excluded.level,
            medals = excluded.medals
        """,
        LEVEL_POINTS,
    )
    cursor.execute(
        """
        delete from public.achievement_score
        where not exists (
            select 1
            from public.achievement_unlock
            where achievement_unlock.entity_type = achievement_score.entity_type
              and achievement_unlock.entity_id = achievement_score.entity_id
        )
        """
    )
    cursor.execute(
        """
        insert into public.achievement_score (
            entity_type, entity_id, points, level, medals
        )
        values ('global', 0, 0, 1, 0)
        on conflict (entity_type, entity_id) do nothing
        """
    )

    stats = _family_stats(cursor)
    cursor.execute("delete from public.achievement_stat")
    if stats:
        cursor.executemany(
            """
            insert into public.achievement_stat (
                code, tier, holders, population, pct, rarity,
                record_entity_id, record_value
            )
            values (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            stats,
        )


__all__ = [
    "ARTIST_LEVEL_NAMES",
    "COLLECTOR_LEVELS",
    "artist_level",
    "collector_level",
    "rarity_for_percentage",
    "refresh_scoring",
]
