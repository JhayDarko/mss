"""Live ListenBrainz-compatible ingestion helpers."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from os import environ
from typing import Any
from zoneinfo import ZoneInfo

import psycopg

from core.musicbrainz_queue import enqueue_artist, enqueue_track
from core.normalize import (
    Rules,
    load_rules,
    name_key,
    normalize_track,
)
from core.rollups import refresh_days
from core.stats_meta import bump_stats_versions


@dataclass(frozen=True)
class LiveListen:
    raw_artist: str
    raw_album: str | None
    raw_title: str
    listened_at: int


@dataclass(frozen=True)
class IngestSummary:
    received: int
    accepted: int
    duplicate_plays: int


def parse_listen_payload(payload: dict[str, Any]) -> list[LiveListen]:
    listen_type = payload.get("listen_type")
    if listen_type not in {"single", "import", "playing_now"}:
        raise ValueError("listen_type debe ser single, import o playing_now.")

    entries = payload.get("payload")
    if not isinstance(entries, list) or not entries:
        raise ValueError("payload debe contener al menos una escucha.")
    if listen_type == "single" and len(entries) != 1:
        raise ValueError("single debe contener exactamente una escucha.")
    if listen_type == "playing_now":
        if len(entries) != 1:
            raise ValueError("playing_now debe contener exactamente una escucha.")
        return []

    listens: list[LiveListen] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise TypeError("Cada escucha debe ser un objeto JSON.")
        listened_at = entry.get("listened_at")
        if isinstance(listened_at, bool) or not isinstance(listened_at, int):
            raise TypeError("listened_at debe ser un entero Unix.")
        if listened_at < 1:
            raise ValueError("listened_at no es válido.")

        metadata = entry.get("track_metadata")
        if not isinstance(metadata, dict):
            raise TypeError("track_metadata es obligatorio.")
        artist_name = metadata.get("artist_name")
        track_name = metadata.get("track_name")
        release_name = metadata.get("release_name")
        if not isinstance(artist_name, str) or not artist_name.strip():
            raise ValueError("artist_name es obligatorio.")
        if not isinstance(track_name, str) or not track_name.strip():
            raise ValueError("track_name es obligatorio.")

        listens.append(
            LiveListen(
                raw_artist=artist_name.strip(),
                raw_album=release_name.strip()
                if isinstance(release_name, str) and release_name.strip()
                else None,
                raw_title=track_name.strip(),
                listened_at=listened_at,
            )
        )
    return listens


def _rules_with_database_variants(
    cursor: psycopg.Cursor,
    rules: Rules,
) -> Rules:
    cursor.execute(
        "select name, name_key from public.artists order by name_key"
    )
    variants = {
        str(row["name_key"]): str(row["name"])
        for row in cursor.fetchall()
        if row["name"] and row["name_key"]
    }
    return replace(rules, artist_variants=variants)


def ingest_live_listens(
    cursor: psycopg.Cursor,
    listens: list[LiveListen],
    *,
    rules: Rules | None = None,
    timezone_name: str | None = None,
) -> IngestSummary:
    active_rules = _rules_with_database_variants(cursor, rules or load_rules())
    local_timezone = ZoneInfo(
        timezone_name or environ.get("APP_TIMEZONE", "America/Bogota")
    )
    accepted = 0
    duplicate_plays = 0
    earliest_affected_day: date | None = None
    track_cache: dict[tuple[str, str | None, str], int] = {}
    artist_cache: dict[str, int] = {}
    enqueued_tracks: set[int] = set()
    enqueued_artists: set[int] = set()

    for listen in listens:
        track_key = (listen.raw_artist, listen.raw_album, listen.raw_title)
        track_id = track_cache.get(track_key)
        if track_id is None:
            normalized = normalize_track(
                listen.raw_artist,
                listen.raw_album,
                listen.raw_title,
                active_rules,
            )
            cursor.execute(
                """
                insert into public.tracks (
                    raw_artist, raw_album, raw_title, title, album, review_reason
                )
                values (%s, %s, %s, %s, %s, %s)
                on conflict (raw_artist, raw_album, raw_title) do update
                set title = excluded.title,
                    album = excluded.album,
                    review_reason = excluded.review_reason
                returning id
                """,
                (
                    listen.raw_artist,
                    listen.raw_album,
                    listen.raw_title,
                    normalized.title,
                    normalized.album,
                    normalized.review_reason,
                ),
            )
            track_row = cursor.fetchone()
            if track_row is None:
                continue
            track_id = int(track_row["id"])
            track_cache[track_key] = track_id

            cursor.execute(
                "delete from public.track_artists where track_id = %s",
                (track_id,),
            )
            for artist_name, role, position in normalized.artists:
                artist_key = name_key(artist_name)
                artist_id = artist_cache.get(artist_key)
                if artist_id is None:
                    cursor.execute(
                        """
                        insert into public.artists (name, name_key)
                        values (%s, %s)
                        on conflict (name_key) do update set name = excluded.name
                        returning id
                        """,
                        (artist_name, artist_key),
                    )
                    artist_row = cursor.fetchone()
                    if artist_row is None:
                        continue
                    artist_id = int(artist_row["id"])
                    artist_cache[artist_key] = artist_id
                cursor.execute(
                    """
                    insert into public.track_artists (
                        track_id, artist_id, role, position
                    )
                    values (%s, %s, %s, %s)
                    on conflict (track_id, artist_id) do update
                    set role = excluded.role,
                        position = excluded.position
                    """,
                    (track_id, artist_id, role, position),
                )
                if artist_id not in enqueued_artists:
                    enqueue_artist(cursor, artist_id)
                    enqueued_artists.add(artist_id)

            if track_id not in enqueued_tracks:
                enqueue_track(cursor, track_id)
                enqueued_tracks.add(track_id)

        played_at = datetime.fromtimestamp(listen.listened_at, tz=UTC)
        cursor.execute(
            """
            insert into public.plays (played_at, track_id)
            values (%s, %s)
            on conflict (played_at, track_id) do nothing
            """,
            (played_at, track_id),
        )
        if cursor.rowcount:
            accepted += 1
            local_day = played_at.astimezone(local_timezone).date()
            if earliest_affected_day is None or local_day < earliest_affected_day:
                earliest_affected_day = local_day
        else:
            duplicate_plays += 1

    if accepted:
        if earliest_affected_day is None:
            raise RuntimeError("Inserted listens did not produce an affected day.")
        refresh_days(cursor, earliest_affected_day, local_timezone.key)
        bump_stats_versions(cursor, data=True)

    return IngestSummary(
        received=len(listens),
        accepted=accepted,
        duplicate_plays=duplicate_plays,
    )
