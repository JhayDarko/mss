"""Rollup-only achievement metric refreshes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any


@dataclass(frozen=True)
class MetricScope:
    full: bool
    artist_ids: tuple[int, ...]
    track_ids: tuple[int, ...]
    album_ids: tuple[int, ...] = ()


_ARTIST_METRICS_SQL = """
with d as (
    select artist_id, day, sum(plays)::bigint as plays
    from public.daily_artist
    where (%s::bigint[] is null or artist_id = any(%s))
    group by artist_id, day
),
ord as (
    select artist_id, day, plays,
           row_number() over (partition by artist_id order by day) as rn,
           sum(plays) over (
               partition by artist_id order by day
               rows between unbounded preceding and current row
           ) as cumulative_plays
    from d
),
islands as (
    select artist_id, day - rn::integer as island,
           min(day) as streak_start, max(day) as streak_end,
           count(*)::integer as streak_length
    from ord
    group by artist_id, day - rn::integer
),
streaks as (
    select distinct on (artist_id)
           artist_id, streak_length, streak_start, streak_end
    from islands
    order by artist_id, streak_length desc, streak_start
),
peaks as (
    select distinct on (artist_id)
           artist_id, plays as peak_day_plays, day as peak_day
    from d
    order by artist_id, plays desc, day
),
totals as (
    select artist_id, sum(plays)::bigint as plays,
           count(*)::integer as active_days,
           count(distinct date_trunc('month', day))::integer as active_months,
           min(day) as first_day, max(day) as last_day,
           min(day) filter (where cumulative_plays >= 100) as hundredth_day
    from ord
    group by artist_id
),
track_totals as (
    select artist_id, group_id, sum(plays)::bigint as plays,
           min(day) as first_day
    from public.daily_artist_group
    where (%s::bigint[] is null or artist_id = any(%s))
    group by artist_id, group_id
),
track_counts as (
    select artist_id, count(*)::integer as tracks,
           count(*) filter (where plays >= 25)::integer as hit_tracks,
           count(*) filter (where plays >= 50)::integer as gold_tracks
    from track_totals
    group by artist_id
),
collaborators as (
    select distinct a.artist_id, b.artist_id as collaborator_id
    from public.daily_artist_group a
    join public.daily_artist_group b
      on b.group_id = a.group_id and b.artist_id <> a.artist_id
    where (%s::bigint[] is null or a.artist_id = any(%s))
),
collaborator_counts as (
    select artist_id, count(*)::integer as collaborators
    from collaborators
    group by artist_id
),
weekly as (
    select top_artist_id as artist_id, count(*)::integer as week_wins
    from public.period_report
    where period = 'week'
      and period_start + 7 <= %s
      and top_artist_id is not null
      and (%s::bigint[] is null or top_artist_id = any(%s))
    group by top_artist_id
),
monthly as (
    select top_artist_id as artist_id, count(*)::integer as month_wins
    from public.period_report
    where period = 'month'
      and (period_start + interval '1 month')::date <= %s
      and top_artist_id is not null
      and (%s::bigint[] is null or top_artist_id = any(%s))
    group by top_artist_id
),
yearly_rank as (
    select artist_id, year,
           rank() over (partition by year order by plays desc, artist_id) as rank
    from (
        select artist_id, extract(year from day)::integer as year,
               sum(plays)::bigint as plays
        from public.daily_artist
        where extract(year from day) < extract(year from %s::date)
        group by artist_id, extract(year from day)
    ) yearly_plays
),
yearly as (
    select artist_id,
           count(*) filter (where rank <= 10)::integer as year_top10,
           count(*) filter (where rank = 1)::integer as year_wins
    from yearly_rank
    group by artist_id
)
insert into public.artist_metric (
    artist_id, name, plays, active_days, active_months, first_day, last_day,
    days_to_100, hundredth_day, loyalty_years,
    longest_streak, streak_start, streak_end, peak_day_plays, peak_day,
    tracks, hit_tracks, gold_tracks, collaborators, week_wins, month_wins,
    year_top10, year_wins, computed_at
)
select totals.artist_id, artists.name, totals.plays, totals.active_days,
       totals.active_months, totals.first_day, totals.last_day,
       (totals.hundredth_day - totals.first_day)::integer, totals.hundredth_day,
       case
           when totals.plays >= 50 and totals.last_day >= %s - 180
           then extract(year from age(%s, totals.first_day))::integer
           else 0
       end,
       streaks.streak_length, streaks.streak_start, streaks.streak_end,
       peaks.peak_day_plays, peaks.peak_day,
       coalesce(track_counts.tracks, 0), coalesce(track_counts.hit_tracks, 0),
       coalesce(track_counts.gold_tracks, 0),
       coalesce(collaborator_counts.collaborators, 0),
       coalesce(weekly.week_wins, 0), coalesce(monthly.month_wins, 0),
       coalesce(yearly.year_top10, 0), coalesce(yearly.year_wins, 0), now()
