"""Read-only achievement API projections."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from core.achievements.catalog import (
    ARTIST_FAMILIES,
    ARTIST_LEVELS,
    COLLECTOR_LEVELS,
    FAMILIES,
    FAMILIES_BY_CODE,
    GLOBAL_FAMILIES,
    MEDAL_TIER_NAMES,
    PENDING_CALIBRATION,
    TRACK_FAMILIES,
)
from core.normalize import name_key

_ARTIST_METRIC_FIELDS = {
    "artist_devotion": "plays",
    "artist_constancy": "active_days",
    "artist_streak": "longest_streak",
    "artist_presence": "active_months",
    "artist_binge": "peak_day_plays",
    "artist_repertoire": "tracks",
    "artist_hits": "hit_tracks",
    "artist_weekly_crown": "week_wins",
    "artist_monthly_crown": "month_wins",
    "artist_year_elite": "year_top10",
    "artist_year_crown": "year_wins",
    "artist_network": "collaborators",
}


def _completed_years(start: date, end: date) -> int:
    years = end.year - start.year
    anniversary_day = min(start.day, 28) if start.month == 2 else start.day
    anniversary = start.replace(
        year=start.year + years,
        day=anniversary_day,
    )
    return max(0, years - int(anniversary > end))


def _progress(
    value: int,
    threshold: int,
    previous_threshold: int | None,
    direction: str,
) -> int:
    if direction == "down":
        if previous_threshold is None or previous_threshold <= threshold:
            return 0
        progress = (previous_threshold - value) / (previous_threshold - threshold)
    else:
        start = previous_threshold or 0
        if threshold <= start:
            return 100 if value >= threshold else 0
        progress = (value - start) / (threshold - start)
    return max(0, min(100, round(progress * 100)))


def get_achievement_catalog(
    cursor: Any,
    entity: str | None = None,
) -> dict[str, Any]:
    families = [
        family for family in FAMILIES if entity is None or family.entity == entity
    ]
    cursor.execute(
        """
        select code, tier, holders, population, pct, rarity,
               record_entity_id, record_value
        from public.achievement_stat
        where code = any(%s)
        order by code, tier
        """,
        ([family.code for family in families],),
    )
    stats = {(row["code"], int(row["tier"])): row for row in cursor.fetchall()}
    return {
        "families": [
            {
                "code": family.code,
                "entity": family.entity,
                "name": family.name,
                "description": family.description,
                "unit": family.unit,
                "icon": family.icon,
                "direction": family.direction,
                "tiers": [
                    {
                        "level": tier.level,
                        "threshold": tier.threshold,
                        "holders": stats.get((family.code, tier.level), {}).get(
                            "holders", 0
                        ),
                        "population": stats.get((family.code, tier.level), {}).get(
                            "population", 0
                        ),
                        "pct": float(
                            stats.get((family.code, tier.level), {}).get("pct", 0)
                        ),
                        "rarity": stats.get((family.code, tier.level), {}).get(
                            "rarity"
                        ),
                        "record": (
                            {
                                "entity_id": stats[(family.code, tier.level)][
                                    "record_entity_id"
                                ],
                                "value": stats[(family.code, tier.level)][
                                    "record_value"
                                ],
                            }
                            if stats.get((family.code, tier.level), {}).get(
                                "record_entity_id"
                            )
                            is not None
                            else None
                        ),
                    }
                    for tier in family.tiers
                ],
            }
            for family in families
        ],
        "pending": [
            {
                "code": item.code,
                "entity": item.entity,
                "name": item.name,
                "metric": item.metric,
                "reason": item.reason,
            }
            for item in PENDING_CALIBRATION
            if entity is None or item.entity == entity
        ],
    }


def get_artist_achievement_profile(
    cursor: Any,
    *,
    artist_id: int | None,
    artist_name_key: str | None,
    today: date,
) -> dict[str, Any] | None:
    cursor.execute(
        """
        select metric.artist_id, metric.name, metric.plays, metric.active_days,
               metric.active_months, metric.first_day, metric.last_day,
               metric.days_to_100, metric.longest_streak,
               metric.peak_day_plays, metric.tracks, metric.hit_tracks,
               metric.collaborators, metric.week_wins, metric.month_wins,
               metric.year_top10, metric.year_wins,
               coalesce(score.points, 0) as points,
               coalesce(score.level, 1) as level,
               coalesce(score.medals, 0) as medals
        from public.artist_metric as metric
        join public.artists as artist on artist.id = metric.artist_id
        left join public.achievement_score as score
          on score.entity_type = 'artist'
         and score.entity_id = metric.artist_id
        where (%s::bigint is null or metric.artist_id = %s)
          and (%s::text is null or artist.name_key = %s)
        """,
        (artist_id, artist_id, artist_name_key, artist_name_key),
    )
    artist = cursor.fetchone()
    if artist is None:
        return None

    cursor.execute(
        """
        select code, tier, value, unlocked_on, evidence
        from public.achievement_unlock
        where entity_type = 'artist' and entity_id = %s
        order by code, tier
        """,
        (artist["artist_id"],),
    )
    unlock_rows = list(cursor.fetchall())
    unlocks_by_code: dict[str, list[dict[str, Any]]] = {}
    for row in unlock_rows:
        unlocks_by_code.setdefault(row["code"], []).append(row)

    cursor.execute(
        """
        select code, tier, pct, rarity, record_entity_id, record_value
        from public.achievement_stat
        where code = any(%s)
        """,
        ([family.code for family in ARTIST_FAMILIES],),
    )
    stats = {(row["code"], int(row["tier"])): row for row in cursor.fetchall()}

    cursor.execute("select min(first_day) as history_start from public.artist_metric")
    history_start = cursor.fetchone()["history_start"]

    metric_values = dict(artist)
    if history_start is not None and artist["first_day"] > history_start + timedelta(
        days=30
    ):
        metric_values["artist_loyalty"] = (
            _completed_years(artist["first_day"], artist["last_day"])
            if artist["plays"] >= 50
            and artist["last_day"] >= today - timedelta(days=180)
            else 0
        )
    else:
        metric_values["artist_loyalty"] = 0
    metric_values["artist_takeoff"] = artist["days_to_100"]

    families: list[dict[str, Any]] = []
    for family in ARTIST_FAMILIES:
        family_unlocks = unlocks_by_code.get(family.code, [])
        unlocked = [
            {
                "tier": int(row["tier"]),
                "on": row["unlocked_on"].isoformat(),
                "value": row["value"],
                "evidence": row["evidence"],
            }
            for row in family_unlocks
        ]
        current_tier = max(
            (item["tier"] for item in unlocked),
            default=0,
        )
        field = _ARTIST_METRIC_FIELDS.get(family.code)
        raw_value = metric_values.get(
            family.code,
            artist[field] if field else None,
        )
        value = int(raw_value) if raw_value is not None else None
        progress_value = value or 0
        next_tier = next(
            (tier for tier in family.tiers if tier.level > current_tier),
            None,
        )
        current_tier_definition = next(
            (tier for tier in family.tiers if tier.level == current_tier),
            None,
        )
        next_progress = None
        if next_tier is not None:
            previous_threshold = (
                current_tier_definition.threshold
                if current_tier_definition is not None
                else None
            )
            progress_pct = _progress(
                progress_value,
                next_tier.threshold,
                previous_threshold,
                family.direction,
            )
            remaining = (
                (
                    max(0, progress_value - next_tier.threshold)
                    if value is not None
                    else None
                )
                if family.direction == "down"
                else max(0, next_tier.threshold - progress_value)
            )
            next_progress = {
                "tier": next_tier.level,
                "name": MEDAL_TIER_NAMES[next_tier.level - 1],
                "threshold": next_tier.threshold,
                "remaining": remaining,
                "progress_pct": progress_pct,
            }

        rarity_stat = stats.get((family.code, current_tier))
        families.append(
            {
                "code": family.code,
                "name": family.name,
                "description": family.description,
                "unit": family.unit,
                "icon": family.icon,
                "direction": family.direction,
                "value": value,
                "tier": current_tier or None,
                "tier_name": (
                    MEDAL_TIER_NAMES[current_tier - 1] if current_tier else None
                ),
                "max_tier": max(tier.level for tier in family.tiers),
                "available_tiers": [tier.level for tier in family.tiers],
                "next": next_progress,
                "unlocked": unlocked,
                "rarity": (
                    {
                        "label": rarity_stat["rarity"],
                        "pct": float(rarity_stat["pct"]),
                    }
                    if rarity_stat is not None
                    else None
                ),
                "record": (
                    {
                        "entity_id": rarity_stat["record_entity_id"],
                        "value": rarity_stat["record_value"],
                    }
                    if rarity_stat is not None
                    and rarity_stat["record_entity_id"] is not None
                    else None
                ),
            }
        )

    level = int(artist["level"])
    level_definition = next(
        (item for item in ARTIST_LEVELS if item.level == level),
        ARTIST_LEVELS[0],
    )
    next_level = next(
        (item for item in ARTIST_LEVELS if item.level > level),
        None,
    )
    return {
        "artist": {"id": artist["artist_id"], "name": artist["name"]},
        "level": {
            "level": level_definition.level,
            "name": level_definition.name,
            "points": int(artist["points"]),
            "next": (
                {
                    "name": next_level.name,
                    "at": next_level.points,
                    "remaining": max(0, next_level.points - artist["points"]),
                }
                if next_level is not None
                else None
            ),
            "progress_pct": (
                _progress(
                    int(artist["points"]),
                    next_level.points,
                    level_definition.points,
                    "up",
                )
                if next_level is not None
                else 100
            ),
        },
        "medals": int(artist["medals"]),
        "families_with_medals": sum(bool(item["tier"]) for item in families),
        "tags": [],
        "families": families,
    }


class AmbiguousTrackMatch(ValueError):
    """Raised when a title matches multiple credited track groups."""


def get_track_achievement_profile(
    cursor: Any,
    *,
    title: str,
    artists: list[str],
) -> dict[str, Any] | None:
    artist_keys = sorted({name_key(artist) for artist in artists if name_key(artist)})
    requested_keys = artist_keys or None
    cursor.execute(
        """
        select id, title, artist_names
        from public.track_group
        where lower(title) = lower(%s)
          and (%s::text[] is null or artist_keys = %s)
        order by id
        limit 2
        """,
        (title.strip(), requested_keys, requested_keys),
    )
    matches = list(cursor.fetchall())
    if not matches:
        return None
    if len(matches) > 1:
        raise AmbiguousTrackMatch
    track = matches[0]

    cursor.execute(
        """
        select metric.plays, metric.active_days, metric.active_months,
               metric.longest_streak, metric.peak_day_plays,
               metric.first_day, metric.last_day,
               coalesce(score.points, 0) as points,
               coalesce(score.medals, 0) as medals
        from public.track_metric as metric
        left join public.achievement_score as score
          on score.entity_type = 'track' and score.entity_id = metric.group_id
        where metric.group_id = %s
        """,
        (track["id"],),
    )
    metrics = cursor.fetchone()
    if metrics is None:
        return None

    cursor.execute(
        """
        select code, tier, value, unlocked_on, evidence
        from public.achievement_unlock
        where entity_type = 'track' and entity_id = %s
        order by code, tier
        """,
        (track["id"],),
    )
    unlocks: dict[str, list[dict[str, Any]]] = {}
    for row in cursor.fetchall():
        unlocks.setdefault(row["code"], []).append(row)

    cursor.execute(
        """
        select code, tier, pct, rarity, record_entity_id, record_value
        from public.achievement_stat
        where code = any(%s)
        """,
        ([family.code for family in TRACK_FAMILIES],),
    )
    stats = {(row["code"], int(row["tier"])): row for row in cursor.fetchall()}

    families = []
    for family in TRACK_FAMILIES:
        family_unlocks = unlocks.get(family.code, [])
        current_tier = max((int(row["tier"]) for row in family_unlocks), default=0)
        field = {
            "track_certification": "plays",
            "track_streak": "longest_streak",
            "track_loop": "peak_day_plays",
            "track_longevity": "active_days",
            "track_evergreen": "active_months",
        }[family.code]
        value = int(metrics[field])
        current = next(
            (tier for tier in family.tiers if tier.level == current_tier),
            None,
        )
        next_tier = next(
            (tier for tier in family.tiers if tier.level > current_tier),
            None,
        )
        next_progress = None
        if next_tier is not None:
            next_progress = {
                "tier": next_tier.level,
                "name": MEDAL_TIER_NAMES[next_tier.level - 1],
                "threshold": next_tier.threshold,
                "remaining": max(0, next_tier.threshold - value),
                "progress_pct": _progress(
                    value,
                    next_tier.threshold,
                    current.threshold if current else None,
                    "up",
                ),
            }
        rarity = stats.get((family.code, current_tier))
        families.append(
            {
                "code": family.code,
                "name": family.name,
                "description": family.description,
                "unit": family.unit,
                "icon": family.icon,
                "direction": family.direction,
                "value": value,
                "tier": current_tier or None,
                "tier_name": MEDAL_TIER_NAMES[current_tier - 1]
                if current_tier
                else None,
                "max_tier": max(tier.level for tier in family.tiers),
                "available_tiers": [tier.level for tier in family.tiers],
                "next": next_progress,
                "unlocked": [
                    {
                        "tier": int(row["tier"]),
                        "on": row["unlocked_on"].isoformat(),
                        "value": row["value"],
                        "evidence": row["evidence"],
                    }
                    for row in family_unlocks
                ],
                "rarity": (
                    {"label": rarity["rarity"], "pct": float(rarity["pct"])}
                    if rarity is not None
                    else None
                ),
            }
        )
    return {
        "track": {
            "id": track["id"],
            "title": track["title"],
            "artists": track["artist_names"],
        },
        "points": int(metrics["points"]),
        "medals": int(metrics["medals"]),
        "families": families,
    }


def get_recent_achievement_unlocks(
    cursor: Any,
    *,
    limit: int,
    offset: int = 0,
    entity: str | None = None,
) -> dict[str, Any]:
    cursor.execute(
        """
        select unlock.entity_type, unlock.entity_id, unlock.code, unlock.tier,
               unlock.value, unlock.unlocked_on, unlock.detected_at,
               unlock.seen_at, unlock.evidence,
               coalesce(artist.name, track.title, 'Biblioteca') as entity_name,
               count(*) over() as total
        from public.achievement_unlock as unlock
        left join public.artists as artist
          on unlock.entity_type = 'artist' and artist.id = unlock.entity_id
        left join public.track_group as track
          on unlock.entity_type = 'track' and track.id = unlock.entity_id
        where (%s::text is null or unlock.entity_type = %s)
        order by unlock.detected_at desc, unlock.entity_type,
                 unlock.entity_id, unlock.code, unlock.tier
        limit %s offset %s
        """,
        (entity, entity, limit + 1, offset),
    )
    rows = list(cursor.fetchall())
    has_more = len(rows) > limit
    items = rows[:limit]
    total = int(items[0]["total"]) if items else 0
    for item in items:
        item.pop("total", None)
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "next_cursor": str(offset + limit) if has_more else None,
    }


def get_achievement_leaders(
    cursor: Any,
    *,
    code: str | None,
    limit: int,
) -> list[dict[str, Any]]:
    if code is not None and code not in FAMILIES_BY_CODE:
        return []
    cursor.execute(
        """
        select unlock.entity_type, unlock.entity_id, unlock.code, unlock.tier,
               unlock.value, unlock.unlocked_on,
               coalesce(artist.name, track.title, 'Biblioteca') as entity_name
        from public.achievement_unlock as unlock
        left join public.artists as artist
          on unlock.entity_type = 'artist' and artist.id = unlock.entity_id
        left join public.track_group as track
          on unlock.entity_type = 'track' and track.id = unlock.entity_id
        where (%s::text is null or unlock.code = %s)
        order by unlock.code, unlock.tier desc, unlock.value desc,
                 unlock.entity_id
        """,
        (code, code),
    )
    leaders: dict[str, dict[str, Any]] = {}
    for row in cursor.fetchall():
        family = FAMILIES_BY_CODE[row["code"]]
        current = leaders.get(row["code"])
        better_value = (
            row["value"] < current["value"]
            if current is not None and family.direction == "down"
            else row["value"] > current["value"]
            if current is not None
            else True
        )
        if (
            current is None
            or int(row["tier"]) > current["tier"]
            or (int(row["tier"]) == current["tier"] and better_value)
        ):
            leaders[row["code"]] = {
                "code": row["code"],
                "name": family.name,
                "entity_type": row["entity_type"],
                "entity_id": row["entity_id"],
                "entity_name": row["entity_name"],
                "tier": int(row["tier"]),
                "value": row["value"],
                "unlocked_on": row["unlocked_on"].isoformat(),
            }
    return sorted(
        leaders.values(),
        key=lambda item: (item["code"], -item["tier"]),
    )[:limit]


def get_achievement_overview(cursor: Any, today: date) -> dict[str, Any]:
    cursor.execute(
        """
        select coalesce(sum(plays), 0) as plays,
               (select count(*) from public.artist_metric) as artists,
               (select count(*) from public.track_metric) as tracks,
               count(*) as active_days,
               count(distinct extract(year from day)) as active_years,
               coalesce(max(plays), 0) as peak_day,
               (select count(*) from public.artist_metric where plays >= 100)
                   as devotees
        from public.daily_total
        """
    )
    metrics = cursor.fetchone()
    cursor.execute("select day from public.daily_total order by day")
    days = [row["day"] for row in cursor.fetchall()]
    longest_streak = current_streak = 0
    previous_day = None

    for day in days:
        current_streak = (
            current_streak + 1
            if previous_day is not None and day == previous_day + timedelta(days=1)
            else 1
        )
        longest_streak = max(longest_streak, current_streak)
        previous_day = day

    global_values = {
        "global_plays": int(metrics["plays"]),
        "global_artists": int(metrics["artists"]),
        "global_tracks": int(metrics["tracks"]),
        "global_days": int(metrics["active_days"]),
        "global_streak": longest_streak,
        "global_binge": int(metrics["peak_day"]),
        "global_years": int(metrics["active_years"]),
        "global_devotees": int(metrics["devotees"]),
    }
    cursor.execute(
        """
        select points, level, medals
        from public.achievement_score
        where entity_type = 'global' and entity_id = 0
        """
    )
    score = cursor.fetchone() or {"points": 0, "level": 1, "medals": 0}
    level = next(
        (item for item in COLLECTOR_LEVELS if item.level == int(score["level"])),
        COLLECTOR_LEVELS[0],
    )
    next_level = next(
        (item for item in COLLECTOR_LEVELS if item.level > level.level),
        None,
    )

    cursor.execute(
        """
        select code, tier
        from public.achievement_unlock
        where entity_type = 'global' and entity_id = 0
        """
    )
    unlocked = {(row["code"], int(row["tier"])) for row in cursor.fetchall()}
    next_achievements = []
    for family in GLOBAL_FAMILIES:
        current_tier = max(
            (
                tier.level
                for tier in family.tiers
                if (family.code, tier.level) in unlocked
            ),
            default=0,
        )
        next_tier = next(
            (tier for tier in family.tiers if tier.level > current_tier),
            None,
        )
        if next_tier is None:
            continue
        value = global_values[family.code]
        current = next(
            (tier for tier in family.tiers if tier.level == current_tier),
            None,
        )
        progress_pct = _progress(
            value,
            next_tier.threshold,
            current.threshold if current else None,
            "up",
        )
        next_achievements.append(
            {
                "code": family.code,
                "name": family.name,
                "unit": family.unit,
                "value": value,
                "tier": next_tier.level,
                "threshold": next_tier.threshold,
                "remaining": max(0, next_tier.threshold - value),
                "progress_pct": progress_pct,
            }
        )
    next_achievements.sort(
        key=lambda item: (-item["progress_pct"], item["remaining"], item["code"])
    )

    cursor.execute(
        """
        select code, tier, pct, rarity
        from public.achievement_stat
        where holders > 0
        order by pct, code, tier
        limit 1
        """
    )
    rarest = cursor.fetchone()
    recent = get_recent_achievement_unlocks(cursor, limit=10)
    return {
        "level": {
            "level": level.level,
            "name": level.name,
            "points": int(score["points"]),
            "next": (
                {
                    "name": next_level.name,
                    "at": next_level.points,
                    "remaining": max(0, next_level.points - int(score["points"])),
                }
                if next_level is not None
                else None
            ),
            "progress_pct": (
                _progress(
                    int(score["points"]),
                    next_level.points,
                    level.points,
                    "up",
                )
                if next_level is not None
                else 100
            ),
        },
        "medals": int(score["medals"]),
        "medals_total": sum(len(family.tiers) for family in GLOBAL_FAMILIES),
        "best_streak": longest_streak,
        "next": next_achievements[:6],
        "recent": recent["items"],
        "rarest": (
            {
                "code": rarest["code"],
                "tier": rarest["tier"],
                "rarity": rarest["rarity"],
                "pct": float(rarest["pct"]),
            }
            if rarest is not None
            else None
        ),
        "computed_for": today.isoformat(),
    }
