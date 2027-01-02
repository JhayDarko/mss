"""Read-only achievement distribution and calibration report."""

from __future__ import annotations

import json
import math
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from core.achievements.catalog import FAMILIES
from core.achievements.scoring import rarity_for_percentage
from core.config import load_env_file

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TARGET_HOLDER_PCTS = (50, 25, 12, 6, 3, 1)
RARITY_BANDS = ((15, 50), (5, 25), (2, 12), (0.5, 6), (0.1, 3), (0, 1))
DOCUMENTED_EXCEPTIONS = {
    "artist_weekly_crown",
    "artist_monthly_crown",
    "artist_year_crown",
    "artist_takeoff",
    "artist_loyalty",
}


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def _propose_thresholds(values: list[int]) -> list[int | None]:
    ordered = sorted(values, reverse=True)
    if not ordered:
        return [None] * len(TARGET_HOLDER_PCTS)
    return [
        max(1, ordered[min(len(ordered) - 1, math.ceil(len(ordered) * pct / 100) - 1)])
        for pct in TARGET_HOLDER_PCTS
    ]


def _active_family_report(cursor: Any) -> list[dict[str, Any]]:
    report = []
    for family in FAMILIES:
        table = "artist_metric" if family.entity == "artist" else (
            "track_metric" if family.entity == "track" else "global_metric"
        )
        cursor.execute(
            f"select {family.metric} as value from public.{table} "
            f"where {family.metric} is not null"
        )
        values = [float(row["value"]) for row in cursor.fetchall()]
        levels = []
        for tier in family.tiers:
            holders = sum(
                value <= tier.threshold if family.inverse else value >= tier.threshold
                for value in values
            )
            pct = holders * 100 / len(values) if values else 0
            low, high = RARITY_BANDS[min(tier.level - 1, len(RARITY_BANDS) - 1)]
            levels.append(
                {
                    "tier": tier.level,
                    "threshold": tier.threshold,
                    "holders": holders,
                    "population": len(values),
                    "holder_pct": round(pct, 3),
                    "rarity": rarity_for_percentage(pct) if values else None,
                    "within_target_band": low <= pct <= high,
                    "exception": family.code in DOCUMENTED_EXCEPTIONS,
                }
            )
        report.append(
            {
                "code": family.code,
                "name": family.name,
                "entity": family.entity,
                "population": len(values),
                "percentiles": {
                    "p50": _percentile(values, 0.50),
                    "p75": _percentile(values, 0.75),
                    "p90": _percentile(values, 0.90),
                    "p95": _percentile(values, 0.95),
                    "p99": _percentile(values, 0.99),
                },
                "levels": levels,
            }
        )
    return report


def _pending_distribution(
    cursor: Any,
    query: str,
    params: tuple[Any, ...] = (),
) -> dict[str, Any]:
    cursor.execute(query, params)
    values = [int(row["value"]) for row in cursor.fetchall()]
    thresholds = _propose_thresholds(values)
    return {
        "population": len(values),
        "proposed_thresholds": thresholds,
        "holders_by_proposed_threshold": [
            sum(value >= threshold for value in values) if threshold is not None else 0
            for threshold in thresholds
        ],
    }


