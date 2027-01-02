"""Read-only achievement projections for the HTTP API."""

from __future__ import annotations

import base64
import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import HTTPException

from core.achievements.catalog import (
    ARTIST_LEVEL_CUTS,
    ARTIST_LEVEL_NAMES,
    CATALOG_VERSION,
    COLLECTOR_LEVELS,
    FAMILIES,
    FAMILY_BY_CODE,
    PENDING_FAMILIES,
)
from core.achievements.scoring import artist_level, collector_level
from core.normalize import name_key


def _family_progress(family: Any, value: float | None) -> dict[str, Any]:
    if value is None or not family.tiers:
        return {
            "tier": 0,
            "tier_name": None,
            "next": None,
            "progress_pct": 0,
        }
    achieved = [
        tier for tier in family.tiers
        if (value <= tier.threshold if family.inverse else value >= tier.threshold)
    ]
    current = achieved[-1] if achieved else None
    next_tier = next(
        (
            tier
            for tier in family.tiers
            if (value > tier.threshold if family.inverse else value < tier.threshold)
        ),
        None,
    )
    if next_tier is None:
        return {
            "tier": current.level if current else 0,
            "tier_name": current.name if current else None,
            "next": None,
            "progress_pct": 100 if current else 0,
        }
    next_index = family.tiers.index(next_tier)
    if family.inverse:
        start = (
            family.tiers[next_index - 1].threshold
            if next_index > 0
            else next_tier.threshold
        )
        span = max(start - next_tier.threshold, 1)
        progress = (start - value) * 100 / span
        remaining = max(value - next_tier.threshold, 0)
    else:
        start = (
            family.tiers[next_index - 1].threshold
            if next_index > 0
            else 0
        )
        span = max(next_tier.threshold - start, 1)
        progress = (value - start) * 100 / span
        remaining = max(next_tier.threshold - value, 0)
    return {
        "tier": current.level if current else 0,
        "tier_name": current.name if current else None,
        "next": {
            "tier": next_tier.level,
            "name": next_tier.name,
            "threshold": next_tier.threshold,
            "remaining": remaining,
            "progress_pct": max(0, min(100, round(progress))),
        },
        "progress_pct": max(0, min(100, round(progress))),
    }


def _family_document(family: Any, stats: dict[tuple[str, int], dict[str, Any]]) -> dict[str, Any]:
    return {
        "code": family.code,
        "entity": family.entity,
        "name": family.name,
        "metric": family.metric,
        "description": family.description,
        "unit": family.unit,
        "icon": family.icon,
        "inverse": family.inverse,
        "calibration_required": family.calibration_required,
        "tiers": [
            {
                "tier": tier.level,
                "name": tier.name,
                "threshold": tier.threshold,
                "points": tier.points,
                "stats": stats.get((family.code, tier.level)),
            }
            for tier in family.tiers
        ],
    }


def get_achievement_catalog(cursor: Any, entity: str | None = None) -> dict[str, Any]:
    cursor.execute(
        """
        select code, tier, holders, population, pct, rarity,
               record_entity_id, record_value
        from public.achievement_stat
        """
    )
    stats = {
        (row["code"], int(row["tier"])): {
            "holders": int(row["holders"]),
            "population": int(row["population"]),
            "pct": float(row["pct"]),
            "rarity": row["rarity"],
            "record_entity_id": row["record_entity_id"],
            "record_value": row["record_value"],
        }
        for row in cursor.fetchall()
    }
    families = [
        _family_document(family, stats)
        for family in (*FAMILIES, *PENDING_FAMILIES)
        if entity is None or family.entity == entity
    ]
    return {"catalog_version": CATALOG_VERSION, "families": families}


