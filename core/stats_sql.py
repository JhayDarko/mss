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
, artist_first_plays as (
    select ta.artist_id, min(p.played_at) as first_play
    from public.plays as p
    join public.track_artists as ta on ta.track_id = p.track_id
    group by ta.artist_id
)
select count(distinct p.id) as discovery_plays
from filtered_plays as p
join public.track_artists as ta on ta.track_id = p.track_id
join artist_first_plays as af
  on af.artist_id = ta.artist_id and af.first_play = p.played_at
""",
        params,
    )
    summary["discovery_plays"] = cursor.fetchone()["discovery_plays"]
    summary["repeat_artist_plays"] = max(total_plays - summary["discovery_plays"], 0)
    summary["discovery_share_percent"] = (
        round(summary["discovery_plays"] * 100 / total_plays, 1)
        if total_plays
        else 0
    )
    cursor.execute(
        base
        + """
, artist_totals as (
    select ta.artist_id, count(distinct p.id) as plays
    from filtered_plays as p
    join public.track_artists as ta on ta.track_id = p.track_id
    group by ta.artist_id
),
top_artists as (
    select artist_id
    from artist_totals
    order by plays desc, artist_id
    limit 10
)
select count(distinct p.id) as top10_artist_plays
from filtered_plays as p
join public.track_artists as ta on ta.track_id = p.track_id
join top_artists as top on top.artist_id = ta.artist_id
""",
        params,
    )
    summary["top10_artist_plays"] = cursor.fetchone()["top10_artist_plays"]
    summary["top10_artist_share_percent"] = (
        round(summary["top10_artist_plays"] * 100 / total_plays, 1)
        if total_plays
        else 0
    )
    cursor.execute(
        base
        + """
, artist_track_counts as (
    select ta.artist_id,
           count(distinct (t.title_key, t.artist_keys)) as tracks
    from filtered_plays as p
    join track_groups as t on t.track_id = p.track_id
    join public.track_artists as ta on ta.track_id = p.track_id
    group by ta.artist_id
)
select count(*) filter (where tracks = 1) as single_track_artists
from artist_track_counts
""",
        params,
    )
    summary["single_track_artists"] = cursor.fetchone()["single_track_artists"]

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
, album_artist_names as (
    select lower(btrim(t.album)) as album_key,
           array_agg(distinct artist_name order by artist_name) as artists
    from track_groups as t
    cross join lateral unnest(t.artist_names) as artists(artist_name)
    where t.album is not null and btrim(t.album) <> ''
    group by lower(btrim(t.album))
),
album_metrics as (
    select min(t.album) as album, lower(btrim(t.album)) as album_key,
           count(*) as plays,
           count(distinct timezone(%s, p.played_at)::date) as active_days,
           count(distinct (t.title_key, t.artist_keys)) as tracks
    from filtered_plays as p
    join track_groups as t on t.track_id = p.track_id
    where t.album is not null and btrim(t.album) <> ''
    group by lower(btrim(t.album))
)
select am.album, an.artists, am.plays, am.active_days, am.tracks,
       am.{metric} as rank_value
from album_metrics as am
left join album_artist_names as an on an.album_key = am.album_key
order by rank_value desc, am.album_key
limit %s
offset %s
""",
            (*params, timezone_name, limit, offset),
        )
    return list(cursor.fetchall())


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
    select am.name,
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
    return {**profile, "recent": list(cursor.fetchall())}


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
)
select min(mt.album) as album,
       count(distinct p.id) as plays,
       count(distinct timezone(%s, p.played_at)::date) as active_days,
       count(distinct (mt.title_key, mt.artist_keys)) as tracks,
       array_agg(distinct a.name order by a.name) as artists,
       min(p.played_at) as first_play,
       max(p.played_at) as last_play
from filtered_plays as p
join matching_tracks as mt on mt.track_id = p.track_id
join public.track_artists as ta on ta.track_id = mt.track_id
join public.artists as a on a.id = ta.artist_id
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
    base, params = _base_ctes(None)
    if period == "week":
        period_start = _week_start_sql("timezone(%s, p.played_at)")
        current_period_start = _week_start_sql("timezone(%s, now())")
        period_params = (timezone_name, timezone_name)
    else:
        period_start = "date_trunc(%s, timezone(%s, p.played_at))::date"
        current_period_start = "date_trunc(%s, timezone(%s, now()))::date"
        period_params = (period, timezone_name, period, timezone_name)
    cursor.execute(
        base
        + f"""
, period_plays as (
    select p.id, p.track_id,
           {period_start} as period_start
    from filtered_plays as p
),
artist_period_plays as (
    select pp.period_start, a.id as artist_id, a.name, a.name_key,
           count(distinct pp.id) as plays
    from period_plays as pp
    join public.track_artists as ta on ta.track_id = pp.track_id
    join public.artists as a on a.id = ta.artist_id
    where pp.period_start < {current_period_start}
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
        (*params, *period_params),
    )
    return list(cursor.fetchall())


def get_timeline(
    cursor: Cursor[Any],
    date_range: DateRange | None,
    timezone_name: str,
    unit: TimelineUnit,
) -> list[dict[str, Any]]:
    base, params = _base_ctes(date_range)
    if unit == "week":
        period_start = _week_start_sql("timezone(%s, p.played_at)")
        period_params = (timezone_name,)
    else:
        period_start = "date_trunc(%s, timezone(%s, p.played_at))::date"
        period_params = (unit, timezone_name)
    cursor.execute(
        base
        + f"""
select {period_start} as period,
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
        (*params, *period_params),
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
, active_days as (
    select distinct timezone(%s, p.played_at)::date as day
    from filtered_plays as p
)
select array_agg(day order by day) as days
from active_days
""",
        (*params, timezone_name),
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
    timezone_name: str,
    limit: int,
    period: ObsessionsPeriod = "day",
    *,
    today: date | None = None,
) -> list[dict[str, Any]]:
    range_preset: RangePreset = "today" if period == "day" else period
    date_range = resolve_date_range(
        range_preset,
        None,
        None,
        timezone_name,
        today=today,
    )
    base, params = _base_ctes(date_range)
    cursor.execute(
        base
        + """
select min(t.title) as title,
       t.artist_names as artists,
       count(*) as plays
from filtered_plays as p
join track_groups as t on t.track_id = p.track_id
group by t.title_key, t.artist_keys, t.artist_names
order by plays desc, lower(min(t.title)), t.artist_keys
limit %s
""",
        (*params, limit),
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
    select ta.artist_id, timezone(%s, p.played_at)::date as day
    from public.plays as p
    join public.track_artists as ta on ta.track_id = p.track_id
    group by ta.artist_id, day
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
       (timezone(%s, now())::date - al.last_day) as days_since_last,
       al.comebacks, al.latest_comeback
from artist_lifecycle as al
join public.artists as a on a.id = al.artist_id
order by al.comebacks desc, al.last_day desc, a.name_key
limit %s
""",
        (timezone_name, comeback_gap_days, comeback_gap_days, timezone_name, limit),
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
    select ta.artist_id,
           max(timezone(%s, p.played_at)::date) as last_day
    from public.plays as p
    join public.track_artists as ta on ta.track_id = p.track_id
    group by ta.artist_id
)
select a.name, alp.last_day,
       timezone(%s, now())::date - alp.last_day as days_since_last
from artist_last_plays as alp
join public.artists as a on a.id = alp.artist_id
where alp.last_day <= timezone(%s, now())::date - %s
order by alp.last_day, a.name_key
limit %s
""",
        (timezone_name, timezone_name, timezone_name, inactive_days, limit),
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
