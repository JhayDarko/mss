"""Durable queue and shared request pacing for MusicBrainz enrichment."""

from __future__ import annotations

import time
from typing import Any

import psycopg

REQUEST_INTERVAL_SECONDS = 1.1
QUEUE_LEASE_SECONDS = 3600
MAX_RETRY_DELAY_SECONDS = 3600


def ensure_musicbrainz_worker_schema(cursor: psycopg.Cursor[Any]) -> None:
    cursor.execute(
        """
        create table if not exists public.musicbrainz_enrichment_queue (
            id bigserial primary key,
            entity_type text not null check (entity_type in ('track', 'artist')),
            entity_id bigint not null,
            priority bigint not null default 0,
            attempts integer not null default 0,
            available_at timestamptz not null default now(),
            locked_until timestamptz,
            last_error text,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now(),
            unique (entity_type, entity_id)
        )
        """
    )
    cursor.execute(
        """
        create index if not exists musicbrainz_queue_available_idx
        on public.musicbrainz_enrichment_queue(available_at, created_at desc)
        """
    )
    cursor.execute(
        """
        create table if not exists public.musicbrainz_request_state (
            singleton_id smallint primary key default 1 check (singleton_id = 1),
            last_request_at timestamptz not null
        )
        """
    )
    cursor.execute(
        """
        insert into public.musicbrainz_request_state (singleton_id, last_request_at)
        values (1, now() - interval '2 seconds')
        on conflict (singleton_id) do nothing
        """
    )
    cursor.execute(
        "alter table public.musicbrainz_enrichment_queue enable row level security"
    )
    cursor.execute(
        "alter table public.musicbrainz_request_state enable row level security"
    )


def enqueue_track(
    cursor: psycopg.Cursor[Any],
    track_id: int,
    *,
    priority: int = 1000,
) -> None:
    cursor.execute(
        """
        insert into public.musicbrainz_enrichment_queue (
            entity_type, entity_id, priority
        )
        select 'track', tracks.id, %s
        from public.tracks as tracks
        where tracks.id = %s
          and not exists (
              select 1 from public.track_enrichment as enrichment
              where enrichment.track_id = tracks.id
                and enrichment.recording_mbid is not null
                and enrichment.source <> 'musicbrainz-review'
          )
          and not exists (
              select 1 from public.metadata_enrichment_reviews as reviews
              where reviews.entity_type = 'track'
                and reviews.entity_id = tracks.id
                and reviews.status in ('pending', 'dismissed', 'no_match')
          )
          and not exists (
              select 1 from public.track_storefront_enrichment as storefront
              where storefront.track_id = tracks.id
                and storefront.status = 'matched'
          )
        on conflict (entity_type, entity_id) do nothing
        """,
        (priority, track_id),
    )


def enqueue_artist(
    cursor: psycopg.Cursor[Any],
    artist_id: int,
    *,
    priority: int = 1000,
) -> None:
    cursor.execute(
        """
        insert into public.musicbrainz_enrichment_queue (
            entity_type, entity_id, priority
        )
        select 'artist', artists.id, %s
        from public.artists as artists
        where artists.id = %s
          and not exists (
              select 1 from public.artist_enrichment as enrichment
              where enrichment.artist_id = artists.id
                and enrichment.artist_mbid is not null
                and enrichment.source not in ('listenbrainz', 'musicbrainz-review')
          )
          and not exists (
              select 1 from public.metadata_enrichment_reviews as reviews
              where reviews.entity_type = 'artist'
                and reviews.entity_id = artists.id
                and reviews.status in ('pending', 'dismissed', 'no_match')
          )
        on conflict (entity_type, entity_id) do nothing
        """,
        (priority, artist_id),
    )