def _recent_items(
    cursor: Any,
    *,
    limit: int,
    cursor_value: str | None = None,
    entity: str | None = None,
    unseen: bool = False,
) -> dict[str, Any]:
    params: list[Any] = []
    filters = []
    if cursor_value:
        try:
            decoded = json.loads(
                base64.urlsafe_b64decode(cursor_value.encode("ascii")).decode("utf-8")
            )
            detected_at = datetime.fromisoformat(decoded["detected_at"])
            if detected_at.tzinfo is None:
                raise ValueError
            entity_type = str(decoded["entity_type"])
            entity_id = int(decoded["entity_id"])
            code = str(decoded["code"])
            tier = int(decoded["tier"])
            if entity_type not in {"artist", "track", "album", "global"}:
                raise ValueError
        except (ValueError, TypeError, KeyError, UnicodeError, json.JSONDecodeError):
            raise HTTPException(status_code=422, detail="El cursor de logros no es válido.") from None
        filters.append(
            "(unlock.detected_at, unlock.entity_type, unlock.entity_id, unlock.code, unlock.tier)"
            " < (%s, %s, %s, %s, %s)"
        )
        params.extend((detected_at, entity_type, entity_id, code, tier))
    if entity:
        filters.append("unlock.entity_type = %s")
        params.append(entity)
    if unseen:
        filters.append("unlock.seen_at is null")
    where = f"where {' and '.join(filters)}" if filters else ""
    params.append(limit + 1)
    cursor.execute(
        f"""
        select unlock.entity_type, unlock.entity_id, unlock.code, unlock.tier,
               unlock.value, unlock.unlocked_on, unlock.detected_at,
               unlock.seen_at, unlock.evidence,
               coalesce(artist.name, track.title, album.album_name, 'Biblioteca') as name,
               track.artist_names
        from public.achievement_unlock unlock
        left join public.artists artist
          on unlock.entity_type = 'artist' and artist.id = unlock.entity_id
        left join public.track_metric track
          on unlock.entity_type = 'track' and track.group_id = unlock.entity_id
        left join public.album_metric album
          on unlock.entity_type = 'album' and album.album_id = unlock.entity_id
        {where}
        order by unlock.detected_at desc, unlock.entity_type desc,
                 unlock.entity_id desc, unlock.code desc, unlock.tier desc
        limit %s
        """,
        tuple(params),
    )
    rows = list(cursor.fetchall())
    has_more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = None
    if has_more and rows:
        last = rows[-1]
        next_cursor = base64.urlsafe_b64encode(
            json.dumps(
                {
                    "detected_at": last["detected_at"].isoformat(),
                    "entity_type": last["entity_type"],
                    "entity_id": last["entity_id"],
                    "code": last["code"],
                    "tier": last["tier"],
                },
                separators=(",", ":"),
            ).encode("utf-8")
        ).decode("ascii")
    return {
        "items": rows,
        "next_cursor": next_cursor,
    }


def get_achievement_overview(cursor: Any) -> dict[str, Any]:
    cursor.execute(
        """
        select points, level, medals
        from public.achievement_score
        where entity_type = 'global' and entity_id = 0
        """
    )
    score = cursor.fetchone() or {"points": 0, "level": 1, "medals": 0}
    collector_points = int(score["points"])
    collector_rank = collector_level(collector_points)
    current_level = COLLECTOR_LEVELS[collector_rank - 1]
    next_level = (
        COLLECTOR_LEVELS[collector_rank]
        if collector_rank < len(COLLECTOR_LEVELS)
        else None
    )
    cursor.execute("select * from public.global_metric where id = 1")
    global_metric = cursor.fetchone() or {}
    cursor.execute(
        """
        select code, tier, unlocked_on, value, evidence
        from public.achievement_unlock
        where entity_type = 'global' and entity_id = 0
        order by code, tier
        """
    )
    global_unlocked: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in cursor.fetchall():
        global_unlocked[row["code"]].append(
            {
                "tier": int(row["tier"]),
                "on": row["unlocked_on"],
                "value": row["value"],
                "evidence": row["evidence"],
            }
        )
    cursor.execute(
        """
        select count(*)::integer as medals,
               (select count(*)::integer
                from public.achievement_unlock
                where entity_type = 'global') as global_medals
        from public.achievement_unlock
        """
    )
    totals = cursor.fetchone() or {"medals": 0, "global_medals": 0}
    possible_global = sum(
        len(family.tiers) for family in FAMILIES if family.entity == "global"
    )
    cursor.execute(
        """
        select code, tier, rarity, pct
        from public.achievement_stat
        where holders > 0
        order by pct asc, code, tier
        limit 1
        """
    )
    rarest = cursor.fetchone()
    recent = _recent_items(cursor, limit=10)
    upcoming = _upcoming_achievements(cursor)
    return {
        "collector": {
            "points": collector_points,
            "level": collector_rank,
            "name": current_level[1],
            "next": (
                {
                    "level": collector_rank + 1,
                    "name": next_level[1],
                    "at": next_level[0],
                    "remaining": max(next_level[0] - collector_points, 0),
                }
                if next_level
                else None
            ),
            "progress_pct": (
                max(
                    0,
                    min(
                        100,
                        round(
                            (collector_points - current_level[0])
                            * 100
                            / max(next_level[0] - current_level[0], 1)
                        ),
                    ),
                )
                if next_level
                else 100
            ),
        },
        "medals": int(totals["medals"]),
        "global_medals": int(totals["global_medals"]),
        "global_medals_possible": possible_global,
        "longest_streak": int(global_metric.get("longest_streak", 0)),
        "global_families": [
            {
                "code": family.code,
                "name": family.name,
                "description": family.description,
                "unit": family.unit,
                "icon": family.icon,
                "value": global_metric.get(family.metric),
                **_family_progress(family, global_metric.get(family.metric)),
                "max_tier": len(family.tiers),
                "unlocked": global_unlocked.get(family.code, []),
            }
            for family in FAMILIES
            if family.entity == "global"
        ],
        "rarest": rarest,
        "recent": recent["items"],
        "upcoming": upcoming,
    }


