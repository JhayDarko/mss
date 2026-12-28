"""Calculate retroactive achievement unlocks from daily rollups."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from psycopg.types.json import Jsonb

from core.achievements.catalog import (
    ARTIST_FAMILIES,
    CATALOG_VERSION,
    GLOBAL_FAMILIES,
    TRACK_FAMILIES,
)


def _add_years(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:
        return day.replace(year=day.year + years, day=28)


def _append_thresholds(
    output: list[dict[str, Any]],
    *,
    entity_type: str,
    entity_id: int,
    family: Any,
    timeline: list[tuple[date, int]],
    evidence: dict[str, Any] | None = None,
) -> None:
    if not timeline:
        return
    ordered = sorted(timeline, key=lambda event: event[0])
    for tier in family.tiers:
        matching = [
            (day, value)
            for day, value in ordered
            if (
                value >= tier.threshold
                if family.direction == "up"
                else value <= tier.threshold
            )
        ]
        if not matching:
            continue
        unlocked_on, value = matching[0]
        output.append(
            {
                "entity_type": entity_type,
                "entity_id": entity_id,
                "code": family.code,
                "tier": tier.level,
                "value": value,
                "unlocked_on": unlocked_on,
                "evidence": evidence or {},
                "catalog_version": CATALOG_VERSION,
            }
        )


def _count_events(days: list[date]) -> list[tuple[date, int]]:
    return [(day, index) for index, day in enumerate(sorted(days), start=1)]


def calculate_unlocks(
    cursor: Any,
    today: date,
    *,
    artist_ids: list[int] | None = None,
    track_ids: list[int] | None = None,
) -> list[dict[str, Any]]:
    artist_filter = "" if artist_ids is None else "where artist_id = any(%s)"
    artist_params = () if artist_ids is None else (artist_ids,)
    track_filter = "" if track_ids is None else "where group_id = any(%s)"
    track_params = () if track_ids is None else (track_ids,)
    cursor.execute(
        f"""
        select artist_id, day, sum(plays)::bigint as plays
        from public.daily_artist
        {artist_filter}
        group by artist_id, day
        order by artist_id, day
        """,
        artist_params,
    )
    artist_days: dict[int, list[tuple[date, int]]] = defaultdict(list)
    for row in cursor.fetchall():
        artist_days[int(row["artist_id"])].append((row["day"], int(row["plays"])))

    cursor.execute(
        f"""
        select group_id, day, sum(plays)::bigint as plays
        from public.daily_group
        {track_filter}
        group by group_id, day
        order by group_id, day
        """,
        track_params,
    )
    track_days: dict[int, list[tuple[date, int]]] = defaultdict(list)
    for row in cursor.fetchall():
        track_days[int(row["group_id"])].append((row["day"], int(row["plays"])))

    cursor.execute(
        f"""
        select artist_id, group_id, day, sum(plays)::bigint as plays
        from public.daily_artist_group
        {"where artist_id = any(%s)" if artist_ids is not None else ""}
        group by artist_id, group_id, day
        order by artist_id, group_id, day
        """,
        artist_params,
    )
    artist_track_days: dict[tuple[int, int], list[tuple[date, int]]] = defaultdict(list)
    for row in cursor.fetchall():
        artist_track_days[(int(row["artist_id"]), int(row["group_id"]))].append(
            (row["day"], int(row["plays"]))
        )
    artist_track_groups: dict[int, list[list[tuple[date, int]]]] = defaultdict(list)
    for (artist_id, _), group_days in artist_track_days.items():
        artist_track_groups[artist_id].append(sorted(group_days))

    cursor.execute(
        """
        select period, period_start, top_artist_id, top_group_id
        from public.period_report
        where top_artist_id is not null or top_group_id is not null
        order by period_start
        """
    )
    period_rows = list(cursor.fetchall())

    cursor.execute(
        """
        select extract(year from day)::int as year, artist_id,
               sum(plays)::bigint as plays
        from public.daily_artist
        group by year, artist_id
        order by year, artist_id
        """
    )
    artist_year_totals: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for row in cursor.fetchall():
        artist_year_totals[int(row["year"])].append(
            (int(row["artist_id"]), int(row["plays"]))
        )

    cursor.execute(
        f"""
        select extract(year from day)::int as year, group_id,
               sum(plays)::bigint as plays
        from public.daily_group
        {track_filter}
        group by year, group_id
        order by year, group_id
        """,
        track_params,
    )
    track_year_totals: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for row in cursor.fetchall():
        track_year_totals[int(row["year"])].append(
            (int(row["group_id"]), int(row["plays"]))
        )

    cursor.execute(
        f"""
        select first_artist.artist_id, other_artist.artist_id as collaborator_id,
               min(first_artist.day) as first_day
        from public.daily_artist_group as first_artist
        join public.daily_artist_group as other_artist
          on other_artist.group_id = first_artist.group_id
         and other_artist.artist_id <> first_artist.artist_id
        {"where first_artist.artist_id = any(%s)" if artist_ids is not None else ""}
        group by first_artist.artist_id, other_artist.artist_id
        order by first_artist.artist_id, first_day
        """,
        artist_params,
    )
    collaborator_events: dict[int, list[date]] = defaultdict(list)
    for row in cursor.fetchall():
        collaborator_events[int(row["artist_id"])].append(row["first_day"])

    output: list[dict[str, Any]] = []
    cursor.execute("select min(day) as day from public.daily_artist")
    history_start = cursor.fetchone()["day"] or today
    artist_family = {family.code: family for family in ARTIST_FAMILIES}
    track_family = {family.code: family for family in TRACK_FAMILIES}
    global_family = {family.code: family for family in GLOBAL_FAMILIES}

    annual_artist_events: dict[int, list[date]] = defaultdict(list)
    annual_artist_wins: dict[int, list[date]] = defaultdict(list)
    for year, entries in artist_year_totals.items():
        if year >= today.year:
            continue
        winner_id, _ = min(entries, key=lambda item: (-item[1], item[0]))
        year_end = date(year, 12, 31)
        for position, (artist_id, _) in enumerate(
            sorted(entries, key=lambda item: (-item[1], item[0])),
            start=1,
        ):
            if position <= 10:
                annual_artist_events[artist_id].append(year_end)
            if artist_id == winner_id:
                annual_artist_wins[artist_id].append(year_end)

    annual_track_wins: dict[int, list[date]] = defaultdict(list)
    annual_track_top10: dict[int, list[date]] = defaultdict(list)
    for year, entries in track_year_totals.items():
        if year >= today.year:
            continue
        ranked = sorted(entries, key=lambda item: (-item[1], item[0]))
        year_end = date(year, 12, 31)
        for position, (group_id, _) in enumerate(ranked, start=1):
            if position <= 10:
                annual_track_top10[group_id].append(year_end)
            if position == 1:
                annual_track_wins[group_id].append(year_end)

    for artist_id, days in artist_days.items():
        days = sorted(days)
        first_day = days[0][0]
        current_plays = sum(plays for _, plays in days)
        cumulative: list[tuple[date, int]] = []
        total = 0
        for day, plays in days:
            total += plays
            cumulative.append((day, total))

        _append_thresholds(
            output,
            entity_type="artist",
            entity_id=artist_id,
            family=artist_family["artist_devotion"],
            timeline=cumulative,
        )
        _append_thresholds(
            output,
            entity_type="artist",
            entity_id=artist_id,
            family=artist_family["artist_constancy"],
            timeline=_count_events([day for day, _ in days]),
        )
        month_days = sorted({day.replace(day=1) for day, _ in days})
        month_events = [
            (
                next(
                    day
                    for day, _ in days
                    if day.year == month.year and day.month == month.month
                ),
                index,
            )
            for index, month in enumerate(month_days, start=1)
        ]
        _append_thresholds(
            output,
            entity_type="artist",
            entity_id=artist_id,
            family=artist_family["artist_presence"],
            timeline=month_events,
        )

        streak_events: list[tuple[date, int]] = []
        streak_start = previous_day = days[0][0]
        streak_length = 1
        for day, _ in days[1:]:
            if day == previous_day + timedelta(days=1):
                streak_length += 1
            else:
                streak_start = day
                streak_length = 1
            streak_events.append(
                (streak_start + timedelta(days=streak_length - 1), streak_length)
            )
            previous_day = day
        streak_events.insert(0, (days[0][0], 1))
        _append_thresholds(
            output,
            entity_type="artist",
            entity_id=artist_id,
            family=artist_family["artist_streak"],
            timeline=streak_events,
        )
        _append_thresholds(
            output,
            entity_type="artist",
            entity_id=artist_id,
            family=artist_family["artist_binge"],
            timeline=days,
        )

        track_first_days: list[date] = []
        track_hit_days: list[date] = []
        for group_days in artist_track_groups[artist_id]:
            track_first_days.append(group_days[0][0])
            running_plays = 0
            for day, plays in group_days:
                running_plays += plays
                if running_plays >= 25:
                    track_hit_days.append(day)
                    break
        _append_thresholds(
            output,
            entity_type="artist",
            entity_id=artist_id,
            family=artist_family["artist_repertoire"],
            timeline=_count_events(track_first_days),
        )
        _append_thresholds(
            output,
            entity_type="artist",
            entity_id=artist_id,
            family=artist_family["artist_hits"],
            timeline=_count_events(track_hit_days),
        )

        closed_wins: dict[str, list[date]] = {"week": [], "month": []}
        for row in period_rows:
            if row["top_artist_id"] != artist_id:
                continue
            start = row["period_start"]
            if row["period"] == "week" and start + timedelta(days=7) <= today:
                closed_wins["week"].append(start + timedelta(days=6))
            elif row["period"] == "month":
                end = (start.replace(day=28) + timedelta(days=4)).replace(
                    day=1
                ) - timedelta(days=1)
                if end < today:
                    closed_wins["month"].append(end)
        for period, code in (
            ("week", "artist_weekly_crown"),
            ("month", "artist_monthly_crown"),
        ):
            _append_thresholds(
                output,
                entity_type="artist",
                entity_id=artist_id,
                family=artist_family[code],
                timeline=_count_events(closed_wins[period]),
            )
        _append_thresholds(
            output,
            entity_type="artist",
            entity_id=artist_id,
            family=artist_family["artist_year_elite"],
            timeline=_count_events(annual_artist_events[artist_id]),
        )
        _append_thresholds(
            output,
            entity_type="artist",
            entity_id=artist_id,
            family=artist_family["artist_year_crown"],
            timeline=_count_events(annual_artist_wins[artist_id]),
        )
        _append_thresholds(
            output,
            entity_type="artist",
            entity_id=artist_id,
            family=artist_family["artist_network"],
            timeline=_count_events(collaborator_events[artist_id]),
        )

        first_hundred = next(
            ((day, value) for day, value in cumulative if value >= 100),
            None,
        )
        eligible_discovery = first_day > history_start + timedelta(days=30)
        if first_hundred and eligible_discovery:
            days_to_100 = (first_hundred[0] - first_day).days
            _append_thresholds(
                output,
                entity_type="artist",
                entity_id=artist_id,
                family=artist_family["artist_takeoff"],
                timeline=[(first_hundred[0], days_to_100)],
            )
        if (
            eligible_discovery
            and current_plays >= 50
            and days[-1][0] >= today - timedelta(days=180)
        ):
            loyalty_events = [
                (_add_years(first_day, tier.threshold), tier.threshold)
                for tier in artist_family["artist_loyalty"].tiers
                if _add_years(first_day, tier.threshold) <= days[-1][0]
            ]
            _append_thresholds(
                output,
                entity_type="artist",
                entity_id=artist_id,
                family=artist_family["artist_loyalty"],
                timeline=loyalty_events,
            )

    for group_id, days in track_days.items():
        days = sorted(days)
        cumulative: list[tuple[date, int]] = []
        total = 0
        for day, plays in days:
            total += plays
            cumulative.append((day, total))
        _append_thresholds(
            output,
            entity_type="track",
            entity_id=group_id,
            family=track_family["track_certification"],
            timeline=cumulative,
        )
        streak_events: list[tuple[date, int]] = [(days[0][0], 1)]
        streak_start = previous_day = days[0][0]
        streak_length = 1
        for day, _ in days[1:]:
            if day == previous_day + timedelta(days=1):
                streak_length += 1
            else:
                streak_start = day
                streak_length = 1
            streak_events.append((day, streak_length))
            previous_day = day
        _append_thresholds(
            output,
            entity_type="track",
            entity_id=group_id,
            family=track_family["track_streak"],
            timeline=streak_events,
        )
        _append_thresholds(
            output,
            entity_type="track",
            entity_id=group_id,
            family=track_family["track_loop"],
            timeline=days,
        )
        _append_thresholds(
            output,
            entity_type="track",
            entity_id=group_id,
            family=track_family["track_longevity"],
            timeline=_count_events([day for day, _ in days]),
        )
        month_days = sorted({day.replace(day=1) for day, _ in days})
        month_events = [
            (
                next(
                    day
                    for day, _ in days
                    if day.year == month.year and day.month == month.month
                ),
                index,
            )
            for index, month in enumerate(month_days, start=1)
        ]
        _append_thresholds(
            output,
            entity_type="track",
            entity_id=group_id,
            family=track_family["track_evergreen"],
            timeline=month_events,
        )
    cursor.execute("select day, plays from public.daily_total order by day")
    global_days_rows = {row["day"]: int(row["plays"]) for row in cursor.fetchall()}
    daily_global = sorted(global_days_rows.items())
    global_total = 0
    _append_thresholds(
        output,
        entity_type="global",
        entity_id=0,
        family=global_family["global_plays"],
        timeline=[
            (day, (global_total := global_total + plays)) for day, plays in daily_global
        ],
    )
    _append_thresholds(
        output,
        entity_type="global",
        entity_id=0,
        family=global_family["global_days"],
        timeline=_count_events([day for day, _ in daily_global]),
    )
    global_streak_events: list[tuple[date, int]] = []
    if daily_global:
        global_streak_start = previous_day = daily_global[0][0]
        global_streak_length = 1
        global_streak_events.append((previous_day, 1))
        for day, _ in daily_global[1:]:
            if day == previous_day + timedelta(days=1):
                global_streak_length += 1
            else:
                global_streak_start = day
                global_streak_length = 1
            global_streak_events.append(
                (
                    global_streak_start + timedelta(days=global_streak_length - 1),
                    global_streak_length,
                )
            )
            previous_day = day
    _append_thresholds(
        output,
        entity_type="global",
        entity_id=0,
        family=global_family["global_streak"],
        timeline=global_streak_events,
    )
    _append_thresholds(
        output,
        entity_type="global",
        entity_id=0,
        family=global_family["global_binge"],
        timeline=daily_global,
    )

    cursor.execute("select first_day from public.artist_metric order by first_day")
    first_artist_days = [row["first_day"] for row in cursor.fetchall()]
    cursor.execute("select first_day from public.track_metric order by first_day")
    first_track_days = [row["first_day"] for row in cursor.fetchall()]
    _append_thresholds(
        output,
        entity_type="global",
        entity_id=0,
        family=global_family["global_artists"],
        timeline=_count_events(first_artist_days),
    )
    _append_thresholds(
        output,
        entity_type="global",
        entity_id=0,
        family=global_family["global_tracks"],
        timeline=_count_events(first_track_days),
    )
    year_first_days = sorted(
        min(day for day, _ in daily_global if day.year == year)
        for year in {day.year for day, _ in daily_global}
    )
    _append_thresholds(
        output,
        entity_type="global",
        entity_id=0,
        family=global_family["global_years"],
        timeline=_count_events(year_first_days),
    )
    cursor.execute(
        """
        with daily as (
            select artist_id, day, sum(plays)::bigint as plays
            from public.daily_artist
            group by artist_id, day
        ),
        ordered as (
            select artist_id, day,
                   sum(plays) over (
                       partition by artist_id order by day
                       rows between unbounded preceding and current row
                   ) as total
            from daily
        )
        select day
        from (
            select distinct on (artist_id) artist_id, day
            from ordered
            where total >= 100
            order by artist_id, day
        ) as crossings
        order by day
        """
    )
    devotee_dates = [row["day"] for row in cursor.fetchall()]
    _append_thresholds(
        output,
        entity_type="global",
        entity_id=0,
        family=global_family["global_devotees"],
        timeline=_count_events(devotee_dates),
    )
    return output


def refresh_achievement_unlocks(
    cursor: Any,
    today: date,
    *,
    initial_fill: bool = False,
    from_day: date | None = None,
) -> None:
    full_refresh = from_day is None or initial_fill
    artist_ids: list[int] | None = None
    track_ids: list[int] | None = None
    if not full_refresh:
        cursor.execute(
            """
            select artist_id
            from public.daily_artist
            where day >= %s
            union
            select artist_id
            from public.artist_metric
            where week_wins > 0 or month_wins > 0
               or year_top10 > 0 or year_wins > 0
            union
            select entity_id as artist_id
            from public.achievement_unlock
            where entity_type = 'artist'
              and code in (
                  'artist_weekly_crown', 'artist_monthly_crown',
                  'artist_year_elite', 'artist_year_crown'
              )
            union
            select top_artist_id as artist_id
            from public.period_report
            where top_artist_id is not null
            """,
            (from_day,),
        )
        artist_ids = sorted({int(row["artist_id"]) for row in cursor.fetchall()})
        cursor.execute(
            """
            select distinct group_id
            from public.daily_group
            where day >= %s
            """,
            (from_day,),
        )
        track_ids = sorted({int(row["group_id"]) for row in cursor.fetchall()})

    unlocks = calculate_unlocks(
        cursor,
        today,
        artist_ids=artist_ids,
        track_ids=track_ids,
    )
    cursor.execute(
        """
        create temporary table achievement_unlock_candidates (
            entity_type text not null,
            entity_id bigint not null,
            code text not null,
            tier smallint not null,
            value numeric not null,
            unlocked_on date not null,
            evidence jsonb not null,
            catalog_version integer not null,
            primary key (entity_type, entity_id, code, tier)
        ) on commit drop
        """
    )
    if unlocks:
        cursor.executemany(
            """
            insert into achievement_unlock_candidates (
                entity_type, entity_id, code, tier, value, unlocked_on,
                evidence, catalog_version
            )
            values (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (
                    unlock["entity_type"],
                    unlock["entity_id"],
                    unlock["code"],
                    unlock["tier"],
                    unlock["value"],
                    unlock["unlocked_on"],
                    Jsonb(unlock["evidence"]),
                    unlock["catalog_version"],
                )
                for unlock in unlocks
            ],
        )
    cursor.execute(
        """
        insert into public.achievement_unlock (
            entity_type, entity_id, code, tier, value, unlocked_on,
            evidence, catalog_version, detected_at, seen_at
        )
        select entity_type, entity_id, code, tier, value, unlocked_on,
               evidence, catalog_version,
               case when %s then unlocked_on::timestamptz else now() end,
               case when %s then now() else null end
        from achievement_unlock_candidates
        on conflict (entity_type, entity_id, code, tier) do update
        set value = excluded.value,
            unlocked_on = excluded.unlocked_on,
            evidence = excluded.evidence,
            catalog_version = excluded.catalog_version
        """,
        (initial_fill, initial_fill),
    )
    cursor.execute(
        """
        delete from public.achievement_unlock as existing
        where not exists (
            select 1
            from achievement_unlock_candidates as wanted
            where wanted.entity_type = existing.entity_type
              and wanted.entity_id = existing.entity_id
              and wanted.code = existing.code
              and wanted.tier = existing.tier
              and wanted.catalog_version = existing.catalog_version
        )
          and (
              %s::boolean
              or (
                  existing.entity_type = 'artist'
                  and existing.entity_id = any(%s::bigint[])
              )
              or (
                  existing.entity_type = 'track'
                  and existing.entity_id = any(%s::bigint[])
              )
              or (
                  existing.entity_type = 'global'
                  and existing.entity_id = 0
              )
          )
        """,
        (full_refresh, artist_ids or [], track_ids or []),
    )
