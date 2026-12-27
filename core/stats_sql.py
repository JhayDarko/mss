"""Read-only statistics queries for the Last.fm dashboard."""

from __future__ import annotations

import calendar
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise
from math import cos, radians
from typing import Any, Literal
from zoneinfo import ZoneInfo

from psycopg import Cursor

from core.normalize import Rules, name_key, primary_artist_sources

RangePreset = Literal["today", "week", "7d", "30d", "365d", "month", "year", "all"]
Entity = Literal["artist", "track", "album"]
ArtistRole = Literal["all", "primary", "featuring"]
TimelineUnit = Literal["day", "week", "month", "year"]
Metric = Literal["plays", "active_days", "tracks", "albums"]
ReportPeriod = Literal["week", "month", "quarter", "year", "season"]
LeaderPeriod = Literal["week", "month"]
ObsessionsPeriod = Literal["day", "7d", "30d", "365d"]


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

_ALBUM_ARTIST_CTES = """
album_artist_track_counts as (
    select lower(btrim(t.album)) as album_key,
           ta.artist_id,
           a.name,
           count(distinct lower(btrim(t.title))) as track_count
    from public.tracks as t
    join public.track_artists as ta
      on ta.track_id = t.id and ta.role = 'primary'
    join public.artists as a on a.id = ta.artist_id
    where t.album is not null and btrim(t.album) <> ''
    group by lower(btrim(t.album)), ta.artist_id, a.name
),
album_artist_ranked as (
    select album_key, name,
           rank() over (
               partition by album_key order by track_count desc
           ) as artist_rank
    from album_artist_track_counts
),
album_artist_names as (
    select album_key, array_agg(name order by name) as artists
    from album_artist_ranked
    where artist_rank = 1
    group by album_key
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
    elif preset == "365d":
        first_day = local_today - timedelta(days=364)
    elif preset == "week":
        first_day = local_today - timedelta(days=(local_today.weekday() - 4) % 7)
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


def _delta_t_seconds(year: int) -> float:
    if year < 1920:
        t = year - 1900
        return (
            -2.79
            + 1.494119 * t
            - 0.0598939 * t**2
            + 0.0061966 * t**3
            - 0.000197 * t**4
        )
    if year < 1941:
        t = year - 1920
        return 21.20 + 0.84493 * t - 0.0761 * t**2 + 0.0020936 * t**3
    if year < 1961:
        t = year - 1950
        return 29.07 + 0.407 * t - t**2 / 233 + t**3 / 2547
    if year < 1986:
        t = year - 1975
        return 45.45 + 1.067 * t - t**2 / 260 - t**3 / 718
    if year < 2005:
        t = year - 2000
        return (
            63.86
            + 0.3345 * t
            - 0.060374 * t**2
            + 0.0017275 * t**3
            + 0.000651814 * t**4
            + 0.00002373599 * t**5
        )
    if year < 2050:
        t = year - 2000
        return 62.92 + 0.32217 * t + 0.005589 * t**2
    if year < 2150:
        t = (year - 1820) / 100
        return -20 + 32 * t**2 - 0.5628 * (2150 - year)
    t = (year - 1820) / 100
    return -20 + 32 * t**2


def _astronomical_season_event(year: int, event: int) -> datetime:
    # Meeus's seasonal-event approximation is corrected from dynamical time to UTC.
    if year >= 2000:
        t = (year - 2000) / 1000
        coefficients = (
            (2451623.80984, 365242.37404, 0.05169, -0.00411, -0.00057),
            (2451716.56767, 365241.62603, 0.00325, 0.00888, -0.00030),
            (2451810.21715, 365242.01767, -0.11575, 0.00337, 0.00078),
            (2451900.05952, 365242.74049, -0.06223, -0.00823, 0.00032),
        )
    else:
        t = year / 1000
        coefficients = (
            (1721139.29189, 365242.13740, 0.06134, 0.00111, -0.00071),
            (1721233.25401, 365241.72562, -0.05323, 0.00907, 0.00025),
            (1721325.70455, 365242.49558, -0.11677, -0.00297, 0.00074),
            (1721414.39987, 365242.88257, -0.00769, -0.00933, -0.00006),
        )

    a0, a1, a2, a3, a4 = coefficients[event]
    jde0 = a0 + a1 * t + a2 * t**2 + a3 * t**3 + a4 * t**4
    century = (jde0 - 2451545) / 36525
    amplitudes = (
        485,
        203,
        199,
        182,
        156,
        136,
        77,
        74,
        70,
        58,
        52,
        50,
        45,
        44,
        29,
        18,
        17,
        16,
        14,
        12,
        12,
        12,
        9,
        8,
    )
    phases = (
        324.96,
        337.23,
        342.08,
        27.85,
        73.14,
        171.31,
        222.54,
        296.72,
        243.58,
        119.81,
        297.17,
        21.02,
        247.54,
        325.15,
        60.93,
        155.12,
        288.79,
        198.04,
        199.76,
        95.39,
        287.11,
        320.81,
        227.73,
        15.45,
    )
    rates = (
        1934.136,
        32964.467,
        20.186,
        445267.112,
        45036.886,
        22518.443,
        65928.934,
        3034.906,
        9037.513,
        33718.147,
        150.678,
        2281.226,
        29929.562,
        31555.956,
        4443.417,
        67555.328,
        4562.452,
        62894.029,
        31436.921,
        14577.848,
        31931.756,
        34777.259,
        1222.114,
        16859.074,
    )
    periodic_sum = sum(
        amplitude * cos(radians(phase + rate * century))
        for amplitude, phase, rate in zip(amplitudes, phases, rates, strict=True)
    )
    w = 35999.373 * century - 2.47
    delta_lambda = 1 + 0.0334 * cos(radians(w)) + 0.0007 * cos(radians(2 * w))
    jde = jde0 + 0.00001 * periodic_sum / delta_lambda
    julian_date_utc = jde - _delta_t_seconds(year) / 86400
    timestamp = (julian_date_utc - 2440587.5) * 86400
    return datetime.fromtimestamp(timestamp, tz=UTC)


def _season_windows(
    min_year: int,
    max_year: int,
    timezone_name: str,
) -> list[tuple[datetime, datetime, date, str]]:
    timezone = ZoneInfo(timezone_name)
    windows: list[tuple[datetime, datetime, date, str]] = []
    for year in range(min_year, max_year + 2):
        boundaries = (
            _astronomical_season_event(year - 1, 3),
            _astronomical_season_event(year, 0),
            _astronomical_season_event(year, 1),
            _astronomical_season_event(year, 2),
            _astronomical_season_event(year, 3),
        )
        labels = (
            f"Verano {year - 1}/{str(year)[-2:]}",
            f"Otoño {year}",
            f"Invierno {year}",
            f"Primavera {year}",
        )
        for index in range(4):
            start = boundaries[index]
            end = boundaries[index + 1]
            start_day = start.astimezone(timezone).date()
            windows.append((start, end, start_day, labels[index]))
    return windows


def get_comparison_ranges(
    today: date,
    timezone_name: str,
) -> dict[str, dict[str, DateRange]]:
    timezone = ZoneInfo(timezone_name)
    tomorrow = today + timedelta(days=1)
    current_month_start = today.replace(day=1)
    previous_month_start = current_month_start - timedelta(days=1)
    previous_month_start = previous_month_start.replace(day=1)
    previous_month_days = calendar.monthrange(
        previous_month_start.year, previous_month_start.month
    )[1]
    previous_month_end = previous_month_start + timedelta(
        days=min(today.day, previous_month_days)
    )
    previous_year_day = min(
        today.day,
        calendar.monthrange(today.year - 1, today.month)[1],
    )
    previous_year_end = date(today.year - 1, today.month, previous_year_day) + timedelta(
        days=1
    )

    def bounds(start: date, end: date) -> DateRange:
        return DateRange(
            start=datetime.combine(start, time.min, tzinfo=timezone),
            end_exclusive=datetime.combine(end, time.min, tzinfo=timezone),
        )

    return {
        "month": {
            "current": bounds(current_month_start, tomorrow),
            "previous": bounds(previous_month_start, previous_month_end),
        },
        "year": {
            "current": bounds(date(today.year, 1, 1), tomorrow),
            "previous": bounds(date(today.year - 1, 1, 1), previous_year_end),
        },
    }


def _range_totals(
    cursor: Cursor[Any],
    date_range: DateRange,
    timezone_name: str,
) -> dict[str, int]:
    base, params = _base_ctes(date_range)
    cursor.execute(
        base
        + """
select count(distinct p.id) as plays,
       count(distinct ta.artist_id) as artists,
       count(distinct (t.title_key, t.artist_keys)) as tracks,
       count(distinct timezone(%s, p.played_at)::date) as active_days
from filtered_plays as p
join track_groups as t on t.track_id = p.track_id
left join public.track_artists as ta on ta.track_id = p.track_id
""",
        (*params, timezone_name),
    )
    return cursor.fetchone()


def get_comparisons(
    cursor: Cursor[Any],
    timezone_name: str,
    *,
    today: date | None = None,
) -> dict[str, Any]:
    local_today = today or datetime.now(ZoneInfo(timezone_name)).date()
    ranges = get_comparison_ranges(local_today, timezone_name)
    comparisons: dict[str, Any] = {}
    for period, period_ranges in ranges.items():
        current_range = period_ranges["current"]
        previous_range = period_ranges["previous"]
        current = _range_totals(cursor, current_range, timezone_name)
        previous = _range_totals(cursor, previous_range, timezone_name)
        current_days = (
            current_range.end_exclusive.date() - current_range.start.date()
        ).days
        previous_days = (
            previous_range.end_exclusive.date() - previous_range.start.date()
        ).days
        current["average_plays_per_day"] = round(
            current["plays"] / current_days, 2
        ) if current_days else 0
        previous["average_plays_per_day"] = round(
            previous["plays"] / previous_days, 2
        ) if previous_days else 0
        comparisons[period] = {
            "current": current,
            "previous": previous,
            "current_days": current_days,
            "previous_days": previous_days,
            "plays_change_percent": _change_percent(
                current["plays"], previous["plays"]
            ),
            "daily_average_change_percent": _change_percent(
                current["average_plays_per_day"],
                previous["average_plays_per_day"],
            ),
        }
    return comparisons


def _change_percent(current: float, previous: float) -> float | None:
    if not previous:
        return None
    return round((current - previous) * 100 / previous, 1)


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


def _rollup_day_bounds(
    date_range: DateRange | None,
) -> tuple[str, tuple[date, ...]]:
    if date_range is None:
        return "", ()
    return "day >= %s and day < %s", (
        date_range.start.date(),
        date_range.end_exclusive.date(),
    )


def _week_start_sql(local_timestamp: str) -> str:
    return (
        f"(date_trunc('week', {local_timestamp} - interval '4 days') "
        "+ interval '4 days')::date"
    )


def get_summary(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
) -> dict[str, Any]:
    if date_range is None:
        day_start = day_end = None
        start_at = end_at = None
    else:
        day_start = date_range.start.date()
        day_end = date_range.end_exclusive.date()
        start_at = date_range.start
        end_at = date_range.end_exclusive
    day_condition, day_params = _rollup_day_bounds(date_range)
    rollup_totals: dict[str, Any] | None = None
    if date_range is None:
        cursor.execute(
            """
