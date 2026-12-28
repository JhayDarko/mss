"""Read-only report of achievement thresholds and their current rarity."""

from __future__ import annotations

import os
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from math import ceil
from pathlib import Path
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import psycopg
from psycopg.rows import dict_row

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.achievements.catalog import (
    FAMILIES,
    PENDING_CALIBRATION,
    RARITY_TARGET_BANDS,
)
from core.config import load_env_file

ARTIST_METRICS_SQL = """
with d as (
    select artist_id, day, sum(plays)::bigint as plays
    from public.daily_artist
    group by artist_id, day
),
ordered_days as (
    select artist_id, day, plays,
           row_number() over (partition by artist_id order by day) as rn,
           sum(plays) over (
               partition by artist_id order by day
               rows between unbounded preceding and current row
           ) as cumulative_plays
    from d
),
streak_groups as (
    select artist_id, day - rn::int as streak_id, count(*)::int as days
    from ordered_days
    group by artist_id, day - rn::int
),
streaks as (
    select artist_id, max(days)::int as longest_streak
    from streak_groups
    group by artist_id
),
peaks as (
    select artist_id, max(plays)::int as peak_day_plays
    from d
    group by artist_id
),
base as (
    select artist_id,
           sum(plays)::bigint as plays,
           count(*)::int as active_days,
           count(distinct date_trunc('month', day))::int as active_months,
           min(day) as first_day,
           max(day) as last_day,
           (min(day) filter (where cumulative_plays >= 100) - min(day))::int
               as days_to_100
    from ordered_days
    group by artist_id
),
per_track as (
    select artist_id, group_id, sum(plays)::bigint as plays
    from public.daily_artist_group
    group by artist_id, group_id
),
artist_tracks as (
    select artist_id, count(*)::int as tracks,
           count(*) filter (where plays >= 25)::int as hit_tracks
    from per_track
    group by artist_id
),
collaborators as (
    select played.artist_id, count(distinct other.artist_id)::int as collaborators
    from per_track as played
    join per_track as other
      on other.group_id = played.group_id
     and other.artist_id <> played.artist_id
    group by played.artist_id
),
week_wins as (
    select top_artist_id as artist_id, count(*)::int as week_wins
    from public.period_report
    where period = 'week'
      and period_start + 7 <= %s
      and top_artist_id is not null
    group by top_artist_id
),
month_wins as (
    select top_artist_id as artist_id, count(*)::int as month_wins
    from public.period_report
    where period = 'month'
      and (period_start + interval '1 month')::date <= %s
      and top_artist_id is not null
    group by top_artist_id
),
annual_artist_plays as (
    select extract(year from day)::int as year, artist_id, sum(plays) as plays
    from d
    where extract(year from day) < extract(year from %s::date)
    group by year, artist_id
),
annual_ranks as (
    select year, artist_id,
           row_number() over (
               partition by year order by plays desc, artist_id
           ) as position
    from annual_artist_plays
),
year_wins as (
    select artist_id,
           count(*) filter (where position <= 10)::int as year_top10,
           count(*) filter (where position = 1)::int as year_wins
    from annual_ranks
    group by artist_id
)
select base.artist_id, artists.name, base.plays, base.active_days,
       base.active_months, base.first_day, base.last_day, base.days_to_100,
       coalesce(streaks.longest_streak, 0) as longest_streak,
       coalesce(peaks.peak_day_plays, 0) as peak_day_plays,
       coalesce(artist_tracks.tracks, 0) as tracks,
       coalesce(artist_tracks.hit_tracks, 0) as hit_tracks,
       coalesce(collaborators.collaborators, 0) as collaborators,
       coalesce(week_wins.week_wins, 0) as week_wins,
       coalesce(month_wins.month_wins, 0) as month_wins,
       coalesce(year_wins.year_top10, 0) as year_top10,
       coalesce(year_wins.year_wins, 0) as year_wins
from base
join public.artists on artists.id = base.artist_id
left join streaks using (artist_id)
left join peaks using (artist_id)
left join artist_tracks using (artist_id)
left join collaborators using (artist_id)
left join week_wins using (artist_id)
left join month_wins using (artist_id)
left join year_wins using (artist_id)
"""