def _upcoming_achievements(cursor: Any) -> list[dict[str, Any]]:
    cursor.execute("select * from public.artist_metric")
    artists = list(cursor.fetchall())
    cursor.execute("select * from public.track_metric")
    tracks = list(cursor.fetchall())
    cursor.execute("select * from public.album_metric")
    albums = list(cursor.fetchall())
    cursor.execute("select * from public.global_metric where id = 1")
    global_metric = cursor.fetchone()
    candidates: list[dict[str, Any]] = []
    for family in FAMILIES:
        if family.entity == "global":
            metrics = [(0, global_metric, "Biblioteca")]
        elif family.entity == "artist":
            metrics = [
                (row["artist_id"], row, row["name"])
                for row in artists
            ]
        elif family.entity == "track":
            metrics = [
                (
                    row["group_id"],
                    row,
                    f'{row["title"]} — {", ".join(row["artist_names"])}',
                )
                for row in tracks
            ]
        else:
            metrics = [
                (row["album_id"], row, row["album_name"])
                for row in albums
            ]
        for entity_id, metric, name in metrics:
            if metric is None:
                continue
            if (
                family.entity == "artist"
                and family.code in {"artist_takeoff", "artist_loyalty"}
                and (
                    global_metric is None
                    or global_metric["history_start"] is None
                    or metric["first_day"]
                    < global_metric["history_start"] + timedelta(days=30)
                )
            ):
                continue
            value = metric.get(family.metric)
            progress = _family_progress(family, value)
            next_tier = progress["next"]
            if next_tier is None:
                continue
            candidates.append(
                {
                    "code": family.code,
                    "name": family.name,
                    "icon": family.icon,
                    "entity": family.entity,
                    "entity_id": entity_id,
                    "display_name": name,
                    "value": value,
                    "unit": family.unit,
                    **progress,
                }
            )
    candidates.sort(
        key=lambda item: (
            -item["progress_pct"],
            item["next"]["remaining"],
            item["code"],
            str(item["display_name"]).casefold(),
        )
    )
    return candidates[:6]


def _artist_positions(cursor: Any, artist_id: int, today: date) -> dict[str, int | None]:
    year_start = date(today.year, 1, 1)
    month_start = today.replace(day=1)
    week_start = today - timedelta(days=today.weekday())
    cursor.execute(
        """
        with period_plays as (
            select 'all_time'::text as period, artist_id, plays
            from public.total_artist
            where role = 'all'
            union all
            select 'year', artist_id, sum(plays)::bigint
            from public.daily_artist
            where day >= %s
            group by artist_id
            union all
            select 'month', artist_id, sum(plays)::bigint
            from public.daily_artist
            where day >= %s
            group by artist_id
            union all
            select 'week', artist_id, sum(plays)::bigint
            from public.daily_artist
            where day >= %s
            group by artist_id
        ),
        ranked as (
            select period_plays.period, period_plays.artist_id,
                   row_number() over (
                       partition by period_plays.period
                       order by period_plays.plays desc, artists.name_key
                   ) as position
            from period_plays
            join public.artists on artists.id = period_plays.artist_id
        )
        select period, position from ranked where artist_id = %s
        """,
        (year_start, month_start, week_start, artist_id),
    )
    positions = {
        "all_time": None,
        "year": None,
        "month": None,
        "week": None,
    }
    for row in cursor.fetchall():
        positions[str(row["period"])] = int(row["position"])
    return positions


