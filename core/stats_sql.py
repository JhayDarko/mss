"""Read-only statistics queries for the Last.fm dashboard."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from psycopg import Cursor

RangePreset = Literal["today", "week", "7d", "30d", "month", "year", "all"]
Entity = Literal["artist", "track", "album"]
ArtistRole = Literal["all", "primary", "featuring"]
TimelineUnit = Literal["day", "week", "month", "year"]
Metric = Literal["plays", "active_days", "tracks", "albums"]
ReportPeriod = Literal["week", "month", "year"]
LeaderPeriod = Literal["week", "month"]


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
    elif preset == "week":
        first_day = local_today - timedelta(days=local_today.isoweekday() - 1)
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
       count(distinct timezone(%s, p.played_at)::date) as active_days,
       min(p.played_at) as first_play,
       max(p.played_at) as last_play
from filtered_plays as p
join track_groups as t on t.track_id = p.track_id
left join public.track_artists as ta on ta.track_id = p.track_id
""",
        (*params, timezone_name),
    )
    summary = cursor.fetchone()
    total_plays = summary["total_plays"]
    active_days = summary["active_days"]
    first_play = summary["first_play"]
    last_play = summary["last_play"]
    if first_play is None or last_play is None:
        calendar_span_days = 0
    else:
        timezone = ZoneInfo(timezone_name)
        calendar_span_days = (
            last_play.astimezone(timezone).date()
            - first_play.astimezone(timezone).date()
        ).days + 1
    summary["calendar_span_days"] = calendar_span_days
    summary["average_plays_per_active_day"] = (
        round(total_plays / active_days, 2) if active_days else 0
    )
    summary["average_plays_per_calendar_day"] = (
        round(total_plays / calendar_span_days, 2) if calendar_span_days else 0
    )
    summary["repeat_plays"] = max(total_plays - summary["unique_tracks"], 0)
    summary["repeat_share_percent"] = (
        round(summary["repeat_plays"] * 100 / total_plays, 1)
        if total_plays
        else 0
    )
    summary["plays_per_unique_track"] = (
        round(total_plays / summary["unique_tracks"], 2)
        if summary["unique_tracks"]
        else 0
    )

    cursor.execute(
        base
        + """
select percentile_cont(0.5) within group (order by daily_plays)
           as median_plays_per_active_day
from (
    select timezone(%s, p.played_at)::date as day, count(*) as daily_plays
    from filtered_plays as p
    group by day
) as daily_totals
""",
        (*params, timezone_name),
    )
    median = cursor.fetchone()["median_plays_per_active_day"]
    summary["median_plays_per_active_day"] = round(float(median), 2) if median else 0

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
    summary["top_artist"] = (
        get_top(
            cursor,
            date_range,
            "artist",
            timezone_name=timezone_name,
            limit=1,
        )
        or [None]
    )[0]
    summary["top_track"] = (
        get_top(
            cursor,
            date_range,
            "track",
            timezone_name=timezone_name,
            limit=1,
        )
        or [None]
    )[0]
    summary["top_album"] = (
        get_top(
            cursor,
            date_range,
            "album",
            timezone_name=timezone_name,
            limit=1,
        )
        or [None]
    )[0]
    summary["top_artist_share_percent"] = (
        round(summary["top_artist"]["plays"] * 100 / total_plays, 1)
        if total_plays and summary["top_artist"]
        else 0
    )
    summary["top_track_share_percent"] = (
        round(summary["top_track"]["plays"] * 100 / total_plays, 1)
        if total_plays and summary["top_track"]
        else 0
    )
    return summary


