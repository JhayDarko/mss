"""Read-only statistics queries for the Last.fm dashboard."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from psycopg import Cursor

RangePreset = Literal["today", "7d", "30d", "month", "year", "all"]
Entity = Literal["artist", "track", "album"]
ArtistRole = Literal["all", "primary", "featuring"]
TimelineUnit = Literal["day", "week", "month", "year"]


@dataclass(frozen=True)
class DateRange:
    start: datetime
    end_exclusive: datetime


_TRACK_CTES = """
track_credit_sets as (
    select ta.track_id,
           array_agg(a.name_key order by a.name_key) as artist_keys,
           array_agg(a.name order by a.name_key, a.name) as artist_names
    from public.track_artists as ta
    join public.artists as a on a.id = ta.artist_id
    group by ta.track_id
),
track_groups as (
    select t.id as track_id,
           t.title,
           t.album,
           lower(btrim(t.title)) as title_key,
           coalesce(credits.artist_keys, array[]::text[]) as artist_keys,
           coalesce(credits.artist_names, array[]::text[]) as artist_names
    from public.tracks as t
    left join track_credit_sets as credits on credits.track_id = t.id
)
"""


def resolve_date_range(
    preset: RangePreset,
    start_date: date | None,
    end_date: date | None,
    timezone_name: str,
    *,
    today: date | None = None,
) -> DateRange | None:
    """Resolve inclusive local dates to timezone-aware half-open bounds."""
    timezone = ZoneInfo(timezone_name)
    if start_date is not None or end_date is not None:
        if start_date is None or end_date is None:
            raise ValueError("Debes indicar ambas fechas para un rango personalizado.")
        if preset != "all":
            raise ValueError(
                "El rango personalizado no se puede combinar con un rango predefinido."
            )
        if start_date > end_date:
            raise ValueError("La fecha inicial no puede ser posterior a la fecha final.")
        local_start = datetime.combine(start_date, time.min, tzinfo=timezone)
        local_end = datetime.combine(
            end_date + timedelta(days=1), time.min, tzinfo=timezone
        )
        return DateRange(start=local_start, end_exclusive=local_end)

    if preset == "all":
        return None

    local_today = today or datetime.now(timezone).date()
    if preset == "today":
        first_day = local_today
    elif preset == "7d":
        first_day = local_today - timedelta(days=6)
    elif preset == "30d":
        first_day = local_today - timedelta(days=29)
    elif preset == "month":
        first_day = local_today.replace(day=1)
    else:
        first_day = local_today.replace(month=1, day=1)

    return DateRange(
        start=datetime.combine(first_day, time.min, tzinfo=timezone),
        end_exclusive=datetime.combine(
            local_today + timedelta(days=1), time.min, tzinfo=timezone
        ),
    )


def _base_ctes(date_range: DateRange | None) -> tuple[str, tuple[datetime, ...]]:
    conditions = ""
    params: tuple[datetime, ...] = ()
    if date_range is not None:
        conditions = "where p.played_at >= %s and p.played_at < %s"
        params = (date_range.start, date_range.end_exclusive)
    return (
        f"""
with {_TRACK_CTES},
filtered_plays as (
    select p.id, p.played_at, p.track_id
    from public.plays as p
    {conditions}
)
""",
        params,
    )


def get_summary(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
) -> dict[str, Any]:
    base, params = _base_ctes(date_range)
    cursor.execute(
        base
        + """
select count(distinct p.id) as total_plays,
       count(distinct (t.title_key, t.artist_keys)) as unique_tracks,
       count(distinct ta.artist_id) as unique_artists,
       count(distinct nullif(btrim(t.album), '')) as unique_albums,
       count(distinct timezone(%s, p.played_at)::date) as active_days
from filtered_plays as p
join track_groups as t on t.track_id = p.track_id
left join public.track_artists as ta on ta.track_id = p.track_id
""",
        (*params, timezone_name),
    )
    summary = cursor.fetchone()
    total_plays = summary["total_plays"]
    active_days = summary["active_days"]
    summary["average_plays_per_active_day"] = (
        round(total_plays / active_days, 2) if active_days else 0
    )

    cursor.execute(
        base
        + """