def _artist_family_document(
    family: Any,
    metric: dict[str, Any],
    unlocked: dict[str, list[dict[str, Any]]],
    stats: dict[tuple[str, int], dict[str, Any]],
    artist_id: int,
) -> dict[str, Any]:
    value = metric.get(family.metric)
    progress = _family_progress(family, value)
    family_unlocks = unlocked.get(family.code, [])
    tier = progress["tier"]
    return {
        "code": family.code,
        "name": family.name,
        "description": family.description,
        "unit": family.unit,
        "icon": family.icon,
        "tiers": [
            {"tier": tier.level, "name": tier.name, "threshold": tier.threshold}
            for tier in family.tiers
        ],
        "value": value,
        "tier": tier,
        "tier_name": progress["tier_name"],
        "max_tier": len(family.tiers),
        "next": progress["next"],
        "progress_pct": progress["progress_pct"],
        "unlocked": family_unlocks,
        "rarity": stats.get((family.code, tier)) if tier else None,
        "record": bool(
            tier
            and stats.get((family.code, tier), {}).get("record_entity_id") == artist_id
        ),
    }


def get_achievement_artist(
    cursor: Any,
    *,
    name: str | None,
    artist_id: int | None,
    today: date,
) -> dict[str, Any]:
    if (name is None) == (artist_id is None):
        raise HTTPException(
            status_code=422,
            detail="Indica un nombre o un identificador de artista.",
        )
    if artist_id is not None:
        cursor.execute(
            "select id, name from public.artists where id = %s",
            (artist_id,),
        )
    else:
        cursor.execute(
            "select id, name from public.artists where name_key = %s",
            (name_key(name or ""),),
        )
    artist = cursor.fetchone()
    if artist is None:
        raise HTTPException(status_code=404, detail="No se encontró el artista.")
    resolved_id = int(artist["id"])
    cursor.execute(
        "select * from public.artist_metric where artist_id = %s",
        (resolved_id,),
    )
    metric = cursor.fetchone() or {}
    cursor.execute("select history_start from public.global_metric where id = 1")
    global_metric = cursor.fetchone() or {}
    history_start = global_metric.get("history_start")
    cursor.execute(
        """
        select points, level, medals
        from public.achievement_score
        where entity_type = 'artist' and entity_id = %s
        """,
        (resolved_id,),
    )
    score = cursor.fetchone() or {"points": 0, "medals": 0}
    cursor.execute(
        """
        select code, tier, unlocked_on, value, evidence
        from public.achievement_unlock
        where entity_type = 'artist' and entity_id = %s
        order by code, tier
        """,
        (resolved_id,),
    )
    unlocked: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in cursor.fetchall():
        unlocked[row["code"]].append(
            {
                "tier": int(row["tier"]),
                "on": row["unlocked_on"],
                "value": row["value"],
                "evidence": row["evidence"],
            }
        )
    cursor.execute(
        """
        select code, tier, holders, population, pct, rarity, record_entity_id,
               record_value
        from public.achievement_stat
        """
    )
    stats = {
        (row["code"], int(row["tier"])): {
            "holders": int(row["holders"]),
            "population": int(row["population"]),
            "pct": float(row["pct"]),
            "rarity": row["rarity"],
            "record_entity_id": row["record_entity_id"],
            "record_value": row["record_value"],
        }
        for row in cursor.fetchall()
    }
    cursor.execute(
        "select code, value, global_value from public.achievement_tag "
        "where artist_id = %s order by code",
        (resolved_id,),
    )
    tags = list(cursor.fetchall())
    families = [
        _artist_family_document(family, metric, unlocked, stats, resolved_id)
        for family in FAMILIES
        if family.entity == "artist"
    ]
    points = int(score["points"])
    level = artist_level(points)
    next_level = (
        {
            "level": level + 1,
            "name": ARTIST_LEVEL_NAMES[level],
            "at": ARTIST_LEVEL_CUTS[level],
            "remaining": max(ARTIST_LEVEL_CUTS[level] - points, 0),
            "progress_pct": max(
                0,
                min(
                    100,
                    round(
                        (points - ARTIST_LEVEL_CUTS[level - 1])
                        * 100
                        / max(ARTIST_LEVEL_CUTS[level] - ARTIST_LEVEL_CUTS[level - 1], 1)
                    ),
                ),
            ),
        }
        if level < len(ARTIST_LEVEL_NAMES)
        else None
    )
    return {
        "artist": {"id": resolved_id, "name": artist["name"]},
        "level": {
            "level": level,
            "name": ARTIST_LEVEL_NAMES[level - 1],
            "points": points,
            "medals": int(score["medals"]),
            "next": next_level,
            "progress_pct": next_level["progress_pct"] if next_level else 100,
        },
        "medals": int(score["medals"]),
        "families_with_medals": len(unlocked),
        "families": families,
        "tags": tags,
        "positions": _artist_positions(cursor, resolved_id, today),
        "discovery_guarded": (
            metric.get("first_day") is not None
            and history_start is not None
            and metric["first_day"] < history_start + timedelta(days=30)
        ),
    }