select total_plays, unique_tracks, unique_artists, unique_albums,
       active_days, first_play, last_play,
       discovery_plays as _discovery_plays,
       top10_artist_plays as _top10_artist_plays,
       single_track_artists as _single_track_artists,
       median_plays_per_active_day as _median_plays_per_active_day
from public.stats_rollup_totals
where singleton_id = 1
"""
        )
        summary = cursor.fetchone()
        rollup_totals = {
            "discovery_plays": summary.pop("_discovery_plays"),
            "top10_artist_plays": summary.pop("_top10_artist_plays"),
            "single_track_artists": summary.pop("_single_track_artists"),
            "median_plays_per_active_day": summary.pop(
                "_median_plays_per_active_day"
            ),
        }
    else:
        cursor.execute(
            """
with bounds as (
    select %s::date as day_start, %s::date as day_end,
           %s::timestamptz as start_at, %s::timestamptz as end_at
),
play_totals as (
    select coalesce(sum(d.plays), 0)::bigint as total_plays,
           count(*)::bigint as active_days
    from public.daily_total as d
    cross join bounds as b
    where (b.day_start is null or d.day >= b.day_start)
      and (b.day_end is null or d.day < b.day_end)
),
track_totals as (
    select count(distinct d.group_id)::bigint as unique_tracks
    from public.daily_group as d
    cross join bounds as b
    where (b.day_start is null or d.day >= b.day_start)
      and (b.day_end is null or d.day < b.day_end)
),
artist_totals as (
    select count(distinct d.artist_id)::bigint as unique_artists
    from public.daily_artist as d
    cross join bounds as b
    where (b.day_start is null or d.day >= b.day_start)
      and (b.day_end is null or d.day < b.day_end)
),
album_totals as (
    select count(distinct d.album_key)::bigint as unique_albums
    from public.daily_album as d
    cross join bounds as b
    where (b.day_start is null or d.day >= b.day_start)
      and (b.day_end is null or d.day < b.day_end)
),
play_extents as (
    select min(p.played_at) as first_play, max(p.played_at) as last_play
    from public.plays as p
    cross join bounds as b
    where (b.start_at is null or p.played_at >= b.start_at)
      and (b.end_at is null or p.played_at < b.end_at)
)
select pt.total_plays, tt.unique_tracks, art.unique_artists,
       al.unique_albums, pt.active_days, pe.first_play, pe.last_play
from play_totals as pt
cross join track_totals as tt
cross join artist_totals as art
cross join album_totals as al
cross join play_extents as pe
""",
            (day_start, day_end, start_at, end_at),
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
    if rollup_totals is None:
        cursor.execute(
            f"""
select coalesce(sum(plays), 0)::bigint as discovery_plays
from public.daily_discovery
{'where ' + day_condition if day_condition else ''}
""",
            day_params,
        )
        rollup_totals = {"discovery_plays": cursor.fetchone()["discovery_plays"]}
    summary["discovery_plays"] = rollup_totals["discovery_plays"]
    summary["repeat_artist_plays"] = max(total_plays - summary["discovery_plays"], 0)
    summary["discovery_share_percent"] = (
        round(summary["discovery_plays"] * 100 / total_plays, 1)
        if total_plays
        else 0
    )
    if date_range is None:
        summary["top10_artist_plays"] = rollup_totals["top10_artist_plays"]
    else:
        cursor.execute(
            """
with bounds as (
    select %s::date as day_start, %s::date as day_end,
           %s::timestamptz as start_at, %s::timestamptz as end_at
),
artist_totals as (
    select d.artist_id, sum(d.plays)::bigint as plays
    from public.daily_artist as d
    cross join bounds as b
    where (b.day_start is null or d.day >= b.day_start)
      and (b.day_end is null or d.day < b.day_end)
    group by d.artist_id
),
top_artists as (
    select artist_id
    from artist_totals
    order by plays desc, artist_id
    limit 10
)
select coalesce(sum(dg.plays), 0)::bigint as top10_artist_plays
from public.daily_group as dg
join public.track_group as track_group on track_group.id = dg.group_id
cross join bounds as b
where (b.day_start is null or dg.day >= b.day_start)
  and (b.day_end is null or dg.day < b.day_end)
  and track_group.artist_keys && array(
      select artist.name_key
      from top_artists as top
      join public.artists as artist on artist.id = top.artist_id
  )
""",
            (
                day_start,
                day_end,
                start_at,
                end_at,
            ),
        )
        summary["top10_artist_plays"] = cursor.fetchone()["top10_artist_plays"]
    summary["top10_artist_share_percent"] = (
        round(summary["top10_artist_plays"] * 100 / total_plays, 1)
        if total_plays
        else 0
    )
    if date_range is None:
        summary["single_track_artists"] = rollup_totals[
            "single_track_artists"
        ]
    else:
        cursor.execute(
            """
with artist_track_counts as (
    select d.artist_id, count(distinct d.group_id) as tracks
    from public.daily_artist_group as d
    where (%s::date is null or d.day >= %s)
      and (%s::date is null or d.day < %s)
    group by d.artist_id
)
select count(*) filter (where tracks = 1) as single_track_artists
from artist_track_counts
""",
            (day_start, day_start, day_end, day_end),
        )
        summary["single_track_artists"] = cursor.fetchone()["single_track_artists"]

    if rollup_totals is not None and date_range is None:
        summary["median_plays_per_active_day"] = round(
            float(rollup_totals["median_plays_per_active_day"]), 2
        )
    else:
        cursor.execute(
            f"""
select percentile_cont(0.5) within group (order by plays)
           as median_plays_per_active_day
from public.daily_total
{'where ' + day_condition if day_condition else ''}
""",
            day_params,
        )
        median = cursor.fetchone()["median_plays_per_active_day"]
        summary["median_plays_per_active_day"] = round(float(median), 2) if median else 0

    cursor.execute(
        f"""
select day, plays
from public.daily_total
{'where ' + day_condition if day_condition else ''}
order by plays desc, day desc
limit 1
""",
        day_params,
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
    search_term: str = "",
) -> list[dict[str, Any]]:
    search_key = name_key(search_term.strip()) if search_term else ""
    if search_key and entity != "artist":
        raise ValueError("La búsqueda solo está disponible para artistas.")
    day_condition, day_params = _rollup_day_bounds(date_range)
    if date_range is None:
        if entity == "artist":
            if metric not in {"plays", "active_days", "tracks", "albums"}:
                raise ValueError("Métrica no compatible con el ranking de artistas.")
            if role not in {"all", "primary", "featuring"}:
                raise ValueError("Rol no compatible con el ranking de artistas.")
            selected_role = role
            search_condition = (
                "and position(%s in a.name_key) > 0" if search_key else ""
            )
            search_params = (search_key,) if search_key else ()
            cursor.execute(
                f"""
select a.name, {('null::text' if role == 'all' else 'totals.role')} as role,
       totals.plays, totals.active_days, totals.tracks, totals.albums,
       totals.{metric} as rank_value
from public.total_artist as totals
join public.artists as a on a.id = totals.artist_id
where totals.role = %s {search_condition}
order by rank_value desc, a.name_key {', totals.role' if role != 'all' else ''}
limit %s
offset %s
""",
                (selected_role, *search_params, limit, offset),
            )
        elif entity == "track":
            if metric not in {"plays", "active_days"}:
                raise ValueError("Métrica no compatible con el ranking de canciones.")
            cursor.execute(
                f"""
select g.title, g.artist_names as artists,
       totals.plays, totals.active_days,
       totals.{metric} as rank_value
from public.total_group as totals
join public.track_group as g on g.id = totals.group_id
order by rank_value desc, lower(g.title), g.artist_keys
limit %s
offset %s
""",
                (limit, offset),
            )
        else:
            if metric not in {"plays", "active_days"}:
                raise ValueError("Métrica no compatible con el ranking de álbumes.")
            cursor.execute(
                f"""
with {_ALBUM_ARTIST_CTES}
select totals.album_name as album, an.artists, totals.plays,
       totals.active_days, totals.tracks,
       totals.{metric} as rank_value
from public.total_album as totals
left join album_artist_names as an on an.album_key = totals.album_key
order by rank_value desc, totals.album_key
limit %s
offset %s
""",
                (limit, offset),
            )
        return list(cursor.fetchall())

    if entity == "artist":
        if metric not in {"plays", "active_days", "tracks", "albums"}:
            raise ValueError("Métrica no compatible con el ranking de artistas.")
        role_condition = "and role = %s" if role != "all" else ""
        role_select = "role" if role != "all" else "null::text"
        role_group = ", role" if role != "all" else ""
        role_order = ", role" if role != "all" else ""
        role_params = (role,) if role != "all" else ()
        search_condition = (
            "and position(%s in a.name_key) > 0" if search_key else ""
        )
        search_params = (search_key,) if search_key else ()
        rank_expression = {
            "plays": "ap.plays",
            "active_days": "ap.active_days",
            "tracks": "coalesce(at.tracks, 0)",
            "albums": "coalesce(aa.albums, 0)",
        }[metric]
        cursor.execute(
            f"""