select timezone(%s, p.played_at)::date as day, count(distinct p.id) as plays
from filtered_plays as p
group by day
order by plays desc, day desc
limit 1
""",
        (*params, timezone_name),
    )
    summary["peak_day"] = cursor.fetchone()
    summary["top_artist"] = (get_top(cursor, date_range, "artist", limit=1) or [None])[0]
    summary["top_track"] = (get_top(cursor, date_range, "track", limit=1) or [None])[0]
    summary["top_album"] = (get_top(cursor, date_range, "album", limit=1) or [None])[0]
    return summary


def get_top(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    entity: Entity,
    *,
    role: ArtistRole = "all",
    limit: int = 10,
) -> list[dict[str, Any]]:
    base, params = _base_ctes(date_range)
    if entity == "artist":
        role_condition = "and ta.role = %s" if role != "all" else ""
        role_select = "ta.role" if role != "all" else "null::text"
        role_group = ", ta.role" if role != "all" else ""
        role_order = ", ta.role" if role != "all" else ""
        role_params: tuple[str, ...] = (role,) if role != "all" else ()
        cursor.execute(
            base
            + f"""
select a.name, {role_select} as role, count(distinct p.id) as plays
from filtered_plays as p
join public.track_artists as ta on ta.track_id = p.track_id
join public.artists as a on a.id = ta.artist_id
where true {role_condition}
group by a.id, a.name, a.name_key {role_group}
order by plays desc, a.name_key {role_order}
limit %s
""",
            (*params, *role_params, limit),
        )
    elif entity == "track":
        cursor.execute(
            base
            + """
select min(t.title) as title, t.artist_names as artists,
       count(*) as plays
from filtered_plays as p
join track_groups as t on t.track_id = p.track_id
group by t.title_key, t.artist_keys, t.artist_names
order by plays desc, lower(min(t.title)), t.artist_keys
limit %s
""",
            (*params, limit),
        )
    else:
        cursor.execute(
            base
            + """
select min(t.album) as album, count(*) as plays
from filtered_plays as p
join track_groups as t on t.track_id = p.track_id
where t.album is not null and btrim(t.album) <> ''
group by lower(btrim(t.album))
order by plays desc, lower(min(t.album))
limit %s
""",
            (*params, limit),
        )
    return list(cursor.fetchall())


def get_timeline(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
    unit: TimelineUnit,
) -> list[dict[str, Any]]:
    base, params = _base_ctes(date_range)
    cursor.execute(
        base
        + """
select date_trunc(%s, timezone(%s, p.played_at))::date as period,
       count(distinct p.id) as plays,
       count(distinct ta.artist_id) as artists
from filtered_plays as p
left join public.track_artists as ta on ta.track_id = p.track_id
group by period
order by period
""",
        (*params, unit, timezone_name),
    )
    return list(cursor.fetchall())


def get_activity(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
) -> dict[str, list[dict[str, Any]]]:
    base, params = _base_ctes(date_range)
    cursor.execute(
        base
        + """
select extract(hour from timezone(%s, p.played_at))::int as hour,
       count(*) as plays
from filtered_plays as p
group by hour
order by hour
""",
        (*params, timezone_name),
    )
    by_hour = list(cursor.fetchall())
    cursor.execute(
        base
        + """
select extract(isodow from timezone(%s, p.played_at))::int as weekday,
       count(*) as plays
from filtered_plays as p
group by weekday
order by weekday
""",
        (*params, timezone_name),
    )
    return {"by_hour": by_hour, "by_weekday": list(cursor.fetchall())}


def get_new_artists(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
) -> list[dict[str, Any]]:
    conditions = ""
    params: tuple[datetime, ...] = ()
    if date_range is not None:
        conditions = "where first_play >= %s and first_play < %s"
        params = (date_range.start, date_range.end_exclusive)
    cursor.execute(
        f"""
with artist_first_plays as (
    select ta.artist_id, min(p.played_at) as first_play
    from public.plays as p
    join public.track_artists as ta on ta.track_id = p.track_id
    group by ta.artist_id
)
select date_trunc('month', timezone(%s, first_play))::date as month,
       count(*) as artists
