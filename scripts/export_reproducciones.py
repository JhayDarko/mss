"""Export the complete normalized listening history to a local CSV."""

from __future__ import annotations

import csv
import json
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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

    timezone_name = os.environ.get("APP_TIMEZONE", "America/Bogota")
    try:
        timezone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        print(f"Zona horaria no válida: {timezone_name}", file=sys.stderr)
        return 2

    reports_dir = PROJECT_ROOT / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    output_path = reports_dir / "reproducciones.csv"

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
                select
                    p.id,
                    p.played_at,
                    t.raw_artist,
                    t.raw_album,
                    t.raw_title,
                    t.title as normalized_title,
                    t.album as normalized_album,
                    coalesce(
                        json_agg(
                            json_build_object(
                                'name', a.name,
                                'role', ta.role,
                                'position', ta.position
                            )
                            order by ta.position
                        ) filter (where ta.artist_id is not null),
                        '[]'::json
                    ) as normalized_artists
                from public.plays as p
                join public.tracks as t on t.id = p.track_id
                left join public.track_artists as ta on ta.track_id = t.id
                left join public.artists as a on a.id = ta.artist_id
                group by p.id, p.played_at, t.id
                order by p.played_at asc, p.id asc
                """
            )
            rows = cursor.fetchall()

        fieldnames = [
            "fecha_hora_local",
            "fecha_hora_utc",
            "artista_original",
            "album_original",
            "cancion_original",
            "titulo_normalizado",
            "album_normalizado",
            "artistas_normalizados",
            "artistas_principales",
            "featurings",
        ]
        with output_path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                artists = row["normalized_artists"] or []
                primary = [
                    artist["name"]
                    for artist in artists
                    if artist["role"] == "primary"
                ]
                featuring = [
                    artist["name"]
                    for artist in artists
                    if artist["role"] == "featuring"
                ]
                local_played_at = row["played_at"].astimezone(timezone)
                writer.writerow(
                    {
                        "fecha_hora_local": local_played_at.isoformat(),
                        "fecha_hora_utc": row["played_at"].isoformat(),
                        "artista_original": row["raw_artist"] or "",
                        "album_original": row["raw_album"] or "",
                        "cancion_original": row["raw_title"] or "",
                        "titulo_normalizado": row["normalized_title"] or "",
                        "album_normalizado": row["normalized_album"] or "",
                        "artistas_normalizados": json.dumps(
                            artists,
                            ensure_ascii=False,
                        ),
                        "artistas_principales": " | ".join(primary),
                        "featurings": " | ".join(featuring),
                    }
                )
    except psycopg.Error as error:
        print(
            f"No se pudo exportar el historial de reproducciones: {error}",
            file=sys.stderr,
        )
        return 1

    print(
        f"{len(rows)} reproducciones exportadas a {output_path}",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