with artist_plays as (
    select artist_id, {role_select} as role,
           sum(plays)::bigint as plays, count(distinct day)::bigint as active_days
    from public.daily_artist
    where true {'and ' + day_condition if day_condition else ''}
    {role_condition}
    group by artist_id {role_group}
),
artist_tracks as (
    select artist_id, {role_select} as role,
           count(distinct group_id)::bigint as tracks
    from public.daily_artist_group
    where true {'and ' + day_condition if day_condition else ''}
    {role_condition}
    group by artist_id {role_group}
),
artist_albums as (
    select artist_id, {role_select} as role,
           count(distinct album_key)::bigint as albums
    from public.daily_artist_album
    where true {'and ' + day_condition if day_condition else ''}
    {role_condition}
    group by artist_id {role_group}
)
select a.name, ap.role, ap.plays, ap.active_days,
       coalesce(at.tracks, 0) as tracks,
       coalesce(aa.albums, 0) as albums,
       {rank_expression} as rank_value
from artist_plays as ap
join public.artists as a on a.id = ap.artist_id
left join artist_tracks as at
  on at.artist_id = ap.artist_id and at.role is not distinct from ap.role
left join artist_albums as aa
  on aa.artist_id = ap.artist_id and aa.role is not distinct from ap.role
where true {search_condition}
group by a.id, a.name, a.name_key, ap.role, ap.plays, ap.active_days,
         at.tracks, aa.albums
order by rank_value desc, name_key {role_order}
limit %s
offset %s
""",
            (
                *day_params,
                *role_params,
                *day_params,
                *role_params,
                *day_params,
                *role_params,
                *search_params,
                limit,
                offset,
            ),
        )
    elif entity == "track":
        if metric not in {"plays", "active_days"}:
            raise ValueError("Métrica no compatible con el ranking de canciones.")
        cursor.execute(
            f"""
with track_metrics as (
    select min(d.title) as title, g.artist_names as artists,
           g.title_key, g.artist_keys,
           sum(d.plays)::bigint as plays,
           count(distinct d.day)::bigint as active_days
    from public.daily_group as d
    join public.track_group as g on g.id = d.group_id
    where true {'and ' + day_condition if day_condition else ''}
    group by g.title_key, g.artist_keys, g.artist_names
)
select title, artists, plays, active_days, {metric} as rank_value
from track_metrics
order by rank_value desc, lower(title), artist_keys
limit %s
offset %s
""",
            (*day_params, limit, offset),
        )
    else:
        if metric not in {"plays", "active_days"}:
            raise ValueError("Métrica no compatible con el ranking de álbumes.")
        cursor.execute(
            f"""
with {_ALBUM_ARTIST_CTES},
album_metrics as (
    select min(d.album_name) as album, d.album_key,
           sum(d.plays)::bigint as plays,
           count(distinct d.day)::bigint as active_days
    from public.daily_album as d
    {'where ' + day_condition.replace('day', 'd.day') if day_condition else ''}
    group by d.album_key
),
album_track_metrics as (
    select album_key, count(distinct group_id)::bigint as tracks
    from public.daily_album_group
    {'where ' + day_condition if day_condition else ''}
    group by album_key
)
select am.album, an.artists, am.plays, am.active_days,
       coalesce(album_tracks.tracks, 0) as tracks,
       am.{metric} as rank_value
from album_metrics as am
left join album_artist_names as an on an.album_key = am.album_key
left join album_track_metrics as album_tracks
  on album_tracks.album_key = am.album_key
order by rank_value desc, am.album_key
limit %s
offset %s
""",
            (*day_params, *day_params, limit, offset),
        )
    return list(cursor.fetchall())


def _get_artist_achievements(
    cursor: Cursor[Any],
    artist_id: int,
    timezone_name: str,
) -> dict[str, Any]:
    local_today = datetime.now(ZoneInfo(timezone_name)).date()
    current_ranges = {
        period: resolve_date_range(period, None, None, timezone_name, today=local_today)
        for period in ("week", "month", "year")
    }
    periods = [
        (
            period,
            date_range.start.date(),
            date_range.end_exclusive.date(),
        )
        for period, date_range in current_ranges.items()
        if date_range is not None
    ]
    period_values = ", ".join(
        ["(%s::text, %s::date, %s::date)"] * len(periods)
    )
    period_params = tuple(value for row in periods for value in row)

    cursor.execute(
        f"""
with current_periods(period, start_day, end_day) as (
    values {period_values}
),
rank_inputs as (
    select 'all_time'::text as period, artist_id, plays
    from public.total_artist
    where role = 'all'
    union all
    select current_periods.period, daily_artist.artist_id,
           sum(daily_artist.plays)::bigint as plays
    from current_periods
    join public.daily_artist
      on daily_artist.day >= current_periods.start_day
     and daily_artist.day < current_periods.end_day
    group by current_periods.period, daily_artist.artist_id
),
ranked as (
    select rank_inputs.period, rank_inputs.artist_id,
           row_number() over (
               partition by rank_inputs.period
               order by rank_inputs.plays desc, artists.name_key
           ) as position
    from rank_inputs
    join public.artists on artists.id = rank_inputs.artist_id
)
select period, position
from ranked
where artist_id = %s
""",
        (*period_params, artist_id),
    )
    current_ranks = {row["period"]: row["position"] for row in cursor.fetchall()}

    current_period_starts = {
        period: date_range.start.date()
        for period, date_range in current_ranges.items()
        if date_range is not None
    }
    cursor.execute(
        """
select period, period_start, top_artist_plays as plays
from public.period_report
where top_artist_id = %s
  and period in ('week', 'month', 'year')
  and (
      (period = 'week' and period_start < %s)
      or (period = 'month' and period_start < %s)
      or (period = 'year' and period_start < %s)
  )
order by period, period_start desc
""",
        (
            artist_id,
            current_period_starts["week"],
            current_period_starts["month"],
            current_period_starts["year"],
        ),
    )
    leader_rows = list(cursor.fetchall())
    period_leader_wins = {
        period: {
            "count": sum(row["period"] == period for row in leader_rows),
            "periods": [
                {"start": row["period_start"], "plays": row["plays"]}
                for row in leader_rows
                if row["period"] == period
            ],
        }
        for period in ("week", "month", "year")
    }

    cursor.execute(
        """
select report.period, report.period_start,
       report.top_group_title as title,
       track_group.artist_names as artists,
       report.top_group_plays as plays
from public.period_report as report
join public.track_group
  on track_group.id = report.top_group_id
where report.period in ('month', 'year')
  and (
      (report.period = 'month' and report.period_start < %s)
      or (report.period = 'year' and report.period_start < %s)
  )
  and exists (
      select 1
      from public.track_group_map
      join public.track_artists
        on track_artists.track_id = track_group_map.track_id
      where track_group_map.group_id = report.top_group_id
        and track_artists.artist_id = %s
  )
order by report.period, report.period_start desc
""",
        (
            current_period_starts["month"],
            current_period_starts["year"],
            artist_id,
        ),
    )
    top_track_win_rows = list(cursor.fetchall())
    top_track_wins = {
        period: {
            "count": sum(row["period"] == period for row in top_track_win_rows),
            "periods": [
                {
                    "start": row["period_start"],
                    "title": row["title"],
                    "artists": row["artists"],
                    "plays": row["plays"],
                }
                for row in top_track_win_rows
                if row["period"] == period
            ],
        }
        for period in ("month", "year")
    }

    current_year_start = date(local_today.year, 1, 1)
    cursor.execute(
        """
with annual_artist_plays as (
    select extract(year from daily_artist.day)::int as year,
           daily_artist.artist_id,
           sum(daily_artist.plays)::bigint as plays
    from public.daily_artist
    where daily_artist.day < %s
    group by extract(year from daily_artist.day)::int, daily_artist.artist_id
),
ranked as (
    select annual_artist_plays.year, annual_artist_plays.artist_id,
           annual_artist_plays.plays,
           row_number() over (
               partition by annual_artist_plays.year
               order by annual_artist_plays.plays desc, artists.name_key
           ) as position
    from annual_artist_plays
    join public.artists on artists.id = annual_artist_plays.artist_id
)
select year, position, plays
from ranked
where artist_id = %s
order by year desc
""",
        (current_year_start, artist_id),
    )
    yearly_artist_ranks = list(cursor.fetchall())

    cursor.execute(
        """
with annual_track_plays as (
    select extract(year from daily_group.day)::int as year,
           daily_group.group_id,
           min(daily_group.title) as title,
           track_group.artist_names as artists,
           track_group.artist_keys,
           sum(daily_group.plays)::bigint as plays
    from public.daily_group
    join public.track_group on track_group.id = daily_group.group_id
    where daily_group.day < %s
    group by extract(year from daily_group.day)::int, daily_group.group_id,
             track_group.artist_names, track_group.artist_keys
),
ranked as (
    select annual_track_plays.year, annual_track_plays.group_id,
           annual_track_plays.title, annual_track_plays.artists,
           annual_track_plays.artist_keys, annual_track_plays.plays,
           row_number() over (
               partition by annual_track_plays.year
               order by annual_track_plays.plays desc,
                        lower(annual_track_plays.title),
                        annual_track_plays.artist_keys
           ) as position
    from annual_track_plays
)
select ranked.year, ranked.position, ranked.title, ranked.artists, ranked.plays
from ranked
where ranked.position <= 100
  and exists (
      select 1
      from public.track_group_map
      join public.track_artists
        on track_artists.track_id = track_group_map.track_id
      where track_group_map.group_id = ranked.group_id
        and track_artists.artist_id = %s
  )
order by ranked.year desc, ranked.position
""",
        (current_year_start, artist_id),
    )
    yearly_track_ranks = list(cursor.fetchall())

    cursor.execute(
        """
