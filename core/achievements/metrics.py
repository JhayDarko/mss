"""Rollup-backed achievement metric refreshes."""

from __future__ import annotations

from datetime import date
from typing import Any

ARTIST_METRICS_SQL = """
with daily as (
    select artist_id, day, sum(plays)::bigint as plays
    from public.daily_artist
    group by artist_id, day
),
ordered as (
    select artist_id, day, plays,
           row_number() over (partition by artist_id order by day) as rn,
           sum(plays) over (
               partition by artist_id order by day
               rows between unbounded preceding and current row
           ) as cumulative_plays
    from daily
),
islands as (
    select artist_id, day - rn::int as island, min(day) as started_at,
           max(day) as ended_at, count(*)::int as days
    from ordered
    group by artist_id, day - rn::int
),
streaks as (
    select distinct on (artist_id)
           artist_id, days as longest_streak,
           started_at as streak_start, ended_at as streak_end
    from islands
    order by artist_id, days desc, started_at
),
peaks as (
    select distinct on (artist_id)
           artist_id, plays as peak_day_plays, day as peak_day
    from daily
    order by artist_id, plays desc, day
),
artist_totals as (
    select artist_id, sum(plays)::bigint as plays,
           count(*)::int as active_days,
           count(distinct date_trunc('month', day))::int as active_months,
           min(day) as first_day, max(day) as last_day,
           (min(day) filter (where cumulative_plays >= 100) - min(day))::int
               as days_to_100
    from ordered
    group by artist_id
),
per_track as (
    select artist_id, group_id, sum(plays)::bigint as plays
    from public.daily_artist_group
    group by artist_id, group_id
),
track_counts as (
    select artist_id, count(*)::int as tracks,
           count(*) filter (where plays >= 25)::int as hit_tracks,
           count(*) filter (where plays >= 50)::int as gold_tracks
    from per_track
    group by artist_id
),
collaborators as (
    select first_artist.artist_id,
           count(distinct other_artist.artist_id)::int as collaborators
    from per_track as first_artist
    join per_track as other_artist
      on other_artist.group_id = first_artist.group_id
     and other_artist.artist_id <> first_artist.artist_id
    group by first_artist.artist_id
),
week_wins as (
    select top_artist_id as artist_id, count(*)::int as week_wins
    from public.period_report
    where period = 'week' and period_start + 7 <= %s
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
yearly_artist_plays as (
    select extract(year from day)::int as year, artist_id, sum(plays) as plays
    from daily
    where extract(year from day) < extract(year from %s::date)
    group by year, artist_id
),
yearly_artist_ranks as (
    select year, artist_id,
           row_number() over (
               partition by year order by plays desc, artist_id
           ) as position
    from yearly_artist_plays
),
year_wins as (
    select artist_id,
           count(*) filter (where position <= 10)::int as year_top10,
           count(*) filter (where position = 1)::int as year_wins
    from yearly_artist_ranks
    group by artist_id
),
metrics as (
    select totals.artist_id, artists.name, totals.plays,
           totals.active_days, totals.active_months,
           totals.first_day, totals.last_day, totals.days_to_100,
           streaks.longest_streak, streaks.streak_start, streaks.streak_end,
           peaks.peak_day_plays, peaks.peak_day,
           coalesce(track_counts.tracks, 0) as tracks,
           coalesce(track_counts.hit_tracks, 0) as hit_tracks,
           coalesce(track_counts.gold_tracks, 0) as gold_tracks,
           coalesce(collaborators.collaborators, 0) as collaborators,
           coalesce(week_wins.week_wins, 0) as week_wins,
           coalesce(month_wins.month_wins, 0) as month_wins,
           coalesce(year_wins.year_top10, 0) as year_top10,
           coalesce(year_wins.year_wins, 0) as year_wins
    from artist_totals as totals
    join public.artists using (artist_id)
    join streaks using (artist_id)
    join peaks using (artist_id)
    left join track_counts using (artist_id)
    left join collaborators using (artist_id)
    left join week_wins using (artist_id)
    left join month_wins using (artist_id)
    left join year_wins using (artist_id)
)
insert into public.artist_metric (
    artist_id, name, plays, active_days, active_months, first_day, last_day,
    days_to_100, longest_streak, streak_start, streak_end, peak_day_plays,
    peak_day, tracks, hit_tracks, gold_tracks, collaborators, week_wins,
    month_wins, year_top10, year_wins, computed_at
)
select metrics.artist_id, metrics.name, metrics.plays, metrics.active_days,
       metrics.active_months, metrics.first_day, metrics.last_day,
       metrics.days_to_100, metrics.longest_streak, metrics.streak_start,
       metrics.streak_end, metrics.peak_day_plays, metrics.peak_day,
       metrics.tracks, metrics.hit_tracks, metrics.gold_tracks,
       metrics.collaborators, metrics.week_wins, metrics.month_wins,
       metrics.year_top10, metrics.year_wins, now()
from metrics
where %s::date is null
   or metrics.artist_id in (
       select distinct artist_id
       from public.daily_artist
       where day >= %s
   )
   or exists (
       select 1
       from public.artist_metric as current_metrics
       where current_metrics.artist_id = metrics.artist_id
         and (
             current_metrics.week_wins is distinct from metrics.week_wins
             or current_metrics.month_wins is distinct from metrics.month_wins
             or current_metrics.year_top10 is distinct from metrics.year_top10
             or current_metrics.year_wins is distinct from metrics.year_wins
         )
   )
on conflict (artist_id) do update
set name = excluded.name,
    plays = excluded.plays,
    active_days = excluded.active_days,
    active_months = excluded.active_months,
    first_day = excluded.first_day,
    last_day = excluded.last_day,
    days_to_100 = excluded.days_to_100,
    longest_streak = excluded.longest_streak,
    streak_start = excluded.streak_start,
    streak_end = excluded.streak_end,
    peak_day_plays = excluded.peak_day_plays,
    peak_day = excluded.peak_day,
    tracks = excluded.tracks,
    hit_tracks = excluded.hit_tracks,
    gold_tracks = excluded.gold_tracks,
    collaborators = excluded.collaborators,
    week_wins = excluded.week_wins,
    month_wins = excluded.month_wins,
    year_top10 = excluded.year_top10,
    year_wins = excluded.year_wins,
    computed_at = excluded.computed_at
"""

