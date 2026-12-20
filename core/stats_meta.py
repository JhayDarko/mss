"""Version updates used to invalidate cached statistics."""

from __future__ import annotations

from typing import Any


def bump_stats_versions(
    cursor: Any,
    *,
    data: bool = False,
    history: bool = False,
) -> None:
    if data and history:
        cursor.execute(
            """
            update public.stats_meta
            set data_version = data_version + 1,
                history_version = history_version + 1
            where id = 1
            """
        )
    elif data:
        cursor.execute(
            """
            update public.stats_meta
            set data_version = data_version + 1
            where id = 1
            """
        )
    elif history:
        cursor.execute(
            """
            update public.stats_meta
            set history_version = history_version + 1
            where id = 1
            """
        )