def get_top(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    entity: Entity,
    *,
    role: ArtistRole = "all",
    metric: Metric = "plays",
    timezone_name: str = "America/Bogota",
    limit: int = 10,
    offset: int = 0,
) -> list[dict[str, Any]]:
    base, params = _base_ctes(date_range)
    if entity == "artist":
        if metric not in {"plays", "active_days", "tracks", "albums"}:
            raise ValueError("Métrica no compatible con el ranking de artistas.")
        role_condition = "and ta.role = %s" if role != "all" else ""
        role_select = "ta.role" if role != "all" else "null::text"
        role_group = ", ta.role" if role != "all" else ""
        role_order = ", role" if role != "all" else ""
        role_params: tuple[str, ...] = (role,) if role != "all" else ()
        cursor.execute(
            base
            + f"""
, artist_metrics as (
    select a.name, a.name_key, {role_select} as role,
           count(distinct p.id) as plays,
           count(distinct timezone(%s, p.played_at)::date) as active_days,
           count(distinct (t.title_key, t.artist_keys)) as tracks,
           count(distinct nullif(lower(btrim(t.album)), '')) as albums
    from filtered_plays as p
    join track_groups as t on t.track_id = p.track_id
    join public.track_artists as ta on ta.track_id = p.track_id
    join public.artists as a on a.id = ta.artist_id
    where true {role_condition}
    group by a.id, a.name, a.name_key {role_group}
)
select name, role, plays, active_days, tracks, albums, {metric} as rank_value
from artist_metrics
order by rank_value desc, name_key {role_order}
limit %s
offset %s
""",
            (*params, timezone_name, *role_params, limit, offset),
        )
    elif entity == "track":
        if metric not in {"plays", "active_days"}:
            raise ValueError("Métrica no compatible con el ranking de canciones.")
        cursor.execute(
            base
            + f"""
, track_metrics as (
    select min(t.title) as title, t.artist_names as artists,
           t.title_key, t.artist_keys,
           count(*) as plays,
           count(distinct timezone(%s, p.played_at)::date) as active_days
    from filtered_plays as p
    join track_groups as t on t.track_id = p.track_id
    group by t.title_key, t.artist_keys, t.artist_names
)
select title, artists, plays, active_days, {metric} as rank_value
from track_metrics
order by rank_value desc, lower(title), artist_keys
limit %s
offset %s
""",
            (*params, timezone_name, limit, offset),
        )
    else:
        if metric not in {"plays", "active_days"}:
            raise ValueError("Métrica no compatible con el ranking de álbumes.")
        cursor.execute(
            base
            + f"""
, album_metrics as (
    select min(t.album) as album, lower(btrim(t.album)) as album_key,
           count(*) as plays,
           count(distinct timezone(%s, p.played_at)::date) as active_days
    from filtered_plays as p
    join track_groups as t on t.track_id = p.track_id
    where t.album is not null and btrim(t.album) <> ''
    group by lower(btrim(t.album))
)
select album, plays, active_days, {metric} as rank_value
from album_metrics
order by rank_value desc, album_key
limit %s
offset %s
""",
            (*params, timezone_name, limit, offset),
        )
    return list(cursor.fetchall())


def get_period_reports(
    cursor: Cursor[Any],
    timezone_name: str,
    period: ReportPeriod,
    limit: int,
) -> list[dict[str, Any]]:
    base, params = _base_ctes(None)
    cursor.execute(
        base
        + """
, period_plays as (
    select p.id, p.played_at, p.track_id,
           timezone(%s, p.played_at)::date as local_day,
           date_trunc(%s, timezone(%s, p.played_at))::date as period_start
    from filtered_plays as p
),
period_stats as (
    select pp.period_start,
           count(distinct pp.id) as plays,
           count(distinct pp.local_day) as active_days,
           count(distinct ta.artist_id) as artists,
           count(distinct (t.title_key, t.artist_keys)) as tracks,
           count(distinct nullif(lower(btrim(t.album)), '')) as albums
    from period_plays as pp
    join track_groups as t on t.track_id = pp.track_id
    left join public.track_artists as ta on ta.track_id = pp.track_id
    group by pp.period_start
),
artist_ranks as (
    select pp.period_start, a.name, count(distinct pp.id) as plays,
           row_number() over (
               partition by pp.period_start
               order by count(distinct pp.id) desc, a.name_key
           ) as rank
    from period_plays as pp
    join public.track_artists as ta on ta.track_id = pp.track_id
    join public.artists as a on a.id = ta.artist_id
    group by pp.period_start, a.id, a.name, a.name_key
),
track_ranks as (
    select pp.period_start, min(t.title) as title,
           t.artist_names as artists, count(*) as plays,
           row_number() over (
               partition by pp.period_start
               order by count(*) desc, lower(min(t.title)), t.artist_keys
           ) as rank
    from period_plays as pp
    join track_groups as t on t.track_id = pp.track_id
    group by pp.period_start, t.title_key, t.artist_keys, t.artist_names
),
album_ranks as (
    select pp.period_start, min(t.album) as album, count(*) as plays,
           row_number() over (
               partition by pp.period_start
               order by count(*) desc, lower(min(t.album))
           ) as rank
    from period_plays as pp
    join track_groups as t on t.track_id = pp.track_id
    where t.album is not null and btrim(t.album) <> ''
    group by pp.period_start, lower(btrim(t.album))
)
select ps.period_start, ps.plays, ps.active_days, ps.artists, ps.tracks,
       ps.albums, ar.name as top_artist, ar.plays as top_artist_plays,
       tr.title as top_track, tr.artists as top_track_artists,
       tr.plays as top_track_plays,
       al.album as top_album, al.plays as top_album_plays
from period_stats as ps
left join artist_ranks as ar
  on ar.period_start = ps.period_start and ar.rank = 1
left join track_ranks as tr
  on tr.period_start = ps.period_start and tr.rank = 1
left join album_ranks as al
  on al.period_start = ps.period_start and al.rank = 1
order by ps.period_start desc
limit %s
""",
        (*params, timezone_name, period, timezone_name, limit),
    )
    return list(cursor.fetchall())


