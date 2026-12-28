"""Database rollup refresh operations."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from core.achievements.service import refresh_achievements


def refresh_rollups(cursor: Any, timezone_name: str) -> None:
    cursor.execute("select public.refresh_rollups(%s)", (timezone_name,))
    today = datetime.now(ZoneInfo(timezone_name)).date()
    refresh_achievements(cursor, today)


def refresh_days(cursor: Any, from_day: date, timezone_name: str) -> None:
    cursor.execute(
        "select public.refresh_days(%s, %s)",
        (from_day, timezone_name),
    )
    today = datetime.now(ZoneInfo(timezone_name)).date()
    refresh_achievements(cursor, today, from_day=from_day)
