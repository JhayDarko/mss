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
    load_rules,
    name_key,
    normalize_track,
)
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
            epoch, _ = _parse_uts(row.get("uts"), line_number)
            track_key = _track_key(row)
            if track_key in (None, None, None):
                raise ValueError(
                    f"Fila sin datos de canción en la línea {line_number}."
                )

            play_key = (epoch, track_key)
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
            _, played_at = _parse_uts(row.get("uts"), reader.line_num)
            raw_artist, raw_album, raw_title = _track_key(row)
            copy.write_row(
                (
                    played_at,
                    raw_artist or "",
                    raw_album,
                    raw_title or "",
                )
            )


def _rebuild_normalized_data(
    cursor: psycopg.Cursor,
    track_rows: list[tuple[int, str, str | None, str]],
    rules: Rules,
) -> int:
    normalized_rows: list[tuple[int, str, str | None, str | None]] = []
    artist_rows: list[tuple[int, str, str, str, int]] = []
    unique_artist_keys: set[str] = set()
    for track_id, raw_artist, raw_album, raw_title in track_rows:
        normalized = normalize_track(raw_artist, raw_album, raw_title, rules)
        normalized_rows.append(
            (track_id, normalized.title, normalized.album, normalized.review_reason)
        )
        for artist, role, position in normalized.artists:
            artist_key = name_key(artist)
            unique_artist_keys.add(artist_key)
            artist_rows.append((track_id, artist, artist_key, role, position))

    cursor.execute(
        """
        create temporary table normalized_tracks (
            track_id bigint primary key,
            title text not null,
            album text,
            review_reason text
        ) on commit drop
        """
    )
    with cursor.copy(
        """
        copy normalized_tracks (track_id, title, album, review_reason)
        from stdin
        """
    ) as copy:
        for row in normalized_rows:
            copy.write_row(row)

    cursor.execute(
        """
        create temporary table normalized_track_artists (
            track_id bigint not null,
            name text not null,
            name_key text not null,
            role text not null,
            position smallint not null
        ) on commit drop
        """
    )
    with cursor.copy(
        """
        copy normalized_track_artists (track_id, name, name_key, role, position)
        from stdin
        """
    ) as copy:
        for row in artist_rows:
            copy.write_row(row)

    cursor.execute(
        """
        update public.tracks as track
        set title = normalized.title,
            album = normalized.album,
            review_reason = normalized.review_reason
        from normalized_tracks as normalized
        where track.id = normalized.track_id
        """
    )
    cursor.execute("delete from public.track_artists")
    cursor.execute("delete from public.artists")
    cursor.execute(
        """
        insert into public.artists (name, name_key)
        select distinct name, name_key
        from normalized_track_artists
        on conflict (name_key) do update set name = excluded.name
        """
    )
    cursor.execute(
        """
        insert into public.track_artists (track_id, artist_id, role, position)
        select distinct links.track_id, artists.id, links.role, links.position
        from normalized_track_artists as links
        join public.artists as artists on artists.name_key = links.name_key
        """
    )
    return len(unique_artist_keys)


def import_csv(csv_path: Path | str, database_url: str) -> ImportSummary:
    """Import raw plays, then atomically refresh all normalized derived data."""
    csv_path = Path(csv_path)
    import_data = read_import_csv(csv_path)
    rules = load_rules()
    generate_preview(
        csv_path,
        PROJECT_ROOT / "out",
        PROJECT_ROOT / "reports",
    )

    with (
        psycopg.connect(
            database_url, sslmode="require", connect_timeout=10
        ) as connection,
        connection.cursor() as cursor,
    ):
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
        cursor.execute(
            """
            select tracks.id, tracks.raw_artist, tracks.raw_album,
                   tracks.raw_title, count(plays.id)
            from public.tracks as tracks
            left join public.plays as plays on plays.track_id = tracks.id
            group by tracks.id
            """
        )
        track_rows = cursor.fetchall()
        all_track_counts = Counter(
            {
                (raw_artist, raw_album, raw_title): play_count
                for _, raw_artist, raw_album, raw_title, play_count in track_rows
            }
        )
        rules = replace(
            rules,
            artist_variants=infer_artist_variants(all_track_counts, rules),
        )
        unique_artists = _rebuild_normalized_data(
            cursor,
            [
                (track_id, raw_artist, raw_album, raw_title)
                for track_id, raw_artist, raw_album, raw_title, _ in track_rows
            ],
            rules,
        )

    return ImportSummary(
        rows_read=import_data.rows_read,
        new_plays=new_plays,
        duplicate_plays=import_data.rows_read - new_plays,
        unique_tracks=len(import_data.track_counts),
        unique_artists=unique_artists,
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