with ranked_tracks as (
    select totals.group_id, track_group.title,
           track_group.artist_names as artists,
           totals.plays,
           row_number() over (
               order by totals.plays desc, lower(track_group.title),
                        track_group.artist_keys
           ) as position
    from public.total_group as totals
    join public.track_group on track_group.id = totals.group_id
)
select position, title, artists, plays
from ranked_tracks
where (position <= 200 or plays >= 50)
  and exists (
      select 1
      from public.track_group
      join public.track_group_map
        on track_group_map.group_id = track_group.id
      join public.track_artists
        on track_artists.track_id = track_group_map.track_id
      where track_group.id = ranked_tracks.group_id
        and track_artists.artist_id = %s
  )
order by position
""",
        (artist_id,),
    )
    artist_ranked_tracks = list(cursor.fetchall())

    yearly_artist_counts = {
        f"top_{threshold}": sum(
            row["position"] <= threshold for row in yearly_artist_ranks
        )
        for threshold in (5, 10, 50, 100)
    }
    yearly_track_counts = {
        f"top_{threshold}": sum(
            row["position"] <= threshold for row in yearly_track_ranks
        )
        for threshold in (5, 10, 50, 100)
    }
    all_time_track_counts = {
        f"top_{threshold}": sum(
            row["position"] <= threshold for row in artist_ranked_tracks
        )
        for threshold in (5, 10, 50, 100, 200)
    }
    certification_tracks = [
        row for row in artist_ranked_tracks if row["plays"] >= 50
    ]
    certifications = {
        "gold": sum(row["plays"] >= 50 for row in certification_tracks),
        "platinum": sum(row["plays"] >= 75 for row in certification_tracks),
        "diamond": sum(row["plays"] >= 100 for row in certification_tracks),
        "tracks": certification_tracks,
    }

    return {
        "current_ranks": current_ranks,
        "period_leader_wins": period_leader_wins,
        "top_track_wins": top_track_wins,
        "yearly_artist_ranks": yearly_artist_ranks,
        "yearly_artist_counts": yearly_artist_counts,
        "yearly_track_ranks": yearly_track_ranks,
        "yearly_track_counts": yearly_track_counts,
        "all_time_track_ranks": [
            row for row in artist_ranked_tracks if row["position"] <= 200
        ],
        "all_time_track_counts": all_time_track_counts,
        "certifications": certifications,
        "certification_thresholds": {
            "gold": 50,
            "platinum": 75,
            "diamond": 100,
        },
    }


def get_artist_profile(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    artist_name: str,
    timezone_name: str,
    limit: int = 20,
) -> dict[str, Any]:
    base, params = _base_ctes(date_range)
    key = name_key(artist_name)
    cursor.execute(
        base
        + """
, artist_match as (
    select id, name
    from public.artists
    where name_key = %s
),
artist_profile as (
    select am.id as artist_id,
           am.name,
           count(distinct p.id) as plays,
           count(distinct timezone(%s, p.played_at)::date) as active_days,
           count(distinct (t.title_key, t.artist_keys)) as tracks,
           count(distinct nullif(lower(btrim(t.album)), '')) as albums,
           min(p.played_at) as first_play,
           max(p.played_at) as last_play
    from artist_match as am
    join public.track_artists as ta on ta.artist_id = am.id
    join filtered_plays as p on p.track_id = ta.track_id
    join track_groups as t on t.track_id = p.track_id
    group by am.id, am.name
)
select * from artist_profile
""",
        (*params, key, timezone_name),
    )
    profile = cursor.fetchone()
    if not profile:
        return {
            "name": artist_name,
            "plays": 0,
            "active_days": 0,
            "tracks": 0,
            "albums": 0,
            "first_play": None,
            "last_play": None,
            "top_tracks": [],
            "top_albums": [],
            "recent": [],
        }

    cursor.execute(
        base
        + """
, artist_match as (
    select id from public.artists where name_key = %s
)
select min(t.title) as title, t.artist_names as artists,
       count(*) as plays,
       count(distinct timezone(%s, p.played_at)::date) as active_days
from filtered_plays as p
join track_groups as t on t.track_id = p.track_id
join public.track_artists as ta on ta.track_id = p.track_id
join artist_match as am on am.id = ta.artist_id
group by t.title_key, t.artist_keys, t.artist_names
order by plays desc, lower(min(t.title)), t.artist_keys
limit %s
""",
        (*params, key, timezone_name, limit),
    )
    top_tracks = list(cursor.fetchall())
    cursor.execute(
        base
        + """
, artist_match as (
    select id from public.artists where name_key = %s
)
select min(t.album) as album,
       count(*) as plays,
       count(distinct timezone(%s, p.played_at)::date) as active_days,
       count(distinct (t.title_key, t.artist_keys)) as tracks
from filtered_plays as p
join track_groups as t on t.track_id = p.track_id
join public.track_artists as ta on ta.track_id = p.track_id
join artist_match as am on am.id = ta.artist_id
where t.album is not null and btrim(t.album) <> ''
group by lower(btrim(t.album))
order by plays desc, lower(min(t.album))
limit %s
""",
        (*params, key, timezone_name, limit),
    )
    top_albums = list(cursor.fetchall())
    cursor.execute(
        base
        + """
, artist_match as (
    select id from public.artists where name_key = %s
)
select p.played_at, t.title, t.album, t.artist_names as artists
from filtered_plays as p
join track_groups as t on t.track_id = p.track_id
join public.track_artists as ta on ta.track_id = p.track_id
join artist_match as am on am.id = ta.artist_id
order by p.played_at desc, p.id desc
limit %s
""",
        (*params, key, limit),
    )
    recent = list(cursor.fetchall())
    profile_artist_id = int(profile.pop("artist_id"))
    profile["achievements"] = _get_artist_achievements(
        cursor,
        profile_artist_id,
        timezone_name,
    )
    return {
        **profile,
        "top_tracks": top_tracks,
        "top_albums": top_albums,
        "recent": recent,
    }


def get_track_profile(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    title: str,
    artists: list[str],
    timezone_name: str,
    limit: int = 20,
) -> dict[str, Any]:
    base, params = _base_ctes(date_range)
    artist_keys = sorted(name_key(artist) for artist in artists if name_key(artist))
    cursor.execute(
        base
        + """
, matching_tracks as (
    select * from track_groups
    where lower(btrim(title)) = lower(btrim(%s))
      and (%s::text[] = array[]::text[] or artist_keys = %s::text[])
)
select min(mt.title) as title,
       mt.artist_names as artists,
       min(mt.album) as album,
       count(distinct p.id) as plays,
       count(distinct timezone(%s, p.played_at)::date) as active_days,
       min(p.played_at) as first_play,
       max(p.played_at) as last_play
from filtered_plays as p
join matching_tracks as mt on mt.track_id = p.track_id
group by mt.artist_keys, mt.artist_names
order by plays desc
limit 1
""",
        (*params, title, artist_keys, artist_keys, timezone_name),
    )
    profile = cursor.fetchone()
    if not profile:
        return {
            "title": title,
            "artists": artists,
            "album": None,
            "plays": 0,
            "active_days": 0,
            "first_play": None,
            "last_play": None,
            "achievements": {
                "current_ranks": {"all_time": None, "year": None},
                "top_song_wins": {
                    "month": {"count": 0, "periods": []},
                    "year": {"count": 0, "periods": []},
                },
            },
            "recent": [],
        }

    cursor.execute(
        base
        + """
, matching_tracks as (
    select * from track_groups
    where lower(btrim(title)) = lower(btrim(%s))
      and (%s::text[] = array[]::text[] or artist_keys = %s::text[])
)
select p.played_at, mt.album, mt.artist_names as artists
from filtered_plays as p
join matching_tracks as mt on mt.track_id = p.track_id
order by p.played_at desc, p.id desc
limit %s
""",
        (*params, title, artist_keys, artist_keys, limit),
    )
    recent = list(cursor.fetchall())
    resolved_artist_keys = sorted(
        name_key(artist) for artist in profile["artists"] if name_key(artist)
    )
    local_today = datetime.now(ZoneInfo(timezone_name)).date()
    current_month_start = local_today.replace(day=1)
    current_year_start = local_today.replace(month=1, day=1)
    cursor.execute(
        """
with matching_groups as (
    select id from public.track_group
    where title_key = lower(btrim(%s))
      and artist_keys = %s::text[]
),
ranked_all_time as (
    select totals.group_id,
           row_number() over (
               order by totals.plays desc, lower(track_group.title),
                        track_group.artist_keys
           ) as position
    from public.total_group as totals
    join public.track_group on track_group.id = totals.group_id
),
year_group_plays as (
    select daily_group.group_id, sum(daily_group.plays)::bigint as plays
    from public.daily_group
    where daily_group.day >= %s and daily_group.day < %s
    group by daily_group.group_id
),
ranked_year as (
    select year_group_plays.group_id,
           row_number() over (
               order by year_group_plays.plays desc,
                        lower(track_group.title), track_group.artist_keys
           ) as position
    from year_group_plays
    join public.track_group on track_group.id = year_group_plays.group_id
)
select
    (select position from ranked_all_time
     join matching_groups on matching_groups.id = ranked_all_time.group_id)
        as all_time,
    (select position from ranked_year
     join matching_groups on matching_groups.id = ranked_year.group_id)
        as year
""",
        (
            profile["title"],
            resolved_artist_keys,
            current_year_start,
            local_today + timedelta(days=1),
        ),
    )
    ranks = cursor.fetchone() or {"all_time": None, "year": None}

    cursor.execute(
        """
select period, period_start, top_group_plays as plays
from public.period_report
where top_group_id = (
    select id from public.track_group
    where title_key = lower(btrim(%s))
      and artist_keys = %s::text[]
)
  and (
      (period = 'month' and period_start < %s)
      or (period = 'year' and period_start < %s)
  )
