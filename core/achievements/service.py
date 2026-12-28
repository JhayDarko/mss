"""Transactional refresh orchestration for achievement summaries."""

from __future__ import annotations

from datetime import date
from typing import Any

from core.achievements.catalog import CATALOG_VERSION
from core.achievements.metrics import refresh_achievement_metrics
from core.achievements.scoring import refresh_achievement_scores
from core.achievements.unlocks import refresh_achievement_unlocks


def refresh_achievements(
    cursor: Any,
    today: date,
    *,
    from_day: date | None = None,
) -> None:
    cursor.execute(
        """
        select catalog_version
        from public.achievement_state
        where id = 1
        for update
        """
    )
    state = cursor.fetchone()
    initial_fill = state is None
    catalog_changed = initial_fill or int(state["catalog_version"]) != CATALOG_VERSION

    cursor.execute(
        """
        insert into public.achievement_state (
            id, catalog_version, computed_for_data_version, computed_at
        )
        values (
            1, %s,
            (select data_version from public.stats_meta where id = 1),
            now()
        )
        on conflict (id) do update
        set catalog_version = excluded.catalog_version
        """,
        (CATALOG_VERSION,),
    )

    effective_from_day = None if catalog_changed else from_day
    refresh_achievement_metrics(cursor, today, effective_from_day)
    refresh_achievement_unlocks(
        cursor,
        today,
        initial_fill=bool(catalog_changed),
        from_day=effective_from_day,
    )
    refresh_achievement_scores(cursor)
    cursor.execute(
        """
        update public.achievement_state
        set catalog_version = %s,
            computed_for_data_version = (
                select data_version from public.stats_meta where id = 1
            ),
            computed_at = now()
        where id = 1
        """,
        (CATALOG_VERSION,),
    )