def get_period_leader_wins(
    cursor: Cursor[Any],
    timezone_name: str,
    period: LeaderPeriod,
) -> list[dict[str, Any]]:
    base, params = _base_ctes(None)
    cursor.execute(
        base
        + """
, period_plays as (
    select p.id, p.track_id,
           date_trunc(%s, timezone(%s, p.played_at))::date as period_start
    from filtered_plays as p
),
artist_period_plays as (
    select pp.period_start, a.id as artist_id, a.name, a.name_key,
           count(distinct pp.id) as plays
    from period_plays as pp
    join public.track_artists as ta on ta.track_id = pp.track_id
    join public.artists as a on a.id = ta.artist_id
    where pp.period_start < date_trunc(%s, timezone(%s, now()))::date
    group by pp.period_start, a.id, a.name, a.name_key
),
ranked_artists as (
    select period_start, artist_id, name, name_key, plays,
           row_number() over (
               partition by period_start
               order by plays desc, name_key
           ) as rank
    from artist_period_plays
),
period_count as (
    select count(distinct period_start) as periods_with_plays
    from ranked_artists
)
select ra.artist_id, ra.name,
       count(*) as periods_as_top_artist,
       min(ra.period_start) as first_period,
       max(ra.period_start) as last_period,
       pc.periods_with_plays
from ranked_artists as ra
cross join period_count as pc
where ra.rank = 1
group by ra.artist_id, ra.name, ra.name_key, pc.periods_with_plays
order by periods_as_top_artist desc, ra.name_key
""",
        (*params, period, timezone_name, period, timezone_name),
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
       count(distinct ta.artist_id) as artists,
       count(distinct (t.title_key, t.artist_keys)) as tracks,
       count(distinct nullif(lower(btrim(t.album)), '')) as albums
from filtered_plays as p
join track_groups as t on t.track_id = p.track_id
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
) -> dict[str, Any]:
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
    by_weekday = list(cursor.fetchall())
    cursor.execute(
        base
        + """
select extract(isodow from timezone(%s, p.played_at))::int as weekday,
       extract(hour from timezone(%s, p.played_at))::int as hour,
       count(*) as plays
from filtered_plays as p
group by weekday, hour
order by weekday, hour
""",
        (*params, timezone_name, timezone_name),
    )
    heatmap = list(cursor.fetchall())
    cursor.execute(
        base
        + """
, daily_totals as (
    select timezone(%s, p.played_at)::date as day,
           extract(isodow from timezone(%s, p.played_at))::int as weekday,
           count(*) as plays
    from filtered_plays as p
    group by day, weekday
)
select case when weekday >= 6 then 'fin_de_semana' else 'entre_semana' end
           as day_type,
       sum(plays)::bigint as plays,
       count(*) as active_days,
       round(avg(plays)::numeric, 2)::double precision
           as average_plays_per_active_day
from daily_totals
group by day_type
order by day_type
""",
        (*params, timezone_name, timezone_name),
    )
    weekday_comparison = list(cursor.fetchall())
    return {
        "by_hour": by_hour,
        "by_weekday": by_weekday,
        "heatmap": heatmap,
        "weekday_comparison": weekday_comparison,
    }


