"""Calculate retroactive medal unlocks from persisted daily rollups."""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from core.achievements.catalog import FAMILIES, Family
from core.achievements.metrics import MetricScope


def _rows(
    cursor: Any,
    table: str,
    entity_column: str,
    ids: tuple[int, ...] | None,
) -> list[dict[str, Any]]:
    cursor.execute(
        f"""
        select {entity_column} as entity_id, day, sum(plays)::bigint as plays
        from public.{table}
        where (%s::bigint[] is null or {entity_column} = any(%s))
        group by {entity_column}, day
        order by {entity_column}, day
        """,
        (ids, ids),
    )
    return list(cursor.fetchall())


def _metric_rows(
    cursor: Any,
    table: str,
    entity_column: str,
    ids: tuple[int, ...] | None,
) -> dict[int, dict[str, Any]]:
    cursor.execute(
        f"""
        select * from public.{table}
        where (%s::bigint[] is null or {entity_column} = any(%s))
        """,
        (ids, ids),
    )
    return {int(row[entity_column]): row for row in cursor.fetchall()}


def _threshold_dates(
    values: list[tuple[date, int]],
    thresholds: set[int],
) -> dict[int, tuple[date, dict[str, Any]]]:
    remaining = set(thresholds)
    result: dict[int, tuple[date, dict[str, Any]]] = {}
    cumulative = 0
    for day, amount in values:
        cumulative += amount
        for threshold in tuple(remaining):
            if cumulative >= threshold:
                result[threshold] = (day, {})
                remaining.remove(threshold)
        if not remaining:
            break
    return result


def _daily_threshold_dates(
    values: list[tuple[date, int]],
    thresholds: set[int],
) -> dict[int, tuple[date, dict[str, Any]]]:
    remaining = set(thresholds)
    result: dict[int, tuple[date, dict[str, Any]]] = {}
    for day, amount in values:
        for threshold in tuple(remaining):
            if amount >= threshold:
                result[threshold] = (day, {})
                remaining.remove(threshold)
        if not remaining:
            break
    return result


def _ordinal_dates(
    days: list[date],
    thresholds: set[int],
) -> dict[int, tuple[date, dict[str, Any]]]:
    return {
        threshold: (days[threshold - 1], {})
        for threshold in thresholds
        if 0 < threshold <= len(days)
    }


def _period_dates(
    days: list[date],
    thresholds: set[int],
    *,
    period: str,
) -> dict[int, tuple[date, dict[str, Any]]]:
    first_days: dict[tuple[int, ...], date] = {}
    for day in days:
        key = (day.year, day.month) if period == "month" else (day.year,)
        first_days[key] = min(day, first_days.get(key, day))
    return _ordinal_dates(sorted(first_days.values()), thresholds)


def _streak_dates(
    days: list[date],
    thresholds: set[int],
) -> dict[int, tuple[date, dict[str, Any]]]:
    remaining = set(thresholds)
    result: dict[int, tuple[date, dict[str, Any]]] = {}
    if not days:
        return result
    start = previous = days[0]
    length = 1
    for current in (*days[1:], None):
        if current is not None and current == previous + timedelta(days=1):
            length += 1
            previous = current
            continue
        for threshold in tuple(remaining):
            if length >= threshold:
                unlocked = start + timedelta(days=threshold - 1)
                result[threshold] = (
                    unlocked,
                    {
                        "streak_start": start.isoformat(),
                        "streak_end": (start + timedelta(days=threshold - 1)).isoformat(),
                    },
                )
                remaining.remove(threshold)
        if not remaining or current is None:
            break
        start = previous = current
        length = 1
    return result


def _period_end(period: str, start: date) -> date | None:
    if period == "week":
        return start + timedelta(days=6)
    if period == "month":
        return date(start.year, start.month, calendar.monthrange(start.year, start.month)[1])
    return None


def _events_for_family(
    family: Family,
    row: dict[str, Any],
    daily: list[tuple[date, int]],
    *,
    extra: dict[str, Any],
) -> dict[int, tuple[date, dict[str, Any]]]:
    if family.code in extra:
        return extra[family.code]
    thresholds = {tier.threshold for tier in family.tiers}
    metric = family.metric
    if metric == "plays":
        return _threshold_dates(daily, thresholds)
    if metric == "peak_day_plays":
        return _daily_threshold_dates(daily, thresholds)
    if metric == "active_days":
        return _ordinal_dates([day for day, _ in daily], thresholds)
    if metric == "active_months":
        return _period_dates(
            [day for day, _ in daily],
            thresholds,
            period="month",
        )
    if metric == "active_years":
        return _period_dates(
            [day for day, _ in daily],
            thresholds,
            period="year",
        )
    if metric == "longest_streak":
        return _streak_dates([day for day, _ in daily], thresholds)
    return extra.get(family.code, {})


