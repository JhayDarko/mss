"""Enrich normalized tracks and artists with ListenBrainz/MusicBrainz metadata."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config import load_env_file
from core.stats_meta import bump_stats_versions
from core.musicbrainz_queue import ensure_musicbrainz_worker_schema

LISTENBRAINZ_API = "https://api.listenbrainz.org"
USER_AGENT = "mss-listenbrainz-enrichment/1.0"


@dataclass(frozen=True)
class ListenEnrichment:
    recording_mbid: str | None
    release_mbid: str | None
    release_group_mbid: str | None
    artist_mbid: str | None
    duration_ms: int | None


def extract_listen_enrichment(listen: dict[str, Any]) -> ListenEnrichment:
    metadata = listen.get("track_metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    mapping = metadata.get("mbid_mapping")
    mapping = mapping if isinstance(mapping, dict) else {}
    additional = metadata.get("additional_info")
    additional = additional if isinstance(additional, dict) else {}

    def first_string(*values: Any) -> str | None:
        for value in values:
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None

    artist_mbid = None
    mapped_artists = mapping.get("artist_mbids")
    if isinstance(mapped_artists, list) and mapped_artists:
        artist_mbid = first_string(mapped_artists[0])
    if artist_mbid is None:
        submitted_artists = additional.get("artist_mbids")
        if isinstance(submitted_artists, list) and submitted_artists:
            artist_mbid = first_string(submitted_artists[0])
    if artist_mbid is None:
        artist_mbid = first_string(additional.get("artist_mbid"))

    duration_ms = additional.get("duration_ms")
    if isinstance(duration_ms, bool) or not isinstance(duration_ms, (int, float)) or duration_ms < 0:
        duration_ms = None
    else:
        duration_ms = int(duration_ms)

    return ListenEnrichment(
        recording_mbid=first_string(
            mapping.get("recording_mbid"),
            additional.get("recording_mbid"),
            additional.get("lastfm_track_mbid"),
        ),
        release_mbid=first_string(
            mapping.get("release_mbid"),
            additional.get("release_mbid"),
            additional.get("lastfm_release_mbid"),
        ),
        release_group_mbid=first_string(
            mapping.get("release_group_mbid"),
            additional.get("release_group_mbid"),
        ),
        artist_mbid=artist_mbid,
        duration_ms=duration_ms,
    )


def _post_json(path: str, token: str, body: dict[str, Any]) -> Any:
    for attempt in range(4):
        request = urllib.request.Request(
            LISTENBRAINZ_API + path,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Accept": "application/json",
                "Authorization": f"Token {token}",
                "Content-Type": "application/json",
                "User-Agent": USER_AGENT,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            if error.code == 429 and attempt < 3:
                time.sleep(30 * (attempt + 1))
                continue
            detail = error.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"ListenBrainz respondió HTTP {error.code}: {detail[:500]}"
            ) from None
        except urllib.error.URLError as error:
            if attempt < 3:
                time.sleep(5 * (attempt + 1))
                continue
            raise RuntimeError(
                f"No se pudo conectar con ListenBrainz: {error.reason}"
            ) from None
    raise RuntimeError("ListenBrainz no respondió después de los reintentos.")


def _chunks(values: Iterable[str], size: int) -> Iterable[list[str]]:
    batch: list[str] = []
    for value in values:
        batch.append(value)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def _load_export_listens() -> list[dict[str, Any]]:
    state_path = PROJECT_ROOT / ".listenbrainz_sync.json"
    if not state_path.exists():
        return []
    state = json.loads(state_path.read_text(encoding="utf-8"))
    export_id = state.get("export_id")
    if export_id is None:
        export_id = state.get("last_export_id")
    archive_path = None
    if export_id is not None:
        candidate = PROJECT_ROOT / "out" / f"listenbrainz_export_{export_id}.zip"
        if candidate.exists():
            archive_path = candidate
    if archive_path is None:
        export_files = sorted(
            (PROJECT_ROOT / "out").glob("listenbrainz_export_*.zip"),
            reverse=True,
        )
        if not export_files:
            return []
        archive_path = export_files[0]

    listens: list[dict[str, Any]] = []
    with zipfile.ZipFile(archive_path, "r") as archive:
        for name in archive.namelist():
            if name.startswith("listens/") and name.endswith(".jsonl"):
                with archive.open(name) as handle:
                    for line in handle:
                        if line.strip():
                            listens.append(json.loads(line.decode("utf-8")))
    return listens


def _ensure_schema(cursor: psycopg.Cursor) -> None:
    cursor.execute(
        """
        create table if not exists public.track_enrichment (
            track_id bigint primary key references public.tracks(id) on delete cascade,
            recording_mbid text,
            release_mbid text,
            release_group_mbid text,
            duration_ms bigint,
            release_year smallint,
            release_type text,
            caa_id bigint,
            source text not null default 'listenbrainz',
            enriched_at timestamptz not null default now()
        )
        """
    )
    cursor.execute(
        "create index if not exists track_enrichment_recording_mbid_idx on public.track_enrichment(recording_mbid)"
    )
    cursor.execute(
        "create index if not exists track_enrichment_release_year_idx on public.track_enrichment(release_year)"
    )
    cursor.execute(
        """
        create table if not exists public.artist_enrichment (
            artist_id bigint primary key references public.artists(id) on delete cascade,
            artist_mbid text,
            area text,
            artist_type text,
            begin_year smallint,
            end_year smallint,
            gender text,
            country text,
            disambiguation text,
            artist_aliases jsonb not null default '[]'::jsonb,
            artist_tags jsonb not null default '[]'::jsonb,
            source text not null default 'listenbrainz',
            enriched_at timestamptz not null default now()
        )
        """
    )
    cursor.execute(
        """
        alter table public.artist_enrichment
            add column if not exists end_year smallint,
            add column if not exists gender text,
            add column if not exists country text,
            add column if not exists disambiguation text,
            add column if not exists artist_aliases jsonb not null default '[]'::jsonb,
            add column if not exists artist_tags jsonb not null default '[]'::jsonb
        """
    )
    cursor.execute(
        "create index if not exists artist_enrichment_artist_mbid_idx on public.artist_enrichment(artist_mbid)"
    )
    cursor.execute(
        """
        create table if not exists public.track_tags (
            track_id bigint not null references public.tracks(id) on delete cascade,
            tag text not null,
            genre_mbid text,
            source_count integer not null default 1,
            primary key (track_id, tag)
        )
        """
    )
    cursor.execute(
        "create index if not exists track_tags_tag_idx on public.track_tags(tag)"
    )
    cursor.execute(
        """
        create table if not exists public.metadata_enrichment_reviews (
            id bigserial primary key,
            entity_type text not null check (entity_type in ('track', 'artist')),
            entity_id bigint not null,
            display_name text not null,
            query_context jsonb not null default '{}'::jsonb,
            candidates jsonb not null default '[]'::jsonb,
            reason text not null,
            status text not null default 'pending'
                check (status in ('pending', 'accepted', 'dismissed', 'no_match')),
            selected_mbid text,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now(),
            resolved_at timestamptz,
            unique (entity_type, entity_id)
        )
        """
    )
    cursor.execute(
        """
        create index if not exists metadata_enrichment_reviews_status_idx
        on public.metadata_enrichment_reviews(status, entity_type, created_at)
        """
    )
    cursor.execute("alter table public.track_enrichment enable row level security")
    cursor.execute("alter table public.artist_enrichment enable row level security")
    cursor.execute("alter table public.track_tags enable row level security")
    cursor.execute(
        "alter table public.metadata_enrichment_reviews enable row level security"
    )
    ensure_musicbrainz_worker_schema(cursor)


def _build_export_enrichment(
    listens: Iterable[dict[str, Any]],
) -> dict[tuple[str | None, str | None, str], ListenEnrichment]:
    enrichment: dict[
        tuple[str | None, str | None, str],
        ListenEnrichment,
    ] = {}
    for listen in listens:
        metadata = listen.get("track_metadata")
        if not isinstance(metadata, dict):
            continue
        raw_artist = metadata.get("artist_name")
        raw_title = metadata.get("track_name")
        raw_album = metadata.get("release_name")
        if not isinstance(raw_artist, str) or not isinstance(raw_title, str):
            continue
        key = (
            raw_artist.strip() or None,
            raw_album.strip() if isinstance(raw_album, str) and raw_album.strip() else None,
            raw_title.strip(),
        )
        item = extract_listen_enrichment(listen)
        current = enrichment.get(key)
        if current is None:
            enrichment[key] = item
        elif item.duration_ms is not None and (
            current.duration_ms is None or item.duration_ms > current.duration_ms
        ):
            enrichment[key] = ListenEnrichment(
                recording_mbid=item.recording_mbid or current.recording_mbid,
                release_mbid=item.release_mbid or current.release_mbid,
                release_group_mbid=item.release_group_mbid or current.release_group_mbid,
                artist_mbid=item.artist_mbid or current.artist_mbid,
                duration_ms=item.duration_ms,
            )
    return enrichment


def _lookup_recordings(
    token: str,
    recordings: list[dict[str, str | None]],
) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for batch in _chunks(
        (
            json.dumps(recording, ensure_ascii=False)
            for recording in recordings
        ),
        100,
    ):
        decoded = [json.loads(item) for item in batch]
        response = _post_json(
            "/1/metadata/lookup/",
            token,
            {"recordings": decoded},
        )
        items = response if isinstance(response, list) else []
        for recording, item in zip(decoded, items, strict=False):
            if not isinstance(item, dict):
                continue
            mbid = item.get("recording_mbid")
            if isinstance(mbid, str) and mbid:
                found[f"{recording['artist_name']}|{recording['recording_name']}"] = item
    return found


def _fetch_metadata(token: str, mbids: list[str]) -> dict[str, Any]:
    if not mbids:
        return {}
    combined: dict[str, Any] = {}
    for batch_number, batch in enumerate(_chunks(mbids, 25), 1):
        response = _post_json(
            "/1/metadata/recording/",
            token,
            {"recording_mbids": batch, "inc": "artist tag release"},
        )
        if isinstance(response, dict):
            combined.update(response)
        elif isinstance(response, list):
            for item in response:
                if isinstance(item, dict) and item.get("recording_mbid"):
                    combined[item["recording_mbid"]] = item
        print(
            f"Metadatos de grabaciones: lote {batch_number}",
            file=sys.stdout,
            flush=True,
        )
        time.sleep(1)
    return combined


def _release_group_metadata(token: str, mbids: list[str]) -> dict[str, Any]:
    if not mbids:
        return {}
    combined: dict[str, Any] = {}
    for batch_number, batch in enumerate(_chunks(mbids, 25), 1):
        response = _post_json(
            "/1/metadata/release_group/",
            token,
            {"release_group_mbids": batch, "inc": "artist tag release"},
        )
        if isinstance(response, dict):
            combined.update(response)
        print(
            f"Metadatos de lanzamientos: lote {batch_number}",
            file=sys.stdout,
            flush=True,
        )
        time.sleep(1)
    return combined


def _store_track_enrichment(
    cursor: psycopg.Cursor,
    track_id: int,
    fallback: ListenEnrichment,
    metadata: dict[str, Any] | None,
    release_group: dict[str, Any] | None,
) -> None:
    release = metadata.get("release") if isinstance(metadata, dict) else None
    release = release if isinstance(release, dict) else {}
    tag_data = metadata.get("tag") if isinstance(metadata, dict) else None
    tag_data = tag_data if isinstance(tag_data, dict) else {}

    release_year = release.get("year")
    if not isinstance(release_year, int) and isinstance(release_year, str):
        try:
            release_year = int(release_year[:4])
        except (TypeError, ValueError):
            release_year = None
    if not isinstance(release_year, int):
        release_group_info = (
            release_group.get("release_group")
            if isinstance(release_group, dict)
            else None
        )
        release_group_info = (
            release_group_info if isinstance(release_group_info, dict) else {}
        )
        date_value = release_group_info.get("date")
        if isinstance(date_value, str) and len(date_value) >= 4:
            try:
                release_year = int(date_value[:4])
            except ValueError:
                release_year = None

    release_type = None
    release_group_info = (
        release_group.get("release_group")
        if isinstance(release_group, dict)
        else None
    )
    release_group_info = (
        release_group_info if isinstance(release_group_info, dict) else {}
    )
    release_type = release_group_info.get("type")
    if not isinstance(release_type, str):
        release_type = None

    caa_id = release.get("caa_id")
    if isinstance(caa_id, bool) or not isinstance(caa_id, int):
        caa_id = None

    recording_mbid = fallback.recording_mbid
    release_mbid = fallback.release_mbid or release.get("mbid")
    release_group_mbid = fallback.release_group_mbid
    if not isinstance(recording_mbid, str):
        recording_mbid = None
    if not isinstance(release_mbid, str):
        release_mbid = None
    if not isinstance(release_group_mbid, str):
        release_group_mbid = release.get("release_group_mbid")
    if not isinstance(release_group_mbid, str):
        release_group_mbid = None

    cursor.execute(
        """
        insert into public.track_enrichment (
            track_id, recording_mbid, release_mbid, release_group_mbid,
            duration_ms, release_year, release_type, caa_id, source
        )
        values (%s, %s, %s, %s, %s, %s, %s, %s, 'listenbrainz')
        on conflict (track_id) do update set
            recording_mbid = coalesce(excluded.recording_mbid, track_enrichment.recording_mbid),
            release_mbid = coalesce(excluded.release_mbid, track_enrichment.release_mbid),
            release_group_mbid = coalesce(excluded.release_group_mbid, track_enrichment.release_group_mbid),
            duration_ms = coalesce(excluded.duration_ms, track_enrichment.duration_ms),
            release_year = coalesce(excluded.release_year, track_enrichment.release_year),
            release_type = coalesce(excluded.release_type, track_enrichment.release_type),
            caa_id = coalesce(excluded.caa_id, track_enrichment.caa_id),
            enriched_at = now()
        """,
        (
            track_id,
            recording_mbid,
            release_mbid,
            release_group_mbid,
            fallback.duration_ms,
            release_year,
            release_type,
            caa_id,
        ),
    )

    cursor.execute("delete from public.track_tags where track_id = %s", (track_id,))
    tags: dict[str, tuple[str | None, int]] = {}
    for tag in tag_data.get("recording", []):
        if not isinstance(tag, dict):
            continue
        name = tag.get("tag")
        if not isinstance(name, str) or not name.strip():
            continue
        name = name.strip()
        count = tag.get("count")
        count = count if isinstance(count, int) and count > 0 else 1
        tags[name] = (tag.get("genre_mbid") if isinstance(tag.get("genre_mbid"), str) else None, count)
    for tag in tag_data.get("release_group", []):
        if not isinstance(tag, dict):
            continue
        name = tag.get("tag")
        if not isinstance(name, str) or not name.strip():
            continue
        name = name.strip()
        count = tag.get("count")
        count = count if isinstance(count, int) and count > 0 else 1
        tags[name] = (tag.get("genre_mbid") if isinstance(tag.get("genre_mbid"), str) else None, max(count, tags.get(name, (None, 0))[1]))
    for name, (genre_mbid, count) in tags.items():
        cursor.execute(
            """
            insert into public.track_tags (track_id, tag, genre_mbid, source_count)
            values (%s, %s, %s, %s)
            on conflict (track_id, tag) do update set
                genre_mbid = coalesce(excluded.genre_mbid, track_tags.genre_mbid),
                source_count = greatest(track_tags.source_count, excluded.source_count)
            """,
            (track_id, name, genre_mbid, count),
        )


def _store_artist_enrichment(
    cursor: psycopg.Cursor,
    track_id: int,
    metadata: dict[str, Any] | None,
) -> None:
    artist_data = metadata.get("artist") if isinstance(metadata, dict) else None
    artist_data = artist_data if isinstance(artist_data, dict) else {}
    artists = artist_data.get("artists")
    artists = artists if isinstance(artists, list) else []

    for artist in artists:
        if not isinstance(artist, dict):
            continue
        name = artist.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        from core.normalize import name_key

        cursor.execute(
            "select artist_id from public.track_artists ta join public.artists a on a.id=ta.artist_id where ta.track_id=%s and a.name_key=%s",
            (track_id, name_key(name)),
        )
        artist_row = cursor.fetchone()
        if artist_row is None:
            continue
        artist_id = int(artist_row["artist_id"])
        mbid = artist.get("artist_mbid")
        if not isinstance(mbid, str):
            mbid = None
        area = artist.get("area")
        if not isinstance(area, str):
            area = None
        artist_type = artist.get("type")
        if not isinstance(artist_type, str):
            artist_type = None
        begin_year = artist.get("begin_year")
        if isinstance(begin_year, bool) or not isinstance(begin_year, int):
            begin_year = None
        cursor.execute(
            """
            insert into public.artist_enrichment (
                artist_id, artist_mbid, area, artist_type, begin_year, source
            )
            values (%s, %s, %s, %s, %s, 'listenbrainz')
            on conflict (artist_id) do update set
                artist_mbid = coalesce(excluded.artist_mbid, artist_enrichment.artist_mbid),
                area = coalesce(excluded.area, artist_enrichment.area),
                artist_type = coalesce(excluded.artist_type, artist_enrichment.artist_type),
                begin_year = coalesce(excluded.begin_year, artist_enrichment.begin_year),
                enriched_at = now()
            """,
            (artist_id, mbid, area, artist_type, begin_year),
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Enriquece pistas y artistas con metadatos de ListenBrainz/MusicBrainz."
    )
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args(argv)

    load_env_file(PROJECT_ROOT / ".env")
    token = os.environ.get("LISTENBRAINZ_TOKEN")
    database_url = os.environ.get("DATABASE_URL_ADMIN") or os.environ.get(
        "DATABASE_URL"
    )
    if not token:
        print("LISTENBRAINZ_TOKEN no está configurada.", file=sys.stderr)
        return 2
    if not database_url:
        print("DATABASE_URL no está configurada.", file=sys.stderr)
        return 2

    from core.normalize import load_rules, normalize_track

    rules = load_rules()
    export_listens = _load_export_listens()
    export_enrichment = _build_export_enrichment(export_listens)

    with psycopg.connect(
        database_url,
        row_factory=dict_row,
        sslmode="require",
        connect_timeout=10,
        prepare_threshold=None,
    ) as connection, connection.cursor() as cursor:
            _ensure_schema(cursor)
            cursor.execute(
                """
                select t.id, t.raw_artist, t.raw_album, t.raw_title, t.title
                from public.tracks t
                left join public.track_enrichment te on te.track_id=t.id
                where te.track_id is null
                   or te.recording_mbid is null
                   or te.release_mbid is null
                   or te.release_year is null
                order by t.id
                """
            )
            tracks = cursor.fetchall()
            tracks = [
                track
                for track in tracks
                if (
                    track["raw_artist"],
                    track["raw_album"],
                    track["raw_title"],
                )
                in export_enrichment
            ]
            if args.limit > 0:
                tracks = tracks[: args.limit]

            recordings: list[dict[str, str | None]] = []
            track_lookup: list[tuple[dict[str, Any], dict[str, str | None]]] = []
            for track in tracks:
                normalized = normalize_track(
                    track["raw_artist"],
                    track["raw_album"],
                    track["raw_title"],
                    rules,
                )
                artist_name = ", ".join(
                    name
                    for name, role, position in normalized.artists
                    if role == "primary"
                ) or track["raw_artist"]
                item = {
                    "artist_name": artist_name,
                    "recording_name": normalized.title,
                    "release_name": normalized.album,
                }
                recordings.append(item)
                track_lookup.append((track, item))

            mbids: list[str] = []
            track_items: dict[int, dict[str, Any]] = {}
            for track in tracks:
                export_item = export_enrichment.get(
                    (
                        track["raw_artist"],
                        track["raw_album"],
                        track["raw_title"],
                    )
                )
                item: dict[str, Any] = {}
                if export_item is not None:
                    item = {
                        "recording_mbid": export_item.recording_mbid,
                        "release_mbid": export_item.release_mbid,
                        "release_group_mbid": export_item.release_group_mbid,
                        "artist_mbids": [export_item.artist_mbid]
                        if export_item.artist_mbid
                        else [],
                    }
                    track_items[int(track["id"])] = item
                    if export_item.recording_mbid:
                        mbids.append(export_item.recording_mbid)
                else:
                    track_items[int(track["id"])] = item

            metadata_by_mbid = _fetch_metadata(token, list(dict.fromkeys(mbids)))
            release_group_mbids: list[str] = []
            track_by_id = {int(track["id"]): track for track in tracks}
            for track_id, item in track_items.items():
                track = track_by_id[track_id]
                fallback_key = (
                    track["raw_artist"],
                    track["raw_album"],
                    track["raw_title"],
                )
                export_item = export_enrichment.get(fallback_key)
                mbid = item.get("recording_mbid")
                metadata = (
                    metadata_by_mbid.get(mbid)
                    if isinstance(mbid, str)
                    else None
                )
                rg_mbid = item.get("release_group_mbid")
                if not isinstance(rg_mbid, str) and export_item is not None:
                    rg_mbid = export_item.release_group_mbid
                if isinstance(rg_mbid, str) and rg_mbid:
                    release_group_mbids.append(rg_mbid)

            release_groups = _release_group_metadata(
                token,
                list(dict.fromkeys(release_group_mbids)),
            )

            track_by_id = {int(track["id"]): track for track in tracks}
            for track_id, item in track_items.items():
                track = track_by_id[track_id]
                fallback_key = (
                    track["raw_artist"],
                    track["raw_album"],
                    track["raw_title"],
                )
                fallback = export_enrichment.get(
                    fallback_key
                ) or ListenEnrichment(
                    recording_mbid=item.get("recording_mbid")
                    if isinstance(item.get("recording_mbid"), str)
                    else None,
                    release_mbid=item.get("release_mbid")
                    if isinstance(item.get("release_mbid"), str)
                    else None,
                    release_group_mbid=item.get("release_group_mbid")
                    if isinstance(item.get("release_group_mbid"), str)
                    else None,
                    artist_mbid=item.get("artist_mbids")[0]
                    if isinstance(item.get("artist_mbids"), list)
                    and item.get("artist_mbids")
                    else None,
                    duration_ms=None,
                )
                mbid = fallback.recording_mbid
                metadata = (
                    metadata_by_mbid.get(mbid)
                    if isinstance(mbid, str)
                    else None
                )
                rg_mbid = fallback.release_group_mbid
                release_group = (
                    release_groups.get(rg_mbid)
                    if isinstance(rg_mbid, str)
                    else None
                )
                _store_track_enrichment(
                    cursor,
                    track_id,
                    fallback,
                    metadata,
                    release_group,
                )
                _store_artist_enrichment(
                    cursor,
                    track_id,
                    metadata,
                )

            if tracks:
                bump_stats_versions(cursor, data=True)

    print(f"Pistas revisadas: {len(tracks)}")
    print(f"MBIDs encontrados: {len(mbids)}")
    print(f"Metadatos descargados: {len(metadata_by_mbid)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
