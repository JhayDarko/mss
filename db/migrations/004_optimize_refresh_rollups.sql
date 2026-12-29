-- Optimize incremental statistics rollup refreshes for live Pano Scrobbler ingestion.
-- 1. Replace the correlated subquery in public.track_group upsert with min(artist_names)
--    and skip no-op updates on both track_group and track_group_map.
-- 2. On incremental refreshes (p_full_refresh = false), only ensure track_group /
--    track_group_map rows for tracks played since p_from_at (or missing from the map),
--    and only recompute affected entities in total_group, total_artist, and total_album.
-- 3. Speed up incremental public.refresh_play_sessions by reading the boundary directly
--    from public.play_session instead of running a lateral scan over public.plays.

create index if not exists daily_artist_group_artist_idx
    on public.daily_artist_group (artist_id, role, group_id);

create index if not exists daily_artist_album_artist_idx
    on public.daily_artist_album (artist_id, role, album_key);

create index if not exists daily_album_group_album_idx
    on public.daily_album_group (album_key, group_id);

create or replace function public.refresh_play_sessions(
    p_from_at timestamptz,
    p_full_refresh boolean
)
returns void
language plpgsql
as $$
declare
    rebuild_from timestamptz;
begin
    if p_full_refresh then
        truncate table public.play_session;
    else
        select max(started_at)
        into rebuild_from
        from public.play_session
        where started_at < p_from_at;

        if rebuild_from is null then
            select min(played_at)
            into rebuild_from
            from public.plays;
        end if;

        if rebuild_from is null then
            truncate table public.play_session;
            return;
        end if;
        delete from public.play_session where started_at >= rebuild_from;
    end if;

    insert into public.play_session (started_at, ended_at, plays, span_seconds)
    with ordered_plays as (
        select p.id, p.played_at,
               lag(p.played_at) over (order by p.played_at, p.id)
                   as previous_play
        from public.plays as p
        where p_full_refresh
           or p.played_at >= coalesce(rebuild_from, '-infinity'::timestamptz)
    ),
    session_markers as (
        select id, played_at,
               sum(
                   case
                       when previous_play is null
                         or played_at - previous_play >= interval '30 minutes'
                       then 1 else 0
                   end
               ) over (order by played_at, id) as session_id
        from ordered_plays
    )
    select min(played_at), max(played_at), count(*)::bigint,
           extract(epoch from max(played_at) - min(played_at))::bigint
    from session_markers
    group by session_id
    on conflict (started_at) do update
    set ended_at = excluded.ended_at,
        plays = excluded.plays,
        span_seconds = excluded.span_seconds;
end;
$$;

create or replace function public.refresh_rollup_totals_incremental(
    p_group_ids bigint[],
    p_artist_ids bigint[],
    p_album_keys text[]
)
returns void
language plpgsql
as $$
declare
    v_group_ids bigint[] := coalesce(p_group_ids, array[]::bigint[]);
    v_artist_ids bigint[] := coalesce(p_artist_ids, array[]::bigint[]);
    v_album_keys text[] := coalesce(p_album_keys, array[]::text[]);