TRACK_METRICS_SQL = """
with daily as (
    select group_id, day, sum(plays)::bigint as plays
    from public.daily_group
    group by group_id, day
),
ordered as (
    select group_id, day,
           row_number() over (partition by group_id order by day) as rn
    from daily
),
islands as (
    select group_id, day - rn::int as island, min(day) as started_at,
           max(day) as ended_at, count(*)::int as days
    from ordered
    group by group_id, day - rn::int
),
streaks as (
    select distinct on (group_id)
           group_id, days as longest_streak
    from islands
    order by group_id, days desc, started_at
),
yearly_plays as (
    select extract(year from day)::int as year, group_id, sum(plays) as plays
    from daily
    where extract(year from day) < extract(year from %s::date)
    group by year, group_id
),
yearly_ranks as (
    select year, group_id,
           row_number() over (
               partition by year order by plays desc, group_id
           ) as position
    from yearly_plays
),
yearly_wins as (
    select group_id,
           count(*) filter (where position = 1)::int as year_wins,
           count(*) filter (where position <= 10)::int as year_top10
    from yearly_ranks
    group by group_id
),
month_wins as (
    select top_group_id as group_id, count(*)::int as month_wins
    from public.period_report
    where period = 'month'
      and (period_start + interval '1 month')::date <= %s
      and top_group_id is not null
    group by top_group_id
),
metrics as (
    select group_id, sum(plays)::bigint as plays,
           count(*)::int as active_days,
           count(distinct date_trunc('month', day))::int as active_months,
           min(day) as first_day, max(day) as last_day,
           max(plays)::int as peak_day_plays
    from daily
    group by group_id
)
insert into public.track_metric (
    group_id, plays, active_days, active_months, longest_streak,
    peak_day_plays, first_day, last_day, month_wins, year_wins,
    year_top10, computed_at
)
select metrics.group_id, metrics.plays, metrics.active_days,
       metrics.active_months, coalesce(streaks.longest_streak, 0),
       metrics.peak_day_plays, metrics.first_day, metrics.last_day,
       coalesce(month_wins.month_wins, 0),
       coalesce(yearly_wins.year_wins, 0),
       coalesce(yearly_wins.year_top10, 0), now()
from metrics
left join streaks using (group_id)
left join month_wins using (group_id)
left join yearly_wins using (group_id)
where %s::date is null
   or metrics.group_id in (
       select distinct group_id
       from public.daily_group
       where day >= %s
   )
   or exists (
       select 1
       from public.track_metric as current_metrics
       where current_metrics.group_id = metrics.group_id
         and (
             current_metrics.month_wins is distinct from
                 coalesce(month_wins.month_wins, 0)
             or current_metrics.year_wins is distinct from
                 coalesce(yearly_wins.year_wins, 0)
             or current_metrics.year_top10 is distinct from
                 coalesce(yearly_wins.year_top10, 0)
         )
   )
on conflict (group_id) do update
set plays = excluded.plays,
    active_days = excluded.active_days,
    active_months = excluded.active_months,
    longest_streak = excluded.longest_streak,
    peak_day_plays = excluded.peak_day_plays,
    first_day = excluded.first_day,
    last_day = excluded.last_day,
    month_wins = excluded.month_wins,
    year_wins = excluded.year_wins,
    year_top10 = excluded.year_top10,
    computed_at = excluded.computed_at
"""


def refresh_achievement_metrics(
    cursor: Any,
    today: date,
    from_day: date | None = None,
) -> None:
    cursor.execute(
        ARTIST_METRICS_SQL,
        (today, today, today, from_day, from_day),
    )
    cursor.execute(
        TRACK_METRICS_SQL,
        (today, today, from_day, from_day),
    )
    if from_day is None:
        cursor.execute(
            """
            delete from public.artist_metric
            where not exists (
                select 1 from public.daily_artist
                where daily_artist.artist_id = artist_metric.artist_id
            )
            """
        )
        cursor.execute(
            """
            delete from public.track_metric
            where not exists (
                select 1 from public.daily_group
                where daily_group.group_id = track_metric.group_id
            )
            """
        )
