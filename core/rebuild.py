"""Prepare and atomically rebuild normalized track and artist data."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

import psycopg

from core.normalize import Rules, infer_artist_variants, name_key, normalize_track


@dataclass(frozen=True)
class PreparedRebuild:
    track_updates: list[tuple[int, str, str | None, str | None]]
    artist_links: list[tuple[int, str, str, str, int]]
    changed_track_ids: list[int]
    changed_examples: list[dict[str, Any]]
    total_tracks: int
    pending_reviews: int
    unique_artists: int


def prepare_database_rebuild(
    cursor: psycopg.Cursor[Any],
    initial_rules: Rules,
) -> PreparedRebuild:
    cursor.execute(
        """
        select t.id, t.raw_artist, t.raw_album, t.raw_title,
               t.title, t.album, t.review_reason, count(p.id) as play_count
        from public.tracks as t
        left join public.plays as p on p.track_id = t.id
        group by t.id
        order by t.id
        """
    )
    track_rows = [
        _as_mapping(
            row,
            (
                "id",
                "raw_artist",
                "raw_album",
                "raw_title",
                "title",
                "album",
                "review_reason",
                "play_count",
            ),
        )
        for row in cursor.fetchall()
    ]
    cursor.execute(
        """
        select links.track_id, artists.name, links.role, links.position
        from public.track_artists as links
        join public.artists as artists on artists.id = links.artist_id
        order by links.track_id, links.position
        """
    )
    artists_by_track: dict[int, list[tuple[str, str, int]]] = {}
    for row in cursor.fetchall():
        track_id, name, role, position = _row_values(
            row, ("track_id", "name", "role", "position")
        )
        artists_by_track.setdefault(int(track_id), []).append(
            (str(name), str(role), int(position))
        )

    track_counts = Counter(
        {
            (
                row["raw_artist"],
                row["raw_album"],
                row["raw_title"],
            ): int(row["play_count"])
            for row in track_rows
        }
    )
    rules = replace(
        initial_rules,
        artist_variants=infer_artist_variants(track_counts, initial_rules),
    )

    updates: list[tuple[int, str, str | None, str | None]] = []
    artist_links: list[tuple[int, str, str, str, int]] = []
    changed_track_ids: list[int] = []
    changed_examples: list[dict[str, Any]] = []
    unique_artist_keys: set[str] = set()
    pending_reviews = 0

    for row in track_rows:
        track_id = int(row["id"])
        normalized = normalize_track(
            row["raw_artist"],
            row["raw_album"],
            row["raw_title"],
            rules,
        )
        updates.append(
            (
                track_id,
                normalized.title,
                normalized.album,
                normalized.review_reason,
            )
        )
        for name, role, position in normalized.artists:
            artist_key = name_key(name)
            if artist_key:
                unique_artist_keys.add(artist_key)
            artist_links.append((track_id, name, artist_key, role, position))

        current_artists = artists_by_track.get(track_id, [])
        if (
            row["title"] != normalized.title
            or row["album"] != normalized.album
            or row["review_reason"] != normalized.review_reason
            or current_artists != normalized.artists
        ):
            changed_track_ids.append(track_id)
            if len(changed_examples) < 20:
                changed_examples.append(
                    {
                        "track_id": track_id,
                        "raw_artist": row["raw_artist"],
                        "raw_title": row["raw_title"],
                        "before": {
                            "title": row["title"],
                            "album": row["album"],
                            "artists": [
                                {"name": name, "role": role}
                                for name, role, _ in current_artists
                            ],
                        },
                        "after": {
                            "title": normalized.title,
                            "album": normalized.album,
                            "artists": [
                                {"name": name, "role": role}
                                for name, role, _ in normalized.artists
                            ],
                            "review_reason": normalized.review_reason,
                        },
                    }
                )
        if normalized.review_reason:
            pending_reviews += 1

    return PreparedRebuild(
        track_updates=updates,
        artist_links=artist_links,
        changed_track_ids=changed_track_ids,
        changed_examples=changed_examples,
        total_tracks=len(track_rows),
        pending_reviews=pending_reviews,
        unique_artists=len(unique_artist_keys),
    )


def apply_database_rebuild(
    cursor: psycopg.Cursor[Any],
    prepared: PreparedRebuild,
) -> None:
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
        for row in prepared.track_updates:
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
        copy normalized_track_artists (
            track_id, name, name_key, role, position
        )
        from stdin
        """
    ) as copy:
        for row in prepared.artist_links:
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
    cursor.execute(
        """
        insert into public.artists (name, name_key)
        select distinct on (name_key) name, name_key
        from normalized_track_artists
        order by name_key, name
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


def _as_mapping(row: Any, keys: tuple[str, ...]) -> Mapping[str, Any]:
    if isinstance(row, Mapping):
        return row
    return dict(zip(keys, row, strict=True))


def _row_values(row: Any, keys: tuple[str, ...]) -> tuple[Any, ...]:
    if isinstance(row, Mapping):
        return tuple(row[key] for key in keys)
    return tuple(row)