def _pending_report(cursor: Any, today: date) -> dict[str, Any]:
    comeback = _pending_distribution(
        cursor,
        """
        with daily as (
            select artist_id, day, sum(plays)::bigint as plays
            from public.daily_artist
            group by artist_id, day
        ),
        gaps as (
            select artist_id, day, plays,
                   lag(day) over (partition by artist_id order by day) as prior_day
            from daily
        ),
        returns as (
            select gap.artist_id, gap.day,
                   (select sum(next_day.plays)
                    from daily next_day
                    where next_day.artist_id = gap.artist_id
                      and next_day.day >= gap.day
                      and next_day.day < gap.day + 30) as plays_after_return
            from gaps gap
            where gap.prior_day is not null
              and gap.day - gap.prior_day >= 180
        )
        select coalesce(return_counts.value, 0)::integer as value
        from public.artist_metric artist
        left join (
            select artist_id, count(*)::integer as value
            from returns
            where plays_after_return >= 10
            group by artist_id
        ) return_counts using (artist_id)
        """,
    )
    track_month = _pending_distribution(
        cursor,
        """
        select coalesce(wins.count, 0)::integer as value
        from public.track_metric metric
        left join (
            select top_group_id, count(*)::integer as count
            from public.period_report
            where period = 'month'
              and (period_start + interval '1 month')::date <= %s
              and top_group_id is not null
            group by top_group_id
        ) wins on wins.top_group_id = metric.group_id
        """,
        (today,),
    )
    track_year = _pending_distribution(
        cursor,
        """
        select coalesce(wins.count, 0)::integer as value
        from public.track_metric metric
        left join (
            select top_group_id, count(*)::integer as count
            from public.period_report
            where period = 'year'
              and extract(year from period_start) < extract(year from %s::date)
              and top_group_id is not null
            group by top_group_id
        ) wins on wins.top_group_id = metric.group_id
        """,
        (today,),
    )
    track_year_top10 = _pending_distribution(
        cursor,
        """
        with yearly as (
            select group_id, extract(year from day)::integer as year,
                   sum(plays)::bigint as plays
            from public.daily_group
            where extract(year from day) < extract(year from %s::date)
            group by group_id, extract(year from day)
        ),
        ranked as (
            select group_id, year,
                   rank() over (partition by year order by plays desc, group_id) as place
            from yearly
        )
        select count(ranked.year)::integer as value
        from public.track_metric metric
        left join ranked
          on ranked.group_id = metric.group_id and ranked.place <= 10
        group by metric.group_id
        """,
        (today,),
    )
    soundtrack = _pending_distribution(
        cursor,
        """
        with daily as (
            select day, artist_id, sum(plays)::bigint as artist_plays
            from public.daily_artist
            group by day, artist_id
        )
        select count(daily.day)::integer as value
        from public.artist_metric artist
        left join daily
          on daily.artist_id = artist.artist_id
         and exists (
             select 1
             from public.daily_total total
             where total.day = daily.day
               and total.plays >= 30
               and daily.artist_plays * 2 >= total.plays
         )
        group by artist.artist_id
        """,
    )
    return {
        "artist_comeback": comeback,
        "track_crown_month": track_month,
        "track_crown_year": track_year,
        "track_year_hit": track_year_top10,
        "secret_day_soundtrack": soundtrack,
        "unavailable_from_rollups": {
            "artist_tags": (
                "daily_hour solo guarda totales globales; no existe distribución "
                "horaria por artista para proponer umbrales."
            ),
            "secret_first_listen": (
                "daily_artist conserva días, no el orden horario exacto de la primera "
                "reproducción."
            ),
            "secret_year_opener_closer": (
                "Los rollups diarios no identifican la primera ni la última "
                "reproducción exacta de cada año."
            ),
        },
        "as_of": today.isoformat(),
    }


def build_report(cursor: Any, *, today: date) -> dict[str, Any]:
    return {
        "read_only": True,
        "active_families": _active_family_report(cursor),
        "pending_calibration": _pending_report(cursor, today),
        "proposal_target_holder_percentages": list(TARGET_HOLDER_PCTS),
        "notes": [
            "Los umbrales propuestos son candidatos estadísticos, no cambios aprobados.",
            "No se activan familias pendientes ni se escriben datos.",
        ],
    }


def main() -> int:
    load_env_file(PROJECT_ROOT / ".env")
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        print("Falta DATABASE_URL.", file=sys.stderr)
        return 2
    try:
        with psycopg.connect(
            database_url,
            options="-c default_transaction_read_only=on",
            row_factory=dict_row,
        ) as connection, connection.cursor() as cursor:
            report = build_report(cursor, today=date.today())
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    except psycopg.Error as error:
        print(f"No se pudo generar el informe de calibración: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
