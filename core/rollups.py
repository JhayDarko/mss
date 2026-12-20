"""Database rollup refresh operations."""

from __future__ import annotations

from datetime import date
from typing import Any


def refresh_rollups(cursor: Any, timezone_name: str) -> None:
    cursor.execute("select public.refresh_rollups(%s)", (timezone_name,))


def refresh_days(cursor: Any, from_day: date, timezone_name: str) -> None:
    cursor.execute(
        "select public.refresh_days(%s, %s)",
        (from_day, timezone_name),
    )