from totals
join public.artists on artists.id = totals.artist_id
join streaks using (artist_id)
join peaks using (artist_id)
left join track_counts using (artist_id)
left join collaborator_counts using (artist_id)
left join weekly using (artist_id)
left join monthly using (artist_id)
left join yearly using (artist_id)
on conflict (artist_id) do update set
    name = excluded.name,
    plays = excluded.plays,
    active_days = excluded.active_days,
    active_months = excluded.active_months,
    first_day = excluded.first_day,
    last_day = excluded.last_day,
    days_to_100 = excluded.days_to_100,
    hundredth_day = excluded.hundredth_day,
    loyalty_years = excluded.loyalty_years,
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

_TRACK_METRICS_SQL = """
with d as (
    select group_id, day, sum(plays)::bigint as plays
    from public.daily_group
    where (%s::bigint[] is null or group_id = any(%s))
    group by group_id, day
),
ord as (
    select group_id, day, plays,
           row_number() over (partition by group_id order by day) as rn
    from d
),
islands as (
    select group_id, day - rn::integer as island,
           min(day) as streak_start, max(day) as streak_end,
           count(*)::integer as streak_length
    from ord
    group by group_id, day - rn::integer
),
streaks as (
    select distinct on (group_id)
           group_id, streak_length, streak_start, streak_end
    from islands
    order by group_id, streak_length desc, streak_start
),
peaks as (
    select distinct on (group_id)
           group_id, plays as peak_day_plays, day as peak_day
    from d
    order by group_id, plays desc, day
),
totals as (
    select group_id, sum(plays)::bigint as plays,
           count(*)::integer as active_days,
           count(distinct date_trunc('month', day))::integer as active_months,
           min(day) as first_day, max(day) as last_day
    from d
    group by group_id
),
month_wins as (
    select top_group_id as group_id, count(*)::integer as month_wins
    from public.period_report
    where period = 'month'
      and (period_start + interval '1 month')::date <= %s
      and top_group_id is not null
      and (%s::bigint[] is null or top_group_id = any(%s))
    group by top_group_id
),
year_wins as (
    select top_group_id as group_id, count(*)::integer as year_wins
    from public.period_report
    where period = 'year'
      and extract(year from period_start) < extract(year from %s::date)
      and top_group_id is not null
      and (%s::bigint[] is null or top_group_id = any(%s))
    group by top_group_id
),
yearly_rank as (
    select group_id, year,
           rank() over (partition by year order by plays desc, group_id) as place
    from (
        select group_id, extract(year from day)::integer as year,
               sum(plays)::bigint as plays
        from public.daily_group
        where extract(year from day) < extract(year from %s::date)
        group by group_id, extract(year from day)
    ) yearly_plays
),
year_top10 as (
    select group_id, count(*)::integer as year_top10
    from yearly_rank
    where place <= 10
      and (%s::bigint[] is null or group_id = any(%s))
    group by group_id
)
insert into public.track_metric (
    group_id, title, artist_names, plays, active_days, active_months,
    longest_streak, streak_start, streak_end, peak_day_plays, peak_day,
    first_day, last_day, month_wins, year_wins, year_top10, computed_at
)
select totals.group_id, track_group.title, track_group.artist_names,
       totals.plays, totals.active_days, totals.active_months,
       streaks.streak_length, streaks.streak_start, streaks.streak_end,
       peaks.peak_day_plays, peaks.peak_day, totals.first_day, totals.last_day,
       coalesce(month_wins.month_wins, 0),
       coalesce(year_wins.year_wins, 0),
       coalesce(year_top10.year_top10, 0), now()
from totals
join public.track_group on track_group.id = totals.group_id
join streaks using (group_id)
join peaks using (group_id)
left join month_wins using (group_id)
left join year_wins using (group_id)
left join year_top10 using (group_id)
on conflict (group_id) do update set
    title = excluded.title,
    artist_names = excluded.artist_names,
    plays = excluded.plays,
    active_days = excluded.active_days,
    active_months = excluded.active_months,
    longest_streak = excluded.longest_streak,
    streak_start = excluded.streak_start,
    streak_end = excluded.streak_end,
    peak_day_plays = excluded.peak_day_plays,
    peak_day = excluded.peak_day,
    first_day = excluded.first_day,
    last_day = excluded.last_day,
    month_wins = excluded.month_wins,
    year_wins = excluded.year_wins,
    year_top10 = excluded.year_top10,
    computed_at = excluded.computed_at
"""

