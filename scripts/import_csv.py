"""Idempotently import a Last.fm export and rebuild normalized artist data."""

from __future__ import annotations

import argparse
import csv
import os
import sys
from collections import Counter
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config import load_env_file
from core.normalize import (
    NormalizedTrack,
    Rules,
    infer_artist_variants,
    normalize_track,
)
from core.rebuild import apply_database_rebuild, prepare_database_rebuild
from core.rollups import refresh_rollups
from core.rule_documents import load_active_rules
from core.stats_meta import bump_stats_versions
from scripts.preview import CSV_COLUMNS, TrackKey, generate_preview


@dataclass(frozen=True)
class ImportData:
    rows_read: int
    track_counts: Counter[TrackKey]


@dataclass(frozen=True)
class ImportSummary:
    rows_read: int
    new_plays: int
    duplicate_plays: int
    unique_tracks: int
    unique_artists: int


def _raw_value(value: str | None) -> str | None:
    return value if value and value.strip() else None


def _track_key(row: dict[str, str | None]) -> TrackKey:
    return (
        _raw_value(row.get("artist")),
        _raw_value(row.get("album")),
        _raw_value(row.get("track")),
    )


def _read_headers(csv_path: Path) -> None:
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        try:
            headers = next(reader)
        except StopIteration:
            raise ValueError(f"El CSV está vacío: {csv_path}") from None
    missing = [column for column in CSV_COLUMNS if column not in headers]
    if missing:
        raise ValueError("Faltan columnas requeridas en el CSV: " + ", ".join(missing))


def _parse_uts(value: str | None, line_number: int) -> tuple[int, datetime]:
    try:
        epoch = int(value.strip()) if value else None
        if epoch is None:
            raise ValueError
        played_at = datetime.fromtimestamp(epoch, tz=UTC)
    except (OverflowError, OSError, ValueError):
        raise ValueError(f"uts inválido en la línea {line_number}.") from None
    return epoch, played_at


def _parse_play_time(
    uts_value: str | None,
    utc_time_value: str | None,
    line_number: int,
) -> tuple[int, datetime]:
    epoch, played_at = _parse_uts(uts_value, line_number)
    if not utc_time_value or not utc_time_value.strip():
        return epoch, played_at

    try:
        precise_time = datetime.fromisoformat(utc_time_value.strip())
        if precise_time.tzinfo is None:
            precise_time = precise_time.replace(tzinfo=UTC)
        elif precise_time.utcoffset() is None:
            raise ValueError
        precise_time = precise_time.astimezone(UTC)
        if int(precise_time.timestamp()) != epoch:
            raise ValueError
    except (OverflowError, OSError, ValueError):
        raise ValueError(
            f"utc_time inválido o no coincide con uts en la línea {line_number}."
        ) from None
    return epoch, precise_time


def read_import_csv(csv_path: Path | str) -> ImportData:
    """Validate the export before any database connection or write."""
    csv_path = Path(csv_path)
    _read_headers(csv_path)
    rows_read = 0
    track_counts: Counter[TrackKey] = Counter()
    seen_plays: set[tuple[int, TrackKey]] = set()

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            line_number = reader.line_num
            _, played_at = _parse_play_time(
                row.get("uts"), row.get("utc_time"), line_number
            )
            track_key = _track_key(row)
            if track_key in (None, None, None):
                raise ValueError(
                    f"Fila sin datos de canción en la línea {line_number}."
                )

            play_key = (played_at, track_key)
            if play_key in seen_plays:
                raise ValueError(
                    "El CSV repite una reproducción con el mismo uts y tema "
                    f"crudo en la línea {line_number}."
                )
            seen_plays.add(play_key)
            track_counts[track_key] += 1
            rows_read += 1

    if rows_read == 0:
        raise ValueError("El CSV no contiene reproducciones.")
    return ImportData(rows_read=rows_read, track_counts=track_counts)


def _normalize_tracks(
    track_counts: Counter[TrackKey], initial_rules: Rules
) -> tuple[Rules, dict[TrackKey, NormalizedTrack]]:
    rules = replace(
        initial_rules,
        artist_variants=infer_artist_variants(track_counts, initial_rules),
    )
    normalized_tracks = {key: normalize_track(*key, rules) for key in track_counts}
    return rules, normalized_tracks