def seed_enrichment_queue(cursor: psycopg.Cursor[Any]) -> dict[str, int]:
    cursor.execute(
        """
        insert into public.musicbrainz_enrichment_queue (
            entity_type, entity_id, priority
        )
        select 'track', tracks.id, coalesce(plays.play_count, 0)
        from public.tracks as tracks
        left join public.track_enrichment as enrichment
          on enrichment.track_id = tracks.id
        left join (
            select track_id, count(*) as play_count
            from public.plays
            group by track_id
        ) as plays on plays.track_id = tracks.id
        where (enrichment.recording_mbid is null
               or enrichment.source = 'musicbrainz-review')
          and not exists (
              select 1 from public.metadata_enrichment_reviews as reviews
              where reviews.entity_type = 'track'
                and reviews.entity_id = tracks.id
                and reviews.status in ('pending', 'dismissed', 'no_match')
          )
          and not exists (
              select 1 from public.track_storefront_enrichment as storefront
              where storefront.track_id = tracks.id
                and storefront.status = 'matched'
          )
        on conflict (entity_type, entity_id) do nothing
        """
    )
    tracks = max(cursor.rowcount, 0)
    cursor.execute(
        """
        insert into public.musicbrainz_enrichment_queue (
            entity_type, entity_id, priority
        )
        select 'artist', artists.id, coalesce(plays.play_count, 0)
        from public.artists as artists
        left join public.artist_enrichment as enrichment
          on enrichment.artist_id = artists.id
        left join (
            select links.artist_id, count(plays.id) as play_count
            from public.track_artists as links
            join public.plays on plays.track_id = links.track_id
            group by links.artist_id
        ) as plays on plays.artist_id = artists.id
        where (enrichment.artist_mbid is null
               or enrichment.source in ('listenbrainz', 'musicbrainz-review'))
          and not exists (
              select 1 from public.metadata_enrichment_reviews as reviews
              where reviews.entity_type = 'artist'
                and reviews.entity_id = artists.id
                and reviews.status in ('pending', 'dismissed', 'no_match')
          )
        on conflict (entity_type, entity_id) do nothing
        """
    )
    return {"tracks": tracks, "artists": max(cursor.rowcount, 0)}


def claim_next_job(
    cursor: psycopg.Cursor[Any],
    *,
    lease_seconds: int = QUEUE_LEASE_SECONDS,
) -> dict[str, Any] | None:
    cursor.execute(
        """
        with candidate as (
            select id
            from public.musicbrainz_enrichment_queue
            where available_at <= clock_timestamp()
              and (locked_until is null or locked_until < clock_timestamp())
            order by created_at desc, priority desc, id
            for update skip locked
            limit 1
        )
        update public.musicbrainz_enrichment_queue as jobs
        set locked_until = clock_timestamp() + make_interval(secs => %s),
            attempts = jobs.attempts + 1,
            updated_at = clock_timestamp()
        from candidate
        where jobs.id = candidate.id
        returning jobs.id, jobs.entity_type, jobs.entity_id, jobs.attempts
        """,
        (lease_seconds,),
    )
    return cursor.fetchone()


def complete_job(cursor: psycopg.Cursor[Any], queue_id: int) -> None:
    cursor.execute(
        "delete from public.musicbrainz_enrichment_queue where id = %s",
        (queue_id,),
    )


def retry_job(
    cursor: psycopg.Cursor[Any],
    *,
    queue_id: int,
    attempts: int,
    error: str,
) -> int:
    exponent = min(max(attempts - 1, 0), 6)
    delay_seconds = min(60 * (2**exponent), MAX_RETRY_DELAY_SECONDS)
    cursor.execute(
        """
        update public.musicbrainz_enrichment_queue
        set available_at = clock_timestamp() + make_interval(secs => %s),
            locked_until = null,
            last_error = %s,
            updated_at = clock_timestamp()
        where id = %s
        """,
        (delay_seconds, error[:500], queue_id),
    )
    return delay_seconds


def reserve_musicbrainz_request_slot(
    connection: psycopg.Connection[Any],
) -> None:
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(
            """
            select greatest(
                0,
                %s - extract(epoch from (
                    clock_timestamp() - last_request_at
                ))
            ) as wait_seconds
            from public.musicbrainz_request_state
            where singleton_id = 1
            for update
            """,
            (REQUEST_INTERVAL_SECONDS,),
        )
        row = cursor.fetchone()
        if row is None:
            raise RuntimeError(
                "Falta la fila global de límite de solicitudes MusicBrainz."
            )
        wait_seconds = row["wait_seconds"] if isinstance(row, dict) else row[0]
        if wait_seconds > 0:
            time.sleep(float(wait_seconds))
        cursor.execute(
            """
            update public.musicbrainz_request_state
            set last_request_at = clock_timestamp()
            where singleton_id = 1
            """
        )