TRACK_METRICS_SQL = """
with d as (
    select group_id, day, sum(plays)::bigint as plays
    from public.daily_group
    group by group_id, day
),
ordered_days as (
    select group_id, day,
           row_number() over (partition by group_id order by day) as rn
    from d
),
streak_groups as (
    select group_id, day - rn::int as streak_id, count(*)::int as days
    from ordered_days
    group by group_id, day - rn::int
),
streaks as (
    select group_id, max(days)::int as longest_streak
    from streak_groups
    group by group_id
),
base as (
    select group_id, sum(plays)::bigint as plays, count(*)::int as active_days,
           count(distinct date_trunc('month', day))::int as active_months,
           max(plays)::int as peak_day_plays
    from d
    group by group_id
),
month_wins as (
    select top_group_id as group_id, count(*)::int as wins
    from public.period_report
    where period = 'month'
      and (period_start + interval '1 month')::date <= %s
      and top_group_id is not null
    group by top_group_id
),
annual_plays as (
    select extract(year from day)::int as year, group_id, sum(plays) as plays
    from d
    where extract(year from day) < extract(year from %s::date)
    group by year, group_id
),
annual_ranks as (
    select year, group_id,
           row_number() over (
               partition by year order by plays desc, group_id
           ) as position
    from annual_plays
),
year_wins as (
    select group_id,
           count(*) filter (where position = 1)::int as wins,
           count(*) filter (where position <= 10)::int as top_ten
    from annual_ranks
    group by group_id
)
select base.group_id, base.plays, base.active_days, base.active_months,
       base.peak_day_plays, coalesce(streaks.longest_streak, 0) as longest_streak,
       coalesce(month_wins.wins, 0) as month_wins,
       coalesce(year_wins.wins, 0) as year_wins,
       coalesce(year_wins.top_ten, 0) as year_top10
from base
left join streaks using (group_id)
left join month_wins using (group_id)
left join year_wins using (group_id)
"""

GLOBAL_METRICS_SQL = """
with daily as (
    select day, plays from public.daily_total
),
island_days as (
    select day, day - row_number() over (order by day)::int as streak_id
    from daily
),
streaks as (
    select count(*)::int as days
    from island_days
    group by streak_id
)
select
    coalesce((select sum(plays) from daily), 0)::bigint as plays,
    (select count(distinct artist_id) from public.daily_artist)::int as artists,
    (select count(distinct group_id) from public.daily_group)::int as tracks,
    (select count(*) from daily)::int as active_days,
    coalesce((select max(days) from streaks), 0)::int as longest_streak,
    coalesce((select max(plays) from daily), 0)::int as peak_day_plays,
    (select count(distinct extract(year from day)) from daily)::int as years,
    (select count(*) from public.total_artist
     where role = 'all' and plays >= 100)::int as devotees
"""