_ALBUM_METRICS_SQL = """
with totals as (
    select album_key, min(album_name) as album_name,
           sum(plays)::bigint as plays,
           count(distinct day)::integer as active_days,
           min(day) as first_day, max(day) as last_day
    from public.daily_album
    where (%s::text[] is null or album_key = any(%s))
    group by album_key
)
insert into public.album_metric (
    album_key, album_name, plays, active_days, first_day, last_day, computed_at
)
select album_key, album_name, plays, active_days, first_day, last_day, now()
from totals
on conflict (album_key) do update set
    album_name = excluded.album_name,
    plays = excluded.plays,
    active_days = excluded.active_days,
    first_day = excluded.first_day,
    last_day = excluded.last_day,
    computed_at = excluded.computed_at
"""

_GLOBAL_METRICS_SQL = """
with d as (
    select day, plays::bigint as plays,
           row_number() over (order by day) as rn
    from public.daily_total
),
islands as (
    select day - rn::integer as island, min(day) as streak_start,
           max(day) as streak_end, count(*)::integer as streak_length
    from d
    group by day - rn::integer
),
streak as (
    select streak_length, streak_start, streak_end
    from islands
    order by streak_length desc, streak_start
    limit 1
),
peak as (
    select plays, day from d order by plays desc, day limit 1
),
rollup as (
    select min(day) as history_start, sum(plays)::bigint as plays,
           count(*)::integer as active_days,
           count(distinct extract(year from day))::integer as active_years
    from public.daily_total
)
insert into public.global_metric (
    id, history_start, plays, artists, tracks, active_days, active_years,
    longest_streak, streak_start, streak_end, peak_day_plays, peak_day,
    devotees, computed_at
)
select 1, rollup.history_start, coalesce(rollup.plays, 0),
       (select count(*)::integer from public.artist_metric),
       (select count(*)::integer from public.track_metric),
       coalesce(rollup.active_days, 0), coalesce(rollup.active_years, 0),
       coalesce(streak.streak_length, 0), streak.streak_start, streak.streak_end,
       coalesce(peak.plays, 0), peak.day,
       (select count(*)::integer from public.artist_metric where plays >= 100),
       now()
from rollup
left join streak on true
left join peak on true
on conflict (id) do update set
    history_start = excluded.history_start,
    plays = excluded.plays,
    artists = excluded.artists,
    tracks = excluded.tracks,
    active_days = excluded.active_days,
    active_years = excluded.active_years,
    longest_streak = excluded.longest_streak,
    streak_start = excluded.streak_start,
    streak_end = excluded.streak_end,
    peak_day_plays = excluded.peak_day_plays,
    peak_day = excluded.peak_day,
    devotees = excluded.devotees,
    computed_at = excluded.computed_at
"""