from artist_first_plays
{conditions}
group by month
order by month
""",
        (timezone_name, *params),
    )
    return list(cursor.fetchall())


def get_streaks(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
) -> dict[str, Any]:
    base, params = _base_ctes(date_range)
    cursor.execute(
        base
        + """
, active_days as (
    select distinct timezone(%s, p.played_at)::date as day
    from filtered_plays as p
),
island_days as (
    select day, day - row_number() over (order by day)::int as island
    from active_days
),
streaks as (
    select min(day) as started_at, max(day) as ended_at, count(*) as days
    from island_days
    group by island
)
select coalesce((select max(days) from streaks), 0) as longest_days,
       (select started_at from streaks order by days desc, started_at limit 1)
           as started_at,
       (select ended_at from streaks order by days desc, started_at limit 1)
           as ended_at
""",
        (*params, timezone_name),
    )
    longest = cursor.fetchone()
    cursor.execute(
        base
        + """
, artist_days as (
    select ta.artist_id,
           timezone(%s, p.played_at)::date as day
    from filtered_plays as p
    join public.track_artists as ta on ta.track_id = p.track_id
    group by ta.artist_id, day
),
island_days as (
    select artist_id, day,
           day - row_number() over (
               partition by artist_id order by day
           )::int as island
    from artist_days
),
streaks as (
    select artist_id, count(*) as days
    from island_days
    group by artist_id, island
)
select a.name, max(s.days) as longest_days
from streaks as s
join public.artists as a on a.id = s.artist_id
group by a.id, a.name, a.name_key
order by longest_days desc, a.name_key
limit 10
""",
        (*params, timezone_name),
    )
    return {"overall": longest, "by_artist": list(cursor.fetchall())}


def get_obsessions(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
    limit: int,
) -> list[dict[str, Any]]:
    base, params = _base_ctes(date_range)
    cursor.execute(
        base
        + """
select timezone(%s, p.played_at)::date as day,
       min(t.title) as title,
       t.artist_names as artists,
       count(*) as plays
from filtered_plays as p
join track_groups as t on t.track_id = p.track_id
group by day, t.title_key, t.artist_keys, t.artist_names
order by plays desc, day desc, lower(min(t.title))
limit %s
""",
        (*params, timezone_name, limit),
    )
    return list(cursor.fetchall())


def get_collaborations(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    limit: int,
) -> dict[str, list[dict[str, Any]]]:
    base, params = _base_ctes(date_range)
    cursor.execute(
        base
        + """
select a.name, count(distinct p.id) as plays
from filtered_plays as p
join public.track_artists as ta on ta.track_id = p.track_id
join public.artists as a on a.id = ta.artist_id
where ta.role = 'featuring'
group by a.id, a.name, a.name_key
order by plays desc, a.name_key
limit %s
""",
        (*params, limit),
    )
    featured = list(cursor.fetchall())
    cursor.execute(
        base
        + """
select case when a1.name_key < a2.name_key then a1.name else a2.name end
           as artist_1,
       case when a1.name_key < a2.name_key then a2.name else a1.name end
           as artist_2,
       count(distinct p.id) as plays
from filtered_plays as p
join public.track_artists as ta1 on ta1.track_id = p.track_id
join public.artists as a1 on a1.id = ta1.artist_id
join public.track_artists as ta2
  on ta2.track_id = ta1.track_id and ta2.artist_id > ta1.artist_id
join public.artists as a2 on a2.id = ta2.artist_id
group by
    case when a1.name_key < a2.name_key then a1.name else a2.name end,
    case when a1.name_key < a2.name_key then a2.name else a1.name end
order by plays desc, artist_1, artist_2
limit %s
""",
        (*params, limit),
    )
    return {"top_featurings": featured, "top_pairs": list(cursor.fetchall())}


def get_recent(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    limit: int,
) -> list[dict[str, Any]]:
    base, params = _base_ctes(date_range)
    cursor.execute(
        base
        + """
select p.played_at, t.title, t.artist_names as artists, t.album
from filtered_plays as p
join track_groups as t on t.track_id = p.track_id
order by p.played_at desc, p.id desc
limit %s
""",
        (*params, limit),
    )
    return list(cursor.fetchall())