def build_desired_unlocks(
    cursor: Any,
    scope: MetricScope,
    *,
    today: date,
) -> list[dict[str, Any]]:
    artist_ids = None if scope.full else scope.artist_ids
    track_ids = None if scope.full else scope.track_ids
    album_ids = None if scope.full else scope.album_ids
    artist_metrics = _metric_rows(cursor, "artist_metric", "artist_id", artist_ids)
    track_metrics = _metric_rows(cursor, "track_metric", "group_id", track_ids)
    album_metrics = _metric_rows(cursor, "album_metric", "album_id", album_ids)
    artist_daily_rows = _rows(cursor, "daily_artist", "artist_id", artist_ids)
    track_daily_rows = _rows(cursor, "daily_group", "group_id", track_ids)

    artist_daily: dict[int, list[tuple[date, int]]] = defaultdict(list)
    for row in artist_daily_rows:
        artist_daily[int(row["entity_id"])].append((row["day"], int(row["plays"])))
    track_daily: dict[int, list[tuple[date, int]]] = defaultdict(list)
    for row in track_daily_rows:
        track_daily[int(row["entity_id"])].append((row["day"], int(row["plays"])))

    cursor.execute(
        """
        select album.album_id as entity_id, daily.day,
               sum(daily.plays)::bigint as plays
        from public.daily_album daily
        join public.album_metric album using (album_key)
        where (%s::bigint[] is null or album.album_id = any(%s))
        group by album.album_id, daily.day
        order by album.album_id, daily.day
        """,
        (album_ids, album_ids),
    )
    album_daily: dict[int, list[tuple[date, int]]] = defaultdict(list)
    for row in cursor.fetchall():
        album_daily[int(row["entity_id"])].append((row["day"], int(row["plays"])))

    track_crown_events: dict[tuple[int, str], list[date]] = defaultdict(list)
    cursor.execute(
        """
        select period, period_start, top_group_id
        from public.period_report
        where period in ('month', 'year')
          and top_group_id is not null
          and (
              (period = 'month'
               and (period_start + interval '1 month')::date <= %s)
              or (period = 'year'
                  and extract(year from period_start) < extract(year from %s::date))
          )
          and (%s::bigint[] is null or top_group_id = any(%s))
        """,
        (today, today, track_ids, track_ids),
    )
    for row in cursor.fetchall():
        period = str(row["period"])
        period_end = (
            _period_end(period, row["period_start"])
            if period == "month"
            else date(row["period_start"].year, 12, 31)
        )
        if period_end is not None and period_end < today:
            track_crown_events[(int(row["top_group_id"]), period)].append(period_end)

    cursor.execute(
        """
        with yearly_plays as (
            select group_id, extract(year from day)::integer as year,
                   sum(plays)::bigint as plays
            from public.daily_group
            where extract(year from day) < %s
            group by group_id, extract(year from day)
        ),
        yearly_rank as (
            select group_id, year,
                   rank() over (partition by year order by plays desc, group_id) as place
            from yearly_plays
        )
        select group_id, make_date(year, 12, 31) as event_day
        from yearly_rank
        where place <= 10
          and (%s::bigint[] is null or group_id = any(%s))
        order by group_id, event_day
        """,
        (today.year, track_ids, track_ids),
    )
    track_year_top10_events: dict[int, list[date]] = defaultdict(list)
    for row in cursor.fetchall():
        track_year_top10_events[int(row["group_id"])].append(row["event_day"])

    artist_group_days: dict[int, dict[int, list[tuple[date, int]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    cursor.execute(
        """
        select artist_id, group_id, day, sum(plays)::bigint as plays
        from public.daily_artist_group
        where (%s::bigint[] is null or artist_id = any(%s))
        group by artist_id, group_id, day
        order by artist_id, group_id, day
        """,
        (artist_ids, artist_ids),
    )
    for row in cursor.fetchall():
        artist_group_days[int(row["artist_id"])][int(row["group_id"])].append(
            (row["day"], int(row["plays"]))
        )

    collaborator_events: dict[int, list[date]] = defaultdict(list)
    cursor.execute(
        """
        select a.artist_id, b.artist_id as collaborator_id, min(a.day) as first_day
        from public.daily_artist_group a
        join public.daily_artist_group b
          on b.group_id = a.group_id and b.artist_id <> a.artist_id
        where (%s::bigint[] is null or a.artist_id = any(%s))
        group by a.artist_id, b.artist_id
        order by a.artist_id, first_day, b.artist_id
        """,
        (artist_ids, artist_ids),
    )
    for row in cursor.fetchall():
        collaborator_events[int(row["artist_id"])].append(row["first_day"])

    cursor.execute(
        """
        select period, period_start, top_artist_id, top_group_id
        from public.period_report
        where period in ('week', 'month')
        """
    )
    period_rows = list(cursor.fetchall())
    artist_crowns: dict[tuple[int, str], list[date]] = defaultdict(list)
    for row in period_rows:
        if row["top_artist_id"] is None:
            continue
        end = _period_end(str(row["period"]), row["period_start"])
        if end is not None and end < today:
            artist_crowns[(int(row["top_artist_id"]), str(row["period"]))].append(end)

    annual_events: dict[int, dict[str, list[date]]] = defaultdict(
        lambda: {"artist_year_top10": [], "artist_year_crown": []}
    )
    year_artist_plays: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    cursor.execute(
        """
        select artist_id, day, sum(plays)::bigint as plays
        from public.daily_artist
        where extract(year from day) < %s
        group by artist_id, day
        order by artist_id, day
        """,
        (today.year,),
    )
    for row in cursor.fetchall():
        year_artist_plays[row["day"].year][int(row["artist_id"])] += int(
            row["plays"]
        )
    for year, plays_by_artist in year_artist_plays.items():
        ranked = sorted(plays_by_artist.items(), key=lambda item: (-item[1], item[0]))
        event_day = date(year, 12, 31)
        for rank, (artist_id, _) in enumerate(ranked[:10], start=1):
            annual_events[artist_id]["artist_year_top10"].append(event_day)
            if rank == 1:
                annual_events[artist_id]["artist_year_crown"].append(event_day)

    hit_events: dict[int, list[date]] = defaultdict(list)
    repertoire_events: dict[int, list[date]] = defaultdict(list)
    for artist_id, groups in artist_group_days.items():
        first_listens = sorted(
            (min(entries, key=lambda entry: entry[0])[0], group_id)
            for group_id, entries in groups.items()
            if entries
        )
        repertoire_events[artist_id] = [day for day, _ in first_listens]
        for entries in groups.values():
            crossing = _threshold_dates(entries, {25}).get(25)
            if crossing:
                hit_events[artist_id].append(crossing[0])

    global_daily = _rows(cursor, "daily_total", "day", None)
    global_days = [(row["day"], int(row["plays"])) for row in global_daily]
    cursor.execute(
        "select * from public.global_metric where id = 1"
    )
    global_metric = cursor.fetchone()
    cursor.execute(
        "select first_day from public.artist_metric order by first_day"
    )
    all_artist_first_days = [row["first_day"] for row in cursor.fetchall()]
    cursor.execute(
        "select hundredth_day from public.artist_metric "
        "where hundredth_day is not null order by hundredth_day"
    )
    devotee_days = [row["hundredth_day"] for row in cursor.fetchall()]
    cursor.execute("select first_day from public.track_metric order by first_day")
    all_track_first_days = [row["first_day"] for row in cursor.fetchall()]
    first_active_day_by_year: dict[int, date] = {}
    for day, _ in global_days:
        first_active_day_by_year[day.year] = min(
            day,
            first_active_day_by_year.get(day.year, day),
        )
    artist_year_events = sorted(first_active_day_by_year.values())
    global_extra = {
        "global_artists": _ordinal_dates(
            all_artist_first_days,
            {tier.threshold for family in FAMILIES if family.code == "global_artists" for tier in family.tiers},
        ),
        "global_tracks": _ordinal_dates(
            all_track_first_days,
            {tier.threshold for family in FAMILIES if family.code == "global_tracks" for tier in family.tiers},
        ),
        "global_devotees": _ordinal_dates(
            devotee_days,
            {tier.threshold for family in FAMILIES if family.code == "global_devotees" for tier in family.tiers},
        ),
        "global_years": _ordinal_dates(
            artist_year_events,
            {tier.threshold for family in FAMILIES if family.code == "global_years" for tier in family.tiers},
        ),
    }

    global_family_metrics = dict(global_metric or {})
    global_family_metrics["longest_streak"] = int(
        global_family_metrics.get("longest_streak", 0)
    )
    global_daily_by_family = {
        "global_plays": global_days,
        "global_days": [(day, 1) for day, _ in global_days],
        "global_binge": global_days,
        "global_streak": global_days,
        "global_artists": [(day, 1) for day in all_artist_first_days],
        "global_tracks": [(day, 1) for day in all_track_first_days],
        "global_years": [(day, 1) for day in artist_year_events],
        "global_devotees": [(day, 1) for day in devotee_days],
    }

    desired: list[dict[str, Any]] = []
    history_start = global_family_metrics.get("history_start")
    for family in FAMILIES:
        if family.entity == "artist":
            for artist_id, metric in artist_metrics.items():
                if (
                    family.code in {"artist_takeoff", "artist_loyalty"}
                    and (
                        history_start is None
                        or metric["first_day"] < history_start + timedelta(days=30)
                    )
                ):
                    continue
                daily = artist_daily.get(artist_id, [])
                extra: dict[int, tuple[date, dict[str, Any]]] = {}
                if family.code == "artist_year_elite":
                    extra = _ordinal_dates(
                        sorted(annual_events[artist_id]["artist_year_top10"]),
                        {tier.threshold for tier in family.tiers},
                    )
                elif family.code == "artist_year_crown":
                    extra = _ordinal_dates(
                        sorted(annual_events[artist_id]["artist_year_crown"]),
                        {tier.threshold for tier in family.tiers},
                    )
                elif family.code == "artist_weekly_crown":
                    extra = _ordinal_dates(
                        sorted(artist_crowns[(artist_id, "week")]),
                        {tier.threshold for tier in family.tiers},
                    )
                elif family.code == "artist_monthly_crown":
                    extra = _ordinal_dates(
                        sorted(artist_crowns[(artist_id, "month")]),
                        {tier.threshold for tier in family.tiers},
                    )
                elif family.code == "artist_hits":
                    extra = _ordinal_dates(
                        sorted(hit_events[artist_id]),
                        {tier.threshold for tier in family.tiers},
                    )
                elif family.code == "artist_repertoire":
                    extra = _ordinal_dates(
                        repertoire_events[artist_id],
                        {tier.threshold for tier in family.tiers},
                    )
                elif family.code == "artist_network":
                    extra = _ordinal_dates(
                        sorted(collaborator_events[artist_id]),
                        {tier.threshold for tier in family.tiers},
                    )
                if family.code == "artist_takeoff":
                    extra = (
                        {tier.threshold: (metric["hundredth_day"], {}) for tier in family.tiers}
                        if metric.get("hundredth_day") is not None
                        else {}
                    )
                if family.code == "artist_loyalty":
                    extra = {
                        tier.threshold: (
                            _anniversary(metric["first_day"], tier.threshold),
                            {},
                        )
                        for tier in family.tiers
                        if tier.threshold <= int(metric["loyalty_years"])
                    }
                family_extra = {family.code: extra} if extra else {}
                event_map = _events_for_family(
                    family,
                    metric,
                    daily,
                    extra=family_extra,
                )
                desired.extend(
                    _unlocks_for_metric(family, metric, artist_id, event_map)
                )
        elif family.entity == "track":
            for group_id, metric in track_metrics.items():
                event_map: dict[int, tuple[date, dict[str, Any]]] = {}
                if family.code == "track_crown_month":
                    event_map = _ordinal_dates(
                        sorted(track_crown_events[(group_id, "month")]),
                        {tier.threshold for tier in family.tiers},
                    )
                elif family.code == "track_crown_year":
                    event_map = _ordinal_dates(
                        sorted(track_crown_events[(group_id, "year")]),
                        {tier.threshold for tier in family.tiers},
                    )
                elif family.code == "track_year_hit":
                    event_map = _ordinal_dates(
                        track_year_top10_events[group_id],
                        {tier.threshold for tier in family.tiers},
                    )
                event_map = _events_for_family(
                    family,
                    metric,
                    track_daily.get(group_id, []),
                    extra={family.code: event_map} if event_map else {},
                )
                desired.extend(_unlocks_for_metric(family, metric, group_id, event_map))
        elif family.entity == "album":
            for album_id, metric in album_metrics.items():
                event_map = _events_for_family(
                    family,
                    metric,
                    album_daily.get(album_id, []),
                    extra={},
                )
                desired.extend(_unlocks_for_metric(family, metric, album_id, event_map))
        else:
            event_map = _events_for_family(
                family,
                global_family_metrics,
                global_daily_by_family.get(family.code, []),
                extra=global_extra,
            )
            desired.extend(_unlocks_for_metric(family, global_family_metrics, 0, event_map))
    return desired


def _anniversary(first_day: date, years: int) -> date:
    month = first_day.month
    day = min(first_day.day, calendar.monthrange(first_day.year + years, month)[1])
    return date(first_day.year + years, month, day)


def _unlocks_for_metric(
    family: Family,
    metric: dict[str, Any],
    entity_id: int,
    event_map: dict[int, tuple[date, dict[str, Any]]],
) -> list[dict[str, Any]]:
    value = metric.get(family.metric)
    if value is None:
        return []
    unlocked: list[dict[str, Any]] = []
    for tier in family.tiers:
        achieved = value <= tier.threshold if family.inverse else value >= tier.threshold
        event = event_map.get(tier.threshold)
        if not achieved or event is None or event[0] is None:
            continue
        unlocked.append(
            {
                "entity_type": family.entity,
                "entity_id": entity_id,
                "code": family.code,
                "tier": tier.level,
                "value": value,
                "unlocked_on": event[0],
                "evidence": event[1],
            }
        )
    return unlocked