def _copy_import_rows(cursor: psycopg.Cursor, csv_path: Path) -> None:
    with (
        cursor.copy(
            """
            copy import_rows (played_at, raw_artist, raw_album, raw_title)
            from stdin
            """
        ) as copy,
        csv_path.open("r", encoding="utf-8-sig", newline="") as handle,
    ):
        reader = csv.DictReader(handle)
        for row in reader:
            _, played_at = _parse_play_time(
                row.get("uts"), row.get("utc_time"), reader.line_num
            )
            raw_artist, raw_album, raw_title = _track_key(row)
            copy.write_row(
                (
                    played_at,
                    raw_artist or "",
                    raw_album,
                    raw_title or "",
                )
            )


def import_csv(csv_path: Path | str, database_url: str) -> ImportSummary:
    """Import raw plays, then atomically refresh all normalized derived data."""
    csv_path = Path(csv_path)
    import_data = read_import_csv(csv_path)

    with (
        psycopg.connect(
            database_url, sslmode="require", connect_timeout=10
        ) as connection,
        connection.cursor() as cursor,
    ):
        rules = load_active_rules(cursor)
        generate_preview(
            csv_path,
            PROJECT_ROOT / "out",
            PROJECT_ROOT / "reports",
            rules=rules,
        )
        cursor.execute(
            """
            create temporary table import_rows (
                played_at timestamptz not null,
                raw_artist text not null,
                raw_album text,
                raw_title text not null
            ) on commit drop
            """
        )
        _copy_import_rows(cursor, csv_path)
        cursor.execute(
            """
            insert into public.tracks (
                raw_artist, raw_album, raw_title, title, album, review_reason
            )
            select distinct on (raw_artist, raw_album, raw_title)
                raw_artist, raw_album, raw_title, raw_title, raw_album, null
            from import_rows
            order by raw_artist, raw_album, raw_title
            on conflict (raw_artist, raw_album, raw_title) do nothing
            """
        )
        cursor.execute(
            """
            insert into public.plays (played_at, track_id)
            select rows.played_at, tracks.id
            from import_rows as rows
            join public.tracks as tracks
              on tracks.raw_artist = rows.raw_artist
             and tracks.raw_album is not distinct from rows.raw_album
             and tracks.raw_title = rows.raw_title
            on conflict (played_at, track_id) do nothing
            """
        )
        new_plays = cursor.rowcount
        prepared = prepare_database_rebuild(cursor, rules)
        apply_database_rebuild(cursor, prepared)
        refresh_rollups(cursor, os.environ.get("APP_TIMEZONE", "America/Bogota"))
        bump_stats_versions(cursor, data=True, history=True)

    return ImportSummary(
        rows_read=import_data.rows_read,
        new_plays=new_plays,
        duplicate_plays=import_data.rows_read - new_plays,
        unique_tracks=len(import_data.track_counts),
        unique_artists=prepared.unique_artists,
    )


def _print_summary(summary: ImportSummary, stream: TextIO) -> None:
    print(f"Filas del CSV: {summary.rows_read}", file=stream)
    print(f"Reproducciones nuevas: {summary.new_plays}", file=stream)
    print(f"Reproducciones duplicadas: {summary.duplicate_plays}", file=stream)
    print(f"Canciones únicas en el CSV: {summary.unique_tracks}", file=stream)
    print(f"Artistas únicos normalizados: {summary.unique_artists}", file=stream)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Importa un export de Last.fm a Supabase de forma idempotente."
    )
    parser.add_argument("csv", type=Path, help="Ruta al export CSV de Last.fm")
    args = parser.parse_args(argv)
    try:
        load_env_file(PROJECT_ROOT / ".env")
        database_url = os.environ.get("DATABASE_URL_ADMIN")
        if not database_url:
            print(
                "DATABASE_URL_ADMIN no está configurada en el entorno ni en .env.",
                file=sys.stderr,
            )
            return 2
        summary = import_csv(args.csv, database_url)
    except psycopg.Error:
        print(
            "No se pudo completar la importación a Supabase. "
            "Verifica la conexión y el esquema; los detalles se omiten por seguridad.",
            file=sys.stderr,
        )
        return 1
    except (OSError, UnicodeDecodeError, csv.Error, ValueError) as error:
        print(f"No se pudo importar el CSV: {error}", file=sys.stderr)
        return 1

    _print_summary(summary, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