begin
    if array_length(v_group_ids, 1) > 0 then
        delete from public.total_group where group_id = any(v_group_ids);
        insert into public.total_group (group_id, plays, active_days)
        select group_id, sum(plays)::bigint, count(distinct day)::bigint
        from public.daily_group
        where group_id = any(v_group_ids)
        group by group_id;
    end if;

    if array_length(v_artist_ids, 1) > 0 then
        delete from public.total_artist where artist_id = any(v_artist_ids);
        with artist_plays as (
            select artist_id, 'all'::text as role,
                   sum(plays)::bigint as plays,
                   count(distinct day)::bigint as active_days
            from public.daily_artist
            where artist_id = any(v_artist_ids)
            group by artist_id
            union all
            select artist_id, role, sum(plays)::bigint,
                   count(distinct day)::bigint
            from public.daily_artist
            where artist_id = any(v_artist_ids)
            group by artist_id, role
        ),
        artist_tracks as (
            select artist_id, 'all'::text as role,
                   count(distinct group_id)::bigint as tracks
            from public.daily_artist_group
            where artist_id = any(v_artist_ids)
            group by artist_id
            union all
            select artist_id, role, count(distinct group_id)::bigint
            from public.daily_artist_group
            where artist_id = any(v_artist_ids)
            group by artist_id, role
        ),
        artist_albums as (
            select artist_id, 'all'::text as role,
                   count(distinct album_key)::bigint as albums
            from public.daily_artist_album
            where artist_id = any(v_artist_ids)
            group by artist_id
            union all
            select artist_id, role, count(distinct album_key)::bigint
            from public.daily_artist_album
            where artist_id = any(v_artist_ids)
            group by artist_id, role
        )
        insert into public.total_artist (
            artist_id, role, plays, active_days, tracks, albums
        )
        select ap.artist_id, ap.role, ap.plays, ap.active_days,
               coalesce(at.tracks, 0), coalesce(aa.albums, 0)
        from artist_plays as ap
        left join artist_tracks as at
          on at.artist_id = ap.artist_id and at.role = ap.role
        left join artist_albums as aa
          on aa.artist_id = ap.artist_id and aa.role = ap.role;
    end if;

    if array_length(v_album_keys, 1) > 0 then
        delete from public.total_album where album_key = any(v_album_keys);
        insert into public.total_album (
            album_key, album_name, plays, active_days, tracks
        )
        select d.album_key, min(d.album_name), sum(d.plays)::bigint,
               count(distinct d.day)::bigint,
               coalesce(t.tracks, 0)
        from public.daily_album as d
        left join (
            select album_key, count(distinct group_id)::bigint as tracks
            from public.daily_album_group
            where album_key = any(v_album_keys)
            group by album_key
        ) as t on t.album_key = d.album_key
        where d.album_key = any(v_album_keys)
        group by d.album_key, t.tracks;
    end if;

    truncate table public.stats_rollup_totals;
    insert into public.stats_rollup_totals (
        singleton_id, total_plays, active_days, unique_tracks,
        unique_artists, unique_albums, first_play, last_play,
        discovery_plays, top10_artist_plays, single_track_artists,
        median_plays_per_active_day
    )
    select 1,
           coalesce((select sum(plays) from public.daily_total), 0),
           (select count(*) from public.daily_total),
           (select count(*) from public.total_group),
           (select count(*) from public.total_artist where role = 'all'),
           (select count(*) from public.total_album),
           (select min(played_at) from public.plays),
           (select max(played_at) from public.plays),
           coalesce((select sum(plays) from public.daily_discovery), 0),
           coalesce((
               with top_artists as (
                   select artist.name_key
                   from public.total_artist as totals
                   join public.artists as artist on artist.id = totals.artist_id
                   where totals.role = 'all'
                   order by totals.plays desc, artist.name_key
                   limit 10
               )
               select sum(totals.plays)
               from public.total_group as totals
               join public.track_group as track_group
                 on track_group.id = totals.group_id
               where track_group.artist_keys && array(
                   select name_key from top_artists
               )
           ), 0),
           (select count(*) from public.total_artist
            where role = 'all' and tracks = 1),
           coalesce((
               select percentile_cont(0.5) within group (order by plays)
               from public.daily_total
           ), 0);
end;
$$;

create or replace function public.refresh_rollup_data(
    p_from_day date,
    p_timezone text,
    p_full_refresh boolean
)
returns void
language plpgsql
as $$
declare
    p_from_at timestamptz;
    v_affected_track_ids bigint[] := array[]::bigint[];
    v_group_ids bigint[] := array[]::bigint[];
    v_artist_ids bigint[] := array[]::bigint[];
    v_album_keys text[] := array[]::text[];