order by period, period_start desc
""",
        (profile["title"], resolved_artist_keys, current_month_start, current_year_start),
    )
    win_rows = list(cursor.fetchall())
    top_song_wins = {
        period: {
            "count": sum(row["period"] == period for row in win_rows),
            "periods": [
                {"start": row["period_start"], "plays": row["plays"]}
                for row in win_rows
                if row["period"] == period
            ],
        }
        for period in ("month", "year")
    }
    return {
        **profile,
        "achievements": {
            "current_ranks": ranks,
            "top_song_wins": top_song_wins,
        },
        "recent": recent,
    }


def get_album_profile(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    album_name: str,
    timezone_name: str,
    limit: int = 20,
) -> dict[str, Any]:
    base, params = _base_ctes(date_range)
    cursor.execute(
        base
        + """
, matching_tracks as (
    select * from track_groups
    where lower(btrim(album)) = lower(btrim(%s))
),
album_artist_track_counts as (
    select ta.artist_id, a.name,
           count(distinct lower(btrim(mt.title))) as track_count
    from matching_tracks as mt
    join public.track_artists as ta
      on ta.track_id = mt.track_id and ta.role = 'primary'
    join public.artists as a on a.id = ta.artist_id
    group by ta.artist_id, a.name
),
album_artist_ranked as (
    select name,
           rank() over (order by track_count desc) as artist_rank
    from album_artist_track_counts
),
album_artists as (
    select array_agg(name order by name) as artists
    from album_artist_ranked
    where artist_rank = 1
)
select min(mt.album) as album,
       count(distinct p.id) as plays,
       count(distinct timezone(%s, p.played_at)::date) as active_days,
       count(distinct (mt.title_key, mt.artist_keys)) as tracks,
       coalesce((select artists from album_artists), array[]::text[]) as artists,
       min(p.played_at) as first_play,
       max(p.played_at) as last_play
from filtered_plays as p
join matching_tracks as mt on mt.track_id = p.track_id
group by lower(btrim(mt.album))
""",
        (*params, album_name, timezone_name),
    )
    profile = cursor.fetchone()
    if not profile:
        return {
            "album": album_name,
            "plays": 0,
            "active_days": 0,
            "tracks": 0,
            "artists": [],
            "first_play": None,
            "last_play": None,
            "top_tracks": [],
            "recent": [],
        }

    cursor.execute(
        base
        + """
, matching_tracks as (
    select * from track_groups
    where lower(btrim(album)) = lower(btrim(%s))
)
select min(mt.title) as title, mt.artist_names as artists,
       count(*) as plays,
       count(distinct timezone(%s, p.played_at)::date) as active_days
from filtered_plays as p
join matching_tracks as mt on mt.track_id = p.track_id
group by mt.title_key, mt.artist_keys, mt.artist_names
order by plays desc, lower(min(mt.title)), mt.artist_keys
limit %s
""",
        (*params, album_name, timezone_name, limit),
    )
    top_tracks = list(cursor.fetchall())
    cursor.execute(
        base
        + """
, matching_tracks as (
    select * from track_groups
    where lower(btrim(album)) = lower(btrim(%s))
)
select p.played_at, mt.title, mt.artist_names as artists
from filtered_plays as p
join matching_tracks as mt on mt.track_id = p.track_id
order by p.played_at desc, p.id desc
limit %s
""",
        (*params, album_name, limit),
    )
    return {
        **profile,
        "top_tracks": top_tracks,
        "recent": list(cursor.fetchall()),
    }


def get_period_reports(
    cursor: Cursor[Any],
    timezone_name: str,
    period: ReportPeriod,
    limit: int,
    offset: int = 0,
) -> list[dict[str, Any]]:
    if period != "season":
        cursor.execute(
            """
select pr.period_start,
       case when pr.period = 'quarter' then
           case extract(month from pr.period_start)::int
               when 1 then 'Invierno'
               when 4 then 'Primavera'
               when 7 then 'Verano'
               when 10 then 'Otoño'
           end || ' ' || extract(year from pr.period_start)::int::text
           else null::text
       end as period_label,
       pr.plays, pr.active_days, pr.artists, pr.tracks, pr.albums,
       artist.name as top_artist, pr.top_artist_plays,
       pr.top_group_title as top_track,
       track_group.artist_names as top_track_artists,
       pr.top_group_plays as top_track_plays,
       pr.top_album_name as top_album,
       pr.top_album_plays
from public.period_report as pr
left join public.artists as artist on artist.id = pr.top_artist_id
left join public.track_group as track_group
  on track_group.id = pr.top_group_id
where pr.period = %s
order by pr.period_start desc
limit %s
offset %s
""",
            (period, limit, offset),
        )
        return list(cursor.fetchall())

    base, params = _base_ctes(None)
    if period == "season":
        cursor.execute(
            """
select min(extract(year from timezone(%s, played_at)))::int as min_year,
       max(extract(year from timezone(%s, played_at)))::int as max_year
from public.plays
""",
            (timezone_name, timezone_name),
        )
        year_bounds = cursor.fetchone()
        if not year_bounds or year_bounds["min_year"] is None:
            return []
        windows = _season_windows(
            int(year_bounds["min_year"]),
            int(year_bounds["max_year"]),
            timezone_name,
        )
        values_sql = ", ".join(
            ["(%s::timestamptz, %s::timestamptz, %s::date, %s::text)"]
            * len(windows)
        )
        window_params = tuple(value for window in windows for value in window)
        period_cte = f"""
, season_windows(start_at, end_at, period_start, period_label) as (
    values {values_sql}
),
period_plays as (
    select p.id, p.played_at, p.track_id,
           timezone(%s, p.played_at)::date as local_day,
           sw.period_start, sw.period_label
    from filtered_plays as p
    join season_windows as sw
      on p.played_at >= sw.start_at and p.played_at < sw.end_at
)
"""
        query_params = (*params, *window_params, timezone_name, limit, offset)
    elif period == "week":
        period_cte = f"""
, period_plays as (
    select p.id, p.played_at, p.track_id,
           timezone(%s, p.played_at)::date as local_day,
           {_week_start_sql("timezone(%s, p.played_at)")} as period_start,
           null::text as period_label
    from filtered_plays as p
)
"""
        query_params = (*params, timezone_name, timezone_name, limit, offset)
    elif period == "quarter":
        period_cte = """
, period_dates as (
    select p.id, p.played_at, p.track_id,
           timezone(%s, p.played_at)::date as local_day,
           date_trunc(%s, timezone(%s, p.played_at))::date as period_start
    from filtered_plays as p
),
period_plays as (
    select pd.*,
           case extract(month from pd.period_start)::int
               when 1 then 'Invierno'
               when 4 then 'Primavera'
               when 7 then 'Verano'
               when 10 then 'Otoño'
           end || ' ' || extract(year from pd.period_start)::int::text
               as period_label
    from period_dates as pd
)
"""
        query_params = (*params, timezone_name, period, timezone_name, limit, offset)
    else:
        period_cte = """
, period_plays as (
    select p.id, p.played_at, p.track_id,
           timezone(%s, p.played_at)::date as local_day,
           date_trunc(%s, timezone(%s, p.played_at))::date as period_start,
           null::text as period_label
    from filtered_plays as p
)
"""
        query_params = (*params, timezone_name, period, timezone_name, limit, offset)

    cursor.execute(
        base
        + period_cte
        + """
