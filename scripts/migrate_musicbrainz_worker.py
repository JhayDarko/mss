"""Create the durable MusicBrainz worker tables on an existing database."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config import load_env_file
from core.musicbrainz_queue import ensure_musicbrainz_worker_schema


def main() -> int:
    load_env_file(PROJECT_ROOT / ".env")
    database_url = os.environ.get("DATABASE_URL_ADMIN") or os.environ.get(
        "DATABASE_URL"
    )
    if not database_url:
        print("Configura DATABASE_URL para aplicar la migración.", file=sys.stderr)
        return 2

    with psycopg.connect(
        database_url,
        sslmode="require",
        connect_timeout=10,
        prepare_threshold=None,
        autocommit=True,
    ) as connection, connection.cursor() as cursor:
        ensure_musicbrainz_worker_schema(cursor)
    print("Tablas de la cola MusicBrainz creadas o verificadas.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
