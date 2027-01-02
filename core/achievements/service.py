"""Transactional refresh and persistence for achievement data."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from core.achievements.catalog import CATALOG_VERSION, FAMILIES
from core.achievements.metrics import MetricScope, refresh_metrics
from core.achievements.scoring import refresh_scoring
from core.achievements.unlocks import build_desired_unlocks


def _insert_desired_unlocks(
    cursor: Any,
    desired: list[dict[str, Any]],
    *,
    initial_fill: bool,
) -> None:
    rows = [
        {
            **row,
            "unlocked_on": row["unlocked_on"].isoformat(),
            "catalog_version": CATALOG_VERSION,
        }
        for row in desired
    ]
    cursor.execute(
        """
        create temporary table achievement_refresh_desired (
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
    cursor.execute(
        """
        insert into achievement_refresh_desired (
            entity_type, entity_id, code, tier, value, unlocked_on,
            evidence, catalog_version
        )
        select entity_type, entity_id, code, tier, value, unlocked_on,
               coalesce(evidence, '{}'::jsonb), catalog_version
        from jsonb_to_recordset(%s::jsonb) as desired(
            entity_type text, entity_id bigint, code text, tier smallint,
            value numeric, unlocked_on date, evidence jsonb,
            catalog_version integer
        )
        """,
        (Jsonb(rows),),
    )
    cursor.execute(
        """
        insert into public.achievement_unlock (
            entity_type, entity_id, code, tier, value, unlocked_on, evidence,
            catalog_version, detected_at, seen_at
        )
        select entity_type, entity_id, code, tier, value, unlocked_on,
               evidence, catalog_version,
               case when %s
                    then unlocked_on::timestamp at time zone 'UTC'
                    else now()
               end,
               case when %s then now() else null end
        from achievement_refresh_desired
        on conflict (entity_type, entity_id, code, tier) do update set
            value = excluded.value,
            unlocked_on = excluded.unlocked_on,
            evidence = excluded.evidence,
            catalog_version = excluded.catalog_version
        """,
        (initial_fill, initial_fill),
    )


def _sync_unlock_diff(
    cursor: Any,
    scope: MetricScope,
    desired: list[dict[str, Any]],
    *,
    initial_fill: bool,
) -> None:
    cursor.execute(
        """
        create temporary table achievement_refresh_scope (
            entity_type text not null,
            entity_id bigint not null,
            primary key (entity_type, entity_id)
        ) on commit drop
        """
    )
    scope_rows = [
        *(("artist", entity_id) for entity_id in scope.artist_ids),
        *(("track", entity_id) for entity_id in scope.track_ids),
        *(("album", entity_id) for entity_id in scope.album_ids),
        ("global", 0),
    ]
    if scope.full:
        cursor.execute(
            """
            insert into achievement_refresh_scope (entity_type, entity_id)
            values ('artist', -1), ('track', -1), ('album', -1), ('global', 0)
            """
        )
    elif scope_rows:
        cursor.executemany(
            """
            insert into achievement_refresh_scope (entity_type, entity_id)
            values (%s, %s)
            on conflict do nothing
            """,
            scope_rows,
        )
    _insert_desired_unlocks(cursor, desired, initial_fill=initial_fill)
    active_codes = [family.code for family in FAMILIES]
    cursor.execute(
        """
        delete from public.achievement_unlock as unlock
        where unlock.code = any(%s)
          and (
              %s
              or exists (
                  select 1
                  from achievement_refresh_scope scope
                  where scope.entity_type = unlock.entity_type
                    and (scope.entity_id = -1 or scope.entity_id = unlock.entity_id)
              )
          )
          and not exists (
              select 1
              from achievement_refresh_desired desired
              where desired.entity_type = unlock.entity_type
                and desired.entity_id = unlock.entity_id
                and desired.code = unlock.code
                and desired.tier = unlock.tier
          )
        """,
        (active_codes, scope.full),
    )


def refresh_achievements(
    cursor: Any,
    *,
    from_day: date | None = None,
    timezone_name: str = "America/Bogota",
) -> None:
    cursor.execute(
        "select catalog_version from public.achievement_state where id = 1"
    )
    state = cursor.fetchone()
    initial_fill = state is None
    if initial_fill or (
        state is not None and int(state["catalog_version"]) != CATALOG_VERSION
    ):
        from_day = None

    today = datetime.now(ZoneInfo(timezone_name)).date()
    scope = refresh_metrics(cursor, today=today, from_day=from_day)
    desired = build_desired_unlocks(cursor, scope, today=today)
    _sync_unlock_diff(cursor, scope, desired, initial_fill=initial_fill)
    refresh_scoring(cursor)
    cursor.execute(
        """
        insert into public.achievement_state (
            id, catalog_version, computed_for_data_version, computed_at
        )
        select 1, %s, data_version + 1, now()
        from public.stats_meta
        where id = 1
        on conflict (id) do update set
            catalog_version = excluded.catalog_version,
            computed_for_data_version = excluded.computed_for_data_version,
            computed_at = excluded.computed_at
        """,
        (CATALOG_VERSION,),
    )