def get_records(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
) -> dict[str, Any]:
    base, params = _base_ctes(date_range)
    queries = {
        "day": """
select timezone(%s, p.played_at)::date as period,
       count(distinct p.id) as plays
from filtered_plays as p
group by period
order by plays desc, period desc
limit 1
""",
        "month": """
select date_trunc('month', timezone(%s, p.played_at))::date as period,
       count(distinct p.id) as plays
from filtered_plays as p
group by period
order by plays desc, period desc
limit 1
""",
        "year": """
select date_trunc('year', timezone(%s, p.played_at))::date as period,
       count(distinct p.id) as plays
from filtered_plays as p
group by period
order by plays desc, period desc
limit 1
""",
        "hour": """
select extract(hour from timezone(%s, p.played_at))::int as period,
       count(*) as plays
from filtered_plays as p
group by period
order by plays desc, period
limit 1
""",
        "weekday": """
select extract(isodow from timezone(%s, p.played_at))::int as period,
       count(*) as plays
from filtered_plays as p
group by period
order by plays desc, period
limit 1
""",
        "most_artists_day": """
select timezone(%s, p.played_at)::date as period,
       count(distinct ta.artist_id) as artists
from filtered_plays as p
join public.track_artists as ta on ta.track_id = p.track_id
group by period
order by artists desc, period desc
limit 1
""",
    }
    records: dict[str, Any] = {}
    for key, query in queries.items():
        cursor.execute(base + query, (*params, timezone_name))
        records[key] = cursor.fetchone()
    return records


def get_yearly_recap(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
) -> list[dict[str, Any]]:
    base, params = _base_ctes(date_range)
    cursor.execute(
        base
        + """
, year_plays as (
    select p.id, p.played_at, p.track_id,
           extract(year from timezone(%s, p.played_at))::int as year,
           timezone(%s, p.played_at)::date as local_day
    from filtered_plays as p
),
yearly_stats as (
    select yp.year,
           count(distinct yp.id) as plays,
           count(distinct yp.local_day) as active_days,
           count(distinct (t.title_key, t.artist_keys)) as tracks,
           count(distinct ta.artist_id) as artists,
           count(distinct nullif(lower(btrim(t.album)), '')) as albums
    from year_plays as yp
    join track_groups as t on t.track_id = yp.track_id
    left join public.track_artists as ta on ta.track_id = yp.track_id
    group by yp.year
),
artist_ranks as (
    select yp.year, a.name,
           count(distinct yp.id) as plays,
           row_number() over (
               partition by yp.year
               order by count(distinct yp.id) desc, a.name_key
           ) as rank
    from year_plays as yp
    join public.track_artists as ta on ta.track_id = yp.track_id
    join public.artists as a on a.id = ta.artist_id
    group by yp.year, a.id, a.name, a.name_key
),
track_ranks as (
    select yp.year, min(t.title) as title, t.artist_names as artists,
           count(*) as plays,
           row_number() over (
               partition by yp.year
               order by count(*) desc, lower(min(t.title)), t.artist_keys
           ) as rank
    from year_plays as yp
    join track_groups as t on t.track_id = yp.track_id
    group by yp.year, t.title_key, t.artist_keys, t.artist_names
),
album_ranks as (
    select yp.year, min(t.album) as album, count(*) as plays,
           row_number() over (
               partition by yp.year
               order by count(*) desc, lower(min(t.album))
           ) as rank
    from year_plays as yp
    join track_groups as t on t.track_id = yp.track_id
    where t.album is not null and btrim(t.album) <> ''
    group by yp.year, lower(btrim(t.album))
)
select ys.year, ys.plays, ys.active_days, ys.tracks, ys.artists, ys.albums,
       ar.name as top_artist, ar.plays as top_artist_plays,
       tr.title as top_track, tr.artists as top_track_artists,
       tr.plays as top_track_plays,
       al.album as top_album, al.plays as top_album_plays
from yearly_stats as ys
left join artist_ranks as ar on ar.year = ys.year and ar.rank = 1
left join track_ranks as tr on tr.year = ys.year and tr.rank = 1
left join album_ranks as al on al.year = ys.year and al.rank = 1
order by ys.year desc
""",
        (*params, timezone_name, timezone_name),
    )
    return list(cursor.fetchall())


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