_ARTIST_METRIC_COLUMNS = {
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

_TRACK_METRIC_COLUMNS = {
    "track_certification": "plays",
    "track_streak": "longest_streak",
    "track_loop": "peak_day_plays",
    "track_longevity": "active_days",
    "track_evergreen": "active_months",
}

COMEBACK_METRICS_SQL = """
with daily as (
    select artist_id, day, sum(plays)::bigint as plays
    from public.daily_artist
    group by artist_id, day
),
gaps as (
    select artist_id, day as return_day,
           lag(day) over (partition by artist_id order by day) as previous_day
    from daily
),
qualifying_returns as (
    select gaps.artist_id, gaps.return_day
    from gaps
    where gaps.return_day - gaps.previous_day >= 180
      and (
          select coalesce(sum(next_plays.plays), 0)
          from daily as next_plays
          where next_plays.artist_id = gaps.artist_id
            and next_plays.day >= gaps.return_day
            and next_plays.day < gaps.return_day + 30
      ) >= 10
),
return_counts as (
    select artist_id, count(*)::int as comebacks
    from qualifying_returns
    group by artist_id
)
select daily_artists.artist_id, coalesce(return_counts.comebacks, 0) as comebacks
from (select distinct artist_id from daily) as daily_artists
left join return_counts using (artist_id)
"""

WEEKEND_RATIO_SQL = """
with artist_day as (
    select artist_id, day, sum(plays)::bigint as plays
    from public.daily_artist
    group by artist_id, day
),
artist_shares as (
    select artist_id,
           sum(plays) filter (where extract(isodow from day) in (6, 7)) as weekend_plays,
           sum(plays)::numeric as plays
    from artist_day
    group by artist_id
    having sum(plays) >= 50
),
global_share as (
    select sum(plays) filter (where extract(isodow from day) in (6, 7))::numeric
               / nullif(sum(plays), 0) as weekend_share
    from public.daily_total
)
select artist_shares.artist_id,
       (artist_shares.weekend_plays / artist_shares.plays)
           / nullif(global_share.weekend_share, 0) as relative_share
from artist_shares
cross join global_share
"""

DAY_SOUNDTRACK_SQL = """
with artist_day as (
    select artist_id, day, sum(plays)::bigint as plays
    from public.daily_artist
    group by artist_id, day
),
soundtrack_days as (
    select artist_day.artist_id, count(*)::int as days
    from artist_day
    join public.daily_total using (day)
    where daily_total.plays >= 30
      and artist_day.plays * 2 >= daily_total.plays
    group by artist_day.artist_id
)
select artists.artist_id, coalesce(soundtrack_days.days, 0) as days
from (select distinct artist_id from artist_day) as artists
left join soundtrack_days using (artist_id)
"""

def rarity_label(percentage: float) -> str:
    if percentage >= 30:
        return "Común"
    if percentage >= 10:
        return "Poco común"
    if percentage >= 3:
        return "Raro"
    if percentage >= 1:
        return "Épico"
    return "Legendario"


def summarize_family(
    family: Any,
    values: list[int | float],
) -> list[dict[str, Any]]:
    if not values:
        return []
    population = len(values)
    summaries = []
    for tier in family.tiers:
        if family.direction == "down":
            holders = sum(value <= tier.threshold for value in values)
        else:
            holders = sum(value >= tier.threshold for value in values)
        percentage = holders * 100 / population
        band = RARITY_TARGET_BANDS.get(tier.level)
        in_band = (
            band is None or band[0] * 100 <= percentage <= band[1] * 100
        )
        summaries.append(
            {
                "tier": tier.level,
                "threshold": tier.threshold,
                "holders": holders,
                "population": population,
                "percentage": percentage,
                "rarity": rarity_label(percentage),
                "target_band": band,
                "in_band": in_band,
            }
        )
    return summaries


def _full_years_between(start: date, end: date) -> int:
    years = end.year - start.year
    if (end.month, end.day) < (start.month, start.day):
        years -= 1
    return max(0, years)


def collect_metrics(cursor: Any, today: date) -> dict[str, list[int | float]]:
    cursor.execute(ARTIST_METRICS_SQL, (today, today, today))
    artist_rows = list(cursor.fetchall())
    history_start = min(row["first_day"] for row in artist_rows) if artist_rows else today
    metric_values: dict[str, list[int]] = defaultdict(list)

    for row in artist_rows:
        for code, column in _ARTIST_METRIC_COLUMNS.items():
            metric_values[code].append(int(row[column]))
        discovery_eligible = row["first_day"] > history_start + timedelta(days=30)
        if row["days_to_100"] is not None and discovery_eligible:
            metric_values["artist_takeoff"].append(int(row["days_to_100"]))
        if (
            row["plays"] >= 50
            and row["last_day"] >= today - timedelta(days=180)
            and discovery_eligible
        ):
            metric_values["artist_loyalty"].append(
                _full_years_between(row["first_day"], row["last_day"])
            )

    cursor.execute(TRACK_METRICS_SQL, (today, today))
    track_rows = list(cursor.fetchall())
    for row in track_rows:
        for code, column in _TRACK_METRIC_COLUMNS.items():
            metric_values[code].append(int(row[column]))
        metric_values["track_crown_month"].append(int(row["month_wins"]))
        metric_values["track_crown_year"].append(int(row["year_wins"]))
        metric_values["track_year_hit"].append(int(row["year_top10"]))

    cursor.execute(COMEBACK_METRICS_SQL)
    metric_values["artist_comeback"].extend(
        int(row["comebacks"]) for row in cursor.fetchall()
    )
    cursor.execute(WEEKEND_RATIO_SQL)
    metric_values["tag_weekend"] = [
        float(row["relative_share"]) for row in cursor.fetchall()
        if row["relative_share"] is not None
    ]
    cursor.execute(DAY_SOUNDTRACK_SQL)
    metric_values["secret_day_soundtrack"] = [
        int(row["days"]) for row in cursor.fetchall()
    ]

    cursor.execute(GLOBAL_METRICS_SQL)
    global_metrics = cursor.fetchone()
    global_columns = {
        "global_plays": "plays",
        "global_artists": "artists",
        "global_tracks": "tracks",
        "global_days": "active_days",
        "global_streak": "longest_streak",
        "global_binge": "peak_day_plays",
        "global_years": "years",
        "global_devotees": "devotees",
    }
    for family in FAMILIES:
        if family.entity == "global":
            metric_values[family.code].append(
                int(global_metrics[global_columns[family.code]])
            )
    return metric_values


def _quantile(values: list[int | float], fraction: float) -> int | float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, ceil(fraction * len(ordered)) - 1))
    return ordered[index]