def get_achievement_track(
    cursor: Any,
    *,
    title: str,
    artists: list[str],
) -> dict[str, Any]:
    artist_keys = sorted({name_key(artist) for artist in artists if name_key(artist)})
    cursor.execute(
        """
        select id, title, artist_names
        from public.track_group
        where lower(btrim(title)) = lower(btrim(%s))
          and (%s::text[] = array[]::text[] or artist_keys = %s::text[])
        order by id
        """,
        (title, artist_keys, artist_keys),
    )
    groups = list(cursor.fetchall())
    if not groups:
        return {"tracks": []}
    ids = [int(row["id"]) for row in groups]
    cursor.execute(
        """
        select * from public.track_metric where group_id = any(%s)
        """,
        (ids,),
    )
    metrics = {int(row["group_id"]): row for row in cursor.fetchall()}
    cursor.execute(
        """
        select group_id as entity_id, code, tier, unlocked_on, value, evidence
        from public.achievement_unlock
        where entity_type = 'track' and entity_id = any(%s)
        order by code, tier
        """,
        (ids,),
    )
    unlocked_by_group: dict[int, dict[str, list[dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for row in cursor.fetchall():
        unlocked_by_group[int(row["entity_id"])][row["code"]].append(
            {
                "tier": int(row["tier"]),
                "on": row["unlocked_on"],
                "value": row["value"],
                "evidence": row["evidence"],
            }
        )
    cursor.execute(
        """
        select code, tier, holders, population, pct, rarity, record_entity_id,
               record_value
        from public.achievement_stat
        """
    )
    stats = {
        (row["code"], int(row["tier"])): {
            "holders": int(row["holders"]),
            "population": int(row["population"]),
            "pct": float(row["pct"]),
            "rarity": row["rarity"],
            "record_entity_id": row["record_entity_id"],
            "record_value": row["record_value"],
        }
        for row in cursor.fetchall()
    }
    result = []
    for group in groups:
        group_id = int(group["id"])
        metric = metrics.get(group_id, {})
        families = []
        for family in FAMILIES:
            if family.entity != "track":
                continue
            value = metric.get(family.metric)
            progress = _family_progress(family, value)
            tier = progress["tier"]
            family_unlocks = unlocked_by_group[group_id].get(family.code, [])
            families.append(
                {
                    "code": family.code,
                    "name": family.name,
                    "description": family.description,
                    "unit": family.unit,
                    "icon": family.icon,
                    "tiers": [
                        {"tier": tier.level, "name": tier.name, "threshold": tier.threshold}
                        for tier in family.tiers
                    ],
                    "value": value,
                    "tier": tier,
                    "tier_name": progress["tier_name"],
                    "max_tier": len(family.tiers),
                    "next": progress["next"],
                    "progress_pct": progress["progress_pct"],
                    "unlocked": family_unlocks,
                    "rarity": stats.get((family.code, tier)) if tier else None,
                    "record": bool(
                        tier
                        and stats.get((family.code, tier), {}).get("record_entity_id")
                        == group_id
                    ),
                }
            )
        result.append(
            {
                "track": {
                    "id": group_id,
                    "title": group["title"],
                    "artists": group["artist_names"],
                },
                "families": families,
            }
        )
    return {"tracks": result}


def get_achievement_album(cursor: Any, *, name: str) -> dict[str, Any]:
    cursor.execute(
        """
        select album_id, album_name
        from public.album_metric
        where album_key = lower(btrim(%s))
        """,
        (name,),
    )
    album = cursor.fetchone()
    if album is None:
        return {"album": None, "families": []}

    album_id = int(album["album_id"])
    cursor.execute(
        "select * from public.album_metric where album_id = %s",
        (album_id,),
    )
    metric = cursor.fetchone() or {}
    cursor.execute(
        """
        select code, tier, unlocked_on, value, evidence
        from public.achievement_unlock
        where entity_type = 'album' and entity_id = %s
        order by code, tier
        """,
        (album_id,),
    )
    unlocked: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in cursor.fetchall():
        unlocked[row["code"]].append(
            {
                "tier": int(row["tier"]),
                "on": row["unlocked_on"],
                "value": row["value"],
                "evidence": row["evidence"],
            }
        )
    cursor.execute(
        """
        select code, tier, holders, population, pct, rarity, record_entity_id,
               record_value
        from public.achievement_stat
        """
    )
    stats = {
        (row["code"], int(row["tier"])): {
            "holders": int(row["holders"]),
            "population": int(row["population"]),
            "pct": float(row["pct"]),
            "rarity": row["rarity"],
            "record_entity_id": row["record_entity_id"],
            "record_value": row["record_value"],
        }
        for row in cursor.fetchall()
    }
    families = []
    for family in FAMILIES:
        if family.entity != "album":
            continue
        value = metric.get(family.metric)
        progress = _family_progress(family, value)
        tier = progress["tier"]
        families.append(
            {
                "code": family.code,
                "name": family.name,
                "description": family.description,
                "unit": family.unit,
                "icon": family.icon,
                "tiers": [
                    {"tier": item.level, "name": item.name, "threshold": item.threshold}
                    for item in family.tiers
                ],
                "value": value,
                "tier": tier,
                "tier_name": progress["tier_name"],
                "max_tier": len(family.tiers),
                "next": progress["next"],
                "progress_pct": progress["progress_pct"],
                "unlocked": unlocked.get(family.code, []),
                "rarity": stats.get((family.code, tier)) if tier else None,
                "record": bool(
                    tier
                    and stats.get((family.code, tier), {}).get("record_entity_id")
                    == album_id
                ),
            }
        )
    return {
        "album": {"id": album_id, "name": album["album_name"]},
        "families": families,
    }


def get_achievement_leaders(
    cursor: Any,
    *,
    code: str | None,
    limit: int,
) -> list[dict[str, Any]]:
    if code is not None and code not in FAMILY_BY_CODE:
        raise HTTPException(status_code=404, detail="No existe esa familia de logros.")
    families = [
        family for family in FAMILIES
        if family.entity != "global" and (code is None or family.code == code)
    ]
    queries = []
    for family in families:
        if family.entity == "artist":
            table, entity_column, label = (
                "artist_metric",
                "artist_id",
                "artist_metric.name",
            )
            item_fields = "null::text as title, null::text[] as artists"
        elif family.entity == "track":
            table, entity_column, label = (
                "track_metric",
                "group_id",
                "track_metric.title || ' — ' || array_to_string(track_metric.artist_names, ', ')",
            )
            item_fields = f"{table}.title, {table}.artist_names as artists"
        else:
            table, entity_column, label = (
                "album_metric",
                "album_id",
                "album_metric.album_name",
            )
            item_fields = "null::text as title, null::text[] as artists"
        direction = "asc" if family.inverse else "desc"
        queries.append(
            f"""
            (
                select '{family.code}'::text as code,
                       '{family.entity}'::text as entity_type,
                       {table}.{entity_column} as entity_id,
                       {label} as name,
                       {item_fields},
                       {table}.{family.metric} as value,
                       coalesce(score.points, 0) as points
                from public.{table}
                left join public.achievement_score score
                  on score.entity_type = '{family.entity}'
                 and score.entity_id = {table}.{entity_column}
                where {table}.{family.metric} is not null
                order by {table}.{family.metric} {direction},
                         {table}.{entity_column}
                limit %s
            )
            """
        )
    if not queries:
        return []
    params = tuple(limit for _ in queries)
    cursor.execute(" union all ".join(queries), params)
    return list(cursor.fetchall())


def get_achievement_recent(
    cursor: Any,
    *,
    limit: int,
    cursor_value: str | None,
    entity: str | None,
    unseen: bool = False,
) -> dict[str, Any]:
    return _recent_items(
        cursor,
        limit=limit,
        cursor_value=cursor_value,
        entity=entity,
        unseen=unseen,
    )


__all__ = [
    "get_achievement_album",
    "get_achievement_artist",
    "get_achievement_catalog",
    "get_achievement_leaders",
    "get_achievement_overview",
    "get_achievement_recent",
    "get_achievement_track",
]
