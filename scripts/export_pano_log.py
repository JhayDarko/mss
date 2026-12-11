"""Export Pano/Payload reception audit records to a local CSV."""

from __future__ import annotations

import csv
import json
import os
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config import load_env_file


def main() -> int:
    load_env_file(PROJECT_ROOT / ".env")
    database_url = os.environ.get("DATABASE_URL_ADMIN") or os.environ.get(
        "DATABASE_URL"
    )
    if not database_url:
        print("DATABASE_URL no está configurada.", file=sys.stderr)
        return 2

    reports_dir = PROJECT_ROOT / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    output_path = reports_dir / "pano_requests.csv"

    try:
        with (
            psycopg.connect(
                database_url,
                sslmode="require",
                connect_timeout=10,
                prepare_threshold=None,
            ) as connection,
            connection.cursor(row_factory=dict_row) as cursor,
        ):
            cursor.execute(
                """
                select received_at, listen_type, artist_name, track_name,
                       release_name, listened_at, payload, auth_valid,
                       status_code, accepted, duplicate_plays, error
                from public.pano_ingest_log
                order by received_at desc
                limit 500
                """
            )
            rows = cursor.fetchall()

        with output_path.open("w", encoding="utf-8-sig", newline="") as handle:
            fieldnames = [
                "received_at",
                "listen_type",
                "artist_name",
                "track_name",
                "release_name",
                "listened_at",
                "payload_json",
                "auth_valid",
                "status_code",
                "accepted",
                "duplicate_plays",
                "error",
            ]
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow(
                    {
                        "received_at": row["received_at"],
                        "listen_type": row["listen_type"],
                        "artist_name": row["artist_name"],
                        "track_name": row["track_name"],
                        "release_name": row["release_name"],
                        "listened_at": row["listened_at"],
                        "payload_json": json.dumps(
                            row["payload"],
                            ensure_ascii=False,
                            sort_keys=True,
                        ),
                        "auth_valid": row["auth_valid"],
                        "status_code": row["status_code"],
                        "accepted": row["accepted"],
                        "duplicate_plays": row["duplicate_plays"],
                        "error": row["error"],
                    }
                )
    except psycopg.Error:
        print(
            "No se pudo exportar el registro Pano.",
            file=sys.stderr,
        )
        return 1

    print(output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