begin
    perform pg_advisory_xact_lock(hashtext('mss_daily_statistics_rollups'));

    if not p_full_refresh and p_from_day is not null then
        p_from_at := p_from_day::timestamp at time zone p_timezone;
    end if;

    if p_full_refresh then
        truncate table public.daily_total, public.daily_artist,
            public.daily_hour,
            public.daily_artist_group, public.daily_artist_album,
            public.daily_album_group, public.daily_discovery,
            public.daily_group, public.daily_album, public.period_report,
            public.total_artist, public.total_group, public.total_album,
            public.stats_rollup_totals;
        delete from public.track_group_map;
        delete from public.track_group;

        with track_credits as (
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
                   lower(btrim(t.title)) as title_key,
                   coalesce(c.artist_keys, array[]::text[]) as artist_keys,
                   coalesce(c.artist_names, array[]::text[]) as artist_names
            from public.tracks as t
            left join track_credits as c on c.track_id = t.id
        )
        insert into public.track_group (title_key, artist_keys, title, artist_names)
        select title_key,
               artist_keys,
               min(title) as title,
               min(artist_names) as artist_names
        from track_groups
        group by title_key, artist_keys
        on conflict (title_key, artist_keys) do update
        set title = excluded.title,
            artist_names = excluded.artist_names
        where public.track_group.title is distinct from excluded.title
           or public.track_group.artist_names is distinct from excluded.artist_names;

        with track_credits as (
            select ta.track_id,
                   array_agg(a.name_key order by a.name_key) as artist_keys
            from public.track_artists as ta
            join public.artists as a on a.id = ta.artist_id
            group by ta.track_id
        )
        insert into public.track_group_map (track_id, group_id)
        select t.id, g.id
        from public.tracks as t
        left join track_credits as c on c.track_id = t.id
        join public.track_group as g
          on g.title_key = lower(btrim(t.title))
         and g.artist_keys = coalesce(c.artist_keys, array[]::text[])
        on conflict (track_id) do update
        set group_id = excluded.group_id
        where public.track_group_map.group_id is distinct from excluded.group_id;
    elsif p_from_day is null then
        raise exception 'from_day is required for an incremental rollup refresh';
    else
        select coalesce(array_agg(distinct track_id), array[]::bigint[])
        into v_affected_track_ids
        from (
            select p.track_id
            from public.plays as p
            where p.played_at >= p_from_at
            union
            select t.id as track_id
            from public.tracks as t
            where not exists (
                select 1 from public.track_group_map as m
                where m.track_id = t.id
            )
        ) as affected;

        if array_length(v_affected_track_ids, 1) > 0 then
            with track_credits as (
                select ta.track_id,
                       array_agg(a.name_key order by a.name_key) as artist_keys,
                       array_agg(a.name order by a.name_key, a.name) as artist_names
                from public.track_artists as ta
                join public.artists as a on a.id = ta.artist_id
                where ta.track_id = any(v_affected_track_ids)
                group by ta.track_id
            ),
            track_groups as (
                select t.id as track_id,
                       t.title,
                       lower(btrim(t.title)) as title_key,
                       coalesce(c.artist_keys, array[]::text[]) as artist_keys,
                       coalesce(c.artist_names, array[]::text[]) as artist_names
                from public.tracks as t
                left join track_credits as c on c.track_id = t.id
                where t.id = any(v_affected_track_ids)
            )
            insert into public.track_group (title_key, artist_keys, title, artist_names)
            select title_key,
                   artist_keys,
                   min(title) as title,
                   min(artist_names) as artist_names
            from track_groups
            group by title_key, artist_keys
            on conflict (title_key, artist_keys) do nothing;

            with track_credits as (
                select ta.track_id,
                       array_agg(a.name_key order by a.name_key) as artist_keys
                from public.track_artists as ta
                join public.artists as a on a.id = ta.artist_id
                where ta.track_id = any(v_affected_track_ids)
                group by ta.track_id
            )
            insert into public.track_group_map (track_id, group_id)
            select t.id, g.id
            from public.tracks as t
            left join track_credits as c on c.track_id = t.id
            join public.track_group as g
              on g.title_key = lower(btrim(t.title))
             and g.artist_keys = coalesce(c.artist_keys, array[]::text[])
            where t.id = any(v_affected_track_ids)
            on conflict (track_id) do update
            set group_id = excluded.group_id
            where public.track_group_map.group_id is distinct from excluded.group_id;
        end if;

        select coalesce(array_agg(distinct group_id), array[]::bigint[])
        into v_group_ids
        from public.daily_group
        where day >= p_from_day;

        select coalesce(array_agg(distinct artist_id), array[]::bigint[])
        into v_artist_ids
        from public.daily_artist
        where day >= p_from_day;

        select coalesce(array_agg(distinct album_key), array[]::text[])
        into v_album_keys
        from public.daily_album
        where day >= p_from_day;

        delete from public.daily_total where day >= p_from_day;
        delete from public.daily_hour where day >= p_from_day;
        delete from public.daily_artist where day >= p_from_day;
        delete from public.daily_artist_group where day >= p_from_day;
        delete from public.daily_artist_album where day >= p_from_day;
        delete from public.daily_album_group where day >= p_from_day;
        delete from public.daily_discovery where day >= p_from_day;
        delete from public.daily_group where day >= p_from_day;
        delete from public.daily_album where day >= p_from_day;
    end if;

    insert into public.daily_total (day, plays)
    select local_day, count(*)::bigint
    from (
        select (p.played_at at time zone p_timezone)::date as local_day
        from public.plays as p
        where p.played_at >= coalesce(p_from_at, '-infinity'::timestamptz)
    ) as play_days
    group by local_day;

    insert into public.daily_hour (day, hour, plays)
    select (p.played_at at time zone p_timezone)::date,
           extract(hour from (p.played_at at time zone p_timezone))::smallint,
           count(*)::bigint
    from public.plays as p
    where p.played_at >= coalesce(p_from_at, '-infinity'::timestamptz)
    group by 1, 2;

    insert into public.daily_artist (day, artist_id, role, plays)
    select (p.played_at at time zone p_timezone)::date,
           ta.artist_id, ta.role, count(*)::bigint
    from public.plays as p
    join public.track_artists as ta on ta.track_id = p.track_id
    where p.played_at >= coalesce(p_from_at, '-infinity'::timestamptz)
    group by 1, 2, 3;

    insert into public.daily_artist_group (day, artist_id, role, group_id, plays)
    select (p.played_at at time zone p_timezone)::date,
           ta.artist_id, ta.role, m.group_id, count(*)::bigint
    from public.plays as p
    join public.track_artists as ta on ta.track_id = p.track_id
    join public.track_group_map as m on m.track_id = p.track_id
    where p.played_at >= coalesce(p_from_at, '-infinity'::timestamptz)
    group by 1, 2, 3, 4;

    insert into public.daily_artist_album (day, artist_id, role, album_key)
    select distinct (p.played_at at time zone p_timezone)::date,
           ta.artist_id, ta.role, lower(btrim(t.album))
    from public.plays as p
    join public.track_artists as ta on ta.track_id = p.track_id
    join public.tracks as t on t.id = p.track_id
    where t.album is not null
      and btrim(t.album) <> ''
      and (
          p.played_at >= coalesce(p_from_at, '-infinity'::timestamptz)
      );

    insert into public.daily_album_group (day, album_key, group_id)
    select distinct (p.played_at at time zone p_timezone)::date,
           lower(btrim(t.album)), m.group_id
    from public.plays as p
    join public.tracks as t on t.id = p.track_id
    join public.track_group_map as m on m.track_id = p.track_id
    where t.album is not null
      and btrim(t.album) <> ''
      and (
          p.played_at >= coalesce(p_from_at, '-infinity'::timestamptz)
      );

    if p_full_refresh then
        insert into public.daily_discovery (day, plays)
        with first_artist_plays as (
            select ta.artist_id, min(p.played_at) as first_play
            from public.plays as p
            join public.track_artists as ta on ta.track_id = p.track_id
            group by ta.artist_id
        )
        select (p.played_at at time zone p_timezone)::date,
               count(distinct p.id)::bigint
        from public.plays as p
        join public.track_artists as ta on ta.track_id = p.track_id
        join first_artist_plays as fp
          on fp.artist_id = ta.artist_id and fp.first_play = p.played_at
        group by 1;
    else
        insert into public.daily_discovery (day, plays)
        with affected_artists as (
            select distinct ta.artist_id
            from public.plays as p
            join public.track_artists as ta on ta.track_id = p.track_id
            where p.played_at >= p_from_at
        ),
        first_artist_plays as (
            select ta.artist_id, min(p.played_at) as first_play
            from public.track_artists as ta
            join affected_artists as aa on aa.artist_id = ta.artist_id
            join public.plays as p on p.track_id = ta.track_id
            group by ta.artist_id
        )
        select (p.played_at at time zone p_timezone)::date,
               count(distinct p.id)::bigint
        from public.plays as p
        join public.track_artists as ta on ta.track_id = p.track_id
        join first_artist_plays as fp
          on fp.artist_id = ta.artist_id and fp.first_play = p.played_at
        where p.played_at >= p_from_at
        group by 1;
    end if;

    insert into public.daily_group (day, group_id, title, plays)
    select (p.played_at at time zone p_timezone)::date,
           m.group_id, min(t.title), count(*)::bigint
    from public.plays as p
    join public.track_group_map as m on m.track_id = p.track_id
    join public.tracks as t on t.id = p.track_id
    where p.played_at >= coalesce(p_from_at, '-infinity'::timestamptz)
    group by 1, 2;

    insert into public.daily_album (
        day, album_key, album_name, album_sort_key, plays
    )
    select (p.played_at at time zone p_timezone)::date,
           lower(btrim(t.album)), min(t.album), lower(min(t.album)),
           count(*)::bigint
    from public.plays as p
    join public.tracks as t on t.id = p.track_id
    where t.album is not null
      and btrim(t.album) <> ''
      and (
          p.played_at >= coalesce(p_from_at, '-infinity'::timestamptz)
      )
    group by 1, 2;

    if p_full_refresh then
        perform public.refresh_rollup_totals();
    else
        select coalesce(array_agg(distinct id), array[]::bigint[])
        into v_group_ids
        from (
            select unnest(v_group_ids) as id
            union
            select group_id as id from public.daily_group where day >= p_from_day
        ) as ids;

        select coalesce(array_agg(distinct id), array[]::bigint[])
        into v_artist_ids
        from (
            select unnest(v_artist_ids) as id
            union
            select artist_id as id from public.daily_artist where day >= p_from_day
        ) as ids;

        select coalesce(array_agg(distinct key), array[]::text[])
        into v_album_keys
        from (
            select unnest(v_album_keys) as key
            union
            select album_key as key from public.daily_album where day >= p_from_day
        ) as keys;

        if coalesce(array_length(v_group_ids, 1), 0) <= 500
           and coalesce(array_length(v_artist_ids, 1), 0) <= 500
           and coalesce(array_length(v_album_keys, 1), 0) <= 500 then
            perform public.refresh_rollup_totals_incremental(
                v_group_ids, v_artist_ids, v_album_keys
            );
        else
            perform public.refresh_rollup_totals();
        end if;
    end if;

    perform public.refresh_play_sessions(p_from_at, p_full_refresh);

    delete from public.period_report
    where p_from_day is null
       or (
           period = 'week'
           and period_start >= (
               date_trunc(
                   'week',
                   p_from_day::timestamp - interval '4 days'
               ) + interval '4 days'
           )::date
       )
       or (
           period = 'month'
           and period_start >= date_trunc('month', p_from_day::timestamp)::date
       )
       or (
           period = 'quarter'
           and period_start >= date_trunc('quarter', p_from_day::timestamp)::date
       )
       or (
           period = 'year'
           and period_start >= date_trunc('year', p_from_day::timestamp)::date
       );
    with period_days as (
        select 'week'::text as period,
               (date_trunc('week', day::timestamp - interval '4 days')
                   + interval '4 days')::date as period_start,
               day
        from public.daily_total
        where p_from_day is null
           or (date_trunc('week', day::timestamp - interval '4 days')
               + interval '4 days')::date >= (
                   date_trunc('week', p_from_day::timestamp - interval '4 days')
                   + interval '4 days'
               )::date
        union all
        select 'month', date_trunc('month', day::timestamp)::date, day
        from public.daily_total
        where p_from_day is null
           or date_trunc('month', day::timestamp)::date >=
              date_trunc('month', p_from_day::timestamp)::date
        union all
        select 'quarter', date_trunc('quarter', day::timestamp)::date, day
        from public.daily_total
        where p_from_day is null
           or date_trunc('quarter', day::timestamp)::date >=
              date_trunc('quarter', p_from_day::timestamp)::date
        union all
        select 'year', date_trunc('year', day::timestamp)::date, day
        from public.daily_total
        where p_from_day is null
           or date_trunc('year', day::timestamp)::date >=
              date_trunc('year', p_from_day::timestamp)::date
    ),
    period_stats as (
        select pd.period, pd.period_start,
               sum(dt.plays)::bigint as plays,
               count(*)::bigint as active_days
        from period_days as pd
        join public.daily_total as dt on dt.day = pd.day
        group by pd.period, pd.period_start
    ),
    artist_stats as (
        select pd.period, pd.period_start,
               count(distinct da.artist_id)::bigint as artists
        from period_days as pd
        join public.daily_artist as da on da.day = pd.day
        group by pd.period, pd.period_start
    ),
    track_stats as (
        select pd.period, pd.period_start,
               count(distinct dg.group_id)::bigint as tracks
        from period_days as pd
        join public.daily_group as dg on dg.day = pd.day
        group by pd.period, pd.period_start
    ),
    album_stats as (
        select pd.period, pd.period_start,
               count(distinct da.album_key)::bigint as albums
        from period_days as pd
        join public.daily_album as da on da.day = pd.day
        group by pd.period, pd.period_start
    ),
    artist_ranks as (
        select pd.period, pd.period_start, da.artist_id,
               sum(da.plays)::bigint as plays,
               row_number() over (
                   partition by pd.period, pd.period_start
                   order by sum(da.plays) desc, a.name_key
               ) as rank
        from period_days as pd
        join public.daily_artist as da on da.day = pd.day
        join public.artists as a on a.id = da.artist_id
        group by pd.period, pd.period_start, da.artist_id, a.name_key
    ),
    track_ranks as (
        select pd.period, pd.period_start, dg.group_id,
               min(dg.title) as title,
               sum(dg.plays)::bigint as plays,
               row_number() over (
                   partition by pd.period, pd.period_start
                   order by sum(dg.plays) desc, lower(min(dg.title)),
                            g.artist_keys
               ) as rank
        from period_days as pd
        join public.daily_group as dg on dg.day = pd.day
        join public.track_group as g on g.id = dg.group_id
        group by pd.period, pd.period_start, dg.group_id, g.artist_keys
    ),
    album_ranks as (
        select pd.period, pd.period_start, da.album_key,
               min(da.album_name) as album_name,
               min(da.album_sort_key) as album_sort_key,
               sum(da.plays)::bigint as plays,
               row_number() over (
                   partition by pd.period, pd.period_start
                   order by sum(da.plays) desc, min(da.album_sort_key)
               ) as rank
        from period_days as pd
        join public.daily_album as da on da.day = pd.day
        group by pd.period, pd.period_start, da.album_key
    )
    insert into public.period_report (
        period, period_start, plays, active_days, artists, tracks, albums,
        top_artist_id, top_artist_plays, top_group_id, top_group_plays,
        top_group_title, top_album_key, top_album_name, top_album_plays
    )
    select ps.period, ps.period_start, ps.plays, ps.active_days,
           coalesce(ast.artists, 0), coalesce(ts.tracks, 0),
           coalesce(alst.albums, 0), ar.artist_id, ar.plays,
           tr.group_id, tr.plays, tr.title, al.album_key,
           al.album_name, al.plays
    from period_stats as ps
    left join artist_stats as ast using (period, period_start)
    left join track_stats as ts using (period, period_start)
    left join album_stats as alst using (period, period_start)
    left join artist_ranks as ar
      on ar.period = ps.period and ar.period_start = ps.period_start
     and ar.rank = 1
    left join track_ranks as tr
      on tr.period = ps.period and tr.period_start = ps.period_start
     and tr.rank = 1
    left join album_ranks as al
      on al.period = ps.period and al.period_start = ps.period_start
     and al.rank = 1;

    insert into public.stats_rollup_state (singleton_id, timezone_name, refreshed_at)
    values (1, p_timezone, now())
    on conflict (singleton_id) do update
    set timezone_name = excluded.timezone_name,
        refreshed_at = excluded.refreshed_at;
end;
$$;