def _affected_ids(cursor: Any, from_day: date, entity: str) -> tuple[int, ...]:
    if entity == "artist":
        cursor.execute(
            """
            select artist_id from public.daily_artist where day >= %s
            union
            select entity_id as artist_id from public.achievement_unlock
            where entity_type = 'artist'
              and code in (
                  'artist_weekly_crown', 'artist_monthly_crown',
                  'artist_year_crown'
              )
            union
            select top_artist_id as artist_id from public.period_report
            where top_artist_id is not null
            """,
            (from_day,),
        )
    else:
        cursor.execute(
            """
            select group_id from public.daily_group where day >= %s
            union
            select entity_id as group_id from public.achievement_unlock
            where entity_type = 'track'
              and code in (
                  'track_crown_month', 'track_crown_year', 'track_year_hit'
              )
            union
            select top_group_id as group_id from public.period_report
            where top_group_id is not null
            """,
            (from_day,),
        )
    key = "artist_id" if entity == "artist" else "group_id"
    return tuple(sorted({int(row[key]) for row in cursor.fetchall()}))


def _affected_album_keys(cursor: Any, from_day: date) -> tuple[str, ...]:
    cursor.execute(
        """
        select album_key
        from public.daily_album
        where day >= %s
        union
        select album_key
        from public.album_metric
        where last_day >= %s
        union
        select album_metric.album_key
        from public.album_metric
        where not exists (
            select 1 from public.daily_album
            where daily_album.album_key = album_metric.album_key
        )
        """,
        (from_day, from_day),
    )
    return tuple(sorted({str(row["album_key"]) for row in cursor.fetchall()}))


def refresh_metrics(
    cursor: Any,
    *,
    today: date,
    from_day: date | None = None,
) -> MetricScope:
    full = from_day is None
    artist_ids = (
        None if full else _affected_ids(cursor, from_day, "artist")
    )
    track_ids = (
        None if full else _affected_ids(cursor, from_day, "track")
    )
    album_keys = None if full else _affected_album_keys(cursor, from_day)

    if full or artist_ids:
        cursor.execute(
            _ARTIST_METRICS_SQL,
            (
                artist_ids,
                artist_ids,
                artist_ids,
                artist_ids,
                artist_ids,
                artist_ids,
                today,
                artist_ids,
                artist_ids,
                today,
                artist_ids,
                artist_ids,
                today,
                today,
                today,
            ),
        )
    if full or track_ids:
        cursor.execute(
            _TRACK_METRICS_SQL,
            (
                track_ids,
                track_ids,
                today,
                track_ids,
                track_ids,
                today,
                track_ids,
                track_ids,
                today,
                track_ids,
                track_ids,
            ),
        )
    album_ids: set[int] = set()
    if full or album_keys:
        if album_keys:
            cursor.execute(
                "select album_id from public.album_metric where album_key = any(%s)",
                (album_keys,),
            )
            album_ids.update(int(row["album_id"]) for row in cursor.fetchall())
        cursor.execute(_ALBUM_METRICS_SQL, (album_keys, album_keys))
        cursor.execute(
            """
            delete from public.album_metric
            where (%s::text[] is null or album_key = any(%s))
              and not exists (
                  select 1 from public.daily_album
                  where daily_album.album_key = album_metric.album_key
              )
            """,
            (album_keys, album_keys),
        )
        if album_keys is None:
            cursor.execute("select album_id from public.album_metric")
        else:
            cursor.execute(
                "select album_id from public.album_metric where album_key = any(%s)",
                (album_keys,),
            )
        album_ids.update(int(row["album_id"]) for row in cursor.fetchall())
    if full:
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
    cursor.execute(_GLOBAL_METRICS_SQL)
    return MetricScope(
        full=full,
        artist_ids=tuple(artist_ids or ()),
        track_ids=tuple(track_ids or ()),
        album_ids=tuple(sorted(album_ids)),
    )