def print_report(metric_values: dict[str, list[int | float]]) -> None:
    for family in FAMILIES:
        values = metric_values.get(family.code, [])
        print(f"\n{family.name} ({family.code})")
        if not values:
            print("  Sin métricas disponibles.")
            continue
        print(
            f"  Población: {len(values)} · mediana: {median(values):g} "
            f"· máximo: {max(values):,}"
        )
        if family.entity == "global":
            print(f"  Estado: {values[0]:,}")
            continue
        for summary in summarize_family(family, values):
            band = summary["target_band"]
            band_text = (
                "sin banda de objetivo"
                if band is None
                else f"objetivo {band[0] * 100:g}–{band[1] * 100:g}%"
            )
            status = "OK" if summary["in_band"] else "fuera de banda"
            print(
                f"  Nivel {summary['tier']}: umbral {summary['threshold']:,} · "
                f"{summary['holders']:,}/{summary['population']:,} "
                f"({summary['percentage']:.2f}%, {summary['rarity']}) · "
                f"{band_text} · {status}"
            )

    print("\nPendiente de calibración:")
    for item in PENDING_CALIBRATION:
        values = metric_values.get(item.code, [])
        print(f"  {item.code} · {item.name}: {item.reason}")
        if values:
            observed_values = [value for value in values if value > 0]
            if not observed_values:
                print("    No hay casos observados; aún no se puede proponer un umbral.")
                continue
            if item.code == "tag_weekend":
                print(
                    "    Propuesta de k para revisar (percentil 98, objetivo ~2 %): "
                    f"{_quantile(observed_values, 0.98):.3f}× la proporción global."
                )
            else:
                proposals = [
                    _quantile(observed_values, point)
                    for point in (0.50, 0.75, 0.90, 0.95)
                ]
                print(
                    f"    Casos observados: {len(observed_values):,}/{len(values):,}. "
                    "Métrica positiva p50/p75/p90/p95 para proponer niveles: "
                    + " / ".join(f"{value:g}" for value in proposals)
                )


def main() -> int:
    load_env_file(PROJECT_ROOT / ".env")
    database_url = os.environ.get("DATABASE_URL_ADMIN") or os.environ.get(
        "DATABASE_URL"
    )
    if not database_url:
        print("DATABASE_URL no está configurada.", file=sys.stderr)
        return 2

    timezone_name = os.environ.get("APP_TIMEZONE", "America/Bogota")
    try:
        local_today = datetime.now(ZoneInfo(timezone_name)).date()
    except ZoneInfoNotFoundError:
        print(f"Zona horaria no válida: {timezone_name}", file=sys.stderr)
        return 2

    try:
        with (
            psycopg.connect(
                database_url,
                sslmode="require",
                connect_timeout=10,
                prepare_threshold=None,
            ) as connection,
            connection.cursor(row_factory=dict_row) as cursor,
        ):
            cursor.execute("SET TRANSACTION READ ONLY")
            values = collect_metrics(cursor, local_today)
    except psycopg.Error as error:
        print(f"No se pudo calcular la calibración: {error}", file=sys.stderr)
        return 1

    print_report(values)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