,
period_stats as (
    select pp.period_start, pp.period_label,
           count(distinct pp.id) as plays,
           count(distinct pp.local_day) as active_days,
           count(distinct ta.artist_id) as artists,
           count(distinct (t.title_key, t.artist_keys)) as tracks,
           count(distinct nullif(lower(btrim(t.album)), '')) as albums
    from period_plays as pp
    join track_groups as t on t.track_id = pp.track_id
    left join public.track_artists as ta on ta.track_id = pp.track_id
    group by pp.period_start, pp.period_label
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
select ps.period_start, ps.period_label, ps.plays, ps.active_days,
       ps.artists, ps.tracks,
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
offset %s
""",
        query_params,
    )
    return list(cursor.fetchall())


def get_period_leader_wins(
    cursor: Cursor[Any],
    timezone_name: str,
    period: LeaderPeriod,
) -> list[dict[str, Any]]:
    if period == "week":
        today = datetime.now(ZoneInfo(timezone_name)).date()
        current_period_start = today - timedelta(days=(today.weekday() - 4) % 7)
    else:
        current_period_start = datetime.now(ZoneInfo(timezone_name)).date().replace(day=1)
    cursor.execute(
        """
with completed_periods as (
    select period_start, top_artist_id
    from public.period_report
    where period = %s
      and period_start < %s
      and top_artist_id is not null
),
period_count as (
    select count(*)::bigint as periods_with_plays
    from completed_periods
)
select a.id as artist_id, a.name,
       count(*) as periods_as_top_artist,
       min(cp.period_start) as first_period,
       max(cp.period_start) as last_period,
       pc.periods_with_plays
from completed_periods as cp
join public.artists as a on a.id = cp.top_artist_id
cross join period_count as pc
group by a.id, a.name, a.name_key, pc.periods_with_plays
order by periods_as_top_artist desc, a.name_key
""",
        (period, current_period_start),
    )
    return list(cursor.fetchall())


def get_timeline(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
    unit: TimelineUnit,
) -> list[dict[str, Any]]:
    day_condition, day_params = _rollup_day_bounds(date_range)
    if unit == "week":
        period_start = (
            "(date_trunc('week', d.day::timestamp - interval '4 days') "
            "+ interval '4 days')::date"
        )
    elif unit == "day":
        period_start = "d.day"
    else:
        period_start = f"date_trunc('{unit}', d.day::timestamp)::date"
    cursor.execute(
        f"""
with period_days as (
    select d.day, {period_start} as period
    from public.daily_total as d
    {'where ' + day_condition.replace('day', 'd.day') if day_condition else ''}
),
play_metrics as (
    select pd.period, sum(dt.plays)::bigint as plays
    from period_days as pd
    join public.daily_total as dt on dt.day = pd.day
    group by pd.period
),
artist_metrics as (
    select pd.period, count(distinct da.artist_id)::bigint as artists
    from period_days as pd
    join public.daily_artist as da on da.day = pd.day
    group by pd.period
),
track_metrics as (
    select pd.period, count(distinct dg.group_id)::bigint as tracks
    from period_days as pd
    join public.daily_group as dg on dg.day = pd.day
    group by pd.period
),
album_metrics as (
    select pd.period, count(distinct da.album_key)::bigint as albums
    from period_days as pd
    join public.daily_album as da on da.day = pd.day
    group by pd.period
)
select pm.period, pm.plays,
       coalesce(am.artists, 0) as artists,
       coalesce(tm.tracks, 0) as tracks,
       coalesce(alm.albums, 0) as albums
from play_metrics as pm
left join artist_metrics as am using (period)
left join track_metrics as tm using (period)
left join album_metrics as alm using (period)
order by pm.period
""",
        day_params,
    )
    return list(cursor.fetchall())


def get_activity(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
) -> dict[str, Any]:
    day_condition, day_params = _rollup_day_bounds(date_range)
    day_filter = f"where {day_condition}" if day_condition else ""
    cursor.execute(
        f"""
select hour::int as hour, sum(plays)::bigint as plays
from public.daily_hour
{day_filter}
group by hour
order by hour
""",
        day_params,
    )
    by_hour = list(cursor.fetchall())
    cursor.execute(
        f"""
select extract(isodow from day)::int as weekday, sum(plays)::bigint as plays
from public.daily_total
{day_filter}
group by weekday
order by weekday
""",
        day_params,
    )
    by_weekday = list(cursor.fetchall())
    cursor.execute(
        f"""
select extract(isodow from day)::int as weekday, hour::int as hour,
       sum(plays)::bigint as plays
from public.daily_hour
{day_filter}
group by weekday, hour
order by weekday, hour
""",
        day_params,
    )
    heatmap = list(cursor.fetchall())
    cursor.execute(
        f"""
select case when extract(isodow from day) >= 6
            then 'fin_de_semana' else 'entre_semana' end
           as day_type,
       sum(plays)::bigint as plays,
       count(*) as active_days,
       round(avg(plays)::numeric, 2)::double precision
           as average_plays_per_active_day
from public.daily_total
{day_filter}
group by day_type
order by day_type
""",
        day_params,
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
    day_condition, day_params = _rollup_day_bounds(date_range)
    day_filter = f"where {day_condition}" if day_condition else ""
    queries = {
        "day": """
select day as period, plays
from public.daily_total
{day_filter}
order by plays desc, period desc
limit 1
""",
        "month": """
select date_trunc('month', day::timestamp)::date as period,
       sum(plays)::bigint as plays
from public.daily_total
{day_filter}
group by period
order by plays desc, period desc
limit 1
""",
        "year": """
select date_trunc('year', day::timestamp)::date as period,
       sum(plays)::bigint as plays
from public.daily_total
{day_filter}
group by period
order by plays desc, period desc
limit 1
""",
        "hour": """
select hour::int as period, sum(plays)::bigint as plays
from public.daily_hour
{day_filter}
group by period
order by plays desc, period
limit 1
""",
        "weekday": """
select extract(isodow from day)::int as period,
       sum(plays)::bigint as plays
from public.daily_total
{day_filter}
group by period
order by plays desc, period
limit 1
""",
        "most_artists_day": """
select day as period, count(distinct artist_id)::bigint as artists
from public.daily_artist
{day_filter}
group by day
order by artists desc, period desc
limit 1
""",
    }
    records: dict[str, Any] = {}
    for key, query in queries.items():
        cursor.execute(query.format(day_filter=day_filter), day_params)
        records[key] = cursor.fetchone()
    return records


def get_yearly_recap(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
) -> list[dict[str, Any]]:
    if date_range is None:
        cursor.execute(
            """
select extract(year from pr.period_start)::int as year,
       pr.plays, pr.active_days, pr.tracks, pr.artists, pr.albums,
       artist.name as top_artist, pr.top_artist_plays,
       pr.top_group_title as top_track,
       track_group.artist_names as top_track_artists,
       pr.top_group_plays as top_track_plays,
       pr.top_album_name as top_album,
       pr.top_album_plays
from public.period_report as pr
left join public.artists as artist on artist.id = pr.top_artist_id
left join public.track_group as track_group
  on track_group.id = pr.top_group_id
where pr.period = 'year'
order by pr.period_start desc
"""
        )
        return list(cursor.fetchall())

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


def get_yearly_highlights(
    cursor: Cursor[Any],
    date_range: DateRange,
) -> dict[str, Any]:
    year_start = date_range.start.date()
    year_end = date_range.end_exclusive.date()
    previous_year_start = date(year_start.year - 1, 1, 1)

    cursor.execute(
        """
with artist_first_plays as (
    select artist_id, min(day) as first_day
    from public.daily_artist
    group by artist_id
),
year_artist_plays as (
    select artist_id, sum(plays)::bigint as plays
    from public.daily_artist
    where day >= %s and day < %s
    group by artist_id
)
select artist.name, year_plays.plays, first_plays.first_day
from year_artist_plays as year_plays
join artist_first_plays as first_plays using (artist_id)
join public.artists as artist on artist.id = year_plays.artist_id
where first_plays.first_day >= %s and first_plays.first_day < %s
order by year_plays.plays desc, artist.name_key
limit 5
""",
        (year_start, year_end, year_start, year_end),
    )
    new_artists = list(cursor.fetchall())

    cursor.execute(
        """
with artist_years as (
    select artist_id,
           sum(plays) filter (
               where day >= %s and day < %s
           )::bigint as previous_plays,
           sum(plays) filter (
               where day >= %s and day < %s
           )::bigint as current_plays
    from public.daily_artist
    where day >= %s and day < %s
    group by artist_id
),
growth_metrics as (
    select artist.name, artist.name_key,
           years.current_plays as plays,
           years.previous_plays,
           (years.current_plays - years.previous_plays)::bigint as increase,
           round(
               (years.current_plays - years.previous_plays)::numeric * 100
               / years.previous_plays,
               1
           ) as growth_percent
    from artist_years as years
    join public.artists as artist on artist.id = years.artist_id
    where years.previous_plays > 0
      and years.current_plays > years.previous_plays
),
ranked_growth as (
    select *,
           row_number() over (
               order by increase desc, plays desc, name_key
           ) as absolute_rank,
           row_number() over (
               order by growth_percent desc, increase desc, plays desc, name_key
           ) as percentage_rank
    from growth_metrics
)
select name, plays, previous_plays, increase, growth_percent,
       absolute_rank, percentage_rank
from ranked_growth
where absolute_rank <= 5 or percentage_rank = 1
order by absolute_rank, percentage_rank
""",
        (
            previous_year_start,
            year_start,
            year_start,
            year_end,
            previous_year_start,
            year_end,
        ),
    )
    growth_rows = list(cursor.fetchall())
    growing_artists = [
        {key: row[key] for key in row if key not in {"absolute_rank", "percentage_rank"}}
        for row in growth_rows
        if row["absolute_rank"] <= 5
    ]
    top_growth_percent = next(
        (
            {
                key: row[key]
                for key in row
                if key not in {"absolute_rank", "percentage_rank"}
            }
            for row in growth_rows
            if row["percentage_rank"] == 1
        ),
        None,
    )

    cursor.execute(
        """
with first_track_plays as (
    select group_id, min(day) as first_day
    from public.daily_group
    group by group_id
),
year_track_plays as (
    select group_id, sum(plays)::bigint as plays
    from public.daily_group
    where day >= %s and day < %s
    group by group_id
)
select track_group.title, track_group.artist_names as artists,
       year_plays.plays, first_plays.first_day
from year_track_plays as year_plays
join first_track_plays as first_plays using (group_id)
join public.track_group on track_group.id = year_plays.group_id
where first_plays.first_day >= %s and first_plays.first_day < %s
order by year_plays.plays desc, lower(track_group.title),
         track_group.artist_keys
limit 5
""",
        (year_start, year_end, year_start, year_end),
    )
    new_tracks = list(cursor.fetchall())

    cursor.execute(
        """
with year_track_plays as (
    select group_id, sum(plays)::bigint as plays
    from public.daily_group
    where day >= %s and day < %s
    group by group_id
),
title_words as (
    select distinct year_plays.group_id, year_plays.plays,
           lower(word.value) as word
    from year_track_plays as year_plays
    join public.track_group as track_group
      on track_group.id = year_plays.group_id
    cross join lateral regexp_split_to_table(
        track_group.title,
        '[^[:alnum:]]+'
    ) as word(value)
    where char_length(word.value) >= 3
      and lower(word.value) not in (
          'about', 'after', 'again', 'and', 'con', 'del', 'ella', 'feat',
          'from', 'into', 'las', 'los', 'para', 'pero', 'por', 'que',
          'remix', 'sobre', 'the', 'una', 'uno', 'with'
      )
)
select word, count(*)::bigint as tracks, sum(plays)::bigint as plays
from title_words
group by word
order by tracks desc, plays desc, word
limit 5
""",
        (year_start, year_end),
    )
    title_words = list(cursor.fetchall())

    cursor.execute(
        """
with first_listen as (
    select p.played_at, track_group.title, track_group.artist_names
    from public.plays as p
    join public.track_group_map as mapping on mapping.track_id = p.track_id
    join public.track_group
      on track_group.id = mapping.group_id
    where p.played_at >= %s and p.played_at < %s
    order by p.played_at, p.id
    limit 1
),
last_listen as (
    select p.played_at, track_group.title, track_group.artist_names
    from public.plays as p
    join public.track_group_map as mapping on mapping.track_id = p.track_id
    join public.track_group
      on track_group.id = mapping.group_id
    where p.played_at >= %s and p.played_at < %s
    order by p.played_at desc, p.id desc
    limit 1
),
peak_month as (
    select date_trunc('month', day::timestamp)::date as month,
           sum(plays)::bigint as plays
    from public.daily_total
    where day >= %s and day < %s
    group by 1
    order by plays desc, month
    limit 1
),
peak_hour as (
    select hour, sum(plays)::bigint as plays
    from public.daily_hour
    where day >= %s and day < %s
    group by hour
    order by plays desc, hour
    limit 1
),
peak_weekday as (
    select extract(isodow from day)::int as weekday,
           sum(plays)::bigint as plays
    from public.daily_total
    where day >= %s and day < %s
    group by 1
    order by plays desc, weekday
    limit 1
),
streak_groups as (
    select day, day - row_number() over (order by day)::int as streak_group
    from public.daily_total
    where day >= %s and day < %s
),
streaks as (
    select count(*)::bigint as days
    from streak_groups
    group by streak_group
),
peak_day as (
    select day, plays
    from public.daily_total
    where day >= %s and day < %s
    order by plays desc, day
    limit 1
)
select
    (select played_at from first_listen) as first_play,
    (select title from first_listen) as first_track,
    (select artist_names from first_listen) as first_artists,
    (select played_at from last_listen) as last_play,
    (select title from last_listen) as last_track,
    (select artist_names from last_listen) as last_artists,
    (select day from peak_day) as peak_day,
    (select plays from peak_day) as peak_day_plays,
    (select month from peak_month) as peak_month,
    (select plays from peak_month) as peak_month_plays,
    (select hour from peak_hour) as peak_hour,
    (select plays from peak_hour) as peak_hour_plays,
    (select weekday from peak_weekday) as peak_weekday,
    (select plays from peak_weekday) as peak_weekday_plays,
    coalesce((select max(days) from streaks), 0)::bigint as longest_streak
""",
        (
            date_range.start,
            date_range.end_exclusive,
            date_range.start,
            date_range.end_exclusive,
            year_start,
            year_end,
            year_start,
            year_end,
            year_start,
            year_end,
            year_start,
            year_end,
            year_start,
            year_end,
        ),
    )
    moments = cursor.fetchone()
    return {
        "year": year_start.year,
        "new_artists": new_artists,
        "growing_artists": growing_artists,
        "top_growth_percent": top_growth_percent,
        "new_tracks": new_tracks,
        "title_words": title_words,
        "moments": moments,
    }


def get_new_artists(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
) -> list[dict[str, Any]]:
    day_condition, day_params = _rollup_day_bounds(date_range)
    cursor.execute(
        f"""
with artist_first_plays as (
    select artist_id, min(day) as first_day
    from public.daily_artist
    group by artist_id
)
select date_trunc('month', first_day::timestamp)::date as month,
       count(*) as artists
from artist_first_plays
{'where ' + day_condition.replace('day', 'first_day') if day_condition else ''}
group by month
order by month
""",
        day_params,
    )
    return list(cursor.fetchall())


def get_streaks(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
) -> dict[str, Any]:
    day_condition, day_params = _rollup_day_bounds(date_range)
    day_filter = f"where {day_condition}" if day_condition else ""
    cursor.execute(
        f"""
with active_days as (
    select day from public.daily_total {day_filter}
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
        day_params,
    )
    longest = cursor.fetchone()
    cursor.execute(
        f"""
select array_agg(day order by day) as days
from public.daily_total
{day_filter}
""",
        day_params,
    )
    active_days = cursor.fetchone()["days"] or []
    longest["active_days"] = len(active_days)
    if date_range:
        first_day = date_range.start.date()
        last_day = date_range.end_exclusive.date() - timedelta(days=1)
    elif active_days:
        first_day = active_days[0]
        last_day = active_days[-1]
    else:
        first_day = last_day = None
    if first_day is not None and last_day is not None:
        calendar_days = max((last_day - first_day).days + 1, 0)
        gaps = [
            (current - previous).days - 1
            for previous, current in pairwise(active_days)
        ]
        if active_days:
            gaps.extend(
                (
                    max((active_days[0] - first_day).days, 0),
                    max((last_day - active_days[-1]).days, 0),
                )
            )
        elif calendar_days:
            gaps.append(calendar_days)
        longest["inactive_days"] = max(calendar_days - len(active_days), 0)
        longest["longest_inactive_days"] = max(gaps, default=0)
    else:
        longest["inactive_days"] = 0
        longest["longest_inactive_days"] = 0
    cursor.execute(
        f"""
with artist_days as (
    select artist_id, day
    from public.daily_artist
    {day_filter}
    group by artist_id, day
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
        day_params,
    )
    return {"overall": longest, "by_artist": list(cursor.fetchall())}


def get_obsessions(
    cursor: Cursor[Any],
    timezone_name: str,
    limit: int,
    period: ObsessionsPeriod = "day",
    *,
    today: date | None = None,
) -> list[dict[str, Any]]:
    if period == "day":
        date_range = resolve_date_range(
            "today",
            None,
            None,
            timezone_name,
            today=today,
        )
        _, day_params = _rollup_day_bounds(date_range)
        cursor.execute(
            """
select min(d.title) as title,
       g.artist_names as artists,
       sum(d.plays)::bigint as plays,
       d.day as start_day,
       d.day as end_day
from public.daily_group as d
join public.track_group as g on g.id = d.group_id
where d.day = %s
group by d.day, g.title_key, g.artist_keys, g.artist_names
order by plays desc, lower(min(d.title)), g.artist_keys
limit %s
""",
            (day_params[0], limit),
        )
        return list(cursor.fetchall())

    window_days: dict[ObsessionsPeriod, int] = {
        "7d": 7,
        "30d": 30,
        "365d": 365,
    }
    days = window_days[period]
    cursor.execute(
        f"""
with window_totals as (
    select d.group_id,
           d.day as end_day,
           sum(d.plays) over (
               partition by d.group_id
               order by d.day::timestamp
               range between interval '{days - 1} days' preceding
                     and current row
           )::bigint as plays
    from public.daily_group as d
),
ranked_windows as (
    select group_id,
           end_day - {days - 1} as start_day,
           end_day,
           plays,
           row_number() over (
               partition by group_id
               order by plays desc, end_day desc
           ) as window_rank
    from window_totals
)
select g.title,
       g.artist_names as artists,
       best.plays,
       best.start_day,
       best.end_day
from ranked_windows as best
join public.track_group as g on g.id = best.group_id
where best.window_rank = 1
order by best.plays desc, lower(g.title), g.artist_keys
limit %s
""",
        (limit,),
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
    pairs = list(cursor.fetchall())
    cursor.execute(
        base
        + """
, artist_partners as (
    select distinct ta1.artist_id, ta2.artist_id as partner_id
    from filtered_plays as p
    join public.track_artists as ta1 on ta1.track_id = p.track_id
    join public.track_artists as ta2
      on ta2.track_id = ta1.track_id and ta2.artist_id <> ta1.artist_id
)
select a.name, count(distinct ap.partner_id) as collaborators
from artist_partners as ap
join public.artists as a on a.id = ap.artist_id
group by a.id, a.name, a.name_key
order by collaborators desc, a.name_key
limit %s
""",
        (*params, limit),
    )
    connected = list(cursor.fetchall())
    cursor.execute(
        base
        + """
, artist_roles as (
    select ta.artist_id,
           count(distinct p.id) filter (where ta.role = 'primary') as primary_plays,
           count(distinct p.id) filter (where ta.role = 'featuring') as featuring_plays
    from filtered_plays as p
    join public.track_artists as ta on ta.track_id = p.track_id
    group by ta.artist_id
)
select a.name, ar.featuring_plays
from artist_roles as ar
join public.artists as a on a.id = ar.artist_id
where ar.primary_plays = 0 and ar.featuring_plays > 0
order by ar.featuring_plays desc, a.name_key
limit %s
""",
        (*params, limit),
    )
    featuring_only = list(cursor.fetchall())
    return {
        "top_featurings": featured,
        "top_pairs": pairs,
        "most_connected": connected,
        "featuring_only": featuring_only,
    }


def _session_ctes(
    date_range: DateRange | None,
    gap_minutes: int,
) -> tuple[str, tuple[datetime | int, ...]]:
    base, params = _base_ctes(date_range)
    return (
        base
        + """
, ordered_plays as (
    select p.id, p.played_at,
           lag(p.played_at) over (order by p.played_at, p.id) as previous_play
    from filtered_plays as p
),
session_markers as (
    select id, played_at,
           sum(
               case
                   when previous_play is null
                     or played_at - previous_play >= (%s * interval '1 minute')
                   then 1 else 0
               end
           ) over (order by played_at, id) as session_id
    from ordered_plays
),
sessions as (
    select session_id, min(played_at) as started_at,
           max(played_at) as ended_at, count(*) as plays,
           extract(epoch from max(played_at) - min(played_at))::bigint
               as span_seconds
    from session_markers
    group by session_id
)
""",
        (*params, gap_minutes),
    )


def get_sessions(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
    gap_minutes: int = 30,
) -> dict[str, Any]:
    if date_range is None and gap_minutes == 30:
        cursor.execute(
            """
select count(*) as sessions,
       coalesce(round(avg(plays)::numeric, 2), 0)::double precision
           as average_plays,
       coalesce(max(plays), 0) as longest_plays
from public.play_session
"""
        )
        summary = cursor.fetchone()
        cursor.execute(
            """
select started_at, ended_at, plays, span_seconds
from public.play_session
order by span_seconds desc, plays desc, started_at
limit 1
"""
        )
        summary["longest"] = cursor.fetchone()
        cursor.execute(
            """
select extract(hour from timezone(%s, started_at))::int as hour,
       count(*) as sessions
from public.play_session
group by hour
order by sessions desc, hour
""",
            (timezone_name,),
        )
        summary["start_hours"] = list(cursor.fetchall())
        return summary

    sessions_ctes, params = _session_ctes(date_range, gap_minutes)
    cursor.execute(
        sessions_ctes
        + """
select count(*) as sessions,
       coalesce(round(avg(plays)::numeric, 2), 0)::double precision
           as average_plays,
       coalesce(max(plays), 0) as longest_plays
from sessions
""",
        params,
    )
    summary = cursor.fetchone()
    cursor.execute(
        sessions_ctes
        + """
select started_at, ended_at, plays, span_seconds
from sessions
order by span_seconds desc, plays desc, started_at
limit 1
""",
        params,
    )
    summary["longest"] = cursor.fetchone()
    cursor.execute(
        sessions_ctes
        + """
select extract(hour from timezone(%s, started_at))::int as hour,
       count(*) as sessions
from sessions
group by hour
order by sessions desc, hour
""",
        (*params, timezone_name),
    )
    summary["start_hours"] = list(cursor.fetchall())
    return summary


def get_artist_lifecycle(
    cursor: Cursor[Any],
    timezone_name: str,
    comeback_gap_days: int = 30,
    limit: int = 100,
) -> list[dict[str, Any]]:
    cursor.execute(
        """
with artist_days as (
    select artist_id, day
    from public.daily_artist
    group by artist_id, day
),
artist_gaps as (
    select artist_id, day,
           day - lag(day) over (
               partition by artist_id order by day
           ) as gap_days
    from artist_days
),
artist_lifecycle as (
    select artist_id, min(day) as first_day, max(day) as last_day,
           count(*) filter (where gap_days >= %s) as comebacks,
           max(day) filter (where gap_days >= %s) as latest_comeback
    from artist_gaps
    group by artist_id
)
select a.name, al.first_day, al.last_day,
       (%s::date - al.last_day) as days_since_last,
       al.comebacks, al.latest_comeback
from artist_lifecycle as al
join public.artists as a on a.id = al.artist_id
order by al.comebacks desc, al.last_day desc, a.name_key
limit %s
""",
        (
            comeback_gap_days,
            comeback_gap_days,
            datetime.now(ZoneInfo(timezone_name)).date(),
            limit,
        ),
    )
    return list(cursor.fetchall())


def get_inactive_artists(
    cursor: Cursor[Any],
    timezone_name: str,
    inactive_days: int = 90,
    limit: int = 50,
) -> list[dict[str, Any]]:
    cursor.execute(
        """
with artist_last_plays as (
    select artist_id, max(day) as last_day
    from public.daily_artist
    group by artist_id
)
select a.name, alp.last_day,
       %s::date - alp.last_day as days_since_last
from artist_last_plays as alp
join public.artists as a on a.id = alp.artist_id
where alp.last_day <= %s::date - %s
order by alp.last_day, a.name_key
limit %s
""",
        (
            datetime.now(ZoneInfo(timezone_name)).date(),
            datetime.now(ZoneInfo(timezone_name)).date(),
            inactive_days,
            limit,
        ),
    )
    return list(cursor.fetchall())


def get_artist_marathons(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    base, params = _base_ctes(date_range)
    cursor.execute(
        base
        + """
, ordered_plays as (
    select p.id, p.track_id, p.played_at,
           row_number() over (order by p.played_at, p.id) as play_number
    from filtered_plays as p
),
artist_plays as (
    select op.id, op.played_at, op.play_number,
           ta.artist_id, a.name, t.title_key, t.artist_keys
    from ordered_plays as op
    join public.track_artists as ta on ta.track_id = op.track_id
    join public.artists as a on a.id = ta.artist_id
    join track_groups as t on t.track_id = op.track_id
),
artist_runs as (
    select *,
           play_number - row_number() over (
               partition by artist_id order by play_number
           ) as run_id
    from artist_plays
)
select name as artist, count(*) as scrobbles,
       count(distinct (title_key, artist_keys)) as tracks,
       min(played_at) as started_at, max(played_at) as ended_at
from artist_runs
group by artist_id, name, run_id
having count(*) > 1
order by scrobbles desc, tracks desc, started_at
limit %s
""",
        (*params, limit),
    )
    return list(cursor.fetchall())


def get_milestones(cursor: Cursor[Any]) -> dict[str, Any]:
    base, params = _base_ctes(None)
    cursor.execute(
        base
        + """
select p.played_at, t.title, t.artist_names as artists
from filtered_plays as p
join track_groups as t on t.track_id = p.track_id
order by p.played_at, p.id
offset 9999
limit 1
""",
        params,
    )
    play_10000 = cursor.fetchone()
    cursor.execute(
        """
with artist_ordered_plays as (
    select a.id as artist_id, a.name, a.name_key, p.played_at,
           row_number() over (
               partition by a.id order by p.played_at, p.id
           ) as listen_number
    from public.plays as p
    join public.track_artists as ta on ta.track_id = p.track_id
    join public.artists as a on a.id = ta.artist_id
),
artist_hundredth_plays as (
    select artist_id, name, name_key,
           min(played_at) filter (where listen_number = 1) as first_play,
           min(played_at) filter (where listen_number = 100) as hundredth_play
    from artist_ordered_plays
    group by artist_id, name, name_key
)
select name, first_play, hundredth_play,
       extract(epoch from hundredth_play - first_play)::bigint
           as time_to_100_seconds
from artist_hundredth_plays
where hundredth_play is not null
order by time_to_100_seconds, name_key
limit 20
"""
    )
    return {
        "play_10000": play_10000,
        "artists_to_100": list(cursor.fetchall()),
    }


def get_enrichment_stats(
    cursor: Cursor[Any],
    date_range: DateRange | None,
) -> dict[str, Any]:
    base, params = _base_ctes(date_range)

    cursor.execute(
        base
        + """
select count(distinct te.track_id) as tracks_with_duration,
       count(distinct te.track_id) filter (where te.duration_ms is not null) as duration_tracks,
       coalesce(round(avg(te.duration_ms)), 0)::bigint as average_duration_ms,
       coalesce(max(te.duration_ms), 0) as longest_duration_ms,
       coalesce(min(te.duration_ms), 0) as shortest_duration_ms
from filtered_plays as p
join public.track_enrichment as te on te.track_id = p.track_id
where te.duration_ms is not null
""",
        params,
    )
    duration = cursor.fetchone()

    cursor.execute(
        base
        + """
select (te.release_year / 10 * 10) as decade,
       count(distinct p.id) as plays,
       count(distinct te.track_id) as tracks
from filtered_plays as p
join public.track_enrichment as te on te.track_id = p.track_id
where te.release_year is not null
group by decade
order by plays desc, decade
""",
        params,
    )
    decades = list(cursor.fetchall())

    cursor.execute(
        base
        + """
select tt.tag,
       count(distinct p.id) as plays,
       count(distinct tt.track_id) as tracks,
       max(tt.source_count) as source_count
from filtered_plays as p
join public.track_tags as tt on tt.track_id = p.track_id
group by tt.tag
order by plays desc, tt.tag
limit 30
""",
        params,
    )
    genres = list(cursor.fetchall())

    cursor.execute(
        base
        + """
select ae.area,
       count(distinct p.id) as plays,
       count(distinct ae.artist_id) as artists
from filtered_plays as p
join public.track_artists as ta on ta.track_id = p.track_id
join public.artist_enrichment as ae on ae.artist_id = ta.artist_id
where ae.area is not null
group by ae.area
order by plays desc, ae.area
limit 30
""",
        params,
    )
    areas = list(cursor.fetchall())

    cursor.execute(
        base
        + """
select ae.country,
       count(distinct p.id) as plays,
       count(distinct ae.artist_id) as artists
from filtered_plays as p
join public.track_artists as ta on ta.track_id = p.track_id
join public.artist_enrichment as ae on ae.artist_id = ta.artist_id
where ae.country is not null
group by ae.country
order by plays desc, ae.country
limit 30
""",
        params,
    )
    countries = list(cursor.fetchall())

    cursor.execute(
        base
        + """
select artist_tag.tag_value->>'name' as tag,
       count(distinct p.id) as plays,
       count(distinct ae.artist_id) as artists
from filtered_plays as p
join public.track_artists as ta on ta.track_id = p.track_id
join public.artist_enrichment as ae on ae.artist_id = ta.artist_id
cross join lateral jsonb_array_elements(ae.artist_tags) as artist_tag(tag_value)
where artist_tag.tag_value->>'name' is not null
group by artist_tag.tag_value->>'name'
order by plays desc, tag
limit 30
""",
        params,
    )
    artist_tags = list(cursor.fetchall())

    cursor.execute(
        base
        + """
select te.release_type,
       count(distinct p.id) as plays,
       count(distinct te.track_id) as tracks
from filtered_plays as p
join public.track_enrichment as te on te.track_id = p.track_id
where te.release_type is not null
group by te.release_type
order by plays desc, te.release_type
limit 30
""",
        params,
    )
    release_types = list(cursor.fetchall())

    return {
        "duration": duration,
        "decades": decades,
        "genres": genres,
        "areas": areas,
        "countries": countries,
        "artist_tags": artist_tags,
        "release_types": release_types,
    }


def get_data_quality(
    cursor: Cursor[Any],
    rules: Rules,
) -> dict[str, Any]:
    cursor.execute(
        """
select count(distinct t.id) as unique_tracks,
       count(distinct t.id) filter (
           where t.review_reason is not null
       ) as tracks_needing_review,
       count(distinct p.id) filter (
           where t.review_reason is not null
       ) as plays_needing_review
from public.tracks as t
left join public.plays as p on p.track_id = t.id
"""
    )
    summary = cursor.fetchone()
    cursor.execute(
        """
select t.raw_artist, array_agg(distinct a.name)
           filter (where a.id is not null) as normalized_artists
from public.tracks as t
left join public.track_artists as ta on ta.track_id = t.id
left join public.artists as a on a.id = ta.artist_id
group by t.id, t.raw_artist
"""
    )
    alias_tracks: Counter[tuple[str, str]] = Counter()
    for row in cursor.fetchall():
        normalized_keys = {
            name_key(artist) for artist in row["normalized_artists"] or []
        }
        applied_in_track: set[tuple[str, str]] = set()
        for source_artist in primary_artist_sources(row["raw_artist"], rules):
            source_key = name_key(source_artist)
            canonical = rules.aliases.get(source_key)
            if canonical and name_key(canonical) in normalized_keys:
                applied_in_track.add((source_artist, canonical))
        alias_tracks.update(applied_in_track)
    summary["alias_applied_tracks"] = sum(alias_tracks.values())
    summary["aliases_applied"] = [
        {"alias": alias, "canonical": canonical, "tracks": count}
        for (alias, canonical), count in alias_tracks.most_common()
    ]
    return summary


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
